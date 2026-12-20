"""The pages of customers, drivers, hubs, quality, fleet, finance and managers.

Every change is one call of a stored procedure. Customers are served under their own
database role (portal() in base.py), so row-level security hides all other customers.
"""
from __future__ import annotations

import threading
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Literal

import psycopg
from fastapi import APIRouter, BackgroundTasks, Depends, Query
from pydantic import AwareDatetime, BaseModel, Field

import live
from base import (AnyUser, Customer, Dispatcher, DockPlanner, Driver, Executive, Finance, Fleet, HubManager, Quality, User, database, one_or_404, pool, portal,
                  rows_as_json)
from devices import from_device, trip_started

router = APIRouter()
Cargo = Literal["VACCINE", "PHARMA", "CITRUS_MANGO", "DAIRY_MEAT"]
Limit = Annotated[int, Query(ge=1, le=200)]
Text = Annotated[str, Field(min_length=1, max_length=500)]
CALIBRATION_DAYS = 180  # a temperature sensor must be calibrated twice a year


# ------------------------------------------------------------------------- public
@router.get("/public/network", tags=["Public pages"])
def network():
    """Hubs, cargo types and prices: everything the public pages need."""
    with database() as conn:
        return {
            "hubs": conn.execute("SELECT h.hub_id, h.hub_code, h.hub_name, h.city, l.latitude, l.longitude FROM hubs h JOIN hub_locations l USING (hub_id) ORDER BY h.hub_id").fetchall(),
            "cargo": conn.execute("SELECT * FROM cargo_rules ORDER BY min_temp_c").fetchall(),
            "rates": conn.execute("SELECT * FROM rate_card ORDER BY origin_hub_id, dest_hub_id, cargo_category").fetchall(),
        }


@router.get("/public/quote", tags=["Public pages"])
def quote(origin: int, dest: int, cargo: Cargo, weight_kg: Annotated[Decimal, Query(gt=0, le=25_000)]):
    with database() as conn:
        return one_or_404(conn.execute("SELECT * FROM fn_quote(%s, %s, %s, %s)", (origin, dest, cargo, weight_kg)).fetchone(), "A price for this route")


# ----------------------------------------------------------------------- customers
MY_SHIPMENT = """
    SELECT s.shipment_id, s.tracking_number, s.cargo_category, s.cargo_weight_kg, s.declared_value_pkr, s.freight_fee_pkr, s.req_min_temp_c, s.req_max_temp_c,
           s.shipment_status, s.breach_count, s.created_at, s.dispatched_at, s.delivered_at, s.sla_deadline_utc, o.city AS from_city, d.city AS to_city,
           s.origin_hub_id, s.dest_hub_id, r.unit_code AS truck, w.warning_status = 'OPEN' AS warning_open
    FROM shipments s JOIN hubs o ON o.hub_id = s.origin_hub_id JOIN hubs d ON d.hub_id = s.dest_hub_id LEFT JOIN reefer_units r USING (reefer_id)
    LEFT JOIN early_warnings w ON w.shipment_id = s.shipment_id AND w.warning_status = 'OPEN'
"""


@router.get("/my/summary", tags=["Customer pages"])
def my_summary(user: Customer):
    with portal(user) as conn:
        return conn.execute("""
            SELECT c.company_name, c.credit_limit_pkr, fn_customer_owes(c.customer_id) AS owes_pkr,
                   count(s.shipment_id) AS shipments, count(*) FILTER (WHERE s.shipment_status IN ('DISPATCHED', 'IN_TRANSIT', 'BREACHED')) AS on_the_road,
                   count(*) FILTER (WHERE s.shipment_status = 'DELIVERED') AS delivered, count(*) FILTER (WHERE s.shipment_status = 'BOOKED') AS waiting
            FROM customers c LEFT JOIN shipments s USING (customer_id) GROUP BY c.customer_id""").fetchone()


@router.get("/my/shipments", tags=["Customer pages"])
def my_shipments(user: Customer, before: int | None = None, limit: Limit = 20):
    """The query has no customer in it. The database adds that condition itself."""
    with portal(user) as conn:
        return conn.execute(MY_SHIPMENT + " WHERE %(before)s::bigint IS NULL OR s.shipment_id < %(before)s ORDER BY s.shipment_id DESC LIMIT %(limit)s",
                            {"before": before, "limit": limit}).fetchall()


class Booking(BaseModel):
    origin_hub_id: int
    dest_hub_id: int
    cargo_category: Cargo
    weight_kg: Decimal = Field(gt=0, le=25_000)
    declared_value_pkr: Decimal = Field(gt=0, lt=10**10)


@router.post("/my/shipments", status_code=201, tags=["Customer pages"])
def book(body: Booking, user: Customer):
    with database(user) as conn:
        row = conn.execute("CALL sp_customer_book(%s, %s, %s, %s, %s, %s)",
                           (user.customer_id, body.origin_hub_id, body.dest_hub_id, body.cargo_category, body.weight_kg, body.declared_value_pkr)).fetchone()
    return {"shipment_id": row["p_shipment_id"], "tracking_number": row["p_tracking_number"]}


