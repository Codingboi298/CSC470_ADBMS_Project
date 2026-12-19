-- ============================================================================
-- CRLP (ColdRoute Logistics Pakistan) - Group 9 (Seed: 9)
-- Part 3.3, 3.5, 3.6: Statistics, B+ Tree vs. Hash Partitioning, and
--                     Rejected Index Write-Amplification Experiments
-- ============================================================================

SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET ARITHABORT ON;
GO

USE CRLP_DB;
GO

-- ============================================================================
-- EXPERIMENT A (Part 3.3): Stale vs. Updated Statistics Impact on Optimizer
-- ============================================================================
PRINT '=== EXPERIMENT A1: Stale Statistics (Simulated ROWCOUNT=200, PAGECOUNT=5) ===';
UPDATE STATISTICS dbo.ColdChain_Telemetry_Logs WITH ROWCOUNT = 200, PAGECOUNT = 5;
GO

SET NOCOUNT ON;
SET STATISTICS IO ON;
SET STATISTICS TIME ON;
SET STATISTICS PROFILE ON;
GO

SELECT
    t.Hub_ID,
    s.Cargo_Category,
    COUNT_BIG(*) AS Telemetry_Events,
    CAST(AVG(t.Temp_C) AS DECIMAL(6,2)) AS Avg_Temp_C
FROM dbo.ColdChain_Telemetry_Logs t
INNER JOIN dbo.Shipments s
    ON s.Shipment_ID = t.Shipment_ID
WHERE t.Hub_ID = 1
  AND t.Recorded_At_UTC >= '2026-11-01T00:00:00'
GROUP BY t.Hub_ID, s.Cargo_Category
OPTION (RECOMPILE);
GO

SET STATISTICS PROFILE OFF;
SET STATISTICS IO OFF;
SET STATISTICS TIME OFF;
GO

PRINT '=== EXPERIMENT A2: Updated Statistics (FULLSCAN on 320,000 rows) ===';
DBCC UPDATEUSAGE (CRLP_DB, 'dbo.ColdChain_Telemetry_Logs') WITH COUNT_ROWS;
UPDATE STATISTICS dbo.ColdChain_Telemetry_Logs WITH FULLSCAN;
GO

SET STATISTICS IO ON;
SET STATISTICS TIME ON;
SET STATISTICS PROFILE ON;
GO

SELECT
    t.Hub_ID,
    s.Cargo_Category,
    COUNT_BIG(*) AS Telemetry_Events,
    CAST(AVG(t.Temp_C) AS DECIMAL(6,2)) AS Avg_Temp_C
FROM dbo.ColdChain_Telemetry_Logs t
INNER JOIN dbo.Shipments s
    ON s.Shipment_ID = t.Shipment_ID
WHERE t.Hub_ID = 1
  AND t.Recorded_At_UTC >= '2026-11-01T00:00:00'
GROUP BY t.Hub_ID, s.Cargo_Category
OPTION (RECOMPILE);
GO

SET STATISTICS PROFILE OFF;
SET STATISTICS IO OFF;
SET STATISTICS TIME OFF;
GO

-- ============================================================================
-- EXPERIMENT B (Part 3.5): B+ Tree Physical Stats vs. Hash Partitioning
-- ============================================================================
PRINT '=== EXPERIMENT B1: Measured B+ Tree Depth, Pages & Record Size ===';
SELECT
    OBJECT_NAME(ips.object_id) AS Table_Name,
    i.name AS Index_Name,
    i.type_desc AS Index_Type,
    ips.index_depth AS BTree_Height,
    ips.index_level AS Level_0_Is_Leaf,
    ips.page_count,
    ips.record_count,
    CAST(ips.avg_record_size_in_bytes AS DECIMAL(8,2)) AS Avg_Record_Bytes
FROM sys.dm_db_index_physical_stats(DB_ID('CRLP_DB'), OBJECT_ID('dbo.ColdChain_Telemetry_Logs'), NULL, NULL, 'DETAILED') ips
INNER JOIN sys.indexes i
    ON i.object_id = ips.object_id AND i.index_id = ips.index_id
