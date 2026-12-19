# Part 5 & Part 6: Distributed Database Design & NoSQL Report

**Project:** ColdRoute Logistics Pakistan (CRLP) — Group 9 (Seed `9`)  
**Cluster & NoSQL Stack:** 3-Node Distributed PostgreSQL 17.5 (`KHI:5431`, `LHR:5432`, `ISB:5433` + Standby `5434`) & MongoDB 8.0.10 (`27017`)  
**Evidence Logs:** [part5_distributed_output.txt](../07_Evidence_Appendix/timing_logs/part5_distributed_output.txt), [part6_nosql_output.txt](../07_Evidence_Appendix/timing_logs/part6_nosql_output.txt)

---

# Part 5: Distributed Database Design & Query Processing

## 5.1 Fragmentation & Allocation ([fragmentation_replication.sql](fragmentation_replication.sql))

We fragmented three core tables across the three hubs (`KHI-HUB`, `LHR-HUB`, `ISB-HUB`) by workload locality and data residency:

| Table | Fragmentation Type | Fragment Definitions & Site Allocation |
|---|---|---|
| `Shipments` *(110,000 rows)* | **Primary Horizontal** (`Origin_Hub_ID`) | `shipments_khi` (`origin_hub_id = 1`) -> Site 1 (`KHI:5431`)<br>`shipments_lhr` (`origin_hub_id = 2`) -> Site 2 (`LHR:5432`)<br>`shipments_isb` (`origin_hub_id = 3`) -> Site 3 (`ISB:5433`) |
| `Customers` *(12,000 rows)* | **Vertical** (Operational vs. Financial PII) | `customers_ops(customer_id, company_name, customer_tier, primary_hub_id)` -> replicated at all 3 hubs for <10 ms local dispatch<br>`customers_billing_pii(customer_id, tax_ntn, credit_limit_pkr, contact_email, created_at)` -> centralized at Site 2 (`LHR:5432`) |
| `Cargo_Manifests` *(90,000 rows)* | **Derived Horizontal** (via FK `shipment_id`) | `cargo_manifests_khi` -> Site 1 (`KHI:5431`)<br>`cargo_manifests_lhr` -> Site 2 (`LHR:5432`)<br>`cargo_manifests_isb` -> Site 3 (`ISB:5433`) |

### Correctness Verification (Live Run in `run_part5_distributed.py`)
- **Completeness:**
  - `shipments_khi (45,807) + shipments_lhr (41,999) + shipments_isb (22,194) = 110,000` (100% of `Shipments`).
  - `cargo_manifests_khi (37,582) + cargo_manifests_lhr (34,373) + cargo_manifests_isb (18,045) = 90,000` (100% of `Cargo_Manifests`).
  - `customers_ops` (`12,000` rows at all 3 sites) and `customers_billing_pii` (`12,000` rows at `LHR`).
- **Disjointness:** Checked PK intersections across horizontal fragments -> `KHI ^ LHR = 0`, `LHR ^ ISB = 0`, `KHI ^ ISB = 0`. Vertical fragments share only the join key `customer_id`.
- **Reconstruction:** `UNION ALL` across the 3 horizontal fragments reconstructs `Shipments` (`110,000`) and `Cargo_Manifests` (`90,000`); `customers_ops JOIN customers_billing_pii USING (customer_id)` at `LHR` verified **`12,000`** reconstructed rows.

---

## 5.2 Replication, N/R/W Quorum Analysis & Measured Lag

| Entity / Fragment | Strategy | `N` | `W` | `R` | Consistency (`R+W > N`?) | Justification |
|---|---|---:|---:|---:|---|---|
| `Dock_Reservations`, `Shipments` *(active writes)* | Primary-Site Synchronous / Quorum | 3 | 2 | 2 | `2+2 = 4 > 3` (**Strong / CP**) | Prevents double-booking docks or dispatch conflicts (`OP1`, `OP2`). |
| `shipments_khi` *(cross-hub read visibility)* | Asynchronous Logical Replication (`PUB/SUB`) | 3 | 1 | 1 | `1+1 = 2 <= 3` (**Eventual / AP**) | Gives `LHR` & `ISB` near-real-time transit visibility without blocking `KHI` commits on WAN RTT. |
| `Hubs`, `Customers_Ops` | Async Master-Replica Broadcast | 3 | 1 | 1 | `1+1 = 2 <= 3` (**Eventual / AP**) | Reference metadata changes rarely; local reads stay < 5 ms. |
| `ColdChain_Telemetry_Logs` *(MongoDB)* | Async Edge Batch + Idempotent Upsert | 3 | 1 | 1 | `1+1 = 2 <= 3` (**BASE / AP**) | Absorbs 2,500 msg/s highway bursts even across cellular dropouts. |

