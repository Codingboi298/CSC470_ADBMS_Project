# MongoDB telemetry store: bulk load 50k JSON docs, indexes, CRUD, aggregation & geospatial queries
from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import time
from pymongo import ASCENDING, DESCENDING, GEOSPHERE, MongoClient

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MONGO_TOOLS = os.path.join(ROOT, "tools", "mongodb")
MONGO_DATA = os.path.join(ROOT, "06_Distributed_and_NoSQL", "mongo_data")
JSONL_PATH = os.path.join(ROOT, "03_Data_Generator", "raw_data", "telemetry_nosql.jsonl")
LOG_OUT = os.path.join(ROOT, "07_Evidence_Appendix", "timing_logs", "part6_nosql_output.txt")

log_lines: list[str] = []


def log(msg: str = "") -> None:
    print(msg)
    log_lines.append(msg)


def find_mongod() -> str:
    matches = glob.glob(os.path.join(MONGO_TOOLS, "**", "mongod.exe"), recursive=True)
    if not matches:
        raise FileNotFoundError(f"mongod.exe not found under {MONGO_TOOLS}")
    return matches[0]


def summarize_explain(exp: dict) -> str:
    stats = exp.get("executionStats")
    if not stats and "stages" in exp and exp["stages"]:
        stats = exp["stages"][0].get("$cursor", {}).get("executionStats", {})
    if not stats:
        return "explainStats unavailable"
    stage = stats.get("executionStages", {}).get("stage", "N/A")
    return (
        f"nReturned={stats.get('nReturned')}, "
        f"keysExamined={stats.get('totalKeysExamined')}, "
        f"docsExamined={stats.get('totalDocsExamined')}, "
        f"execMs={stats.get('executionTimeMillis')}, "
        f"topStage={stage}"
    )


