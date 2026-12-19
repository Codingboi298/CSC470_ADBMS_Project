# Part 7: Integration, What-If Analysis & Defense

**Project:** ColdRoute Logistics Pakistan (CRLP) — Group 9 (Seed `9`)  
**Evidence Log:** [part7_end_to_end_output.txt](timing_logs/part7_end_to_end_output.txt)

---

## 7.1 Live End-to-End Cross-System Scenario ([run_part7_end_to_end.py](../06_Distributed_and_NoSQL/run_part7_end_to_end.py))

We executed a live 3-system workflow spanning **SQL Server**, **Distributed PostgreSQL (2 nodes)**, **MongoDB**, and our **Python Sync Worker**:

| Step | System | Action Performed | Measured Result |
|---|---|---|---|
| **1** | SQL Server (`CRLP_DB`) | Book vaccine shipment `CRLP-E2E-9001` (`4.8M PKR`), lock `Dock_ID = 1` via `sp_Reserve_Dock_Slot`, and dispatch `Reefer_ID = 37` + manifest via `sp_Dispatch_Shipment_And_Manifest`. | **`1,063.2 ms`** — `Shipment_ID=110011`, `Reservation_ID=104054`, `Manifest_ID=90004`, `Initial_Risk_Score=60`. |
| **2** | PostgreSQL (`KHI:5431 -> LHR:5432`) | Insert dispatched shipment `999990` into `shipments_khi` at `KHI-HUB` and poll `LHR-HUB` logical replica. | **`23.95 ms`** replication visibility on `LHR`. |
| **3** | MongoDB (`27017`) + Sync Worker -> SQL Server | Ingest 3 IoT docs (1 clean `-18.5 C`, 1 duplicate `-18.5 C`, 1 late breach `-9.2 C` + door open). Worker filters out duplicate, isolates `1` breach, inserts into `ColdChain_Telemetry_Logs`, firing `trg_Telemetry_Breach_Audit`. | **`485.4 ms`** sync + trigger escalation (`<1%` cross-system traffic). |
| **4** | SQL Server Compliance & OLAP | Query escalated shipment, `vw_HighValue_AtRisk_Shipments`, and `vw_Mat_Hub_Monthly_Telemetry WITH (NOEXPAND)`. | **`169.0 ms`** — `Shipment_Status='BREACHED'`, `Breach_Count=1`, `Escalated_Risk_Score=80`, `Severity='CRITICAL'`, `Found_In_HighValue_AtRisk_View=1`, MatView live (`320,001` total rows during test). |

---

## 7.2 What-If Analysis (Grounded in Measured Numbers)

### 1. Load Rises to 3x Peak (Pre-Eid / Citrus Export Surge)
- **What Breaks First:**
  1. **Hot-Entity Lock Contention & Deadlocks (Part 4.3):** Under `REPEATABLE READ` or `SERIALIZABLE` on hot docks/shipments, our 4-session test collapsed from **`73.65 tx/s` (0 aborts)** to **`4.97 tx/s` (`35%` deadlocks)** and **`11.63 tx/s` (`30%` deadlocks)**. At 3x load (`360 req/s` on `OP1`), naive high isolation collapses immediately.
  2. **Telemetry Write Amplification (Part 3.6):** Adding wide indexes slowed 25k inserts **2.98x** (`212 ms -> 631 ms`, `82k -> 245k` logical reads). At 3x IoT load (`7,500 msg/s`), write queues saturate disk IOPS.
- **Cheapest Fix:**
  - Keep `READ COMMITTED + UPDLOCK` with canonical ascending lock ordering (`0` deadlocks, `73.65 tx/s` in single-process test), keep MongoDB telemetry indexes minimal (`idx_reefer_rec` + `2dsphere`), serve OLAP via `vw_Mat_Hub_Monthly_Telemetry` (`2 ms`, `8` reads), and burst Managed DBaaS compute only for the 72-hour surge (`$1,025 -> $1,535/mo`, `+49.8%` cost vs. `+200%` capacity).

