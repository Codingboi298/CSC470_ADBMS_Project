# Part 2.1: ER Diagram, Relational Schema & 3NF / BCNF Normalization Proof

**Project:** ColdRoute Logistics Pakistan (CRLP) — Group 9  
**Target RDBMS:** SQL Server (`CRLP_DB`)

---

## 1. Entity-Relationship Diagram (Mermaid)

```mermaid
erDiagram
    Hubs ||--o{ Loading_Docks : "contains"
    Hubs ||--o{ Reefer_Units : "homes"
    Hubs ||--o{ Customers : "serves primary"
    Hubs ||--o{ Shipments : "originates / receives"
    Customers ||--o{ Shipments : "books"
    Reefer_Units ||--o{ Shipments : "carries"
    Loading_Docks ||--o{ Dock_Reservations : "allocates slot"
    Shipments ||--o{ Dock_Reservations : "reserves"
    Shipments ||--o| Cargo_Manifests : "generates"
    Reefer_Units ||--o{ ColdChain_Telemetry_Logs : "emits"
    Shipments ||--o{ ColdChain_Telemetry_Logs : "monitored by"
    Hubs ||--o{ ColdChain_Telemetry_Logs : "nearest hub"
    Shipments ||--o{ Compliance_Breach_Alerts : "triggers"
    Reefer_Units ||--o{ Compliance_Breach_Alerts : "involved in"
    ColdChain_Telemetry_Logs ||--o{ Compliance_Breach_Alerts : "caused by"
    Dock_Reservations ||--o{ Dock_Audit_Log : "audited in"

    Hubs {
        int Hub_ID PK
        varchar Hub_Code UK
        nvarchar Hub_Name
        nvarchar City
        nvarchar Province
        varchar Region_Zone
        datetime2 Created_At
    }

    Loading_Docks {
        int Dock_ID PK
        int Hub_ID FK
        varchar Dock_Code
        decimal Temp_Zone_Min_C
        decimal Temp_Zone_Max_C
        decimal Max_Capacity_Kg
        varchar Dock_Status
    }

    Reefer_Units {
        int Reefer_ID PK
        varchar Unit_Code UK
        varchar Unit_Type
        int Home_Hub_ID FK
        decimal Min_Temp_Capability_C
        decimal Max_Temp_Capability_C
        decimal Payload_Capacity_Kg
        varchar Health_Status
        date Last_Calibration_Date
    }

    Customers {
        int Customer_ID PK
        nvarchar Company_Name
        varchar Customer_Tier
        int Primary_Hub_ID FK
        varchar Tax_NTN UK
        decimal Credit_Limit_PKR
        nvarchar Contact_Email
        datetime2 Created_At
    }

    Shipments {
        bigint Shipment_ID PK
        varchar Tracking_Number UK
        int Customer_ID FK
        int Origin_Hub_ID FK
        int Dest_Hub_ID FK
        int Reefer_ID FK
        varchar Cargo_Category
        decimal Req_Min_Temp_C
        decimal Req_Max_Temp_C
        decimal Cargo_Weight_Kg
        decimal Declared_Value_PKR
        decimal Freight_Fee_PKR
        datetime2 SLA_Deadline_UTC
        varchar Shipment_Status
        int Breach_Count
        datetime2 Created_At
        datetime2 Dispatched_At
        datetime2 Delivered_At
    }

    Dock_Reservations {
        bigint Reservation_ID PK
        int Dock_ID FK
        int Hub_ID FK
        bigint Shipment_ID FK
        datetime2 Slot_Start_UTC
        datetime2 Slot_End_UTC
        varchar Reservation_Status
        datetime2 Reserved_At
        rowversion Row_Ver
    }

    Cargo_Manifests {
        bigint Manifest_ID PK
        bigint Shipment_ID FK_UK
        varchar Customs_Code
        int Total_Packages
        decimal Gross_Weight_Kg
        decimal Billing_Amount_PKR
        varchar Payment_Status
        datetime2 Issued_At
    }

    ColdChain_Telemetry_Logs {
        bigint Telemetry_ID PK
        int Reefer_ID FK
        bigint Shipment_ID FK
        int Hub_ID FK
        datetime2 Recorded_At_UTC
        datetime2 Received_At_UTC
        decimal Temp_C
        decimal Humidity_Pct
        decimal Latitude
        decimal Longitude
        bit Door_Open
        int Packet_Seq_No
        bit Is_Duplicate_Flag
        nvarchar Sensor_Payload_JSON
    }

    Compliance_Breach_Alerts {
        bigint Alert_ID PK
        bigint Shipment_ID FK
        int Reefer_ID FK
        bigint Telemetry_ID FK
        int Hub_ID FK
        decimal Observed_Temp_C
        decimal Allowed_Min_Temp_C
        decimal Allowed_Max_Temp_C
        varchar Severity
        datetime2 Detected_At_UTC
        varchar Resolution_Status
    }

    Dock_Audit_Log {
        bigint Audit_ID PK
        bigint Reservation_ID
        int Dock_ID
        bigint Shipment_ID
        varchar Action_Type
        varchar Old_Status
        varchar New_Status
        nvarchar Changed_By
        datetime2 Changed_At_UTC
    }
```

