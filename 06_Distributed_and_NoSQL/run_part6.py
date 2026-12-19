"""Part 6: the telemetry document store in MongoDB.

Works on sensor_logs_lab, a copy of the 50,000 seed documents, so live readings
do not change the results. The copy starts without indexes to show their effect.
"""
from __future__ import annotations

import json
import statistics
import time
from datetime import datetime, timezone

from pymongo import ASCENDING, DESCENDING, GEOSPHERE
from pymongo.errors import DuplicateKeyError

from common import mongo
from harness import Report

KARACHI = [67.001137, 24.860734]
OUT_OF_RANGE = {"$expr": {"$or": [{"$lt": ["$metrics.temp_c", "$metrics.allowed_min_c"]}, {"$gt": ["$metrics.temp_c", "$metrics.allowed_max_c"]}]}}

BREACHES = [
    {"$match": {"hub_id": 1, "cargo_category": {"$in": ["VACCINE", "PHARMA"]}, "is_duplicate": False, **OUT_OF_RANGE}},
    {"$group": {"_id": "$cargo_category", "breaches": {"$sum": 1}, "highest_c": {"$max": "$metrics.temp_c"}, "trucks": {"$addToSet": "$reefer_id"}}},
    {"$project": {"_id": 0, "category": "$_id", "breaches": 1, "highest_c": 1, "trucks": {"$size": "$trucks"}}},
    {"$sort": {"breaches": -1}},
]
WARMING = [
    {"$match": {"reefer_id": 5, "recorded_at_utc": {"$gte": datetime(2026, 10, 1, tzinfo=timezone.utc), "$lt": datetime(2026, 11, 1, tzinfo=timezone.utc)}, "is_duplicate": False}},
    {"$setWindowFields": {"partitionBy": "$shipment_id", "sortBy": {"recorded_at_utc": 1}, "output": {"previous_c": {"$shift": {"output": "$metrics.temp_c", "by": -1}}}}},
    {"$project": {"_id": 0, "shipment_id": 1, "recorded_at_utc": 1, "rise_c": {"$round": [{"$subtract": ["$metrics.temp_c", "$previous_c"]}, 2]}}},
    {"$match": {"rise_c": {"$gt": 0}}},
    {"$sort": {"rise_c": -1, "recorded_at_utc": 1}},
    {"$limit": 5},
]
NEARBY = [
    {"$geoNear": {"near": {"type": "Point", "coordinates": KARACHI}, "distanceField": "metres", "maxDistance": 25_000, "key": "location", "query": {"metrics.door_open": True}}},
    {"$group": {"_id": "$unit_code", "door_open_events": {"$sum": 1}, "closest_m": {"$min": "$metres"}}},
    {"$sort": {"door_open_events": -1, "_id": 1}},
    {"$limit": 5},
]


def find_stats(node):
    """The executionStats part of an explain answer, wherever the server put it."""
    if isinstance(node, dict):
        if "totalDocsExamined" in node:
            return node
        node = list(node.values())
    if isinstance(node, list):
        for child in node:
            if found := find_stats(child):
                return found
    return None


def indexes_used(node) -> set[str]:
    if isinstance(node, dict):
        own = {node["indexName"]} if "indexName" in node else set()
        return own.union(*map(indexes_used, node.values()))
    if isinstance(node, list):
        return set().union(*map(indexes_used, node))
    return set()


