"""Part 3: measures query plans, statistics, index types and index write cost.

Everything runs in crlp_lab, a copy of the seed data that has only primary-key and
unique indexes. Times are medians of repeated runs with a warm cache, on one machine.
"""
from __future__ import annotations

import math
import re
import statistics
import time

from harness import ROOT, Report, drop_lab, lab, make_lab

HERE = ROOT / "04_Indexing_and_Optimization"
REPEATS = 7


def load_queries(name: str) -> dict[str, tuple[str, str]]:
    parts = re.split(r"^-- @query (Q\d)\s+(.*)$", (HERE / name).read_text(encoding="utf-8"), flags=re.MULTILINE)
    return {parts[i]: (parts[i + 1], parts[i + 2].strip().rstrip(";")) for i in range(1, len(parts), 3)}


def recommended() -> dict[str, str]:
    """The statements of recommended_indexes.sql by index or view name."""
    text = re.sub(r"--.*", "", (HERE / "recommended_indexes.sql").read_text(encoding="utf-8"))
    return {re.search(r"(?:INDEX|VIEW) (\w+)", s).group(1): s.strip() for s in text.split(";") if s.strip()}


def nodes(plan: dict):
    yield plan
    for child in plan.get("Plans", []):
        yield from nodes(child)


def measure(conn, query: str, repeats: int = REPEATS) -> dict:
    """Median run time, and the pages touched (found in memory plus read from disk)."""
    times, plan = [], None
    for _ in range(repeats):
        plan = conn.execute(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {query}").fetchone()[0][0]
        times.append(plan["Execution Time"])
    top = plan["Plan"]
    return {
        "ms": statistics.median(times),
        "pages": top["Shared Hit Blocks"] + top["Shared Read Blocks"],
        "rows": top["Actual Rows"],
        "plan": top,
    }


def plan_text(conn, query: str) -> str:
    return "\n".join(row[0] for row in conn.execute(f"EXPLAIN (ANALYZE, BUFFERS) {query}"))


def costliest(plan: dict) -> str:
    """The two operators that used the most time themselves, without their children."""
    own = []
    for node in nodes(plan):
        total = node["Actual Total Time"] * node["Actual Loops"]
        children = sum(c["Actual Total Time"] * c["Actual Loops"] for c in node.get("Plans", []))
        label = node["Node Type"] + (f" on {node['Relation Name']}" if "Relation Name" in node else "")
        own.append((total - children, label, node["Actual Loops"]))
    own.sort(reverse=True)
    return "; ".join(f"{label}{f' x{loops}' if loops > 1 else ''} {ms:.0f} ms" for ms, label, loops in own[:2])


# ANALYZE normally samples 30,000 random rows, so two plans of almost equal cost could win in
# turn. This target reads 330,000 rows, more than our largest table: the same plans every run.
WHOLE_TABLES = "SET default_statistics_target = 1100"


def optimization() -> bool:
    """Parts 3.2 and 3.4."""
    out = Report("part3_optimization", "Part 3.2 and 3.4: query plans before and after")
    base, better, indexes = load_queries("baseline_queries.sql"), load_queries("optimized_queries.sql"), recommended()
    strategy_b = {
        "Q1": {
            "ix_shipments_breached": indexes["ix_shipments_breached"],
            # The same index on the partitioned copy, so that A and B can be combined
            "ix_lab_q1": indexes["ix_shipments_breached"].replace("ix_shipments_breached ON shipments", "ix_lab_q1 ON shipments_by_hub"),
        },
        "Q2": {
            "ix_lab_q2": "CREATE INDEX ix_lab_q2 ON coldchain_telemetry_logs (hub_id, recorded_at_utc)"
                         " INCLUDE (temp_c, door_open, is_duplicate_flag)",
        },
        "Q3": {name: indexes[name] for name in ("ix_shipments_breached", "ix_alerts_shipment")},
        "Q4": {"ix_telemetry_time": indexes["ix_telemetry_time"]},
        "Q5": {"ix_telemetry_reefer_time": indexes["ix_telemetry_reefer_time"]},
    }
    results: dict[str, dict] = {}
    with lab(autocommit=True) as conn:
        conn.execute("SET max_parallel_workers_per_gather = 0")  # steadier timings and simpler plans
        conn.execute(WHOLE_TABLES)
        conn.execute("CREATE TABLE shipments_by_hub (LIKE shipments) PARTITION BY LIST (origin_hub_id)")
        for hub in (1, 2, 3):
            conn.execute(f"CREATE TABLE shipments_hub{hub} PARTITION OF shipments_by_hub FOR VALUES IN ({hub})")
        conn.execute("INSERT INTO shipments_by_hub SELECT * FROM shipments")
        conn.execute(indexes["mv_hub_monthly_telemetry"])
        conn.execute("VACUUM (ANALYZE)")

        for q, (title, sql) in base.items():
            out.section(f"{q} {title}")
            runs = 3 if q == "Q3" else REPEATS  # the Q3 baseline takes several seconds
            row = {"baseline": measure(conn, sql, runs)}
            out("\n-- Baseline plan\n" + plan_text(conn, sql))
            out(f"\nMost expensive operators: {costliest(row['baseline']['plan'])}")
            expected = conn.execute(sql).fetchall()

            title_a, sql_a = better[q]
            row["A"] = measure(conn, sql_a)
            out.check(f"{q} with A returns the same rows", conn.execute(sql_a).fetchall() == expected, f"{len(expected)} rows")

            for statement in strategy_b[q].values():
                conn.execute(statement)
            conn.execute("VACUUM (ANALYZE) shipments, shipments_by_hub, coldchain_telemetry_logs, compliance_breach_alerts")
            row["B"] = measure(conn, sql, runs)
            row["A+B"] = measure(conn, sql_a)
            out.check(f"{q} with A and B returns the same rows", conn.execute(sql_a).fetchall() == expected)
            out(f"\n-- Plan with A ({title_a.split(':')[0].lower()}) and B ({', '.join(strategy_b[q])})\n" + plan_text(conn, sql_a))
            for name in strategy_b[q]:
                conn.execute(f"DROP INDEX {name}")
            results[q] = row

    out.section("Summary (median ms / 8 KB pages touched)")
    labels = ["baseline", "A", "B", "A+B"]
    out.table(
        ["Query", "Rows", "Baseline", "A: no index", "B: index", "A and B", "Best gain"],
        [[q, r["baseline"]["rows"], *(f"{r[k]['ms']:.1f} / {r[k]['pages']:,}" for k in labels),
          f"{r['baseline']['ms'] / min(r[k]['ms'] for k in labels):.1f}x"] for q, r in results.items()],
    )
    for q, r in results.items():
        out.check(f"{q} is faster after optimization", min(r[k]["ms"] for k in labels[1:]) < r["baseline"]["ms"])
    out.metrics = {
        q: {k: {"ms": round(v["ms"], 2), "pages": v["pages"], "rows": v["rows"]} for k, v in r.items()}
        | {"costliest": costliest(r["baseline"]["plan"])}
        for q, r in results.items()
    }
    return out.close()


def stale_statistics() -> bool:
    """Part 3.3."""
    out = Report("part3_statistics", "Part 3.3: old statistics against fresh statistics")
    query = """
        SELECT s.cargo_category, count(*) AS readings, round(avg(t.temp_c), 2) AS avg_temp_c
        FROM telemetry_copy t
        JOIN shipments s ON s.shipment_id = t.shipment_id
        WHERE t.hub_id = 1 AND t.recorded_at_utc >= '2026-11-01T00:00:00Z'
        GROUP BY s.cargo_category"""
    found = {}
    with lab(autocommit=True) as conn:
        conn.execute("SET max_parallel_workers_per_gather = 0")
        conn.execute(WHOLE_TABLES)
        conn.execute("CREATE TABLE telemetry_copy (LIKE coldchain_telemetry_logs) WITH (autovacuum_enabled = false)")
        conn.execute("INSERT INTO telemetry_copy SELECT * FROM coldchain_telemetry_logs WHERE recorded_at_utc < '2026-11-01T00:00:00Z'")
        conn.execute("ANALYZE telemetry_copy")
        conn.execute("INSERT INTO telemetry_copy SELECT * FROM coldchain_telemetry_logs WHERE recorded_at_utc >= '2026-11-01T00:00:00Z'")
        out("Case: statistics were collected at the end of October, then November and December were loaded.")
        for label in ("old", "fresh"):
            if label == "fresh":
                conn.execute("ANALYZE telemetry_copy")
            m = measure(conn, query)
            scan = next(n for n in nodes(m["plan"]) if n.get("Relation Name") == "telemetry_copy")
            join = next(n for n in nodes(m["plan"]) if n["Node Type"] in ("Nested Loop", "Hash Join", "Merge Join"))
            found[label] = {"estimated": scan["Plan Rows"], "actual": scan["Actual Rows"], "join": join["Node Type"],
                            "ms": round(m["ms"], 1), "pages": m["pages"]}
            out.section(f"Plan with {label} statistics")
            out(plan_text(conn, query))
    out.section("Summary")
    out.table(
        ["Statistics", "Estimated rows", "Actual rows", "Join", "Median ms", "Pages"],
        [[k, f"{v['estimated']:,}", f"{v['actual']:,}", v["join"], v["ms"], f"{v['pages']:,}"] for k, v in found.items()],
    )
    old, fresh = found["old"], found["fresh"]
    out.check("Old statistics underestimate at least tenfold", old["estimated"] * 10 < old["actual"])
    out.check("Fresh statistics are within 25%", abs(fresh["estimated"] / fresh["actual"] - 1) < 0.25)
    out.check("Fresh statistics change the join method", old["join"] != fresh["join"])
    out.metrics = found
    return out.close()


def tree_geometry(conn, out: Report) -> None:
    """Estimates height from entry sizes, then compares with the real tree."""
    out.section("B+ tree height and fan-out: estimate against measurement")
    conn.execute(recommended()["ix_telemetry_reefer_time"])
    conn.execute(recommended()["ix_telemetry_time"])
    rows = []
    usable = 8192 - 24 - 16  # page without its header and the B-tree area
    for name in ("pk_coldchain_telemetry_logs", "ix_telemetry_reefer_time", "ix_telemetry_time", "uq_shipments_tracking"):
        level, leaves, size = conn.execute("SELECT tree_level, leaf_pages, index_size FROM pgstatindex(%s)", (name,)).fetchone()
        entries = conn.execute("SELECT reltuples::bigint FROM pg_class WHERE relname = %s", (name,)).fetchone()[0]
        root = conn.execute("SELECT root FROM bt_metap(%s)", (name,)).fetchone()[0]
        pointer_size = conn.execute("SELECT avg_item_size FROM bt_page_stats(%s, %s)", (name, root)).fetchone()[0]
        leaf_size = conn.execute("SELECT avg_item_size FROM bt_page_stats(%s, 1)", (name,)).fetchone()[0]  # page 1 is the first leaf
        fanout = usable // (pointer_size + 4)  # 4 bytes: the slot that points to each entry
        per_leaf = int(usable * 0.9) // (leaf_size + 4)  # leaves are filled to 90%
        estimated_leaves = math.ceil(entries / per_leaf)
        estimated = 1 + math.ceil(math.log(estimated_leaves, fanout))
        rows.append([name, f"{entries:,}", fanout, f"{estimated_leaves:,}", f"{leaves:,}", estimated, level + 1, f"{size / 1048576:.1f} MB"])
        out.metrics.setdefault("trees", {})[name] = {
            "entries": entries, "fanout": fanout, "estimated_leaves": estimated_leaves, "leaves": leaves,
            "estimated_height": estimated, "height": level + 1, "mb": round(size / 1048576, 1),
        }
        out.check(f"{name}: estimated height is right", estimated == level + 1, f"{level + 1} levels")
    out.table(["Index", "Entries", "Fan-out", "Est. leaves", "Leaves", "Est. height", "Height", "Size"], rows)


def equality_lookups(conn, out: Report) -> None:
    """The same lookups with a B+ tree and with a hash index, on copies without other indexes."""
    out.section("Equality lookups: B+ tree against hash index")
    conn.execute("CREATE TABLE eq_shipments AS SELECT shipment_id, tracking_number, customer_id, shipment_status FROM shipments")
    conn.execute("CREATE TABLE eq_telemetry AS SELECT telemetry_id, reefer_id, recorded_at_utc, temp_c FROM coldchain_telemetry_logs")
    cases = {
        "tracking number": ("eq_shipments", "tracking_number", "SELECT tracking_number FROM shipments ORDER BY md5(shipment_id::text) LIMIT 2000"),
        "truck": ("eq_telemetry", "reefer_id", "SELECT reefer_id FROM reefer_units ORDER BY md5(reefer_id::text) LIMIT 300"),
    }
    for label, (table, column, keys_sql) in cases.items():
        keys = [r[0] for r in conn.execute(keys_sql)]
        rows = []
        for kind in ("btree", "hash"):
            started = time.perf_counter()
            conn.execute(f"CREATE INDEX ix_lab_eq ON {table} USING {kind} ({column})")
            build = time.perf_counter() - started
            conn.execute(f"VACUUM (ANALYZE) {table}")
            size = conn.execute("SELECT pg_relation_size('ix_lab_eq')").fetchone()[0]
            lookup = f"SELECT count(*), min(ctid) FROM {table} WHERE {column} = %s"
            plan = measure(conn, lookup.replace("%s", f"'{keys[0]}'"), 1)
            out.check(f"Lookup by {label}: {kind} index used", any(n.get("Index Name") == "ix_lab_eq" for n in nodes(plan["plan"])), f"{plan['pages']} pages for one key")
            samples = []
            for _ in range(5):
                started = time.perf_counter()
                for key in keys:
                    conn.execute(lookup, (key,)).fetchone()
                samples.append((time.perf_counter() - started) / len(keys) * 1000)
            in_order = conn.execute(f"EXPLAIN SELECT * FROM {table} WHERE {column} > '{keys[0]}' ORDER BY {column} LIMIT 10").fetchall()
            ranges = any("ix_lab_eq" in r[0] for r in in_order)
            conn.execute("DROP INDEX ix_lab_eq")
            ms = statistics.median(samples)
            rows.append([kind, f"{build:.2f} s", f"{size / 1048576:.1f} MB", f"{ms:.3f} ms", "yes" if ranges else "no"])
            out.metrics.setdefault("equality", {}).setdefault(label, {})[kind] = {
                "build_s": round(build, 2), "mb": round(size / 1048576, 1), "lookup_ms": round(ms, 3), "ranges": ranges}
        out(f"\nLookup by {label}: {len(keys)} different keys, median of 5 rounds, including the network round trip")
        out.table(["Index type", "Build time", "Size", "Per lookup", "Ranges and sorting"], rows)


def hash_partitions(conn, out: Report) -> None:
    out.section("Hash partitioning of the readings into 8 parts by truck")
    conn.execute("CREATE TABLE telemetry_hashed (LIKE coldchain_telemetry_logs) PARTITION BY HASH (reefer_id)")
    for n in range(8):
        conn.execute(f"CREATE TABLE telemetry_hashed_{n} PARTITION OF telemetry_hashed FOR VALUES WITH (MODULUS 8, REMAINDER {n})")
    conn.execute("INSERT INTO telemetry_hashed SELECT * FROM coldchain_telemetry_logs")
    conn.execute("VACUUM (ANALYZE) telemetry_hashed")
    sizes = [conn.execute(f"SELECT count(*) FROM telemetry_hashed_{n}").fetchone()[0] for n in range(8)]
    out(f"Rows per part: {', '.join(f'{s:,}' for s in sizes)}. The largest is {max(sizes) / min(sizes):.2f} times the smallest.")
    rows = []
    for truck, note in ((5, "busy"), (2500, "quiet")):
        for label, sql in (
            ("full scan", f"SELECT count(*), avg(temp_c) FROM coldchain_telemetry_logs WHERE reefer_id + 0 = {truck}"),
            ("hash partition", f"SELECT count(*), avg(temp_c) FROM telemetry_hashed WHERE reefer_id = {truck}"),
            ("B+ tree", f"SELECT count(*), avg(temp_c) FROM coldchain_telemetry_logs WHERE reefer_id = {truck}"),
        ):
            m = measure(conn, sql)
            rows.append([f"truck {truck} ({note})", label, f"{m['pages']:,}", f"{m['ms']:.2f} ms"])
            out.metrics.setdefault("partition", {}).setdefault(str(truck), {})[label] = {"pages": m["pages"], "ms": round(m["ms"], 2)}
    out.table(["Key", "Method", "Pages", "Median time"], rows)
    out.metrics["partition_rows"] = sizes


def index_types() -> bool:
    """Part 3.5."""
    out = Report("part3_index_types", "Part 3.5: B+ tree, hash index and hash partitioning")
    with lab(autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS pgstattuple")
        conn.execute("CREATE EXTENSION IF NOT EXISTS pageinspect")
        conn.execute("SET max_parallel_workers_per_gather = 0")
        tree_geometry(conn, out)
        equality_lookups(conn, out)
        hash_partitions(conn, out)
    return out.close()


def rejected_index() -> bool:
    """Part 3.6."""
    out = Report("part3_rejected_index", "Part 3.6: an index that helps reads but costs too much")
    read = "SELECT count(*), avg(temp_c), avg(humidity_pct) FROM {t} WHERE hub_id = 1 AND door_open AND temp_c > 5"
    columns = ("reefer_id, shipment_id, hub_id, recorded_at_utc, received_at_utc, temp_c, humidity_pct,"
               " latitude, longitude, door_open, packet_seq_no, is_duplicate_flag")
    batch, rounds = 25_000, 9
    found, times, wal = {}, {"without": [], "with": []}, {"without": [], "with": []}
    with lab(autocommit=True) as conn:
        conn.execute("SET max_parallel_workers_per_gather = 0")
        for label in times:
            t = f"bench_{label}"
            conn.execute(f"CREATE TABLE {t} WITH (autovacuum_enabled = false) AS SELECT {columns} FROM coldchain_telemetry_logs WHERE telemetry_id <= 200000")
            conn.execute(f"CREATE INDEX ix_{t}_key ON {t} (reefer_id, recorded_at_utc)")
            if label == "with":
                conn.execute(f"CREATE INDEX ix_wide_1 ON {t} (hub_id, door_open, temp_c)"
                             " INCLUDE (humidity_pct, latitude, longitude, recorded_at_utc, received_at_utc, packet_seq_no)")
                conn.execute(f"CREATE INDEX ix_wide_2 ON {t} (recorded_at_utc, hub_id, temp_c)"
                             " INCLUDE (humidity_pct, door_open, shipment_id, reefer_id)")
            conn.execute(f"VACUUM (ANALYZE) {t}")
            size = conn.execute("SELECT pg_indexes_size(%s)", (t,)).fetchone()[0]
            report = measure(conn, read.format(t=t))
            found[label] = {"read_ms": round(report["ms"], 2), "read_pages": report["pages"], "index_mb": round(size / 1048576, 1)}
        conn.execute("CHECKPOINT")
        for n in range(rounds):  # alternate the order, so background activity affects both sides
            for label in ("without", "with") if n % 2 else ("with", "without"):
                with conn.transaction(force_rollback=True):
                    before = conn.execute("SELECT pg_current_wal_insert_lsn()::text").fetchone()[0]
                    started = time.perf_counter()
                    conn.execute(f"INSERT INTO bench_{label} SELECT {columns} FROM coldchain_telemetry_logs WHERE telemetry_id > {320000 - batch}")
                    times[label].append((time.perf_counter() - started) * 1000)
                    wal[label].append(float(conn.execute("SELECT pg_wal_lsn_diff(pg_current_wal_insert_lsn(), %s::pg_lsn)", (before,)).fetchone()[0]))
                conn.execute(f"VACUUM bench_{label}")
        for label in times:
            found[label] |= {"insert_ms": round(statistics.median(times[label]), 1), "wal_mb": round(statistics.median(wal[label]) / 1048576, 1)}

        statements = recommended()
        conn.execute(statements["mv_hub_monthly_telemetry"])
        conn.execute(statements["uq_mv_hub_monthly"])
        refresh = []
        for _ in range(5):
            started = time.perf_counter()
            conn.execute("REFRESH MATERIALIZED VIEW CONCURRENTLY mv_hub_monthly_telemetry")
            refresh.append((time.perf_counter() - started) * 1000)

    a, b = found["without"], found["with"]
    out.section(f"Inserting {batch:,} readings into a table of 200,000 (median of {rounds})")
    out.table(
        ["", "Insert time", "Log written", "Index size", "Report query", "Pages read"],
        [[f"{k} wide indexes", f"{v['insert_ms']} ms", f"{v['wal_mb']} MB", f"{v['index_mb']} MB", f"{v['read_ms']} ms", v["read_pages"]] for k, v in found.items()],
    )
    extra_us = (b["insert_ms"] - a["insert_ms"]) * 1000 / batch
    saved_ms = a["read_ms"] - b["read_ms"]
    break_even = saved_ms * 1000 / extra_us
    out.section("Decision")
    out(f"Extra cost per inserted row: {extra_us:.1f} microseconds. Time saved per report: {saved_ms:.1f} ms.")
    out(f"The wide indexes pay off only below {break_even:,.0f} inserted rows per report.")
    out(f"Workload table: OP3 receives 2,500 readings a second and OP8 runs 5 reports a minute, so {2500 * 60 // 5:,} readings per report.")
    out(f"Chosen instead: the materialized view. One refresh takes {statistics.median(refresh):.0f} ms and adds nothing to an insert.")
    out.check("Wide indexes speed up the report", b["read_ms"] < a["read_ms"])
    out.check("Wide indexes slow down inserts", b["insert_ms"] > a["insert_ms"], f"{b['insert_ms'] / a['insert_ms']:.2f}x the time, {b['wal_mb'] / a['wal_mb']:.2f}x the log")
    out.check("The workload is above the break-even point", 2500 * 60 / 5 > break_even)
    out.metrics = {**found, "extra_us_per_row": round(extra_us, 2), "saved_ms_per_report": round(saved_ms, 2),
                   "break_even_rows_per_report": round(break_even), "refresh_ms": round(statistics.median(refresh), 1)}
    return out.close()


def main() -> bool:
    ok = True
    for step in (optimization, stale_statistics, index_types, rejected_index):
        make_lab()
        ok = step() and ok
    drop_lab()
    return ok