### 2. A Site Fails During Peak (`KHI-HUB` or `ISB-HUB` Outage)
- **Availability Impact (Measured in Part 5.5 & 5.6):**
  - Surviving regional hubs remain **available (`AP`)** for local bookings and telemetry (`KHI: 45,823`, `LHR: 42,000` continued serving when `ISB` stopped).
  - Global 3-site `postgres_fdw` queries targeting the failed site abort immediately (`CP`), preventing silent incomplete compliance reports.
  - Promoting `KHI`'s streaming physical standby (`5434`) took **`199.1 ms`** after an immediate primary crash (`pg_ctl stop -m immediate`).
- **Data Loss (`RPO`):**
  - Asynchronous physical streaming lag measured **`6.7 ms`** locally (~`22–30 ms` over 45 ms WAN), so at most the last few milliseconds of unshipped WAL transactions are at risk on sudden primary power loss—or **`RPO = 0 s`** with local intra-hub synchronous standby (`CRLP_DB` point-in-time restore achieved **`RPO = 0 s`**, **`RTO = 1.48 s`**).

### 3. Budget Is Cut by 30% (`$1,025/mo -> ~$700/mo` Baseline; `$1,535/mo -> ~$1,075/mo` Peak)
- **What We Downgrade (Saves `~$325/mo = 31.7%`):**
  1. Downgrade `ISB-HUB` (smallest volume: `20.2%` of shipments) from Multi-AZ 4 vCPU (`$180/mo`) to Single-AZ 2 vCPU (`$75/mo`), replicating asynchronously to `LHR-HUB` (`-$105/mo`).
  2. Downgrade MongoDB Atlas from `M30` (`$390/mo`) to `M20` (`$210/mo`) with 24-hour local gateway edge spooling (`-$180/mo`).
  3. Reduce PITR log retention from 30 days to 7 days and move older telemetry logs to cold object storage (`-$40/mo`).
- **What Risk We Accept:**
  - `ISB-HUB` failover RTO rises from automatic `< 1 min` Multi-AZ to manual DNS/replica promotion (~`5–15 min`) with non-zero RPO (`~30 ms–2 s` async lag).
  - Real-time dashboards (`OP8`) see up to `2–5 min` lag during 3x sensor bursts while `M20` drains edge queues.

### 4. Regulator Requires One Region's Data to Stay Physically Inside That Region
- **Architectural Changes Required:**
  - Because `Shipments` and `Cargo_Manifests` are already horizontally fragmented by `Origin_Hub_ID` (`KHI=1`, `LHR=2`, `ISB=3`), **no table redesign is needed**.
  - **Changes:** (a) Disable cross-province logical replication (`DROP SUBSCRIPTION sub_lhr_khi / sub_isb_khi`) or apply PostgreSQL 15+ publication row/column filters so raw provincial pharma manifests never leave their home region; (b) move `customers_billing_pii` from centralized `LHR` to 3 regional PII fragments by `Primary_Hub_ID`; (c) configure region-locked backup buckets and MongoDB Atlas zone sharding (`hub_id: 1 -> Sindh`, `2 -> Punjab`, `3 -> ICT`); (d) run national compliance summaries strictly via localized `postgres_fdw` aggregate pushdown (`40.83 ms`, returning only anonymized counts/sums).

---

## 7.3 Five Assumptions (with Evidence / Risk) & Lessons Learned

