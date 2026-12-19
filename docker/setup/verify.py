"""Checks that every CRLP database holds the expected Seed-9 data.

Counts use "at least" where the running system adds rows of its own.
Nothing is changed: the booking test is rolled back.
"""
from __future__ import annotations

import time

import psycopg

from common import HUBS, core, mongo, pg

SEED_ROWS = {
    "hubs": 3,
    "loading_docks": 150,
    "reefer_units": 3_500,
    "customers": 12_000,
    "shipments": 110_000,
    "dock_reservations": 104_050,
    "cargo_manifests": 90_000,
    "coldchain_telemetry_logs": 320_000,
    "compliance_breach_alerts": 7_871,
    "dock_audit_log": 10_000,
}
FRAGMENTED = ("shipments", "cargo_manifests", "dock_reservations")

failures: list[str] = []


def check(name: str, passed: bool, detail: str) -> None:
    print(f"[{'PASS' if passed else 'FAIL'}] {name}: {detail}")
    if not passed:
        failures.append(name)


def count(conn, source: str) -> int:
    return conn.execute(f"SELECT count(*) FROM {source}").fetchone()[0]


def check_core(conn) -> None:
    counts = {table: count(conn, table) for table in SEED_ROWS}
    for table, rows in counts.items():
        print(f"       {table:<26}{rows:>9,}")
    short = [table for table, expected in SEED_ROWS.items() if counts[table] < expected]
    detail = f"{sum(counts.values()):,} rows (seed data is {sum(SEED_ROWS.values()):,})"
    check("Core row counts", not short, detail + (f", too few in {short}" if short else ""))

    # Limited to the seed rows, so live readings do not change the result
    total, hot, dirty = conn.execute(
        """
        SELECT count(*),
               count(*) FILTER (WHERE reefer_id <= 35),
               count(*) FILTER (WHERE sensor_payload_json ->> 'ingest_state' <> 'CLEAN')
        FROM coldchain_telemetry_logs
        WHERE telemetry_id <= 320000
        """
    ).fetchone()
    check("Skew", 38 <= 100 * hot / total <= 42, f"top 1% of trucks hold {100 * hot / total:.2f}% of readings (target about 40%)")
    check("Messy data", 100 * dirty / total >= 5, f"{100 * dirty / total:.2f}% late, duplicate or out of order (target at least 5%)")

    drifted = conn.execute(
        """
        SELECT count(*)
        FROM shipments s
        LEFT JOIN (SELECT shipment_id, count(*) AS n FROM compliance_breach_alerts GROUP BY shipment_id) a USING (shipment_id)
        WHERE s.breach_count <> coalesce(a.n, 0)
        """
    ).fetchone()[0]
    check("Breach counters", drifted == 0, f"{drifted} shipments disagree with their alerts")


def check_booking_rule(conn) -> None:
    """A half-overlapping active booking must be refused by the database itself."""
    insert = """
        INSERT INTO dock_reservations (dock_id, hub_id, shipment_id, slot_start_utc, slot_end_utc)
        VALUES (1, 1, 1, %s, %s)
    """
    try:
        conn.execute(insert, ("2099-01-01 08:00", "2099-01-01 10:00"))
        conn.execute(insert, ("2099-01-01 10:00", "2099-01-01 12:00"))
        try:
            conn.execute(insert, ("2099-01-01 09:00", "2099-01-01 11:00"))
            check("Double booking", False, "an overlapping slot was accepted")
        except psycopg.errors.ExclusionViolation:
            check("Double booking", True, "back-to-back slots accepted, overlapping slot refused")
    finally:
        conn.rollback()


def check_hubs() -> None:
    totals = dict.fromkeys(FRAGMENTED, 0)
    seen: set[int] = set()
    overlap = rebuilt = 0
    for hub in HUBS:
        tag = hub["tag"]
        with pg(hub["host"], hub["db"]) as conn:
            parts = {table: count(conn, f"{table}_{tag}") for table in FRAGMENTED}
            ids = {row[0] for row in conn.execute(f"SELECT shipment_id FROM shipments_{tag} WHERE shipment_id <= 110000")}
            if tag == "lhr":
                rebuilt = count(conn, "customers_ops JOIN customers_billing_pii USING (customer_id)")
        overlap += len(seen & ids)
        seen |= ids
        for table, rows in parts.items():
            totals[table] += rows
        print(f"       {tag.upper()}: " + ", ".join(f"{table} {rows:,}" for table, rows in parts.items()))
    complete = all(totals[table] >= SEED_ROWS[table] for table in FRAGMENTED) and len(seen) == SEED_ROWS["shipments"]
    check("Hub fragments complete", complete, ", ".join(f"{table} {rows:,}" for table, rows in totals.items()))
    check("Hub fragments disjoint", overlap == 0, f"{overlap} shipments stored at more than one hub")
    check("Customers rebuilt at Lahore", rebuilt >= SEED_ROWS["customers"], f"{rebuilt:,} rows")


def check_links() -> None:
    """Every hub must hold current copies of the other hubs' fragments."""
    sizes = []
    for hub in HUBS:
        with pg(hub["host"], hub["db"]) as conn:
            sizes.append((count(conn, "shipments_all"), count(conn, "dock_reservations_all")))
            working = count(conn, "pg_stat_replication WHERE application_name LIKE 'sub\\_%' AND state = 'streaming' AND sync_state = 'quorum'")
        if working != 2:
            check(f"Links from {hub['tag'].upper()}", False, f"{working} of 2 hubs are connected")
    complete = all(s >= SEED_ROWS["shipments"] and d >= SEED_ROWS["dock_reservations"] for s, d in sizes)
    check("Hub replication", complete, "; ".join(f"{hub['tag'].upper()} sees {s:,} shipments, {d:,} bookings" for hub, (s, d) in zip(HUBS, sizes)))


def check_standby() -> None:
    with pg("pg_khi", "crlp_khi", autocommit=True) as primary, pg("pg_khi_standby", "crlp_khi", autocommit=True) as standby:
        if not standby.execute("SELECT pg_is_in_recovery()").fetchone()[0]:
            check("Karachi standby", False, 'no longer follows the primary; "crlp reset" rebuilds it')
            return
        target = primary.execute("SELECT pg_current_wal_lsn()::text").fetchone()[0]
        deadline = time.monotonic() + 30
        while True:
            caught_up = standby.execute("SELECT pg_last_wal_replay_lsn() >= %s::pg_lsn", (target,)).fetchone()[0]
            if caught_up or time.monotonic() > deadline:
                break
            time.sleep(0.2)
        if caught_up:
            check("Karachi standby", True, f"in sync with the primary, {count(standby, 'shipments_khi'):,} shipments")
        else:
            check("Karachi standby", False, "more than 30 seconds behind the primary")


def check_mongo() -> None:
    with mongo() as client:
        logs = client["crlp_telemetry"]["sensor_logs"]
        docs, indexes = logs.count_documents({}), len(logs.index_information())
    check("MongoDB documents", docs >= 50_000, f"{docs:,} documents, {indexes} indexes")


def main() -> int:
    print("=== CRLP verification ===")
    with core() as conn:
        check_core(conn)
        check_booking_rule(conn)
    check_hubs()
    check_links()
    check_standby()
    check_mongo()
    if failures:
        print(f"=== {len(failures)} CHECK(S) FAILED: {', '.join(failures)} ===")
        return 1
    print("=== ALL CHECKS PASSED ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
