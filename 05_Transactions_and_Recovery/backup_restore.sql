-- ============================================================================
-- CRLP (ColdRoute Logistics Pakistan) - Group 9 (Seed: 9)
-- Part 4.5: FULL + LOG Point-in-Time Backup & Recovery (RPO / RTO Measurement)
-- ============================================================================

SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET ARITHABORT ON;
SET NOCOUNT ON;
GO

USE master;
GO

-- Clean up any leftover restored test DB or marker shipments
IF DB_ID(N'CRLP_DB_Restored') IS NOT NULL
BEGIN
    ALTER DATABASE CRLP_DB_Restored SET SINGLE_USER WITH ROLLBACK IMMEDIATE;
    DROP DATABASE CRLP_DB_Restored;
END
GO

USE CRLP_DB;
GO
DELETE FROM dbo.Shipments WHERE Tracking_Number IN ('CRLP-P4-RECOVER-KEEP', 'CRLP-P4-DISASTER-UNDO');
GO

USE master;
GO

-- Ensure FULL recovery model for point-in-time log backup & restore
ALTER DATABASE CRLP_DB SET RECOVERY FULL;
GO

DECLARE @BackupDir NVARCHAR(400) = CAST(SERVERPROPERTY('InstanceDefaultBackupPath') AS NVARCHAR(400));
DECLARE @DataDir   NVARCHAR(400) = CAST(SERVERPROPERTY('InstanceDefaultDataPath') AS NVARCHAR(400));
DECLARE @LogDir    NVARCHAR(400) = CAST(SERVERPROPERTY('InstanceDefaultLogPath') AS NVARCHAR(400));

IF RIGHT(@BackupDir, 1) <> N'\' SET @BackupDir += N'\';
IF RIGHT(@DataDir, 1)   <> N'\' SET @DataDir   += N'\';
IF RIGHT(@LogDir, 1)    <> N'\' SET @LogDir    += N'\';

DECLARE @FullBak    NVARCHAR(500) = @BackupDir + N'CRLP_DB_Part4_Full.bak';
DECLARE @LogTrn     NVARCHAR(500) = @BackupDir + N'CRLP_DB_Part4_Log.trn';
DECLARE @RestData   NVARCHAR(500) = @DataDir   + N'CRLP_DB_Restored.mdf';
DECLARE @RestLog    NVARCHAR(500) = @LogDir    + N'CRLP_DB_Restored_log.ldf';

DECLARE @LogicalData SYSNAME, @LogicalLog SYSNAME;
SELECT @LogicalData = name FROM sys.master_files WHERE database_id = DB_ID('CRLP_DB') AND type = 0;
SELECT @LogicalLog  = name FROM sys.master_files WHERE database_id = DB_ID('CRLP_DB') AND type = 1;

PRINT CONCAT('Backup Dir: ', @BackupDir);
PRINT CONCAT('Logical Files: Data=', @LogicalData, ', Log=', @LogicalLog);

-- 1. FULL DATABASE BACKUP
DECLARE @tBakStart DATETIME2(3) = SYSUTCDATETIME();
BACKUP DATABASE CRLP_DB
TO DISK = @FullBak
WITH INIT, NAME = N'CRLP_DB Part 4 Full Backup', STATS = 50;
DECLARE @tBakEnd DATETIME2(3) = SYSUTCDATETIME();
PRINT CONCAT('FULL Backup Elapsed (ms): ', DATEDIFF(MILLISECOND, @tBakStart, @tBakEnd));

-- 2. Post-Backup Valid Commit + Point-in-Time Marker + Simulated Disaster
INSERT INTO CRLP_DB.dbo.Shipments (
    Tracking_Number, Customer_ID, Origin_Hub_ID, Dest_Hub_ID, Reefer_ID,
    Cargo_Category, Req_Min_Temp_C, Req_Max_Temp_C, Cargo_Weight_Kg,
    Declared_Value_PKR, Freight_Fee_PKR, SLA_Deadline_UTC, Shipment_Status
)
VALUES (
    'CRLP-P4-RECOVER-KEEP', 1, 1, 2, NULL,
    'VACCINE', -22.0, -15.0, 5000.0,
    2500000.00, 195000.00, '2031-03-01T12:00:00', 'BOOKED'
);
PRINT 'Committed valid post-backup transaction: CRLP-P4-RECOVER-KEEP';

