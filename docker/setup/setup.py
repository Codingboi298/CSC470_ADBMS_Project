"""Creates the schemas and loads the Seed-9 data into every CRLP database.

Safe to run on every start. Each PostgreSQL database is created and loaded in one
transaction, so it is either complete or still empty, and complete ones are skipped.

crlp_seed is an untouched copy of the freshly loaded core database. The course tests
copy it, so they never change crlp_core.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from psycopg import sql
from pymongo import ASCENDING, DESCENDING, GEOSPHERE

import verify
from common import HUBS, core, mongo, pg
from passwords import make_hash

APP = Path(__file__).resolve().parent
RAW = APP / "03_Data_Generator" / "raw_data"
SQL = APP / "02_Relational_SQL"
CORE_SCHEMA = SQL / "01_schema_3nf.sql"
# Installed after the load, so the triggers do not fire for historic rows
CORE_PROGRAMS = [SQL / "03_views_procs_triggers.sql", SQL / "04_business_logic.sql", SQL / "07_spoilage_prevention.sql"]
CORE_PORTALS = SQL / "09_company_portals.sql"
CORE_INDEXES = APP / "04_Indexing_and_Optimization" / "recommended_indexes.sql"
HUB_SCHEMA = APP / "06_Distributed_and_NoSQL" / "hub_schema.sql"
HUB_LINKS = APP / "06_Distributed_and_NoSQL" / "hub_links.sql"
BILLING_SCHEMA = APP / "06_Distributed_and_NoSQL" / "hub_schema_lhr_billing.sql"
TAGS = [hub["tag"] for hub in HUBS]

# name, role, and for some the customer, driver or hub they belong to
SAMPLE_USERS = [
    ("dispatcher", "DISPATCHER", None, None, None), ("compliance", "COMPLIANCE", None, None, None), ("manager", "MANAGER", None, None, 1),
    ("admin", "ADMIN", None, None, None), ("customer", "CUSTOMER", 759, None, None), ("customer2", "CUSTOMER", 75, None, None),
    ("driver", "DRIVER", None, 1, None), ("driver2", "DRIVER", None, 4, None), ("hub", "HUB", None, None, 1), ("fleet", "FLEET", None, None, None),
    ("finance", "FINANCE", None, None, None), ("executive", "EXECUTIVE", None, None, None),
]

# Parents before children, so foreign keys hold while loading.
# The last value is the identity column to move past the loaded rows.
CORE_TABLES = [
    ("hubs", "01_hubs.tsv", None),
    ("loading_docks", "02_loading_docks.tsv", "dock_id"),
    ("reefer_units", "03_reefer_units.tsv", "reefer_id"),
    ("customers", "04_customers.tsv", "customer_id"),
    ("shipments", "05_shipments.tsv", "shipment_id"),
    ("dock_reservations", "06_dock_reservations.tsv", "reservation_id"),
    ("cargo_manifests", "07_cargo_manifests.tsv", "manifest_id"),
    ("coldchain_telemetry_logs", "08_telemetry_logs.tsv", "telemetry_id"),
    ("compliance_breach_alerts", "09_breach_alerts.tsv", "alert_id"),
    ("dock_audit_log", "10_dock_audit_log.tsv", "audit_id"),
]


def generate_data() -> None:
    done = RAW / ".complete"
    if done.exists():
        print("Data files: already generated.")
        return
    subprocess.run([sys.executable, str(APP / "03_Data_Generator" / "generate_dataset.py")], check=True)
    done.touch()


def is_loaded(conn) -> bool:
    return conn.execute("SELECT to_regclass('setup_meta.load_state') IS NOT NULL").fetchone()[0]


def sql_part(path: Path, name: str) -> str:
    """Returns the block that follows "-- @part <name>" in a SQL file."""
    parts = re.split(r"^-- @part (\w+).*$", path.read_text(encoding="utf-8"), flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2]))[name]


def mark_loaded(conn) -> None:
    conn.execute("CREATE SCHEMA setup_meta")
    conn.execute("CREATE TABLE setup_meta.load_state (completed_at timestamptz NOT NULL DEFAULT now())")
    conn.execute("INSERT INTO setup_meta.load_state DEFAULT VALUES")


def analyze(host: str, db: str) -> None:
    with pg(host, db, autocommit=True) as conn:
        conn.execute("VACUUM (ANALYZE)")


def load_core() -> None:
    started = time.perf_counter()
    with core() as conn:
        if is_loaded(conn):
            print("Core database: already loaded.")
            return
        conn.execute(CORE_SCHEMA.read_text(encoding="utf-8"))
        copy_sql = sql.SQL("COPY {} FROM STDIN WITH (FORMAT text, NULL '')")
        for table, filename, id_column in CORE_TABLES:
            t0 = time.perf_counter()
            with conn.cursor() as cur:
                with cur.copy(copy_sql.format(sql.Identifier(table))) as copy, open(RAW / filename, "rb") as f:
                    while chunk := f.read(1 << 20):
                        copy.write(chunk)
                rows = cur.rowcount
                if id_column:
                    highest = cur.execute(
                        sql.SQL("SELECT max({}) FROM {}").format(sql.Identifier(id_column), sql.Identifier(table))
                    ).fetchone()[0]
                    cur.execute("SELECT setval(pg_get_serial_sequence(%s, %s), %s)", (table, id_column, highest))
            print(f"  {table:<26}{rows:>9,} rows {time.perf_counter() - t0:6.2f}s")
        for path in CORE_PROGRAMS:
            conn.execute(path.read_text(encoding="utf-8"))
        mark_loaded(conn)
    analyze("core_db", "crlp_core")
    print(f"Core database: loaded in {time.perf_counter() - started:.2f}s.")


def finish_core() -> None:
    """Keeps an untouched copy for the tests, then adds the recommended indexes."""
    with pg("core_db", "postgres", autocommit=True) as conn:
        done, partial = conn.execute(
            "SELECT count(*) FILTER (WHERE datistemplate), count(*) FILTER (WHERE NOT datistemplate)"
            " FROM pg_database WHERE datname = 'crlp_seed'"
        ).fetchone()
        if not done:
            if partial:  # a copy that was interrupted before it was marked complete
                conn.execute("DROP DATABASE crlp_seed")
            conn.execute("CREATE DATABASE crlp_seed TEMPLATE crlp_core")
            conn.execute("ALTER DATABASE crlp_seed IS_TEMPLATE true")
            print("Core database: seed copy kept for tests.")
    with core(autocommit=True) as conn:
        if conn.execute("SELECT to_regclass('mv_hub_monthly_telemetry') IS NULL").fetchone()[0]:
            with conn.transaction():
                conn.execute(CORE_INDEXES.read_text(encoding="utf-8"))
            conn.execute("VACUUM (ANALYZE)")
            print("Core database: recommended indexes added.")


def add_portals() -> None:
    """The tables for customers, drivers and managers. Also added to a database that was loaded before they existed."""
    with core() as conn:
        if conn.execute("SELECT to_regclass('driver_trips') IS NOT NULL").fetchone()[0]:
            return
        conn.execute(CORE_PORTALS.read_text(encoding="utf-8"))
    with core(autocommit=True) as conn:
        conn.execute("ANALYZE")
    print("Core database: portals added.")


def create_demo_database() -> None:
    """A small database of its own for the Database lab. Its account can open no other database."""
    with pg("core_db", "postgres", autocommit=True) as conn:
        if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname = 'crlp_demo'").fetchone():
            conn.execute("CREATE ROLE crlp_demo")
        conn.execute(sql.SQL("ALTER ROLE crlp_demo LOGIN PASSWORD {}").format(sql.Literal(os.environ["DEMO_DB_PASSWORD"])))
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname = 'crlp_demo'").fetchone():
            conn.execute("CREATE DATABASE crlp_demo OWNER crlp_demo")
        conn.execute("REVOKE CONNECT ON DATABASE crlp_core, crlp_seed, crlp_demo, postgres, template1 FROM PUBLIC")
        conn.execute("GRANT CONNECT ON DATABASE crlp_core TO crlp_api, crlp_worker")


def create_service_logins() -> None:
    """The API and the worker get their own accounts, with only the rights they need."""
    for host, db in [("core_db", "crlp_core"), *((hub["host"], hub["db"]) for hub in HUBS)]:
        with pg(host, db) as conn:
            for role, variable in (("crlp_api", "API_DB_PASSWORD"), ("crlp_worker", "WORKER_DB_PASSWORD")):
                if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone():
                    conn.execute(sql.SQL("CREATE ROLE {}").format(sql.Identifier(role)))
                conn.execute(sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(role), sql.Literal(os.environ[variable])))
                conn.execute(sql.SQL("GRANT pg_monitor TO {}").format(sql.Identifier(role)))  # for the system status page


def create_users() -> None:
    """Sample users for every role. They share the password APP_PASSWORD from .env."""
    with core() as conn:
        known = {row[0] for row in conn.execute("SELECT username FROM app_users")}
        missing = [user for user in SAMPLE_USERS if user[0] not in known]
        for username, role, customer_id, driver_id, hub_id in missing:
            conn.execute("INSERT INTO app_users (username, password_hash, role, customer_id, driver_id, hub_id) VALUES (%s, %s, %s, %s, %s, %s)",
                         (username, make_hash(os.environ["APP_PASSWORD"]), role, customer_id, driver_id, hub_id))
        conn.execute("UPDATE app_users SET hub_id = 1 WHERE username = 'manager' AND hub_id IS NULL")  # added before users had a hub
    if missing:
        print(f"Core database: {len(missing)} sample users created (password: APP_PASSWORD in .env).")


def read_rows(filename: str):
    with open(RAW / filename, encoding="utf-8") as f:
        for line in f:
            yield [value or None for value in line.rstrip("\n").split("\t")]


def load_hub(hub: dict) -> None:
    started = time.perf_counter()
    tag, hub_id = hub["tag"], hub["hub_id"]
    with pg(hub["host"], hub["db"]) as conn:
        if is_loaded(conn):
            print(f"Hub {tag.upper()}: already loaded.")
            return
        conn.execute(sql_part(HUB_SCHEMA, "shared"))
        for other in HUBS:
            conn.execute(sql_part(HUB_SCHEMA, "copied").replace(":hub_tag", other["tag"]).replace(":hub_id", str(other["hub_id"])))
        conn.execute(sql_part(HUB_SCHEMA, "own").replace(":hub_tag", tag))

        def copy_into(table: str, rows) -> None:
            with conn.cursor().copy(sql.SQL("COPY {} FROM STDIN").format(sql.Identifier(table))) as copy:
                for row in rows:
                    copy.write_row(row)

        copy_into("hubs", read_rows("01_hubs.tsv"))
        copy_into("customers_ops", (row[:4] for row in read_rows("04_customers.tsv")))
        if tag == "lhr":
            conn.execute(BILLING_SCHEMA.read_text(encoding="utf-8"))
            copy_into("customers_billing_pii", ([row[0], *row[4:]] for row in read_rows("04_customers.tsv")))

        local_shipments = [row for row in read_rows("05_shipments.tsv") if int(row[3]) == hub_id]
        local_ids = {row[0] for row in local_shipments}
        copy_into(f"shipments_{tag}", ([*row, 0] for row in local_shipments))
        copy_into(f"cargo_manifests_{tag}", (row for row in read_rows("07_cargo_manifests.tsv") if row[1] in local_ids))
        copy_into(f"dock_reservations_{tag}", ([*row, 0] for row in read_rows("06_dock_reservations.tsv") if int(row[2]) == hub_id))
        conn.execute(sql_part(HUB_LINKS, "publisher").replace("{own}", tag))
        mark_loaded(conn)
    analyze(hub["host"], hub["db"])
    print(f"Hub {tag.upper()}: loaded in {time.perf_counter() - started:.2f}s.")


def link_hubs() -> None:
    """Connects the hubs to each other: replication, quorum writes and remote tables."""
    started = time.perf_counter()
    password = os.environ["REPLICATION_PASSWORD"]
    created = 0
    for hub in HUBS:
        own = hub["tag"]
        peers = [other for other in HUBS if other is not hub]
        with pg(hub["host"], hub["db"], autocommit=True) as conn:
            for peer in peers:
                name = f"sub_{own}_from_{peer['tag']}"
                if conn.execute("SELECT 1 FROM pg_subscription WHERE subname = %s", (name,)).fetchone():
                    continue
                with pg(peer["host"], peer["db"], autocommit=True) as publisher:  # slot left by an interrupted run
                    publisher.execute("SELECT pg_drop_replication_slot(slot_name) FROM pg_replication_slots WHERE slot_name = %s", (name,))
                part = sql_part(HUB_LINKS, "subscriber")
                conn.execute(part.replace("{own}", own).replace("{peer}", peer["tag"]).replace("{password}", password))
                created += 1
    for hub in HUBS:  # wait for the first full copy
        with pg(hub["host"], hub["db"], autocommit=True) as conn:
            deadline = time.monotonic() + 120
            while conn.execute("SELECT count(*) FROM pg_subscription_rel WHERE srsubstate <> 'r'").fetchone()[0]:
                if time.monotonic() > deadline:
                    raise TimeoutError(f"Hub {hub['tag'].upper()} did not receive its copies in time.")
                time.sleep(0.5)
            own = hub["tag"]
            first, second = [tag for tag in TAGS if tag != own]
            quorum = sql_part(HUB_LINKS, "quorum").replace("{own}", own).replace("{peer1}", first).replace("{peer2}", second)
            for statement in re.findall(r"^ALTER SYSTEM .*;$", quorum, flags=re.MULTILINE):
                conn.execute(statement)  # ALTER SYSTEM must run on its own
            conn.execute("SELECT pg_reload_conf()")
            if created:
                conn.execute("VACUUM (ANALYZE)")
    with pg("pg_lhr", "crlp_lhr") as conn:
        for peer in ("khi", "isb"):
            if conn.execute("SELECT 1 FROM pg_foreign_server WHERE srvname = %s", (f"srv_{peer}",)).fetchone() is None:
                conn.execute(sql_part(HUB_LINKS, "coordinator").replace("{peer}", peer).replace("{password}", password))
    print(f"Hub links: {created} replication links created in {time.perf_counter() - started:.2f}s." if created else "Hub links: already connected.")


def load_mongo() -> None:
    started = time.perf_counter()
    with mongo() as client:
        db = client["crlp_telemetry"]
        if db["setup_state"].find_one({"_id": "sensor_logs"}):
            print("MongoDB: already loaded.")
            return
        logs = db["sensor_logs"]
        logs.drop()  # clears a load that was interrupted before it was marked complete
        batch: list[dict] = []
        with open(RAW / "telemetry_nosql.jsonl", encoding="utf-8") as f:
            for line in f:
                doc = json.loads(line)
                for field in ("recorded_at_utc", "received_at_utc"):
                    doc[field] = datetime.fromisoformat(doc[field])
                batch.append(doc)
                if len(batch) == 5000:
                    logs.insert_many(batch, ordered=False)
                    batch = []
        if batch:
            logs.insert_many(batch, ordered=False)
        logs.create_index([("reefer_id", ASCENDING), ("recorded_at_utc", DESCENDING)], name="idx_reefer_rec")
        logs.create_index([("hub_id", ASCENDING), ("cargo_category", ASCENDING), ("is_duplicate", ASCENDING)], name="idx_hub_cat_dup")
        logs.create_index([("location", GEOSPHERE)], name="idx_geo_location")
        logs.create_index([("metrics.door_open", ASCENDING), ("hub_id", ASCENDING)], name="idx_door_hub")
        # One document per reading: truck, time and packet number identify it
        logs.create_index(
            [("reefer_id", ASCENDING), ("recorded_at_utc", ASCENDING), ("packet_seq_no", ASCENDING)],
            name="uq_reading", unique=True, partialFilterExpression={"is_duplicate": False},
        )
        db["setup_state"].insert_one({"_id": "sensor_logs"})
    print(f"MongoDB: loaded in {time.perf_counter() - started:.2f}s.")


def finish_mongo() -> None:
    """The services' own account and the index the sync worker reads by."""
    with mongo() as client:
        db = client["crlp_telemetry"]
        db["sensor_logs"].create_index([("sync_state", ASCENDING), ("_id", ASCENDING)], name="idx_waiting_for_sync", partialFilterExpression={"sync_state": "NEW"})
        db["sensor_logs"].create_index([("shipment_id", ASCENDING), ("recorded_at_utc", ASCENDING)], name="idx_shipment_time")
        command = "updateUser" if db.command("usersInfo", "crlp_app")["users"] else "createUser"
        db.command(command, "crlp_app", pwd=os.environ["MONGO_APP_PASSWORD"], roles=["readWrite"])
        own = client["crlp_demo"]  # the Database lab may read the sensor data, but not change it
        command = "updateUser" if own.command("usersInfo", "crlp_demo")["users"] else "createUser"
        own.command(command, "crlp_demo", pwd=os.environ["DEMO_DB_PASSWORD"], roles=["readWrite", {"role": "read", "db": "crlp_telemetry"}])


def main() -> int:
    started = time.perf_counter()
    print("=== CRLP setup ===")
    generate_data()
    create_service_logins()
    load_core()
    finish_core()
    add_portals()
    create_users()
    create_demo_database()
    for hub in HUBS:
        load_hub(hub)
    link_hubs()
    load_mongo()
    finish_mongo()
    print(f"=== Setup finished in {time.perf_counter() - started:.1f}s ===\n")
    return verify.main()


if __name__ == "__main__":
    raise SystemExit(main())
