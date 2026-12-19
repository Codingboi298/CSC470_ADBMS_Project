# Part 3: Indexing, Query Processing & Optimization Report

**Project:** ColdRoute Logistics Pakistan (CRLP) — Group 9  
**Dataset Seed:** `9` | **Engine:** SQL Server 2025 Express (`.\SQLEXPRESS`, DB `CRLP_DB`)  
**Evidence Logs:** [part3_dataset_load_log.txt](../07_Evidence_Appendix/timing_logs/part3_dataset_load_log.txt), [part3_baseline_plans.txt](../07_Evidence_Appendix/execution_plans/part3_baseline_plans.txt), [part3_optimized_plans.txt](../07_Evidence_Appendix/execution_plans/part3_optimized_plans.txt), [part3_index_experiments.txt](../07_Evidence_Appendix/execution_plans/part3_index_experiments.txt)

---

## 3.1 Dataset Generation & Bulk Load Summary (Seed = 9)

Generated deterministically by [generate_dataset.py](../03_Data_Generator/generate_dataset.py) (stdlib-only Python) and bulk-loaded via [load_to_sqlserver.ps1](../03_Data_Generator/load_to_sqlserver.ps1) in **15.87 seconds** (`bcp.exe` with `TABLOCK`, batch size `50,000`):

| Table | Row Count | Notes |
|---|---:|---|
| `Hubs` | 3 | `KHI-HUB`, `LHR-HUB`, `ISB-HUB` |
| `Loading_Docks` | 150 | 50 temperature-zoned docks per hub |
| `Reefer_Units` | 3,500 | Top 1% hot units = `Reefer_ID 1..35` |
| `Customers` | 12,000 | Top 1% VIP clients = `Customer_ID 1..120` |
| `Shipments` | 110,000 | 40% skewed to top 1% VIP customers/hot reefers |
| `Dock_Reservations` | 104,050 | ~40% concentrated on top 2 hot docks |
| `Cargo_Manifests` | 90,000 | 1-to-1 manifests for dispatched shipments |
| `ColdChain_Telemetry_Logs` | **320,000** | **Largest table** (target >= 100,000) |
| `Compliance_Breach_Alerts` | 7,871 | Synced thermal breach events |
| `Dock_Audit_Log` | 10,000 | Reservation audit trail |
| **Total Relational Rows** | **657,574** | Target >= 500,000 satisfied (+ 50,000 MongoDB JSONL docs) |

- **Verified Hot-Key Skew:** Top 1% (`Reefer_ID 1..35`) = **128,000 / 320,000** telemetry rows = **40.00%**.
- **Verified Dirty / Messy Telemetry:** **6.52%** total non-clean records (`Late = 8,078` [total >120s delay in SQL including out-of-order/dup timestamps = 14,563], `Duplicate = 6,302`, `Out-of-Order = 6,485`), exceeding the >= 5% requirement.

---

## 3.2 & 3.4 Baseline vs. Optimized Queries (All 5 Workloads)

Baseline ([baseline_queries.sql](baseline_queries.sql)) ran with only primary-key/unique constraints; Optimized ([optimized_queries.sql](optimized_queries.sql)) applied **at least 2 optimizations per query**, including at least one non-index technique for every query:

