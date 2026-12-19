# Part 7.1: Live End-to-End Cross-System Flow (SQL Server -> Distributed Postgres -> MongoDB -> Sync Worker -> SQL Server)
from __future__ import annotations

import glob
import os
import subprocess
import time
from pymongo import MongoClient

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PG_BIN = os.path.join(ROOT, "tools", "pgsql", "bin")
os.environ["PATH"] = PG_BIN + os.pathsep + os.environ.get("PATH", "")
os.environ["PSYCOPG_IMPL"] = "python"
os.add_dll_directory(PG_BIN)
import psycopg

CLUSTER_DIR = os.path.join(ROOT, "06_Distributed_and_NoSQL", "pg_cluster_data")
MONGO_TOOLS = os.path.join(ROOT, "tools", "mongodb")
MONGO_DATA = os.path.join(ROOT, "06_Distributed_and_NoSQL", "mongo_data")
LOG_OUT = os.path.join(ROOT, "07_Evidence_Appendix", "timing_logs", "part7_end_to_end_output.txt")

log_lines: list[str] = []


def log(msg: str = "") -> None:
    print(msg, flush=True)
    log_lines.append(msg)


def run_sqlcmd(sql_text: str) -> str:
    res = subprocess.run(
        ["sqlcmd", "-S", r".\SQLEXPRESS", "-E", "-C", "-I", "-b"],
        input=sql_text,
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def pg_ctl(data_dir: str, action: str, log_file: str | None = None) -> None:
    cmd = [os.path.join(PG_BIN, "pg_ctl.exe"), "-D", data_dir]
    if log_file:
        cmd.extend(["-l", log_file])
    if action == "start":
        cmd.extend(["-w", "start"])
    else:
        cmd.extend(["-m", "fast", "-w", "stop"])
    subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)


def find_mongod() -> str:
    matches = glob.glob(os.path.join(MONGO_TOOLS, "**", "mongod.exe"), recursive=True)
    if not matches:
        raise FileNotFoundError(f"mongod.exe not found under {MONGO_TOOLS}")
    return matches[0]


