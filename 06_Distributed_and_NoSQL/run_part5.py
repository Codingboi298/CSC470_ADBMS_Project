"""Part 5: fragments, replication, joins across hubs, two-phase commit, partition and failover.

Runs against the live hubs. Test rows have ids from 900,000,000 and are removed again.
The failure tests kill containers and cut networks, then repair everything.
"""
from __future__ import annotations

import io
import os
import statistics
import threading
import time
from pathlib import Path

from psycopg import errors

from common import core
from harness import Report, docker, drop_lab, lab, make_lab, summary, wait_until
from hubs import (BY_TAG, PEERS, SHIPMENT, STANDBY, TEST_IDS, cut, fee_at, heal, hub, links_up, reconnect,
                  standby, standby_up, start, stop, write_shipment)

SEED_LIMIT = {"shipments": 110_000, "cargo_manifests": 90_000, "dock_reservations": 104_050}
KEYS = {"shipments": "shipment_id", "cargo_manifests": "manifest_id", "dock_reservations": "reservation_id"}


def fragments() -> bool:
    """Part 5.1."""
    out = Report("part5_fragments", "Part 5.1: fragmentation and allocation")
    rows = []
    with core() as conn:
        for table, limit in SEED_LIMIT.items():
            key = KEYS[table]
            # Only columns that never change after loading, so live work cannot disturb the comparison
            fixed = {"shipments": "shipment_id, tracking_number, customer_id, origin_hub_id, dest_hub_id, declared_value_pkr",
                     "cargo_manifests": "manifest_id, shipment_id, customs_code, total_packages, billing_amount_pkr",
                     "dock_reservations": "reservation_id, dock_id, hub_id, shipment_id, slot_start_utc, slot_end_utc"}[table]
            query = f"SELECT {key}, md5(ROW({fixed})::text) FROM {{}} WHERE {key} <= {limit}"
            whole = dict(conn.execute(query.format(table)).fetchall())
            parts = {}
            for tag in BY_TAG:
                with hub(tag) as node:
                    parts[tag] = dict(node.execute(query.format(f"{table}_{tag}")).fetchall())
            union = {k: v for part in parts.values() for k, v in part.items()}
            out.check(f"{table}: complete", union.keys() == whole.keys(), f"{len(union):,} of {len(whole):,} keys")
            out.check(f"{table}: disjoint", sum(map(len, parts.values())) == len(union), "no key is in two fragments")
            out.check(f"{table}: reconstruction", union == whole, "the union equals the original rows")
            rows.append([table, *(f"{len(parts[tag]):,}" for tag in BY_TAG), f"{len(whole):,}"])
            out.metrics[table] = {tag: len(parts[tag]) for tag in BY_TAG}
        original = conn.execute("SELECT customer_id, company_name, customer_tier, primary_hub_id, tax_ntn, credit_limit_pkr, contact_email FROM customers WHERE customer_id <= 12000 ORDER BY 1").fetchall()
    with hub("lhr") as node:
        rebuilt = node.execute("SELECT customer_id, company_name, customer_tier, primary_hub_id, tax_ntn, credit_limit_pkr, contact_email FROM customers_ops JOIN customers_billing_pii USING (customer_id) ORDER BY 1").fetchall()
    out.check("customers: vertical fragments joined again", rebuilt == original, f"{len(rebuilt):,} rows")
    for tag in ("khi", "isb"):
        with hub(tag) as node:
            hidden = node.execute("SELECT to_regclass('customers_billing_pii') IS NULL").fetchone()[0]
        out.check(f"Billing data is not stored at {tag.upper()}", hidden)
    out("")
    out.table(["Fragment rows", "KHI", "LHR", "ISB", "Total"], rows)

    out.section("Localization: a query for Karachi reads only the Karachi fragment")
    with hub("khi") as node:
        plan = "\n".join(r[0] for r in node.execute("EXPLAIN SELECT count(*) FROM shipments_all WHERE origin_hub_id = 1 AND shipment_status = 'BREACHED'"))
    out(plan)
    out.check("The other two fragments are skipped", "shipments_khi" in plan and "shipments_lhr" not in plan and "shipments_isb" not in plan)
    return out.close()


