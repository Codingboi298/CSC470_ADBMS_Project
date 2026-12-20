"""System status, the Database lab and the demo controls, for managers and administrators."""
from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import psycopg
from fastapi import APIRouter, HTTPException
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

from base import Admin, ItAdmin, User, client, database, one_or_404
from common import HUBS, pg
from devices import demo

router = APIRouter()
COURSE = Path(__file__).parent / "course"  # the SQL files and measured results of the course parts
CITY = {"khi": "Karachi", "lhr": "Lahore", "isb": "Islamabad"}
MISSING = "The main database does not answer."


# ------------------------------------------------------------------------- status
def ask(host: str, db: str, work) -> dict:
    """Runs one check on one database. A database that is down is an answer, not an error."""
    began = time.perf_counter()
    try:
        with pg(host, db, "crlp_api", row_factory=dict_row, connect_timeout=2) as conn:
            conn.execute("SET statement_timeout = '3s'")
            return {"up": True, "answer_ms": round((time.perf_counter() - began) * 1000), **work(conn)}
    except psycopg.Error:
        return {"up": False}


def core_state(conn) -> dict:
    return {"outbox": conn.execute("""
        SELECT h.hub_code, count(e.event_id) AS waiting, coalesce(round(extract(epoch FROM now() - min(e.created_at)), 1), 0) AS oldest_seconds
        FROM hubs h LEFT JOIN outbox_events e ON e.hub_id = h.hub_id AND e.delivered_at IS NULL GROUP BY h.hub_id ORDER BY h.hub_id""").fetchall()}


def hub_state(conn) -> dict:
    return {"receivers": conn.execute("""SELECT application_name AS receiver, state, coalesce(round(extract(epoch FROM replay_lag) * 1000, 1), 0) AS lag_ms
                                         FROM pg_stat_replication ORDER BY 1""").fetchall()}


def standby_state(conn) -> dict:
    """A promoted standby takes writes itself. Otherwise it follows Karachi, and this is how far behind it is."""
    return conn.execute("""SELECT pg_is_in_recovery() AS follows, pg_last_wal_receive_lsn() IS NOT DISTINCT FROM pg_last_wal_replay_lsn() AS caught_up,
                                  (SELECT status FROM pg_stat_wal_receiver) AS receiver""").fetchone()


def sensor_state() -> dict:
    try:
        db = client["crlp_telemetry"]
        now = datetime.now(timezone.utc)
        return {"mongo": {"up": True}, "readings_waiting": db["sensor_logs"].count_documents({"sync_state": "NEW"}, maxTimeMS=3000),
                "worker": {w["_id"]: {"seconds_since_last_run": round((now - w["at"]).total_seconds(), 1), "error": w.get("error")} for w in db["worker_state"].find()}}
    except Exception:  # pymongo has many kinds of "cannot be reached"
        return {"mongo": {"up": False}, "readings_waiting": None, "worker": {}}


@router.get("/system", tags=["System"])
def system(_: Admin):
    """State of every database, the links between them, and the sync worker. Answers also while some of them are down."""
    with ThreadPoolExecutor(6) as together:
        core = together.submit(ask, "core_db", "crlp_core", core_state)
        hubs = {hub["tag"]: together.submit(ask, hub["host"], hub["db"], hub_state) for hub in HUBS}
        standby = together.submit(ask, "pg_khi_standby", "crlp_khi", standby_state)
        sensors = together.submit(sensor_state)
        found = core.result()
        return {"outbox": found.pop("outbox", None), "core": found, "hubs": {tag: future.result() for tag, future in hubs.items()}, "standby": standby.result(),
                **sensors.result(), "checked_at": datetime.now(timezone.utc)}


@router.get("/system/compare/{tracking_number}", tags=["System"])
def compare(tracking_number: str, _: Admin):
    """One shipment as the main database, each hub and the standby see it."""
    columns = "tracking_number, shipment_status, reefer_id, breach_count, dispatched_at, delivered_at"
    wanted = (tracking_number.upper(),)

    def look(table: str):
        return lambda conn: {"row": conn.execute(f"SELECT {columns} FROM {table} WHERE tracking_number = %s", wanted).fetchone()}
    with ThreadPoolExecutor(5) as together:
        places = [("Main database", together.submit(ask, "core_db", "crlp_core", look("shipments")))]
        places += [(f"{CITY[hub['tag']]} hub", together.submit(ask, hub["host"], hub["db"], look("shipments_all"))) for hub in HUBS]
        places += [("Karachi standby", together.submit(ask, "pg_khi_standby", "crlp_khi", look("shipments_all")))]
        copies = [{"place": name, **future.result()} for name, future in places]
    rows = [c["row"] for c in copies if c.get("row")]
    one_or_404(rows or None, "This tracking number")
    return {"copies": copies, "equal": all(row == rows[0] for row in rows)}


