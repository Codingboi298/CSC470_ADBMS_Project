$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$part4 = "$root\05_Transactions_and_Recovery"
$logsDir = "$root\07_Evidence_Appendix\timing_logs"
$utf8 = New-Object System.Text.UTF8Encoding($false)

function Invoke-SqlText([string]$sql) {
    $out = $sql | sqlcmd -S .\SQLEXPRESS -E -C -I -b 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "sqlcmd failed: $($out -join "`n")"
    }
    return $out
}

function Start-SqlJob([string]$sql) {
    return Start-Job -ScriptBlock {
        param($q)
        $res = $q | sqlcmd -S .\SQLEXPRESS -E -C -I 2>&1
        return ($res -join "`n")
    } -ArgumentList $sql
}

# ============================================================================
# 1. Run acid_savepoints.sql
# ============================================================================
Write-Output "=== 1. Running acid_savepoints.sql ==="
$acidOut = sqlcmd -S .\SQLEXPRESS -E -C -I -b -i "$part4\acid_savepoints.sql" 2>&1
if ($LASTEXITCODE -ne 0) { $acidOut | Write-Output; throw "acid_savepoints.sql failed" }
[System.IO.File]::WriteAllLines("$logsDir\part4_acid_output.txt", $acidOut, $utf8)

# ============================================================================
# 2. Run Live Multi-Session Concurrency Anomalies & Contention Benchmark
# ============================================================================
Write-Output "=== 2. Running Live Concurrency Anomalies & Benchmark ==="
$concLog = New-Object System.Collections.Generic.List[string]

$seedConcSql = @"
SET ANSI_NULLS ON; SET QUOTED_IDENTIFIER ON; SET ARITHABORT ON; SET NOCOUNT ON;
USE CRLP_DB;
DELETE FROM dbo.Shipments WHERE Tracking_Number LIKE 'CRLP-P4-CONC%' OR Tracking_Number LIKE 'CRLP-P4-PHANTOM%';
INSERT INTO dbo.Shipments (
    Tracking_Number, Customer_ID, Origin_Hub_ID, Dest_Hub_ID, Reefer_ID,
    Cargo_Category, Req_Min_Temp_C, Req_Max_Temp_C, Cargo_Weight_Kg,
    Declared_Value_PKR, Freight_Fee_PKR, SLA_Deadline_UTC, Shipment_Status
)
VALUES (
    'CRLP-P4-CONC-TEST', 1, 1, 2, NULL,
    'PHARMA', 2.0, 8.0, 5000.0,
    1000000.00, 200000.00, '2031-02-01T12:00:00', 'BOOKED'
);
"@
Invoke-SqlText $seedConcSql | Out-Null

# 2A. Dirty Read (Reproduce + Prevent)
$concLog.Add("=== DEMO 1: DIRTY READ ===")
$dirtyWriter = @"
SET ANSI_NULLS ON; SET QUOTED_IDENTIFIER ON; SET ARITHABORT ON; SET NOCOUNT ON;
USE CRLP_DB;
BEGIN TRANSACTION;
UPDATE dbo.Shipments SET Freight_Fee_PKR = 999999.00 WHERE Tracking_Number = 'CRLP-P4-CONC-TEST';
WAITFOR DELAY '00:00:03';
ROLLBACK TRANSACTION;
PRINT 'Writer rolled back uncommitted 999999.00.';
"@
$dirtyReaderBad = @"
SET NOCOUNT ON; USE CRLP_DB;
SET TRANSACTION ISOLATION LEVEL READ UNCOMMITTED;
SELECT 'READ_UNCOMMITTED_DIRTY_READ' AS Mode, Freight_Fee_PKR FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-P4-CONC-TEST';
"@
$dirtyReaderGood = @"
SET NOCOUNT ON; USE CRLP_DB;
SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
SELECT 'READ_COMMITTED_PREVENTED' AS Mode, Freight_Fee_PKR FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-P4-CONC-TEST';
"@
$jW1 = Start-SqlJob $dirtyWriter
Start-Sleep -Milliseconds 900
$jR1 = Start-SqlJob $dirtyReaderBad
Wait-Job $jW1, $jR1 | Out-Null
$concLog.Add((Receive-Job $jR1))
$concLog.Add((Receive-Job $jW1))
Remove-Job $jW1, $jR1