def replication() -> bool:
    """Part 5.2."""
    out = Report("part5_replication", "Part 5.2: replication and quorum, N = 3 copies, W = 2, R = 2")
    with hub("khi", autocommit=True) as khi, hub("lhr", autocommit=True) as lhr, hub("isb", autocommit=True) as isb, standby(autocommit=True) as copy:
        out.section("Delay until a Karachi write is visible elsewhere (100 writes each)")
        rows = []
        for name, reader in (("Lahore", lhr), ("Islamabad", isb), ("Karachi standby", copy)):
            delays = []
            for n in range(100):
                shipment_id = TEST_IDS + n
                write_shipment(khi, "khi", shipment_id, fee=n + 1)
                delays.append(wait_until(lambda: fee_at(reader, "khi", shipment_id) == n + 1, 10, "the copy", 0.0005))
            s = summary(delays)
            rows.append([name, s["median"], s["p95"], s["max"]])
            out.metrics[f"lag_{name.lower().replace(' ', '_')}"] = s
            khi.execute("DELETE FROM shipments_khi WHERE shipment_id >= %s", (TEST_IDS,))
            wait_until(lambda: fee_at(reader, "khi", TEST_IDS + 99) is None, 10, "the delete")
        out.table(["Copy", "Median ms", "95% ms", "Max ms"], rows)
        out.check("Delay stays below one second", max(r[3] for r in rows) < 1000)

        out.section("Cost of the quorum (200 writes each, alternating)")
        times = {"local only": [], "quorum W = 2": []}
        for n in range(200):
            times["local only"].append(write_shipment(khi, "khi", TEST_IDS + 1, n + 1))
            times["quorum W = 2"].append(write_shipment(khi, "khi", TEST_IDS + 1, n + 2, quorum=True))
        out.table(["Commit", "Median ms", "95% ms"], [[k, summary(v)["median"], summary(v)["p95"]] for k, v in times.items()])
        out.metrics["commit_ms"] = {k: summary(v) for k, v in times.items()}

        out.section("Why R = 2 always finds the newest version")
        misses = {"R = 1, Lahore only": 0, "R = 2, newest of Lahore and Islamabad": 0}
        for n in range(300):
            version = 10_000 + n
            write_shipment(khi, "khi", TEST_IDS + 2, 500 + n, version, quorum=True)
            answers = [node.execute("SELECT source_version FROM shipments_khi WHERE shipment_id = %s", (TEST_IDS + 2,)).fetchone() for node in (lhr, isb)]
            versions = [a[0] if a else 0 for a in answers]
            misses["R = 1, Lahore only"] += versions[0] < version
            misses["R = 2, newest of Lahore and Islamabad"] += max(versions) < version
        for label, missed in misses.items():
            out(f"{label}: {missed} of 300 reads were old")
        out.metrics["old_reads_of_300"] = misses
        out.check("R + W = 4 > N = 3: no R = 2 read was old", misses["R = 2, newest of Lahore and Islamabad"] == 0)

        out.section("Quorum with failures")
        stop("isb")
        one_down = [write_shipment(khi, "khi", TEST_IDS + 3, n + 1, quorum=True) for n in range(20)]
        out.check("One hub down: quorum writes continue", len(one_down) == 20, f"median {statistics.median(one_down):.1f} ms")
        out.metrics["quorum_one_hub_down_ms"] = round(statistics.median(one_down), 2)
    start("isb")
    heal()
    return out.close()


# ------------------------------------------------------------------------- 5.3
LINK_MBPS, LINK_RTT_S = 100, 0.045
WANTED = "m.shipment_id, m.customs_code, m.billing_amount_pkr, m.payment_status"
BOOKINGS = """SELECT reservation_id, dock_id, shipment_id, slot_start_utc FROM dock_reservations_lhr
              WHERE slot_start_utc >= '2025-10-01T00:00:00Z' AND slot_start_utc < '2025-11-01T00:00:00Z' AND reservation_id <= 104050"""


class Wire:
    """Moves query results between hubs and counts bytes and round trips."""

    def __init__(self):
        self.bytes, self.trips, self.rows = 0, 0, 0

    def send(self, source, query: str, target, table: str, columns: str) -> None:
        buffer = io.BytesIO()
        with source.cursor().copy(f"COPY ({query}) TO STDOUT") as copy:
            for data in copy:
                buffer.write(data)
        data = buffer.getvalue()
        target.execute(f"CREATE TEMP TABLE IF NOT EXISTS {table} ({columns})")
        with target.cursor().copy(f"COPY {table} FROM STDIN") as copy:
            copy.write(data)
        self.bytes += len(data)
        self.rows += data.count(b"\n")
        self.trips += 1


