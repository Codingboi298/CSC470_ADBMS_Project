-- ============================================================================
-- CRLP (ColdRoute Logistics Pakistan) - Group 9 (Seed: 9)
-- Part 2.2: 6 Advanced SQL Queries (CASE, Complex Joins, Correlated &
-- Non-Correlated Subqueries)
-- ============================================================================

USE CRLP_DB;
GO
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO


-- ----------------------------------------------------------------------------
-- Q1: Regional Hub & Cargo Category Cold-Chain Risk Tiering
-- Techniques: Multi-table INNER/LEFT JOIN, GROUP BY, Multi-branch CASE
-- ----------------------------------------------------------------------------
SELECT
    h.Hub_Code,
    h.City,
    s.Cargo_Category,
    COUNT(DISTINCT s.Shipment_ID) AS Total_Shipments,
    SUM(s.Declared_Value_PKR) AS Total_Declared_Value_PKR,
    COUNT(a.Alert_ID) AS Total_Breach_Alerts,
    SUM(CASE WHEN a.Severity = 'CRITICAL' THEN 1 ELSE 0 END) AS Critical_Alerts,
    CASE
        WHEN SUM(CASE WHEN a.Severity = 'CRITICAL' THEN 1 ELSE 0 END) >= 1
             AND s.Cargo_Category IN ('VACCINE', 'PHARMA') THEN 'TIER_1_SEVERE_PHARMA_RISK'
        WHEN COUNT(a.Alert_ID) > 0 THEN 'TIER_2_MODERATE_COLD_RISK'
        ELSE 'TIER_3_COMPLIANT'
    END AS ColdChain_Risk_Tier
FROM dbo.Hubs h
INNER JOIN dbo.Shipments s
    ON s.Origin_Hub_ID = h.Hub_ID
INNER JOIN dbo.Customers c
    ON c.Customer_ID = s.Customer_ID
LEFT JOIN dbo.Compliance_Breach_Alerts a
    ON a.Shipment_ID = s.Shipment_ID
GROUP BY h.Hub_Code, h.City, s.Cargo_Category
ORDER BY Critical_Alerts DESC, Total_Declared_Value_PKR DESC;
GO

-- ----------------------------------------------------------------------------
-- Q2: Reefer Units Exceeding Their Own Home Hub's Average Breach Count
-- Techniques: Correlated Subquery (outer r.Home_Hub_ID referenced inside)
-- ----------------------------------------------------------------------------
SELECT
    r.Reefer_ID,
    r.Unit_Code,
    r.Unit_Type,
    h.Hub_Code AS Home_Hub,
    r.Health_Status,
    COUNT(a.Alert_ID) AS Unit_Alert_Count
FROM dbo.Reefer_Units r
INNER JOIN dbo.Hubs h
    ON h.Hub_ID = r.Home_Hub_ID
LEFT JOIN dbo.Compliance_Breach_Alerts a
    ON a.Reefer_ID = r.Reefer_ID
GROUP BY r.Reefer_ID, r.Unit_Code, r.Unit_Type, r.Home_Hub_ID, h.Hub_Code, r.Health_Status
HAVING COUNT(a.Alert_ID) > (
    SELECT AVG(CAST(hub_unit_alerts.Alert_Cnt AS FLOAT))
    FROM (
        SELECT
            r2.Reefer_ID,
            COUNT(a2.Alert_ID) AS Alert_Cnt
        FROM dbo.Reefer_Units r2
        LEFT JOIN dbo.Compliance_Breach_Alerts a2
            ON a2.Reefer_ID = r2.Reefer_ID
        WHERE r2.Home_Hub_ID = r.Home_Hub_ID
        GROUP BY r2.Reefer_ID
    ) AS hub_unit_alerts
)
ORDER BY Unit_Alert_Count DESC, r.Unit_Code;
GO

-- ----------------------------------------------------------------------------
-- Q3: High-Value Compliant Customers Above Global Average Freight Spend
-- Techniques: Two Non-Correlated Subqueries (NOT IN + scalar AVG comparison)
-- ----------------------------------------------------------------------------
SELECT
    c.Customer_ID,
    c.Company_Name,
    c.Customer_Tier,
    COUNT(s.Shipment_ID) AS Total_Shipments,
    SUM(s.Freight_Fee_PKR) AS Total_Freight_Spend_PKR
FROM dbo.Customers c
INNER JOIN dbo.Shipments s
    ON s.Customer_ID = c.Customer_ID
WHERE c.Customer_ID NOT IN (
    SELECT DISTINCT s_bad.Customer_ID
    FROM dbo.Shipments s_bad
    WHERE s_bad.Shipment_Status = 'BREACHED'
)
GROUP BY c.Customer_ID, c.Company_Name, c.Customer_Tier
HAVING SUM(s.Freight_Fee_PKR) >= (
    SELECT AVG(cust_spend.Total_Spend)
    FROM (
        SELECT SUM(Freight_Fee_PKR) AS Total_Spend
        FROM dbo.Shipments
        GROUP BY Customer_ID
    ) AS cust_spend
)
ORDER BY Total_Freight_Spend_PKR DESC;
GO

