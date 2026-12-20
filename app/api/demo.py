"""The demo service: plays the sensor of trucks on the road, and runs the transaction and
MongoDB experiments of the Database lab. The API calls it; nothing outside Docker can.

Its trucks use the same public door as a real one: POST /telemetry with the device key.
Its database account (crlp_demo) owns one small database of its own and may read the sensor
data. It cannot open the core database. Trip states are kept in MongoDB, so a restart
continues every trip.
"""
from __future__ import annotations

import json
import os
import random
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as StillWaiting
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Literal

import psycopg
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from common import mongo, pg
from devices import from_device
from simulator import CITY, distance_km

API = os.environ.get("API_URL", "http://api:8000")
client = mongo("crlp_demo")
runs, settings = client["crlp_demo"]["runs"], client["crlp_demo"]["settings"]

# --------------------------------------------------------------------- 1. trucks
# Cities on the way, so that the truck stays on the road network of Pakistan
VIA = {(1, 2): [(25.39, 68.36), (27.71, 68.85), (30.16, 71.52)], (1, 3): [(25.39, 68.36), (27.71, 68.85), (30.16, 71.52), (31.42, 73.08), (32.78, 72.70)], (2, 3): [(32.78, 72.70)]}
Scenario = Literal["cooling-failure", "normal", "door-open", "late", "duplicate"]
FAULT_AT = 25        # minute of the trip in which the cooling fails, or the door opens
CLOSE_UP = 45        # so many minutes are sent one by one; after that one packet every ten minutes
OUTSIDE = 30.0       # the cargo cannot get warmer than the air outside
OPEN = ("RUNNING", "PAUSED")
DEFAULTS = {"autostart": True, "scenario": "cooling-failure", "speed": 2}


