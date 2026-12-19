# CSC 470: Advanced Databases — Semester Project Final Report

**Organization / Case Study:** ColdRoute Logistics Pakistan (CRLP) — Distributed Smart Freight & Cold-Chain Fleet Logistics  
**Group / Random Seed:** Group `9` (`SEED = 9`) | **Course:** BSCS 7th A, B — Bahria University, Lahore Campus  
**Stack (3 Systems):** SQL Server 2025 Express (`CRLP_DB`), Distributed PostgreSQL 17.5 (3 Nodes: `KHI:5431`, `LHR:5432`, `ISB:5433`), MongoDB 8.0.10 (`27017`) + Python 3.14

---

## Part 1: Case Study, Requirements & Architecture

### 1.1 Case Study & Workload Table
**CRLP** transports temperature-sensitive vaccines, pharmaceuticals, and perishable agricultural exports across 3 hubs: **Site 1 (`KHI-HUB`, Karachi Port)**, **Site 2 (`LHR-HUB`, Lahore Dry Port / M-2)**, and **Site 3 (`ISB-HUB`, Islamabad Northern Hub)**. Peak load occurs during the **72-hour Pre-Eid & Citrus/Mango Export Surge (3x traffic)**, causing severe contention on temperature-zoned loading docks (`Dock_Reservations`) and bursty IoT sensor streams (`ColdChain_Telemetry_Logs`).

| # | Operation | Type | Peak Freq | Target | Consistency | Scope |
|---|---|---|---|---|---|---|
| `OP1` | Reserve Cold-Storage Dock Slot | Write (OLTP) | 120 req/s | < 80 ms | Strong (ACID) | 1 dock + 1 reservation |
| `OP2` | Dispatch Shipment & Lock Reefer | Write (OLTP) | 90 req/s | < 100 ms | Strong (ACID) | 3 tables |
| `OP3` | Ingest IoT Telemetry Batch (6.5% dirty) | Write (Stream) | 2,500 msg/s | < 50 ms | Eventual / Idempotent | 10–50 JSON docs/batch |
| `OP4` | Check Local Hub Dock Availability | Read (OLTP) | 400 req/s | < 30 ms | Bounded (< 2s) | ~50 docks/hub |
| `OP5` | Verify Cold-Chain Compliance | Read (OLTP) | 80 req/s | < 150 ms | Read-Your-Writes | ~300 logs/shipment |
| `OP6` | Trigger Temperature Breach Alert | Read+Write | 45 req/s | < 200 ms | Strong (Audit) | Telemetry -> SQL alert |
| `OP7` | Cross-Hub Transit & Customs Join | Read (Dist.) | 30 req/s | < 500 ms | Snapshot | 3 hubs (`postgres_fdw`) |
| `OP8` | Regional Spoilage & SLA Dashboard | Read (OLAP) | 5 req/min | < 3,000 ms | Eventual (< 5 min) | 320,000+ rows |

### 1.2 Ranked Conflicting Requirements
1. **Strong Consistency vs. High Availability:** Dock bookings & manifests enforce **CP (ACID)** to avoid double-booking; local browsing and IoT ingestion stay **AP (Available)** during partitions.
2. **Write Throughput vs. Read Speed:** Keep indexes minimal on raw telemetry (`OP3`); offload `OP8` to materialized views (`vw_Mat_Hub_Monthly_Telemetry`).
3. **Data Locality vs. Cross-Site Replication Cost:** Fragment by `Hub_ID` for <30 ms local ops & provincial audit residency; replicate asynchronously cross-hub.

### 1.3 Distributed DB Selection (Weighted Score)
- **Selected:** **Distributed PostgreSQL (`4.70 / 5.00`)** — Full ACID, 2PC, `postgres_fdw`, logical/streaming replication, lightweight local footprint. *Trade-off:* Explicit `Hub_ID` routing and scripted failover vs. CockroachDB's automatic Raft rebalancing (`4.30 / 5.00`).
- **Rejected:** **Apache Cassandra (`3.75 / 5.00`)** — Sacrifices multi-row ACID transactions, FKs, and cross-hub joins needed by `OP1`/`OP2`/`OP7`.

### 1.4 Polyglot Data Models & CAP/BASE Mapping
1. **Relational (`SQL Server` + `Distributed PostgreSQL`) — CP (ACID):** Core hubs, docks, reefers, shipments, manifests.
2. **Document (`MongoDB`) — AP / BASE:** Semi-structured IoT telemetry JSON payloads; async Python worker syncs only verified breaches back to SQL (breach alerts are `2.46%` of Seed-9 telemetry).
3. **Materialized Views (`SQL Server` Indexed Views) — CP (ACID):** Regional monthly aggregations (`OP8`), maintained in the same transaction as the base table.

