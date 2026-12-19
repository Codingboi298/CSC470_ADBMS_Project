-- ============================================================================
-- CRLP (ColdRoute Logistics Pakistan) - Group 9 (Seed: 9)
-- Part 3.4: Optimized Queries (O1-O5)
-- Each query uses >= 2 optimizations (covering/filtered B+ Tree index +
-- non-index technique: CTE pre-filter, Indexed/Materialized View, Decoupled
-- Group-Avg CTE Rewrite, Aggregation Pushdown, SARGable Range Rewrite).
-- ============================================================================

SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET ARITHABORT ON;
SET NUMERIC_ROUNDABORT OFF;
GO

USE CRLP_DB;
GO

-- 1. Persisted computed columns to support Materialized View on Telemetry
IF COL_LENGTH('dbo.ColdChain_Telemetry_Logs', 'Rec_Year') IS NULL
BEGIN
    ALTER TABLE dbo.ColdChain_Telemetry_Logs
        ADD Rec_Year  AS YEAR(Recorded_At_UTC) PERSISTED,
            Rec_Month AS MONTH(Recorded_At_UTC) PERSISTED;
END
GO

-- 2. Targeted Covering & Filtered B+ Tree Indexes
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_Shipments_Origin_Cat_Status' AND object_id = OBJECT_ID('dbo.Shipments'))
    CREATE NONCLUSTERED INDEX IX_Shipments_Origin_Cat_Status
        ON dbo.Shipments (Origin_Hub_ID, Cargo_Category, Shipment_Status)
        INCLUDE (Customer_ID, Reefer_ID, Tracking_Number, Declared_Value_PKR, Breach_Count);

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_Shipments_Origin_Cat_Val' AND object_id = OBJECT_ID('dbo.Shipments'))
    CREATE NONCLUSTERED INDEX IX_Shipments_Origin_Cat_Val
        ON dbo.Shipments (Origin_Hub_ID, Cargo_Category)
        INCLUDE (Declared_Value_PKR, Tracking_Number, Customer_ID, Shipment_Status);

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_Shipments_Breached_Filtered' AND object_id = OBJECT_ID('dbo.Shipments'))
    CREATE NONCLUSTERED INDEX IX_Shipments_Breached_Filtered
        ON dbo.Shipments (Origin_Hub_ID, Cargo_Category, Declared_Value_PKR)
        INCLUDE (Tracking_Number)
        WHERE Shipment_Status = 'BREACHED';

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_Alerts_Shipment_Severity' AND object_id = OBJECT_ID('dbo.Compliance_Breach_Alerts'))
    CREATE NONCLUSTERED INDEX IX_Alerts_Shipment_Severity
        ON dbo.Compliance_Breach_Alerts (Shipment_ID, Severity);

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_Telemetry_Reefer_Date_Cover' AND object_id = OBJECT_ID('dbo.ColdChain_Telemetry_Logs'))
    CREATE NONCLUSTERED INDEX IX_Telemetry_Reefer_Date_Cover
        ON dbo.ColdChain_Telemetry_Logs (Reefer_ID, Recorded_At_UTC)
        INCLUDE (Shipment_ID, Temp_C, Humidity_Pct, Door_Open, Received_At_UTC);

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_Telemetry_Date_Reefer' AND object_id = OBJECT_ID('dbo.ColdChain_Telemetry_Logs'))
    CREATE NONCLUSTERED INDEX IX_Telemetry_Date_Reefer
        ON dbo.ColdChain_Telemetry_Logs (Recorded_At_UTC, Reefer_ID)
        INCLUDE (Temp_C, Door_Open);
GO

-- 3. Materialized (Indexed) Views for Regional Analytics (O2 & O3)
CREATE OR ALTER VIEW dbo.vw_Mat_Hub_Monthly_Telemetry
WITH SCHEMABINDING
AS
SELECT
    t.Hub_ID,
    t.Rec_Year,
    t.Rec_Month,
    COUNT_BIG(*) AS Total_Readings,
    SUM(t.Temp_C) AS Sum_Temp_C,
    SUM(CAST(t.Door_Open AS BIGINT)) AS Door_Open_Events,
    SUM(CAST(t.Is_Duplicate_Flag AS BIGINT)) AS Duplicate_Packets
FROM dbo.ColdChain_Telemetry_Logs AS t
GROUP BY t.Hub_ID, t.Rec_Year, t.Rec_Month;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_Mat_HubMonthly' AND object_id = OBJECT_ID('dbo.vw_Mat_Hub_Monthly_Telemetry'))
    CREATE UNIQUE CLUSTERED INDEX IX_Mat_HubMonthly
        ON dbo.vw_Mat_Hub_Monthly_Telemetry (Hub_ID, Rec_Year, Rec_Month);
GO

CREATE OR ALTER VIEW dbo.vw_Mat_HubCat_Shipment_Stats
WITH SCHEMABINDING
AS
SELECT
    s.Origin_Hub_ID,
    s.Cargo_Category,
    COUNT_BIG(*) AS Shipment_Count,
    SUM(s.Declared_Value_PKR) AS Sum_Declared_Value_PKR
FROM dbo.Shipments AS s
GROUP BY s.Origin_Hub_ID, s.Cargo_Category;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_Mat_HubCatStats' AND object_id = OBJECT_ID('dbo.vw_Mat_HubCat_Shipment_Stats'))
    CREATE UNIQUE CLUSTERED INDEX IX_Mat_HubCatStats
        ON dbo.vw_Mat_HubCat_Shipment_Stats (Origin_Hub_ID, Cargo_Category);