---

## 2. Relational Schema Notation & Mapping to Part 1 Entities

| Part 1 Conceptual Entity | Normalized 3NF/BCNF Tables |
|---|---|
| `Hubs_And_Docks` | `Hubs` + `Loading_Docks` |
| `Reefer_Vehicles_Containers` | `Reefer_Units` |
| `Customers_And_Consignees` | `Customers` |
| `Shipments` | `Shipments` |
| `Dock_Reservations_And_Manifests` | `Dock_Reservations` + `Cargo_Manifests` + `Dock_Audit_Log` |
| `ColdChain_Telemetry_Logs` | `ColdChain_Telemetry_Logs` + `Compliance_Breach_Alerts` |

**Relational Notation (PK = bold underline, FK = italic):**
1. **Hubs**(**<u>Hub_ID</u>**, Hub_Code, Hub_Name, City, Province, Region_Zone, Created_At)
2. **Loading_Docks**(**<u>Dock_ID</u>**, *Hub_ID*, Dock_Code, Temp_Zone_Min_C, Temp_Zone_Max_C, Max_Capacity_Kg, Dock_Status)  
   *Alternate Keys:* `(Hub_ID, Dock_Code)`, `(Dock_ID, Hub_ID)`
3. **Reefer_Units**(**<u>Reefer_ID</u>**, Unit_Code, Unit_Type, *Home_Hub_ID*, Min_Temp_Capability_C, Max_Temp_Capability_C, Payload_Capacity_Kg, Health_Status, Last_Calibration_Date)
4. **Customers**(**<u>Customer_ID</u>**, Company_Name, Customer_Tier, *Primary_Hub_ID*, Tax_NTN, Credit_Limit_PKR, Contact_Email, Created_At)
5. **Shipments**(**<u>Shipment_ID</u>**, Tracking_Number, *Customer_ID*, *Origin_Hub_ID*, *Dest_Hub_ID*, *Reefer_ID*, Cargo_Category, Req_Min_Temp_C, Req_Max_Temp_C, Cargo_Weight_Kg, Declared_Value_PKR, Freight_Fee_PKR, SLA_Deadline_UTC, Shipment_Status, Breach_Count, Created_At, Dispatched_At, Delivered_At)
6. **Dock_Reservations**(**<u>Reservation_ID</u>**, *Dock_ID*, *Hub_ID*, *Shipment_ID*, Slot_Start_UTC, Slot_End_UTC, Reservation_Status, Reserved_At, Row_Ver)  
   *Composite FK:* `(Dock_ID, Hub_ID) -> Loading_Docks(Dock_ID, Hub_ID)`
7. **Cargo_Manifests**(**<u>Manifest_ID</u>**, *Shipment_ID* [UK], Customs_Code, Total_Packages, Gross_Weight_Kg, Billing_Amount_PKR, Payment_Status, Issued_At)
8. **ColdChain_Telemetry_Logs**(**<u>Telemetry_ID</u>**, *Reefer_ID*, *Shipment_ID*, *Hub_ID*, Recorded_At_UTC, Received_At_UTC, Temp_C, Humidity_Pct, Latitude, Longitude, Door_Open, Packet_Seq_No, Is_Duplicate_Flag, Sensor_Payload_JSON)
9. **Compliance_Breach_Alerts**(**<u>Alert_ID</u>**, *Shipment_ID*, *Reefer_ID*, *Telemetry_ID*, *Hub_ID*, Observed_Temp_C, Allowed_Min_Temp_C, Allowed_Max_Temp_C, Severity, Detected_At_UTC, Resolution_Status)
10. **Dock_Audit_Log**(**<u>Audit_ID</u>**, Reservation_ID, Dock_ID, Shipment_ID, Action_Type, Old_Status, New_Status, Changed_By, Changed_At_UTC)

---

