# Part 1: Case Study, Requirements & Architecture

**Organization:** ColdRoute Logistics Pakistan (CRLP)
**Group / Random Seed:** Group `9` (Dataset Seed = `9`)
**Technology Stack:** SQL Server (SSMS 22 — Relational Core), Distributed PostgreSQL (3-Node Docker Cluster), MongoDB (IoT Telemetry Document Store), Python (Data Generator, Benchmarks & Async Sync Worker)

---

## 1.1 Case Study Definition & Workload Table

### Organization & Business Context
**ColdRoute Logistics Pakistan (CRLP)** is an inter-city smart freight and refrigerated cold-chain logistics operator transporting temperature-sensitive pharmaceuticals, vaccines, and perishable agricultural exports across Pakistan. The platform manages high-contention warehouse dock reservations, refrigerated container dispatch, customer billing, and continuous IoT cold-chain telemetry across three hubs.

### Distributed Sites / Regions (3 Sites)
- **Site 1 — Karachi Port Hub (`KHI-HUB`):** Maritime import/export cold storage, customs clearance, and origin dispatch.
- **Site 2 — Lahore Dry Port & M-2 Hub (`LHR-HUB`):** Central distribution center, cross-docking, and heavy transit corridor.
- **Site 3 — Islamabad / Peshawar Northern Hub (`ISB-HUB`):** Regional distribution and northern border freight clearance.

### Core Entities & Expected Data Volumes (Total = 550,000 Rows | Largest Table = 320,000 Rows)
1. **`Hubs_And_Docks` (450 rows):** 3 regional hubs and 150 temperature-controlled loading docks.
2. **`Reefer_Vehicles_Containers` (3,500 rows):** Refrigerated trucks and IoT-equipped smart containers.
3. **`Customers_And_Consignees` (12,000 rows):** Pharmaceutical companies, exporters, and supermarket chains.
4. **`Shipments` (110,000 rows):** Active and historical freight contracts, temperature thresholds, and SLA deadlines.
5. **`Dock_Reservations_And_Manifests` (104,050 rows):** Time-slotted dock bookings and cargo manifests (heavily contended entity).
6. **`ColdChain_Telemetry_Logs` (320,000 rows — largest table):** Semi-structured GPS, temperature, humidity, and door-sensor readings; includes **~40% skew** on the top 1% busiest port/M-2 containers and **~6% late, duplicate, or out-of-order packets**.

### Peak-Load Scenario
**Pre-Eid & Citrus/Mango Export Surge (72-Hour Window):** Port customs releases batch shipments simultaneously while domestic retail demand spikes **3x**, causing severe lock contention on refrigerated dock slots at `KHI-HUB` and `LHR-HUB` alongside high-frequency sensor bursts from highway transit corridors.

### Workload Table (8 Core Operations)
| # | Operation Name | Type | Peak Frequency | Latency Target | Consistency Need | Data Volume / Scope |
|---|---|---|---|---|---|---|
| `OP1` | Reserve Cold-Storage Dock Slot (Contended) | Write (OLTP) | 120 req/sec | < 80 ms | Strong (ACID / Linearizable) | 1 dock row + 1 reservation row |
| `OP2` | Dispatch Shipment & Lock Reefer Container | Write (OLTP) | 90 req/sec | < 100 ms | Strong (ACID) | 3 tables (`Shipments`, `Reefer`, `Manifest`) |
| `OP3` | Ingest IoT Cold-Chain Telemetry Batch (5%+ messy) | Write (Stream) | 2,500 msg/sec | < 50 ms (ack) | Eventual / Idempotent | 10–50 sensor JSON packets/batch |
| `OP4` | Check Local Hub Dock Availability | Read (OLTP) | 400 req/sec | < 30 ms | Bounded Staleness (< 2s) | ~50 dock slots per hub |
| `OP5` | Verify Cold-Chain Compliance on Delivery | Read (OLTP) | 80 req/sec | < 150 ms | Strong / Read-Your-Writes | ~300 telemetry logs per shipment |
| `OP6` | Trigger Critical Temperature Breach Alert | Read + Write | 45 req/sec | < 200 ms | Strong (Audit Log) | 1 telemetry trigger + 1 alert row |
| `OP7` | Cross-Hub Transit & Customs Join Query | Read (Distributed) | 30 req/sec | < 500 ms | Snapshot / Repeatable Read | ~5,000 joined rows across 3 hubs |
| `OP8` | Regional Spoilage & SLA Analytics Dashboard | Read (OLAP) | 5 req/min | < 3,000 ms | Eventual (5-min lag OK) | 320,000+ telemetry & shipment rows |