def main() -> None:
    t_all0 = time.perf_counter()
    node1_dir = os.path.join(CLUSTER_DIR, "node1_khi")
    node2_dir = os.path.join(CLUSTER_DIR, "node2_lhr")
    mongod_proc = None
    mongo_client = None
    test_reefer_id = None
    shipment_id = None

    try:
        log("=== PART 7.1: END-TO-END CROSS-SYSTEM INTEGRATION SCENARIO ===")

        t1 = time.perf_counter()
        step1_sql = """
        SET ANSI_NULLS ON; SET QUOTED_IDENTIFIER ON; SET ARITHABORT ON; SET NUMERIC_ROUNDABORT OFF; SET NOCOUNT ON;
        USE CRLP_DB;
        DELETE FROM dbo.Compliance_Breach_Alerts WHERE Shipment_ID IN (SELECT Shipment_ID FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-E2E-9001');
        DELETE FROM dbo.ColdChain_Telemetry_Logs WHERE Shipment_ID IN (SELECT Shipment_ID FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-E2E-9001');
        DELETE FROM dbo.Cargo_Manifests WHERE Shipment_ID IN (SELECT Shipment_ID FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-E2E-9001');
        DELETE FROM dbo.Dock_Audit_Log WHERE Shipment_ID IN (SELECT Shipment_ID FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-E2E-9001');
        DELETE FROM dbo.Dock_Reservations WHERE Shipment_ID IN (SELECT Shipment_ID FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-E2E-9001');
        DELETE FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-E2E-9001';

        DECLARE @Rid INT;
        SELECT TOP (1) @Rid = Reefer_ID
        FROM dbo.Reefer_Units
        WHERE Health_Status = 'AVAILABLE'
          AND Min_Temp_Capability_C <= -22.0
          AND Max_Temp_Capability_C >= -15.0
          AND Payload_Capacity_Kg >= 15000.0
        ORDER BY Reefer_ID;

        INSERT INTO dbo.Shipments (
            Tracking_Number, Customer_ID, Origin_Hub_ID, Dest_Hub_ID, Reefer_ID,
            Cargo_Category, Req_Min_Temp_C, Req_Max_Temp_C, Cargo_Weight_Kg,
            Declared_Value_PKR, Freight_Fee_PKR, SLA_Deadline_UTC, Shipment_Status
        )
        VALUES (
            'CRLP-E2E-9001', 1, 1, 2, NULL,
            'VACCINE', -22.0, -15.0, 9500.0,
            4800000.00, 310000.00, '2031-06-03T18:00:00', 'BOOKED'
        );
        DECLARE @Sid BIGINT = SCOPE_IDENTITY();
        DECLARE @ResId BIGINT, @ManId BIGINT;

        EXEC dbo.sp_Reserve_Dock_Slot
            @DockID = 1, @ShipmentID = @Sid,
            @SlotStartUTC = '2031-06-01T08:00:00', @SlotEndUTC = '2031-06-01T10:00:00',
            @NewReservationID = @ResId OUTPUT;

        EXEC dbo.sp_Dispatch_Shipment_And_Manifest
            @ShipmentID = @Sid, @ReeferID = @Rid,
            @CustomsCode = 'PK-E2E-9001', @TotalPackages = 160,
            @NewManifestID = @ManId OUTPUT;

        SELECT
            @Sid AS Shipment_ID,
            @Rid AS Reefer_ID,
            @ResId AS Reservation_ID,
            @ManId AS Manifest_ID,
            dbo.fn_Calculate_ColdChain_RiskScore(@Sid) AS Initial_Risk_Score;
        """
        out1 = run_sqlcmd(step1_sql)
        log(f"[Step 1 - SQL Server OLTP Dispatch] Elapsed={(time.perf_counter()-t1)*1000:.1f} ms")
        for ln in out1.splitlines():
            log("  " + ln)
        last_line = [x.strip() for x in out1.splitlines() if x.strip()][-1]
        parts = last_line.split()
        shipment_id = int(parts[0])
        test_reefer_id = int(parts[1])

        pg_ctl(node1_dir, "start", os.path.join(node1_dir, "pg.log"))
        pg_ctl(node2_dir, "start", os.path.join(node2_dir, "pg.log"))
        time.sleep(1.0)

        with psycopg.connect("host=127.0.0.1 port=5431 dbname=crlp_khi user=postgres") as c_khi, \
             psycopg.connect("host=127.0.0.1 port=5432 dbname=crlp_lhr user=postgres", autocommit=True) as c_lhr:
            c_khi.execute("DELETE FROM shipments_khi WHERE shipment_id = 999990;")
            c_khi.commit()
            time.sleep(0.2)

            t2 = time.perf_counter()
            c_khi.execute(
                """
                INSERT INTO shipments_khi VALUES (
                    999990, 'CRLP-E2E-9001', 1, 1, 2, %s, 'VACCINE', -22.0, -15.0, 9500.0,
                    4800000.00, 310000.00, '2031-06-03 18:00:00', 'DISPATCHED', 0, NOW(), NOW(), NULL
                )
                """,
                (test_reefer_id,),
            )
            c_khi.commit()
            while c_lhr.execute("SELECT 1 FROM shipments_khi WHERE shipment_id = 999990").fetchone() is None:
                if (time.perf_counter() - t2) > 10.0:
                    raise TimeoutError("E2E PostgreSQL replication timeout")
                time.sleep(0.002)
            pg_rep_ms = (time.perf_counter() - t2) * 1000.0
            log(f"\n[Step 2 - Distributed PostgreSQL KHI->LHR Replication] Visible on LHR in {pg_rep_ms:.2f} ms (shipment_id=999990).")

        mongod_exe = find_mongod()
        mongod_proc = subprocess.Popen(
            [mongod_exe, "--dbpath", MONGO_DATA, "--port", "27017", "--bind_ip", "127.0.0.1",
             "--logpath", os.path.join(MONGO_DATA, "mongod.log")],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        mongo_client = MongoClient("mongodb://127.0.0.1:27017/", serverSelectionTimeoutMS=1000)
        for _ in range(30):
            try:
                mongo_client.admin.command("ping")
                break
            except Exception:
                time.sleep(0.5)

        col = mongo_client["crlp_telemetry"]["sensor_logs"]
        col.delete_many({"telemetry_id": {"$in": [999991, 999992, 999993]}})

        t3 = time.perf_counter()
        docs = [
            {
                "telemetry_id": 999991, "reefer_id": test_reefer_id, "unit_code": f"RF-1-{test_reefer_id:04d}",
                "shipment_id": shipment_id, "cargo_category": "VACCINE", "hub_id": 1,
                "recorded_at_utc": "2026-12-13T09:00:00Z", "received_at_utc": "2026-12-13T09:00:03Z",
                "metrics": {"temp_c": -18.5, "allowed_min_c": -22.0, "allowed_max_c": -15.0, "humidity_pct": 42.0, "door_open": False},
                "location": {"type": "Point", "coordinates": [67.001137, 24.860734]},
                "packet_seq_no": 1, "is_duplicate": False, "ingest_state": "CLEAN",
                "diagnostics": {"battery_v": 12.6, "compressor": "OK"},
            },
            {
                "telemetry_id": 999992, "reefer_id": test_reefer_id, "unit_code": f"RF-1-{test_reefer_id:04d}",
                "shipment_id": shipment_id, "cargo_category": "VACCINE", "hub_id": 1,
                "recorded_at_utc": "2026-12-13T09:00:00Z", "received_at_utc": "2026-12-13T09:00:25Z",
                "metrics": {"temp_c": -18.5, "allowed_min_c": -22.0, "allowed_max_c": -15.0, "humidity_pct": 42.0, "door_open": False},
                "location": {"type": "Point", "coordinates": [67.001137, 24.860734]},
                "packet_seq_no": 1, "is_duplicate": True, "ingest_state": "DUPLICATE",
                "diagnostics": {"battery_v": 12.6, "compressor": "OK"},
            },
            {
                "telemetry_id": 999993, "reefer_id": test_reefer_id, "unit_code": f"RF-1-{test_reefer_id:04d}",
                "shipment_id": shipment_id, "cargo_category": "VACCINE", "hub_id": 2,
                "recorded_at_utc": "2026-12-13T09:10:00Z", "received_at_utc": "2026-12-13T09:14:20Z",
                "metrics": {"temp_c": -9.2, "allowed_min_c": -22.0, "allowed_max_c": -15.0, "humidity_pct": 58.0, "door_open": True},
                "location": {"type": "Point", "coordinates": [74.358749, 31.520370]},
                "packet_seq_no": 2, "is_duplicate": False, "ingest_state": "LATE",
                "diagnostics": {"battery_v": 11.9, "compressor": "ALERT", "door_alarm": True},
            },
        ]
        col.insert_many(docs)

        breach_docs = list(col.find({
            "shipment_id": shipment_id,
            "is_duplicate": False,
            "$expr": {
                "$or": [
                    {"$lt": ["$metrics.temp_c", "$metrics.allowed_min_c"]},
                    {"$gt": ["$metrics.temp_c", "$metrics.allowed_max_c"]},
                ]
            },
        }))
        log(f"\n[Step 3 - MongoDB Ingest + Sync Worker] Inserted 3 IoT docs (1 clean, 1 dup, 1 late breach); worker isolated {len(breach_docs)} actionable breach -> pushing to SQL Server.")

        b = breach_docs[0]
        lon, lat = b["location"]["coordinates"]
        push_sql = f"""
        SET ANSI_NULLS ON; SET QUOTED_IDENTIFIER ON; SET ARITHABORT ON; SET NUMERIC_ROUNDABORT OFF; SET NOCOUNT ON;
        USE CRLP_DB;
        INSERT INTO dbo.ColdChain_Telemetry_Logs (
            Reefer_ID, Shipment_ID, Hub_ID, Recorded_At_UTC, Received_At_UTC,
            Temp_C, Humidity_Pct, Latitude, Longitude, Door_Open, Packet_Seq_No, Is_Duplicate_Flag, Sensor_Payload_JSON
        )
        VALUES (
            {test_reefer_id}, {shipment_id}, {b['hub_id']}, '2026-12-13T09:10:00', '2026-12-13T09:14:20',
            {b['metrics']['temp_c']}, {b['metrics']['humidity_pct']}, {lat}, {lon}, 1, 2, 0,
            N'{{"battery_v":11.9,"compressor":"ALERT","source":"MONGO_SYNC_WORKER"}}'
        );
        """
        run_sqlcmd(push_sql)
        log(f"[Step 3b - SQL Trigger Escalation] Sync push & trg_Telemetry_Breach_Audit completed in {(time.perf_counter()-t3)*1000:.1f} ms.")

        t4 = time.perf_counter()
        verify_sql = f"""
        SET ANSI_NULLS ON; SET QUOTED_IDENTIFIER ON; SET ARITHABORT ON; SET NUMERIC_ROUNDABORT OFF; SET NOCOUNT ON;
        USE CRLP_DB;
        SELECT
            s.Shipment_ID, s.Tracking_Number, s.Shipment_Status, s.Breach_Count,
            dbo.fn_Calculate_ColdChain_RiskScore(s.Shipment_ID) AS Escalated_Risk_Score,
            a.Severity, a.Observed_Temp_C, a.Resolution_Status
        FROM dbo.Shipments s
        JOIN dbo.Compliance_Breach_Alerts a ON a.Shipment_ID = s.Shipment_ID
        WHERE s.Shipment_ID = {shipment_id};

        SELECT COUNT(*) AS Found_In_HighValue_AtRisk_View
        FROM dbo.vw_HighValue_AtRisk_Shipments
        WHERE Shipment_ID = {shipment_id};

        SELECT h.Hub_Code, SUM(m.Total_Readings) AS MatView_Readings
        FROM dbo.vw_Mat_Hub_Monthly_Telemetry m WITH (NOEXPAND)
        JOIN dbo.Hubs h ON h.Hub_ID = m.Hub_ID
        GROUP BY h.Hub_Code
        ORDER BY h.Hub_Code;
        """
        out4 = run_sqlcmd(verify_sql)
        log(f"\n[Step 4 - Cross-System Verification & OLAP Materialized View] Elapsed={(time.perf_counter()-t4)*1000:.1f} ms")
        for ln in out4.splitlines():
            log("  " + ln)

        log(f"\n=== END-TO-END FLOW SUCCEEDED IN {time.perf_counter() - t_all0:.2f}s ===")
    finally:
        if shipment_id is not None or test_reefer_id is not None:
            cleanup_sql = f"""
            SET ANSI_NULLS ON; SET QUOTED_IDENTIFIER ON; SET ARITHABORT ON; SET NUMERIC_ROUNDABORT OFF; SET NOCOUNT ON;
            USE CRLP_DB;
            DELETE FROM dbo.Compliance_Breach_Alerts WHERE Shipment_ID IN (SELECT Shipment_ID FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-E2E-9001');
            DELETE FROM dbo.ColdChain_Telemetry_Logs WHERE Shipment_ID IN (SELECT Shipment_ID FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-E2E-9001');
            DELETE FROM dbo.Cargo_Manifests WHERE Shipment_ID IN (SELECT Shipment_ID FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-E2E-9001');
            DELETE FROM dbo.Dock_Audit_Log WHERE Shipment_ID IN (SELECT Shipment_ID FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-E2E-9001');
            DELETE FROM dbo.Dock_Reservations WHERE Shipment_ID IN (SELECT Shipment_ID FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-E2E-9001');
            DELETE FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-E2E-9001';
            {"UPDATE dbo.Reefer_Units SET Health_Status = 'AVAILABLE' WHERE Reefer_ID = " + str(test_reefer_id) + ";" if test_reefer_id else ""}
            """
            try:
                run_sqlcmd(cleanup_sql)
            except Exception as exc:
                log(f"Cleanup warning (SQL Server): {exc}")

        try:
            if os.path.exists(os.path.join(node1_dir, "postmaster.pid")):
                with psycopg.connect("host=127.0.0.1 port=5431 dbname=crlp_khi user=postgres", autocommit=True) as c1:
                    c1.execute("DELETE FROM shipments_khi WHERE shipment_id = 999990;")
                time.sleep(0.3)
        except Exception:
            pass

        for d in (node1_dir, node2_dir):
            if os.path.exists(os.path.join(d, "postmaster.pid")):
                try:
                    pg_ctl(d, "stop_fast")
                except Exception:
                    pass

        if mongo_client:
            try:
                mongo_client["crlp_telemetry"]["sensor_logs"].delete_many({"telemetry_id": {"$in": [999991, 999992, 999993]}})
                mongo_client.admin.command("shutdown", force=True)
            except Exception:
                pass
            mongo_client.close()
        if mongod_proc and mongod_proc.poll() is None:
            mongod_proc.terminate()
            try:
                mongod_proc.wait(timeout=10)
            except Exception:
                mongod_proc.kill()

        os.makedirs(os.path.dirname(LOG_OUT), exist_ok=True)
        with open(LOG_OUT, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(log_lines) + "\n")


if __name__ == "__main__":
    main()