RESULT = "SELECT count(*), sum(billing_amount_pkr), md5(string_agg(reservation_id || ':' || customs_code, ',' ORDER BY reservation_id)) FROM {}"


def ship_whole(wire: Wire, nodes: dict) -> tuple:
    lhr = nodes["lhr"]
    for tag in PEERS["lhr"]:
        wire.send(nodes[tag], f"SELECT m.* FROM cargo_manifests_{tag} m WHERE manifest_id <= 90000", lhr, "got_manifests",
                  "manifest_id bigint, shipment_id bigint, customs_code text, total_packages int, gross_weight_kg numeric, billing_amount_pkr numeric, payment_status text, issued_at timestamptz")
    return lhr.execute(RESULT.format(f"""(
        SELECT b.*, m.customs_code, m.billing_amount_pkr FROM ({BOOKINGS}) b
        JOIN (SELECT shipment_id, customs_code, billing_amount_pkr FROM got_manifests UNION ALL SELECT shipment_id, customs_code, billing_amount_pkr FROM cargo_manifests_lhr) m USING (shipment_id)) j""")).fetchone()


def semijoin(wire: Wire, nodes: dict) -> tuple:
    lhr = nodes["lhr"]
    for tag in PEERS["lhr"]:
        wire.send(lhr, f"SELECT DISTINCT shipment_id FROM ({BOOKINGS}) b", nodes[tag], "wanted", "shipment_id bigint")
        wire.send(nodes[tag], f"SELECT {WANTED} FROM cargo_manifests_{tag} m JOIN wanted USING (shipment_id)", lhr, "got_matches",
                  "shipment_id bigint, customs_code text, billing_amount_pkr numeric, payment_status text")
    return lhr.execute(RESULT.format(f"""(
        SELECT b.*, m.customs_code, m.billing_amount_pkr FROM ({BOOKINGS}) b
        JOIN (SELECT shipment_id, customs_code, billing_amount_pkr FROM got_matches UNION ALL SELECT shipment_id, customs_code, billing_amount_pkr FROM cargo_manifests_lhr) m USING (shipment_id)) j""")).fetchone()


def fragment_and_replicate(wire: Wire, nodes: dict) -> tuple:
    lhr = nodes["lhr"]
    columns = "reservation_id bigint, dock_id int, shipment_id bigint, slot_start_utc timestamptz"
    lhr.execute(f"CREATE TEMP TABLE joined AS SELECT b.*, m.customs_code, m.billing_amount_pkr, m.payment_status FROM ({BOOKINGS}) b JOIN cargo_manifests_lhr m USING (shipment_id)")
    for tag in PEERS["lhr"]:
        wire.send(lhr, BOOKINGS, nodes[tag], "bookings_copy", columns)
        wire.send(nodes[tag], f"SELECT b.*, m.customs_code, m.billing_amount_pkr, m.payment_status FROM bookings_copy b JOIN cargo_manifests_{tag} m USING (shipment_id)",
                  lhr, "joined", columns)
    return lhr.execute(RESULT.format("joined")).fetchone()