def call(method: str, path: str, body=None):
    request = urllib.request.Request(API + path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json", "X-Device-Key": os.environ["DEVICE_KEY"]}, method=method)
    with urllib.request.urlopen(request, timeout=10) as answer:
        return json.load(answer)


def position(origin: int, dest: int, share: float) -> tuple[float, float]:
    """The point after a share of the route."""
    middle = VIA.get((origin, dest)) or VIA[dest, origin][::-1]
    points = [CITY[origin], *middle, CITY[dest]]
    legs = [distance_km(*a, *b) for a, b in zip(points, points[1:])]
    left = min(share, 1) * sum(legs)
    for (a, b), leg in zip(zip(points, points[1:]), legs):
        if left <= leg:
            return tuple(round(x + (y - x) * left / leg, 6) for x, y in zip(a, b))
        left -= leg
    return points[-1]


def next_temperature(run: dict, low: float, high: float, minutes: int) -> tuple[float, bool, str]:
    """(cargo temperature, door open, compressor state) after some more minutes."""
    temp, target, minute = run["temp"], (low + high) / 2, run["minute"]
    door = run["scenario"] == "door-open" and FAULT_AT <= minute < FAULT_AT + 5
    fails = run["scenario"] == "cooling-failure"
    broken = fails and minute >= FAULT_AT and (run["fixed_at"] is None or minute < run["fixed_at"])
    if door:
        temp += (high - low) * 0.16
    elif broken:
        temp = min(temp + 0.1 * minutes, OUTSIDE)
    elif fails and run["fixed_at"] and run["reefer_id"] == run["first_truck"]:  # the same truck again: the warm load cools down slowly
        temp += (target - temp) * (1 - 0.97 ** minutes)
    else:
        temp += (target - temp) * (1 - 0.7 ** minutes)
    return temp, door, "FAULT" if broken else "OK"


def step(run: dict) -> float | None:
    """One turn of one trip. Returns the seconds until the next turn, or None when the trip is over."""
    ship = call("GET", f"/device/shipments/{run['_id']}")
    change: dict = {"error": None}
    if ship["shipment_status"] in ("DELIVERED", "CANCELLED"):
        runs.update_one({"_id": run["_id"]}, {"$set": {"state": "DONE"}})
        return None
    low, high = float(ship["req_min_temp_c"]), float(ship["req_max_temp_c"])
    if ship["reefer_id"] != run["reefer_id"]:  # the load is in another truck now, and that one is cold
        change |= {"reefer_id": ship["reefer_id"], "fixed_at": run["minute"], "temp": (low + high) / 2, "state": "RUNNING", "problem_over": True}
    elif not run["fixed_at"] and ship["dock_minutes"] is not None:  # it drives on to the cold dock
        change |= {"fixed_at": run["minute"] + ship["dock_minutes"], "state": "RUNNING", "problem_over": True}
    elif not run["fixed_at"] and ship["warning_closed"] and not ship["warning_open"]:  # the driver got the cooling to work again
        change |= {"fixed_at": run["minute"], "state": "RUNNING", "problem_over": True}
    elif ship["warning_open"] and not run["problem_over"] and not run["keep_going"]:
        # "Drive on" may have been pressed since this turn began. Then the truck must not stop again.
        runs.update_one({"_id": run["_id"], "state": "RUNNING", "keep_going": False}, {"$set": {"state": "PAUSED", "error": None}})
        return 0.4
    run |= change
    if run["state"] == "PAUSED":
        return 0.4
    if run["minute"] >= ship["road_km"]:  # 60 km/h: one km a minute
        runs.update_one({"_id": run["_id"]}, {"$set": {"state": "ARRIVED"}})
        return None
    # Close-up at the start and around the problem, then every ten minutes
    if run["problem_over"]:
        close = run["minute"] < run["fixed_at"] + 20
    elif run["scenario"] == "cooling-failure":
        close = ship["breach_count"] == 0 or run["minute"] < run.get("breach_at", 10**6)
        if ship["breach_count"] and "breach_at" not in run:
            run["breach_at"] = run["minute"] + 15
    else:
        close = run["minute"] < CLOSE_UP
    minutes = 1 if close else min(10, ship["road_km"] - run["minute"])
    run["minute"] += minutes
    run["packet"] += 1
    run["temp"], door, compressor = next_temperature(run, low, high, minutes)
    latitude, longitude = position(ship["origin_hub_id"], ship["dest_hub_id"], run["minute"] / ship["road_km"])
    packet = {"reefer_id": run["reefer_id"], "shipment_id": run["_id"], "packet_seq_no": run["packet"], "recorded_at": (run["began"] + timedelta(minutes=run["minute"])).isoformat(),
              "temp_c": round(run["temp"] + random.gauss(0, 0.06), 2), "humidity_pct": 65 if door else 55, "door_open": door, "latitude": latitude, "longitude": longitude,
              "diagnostics": {"compressor": compressor, "battery_v": 12.6}}
    batch = [packet]
    if run["scenario"] == "late" and FAULT_AT <= run["minute"] < FAULT_AT + 15:  # no signal: the truck keeps its packets
        run["kept"], batch = [*run["kept"], packet], []
    elif run["kept"]:  # the signal is back, and the newest packet comes first
        batch, run["kept"] = [packet, *run["kept"][::-1]], []
    if run["scenario"] == "duplicate" and run["packet"] % 5 == 0:
        batch = batch * 2
    if batch:
        run["duplicates"] += call("POST", "/telemetry", batch)["duplicates"]
    # "stop" and "continue" may arrive at any moment, so the state is only touched where this step changes it
    keep = {k: v for k, v in run.items() if k not in ("_id", "state", "keep_going", "speed")} | ({"state": "RUNNING"} if "state" in change else {})
    runs.update_one({"_id": run["_id"], "state": {"$ne": "STOPPED"}}, {"$set": keep})
    return (1 if close else 0.5) / run["speed"]


def drive(shipment_id: int) -> None:
    while True:
        run = runs.find_one({"_id": shipment_id})
        if run is None or run["state"] not in OPEN:
            return
        try:
            pause = step(run)
        except (OSError, ValueError, KeyError) as problem:  # the API is away for a moment: the truck keeps trying, like a real one
            runs.update_one({"_id": shipment_id}, {"$set": {"error": f"Waiting for the API ({type(problem).__name__})"}})
            pause = 2
        if pause is None:
            return
        time.sleep(pause)


def start(shipment_id: int, scenario: str, speed: float) -> None:
    ship = call("GET", f"/device/shipments/{shipment_id}")
    low, high = float(ship["req_min_temp_c"]), float(ship["req_max_temp_c"])
    run = {"_id": shipment_id, "tracking_number": ship["tracking_number"], "scenario": scenario, "speed": speed, "state": "RUNNING", "minute": 0, "packet": 0, "temp": (low + high) / 2,
           "reefer_id": ship["reefer_id"], "first_truck": ship["reefer_id"], "fixed_at": None, "problem_over": False, "keep_going": False, "kept": [], "duplicates": 0, "error": None,
           "road_km": ship["road_km"],
           # Trips run faster than real time. They are dated so that the arrival is now.
           "began": datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=ship["road_km"] + 5)}
    runs.replace_one({"_id": shipment_id}, run, upsert=True)
    threading.Thread(target=drive, args=(shipment_id,), daemon=True).start()


