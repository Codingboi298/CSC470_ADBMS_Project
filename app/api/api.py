"""CRLP API. Business rules live in the database procedures; this layer checks who
is asking, calls them, and turns their errors into clear answers.

base.py      connections, sign-in, roles and error messages
api.py       shipments, docks, trucks, sensor packets, alerts, rescue and reports
portals.py   the pages of customers, drivers, hubs, quality, fleet, finance and managers
control.py   system status, Database lab and demo controls

Web app: http://localhost:8000   Interactive documentation: http://localhost:8000/docs
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Literal

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from psycopg_pool import PoolTimeout
from pydantic import AwareDatetime, BaseModel, Field
from pymongo.errors import BulkWriteError

import control
import portals
from base import (AlertHandler, AnyUser, Customer, Dispatcher, DockPlanner, Manager, SignedIn, User, answer_errors, client, database, hub_pools, make_token, one_or_404,
                  pool, portal, readings, rows_as_json)
from devices import from_device
from live import minutes_left, newest
from passwords import make_hash, matches
from record import build

NO_USER_HASH = make_hash("no such user")  # so an unknown name takes as long as a wrong password


@asynccontextmanager
async def lifespan(_: FastAPI):
    for each in (pool, *hub_pools.values()):
        each.open()
    yield
    for each in (pool, *hub_pools.values()):
        each.close()


app = FastAPI(title="CRLP cold-chain API", lifespan=lifespan)


answer_errors(app)


# ------------------------------------------------------------------------- sign in
class Login(BaseModel):
    username: str = Field(max_length=40)
    password: str = Field(max_length=200)


@app.post("/login", tags=["Sign in"])
def login(body: Login):
    with database() as conn:
        row = conn.execute("SELECT username, role, customer_id, driver_id, hub_id, password_hash FROM app_users WHERE username = %s AND active", (body.username,)).fetchone()
    if not matches(body.password, row["password_hash"] if row else NO_USER_HASH) or row is None:
        raise HTTPException(401, "The user name or password is wrong.")
    user = User(**{k: v for k, v in row.items() if k != "password_hash"})
    return {"token": make_token(user), "role": user.role}


@app.get("/me", tags=["Sign in"])
def me(user: SignedIn):
    """Who is signed in, with the names behind the numbers."""
    with database() as conn:
        names = conn.execute("""SELECT (SELECT company_name FROM customers WHERE customer_id = %s) AS company, (SELECT full_name FROM drivers WHERE driver_id = %s) AS driver,
                                       (SELECT city FROM hubs WHERE hub_id = %s) AS city""", (user.customer_id, user.driver_id, user.hub_id)).fetchone()
    return {**user.model_dump(), **names}


# ----------------------------------------------------------------------- shipments
SHIPMENT = """
    SELECT s.*, c.company_name, o.hub_code AS origin, d.hub_code AS destination, r.unit_code AS truck
    FROM shipments s
    JOIN customers c USING (customer_id)
    JOIN hubs o ON o.hub_id = s.origin_hub_id
    JOIN hubs d ON d.hub_id = s.dest_hub_id
    LEFT JOIN reefer_units r USING (reefer_id)