WHERE i.name IN ('PK_ColdChain_Telemetry_Logs', 'IX_Telemetry_Reefer_Date_Cover', 'IX_Telemetry_Date_Reefer')
ORDER BY i.name, ips.index_level DESC;

SELECT
    OBJECT_NAME(ips.object_id) AS Table_Name,
    i.name AS Index_Name,
    i.type_desc AS Index_Type,
    ips.index_depth AS BTree_Height,
    ips.index_level AS Level_0_Is_Leaf,
    ips.page_count,
    ips.record_count,
    CAST(ips.avg_record_size_in_bytes AS DECIMAL(8,2)) AS Avg_Record_Bytes
FROM sys.dm_db_index_physical_stats(DB_ID('CRLP_DB'), OBJECT_ID('dbo.Shipments'), NULL, NULL, 'DETAILED') ips
INNER JOIN sys.indexes i
    ON i.object_id = ips.object_id AND i.index_id = ips.index_id
WHERE i.name IN ('PK_Shipments', 'UQ_Shipments_Tracking', 'IX_Shipments_Origin_Cat_Status')
ORDER BY i.name, ips.index_level DESC;
GO

PRINT '=== EXPERIMENT B2: Create 8-Bucket Hash-Partitioned Telemetry Table ===';
IF OBJECT_ID('dbo.ColdChain_Telemetry_HashPart', 'U') IS NOT NULL
    DROP TABLE dbo.ColdChain_Telemetry_HashPart;
IF EXISTS (SELECT 1 FROM sys.partition_schemes WHERE name = 'ps_ReeferHash8')
    DROP PARTITION SCHEME ps_ReeferHash8;
IF EXISTS (SELECT 1 FROM sys.partition_functions WHERE name = 'pf_ReeferHash8')
    DROP PARTITION FUNCTION pf_ReeferHash8;
GO

CREATE PARTITION FUNCTION pf_ReeferHash8 (INT)
AS RANGE LEFT FOR VALUES (0, 1, 2, 3, 4, 5, 6);
GO

CREATE PARTITION SCHEME ps_ReeferHash8
AS PARTITION pf_ReeferHash8 ALL TO ([PRIMARY]);
GO

CREATE TABLE dbo.ColdChain_Telemetry_HashPart (
    Hash_Bucket     INT          NOT NULL,
    Telemetry_ID    BIGINT       NOT NULL,
    Reefer_ID       INT          NOT NULL,
    Shipment_ID     BIGINT       NULL,
    Hub_ID          INT          NOT NULL,
    Recorded_At_UTC DATETIME2(3) NOT NULL,
    Temp_C          DECIMAL(5,2) NOT NULL,
    Door_Open       BIT          NOT NULL,
    CONSTRAINT PK_Telemetry_HashPart PRIMARY KEY CLUSTERED (Hash_Bucket, Telemetry_ID)
) ON ps_ReeferHash8 (Hash_Bucket);
GO

INSERT INTO dbo.ColdChain_Telemetry_HashPart (
    Hash_Bucket, Telemetry_ID, Reefer_ID, Shipment_ID, Hub_ID, Recorded_At_UTC, Temp_C, Door_Open
)
SELECT
    Reefer_ID % 8, Telemetry_ID, Reefer_ID, Shipment_ID, Hub_ID, Recorded_At_UTC, Temp_C, Door_Open
FROM dbo.ColdChain_Telemetry_Logs;
GO

SELECT
    $PARTITION.pf_ReeferHash8(Hash_Bucket) AS Partition_No,
    Hash_Bucket,
    COUNT(*) AS Row_Count
FROM dbo.ColdChain_Telemetry_HashPart
GROUP BY $PARTITION.pf_ReeferHash8(Hash_Bucket), Hash_Bucket
ORDER BY Partition_No;
GO

PRINT '=== EXPERIMENT B3: Equality Lookup Comparison (Hot Reefer 5 & Cold Reefer 2500) ===';
SET STATISTICS IO ON;
SET STATISTICS TIME ON;
GO

PRINT '-- Hot Key (Reefer_ID = 5): Full Clustered Table Scan --';
SELECT COUNT_BIG(*) AS Cnt, CAST(AVG(Temp_C) AS DECIMAL(6,2)) AS Avg_Temp
FROM dbo.ColdChain_Telemetry_Logs WITH (INDEX(0))
WHERE Reefer_ID = 5;

