"""Tests of early warnings, door openings, rescue options and the compliance record ("crlp test spoilage").

The rules are first judged on many simulated trips, then everything runs live through the API.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta, timezone

import psycopg

from common import core, mongo
from harness import LOGS, Report, summary
from pipeline import Api, Session, hubs_equal_core, send, settle
from simulator import trip
from spoilage import CONTEXT, Point, forecast, is_breach

CARGO = {"PHARMA": (2, 8), "VACCINE": (-22, -15), "DAIRY_MEAT": (0, 4), "CITRUS_MANGO": (4, 10)}


def judge(packets: list[dict], low: float, high: float) -> dict:
    """Runs the two rules over a trip, in the same way as the worker. Times are minutes of the trip."""
    points = [Point(datetime.fromisoformat(p["recorded_at"]), p["temp_c"], p["door_open"]) for p in packets]
    result = {"warning": None, "outside": None, "breach": None, "estimates": {}}
    for minute, now in enumerate(points):
        past = [p for p in points[:minute + 1] if p.at >= now.at - CONTEXT]
        soon = forecast(past, low, high) if result["breach"] is None else None
        if soon:
            result["estimates"][minute] = soon.minutes_left
            if result["warning"] is None:
                result["warning"] = minute
        if result["outside"] is None and not low <= now.temp <= high:
            result["outside"] = minute
        if result["breach"] is None and is_breach(past, low, high):
            result["breach"] = minute
    return result


def rules(out: Report) -> None:
    out.section("The rules on 2,400 simulated trips (200 per row, each with its own noise)")
    rows, all_leads, errors, false_warnings, false_breaches, missed = [], [], {0: [], 5: []}, 0, 0, 0
    for cargo, (low, high) in CARGO.items():
        for scenario in ("normal", "door-open", "cooling-failure"):
            results = [judge(trip(scenario, 1, 1, low, high, seed=seed), low, high) for seed in range(2000, 2200)]
            warned, breached = sum(r["warning"] is not None for r in results), sum(r["breach"] is not None for r in results)
            outside = sum(r["outside"] is not None for r in results)
            leads = [r["outside"] - r["warning"] for r in results if r["outside"] is not None and r["warning"] is not None]
            if scenario == "cooling-failure":
                all_leads += leads
                for later, found in errors.items():
                    found += [r["estimates"][r["warning"] + later] - (r["outside"] - r["warning"] - later) for r in results if r["warning"] is not None and r["warning"] + later in r["estimates"]]
                missed += sum(r["warning"] is None or r["warning"] >= r["outside"] for r in results)
            else:
                false_warnings += warned
                false_breaches += breached
            rows.append([f"{cargo}, {scenario}", outside, warned, breached, f"{min(leads)} / {summary(leads)['median']:.0f} / {max(leads)}" if scenario == "cooling-failure" else "-"])
    out.table(["Cargo and scenario", "Left the limits", "Warned", "Breach", "Lead time min/median/max (min)"], rows)
    out.metrics["lead_minutes_simulated"] = summary(all_leads)
    out.metrics["false_warnings_of_1600"] = false_warnings
    out.metrics["estimate_error_minutes"] = {f"{later} min after the warning": summary(found) for later, found in errors.items()}
    for later, found in errors.items():
        out(f"Estimated minus real minutes left, {later} minutes after the warning: median {summary(found)['median']:+.1f}, from {min(found):+.1f} to {max(found):+.1f}")
    out.check("Every cooling failure is warned about before the limit", missed == 0, f"{800 - missed} of 800")
    out.check("A door opening or a normal trip is never called a breach", false_breaches == 0, f"{false_breaches} of 1600")
    out.check("A door opening or a normal trip gives no early warning", false_warnings == 0, f"{false_warnings} of 1600")

    out.section("Limits of the door rule")
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    stuck = [Point(start + timedelta(minutes=m), 5 if m < 10 else 9, m >= 10) for m in range(60)]
    minute = next(m for m in range(60) if is_breach(stuck[:m + 1], 2, 8))
    out.check("A door left open is still a breach after 15 minutes outside the limits", minute == 25, f"breach {minute - 10} minutes after leaving them")
    sudden = [Point(start + timedelta(minutes=m), 5 if m < 10 else 9, False) for m in range(11)]
    out.check("Without a door opening, the first reading outside is a breach", is_breach(sudden, 2, 8))


def live_warning(out: Report, s: Session) -> None:
    out.section("Cooling failure, live: one packet at a time")
    leads, kinds = [], Counter()
    for n, (cargo, (low, high)) in enumerate(CARGO.items()):
        ship, truck = s.on_the_road(cargo_category=cargo, min_temp_c=low, max_temp_c=high)
        for packet in trip("cooling-failure", ship, truck, low, high, seed=50 + n):
            send([packet])
        settle()
        _, detail = s.dispatcher("GET", f"/shipments/{ship}")
        with core() as conn:
            warnings = conn.execute("SELECT raised_at_utc, minutes_left, warning_status FROM early_warnings WHERE shipment_id = %s", (ship,)).fetchall()
            breach = conn.execute("""SELECT min(t.recorded_at_utc) FROM compliance_breach_alerts a JOIN coldchain_telemetry_logs t USING (telemetry_id)
                                     WHERE a.shipment_id = %s""", (ship,)).fetchone()[0]
        grades = [a["severity"] for a in sorted(detail["alerts"], key=lambda a: a["alert_id"])]
        kinds[(len(warnings), warnings[0][2] if warnings else None, grades in (["CRITICAL"], ["WARNING", "CRITICAL"]))] += 1
        leads.append((breach - warnings[0][0]).total_seconds() / 60)
        out(f"{cargo:<14} warning {leads[-1]:.0f} minutes before the breach (the system estimated {warnings[0][1]})")
    out.metrics["lead_minutes_live"] = summary(leads)
    out.check("One warning, then one alert (or one that rises from WARNING to CRITICAL), and the warning ends as TOO_LATE", kinds == {(1, "TOO_LATE", True): len(CARGO)}, f"{len(CARGO)} shipments")
    out.check("Every warning came before the breach", min(leads) > 0, f"lead time {min(leads):.0f} to {max(leads):.0f} minutes")


def live_door(out: Report, s: Session) -> None:
    out.section("Door opened for five minutes, live")
    ships = []
    for cargo, (low, high) in CARGO.items():
        ship, truck = s.on_the_road(cargo_category=cargo, min_temp_c=low, max_temp_c=high)
        for packet in trip("door-open", ship, truck, low, high):
            send([packet])
        ships.append(ship)
    settle()
    with core() as conn:
        alerts, warnings = conn.execute("SELECT (SELECT count(*) FROM compliance_breach_alerts WHERE shipment_id = ANY(%(s)s)), (SELECT count(*) FROM early_warnings WHERE shipment_id = ANY(%(s)s))", {"s": ships}).fetchone()
    with mongo() as client:
        outside = client["crlp_telemetry"]["sensor_logs"].count_documents({"shipment_id": {"$in": ships}, "excursion": "DOOR"})
    out.check("The air left its limits, but no alert and no warning was raised", outside > 0 and alerts == warnings == 0, f"{outside} readings marked as door opening, {alerts} alerts, {warnings} warnings")


def live_options(out: Report, s: Session) -> None:
    out.section("Every recommended dock and truck can really be booked")
    tried, refused = Counter(), []
    for cargo, weight, position in (("PHARMA", 5000, (25.2, 67.4)), ("VACCINE", 12000, (30.9, 73.6)), ("DAIRY_MEAT", 3000, (33.2, 73.0)), ("CITRUS_MANGO", 9000, (28.4, 69.9))):
        low, high = CARGO[cargo]
        ship, _ = s.on_the_road(cargo_category=cargo, min_temp_c=low, max_temp_c=high, weight_kg=weight)
        twin = s.book(cargo_category=cargo, min_temp_c=low, max_temp_c=high, weight_kg=weight)
        with core() as conn:
            options = conn.execute("SELECT action_type, code, dock_id, reefer_id, slot_start, slot_end FROM fn_rescue_options(%s, %s::numeric, %s::numeric, 10)", (ship, *position)).fetchall()
            conn.commit()
            for kind, code, dock, truck, start, end in options:
                # Judged by the ordinary booking and dispatch procedures, with an identical new shipment
                try:
                    if kind == "DOCK":
                        conn.execute("CALL sp_reserve_dock_slot(%s, %s, %s, %s, NULL)", (dock, twin, start, end))
                    else:
                        conn.execute("CALL sp_dispatch_shipment_and_manifest(%s, %s, 'PK-TEST', 1)", (twin, truck))
                    tried[kind] += 1
                except psycopg.Error as error:
                    refused.append(f"{code}: {error}")
                conn.rollback()
    out.check("All options accepted by the ordinary booking and dispatch procedures", not refused and min(tried["DOCK"], tried["TRUCK"]) > 0, refused[:3] or f"{tried['DOCK']} docks and {tried['TRUCK']} trucks, 4 kinds of cargo")


def live_rescue(out: Report, s: Session) -> None:
    out.section("A shipment saved, live")
    compliance, manager = Api("compliance"), Api("manager")
    value = lambda state: next(v for v in manager("GET", "/reports/value")[1] if v["state"] == state)
    before = value("Saved by early action")
    ship = s.book(cargo_category="VACCINE", min_temp_c=-22, max_temp_c=-15, declared_value_pkr=4_800_000)
    slot = {"start": datetime.now(timezone.utc) + timedelta(hours=1), "end": datetime.now(timezone.utc) + timedelta(hours=3)}
    _, docks = s.dispatcher("GET", f"/shipments/{ship}/docks?hub_id=1&start={slot['start']:%Y-%m-%dT%H:%M:%SZ}&end={slot['end']:%Y-%m-%dT%H:%M:%SZ}")
    _, booking = s.dispatcher("POST", f"/shipments/{ship}/dock", {"dock_id": docks[0]["dock_id"], **slot})
    out.check("Booked, with a cold dock, and checked in there", s.dispatcher("POST", f"/bookings/{booking['reservation_id']}/check-in")[0] == 204, docks[0]["dock_code"])
    truck = s.dispatch(ship)
    _, info = s.dispatcher("GET", f"/shipments/{ship}")
    start = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=150)
    failing = trip("cooling-failure", ship, truck, -22, -15, minutes=150, start=start)
    for minute, packet in enumerate(failing):
        send([packet])
        settle()
        if any(w["shipment_id"] == ship for w in s.dispatcher("GET", "/warnings")[1]):
            break
    out(f"Minute {minute}: {packet['temp_c']} C and rising, limit -15 C. The warning is on the staff list.")
    at_risk = value("Under early warning")
    out.check("Its value is counted as at risk", float(at_risk["value_pkr"]) >= 4_800_000, f"PKR {float(at_risk['value_pkr']):,.0f}")
    _, rescue = s.dispatcher("GET", f"/shipments/{ship}/rescue")
    out(f"About {rescue['minutes_left']} minutes left. Options:")
    out.table(["Option", "Hub", "Distance km", "Minutes", "In time"], [[f"{o['action_type']} {o['code']}", o["hub_code"], o["distance_km"], o["minutes_away"], "yes" if o["in_time"] else "no"] for o in rescue["options"]])
    out.check("At least one option is in time, and the quickest is first", rescue["options"][0]["in_time"] and rescue["advice"] is None)
    choice = next(o for o in rescue["options"] if o["action_type"] == "TRUCK" and o["in_time"])
    out.check("A manager cannot order the rescue", manager("POST", f"/shipments/{ship}/rescue/truck", {"reefer_id": choice["reefer_id"]})[0] == 403)
    status, _ = s.dispatcher("POST", f"/shipments/{ship}/rescue/truck", {"reefer_id": choice["reefer_id"], "note": "Compressor fault, load moved at the roadside"})
    s.trucks.append(choice["reefer_id"])
    out.check("Load moved to the spare truck", status == 204, choice["code"])
    moved = minute + choice["minutes_away"]
    send(failing[minute + 1:moved])  # the old truck keeps reporting until the spare one arrives
    settle()
    after = trip("normal", ship, choice["reefer_id"], -22, -15, minutes=150 - moved, start=start + timedelta(minutes=moved))
    send([{**p, "packet_seq_no": n} for n, p in enumerate(after)])
    settle()
    out.check("Delivered", s.dispatcher("POST", f"/shipments/{ship}/deliver")[0] == 204)
    out.check("The customer sees it as delivered", Api()("GET", f"/track/{info['tracking_number']}")[1]["status"] == "DELIVERED", info["tracking_number"])
    _, detail = s.dispatcher("GET", f"/shipments/{ship}")
    out.check("It arrived without a breach", detail["breach_count"] == 0 and not detail["alerts"] and detail["shipment_status"] == "DELIVERED", f"{len(s.dispatcher('GET', f'/shipments/{ship}/readings')[1])} readings from both trucks")
    without = judge(failing, -22, -15)["breach"]
    out.check("Without the rescue it would have broken the limit", without is not None, f"in minute {without}")
    saved = value("Saved by early action")
    out.check("Its value is counted as saved", float(saved["value_pkr"]) - float(before["value_pkr"]) == 4_800_000, f"PKR {float(saved['value_pkr']) - float(before['value_pkr']):,.0f}")
    with core() as conn:
        old = conn.execute("SELECT health_status FROM reefer_units WHERE reefer_id = %s", (truck,)).fetchone()[0]
        conn.execute("UPDATE reefer_units SET health_status = 'AVAILABLE' WHERE reefer_id = %s", (truck,))
    out.check("The faulty truck went to maintenance", old == "MAINTENANCE", info["truck"])

    out.section("Compliance record")
    status, page = compliance.page(f"/shipments/{ship}/record")
    wanted = (detail["tracking_number"], "<svg", "Early warnings", "Acted", f"Moved to truck {choice['code']}", "Compressor fault, load moved at the roadside", "within its limits")
    out.check("It shows the temperature chart, the warning and the decision", status == 200 and all(w in page for w in wanted), [w for w in wanted if w not in page] or f"{len(page):,} characters")
    out.check("It needs no other files", not re.search(r'(src|href)="', page))
    (LOGS.parent / "compliance_record_example.html").write_text(page, encoding="utf-8", newline="\n")


def live_far_away(out: Report, s: Session) -> None:
    out.section("Cooling failure far from every hub")
    ship, truck = s.on_the_road()
    packets = trip("cooling-failure", ship, truck, 2, 8, minutes=455, fault_at=440)
    for n in range(0, len(packets), 100):
        send(packets[n:n + 100])
    settle()
    _, rescue = s.dispatcher("GET", f"/shipments/{ship}/rescue")
    out(f"Nearest option is {rescue['options'][0]['minutes_away']} minutes away, {rescue['minutes_left']} minutes are left.")
    out.check("The system says plainly that nothing can be reached in time", rescue["advice"] is not None and not any(o["in_time"] for o in rescue["options"]))
    send([{**packets[-1], "packet_seq_no": 999, "temp_c": 9, "recorded_at": datetime.now(timezone.utc).isoformat()}])
    settle()
    _, rescue = s.dispatcher("GET", f"/shipments/{ship}/rescue")
    out.check("After the limit is crossed, no time is left", rescue["minutes_left"] == 0 and rescue["advice"] is not None)


def main() -> bool:
    out = Report("spoilage", "Preventing spoilage: warnings, door openings, rescue, record")
    rules(out)
    s = Session()
    try:
        for step in (live_warning, live_door, live_options, live_rescue, live_far_away):
            step(out, s)
    finally:
        s.remove()
    equal, detail = hubs_equal_core()
    out.section("After cleaning up")
    out.check("Every hub equals the core database", equal, detail)
    return out.close()
