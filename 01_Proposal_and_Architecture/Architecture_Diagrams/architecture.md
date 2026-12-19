# ColdRoute Logistics Pakistan (CRLP) — Architecture Diagrams

## 1. Internal DBMS & 3-Site Deployment Diagram (ASCII)

```text
====================================================================================================
                        COLDROUTE LOGISTICS PAKISTAN (CRLP) — SYSTEM ARCHITECTURE
====================================================================================================

[ CLIENT & EDGE LAYER ]
  |-- Hub Dispatch Terminals (Web/API)  --> OLTP Bookings & Manifests (Strong Consistency / CP)
  +-- Reefer Truck IoT Gateways (4G/5G) --> Telemetry Batches (2,500 msg/s, 6% Late/Dup Packets)

                                              |
          +-----------------------------------+-----------------------------------+
          v                                                                       v
+---------------------------------------------------+   +------------------------------------------+
|     INTERNAL DBMS ENGINE (SQL Server / Postgres)  |   |      POLYGLOT NOSQL LAYER (MongoDB)      |
|  +---------------------------------------------+  |   |  * Document Store: ColdChain_Telemetry   |
|  | Query Processor: Parser -> Heuristic Rewrite|  |   |  * Schema-flexible sensor JSON payloads  |
|  | -> Cost-Based Optimizer (Stats & Histograms)|  |   |  * Idempotent upsert on (UnitID, TS)     |
|  +----------------------+----------------------+  |   +--------------------+---------------------+
|                         v                         |                        | (Async Breach Alert)
|  +----------------------+----------------------+  |                        v
|  | Transaction & Lock Manager: Strict 2PL/MVCC,|  |   +------------------------------------------+
|  | Deadlock Detector (Wait-For Graph), Isolation|  |   |  CROSS-SYSTEM SYNC WORKER (Python)       |
|  +----------------------+----------------------+  |   |  Pushes verified temp breaches -> SQL    |
|                         v                         |   +------------------------------------------+
|  +---------------------------------------------+  |
|  | Buffer Pool & Storage Manager: B+ Tree /    |  |
|  | Hash Partitions, Dirty Pages, WAL Log Buffer|  |
|  +---------------------------------------------+  |
+---------------------------------------------------+
                                              |
                         +--------------------+--------------------+
                         v                    v                    v
+---------------------------------+ +---------------------------------+ +---------------------------------+
|   SITE 1: KARACHI PORT HUB      | |   SITE 2: LAHORE M-2 HUB        | |   SITE 3: ISLAMABAD NORTH HUB   |
|         (Node 1 - KHI)          | |         (Node 2 - LHR)          | |         (Node 3 - ISB)          |
| * Primary Fragment: Hub_ID = 1  | | * Primary Fragment: Hub_ID = 2  | | * Primary Fragment: Hub_ID = 3  |
| * Local Docks & Port Customs    | | * Central Cross-Dock & M-2 Fleet| | * Northern Transit & Cold Store |
| * Async Replica of LHR & ISB    | | * Async Replica of KHI & ISB    | | * Async Replica of KHI & LHR    |
+---------------------------------+ +---------------------------------+ +---------------------------------+
         ^                                    ^                                    ^
         +-------------- WAN Link (35-60 ms RTT, Quorum / Async Replication) ------+
```

---

## 2. System & Deployment Topology (Mermaid)

```mermaid
flowchart TB
    subgraph Clients["Client and Edge Layer"]
        Dispatch["Hub Dispatch Terminals (OLTP Bookings - CP)"]
        IoT["Reefer Truck IoT Gateways (2500 msg/s - AP)"]
    end

    subgraph DBMS["Internal DBMS Engine (SQL Server / Distributed PostgreSQL)"]
        QP["Query Processor (Parser, Heuristic Rewrite, Cost-Based Optimizer)"]
        TX["Transaction and Lock Manager (Strict 2PL/MVCC, Deadlock Detector)"]
        SM["Buffer Pool and Storage Manager (B+ Tree, Partitions, WAL)"]
        QP --> TX --> SM
    end

    subgraph NoSQL["Polyglot NoSQL and Sync Layer"]
        Mongo["MongoDB Document Store (ColdChain_Telemetry JSON)"]
        Sync["Python Async Breach-Alert Worker (Verified Breaches Only)"]
        Mongo --> Sync
    end

    subgraph Cluster["3-Site Distributed Deployment (WAN 35-60 ms RTT)"]
        KHI["Site 1: KHI-HUB (Primary Hub_ID=1, Async Replicas LHR/ISB)"]
        LHR["Site 2: LHR-HUB (Primary Hub_ID=2, Async Replicas KHI/ISB)"]
        ISB["Site 3: ISB-HUB (Primary Hub_ID=3, Async Replicas KHI/LHR)"]
        KHI <-->|"Streaming / Logical Replication"| LHR
        LHR <-->|"Streaming / Logical Replication"| ISB
        KHI <-->|"Streaming / Logical Replication"| ISB
    end

    Dispatch --> QP
    IoT --> Mongo
    Sync -->|"Verified Temperature Breaches"| TX
    SM --> KHI
    SM --> LHR
    SM --> ISB
```

---

## 3. Component Responsibilities Mapping

| Component | Subsystem / Technology | Assignment Tasks Supported |
|---|---|---|
| Query Processor | SQL Server Optimizer & PostgreSQL Planner | Part 3.2–3.4 (baseline plans, heuristic rewrites, stale vs. updated stats, optimizations) |
| Storage & Buffer Manager | B+ Tree Indexes, Hash Partitions, WAL Buffer | Part 3.5–3.6 (index height/fan-out, write amplification) & Part 4.5 (crash recovery & WAL) |
| Transaction & Lock Manager | Strict 2PL / MVCC / Wait-For Graph | Part 4.1–4.4 (ACID savepoints, schedules, isolation anomalies, deadlocks) |
| 3-Site Fragmented Cluster | 3-Node Distributed PostgreSQL (Docker) | Part 5.1–5.6 (fragments, N/R/W lag, distributed joins, 2PC/failure, partition & failover) |
| Document Telemetry Layer | MongoDB + Python Sync Worker | Part 6.1 (NoSQL CRUD, aggregation, model comparison) & Part 7.1 (end-to-end flow) |