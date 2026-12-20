"""The compliance record of one shipment: a single printable A4 page without outside files."""
from __future__ import annotations

from datetime import datetime, timezone
from html import escape

WIDTH, HEIGHT, LEFT, BOTTOM = 720, 220, 40, 24

STYLE = """
@page { size: A4; margin: 15mm }
body { font: 13px/1.45 Arial, sans-serif; color: #40513B; background: #EDF1D6; max-width: 760px; margin: 24px auto; padding: 0 16px }
h1 { font-size: 21px; margin: 0 0 2px } h2 { font-size: 15px; margin: 22px 0 6px; border-bottom: 2px solid #609966; break-after: avoid }
table { border-collapse: collapse; width: 100% } th, td { text-align: left; padding: 3px 8px 3px 0; border-bottom: 1px solid #9DC08B; vertical-align: top }
.facts { display: grid; grid-template-columns: 1fr 1fr; gap: 2px 24px } .result { font-size: 15px; font-weight: bold; margin: 14px 0; border-left: 6px solid #609966; padding-left: 10px }
svg { width: 100%; height: auto } svg text { fill: #40513B } tr, svg { break-inside: avoid }
.sign { margin-top: 44px; display: flex; gap: 40px } .sign div { flex: 1; border-top: 1px solid #40513B; padding-top: 4px } .signature { width: 260px; height: 87px }
@media print { body { background: none } }
"""


def when(value) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M") if value else "-"


def table(headers: list[str], rows: list[list], empty: str) -> str:
    if not rows:
        return f"<p>{escape(empty)}</p>"
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{escape(str(c if c is not None else '-'))}</td>" for c in row) + "</tr>" for row in rows)
    return f"<table><tr>{head}</tr>{body}</table>"


def chart(readings: list[dict], low: float, high: float) -> str:
    temps = [r["metrics"]["temp_c"] for r in readings]
    first, last = readings[0]["recorded_at_utc"], readings[-1]["recorded_at_utc"]
    span = max((last - first).total_seconds(), 1)
    bottom, top = min(*temps, low) - 1, max(*temps, high) + 1

    def x(at) -> float:
        return round(LEFT + (at - first).total_seconds() / span * (WIDTH - LEFT - 8), 1)

    def y(temp) -> float:
        return round(8 + (top - temp) / (top - bottom) * (HEIGHT - BOTTOM - 8), 1)

    line = " ".join(f"{x(r['recorded_at_utc'])},{y(r['metrics']['temp_c'])}" for r in readings)
    limits = "".join(f'<line x1="{LEFT}" x2="{WIDTH - 8}" y1="{y(v)}" y2="{y(v)}" stroke="#40513B" stroke-width="1.5" stroke-dasharray="5 4"/><text x="{LEFT - 5}" y="{y(v) + 4}" text-anchor="end">{v:g}</text>' for v in (low, high))
    return (f'<svg viewBox="0 0 {WIDTH} {HEIGHT}" font-size="11" font-family="Arial" role="img" aria-label="Temperature over time with both limits">'
            f'<rect x="{LEFT}" y="{y(high)}" width="{WIDTH - LEFT - 8}" height="{round(y(low) - y(high), 1)}" fill="#9DC08B" fill-opacity="0.45"/>{limits}'
            f'<polyline points="{line}" fill="none" stroke="#40513B" stroke-width="2"/>'
            f'<text x="{LEFT}" y="{HEIGHT - 6}">{when(first)}</text><text x="{WIDTH - 8}" y="{HEIGHT - 6}" text-anchor="end">{when(last)}</text></svg>'
            f"<p>Temperature in C. The dashed lines are the limits.</p>")


def outside_periods(readings: list[dict], low: float, high: float) -> list[list]:
    """Each unbroken time outside the limits: start, end, worst temperature and cause."""
    periods, current = [], None
    for r in [*readings, None]:
        temp = r["metrics"]["temp_c"] if r else None
        if r and not low <= temp <= high:
            if current is None:
                current = {"start": r["recorded_at_utc"], "worst": temp, "door": True}
            current["end"] = r["recorded_at_utc"]
            current["worst"] = max(current["worst"], temp) if temp > high else min(current["worst"], temp)
            current["door"] &= r.get("excursion") == "DOOR"
        elif current:
            periods.append([when(current["start"]), when(current["end"]), f"{current['worst']:.2f} C", "Short door opening" if current["door"] else "Breach"])
            current = None
    return periods


