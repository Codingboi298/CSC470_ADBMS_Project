# Part 5: 3-Node Distributed PostgreSQL Suite (Fragmentation, Replication, FDW, 2PC, Partition, Failover)
from __future__ import annotations

import os
from contextlib import ExitStack
import shutil
import statistics
import subprocess
import sys
import time
PG_BIN_EARLY = r"D:\CSC470_ADBMS_Project\tools\pgsql\bin"
os.environ["PATH"] = PG_BIN_EARLY + os.pathsep + os.environ.get("PATH", "")
os.environ["PSYCOPG_IMPL"] = "python"
os.add_dll_directory(PG_BIN_EARLY)
import psycopg

ROOT = r"D:\CSC470_ADBMS_Project"
PG_BIN = os.path.join(ROOT, "tools", "pgsql", "bin")
RAW_DIR = os.path.join(ROOT, "03_Data_Generator", "raw_data")
CLUSTER_DIR = os.path.join(ROOT, "06_Distributed_and_NoSQL", "pg_cluster_data")
LOG_OUT = os.path.join(ROOT, "07_Evidence_Appendix", "timing_logs", "part5_distributed_output.txt")

NODES = [
    {"name": "node1_khi", "port": 5431, "db": "crlp_khi", "hub_id": 1},
    {"name": "node2_lhr", "port": 5432, "db": "crlp_lhr", "hub_id": 2},
    {"name": "node3_isb", "port": 5433, "db": "crlp_isb", "hub_id": 3},
]
STANDBY_DIR = os.path.join(CLUSTER_DIR, "node1_standby")
STANDBY_PORT = 5434

log_lines: list[str] = []


def log(msg: str = "") -> None:
    print(msg, flush=True)
    log_lines.append(msg)


def run_cmd(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, check=check)


def pg_ctl(data_dir: str, action: str, log_file: str | None = None) -> None:
    exe = os.path.join(PG_BIN, "pg_ctl.exe")
    cmd = [exe, "-D", data_dir]
    if log_file:
        cmd.extend(["-l", log_file])
    if action == "stop_fast":
        cmd.extend(["-m", "fast", "-w", "stop"])
    elif action == "stop_immediate":
        cmd.extend(["-m", "immediate", "-w", "stop"])
    elif action == "start":
        cmd.extend(["-w", "start"])
    elif action == "promote":
        cmd.extend(["-w", "promote"])
    subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)


def init_node(node: dict) -> str:
    d = os.path.join(CLUSTER_DIR, node["name"])
    initdb = os.path.join(PG_BIN, "initdb.exe")
    run_cmd([initdb, "-D", d, "-U", "postgres", "-A", "trust", "--encoding=UTF8", "--no-locale"])
    conf_path = os.path.join(d, "postgresql.conf")
    with open(conf_path, "a", encoding="utf-8") as f:
        f.write(
            f"\nlisten_addresses = '127.0.0.1'\n"
            f"port = {node['port']}\n"
            f"wal_level = logical\n"
            f"max_wal_senders = 10\n"
            f"max_replication_slots = 10\n"
            f"max_prepared_transactions = 20\n"
            f"shared_buffers = 64MB\n"
            f"max_connections = 50\n"
            f"log_min_messages = warning\n"
        )
    hba_path = os.path.join(d, "pg_hba.conf")
    with open(hba_path, "a", encoding="utf-8") as f:
        f.write(
            "\nhost replication all 127.0.0.1/32 trust\n"
            "host all all 127.0.0.1/32 trust\n"
        )
    return d


def conn(port: int, dbname: str = "postgres", autocommit: bool = False) -> psycopg.Connection:
    return psycopg.connect(
        f"host=127.0.0.1 port={port} dbname={dbname} user=postgres connect_timeout=3",
        autocommit=autocommit,
    )


def safe_stop_all() -> None:
    for d in [
        os.path.join(CLUSTER_DIR, n["name"]) for n in NODES
    ] + [STANDBY_DIR]:
        if os.path.exists(os.path.join(d, "postmaster.pid")):
            try:
                pg_ctl(d, "stop_fast")
            except Exception:
                pass