# ------------------------------------------------------------------- Database lab
def queries(name: str, pattern: str) -> dict[str, tuple[str, str]]:
    """{Q1: (title, SQL)} from a course file, so the lab shows exactly what was handed in."""
    parts = re.split(pattern, (COURSE / name).read_text(encoding="utf-8"), flags=re.MULTILINE)
    return {parts[i]: (parts[i + 1].strip(), re.sub(r"^\\.*$", "", parts[i + 2], flags=re.MULTILINE).strip().rstrip(";")) for i in range(1, len(parts), 3)}


def named(name: str) -> dict[str, tuple[str, str]]:
    return queries(name, r"^-- @query (Q\d)\s+(.*)$")


@router.get("/lab/queries", tags=["Database lab"])
def advanced_queries(_: ItAdmin):
    return [{"id": key, "title": title, "sql": text} for key, (title, text) in queries("02_advanced_queries.sql", r"^\\echo (Q\d): (.*)$").items()]


@router.post("/lab/queries/{key}", tags=["Database lab"])
def run_query(key: str, _: ItAdmin):
    """Runs one of the six queries of Part 2. Only these can be run, never text from the browser."""
    title, text = one_or_404(queries("02_advanced_queries.sql", r"^\\echo (Q\d): (.*)$").get(key), "This query")
    with database() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute("SET LOCAL statement_timeout = '15s'")
        began = time.perf_counter()
        cursor = conn.execute(text)
        rows = cursor.fetchall()
        took = (time.perf_counter() - began) * 1000
    return {"columns": [c.name for c in cursor.description], "rows": [list(r.values()) for r in rows[:12]], "total": len(rows), "ms": round(took, 1)}


SPEED = {  # course query -> (what the slow version lacks, what the fast version uses)
    "Q5": ("No index: PostgreSQL has to look at every reading.", "A B+ tree index on (truck, time), and a time range that can use it."),
    "Q4": ("No index, and all readings are joined before they are counted.", "An index on the time, and only 20 rows reach the join."),
    "Q2": ("Adds up 320,000 readings every time.", "A materialized view holds the finished sums. It is refreshed every five minutes."),
    "Q1": ("No index: every shipment is read.", "A partial index that holds only the breached shipments."),
}


@router.get("/lab/speed", tags=["Database lab"])
def speed_list(_: ItAdmin):
    slow, fast = named("baseline_queries.sql"), named("optimized_queries.sql")
    # Q1 was measured on a partitioned copy of the table, which only the tests have. Here its index is shown.
    return [{"id": key, "title": slow[key][0], "slow_sql": slow[key][1], "fast_sql": slow[key][1] if key == "Q1" else fast[key][1], "slow_why": why[0], "fast_why": why[1]} for key, why in SPEED.items()]


