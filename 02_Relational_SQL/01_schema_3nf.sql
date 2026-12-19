-- ============================================================================
-- CRLP (ColdRoute Logistics Pakistan) - Group 9 (Seed: 9)
-- Part 2.1: 3NF / BCNF Relational Schema (SQL Server)
-- Tables, Primary Keys, Foreign Keys, Unique, Check, and Default Constraints
-- ============================================================================

SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

IF DB_ID(N'CRLP_DB') IS NULL
BEGIN
    CREATE DATABASE CRLP_DB;
END
GO

USE CRLP_DB;
GO

-- Drop tables in reverse FK dependency order for clean reproducibility
DROP TABLE IF EXISTS dbo.Dock_Audit_Log;
DROP TABLE IF EXISTS dbo.Compliance_Breach_Alerts;
DROP TABLE IF EXISTS dbo.ColdChain_Telemetry_Logs;
DROP TABLE IF EXISTS dbo.Cargo_Manifests;
DROP TABLE IF EXISTS dbo.Dock_Reservations;
DROP TABLE IF EXISTS dbo.Shipments;
DROP TABLE IF EXISTS dbo.Customers;
DROP TABLE IF EXISTS dbo.Reefer_Units;
DROP TABLE IF EXISTS dbo.Loading_Docks;
DROP TABLE IF EXISTS dbo.Hubs;
GO

-- 1. Regional Logistics Hubs (3 Sites: KHI-HUB, LHR-HUB, ISB-HUB)
CREATE TABLE dbo.Hubs (
    Hub_ID       INT           NOT NULL,
    Hub_Code     VARCHAR(16)   NOT NULL,
    Hub_Name     NVARCHAR(100) NOT NULL,
    City         NVARCHAR(50)  NOT NULL,
    Province     NVARCHAR(50)  NOT NULL,
    Region_Zone  VARCHAR(20)   NOT NULL,
    Created_At   DATETIME2(3)  NOT NULL CONSTRAINT DF_Hubs_CreatedAt DEFAULT SYSUTCDATETIME(),
    CONSTRAINT PK_Hubs PRIMARY KEY CLUSTERED (Hub_ID),
    CONSTRAINT UQ_Hubs_Code UNIQUE (Hub_Code),
    CONSTRAINT CK_Hubs_RegionZone CHECK (Region_Zone IN ('SOUTH', 'CENTRAL', 'NORTH'))
);
GO

-- 2. Temperature-Controlled Loading Docks
CREATE TABLE dbo.Loading_Docks (
    Dock_ID          INT           IDENTITY(1,1) NOT NULL,
    Hub_ID           INT           NOT NULL,
    Dock_Code        VARCHAR(20)   NOT NULL,
    Temp_Zone_Min_C  DECIMAL(5,2)  NOT NULL,
    Temp_Zone_Max_C  DECIMAL(5,2)  NOT NULL,
    Max_Capacity_Kg  DECIMAL(10,2) NOT NULL,
    Dock_Status      VARCHAR(20)   NOT NULL CONSTRAINT DF_LoadingDocks_Status DEFAULT 'OPERATIONAL',
    CONSTRAINT PK_Loading_Docks PRIMARY KEY CLUSTERED (Dock_ID),
    CONSTRAINT FK_LoadingDocks_Hub FOREIGN KEY (Hub_ID) REFERENCES dbo.Hubs(Hub_ID),
    CONSTRAINT UQ_Loading_Docks_Code UNIQUE (Hub_ID, Dock_Code),
    CONSTRAINT UQ_Loading_Docks_DockHub UNIQUE (Dock_ID, Hub_ID),
    CONSTRAINT CK_Dock_TempRange CHECK (Temp_Zone_Min_C < Temp_Zone_Max_C),
    CONSTRAINT CK_Dock_MaxCapacity CHECK (Max_Capacity_Kg > 0),
    CONSTRAINT CK_Dock_Status CHECK (Dock_Status IN ('OPERATIONAL', 'MAINTENANCE', 'OFFLINE'))
);
GO