---

## 1.2 Requirements & Explicit Conflicts (Ranked by Priority)

### Priority 1 — Zero Double-Booking & Cargo Integrity (Strong Consistency vs. High Availability)
- **Conflict:** During a network partition between `KHI-HUB` and `LHR-HUB`, accepting dock bookings locally risks double-booking the same dock or container, whereas blocking all cross-hub writes reduces system availability.
- **Resolution:** Enforce **CP (Strong Consistency)** for dock/container reservations and financial manifests (reject cross-site bookings if the coordinator/quorum is unreachable), while keeping local hub availability browsing and IoT telemetry ingestion **AP (Available)**.

### Priority 2 — High-Speed IoT Ingestion vs. Fast Analytical Queries (Write Throughput vs. Read Speed)
- **Conflict:** Adding composite indexes to `ColdChain_Telemetry_Logs` accelerates compliance and spoilage queries (`OP5`, `OP8`), but severely degrades 2,500 msg/sec burst ingestion (`OP3`) due to index write-amplification.
- **Resolution:** Keep indexes minimal on the hot telemetry ingestion store, offload heavy historical analytics to partitioned tables and materialized views, and absorb burst streams asynchronously.

### Priority 3 — Hub Data Locality vs. Disaster Recovery (Data Location vs. Replication Latency & Cost)
- **Conflict:** Keeping each hub's operational rows local yields < 30 ms local latency and satisfies provincial pharmaceutical/customs audit residency rules, whereas synchronous cross-country replication adds ~35–60 ms network RTT to every write and increases infrastructure cost.
- **Resolution:** Horizontally fragment operational tables by `Hub_ID` so local transactions execute locally, use synchronous replication only within a hub's local replica pair, and use asynchronous cross-hub replication for national visibility.

---

## 1.3 Candidate Distributed Database Comparison (Weighted Criteria)

To select the distributed database layer for CRLP, we evaluated three candidates against seven weighted architectural criteria:

| Criterion | Weight | Candidate A: Distributed PostgreSQL (Partitioning & Streaming/Logical Replication) | Candidate B: CockroachDB (Distributed SQL) | Candidate C: Apache Cassandra (Wide-Column NoSQL) |
|---|---|---|---|---|
| 1. Consistency & ACID Support | 25% | **5/5** — Full ACID, strict 2PL/MVCC, synchronous & async replication modes | **5/5** — Serializable ACID via Raft consensus across nodes | **2/5** — Tunable eventual consistency; lacks multi-row ACID transactions |
| 2. Availability & Fault Tolerance | 15% | **4/5** — Primary-replica failover & multi-site read replicas | **5/5** — Automatic Raft leader election & multi-region survivability | **5/5** — Masterless ring; zero single point of failure |
| 3. Latency (Local Hub Writes/Reads) | 15% | **5/5** — Sub-10 ms local hub execution via horizontal sharding by `Hub_ID` | **3/5** — Cross-node Raft RTT adds ~20–45 ms on distributed writes | **5/5** — Ultra-fast local coordinator writes |
| 4. Scalability (Telemetry & Growth) | 15% | **4/5** — Scales cleanly via range/hash partitioning + read replicas | **5/5** — Seamless horizontal auto-rebalancing | **5/5** — Linear write scaling for 2,500+ msg/sec sensor streams |
| 5. Operational Effort (Local Cluster) | 10% | **5/5** — Lightweight Docker footprint (~300 MB/node); familiar SQL tooling | **3/5** — Heavy RAM/CPU overhead (~1.5+ GB/node) for 3 local nodes | **3/5** — JVM heap tuning and `nodetool` complexity on 8 GB RAM |
| 6. Cost Efficiency | 10% | **5/5** — 100% open-source, zero licensing cost | **4/5** — Free core, enterprise features gated | **5/5** — Open-source, though higher node count needed for quorum |
| 7. Fit to Mixed OLTP + Analytical Workload | 10% | **5/5** — Native complex joins, window functions, materialized views, FDW | **4/5** — Strong SQL, weaker heavy analytical windowing | **2/5** — No native joins or ad-hoc aggregations; query-first only |
| **Weighted Total Score** | **100%** | **4.70 / 5.00 (Selected)** | **4.30 / 5.00** | **3.75 / 5.00 (Rejected)** |

