"""Keeps the databases in step, continuously:

1. new sensor readings in MongoDB -> early warnings and breaches in the core database
2. the core outbox -> the hub that owns each change (one thread per hub)
3. a refresh of the report view every five minutes
4. a watch on the links between the hubs

Every step can be repeated safely. If the worker dies half-way, the next run does the
same work again, and unique keys and version numbers make the repeat harmless.
"""
from __future__ import annotations

import threading
import time
from bisect import bisect_left, bisect_right, insort
from datetime import datetime, timedelta, timezone

from psycopg.types.json import Jsonb
from pymongo import UpdateOne

from common import HUBS, mongo, pg
from spoilage import CONTEXT, Point, forecast, is_breach

READING_SECONDS = 0.1  # how often to look for new readings: part of the alert delay (OP6)
IDLE_SECONDS = 0.2
REPORT_SECONDS = 300
LINK_SECONDS = 5
client = mongo("crlp_app")
db = client["crlp_telemetry"]


def core():
    return pg("core_db", "crlp_core", "crlp_worker")


# ------------------------------------------------------------ 1. readings to core
# The shipment that the truck carried at that time. If the truck names one that it
# really carries, or carried before a rescue, that one counts. Otherwise it is the last
# one dispatched before the reading and not delivered before it.
FIND_SHIPMENT = """
    SELECT i.n, s.shipment_id, s.cargo_category, s.req_min_temp_c, s.req_max_temp_c, s.shipment_status, coalesce(s.origin_hub_id, r.home_hub_id) AS hub_id
    FROM jsonb_to_recordset(%s) AS i(n int, reefer_id int, at timestamptz, claimed bigint)
    JOIN reefer_units r ON r.reefer_id = i.reefer_id
    LEFT JOIN LATERAL (
        SELECT * FROM shipments c
        WHERE (c.shipment_id = i.claimed AND c.dispatched_at IS NOT NULL
               AND (c.reefer_id = i.reefer_id
                    OR EXISTS (SELECT 1 FROM rescue_actions a WHERE a.shipment_id = c.shipment_id AND a.old_reefer_id = i.reefer_id)))
           OR (c.reefer_id = i.reefer_id AND c.dispatched_at <= i.at AND (c.delivered_at IS NULL OR c.delivered_at >= i.at)
               AND c.shipment_status IN ('DISPATCHED', 'IN_TRANSIT', 'BREACHED', 'DELIVERED'))
        ORDER BY (c.shipment_id = i.claimed) IS TRUE DESC, c.dispatched_at DESC LIMIT 1
    ) s ON true
"""
SAVE_READINGS = """
    INSERT INTO coldchain_telemetry_logs (reefer_id, shipment_id, hub_id, recorded_at_utc, received_at_utc, temp_c, humidity_pct,
                                          latitude, longitude, door_open, packet_seq_no, sensor_payload_json)
    SELECT reefer_id, shipment_id, hub_id, recorded_at, received_at, temp_c, humidity_pct, latitude, longitude, door_open, packet_seq_no, payload
    FROM jsonb_to_recordset(%s) AS x(reefer_id int, shipment_id bigint, hub_id int, recorded_at timestamptz, received_at timestamptz, temp_c numeric,
                                     humidity_pct numeric, latitude numeric, longitude numeric, door_open boolean, packet_seq_no int, payload jsonb)
    ORDER BY recorded_at
    ON CONFLICT DO NOTHING
"""


def point(doc: dict) -> Point:
    return Point(doc["recorded_at_utc"], doc["metrics"]["temp_c"], doc["metrics"]["door_open"])


class RecentReadings:
    """The last readings of every shipment and truck in memory, so the rules need not fetch them again.

    MongoDB stays the source: after a restart, or for a very late packet, they are loaded from there.
    """
    KEEP = timedelta(hours=1)

    def __init__(self):
        self.series: dict[tuple, list[Point]] = {}
        self.known_from: dict[tuple, datetime] = {}

    def add(self, key: tuple, new: Point) -> None:
        series = self.series.setdefault(key, [])
        place = bisect_left(series, new.at, key=lambda p: p.at)
        if new not in series[place:place + 3]:  # the same batch may be repeated after an error
            insort(series, new, key=lambda p: p.at)

    def prepare(self, wanted: dict[tuple, datetime]) -> None:
        """Makes sure that every wanted series is complete from 30 minutes before the given time."""
        missing = {key: at - CONTEXT for key, at in wanted.items() if key not in self.known_from or at - CONTEXT < self.known_from[key]}
        if not missing:
            return
        if len(self.series) > 50_000:
            self.series.clear()
            self.known_from.clear()
        since = min(missing.values())
        for doc in db["sensor_logs"].find({"shipment_id": {"$in": list({key[0] for key in missing})}, "recorded_at_utc": {"$gte": since}, "sync_state": "DONE"},
                                          {"shipment_id": 1, "reefer_id": 1, "recorded_at_utc": 1, "metrics": 1}):
            if (doc["shipment_id"], doc["reefer_id"]) in missing:
                self.add((doc["shipment_id"], doc["reefer_id"]), point(doc))
        self.known_from.update(dict.fromkeys(missing, since))

    def before(self, key: tuple, at: datetime) -> list[Point]:
        """The last 30 minutes up to a reading, including it."""
        series = self.series[key]
        return series[bisect_left(series, at - CONTEXT, key=lambda p: p.at):bisect_right(series, at, key=lambda p: p.at)]

    def forget_old(self, key: tuple) -> None:
        series = self.series[key]
        limit = series[-1].at - self.KEEP
        if series[0].at < limit:
            del series[:bisect_left(series, limit, key=lambda p: p.at)]
            self.known_from[key] = max(self.known_from[key], limit)


