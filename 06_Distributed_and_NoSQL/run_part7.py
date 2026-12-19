"""Part 7.1: one shipment through the core database, the hubs and MongoDB.

The test plays the part of the sync worker itself. Everything it adds is removed again.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from common import core, mongo
from harness import Report, wait_until
from hubs import TEST_IDS, fee_at, heal, hub, write_shipment

TRACKING = "TEST-E2E-1"


def clean() -> None:
    with core() as conn:
        row = conn.execute("SELECT shipment_id, reefer_id FROM shipments WHERE tracking_number = %s", (TRACKING,)).fetchone()
        if row:
            for table in ("compliance_breach_alerts", "coldchain_telemetry_logs", "cargo_manifests", "dock_audit_log", "dock_reservations", "shipments"):
                conn.execute(f"DELETE FROM {table} WHERE shipment_id = %s", (row[0],))
            conn.execute("UPDATE reefer_units SET health_status = 'AVAILABLE' WHERE reefer_id = %s", (row[1],))
    with mongo() as client:
        client["crlp_telemetry"]["sensor_logs"].delete_many({"unit_code": TRACKING})


def main() -> bool:
    out = Report("part7_end_to_end", "Part 7.1: one shipment through every system")
    clean()
    heal()
    started = time.perf_counter()

    out.section("1. Core database: book, reserve a dock, dispatch")
    with core() as conn:
        truck = conn.execute("SELECT min(reefer_id) FROM reefer_units WHERE health_status = 'AVAILABLE' AND min_temp_capability_c <= -22 AND payload_capacity_kg >= 15000").fetchone()[0]
        ship = conn.execute("""INSERT INTO shipments (tracking_number, customer_id, origin_hub_id, dest_hub_id, cargo_category, req_min_temp_c, req_max_temp_c, cargo_weight_kg,
            declared_value_pkr, freight_fee_pkr, sla_deadline_utc) VALUES (%s, 1, 1, 2, 'VACCINE', -22, -15, 9500, 4800000, 310000, '2031-06-03') RETURNING shipment_id""", (TRACKING,)).fetchone()[0]
        conn.execute("CALL sp_reserve_dock_slot(1, %s, '2031-06-01 08:00+00', '2031-06-01 10:00+00')", (ship,))
        conn.execute("CALL sp_dispatch_shipment_and_manifest(%s, %s, 'PK-E2E', 160)", (ship, truck))
        risk = conn.execute("SELECT fn_calculate_coldchain_riskscore(%s)", (ship,)).fetchone()[0]
    out(f"Shipment {ship} left with truck {truck}. Risk score {risk}.")

    out.section("2. Hubs: the Karachi copy reaches Lahore")
    with hub("khi", autocommit=True) as khi, hub("lhr", autocommit=True) as lhr:
        write_shipment(khi, "khi", TEST_IDS + 900, 310000, quorum=True)
        delay = wait_until(lambda: fee_at(lhr, "khi", TEST_IDS + 900) == 310000, 10, "Lahore", 0.001)
    out(f"Visible at Lahore {delay:.1f} ms after the quorum commit.")

    out.section("3. MongoDB: three sensor packets arrive")
    now = datetime.now(timezone.utc).replace(microsecond=0)
    with mongo() as client:
        logs = client["crlp_telemetry"]["sensor_logs"]
        for packet, temp, duplicate in ((1, -18.5, False), (1, -18.5, True), (2, -9.2, False)):
            logs.insert_one({"unit_code": TRACKING, "reefer_id": truck, "shipment_id": ship, "hub_id": 1, "cargo_category": "VACCINE", "recorded_at_utc": now + timedelta(minutes=packet),
                             "metrics": {"temp_c": temp, "allowed_min_c": -22, "allowed_max_c": -15, "humidity_pct": 50, "door_open": False},
                             "location": {"type": "Point", "coordinates": [67.0, 24.86]}, "packet_seq_no": packet, "is_duplicate": duplicate})
        breaches = list(logs.find({"shipment_id": ship, "is_duplicate": False, "$expr": {"$gt": ["$metrics.temp_c", "$metrics.allowed_max_c"]}}))
    out.check("One of three packets is a real breach", len(breaches) == 1)

    out.section("4. The breach goes back to the core database")
    with core() as conn:
        for b in breaches:
            conn.execute("""INSERT INTO coldchain_telemetry_logs (reefer_id, shipment_id, hub_id, recorded_at_utc, received_at_utc, temp_c, humidity_pct, latitude, longitude, door_open, packet_seq_no, sensor_payload_json)
                VALUES (%s, %s, 1, %s, now(), %s, 50, 24.86, 67.0, false, %s, '{"source": "sync"}')""", (truck, ship, b["recorded_at_utc"], b["metrics"]["temp_c"], b["packet_seq_no"]))
    with core() as conn:
        status, count, severity = conn.execute("SELECT shipment_status, breach_count, (SELECT string_agg(severity, ',') FROM compliance_breach_alerts a WHERE a.shipment_id = s.shipment_id) FROM shipments s WHERE shipment_id = %s", (ship,)).fetchone()
        after = conn.execute("SELECT fn_calculate_coldchain_riskscore(%s)", (ship,)).fetchone()[0]
        listed = conn.execute("SELECT count(*) FROM vw_highvalue_atrisk_shipments WHERE shipment_id = %s", (ship,)).fetchone()[0]
    out.check("The trigger marked the shipment and raised one alert", (status, count, severity) == ("BREACHED", 1, "CRITICAL"), f"risk score {risk} -> {after}")
    out.check("It appears in the at-risk view", listed == 1)
    out.metrics = {"seconds": round(time.perf_counter() - started, 2), "hub_delay_ms": round(delay, 1), "risk": [risk, after]}
    out(f"\nWhole scenario: {out.metrics['seconds']} s.")
    clean()
    heal()
    return out.close()