@router.get("/my/shipments/{shipment_id}", tags=["Customer pages"])
def my_shipment(shipment_id: int, user: Customer):
    with portal(user) as conn:
        ship = one_or_404(conn.execute(MY_SHIPMENT + " WHERE s.shipment_id = %s", (shipment_id,)).fetchone(), "This shipment")
        ship["history"] = conn.execute("""SELECT new_status, note, changed_at_utc FROM status_audit_log WHERE entity = 'shipment' AND shipment_id = %s ORDER BY audit_id""", (shipment_id,)).fetchall()
        ship["rescues"] = conn.execute("""SELECT a.action_type, a.decided_at_utc AS decided_at, r.unit_code AS new_truck FROM rescue_actions a LEFT JOIN reefer_units r ON r.reefer_id = a.new_reefer_id
                                          WHERE a.shipment_id = %s ORDER BY a.action_id""", (shipment_id,)).fetchall()
        ship["proof"] = conn.execute("SELECT receiver_name, packages_received, signature_path, note, signed_at FROM proofs_of_delivery WHERE shipment_id = %s", (shipment_id,)).fetchone()
        ship["decision"] = conn.execute("SELECT decision, reason, decided_at FROM cargo_decisions WHERE shipment_id = %s", (shipment_id,)).fetchone()
        ship["claim"] = conn.execute("SELECT claim_id, amount_pkr, claim_status, answer FROM claims WHERE shipment_id = %s", (shipment_id,)).fetchone()
        ship["road_km"] = conn.execute("SELECT road_km FROM rate_card WHERE origin_hub_id = %s AND dest_hub_id = %s LIMIT 1", (ship["origin_hub_id"], ship["dest_hub_id"])).fetchone()["road_km"]
    # Only now, with the owner confirmed, are the sensor readings fetched from MongoDB
    ship["live"] = live.state(shipment_id, ship["req_min_temp_c"], ship["req_max_temp_c"], ship["origin_hub_id"], ship["dest_hub_id"], ship["road_km"])
    ship["curve"] = live.curve(shipment_id)
    return ship


@router.get("/my/bills", tags=["Customer pages"])
def my_bills(user: Customer, before: int | None = None, limit: Limit = 20):
    with portal(user) as conn:
        return conn.execute("""SELECT manifest_id, shipment_id, tracking_number, billing_amount_pkr, issued_at, bill_status, received_at FROM vw_bills
                               WHERE %(before)s::bigint IS NULL OR manifest_id < %(before)s ORDER BY manifest_id DESC LIMIT %(limit)s""", {"before": before, "limit": limit}).fetchall()


@router.get("/my/claims", tags=["Customer pages"])
def my_claims(user: Customer):
    with portal(user) as conn:
        return {
            "claims": conn.execute("""SELECT c.claim_id, c.shipment_id, s.tracking_number, c.amount_pkr, c.reason, c.claim_status, c.answer, c.submitted_at
                                      FROM claims c JOIN shipments s USING (shipment_id) ORDER BY c.claim_id DESC""").fetchall(),
            "can_claim": conn.execute("""SELECT s.shipment_id, s.tracking_number, s.declared_value_pkr, s.breach_count FROM shipments s
                                         WHERE s.shipment_status = 'DELIVERED' AND NOT EXISTS (SELECT 1 FROM claims c WHERE c.shipment_id = s.shipment_id)
                                         ORDER BY s.breach_count > 0 DESC, s.shipment_id DESC LIMIT 100""").fetchall(),
        }


class NewClaim(BaseModel):
    shipment_id: int
    amount_pkr: Decimal = Field(gt=0, lt=10**12)
    reason: Text


@router.post("/my/claims", status_code=201, tags=["Customer pages"])
def claim(body: NewClaim, user: Customer):
    with database(user) as conn:
        row = conn.execute("CALL sp_submit_claim(%s, %s, %s, %s)", (body.shipment_id, user.customer_id, body.amount_pkr, body.reason)).fetchone()
    return {"claim_id": row["p_claim_id"]}


# ------------------------------------------------------------------------- drivers
TRIP = """
    SELECT t.trip_id, t.trip_status, t.total_packages, t.assigned_at, t.started_at, t.finished_at, t.driver_id, v.full_name AS driver, v.phone, t.reefer_id, r.unit_code AS truck,
           s.shipment_id, s.tracking_number, s.cargo_category, s.cargo_weight_kg, s.req_min_temp_c, s.req_max_temp_c, s.shipment_status, s.breach_count, s.declared_value_pkr,
           s.origin_hub_id, s.dest_hub_id, o.city AS from_city, d.city AS to_city, k.road_km, w.warning_id, w.raised_at_utc AS warned_at
    FROM driver_trips t JOIN drivers v USING (driver_id) JOIN shipments s USING (shipment_id) JOIN reefer_units r ON r.reefer_id = t.reefer_id
    JOIN hubs o ON o.hub_id = s.origin_hub_id JOIN hubs d ON d.hub_id = s.dest_hub_id JOIN rate_card k USING (origin_hub_id, dest_hub_id, cargo_category)
    LEFT JOIN early_warnings w ON w.shipment_id = s.shipment_id AND w.warning_status = 'OPEN'
"""