### 1.5 Architecture Diagram
```mermaid
flowchart TB
    Dispatch["Hub Dispatch Terminals (OLTP - CP)"] --> DBMS["Internal DBMS (Query Processor -> Lock/Tx Mgr -> Buffer/WAL)"]
    IoT["Reefer IoT Gateways (2500 msg/s - AP)"] --> Mongo["MongoDB (Telemetry JSON)"]
    Mongo -->|"Async Breach Sync (verified breaches only)"| DBMS
    DBMS --> KHI["Site 1: KHI-HUB (Hub_ID=1, Port 5431)"]
    DBMS --> LHR["Site 2: LHR-HUB (Hub_ID=2, Port 5432)"]
    DBMS --> ISB["Site 3: ISB-HUB (Hub_ID=3, Port 5433)"]
    KHI <-->|"Logical / Streaming Repl"| LHR
    LHR <-->|"Logical / Streaming Repl"| ISB
```

---

## Part 2: Relational Design & Database Programming (`02_Relational_SQL\`)

- **3NF/BCNF Schema ([01_schema_3nf.sql](02_Relational_SQL/01_schema_3nf.sql)):** 10 normalized tables (`Hubs`, `Loading_Docks`, `Reefer_Units`, `Customers`, `Shipments`, `Dock_Reservations`, `Cargo_Manifests`, `ColdChain_Telemetry_Logs`, `Compliance_Breach_Alerts`, `Dock_Audit_Log`), splitting `Hubs` from `Loading_Docks` and `Dock_Reservations` from `Cargo_Manifests` to eliminate transitive/BCNF violations. Filtered unique index `UX_DockRes_ActiveSlot` blocks active slot double-bookings.
- **Controlled Denormalizations:** (1) `Dock_Reservations.Hub_ID` guarded by composite FK `(Dock_ID, Hub_ID)` for shard locality; (2) `Shipments.Breach_Count` maintained by `trg_Telemetry_Breach_Audit` for O(1) dispatch checks.
- **6 Advanced Queries ([02_advanced_queries.sql](02_Relational_SQL/02_advanced_queries.sql)):** Multi-table joins, multi-branch `CASE`, correlated subqueries (`Q2` above-hub-avg breaches, `Q5` late pharma telemetry `EXISTS`/`NOT EXISTS`, `Q6` latest snapshot), and non-correlated subqueries (`Q3` `NOT IN` + global `AVG`).
- **Programmability & PASS/FAIL Verification ([03_views_procs_triggers.sql](02_Relational_SQL/03_views_procs_triggers.sql)):** 3 views, 2 functions, 2 procedures (`sp_Reserve_Dock_Slot` with `UPDLOCK, HOLDLOCK` raising `50003`/`50004` on mismatch/overlap; `sp_Dispatch_Shipment_And_Manifest` rolling back `50012`/`50014` on maintenance/overweight), and 2 triggers (`trg_Telemetry_Breach_Audit` escalating vaccine breaches to `CRITICAL`/`BREACHED`; `trg_Dock_Reservation_Guard_And_Audit` blocking `OFFLINE` docks with `50020`).

---

## Part 3: Data Generation, Query Processing & Optimization

### 3.1 Seed-9 Dataset & Bulk Load (`03_Data_Generator\`)
Loaded **657,574** relational rows (`15.87 s` via `bcp.exe`) + **50,000** NoSQL JSONL docs: `ColdChain_Telemetry_Logs` = **320,000 rows** (largest), `Shipments` = `110,000`, `Dock_Reservations` = `104,050`, `Cargo_Manifests` = `90,000`, `Customers` = `12,000`, `Dock_Audit_Log` = `10,000`, `Compliance_Breach_Alerts` = `7,871`, `Reefer_Units` = `3,500`, `Loading_Docks` = `150`, `Hubs` = `3`. Verified **40.00% hot-key skew** (`Reefer_ID 1..35`) and **6.52% messy data** (`Late=8,078`, `Duplicate=6,302`, `Out-of-Order=6,485`).