def joins() -> bool:
    """Part 5.3."""
    out = Report("part5_joins", "Part 5.3: joining across hubs")
    out("Question asked at Lahore: the bills of all shipments that used a Lahore dock in October 2025.")
    out("Bookings are stored at Lahore. Each bill is stored only at the hub where the shipment started.")
    rows, answers = [], {}
    for name, strategy in (("Ship whole", ship_whole), ("Semijoin", semijoin), ("Fragment and replicate", fragment_and_replicate)):
        times = []
        for _ in range(7):
            nodes = {tag: hub(tag) for tag in BY_TAG}
            wire = Wire()
            started = time.perf_counter()
            answers[name] = strategy(wire, nodes)
            times.append((time.perf_counter() - started) * 1000)
            for conn in nodes.values():
                conn.rollback()
                conn.close()
        ms = statistics.median(times)
        # Both remote hubs can work at the same time, so messages in the same step share one round trip
        steps = wire.trips // 2
        modelled = ms + (wire.bytes * 8 / (LINK_MBPS * 1e6) + steps * LINK_RTT_S) * 1000
        rows.append([name, f"{wire.rows:,}", f"{wire.bytes:,}", steps, f"{ms:.0f}", f"{modelled:.0f}"])
        out.metrics[name] = {"rows_sent": wire.rows, "bytes": wire.bytes, "steps": steps, "measured_ms": round(ms, 1), "modelled_wan_ms": round(modelled)}
    out("")
    out.table(["Strategy", "Rows sent", "Bytes sent", "Steps", "Measured ms", "Modelled ms"], rows)
    out(f"Measured: median of 7 runs on one machine. Modelled: the measured time plus a {LINK_MBPS} Mbps line with {LINK_RTT_S * 1000:.0f} ms round trip between cities.")
    out.check("All strategies give the same answer", len(set(answers.values())) == 1, f"{answers['Semijoin'][0]} bills, {answers['Semijoin'][1]:,.0f} PKR")
    least = min(out.metrics, key=lambda k: out.metrics[k]["bytes"])
    out.check("The semijoin sends the least", least == "Semijoin", f"{out.metrics['Ship whole']['bytes'] / out.metrics['Semijoin']['bytes']:.0f}x less than shipping whole fragments")

    out.section("The same filter pushed to the remote hub by the foreign data wrapper")
    with hub("lhr") as conn:
        plan = "\n".join(r[0] for r in conn.execute("""
            EXPLAIN (ANALYZE, VERBOSE, COSTS OFF, TIMING OFF) SELECT s.shipment_id, m.billing_amount_pkr
            FROM remote_khi.shipments_khi s JOIN remote_khi.cargo_manifests_khi m USING (shipment_id)
            WHERE s.shipment_status = 'BREACHED' AND s.declared_value_pkr > 4500000"""))
    out(plan)
    out.check("The whole join runs at Karachi", "Relations: (remote_khi.shipments_khi" in plan)
    return out.close()