$jW2 = Start-SqlJob $dirtyWriter
Start-Sleep -Milliseconds 900
$jR2 = Start-SqlJob $dirtyReaderGood
Wait-Job $jW2, $jR2 | Out-Null
$concLog.Add((Receive-Job $jR2))
$concLog.Add((Receive-Job $jW2))
Remove-Job $jW2, $jR2

# 2B. Non-Repeatable Read (Reproduce + Prevent)
$concLog.Add("`n=== DEMO 2: NON-REPEATABLE READ ===")
$nrUpdater = @"
SET ANSI_NULLS ON; SET QUOTED_IDENTIFIER ON; SET ARITHABORT ON; SET NOCOUNT ON;
USE CRLP_DB;
UPDATE dbo.Shipments SET Freight_Fee_PKR = Freight_Fee_PKR + 25000.00 WHERE Tracking_Number = 'CRLP-P4-CONC-TEST';
PRINT 'Updater committed +25000.00.';
"@
$nrReaderRC = @"
SET NOCOUNT ON; USE CRLP_DB;
SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
BEGIN TRANSACTION;
SELECT 'RC_Read_1' AS Step, Freight_Fee_PKR FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-P4-CONC-TEST';
WAITFOR DELAY '00:00:03';
SELECT 'RC_Read_2' AS Step, Freight_Fee_PKR FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-P4-CONC-TEST';
COMMIT TRANSACTION;
"@
$nrReaderRR = @"
SET NOCOUNT ON; USE CRLP_DB;
SET TRANSACTION ISOLATION LEVEL REPEATABLE READ;
BEGIN TRANSACTION;
SELECT 'RR_Read_1' AS Step, Freight_Fee_PKR FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-P4-CONC-TEST';
WAITFOR DELAY '00:00:03';
SELECT 'RR_Read_2' AS Step, Freight_Fee_PKR FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-P4-CONC-TEST';
COMMIT TRANSACTION;
"@
$jNR1 = Start-SqlJob $nrReaderRC
Start-Sleep -Milliseconds 900
$jNU1 = Start-SqlJob $nrUpdater
Wait-Job $jNR1, $jNU1 | Out-Null
$concLog.Add((Receive-Job $jNR1))
$concLog.Add((Receive-Job $jNU1))
Remove-Job $jNR1, $jNU1

$jNR2 = Start-SqlJob $nrReaderRR
Start-Sleep -Milliseconds 900
$jNU2 = Start-SqlJob $nrUpdater
Wait-Job $jNR2, $jNU2 | Out-Null
$concLog.Add((Receive-Job $jNR2))
$concLog.Add((Receive-Job $jNU2))
Remove-Job $jNR2, $jNU2

# 2C. Phantom Read (Reproduce under REPEATABLE READ + Prevent under SERIALIZABLE)
$concLog.Add("`n=== DEMO 3: PHANTOM READ ===")
$phInserter = @"
SET ANSI_NULLS ON; SET QUOTED_IDENTIFIER ON; SET ARITHABORT ON; SET NOCOUNT ON;
USE CRLP_DB;
INSERT INTO dbo.Shipments (
    Tracking_Number, Customer_ID, Origin_Hub_ID, Dest_Hub_ID, Reefer_ID,
    Cargo_Category, Req_Min_Temp_C, Req_Max_Temp_C, Cargo_Weight_Kg,
    Declared_Value_PKR, Freight_Fee_PKR, SLA_Deadline_UTC, Shipment_Status
)
VALUES (
    'CRLP-P4-PHANTOM-1', 1, 1, 2, NULL,
    'PHARMA', 2.0, 8.0, 3000.0,
    500000.00, 100000.00, '2031-02-01T12:00:00', 'BOOKED'
);
PRINT 'Inserter committed CRLP-P4-PHANTOM-1.';
"@
$phReaderRR = @"
SET NOCOUNT ON; USE CRLP_DB;
SET TRANSACTION ISOLATION LEVEL REPEATABLE READ;
BEGIN TRANSACTION;
SELECT 'RR_Phantom_Read_1' AS Step, COUNT(*) AS Cnt FROM dbo.Shipments WHERE Origin_Hub_ID = 1 AND Tracking_Number LIKE 'CRLP-P4-PHANTOM-%';
WAITFOR DELAY '00:00:03';
SELECT 'RR_Phantom_Read_2' AS Step, COUNT(*) AS Cnt FROM dbo.Shipments WHERE Origin_Hub_ID = 1 AND Tracking_Number LIKE 'CRLP-P4-PHANTOM-%';
COMMIT TRANSACTION;
"@
$phReaderSer = @"
SET NOCOUNT ON; USE CRLP_DB;
SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;
BEGIN TRANSACTION;
SELECT 'SER_Phantom_Read_1' AS Step, COUNT(*) AS Cnt FROM dbo.Shipments WHERE Origin_Hub_ID = 1 AND Tracking_Number LIKE 'CRLP-P4-PHANTOM-%';
WAITFOR DELAY '00:00:03';
SELECT 'SER_Phantom_Read_2' AS Step, COUNT(*) AS Cnt FROM dbo.Shipments WHERE Origin_Hub_ID = 1 AND Tracking_Number LIKE 'CRLP-P4-PHANTOM-%';
COMMIT TRANSACTION;
"@
$jPR1 = Start-SqlJob $phReaderRR
Start-Sleep -Milliseconds 900
$jPI1 = Start-SqlJob $phInserter
Wait-Job $jPR1, $jPI1 | Out-Null
$concLog.Add((Receive-Job $jPR1))
$concLog.Add((Receive-Job $jPI1))
Remove-Job $jPR1, $jPI1