GO

EXEC sp_updatestats;
GO

SET NOCOUNT ON;
SET STATISTICS IO ON;
SET STATISTICS TIME ON;
SET STATISTICS PROFILE ON;
GO

PRINT '=== OPTIMIZED O1: Covering Index + Pre-Filtered CTE Join ===';
WITH Breached_KHI_Pharma AS (
    SELECT
        s.Shipment_ID,
        s.Tracking_Number,
        s.Customer_ID,
        s.Reefer_ID,
        s.Cargo_Category,
        s.Declared_Value_PKR,
        s.Breach_Count
    FROM dbo.Shipments s
    WHERE s.Origin_Hub_ID = 1
      AND s.Cargo_Category IN ('VACCINE', 'PHARMA')
      AND s.Shipment_Status = 'BREACHED'
      AND s.Breach_Count > 0
)
SELECT
    b.Shipment_ID,
    b.Tracking_Number,
    c.Company_Name,
    r.Unit_Code,
    b.Cargo_Category,
    b.Declared_Value_PKR,
    cm.Billing_Amount_PKR,
    b.Breach_Count
FROM Breached_KHI_Pharma b
INNER JOIN dbo.Customers c
    ON c.Customer_ID = b.Customer_ID
INNER JOIN dbo.Cargo_Manifests cm
    ON cm.Shipment_ID = b.Shipment_ID
LEFT JOIN dbo.Reefer_Units r
    ON r.Reefer_ID = b.Reefer_ID
ORDER BY b.Declared_Value_PKR DESC;
GO

PRINT '=== OPTIMIZED O2: Materialized Indexed View (NOEXPAND) + Persisted Date Keys ===';
SELECT
    h.Hub_ID,
    h.Hub_Code,
    m.Rec_Year,
    m.Rec_Month,
    m.Total_Readings,
    CAST(m.Sum_Temp_C / m.Total_Readings AS DECIMAL(6,2)) AS Avg_Temp_C,
    m.Door_Open_Events,
    m.Duplicate_Packets
FROM dbo.vw_Mat_Hub_Monthly_Telemetry m WITH (NOEXPAND)
INNER JOIN dbo.Hubs h
    ON h.Hub_ID = m.Hub_ID
ORDER BY h.Hub_ID, m.Rec_Year, m.Rec_Month;
GO

PRINT '=== OPTIMIZED O3: Decoupled Materialized Avg + Filtered Index (Eliminates Correlated Scan) ===';
WITH HubCatAvg AS (
    SELECT
        Origin_Hub_ID,
        Cargo_Category,
        CAST(Sum_Declared_Value_PKR / Shipment_Count AS DECIMAL(14,2)) AS Avg_Val
    FROM dbo.vw_Mat_HubCat_Shipment_Stats WITH (NOEXPAND)
)
SELECT
    s.Shipment_ID,
    s.Tracking_Number,
    s.Origin_Hub_ID,
    s.Cargo_Category,
    s.Declared_Value_PKR
FROM dbo.Shipments s
INNER JOIN HubCatAvg hca
    ON hca.Origin_Hub_ID = s.Origin_Hub_ID
   AND hca.Cargo_Category = s.Cargo_Category
WHERE s.Shipment_Status = 'BREACHED'
  AND s.Declared_Value_PKR > hca.Avg_Val
  AND EXISTS (
      SELECT 1
      FROM dbo.Compliance_Breach_Alerts a
      WHERE a.Shipment_ID = s.Shipment_ID
        AND a.Severity = 'CRITICAL'
  )
ORDER BY s.Declared_Value_PKR DESC;
GO

PRINT '=== OPTIMIZED O4: Push Aggregation Below Join + Covering Date/Reefer Index ===';
WITH Top20_Reefers AS (
    SELECT TOP (20)
        t.Reefer_ID,
        COUNT_BIG(*) AS Reading_Count,
        CAST(AVG(t.Temp_C) AS DECIMAL(6,2)) AS Avg_Temp_C
    FROM dbo.ColdChain_Telemetry_Logs t
    WHERE t.Recorded_At_UTC >= '2026-10-01T00:00:00'
    GROUP BY t.Reefer_ID
    ORDER BY Reading_Count DESC
)
SELECT
    tr.Reefer_ID,
    r.Unit_Code,
    h.Hub_Code,
    tr.Reading_Count,
    tr.Avg_Temp_C
FROM Top20_Reefers tr
INNER JOIN dbo.Reefer_Units r
    ON r.Reefer_ID = tr.Reefer_ID
INNER JOIN dbo.Hubs h
    ON h.Hub_ID = r.Home_Hub_ID
ORDER BY tr.Reading_Count DESC;
GO

PRINT '=== OPTIMIZED O5: SARGable Range Rewrite + Covering B+ Tree Index Seek ===';
SELECT
    t.Telemetry_ID,
    t.Shipment_ID,
    t.Recorded_At_UTC,
    t.Temp_C,
    t.Humidity_Pct,
    t.Door_Open
FROM dbo.ColdChain_Telemetry_Logs t
WHERE t.Reefer_ID = 5
  AND t.Recorded_At_UTC >= '2026-10-01T00:00:00'
  AND t.Recorded_At_UTC <  '2026-10-16T00:00:00'
ORDER BY t.Recorded_At_UTC;
GO

SET STATISTICS PROFILE OFF;
SET STATISTICS IO OFF;
SET STATISTICS TIME OFF;
GO