@router.get("/driver/trip", tags=["Driver pages"])
def my_trip(user: Driver):
    """The open trip of this driver, or else the last finished one."""
    with database() as conn:
        trip = conn.execute(TRIP + """ WHERE t.driver_id = %s AND t.trip_status <> 'CANCELLED'
                                      ORDER BY t.trip_status = 'FINISHED', t.trip_id DESC LIMIT 1""", (user.driver_id,)).fetchone()
        if trip is None:
            return {"trip": None}
        trip["reports"] = conn.execute("SELECT kind, note, reported_at FROM road_reports WHERE trip_id = %s ORDER BY report_id DESC", (trip["trip_id"],)).fetchall()
        trip["rescue"] = conn.execute("""
            SELECT a.action_type, a.decided_at_utc AS decided_at, a.note, r.unit_code AS new_truck, d.dock_code, h.city AS dock_city FROM rescue_actions a
            LEFT JOIN reefer_units r ON r.reefer_id = a.new_reefer_id LEFT JOIN dock_reservations b USING (reservation_id) LEFT JOIN loading_docks d USING (dock_id)
            LEFT JOIN hubs h ON h.hub_id = d.hub_id WHERE a.shipment_id = %s ORDER BY a.action_id DESC LIMIT 1""", (trip["shipment_id"],)).fetchone()
        trip["proof"] = conn.execute("SELECT receiver_name, packages_received, signed_at FROM proofs_of_delivery WHERE trip_id = %s", (trip["trip_id"],)).fetchone()
    on_road = trip["trip_status"] == "DRIVING"
    trip["live"] = live.state(trip["shipment_id"], trip["req_min_temp_c"], trip["req_max_temp_c"], trip["origin_hub_id"], trip["dest_hub_id"], trip["road_km"]) if on_road else None
    return {"trip": trip}


class TruckCheck(BaseModel):
    cooling_ok: bool
    doors_ok: bool
    tyres_ok: bool
    note: str | None = Field(default=None, max_length=500)


@router.post("/driver/trips/{trip_id}/check", tags=["Driver pages"])
def check_truck(trip_id: int, body: TruckCheck, user: Driver):
    with database(user) as conn:
        row = conn.execute("CALL sp_check_truck(%s, %s, %s, %s, %s, %s)", (trip_id, user.driver_id, body.cooling_ok, body.doors_ok, body.tyres_ok, body.note)).fetchone()
    return {"passed": row["p_passed"]}


@router.post("/driver/trips/{trip_id}/start", status_code=204, tags=["Driver pages"])
def start_trip(trip_id: int, user: Driver, later: BackgroundTasks):
    with database(user) as conn:
        conn.execute("CALL sp_start_trip(%s, %s)", (trip_id, user.driver_id))
        shipment_id = conn.execute("SELECT shipment_id FROM driver_trips WHERE trip_id = %s", (trip_id,)).fetchone()["shipment_id"]
    later.add_task(trip_started, shipment_id)  # there are no real trucks here: the demo service plays the sensor


class Problem(BaseModel):
    kind: Literal["COOLING", "BREAKDOWN", "ROAD_CLOSED", "OTHER"]
    note: str | None = Field(default=None, max_length=500)


@router.post("/driver/trips/{trip_id}/report", status_code=204, tags=["Driver pages"])
def report_problem(trip_id: int, body: Problem, user: Driver):
    with database(user) as conn:
        conn.execute("CALL sp_report_problem(%s, %s, %s, %s)", (trip_id, user.driver_id, body.kind, body.note))


class HandOver(BaseModel):
    receiver_name: str = Field(min_length=2, max_length=80)
    packages: int = Field(ge=0)
    signature: str = Field(max_length=20_000)
    note: str | None = Field(default=None, max_length=500)


@router.post("/driver/trips/{trip_id}/deliver", status_code=204, tags=["Driver pages"])
def hand_over(trip_id: int, body: HandOver, user: Driver):
    with database(user) as conn:
        conn.execute("CALL sp_hand_over(%s, %s, %s, %s, %s, %s)", (trip_id, user.driver_id, body.receiver_name, body.packages, body.signature, body.note))


@router.get("/device/shipments/{shipment_id}", tags=["Trucks"], dependencies=[Depends(from_device)])
def for_device(shipment_id: int):
    """What the demo trucks must know: which truck carries the load now, and whether a warning is open."""
    with database() as conn:
        return one_or_404(conn.execute("""
            SELECT s.shipment_id, s.tracking_number, s.shipment_status, s.reefer_id, s.req_min_temp_c, s.req_max_temp_c, s.origin_hub_id, s.dest_hub_id, s.breach_count, c.road_km,
                   EXISTS (SELECT 1 FROM early_warnings w WHERE w.shipment_id = s.shipment_id AND w.warning_status = 'OPEN') AS warning_open,
                   EXISTS (SELECT 1 FROM early_warnings w WHERE w.shipment_id = s.shipment_id AND w.warning_status = 'CLOSED') AS warning_closed,
                   (SELECT greatest(extract(epoch FROM b.slot_start_utc - a.decided_at_utc) / 60, 0)::int FROM rescue_actions a JOIN dock_reservations b USING (reservation_id)
                    WHERE a.shipment_id = s.shipment_id ORDER BY a.action_id DESC LIMIT 1) AS dock_minutes
            FROM shipments s JOIN rate_card c USING (origin_hub_id, dest_hub_id, cargo_category) WHERE s.shipment_id = %s""", (shipment_id,)).fetchone(), "This shipment")