### 3.2 & 3.4 Baseline vs. Optimized Queries (`04_Indexing_and_Optimization\`)
| Workload | Baseline Reads (CPU / Elapsed) | Optimization Techniques (Index + Non-Index) | Optimized Reads (CPU / Elapsed) | Speedup / Gain |
|---|---:|---|---:|---|
| **Q1 (Join)** | `3,153` (`78 / 140 ms`) | `IX_Shipments_Origin_Cat_Status` + Pre-filtered CTE (`Breach_Count > 0`) | `6,337` *(Shipments `13`)* (`47 / 77 ms`) | **-45.0% Elapsed**, `Shipments` reads **-99.3%** |
| **Q2 (OLAP Agg)** | `9,417` (`563 / 642 ms`) | Indexed View `vw_Mat_Hub_Monthly_Telemetry (NOEXPAND)` + Persisted `Rec_Year/Month` | **`8`** (`0 / 2 ms`) | **-99.92% Reads, 321x Faster** |
| **Q3 (Subquery)** | `4,024` (`172 / 182 ms`) | `vw_Mat_HubCat_Shipment_Stats` + `IX_Shipments_Origin_Cat_Status` + `IX_Alerts_Shipment_Severity` | **`104`** (`31 / 22 ms`) | **-97.42% Reads, 8.3x Faster** |
| **Q4 (Top-N)** | `9,469` (`250 / 306 ms`) | Push-Agg-Below-Join CTE (`Top20_Reefers`) + `IX_Telemetry_Date_Reefer` | **`615`** (`125 / 134 ms`) | **-93.51% Reads, 2.3x Faster** |
| **Q5 (Range)** | `9,381` (`140 / 192 ms`) | SARGable range rewrite + Covering B+ Tree `IX_Telemetry_Reefer_Date_Cover` | **`6`** (`16 / 28 ms`) | **-99.94% Reads, 6.9x Faster** |

### 3.3 Optimizer & Stale vs. Updated Statistics
In `Q1`/`Q5`, selection/projection pushdown and SARGable rewrites eliminated full scans. Forcing stale stats (`ROWCOUNT=200`) caused a **973x underestimate** (`29.05` vs `28,257` actual rows), picking `Nested Loops` (`110,655` total reads, `610 ms` CPU / `890 ms` elapsed). Running `DBCC UPDATEUSAGE` + `FULLSCAN` flipped the plan to `Hash Match` (`19,697` reads, `204 ms` CPU / `210 ms` elapsed — **4.24x faster**).

### 3.5 & 3.6 B+ Tree vs. Hash Partitioning & Rejected Wide Index
- **B+ Tree Geometry:** Measured `index_depth = 3` across all `ColdChain_Telemetry_Logs` and `Shipments` indexes (`1` root, `2–47` internal, `435–18,679` leaf pages). B+ Tree seeks (`28` reads / `1 ms` hot `Reefer_ID=5`; `3` reads / `0 ms` cold `2500`) outperformed 8-bucket hash partition elimination (`242–243` reads / `6 ms`), where hot keys also skewed buckets `1–3` by ~10%.
- **Rejected Index Proof:** Two wide analytical telemetry indexes added `4,528 KB` (+138.7%) storage and slowed a 25,000-row batch `INSERT` from **`212 ms` (`82,262` reads)** to **`631 ms` (`244,981` reads + `51,670` worktable reads)** — rejected under CRLP's `1 : 30,000` read:write ratio (`OP3` vs `OP8`).

---

## Part 4: Transactions, Concurrency, Deadlocks & Recovery (`05_Transactions_and_Recovery\`)

- **4.1 ACID & Savepoints:** Verified atomic 4-table `COMMIT`, `SAVE TRANSACTION sp_AfterDockReserve` partial rollback on `Error 547` (`CK_CargoManifests_Amount`), and full `ROLLBACK` on `Error 547` (`CK_DockRes_SlotTime`, `0` rows remaining).
- **4.2 Schedules & Serializability:** Defined 4 transactions (`T1–T4`) over `{D1, R1, S1}`: acyclic schedule `S_A` (`<T1, T3, T2, T4>`) is conflict-serializable, Strict 2PL-producible, cascadeless, and recoverable; cyclic schedule `S_B` (`T1 <-> T2` lost update on `D1`) is neither conflict- nor view-serializable and deadlocks under Strict 2PL, though still cascadeless/recoverable.
- **4.3 Concurrency Anomalies & Contention:** Reproduced and prevented Dirty Read (`READ UNCOMMITTED` `999,999` vs `READ COMMITTED` `200,000`), Non-Repeatable Read (`200k -> 225k` vs `REPEATABLE READ` `225k`), Phantom Read (`0 -> 1` vs `SERIALIZABLE` `0`), and Lost Update (`210k` vs `UPDLOCK` `220k`). On 100 hot-entity updates across 4 sessions: **`READ COMMITTED + UPDLOCK` = `73.65 tx/s` (`0` aborts)** vs `REPEATABLE READ` (`4.97 tx/s`, `35` aborts) and `SERIALIZABLE` (`11.63 tx/s`, `30` aborts).
- **4.4 Deadlocks:** Live opposite-order lock sessions (`Dock 1 -> 2` vs `2 -> 1`) triggered **`Msg 1205`** (`PID 74` victim); canonical lock ordering (`1 -> 2`) eliminated all deadlocks. Wait-Die / Wound-Wait traces documented in [Part4_Transactions_Report.md](05_Transactions_and_Recovery/Part4_Transactions_Report.md).
- **4.5 WAL & Backup/Restore:** 6-tx WAL trace yields `REDO={T2, T4}`, `UNDO={T3, T6}`. Live `FULL` (`646 ms`) + `LOG` (`74 ms`) + `RESTORE ... WITH STOPAT` achieved **`RPO = 0 s`** (`Keep=1, Disaster=0`) and **`RTO = 1,477 ms (1.48 s)`** vs `120 s` SLA.

