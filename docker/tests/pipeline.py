"""Talks to the running services, and cleans up what a test created."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from common import HUBS, core, mongo, pg
from harness import docker, wait_until

API = "http://api:8000"
WORKER, CORE = "crlp-worker-1", "crlp-core_db-1"


class Api:
    """One signed-in user. Calls return (status code, answer)."""

    def __init__(self, username: str | None = None):
        self.token = ""
        if username:
            status, answer = self("POST", "/login", {"username": username, "password": os.environ["APP_PASSWORD"]})
            assert status == 200, f"{username} cannot sign in: {answer}"
            self.token = answer["token"]

    def __call__(self, method: str, path: str, body=None, headers: dict | None = None):
        request = urllib.request.Request(API + path, None if body is None else json.dumps(body, default=str).encode(),
                                         {"Content-Type": "application/json", "Authorization": f"Bearer {self.token}", **(headers or {})}, method=method)
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:
                text = answer.read()
                return answer.status, json.loads(text) if text else None
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def page(self, path: str) -> tuple[int, str]:
        request = urllib.request.Request(API + path, headers={"Authorization": f"Bearer {self.token}"})
        with urllib.request.urlopen(request, timeout=30) as answer:
            return answer.status, answer.read().decode()


def send(packets: list[dict]):
    return Api()("POST", "/telemetry", packets, {"X-Device-Key": os.environ["DEVICE_KEY"]})


class Session:
    """Creates shipments through the API and remembers them, so they can be removed."""

    def __init__(self):
        self.dispatcher = Api("dispatcher")
        self.shipments: list[int] = []
        self.trucks: list[int] = []

    def book(self, **changes) -> int:
        body = {"customer_id": 1, "origin_hub_id": 1, "dest_hub_id": 2, "cargo_category": "PHARMA", "min_temp_c": 2, "max_temp_c": 8, "weight_kg": 5000,
                "declared_value_pkr": 2_500_000, "freight_fee_pkr": 180_000, "deadline": datetime.now(timezone.utc) + timedelta(days=2), **changes}
        status, answer = self.dispatcher("POST", "/shipments", body)
        assert status == 201, answer
        self.shipments.append(answer["shipment_id"])
        return answer["shipment_id"]

    def dispatch(self, shipment_id: int) -> int:
        """Sends the shipment off with a suitable free truck and returns the truck."""
        _, trucks = self.dispatcher("GET", f"/shipments/{shipment_id}/trucks?limit=100")
        truck = next(t["reefer_id"] for t in trucks if t["reefer_id"] not in self.trucks)
        status, answer = self.dispatcher("POST", f"/shipments/{shipment_id}/dispatch", {"reefer_id": truck, "customs_code": "PK-TEST", "total_packages": 40})
        assert status == 200, answer
        self.trucks.append(truck)
        return truck

    def on_the_road(self, **changes) -> tuple[int, int]:
        shipment_id = self.book(**changes)
        return shipment_id, self.dispatch(shipment_id)

    def remove(self) -> None:
        """Deletes everything this session created, in every database."""
        docker("start", WORKER)
        settle()
        with core() as conn:
            ids = (self.shipments,)
            conn.execute("DELETE FROM outbox_events WHERE (payload ->> 'shipment_id')::bigint = ANY(%s)", ids)
            for table in ("rescue_actions", "early_warnings", "compliance_breach_alerts", "coldchain_telemetry_logs", "cargo_manifests", "dock_audit_log", "dock_reservations", "status_audit_log", "shipments"):
                conn.execute(f"DELETE FROM {table} WHERE shipment_id = ANY(%s)", ids)
            conn.execute("UPDATE reefer_units SET health_status = 'AVAILABLE' WHERE reefer_id = ANY(%s) AND health_status = 'IN_TRANSIT'", (self.trucks,))
            conn.execute("DELETE FROM status_audit_log WHERE entity = 'truck' AND entity_id = ANY(%s)", (self.trucks,))
        for hub in HUBS:
            with pg(hub["host"], hub["db"]) as node:
                for table in ("cargo_manifests", "dock_reservations", "shipments"):
                    node.execute(f"DELETE FROM {table}_{hub['tag']} WHERE shipment_id = ANY(%s)", ids)
        with mongo() as client:
            client["crlp_telemetry"]["sensor_logs"].delete_many({"$or": [{"shipment_id": {"$in": self.shipments}}, {"claimed_shipment_id": {"$in": self.shipments}}]})
        self.shipments, self.trucks = [], []


def waiting() -> tuple[int, int]:
    """(readings not yet checked, changes not yet at their hub)"""
    with mongo() as client:
        new = client["crlp_telemetry"]["sensor_logs"].count_documents({"sync_state": "NEW"})
    with core() as conn:
        return new, conn.execute("SELECT count(*) FROM outbox_events WHERE delivered_at IS NULL").fetchone()[0]


def settle(timeout: float = 90) -> float:
    """Waits until the worker has nothing left to do."""
    return wait_until(lambda: waiting() == (0, 0), timeout, "the worker to finish", 0.05)


def hubs_equal_core() -> tuple[bool, str]:
    """Compares every shipment, booking and manifest with its hub copy, column by column."""
    problems, total = [], 0
    with core() as conn:
        for table, key, hub_column in (("shipments", "shipment_id", "origin_hub_id"), ("dock_reservations", "reservation_id", "hub_id"), ("cargo_manifests", "manifest_id", None)):
            for hub in HUBS:
                owner = f"t.{hub_column} = {hub['hub_id']}" if hub_column else f"(SELECT origin_hub_id FROM shipments s WHERE s.shipment_id = t.shipment_id) = {hub['hub_id']}"
                mine = dict(conn.execute(f"SELECT {key}, md5(to_jsonb(t)::text) FROM {table} t WHERE {owner}").fetchall())
                with pg(hub["host"], hub["db"]) as node:
                    copy = dict(node.execute(f"SELECT {key}, md5((to_jsonb(t) - 'source_version')::text) FROM {table}_{hub['tag']} t").fetchall())
                total += len(mine)
                if mine != copy:
                    different = [k for k in mine.keys() | copy.keys() if mine.get(k) != copy.get(k)]
                    problems.append(f"{table} at {hub['tag']}: {len(different)} differ, such as {different[:3]}")
    return not problems, "; ".join(problems) or f"{total:,} rows identical"