# ---------------------------------------------------------------------- dispatcher
OPEN_TRIP = "('ASSIGNED', 'READY', 'DRIVING')"


@router.get("/dispatch/board", tags=["Dispatch"])
def board(_: Dispatcher, hub_id: int | None = None, before: int | None = None, limit: Limit = 12):
    with database() as conn:
        picked = {"hub": hub_id, "before": before, "limit": limit}
        return {
            "waiting": conn.execute("""
                SELECT s.shipment_id, s.tracking_number, c.company_name, o.city AS from_city, d.city AS to_city, s.origin_hub_id, s.cargo_category, s.cargo_weight_kg,
                       s.req_min_temp_c, s.req_max_temp_c, s.declared_value_pkr, s.created_at, s.sla_deadline_utc,
                       (SELECT l.dock_code FROM dock_reservations b JOIN loading_docks l USING (dock_id) WHERE b.shipment_id = s.shipment_id AND b.reservation_status = 'CHECKED_IN' LIMIT 1) AS at_dock
                FROM shipments s JOIN customers c USING (customer_id) JOIN hubs o ON o.hub_id = s.origin_hub_id JOIN hubs d ON d.hub_id = s.dest_hub_id
                WHERE s.shipment_status = 'BOOKED' AND NOT EXISTS (SELECT 1 FROM driver_trips t WHERE t.shipment_id = s.shipment_id AND t.trip_status IN """ + OPEN_TRIP + """)
                  AND (%(hub)s::int IS NULL OR s.origin_hub_id = %(hub)s) AND (%(before)s::bigint IS NULL OR s.shipment_id < %(before)s)
                ORDER BY s.shipment_id DESC LIMIT %(limit)s""", picked).fetchall(),
            "waiting_total": conn.execute("SELECT count(*) AS n FROM shipments WHERE shipment_status = 'BOOKED' AND (%(hub)s::int IS NULL OR origin_hub_id = %(hub)s)", picked).fetchone()["n"],
            "trips": conn.execute(TRIP + " WHERE t.trip_status IN " + OPEN_TRIP + " ORDER BY t.trip_id DESC").fetchall(),
            "drivers": conn.execute("""
                SELECT v.driver_id, v.full_name, v.phone, h.city, v.driver_status, t.trip_status, s.tracking_number
                FROM drivers v JOIN hubs h ON h.hub_id = v.home_hub_id LEFT JOIN driver_trips t ON t.driver_id = v.driver_id AND t.trip_status IN """ + OPEN_TRIP + """
                LEFT JOIN shipments s USING (shipment_id) ORDER BY v.home_hub_id, v.driver_id""").fetchall(),
            "trucks": conn.execute("""SELECT h.city, count(*) FILTER (WHERE r.health_status = 'AVAILABLE') AS free, count(*) FILTER (WHERE r.health_status = 'IN_TRANSIT') AS on_road,
                                             count(*) FILTER (WHERE r.health_status IN ('MAINTENANCE', 'QUARANTINED')) AS workshop
                                      FROM reefer_units r JOIN hubs h ON h.hub_id = r.home_hub_id GROUP BY h.hub_id ORDER BY h.hub_id""").fetchall(),
        }


class NewTrip(BaseModel):
    shipment_id: int
    reefer_id: int
    driver_id: int
    customs_code: str = Field(min_length=3, max_length=30)
    total_packages: int = Field(gt=0, le=100_000)


@router.post("/dispatch/trips", status_code=201, tags=["Dispatch"])
def assign(body: NewTrip, user: Dispatcher):
    with database(user) as conn:
        row = conn.execute("CALL sp_assign_trip(%s, %s, %s, %s, %s)", (body.shipment_id, body.reefer_id, body.driver_id, body.customs_code, body.total_packages)).fetchone()
    return {"trip_id": row["p_trip_id"]}


class Why(BaseModel):
    reason: Text


@router.post("/dispatch/trips/{trip_id}/cancel", status_code=204, tags=["Dispatch"])
def cancel_trip(trip_id: int, body: Why, user: Dispatcher):
    with database(user) as conn:
        conn.execute("CALL sp_cancel_trip(%s, %s)", (trip_id, body.reason))


@router.get("/live", tags=["Dispatch"])
def live_operations(_: AnyUser):
    """Every truck that is driving with a driver of ours, with its newest reading."""
    with database() as conn:
        trips = conn.execute(TRIP + " WHERE t.trip_status = 'DRIVING' ORDER BY w.warning_id IS NULL, t.trip_id DESC LIMIT 50").fetchall()
        reports = conn.execute("""SELECT p.report_id, p.trip_id, p.kind, p.note, p.reported_at, v.full_name AS driver, s.tracking_number FROM road_reports p JOIN driver_trips t USING (trip_id)
                                  JOIN drivers v USING (driver_id) JOIN shipments s USING (shipment_id) WHERE t.trip_status = 'DRIVING' ORDER BY p.report_id DESC LIMIT 10""").fetchall()
        value = conn.execute("SELECT * FROM vw_value_at_risk").fetchall()
    for trip in trips:
        trip["live"] = live.state(trip["shipment_id"], trip["req_min_temp_c"], trip["req_max_temp_c"], trip["origin_hub_id"], trip["dest_hub_id"], trip["road_km"])
    return {"trips": trips, "reports": reports, "value": value}