# ------------------------------------------------------------------------- 5.4
def two_phase_commit() -> bool:
    out = Report("part5_2pc", "Part 5.4: two-phase commit between Karachi and Lahore")
    out("One change spans two hubs: a Karachi shipment is stored at Karachi and its dock booking at Lahore.")
    make_lab()
    with lab(autocommit=True) as log:  # the coordinator's own durable decisions
        log.execute("CREATE TABLE coordinator_log (gid TEXT PRIMARY KEY, decision TEXT NOT NULL, at TIMESTAMPTZ DEFAULT clock_timestamp())")

        def prepare(gid: str, shipment_id: int, end: str) -> dict[str, str]:
            votes = {}
            for tag in ("khi", "lhr"):
                with hub(tag, autocommit=True) as conn:
                    conn.execute("BEGIN")
                    try:
                        if tag == "khi":
                            conn.execute(SHIPMENT.format(tag="khi"), {"id": shipment_id, "hub": 1, "dest": 2, "fee": 100, "version": 1})
                        else:
                            conn.execute("INSERT INTO dock_reservations_lhr VALUES (%s, 51, 2, %s, '2031-03-01 08:00+00', %s, 'CONFIRMED', now(), 1)", (shipment_id, shipment_id, end))
                        conn.execute(f"PREPARE TRANSACTION '{gid}-{tag}'")
                        votes[tag] = "yes"
                    except errors.CheckViolation as error:
                        conn.execute("ROLLBACK")
                        votes[tag] = f"no ({error.diag.constraint_name})"
            return votes

        def finish(tag: str, gid: str, decision: str) -> None:
            with hub(tag, autocommit=True) as conn:
                conn.execute(f"{decision} PREPARED '{gid}-{tag}'")

        def stored(shipment_id: int) -> tuple[int, int]:
            with hub("khi") as a, hub("lhr") as b:
                return (a.execute("SELECT count(*) FROM shipments_khi WHERE shipment_id = %s", (shipment_id,)).fetchone()[0],
                        b.execute("SELECT count(*) FROM dock_reservations_lhr WHERE reservation_id = %s", (shipment_id,)).fetchone()[0])

        def decide(gid: str, decision: str) -> None:
            log.execute("INSERT INTO coordinator_log (gid, decision) VALUES (%s, %s)", (gid, decision))
            out(f"  coordinator logs {decision} for {gid}")

        ship = TEST_IDS + 100
        out.section("Case 1: both vote yes")
        started = time.perf_counter()
        votes = prepare("crlp-1", ship, "2031-03-01 10:00+00")
        out(f"  votes: {votes}")
        decide("crlp-1", "COMMIT")
        for tag in ("khi", "lhr"):
            finish(tag, "crlp-1", "COMMIT")
        out.metrics["commit_ms"] = round((time.perf_counter() - started) * 1000, 1)
        out.check("Both hubs stored the change", stored(ship) == (1, 1), f"{out.metrics['commit_ms']} ms in total")

        out.section("Case 2: Lahore votes no, because the slot ends before it starts")
        votes = prepare("crlp-2", ship + 1, "2031-03-01 07:00+00")
        out(f"  votes: {votes}")
        decide("crlp-2", "ROLLBACK")
        finish("khi", "crlp-2", "ROLLBACK")
        out.check("Neither hub stored the change", stored(ship + 1) == (0, 0))

        out.section("Case 3: Lahore loses power after voting yes")
        votes = prepare("crlp-3", ship + 2, "2031-03-01 10:00+00")
        out(f"  votes: {votes}")
        decide("crlp-3", "COMMIT")
        stop("lhr")
        out("  pg_lhr was killed before it heard the decision")
        finish("khi", "crlp-3", "COMMIT")
        out("  Karachi committed")
        down = time.perf_counter()
        start("lhr")
        wait_until(lambda: hub("lhr").close() is None, 60, "Lahore to restart", 0.1)
        out(f"  Lahore is back after {(time.perf_counter() - down):.1f} s")
        with hub("lhr", autocommit=True) as conn:
            doubt = conn.execute("SELECT gid, prepared FROM pg_prepared_xacts WHERE gid LIKE 'crlp-%%'").fetchall()
            for gid, prepared in doubt:
                out(f"  in doubt at Lahore: {gid}, prepared {prepared:%H:%M:%S}")
            conn.execute("SET lock_timeout = '500ms'")
            try:
                conn.execute("INSERT INTO dock_reservations_lhr VALUES (%s, 51, 2, 1, '2031-03-01 08:00+00', '2031-03-01 10:00+00', 'CONFIRMED', now(), 1)", (ship + 2,))
                blocked = False
            except errors.LockNotAvailable:
                blocked = True
        out.check("The prepared change survived the crash", [g for g, _ in doubt] == ["crlp-3-lhr"])
        out.check("It still holds its locks", blocked, "another session that needs the same row waits")
        out.check("The change is half visible until it is resolved", stored(ship + 2) == (1, 0))
        decision = log.execute("SELECT decision FROM coordinator_log WHERE gid = 'crlp-3'").fetchone()[0]
        finish("lhr", "crlp-3", decision)
        out(f"  recovery asks the coordinator's log, finds {decision} and applies it")
        out.check("Both hubs agree again", stored(ship + 2) == (1, 1))

        out.section("Case 4: the coordinator dies before it decides")
        votes = prepare("crlp-4", ship + 3, "2031-03-01 10:00+00")
        out(f"  votes: {votes}; no decision was logged")
        with hub("khi") as a, hub("lhr") as b:
            waiting = sum(c.execute("SELECT count(*) FROM pg_prepared_xacts WHERE gid LIKE 'crlp-4%%'").fetchone()[0] for c in (a, b))
        out.check("Both hubs are blocked and cannot decide alone", waiting == 2)
        assert log.execute("SELECT 1 FROM coordinator_log WHERE gid = 'crlp-4'").fetchone() is None
        for tag in ("khi", "lhr"):
            finish(tag, "crlp-4", "ROLLBACK")
        out("  no decision in the log means abort (presumed abort), so the restarted coordinator rolls both back")
        out.check("Neither hub stored the change", stored(ship + 3) == (0, 0))
    drop_lab()
    heal()
    return out.close()