"""
Status = Literal["BOOKED", "DISPATCHED", "IN_TRANSIT", "DELIVERED", "BREACHED", "CANCELLED"]
Cargo = Literal["VACCINE", "PHARMA", "CITRUS_MANGO", "DAIRY_MEAT"]


class NewShipment(BaseModel):
    customer_id: int
    origin_hub_id: int
    dest_hub_id: int
    cargo_category: Cargo
    min_temp_c: Decimal = Field(ge=-80, le=60)
    max_temp_c: Decimal = Field(ge=-80, le=60)
    weight_kg: Decimal = Field(gt=0, le=100_000)
    declared_value_pkr: Decimal = Field(ge=0, lt=10**12)
    freight_fee_pkr: Decimal = Field(gt=0, lt=10**10)
    deadline: AwareDatetime


@app.get("/shipments", tags=["Shipments"])
def list_shipments(
    _: AnyUser,
    status: Status | None = None,
    hub_id: int | None = None,
    search: Annotated[str | None, Query(max_length=32, description="Start of a tracking number")] = None,
    before: Annotated[int | None, Query(description="Last shipment_id of the previous page")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    with database() as conn:
        return conn.execute(
            SHIPMENT + """
            WHERE (%(status)s::text IS NULL OR s.shipment_status = %(status)s)
              AND (%(hub)s::int IS NULL OR %(hub)s IN (s.origin_hub_id, s.dest_hub_id))
              AND (%(search)s::text IS NULL OR starts_with(s.tracking_number, upper(%(search)s)))
              AND (%(before)s::bigint IS NULL OR s.shipment_id < %(before)s)
            ORDER BY s.shipment_id DESC LIMIT %(limit)s""",
            {"status": status, "hub": hub_id, "search": search, "before": before, "limit": limit},
        ).fetchall()


@app.post("/shipments", status_code=201, tags=["Shipments"])
def create_shipment(body: NewShipment, user: Dispatcher):
    with database(user) as conn:
        row = conn.execute(
            "CALL sp_create_shipment(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (body.customer_id, body.origin_hub_id, body.dest_hub_id, body.cargo_category, body.min_temp_c, body.max_temp_c,
             body.weight_kg, body.declared_value_pkr, body.freight_fee_pkr, body.deadline),
        ).fetchone()
    return {"shipment_id": row["p_shipment_id"], "tracking_number": row["p_tracking_number"]}


def shipment_details(conn, shipment_id: int) -> dict:
    ship = one_or_404(conn.execute(SHIPMENT + " WHERE s.shipment_id = %s", (shipment_id,)).fetchone(), "This shipment")
    ship["risk_score"] = conn.execute("SELECT fn_calculate_coldchain_riskscore(%s) AS score", (shipment_id,)).fetchone()["score"]
    ship["manifest"] = conn.execute("SELECT * FROM cargo_manifests WHERE shipment_id = %s", (shipment_id,)).fetchone()
    ship["dock_bookings"] = conn.execute(
        "SELECT r.*, d.dock_code FROM dock_reservations r JOIN loading_docks d USING (dock_id) WHERE shipment_id = %s ORDER BY slot_start_utc", (shipment_id,)).fetchall()
    ship["alerts"] = conn.execute("SELECT * FROM compliance_breach_alerts WHERE shipment_id = %s ORDER BY alert_id", (shipment_id,)).fetchall()
    ship["history"] = conn.execute(
        "SELECT entity, entity_id, old_status, new_status, note, changed_by, changed_at_utc FROM status_audit_log WHERE shipment_id = %s ORDER BY audit_id", (shipment_id,)).fetchall()
    return ship


@app.get("/shipments/{shipment_id}", tags=["Shipments"])
def get_shipment(shipment_id: int, _: AnyUser):
    with database() as conn:
        return shipment_details(conn, shipment_id)


class Dispatch(BaseModel):
    reefer_id: int
    customs_code: str = Field(min_length=3, max_length=30)
    total_packages: int = Field(gt=0)


class Slot(BaseModel):
    dock_id: int
    start: AwareDatetime
    end: AwareDatetime


class Reason(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@app.post("/shipments/{shipment_id}/dock", status_code=201, tags=["Shipments"])
def book_dock(shipment_id: int, body: Slot, user: DockPlanner):
    with database(user) as conn:
        row = conn.execute("CALL sp_reserve_dock_slot(%s, %s, %s, %s)", (body.dock_id, shipment_id, body.start, body.end)).fetchone()
    return {"reservation_id": row["p_reservation_id"]}


@app.post("/shipments/{shipment_id}/dispatch", tags=["Shipments"])
def dispatch(shipment_id: int, body: Dispatch, user: Dispatcher):
    with database(user) as conn:
        row = conn.execute("CALL sp_dispatch_shipment_and_manifest(%s, %s, %s, %s)", (shipment_id, body.reefer_id, body.customs_code, body.total_packages)).fetchone()
    return {"manifest_id": row["p_manifest_id"]}


@app.post("/shipments/{shipment_id}/deliver", status_code=204, tags=["Shipments"])
def deliver(shipment_id: int, user: Dispatcher):
    with database(user) as conn:
        conn.execute("CALL sp_deliver_shipment(%s)", (shipment_id,))


@app.post("/shipments/{shipment_id}/cancel", status_code=204, tags=["Shipments"])
def cancel(shipment_id: int, body: Reason, user: Dispatcher):
    with database(user) as conn:
        conn.execute("CALL sp_cancel_shipment(%s, %s)", (shipment_id, body.reason))


@app.get("/shipments/{shipment_id}/trucks", tags=["Shipments"])
def suitable_trucks(shipment_id: int, _: Dispatcher, limit: Annotated[int, Query(ge=1, le=100)] = 20):
    """Free trucks that can carry this shipment: those at the origin hub first, then the closest fit."""
    with database() as conn:
        one_or_404(conn.execute("SELECT 1 FROM shipments WHERE shipment_id = %s", (shipment_id,)).fetchone(), "This shipment")
        return conn.execute("""
            SELECT r.reefer_id, r.unit_code, h.hub_code AS home_hub, r.min_temp_capability_c, r.max_temp_capability_c, r.payload_capacity_kg
            FROM shipments s
            JOIN reefer_units r ON r.health_status = 'AVAILABLE' AND r.min_temp_capability_c <= s.req_min_temp_c
                 AND r.max_temp_capability_c >= s.req_max_temp_c AND r.payload_capacity_kg >= s.cargo_weight_kg
            JOIN hubs h ON h.hub_id = r.home_hub_id
            WHERE s.shipment_id = %s AND NOT EXISTS (SELECT 1 FROM driver_trips t WHERE t.reefer_id = r.reefer_id AND t.trip_status IN ('ASSIGNED', 'READY'))
            ORDER BY r.home_hub_id <> s.origin_hub_id, r.payload_capacity_kg, r.reefer_id LIMIT %s""", (shipment_id, limit)).fetchall()


@app.get("/shipments/{shipment_id}/readings", tags=["Shipments"])
def shipment_readings(shipment_id: int, _: AnyUser, limit: Annotated[int, Query(ge=1, le=5000)] = 500):
    """The newest sensor readings of a shipment, oldest first."""
    found = readings.find({"shipment_id": shipment_id, "is_duplicate": False}, {"_id": 0, "recorded_at_utc": 1, "metrics": 1, "location": 1, "diagnostics": 1})
    return list(found.sort("recorded_at_utc", -1).limit(limit))[::-1]


@app.get("/track/{tracking_number}", tags=["Customers"])
def track(tracking_number: str):
    """Public: shows only where a shipment stands."""
    with database() as conn:
        return one_or_404(conn.execute("""
            SELECT s.tracking_number, s.shipment_status AS status, o.city AS from_city, d.city AS to_city, s.created_at, s.dispatched_at, s.delivered_at, s.sla_deadline_utc AS promised_by
            FROM shipments s JOIN hubs o ON o.hub_id = s.origin_hub_id JOIN hubs d ON d.hub_id = s.dest_hub_id
            WHERE s.tracking_number = %s""", (tracking_number.upper(),)).fetchone(), "This tracking number")


# --------------------------------------------------------------------------- docks
@app.get("/docks", tags=["Docks"])
def list_docks(_: AnyUser, hub_id: int | None = None):
    with database() as conn:
        return conn.execute("SELECT * FROM vw_hub_dock_availability WHERE %(hub)s::int IS NULL OR hub_id = %(hub)s ORDER BY dock_id", {"hub": hub_id}).fetchall()


@app.get("/docks/{dock_id}/bookings", tags=["Docks"])
def dock_bookings(dock_id: int, _: AnyUser, start: AwareDatetime, end: AwareDatetime):
    with database() as conn:
        return conn.execute("""
            SELECT r.reservation_id, r.shipment_id, s.tracking_number, r.slot_start_utc, r.slot_end_utc, r.reservation_status
            FROM dock_reservations r JOIN shipments s USING (shipment_id)
            WHERE r.dock_id = %s AND r.reservation_status <> 'CANCELLED' AND r.slot_start_utc < %s AND r.slot_end_utc > %s
            ORDER BY r.slot_start_utc""", (dock_id, end, start)).fetchall()


@app.get("/shipments/{shipment_id}/docks", tags=["Shipments"])
def suitable_docks(shipment_id: int, _: DockPlanner, hub_id: int, start: AwareDatetime, end: AwareDatetime):
    """Docks at a hub that suit this shipment and are free for the whole slot."""
    with database() as conn:
        docks = conn.execute("""
            SELECT f.* FROM shipments s
            CROSS JOIN LATERAL fn_get_compatible_docks(%s, s.req_min_temp_c, s.req_max_temp_c, %s, %s, s.cargo_weight_kg) f
            WHERE s.shipment_id = %s ORDER BY f.max_capacity_kg, f.dock_id""", (hub_id, start, end, shipment_id)).fetchall()
        if not docks:
            one_or_404(conn.execute("SELECT 1 FROM shipments WHERE shipment_id = %s", (shipment_id,)).fetchone(), "This shipment")
    return rows_as_json(docks)


@app.post("/bookings/{reservation_id}/check-in", status_code=204, tags=["Docks"])
def check_in(reservation_id: int, user: DockPlanner):
    with database(user) as conn:
        conn.execute("CALL sp_check_in_dock(%s)", (reservation_id,))


@app.post("/bookings/{reservation_id}/cancel", status_code=204, tags=["Docks"])
def cancel_booking(reservation_id: int, user: DockPlanner):
    with database(user) as conn:
        conn.execute("CALL sp_cancel_dock_slot(%s)", (reservation_id,))


@app.get("/trucks", tags=["Trucks"])
def list_trucks(_: AnyUser, status: Literal["AVAILABLE", "IN_TRANSIT", "MAINTENANCE", "QUARANTINED"] | None = None, hub_id: int | None = None,
                after: int = 0, limit: Annotated[int, Query(ge=1, le=500)] = 100):
    with database() as conn:
        return conn.execute("""
            SELECT r.*, h.hub_code AS home_hub FROM reefer_units r JOIN hubs h ON h.hub_id = r.home_hub_id
            WHERE r.reefer_id > %(after)s AND (%(status)s::text IS NULL OR r.health_status = %(status)s) AND (%(hub)s::int IS NULL OR r.home_hub_id = %(hub)s)
            ORDER BY r.reefer_id LIMIT %(limit)s""", {"after": after, "status": status, "hub": hub_id, "limit": limit}).fetchall()


# ----------------------------------------------------------------------- telemetry
class Reading(BaseModel):
    reefer_id: int
    packet_seq_no: int = Field(ge=0)
    recorded_at: AwareDatetime
    temp_c: float = Field(ge=-90, le=90)
    humidity_pct: float = Field(default=50, ge=0, le=100)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    door_open: bool = False
    shipment_id: int | None = Field(default=None, description="Read from the cargo label when the truck was loaded")
    diagnostics: dict = Field(default_factory=dict, description="Anything else the sensor sends")


@app.post("/telemetry", status_code=202, tags=["Trucks"], dependencies=[Depends(from_device)])
def receive(batch: Annotated[list[Reading], Field(min_length=1, max_length=500)]):
    """Stores packets as they come. Works without the core database, so an outage there loses no reading."""
    now = datetime.now(timezone.utc)
    if any(r.recorded_at > now + timedelta(minutes=5) for r in batch):
        raise HTTPException(422, "A reading has a time in the future. Check the clock of the sensor.")
    docs = [
        {
            "reefer_id": r.reefer_id,
            "packet_seq_no": r.packet_seq_no,
            "recorded_at_utc": r.recorded_at,
            "received_at_utc": now,
            "metrics": {"temp_c": r.temp_c, "humidity_pct": r.humidity_pct, "door_open": r.door_open},
            "location": {"type": "Point", "coordinates": [r.longitude, r.latitude]},
            "diagnostics": r.diagnostics,
            "claimed_shipment_id": r.shipment_id,
            "is_duplicate": False,
            "sync_state": "NEW",
        }
        for r in batch
    ]
    duplicates = 0
    try:
        readings.insert_many(docs, ordered=False)
    except BulkWriteError as error:
        failed = error.details["writeErrors"]
        if any(e["code"] != 11000 for e in failed):
            raise
        duplicates = len(failed)  # the unique index already holds these packets
    return {"stored": len(docs) - duplicates, "duplicates": duplicates}


# -------------------------------------------------------------------------- alerts
class AlertChange(BaseModel):
    status: Literal["ACKNOWLEDGED", "QUARANTINED", "RESOLVED"]
    note: str | None = Field(default=None, max_length=500)


@app.get("/alerts", tags=["Alerts"])
def list_alerts(_: AnyUser, status: Literal["OPEN", "ACKNOWLEDGED", "QUARANTINED", "RESOLVED"] = "OPEN",
                before: int | None = None, limit: Annotated[int, Query(ge=1, le=200)] = 50):
    with database() as conn:
        return conn.execute("""
            SELECT a.*, s.tracking_number, s.cargo_category, s.declared_value_pkr, s.shipment_status, c.company_name, r.unit_code
            FROM compliance_breach_alerts a JOIN shipments s USING (shipment_id) JOIN customers c USING (customer_id) JOIN reefer_units r ON r.reefer_id = a.reefer_id
            WHERE a.resolution_status = %(status)s AND (%(before)s::bigint IS NULL OR a.alert_id < %(before)s)
            ORDER BY a.alert_id DESC LIMIT %(limit)s""", {"status": status, "before": before, "limit": limit}).fetchall()


@app.post("/alerts/{alert_id}", status_code=204, tags=["Alerts"])
def handle_alert(alert_id: int, body: AlertChange, user: AlertHandler):
    with database(user) as conn:
        conn.execute("CALL sp_handle_alert(%s, %s, %s)", (alert_id, body.status, body.note))


# ------------------------------------------------------------- preventing spoilage
class TruckRescue(BaseModel):
    reefer_id: int
    note: str | None = Field(default=None, max_length=500)


class DockRescue(Slot):
    note: str | None = Field(default=None, max_length=500)


@app.get("/warnings", tags=["Preventing spoilage"])
def list_warnings(_: AnyUser, status: Literal["OPEN", "ACTED", "CLOSED", "TOO_LATE"] = "OPEN", limit: Annotated[int, Query(ge=1, le=200)] = 50):
    with database() as conn:
        return conn.execute("""
            SELECT w.*, s.tracking_number, s.cargo_category, s.declared_value_pkr, r.unit_code AS truck
            FROM early_warnings w JOIN shipments s USING (shipment_id) JOIN reefer_units r ON r.reefer_id = w.reefer_id
            WHERE w.warning_status = %s ORDER BY w.warning_id DESC LIMIT %s""", (status, limit)).fetchall()


@app.post("/warnings/{warning_id}/close", status_code=204, tags=["Preventing spoilage"])
def close_warning(warning_id: int, body: Reason, user: AlertHandler):
    with database(user) as conn:
        conn.execute("CALL sp_close_warning(%s, %s)", (warning_id, body.reason))


@app.get("/shipments/{shipment_id}/rescue", tags=["Preventing spoilage"])
def rescue_options(shipment_id: int, _: AlertHandler):
    """Docks and spare trucks that can take the load, quickest first, from the truck's last position."""
    last = newest(shipment_id)
    if last is None:
        raise HTTPException(404, "No sensor reading has been received for this shipment yet, so its position is unknown.")
    longitude, latitude = last["location"]["coordinates"]
    with database() as conn:
        ship = conn.execute("SELECT req_min_temp_c, req_max_temp_c FROM shipments WHERE shipment_id = %s", (shipment_id,)).fetchone()
        options = conn.execute("SELECT * FROM fn_rescue_options(%s, %s::numeric, %s::numeric)", (shipment_id, latitude, longitude)).fetchall()
    left = minutes_left(shipment_id, last, float(ship["req_min_temp_c"]), float(ship["req_max_temp_c"]))
    if left is not None:
        for option in options:
            option["in_time"] = option["minutes_away"] <= left
    advice = None
    if not any(option.get("in_time", True) for option in options):
        advice = "Nothing on this list can be reached in time. Ask the driver to keep the doors closed and restart the cooling unit, and start the quickest option now."
    return {"position": {"latitude": latitude, "longitude": longitude, "at": last["recorded_at_utc"]}, "minutes_left": left, "options": options, "advice": advice}