| Workload | Baseline Plan & Key Operators | Baseline Reads | Baseline CPU / Elapsed | Optimization Techniques Applied (Index + Non-Index) | Optimized Reads | Optimized CPU / Elapsed | Improvement |
|---|---|---:|---:|---|---:|---:|---|
| **Q1 (Join)** `441 rows` | `Shipments` PK Scan (1,969) -> Hash Join `Cargo_Manifests` PK Scan (918) -> Sort -> Merge Join `Customers` (229) -> Merge Join `Reefer_Units` (37) -> Sort | **3,153** | 78 ms / 140 ms | **Index:** `IX_Shipments_Origin_Cat_Status` covering index (`13` reads on `Shipments`). **Non-Index:** Pre-filtered CTE `Breached_KHI_Pharma` + denormalized `Breach_Count > 0`. | 6,337 *(Shipments: 13)* | 47 ms / 77 ms | **-39.7% CPU, -45.0% Elapsed** (`Shipments` reads **-99.3%**) |
| **Q2 (OLAP Agg)** `18 rows` | `ColdChain_Telemetry_Logs` PK Scan (9,381) -> `YEAR`/`MONTH` Scalar -> Hash Match Agg -> Nested Loops `Hubs` (36) -> Sort | **9,417** | 563 ms / 642 ms | **Non-Index #1:** Materialized Indexed View `vw_Mat_Hub_Monthly_Telemetry WITH (NOEXPAND)`. **Non-Index #2:** Persisted computed columns `Rec_Year, Rec_Month`. | **8** *(6 + 2)* | 0 ms / 2 ms | **-99.92% Reads, 321x Faster Elapsed** |
| **Q3 (Subquery)** `990 rows` | Two full PK Scans of `Shipments` (3,938) -> Hash Match Agg + Inner Join + Left Semi Join `Compliance_Breach_Alerts` PK Scan (86) -> Sort | **4,024** | 172 ms / 182 ms | **Index:** `IX_Shipments_Origin_Cat_Status` + `IX_Alerts_Shipment_Severity`. **Non-Index:** Decoupled materialized group-average view `vw_Mat_HubCat_Shipment_Stats` replacing correlated self-join. | **104** *(67+35+2)* | 31 ms / 22 ms | **-97.42% Reads, 8.3x Faster Elapsed** |
| **Q4 (Top-N)** `20 rows` | `ColdChain_Telemetry_Logs` PK Scan (9,381) -> Hash Match Agg -> Sort -> Nested Loops (`Reefer_Units` 48, `Hubs` 40) -> Top(20) | **9,469** | 250 ms / 306 ms | **Index:** Covering index `IX_Telemetry_Date_Reefer`. **Non-Index:** Push-Aggregation-Below-Join CTE (`Top20_Reefers`) reducing join input from 320k to 20 rows before joining dimensions. | **615** *(535+40+40)* | 125 ms / 134 ms | **-93.51% Reads, 2.3x Faster Elapsed** |
| **Q5 (Range)** `340 rows` | `ColdChain_Telemetry_Logs` PK Scan (9,381) on non-SARGable `CAST(Recorded_At_UTC AS DATE)` -> Sort | **9,381** | 140 ms / 192 ms | **Non-Index:** SARGable half-open range rewrite (`>= '2026-10-01' AND < '2026-10-16'`). **Index:** Covering B+ Tree `IX_Telemetry_Reefer_Date_Cover` (pre-sorted, eliminates `Sort`). | **6** | 16 ms / 28 ms | **-99.94% Reads, 6.9x Faster Elapsed** |

**Measured Engineering Observations:**
1. **O1 Lookup Trade-off:** Covering `Shipments` slashed `Shipments` reads from `1,969` to `13`, and elapsed time fell from `140 ms` to `77 ms`. However, SQL Server switched from Hash/Merge Joins to `Nested Loops` over `441` rows into `Cargo_Manifests` (`3,746` reads), `Customers` (`1,483` reads), and `Reefer_Units` (`1,095` reads), increasing total logical reads across those secondary tables even while halving runtime.
2. **O3 Spool Regression Catch:** An initial rewrite using `AVG(Declared_Value_PKR) OVER (PARTITION BY Origin_Hub_ID, Cargo_Category)` triggered a `Table Spool (Lazy Spool)` in TempDB (`227,226` worktable reads, `703 ms` CPU / `775 ms` elapsed—worse than baseline!). Replacing it with `vw_Mat_HubCat_Shipment_Stats` + covering indexes cut reads from `4,024` down to `104` and elapsed time to `22 ms`.

---

## 3.3 Query Optimizer Analysis (Q1 & Q5) + Stale vs. Updated Statistics

### Query Q1 — Relational Algebra, Heuristics & Cost-Based Choices
- **Logical Relational Algebra (Before Rewrite):**
  `tau_{Declared_Value_PKR DESC}( pi_{...}( sigma_{Origin_Hub_ID=1 AND Cargo_Category IN ('VACCINE','PHARMA') AND Shipment_Status='BREACHED'}( (Shipments |><| Customers) |><| Cargo_Manifests ) =><| Reefer_Units ) )`
- **Heuristic Rules Applied:**
  1. *Selection Pushdown:* `Origin_Hub_ID = 1`, `Cargo_Category`, and `Shipment_Status = 'BREACHED'` are pushed directly onto `Shipments` before any join, shrinking `110,000` rows to `441` rows.
  2. *Projection Pushdown:* Only the 7 required columns of `Shipments` are carried out of `IX_Shipments_Origin_Cat_Status`.
