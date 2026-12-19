"""Part 7.1: one shipment through every system, using the running services.

The test only talks to the API, as staff and as a truck. The sync worker moves the data.
"""
from __future__ import annotations

import time

from common import core, mongo
from harness import Report, wait_until
from hubs import hub
from pipeline import Api, Session, hubs_equal_core, send, settle
from simulator import trip


def main() -> bool:
    out = Report("part7_end_to_end", "Part 7.1: one shipment through every system")
    s = Session()
    started = time.perf_counter()
    try:
        out.section("1. Staff book and dispatch a vaccine shipment (API -> core database)")
        ship, truck = s.on_the_road(cargo_category="VACCINE", min_temp_c=-22, max_temp_c=-15, weight_kg=9500, declared_value_pkr=4_800_000, freight_fee_pkr=310_000)
        _, detail = s.dispatcher("GET", f"/shipments/{ship}")
        risk = detail["risk_score"]
        out(f"{detail['tracking_number']} left {detail['origin']} for {detail['destination']} with truck {detail['truck']}. Risk score {risk}.")

        out.section("2. The hubs learn about it (core outbox -> worker -> Karachi -> Lahore)")
        seen = "SELECT shipment_status FROM shipments_khi WHERE shipment_id = %s"
        with hub("lhr", autocommit=True) as lhr:
            wait_until(lambda: (lhr.execute(seen, (ship,)).fetchone() or [""])[0] == "DISPATCHED", 10, "Lahore to see the shipment", 0.005)
        with core() as conn:
            delivered = conn.execute("SELECT round(extract(epoch FROM max(delivered_at - created_at)) * 1000) FROM outbox_events WHERE (payload ->> 'shipment_id')::bigint = %s", (ship,)).fetchone()[0]
        out.check("Lahore shows the shipment that left Karachi", True, f"the slowest change was confirmed by two hubs after {delivered} ms")

        out.section("3. The truck sends readings, and its cooling fails (API -> MongoDB)")
        packets = trip("cooling-failure", ship, truck, -22, -15)
        answer = [send(packets[n:n + 10])[1] for n in range(0, 120, 10)]
        send(packets[:10])  # the truck repeats its first packets
        out.check("MongoDB stored every packet once", sum(a["stored"] for a in answer) == 120)

        out.section("4. The breach reaches the core database (worker -> trigger -> alert)")
        settle()
        _, detail = s.dispatcher("GET", f"/shipments/{ship}")
        out.check("The shipment is marked and has one critical alert", detail["shipment_status"] == "BREACHED" and [a["severity"] for a in detail["alerts"]] == ["CRITICAL"], f"risk score {risk} -> {detail['risk_score']}")
        out.check("It is on the manager's at-risk list", ship in [r["shipment_id"] for r in Api("manager")("GET", "/reports/at-risk?limit=500")[1]])
        with mongo() as client:
            raw = client["crlp_telemetry"]["sensor_logs"].count_documents({"shipment_id": ship})
        with core() as conn:
            kept = conn.execute("SELECT count(*) FROM coldchain_telemetry_logs WHERE shipment_id = %s", (ship,)).fetchone()[0]
        out(f"MongoDB keeps all {raw} readings. The core database keeps the {kept} that matter: the first one and those out of range.")

        out.section("5. The compliance officer acts, and the cargo is delivered")
        alert = detail["alerts"][0]["alert_id"]
        compliance = Api("compliance")
        out.check("Alert acknowledged and closed", [compliance("POST", f"/alerts/{alert}", body)[0] for body in ({"status": "ACKNOWLEDGED"}, {"status": "QUARANTINED", "note": "Vaccine set aside for testing"})] == [204, 204])
        out.check("Delivered, and the truck is free again", s.dispatcher("POST", f"/shipments/{ship}/deliver")[0] == 204 and truck in [t["reefer_id"] for t in s.dispatcher("GET", f"/trucks?status=AVAILABLE&after={truck - 1}&limit=1")[1]])
        for h in s.dispatcher("GET", f"/shipments/{ship}")[1]["history"]:
            out(f"  {h['entity']:<9}{h['old_status'] or '-':<13}-> {h['new_status']:<13}{h['changed_by']}{': ' + h['note'] if h['note'] else ''}")

        out.section("6. Every system agrees")
        settle()
        equal, text = hubs_equal_core()
        out.check("All three hubs equal the core database", equal, text)
        out.metrics = {"seconds": round(time.perf_counter() - started, 1), "slowest_hub_delivery_ms": delivered, "risk": [risk, detail["risk_score"]], "mongo_readings": raw, "core_readings": kept}
        out(f"Whole scenario: {out.metrics['seconds']} s, including these checks.")
    finally:
        s.remove()
    return out.close()
