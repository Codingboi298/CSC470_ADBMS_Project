-- ============================================================================
-- CRLP (ColdRoute Logistics Pakistan) - Group 9 (Seed: 9)
-- Part 3.2: 5 Baseline Queries (Unindexed PK-Only Baseline)
-- Covers: Join (B1), Aggregation (B2), Correlated Subquery (B3),
--         Top-N (B4), Non-SARGable Range Search (B5)
-- ============================================================================

SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET ARITHABORT ON;
GO

USE CRLP_DB;
GO

-- Ensure clean baseline (drop any optimization views/indexes if re-running)
DROP VIEW IF EXISTS dbo.vw_Mat_Hub_Monthly_Telemetry;
DROP VIEW IF EXISTS dbo.vw_Mat_HubCat_Shipment_Stats;
DROP INDEX IF EXISTS IX_Shipments_Origin_Cat_Status ON dbo.Shipments;
DROP INDEX IF EXISTS IX_Shipments_Origin_Cat_Val    ON dbo.Shipments;
DROP INDEX IF EXISTS IX_Shipments_Breached_Filtered ON dbo.Shipments;
DROP INDEX IF EXISTS IX_Alerts_Shipment_Severity    ON dbo.Compliance_Breach_Alerts;
DROP INDEX IF EXISTS IX_Telemetry_Reefer_Date_Cover ON dbo.ColdChain_Telemetry_Logs;
DROP INDEX IF EXISTS IX_Telemetry_Date_Reefer       ON dbo.ColdChain_Telemetry_Logs;
GO

SET NOCOUNT ON;
SET STATISTICS IO ON;
SET STATISTICS TIME ON;
SET STATISTICS PROFILE ON;
GO

PRINT '=== BASELINE B1: Multi-Table Join (Breached Pharma/Vaccine at KHI-HUB) ===';
SELECT
    s.Shipment_ID,
    s.Tracking_Number,
    c.Company_Name,
    r.Unit_Code,
    s.Cargo_Category,
    s.Declared_Value_PKR,
    cm.Billing_Amount_PKR,
    s.Breach_Count
FROM dbo.Shipments s
INNER JOIN dbo.Customers c
    ON c.Customer_ID = s.Customer_ID
INNER JOIN dbo.Cargo_Manifests cm
    ON cm.Shipment_ID = s.Shipment_ID
LEFT JOIN dbo.Reefer_Units r
    ON r.Reefer_ID = s.Reefer_ID
WHERE s.Origin_Hub_ID = 1
  AND s.Cargo_Category IN ('VACCINE', 'PHARMA')
  AND s.Shipment_Status = 'BREACHED'
ORDER BY s.Declared_Value_PKR DESC;
GO

PRINT '=== BASELINE B2: OLAP Aggregation (Monthly Hub Telemetry Summary across 320k rows) ===';
SELECT
    h.Hub_ID,
    h.Hub_Code,
    YEAR(t.Recorded_At_UTC) AS Rec_Year,
    MONTH(t.Recorded_At_UTC) AS Rec_Month,
    COUNT_BIG(*) AS Total_Readings,
    CAST(AVG(t.Temp_C) AS DECIMAL(6,2)) AS Avg_Temp_C,
    SUM(CAST(t.Door_Open AS BIGINT)) AS Door_Open_Events,
    SUM(CAST(t.Is_Duplicate_Flag AS BIGINT)) AS Duplicate_Packets
FROM dbo.ColdChain_Telemetry_Logs t
INNER JOIN dbo.Hubs h
    ON h.Hub_ID = t.Hub_ID
GROUP BY h.Hub_ID, h.Hub_Code, YEAR(t.Recorded_At_UTC), MONTH(t.Recorded_At_UTC)
ORDER BY h.Hub_ID, Rec_Year, Rec_Month;
GO

PRINT '=== BASELINE B3: Correlated Subquery (Above-Hub-Category Avg Breached Critical Shipments) ===';
SELECT
    s.Shipment_ID,
    s.Tracking_Number,
    s.Origin_Hub_ID,
    s.Cargo_Category,
    s.Declared_Value_PKR
FROM dbo.Shipments s
WHERE s.Shipment_Status = 'BREACHED'
  AND s.Declared_Value_PKR > (
      SELECT AVG(s2.Declared_Value_PKR)
      FROM dbo.Shipments s2
      WHERE s2.Origin_Hub_ID = s.Origin_Hub_ID
        AND s2.Cargo_Category = s.Cargo_Category
  )
  AND EXISTS (
      SELECT 1
      FROM dbo.Compliance_Breach_Alerts a
      WHERE a.Shipment_ID = s.Shipment_ID
        AND a.Severity = 'CRITICAL'
  )
ORDER BY s.Declared_Value_PKR DESC;
GO

PRINT '=== BASELINE B4: Top-N Query (Top 20 Skewed Hot Reefers in Q4 2026) ===';
SELECT TOP (20)
    r.Reefer_ID,
    r.Unit_Code,
    h.Hub_Code,
    COUNT_BIG(*) AS Reading_Count,
    CAST(AVG(t.Temp_C) AS DECIMAL(6,2)) AS Avg_Temp_C
FROM dbo.ColdChain_Telemetry_Logs t
INNER JOIN dbo.Reefer_Units r
    ON r.Reefer_ID = t.Reefer_ID
INNER JOIN dbo.Hubs h
    ON h.Hub_ID = r.Home_Hub_ID
WHERE t.Recorded_At_UTC >= '2026-10-01'
GROUP BY r.Reefer_ID, r.Unit_Code, h.Hub_Code
ORDER BY Reading_Count DESC;
GO

PRINT '=== BASELINE B5: Non-SARGable Range Search (Hot Reefer 5, Oct 1-15 2026) ===';
SELECT
    t.Telemetry_ID,
    t.Shipment_ID,
    t.Recorded_At_UTC,
    t.Temp_C,
    t.Humidity_Pct,
    t.Door_Open
FROM dbo.ColdChain_Telemetry_Logs t
WHERE t.Reefer_ID = 5
  AND CAST(t.Recorded_At_UTC AS DATE) BETWEEN '2026-10-01' AND '2026-10-15'
ORDER BY t.Recorded_At_UTC;
GO

SET STATISTICS PROFILE OFF;
SET STATISTICS IO OFF;
SET STATISTICS TIME OFF;
GO