- **Cost-Based Choices:**
  - *Baseline:* Large cardinality over unindexed `Shipments` led the optimizer to pick a `Hash Match` join (`Shipments` x `Cargo_Manifests` 90k rows), followed by `Sort` + `Merge Join` on ordered PK scans of `Customers` and `Reefer_Units`.
  - *Optimized:* With `IX_Shipments_Origin_Cat_Status` reducing `Shipments` access cost (`13` pages for `441` rows), the optimizer reordered joins to start with `Shipments` as outer input and switched to `Nested Loops` with `Index Seek` / `Clustered Index Seek` into `Cargo_Manifests`, `Customers`, and `Reefer_Units`.

### Query Q5 — Relational Algebra, Heuristics & Access Path Shift
- **Baseline:** `tau_{Recorded_At_UTC ASC}( pi_{...}( sigma_{Reefer_ID=5 AND CAST(Recorded_At_UTC AS DATE) BETWEEN ...}(ColdChain_Telemetry_Logs) ) )`
  - Wrapping `Recorded_At_UTC` inside `CAST(... AS DATE)` makes the predicate **non-SARGable**; the optimizer cannot traverse a B+ Tree on `Recorded_At_UTC` and falls back to a `Clustered Index Scan` (`9,381` reads) plus an explicit `Sort`.
- **Optimized:** Rewriting to `Reefer_ID = 5 AND Recorded_At_UTC >= '2026-10-01T00:00:00' AND Recorded_At_UTC < '2026-10-16T00:00:00'` matches the `(Reefer_ID, Recorded_At_UTC)` key prefix of `IX_Telemetry_Reefer_Date_Cover`. The optimizer replaces the `Clustered Index Scan` + `Sort` with a single ordered `Index Seek` (`6` reads, `340` rows).

### Stale vs. Updated Statistics Experiment (`ColdChain_Telemetry_Logs JOIN Shipments`, `Hub_ID=1, >= 2026-11-01`)
Measured in [part3_index_experiments.txt](../07_Evidence_Appendix/execution_plans/part3_index_experiments.txt) (`ActualRows = 28,257`):

| Metric | Stale Stats (`ROWCOUNT=200, PAGECOUNT=5`) | Updated Stats (`DBCC UPDATEUSAGE` + `FULLSCAN`) |
|---|---|---|
| Estimated Telemetry Rows | **29.05** *(973x underestimate)* | **46,480.07** |
| Actual Telemetry Rows | 28,257 | 28,257 |
| Chosen Join Operator | **Nested Loops** (`28,257` PK seeks on `Shipments`) + `Sort` + `Stream Aggregate` | **Hash Match (Inner Join)** + `Index Scan` (`IX_Shipments_Origin_Cat_Val`) + `Hash Match (Aggregate)` |
| `Shipments` Logical Reads | **91,927** | **969** (-98.95%) |
| `ColdChain_Telemetry_Logs` Reads | 18,728 | 18,728 |
| Total Logical Reads | **110,655** | **19,697** (-82.20%) |
| CPU / Elapsed Time | **610 ms / 890 ms** | **204 ms / 210 ms** (**4.24x faster**) |

---

## 3.5 B+ Tree Height & Fan-Out vs. Hash Partitioning Comparison

### Measured B+ Tree Geometry (`sys.dm_db_index_physical_stats`, 8 KB = 8,192-byte pages)
Assuming ~8,060 usable bytes per index page after page header/slot overhead:
- **Analytical Estimate (`PK_ColdChain_Telemetry_Logs`, 320,000 rows):**
  - Leaf record size measured = `237.63 B` -> ~`33` rows/leaf page -> `320,000 / 33 ≈ 9,697–18,679` leaf pages (with JSON payload & fill factor; measured = **18,679** leaf pages).
  - Non-leaf pointer size measured = `15 B` (+ slot overhead ≈ `17 B`) -> Fan-out `f ≈ 8060 / 17 ≈ 474`.
  - Height `h = 1 + ceil(log_474(18,679)) = 1 + 2 = 3` levels.
- **Measured Physical Stats (`part3_index_experiments.txt`):**

| Table | Index | Type | Measured Height | Root Pages (L2) | Internal Pages (L1) | Leaf Pages (L0) | Leaf Avg Row Bytes |
|---|---|---|---:|---:|---:|---:|---:|
| `ColdChain_Telemetry_Logs` | `PK_ColdChain_Telemetry_Logs` | CLUSTERED | **3** | 1 | 47 | 18,679 | 237.63 B |
| `ColdChain_Telemetry_Logs` | `IX_Telemetry_Reefer_Date_Cover` | NONCLUSTERED | **3** | 1 | 8 | 2,026 | 49.00 B |
| `ColdChain_Telemetry_Logs` | `IX_Telemetry_Date_Reefer` | NONCLUSTERED | **3** | 1 | 5 | 1,227 | 29.00 B |
| `Shipments` | `PK_Shipments` | CLUSTERED | **3** | 1 | 7 | 1,960 | 141.50 B |
| `Shipments` | `IX_Shipments_Origin_Cat_Status` | NONCLUSTERED | **3** | 1 | 7 | 1,087 | 77.50 B |
| `Shipments` | `UQ_Shipments_Tracking` | NONCLUSTERED | **3** | 1 | 2 | 435 | 30.00 B |