recent = RecentReadings()


def sync_readings(conn) -> int:
    """Core keeps warnings, breaches and each shipment's first reading; MongoDB keeps everything."""
    batch = list(db["sensor_logs"].find({"sync_state": "NEW"}).sort("_id", 1).limit(1000))
    if not batch:
        return 0
    asked = [{"n": n, "reefer_id": d["reefer_id"], "at": d["recorded_at_utc"].isoformat(), "claimed": d.get("claimed_shipment_id")} for n, d in enumerate(batch)]
    known = {row[0]: row[1:] for row in conn.execute(FIND_SHIPMENT, (Jsonb(asked),))}
    wanted: dict[tuple, datetime] = {}
    for n, doc in enumerate(batch):
        if n in known and known[n][0] is not None:
            key = (known[n][0], doc["reefer_id"])
            wanted[key] = min(wanted.get(key, doc["recorded_at_utc"]), doc["recorded_at_utc"])
    recent.prepare(wanted)
    to_core, updates, started, warned = [], [], set(), set()
    for n, doc in sorted(enumerate(batch), key=lambda item: item[1]["recorded_at_utc"]):
        if n not in known:  # no such truck
            updates.append(UpdateOne({"_id": doc["_id"]}, {"$set": {"sync_state": "UNKNOWN_TRUCK"}}))
            continue
        shipment_id, category, low, high, status, hub_id = known[n]
        found = {"sync_state": "DONE", "shipment_id": shipment_id, "cargo_category": category, "hub_id": hub_id}
        if shipment_id is not None:
            found |= {"metrics.allowed_min_c": float(low), "metrics.allowed_max_c": float(high)}
            temp, key = doc["metrics"]["temp_c"], (shipment_id, doc["reefer_id"])
            # The rules look back from this reading, so a late packet is judged by its own time
            recent.add(key, point(doc))
            past = recent.before(key, doc["recorded_at_utc"])
            breach = is_breach(past, float(low), float(high))
            if not breach and not float(low) <= temp <= float(high):
                found["excursion"] = "DOOR"
            soon = forecast(past, float(low), float(high)) if key not in warned else None
            if soon:
                warned.add(key)
                conn.execute("CALL sp_raise_warning(%s, %s, %s, %s::numeric, %s::numeric, %s::numeric, %s::numeric)",
                             (shipment_id, doc["reefer_id"], doc["recorded_at_utc"], temp, soon.limit, round(soon.change_per_minute, 3), round(soon.minutes_left, 1)))
            first = status == "DISPATCHED" and shipment_id not in started
            if breach or (first and "excursion" not in found):
                started.add(shipment_id)
                lon, lat = doc["location"]["coordinates"]
                to_core.append({
                    "reefer_id": doc["reefer_id"], "shipment_id": shipment_id, "hub_id": hub_id, "recorded_at": doc["recorded_at_utc"].isoformat(),
                    "received_at": doc["received_at_utc"].isoformat(), "temp_c": temp, "humidity_pct": doc["metrics"]["humidity_pct"], "latitude": lat, "longitude": lon,
                    "door_open": doc["metrics"]["door_open"], "packet_seq_no": doc["packet_seq_no"], "payload": doc["diagnostics"],
                })
        updates.append(UpdateOne({"_id": doc["_id"]}, {"$set": found}))
    if to_core:
        conn.execute(SAVE_READINGS, (Jsonb(to_core),))
    conn.commit()  # first the core database, then the mark in MongoDB: a crash in between only repeats work
    db["sensor_logs"].bulk_write(updates, ordered=False)
    for key in wanted:
        recent.forget_old(key)
    return len(batch)


# ------------------------------------------------------------- 2. outbox to hubs
TARGETS = {"shipment": ("shipments_{tag}", "shipment_id"), "dock_reservation": ("dock_reservations_{tag}", "reservation_id"), "manifest": ("cargo_manifests_{tag}", "manifest_id")}