PRINT '-- Hot Key (Reefer_ID = 5): B+ Tree Covering Index Seek --';
SELECT COUNT_BIG(*) AS Cnt, CAST(AVG(Temp_C) AS DECIMAL(6,2)) AS Avg_Temp
FROM dbo.ColdChain_Telemetry_Logs WITH (INDEX(IX_Telemetry_Reefer_Date_Cover))
WHERE Reefer_ID = 5;

PRINT '-- Hot Key (Reefer_ID = 5): 8-Bucket Hash Partition Elimination (Bucket = 5) --';
SELECT COUNT_BIG(*) AS Cnt, CAST(AVG(Temp_C) AS DECIMAL(6,2)) AS Avg_Temp
FROM dbo.ColdChain_Telemetry_HashPart
WHERE Hash_Bucket = (5 % 8) AND Reefer_ID = 5;

PRINT '-- Cold Key (Reefer_ID = 2500): B+ Tree Covering Index Seek --';
SELECT COUNT_BIG(*) AS Cnt, CAST(AVG(Temp_C) AS DECIMAL(6,2)) AS Avg_Temp
FROM dbo.ColdChain_Telemetry_Logs WITH (INDEX(IX_Telemetry_Reefer_Date_Cover))
WHERE Reefer_ID = 2500;

PRINT '-- Cold Key (Reefer_ID = 2500): 8-Bucket Hash Partition Elimination (Bucket = 4) --';
SELECT COUNT_BIG(*) AS Cnt, CAST(AVG(Temp_C) AS DECIMAL(6,2)) AS Avg_Temp
FROM dbo.ColdChain_Telemetry_HashPart
WHERE Hash_Bucket = (2500 % 8) AND Reefer_ID = 2500;
GO

SET STATISTICS IO OFF;
SET STATISTICS TIME OFF;
GO

DROP TABLE dbo.ColdChain_Telemetry_HashPart;
DROP PARTITION SCHEME ps_ReeferHash8;
DROP PARTITION FUNCTION pf_ReeferHash8;
GO

-- ============================================================================
-- EXPERIMENT C (Part 3.6): Rejected Index Write-Amplification Proof
-- ============================================================================
PRINT '=== EXPERIMENT C: Rejected Wide Telemetry Index (Write Cost vs. Read Gain) ===';
IF OBJECT_ID('dbo.Telemetry_Bench_NoIdx', 'U') IS NOT NULL DROP TABLE dbo.Telemetry_Bench_NoIdx;
IF OBJECT_ID('dbo.Telemetry_Bench_WideIdx', 'U') IS NOT NULL DROP TABLE dbo.Telemetry_Bench_WideIdx;
GO

SELECT TOP (50000)
    Reefer_ID, Shipment_ID, Hub_ID, Recorded_At_UTC, Received_At_UTC,
    Temp_C, Humidity_Pct, Latitude, Longitude, Door_Open, Packet_Seq_No, Is_Duplicate_Flag
INTO dbo.Telemetry_Bench_NoIdx
FROM dbo.ColdChain_Telemetry_Logs
ORDER BY Telemetry_ID;

SELECT TOP (50000)
    Reefer_ID, Shipment_ID, Hub_ID, Recorded_At_UTC, Received_At_UTC,
    Temp_C, Humidity_Pct, Latitude, Longitude, Door_Open, Packet_Seq_No, Is_Duplicate_Flag
INTO dbo.Telemetry_Bench_WideIdx
FROM dbo.ColdChain_Telemetry_Logs
ORDER BY Telemetry_ID;

CREATE CLUSTERED INDEX CX_Bench_NoIdx ON dbo.Telemetry_Bench_NoIdx (Hub_ID, Recorded_At_UTC);
CREATE CLUSTERED INDEX CX_Bench_WideIdx ON dbo.Telemetry_Bench_WideIdx (Hub_ID, Recorded_At_UTC);