---

## Part 5 & Part 6: Distributed PostgreSQL & MongoDB (`06_Distributed_and_NoSQL\`)

- **5.1 Fragmentation (`4.62 s` load):** Horizontal `Shipments` (`KHI=45,807`, `LHR=41,999`, `ISB=22,194`, Sum=`110,000`), Derived `Cargo_Manifests` (`37,582 + 34,373 + 18,045 = 90,000`), `0` overlaps, Vertical `Customers` (`12,000` reconstructed).
- **5.2 Logical Replication & Lag:** Quorum `N=3, W=2, R=2` (CP) for bookings; async `PUB/SUB` lag measured `avg = 2.45 ms` (`KHI->LHR`) and `3.02 ms` (`KHI->ISB`).
- **5.3 3-Site `postgres_fdw` Join:** Localized pushdown + co-located join cut WAN transfer (`17.51 MiB -> 51.9 KiB`) and live execution **`532.63 ms -> 40.83 ms` (13.0x faster)**.
- **5.4 2PC:** Verified `PREPARE TRANSACTION` + `COMMIT PREPARED` across `KHI`/`LHR` and Phase-1 failure `ROLLBACK PREPARED` (`0` orphans); compared against Saga, Raft, and Quorum.
- **5.5–5.6 Partition & Failover:** Stopping `ISB` kept `KHI`/`LHR` local ops up while blocking 3-site FDW (`CP`); disabling `sub_lhr_khi` produced a stale read (`0` rows) and healed in **`109.2 ms`**. Physical `pg_basebackup` standby (`5434`, `6.7 ms` stream lag) promoted in **`199.1 ms`** after `pg_ctl stop -m immediate` on `5431`.
- **6.1 MongoDB 8.0.10:** Loaded **50,000** docs in **`3.10 s` (`16,134 docs/s`)**, verified full CRUD, 2 aggregation pipelines (`49.74 ms`, `71.51 ms`), and `2dsphere` geospatial query (`9.36 ms`); documented Embed-vs-Reference and 5-model comparison.
- **6.2 Deployment & Cost:** Selected **Managed DBaaS** (`$1,025/mo` baseline -> `$1,535/mo` for 72h 3x peak surge).

---

## Part 7: Integration, What-If Analysis & Deliverables

- **7.1 Live End-to-End Integration:** SQL Server dispatch (`1,063.2 ms`) -> PostgreSQL `KHI->LHR` replication (`23.95 ms`) -> MongoDB 3-doc ingest + sync worker -> SQL Server `trg_Telemetry_Breach_Audit` (`485.4 ms`) -> `CRLP-E2E-9001` escalated to `CRITICAL`/`BREACHED` (`Risk=80`, `vw_Mat_Hub_Monthly_Telemetry` live in `169.0 ms`).
- **7.2 What-If Summary:** (1) *3x Peak:* Fix hot-key deadlocks via `READ COMMITTED + UPDLOCK` & no wide telemetry indexes; (2) *Site Failure:* `199.1 ms` standby failover / `1.48 s` PITR; (3) *30% Budget Cut (`~$700/mo`):* `ISB` Single-AZ + MongoDB `M20` + 7-day PITR; (4) *Data Residency:* Disable cross-province replication, split `customers_billing_pii`, keep localized `postgres_fdw` aggregates.
- **7.3–7.4 Assumptions, Lessons & Appendices:** Detailed in [Part7_Integration_and_WhatIf.md](07_Evidence_Appendix/Part7_Integration_and_WhatIf.md), [EVIDENCE_INDEX.md](07_Evidence_Appendix/EVIDENCE_INDEX.md), [SOURCES_DECLARATION.md](SOURCES_DECLARATION.md), and [README.md](README.md).