@router.get("/live/{shipment_id}/curve", tags=["Dispatch"])
def live_curve(shipment_id: int, _: AnyUser):
    return live.curve(shipment_id)


# ----------------------------------------------------------------------- hub staff
@router.get("/hub/day", tags=["Hub staff"])
def hub_day(user: DockPlanner, day: date, hub_id: int | None = None):
    """The dock plan of one hub for one day in Pakistan, and the loads that still need a dock."""
    hub = user.hub_id or hub_id or 1
    start = datetime(day.year, day.month, day.day, tzinfo=timezone(timedelta(hours=5)))
    with database() as conn:
        return {
            "hub": conn.execute("SELECT hub_id, city, hub_name FROM hubs WHERE hub_id = %s", (hub,)).fetchone(),
            "docks": conn.execute("SELECT dock_id, dock_code, temp_zone_min_c, temp_zone_max_c, max_capacity_kg, dock_status FROM loading_docks WHERE hub_id = %s ORDER BY dock_id", (hub,)).fetchall(),
            "bookings": conn.execute("""
                SELECT b.reservation_id, b.dock_id, l.dock_code, b.slot_start_utc, b.slot_end_utc, b.reservation_status, s.shipment_id, s.tracking_number, s.cargo_category, c.company_name,
                       s.origin_hub_id = b.hub_id AS departing
                FROM dock_reservations b JOIN loading_docks l USING (dock_id) JOIN shipments s USING (shipment_id) JOIN customers c USING (customer_id)
                WHERE b.hub_id = %s AND b.reservation_status <> 'CANCELLED' AND b.slot_start_utc < %s AND b.slot_end_utc > %s ORDER BY b.slot_start_utc, b.reservation_id""",
                (hub, start + timedelta(days=1), start)).fetchall(),
            "waiting": conn.execute("""
                SELECT s.shipment_id, s.tracking_number, s.cargo_category, s.cargo_weight_kg, s.req_min_temp_c, s.req_max_temp_c, s.shipment_status, c.company_name, s.origin_hub_id = %(hub)s AS departing,
                       o.city AS from_city, d.city AS to_city
                FROM shipments s JOIN customers c USING (customer_id) JOIN hubs o ON o.hub_id = s.origin_hub_id JOIN hubs d ON d.hub_id = s.dest_hub_id
                WHERE ((s.origin_hub_id = %(hub)s AND s.shipment_status = 'BOOKED')
                       OR (s.dest_hub_id = %(hub)s AND EXISTS (SELECT 1 FROM driver_trips t WHERE t.shipment_id = s.shipment_id AND t.trip_status = 'DRIVING')))
                  AND NOT EXISTS (SELECT 1 FROM dock_reservations b WHERE b.shipment_id = s.shipment_id AND b.reservation_status <> 'CANCELLED')
                ORDER BY s.shipment_id DESC LIMIT 15""", {"hub": hub}).fetchall(),
        }


@router.post("/hub/same-slot", tags=["Hub staff"])
def same_slot(user: DockPlanner, hub_id: int | None = None):
    """Two users book the same dock for the same hour at the same moment, in two real database sessions."""
    hub = user.hub_id or hub_id or 1
    with database() as conn:
        loads = conn.execute("""
            SELECT s.shipment_id, s.tracking_number, s.req_min_temp_c, s.req_max_temp_c, s.cargo_weight_kg FROM shipments s
            WHERE s.origin_hub_id = %s AND s.shipment_status = 'BOOKED' AND NOT EXISTS (SELECT 1 FROM dock_reservations b WHERE b.shipment_id = s.shipment_id AND b.reservation_status <> 'CANCELLED')
              AND s.cargo_category = 'PHARMA' ORDER BY s.shipment_id DESC LIMIT 2""", (hub,)).fetchall()
        # The first full hour from now in which a suitable dock is still free
        slot = one_or_404(conn.execute("""
            SELECT f.dock_id, f.dock_code, h.start, h.start + interval '1 hour' AS finish
            FROM (SELECT date_trunc('hour', now()) + n * interval '1 hour' AS start FROM generate_series(1, 72) n) h
            CROSS JOIN LATERAL fn_get_compatible_docks(%s, %s, %s, h.start, h.start + interval '1 hour', %s) f ORDER BY h.start, f.dock_id LIMIT 1""",
            (hub, loads[0]["req_min_temp_c"], loads[0]["req_max_temp_c"], max(load["cargo_weight_kg"] for load in loads))).fetchone(), "A free slot")
    together, results = threading.Barrier(2), [None, None]

    def attempt(n: int) -> None:
        began = None
        try:
            with database(User(username=f"{user.username} {n + 1}", role=user.role)) as conn:
                session = conn.info.backend_pid
                together.wait(timeout=10)
                began = datetime.now(timezone.utc)
                conn.execute("CALL sp_reserve_dock_slot(%s, %s, %s, %s)", (slot["dock_id"], loads[n]["shipment_id"], slot["start"], slot["finish"]))
            answer = {"booked": True, "message": "Booked."}
        except psycopg.Error as error:
            answer = {"booked": False, "message": error.diag.message_primary or "The database refused this.", "code": error.sqlstate}
        results[n] = {"user": f"Clerk {n + 1}", "tracking_number": loads[n]["tracking_number"], "session": session, "sent_at": began, "ms": round((datetime.now(timezone.utc) - began).total_seconds() * 1000), **answer}

    clerks = [threading.Thread(target=attempt, args=(n,)) for n in range(2)]
    for clerk in clerks:
        clerk.start()
    for clerk in clerks:
        clerk.join()
    return {"dock_code": slot["dock_code"], "start": slot["start"], "end": slot["finish"], "results": results}


