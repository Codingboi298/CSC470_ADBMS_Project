"""Creates the schemas and loads the Seed-9 data into every CRLP database.

Safe to run on every start. Each PostgreSQL database is created and loaded in one
transaction, so it is either complete or still empty, and complete ones are skipped.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

from psycopg import sql
from pymongo import ASCENDING, DESCENDING, GEOSPHERE

import verify
from common import HUBS, core, mongo, pg

APP = Path(__file__).resolve().parent
RAW = APP / "03_Data_Generator" / "raw_data"
CORE_SCHEMA = APP / "02_Relational_SQL" / "01_schema_3nf.sql"
HUB_SCHEMA = APP / "06_Distributed_and_NoSQL" / "hub_schema.sql"
BILLING_SCHEMA = APP / "06_Distributed_and_NoSQL" / "hub_schema_lhr_billing.sql"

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
        mark_loaded(conn)
    analyze("core_db", "crlp_core")
    print(f"Core database: loaded in {time.perf_counter() - started:.2f}s.")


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
        ddl = HUB_SCHEMA.read_text(encoding="utf-8").replace(":hub_tag", tag).replace(":hub_id", str(hub_id))
        conn.execute(ddl)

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
        copy_into(f"shipments_{tag}", local_shipments)
        copy_into(f"cargo_manifests_{tag}", (row for row in read_rows("07_cargo_manifests.tsv") if row[1] in local_ids))
        copy_into(f"dock_reservations_{tag}", (row for row in read_rows("06_dock_reservations.tsv") if int(row[2]) == hub_id))
        mark_loaded(conn)
    analyze(hub["host"], hub["db"])
    print(f"Hub {tag.upper()}: loaded in {time.perf_counter() - started:.2f}s.")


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
                batch.append(json.loads(line))
                if len(batch) == 5000:
                    logs.insert_many(batch, ordered=False)
                    batch = []
        if batch:
            logs.insert_many(batch, ordered=False)
        logs.create_index([("reefer_id", ASCENDING), ("recorded_at_utc", DESCENDING)], name="idx_reefer_rec")
        logs.create_index([("hub_id", ASCENDING), ("cargo_category", ASCENDING), ("is_duplicate", ASCENDING)], name="idx_hub_cat_dup")
        logs.create_index([("location", GEOSPHERE)], name="idx_geo_location")
        logs.create_index([("metrics.door_open", ASCENDING), ("hub_id", ASCENDING)], name="idx_door_hub")
        db["setup_state"].insert_one({"_id": "sensor_logs"})
    print(f"MongoDB: loaded in {time.perf_counter() - started:.2f}s.")


def main() -> int:
    started = time.perf_counter()
    print("=== CRLP setup ===")
    generate_data()
    load_core()
    for hub in HUBS:
        load_hub(hub)
    load_mongo()
    print(f"=== Setup finished in {time.perf_counter() - started:.1f}s ===\n")
    return verify.main()


if __name__ == "__main__":
    raise SystemExit(main())