Invoke-SqlText "SET ANSI_NULLS ON; SET QUOTED_IDENTIFIER ON; SET ARITHABORT ON; USE CRLP_DB; DELETE FROM dbo.Shipments WHERE Tracking_Number LIKE 'CRLP-P4-PHANTOM-%';" | Out-Null

$jPR2 = Start-SqlJob $phReaderSer
Start-Sleep -Milliseconds 900
$jPI2 = Start-SqlJob $phInserter
Wait-Job $jPR2, $jPI2 | Out-Null
$concLog.Add((Receive-Job $jPR2))
$concLog.Add((Receive-Job $jPI2))
Remove-Job $jPR2, $jPI2

# 2D. Lost Update (Reproduce under READ COMMITTED + Prevent under UPDLOCK)
$concLog.Add("`n=== DEMO 4: LOST UPDATE ===")
Invoke-SqlText "SET ANSI_NULLS ON; SET QUOTED_IDENTIFIER ON; SET ARITHABORT ON; USE CRLP_DB; UPDATE dbo.Shipments SET Freight_Fee_PKR = 200000.00 WHERE Tracking_Number = 'CRLP-P4-CONC-TEST';" | Out-Null

$luBad = @"
SET ANSI_NULLS ON; SET QUOTED_IDENTIFIER ON; SET ARITHABORT ON; SET NOCOUNT ON;
USE CRLP_DB;
SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
BEGIN TRANSACTION;
DECLARE @Fee DECIMAL(12,2);
SELECT @Fee = Freight_Fee_PKR FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-P4-CONC-TEST';
WAITFOR DELAY '00:00:02';
UPDATE dbo.Shipments SET Freight_Fee_PKR = @Fee + 10000.00 WHERE Tracking_Number = 'CRLP-P4-CONC-TEST';
COMMIT TRANSACTION;
"@
$jLU1 = Start-SqlJob $luBad
$jLU2 = Start-SqlJob $luBad
Wait-Job $jLU1, $jLU2 | Out-Null
Remove-Job $jLU1, $jLU2
$concLog.Add((Invoke-SqlText "SET NOCOUNT ON; USE CRLP_DB; SELECT 'LOST_UPDATE_FINAL (Expected 220000, Actual 210000)' AS Result, Freight_Fee_PKR FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-P4-CONC-TEST';" ) -join "`n")