# ------------------------------------------------------------------------- quality
@router.get("/quality/cases", tags=["Quality"])
def cases(_: Quality, state: Literal["open", "decided"] = "open", cargo: Cargo | None = None, before: int | None = None, limit: Limit = 12):
    """Shipments whose limits were broken, newest alert first. A case is open until someone has decided about the cargo."""
    with database() as conn:
        total = conn.execute("SELECT count(*) FILTER (WHERE d.shipment_id IS NULL) AS open, count(d.shipment_id) AS decided FROM shipments s LEFT JOIN cargo_decisions d USING (shipment_id) WHERE s.breach_count > 0").fetchone()
        rows = conn.execute("""
            SELECT a.last_alert, s.shipment_id, s.tracking_number, s.cargo_category, s.declared_value_pkr, s.shipment_status, s.req_min_temp_c, s.req_max_temp_c, c.company_name, r.unit_code AS truck,
                   a.alerts, a.severity, a.worst_c, a.detected_at, d.decision, d.reason, d.corrective_action, d.decided_by, d.decided_at
            FROM shipments s JOIN customers c USING (customer_id) LEFT JOIN reefer_units r USING (reefer_id) LEFT JOIN cargo_decisions d USING (shipment_id)
            CROSS JOIN LATERAL (
                SELECT max(b.alert_id) AS last_alert, count(*) AS alerts, min(b.severity) AS severity, max(b.detected_at_utc) AS detected_at,
                       (array_agg(b.observed_temp_c ORDER BY greatest(b.observed_temp_c - b.allowed_max_temp_c, b.allowed_min_temp_c - b.observed_temp_c) DESC))[1] AS worst_c
                FROM compliance_breach_alerts b WHERE b.shipment_id = s.shipment_id) a
            WHERE s.breach_count > 0 AND (d.shipment_id IS NOT NULL) = %(decided)s AND (%(cargo)s::text IS NULL OR s.cargo_category = %(cargo)s)
              AND (%(before)s::bigint IS NULL OR a.last_alert < %(before)s)
            ORDER BY a.last_alert DESC LIMIT %(limit)s""", {"decided": state == "decided", "cargo": cargo, "before": before, "limit": limit}).fetchall()
    return {"total": total, "cases": rows}


class Decision(BaseModel):
    decision: Literal["RELEASED", "REJECTED"]
    reason: Text
    corrective_action: Text


@router.post("/quality/cases/{shipment_id}", status_code=204, tags=["Quality"])
def decide(shipment_id: int, body: Decision, user: Quality):
    with database(user) as conn:
        conn.execute("CALL sp_decide_cargo(%s, %s, %s, %s)", (shipment_id, body.decision, body.reason, body.corrective_action))


# --------------------------------------------------------------------------- fleet
@router.get("/fleet/trucks", tags=["Fleet"])
def fleet(_: Fleet, view: Literal["workshop", "calibration", "all"] = "workshop", search: Annotated[str, Query(max_length=30)] = "", after: int = 0, limit: Limit = 15):
    with database() as conn:
        totals = conn.execute("""SELECT count(*) AS trucks, count(*) FILTER (WHERE health_status = 'AVAILABLE') AS free, count(*) FILTER (WHERE health_status = 'IN_TRANSIT') AS on_road,
                                        count(*) FILTER (WHERE health_status IN ('MAINTENANCE', 'QUARANTINED')) AS workshop,
                                        count(*) FILTER (WHERE last_calibration_date < current_date - %s) AS calibration FROM reefer_units""", (CALIBRATION_DAYS,)).fetchone()
        trucks = conn.execute("""
            SELECT r.reefer_id, r.unit_code, r.unit_type, h.city, r.min_temp_capability_c, r.max_temp_capability_c, r.payload_capacity_kg, r.health_status, r.last_calibration_date,
                   r.last_calibration_date < current_date - %(days)s AS calibration_due, a.note AS reason, a.changed_at_utc AS since
            FROM reefer_units r JOIN hubs h ON h.hub_id = r.home_hub_id
            LEFT JOIN LATERAL (SELECT note, changed_at_utc FROM status_audit_log l WHERE l.entity = 'truck' AND l.entity_id = r.reefer_id ORDER BY audit_id DESC LIMIT 1) a ON true
            WHERE (%(view)s = 'all' OR (%(view)s = 'workshop' AND r.health_status IN ('MAINTENANCE', 'QUARANTINED'))
                   OR (%(view)s = 'calibration' AND r.last_calibration_date < current_date - %(days)s))
              AND r.unit_code ILIKE '%%' || %(search)s || '%%'
            ORDER BY a.changed_at_utc DESC NULLS LAST, r.last_calibration_date, r.reefer_id OFFSET %(after)s LIMIT %(limit)s""",
            {"view": view, "search": search, "days": CALIBRATION_DAYS, "after": after, "limit": limit}).fetchall()
    return {"totals": totals, "trucks": trucks, "calibration_days": CALIBRATION_DAYS}