# ------------------------------------------------------------------------- 5.5
def partition() -> bool:
    out = Report("part5_partition", "Part 5.5: network partition between the hubs")
    ship = TEST_IDS + 200
    with hub("khi", autocommit=True) as khi:
        write_shipment(khi, "khi", ship, 1000, 1, quorum=True)
        with hub("lhr") as lhr:
            wait_until(lambda: fee_at(lhr, "khi", ship) == 1000, 10, "the first copy")
    stop("isb")
    cut("khi", "lhr")
    out("Islamabad was killed and the Karachi-Lahore link was cut. Every node still answers its own users.")
    with hub("khi", autocommit=True) as khi, hub("lhr", autocommit=True) as lhr:
        local_ms = write_shipment(khi, "khi", ship, 2000, 2)
        lahore_ms = write_shipment(lhr, "lhr", ship + 1, 500, 1)
        out.section("Availability first (local commit)")
        out(f"Karachi changed the fee to 2,000 in {local_ms:.1f} ms. Lahore stored a shipment of its own in {lahore_ms:.1f} ms.")
        time.sleep(2)
        old = fee_at(lhr, "khi", ship)
        out.check("Both sides keep working, but Lahore reads old data", old == 1000, f"Karachi has 2,000, Lahore shows {old:,}")

        out.section("Consistency first (quorum commit)")
        result = {}

        def quorum_write() -> None:
            with hub("khi", autocommit=True) as conn:
                result["ms"] = write_shipment(conn, "khi", ship + 2, 3000, 1, quorum=True)

        thread = threading.Thread(target=quorum_write)
        thread.start()
        time.sleep(8)
        state = khi.execute("SELECT wait_event FROM pg_stat_activity WHERE wait_event = 'SyncRep'").fetchone()
        out.check("The quorum write waits, because only 1 of 3 copies can be reached", thread.is_alive() and state is not None, "still waiting after 8 s (wait event SyncRep)")
        visible = fee_at(khi, "khi", ship + 2)
        out(f"Until it is confirmed, other sessions do not see the row (read returned {visible}).")

        out.section("Healing")
        healed = time.perf_counter()
        reconnect("khi", "lhr")
        wait_until(lambda: fee_at(lhr, "khi", ship) == 2000, 60, "Lahore to catch up", 0.01)
        catch_up = time.perf_counter() - healed
        thread.join(30)
        wait_until(lambda: fee_at(khi, "lhr", ship + 1) == 500, 60, "Karachi to catch up", 0.01)
        both = time.perf_counter() - healed
        out(f"Lahore showed the new fee {catch_up:.1f} s after the link came back. Both directions were equal after {both:.1f} s.")
        out.check("The waiting quorum write completed by itself", "ms" in result, f"it waited {result.get('ms', 0) / 1000:.1f} s in total")
        out.check("No write was lost", (fee_at(lhr, "khi", ship), fee_at(lhr, "khi", ship + 2), fee_at(khi, "lhr", ship + 1)) == (2000, 3000, 500))
        out.metrics = {"local_write_ms": round(local_ms, 1), "catch_up_s": round(catch_up, 1), "both_s": round(both, 1), "quorum_wait_s": round(result.get("ms", 0) / 1000, 1)}
    started = time.perf_counter()
    start("isb")
    wait_until(lambda: links_up("khi"), 90, "Islamabad to reconnect", 0.1)
    with hub("isb", autocommit=True) as isb:
        wait_until(lambda: fee_at(isb, "khi", ship) == 2000, 60, "Islamabad to catch up", 0.01)
    out.metrics["killed_hub_back_s"] = round(time.perf_counter() - started, 1)
    out.check("The killed hub caught up after its restart", True, f"{out.metrics['killed_hub_back_s']} s")
    heal()
    out.section("Design choice (PACELC)")
    out("Hub copies are for reading, so during a partition they stay available and may be old (PA). Without a partition")
    out("local commits answer faster than quorum commits (EL). Bookings are made only in the core database, which refuses")
    out("conflicts in one place, so an old copy can never cause a double booking.")
    return out.close()