### Five Explicit Assumptions
1. **3-System Polyglot Sync Bound:** Syncing only verified thermal breaches from MongoDB to SQL Server keeps cross-system write traffic `< 1%` of sensor volume (**Evidence:** `7,871` alerts vs `320,000` telemetry rows = `2.46%` total, `< 1%` critical; **Risk:** if sensor calibration drifts, false breaches spike SQL trigger load).
2. **Idempotent Edge Keys:** `(Reefer_ID, Recorded_At_UTC, Packet_Seq_No)` uniquely identifies sensor events (**Evidence:** `6,302` duplicates & `6,485` out-of-order packets absorbed cleanly; **Risk:** clock drift on truck gateways can break sequence ordering).
3. **45 ms Inter-City WAN RTT:** Simulated WAN overhead between Karachi, Lahore, and Islamabad stays near `35–60 ms` (**Evidence:** localhost `postgres_fdw` `40.83 ms` + 1 WAN RTT ≈ `85 ms`; **Risk:** fiber cuts degrade 2PC latency linearly).
4. **Hot-Key Skew Concentration:** Top 1% hot reefers/docks continue receiving ~40% of workload (**Evidence:** Seed-9 `40.00%` skew; **Risk:** uniform hash sharding (`Reefer_ID % 8`) leaves buckets 10% imbalanced, so composite B+ Trees are mandatory).
5. **Managed DBaaS Multi-AZ Availability:** Cloud provider achieves `99.95%` SLA and automated backup/restore under `120 s` RTO (**Evidence:** local `1.48 s` point-in-time restore; **Risk:** regional cloud outage still requires cross-region async DR).

### Key Technical Lessons Learned
- **Window Functions Can Regress (`O3` Catch):** Rewriting a correlated subquery with `AVG() OVER (PARTITION BY ...)` caused a `Table Spool` in TempDB (`227,226` reads, `775 ms`—4.3x slower than baseline!). Replacing it with a decoupled materialized group-stats view + covering index cut reads from `4,024 -> 104` (`22 ms`).
- **`UPDATE STATISTICS ... FULLSCAN` vs. `DBCC UPDATEUSAGE`:** Simulating stale stats via `WITH ROWCOUNT = 200` persisted in `sys.sysrowsets` even after `FULLSCAN` until `DBCC UPDATEUSAGE ... WITH COUNT_ROWS` cleared it—flipping `Nested Loops` (`110,655` reads, `890 ms`) to `Hash Match` (`19,697` reads, `210 ms`).
- **Session SET Options Matter for Indexed Views & Filtered Indexes:** `sqlcmd` defaults to `QUOTED_IDENTIFIER OFF`; passing `-I` and explicit `SET ANSI_NULLS ON; SET QUOTED_IDENTIFIER ON; SET ARITHABORT ON;` prevented `Msg 1934` failures across procedures and triggers.
- **Isolation Choice Beats Raw Hardware:** Fixing `Lost Update` with `READ COMMITTED + UPDLOCK` delivered `73.65 tx/s` and `0` aborts, whereas blindly raising isolation to `REPEATABLE READ` crashed throughput **14.8x** (`4.97 tx/s`, `35%` deadlocks).
- **Windows Driver & Subprocess Pitfalls:** Using `PSYCOPG_IMPL=python` with signed `libpq.dll` bypassed Windows Application Control DLL blocks, and redirecting `pg_ctl start` pipes to `DEVNULL` prevented Python subprocess hangs.

---

## 7.4 Viva Quick-Reference Commands
```powershell
# 1. Verify SQL Server 657,574-row counts & skew
sqlcmd -S .\SQLEXPRESS -E -C -I -Q "USE CRLP_DB; SELECT COUNT(*) AS Shipments FROM dbo.Shipments; SELECT COUNT(*) AS Telemetry FROM dbo.ColdChain_Telemetry_Logs;"

# 2. Re-run Part 4 ACID & Backup/Restore demo
sqlcmd -S .\SQLEXPRESS -E -C -I -b -i D:\CSC470_ADBMS_Project\05_Transactions_and_Recovery\acid_savepoints.sql
sqlcmd -S .\SQLEXPRESS -E -C -I -b -i D:\CSC470_ADBMS_Project\05_Transactions_and_Recovery\backup_restore.sql

# 3. Re-run full 3-system End-to-End Integration
C:\Users\Neon_\AppData\Local\Python\bin\python.exe D:\CSC470_ADBMS_Project\06_Distributed_and_NoSQL\run_part7_end_to_end.py
```