### Selected Choice & What We Give Up
- **Selected:** **Distributed PostgreSQL (3-node cluster with horizontal fragmentation and streaming/logical replication)** alongside our SQL Server OLTP core and MongoDB for semi-structured sensor streams.
- **What We Give Up:** Unlike CockroachDB's automatic multi-master Raft consensus and rebalancing, primary-replica fragmentation requires explicit shard-key routing (`Hub_ID`) and manual or scripted failover promotion during a primary hub outage.

### Rejected Alternative
- **Rejected — Apache Cassandra:** Rejected as the distributed transactional layer because CRLP's core business operations (`OP1` dock reservations and `OP2` reefer container dispatch) require strict multi-row ACID transactions, foreign keys, and complex cross-hub joins (`OP7`)—all of which Cassandra sacrifices for AP write speed.

---

## 1.4 Polyglot Data Models & CAP / BASE Placement

CRLP uses a **3-system polyglot architecture** (within the assignment's <= 3 systems cap), assigning each data domain to the model that matches its access pattern:

| Data Domain | Entities | Chosen Data Model | Storage System | CAP / BASE Classification & Justification |
|---|---|---|---|---|
| 1. Core Transactional & Billing | `Hubs_And_Docks`, `Reefer_Vehicles_Containers`, `Customers_And_Consignees`, `Shipments`, `Dock_Reservations_And_Manifests` | Relational (3NF/BCNF) | SQL Server (OLTP Core) & Distributed PostgreSQL (3 Hub Nodes) | **CP (ACID):** Prevents double-booking docks or containers during network partitions; rejects conflicting writes rather than risking spoiled cargo or double-billing. |
| 2. IoT Cold-Chain Telemetry & Alerts | `ColdChain_Telemetry_Logs` (GPS, temp, humidity, door-open JSON payloads) | Document (Semi-Structured) | MongoDB | **AP / BASE:** High-throughput sensor bursts (2,500 msg/sec) remain available even if a truck loses cellular connectivity, using idempotent `(Container_ID, Timestamp)` keys to absorb ~6% late/duplicate packets. |
| 3. Regional SLA & Spoilage Summaries | Aggregated hub utilization, temperature breach trends | Relational / Materialized Views (Warehouse Layer) | SQL Server (Indexed Views) | **CP (ACID):** SQL Server updates an indexed view inside the same transaction as the base table, so summaries are never stale. `OP8` would tolerate a 5-minute lag, but reading a few pre-aggregated rows keeps its scans away from live `OP1` dock bookings. The cost is extra work on every telemetry insert. |

### Sync Cost Justification
Transactional shipment and dock states stay strictly in SQL. MongoDB ingests raw sensor streams independently and pushes only verified temperature-breach events (`OP6`) back to SQL via an asynchronous Python alert worker—keeping cross-system synchronization traffic low. In the Seed-9 dataset, breach alerts are **2.46%** of telemetry volume (7,871 of 320,000 readings).

---

## 1.5 Internal DBMS & 3-Site Deployment Architecture

CRLP relies on both internal DBMS subsystems and a 3-site distributed deployment:
1. **Query Processor:** Parses SQL, applies heuristic algebraic rewrites (predicate/projection pushdown), and selects join orders/access paths via the cost-based optimizer using table statistics and histograms (tested in Part 3).
2. **Transaction & Lock Manager:** Enforces strict 2PL/MVCC, isolation levels, wait-for graph deadlock detection, and distributed commit behavior (tested in Parts 4 and 5).
3. **Buffer Pool & Storage Manager:** Manages B+ Tree and hash-partitioned pages, dirty-page flushing, and Write-Ahead Logging (WAL) for durability and crash recovery (tested in Parts 3 and 4).
4. **3-Site Deployment (`KHI-HUB`, `LHR-HUB`, `ISB-HUB`):** Operational data is horizontally fragmented by `Hub_ID` across the 3 nodes connected over a simulated 35–60 ms WAN link, paired with MongoDB and the async cross-system breach-alert worker.

See the full ASCII and Mermaid architecture diagrams in [architecture.md](Architecture_Diagrams/architecture.md).