# ------------------------------------------------------------------------- 5.6
def failover() -> bool:
    out = Report("part5_failover", "Part 5.6: the Karachi node dies and its standby takes over")
    wait_until(standby_up, 60, "the standby")
    acknowledged, stopped = [], threading.Event()

    def keep_writing() -> None:
        try:
            with hub("khi", autocommit=True) as conn:
                for n in range(100_000):
                    write_shipment(conn, "khi", TEST_IDS + 300 + n, n + 1)
                    acknowledged.append(TEST_IDS + 300 + n)
                    time.sleep(0.005)
        except Exception:
            stopped.set()

    writer = threading.Thread(target=keep_writing, daemon=True)
    writer.start()
    time.sleep(2.5)
    with hub("khi", autocommit=True) as conn:
        # The hard case for pg_rewind: the last common checkpoint is in an older log file
        conn.execute("SELECT pg_switch_wal()")
    time.sleep(0.5)
    killed = time.perf_counter()
    stop("khi")
    stopped.wait(30)
    out(f"Karachi was killed under load, after {len(acknowledged)} confirmed writes.")

    def primary_answers() -> bool:
        try:
            hub("khi").close()
            return True
        except Exception:
            return False

    failures = 0
    while failures < 3:  # three failed checks, half a second apart, before acting
        failures = 0 if primary_answers() else failures + 1
        time.sleep(0.5)
    detected = time.perf_counter() - killed
    with standby(autocommit=True) as conn:
        conn.execute("SELECT pg_promote(true, 30)")
        write_shipment(conn, "khi", TEST_IDS + 299, 777)
        rto = time.perf_counter() - killed
        kept = {r[0] for r in conn.execute("SELECT shipment_id FROM shipments_khi WHERE shipment_id >= %s", (TEST_IDS + 300,))}
        seed = conn.execute("SELECT count(*) FROM shipments_khi WHERE shipment_id <= 110000").fetchone()[0]
    lost = [i for i in acknowledged if i not in kept]
    out(f"Failure detected after {detected:.1f} s. The promoted standby accepted its first write after {rto:.1f} s (RTO).")
    out(f"{len(lost)} of {len(acknowledged)} confirmed writes are missing on the new primary (RPO). Seed shipments there: {seed:,}.")
    out.check("RTO is within the 30 second target", rto <= 30, f"{rto:.1f} s")
    out.check("At most one second of writes was lost", len(lost) <= 200, f"{len(lost)} writes")
    out("The standby copies asynchronously, so a few writes can be lost. A quorum write would also wait for another hub.")

    out.section("Returning to normal")
    returned = time.perf_counter()
    start("khi")
    wait_until(lambda: hub("khi").close() is None, 60, "Karachi to restart", 0.2)
    docker("stop", STANDBY)
    data = "/var/lib/postgresql/data/pgdata"
    rewind = docker(
        "run", "--rm", "--user", "postgres", "--network", "crlp_hq_khi", "--volumes-from", STANDBY,
        "--env-file", "/tmp/rewind.env", "postgres:17.5-alpine", "sh", "-ec",
        f"cp {data}/postgresql.auto.conf /tmp/auto.conf; "
        f"pg_rewind --target-pgdata={data} --source-server='host=pg_khi user=postgres dbname=crlp_khi' 2>&1; "
        f"cp /tmp/auto.conf {data}/postgresql.auto.conf; touch {data}/standby.signal",
    )
    out("\n".join(f"  {line}" for line in rewind.splitlines() if "pg_rewind" in line))
    docker("start", STANDBY)
    wait_until(standby_up, 90, "the standby to follow Karachi again", 0.2)
    with hub("khi", autocommit=True) as khi, standby(autocommit=True) as copy:
        write_shipment(khi, "khi", TEST_IDS + 298, 888)
        wait_until(lambda: fee_at(copy, "khi", TEST_IDS + 298) == 888, 10, "the standby copy")
        gone = fee_at(copy, "khi", TEST_IDS + 299) is None
        same = khi.execute("SELECT count(*) FROM shipments_khi").fetchone() == copy.execute("SELECT count(*) FROM shipments_khi").fetchone()
        in_recovery = copy.execute("SELECT pg_is_in_recovery()").fetchone()[0]
    back = time.perf_counter() - returned
    out.check("The old primary leads again and the standby follows it", in_recovery and same, f"{back:.1f} s")
    out.check("pg_rewind removed the write that only the promoted standby had", gone)
    out("This was a drill: the test write on the promoted node was meant to be discarded. After a real failover the")
    out("promoted node stays primary, and the old one is rewound and follows it.")
    out.metrics = {"detected_s": round(detected, 1), "rto_s": round(rto, 1), "acknowledged": len(acknowledged), "lost": len(lost), "back_to_normal_s": round(back, 1)}
    heal()
    return out.close()


def main() -> bool:
    env = Path("/tmp/rewind.env")  # keeps the password out of the command line
    env.write_text(f"PGPASSWORD={os.environ['POSTGRES_PASSWORD']}\n")
    env.chmod(0o600)
    ok = True
    heal()
    try:
        for step in (fragments, replication, joins, two_phase_commit, partition, failover):
            ok = step() and ok
    finally:
        env.unlink()
        heal()
    return ok