-- 3. Refrigerated Trucks and Smart Containers
CREATE TABLE dbo.Reefer_Units (
    Reefer_ID              INT           IDENTITY(1,1) NOT NULL,
    Unit_Code              VARCHAR(30)   NOT NULL,
    Unit_Type              VARCHAR(20)   NOT NULL,
    Home_Hub_ID            INT           NOT NULL,
    Min_Temp_Capability_C  DECIMAL(5,2)  NOT NULL,
    Max_Temp_Capability_C  DECIMAL(5,2)  NOT NULL,
    Payload_Capacity_Kg    DECIMAL(10,2) NOT NULL,
    Health_Status          VARCHAR(20)   NOT NULL CONSTRAINT DF_ReeferUnits_Health DEFAULT 'AVAILABLE',
    Last_Calibration_Date  DATE          NOT NULL,
    CONSTRAINT PK_Reefer_Units PRIMARY KEY CLUSTERED (Reefer_ID),
    CONSTRAINT FK_ReeferUnits_Hub FOREIGN KEY (Home_Hub_ID) REFERENCES dbo.Hubs(Hub_ID),
    CONSTRAINT UQ_ReeferUnits_Code UNIQUE (Unit_Code),
    CONSTRAINT CK_Reefer_UnitType CHECK (Unit_Type IN ('REEFER_TRUCK', 'REEFER_CONTAINER')),
    CONSTRAINT CK_Reefer_TempRange CHECK (Min_Temp_Capability_C < Max_Temp_Capability_C),
    CONSTRAINT CK_Reefer_Payload CHECK (Payload_Capacity_Kg > 0),
    CONSTRAINT CK_Reefer_Health CHECK (Health_Status IN ('AVAILABLE', 'IN_TRANSIT', 'MAINTENANCE', 'QUARANTINED'))
);
GO

-- 4. Customers and Consignees (Pharma, Agri Exporters, Retail)
CREATE TABLE dbo.Customers (
    Customer_ID       INT            IDENTITY(1,1) NOT NULL,
    Company_Name      NVARCHAR(120)  NOT NULL,
    Customer_Tier     VARCHAR(20)    NOT NULL,
    Primary_Hub_ID    INT            NOT NULL,
    Tax_NTN           VARCHAR(25)    NOT NULL,
    Credit_Limit_PKR  DECIMAL(14,2)  NOT NULL,
    Contact_Email     NVARCHAR(120)  NOT NULL,
    Created_At        DATETIME2(3)   NOT NULL CONSTRAINT DF_Customers_CreatedAt DEFAULT SYSUTCDATETIME(),
    CONSTRAINT PK_Customers PRIMARY KEY CLUSTERED (Customer_ID),
    CONSTRAINT FK_Customers_Hub FOREIGN KEY (Primary_Hub_ID) REFERENCES dbo.Hubs(Hub_ID),
    CONSTRAINT UQ_Customers_TaxNTN UNIQUE (Tax_NTN),
    CONSTRAINT CK_Customers_Tier CHECK (Customer_Tier IN ('PHARMA_CRITICAL', 'AGRI_EXPORT', 'RETAIL_CHAIN')),
    CONSTRAINT CK_Customers_Credit CHECK (Credit_Limit_PKR >= 0)
);
GO

