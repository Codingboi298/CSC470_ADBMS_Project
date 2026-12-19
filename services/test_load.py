"""Load test from light traffic up to the 3x peak of the workload table ("crlp test load").

All eight operations run together through the API. The load generator runs on the same
computer as every database, so the rates are what one laptop can do, not a data centre.
"""
from __future__ import annotations

import json
import os
import random
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from common import HUBS, core, mongo, pg
from harness import Report, docker, summary
from pipeline import Api, hubs_equal_core, send, settle, waiting

SECONDS = 30
LEVELS = {"light": ("Light traffic (one tenth of the workload table)", 1 / 10), "half": ("Half of normal traffic", 1 / 6),
          "normal": ("Normal traffic (one third of the workload table)", 1 / 3), "peak": ("3x peak (the workload table)", 1)}
BATCH = 25
PROCESSES = 4
# name: (requests a second at the 3x peak, target in ms). OP3 counts batches of 25 readings.
TARGETS = {"OP1 reserve dock": (120, 80), "OP2 dispatch": (90, 100), "OP3 readings x25": (100, 50), "OP4 free docks": (400, 30), "OP5 compliance record": (80, 150),
           "OP7 cross-hub list": (30, 500), "OP8 dashboard": (5 / 60, 3000)}
BREACHES, BREACH_TARGET = 45, 200
STEADY = 2500  # trucks that send about one reading a second at the peak
TRUCK = 900_000  # ids of the trucks made for this test


class Data:
    """Shipments and trucks made for the test, straight in the database to save time."""

    def __init__(self, conn):
        runs = SECONDS * sum(share for _, share in LEVELS.values()) + 2
        self.cold = int(BREACHES * runs)
        dispatched = self.cold + STEADY + 20  # 20 have a long history
        waiting_ships = int(90 * runs) + 300
        total = dispatched + waiting_ships
        conn.execute("""INSERT INTO reefer_units (reefer_id, unit_code, unit_type, home_hub_id, min_temp_capability_c, max_temp_capability_c, payload_capacity_kg, health_status, last_calibration_date)
                        SELECT %s + n, 'LOAD-' || n, 'REEFER_TRUCK', 1 + n %% 3, -25, 12, 15000, 'AVAILABLE', current_date FROM generate_series(1, %s) n""", (TRUCK, total))
        self.first = conn.execute("SELECT max(shipment_id) + 1 FROM shipments").fetchone()[0]
        conn.execute("SELECT set_config('load.total', %s, true), set_config('load.dispatched', %s, true)", (str(total), str(dispatched)))
        conn.execute(f"""DO $$ DECLARE v_id BIGINT; v_code VARCHAR; v_manifest BIGINT; BEGIN
            FOR n IN 1..current_setting('load.total')::int LOOP
                v_id := NULL;
                CALL sp_create_shipment(1 + n % 12000, 1 + n % 3, 1 + (n + 1) % 3, 'PHARMA', 2, 8, 5000, 2000000, 180000, now() + interval '3 days', v_id, v_code);
                IF n <= current_setting('load.dispatched')::int THEN
                    v_manifest := NULL;
                    CALL sp_dispatch_shipment_and_manifest(v_id, {TRUCK} + n, 'PK-LOAD', 10, v_manifest);
                END IF;
            END LOOP; END $$""")
        conn.commit()
        self.ids = [r[0] for r in conn.execute("SELECT shipment_id FROM shipments WHERE shipment_id >= %s ORDER BY shipment_id", (self.first,))]
        pairs = [(ship, TRUCK + n + 1) for n, ship in enumerate(self.ids)]
        self.breaching, self.steady, self.long = pairs[:self.cold], pairs[self.cold:self.cold + STEADY], pairs[self.cold + STEADY:dispatched]
        self.to_dispatch, self.booked = pairs[dispatched:-300], [p[0] for p in pairs[-300:]]
        self.docks = [r[0] for r in conn.execute("SELECT dock_id FROM hubs, fn_get_compatible_docks(hub_id, 2, 8, '2027-06-01', '2027-12-31', 5000) ORDER BY dock_id")]
        conn.commit()


def reading(ship: int, truck: int, number: int, temp: float, at: datetime) -> dict:
    return {"reefer_id": truck, "shipment_id": ship, "packet_seq_no": number, "recorded_at": at.isoformat(), "temp_c": round(temp, 2), "humidity_pct": 55, "door_open": False,
            "latitude": 25.2, "longitude": 67.4, "diagnostics": {"compressor": "OK"}}