-- Candidate wide indexes that help rare analytical scans but punish 2,500 msg/s ingestion
CREATE NONCLUSTERED INDEX IX_Telemetry_Wide_REJECTED_1
    ON dbo.Telemetry_Bench_WideIdx (Hub_ID, Door_Open, Temp_C, Humidity_Pct, Recorded_At_UTC)
    INCLUDE (Latitude, Longitude, Packet_Seq_No, Is_Duplicate_Flag, Received_At_UTC);

CREATE NONCLUSTERED INDEX IX_Telemetry_Wide_REJECTED_2
    ON dbo.Telemetry_Bench_WideIdx (Recorded_At_UTC, Hub_ID, Temp_C)
    INCLUDE (Humidity_Pct, Door_Open, Shipment_ID, Reefer_ID);
GO

SELECT
    OBJECT_NAME(object_id) AS Bench_Table,
    SUM(CASE WHEN index_id <= 1 THEN used_page_count * 8 ELSE 0 END) AS Base_Data_KB,
    SUM(CASE WHEN index_id > 1  THEN used_page_count * 8 ELSE 0 END) AS Extra_Index_KB,
    SUM(used_page_count * 8) AS Total_KB
FROM sys.dm_db_partition_stats
WHERE object_id IN (OBJECT_ID('dbo.Telemetry_Bench_NoIdx'), OBJECT_ID('dbo.Telemetry_Bench_WideIdx'))
GROUP BY OBJECT_NAME(object_id);
GO

SET STATISTICS IO ON;
DECLARE @t1 DATETIME2(3) = SYSUTCDATETIME();
INSERT INTO dbo.Telemetry_Bench_NoIdx
SELECT TOP (25000)
    Reefer_ID, Shipment_ID, Hub_ID, DATEADD(DAY, 1, Recorded_At_UTC), DATEADD(DAY, 1, Received_At_UTC),
    Temp_C, Humidity_Pct, Latitude, Longitude, Door_Open, Packet_Seq_No + 1000, Is_Duplicate_Flag
FROM dbo.ColdChain_Telemetry_Logs
ORDER BY Telemetry_ID DESC;
DECLARE @t2 DATETIME2(3) = SYSUTCDATETIME();
PRINT CONCAT('Write 25,000 rows WITHOUT wide indexes (NoIdx): ', DATEDIFF(MILLISECOND, @t1, @t2), ' ms');

DECLARE @t3 DATETIME2(3) = SYSUTCDATETIME();
INSERT INTO dbo.Telemetry_Bench_WideIdx
SELECT TOP (25000)
    Reefer_ID, Shipment_ID, Hub_ID, DATEADD(DAY, 1, Recorded_At_UTC), DATEADD(DAY, 1, Received_At_UTC),
    Temp_C, Humidity_Pct, Latitude, Longitude, Door_Open, Packet_Seq_No + 1000, Is_Duplicate_Flag
FROM dbo.ColdChain_Telemetry_Logs
ORDER BY Telemetry_ID DESC;
DECLARE @t4 DATETIME2(3) = SYSUTCDATETIME();
PRINT CONCAT('Write 25,000 rows WITH wide indexes (WideIdx):   ', DATEDIFF(MILLISECOND, @t3, @t4), ' ms');

PRINT '-- Analytical Read WITHOUT wide index --';
SELECT Hub_ID, COUNT(*) AS DoorOpen_Breaches, CAST(AVG(Temp_C) AS DECIMAL(6,2)) AS Avg_Temp
FROM dbo.Telemetry_Bench_NoIdx
WHERE Hub_ID = 1 AND Door_Open = 1 AND Temp_C > 5.0
GROUP BY Hub_ID;

PRINT '-- Analytical Read WITH wide index --';
SELECT Hub_ID, COUNT(*) AS DoorOpen_Breaches, CAST(AVG(Temp_C) AS DECIMAL(6,2)) AS Avg_Temp
FROM dbo.Telemetry_Bench_WideIdx
WHERE Hub_ID = 1 AND Door_Open = 1 AND Temp_C > 5.0
GROUP BY Hub_ID;
SET STATISTICS IO OFF;
GO

DROP TABLE dbo.Telemetry_Bench_NoIdx;
DROP TABLE dbo.Telemetry_Bench_WideIdx;
GO