WAITFOR DELAY '00:00:02';
DECLARE @StopAtLocal DATETIME = GETDATE();
PRINT CONCAT('Point-in-Time STOPAT Timestamp (Local): ', CONVERT(VARCHAR(30), @StopAtLocal, 121));
WAITFOR DELAY '00:00:02';

-- Simulated human/application disaster AFTER @StopAtLocal
INSERT INTO CRLP_DB.dbo.Shipments (
    Tracking_Number, Customer_ID, Origin_Hub_ID, Dest_Hub_ID, Reefer_ID,
    Cargo_Category, Req_Min_Temp_C, Req_Max_Temp_C, Cargo_Weight_Kg,
    Declared_Value_PKR, Freight_Fee_PKR, SLA_Deadline_UTC, Shipment_Status
)
VALUES (
    'CRLP-P4-DISASTER-UNDO', 2, 2, 3, NULL,
    'CITRUS_MANGO', 4.0, 8.0, 9000.0,
    9999999.00, 500000.00, '2031-03-01T12:00:00', 'BOOKED'
);
PRINT 'Simulated accidental disaster transaction AFTER STOPAT: CRLP-P4-DISASTER-UNDO';

-- 3. TRANSACTION LOG BACKUP
DECLARE @tLogStart DATETIME2(3) = SYSUTCDATETIME();
BACKUP LOG CRLP_DB
TO DISK = @LogTrn
WITH INIT, NAME = N'CRLP_DB Part 4 Tail-Log Backup';
DECLARE @tLogEnd DATETIME2(3) = SYSUTCDATETIME();
PRINT CONCAT('LOG Backup Elapsed (ms): ', DATEDIFF(MILLISECOND, @tLogStart, @tLogEnd));

-- 4. POINT-IN-TIME RESTORE INTO CRLP_DB_Restored (Measure RTO)
DECLARE @tRestStart DATETIME2(3) = SYSUTCDATETIME();

RESTORE DATABASE CRLP_DB_Restored
FROM DISK = @FullBak
WITH MOVE @LogicalData TO @RestData,
     MOVE @LogicalLog  TO @RestLog,
     NORECOVERY, REPLACE, STATS = 50;

RESTORE LOG CRLP_DB_Restored
FROM DISK = @LogTrn
WITH STOPAT = @StopAtLocal, RECOVERY;

DECLARE @tRestEnd DATETIME2(3) = SYSUTCDATETIME();
PRINT CONCAT('POINT-IN-TIME RESTORE RTO (ms): ', DATEDIFF(MILLISECOND, @tRestStart, @tRestEnd));

-- 5. VERIFY RPO = 0s AND DATA INTEGRITY IN CRLP_DB_Restored
SELECT
    (SELECT COUNT(*) FROM CRLP_DB_Restored.dbo.Shipments WHERE Tracking_Number = 'CRLP-P4-RECOVER-KEEP')  AS Keep_Marker_Found,
    (SELECT COUNT(*) FROM CRLP_DB_Restored.dbo.Shipments WHERE Tracking_Number = 'CRLP-P4-DISASTER-UNDO') AS Disaster_Marker_Found,
    (SELECT COUNT(*) FROM CRLP_DB_Restored.dbo.Shipments)                                                 AS Restored_Shipments_Count,
    (SELECT COUNT(*) FROM CRLP_DB_Restored.dbo.ColdChain_Telemetry_Logs)                                  AS Restored_Telemetry_Count;

-- 6. CLEANUP RESTORED TEST DB & MARKER ROWS FROM CRLP_DB
ALTER DATABASE CRLP_DB_Restored SET SINGLE_USER WITH ROLLBACK IMMEDIATE;
DROP DATABASE CRLP_DB_Restored;

DELETE FROM CRLP_DB.dbo.Shipments
WHERE Tracking_Number IN ('CRLP-P4-RECOVER-KEEP', 'CRLP-P4-DISASTER-UNDO');

PRINT 'Backup/Restore verification and cleanup complete.';
GO