-- 5. Shipments (Core OLTP Freight Contracts)
CREATE TABLE dbo.Shipments (
    Shipment_ID         BIGINT         IDENTITY(1,1) NOT NULL,
    Tracking_Number     VARCHAR(32)    NOT NULL,
    Customer_ID         INT            NOT NULL,
    Origin_Hub_ID       INT            NOT NULL,
    Dest_Hub_ID         INT            NOT NULL,
    Reefer_ID           INT            NULL,
    Cargo_Category      VARCHAR(20)    NOT NULL,
    Req_Min_Temp_C      DECIMAL(5,2)   NOT NULL,
    Req_Max_Temp_C      DECIMAL(5,2)   NOT NULL,
    Cargo_Weight_Kg     DECIMAL(10,2)  NOT NULL,
    Declared_Value_PKR  DECIMAL(14,2)  NOT NULL,
    Freight_Fee_PKR     DECIMAL(12,2)  NOT NULL,
    SLA_Deadline_UTC    DATETIME2(3)   NOT NULL,
    Shipment_Status     VARCHAR(20)    NOT NULL CONSTRAINT DF_Shipments_Status DEFAULT 'BOOKED',
    Breach_Count        INT            NOT NULL CONSTRAINT DF_Shipments_BreachCount DEFAULT 0,
    Created_At          DATETIME2(3)   NOT NULL CONSTRAINT DF_Shipments_CreatedAt DEFAULT SYSUTCDATETIME(),
    Dispatched_At       DATETIME2(3)   NULL,
    Delivered_At        DATETIME2(3)   NULL,
    CONSTRAINT PK_Shipments PRIMARY KEY CLUSTERED (Shipment_ID),
    CONSTRAINT UQ_Shipments_Tracking UNIQUE (Tracking_Number),
    CONSTRAINT FK_Shipments_Customer FOREIGN KEY (Customer_ID) REFERENCES dbo.Customers(Customer_ID),
    CONSTRAINT FK_Shipments_OriginHub FOREIGN KEY (Origin_Hub_ID) REFERENCES dbo.Hubs(Hub_ID),
    CONSTRAINT FK_Shipments_DestHub FOREIGN KEY (Dest_Hub_ID) REFERENCES dbo.Hubs(Hub_ID),
    CONSTRAINT FK_Shipments_Reefer FOREIGN KEY (Reefer_ID) REFERENCES dbo.Reefer_Units(Reefer_ID),
    CONSTRAINT CK_Shipments_Category CHECK (Cargo_Category IN ('VACCINE', 'PHARMA', 'CITRUS_MANGO', 'DAIRY_MEAT')),
    CONSTRAINT CK_Shipments_DiffHubs CHECK (Origin_Hub_ID <> Dest_Hub_ID),
    CONSTRAINT CK_Shipments_TempRange CHECK (Req_Min_Temp_C < Req_Max_Temp_C),
    CONSTRAINT CK_Shipments_Weight CHECK (Cargo_Weight_Kg > 0),
    CONSTRAINT CK_Shipments_Value CHECK (Declared_Value_PKR >= 0),
    CONSTRAINT CK_Shipments_Fee CHECK (Freight_Fee_PKR > 0),
    CONSTRAINT CK_Shipments_Status CHECK (Shipment_Status IN ('BOOKED', 'DISPATCHED', 'IN_TRANSIT', 'DELIVERED', 'BREACHED', 'CANCELLED')),
    CONSTRAINT CK_Shipments_BreachCount CHECK (Breach_Count >= 0)
);
GO

-- 6. Heavily Contended Dock Reservations
CREATE TABLE dbo.Dock_Reservations (
    Reservation_ID      BIGINT        IDENTITY(1,1) NOT NULL,
    Dock_ID             INT           NOT NULL,
    Hub_ID              INT           NOT NULL,
    Shipment_ID         BIGINT        NOT NULL,
    Slot_Start_UTC      DATETIME2(3)  NOT NULL,
    Slot_End_UTC        DATETIME2(3)  NOT NULL,
    Reservation_Status  VARCHAR(20)   NOT NULL CONSTRAINT DF_DockRes_Status DEFAULT 'CONFIRMED',
    Reserved_At         DATETIME2(3)  NOT NULL CONSTRAINT DF_DockRes_ReservedAt DEFAULT SYSUTCDATETIME(),
    Row_Ver             ROWVERSION    NOT NULL,
    CONSTRAINT PK_Dock_Reservations PRIMARY KEY CLUSTERED (Reservation_ID),
    CONSTRAINT FK_DockRes_DockHub FOREIGN KEY (Dock_ID, Hub_ID) REFERENCES dbo.Loading_Docks(Dock_ID, Hub_ID),
    CONSTRAINT FK_DockRes_Shipment FOREIGN KEY (Shipment_ID) REFERENCES dbo.Shipments(Shipment_ID),
    CONSTRAINT CK_DockRes_SlotTime CHECK (Slot_End_UTC > Slot_Start_UTC),
    CONSTRAINT CK_DockRes_Status CHECK (Reservation_Status IN ('CONFIRMED', 'CHECKED_IN', 'COMPLETED', 'CANCELLED'))
);
GO