# ---------------------------------------------------------------- 2. transactions
# Each experiment has a version with the problem and one with the cure. {read} is the number
# that the same session read last, as a program would use it.
SETUP = """
    DROP TABLE IF EXISTS lab_trucks, lab_docks;
    CREATE TABLE lab_trucks (truck_id INT PRIMARY KEY, free_kg INT NOT NULL);
    CREATE TABLE lab_docks (dock_id INT PRIMARY KEY, is_open BOOLEAN NOT NULL);
    INSERT INTO lab_trucks VALUES (1, 1000), (2, 1000);
    INSERT INTO lab_docks VALUES (1, true), (2, true);
"""
READ, LOCK = "SELECT free_kg FROM lab_trucks WHERE truck_id = 1", "SELECT free_kg FROM lab_trucks WHERE truck_id = 1 FOR UPDATE"
COUNT_OPEN = "SELECT count(*) FROM lab_docks WHERE is_open"


def take(truck: int, kg: int = 100) -> str:
    return f"UPDATE lab_trucks SET free_kg = free_kg - {kg} WHERE truck_id = {truck}"


EXPERIMENTS = {
    "deadlock": {
        "problem": [("A", "BEGIN", ""), ("B", "BEGIN", ""), ("A", take(1), "A locks truck 1."), ("B", take(2), "B locks truck 2."), ("A", take(2), "A wants truck 2 and must wait for B."),
                    ("B", take(1), "B wants truck 1, so each now waits for the other."), ("A", "COMMIT", ""), ("B", "COMMIT", "")],
        "cure": [("A", "BEGIN", ""), ("B", "BEGIN", ""), ("A", take(1), "A locks truck 1."), ("B", take(1), "B asks for truck 1 first too, and waits."), ("A", take(2), "A can finish."),
                 ("A", "COMMIT", "Now B may go on."), ("B", take(2), ""), ("B", "COMMIT", "")],
        "check": "SELECT string_agg('Truck ' || truck_id || ': ' || free_kg || ' kg free', ', ' ORDER BY truck_id) FROM lab_trucks",
    },
    "lost-update": {
        "problem": [("A", "BEGIN", ""), ("B", "BEGIN", ""), ("A", READ, "A reads the free space."), ("B", READ, "B reads the same number."),
                    ("A", "UPDATE lab_trucks SET free_kg = {read} - 300 WHERE truck_id = 1", "A loads 300 kg."), ("A", "COMMIT", ""),
                    ("B", "UPDATE lab_trucks SET free_kg = {read} - 500 WHERE truck_id = 1", "B loads 500 kg, counting from its old number."), ("B", "COMMIT", "")],
        "cure": [("A", "BEGIN", ""), ("B", "BEGIN", ""), ("A", LOCK, "A reads and locks the row."), ("B", LOCK, "B must wait before it may read."),
                 ("A", "UPDATE lab_trucks SET free_kg = {read} - 300 WHERE truck_id = 1", "A loads 300 kg."), ("A", "COMMIT", "B now reads the new number."),
                 ("B", "UPDATE lab_trucks SET free_kg = {read} - 500 WHERE truck_id = 1", "B loads 500 kg."), ("B", "COMMIT", "")],
        "check": "SELECT 'Truck 1: ' || free_kg || ' kg free. Correct is 1000 - 300 - 500 = 200.' FROM lab_trucks WHERE truck_id = 1",
    },
    "non-repeatable-read": {
        "problem": [("A", "BEGIN ISOLATION LEVEL READ COMMITTED", ""), ("A", READ, "A starts a report."), ("B", take(1, 400), "B changes the truck meanwhile. Without BEGIN this commits at once."),
                    ("A", READ, "The same query, in the same transaction."), ("A", "COMMIT", "")],
        "cure": [("A", "BEGIN ISOLATION LEVEL REPEATABLE READ", ""), ("A", READ, "A starts a report."), ("B", take(1, 400), "B changes the truck meanwhile."),
                 ("A", READ, "A still sees the state from its start."), ("A", "COMMIT", "")],
        "check": None,
    },
    "write-skew": {
        "problem": [("A", "BEGIN ISOLATION LEVEL REPEATABLE READ", ""), ("B", "BEGIN ISOLATION LEVEL REPEATABLE READ", ""), ("A", COUNT_OPEN, "Rule: one dock must stay open. A sees two."),
                    ("B", COUNT_OPEN, "B sees two as well."), ("A", "UPDATE lab_docks SET is_open = false WHERE dock_id = 1", "A closes dock 1."),
                    ("B", "UPDATE lab_docks SET is_open = false WHERE dock_id = 2", "B closes dock 2: another row, so there is no conflict."), ("A", "COMMIT", ""), ("B", "COMMIT", "")],
        "cure": [("A", "BEGIN ISOLATION LEVEL SERIALIZABLE", ""), ("B", "BEGIN ISOLATION LEVEL SERIALIZABLE", ""), ("A", COUNT_OPEN, "A sees two open docks."), ("B", COUNT_OPEN, "B sees two as well."),
                 ("A", "UPDATE lab_docks SET is_open = false WHERE dock_id = 1", "A closes dock 1."), ("B", "UPDATE lab_docks SET is_open = false WHERE dock_id = 2", "B closes dock 2."),
                 ("A", "COMMIT", ""), ("B", "COMMIT", "PostgreSQL sees that these two do not fit together.")],
        "check": "SELECT 'Open docks left: ' || count(*) || '. At least 1 must stay open.' FROM lab_docks WHERE is_open",
    },
}
one_at_a_time = threading.Lock()