@app.post("/shipments/{shipment_id}/rescue/truck", status_code=204, tags=["Preventing spoilage"])
def rescue_with_truck(shipment_id: int, body: TruckRescue, user: AlertHandler):
    with database(user) as conn:
        conn.execute("CALL sp_rescue_with_truck(%s, %s, %s)", (shipment_id, body.reefer_id, body.note))


@app.post("/shipments/{shipment_id}/rescue/dock", status_code=201, tags=["Preventing spoilage"])
def rescue_with_dock(shipment_id: int, body: DockRescue, user: AlertHandler):
    with database(user) as conn:
        row = conn.execute("CALL sp_rescue_with_dock(%s, %s, %s, %s, %s)", (shipment_id, body.dock_id, body.start, body.end, body.note)).fetchone()
    return {"reservation_id": row["p_reservation_id"]}


def record_page(shipment_id: int) -> str:
    with database() as conn:  # given back before the slower work, so that other requests do not wait for it
        ship = shipment_details(conn, shipment_id)
        warnings = conn.execute("SELECT * FROM early_warnings WHERE shipment_id = %s ORDER BY warning_id", (shipment_id,)).fetchall()
        actions = conn.execute("""
            SELECT a.*, r.unit_code AS new_truck, d.dock_code FROM rescue_actions a LEFT JOIN reefer_units r ON r.reefer_id = a.new_reefer_id
            LEFT JOIN dock_reservations b USING (reservation_id) LEFT JOIN loading_docks d USING (dock_id)
            WHERE a.shipment_id = %s ORDER BY a.action_id""", (shipment_id,)).fetchall()
        proof = conn.execute("SELECT * FROM proofs_of_delivery WHERE shipment_id = %s", (shipment_id,)).fetchone()
        decision = conn.execute("SELECT * FROM cargo_decisions WHERE shipment_id = %s", (shipment_id,)).fetchone()
    series = list(readings.find({"shipment_id": shipment_id, "is_duplicate": False}, {"_id": 0, "recorded_at_utc": 1, "metrics": 1, "excursion": 1}).sort("recorded_at_utc", 1))
    return build(ship, series, warnings, actions, proof, decision)


