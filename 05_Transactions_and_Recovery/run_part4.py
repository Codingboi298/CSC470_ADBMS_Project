"""Part 4: transactions, schedules, isolation, deadlocks and recovery.

Everything runs in crlp_lab, a copy of the seed data. The recovery test restores a
backup into a second, temporary server, so the live database is never stopped.
"""
from __future__ import annotations

import random
import statistics
import sys
import threading
import time

import psycopg
from psycopg import errors

from harness import ROOT, Report, docker, drop_lab, lab, make_lab, psql, wait_until

sys.path.insert(0, str(ROOT / "05_Transactions_and_Recovery"))
import schedules  # noqa: E402

CORE = "crlp-core_db-1"
SHIP = 1
FEE = "SELECT freight_fee_pkr FROM shipments WHERE shipment_id = %s"


def acid() -> bool:
    """Part 4.1."""
    out = Report("part4_acid", "Part 4.1: COMMIT, SAVEPOINT and ROLLBACK")
    out(psql("crlp_lab", "05_Transactions_and_Recovery/acid_savepoints.sql").stdout)
    with lab() as conn:
        a = conn.execute("SELECT shipment_status, count(m.*), count(d.*) FROM shipments s LEFT JOIN cargo_manifests m USING (shipment_id) LEFT JOIN dock_reservations d USING (shipment_id) WHERE tracking_number = 'P4-COMMIT' GROUP BY 1").fetchone()
        b = conn.execute("SELECT string_agg(customs_code, ','), count(d.*) FROM shipments s JOIN cargo_manifests m USING (shipment_id) JOIN dock_reservations d USING (shipment_id) WHERE tracking_number = 'P4-SAVEPOINT'").fetchone()
        c = conn.execute("SELECT count(*), (SELECT max_capacity_kg FROM loading_docks WHERE dock_id = 1) FROM shipments WHERE tracking_number = 'P4-ROLLBACK'").fetchone()
    out.check("COMMIT kept all four changes", a == ("DISPATCHED", 1, 1))
    out.check("SAVEPOINT kept the dock and only the good bill", b == ("PK-P4-GOOD", 1))
    out.check("ROLLBACK left nothing", c[0] == 0 and c[1] == 25000, f"{c[0]} shipments, dock capacity {c[1]}")
    return out.close()


def schedule_theory() -> bool:
    """Part 4.2."""
    out = Report("part4_schedules", "Part 4.2: schedules, checked by schedules.py")
    for name, text in schedules.TRANSACTIONS.items():
        out(f"{name} {text}")
    expected = {"A": ([1, 3, 2, 4], True), "A2": ([1, 3, 2, 4], True), "B": (None, False)}
    for name, text in (("A", schedules.SCHEDULE_A), ("A2", schedules.SCHEDULE_A2), ("B", schedules.SCHEDULE_B)):
        ops = schedules.parse(text)
        out.section(f"Schedule {name}")
        out(text)
        edges = sorted(schedules.conflict_edges(ops))
        out("Precedence graph: " + ", ".join(f"T{a}->T{b} ({x})" for a, b, x in edges))
        conflict, seen, (ok_2pl, why) = schedules.serial_order(ops), schedules.view_serial_order(ops), schedules.strict_2pl(ops)
        show = lambda order: " -> ".join(f"T{t}" for t in order) if order else "none"
        out(f"Conflict-serializable: {'yes' if conflict else 'no'} (serial order: {show(conflict)})")
        out(f"View-serializable: {'yes' if seen else 'no'} (serial order: {show(seen)})")
        out(f"Strict 2PL can produce it: {'yes' if ok_2pl else 'no'} ({why})")
        out(f"Recovery class: {schedules.recovery_class(ops)}")
        out.check(f"Schedule {name} is as stated in the report", (conflict, ok_2pl) == expected[name])
    return out.close()


def reset_fee(value: int = 200000) -> None:
    with lab() as conn:
        conn.execute("UPDATE shipments SET freight_fee_pkr = %s WHERE shipment_id <= 5", (value,))
        conn.execute("DELETE FROM shipments WHERE tracking_number LIKE 'P4-PHANTOM%%'")