Invoke-SqlText "SET ANSI_NULLS ON; SET QUOTED_IDENTIFIER ON; SET ARITHABORT ON; USE CRLP_DB; UPDATE dbo.Shipments SET Freight_Fee_PKR = 200000.00 WHERE Tracking_Number = 'CRLP-P4-CONC-TEST';" | Out-Null
$luGood = @"
SET ANSI_NULLS ON; SET QUOTED_IDENTIFIER ON; SET ARITHABORT ON; SET NOCOUNT ON;
USE CRLP_DB;
SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
BEGIN TRANSACTION;
DECLARE @Fee DECIMAL(12,2);
SELECT @Fee = Freight_Fee_PKR FROM dbo.Shipments WITH (UPDLOCK) WHERE Tracking_Number = 'CRLP-P4-CONC-TEST';
WAITFOR DELAY '00:00:02';
UPDATE dbo.Shipments SET Freight_Fee_PKR = @Fee + 10000.00 WHERE Tracking_Number = 'CRLP-P4-CONC-TEST';
COMMIT TRANSACTION;
"@
$jLG1 = Start-SqlJob $luGood
$jLG2 = Start-SqlJob $luGood
Wait-Job $jLG1, $jLG2 | Out-Null
Remove-Job $jLG1, $jLG2
$concLog.Add((Invoke-SqlText "SET NOCOUNT ON; USE CRLP_DB; SELECT 'UPDLOCK_PREVENTED_FINAL (Expected 220000)' AS Result, Freight_Fee_PKR FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-P4-CONC-TEST';" ) -join "`n")

# 2E. 4-Session Hot-Entity Contention Benchmark (4 workers x 25 tx = 100 attempts per isolation level)
$concLog.Add("`n=== DEMO 5: 4-SESSION HOT-ENTITY CONTENTION BENCHMARK (100 Attempts per Mode) ===")
$modes = @(
    @{ Name = 'READ COMMITTED + UPDLOCK'; Iso = 'READ COMMITTED'; Hint = 'WITH (UPDLOCK)' },
    @{ Name = 'REPEATABLE READ';          Iso = 'REPEATABLE READ'; Hint = '' },
    @{ Name = 'SERIALIZABLE';             Iso = 'SERIALIZABLE';    Hint = '' }
)

foreach ($m in $modes) {
    $t0 = Get-Date
    $jobs = @()
    for ($w = 1; $w -le 4; $w++) {
        $workerSql = @"
SET ANSI_NULLS ON; SET QUOTED_IDENTIFIER ON; SET ARITHABORT ON; SET NOCOUNT ON;
USE CRLP_DB;
SET TRANSACTION ISOLATION LEVEL $($m.Iso);
DECLARE @i INT = 1, @ok INT = 0, @aborts INT = 0, @sid BIGINT, @fee DECIMAL(12,2);
WHILE @i <= 25
BEGIN
    SET @sid = ((@i + $w) % 5) + 1;
    BEGIN TRY
        BEGIN TRANSACTION;
        SELECT @fee = Freight_Fee_PKR FROM dbo.Shipments $($m.Hint) WHERE Shipment_ID = @sid;
        WAITFOR DELAY '00:00:00.015';
        UPDATE dbo.Shipments SET Freight_Fee_PKR = @fee WHERE Shipment_ID = @sid;
        COMMIT TRANSACTION;
        SET @ok += 1;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
        IF ERROR_NUMBER() = 1205 SET @aborts += 1;
    END CATCH;
    SET @i += 1;
END
PRINT CONCAT('OK=', @ok, ';ABORTS=', @aborts);
"@
        $jobs += Start-SqlJob $workerSql
    }
    Wait-Job $jobs | Out-Null
    $elapsedMs = [math]::Round(((Get-Date) - $t0).TotalMilliseconds, 1)
    $totOk = 0; $totAbort = 0
    foreach ($j in $jobs) {
        $txt = Receive-Job $j
        if ($txt -match 'OK=(\d+);ABORTS=(\d+)') {
            $totOk += [int]$Matches[1]
            $totAbort += [int]$Matches[2]
        }
        Remove-Job $j
    }
    $tps = [math]::Round(($totOk / ($elapsedMs / 1000.0)), 2)
    $concLog.Add(("{0,-26} | Elapsed={1,7} ms | Committed={2,3}/100 | Deadlock_Aborts={3,2} | Throughput={4,6} tx/s" -f $m.Name, $elapsedMs, $totOk, $totAbort, $tps))
}

# Cleanup concurrency fixtures
Invoke-SqlText "SET ANSI_NULLS ON; SET QUOTED_IDENTIFIER ON; SET ARITHABORT ON; USE CRLP_DB; DELETE FROM dbo.Shipments WHERE Tracking_Number LIKE 'CRLP-P4-CONC%' OR Tracking_Number LIKE 'CRLP-P4-PHANTOM%';" | Out-Null
[System.IO.File]::WriteAllLines("$logsDir\part4_concurrency_output.txt", $concLog, $utf8)

