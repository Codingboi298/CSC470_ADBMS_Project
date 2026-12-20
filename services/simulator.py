"""Plays the part of refrigerated trucks and sends their sensor packets to the API.

A trip is simulated faster than real time: one packet per simulated minute. Packets are
dated so that the trip ends now.

Scenarios: normal, late, duplicate, door-open, cooling-failure
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import time
import urllib.request
from datetime import datetime, timedelta, timezone

API = os.environ.get("API_URL", "http://api:8000")
CITY = {1: (24.8607, 67.0011), 2: (31.5204, 74.3587), 3: (33.6844, 73.0479)}
SCENARIOS = ("normal", "late", "duplicate", "door-open", "cooling-failure")


def send(batch: list[dict]) -> dict:
    request = urllib.request.Request(f"{API}/telemetry", json.dumps(batch).encode(), {"Content-Type": "application/json", "X-Device-Key": os.environ["DEVICE_KEY"]})
    with urllib.request.urlopen(request, timeout=10) as answer:
        return json.load(answer)


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Straight line over the globe (haversine), as fn_distance_km in the database."""
    a = math.sin(math.radians(lat2 - lat1) / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(a))


def temperatures(scenario: str, low: float, high: float, minutes: int, seed: int, fault_at: int):
    """(temperature, door open, compressor state) for every minute of the trip.

    Cargo air is pulled towards the cooler's set point. An open door lets warm air in
    quickly. A failed compressor warms the load slowly, about 0.1 C a minute.
    """
    dice = random.Random(seed)
    set_point, temp = (low + high) / 2, (low + high) / 2
    for minute in range(minutes):
        door = scenario == "door-open" and 30 <= minute < 35
        broken = scenario == "cooling-failure" and minute >= fault_at
        if door:
            temp += (high - low) * 0.16
        elif broken:
            temp += 0.1
        else:
            temp += 0.3 * (set_point - temp)
        yield round(temp + dice.gauss(0, 0.08), 2), door, "FAULT" if broken else "OK"


def trip(scenario: str, shipment_id: int, reefer_id: int, low: float, high: float, origin: int = 1, dest: int = 2, minutes: int = 120,
         seed: int = 9, fault_at: int = 40, start: datetime | None = None) -> list[dict]:
    """All packets of one trip, in the order in which they reach the API."""
    start = start or datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=minutes)
    (lat1, lon1), (lat2, lon2) = CITY[origin], CITY[dest]
    km = math.hypot((lat2 - lat1) * 111, (lon2 - lon1) * 111 * math.cos(math.radians((lat1 + lat2) / 2)))
    packets = []
    for minute, (temp, door, compressor) in enumerate(temperatures(scenario, low, high, minutes, seed, fault_at)):
        way = min(minute / 1.3 / km, 1)  # 60 km/h, on roads 1.3 times as long as the straight line
        packets.append({
            "reefer_id": reefer_id, "shipment_id": shipment_id, "packet_seq_no": minute, "recorded_at": (start + timedelta(minutes=minute)).isoformat(),
            "temp_c": temp, "humidity_pct": 55 + (10 if door else 0), "door_open": door,
            "latitude": round(lat1 + (lat2 - lat1) * way, 6), "longitude": round(lon1 + (lon2 - lon1) * way, 6),
            "diagnostics": {"compressor": compressor, "battery_v": 12.6},
        })
    if scenario == "late":  # no signal for 20 minutes: the packets arrive afterwards, newest first
        packets = packets[:40] + packets[60:80] + packets[40:60][::-1] + packets[80:]
    if scenario == "duplicate":  # every fifth packet is sent again
        packets = [copy for n, packet in enumerate(packets) for copy in ([packet] * 2 if n % 5 == 0 else [packet])]
    return packets


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("scenario", choices=SCENARIOS)
    parser.add_argument("--shipment", type=int, required=True)
    parser.add_argument("--truck", type=int, required=True)
    parser.add_argument("--low", type=float, default=2, help="lowest allowed temperature")
    parser.add_argument("--high", type=float, default=8, help="highest allowed temperature")
    parser.add_argument("--origin", type=int, default=1)
    parser.add_argument("--dest", type=int, default=2)
    parser.add_argument("--minutes", type=int, default=120)
    parser.add_argument("--fault-at", type=int, default=40, help="minute in which the cooling fails")
    parser.add_argument("--pause", type=float, default=0.25, help="real seconds between packets")
    args = parser.parse_args()
    packets = trip(args.scenario, args.shipment, args.truck, args.low, args.high, args.origin, args.dest, args.minutes, fault_at=args.fault_at)
    stored = duplicates = 0
    for packet in packets:
        answer = send([packet])
        stored += answer["stored"]
        duplicates += answer["duplicates"]
        print(f"minute {packet['packet_seq_no']:>3}  {packet['temp_c']:>6.2f} C{'  door open' if packet['door_open'] else ''}{'  compressor fault' if packet['diagnostics']['compressor'] == 'FAULT' else ''}", flush=True)
        time.sleep(args.pause)
    print(f"Trip finished: {stored} packets stored, {duplicates} duplicates refused.")


if __name__ == "__main__":
    main()