### Measured Cross-Node Logical Replication Lag (`KHI:5431 -> LHR:5432 & ISB:5433`, 15 Writes)
- **`KHI -> LHR`:** `min = 1.84 ms`, `avg = 2.45 ms`, `p95 = 3.18 ms`, `max = 6.97 ms`
- **`KHI -> ISB`:** `min = 2.28 ms`, `avg = 3.02 ms`, `p95 = 3.61 ms`, `max = 8.88 ms`
*(Over a real 45 ms Pakistan inter-city WAN link, one-way WAL transmission adds ~22.5 ms, yielding ~25–30 ms end-to-end async replica lag.)*

---

## 5.3 Distributed Query Processing (`postgres_fdw` 3-Site Join)

**Query (`OP7`):** Aggregate count and manifested billing across all 3 hubs for `BREACHED` `VACCINE`/`PHARMA` shipments belonging to high-credit clients (`credit_limit_pkr >= 15,000,000` stored only at `LHR`).
- **Decomposition & Localization:** Algebraic query over global `Shipments |><| Cargo_Manifests |><| Customers_Billing_PII` is localized into `(shipments_khi |><| cargo_manifests_khi) U (shipments_lhr |><| cargo_manifests_lhr) U (shipments_isb |><| cargo_manifests_isb)` because `Cargo_Manifests` is derived-fragmented by `shipment_id`, eliminating cross-site shipment-to-manifest shuffles.

### Analytical WAN Cost Comparison (100 Mbps Link, 45 ms RTT) vs. Live Execution
| Strategy | Data Transferred over WAN | Analytical WAN Time | Live `postgres_fdw` Measured Time (`LHR` Coordinator) |
|---|---:|---:|---:|
| **1. Ship-Whole** *(transfer raw `KHI`+`ISB` shipments & manifests to `LHR`)* | `18,359,150 B` (~17.51 MiB) | ~1,514 ms | **532.63 ms** *(Planning `121.1 ms`, Exec `407.4 ms`, `506` remote loops)* |
| **2. Fragment-and-Replicate** *(broadcast `12,000` `customers_billing_pii` rows `2.28 MB` to `KHI` & `ISB` + return `637` hits)* | `2,420,140 B` (~2.31 MiB) | ~284 ms | *(Intermediate analytical benchmark)* |
| **3. Semijoin + Localized Pushdown** *(push `BREACHED`+`VACCINE/PHARMA` & co-located site join to `KHI` & `ISB`, return only `441 + 196 = 637` compact rows)* | **`53,194 B`** (~51.9 KiB, **345x less data**) | **~49.3 ms** | **40.83 ms** *(Planning `5.1 ms`, Exec `34.6 ms`, **13.0x faster**)* |

**Selected Strategy:** **Semijoin / Localized Remote Pushdown**, validated by a **13.0x** speedup (`532.63 ms -> 40.83 ms`) in live 3-node `postgres_fdw` `EXPLAIN (ANALYZE, BUFFERS)`.

---

## 5.4 Distributed Transactions: Live 2PC & Commit Protocol Comparison

### Live 2PC Execution (`PREPARE TRANSACTION` across `KHI:5431` & `LHR:5432`)
1. **Atomic 2PC Commit:** Both `KHI` (`995001`) and `LHR` (`995002`) executed `PREPARE TRANSACTION 'crlp_2pc_ok'`. `pg_prepared_xacts` confirmed both entered the in-doubt prepared state `[('crlp_2pc_ok', 'crlp_khi')]` and `[('crlp_2pc_ok', 'crlp_lhr')]`. Coordinator then issued `COMMIT PREPARED 'crlp_2pc_ok'` on both, committing atomically (`1` row each).
2. **Phase-1 Failure & Atomic Abort:** `KHI` prepared `995003` (`'crlp_2pc_fail'`), then `LHR` failed Phase 1 due to `CHECK (origin_hub_id = 2)` violation (`origin_hub_id = 99`). Coordinator immediately ran `ROLLBACK PREPARED 'crlp_2pc_fail'` on `KHI` -> **`0` orphan rows persisted**.

### Coordinator-Crash Blocking & Protocol Comparison
If the coordinator crashes **after** participants vote `YES` (`PREPARE TRANSACTION`) and **before** sending `COMMIT PREPARED`, participants remain in-doubt holding row/table locks until the coordinator recovers (`pg_prepared_xacts` blocks conflicting writes!).