-- Prevent exact-start double-bookings on active slots at the storage layer
CREATE UNIQUE INDEX UX_DockRes_ActiveSlot
    ON dbo.Dock_Reservations (Dock_ID, Slot_Start_UTC)
    WHERE Reservation_Status IN ('CONFIRMED', 'CHECKED_IN');
GO

-- 7. Cargo & Billing Manifests (1-to-1 with dispatched Shipments)
CREATE TABLE dbo.Cargo_Manifests (
    Manifest_ID         BIGINT         IDENTITY(1,1) NOT NULL,
    Shipment_ID         BIGINT         NOT NULL,
    Customs_Code        VARCHAR(30)    NOT NULL,
    Total_Packages      INT            NOT NULL,
    Gross_Weight_Kg     DECIMAL(10,2)  NOT NULL,
    Billing_Amount_PKR  DECIMAL(12,2)  NOT NULL,
    Payment_Status      VARCHAR(20)    NOT NULL CONSTRAINT DF_CargoManifests_Payment DEFAULT 'AUTHORIZED',
    Issued_At           DATETIME2(3)   NOT NULL CONSTRAINT DF_CargoManifests_IssuedAt DEFAULT SYSUTCDATETIME(),
    CONSTRAINT PK_Cargo_Manifests PRIMARY KEY CLUSTERED (Manifest_ID),
    CONSTRAINT UQ_CargoManifests_Shipment UNIQUE (Shipment_ID),
    CONSTRAINT FK_CargoManifests_Shipment FOREIGN KEY (Shipment_ID) REFERENCES dbo.Shipments(Shipment_ID),
    CONSTRAINT CK_CargoManifests_Packages CHECK (Total_Packages > 0),
    CONSTRAINT CK_CargoManifests_Weight CHECK (Gross_Weight_Kg > 0),
    CONSTRAINT CK_CargoManifests_Amount CHECK (Billing_Amount_PKR > 0),
    CONSTRAINT CK_CargoManifests_PayStatus CHECK (Payment_Status IN ('PENDING', 'AUTHORIZED', 'SETTLED', 'REFUNDED'))
);
GO

-- 8. Cold-Chain IoT Telemetry Logs (Largest Table: 320,000+ rows in Part 3)
CREATE TABLE dbo.ColdChain_Telemetry_Logs (
    Telemetry_ID         BIGINT         IDENTITY(1,1) NOT NULL,
    Reefer_ID            INT            NOT NULL,
    Shipment_ID          BIGINT         NULL,
    Hub_ID               INT            NOT NULL,
    Recorded_At_UTC      DATETIME2(3)   NOT NULL,
    Received_At_UTC      DATETIME2(3)   NOT NULL,
    Temp_C               DECIMAL(5,2)   NOT NULL,
    Humidity_Pct         DECIMAL(5,2)   NOT NULL,
    Latitude             DECIMAL(9,6)   NOT NULL,
    Longitude            DECIMAL(9,6)   NOT NULL,
    Door_Open            BIT            NOT NULL CONSTRAINT DF_Telemetry_DoorOpen DEFAULT 0,
    Packet_Seq_No        INT            NOT NULL,
    Is_Duplicate_Flag    BIT            NOT NULL CONSTRAINT DF_Telemetry_DupFlag DEFAULT 0,
    Sensor_Payload_JSON  NVARCHAR(MAX)  NULL,
    CONSTRAINT PK_ColdChain_Telemetry_Logs PRIMARY KEY CLUSTERED (Telemetry_ID),
    CONSTRAINT FK_Telemetry_Reefer FOREIGN KEY (Reefer_ID) REFERENCES dbo.Reefer_Units(Reefer_ID),
    CONSTRAINT FK_Telemetry_Shipment FOREIGN KEY (Shipment_ID) REFERENCES dbo.Shipments(Shipment_ID),
    CONSTRAINT FK_Telemetry_Hub FOREIGN KEY (Hub_ID) REFERENCES dbo.Hubs(Hub_ID),
    CONSTRAINT CK_Telemetry_Humidity CHECK (Humidity_Pct BETWEEN 0 AND 100),
    CONSTRAINT CK_Telemetry_ValidJSON CHECK (Sensor_Payload_JSON IS NULL OR ISJSON(Sensor_Payload_JSON) = 1)
);
GO