def main() -> None:
    mongod_exe = find_mongod()
    if os.path.exists(MONGO_DATA):
        shutil.rmtree(MONGO_DATA)
    os.makedirs(MONGO_DATA, exist_ok=True)
    mongo_log = os.path.join(MONGO_DATA, "mongod.log")

    proc = subprocess.Popen(
        [
            mongod_exe,
            "--dbpath", MONGO_DATA,
            "--port", "27017",
            "--bind_ip", "127.0.0.1",
            "--logpath", mongo_log,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    client = None
    try:
        client = MongoClient("mongodb://127.0.0.1:27017/", serverSelectionTimeoutMS=1000)
        for _ in range(30):
            try:
                client.admin.command("ping")
                break
            except Exception:
                time.sleep(0.5)
        else:
            raise TimeoutError("mongod failed to respond to ping")

        log("=== PART 6.1: MONGODB DOCUMENT TELEMETRY STORE (50,000 SEED-9 DOCS) ===")
        db = client["crlp_telemetry"]
        col = db["sensor_logs"]

        t0 = time.perf_counter()
        batch: list[dict] = []
        inserted = 0
        with open(JSONL_PATH, "r", encoding="utf-8") as f:
            for line in f:
                batch.append(json.loads(line))
                if len(batch) == 5000:
                    col.insert_many(batch, ordered=False)
                    inserted += len(batch)
                    batch.clear()
        if batch:
            col.insert_many(batch, ordered=False)
            inserted += len(batch)
        load_s = time.perf_counter() - t0
        log(f"Loaded {inserted:,} documents in {load_s:.2f}s ({inserted / load_s:,.0f} docs/sec).")

        t_idx = time.perf_counter()
        col.create_index([("reefer_id", ASCENDING), ("recorded_at_utc", DESCENDING)], name="idx_reefer_rec")
        col.create_index([("hub_id", ASCENDING), ("cargo_category", ASCENDING), ("is_duplicate", ASCENDING)], name="idx_hub_cat_dup")
        col.create_index([("location", GEOSPHERE)], name="idx_geo_location")
        col.create_index([("metrics.door_open", ASCENDING), ("hub_id", ASCENDING)], name="idx_door_hub")
        log(f"Created 4 MongoDB indexes (incl. 2dsphere) in {(time.perf_counter() - t_idx)*1000:.1f} ms.")

        log("\n=== CRUD OPERATIONS ===")
        sample_doc = {
            "telemetry_id": 9999999,
            "reefer_id": 1,
            "unit_code": "RF-1-0001",
            "shipment_id": 1,
            "cargo_category": "VACCINE",
            "hub_id": 1,
            "recorded_at_utc": "2026-12-13T08:00:00Z",
            "received_at_utc": "2026-12-13T08:00:02Z",
            "metrics": {"temp_c": -18.2, "allowed_min_c": -22.0, "allowed_max_c": -15.0, "humidity_pct": 44.0, "door_open": False},
            "location": {"type": "Point", "coordinates": [67.001137, 24.860734]},
            "packet_seq_no": 99999,
            "is_duplicate": False,
            "ingest_state": "CLEAN",
            "diagnostics": {"battery_v": 12.7, "compressor": "OK", "signal_dbm": -72},
        }
        ins = col.insert_one(sample_doc)
        log(f"CREATE: Inserted telemetry_id=9999999 (_id={ins.inserted_id})")

        found = col.find_one({"telemetry_id": 9999999}, {"_id": 0, "telemetry_id": 1, "metrics.temp_c": 1, "ingest_state": 1})
        log(f"READ:   {found}")

        upd = col.update_one(
            {"telemetry_id": 9999999},
            {"$set": {"metrics.temp_c": -13.5, "diagnostics.compressor": "ALERT"}, "$inc": {"packet_seq_no": 1}},
        )
        found_after = col.find_one({"telemetry_id": 9999999}, {"_id": 0, "telemetry_id": 1, "metrics.temp_c": 1, "packet_seq_no": 1, "diagnostics.compressor": 1})
        log(f"UPDATE: matched={upd.matched_count}, modified={upd.modified_count} -> {found_after}")

        dele = col.delete_one({"telemetry_id": 9999999})
        log(f"DELETE: deleted_count={dele.deleted_count}, remaining={col.count_documents({'telemetry_id': 9999999})}")

        log("\n=== QUERY 1 (AGGREGATION): Non-Duplicate Thermal Breaches by Hub & Category ===")
        q1_pipe = [
            {
                "$match": {
                    "is_duplicate": False,
                    "$expr": {
                        "$or": [
                            {"$lt": ["$metrics.temp_c", "$metrics.allowed_min_c"]},
                            {"$gt": ["$metrics.temp_c", "$metrics.allowed_max_c"]},
                        ]
                    },
                }
            },
            {
                "$group": {
                    "_id": {"hub_id": "$hub_id", "cargo_category": "$cargo_category"},
                    "breach_count": {"$sum": 1},
                    "avg_temp_c": {"$avg": "$metrics.temp_c"},
                    "max_temp_c": {"$max": "$metrics.temp_c"},
                }
            },
            {"$sort": {"breach_count": -1}},
        ]
        tq1 = time.perf_counter()
        q1_res = list(col.aggregate(q1_pipe))
        q1_ms = (time.perf_counter() - tq1) * 1000.0
        q1_exp = db.command("explain", {"aggregate": "sensor_logs", "pipeline": q1_pipe, "cursor": {}}, verbosity="executionStats")
        log(f"Q1 Elapsed: {q1_ms:.2f} ms | {summarize_explain(q1_exp)}")
        for row in q1_res[:6]:
            log(f"  Hub={row['_id']['hub_id']} Cat={row['_id']['cargo_category']:<12} Breaches={row['breach_count']:>4} AvgTemp={row['avg_temp_c']:.2f} MaxTemp={row['max_temp_c']:.2f}")

        log("\n=== QUERY 2 (AGGREGATION): Messy Telemetry Breakdown & Top-5 Hot Reefers ===")
        q2a_pipe = [
            {"$group": {"_id": "$ingest_state", "count": {"$sum": 1}}},
            {"$sort": {"count": -1}},
        ]
        tq2 = time.perf_counter()
        q2a_res = list(col.aggregate(q2a_pipe))
        q2b_res = list(col.aggregate([
            {"$group": {"_id": "$reefer_id", "unit_code": {"$first": "$unit_code"}, "docs": {"$sum": 1}}},
            {"$sort": {"docs": -1}},
            {"$limit": 5},
        ]))
        q2_ms = (time.perf_counter() - tq2) * 1000.0
        log(f"Q2 Elapsed: {q2_ms:.2f} ms | Ingest States: {q2a_res}")
        log(f"Top-5 Hot Reefers in 50k slice: {q2b_res}")

        log("\n=== QUERY 3 (GEOSPATIAL 2dsphere): Door-Open Events within 25km of KHI-HUB ===")
        geo_filter = {
            "location": {
                "$nearSphere": {
                    "$geometry": {"type": "Point", "coordinates": [67.001137, 24.860734]},
                    "$maxDistance": 25000,
                }
            },
            "metrics.door_open": True,
        }
        tq3 = time.perf_counter()
        q3_docs = list(col.find(geo_filter, {"_id": 0, "telemetry_id": 1, "unit_code": 1, "metrics.temp_c": 1}).limit(10))
        q3_ms = (time.perf_counter() - tq3) * 1000.0
        q3_exp = col.find(geo_filter).limit(10).explain()
        log(f"Q3 Elapsed: {q3_ms:.2f} ms | Returned={len(q3_docs)} sample docs | {summarize_explain(q3_exp)}")
        for d in q3_docs[:3]:
            log(f"  Sample Geo Hit: {d}")
    finally:
        if client:
            try:
                client.admin.command("shutdown", force=True)
            except Exception:
                pass
            client.close()
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except Exception:
                proc.kill()
        os.makedirs(os.path.dirname(LOG_OUT), exist_ok=True)
        with open(LOG_OUT, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(log_lines) + "\n")


if __name__ == "__main__":
    main()