-- ----------------------------------------------------------------------------
-- Q4: Hub Loading Dock Utilization & Dispatch Bottleneck Report
-- Techniques: Multi-table LEFT JOINs + CASE Bottleneck Classification
-- ----------------------------------------------------------------------------
SELECT
    h.Hub_Code,
    ld.Dock_Code,
    ld.Dock_Status,
    ld.Temp_Zone_Min_C,
    ld.Temp_Zone_Max_C,
    COUNT(dr.Reservation_ID) AS Total_Reservations,
    SUM(CASE WHEN dr.Reservation_Status IN ('CONFIRMED', 'CHECKED_IN') THEN 1 ELSE 0 END) AS Active_Bookings,
    COALESCE(SUM(cm.Billing_Amount_PKR), 0) AS Manifested_Billing_PKR,
    CASE
        WHEN ld.Dock_Status <> 'OPERATIONAL' THEN 'UNAVAILABLE_MAINT_OFFLINE'
        WHEN SUM(CASE WHEN dr.Reservation_Status IN ('CONFIRMED', 'CHECKED_IN') THEN 1 ELSE 0 END) >= 2 THEN 'BUSY'
        WHEN SUM(CASE WHEN dr.Reservation_Status IN ('CONFIRMED', 'CHECKED_IN') THEN 1 ELSE 0 END) = 1 THEN 'MODERATE'
        ELSE 'IDLE'
    END AS Utilization_Band
FROM dbo.Hubs h
INNER JOIN dbo.Loading_Docks ld
    ON ld.Hub_ID = h.Hub_ID
LEFT JOIN dbo.Dock_Reservations dr
    ON dr.Dock_ID = ld.Dock_ID
   AND dr.Hub_ID = ld.Hub_ID
LEFT JOIN dbo.Shipments s
    ON s.Shipment_ID = dr.Shipment_ID
LEFT JOIN dbo.Cargo_Manifests cm
    ON cm.Shipment_ID = s.Shipment_ID
GROUP BY h.Hub_Code, ld.Dock_Code, ld.Dock_Status, ld.Temp_Zone_Min_C, ld.Temp_Zone_Max_C
ORDER BY h.Hub_Code, Active_Bookings DESC, ld.Dock_Code;
GO

-- ----------------------------------------------------------------------------
-- Q5: Pharma/Vaccine Shipments with Late Telemetry (>120s) & No Breach Alerts
-- Techniques: Correlated EXISTS + Correlated NOT EXISTS + Multi-table Join
-- ----------------------------------------------------------------------------
SELECT
    s.Shipment_ID,
    s.Tracking_Number,
    c.Company_Name,
    s.Cargo_Category,
    s.Shipment_Status,
    h_orig.Hub_Code AS Origin_Hub,
    h_dest.Hub_Code AS Dest_Hub
FROM dbo.Shipments s
INNER JOIN dbo.Customers c
    ON c.Customer_ID = s.Customer_ID
INNER JOIN dbo.Hubs h_orig
    ON h_orig.Hub_ID = s.Origin_Hub_ID
INNER JOIN dbo.Hubs h_dest
    ON h_dest.Hub_ID = s.Dest_Hub_ID
WHERE s.Cargo_Category IN ('VACCINE', 'PHARMA')
  AND EXISTS (
      SELECT 1
      FROM dbo.ColdChain_Telemetry_Logs t
      WHERE t.Shipment_ID = s.Shipment_ID
        AND DATEDIFF(SECOND, t.Recorded_At_UTC, t.Received_At_UTC) > 120
  )
  AND NOT EXISTS (
      SELECT 1
      FROM dbo.Compliance_Breach_Alerts a
      WHERE a.Shipment_ID = s.Shipment_ID
  )
ORDER BY s.Shipment_ID;
GO

-- ----------------------------------------------------------------------------
-- Q6: Live Reefer Fleet Thermal Status Snapshot
-- Techniques: CTE + Correlated Latest-Reading Subquery + CASE Envelope Check
-- ----------------------------------------------------------------------------
WITH Latest_Unit_Reading AS (
    SELECT
        t.Reefer_ID,
        t.Shipment_ID,
        t.Recorded_At_UTC,
        t.Temp_C,
        t.Humidity_Pct,
        t.Door_Open
    FROM dbo.ColdChain_Telemetry_Logs t
    WHERE t.Recorded_At_UTC = (
        SELECT MAX(t2.Recorded_At_UTC)
        FROM dbo.ColdChain_Telemetry_Logs t2
        WHERE t2.Reefer_ID = t.Reefer_ID
    )
)
SELECT
    r.Unit_Code,
    r.Health_Status,
    s.Tracking_Number,
    s.Cargo_Category,
    lr.Recorded_At_UTC,
    lr.Temp_C AS Latest_Temp_C,
    s.Req_Min_Temp_C,
    s.Req_Max_Temp_C,
    CASE
        WHEN lr.Telemetry_Present = 0 THEN 'NO_TELEMETRY'
        WHEN s.Shipment_ID IS NULL THEN 'IDLE_NO_CARGO'
        WHEN lr.Temp_C < s.Req_Min_Temp_C OR lr.Temp_C > s.Req_Max_Temp_C THEN 'OUT_OF_RANGE_BREACH'
        WHEN lr.Door_Open = 1 THEN 'DOOR_OPEN_WARNING'
        ELSE 'IN_COMPLIANCE'
    END AS Thermal_Compliance_State
FROM dbo.Reefer_Units r
OUTER APPLY (
    SELECT TOP (1)
        1 AS Telemetry_Present,
        l.Shipment_ID,
        l.Recorded_At_UTC,
        l.Temp_C,
        l.Door_Open
    FROM Latest_Unit_Reading l
    WHERE l.Reefer_ID = r.Reefer_ID
    ORDER BY l.Recorded_At_UTC DESC
) lr_raw
CROSS APPLY (
    SELECT
        ISNULL(lr_raw.Telemetry_Present, 0) AS Telemetry_Present,
        lr_raw.Shipment_ID,
        lr_raw.Recorded_At_UTC,
        lr_raw.Temp_C,
        ISNULL(lr_raw.Door_Open, 0) AS Door_Open
) lr
LEFT JOIN dbo.Shipments s
    ON s.Shipment_ID = lr.Shipment_ID
ORDER BY r.Reefer_ID;
GO