def apply_statement(node, tag: str, entity: str) -> str:
    """An upsert that ignores anything older than what the hub already has."""
    table, key = TARGETS[entity][0].format(tag=tag), TARGETS[entity][1]
    columns = [r[0] for r in node.execute("SELECT attname FROM pg_attribute WHERE attrelid = %s::regclass AND attnum > 0 AND NOT attisdropped ORDER BY attnum", (table,))]
    insert = f"INSERT INTO {table} SELECT * FROM jsonb_populate_record(NULL::{table}, %s) ON CONFLICT ({key}) DO "
    if "source_version" not in columns:
        return insert + "NOTHING"
    assignments = ", ".join(f"{c} = excluded.{c}" for c in columns if c != key)
    return insert + f"UPDATE SET {assignments} WHERE {table}.source_version < excluded.source_version"


class HubDelivery:
    def __init__(self, hub: dict):
        self.hub = hub
        self.node = None
        self.statements: dict[str, str] = {}

    def run(self, conn) -> int:
        events = conn.execute("SELECT event_id, entity, payload FROM outbox_events WHERE hub_id = %s AND delivered_at IS NULL ORDER BY event_id LIMIT 200", (self.hub["hub_id"],)).fetchall()
        conn.commit()
        if not events:
            return 0
        if self.node is None or self.node.closed:
            self.node = pg(self.hub["host"], self.hub["db"], "crlp_worker", connect_timeout=3)
            self.statements = {entity: apply_statement(self.node, self.hub["tag"], entity) for entity in TARGETS}
        try:
            # Quorum commit: delivered means stored at this hub and at least one other
            self.node.execute("SET LOCAL synchronous_commit = 'on'")
            for event_id, entity, payload in events:
                self.node.execute(self.statements[entity], (Jsonb({**payload, "source_version": event_id}),))
            self.node.commit()
        except Exception:
            self.node.close()
            raise
        conn.execute("UPDATE outbox_events SET delivered_at = clock_timestamp() WHERE event_id = ANY(%s)", ([e[0] for e in events],))
        conn.commit()
        return len(events)


# ------------------------------------------------------------------- 3. reports
def refresh_reports(conn) -> int:
    conn.execute("CALL sp_refresh_reports()")
    conn.commit()
    return 0


def keep_running(name: str, step, idle: float) -> None:
    """Repeats one step for ever and reports its state. Errors are retried, never fatal."""
    conn, reported, last_error = None, 0.0, None
    while True:
        done, error = 0, None
        try:
            if conn is None or conn.closed:
                conn = core()
            done = step(conn)
        except Exception as problem:
            error = f"{type(problem).__name__}: {problem}".strip().splitlines()[0]
            if error != last_error:
                print(f"{name}: {error}", flush=True)
            if conn is not None:
                conn.close()
        if error is None and last_error is not None:
            print(f"{name}: working again", flush=True)
        if time.monotonic() - reported > 2 or error != last_error:
            try:
                db["worker_state"].replace_one({"_id": name}, {"at": datetime.now(timezone.utc), "error": error}, upsert=True)
                reported = time.monotonic()
            except Exception as problem:
                print(f"{name}: cannot report its state: {type(problem).__name__}", flush=True)
        last_error = error
        if error:
            time.sleep(1)
        elif not done:
            time.sleep(idle)


# --------------------------------------------------------------------- 4. links
def watch_links(hub: dict) -> None:
    """Wakes a hub whose link to another hub stays down.

    PostgreSQL restarts a broken link by itself, but when the first retry fails at once it
    can miss that and wait three minutes. Reloading its settings makes it try again now.
    """
    was_down = False
    while True:
        try:
            with pg(hub["host"], hub["db"], "crlp_worker", connect_timeout=3, autocommit=True) as node:
                down = node.execute("SELECT count(*) FROM pg_stat_subscription s JOIN pg_subscription p ON p.oid = s.subid WHERE p.subenabled AND s.pid IS NULL").fetchone()[0] > 0
                if down and was_down:
                    node.execute("SELECT pg_reload_conf()")
                was_down = down
        except Exception:
            was_down = False  # the hub itself is down; its delivery step reports that
        time.sleep(LINK_SECONDS)


def main() -> None:
    steps = [("readings", sync_readings, READING_SECONDS), ("reports", refresh_reports, REPORT_SECONDS)]
    steps += [(f"hub {hub['tag']}", HubDelivery(hub).run, IDLE_SECONDS) for hub in HUBS]
    print(f"Worker started: {', '.join(name for name, *_ in steps)}", flush=True)
    threads = [threading.Thread(target=keep_running, args=step, daemon=True) for step in steps]
    threads += [threading.Thread(target=watch_links, args=(hub,), daemon=True) for hub in HUBS]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


if __name__ == "__main__":
    main()