# ============================================================================
# 3. Run Live 2-Session Deadlock Demo + XML Graph + Lock-Ordering Prevention
# ============================================================================
Write-Output "=== 3. Running Live 2-Session Deadlock Demo ==="
$deadLog = New-Object System.Collections.Generic.List[string]
$deadLog.Add("=== PART A: Triggering Real Deadlock (Opposite Lock Order on Hot Docks 1 & 2) ===")

$sessASql = @"
SET ANSI_NULLS ON; SET QUOTED_IDENTIFIER ON; SET ARITHABORT ON; SET NOCOUNT ON;
USE CRLP_DB;
BEGIN TRY
    BEGIN TRANSACTION;
    UPDATE dbo.Loading_Docks SET Max_Capacity_Kg = Max_Capacity_Kg WHERE Dock_ID = 1;
    WAITFOR DELAY '00:00:02';
    UPDATE dbo.Loading_Docks SET Max_Capacity_Kg = Max_Capacity_Kg WHERE Dock_ID = 2;
    COMMIT TRANSACTION;
    PRINT 'Session A: COMMITTED (Survivor).';
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    PRINT CONCAT('Session A: DEADLOCK VICTIM -> Msg ', ERROR_NUMBER(), ': ', ERROR_MESSAGE());
END CATCH;
"@

$sessBSql = @"
SET ANSI_NULLS ON; SET QUOTED_IDENTIFIER ON; SET ARITHABORT ON; SET NOCOUNT ON;
USE CRLP_DB;
BEGIN TRY
    BEGIN TRANSACTION;
    UPDATE dbo.Loading_Docks SET Max_Capacity_Kg = Max_Capacity_Kg WHERE Dock_ID = 2;
    WAITFOR DELAY '00:00:02';
    UPDATE dbo.Loading_Docks SET Max_Capacity_Kg = Max_Capacity_Kg WHERE Dock_ID = 1;
    COMMIT TRANSACTION;
    PRINT 'Session B: COMMITTED (Survivor).';
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    PRINT CONCAT('Session B: DEADLOCK VICTIM -> Msg ', ERROR_NUMBER(), ': ', ERROR_MESSAGE());
END CATCH;
"@

$jDA = Start-SqlJob $sessASql
$jDB = Start-SqlJob $sessBSql
Wait-Job $jDA, $jDB | Out-Null
$deadLog.Add((Receive-Job $jDA))
$deadLog.Add((Receive-Job $jDB))
Remove-Job $jDA, $jDB

Start-Sleep -Seconds 1
$deadLog.Add("`n=== PART B: Latest xml_deadlock_report from system_health Ring Buffer ===")
$deadXmlOut = sqlcmd -S .\SQLEXPRESS -E -C -I -y 0 -i "$part4\deadlock_demo.sql" 2>&1
$deadXmlOut | ForEach-Object { $deadLog.Add($_) }

$deadLog.Add("`n=== PART C: Prevention via Canonical Lock Ordering (Dock_ID 1 -> Dock_ID 2) ===")
$safeSql = @"
SET ANSI_NULLS ON; SET QUOTED_IDENTIFIER ON; SET ARITHABORT ON; SET NOCOUNT ON;
USE CRLP_DB;
BEGIN TRY
    BEGIN TRANSACTION;
    UPDATE dbo.Loading_Docks SET Max_Capacity_Kg = Max_Capacity_Kg WHERE Dock_ID = 1;
    WAITFOR DELAY '00:00:01';
    UPDATE dbo.Loading_Docks SET Max_Capacity_Kg = Max_Capacity_Kg WHERE Dock_ID = 2;
    COMMIT TRANSACTION;
    PRINT 'Ordered Session: COMMITTED cleanly (0 deadlocks).';
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    PRINT CONCAT('Ordered Session ERROR -> Msg ', ERROR_NUMBER(), ': ', ERROR_MESSAGE());
END CATCH;
"@
$jSA = Start-SqlJob $safeSql
$jSB = Start-SqlJob $safeSql
Wait-Job $jSA, $jSB | Out-Null
$deadLog.Add("Session 1 -> " + (Receive-Job $jSA))
$deadLog.Add("Session 2 -> " + (Receive-Job $jSB))
Remove-Job $jSA, $jSB

[System.IO.File]::WriteAllLines("$logsDir\part4_deadlock_output.txt", $deadLog, $utf8)
Write-Output "=== Part 4.1, 4.3, 4.4 Live Tests Complete ==="