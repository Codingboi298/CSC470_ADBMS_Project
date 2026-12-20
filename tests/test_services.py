"""Tests of the running API, sync worker and simulator ("crlp test api").

Everything the tests create is removed again at the end.
"""
from __future__ import annotations

import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from common import core, mongo
from harness import Report, docker, summary, wait_until
from hubs import start, stop
from pipeline import CORE, WORKER, Api, Session, hubs_equal_core, send, settle, waiting
from simulator import trip

NOW = datetime.now(timezone.utc).replace(microsecond=0)


def at_once(calls: list) -> list:
    """Runs all calls at the same moment."""
    gate, answers = threading.Barrier(len(calls)), [None] * len(calls)

    def run(n, call):
        gate.wait()
        answers[n] = call()

    threads = [threading.Thread(target=run, args=item) for item in enumerate(calls)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    return answers


def counts(shipment_id: int) -> dict:
    """What each database holds about one shipment's readings."""
    with core() as conn:
        rows, different, alerts, status = conn.execute("""
            SELECT (SELECT count(*) FROM coldchain_telemetry_logs t WHERE t.shipment_id = s.shipment_id),
                   (SELECT count(DISTINCT packet_seq_no) FROM coldchain_telemetry_logs t WHERE t.shipment_id = s.shipment_id),
                   (SELECT count(*) FROM compliance_breach_alerts a WHERE a.shipment_id = s.shipment_id), shipment_status
            FROM shipments s WHERE shipment_id = %s""", (shipment_id,)).fetchone()
    with mongo() as client:
        packets = client["crlp_telemetry"]["sensor_logs"].count_documents({"shipment_id": shipment_id})
    return {"mongo": packets, "core": rows, "core_different": different, "alerts": alerts, "status": status}


def access(out: Report, s: Session) -> None:
    out.section("Sign-in and roles")
    visitor, manager, compliance = Api(), Api("manager"), Api("compliance")
    out.check("Wrong password refused", visitor("POST", "/login", {"username": "admin", "password": "guess"})[0] == 401)
    out.check("Unknown user gets the same answer", visitor("POST", "/login", {"username": "nobody", "password": "guess"})[1] == {"detail": "The user name or password is wrong."})
    out.check("No token refused", visitor("GET", "/shipments")[0] == 401)
    forged = Api()
    body, signature = manager.token.split(".")
    forged.token = f"{body[:-4]}AAAA.{signature}"
    out.check("Changed token refused", forged("GET", "/shipments")[0] == 401)
    out.check("Manager cannot dispatch", manager("POST", "/shipments/1/deliver")[0] == 403)
    out.check("Dispatcher cannot read reports", s.dispatcher("GET", "/reports/compliance")[0] == 403)
    out.check("Compliance officer can", compliance("GET", "/reports/compliance")[0] == 200)
    paths = ["/shipments?status=BREACHED&limit=5", "/shipments/1", "/shipments/1/readings", "/docks?hub_id=1", "/docks/1/bookings?start=2025-01-01T00:00:00Z&end=2025-02-01T00:00:00Z", "/trucks?status=AVAILABLE", "/alerts",
             "/reports/at-risk", "/reports/telemetry", "/reports/delivery", "/hubs/khi/shipments", "/hubs/lhr/shipments", "/system", "/health"]
    admin = Api("admin")
    answers = {path: admin("GET", path) for path in paths}
    out.check("Every reading page answers with data", all(status == 200 and answer for status, answer in answers.values()), f"{len(paths)} pages")

    out.section("Clear errors")
    for name, (status, answer), expected in (
        ("Same origin and destination", s.dispatcher("POST", "/shipments", {"customer_id": 1, "origin_hub_id": 1, "dest_hub_id": 1, "cargo_category": "PHARMA", "min_temp_c": 2, "max_temp_c": 8, "weight_kg": 1, "declared_value_pkr": 1, "freight_fee_pkr": 1, "deadline": NOW + timedelta(days=1)}), 422),
        ("Deliver a shipment that never left", s.dispatcher("POST", f"/shipments/{s.book()}/deliver"), 409),
        ("Unknown shipment", s.dispatcher("GET", "/shipments/999999999"), 404),
        ("Unknown tracking number", visitor("GET", "/track/NOTHING"), 404),
    ):
        out.check(name, status == expected, f"{status} {answer['detail']}")


def desks(out: Report, _: Session) -> None:
    out.section("Every role reaches its own desk only")
    own = {"customer": "/my/shipments", "driver": "/driver/trip", "dispatcher": "/dispatch/board", "hub": "/hub/day?day=2025-01-01", "compliance": "/quality/cases", "fleet": "/fleet/trucks?view=all",
           "finance": "/finance/summary", "manager": "/manager/hub", "executive": "/executive/overview", "admin": "/lab/queries"}
    users = {name: Api(name) for name in own}
    answers = {(name, desk): users[name]("GET", path)[0] for name in own for desk, path in own.items()}
    # An administrator sees the desks of the staff. A customer's and a driver's page need a customer or a driver. Dispatchers may book docks.
    allowed = {(name, name) for name in own} | {("dispatcher", "hub")} | {("admin", desk) for desk in own if desk not in ("customer", "driver")}
    wrong = [f"{name} at the desk of {desk}: {status}" for (name, desk), status in answers.items() if (status == 200) != ((name, desk) in allowed)]
    out.check("10 roles at 10 desks: open or refused as planned", not wrong and set(answers.values()) == {200, 403}, "; ".join(wrong) or f"{len(allowed)} open, {len(answers) - len(allowed)} refused")
    visitor = Api()
    out.check("Without a sign-in all are closed", {visitor("GET", path)[0] for path in own.values()} == {401})

    first, second = (Api(name)("GET", "/my/shipments?limit=50")[1] for name in ("customer", "customer2"))
    out.check("Two customers see different shipments", first and second and not {s["shipment_id"] for s in first} & {s["shipment_id"] for s in second}, f"{len(first)} and {len(second)} on the first page")
    out.check("A customer cannot read a shipment of another customer", users["customer"]("GET", f"/my/shipments/{second[0]['shipment_id']}")[0] == 404)
    out.check("A customer cannot use the pages of the staff for it either", users["customer"]("GET", f"/shipments/{first[0]['shipment_id']}")[0] == 403)
    out.check("The database lab takes no SQL of its own", users["admin"]("POST", "/lab/queries/SELECT%201")[0] == 404)
    out.check("Hub staff see their own hub, whatever they ask for", users["hub"]("GET", "/hub/day?day=2025-01-01&hub_id=2")[1]["hub"]["hub_id"] == 1)


def story(out: Report, s: Session) -> None:
    out.section("One shipment from booking to delivery, through the API only")
    ship = s.book(cargo_category="VACCINE", min_temp_c=-22, max_temp_c=-15)
    slot = {"start": NOW + timedelta(hours=1), "end": NOW + timedelta(hours=3)}
    query = f"hub_id=1&start={slot['start']:%Y-%m-%dT%H:%M:%SZ}&end={slot['end']:%Y-%m-%dT%H:%M:%SZ}"
    _, docks = s.dispatcher("GET", f"/shipments/{ship}/docks?{query}")
    status, booking = s.dispatcher("POST", f"/shipments/{ship}/dock", {"dock_id": docks[0]["dock_id"], **slot})
    out.check("Dock booked from the list of suitable docks", status == 201, f"{len(docks)} docks offered")
    out.check("Checked in", s.dispatcher("POST", f"/bookings/{booking['reservation_id']}/check-in")[0] == 204)
    truck = s.dispatch(ship)
    packets = trip("normal", ship, truck, -22, -15)
    send(packets)
    settle()
    _, detail = s.dispatcher("GET", f"/shipments/{ship}")
    out.check("First reading set it in transit, without any alert", detail["shipment_status"] == "IN_TRANSIT" and not detail["alerts"])
    out.check("Delivered", s.dispatcher("POST", f"/shipments/{ship}/deliver")[0] == 204)
    _, detail = s.dispatcher("GET", f"/shipments/{ship}")
    out("History: " + " -> ".join(h["new_status"] for h in detail["history"] if h["entity"] == "shipment") + f", by {detail['history'][0]['changed_by']}")
    out.check("All 120 readings can be read back", len(s.dispatcher("GET", f"/shipments/{ship}/readings")[1]) == 120)
    _, public = Api()("GET", f"/track/{detail['tracking_number']}")
    out.check("Public tracking shows the status and nothing private", public["status"] == "DELIVERED" and not {"declared_value_pkr", "customer_id", "company_name"} & public.keys(), ", ".join(public))
    ship = s.book()
    out.check("Cancelled with a reason", s.dispatcher("POST", f"/shipments/{ship}/cancel", {"reason": "Customer withdrew"})[0] == 204)


def competition(out: Report, s: Session) -> None:
    out.section("Competing users")
    other = Api("admin")
    slot = {"start": NOW + timedelta(days=30), "end": NOW + timedelta(days=30, hours=2)}
    query = f"hub_id=1&start={slot['start']:%Y-%m-%dT%H:%M:%SZ}&end={slot['end']:%Y-%m-%dT%H:%M:%SZ}"
    pair = [s.book(), s.book()]
    dock = s.dispatcher("GET", f"/shipments/{pair[0]}/docks?{query}")[1][0]["dock_id"]
    wins = 0
    for n in range(20):
        hour = {"dock_id": dock, "start": slot["start"] + timedelta(hours=3 * n), "end": slot["end"] + timedelta(hours=3 * n)}
        answers = at_once([lambda who=who, ship=ship: who("POST", f"/shipments/{ship}/dock", hour) for who, ship in zip((s.dispatcher, other), pair)])
        wins += sorted(a[0] for a in answers) == [201, 409]
    loser = next(a[1] for a in answers if a[0] == 409)
    out.check("Two users, one dock slot: exactly one wins, 20 times out of 20", wins == 20, loser["detail"])
    crowd = [s.book() for _ in range(15)]
    late = {"dock_id": dock, "start": slot["start"] + timedelta(days=10), "end": slot["end"] + timedelta(days=10)}
    answers = Counter(a[0] for a in at_once([lambda ship=ship: s.dispatcher("POST", f"/shipments/{ship}/dock", late) for ship in crowd]))
    out.check("Fifteen users, one slot: one wins", answers == {201: 1, 409: 14}, dict(answers))
    truck = s.dispatcher("GET", f"/shipments/{crowd[0]}/trucks")[1][0]["reefer_id"]
    s.trucks.append(truck)
    answers = Counter(a[0] for a in at_once([lambda ship=ship: s.dispatcher("POST", f"/shipments/{ship}/dispatch", {"reefer_id": truck, "customs_code": "PK-T", "total_packages": 1}) for ship in crowd[:5]]))
    out.check("Five users, one truck: one wins", answers == {200: 1, 409: 4}, dict(answers))


def telemetry(out: Report, s: Session) -> None:
    out.section("Sensor packets")
    ship, truck = s.on_the_road()
    packets = trip("normal", ship, truck, 2, 8)
    out.check("Unknown device refused", Api()("POST", "/telemetry", packets[:1], {"X-Device-Key": "x"})[0] == 401)
    future = [{**packets[0], "recorded_at": (NOW + timedelta(days=1)).isoformat()}]
    out.check("Reading from the future refused", send(future)[0] == 422)
    for scenario, expected in (("duplicate", {"stored": 120, "duplicates": 24}), ("late", {"stored": 120, "duplicates": 0})):
        ship, truck = s.on_the_road()
        _, answer = send(trip(scenario, ship, truck, 2, 8))
        settle()
        c = counts(ship)
        out.check(f"Scenario {scenario}", answer == expected and c["mongo"] == 120 and c["alerts"] == 0, f"{answer}, {c['alerts']} alerts")
        series = [r["recorded_at_utc"] for r in s.dispatcher("GET", f"/shipments/{ship}/readings")[1]]
        out.check(f"Scenario {scenario}: read back in time order", series == sorted(series))

    out.section("A breach becomes an alert with no manual step")
    ship, truck = s.on_the_road()
    failing = trip("cooling-failure", ship, truck, 2, 8)
    send(failing)
    settle()
    c = counts(ship)
    out.check("Scenario cooling-failure", c["status"] == "BREACHED" and c["alerts"] == 1 and c["mongo"] == 120, c)
    delays = []
    with core(autocommit=True) as conn:
        for n in range(30):
            ship, truck = s.on_the_road()
            packet = {**failing[0], "shipment_id": ship, "reefer_id": truck, "temp_c": 12}
            started = time.perf_counter()
            send([packet])
            wait_until(lambda: conn.execute("SELECT 1 FROM compliance_breach_alerts WHERE shipment_id = %s", (ship,)).fetchone(), 10, "the alert", 0.002)
            delays.append((time.perf_counter() - started) * 1000)
    result = summary(delays)
    out.metrics["breach_delay_ms"] = result
    out.check("Delay from sending a packet to the stored alert is below 2 s", result["max"] < 2000, f"median {result['median']:.0f} ms, 95% {result['p95']:.0f} ms, longest {result['max']:.0f} ms, 30 runs")


def failures(out: Report, s: Session) -> None:
    out.section("Worker stopped, then started again")
    docker("stop", "-t", "3", WORKER)
    ship, truck = s.on_the_road()
    packets = trip("cooling-failure", ship, truck, 2, 8)
    send(packets)
    queue = waiting()
    out(f"While it was off, {queue[0]} readings and {queue[1]} hub changes collected.")
    docker("start", WORKER)
    took = settle() / 1000
    c = counts(ship)
    hot = sum(p["temp_c"] > 8 for p in packets)
    out.check("Nothing lost, nothing twice", queue[0] == 120 and c == {"mongo": 120, "core": hot + 1, "core_different": hot + 1, "alerts": 1, "status": "BREACHED"}, f"{c}, caught up in {took:.1f} s")
    out.metrics["worker_catch_up_s"] = round(took, 1)

    out.section("Worker killed five times during a stream")
    road = [s.on_the_road() for _ in range(6)]
    streams = [trip("cooling-failure", ship, truck, 2, 8) for ship, truck in road]

    def stream(packets):
        for n in range(0, 120, 4):
            send(packets[n:n + 4])
            time.sleep(0.15)

    threads = [threading.Thread(target=stream, args=(p,)) for p in streams]
    [t.start() for t in threads]
    for _ in range(5):
        time.sleep(0.9)
        docker("kill", WORKER)
        docker("start", WORKER)
    [t.join() for t in threads]
    settle()
    results = [counts(ship) for ship, _ in road]
    expected = [sum(p["temp_c"] > 8 for p in packets) for packets in streams]
    ok = all(c["mongo"] == 120 and c["core"] == c["core_different"] and c["core"] in (hot, hot + 1) and c["alerts"] == 1 for c, hot in zip(results, expected))
    out.check("Every reading once, one alert per shipment", ok, f"{sum(c['mongo'] for c in results)} readings, {sum(c['core'] for c in results)} in the core database, {sum(c['alerts'] for c in results)} alerts")

    out.section("Hub stopped, then started again")
    stop("khi")
    ships = [s.book() for _ in range(5)] + [s.book(origin_hub_id=2, dest_hub_id=1) for _ in range(5)]
    for ship in ships:
        s.dispatch(ship)
    time.sleep(2)
    with core() as conn:
        left = dict(conn.execute("SELECT hub_id, count(*) FROM outbox_events WHERE delivered_at IS NULL GROUP BY hub_id").fetchall())
    out.check("Booking goes on, and only Karachi's changes wait", left == {1: 15}, f"waiting per hub: {left}")
    start("khi")
    took = settle() / 1000
    equal, detail = hubs_equal_core()
    out.check("After the restart every hub equals the core database", equal, f"{detail}, caught up in {took:.1f} s")
    out.metrics["hub_catch_up_s"] = round(took, 1)

    out.section("Core database stopped, then started again")
    ship, truck = s.on_the_road()
    docker("stop", CORE)
    packets = trip("cooling-failure", ship, truck, 2, 8)
    status, answer = send(packets)
    out.check("Trucks can still deliver readings", (status, answer) == (202, {"stored": 120, "duplicates": 0}))
    status, answer = s.dispatcher("GET", "/shipments")
    out.check("Staff get a clear message", status == 503, answer["detail"])
    status, answer = s.dispatcher("GET", "/hubs/lhr/shipments?limit=1")
    out.check("Hub copies can still be read", status == 200 and len(answer) == 1, "" if status == 200 else f"{status}: {answer}")
    # The API has several processes. Enough requests at once reach every one of them.
    def all_answer() -> bool:
        with ThreadPoolExecutor(30) as clients:
            return all(status == 200 for status, _ in clients.map(lambda _: s.dispatcher("GET", "/shipments?limit=1"), range(30)))

    for _ in range(4):
        all_answer()  # about 20 s of failing requests
    docker("start", CORE)
    wait_until(lambda: core().close() is None, 60, "the core database", 0.2)
    back = time.perf_counter()
    wait_until(all_answer, 60, "the API to use the core database again", 0.2)
    took = time.perf_counter() - back
    out.check("Every API process answers again within 5 s of the database", took < 5, f"{took:.1f} s")
    out.metrics["api_back_s"] = round(took, 1)
    settle()
    c = counts(ship)
    out.check("The breach is found afterwards", c["alerts"] == 1 and c["status"] == "BREACHED" and c["mongo"] == 120, c)
    equal, detail = hubs_equal_core()
    out.check("Every hub equals the core database", equal, detail)


def main() -> bool:
    out = Report("services", "API, sync worker and simulator")
    s = Session()
    try:
        for step in (access, desks, story, competition, telemetry, failures):
            step(out, s)
    finally:
        start("khi")
        docker("start", CORE)
        wait_until(lambda: core().close() is None, 60, "the core database", 0.2)
        s.remove()
    equal, detail = hubs_equal_core()
    out.section("After cleaning up")
    out.check("Every hub equals the core database", equal, detail)
    return out.close()
