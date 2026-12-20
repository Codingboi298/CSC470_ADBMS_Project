"""Where a load is now, how warm it is, and how many minutes are left. Read from the newest sensor packets."""
from __future__ import annotations

from base import readings
from simulator import CITY, distance_km
from spoilage import CONTEXT, Point, forecast


def newest(shipment_id: int) -> dict | None:
    return readings.find_one({"shipment_id": shipment_id, "is_duplicate": False}, {"_id": 0, "reefer_id": 1, "recorded_at_utc": 1, "metrics": 1, "location": 1, "diagnostics": 1},
                             sort=[("recorded_at_utc", -1)])


def minutes_left(shipment_id: int, last: dict, low: float, high: float) -> float | None:
    """Judged again from the newest readings, because the first estimate of a warning is the least certain.

    None means that there is no sign of a problem, 0 that the limit is already crossed.
    """
    recent = readings.find({"shipment_id": shipment_id, "reefer_id": last["reefer_id"], "is_duplicate": False, "recorded_at_utc": {"$gte": last["recorded_at_utc"] - CONTEXT}},
                           {"recorded_at_utc": 1, "metrics": 1}).sort("recorded_at_utc", 1)
    series = [Point(r["recorded_at_utc"], r["metrics"]["temp_c"], r["metrics"]["door_open"]) for r in recent]
    if not low <= series[-1].temp <= high:
        return 0
    trend = forecast(series, low, high)
    return round(trend.minutes_left, 1) if trend else None


def state(shipment_id: int, low, high, origin: int, dest: int, road_km: int) -> dict | None:
    """The live part of a shipment page, or None before the first packet."""
    last = newest(shipment_id)
    if last is None:
        return None
    longitude, latitude = last["location"]["coordinates"]
    share_left = min(distance_km(latitude, longitude, *CITY[dest]) / distance_km(*CITY[origin], *CITY[dest]), 1)
    return {"temp_c": last["metrics"]["temp_c"], "door_open": last["metrics"]["door_open"], "humidity_pct": last["metrics"]["humidity_pct"],
            "at": last["recorded_at_utc"], "latitude": latitude, "longitude": longitude,
            "cooling": (last.get("diagnostics") or {}).get("compressor"), "minutes_left": minutes_left(shipment_id, last, float(low), float(high)),
            "km_left": round(road_km * share_left)}  # at 60 km/h this is also the number of minutes


def curve(shipment_id: int, most: int = 400) -> list[dict]:
    """Temperatures for a chart, oldest first. Long trips are thinned out, but no reading outside the limits is dropped."""
    found = list(readings.find({"shipment_id": shipment_id, "is_duplicate": False}, {"_id": 0, "recorded_at_utc": 1, "metrics": 1, "location": 1}).sort("recorded_at_utc", 1).limit(5000))
    step = len(found) // most + 1
    return [{"at": r["recorded_at_utc"], "temp_c": r["metrics"]["temp_c"], "door_open": r["metrics"]["door_open"],
             "latitude": r["location"]["coordinates"][1], "longitude": r["location"]["coordinates"][0]}
            for n, r in enumerate(found)
            if n % step == 0 or n == len(found) - 1 or not r["metrics"].get("allowed_min_c", -99) <= r["metrics"]["temp_c"] <= r["metrics"].get("allowed_max_c", 99)]