## 3. 3NF / BCNF Normalization Proof

- **1NF (Atomic Values & Keyed Rows):** Every column holds atomic scalar values (e.g., `City`, `Province`, `Temp_Zone_Min_C`, `Temp_Zone_Max_C` are separated; no repeating arrays). Semi-structured vendor diagnostics in `ColdChain_Telemetry_Logs.Sensor_Payload_JSON` are strictly validated via `ISJSON(...) = 1` as optional supplementary metadata while all queryable attributes (`Temp_C`, `Humidity_Pct`, `Latitude`, `Longitude`, `Door_Open`) are atomic relational columns.
- **2NF (Elimination of Partial Dependencies):** All 10 tables use single-attribute surrogate primary keys (`Hub_ID`, `Dock_ID`, `Reefer_ID`, `Customer_ID`, `Shipment_ID`, `Reservation_ID`, `Manifest_ID`, `Telemetry_ID`, `Alert_ID`, `Audit_ID`). Therefore, no non-key attribute can depend on a proper subset of any primary key.
- **3NF & BCNF (Elimination of Transitive Dependencies & Non-Superkey Determinants):**
  - *Split 1 (`Hubs_And_Docks` -> `Hubs` + `Loading_Docks`):* In a combined table `(Dock_ID, Hub_ID, Hub_Code, Hub_Name, City, Province, Dock_Code, ...)`, `Hub_ID -> {Hub_Code, Hub_Name, City, Province, Region_Zone}` is a transitive dependency because `Hub_ID` is not a superkey of docks. Separating `Hubs` from `Loading_Docks` eliminates update anomalies (renaming a hub updates 1 row instead of 50+ dock rows), insertion anomalies (a new hub can be registered before its docks are built), and deletion anomalies (decommissioning a dock never deletes hub metadata).
  - *Split 2 (`Dock_Reservations_And_Manifests` -> `Dock_Reservations` + `Cargo_Manifests`):* A shipment can reserve multiple time-slotted docks (`Origin` + `Dest`), whereas a shipment has at most one legal `Cargo_Manifests` record (`Shipment_ID -> {Customs_Code, Total_Packages, Gross_Weight_Kg, Billing_Amount_PKR, Payment_Status}`). Keeping them together would duplicate manifest billing across every dock slot and violate BCNF. Splitting them ensures every determinant in every table is a candidate key.
  - *Split 3 (`Customers` vs `Shipments`):* Customer attributes (`Company_Name`, `Tax_NTN`, `Credit_Limit_PKR`) depend solely on `Customer_ID`, not `Shipment_ID`.
  - *BCNF Check:* Every non-trivial functional dependency `X -> Y` across all 10 tables has `X` as a primary key or `UNIQUE` candidate key (e.g., `Hub_Code`, `(Hub_ID, Dock_Code)`, `Unit_Code`, `Tax_NTN`, `Tracking_Number`, `Cargo_Manifests.Shipment_ID`), except for the two explicitly controlled denormalizations documented below.

---

## 4. Explicit Justification of Controlled Denormalizations

1. **`Dock_Reservations.Hub_ID` (Redundant Foreign Key Attribute)**
   - *Violation:* `Dock_ID -> Hub_ID` holds in `Loading_Docks`, so storing `Hub_ID` inside `Dock_Reservations` introduces a transitive dependency.
   - *Integrity Guard:* Protected by a composite foreign key `(Dock_ID, Hub_ID) REFERENCES Loading_Docks(Dock_ID, Hub_ID)` so `Dock_Reservations.Hub_ID` can never drift from its dock's actual hub.
   - *Performance & Distributed Justification:* Enables direct horizontal fragmentation by `Hub_ID` across the 3 regional sites (`KHI-HUB`, `LHR-HUB`, `ISB-HUB`) in Part 5 and single-table hub-availability filtering (`OP4`) without joining `Loading_Docks`.

2. **`Shipments.Breach_Count` (Materialized Aggregate Counter)**
   - *Violation:* Derived aggregate of `COUNT(*)` from `Compliance_Breach_Alerts` for a given `Shipment_ID`.
   - *Integrity Guard:* Maintained automatically and atomically inside trigger `trg_Telemetry_Breach_Audit` whenever new breach alerts are inserted.
   - *Performance Justification:* Allows live OLTP compliance verification (`OP5`) and high-risk shipment views to read `Breach_Count` in `O(1)` from the `Shipments` row instead of scanning 320,000+ rows in `ColdChain_Telemetry_Logs` or `Compliance_Breach_Alerts`.