| Protocol | Consistency | Blocking on Coordinator Crash? | Latency | CRLP Fit |
|---|---|---|---|---|
| **Classic 2PC** | Strict Atomic (ACID) | **Yes (Blocking)** | 2 WAN RTTs | Rare cross-hub contract transfers (`OP2` cross-site). |
| **Raft Consensus** (e.g., CockroachDB) | Linearizable | **No** (majority quorum elects new leader) | 1–2 RTTs | Good for multi-region metadata if higher write RTT is acceptable. |
| **Quorum (`W+R > N`)** | Tunable CP/AP | **No** (any `W` nodes respond) | 1 RTT | Single-row counters/telemetry state. |
| **Saga (Compensating Tx)** | Eventual | **No** (asynchronous local commits + compensation) | 1 local RTT/step | Best for multi-step cross-system workflows (MongoDB breach alert -> SQL escalation `OP6`). |

---

## 5.5 Node Failure & Network Partition Test

1. **Node Stop (`node3_isb` stopped via `pg_ctl stop -m fast`):**
   - Local reads/writes on `KHI` (`45,823` rows) and `LHR` (`42,000` rows) continued uninterrupted (**AP** for local hub operations).
   - 3-site `postgres_fdw` query referencing `ft_shipments_isb` failed immediately (`could not connect to server "srv_isb"`), enforcing **CP** for global cross-site queries rather than returning silent partial results.
2. **Simulated Network Partition (`ALTER SUBSCRIPTION sub_lhr_khi DISABLE`):**
   - `KHI` accepted new shipment `999901` while partitioned; `LHR`'s local replica returned **`0` rows** for `999901` (**Stale Read anomaly** — classic **AP/BASE** consequence of async logical replication).
3. **Recovery & Repair:** Re-enabled `sub_lhr_khi` and restarted `node3_isb`; PostgreSQL WAL replication slots automatically streamed missed changes, converging `999901` across both `LHR` and `ISB` in **`109.2 ms`** with zero manual reconciliation.

---

## 5.6 Availability Workflow: Physical Streaming Replica Failover

1. Cloned `node1_khi (5431)` into physical streaming standby `node1_standby (5434)` via `pg_basebackup -R -X stream`; confirmed `pg_is_in_recovery() = True`.
2. Wrote marker `999950` on primary `5431` -> streamed to standby `5434` in **`6.7 ms`**.
3. Simulated sudden primary crash (`pg_ctl stop -m immediate` on `5431`) and promoted standby `5434` via `pg_ctl promote`.
4. **Measured Failover Time:** **`199.1 ms`** until `pg_is_in_recovery() = False`, followed immediately by a verified live write (`999951`) onto promoted node `5434` (`2/2` marker rows present).

---

# Part 6: NoSQL & Modern Deployment

## 6.1 MongoDB Document Implementation ([nosql_telemetry.py](nosql_telemetry.py))

Loaded **50,000** Seed-9 JSON documents (`telemetry_nosql.jsonl`) into MongoDB 8.0.10 (`crlp_telemetry.sensor_logs`) in **`3.10 s`** (**`16,134 docs/sec`**) and created 4 indexes (`idx_reefer_rec`, `idx_hub_cat_dup`, `2dsphere` `idx_geo_location`, `idx_door_hub`) in **`872.6 ms`**.

### Full CRUD Verification (`telemetry_id = 9999999`)
- **Create:** `insert_one` succeeded (`_id = 6b1e1733fd0de20242517ae0`).
- **Read:** `find_one` returned `{'telemetry_id': 9999999, 'metrics': {'temp_c': -18.2}, 'ingest_state': 'CLEAN'}`.
- **Update:** `update_one` (`$set` + `$inc`) updated `temp_c` to `-13.5`, `compressor` to `'ALERT'`, and `packet_seq_no` to `100000` (`matched=1, modified=1`).
- **Delete:** `delete_one` removed `1` document (`remaining = 0`).

### 3 Live Queries & `explain("executionStats")` Results
| Query | Type | Measured Time | Explain Stats & Key Findings |
|---|---|---:|---|
| **Q1** | Aggregation Pipeline (`$match` non-dup + `$expr` temp breach -> `$group` -> `$sort`) | **49.74 ms** | `nReturned=12`, `docsExamined=50000`, `execMs=49` — Top breaches: Hub 1 Pharma (`155`), Hub 2 Pharma (`126`), Hub 2 Citrus (`122`). |
| **Q2** | Aggregation Pipeline (Ingestion quality breakdown + Top-5 hot reefers) | **71.51 ms** | `CLEAN=46,749`, `LATE=1,285`, `DUPLICATE=989`, `OUT_OF_ORDER=977` (~6.50% dirty); Top-5 reefers (`22, 35, 1, 7, 15`) all fall inside top 1% hot keys (`1..35`) with `1,483–1,503` docs each. |
| **Q3** | Geospatial `2dsphere` (`$nearSphere` <= 25 km of `KHI-HUB` + `door_open: true`) | **9.36 ms** | `nReturned=10`, `keysExamined=700`, `docsExamined=761`, `execMs=6`, `topStage=LIMIT` — Uses `idx_geo_location` instead of full scan. |