class LabSession:
    """One database connection with a thread of its own, so that it can wait for a lock while the other goes on."""

    def __init__(self):
        self.conn = pg("core_db", "crlp_demo", "crlp_demo", autocommit=True)
        self.worker = ThreadPoolExecutor(1)
        self.read, self.failed, self.pending = None, False, None

    def execute(self, statement: str) -> tuple[str, str]:
        try:
            cursor = self.conn.execute(statement)
        except psycopg.Error as error:
            self.failed = True
            return "error", f"{error.sqlstate}: {error.diag.message_primary}"
        if cursor.description:
            self.read = cursor.fetchone()[0]
            return "ok", f"Result: {self.read}"
        return "ok", cursor.statusmessage or "Done"

    def close(self) -> None:
        self.worker.shutdown(wait=True, cancel_futures=True)
        self.conn.close()


def run_experiment(name: str, cure: bool) -> dict:
    """Runs the steps in two real sessions and notes what each one answered, and who had to wait."""
    plan = EXPERIMENTS[name]
    with one_at_a_time, pg("core_db", "crlp_demo", "crlp_demo", autocommit=True) as conn:
        conn.execute(SETUP)
        sessions, steps = {"A": LabSession(), "B": LabSession()}, []
        waiting: dict[str, tuple[int, Future]] = {}

        def collect(number: int, patience: float = 0.0) -> None:
            """Takes over the answers that have arrived since the last step."""
            for who, (asked, future) in list(waiting.items()):
                try:
                    outcome, text = future.result(timeout=patience)
                except StillWaiting:
                    continue
                steps[asked] |= {"outcome": outcome, "result": text, "answered_after": number}
                del waiting[who]

        try:
            for session in sessions.values():
                session.conn.execute("SET statement_timeout = '8s'")
            for who, statement, why in plan["cure" if cure else "problem"]:
                collect(len(steps) - 1, 6 if who in waiting else 0.0)  # a session has to finish its step before the next
                me = sessions[who]
                if me.failed:
                    if statement != "COMMIT":
                        continue
                    statement, why = "ROLLBACK", "This transaction was undone. The program starts it again."
                future = me.worker.submit(me.execute, statement.replace("{read}", str(me.read)))
                steps.append({"session": who, "sql": statement.replace("{read}", str(me.read)), "why": why, "waited": False})
                try:
                    outcome, text = future.result(timeout=0.3)
                    steps[-1] |= {"outcome": outcome, "result": text}
                except StillWaiting:
                    steps[-1] |= {"waited": True}
                    waiting[who] = (len(steps) - 1, future)
                time.sleep(0.05)
                collect(len(steps) - 1)
            collect(len(steps) - 1, 9)
        finally:
            for session in sessions.values():
                session.close()
        final = conn.execute(plan["check"]).fetchone()[0] if plan["check"] else None
        if final is None:
            seen = [s["result"].removeprefix("Result: ") for s in steps if s["session"] == "A" and s["sql"] == READ]
            final = f"A read {seen[0]} first and {seen[1]} later."
    return {"steps": steps, "final": final, "ran_at": datetime.now(timezone.utc)}