@app.get("/shipments/{shipment_id}/record", response_class=HTMLResponse, tags=["Preventing spoilage"])
def compliance_record(shipment_id: int, _: AnyUser):
    """A printable page with the temperature history and every decision."""
    return record_page(shipment_id)


@app.get("/my/shipments/{shipment_id}/record", response_class=HTMLResponse, tags=["Customer pages"])
def my_certificate(shipment_id: int, user: Customer):
    """The same page for the customer, after the database has confirmed that the shipment is theirs."""
    with portal(user) as conn:
        one_or_404(conn.execute("SELECT 1 FROM shipments WHERE shipment_id = %s", (shipment_id,)).fetchone(), "This shipment")
    return record_page(shipment_id)


# ------------------------------------------------------------------------- reports
@app.get("/reports/value", tags=["Reports"])
def value_at_risk(_: Manager):
    """PKR value under alert, under early warning, and saved by acting early."""
    with database() as conn:
        return conn.execute("SELECT * FROM vw_value_at_risk").fetchall()


@app.get("/reports/compliance", tags=["Reports"])
def compliance(_: Manager):
    with database() as conn:
        return conn.execute("SELECT * FROM vw_coldchain_compliance_summary ORDER BY origin_hub_code, cargo_category").fetchall()


@app.get("/reports/at-risk", tags=["Reports"])
def at_risk(_: Manager, limit: Annotated[int, Query(ge=1, le=500)] = 100):
    with database() as conn:
        return conn.execute("""SELECT * FROM vw_highvalue_atrisk_shipments WHERE shipment_status IN ('DISPATCHED', 'IN_TRANSIT', 'BREACHED')
                               ORDER BY shipment_status = 'BREACHED' DESC, shipment_id DESC LIMIT %s""", (limit,)).fetchall()


