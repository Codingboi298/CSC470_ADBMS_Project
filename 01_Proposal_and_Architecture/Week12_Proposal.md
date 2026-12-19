# CSC 470: Advanced Databases — Case Study Proposal (Group 9)

- **Course:** CSC 470 Advanced Databases (BSCS 7th A, B) — Department of Computer Science, Bahria University, Lahore Campus
- **Group / Random Seed:** Group `9` (Dataset Seed = `9`)
- **Project Title:** Distributed Smart Freight & Cold-Chain Fleet Logistics Architecture (**ColdRoute Logistics Pakistan — CRLP**)
- **Technology Stack (3-System Polyglot Limit):** SQL Server (SSMS 22 — Relational Core), Distributed PostgreSQL (3-Node Docker Cluster), MongoDB (IoT Telemetry Document Store), plus Python (Seed-9 Data Generator, Benchmarks & Sync Worker)

---

## 1. Organization & Business Context
**ColdRoute Logistics Pakistan (CRLP)** operates an inter-city refrigerated freight network transporting temperature-sensitive pharmaceuticals, vaccines, and perishable agricultural exports across Pakistan. The system coordinates high-contention refrigerated warehouse dock bookings, reefer container dispatch, customer billing, and continuous IoT cold-chain compliance monitoring across three geographically separated logistics hubs. Issuing an already-allocated dock slot or dispatching a temperature-breached shipment causes costly cargo spoilage, regulatory penalties, or double-billing.

---

## 2. Core Entities & Expected Data Volumes (Total: 550,000 Rows | Seed: 9)
| # | Entity | Expected Rows | Role & Notes |
|---|---|---|---|
| 1 | `Hubs_And_Docks` | 450 | 3 regional hubs and 150 temperature-controlled loading docks |
| 2 | `Reefer_Vehicles_Containers` | 3,500 | Refrigerated trucks and IoT-equipped smart containers |
| 3 | `Customers_And_Consignees` | 12,000 | Pharmaceutical distributors, exporters, and retail chains |
| 4 | `Shipments` | 110,000 | Active and historical freight contracts, cargo types, temperature thresholds, and SLA deadlines |
| 5 | `Dock_Reservations_And_Manifests` | 104,050 | Time-slotted dock bookings and cargo manifests (**heavily contended entity**) |
| 6 | `ColdChain_Telemetry_Logs` | **320,000** *(largest table)* | Semi-structured GPS, temperature, humidity, and door-sensor readings; includes **~40% skew** on the top 1% busiest port/M-2 containers and **~6% late, duplicate, or out-of-order packets** |

---

## 3. Distributed Sites / Regions (3 Sites)
1. **Site 1 — Karachi Port Hub (`KHI-HUB`):** Maritime import/export cold storage, customs clearance, and origin dispatch.
2. **Site 2 — Lahore Dry Port & M-2 Hub (`LHR-HUB`):** Central distribution center, cross-docking, and heavy transit corridor.
3. **Site 3 — Islamabad / Peshawar Northern Hub (`ISB-HUB`):** Regional distribution and northern border freight clearance.

---

## 4. Key Business Operations (6 Core Operations)
1. **Reserve Cold-Storage Dock Slot (`OP1`):** Atomically lock an available temperature-zoned dock slot for an incoming shipment (high contention; wrong data causes double-booking and cargo spoilage).
2. **Dispatch Shipment & Assign Reefer (`OP2`):** Validate container health, assign vehicle, and issue financial manifest in a single ACID transaction.
3. **Ingest IoT Cold-Chain Telemetry (`OP3`):** High-frequency ingestion of truck GPS/temperature JSON payloads, handling late and duplicate packets idempotently.
4. **Trigger Temperature Breach Alert (`OP4`):** Detect out-of-range temperature readings and log immutable compliance alerts for pharmaceutical audits.
5. **Cross-Hub Transit & Customs Query (`OP5`):** Join shipment manifests, container telemetry, and hub schedules across all 3 regions.
6. **Regional Spoilage & SLA Analytics (`OP6`):** Aggregate breach rates, dock utilization, and delivery performance across hubs.

---

## 5. Peak-Load Scenario
**Pre-Eid & Citrus/Mango Export Surge (72-Hour Window):** Simultaneous maritime customs clearances at `KHI-HUB` and retail restocking at `LHR-HUB` drive a **3x traffic spike**, creating intense concurrent lock contention and deadlock pressure on refrigerated dock slots alongside bursty 2,500 msg/sec IoT sensor traffic.

---

## 6. Conflicting Requirements (Ranked by Priority)
1. **Priority 1 — Strong Consistency vs. High Availability:** Dock reservations and financial manifests require strict linearizable/ACID consistency (**CP**) to prevent double-booking, whereas local hub availability browsing and IoT sensor ingestion must remain available (**AP**) during inter-hub network partitions.
2. **Priority 2 — Write Throughput vs. Read Speed:** High-velocity IoT telemetry writes (2,500 msg/sec) suffer from index write-amplification, conflicting with low-latency compliance and SLA analytical queries.
3. **Priority 3 — Data Locality & Residency vs. Cross-Site Replication Cost:** Keeping provincial pharmaceutical/customs records local reduces latency and satisfies regional audit rules, conflicting with synchronous cross-region replication latency and infrastructure cost.

---

## 7. Section 3 Approval Criteria Checklist
- **Distributed across 3+ sites:** Yes (`KHI-HUB`, `LHR-HUB`, `ISB-HUB`).
- **Mixes transactions, analytics, and semi-structured data:** Yes (OLTP bookings/manifests, OLAP spoilage/SLA dashboards, semi-structured IoT JSON telemetry).
- **Heavily contended entity:** Yes (`Dock_Reservations_And_Manifests` and refrigerated dock slots, plus top 1% hot containers).
- **Costly wrong data:** Yes (double-booked cold docks, spoiled vaccines/produce, double-billed manifests).
- **Continuous data growth:** Yes (24/7 IoT sensor telemetry and ongoing inter-city shipments).