@router.get("/fleet/trucks/{reefer_id}", tags=["Fleet"])
def truck_history(reefer_id: int, _: Fleet):
    with database() as conn:
        return {
            "history": conn.execute("SELECT old_status, new_status, note, changed_by, changed_at_utc FROM status_audit_log WHERE entity = 'truck' AND entity_id = %s ORDER BY audit_id DESC LIMIT 20", (reefer_id,)).fetchall(),
            "service": conn.execute("SELECT work_done, calibrated, finished_by, finished_at FROM truck_service WHERE reefer_id = %s ORDER BY service_id DESC LIMIT 20", (reefer_id,)).fetchall(),
        }


@router.post("/fleet/trucks/{reefer_id}/out", status_code=204, tags=["Fleet"])
def take_out(reefer_id: int, body: Why, user: Fleet):
    with database(user) as conn:
        conn.execute("CALL sp_take_out_of_service(%s, %s)", (reefer_id, body.reason))


class Repair(BaseModel):
    work_done: Text
    calibrated: bool


@router.post("/fleet/trucks/{reefer_id}/return", status_code=204, tags=["Fleet"])
def return_truck(reefer_id: int, body: Repair, user: Fleet):
    with database(user) as conn:
        conn.execute("CALL sp_return_to_service(%s, %s, %s)", (reefer_id, body.work_done, body.calibrated))


# ------------------------------------------------------------------------- finance
@router.get("/finance/summary", tags=["Finance"])
def money(_: Finance):
    with database() as conn:
        return {
            "bills": conn.execute("SELECT bill_status, count(*) AS bills, sum(billing_amount_pkr) AS amount_pkr FROM vw_bills GROUP BY bill_status ORDER BY bill_status").fetchall(),
            "claims": conn.execute("SELECT claim_status, count(*) AS claims, sum(amount_pkr) AS amount_pkr FROM claims GROUP BY claim_status ORDER BY claim_status").fetchall(),
        }


@router.get("/finance/bills", tags=["Finance"])
def bills(_: Finance, status: Literal["UNPAID", "PAID", "REFUNDED"] = "UNPAID", search: Annotated[str, Query(max_length=40)] = "", before: int | None = None, limit: Limit = 12):
    with database() as conn:
        return conn.execute("""
            SELECT * FROM vw_bills WHERE bill_status = %(status)s AND (%(before)s::bigint IS NULL OR manifest_id < %(before)s)
              AND (%(search)s = '' OR starts_with(tracking_number, upper(%(search)s)) OR company_name ILIKE '%%' || %(search)s || '%%')
            ORDER BY manifest_id DESC LIMIT %(limit)s""", {"status": status, "search": search, "before": before, "limit": limit}).fetchall()


class Payment(BaseModel):
    reference: str = Field(min_length=3, max_length=60)


@router.post("/finance/bills/{manifest_id}/pay", status_code=204, tags=["Finance"])
def record_payment(manifest_id: int, body: Payment, user: Finance):
    with database(user) as conn:
        conn.execute("CALL sp_record_payment(%s, %s)", (manifest_id, body.reference))


@router.get("/finance/credit", tags=["Finance"])
def credit(_: Finance, offset: int = 0, limit: Limit = 12):
    """Customers by how much of their limit is used. The same two parts as fn_customer_owes, for everyone at once."""
    with database() as conn:
        return conn.execute("""
            WITH open_items AS (
                SELECT customer_id, billing_amount_pkr AS amount FROM vw_bills WHERE bill_status = 'UNPAID'
                UNION ALL
                SELECT customer_id, freight_fee_pkr FROM shipments s WHERE shipment_status = 'BOOKED' AND NOT EXISTS (SELECT 1 FROM cargo_manifests m WHERE m.shipment_id = s.shipment_id)
            )
            SELECT c.customer_id, c.company_name, c.credit_limit_pkr, o.owes_pkr, round(100 * o.owes_pkr / nullif(c.credit_limit_pkr, 0)) AS used_pct,
                   count(*) FILTER (WHERE o.owes_pkr > c.credit_limit_pkr) OVER () AS over_limit
            FROM (SELECT customer_id, sum(amount) AS owes_pkr FROM open_items GROUP BY customer_id) o JOIN customers c USING (customer_id)
            ORDER BY o.owes_pkr / nullif(c.credit_limit_pkr, 0) DESC NULLS LAST, c.customer_id OFFSET %s LIMIT %s""", (offset, limit)).fetchall()