-- 9. Immutable Compliance Breach Alerts
CREATE TABLE dbo.Compliance_Breach_Alerts (
    Alert_ID            BIGINT        IDENTITY(1,1) NOT NULL,
    Shipment_ID         BIGINT        NOT NULL,
    Reefer_ID           INT           NOT NULL,
    Telemetry_ID        BIGINT        NULL,
    Hub_ID              INT           NOT NULL,
    Observed_Temp_C     DECIMAL(5,2)  NOT NULL,
    Allowed_Min_Temp_C  DECIMAL(5,2)  NOT NULL,
    Allowed_Max_Temp_C  DECIMAL(5,2)  NOT NULL,
    Severity            VARCHAR(16)   NOT NULL,
    Detected_At_UTC     DATETIME2(3)  NOT NULL CONSTRAINT DF_BreachAlerts_DetectedAt DEFAULT SYSUTCDATETIME(),
    Resolution_Status   VARCHAR(20)   NOT NULL CONSTRAINT DF_BreachAlerts_ResStatus DEFAULT 'OPEN',
    CONSTRAINT PK_Compliance_Breach_Alerts PRIMARY KEY CLUSTERED (Alert_ID),
    CONSTRAINT FK_Alerts_Shipment FOREIGN KEY (Shipment_ID) REFERENCES dbo.Shipments(Shipment_ID),
    CONSTRAINT FK_Alerts_Reefer FOREIGN KEY (Reefer_ID) REFERENCES dbo.Reefer_Units(Reefer_ID),
    CONSTRAINT FK_Alerts_Telemetry FOREIGN KEY (Telemetry_ID) REFERENCES dbo.ColdChain_Telemetry_Logs(Telemetry_ID),
    CONSTRAINT FK_Alerts_Hub FOREIGN KEY (Hub_ID) REFERENCES dbo.Hubs(Hub_ID),
    CONSTRAINT CK_Alerts_Severity CHECK (Severity IN ('WARNING', 'CRITICAL')),
    CONSTRAINT CK_Alerts_ResStatus CHECK (Resolution_Status IN ('OPEN', 'ACKNOWLEDGED', 'QUARANTINED', 'RESOLVED'))
);
GO

-- 10. Dock Reservation Audit Trail
CREATE TABLE dbo.Dock_Audit_Log (
    Audit_ID        BIGINT         IDENTITY(1,1) NOT NULL,
    Reservation_ID  BIGINT         NOT NULL,
    Dock_ID         INT            NOT NULL,
    Shipment_ID     BIGINT         NOT NULL,
    Action_Type     VARCHAR(25)    NOT NULL,
    Old_Status      VARCHAR(20)    NULL,
    New_Status      VARCHAR(20)    NULL,
    Changed_By      NVARCHAR(128)  NOT NULL CONSTRAINT DF_DockAudit_ChangedBy DEFAULT SUSER_SNAME(),
    Changed_At_UTC  DATETIME2(3)   NOT NULL CONSTRAINT DF_DockAudit_ChangedAt DEFAULT SYSUTCDATETIME(),
    CONSTRAINT PK_Dock_Audit_Log PRIMARY KEY CLUSTERED (Audit_ID),
    CONSTRAINT CK_DockAudit_Action CHECK (Action_Type IN ('INSERT', 'STATUS_CHANGE', 'CANCELLED'))
);
GO
PRINT 'CRLP_DB 3NF/BCNF schema created successfully (10 tables).';
GO