### Equality Lookup Comparison: B+ Tree vs. 8-Bucket Hash Partitioning (`Reefer_ID % 8`)
Because SQL Server does not provide a standalone `HASH` index on disk tables, we built an 8-bucket hash-partitioned table (`ColdChain_Telemetry_HashPart` on `ps_ReeferHash8(Hash_Bucket)`):
- **Partition Skew Observation:** Buckets `1, 2, 3` received `42,616 / 42,252 / 42,389` rows (~10% heavier than buckets `0, 4, 5, 6, 7` at ~38,065–38,784 rows) due to hot keys `Reefer_ID 1..35` clustering unevenly modulo 8.

| Lookup Target | Access Method | Logical Reads | Elapsed Time |
|---|---|---:|---:|
| Hot Key (`Reefer_ID = 5`, `3,709 rows`) | Full Clustered Table Scan (`INDEX(0)`) | 18,728 | 273 ms |
| Hot Key (`Reefer_ID = 5`, `3,709 rows`) | **B+ Tree Covering Index Seek** (`IX_Telemetry_Reefer_Date_Cover`) | **28** | **1 ms** |
| Hot Key (`Reefer_ID = 5`, `3,709 rows`) | 8-Bucket Hash Partition Elimination (`Bucket = 5`) | 242 | 6 ms |
| Cold Key (`Reefer_ID = 2500`, `50 rows`) | **B+ Tree Covering Index Seek** (`IX_Telemetry_Reefer_Date_Cover`) | **3** | **0 ms** |
| Cold Key (`Reefer_ID = 2500`, `50 rows`) | 8-Bucket Hash Partition Elimination (`Bucket = 4`) | 243 | 6 ms |

**Conclusion:** For CRLP, a **B+ Tree composite index `(Reefer_ID, Recorded_At_UTC)`** beats 8-bucket hash partitioning on both equality lookups (**3–28** reads vs **242–243** reads) and range scans (`O5`), because B+ Trees isolate a single key's leaf pages whereas scanning a hash bucket must scan all keys colliding into that bucket.

---

## 3.6 Rejected Index Proof: Write Amplification vs. Read Gain

We benchmarked adding two wide analytical nonclustered indexes (`IX_Telemetry_Wide_REJECTED_1` and `IX_Telemetry_Wide_REJECTED_2`) on 50,000 telemetry rows followed by a **25,000-row batch `INSERT`** and a door-open analytical query (`Hub_ID = 1 AND Door_Open = 1 AND Temp_C > 5.0`):

| Metric | Without Wide Indexes (`NoIdx`) | With Wide Indexes (`WideIdx`) | Impact / Delta |
|---|---:|---:|---|
| Base Data Storage | 3,264 KB | 3,264 KB | — |
| Extra Index Storage | 0 KB | **4,528 KB** | **+138.7% storage bloat** |
| Batch Insert (25,000 rows) Time | **212 ms** | **631 ms** | **+197.6% slower (2.98x write latency)** |
| Batch Insert Logical Reads | **82,262** | **244,981** (+ `51,670` sort worktable reads) | **2.98x index I/O (+214k worktable/index reads)** |
| Analytical Read Logical Reads | 303 | 10 | Saves `293` reads per analytical query |

**Rejection Justification (Read:Write Ratio Analysis):**  
In CRLP's workload (`Part 1.1`), IoT ingestion (`OP3`) runs at **2,500 msg/sec** (`150,000` inserts/min), while regional analytical reporting (`OP8`) runs at **5 req/min** — a **1 : 30,000 read-to-write ratio**. Maintaining those wide indexes costs roughly **~6.5 extra write logical reads per inserted row** (`(244,981 - 82,262) / 25,000 = 6.51` reads/row, excluding sort worktable overhead) and triples insert latency, costing **~976,500 extra page operations/min** just to save **1,465 read pages/min** on `OP8`. Therefore, we **reject** wide analytical indexes on `ColdChain_Telemetry_Logs` and instead serve `OP8` via the compact Materialized View `vw_Mat_Hub_Monthly_Telemetry`.