@app.get("/reports/telemetry", tags=["Reports"])
def telemetry_report(_: Manager):
    """From the materialized view, so it can be up to five minutes old."""
    with database() as conn:
        return conn.execute("SELECT h.hub_code, m.* FROM mv_hub_monthly_telemetry m JOIN hubs h USING (hub_id) ORDER BY month_utc, hub_id").fetchall()


@app.get("/reports/delivery", tags=["Reports"])
def delivery(_: Manager):
    with database() as conn:
        return conn.execute("""
            SELECT h.hub_code AS origin, count(*) AS delivered, count(*) FILTER (WHERE s.delivered_at <= s.sla_deadline_utc) AS on_time,
                   round(100.0 * count(*) FILTER (WHERE s.delivered_at <= s.sla_deadline_utc) / count(*), 2) AS on_time_pct
            FROM shipments s JOIN hubs h ON h.hub_id = s.origin_hub_id WHERE s.shipment_status = 'DELIVERED' GROUP BY h.hub_code ORDER BY h.hub_code""").fetchall()


# -------------------------------------------------------------------- hubs, system
@app.get("/hubs/{tag}/shipments", tags=["Hubs"])
def hub_shipments(tag: Literal["khi", "lhr", "isb"], _: AnyUser, destination: int | None = None, limit: Annotated[int, Query(ge=1, le=200)] = 50):
    """The shipments as one hub sees them, from its own copy. Works while the core database is down."""
    try:
        with hub_pools[tag].connection() as conn:
            rows = conn.execute("""SELECT shipment_id, tracking_number, origin_hub_id, dest_hub_id, shipment_status, cargo_category, breach_count FROM shipments_all
                WHERE %(d)s::int IS NULL OR dest_hub_id = %(d)s ORDER BY shipment_id DESC LIMIT %(n)s""", {"d": destination, "n": limit}).fetchall()
        return rows_as_json(rows)
    except (psycopg.OperationalError, PoolTimeout) as error:
        print(f"Hub {tag}: {error!r}", flush=True)
        raise HTTPException(503, f"The {tag.upper()} hub cannot be reached.") from None


@app.get("/health", tags=["System"])
def health():
    """Public: whether this service can do its work."""
    with database() as conn:
        conn.execute("SELECT 1")
    client.admin.command("ping")
    return {"status": "ok"}


# Addresses are tried in this order: first the busy ones above, then the pages of each role, then the files of the web app
app.include_router(portals.router)
app.include_router(control.router)
app.mount("/", StaticFiles(directory="web", html=True, check_dir=False), name="web")