def explain(conn, statement: str, use_indexes: bool) -> dict:
    for kind in ("indexscan", "indexonlyscan", "bitmapscan"):
        conn.execute(f"SET LOCAL enable_{kind} = {'on' if use_indexes else 'off'}")
    plan = conn.execute(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {statement}").fetchone()["QUERY PLAN"][0]
    read, steps = 0, []

    def walk(node: dict, depth: int) -> None:
        nonlocal read
        loops = node["Actual Loops"]
        if "Relation Name" in node or "Index Name" in node:  # rows taken from a table or an index, also those thrown away again
            read += round((node["Actual Rows"] + node.get("Rows Removed by Filter", 0) + node.get("Rows Removed by Index Recheck", 0)) * loops)
        target = node.get("Index Name") or node.get("Relation Name")
        steps.append({"depth": depth, "step": node["Node Type"] + (f" on {target}" if target else ""), "rows": round(node["Actual Rows"] * loops), "ms": round(node["Actual Total Time"] * loops, 2)})
        for child in node.get("Plans", []):
            walk(child, depth + 1)

    walk(plan["Plan"], 0)
    return {"ms": round(plan["Execution Time"], 2), "pages": plan["Plan"]["Shared Hit Blocks"] + plan["Plan"]["Shared Read Blocks"], "rows_read": read, "rows": round(plan["Plan"]["Actual Rows"]), "steps": steps}


@router.post("/lab/speed/{key}", tags=["Database lab"])
def compare_speed(key: str, user: ItAdmin):
    """EXPLAIN ANALYZE of the slow and the fast version, measured now on the live data. The first run of each only warms the cache."""
    chosen = one_or_404(next((q for q in speed_list(user) if q["id"] == key), None), "This query")
    answer = {}
    for label, use_indexes in (("slow", False), ("fast", True)):
        with database() as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            conn.execute("SET LOCAL statement_timeout = '20s'")
            tries = [explain(conn, chosen[f"{label}_sql"], use_indexes) for _ in range(3)]
        answer[label] = sorted(tries, key=lambda t: t["ms"])[1]
    return answer


@router.post("/lab/transactions/{name}", tags=["Database lab"])
def transactions(name: Literal["deadlock", "lost-update", "non-repeatable-read", "write-skew"], _: ItAdmin, cure: bool = False):
    """Two real sessions in the small database of the lab."""
    return demo("POST", f"/lab/transactions/{name}?cure={str(cure).lower()}", timeout=40)


@router.get("/lab/fragments", tags=["Database lab"])
def fragments(_: ItAdmin):
    """Rows that each hub owns, counted now, and the delay of its copies."""
    def counted(tag: str):
        return lambda conn: {"rows": conn.execute(f"""SELECT (SELECT count(*) FROM shipments_{tag}) AS shipments, (SELECT count(*) FROM dock_reservations_{tag}) AS dock_reservations,
                                                             (SELECT count(*) FROM cargo_manifests_{tag}) AS cargo_manifests""").fetchone(), **hub_state(conn)}
    with ThreadPoolExecutor(3) as together:
        found = {hub["tag"]: together.submit(ask, hub["host"], hub["db"], counted(hub["tag"])) for hub in HUBS}
        return {tag: future.result() for tag, future in found.items()}


@router.post("/lab/sensors", tags=["Database lab"])
def sensors(_: ItAdmin):
    return demo("POST", "/lab/sensors", timeout=40)


RECORDED = ("part3_optimization", "part3_statistics", "part3_rejected_index", "part4_concurrency", "part4_recovery", "part5_joins", "part5_replication", "part5_failover", "part5_partition",
            "part6_mongodb", "drill_1_hub_stopped", "drill_2_network_cut", "drill_3_primary_lost", "drill_4_worker_stopped", "drill_5_database_restored")


@router.get("/lab/recorded", tags=["Database lab"])
def recorded(_: ItAdmin):
    """Results that take too long, or stop too much, to repeat in front of people. Saved by "crlp test"."""
    answer = {}
    for name in RECORDED:
        file = COURSE / "logs" / f"{name}.json"
        if file.exists():
            when = re.search(r"^Run at (.+) UTC$", file.with_suffix(".txt").read_text(encoding="utf-8"), re.MULTILINE)
            answer[name] = {"recorded_at": f"{when.group(1).replace(' ', 'T')}Z" if when else None, "values": json.loads(file.read_text(encoding="utf-8"))}
    return answer


# ------------------------------------------------------------------ demo controls
class Settings(BaseModel):
    autostart: bool
    scenario: Literal["cooling-failure", "normal", "door-open", "late", "duplicate"]
    speed: float = Field(gt=0, le=20)


@router.get("/demo", tags=["Demo"])
def demo_state(_: ItAdmin):
    answer = demo("GET", "/runs", timeout=5)
    with database() as conn:
        answer["open"] = conn.execute("SELECT count(*) AS n FROM (" + OPEN_DEMO + ") d").fetchone()["n"]
        delivered = {row["shipment_id"] for row in conn.execute("SELECT shipment_id FROM shipments WHERE shipment_status = 'DELIVERED' AND shipment_id = ANY(%s)", ([run["shipment_id"] for run in answer["runs"]],))}
    for run in answer["runs"]:
        if run["shipment_id"] in delivered:
            run["state"] = "DONE"
    return answer


@router.put("/demo/settings", tags=["Demo"])
def demo_settings(body: Settings, _: ItAdmin):
    return demo("PUT", "/settings", body.model_dump())


@router.post("/demo/runs/{shipment_id}/continue", tags=["Demo"])
def go_on(shipment_id: int, _: ItAdmin):
    return demo("POST", f"/runs/{shipment_id}/continue")


# Open shipments of a demo: booked through the API (seed rows have no audit line for that), or given to one of our drivers
OPEN_DEMO = """
    SELECT s.shipment_id, s.shipment_status, t.trip_id, t.trip_status,
           EXISTS (SELECT 1 FROM status_audit_log a WHERE a.entity = 'shipment' AND a.entity_id = s.shipment_id AND a.old_status IS NULL) AS booked_here
    FROM shipments s LEFT JOIN driver_trips t ON t.shipment_id = s.shipment_id AND t.trip_status IN ('ASSIGNED', 'READY', 'DRIVING')
    WHERE s.shipment_status NOT IN ('DELIVERED', 'CANCELLED')
      AND (t.trip_id IS NOT NULL OR s.shipment_id IN (SELECT entity_id FROM status_audit_log WHERE entity = 'shipment' AND old_status IS NULL))
"""


@router.post("/demo/quick-start", status_code=201, tags=["Demo"])
def quick_start(user: ItAdmin):
    """The first steps of the story in one click: a vaccine load is booked, gets a truck and a driver, is checked and leaves.

    Every step is the same procedure that the pages of the customer, dispatcher and driver use.
    """
    with database(user) as conn:
        customer = conn.execute("SELECT customer_id FROM app_users WHERE username = 'customer'").fetchone()["customer_id"]
        shipment = conn.execute("CALL sp_customer_book(%s, 1, 2, 'VACCINE', 5000, 4000000)", (customer,)).fetchone()
        truck = conn.execute("""SELECT r.reefer_id FROM reefer_units r WHERE r.health_status = 'AVAILABLE' AND r.home_hub_id = 1 AND r.min_temp_capability_c <= -22 AND r.max_temp_capability_c >= -15
                                  AND r.payload_capacity_kg >= 5000 AND NOT EXISTS (SELECT 1 FROM driver_trips t WHERE t.reefer_id = r.reefer_id AND t.trip_status IN ('ASSIGNED', 'READY', 'DRIVING'))
                                ORDER BY r.payload_capacity_kg, r.reefer_id LIMIT 1""").fetchone()
        driver = conn.execute("""SELECT driver_id FROM drivers d WHERE driver_status = 'ACTIVE' AND NOT EXISTS (SELECT 1 FROM driver_trips t WHERE t.driver_id = d.driver_id AND t.trip_status IN ('ASSIGNED', 'READY', 'DRIVING'))
                                 ORDER BY driver_id = (SELECT driver_id FROM app_users WHERE username = 'driver') DESC, driver_id LIMIT 1""").fetchone()
        if truck is None or driver is None:
            raise HTTPException(409, 'Every driver or suitable truck is busy. Use "Finish demo" first.')
        trip = conn.execute("CALL sp_assign_trip(%s, %s, %s, 'PK-DEMO', 40)", (shipment["p_shipment_id"], truck["reefer_id"], driver["driver_id"])).fetchone()["p_trip_id"]
        conn.execute("CALL sp_check_truck(%s, %s, true, true, true)", (trip, driver["driver_id"]))
        conn.execute("CALL sp_start_trip(%s, %s)", (trip, driver["driver_id"]))
    chosen = demo("GET", "/runs")["settings"]
    demo("POST", "/runs", {"shipment_id": shipment["p_shipment_id"], "scenario": chosen["scenario"], "speed": chosen["speed"]})
    return {"shipment_id": shipment["p_shipment_id"], "tracking_number": shipment["p_tracking_number"]}


@router.post("/demo/finish", tags=["Demo"])
def finish(user: ItAdmin):
    """Ends everything that a demo left open, through the same procedures as on the pages: nothing is deleted."""
    try:
        demo("POST", "/runs/stop")
    except HTTPException as error:
        if error.status_code != 503:  # without the demo service there is nothing to stop
            raise
    who = User(username=user.username, role=user.role)
    done = {"delivered": 0, "cancelled": 0, "bookings": 0, "trucks": 0}
    with database(who) as conn:
        for row in conn.execute(OPEN_DEMO + " ORDER BY s.shipment_id").fetchall():
            if row["trip_id"] and row["trip_status"] != "DRIVING":
                conn.execute("CALL sp_cancel_trip(%s, 'Demo finished')", (row["trip_id"],))
            if row["shipment_status"] != "BOOKED":
                conn.execute("CALL sp_deliver_shipment(%s)", (row["shipment_id"],))
                done["delivered"] += 1
            elif row["booked_here"]:
                conn.execute("CALL sp_cancel_shipment(%s, 'Demo finished')", (row["shipment_id"],))
                done["cancelled"] += 1
        # The seed data has no bookings in the future, so these come from the hub page
        for row in conn.execute("SELECT reservation_id FROM dock_reservations WHERE reservation_status = 'CONFIRMED' AND slot_end_utc > now()").fetchall():
            conn.execute("CALL sp_cancel_dock_slot(%s)", (row["reservation_id"],))
            done["bookings"] += 1
        # Only trucks that went to the workshop since the data was loaded have a line in the audit trail
        for row in conn.execute("""SELECT r.reefer_id FROM reefer_units r WHERE r.health_status = 'MAINTENANCE'
                                   AND EXISTS (SELECT 1 FROM status_audit_log a WHERE a.entity = 'truck' AND a.entity_id = r.reefer_id AND a.new_status = 'MAINTENANCE')""").fetchall():
            conn.execute("CALL sp_return_to_service(%s, 'Checked after the demo', false)", (row["reefer_id"],))
            done["trucks"] += 1
    return done
