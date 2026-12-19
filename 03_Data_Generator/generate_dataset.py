# Fixed group-number seed (9), 650k+ total rows (320k largest table), 1%->40% skew, 6.5% dirty data
"""
CRLP (ColdRoute Logistics Pakistan) - Group 9 Dataset Generator
Generates deterministic relational (.tsv) and NoSQL (.jsonl) datasets on D: drive.
"""

from __future__ import annotations

import json
import os
import random
import time
from datetime import datetime, timedelta

SEED = 9
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RAW_DIR = os.path.join(BASE_DIR, "raw_data")

N_DOCKS_PER_HUB = 50         # 150 total docks
N_REEFERS = 3_500            # Top 1% = 1..35 (35 units)
N_CUSTOMERS = 12_000         # Top 1% = 1..120 (120 customers)
N_SHIPMENTS = 110_000
N_MANIFESTS = 90_000
N_RESERVATIONS = 104_050
N_TELEMETRY = 320_000        # Largest table >= 100,000
N_AUDIT_LOGS = 10_000
N_NOSQL_DOCS = 50_000

BASE_DT = datetime(2026, 1, 1, 0, 0, 0)
TELEMETRY_START_DT = datetime(2026, 7, 1, 0, 0, 0)


def fmt_dt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S.000")


def main() -> None:
    t0 = time.perf_counter()
    os.makedirs(RAW_DIR, exist_ok=True)
    rng = random.Random(SEED)

    # 1. Hubs (3 rows)
    hubs = [
        (1, "KHI-HUB", "Karachi Port Cold Hub", "Karachi", "Sindh", "SOUTH", "2025-01-01 00:00:00.000"),
        (2, "LHR-HUB", "Lahore Dry Port M-2 Hub", "Lahore", "Punjab", "CENTRAL", "2025-01-01 00:00:00.000"),
        (3, "ISB-HUB", "Islamabad Northern Hub", "Islamabad", "ICT", "NORTH", "2025-01-01 00:00:00.000"),
    ]
    hub_coords = {
        1: (24.860734, 67.001137),
        2: (31.520370, 74.358749),
        3: (33.684420, 73.047882),
    }
    with open(os.path.join(RAW_DIR, "01_hubs.tsv"), "w", encoding="utf-8", newline="\n") as f:
        for row in hubs:
            f.write("\t".join(map(str, row)) + "\n")

    # 2. Loading_Docks (150 rows)
    dock_hub_map: dict[int, int] = {}
    with open(os.path.join(RAW_DIR, "02_loading_docks.tsv"), "w", encoding="utf-8", newline="\n") as f:
        dock_id = 1
        for hub_id, hub_prefix in [(1, "KHI"), (2, "LHR"), (3, "ISB")]:
            for idx in range(1, N_DOCKS_PER_HUB + 1):
                dock_hub_map[dock_id] = hub_id
                if idx <= 15:
                    tmin, tmax = -25.00, 8.00
                elif idx <= 35:
                    tmin, tmax = -5.00, 12.00
                else:
                    tmin, tmax = 2.00, 15.00
                cap = 25000.00 if idx % 2 == 1 else 30000.00
                r_stat = rng.random()
                status = "OPERATIONAL" if r_stat < 0.94 else ("MAINTENANCE" if r_stat < 0.98 else "OFFLINE")
                f.write(
                    f"{dock_id}\t{hub_id}\t{hub_prefix}-D{idx:03d}\t{tmin:.2f}\t{tmax:.2f}\t{cap:.2f}\t{status}\n"
                )
                dock_id += 1

    # 3. Reefer_Units (3,500 rows; 1..35 = top 1% hot units)
    with open(os.path.join(RAW_DIR, "03_reefer_units.tsv"), "w", encoding="utf-8", newline="\n") as f:
        for rid in range(1, N_REEFERS + 1):
            home_hub = ((rid - 1) % 3) + 1
            utype = "REEFER_CONTAINER" if rid % 2 == 1 else "REEFER_TRUCK"
            tmin = -25.00 if rid % 3 != 0 else -10.00
            tmax = 12.00 if utype == "REEFER_TRUCK" else 15.00
            payload = 22000.00 if utype == "REEFER_CONTAINER" else 15000.00
            r_h = rng.random()
            health = "IN_TRANSIT" if rid <= 35 else ("AVAILABLE" if r_h < 0.72 else ("IN_TRANSIT" if r_h < 0.95 else "MAINTENANCE"))
            cal_dt = (BASE_DT + timedelta(days=rng.randint(150, 330))).strftime("%Y-%m-%d")
            f.write(
                f"{rid}\tRF-{home_hub}-{rid:04d}\t{utype}\t{home_hub}\t{tmin:.2f}\t{tmax:.2f}\t{payload:.2f}\t{health}\t{cal_dt}\n"
            )

    # 4. Customers (12,000 rows; 1..120 = top 1% VIP customers)
    tiers = ["PHARMA_CRITICAL", "AGRI_EXPORT", "RETAIL_CHAIN"]
    with open(os.path.join(RAW_DIR, "04_customers.tsv"), "w", encoding="utf-8", newline="\n") as f:
        for cid in range(1, N_CUSTOMERS + 1):
            tier = tiers[cid % 3]
            phub = ((cid - 1) % 3) + 1
            credit = rng.choice([5000000.00, 10000000.00, 15000000.00, 25000000.00])
            created = fmt_dt(BASE_DT + timedelta(days=rng.randint(0, 180)))
            f.write(
                f"{cid}\tCRLP Client {cid:05d} Ltd\t{tier}\t{phub}\tNTN-{9000000 + cid}\t{credit:.2f}\tops{cid}@client-crlp.pk\t{created}\n"
            )

    # 5. Prepare Shipments in memory (110,000 rows) so Breach_Count & Status stay 100% synced
    cat_specs = {
        "VACCINE": (-22.0, -15.0, (1200000.0, 6000000.0)),
        "PHARMA": (2.0, 8.0, (600000.0, 3500000.0)),
        "CITRUS_MANGO": (4.0, 10.0, (250000.0, 1600000.0)),
        "DAIRY_MEAT": (0.0, 4.0, (300000.0, 1800000.0)),
    }
    cats = ["VACCINE", "PHARMA", "CITRUS_MANGO", "DAIRY_MEAT"]
    cat_weights = [0.20, 0.30, 0.30, 0.20]

    shipments: list[list] = []
    reefer_to_shipments: dict[int, list[int]] = {r: [] for r in range(1, N_REEFERS + 1)}

    for sid in range(1, N_SHIPMENTS + 1):
        cust_id = rng.randint(1, 120) if rng.random() < 0.40 else rng.randint(121, N_CUSTOMERS)
        orig = rng.choices([1, 2, 3], weights=[0.42, 0.38, 0.20])[0]
        dest = rng.choice([h for h in (1, 2, 3) if h != orig])
        cat = rng.choices(cats, weights=cat_weights)[0]
        rmin, rmax, val_range = cat_specs[cat]
        weight = round(rng.uniform(2500.0, 14500.0), 2)
        val = round(rng.uniform(*val_range), 2)
        fee = round(rng.uniform(85000.0, 420000.0), 2)

        created_dt = TELEMETRY_START_DT + timedelta(seconds=rng.randint(0, 13_500_000))
        sla_dt = created_dt + timedelta(hours=rng.randint(24, 72))

        if sid <= N_MANIFESTS:
            if sid <= N_REEFERS:
                reefer_id = sid
            elif rng.random() < 0.40:
                reefer_id = rng.randint(1, 35)
            else:
                reefer_id = rng.randint(36, N_REEFERS)
            reefer_to_shipments[reefer_id].append(sid)
            disp_dt = created_dt + timedelta(hours=rng.randint(1, 4))
            if rng.random() < 0.72:
                status = "DELIVERED"
                deliv_dt = disp_dt + timedelta(hours=rng.randint(10, 36))
            else:
                status = "IN_TRANSIT"
                deliv_dt = None
        else:
            reefer_id = None
            disp_dt = None
            deliv_dt = None
            status = "BOOKED" if rng.random() < 0.90 else "CANCELLED"

        shipments.append([
            f"CRLP-9-{sid:07d}", cust_id, orig, dest, reefer_id, cat,
            rmin, rmax, weight, val, fee,
            fmt_dt(sla_dt), status, 0,
            fmt_dt(created_dt),
            fmt_dt(disp_dt) if disp_dt else "",
            fmt_dt(deliv_dt) if deliv_dt else "",
        ])

    # 6. Dock_Reservations (104,050 rows; top 2 docks = ~1.3% get ~40% of slots; sequential slots prevent overlap)
    dock_slot_counter: dict[int, int] = {d: 0 for d in range(1, 151)}
    res_meta: list[tuple[int, int, int, str, str]] = []
    with open(os.path.join(RAW_DIR, "06_dock_reservations.tsv"), "w", encoding="utf-8", newline="\n") as f:
        for res_id in range(1, N_RESERVATIONS + 1):
            if rng.random() < 0.40:
                dock_id = rng.choice([1, 51])
            else:
                dock_id = rng.randint(1, 150)
            hub_id = dock_hub_map[dock_id]
            ship_id = rng.randint(1, N_SHIPMENTS)
            slot_idx = dock_slot_counter[dock_id]
            dock_slot_counter[dock_id] = slot_idx + 1

            s_start = datetime(2021, 1, 1, 0, 0, 0) + timedelta(hours=slot_idx * 2)
            s_end = s_start + timedelta(hours=2)
            r_st = rng.random()
            r_status = "COMPLETED" if r_st < 0.78 else ("CONFIRMED" if r_st < 0.90 else ("CHECKED_IN" if r_st < 0.96 else "CANCELLED"))
            reserved_at = s_start - timedelta(hours=4)

            f.write(
                f"{res_id}\t{dock_id}\t{hub_id}\t{ship_id}\t{fmt_dt(s_start)}\t{fmt_dt(s_end)}\t{r_status}\t{fmt_dt(reserved_at)}\n"
            )
            if res_id <= N_AUDIT_LOGS:
                res_meta.append((res_id, dock_id, ship_id, r_status, fmt_dt(reserved_at)))

    # 7. Cargo_Manifests (90,000 rows for Shipments 1..90,000)
    with open(os.path.join(RAW_DIR, "07_cargo_manifests.tsv"), "w", encoding="utf-8", newline="\n") as f:
        for mid in range(1, N_MANIFESTS + 1):
            s = shipments[mid - 1]
            pkgs = rng.randint(20, 400)
            pay = rng.choices(["SETTLED", "AUTHORIZED", "PENDING"], weights=[0.70, 0.25, 0.05])[0]
            f.write(
                f"{mid}\t{mid}\tPK-CUS-{mid:07d}\t{pkgs}\t{s[8]:.2f}\t{s[10]:.2f}\t{pay}\t{s[15]}\n"
            )

    # 8 & 9. ColdChain_Telemetry_Logs (320,000 rows) + Compliance_Breach_Alerts + NoSQL JSONL (50,000 docs)
    hot_count = int(N_TELEMETRY * 0.40)  # 128,000
    hot_reefer_rows = 0
    late_rows = 0
    dup_rows = 0
    out_of_order_rows = 0
    alert_id = 1
    seq_tracker: dict[int, int] = {r: 1 for r in range(1, N_REEFERS + 1)}
    last_packet: dict[int, tuple[int, int, datetime, float, float, float, float, int, int]] = {}

    f_tel = open(os.path.join(RAW_DIR, "08_telemetry_logs.tsv"), "w", encoding="utf-8", newline="\n")
    f_alt = open(os.path.join(RAW_DIR, "09_breach_alerts.tsv"), "w", encoding="utf-8", newline="\n")
    f_nosql = open(os.path.join(RAW_DIR, "telemetry_nosql.jsonl"), "w", encoding="utf-8", newline="\n")

    try:
        for tid in range(1, N_TELEMETRY + 1):
            if tid <= hot_count:
                reefer_id = rng.randint(1, 35)
                hot_reefer_rows += 1
            else:
                reefer_id = rng.randint(36, N_REEFERS)

            ship_list = reefer_to_shipments[reefer_id]
            ship_id = rng.choice(ship_list)
            s = shipments[ship_id - 1]
            req_min, req_max = s[6], s[7]
            cargo_cat = s[5]
            hub_id = s[2] if rng.random() < 0.60 else s[3]
            lat0, lon0 = hub_coords[hub_id]

            dirty_roll = rng.random()
            if dirty_roll < 0.020 and reefer_id in last_packet:
                dup_rows += 1
                prev = last_packet[reefer_id]
                ship_id_p, hub_p, rec_dt, temp_c, hum, lat, lon, door, seq_no = prev
                recv_dt = rec_dt + timedelta(seconds=rng.randint(15, 90))
                is_dup = 1
                ship_id_use = ship_id_p
                hub_use = hub_p
                dirty_tag = "DUPLICATE"
            else:
                is_dup = 0
                ship_id_use = ship_id
                hub_use = hub_id
                base_rec = TELEMETRY_START_DT + timedelta(seconds=rng.randint(0, 14_000_000))
                seq_no = seq_tracker[reefer_id]
                seq_tracker[reefer_id] = seq_no + 1

                if dirty_roll < 0.045:
                    late_rows += 1
                    rec_dt = base_rec
                    recv_dt = rec_dt + timedelta(seconds=rng.randint(181, 3600))
                    dirty_tag = "LATE"
                elif dirty_roll < 0.065:
                    out_of_order_rows += 1
                    rec_dt = base_rec - timedelta(seconds=rng.randint(120, 900))
                    recv_dt = base_rec + timedelta(seconds=rng.randint(5, 45))
                    seq_no = max(1, seq_no - rng.randint(2, 5))
                    dirty_tag = "OUT_OF_ORDER"
                else:
                    rec_dt = base_rec
                    recv_dt = rec_dt + timedelta(seconds=rng.randint(1, 15))
                    dirty_tag = "CLEAN"

                if rng.random() < 0.025:
                    delta = round(rng.uniform(1.5, 6.5), 2)
                    temp_c = round(req_max + delta, 2)
                    door = 1 if rng.random() < 0.65 else 0
                else:
                    temp_c = round(rng.uniform(req_min + 0.3, req_max - 0.3), 2)
                    door = 1 if rng.random() < 0.03 else 0

                hum = round(rng.uniform(35.0, 72.0), 2)
                lat = round(lat0 + rng.uniform(-0.35, 0.35), 6)
                lon = round(lon0 + rng.uniform(-0.35, 0.35), 6)
                last_packet[reefer_id] = (ship_id_use, hub_use, rec_dt, temp_c, hum, lat, lon, door, seq_no)

            payload_obj = {
                "battery_v": round(rng.uniform(11.8, 13.1), 2),
                "compressor": "ALERT" if temp_c > req_max else "OK",
                "ingest_state": dirty_tag,
                "signal_dbm": rng.randint(-105, -60),
            }
            payload_str = json.dumps(payload_obj, separators=(",", ":"))

            f_tel.write(
                f"{tid}\t{reefer_id}\t{ship_id_use}\t{hub_use}\t{fmt_dt(rec_dt)}\t{fmt_dt(recv_dt)}\t"
                f"{temp_c:.2f}\t{hum:.2f}\t{lat:.6f}\t{lon:.6f}\t{door}\t{seq_no}\t{is_dup}\t{payload_str}\n"
            )

            if is_dup == 0 and (temp_c < req_min or temp_c > req_max):
                dev = (temp_c - req_max) if temp_c > req_max else (req_min - temp_c)
                sev = "CRITICAL" if (cargo_cat in ("VACCINE", "PHARMA") or dev > 2.0) else "WARNING"
                res_st = "OPEN" if rng.random() < 0.45 else ("ACKNOWLEDGED" if rng.random() < 0.75 else "RESOLVED")
                f_alt.write(
                    f"{alert_id}\t{ship_id_use}\t{reefer_id}\t{tid}\t{hub_use}\t"
                    f"{temp_c:.2f}\t{req_min:.2f}\t{req_max:.2f}\t{sev}\t{fmt_dt(recv_dt)}\t{res_st}\n"
                )
                alert_id += 1
                s[13] += 1
                if sev == "CRITICAL" and s[12] not in ("DELIVERED", "CANCELLED"):
                    s[12] = "BREACHED"

            if tid <= N_NOSQL_DOCS:
                doc = {
                    "telemetry_id": tid,
                    "reefer_id": reefer_id,
                    "unit_code": f"RF-{((reefer_id - 1) % 3) + 1}-{reefer_id:04d}",
                    "shipment_id": ship_id_use,
                    "cargo_category": cargo_cat,
                    "hub_id": hub_use,
                    "recorded_at_utc": rec_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "received_at_utc": recv_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "metrics": {
                        "temp_c": temp_c,
                        "allowed_min_c": req_min,
                        "allowed_max_c": req_max,
                        "humidity_pct": hum,
                        "door_open": bool(door),
                    },
                    "location": {"type": "Point", "coordinates": [lon, lat]},
                    "packet_seq_no": seq_no,
                    "is_duplicate": bool(is_dup),
                    "ingest_state": dirty_tag,
                    "diagnostics": payload_obj,
                }
                f_nosql.write(json.dumps(doc, separators=(",", ":")) + "\n")
    finally:
        f_tel.close()
        f_alt.close()
        f_nosql.close()

    with open(os.path.join(RAW_DIR, "05_shipments.tsv"), "w", encoding="utf-8", newline="\n") as f:
        for sid, s in enumerate(shipments, start=1):
            f.write(
                f"{sid}\t{s[0]}\t{s[1]}\t{s[2]}\t{s[3]}\t{'' if s[4] is None else s[4]}\t{s[5]}\t"
                f"{s[6]:.2f}\t{s[7]:.2f}\t{s[8]:.2f}\t{s[9]:.2f}\t{s[10]:.2f}\t"
                f"{s[11]}\t{s[12]}\t{s[13]}\t{s[14]}\t{s[15]}\t{s[16]}\n"
            )

    with open(os.path.join(RAW_DIR, "10_dock_audit_log.tsv"), "w", encoding="utf-8", newline="\n") as f:
        for aid, (res_id, dock_id, ship_id, r_status, res_ts) in enumerate(res_meta, start=1):
            f.write(
                f"{aid}\t{res_id}\t{dock_id}\t{ship_id}\tINSERT\t\t{r_status}\tCRLP_SEED9_LOADER\t{res_ts}\n"
            )

    n_alerts = alert_id - 1
    total_rows = (
        len(hubs) + (N_DOCKS_PER_HUB * 3) + N_REEFERS + N_CUSTOMERS
        + N_SHIPMENTS + N_RESERVATIONS + N_MANIFESTS + N_TELEMETRY
        + n_alerts + N_AUDIT_LOGS
    )
    dirty_total = late_rows + dup_rows + out_of_order_rows
    elapsed = time.perf_counter() - t0

    print(f"=== CRLP Dataset Generation Complete (Seed = {SEED}) in {elapsed:.2f}s ===")
    print(f"Hubs:                     {len(hubs):>10,}")
    print(f"Loading_Docks:            {N_DOCKS_PER_HUB * 3:>10,}")
    print(f"Reefer_Units:             {N_REEFERS:>10,}")
    print(f"Customers:                {N_CUSTOMERS:>10,}")
    print(f"Shipments:                {N_SHIPMENTS:>10,}")
    print(f"Dock_Reservations:        {N_RESERVATIONS:>10,}")
    print(f"Cargo_Manifests:          {N_MANIFESTS:>10,}")
    print(f"ColdChain_Telemetry_Logs: {N_TELEMETRY:>10,} (Largest Table)")
    print(f"Compliance_Breach_Alerts: {n_alerts:>10,}")
    print(f"Dock_Audit_Log:           {N_AUDIT_LOGS:>10,}")
    print(f"TOTAL RELATIONAL ROWS:    {total_rows:>10,}")
    print(f"NoSQL Telemetry JSONL:    {N_NOSQL_DOCS:>10,} docs")
    print(f"Top 1% Hot Reefers (1..35) Telemetry Share: {100.0 * hot_reefer_rows / N_TELEMETRY:.2f}% ({hot_reefer_rows:,}/{N_TELEMETRY:,})")
    print(
        f"Dirty/Messy Telemetry Share: {100.0 * dirty_total / N_TELEMETRY:.2f}% "
        f"(Late={late_rows:,}, Duplicate={dup_rows:,}, Out-of-Order={out_of_order_rows:,})"
    )


if __name__ == "__main__":
    main()