def signed(proof: dict) -> str:
    missing = f" Note: {escape(proof['note'])}" if proof["note"] else ""
    return (f"<p>Received by <b>{escape(proof['receiver_name'])}</b>, {proof['packages_received']:,} packages, {when(proof['signed_at'])} UTC.{missing}</p>"
            f'<svg class="signature" viewBox="0 0 600 200" role="img" aria-label="Signature of the receiver"><path d="{escape(proof["signature_path"])}" fill="none" stroke="#40513B" stroke-width="3"/></svg>')


def build(ship: dict, readings: list[dict], warnings: list[dict], actions: list[dict], proof: dict | None = None, decision: dict | None = None) -> str:
    low, high = float(ship["req_min_temp_c"]), float(ship["req_max_temp_c"])
    facts = {
        "Customer": ship["company_name"], "Cargo": ship["cargo_category"].replace("_", " ").title(), "Route": f"{ship['origin']} to {ship['destination']}",
        "Allowed temperature": f"{low:g} to {high:g} C", "Weight": f"{ship['cargo_weight_kg']:,.0f} kg", "Declared value": f"PKR {ship['declared_value_pkr']:,.0f}",
        "Dispatched (UTC)": when(ship["dispatched_at"]), "Delivered (UTC)": when(ship["delivered_at"]), "Truck": ship["truck"] or "-", "Status": ship["shipment_status"].replace("_", " ").title(),
    }
    if not readings:
        result, temperature = "No sensor readings were received for this shipment.", ""
    else:
        temps = [r["metrics"]["temp_c"] for r in readings]
        result = ("The temperature limits were broken. See the alerts below." if ship["breach_count"] else "The cargo stayed within its limits, apart from any short door opening listed below.")
        temperature = (chart(readings, low, high) + f"<p>{len(readings):,} readings. Lowest {min(temps):.2f} C, highest {max(temps):.2f} C, average {sum(temps) / len(temps):.2f} C.</p>"
                       + table(["From (UTC)", "To (UTC)", "Worst", "Cause"], outside_periods(readings, low, high), "No reading was outside the limits."))
    history = [[when(h["changed_at_utc"]), h["entity"].title(), h["new_status"].replace("_", " ").title(), h["changed_by"], h["note"]] for h in ship["history"]]
    sections = [
        ("Temperature", temperature),
        ("Early warnings", table(["Time (UTC)", "Temperature", "Change per minute", "Minutes to limit", "Outcome"],
            [[when(w["raised_at_utc"]), f"{w['temp_c']} C", f"{w['change_c_per_min']:+} C", w["minutes_left"], w["warning_status"].replace("_", " ").title()] for w in warnings], "No early warning was raised.")),
        ("Breach alerts", table(["Time (UTC)", "Measured", "Severity", "State"],
            [[when(a["detected_at_utc"]), f"{a['observed_temp_c']} C", a["severity"].title(), a["resolution_status"].title()] for a in ship["alerts"]], "No breach alert was raised.")),
        ("Rescue decisions", table(["Time (UTC)", "Decision", "By", "Note"],
            [[when(a["decided_at_utc"]), f"Moved to truck {a['new_truck']}" if a["action_type"] == "TRUCK" else f"Sent to dock {a['dock_code']}", a["decided_by"], a["note"]] for a in actions], "No rescue was needed.")),
        ("Decision about the cargo", table(["Time (UTC)", "Decision", "By", "Reason", "Corrective action"],
            [[when(decision["decided_at"]), decision["decision"].title(), decision["decided_by"], decision["reason"], decision["corrective_action"]]], "") if decision else ""),
        ("Proof of delivery", signed(proof) if proof else ""),
        ("History", table(["Time (UTC)", "Item", "Status", "By", "Note"], history, "No history.")),
    ]
    body = "".join(f"<h2>{escape(title)}</h2>{content}" for title, content in sections if content)
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Compliance record {escape(ship["tracking_number"])}</title><style>{STYLE}</style></head><body>'
            f'<h1>Cold-chain compliance record</h1><div>ColdRoute Logistics Pakistan, shipment {escape(ship["tracking_number"])}, printed {when(datetime.now(timezone.utc))} UTC</div>'
            f'<p class="result">{escape(result)}</p><div class="facts">' + "".join(f"<div><b>{escape(k)}:</b> {escape(str(v))}</div>" for k, v in facts.items())
            + f'</div>{body}<div class="sign"><div>Compliance officer</div><div>Quality manager</div></div></body></html>')