def plan(data: Data, share: float, dice: random.Random, slot_from: int) -> tuple[dict, int]:
    """All requests of one phase, as {operation: [(method, path, body, headers)]}, and the number of breaches."""
    staff, manager = {"Authorization": f"Bearer {Api('dispatcher').token}"}, {"Authorization": f"Bearer {Api('manager').token}"}
    device = {"X-Device-Key": os.environ["DEVICE_KEY"]}
    count = lambda name: max(round(TARGETS[name][0] * share * SECONDS), 1)
    base = datetime(2027, 6, 1, tzinfo=timezone.utc)
    requests: dict[str, list] = {name: [] for name in TARGETS}
    slot = lambda n: {"dock_id": data.docks[n % len(data.docks)], "start": (base + timedelta(hours=n // len(data.docks))).isoformat(), "end": (base + timedelta(hours=n // len(data.docks) + 1)).isoformat()}
    for n in range(count("OP1 reserve dock")):
        wanted = slot_from + (dice.randrange(n) if n and n % 10 == 0 else n)  # every tenth wants a slot that is already taken
        requests["OP1 reserve dock"].append(("POST", f"/shipments/{dice.choice(data.booked)}/dock", slot(wanted), staff))
    for _ in range(count("OP2 dispatch")):
        ship, truck = data.to_dispatch.pop()
        requests["OP2 dispatch"].append(("POST", f"/shipments/{ship}/dispatch", {"reefer_id": truck, "customs_code": "PK-LOAD", "total_packages": 10}, staff))
    batches = count("OP3 readings x25")
    breaches = round(BREACHES * share * SECONDS)
    hot = [data.breaching.pop() for _ in range(breaches)]
    started = datetime.now(timezone.utc)
    for n in range(batches):
        batch = [reading(*dice.choice(data.steady), slot_from * 1000 + n * BATCH + k, dice.gauss(5, 0.2), started + timedelta(milliseconds=n * 1000 * SECONDS / batches + k)) for k in range(BATCH)]
        for k, (ship, truck) in enumerate(hot[n * breaches // batches:(n + 1) * breaches // batches]):
            batch[k] = reading(ship, truck, 1, 11, started)
        requests["OP3 readings x25"].append(("POST", "/telemetry", batch, device))
    for _ in range(count("OP4 free docks")):
        at = base + timedelta(hours=dice.randrange(200))
        requests["OP4 free docks"].append(("GET", f"/shipments/{dice.choice(data.booked)}/docks?hub_id={dice.randint(1, 3)}&start={at:%Y-%m-%dT%H:%M:%SZ}&end={at + timedelta(hours=2):%Y-%m-%dT%H:%M:%SZ}", None, staff))
    requests["OP5 compliance record"] = [("GET", f"/shipments/{dice.choice(data.long)[0]}/record", None, staff) for _ in range(count("OP5 compliance record"))]
    requests["OP7 cross-hub list"] = [("GET", f"/hubs/{dice.choice(('khi', 'lhr', 'isb'))}/shipments?destination={dice.randint(1, 3)}", None, staff) for _ in range(count("OP7 cross-hub list"))]
    requests["OP8 dashboard"] = [("GET", "/reports/telemetry", None, manager) for _ in range(count("OP8 dashboard"))]
    return requests, breaches


def run(requests: dict) -> list:
    """Spreads the requests evenly over the phase and over the load-generating processes."""
    timed = []
    for name, items in requests.items():
        for n, (method, path, body, headers) in enumerate(items):
            timed.append([(n + 0.5) * SECONDS / len(items), name, method, path, json.dumps(body) if body is not None else None, {**headers, "Content-Type": "application/json"}])
    timed.sort(key=lambda r: r[0])
    start = time.monotonic() + 2  # this clock is shared by all processes and stands still while the computer sleeps
    children = [subprocess.Popen([sys.executable, "docker/tests/loadgen.py"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) for _ in range(PROCESSES)]
    for n, child in enumerate(children):
        child.stdin.write(json.dumps({"start": start, "threads": 24, "requests": timed[n::PROCESSES]}))
        child.stdin.close()
    results = []
    for child in children:
        results += json.loads(child.stdout.read())
        child.wait()
    return results


def cpu_seconds() -> dict[str, float]:
    """Processor time each service has used since it started."""
    names = [name for name in docker("ps", "--format", "{{.Names}}").split() if name.startswith("crlp-") and "tests" not in name]
    used = {name[5:-2]: int(docker("exec", name, "cat", "/sys/fs/cgroup/cpu.stat").split()[1]) / 1e6 for name in names}
    return {**used, "load generator": int(Path("/sys/fs/cgroup/cpu.stat").read_text().split()[1]) / 1e6}


def phase(out: Report, data: Data, title: str, share: float, slot_from: int) -> dict:
    out.section(title)
    requests, breaches = plan(data, share, random.Random(9 + slot_from), slot_from)
    with core() as conn:
        last_alert = conn.execute("SELECT max(alert_id) FROM compliance_breach_alerts").fetchone()[0]
    before, started = cpu_seconds(), time.monotonic()
    results = run(requests)
    backlog = waiting()
    after, lasted = cpu_seconds(), time.monotonic() - started
    cores = {name: round((after[name] - before[name]) / lasted, 2) for name in after}
    caught_up = settle(600) / 1000
    rows, figures = [], {}
    for name, (peak, target) in TARGETS.items():
        mine = [r for r in results if r[0] == name]
        good = [r for r in mine if isinstance(r[1], int) and (r[1] < 400 or (r[1] == 409 and name.startswith("OP1")))]
        times = summary([(done - planned) * 1000 for _, _, planned, done in mine])
        rate = len(good) / max(SECONDS, max(done for *_, done in mine))
        figures[name] = {"asked_per_s": round(peak * share, 2), "reached_per_s": round(rate, 2), "median_ms": times["median"], "p95_ms": times["p95"], "target_ms": target, "errors": len(mine) - len(good)}
        rows.append([name, f"{peak * share:.1f}", f"{rate:.1f}", f"{times['median']:.0f}", f"{times['p95']:.0f}", target, "yes" if times["p95"] < target else "NO", len(mine) - len(good)])
    with core() as conn:
        delays = [float(r[0]) for r in conn.execute("""
            SELECT extract(epoch FROM a.detected_at_utc - t.received_at_utc) * 1000 FROM compliance_breach_alerts a JOIN coldchain_telemetry_logs t USING (telemetry_id)
            WHERE a.alert_id > %s""", (last_alert,))]
    times = summary(delays)
    figures["OP6 breach alert"] = {"asked_per_s": BREACHES * share, "reached_per_s": round(len(delays) / SECONDS, 2), "median_ms": times["median"], "p95_ms": times["p95"], "target_ms": BREACH_TARGET, "errors": breaches - len(delays)}
    rows.append(["OP6 breach alert", f"{BREACHES * share:.1f}", f"{len(delays) / SECONDS:.1f}", f"{times['median']:.0f}", f"{times['p95']:.0f}", BREACH_TARGET, "yes" if times["p95"] < BREACH_TARGET else "NO", breaches - len(delays)])
    out.table(["Operation", "Asked/s", "Reached/s", "Median ms", "95% ms", "Target ms", "Met", "Errors"], sorted(rows))
    bad = Counter((r[0], r[1]) for r in results if not (isinstance(r[1], int) and r[1] < 400) and not (r[0].startswith("OP1") and r[1] == 409))
    if bad:
        out(f"Errors: {dict(bad)}")
    taken = sum(r[0].startswith("OP1") and r[1] == 409 for r in results)
    out(f"Readings: {BATCH * figures['OP3 readings x25']['reached_per_s']:,.0f} a second. Dock slots refused because they were taken: {taken}.")
    out(f"At the end {backlog[0]:,} readings and {backlog[1]:,} hub changes were waiting. The worker finished them in {caught_up:.1f} s.")
    out(f"Processor cores used: {', '.join(f'{name} {used:.2f}' for name, used in sorted(cores.items(), key=lambda c: -c[1]))}. Total {sum(cores.values()):.1f} of {os.cpu_count()}.")
    figures["cores_used"] = cores
    figures["after"] = {"waiting_readings": backlog[0], "waiting_hub_changes": backlog[1], "caught_up_s": round(caught_up, 1)}
    figures["accepted_readings"] = BATCH * sum(r[0].startswith("OP3") and r[1] == 202 for r in results)
    figures["unanswered_readings"] = BATCH * sum(r[0].startswith("OP3") and not isinstance(r[1], int) for r in results)
    figures["unanswered_bookings"] = sum(r[0].startswith("OP1") and not isinstance(r[1], int) for r in results)
    figures["booked"] = sum(r[0].startswith("OP1") and r[1] == 201 for r in results)
    return figures


def clean(data: Data | None) -> None:
    with core() as conn:
        first = data.first if data else 2 ** 62
        conn.execute("SET LOCAL session_replication_role = replica")  # no triggers and key checks: everything that refers to these rows goes too
        conn.execute("DELETE FROM outbox_events WHERE (payload ->> 'shipment_id')::bigint >= %s", (first,))
        for table in ("rescue_actions", "early_warnings", "compliance_breach_alerts", "coldchain_telemetry_logs", "cargo_manifests", "dock_audit_log", "dock_reservations", "status_audit_log", "shipments"):
            conn.execute(f"DELETE FROM {table} WHERE shipment_id >= %s", (first,))
        conn.execute("DELETE FROM status_audit_log WHERE entity = 'truck' AND entity_id > %s", (TRUCK,))
        conn.execute("DELETE FROM reefer_units WHERE reefer_id > %s", (TRUCK,))
    for hub in HUBS:
        with pg(hub["host"], hub["db"]) as node:
            for table in ("cargo_manifests", "dock_reservations", "shipments"):
                node.execute(f"DELETE FROM {table}_{hub['tag']} WHERE shipment_id >= %s", (first,))
    with mongo() as client:
        client["crlp_telemetry"]["sensor_logs"].delete_many({"reefer_id": {"$gt": TRUCK}})
    with core(autocommit=True) as conn:
        conn.execute("VACUUM ANALYZE")


def main() -> bool:
    out = Report("load", "Load test: from light traffic to the 3x peak")
    data = None
    try:
        with core() as conn:
            data = Data(conn)
        now = datetime.now(timezone.utc)
        for ship, truck in data.long:
            send([reading(ship, truck, n, 5, now - timedelta(minutes=n)) for n in range(300)])
        settle(600)
        with core(autocommit=True) as conn:
            conn.execute("ANALYZE")
        out(f"{len(data.ids):,} shipments and trucks were made for the test. Each phase lasts {SECONDS} s, with {os.cpu_count()} processor cores shared by everything.")
        out("Times run from the moment a request was due, so queueing counts. OP6 runs from the arrival of a reading to its alert.")
        levels = {name: phase(out, data, title, share, n * 2000) for n, (name, (title, share)) in enumerate(LEVELS.items())}
        out.metrics = {"seconds": SECONDS, "cores": os.cpu_count(), **levels}

        total = lambda figure: sum(level[figure] for level in levels.values())
        out.section("How much does this computer carry within the targets?")
        for name, level in levels.items():
            slow = [k for k in level if k.startswith("OP") and level[k]["p95_ms"] >= level[k]["target_ms"]]
            rate = sum(level[k]["reached_per_s"] for k in level if k.startswith("OP") and not k.startswith("OP6"))
            out(f"{LEVELS[name][0]}: {rate:.0f} requests a second, " + (f"{len(slow)} of 8 targets missed" if slow else "all 8 targets met") + (f" ({', '.join(k.split()[0] for k in sorted(slow))})" if slow else ""))

        out.section("Was anything lost or double-booked?")
        normal = levels["normal"]
        ops = [k for k in normal if k.startswith("OP")]
        out.check("No request failed, even at the peak", not any(level[k]["errors"] for level in levels.values() for k in ops))
        out.check("Normal traffic: at least 90% of the requested rate was reached", all(normal[k]["reached_per_s"] >= 0.9 * normal[k]["asked_per_s"] for k in ops if normal[k]["asked_per_s"] > 1))
        with core() as conn:
            overlaps = conn.execute("""SELECT count(*) FROM dock_reservations a JOIN dock_reservations b ON a.dock_id = b.dock_id AND a.reservation_id < b.reservation_id
                AND tstzrange(a.slot_start_utc, a.slot_end_utc) && tstzrange(b.slot_start_utc, b.slot_end_utc) WHERE a.shipment_id >= %s AND b.shipment_id >= %s""", (data.first, data.first)).fetchone()[0]
            booked = conn.execute("SELECT count(*) FROM dock_reservations WHERE shipment_id >= %s", (data.first,)).fetchone()[0]
        out.check("No dock slot was booked twice, and every confirmed booking exists", overlaps == 0 and 0 <= booked - total("booked") <= total("unanswered_bookings"), f"{booked:,} bookings")
        with mongo() as client:
            stored = client["crlp_telemetry"]["sensor_logs"].count_documents({"reefer_id": {"$gt": TRUCK}}) - 300 * len(data.long)
        out.check("Every accepted reading is stored", 0 <= stored - total("accepted_readings") <= total("unanswered_readings"), f"{stored:,} readings")
        equal, detail = hubs_equal_core()
        out.check("Every hub equals the core database", equal, detail)
        out("Memory after the test:")
        for line in sorted(docker("stats", "--no-stream", "--format", "{{.Name}} {{.MemUsage}}").splitlines()):
            if line.startswith("crlp-") and "tests" not in line:
                out(f"  {line}")
    finally:
        settle(600)
        clean(data)
    return out.close()