### Modeling Decisions & 5-Model Comparison
- **Embed vs. Reference (Query-First):** Sensor metrics (`temp_c`, `humidity_pct`, `door_open`), GeoJSON `location`, and variable `diagnostics` are **embedded** inside each telemetry document because they are written and queried together in a single read/write (`Q1`–`Q3`), avoiding cross-collection `$lookup` joins. Master metadata (`Customers`, `Shipments`) is **referenced** via `reefer_id`/`shipment_id` to prevent duplicating mutable customer records across 320,000+ logs.
- **Where Relational Beats NoSQL:** For **`OP1` (`sp_Reserve_Dock_Slot`)** and **`OP2` (`sp_Dispatch_Shipment_And_Manifest`)**, the relational model is strictly superior: multi-table ACID locking (`UPDLOCK, HOLDLOCK`), `CHECK` constraints, unique filtered slot indexes (`UX_DockRes_ActiveSlot`), and foreign keys prevent double-booking and overweight dispatch without fragile application-level compensation.

| Data Model | Ideal CRLP Workload | Strengths | Weaknesses for CRLP |
|---|---|---|---|
| **Relational** *(SQL Server / Postgres)* | `Hubs`, `Docks`, `Shipments`, `Manifests` | Multi-row ACID, FKs, complex joins, windowing | Rigid schema for varying IoT vendor payloads |
| **Document** *(MongoDB)* | `ColdChain_Telemetry_Logs` | Flexible nested JSON, `2dsphere` geo, fast burst ingest | Weak multi-document joins & multi-entity ACID |
| **Key-Value** *(e.g., Redis)* | Live unit status cache (`OP4`) | Sub-ms O(1) lookup by `Reefer_ID` | No ad-hoc range/group queries or durable FKs |
| **Column-Family** *(e.g., Cassandra)* | Massive multi-year IoT time-series | Masterless AP write scaling | No ad-hoc joins; query-first rigid partition keys |
| **Graph** *(e.g., Neo4j)* | Multi-hop cold-chain batch recall trace | Fast multi-hop traversals | Overkill for tabular billing & dock booking |

---

## 6.2 Modern Deployment Comparison & Peak-Load Cost Estimate

| Criterion | On-Premises (Self-Hosted) | Cloud IaaS (EC2 / VMs) | **Managed DBaaS (Selected)** *(Azure/AWS RDS Multi-AZ + MongoDB Atlas)* | Distributed SQL *(CockroachDB Dedicated)* |
|---|---|---|---|---|
| **Scalability** | Fixed hardware; slow procurement | Vertical + manual shard VMs | Elastic compute/IOPS scaling + read replicas | Automatic multi-region Raft sharding |
| **Availability** | Single DC risk unless self-built | 99.9% (manual failover scripts) | **99.95% Multi-AZ auto-failover** | **99.99% multi-region survival** |
| **Operational Effort** | Very High (OS, patching, backups) | High (DBA manages replication) | **Low** (automated backups, PITR, patching) | Low-Medium |
| **Cost (Baseline -> 3x Peak)** | High upfront CapEx | Medium | **Balanced OpEx + burst autoscale** | Highest (3+ multi-region compute nodes) |

### Recommended Production Architecture & Monthly USD Cost Estimate
**Recommendation:** **Managed DBaaS** — 3 Regional/Multi-AZ PostgreSQL instances (`KHI`, `LHR`, `ISB`) + Managed MongoDB Atlas M30 cluster for IoT telemetry + S3/Blob backup storage.

| Resource Component | Normal Monthly Load | 3x Pre-Eid / Export Peak (72-Hr Surge Scaling) | Notes |
|---|---:|---:|---|
| 3x Managed PostgreSQL Nodes (4 vCPU, 16 GB RAM, 200 GB GP3 SSD) | \$540 / mo | \$860 / mo *(scale LHR/KHI to 8 vCPU during 72h surge + IOPS burst)* | Primary OLTP + local hub reads |
| Managed MongoDB Atlas (M30 Replica Set, 3 nodes, 100 GB NVMe) | \$390 / mo | \$510 / mo *(auto-tier to M40 during 7,500 msg/s peak)* | Absorbs 3x IoT sensor bursts |
| Cross-Hub WAN Egress & Automated Backups / PITR (500 GB) | \$95 / mo | \$165 / mo | Localized pushdown keeps WAN < 60 KiB/query |
| **Total Estimated Monthly Cost** | **\$1,025 / mo** | **\$1,535 / mo (+49.8% for 3x peak)** | Avoids 3x permanent over-provisioning |