# --------------------------------------------------------------------- 3. MongoDB
def sensor_lab() -> dict:
    """One raw packet, and one aggregation run twice: reading every document, and through an index."""
    logs = client["crlp_telemetry"]["sensor_logs"]
    packet = logs.find_one({"sync_state": "DONE"}, sort=[("_id", -1)]) or logs.find_one({"shipment_id": {"$ne": None}})
    pipeline = [{"$match": {"hub_id": 1, "cargo_category": "VACCINE", "is_duplicate": False}},
                {"$group": {"_id": "$reefer_id", "readings": {"$sum": 1}, "average_c": {"$avg": "$metrics.temp_c"}, "warmest_c": {"$max": "$metrics.temp_c"}}},
                {"$sort": {"readings": -1, "_id": 1}}, {"$limit": 5}]
    answer = {"packet": json.loads(json.dumps(packet, default=str)), "pipeline": pipeline, "documents": logs.estimated_document_count(), "index": "hub_id, cargo_category, is_duplicate"}

    def totals(node) -> tuple[int, int, float]:
        """(documents read, index keys read, milliseconds), wherever this server version puts them."""
        if isinstance(node, dict):
            if "totalDocsExamined" in node:
                return node["totalDocsExamined"], node["totalKeysExamined"], node["executionTimeMillis"]
            node = list(node.values())
        if isinstance(node, list):
            for child in node:
                if (found := totals(child)) is not None:
                    return found
        return None

    for label, hint in (("without_index", {"$natural": 1}), ("with_index", "idx_hub_cat_dup")):
        times = []
        for _ in range(3):
            began = time.perf_counter()
            rows = list(logs.aggregate(pipeline, hint=hint))
            times.append((time.perf_counter() - began) * 1000)
        plan = client["crlp_telemetry"].command("explain", {"aggregate": "sensor_logs", "pipeline": pipeline, "cursor": {}, "hint": hint}, verbosity="executionStats")
        docs, keys, _ = totals(plan)
        answer[label] = {"ms": round(sorted(times)[1], 1), "documents_read": docs, "keys_read": keys}
        answer["rows"] = [{**r, "average_c": round(r["average_c"], 2)} for r in rows]
    return answer


# -------------------------------------------------------------------- 4. the door
@asynccontextmanager
async def lifespan(_: FastAPI):
    for run in runs.find({"state": {"$in": OPEN}}, {"_id": 1}):
        threading.Thread(target=drive, args=(run["_id"],), daemon=True).start()
    yield


app = FastAPI(title="CRLP demo service", lifespan=lifespan, dependencies=[Depends(from_device)])


class NewRun(BaseModel):
    shipment_id: int
    scenario: Scenario = "cooling-failure"
    speed: float = Field(default=2, gt=0, le=20)


class AutoRun(BaseModel):
    shipment_id: int


class Settings(BaseModel):
    autostart: bool
    scenario: Scenario
    speed: float = Field(gt=0, le=20)


def current_settings() -> dict:
    return DEFAULTS | (settings.find_one({"_id": "demo"}, {"_id": 0}) or {})


def is_driving(shipment_id: int) -> bool:
    return runs.find_one({"_id": shipment_id, "state": {"$in": OPEN}}) is not None


@app.get("/runs")
def list_runs():
    shown = {"kept": 0, "temp": 0, "first_truck": 0}
    return {"settings": current_settings(), "runs": [{"shipment_id": r.pop("_id"), **r} for r in runs.find({}, shown).sort("began", -1).limit(20)]}


@app.post("/runs", status_code=201)
def new_run(body: NewRun):
    if is_driving(body.shipment_id):
        raise HTTPException(409, "This truck is already sending readings.")
    start(body.shipment_id, body.scenario, body.speed)
    return {"shipment_id": body.shipment_id}


@app.post("/runs/auto", status_code=201)
def auto_run(body: AutoRun):
    chosen = current_settings()
    if chosen["autostart"] and not is_driving(body.shipment_id):
        start(body.shipment_id, chosen["scenario"], chosen["speed"])
    return {"started": chosen["autostart"]}


@app.post("/runs/{shipment_id}/continue")
def continue_run(shipment_id: int):
    """Nobody acts: the truck drives on, and the cargo gets warmer."""
    if not runs.update_one({"_id": shipment_id, "state": "PAUSED"}, {"$set": {"state": "RUNNING", "keep_going": True}}).matched_count:
        raise HTTPException(409, "This trip is not paused.")
    return {}


@app.post("/runs/stop")
def stop_all():
    return {"stopped": runs.update_many({"state": {"$in": OPEN}}, {"$set": {"state": "STOPPED"}}).modified_count}


@app.put("/settings")
def change_settings(body: Settings):
    settings.replace_one({"_id": "demo"}, body.model_dump(), upsert=True)
    return body


@app.post("/lab/transactions/{name}")
def transactions(name: str, cure: bool = False):
    if name not in EXPERIMENTS:
        raise HTTPException(404, "There is no such experiment.")
    return run_experiment(name, cure)


@app.post("/lab/sensors")
def sensors():
    return sensor_lab()
