"""The whole story of the project plan, from booking to compliance record ("crlp test story")."""
from __future__ import annotations

from harness import Report
from pipeline import Session, hubs_equal_core, settle
from test_spoilage import live_rescue


def main() -> bool:
    out, s = Report("story", "One vaccine shipment: booked, warned, rescued, delivered"), Session()
    try:
        live_rescue(out, s)
        settle()
        equal, detail = hubs_equal_core()
        out.section("Every database agrees")
        out.check("All three hubs equal the core database", equal, detail)
    finally:
        s.remove()
    return out.close()