def main() -> bool:
    out = Report("part6_mongodb", "Part 6.1: telemetry documents in MongoDB")
    with mongo() as client:
        db = client["crlp_telemetry"]
        lab = db["sensor_logs_lab"]
        lab.drop()
        db["sensor_logs"].aggregate([{"$match": {"telemetry_id": {"$exists": True}}}, {"$out": "sensor_logs_lab"}])
        out.check("Documents", lab.count_documents({}) == 50_000, f"{lab.count_documents({}):,}")
        out("\nOne document:\n" + json.dumps(lab.find_one({"ingest_state": "LATE"}, {"_id": 0}), default=str, indent=2))

        def measure(pipeline) -> dict:
            times = []
            for _ in range(7):
                started = time.perf_counter()
                list(lab.aggregate(pipeline))
                times.append((time.perf_counter() - started) * 1000)
            explain = db.command("explain", {"aggregate": lab.name, "pipeline": pipeline, "cursor": {}}, verbosity="executionStats")
            stats = find_stats(explain)
            return {"ms": round(statistics.median(times), 1), "docs": stats["totalDocsExamined"], "keys": stats["totalKeysExamined"], "index": ", ".join(sorted(indexes_used(explain))) or "none"}

        before = {"Q1": measure(BREACHES), "Q2": measure(WARMING)}
        lab.create_index([("hub_id", ASCENDING), ("cargo_category", ASCENDING), ("is_duplicate", ASCENDING)], name="idx_hub_cat_dup")
        lab.create_index([("reefer_id", ASCENDING), ("recorded_at_utc", DESCENDING)], name="idx_reefer_rec")
        lab.create_index([("location", GEOSPHERE)], name="idx_geo_location")
        lab.create_index([("reefer_id", ASCENDING), ("recorded_at_utc", ASCENDING), ("packet_seq_no", ASCENDING)],
                         name="uq_reading", unique=True, partialFilterExpression={"is_duplicate": False})

        out.section("Create, read, update, delete")
        reading = {"telemetry_id": 9_999_999, "reefer_id": 1, "unit_code": "RF-1-0001", "shipment_id": 1, "cargo_category": "VACCINE", "hub_id": 1,
                   "recorded_at_utc": datetime(2027, 1, 1, 8, tzinfo=timezone.utc), "metrics": {"temp_c": -18.2, "allowed_min_c": -22, "allowed_max_c": -15, "door_open": False},
                   "location": {"type": "Point", "coordinates": KARACHI}, "packet_seq_no": 1, "is_duplicate": False, "diagnostics": {"battery_v": 12.7, "compressor": "OK"}}
        lab.insert_one(dict(reading))
        key = {"telemetry_id": 9_999_999}
        out.check("Create and read", lab.find_one(key)["metrics"]["temp_c"] == -18.2)
        try:
            lab.insert_one(dict(reading))
            refused = False
        except DuplicateKeyError:
            refused = True
        out.check("The same reading sent twice is refused", refused, "unique index uq_reading")
        lab.update_one(key, {"$set": {"diagnostics.compressor": "ALERT", "diagnostics.vibration_g": 0.4}, "$inc": {"metrics.temp_c": 4.7}})
        changed = lab.find_one(key)
        out.check("Update, including a field that did not exist", changed["diagnostics"] == {"battery_v": 12.7, "compressor": "ALERT", "vibration_g": 0.4} and changed["metrics"]["temp_c"] == -13.5)
        lab.delete_one(key)
        out.check("Delete", lab.count_documents(key) == 0)

        rows = []
        for q, title, pipeline in (("Q1", "Medicine breaches from Karachi, by cargo type", BREACHES),
                                   ("Q2", "Largest temperature rises of truck 5 in October 2026", WARMING),
                                   ("Q3", "Trucks that opened their doors within 25 km of the Karachi hub", NEARBY)):
            out.section(f"{q} {title}")
            answer = list(lab.aggregate(pipeline))
            for row in answer:
                out("  " + json.dumps(row, default=str))
            after = measure(pipeline)
            if q in before:
                rows.append([f"{q} before", before[q]["ms"], f"{before[q]['docs']:,}", f"{before[q]['keys']:,}", before[q]["index"]])
                out.check(f"{q} reads fewer documents with its index", after["docs"] < before[q]["docs"])
            rows.append([f"{q} after", after["ms"], f"{after['docs']:,}", f"{after['keys']:,}", after["index"]])
            out.metrics[q] = {"before": before.get(q), "after": after}
            out.check(f"{q} returns rows", len(answer) > 0, len(answer))
        out.section("Effect of the indexes")
        out.table(["Query", "Median ms", "Documents read", "Keys read", "Index"], rows)
        out("Q3 has no \"before\": MongoDB refuses a $geoNear query without a 2dsphere index.")
        lab.drop()
    return out.close()