@router.get("/finance/claims", tags=["Finance"])
def all_claims(_: Finance):
    with database() as conn:
        return conn.execute("""
            SELECT k.*, s.tracking_number, s.declared_value_pkr, s.breach_count, s.cargo_category, c.company_name, d.decision, d.reason AS quality_reason
            FROM claims k JOIN shipments s USING (shipment_id) JOIN customers c ON c.customer_id = k.customer_id LEFT JOIN cargo_decisions d USING (shipment_id)
            ORDER BY k.claim_status = 'SUBMITTED' DESC, k.claim_id DESC LIMIT 100""").fetchall()


class ClaimAnswer(BaseModel):
    status: Literal["APPROVED", "REJECTED"]
    answer: Text


@router.post("/finance/claims/{claim_id}", status_code=204, tags=["Finance"])
def answer_claim(claim_id: int, body: ClaimAnswer, user: Finance):
    with database(user) as conn:
        conn.execute("CALL sp_decide_claim(%s, %s, %s)", (claim_id, body.status, body.answer))


# ------------------------------------------------------------ managers, executives
@router.get("/manager/hub", tags=["Managers"])
def hub_performance(user: HubManager, hub_id: int | None = None):
    hub = user.hub_id or hub_id or 1
    with database() as conn:
        return {
            "hub": conn.execute("SELECT hub_id, city, hub_name FROM hubs WHERE hub_id = %s", (hub,)).fetchone(),
            "months": conn.execute("SELECT * FROM vw_company_months WHERE hub_id = %s ORDER BY month", (hub,)).fetchall(),
            "others": conn.execute("""SELECT h.city, round(100.0 * sum(on_time) / nullif(sum(delivered), 0), 1) AS on_time_pct, round(100.0 * sum(breached) / sum(shipments), 1) AS breach_pct
                                      FROM vw_company_months m JOIN hubs h USING (hub_id) GROUP BY h.hub_id ORDER BY h.hub_id""").fetchall(),
            "docks": conn.execute("""
                SELECT CASE WHEN l.temp_zone_max_c <= 8 THEN 'Frozen' WHEN l.temp_zone_max_c <= 12 THEN 'Chilled' ELSE 'Cool' END AS zone, l.temp_zone_min_c, l.temp_zone_max_c, count(*) AS docks,
                       count(*) FILTER (WHERE l.dock_status = 'OPERATIONAL') AS working, coalesce(sum(b.hours), 0) AS hours_booked, coalesce(sum(b.bookings), 0) AS bookings
                FROM loading_docks l LEFT JOIN (
                    SELECT dock_id, count(*) AS bookings, sum(extract(epoch FROM slot_end_utc - slot_start_utc) / 3600) AS hours FROM dock_reservations
                    WHERE hub_id = %(hub)s AND reservation_status <> 'CANCELLED' GROUP BY dock_id) b USING (dock_id)
                WHERE l.hub_id = %(hub)s GROUP BY 1, 2, 3 ORDER BY 2""", {"hub": hub}).fetchall(),
            "booked_period": conn.execute("SELECT min(slot_start_utc) AS first, max(slot_end_utc) AS last FROM dock_reservations WHERE hub_id = %s AND reservation_status <> 'CANCELLED'", (hub,)).fetchone(),
        }


@router.get("/executive/overview", tags=["Managers"])
def overview(_: Executive):
    with database() as conn:
        return {
            "months": conn.execute("""SELECT month, sum(shipments) AS shipments, sum(revenue_pkr) AS revenue_pkr, sum(delivered) AS delivered, sum(on_time) AS on_time, sum(breached) AS breached
                                      FROM vw_company_months GROUP BY month ORDER BY month""").fetchall(),
            "value": conn.execute("SELECT * FROM vw_value_at_risk").fetchall(),
            "saved": conn.execute("""
                SELECT s.shipment_id, s.tracking_number, s.cargo_category, s.declared_value_pkr, c.company_name, s.delivered_at,
                       (SELECT CASE a.action_type WHEN 'TRUCK' THEN 'Moved to a spare truck' ELSE 'Sent to a cold dock' END FROM rescue_actions a WHERE a.shipment_id = s.shipment_id ORDER BY a.action_id DESC LIMIT 1) AS how
                FROM shipments s JOIN customers c USING (customer_id)
                WHERE s.shipment_status = 'DELIVERED' AND s.breach_count = 0 AND s.shipment_id IN (SELECT shipment_id FROM rescue_actions WHERE warning_id IS NOT NULL)
                ORDER BY s.delivered_at DESC LIMIT 5""").fetchall(),
        }


@router.get("/executive/routes", tags=["Managers"])
def routes(_: Executive):
    with database() as conn:
        return {
            "routes": conn.execute("SELECT * FROM vw_routes ORDER BY revenue_pkr DESC").fetchall(),
            "customers": conn.execute("""
                SELECT c.company_name, c.customer_tier, t.shipments, t.revenue_pkr, rank() OVER (ORDER BY t.revenue_pkr DESC) AS place,
                       round(100 * t.revenue_pkr / sum(t.revenue_pkr) OVER (), 2) AS share_pct
                FROM (SELECT customer_id, count(*) AS shipments, sum(freight_fee_pkr) AS revenue_pkr FROM shipments WHERE shipment_status <> 'CANCELLED' GROUP BY customer_id) t
                JOIN customers c USING (customer_id) ORDER BY t.revenue_pkr DESC LIMIT 10""").fetchall(),
        }