def create_frag_schema(c: psycopg.Connection, hub_id: int, include_pii: bool = False) -> None:
    hub_tag = {1: "khi", 2: "lhr", 3: "isb"}[hub_id]
    with c.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE hubs (
                hub_id INT PRIMARY KEY,
                hub_code VARCHAR(16) NOT NULL UNIQUE,
                hub_name VARCHAR(100) NOT NULL,
                city VARCHAR(50) NOT NULL,
                province VARCHAR(50) NOT NULL,
                region_zone VARCHAR(20) NOT NULL,
                created_at TIMESTAMP NOT NULL
            );
            CREATE TABLE customers_ops (
                customer_id INT PRIMARY KEY,
                company_name VARCHAR(120) NOT NULL,
                customer_tier VARCHAR(20) NOT NULL,
                primary_hub_id INT NOT NULL
            );
            """
        )
        if include_pii:
            cur.execute(
                """
                CREATE TABLE customers_billing_pii (
                    customer_id INT PRIMARY KEY,
                    tax_ntn VARCHAR(25) NOT NULL UNIQUE,
                    credit_limit_pkr NUMERIC(14,2) NOT NULL,
                    contact_email VARCHAR(120) NOT NULL,
                    created_at TIMESTAMP NOT NULL
                );
                """
            )
        cur.execute(
            f"""
            CREATE TABLE shipments_{hub_tag} (
                shipment_id BIGINT PRIMARY KEY,
                tracking_number VARCHAR(32) NOT NULL UNIQUE,
                customer_id INT NOT NULL,
                origin_hub_id INT NOT NULL CHECK (origin_hub_id = {hub_id}),
                dest_hub_id INT NOT NULL,
                reefer_id INT NULL,
                cargo_category VARCHAR(20) NOT NULL,
                req_min_temp_c NUMERIC(5,2) NOT NULL,
                req_max_temp_c NUMERIC(5,2) NOT NULL,
                cargo_weight_kg NUMERIC(10,2) NOT NULL,
                declared_value_pkr NUMERIC(14,2) NOT NULL,
                freight_fee_pkr NUMERIC(12,2) NOT NULL,
                sla_deadline_utc TIMESTAMP NOT NULL,
                shipment_status VARCHAR(20) NOT NULL,
                breach_count INT NOT NULL,
                created_at TIMESTAMP NOT NULL,
                dispatched_at TIMESTAMP NULL,
                delivered_at TIMESTAMP NULL
            );
            CREATE TABLE cargo_manifests_{hub_tag} (
                manifest_id BIGINT PRIMARY KEY,
                shipment_id BIGINT NOT NULL UNIQUE REFERENCES shipments_{hub_tag}(shipment_id),
                customs_code VARCHAR(30) NOT NULL,
                total_packages INT NOT NULL,
                gross_weight_kg NUMERIC(10,2) NOT NULL,
                billing_amount_pkr NUMERIC(12,2) NOT NULL,
                payment_status VARCHAR(20) NOT NULL,
                issued_at TIMESTAMP NOT NULL
            );
            """
        )
    c.commit()


def main() -> None:
    safe_stop_all()
    if os.path.exists(CLUSTER_DIR):
        shutil.rmtree(CLUSTER_DIR)
    os.makedirs(CLUSTER_DIR, exist_ok=True)

    try:
        log("=== PART 5: DISTRIBUTED POSTGRESQL (3-NODE CLUSTER) LIVE SUITE ===")
        for n in NODES:
            d = init_node(n)
            pg_ctl(d, "start", os.path.join(d, "pg.log"))
            with conn(n["port"], "postgres", autocommit=True) as c:
                c.execute(f"CREATE DATABASE {n['db']};")
        log("Started 3 PostgreSQL nodes: KHI(5431), LHR(5432), ISB(5433).")

        log("\n=== PART 5.1: FRAGMENTATION & SEED-9 LOADING ===")
        t_load0 = time.perf_counter()
        conns = {n["hub_id"]: conn(n["port"], n["db"]) for n in NODES}
        for hid, c in conns.items():
            create_frag_schema(c, hid, include_pii=(hid == 2))

        with open(os.path.join(RAW_DIR, "01_hubs.tsv"), "r", encoding="utf-8") as f:
            hub_rows = [line.rstrip("\n").split("\t") for line in f]
        for c in conns.values():
            with c.cursor().copy("COPY hubs FROM STDIN") as cp:
                for r in hub_rows:
                    cp.write_row(r)

        cust_ops_rows = []
        cust_pii_rows = []
        with open(os.path.join(RAW_DIR, "04_customers.tsv"), "r", encoding="utf-8") as f:
            for line in f:
                p = line.rstrip("\n").split("\t")
                cust_ops_rows.append((p[0], p[1], p[2], p[3]))
                cust_pii_rows.append((p[0], p[4], p[5], p[6], p[7]))

        for c in conns.values():
            with c.cursor().copy("COPY customers_ops FROM STDIN") as cp:
                for r in cust_ops_rows:
                    cp.write_row(r)
        with conns[2].cursor().copy("COPY customers_billing_pii FROM STDIN") as cp:
            for r in cust_pii_rows:
                cp.write_row(r)

        ship_hub_map: dict[str, int] = {}
        hub_tag = {1: "khi", 2: "lhr", 3: "isb"}
        with ExitStack() as stack:
            ship_copies = {
                hid: stack.enter_context(conns[hid].cursor().copy(f"COPY shipments_{hub_tag[hid]} FROM STDIN"))
                for hid in (1, 2, 3)
            }
            with open(os.path.join(RAW_DIR, "05_shipments.tsv"), "r", encoding="utf-8") as f:
                for line in f:
                    p = line.rstrip("\n").split("\t")
                    orig = int(p[3])
                    ship_hub_map[p[0]] = orig
                    row = [None if x == "" else x for x in p]
                    ship_copies[orig].write_row(row)

        with ExitStack() as stack:
            man_copies = {
                hid: stack.enter_context(conns[hid].cursor().copy(f"COPY cargo_manifests_{hub_tag[hid]} FROM STDIN"))
                for hid in (1, 2, 3)
            }
            with open(os.path.join(RAW_DIR, "07_cargo_manifests.tsv"), "r", encoding="utf-8") as f:
                for line in f:
                    p = line.rstrip("\n").split("\t")
                    orig = ship_hub_map[p[1]]
                    man_copies[orig].write_row(p)

        for c in conns.values():
            c.commit()
            c.close()

        log(f"Loaded Seed-9 fragments across 3 sites in {time.perf_counter() - t_load0:.2f}s.")

        ship_counts = {}
        man_counts = {}
        id_sets = {}
        for n in NODES:
            hid = n["hub_id"]
            tag = hub_tag[hid]
            with conn(n["port"], n["db"]) as c:
                sc = c.execute(f"SELECT COUNT(*) FROM shipments_{tag}").fetchone()[0]
                mc = c.execute(f"SELECT COUNT(*) FROM cargo_manifests_{tag}").fetchone()[0]
                ship_counts[tag] = sc
                man_counts[tag] = mc
                id_sets[tag] = set(r[0] for r in c.execute(f"SELECT shipment_id FROM shipments_{tag}").fetchall())
                if hid == 2:
                    recon_cust = c.execute(
                        "SELECT COUNT(*) FROM customers_ops o JOIN customers_billing_pii b USING (customer_id)"
                    ).fetchone()[0]
        overlap_12 = len(id_sets["khi"] & id_sets["lhr"])
        overlap_23 = len(id_sets["lhr"] & id_sets["isb"])
        overlap_13 = len(id_sets["khi"] & id_sets["isb"])
        log(f"Shipments Fragments: KHI={ship_counts['khi']:,}, LHR={ship_counts['lhr']:,}, ISB={ship_counts['isb']:,} | Sum={sum(ship_counts.values()):,} (Expected 110,000)")
        log(f"Manifests Derived:   KHI={man_counts['khi']:,}, LHR={man_counts['lhr']:,}, ISB={man_counts['isb']:,} | Sum={sum(man_counts.values()):,} (Expected 90,000)")
        log(f"Disjointness Check:  Overlaps KHI^LHR={overlap_12}, LHR^ISB={overlap_23}, KHI^ISB={overlap_13}")
        log(f"Vertical Customers Reconstruction (ops JOIN billing_pii at LHR): {recon_cust:,} (Expected 12,000)")

        log("\n=== PART 5.2: LOGICAL REPLICATION & MEASURED CROSS-NODE LAG ===")
        with conn(5431, "crlp_khi", autocommit=True) as c1:
            c1.execute("CREATE PUBLICATION pub_khi_shipments FOR TABLE shipments_khi;")

        rep_ddl = """
        CREATE TABLE IF NOT EXISTS shipments_khi (
            shipment_id BIGINT PRIMARY KEY,
            tracking_number VARCHAR(32) NOT NULL UNIQUE,
            customer_id INT NOT NULL,
            origin_hub_id INT NOT NULL,
            dest_hub_id INT NOT NULL,
            reefer_id INT NULL,
            cargo_category VARCHAR(20) NOT NULL,
            req_min_temp_c NUMERIC(5,2) NOT NULL,
            req_max_temp_c NUMERIC(5,2) NOT NULL,
            cargo_weight_kg NUMERIC(10,2) NOT NULL,
            declared_value_pkr NUMERIC(14,2) NOT NULL,
            freight_fee_pkr NUMERIC(12,2) NOT NULL,
            sla_deadline_utc TIMESTAMP NOT NULL,
            shipment_status VARCHAR(20) NOT NULL,
            breach_count INT NOT NULL,
            created_at TIMESTAMP NOT NULL,
            dispatched_at TIMESTAMP NULL,
            delivered_at TIMESTAMP NULL
        );
        """
        for port, db, sub_name in [(5432, "crlp_lhr", "sub_lhr_khi"), (5433, "crlp_isb", "sub_isb_khi")]:
            with conn(port, db, autocommit=True) as csub:
                csub.execute(rep_ddl)
                csub.execute(
                    f"CREATE SUBSCRIPTION {sub_name} "
                    f"CONNECTION 'host=127.0.0.1 port=5431 dbname=crlp_khi user=postgres' "
                    f"PUBLICATION pub_khi_shipments WITH (copy_data = false);"
                )
        time.sleep(1.5)

        lags_lhr: list[float] = []
        lags_isb: list[float] = []
        with conn(5431, "crlp_khi") as c_pub, conn(5432, "crlp_lhr", autocommit=True) as c_lhr, conn(5433, "crlp_isb", autocommit=True) as c_isb:
            for i in range(1, 16):
                sid = 990000 + i
                t_send = time.perf_counter()
                c_pub.execute(
                    """
                    INSERT INTO shipments_khi VALUES (
                        %s, %s, 1, 1, 2, 1, 'VACCINE', -22.0, -15.0, 4500.0,
                        2500000.00, 195000.00, NOW() + INTERVAL '48 hours', 'BOOKED', 0, NOW(), NULL, NULL
                    )
                    """,
                    (sid, f"CRLP-REP-{sid}"),
                )
                c_pub.commit()
                got_lhr = None
                got_isb = None
                while got_lhr is None or got_isb is None:
                    if got_lhr is None:
                        if c_lhr.execute("SELECT 1 FROM shipments_khi WHERE shipment_id = %s", (sid,)).fetchone():
                            got_lhr = (time.perf_counter() - t_send) * 1000.0
                    if got_isb is None:
                        if c_isb.execute("SELECT 1 FROM shipments_khi WHERE shipment_id = %s", (sid,)).fetchone():
                            got_isb = (time.perf_counter() - t_send) * 1000.0
                    if (time.perf_counter() - t_send) > 10.0:
                        raise TimeoutError(f"Replication timeout for shipment_id={sid}")
                    time.sleep(0.001)
                lags_lhr.append(got_lhr)
                lags_isb.append(got_isb)

        def fmt_stats(arr: list[float]) -> str:
            s = sorted(arr)
            p95 = s[int(0.95 * len(s)) - 1]
            return f"min={min(s):.2f} ms, avg={statistics.mean(s):.2f} ms, p95={p95:.2f} ms, max={max(s):.2f} ms"

        log(f"Measured Logical Replication Lag (KHI->LHR, 15 writes): {fmt_stats(lags_lhr)}")
        log(f"Measured Logical Replication Lag (KHI->ISB, 15 writes): {fmt_stats(lags_isb)}")

        log("\n=== PART 5.3: 3-SITE DISTRIBUTED JOINS (postgres_fdw on LHR Coordinator) ===")
        with conn(5432, "crlp_lhr", autocommit=True) as c2:
            c2.execute("CREATE EXTENSION IF NOT EXISTS postgres_fdw;")
            c2.execute("CREATE SERVER srv_khi FOREIGN DATA WRAPPER postgres_fdw OPTIONS (host '127.0.0.1', port '5431', dbname 'crlp_khi', use_remote_estimate 'true');")
            c2.execute("CREATE SERVER srv_isb FOREIGN DATA WRAPPER postgres_fdw OPTIONS (host '127.0.0.1', port '5433', dbname 'crlp_isb', use_remote_estimate 'true');")
            c2.execute("CREATE USER MAPPING FOR postgres SERVER srv_khi OPTIONS (user 'postgres');")
            c2.execute("CREATE USER MAPPING FOR postgres SERVER srv_isb OPTIONS (user 'postgres');")

            for srv, tag in [("srv_khi", "khi"), ("srv_isb", "isb")]:
                c2.execute(
                    f"""
                    CREATE FOREIGN TABLE ft_shipments_{tag} (
                        shipment_id BIGINT, tracking_number VARCHAR(32), customer_id INT,
                        origin_hub_id INT, dest_hub_id INT, reefer_id INT,
                        cargo_category VARCHAR(20), req_min_temp_c NUMERIC(5,2), req_max_temp_c NUMERIC(5,2),
                        cargo_weight_kg NUMERIC(10,2), declared_value_pkr NUMERIC(14,2), freight_fee_pkr NUMERIC(12,2),
                        sla_deadline_utc TIMESTAMP, shipment_status VARCHAR(20), breach_count INT,
                        created_at TIMESTAMP, dispatched_at TIMESTAMP, delivered_at TIMESTAMP
                    ) SERVER {srv} OPTIONS (schema_name 'public', table_name 'shipments_{tag}');
                    CREATE FOREIGN TABLE ft_manifests_{tag} (
                        manifest_id BIGINT, shipment_id BIGINT, customs_code VARCHAR(30),
                        total_packages INT, gross_weight_kg NUMERIC(10,2),
                        billing_amount_pkr NUMERIC(12,2), payment_status VARCHAR(20), issued_at TIMESTAMP
                    ) SERVER {srv} OPTIONS (schema_name 'public', table_name 'cargo_manifests_{tag}');
                    """
                )

            naive_sql = """
            EXPLAIN (ANALYZE, BUFFERS)
            SELECT s.origin_hub_id, s.cargo_category, COUNT(*), SUM(m.billing_amount_pkr)
            FROM (
                SELECT shipment_id, customer_id, origin_hub_id, cargo_category, shipment_status, declared_value_pkr FROM ft_shipments_khi
                UNION ALL
                SELECT shipment_id, customer_id, origin_hub_id, cargo_category, shipment_status, declared_value_pkr FROM shipments_lhr
                UNION ALL
                SELECT shipment_id, customer_id, origin_hub_id, cargo_category, shipment_status, declared_value_pkr FROM ft_shipments_isb
            ) s
            JOIN (
                SELECT shipment_id, billing_amount_pkr FROM ft_manifests_khi
                UNION ALL
                SELECT shipment_id, billing_amount_pkr FROM cargo_manifests_lhr
                UNION ALL
                SELECT shipment_id, billing_amount_pkr FROM ft_manifests_isb
            ) m ON m.shipment_id = s.shipment_id
            JOIN customers_billing_pii cb ON cb.customer_id = s.customer_id
            WHERE s.shipment_status = 'BREACHED'
              AND s.cargo_category IN ('VACCINE', 'PHARMA')
              AND cb.credit_limit_pkr >= 15000000
            GROUP BY s.origin_hub_id, s.cargo_category;
            """
            t_n0 = time.perf_counter()
            naive_plan = c2.execute(naive_sql).fetchall()
            naive_ms = (time.perf_counter() - t_n0) * 1000.0
            log(f"FDW Strategy 1 (Naive Ship-Whole) Elapsed: {naive_ms:.2f} ms")
            for r in naive_plan:
                if "Execution Time" in r[0] or "Planning Time" in r[0] or "Foreign Scan" in r[0]:
                    log("  " + r[0])

            local_sql = """
            EXPLAIN (ANALYZE, BUFFERS)
            WITH high_credit AS (
                SELECT customer_id FROM customers_billing_pii WHERE credit_limit_pkr >= 15000000
            ),
            all_site_hits AS (
                SELECT s.origin_hub_id, s.cargo_category, s.customer_id, m.billing_amount_pkr
                FROM ft_shipments_khi s
                JOIN ft_manifests_khi m ON m.shipment_id = s.shipment_id
                WHERE s.shipment_status = 'BREACHED' AND s.cargo_category IN ('VACCINE', 'PHARMA')
                UNION ALL
                SELECT s.origin_hub_id, s.cargo_category, s.customer_id, m.billing_amount_pkr
                FROM shipments_lhr s
                JOIN cargo_manifests_lhr m ON m.shipment_id = s.shipment_id
                WHERE s.shipment_status = 'BREACHED' AND s.cargo_category IN ('VACCINE', 'PHARMA')
                UNION ALL
                SELECT s.origin_hub_id, s.cargo_category, s.customer_id, m.billing_amount_pkr
                FROM ft_shipments_isb s
                JOIN ft_manifests_isb m ON m.shipment_id = s.shipment_id
                WHERE s.shipment_status = 'BREACHED' AND s.cargo_category IN ('VACCINE', 'PHARMA')
            )
            SELECT a.origin_hub_id, a.cargo_category, COUNT(*), SUM(a.billing_amount_pkr)
            FROM all_site_hits a
            JOIN high_credit hc ON hc.customer_id = a.customer_id
            GROUP BY a.origin_hub_id, a.cargo_category;
            """
            t_l0 = time.perf_counter()
            local_plan = c2.execute(local_sql).fetchall()
            local_ms = (time.perf_counter() - t_l0) * 1000.0
            log(f"FDW Strategy 2 (Localized Pushdown + Co-Located Site Join) Elapsed: {local_ms:.2f} ms")
            for r in local_plan:
                if "Execution Time" in r[0] or "Planning Time" in r[0] or "Foreign Scan" in r[0]:
                    log("  " + r[0])

        log("\n=== PART 5.4: DISTRIBUTED TWO-PHASE COMMIT (2PC) ===")
        with conn(5431, "crlp_khi") as c1, conn(5432, "crlp_lhr") as c2:
            c1.execute(
                "INSERT INTO shipments_khi VALUES (995001, 'CRLP-2PC-995001', 1, 1, 2, 1, 'VACCINE', -22, -15, 5000, 3000000, 220000, NOW() + INTERVAL '24 hours', 'BOOKED', 0, NOW(), NULL, NULL)"
            )
            c1.execute("PREPARE TRANSACTION 'crlp_2pc_ok'")
            c2.execute(
                "INSERT INTO shipments_lhr VALUES (995002, 'CRLP-2PC-995002', 2, 2, 1, 2, 'PHARMA', 2, 8, 4000, 1800000, 175000, NOW() + INTERVAL '24 hours', 'BOOKED', 0, NOW(), NULL, NULL)"
            )
            c2.execute("PREPARE TRANSACTION 'crlp_2pc_ok'")

        with conn(5431, "crlp_khi", autocommit=True) as c1a, conn(5432, "crlp_lhr", autocommit=True) as c2a:
            p1 = c1a.execute("SELECT gid, database FROM pg_prepared_xacts WHERE gid = 'crlp_2pc_ok'").fetchall()
            p2 = c2a.execute("SELECT gid, database FROM pg_prepared_xacts WHERE gid = 'crlp_2pc_ok'").fetchall()
            log(f"2PC Phase-1 Prepared State: KHI={p1}, LHR={p2}")
            c1a.execute("COMMIT PREPARED 'crlp_2pc_ok'")
            c2a.execute("COMMIT PREPARED 'crlp_2pc_ok'")
            cnt1 = c1a.execute("SELECT COUNT(*) FROM shipments_khi WHERE shipment_id = 995001").fetchone()[0]
            cnt2 = c2a.execute("SELECT COUNT(*) FROM shipments_lhr WHERE shipment_id = 995002").fetchone()[0]
            log(f"2PC Phase-2 COMMIT PREPARED Verified: KHI(995001)={cnt1}, LHR(995002)={cnt2}")

        with conn(5431, "crlp_khi") as c1:
            c1.execute(
                "INSERT INTO shipments_khi VALUES (995003, 'CRLP-2PC-995003', 1, 1, 2, 1, 'VACCINE', -22, -15, 5000, 3000000, 220000, NOW() + INTERVAL '24 hours', 'BOOKED', 0, NOW(), NULL, NULL)"
            )
            c1.execute("PREPARE TRANSACTION 'crlp_2pc_fail'")
        try:
            with conn(5432, "crlp_lhr") as c2:
                c2.execute(
                    "INSERT INTO shipments_lhr VALUES (995004, 'CRLP-2PC-995004', 2, 99, 1, 2, 'PHARMA', 2, 8, 4000, 1800000, 175000, NOW() + INTERVAL '24 hours', 'BOOKED', 0, NOW(), NULL, NULL)"
                )
                c2.execute("PREPARE TRANSACTION 'crlp_2pc_fail'")
        except Exception as exc:
            log(f"2PC Phase-1 Failure on LHR caught: {str(exc).splitlines()[0]}")
            with conn(5431, "crlp_khi", autocommit=True) as c1a:
                c1a.execute("ROLLBACK PREPARED 'crlp_2pc_fail'")
                left = c1a.execute("SELECT COUNT(*) FROM shipments_khi WHERE shipment_id = 995003").fetchone()[0]
                log(f"2PC Coordinator issued ROLLBACK PREPARED on KHI -> remaining rows for 995003 = {left}")

        log("\n=== PART 5.5: NODE FAILURE & NETWORK PARTITION RECOVERY ===")
        isb_dir = os.path.join(CLUSTER_DIR, "node3_isb")
        pg_ctl(isb_dir, "stop_fast")
        log("Stopped node3_isb (port 5433).")
        with conn(5431, "crlp_khi", autocommit=True) as c1a, conn(5432, "crlp_lhr", autocommit=True) as c2a:
            khi_ok = c1a.execute("SELECT COUNT(*) FROM shipments_khi").fetchone()[0]
            lhr_ok = c2a.execute("SELECT COUNT(*) FROM shipments_lhr").fetchone()[0]
            log(f"During ISB outage: local queries succeed -> KHI={khi_ok:,}, LHR={lhr_ok:,}")
            try:
                c2a.execute("SELECT COUNT(*) FROM ft_shipments_isb").fetchone()
            except Exception as fdw_err:
                log(f"3-site FDW query to stopped ISB blocked (CP): {str(fdw_err).splitlines()[0]}")

            c2a.execute("ALTER SUBSCRIPTION sub_lhr_khi DISABLE;")
            c1a.execute(
                "INSERT INTO shipments_khi VALUES (999901, 'CRLP-PART-999901', 1, 1, 3, 1, 'VACCINE', -22, -15, 4200, 2100000, 180000, NOW() + INTERVAL '24 hours', 'BOOKED', 0, NOW(), NULL, NULL)"
            )
            stale_cnt = c2a.execute("SELECT COUNT(*) FROM shipments_khi WHERE shipment_id = 999901").fetchone()[0]
            log(f"During KHI<->LHR partition: KHI committed 999901, LHR replica stale read = {stale_cnt} rows.")

            c2a.execute("ALTER SUBSCRIPTION sub_lhr_khi ENABLE;")
            pg_ctl(isb_dir, "start", os.path.join(isb_dir, "pg.log"))
            with conn(5433, "crlp_isb", autocommit=True) as c3a:
                t_heal = time.perf_counter()
                while True:
                    c2_has = c2a.execute("SELECT COUNT(*) FROM shipments_khi WHERE shipment_id = 999901").fetchone()[0]
                    c3_has = c3a.execute("SELECT COUNT(*) FROM shipments_khi WHERE shipment_id = 999901").fetchone()[0]
                    if c2_has == 1 and c3_has == 1:
                        break
                    if (time.perf_counter() - t_heal) > 15.0:
                        raise TimeoutError("Partition heal WAL catchup timeout")
                    time.sleep(0.05)
                log(f"Partition healed & ISB restarted -> WAL catch-up converged 999901 on LHR & ISB in {(time.perf_counter() - t_heal)*1000:.1f} ms.")

        log("\n=== PART 5.6: PHYSICAL STREAMING REPLICA FAILOVER (5431 -> 5434) ===")
        basebackup = os.path.join(PG_BIN, "pg_basebackup.exe")
        run_cmd([basebackup, "-h", "127.0.0.1", "-p", "5431", "-U", "postgres", "-D", STANDBY_DIR, "-R", "-X", "stream", "--no-sync"])
        with open(os.path.join(STANDBY_DIR, "postgresql.conf"), "a", encoding="utf-8") as f:
            f.write(f"\nport = {STANDBY_PORT}\n")
        pg_ctl(STANDBY_DIR, "start", os.path.join(STANDBY_DIR, "pg.log"))

        with conn(STANDBY_PORT, "crlp_khi", autocommit=True) as csb, conn(5431, "crlp_khi", autocommit=True) as c1a:
            in_rec = csb.execute("SELECT pg_is_in_recovery()").fetchone()[0]
            log(f"Standby node (5434) started; pg_is_in_recovery() = {in_rec}")
            c1a.execute(
                "INSERT INTO shipments_khi VALUES (999950, 'CRLP-FAIL-999950', 1, 1, 2, 1, 'PHARMA', 2, 8, 3000, 1200000, 140000, NOW() + INTERVAL '24 hours', 'BOOKED', 0, NOW(), NULL, NULL)"
            )
            t_sync = time.perf_counter()
            while csb.execute("SELECT COUNT(*) FROM shipments_khi WHERE shipment_id = 999950").fetchone()[0] == 0:
                if (time.perf_counter() - t_sync) > 10.0:
                    raise TimeoutError("Streaming standby sync timeout")
                time.sleep(0.02)
            log(f"Pre-failover write 999950 streamed to standby (5434) in {(time.perf_counter() - t_sync)*1000:.1f} ms.")

        khi_dir = os.path.join(CLUSTER_DIR, "node1_khi")
        pg_ctl(khi_dir, "stop_immediate")
        t_fail0 = time.perf_counter()
        pg_ctl(STANDBY_DIR, "promote")
        with conn(STANDBY_PORT, "crlp_khi", autocommit=True) as csb:
            while csb.execute("SELECT pg_is_in_recovery()").fetchone()[0]:
                time.sleep(0.02)
            failover_ms = (time.perf_counter() - t_fail0) * 1000.0
            csb.execute(
                "INSERT INTO shipments_khi VALUES (999951, 'CRLP-FAIL-999951', 1, 1, 2, 1, 'PHARMA', 2, 8, 3100, 1250000, 145000, NOW() + INTERVAL '24 hours', 'BOOKED', 0, NOW(), NULL, NULL)"
            )
            cnt_post = csb.execute("SELECT COUNT(*) FROM shipments_khi WHERE shipment_id IN (999950, 999951)").fetchone()[0]
            log(f"Primary 5431 crashed (immediate) -> Standby 5434 promoted in {failover_ms:.1f} ms! Post-failover writes verified ({cnt_post}/2 rows).")
    finally:
        safe_stop_all()
        if os.path.exists(STANDBY_DIR):
            shutil.rmtree(STANDBY_DIR, ignore_errors=True)
        os.makedirs(os.path.dirname(LOG_OUT), exist_ok=True)
        with open(LOG_OUT, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(log_lines) + "\n")


if __name__ == "__main__":
    main()