def anomalies(out: Report) -> None:
    fee = lambda conn: int(conn.execute(FEE, (SHIP,)).fetchone()[0])
    level = psycopg.IsolationLevel

    out.section("Dirty read")
    reset_fee()
    with lab() as a, lab() as b:
        b.isolation_level = level.READ_UNCOMMITTED
        a.execute("CREATE EXTENSION IF NOT EXISTS pageinspect")
        a.commit()
        a.execute("UPDATE shipments SET freight_fee_pkr = 999999 WHERE shipment_id = %s", (SHIP,))
        writer, page = a.execute("SELECT pg_current_xact_id()::xid::text, (ctid::text::point)[0]::int FROM shipments WHERE shipment_id = %s", (SHIP,)).fetchone()
        on_page = b.execute("SELECT count(*) FROM heap_page_items(get_raw_page('shipments', %s)) WHERE t_xmin::text = %s", (page, writer)).fetchone()[0]
        seen = fee(b)
        a.rollback()
    out(f"Session A changed the fee to 999,999 without committing. The new version is already on page {page} ({on_page} row written by transaction {writer}).")
    out(f"Session B at READ UNCOMMITTED read {seen:,}. PostgreSQL treats this level as READ COMMITTED and hides uncommitted versions.")
    out.check("Dirty read is impossible even at READ UNCOMMITTED", seen == 200000 and on_page == 1)

    out.section("Non-repeatable read")
    values = {}
    for isolation in (level.READ_COMMITTED, level.REPEATABLE_READ):
        reset_fee()
        with lab() as b, lab(autocommit=True) as a:
            b.isolation_level = isolation
            first = fee(b)
            a.execute("UPDATE shipments SET freight_fee_pkr = freight_fee_pkr + 25000 WHERE shipment_id = %s", (SHIP,))
            values[isolation.name] = (first, fee(b))
        out(f"{isolation.name}: first read {values[isolation.name][0]:,}, second read {values[isolation.name][1]:,}")
    out.check("Appears at READ COMMITTED, prevented by REPEATABLE READ",
              values == {"READ_COMMITTED": (200000, 225000), "REPEATABLE_READ": (200000, 200000)})

    out.section("Phantom")
    insert = """INSERT INTO shipments (tracking_number, customer_id, origin_hub_id, dest_hub_id, cargo_category, req_min_temp_c, req_max_temp_c,
                cargo_weight_kg, declared_value_pkr, freight_fee_pkr, sla_deadline_utc) VALUES ('P4-PHANTOM-1', 1, 1, 2, 'PHARMA', 2, 8, 100, 100, 100, now())"""
    counts = {}
    for isolation in (level.READ_COMMITTED, level.REPEATABLE_READ):
        reset_fee()
        with lab() as b, lab(autocommit=True) as a:
            b.isolation_level = isolation
            count = lambda: b.execute("SELECT count(*) FROM shipments WHERE tracking_number LIKE 'P4-PHANTOM%%'").fetchone()[0]
            first = count()
            a.execute(insert)
            counts[isolation.name] = (first, count())
        out(f"{isolation.name}: first count {counts[isolation.name][0]}, second count {counts[isolation.name][1]}")
    out.check("Appears at READ COMMITTED, prevented by REPEATABLE READ", counts == {"READ_COMMITTED": (0, 1), "REPEATABLE_READ": (0, 0)})
    out("The SQL standard still allows phantoms at REPEATABLE READ. PostgreSQL reads from one snapshot, so it does not show them.")

    out.section("Write skew: what REPEATABLE READ still allows")
    rule = "At least one of docks 1 and 2 must stay in service. Two managers each close a different dock after checking."
    out(rule)
    left = {}
    for isolation in (level.REPEATABLE_READ, level.SERIALIZABLE):
        with lab(autocommit=True) as conn:
            conn.execute("UPDATE loading_docks SET dock_status = 'OPERATIONAL' WHERE dock_id IN (1, 2)")
        outcome = []
        with lab() as a, lab() as b:
            for conn in (a, b):
                conn.isolation_level = isolation
                conn.execute("SELECT count(*) FROM loading_docks WHERE dock_id IN (1, 2) AND dock_status = 'OPERATIONAL'").fetchone()
            for conn, dock in ((a, 1), (b, 2)):
                try:
                    conn.execute("UPDATE loading_docks SET dock_status = 'MAINTENANCE' WHERE dock_id = %s", (dock,))
                    conn.commit()
                    outcome.append("committed")
                except errors.SerializationFailure as error:
                    conn.rollback()
                    outcome.append(f"refused with {error.sqlstate}")
        with lab() as conn:
            left[isolation.name] = conn.execute("SELECT count(*) FROM loading_docks WHERE dock_id IN (1, 2) AND dock_status = 'OPERATIONAL'").fetchone()[0]
        out(f"{isolation.name}: manager 1 {outcome[0]}, manager 2 {outcome[1]}, docks still in service: {left[isolation.name]}")
    out.check("REPEATABLE READ breaks the rule, SERIALIZABLE keeps it", left == {"REPEATABLE_READ": 0, "SERIALIZABLE": 1})

    out.section("Lost update")
    final = {}
    for label, lock in (("READ COMMITTED", ""), ("READ COMMITTED with FOR UPDATE", " FOR UPDATE")):
        reset_fee()
        both_read = threading.Barrier(2)

        def add_10000() -> None:
            with lab() as conn:
                old = conn.execute(FEE + lock, (SHIP,)).fetchone()[0]
                if not lock:
                    both_read.wait(10)  # make sure both sessions read before either writes
                conn.execute("UPDATE shipments SET freight_fee_pkr = %s WHERE shipment_id = %s", (old + 10000, SHIP))

        threads = [threading.Thread(target=add_10000) for _ in range(2)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        with lab() as conn:
            final[label] = fee(conn)
        out(f"{label}: 200,000 + 10,000 + 10,000 = {final[label]:,}")
    out.check("Appears at READ COMMITTED, prevented by FOR UPDATE", list(final.values()) == [210000, 220000])


def isolation_cost(out: Report) -> None:
    out.section("Cost of each level on five hot shipments (4 sessions, 100 additions each)")
    level = psycopg.IsolationLevel
    modes = {
        "READ COMMITTED, no lock": (level.READ_COMMITTED, ""),
        "READ COMMITTED + FOR UPDATE": (level.READ_COMMITTED, " FOR UPDATE"),
        "REPEATABLE READ + retry": (level.REPEATABLE_READ, ""),
        "SERIALIZABLE + retry": (level.SERIALIZABLE, ""),
    }
    workers, each, rounds = 4, 100, 3
    rows = []
    for name, (isolation, lock) in modes.items():
        rates, aborts, missing = [], [], 0
        for attempt in range(rounds):
            reset_fee(1)  # a fee must be above zero
            failed = [0] * workers

            def work(n: int) -> None:
                pick = random.Random(9 * 100 + n)
                with lab() as conn:
                    conn.isolation_level = isolation
                    for _ in range(each):
                        ship = pick.randint(1, 5)
                        while True:
                            try:
                                old = conn.execute(FEE + lock, (ship,)).fetchone()[0]
                                time.sleep(0.001)  # the application decides something
                                conn.execute("UPDATE shipments SET freight_fee_pkr = %s WHERE shipment_id = %s", (old + 1, ship))
                                conn.commit()
                                break
                            except (errors.SerializationFailure, errors.DeadlockDetected):
                                conn.rollback()
                                failed[n] += 1

            threads = [threading.Thread(target=work, args=(n,)) for n in range(workers)]
            started = time.perf_counter()
            [t.start() for t in threads]
            [t.join() for t in threads]
            rates.append(workers * each / (time.perf_counter() - started))
            aborts.append(sum(failed))
            with lab() as conn:
                total = int(conn.execute("SELECT sum(freight_fee_pkr) - 5 FROM shipments WHERE shipment_id <= 5").fetchone()[0])
            missing = max(missing, workers * each - total)
        rows.append([name, f"{statistics.median(rates):.0f}", f"{statistics.median(aborts):.0f}", missing])
        out.metrics.setdefault("isolation_cost", {})[name] = {"tx_per_s": round(statistics.median(rates)), "aborts": statistics.median(aborts), "lost": missing}
    out.table(["Mode", "Commits per second", "Aborted and retried", "Updates lost"], rows)
    out(f"Median of {rounds} rounds. Each round makes {workers * each} additions.")
    by_mode = {r[0]: r for r in rows}
    out.check("Only the mode without a lock loses updates", [r[3] > 0 for r in rows] == [True, False, False, False])
    out.check("FOR UPDATE needs no retries", by_mode["READ COMMITTED + FOR UPDATE"][2] == "0")


def concurrency() -> bool:
    """Part 4.3."""
    out = Report("part4_concurrency", "Part 4.3: concurrency problems and isolation levels")
    anomalies(out)
    isolation_cost(out)
    return out.close()


def deadlocks() -> bool:
    """Part 4.4."""
    out = Report("part4_deadlock", "Part 4.4: deadlock, detection and prevention")
    change = "UPDATE loading_docks SET max_capacity_kg = max_capacity_kg + 1 WHERE dock_id = %s"

    def run_pair(orders) -> tuple[dict, list, dict]:
        result, pids, waits = {}, {}, []
        first_done = threading.Barrier(2)
        ordered = orders[0] == orders[1]

        def session(name: str, order) -> None:
            with lab() as conn:
                pids[conn.info.backend_pid] = name
                try:
                    conn.execute(change, (order[0],))
                    if not ordered:
                        first_done.wait(10)
                    conn.execute(change, (order[1],))
                    conn.commit()
                    result[name] = "committed"
                except errors.DeadlockDetected as error:
                    conn.rollback()
                    result[name] = f"aborted: {error.sqlstate} {error.diag.message_primary}\n{error.diag.message_detail}"

        threads = [threading.Thread(target=session, args=(n, o)) for n, o in zip("AB", orders)]
        [t.start() for t in threads]
        with lab(autocommit=True) as watch:
            while any(t.is_alive() for t in threads):
                rows = watch.execute("SELECT pid, pg_blocking_pids(pid) FROM pg_stat_activity WHERE cardinality(pg_blocking_pids(pid)) > 0").fetchall()
                waits = rows if len(rows) > len(waits) else waits
                time.sleep(0.02)
        [t.join() for t in threads]
        return result, waits, pids

    out.section("Opposite order: A takes dock 1 then 2, B takes dock 2 then 1")
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    result, waits, pids = run_pair(((1, 2), (2, 1)))
    out("Wait-for graph while both were stuck (from pg_blocking_pids):")
    for pid, blockers in waits:
        out(f"  session {pids[pid]} (process {pid}) -> " + ", ".join(f"session {pids[b]} (process {b})" for b in blockers))
    for name in sorted(result):
        out(f"Session {name} {result[name]}")
    out.check("The graph is a cycle", len(waits) == 2)
    out.check("Exactly one session was aborted", sorted(r.split(":")[0] for r in result.values()) == ["aborted", "committed"])

    out.section("The server's own deadlock report")
    lines = docker("logs", "--since", since, CORE).splitlines()
    start = next(i for i, line in enumerate(lines) if "deadlock detected" in line)
    out("\n".join(lines[start:start + 10]))
    out.check("The server logged the deadlock", True)

    out.section("Prevention by lock order: both take dock 1, then dock 2")
    rounds = [run_pair(((1, 2), (1, 2)))[0] for _ in range(20)]
    good = sum(r == {"A": "committed", "B": "committed"} for r in rounds)
    out.check("No deadlock in 20 rounds", good == 20, f"{good} of 20 rounds: both committed")

    out.section("Wait-die: A is older (timestamp 10), B is younger (timestamp 20)")
    events, holder = [], {}
    ready = threading.Barrier(2)

    def younger() -> None:
        tries = 0
        while True:
            tries += 1
            with lab() as conn:
                conn.execute("SELECT 1 FROM loading_docks WHERE dock_id = 2 FOR UPDATE")
                holder[2] = 20
                if tries == 1:
                    ready.wait(10)
                    time.sleep(0.1)  # let A ask for dock 2 first
                try:
                    conn.execute("SELECT 1 FROM loading_docks WHERE dock_id = 1 FOR UPDATE NOWAIT")
                except errors.LockNotAvailable:
                    conn.rollback()
                    events.append("B (younger) wants dock 1, held by timestamp 10: it dies and restarts with timestamp 20")
                    continue
                conn.execute(change, (1,))
                conn.execute(change, (2,))
                conn.commit()
            events.append(f"B committed on attempt {tries}")
            return

    def older() -> None:
        with lab() as conn:
            conn.execute("SELECT 1 FROM loading_docks WHERE dock_id = 1 FOR UPDATE")
            holder[1] = 10
            ready.wait(10)
            events.append("A (older) wants dock 2, held by timestamp 20: it waits")
            conn.execute("SELECT 1 FROM loading_docks WHERE dock_id = 2 FOR UPDATE")
            holder[2] = 10
            conn.execute(change, (1,))
            conn.execute(change, (2,))
            time.sleep(0.2)
            conn.commit()
            events.append("A committed on attempt 1")

    threads = [threading.Thread(target=older), threading.Thread(target=younger)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    seen = set()
    for event in events:  # B may retry several times while A finishes
        if event not in seen:
            out(f"  {event}")
            seen.add(event)
    out.check("The older one waits, the younger one dies and later succeeds",
              any("A committed" in e for e in events) and any("B (younger)" in e for e in events) and any("B committed" in e for e in events))
    out("Wound-wait on the same case: A (older) would abort B and take dock 2 at once, and B would restart with timestamp 20.")
    return out.close()


def recovery() -> bool:
    """Part 4.5."""
    out = Report("part4_recovery", "Part 4.5: log exercise, backup and point-in-time restore")
    out.section("Log exercise")
    for number, record in enumerate(schedules.LOG, 1):
        out(f"  {number:>2} {record[0]:<10} {' '.join(str(x) for x in record[1:])}")
    out("  -- crash --")
    result = schedules.recover()
    out(f"Redo: {result['redo']}. Undo: {result['undo']}. Already rolled back before the crash: {result['already_aborted']}.")
    out(f"Final values: {result['values']}")
    out.check("Log exercise matches the report", result["redo"] == ["T2", "T4"] and result["undo"] == ["T3", "T6"] and result["values"] == {
        "dock_1_capacity": 26000, "shipment_1_fee": 335000, "truck_1_target": -18, "bill_1": 335000, "shipment_2_fee": 185000})

    out.section("Full backup and continuous log archive")
    run = lambda script, timeout=300: docker("exec", "-u", "postgres", CORE, "sh", "-c", script, timeout=timeout)
    started = time.perf_counter()
    out(run("backup.sh"))
    backup_s = time.perf_counter() - started
    with lab(autocommit=True) as conn:
        conn.execute("CREATE TABLE recovery_marker (note TEXT, at TIMESTAMPTZ DEFAULT clock_timestamp())")
        conn.execute("INSERT INTO recovery_marker (note) VALUES ('last good booking')")
        manifests = conn.execute("SELECT count(*) FROM cargo_manifests").fetchone()[0]
        time.sleep(1)
        target = conn.execute("SELECT clock_timestamp()::text").fetchone()[0]
        time.sleep(1)
        conn.execute("DELETE FROM cargo_manifests")
        conn.execute("INSERT INTO recovery_marker (note) VALUES ('after the mistake')")
        remaining = conn.execute("SELECT count(*) FROM cargo_manifests").fetchone()[0]
        wal = conn.execute("SELECT pg_walfile_name(pg_switch_wal())").fetchone()[0]
    out(f"Disaster: all {manifests:,} manifests were deleted by mistake, {remaining} are left. The last good moment is {target}.")
    archived = wait_until(lambda: run(f"test -f /archive/wal/{wal} && echo yes || true") == "yes", 60, "the log file to be archived", 0.2)
    out(f"The log that contains the mistake was archived {archived:.0f} ms later.")

    out.section("Restore to the last good moment, in a second server")
    script = f"""set -e
dir=/archive/restore-test
rm -rf /archive/restore-test
cp -R "/archive/base/$(cat /archive/latest)" $dir
chmod 700 $dir
cat >> $dir/postgresql.auto.conf <<'CONF'
restore_command = 'cp /archive/wal/%f %p'
recovery_target_time = '{target}'
recovery_target_action = 'promote'
archive_mode = off
port = 5499
CONF
touch $dir/recovery.signal
pg_ctl -D $dir -l $dir/restore.log -w -t 120 start >/dev/null
until [ "$(psql -p 5499 -U postgres -Atc 'SELECT pg_is_in_recovery()' 2>/dev/null)" = f ]; do sleep 0.1; done"""
    started = time.perf_counter()
    run(script)
    restore_s = time.perf_counter() - started
    ask = lambda query: run(f'psql -p 5499 -U postgres -d crlp_lab -Atc "{query}"')
    notes, restored = ask("SELECT string_agg(note, ', ') FROM recovery_marker"), int(ask("SELECT count(*) FROM cargo_manifests"))
    totals = ask("SELECT (SELECT count(*) FROM shipments) || ' shipments, ' || (SELECT count(*) FROM coldchain_telemetry_logs) || ' readings'")
    out(run("grep -E 'recovery stopping|last completed|restored log file|archive recovery complete' /archive/restore-test/restore.log | tail -6"))
    run("pg_ctl -D /archive/restore-test -m immediate stop >/dev/null; rm -rf /archive/restore-test")
    out(f"Restored server: {restored:,} manifests, {totals}. Markers found: {notes}.")
    out.check("Every manifest is back", restored == manifests, f"{restored:,}")
    out.check("The last good booking is kept and the mistake is gone", notes == "last good booking")
    out.check("Restore time is within the 2 minute target (RTO)", restore_s <= 120, f"{restore_s:.1f} s")
    out("RPO: nothing committed before the chosen moment was lost. If the whole machine were lost, the limit is the last")
    out("archived log file. archive_timeout closes a file at least every 5 minutes, which meets the 5 minute target.")
    out.metrics = {"backup_s": round(backup_s, 1), "restore_s": round(restore_s, 1), "archive_ms": round(archived), "manifests": restored}
    out(f"Backup took {backup_s:.1f} s.")
    return out.close()


def main() -> bool:
    ok = True
    make_lab()
    for step in (acid, schedule_theory, concurrency, deadlocks, recovery):
        ok = step() and ok
    drop_lab()
    return ok
