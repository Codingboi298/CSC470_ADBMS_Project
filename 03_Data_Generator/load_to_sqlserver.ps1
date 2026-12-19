$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$raw = "$root\03_Data_Generator\raw_data"
$logFile = "$root\07_Evidence_Appendix\timing_logs\part3_dataset_load_log.txt"

$logs = New-Object System.Collections.Generic.List[string]
function Log-Line([string]$msg) {
    $logs.Add($msg)
    Write-Output $msg
}

$tStart = Get-Date
Log-Line "=== Step 1: Recreate CRLP_DB 3NF Schema ==="
$schemaOut = sqlcmd -S .\SQLEXPRESS -E -C -b -i "$root\02_Relational_SQL\01_schema_3nf.sql" 2>&1
if ($LASTEXITCODE -ne 0) { $schemaOut | ForEach-Object { Log-Line $_ }; throw "Schema creation failed." }
$schemaOut | ForEach-Object { Log-Line $_ }

Log-Line "=== Step 2: Create helper BCP view (omitting ROWVERSION on Dock_Reservations) ==="
$viewSql = @"
USE CRLP_DB;
GO
CREATE OR ALTER VIEW dbo.vw_bcp_Dock_Reservations AS
SELECT Reservation_ID, Dock_ID, Hub_ID, Shipment_ID, Slot_Start_UTC, Slot_End_UTC, Reservation_Status, Reserved_At
FROM dbo.Dock_Reservations;
GO
"@
$viewOut = $viewSql | sqlcmd -S .\SQLEXPRESS -E -C -I -b 2>&1
if ($LASTEXITCODE -ne 0) { $viewOut | ForEach-Object { Log-Line $_ }; throw "Helper view creation failed." }

$bcpJobs = @(
    @{ Table = 'dbo.Hubs';                     File = "$raw\01_hubs.tsv";              Hint = 'TABLOCK' },
    @{ Table = 'dbo.Loading_Docks';            File = "$raw\02_loading_docks.tsv";     Hint = 'TABLOCK' },
    @{ Table = 'dbo.Reefer_Units';             File = "$raw\03_reefer_units.tsv";      Hint = 'TABLOCK' },
    @{ Table = 'dbo.Customers';                File = "$raw\04_customers.tsv";         Hint = 'TABLOCK' },
    @{ Table = 'dbo.Shipments';                File = "$raw\05_shipments.tsv";         Hint = 'TABLOCK' },
    @{ Table = 'dbo.vw_bcp_Dock_Reservations'; File = "$raw\06_dock_reservations.tsv"; Hint = '' },
    @{ Table = 'dbo.Cargo_Manifests';          File = "$raw\07_cargo_manifests.tsv";   Hint = 'TABLOCK' },
    @{ Table = 'dbo.ColdChain_Telemetry_Logs'; File = "$raw\08_telemetry_logs.tsv";    Hint = 'TABLOCK' },
    @{ Table = 'dbo.Compliance_Breach_Alerts'; File = "$raw\09_breach_alerts.tsv";     Hint = 'TABLOCK' },
    @{ Table = 'dbo.Dock_Audit_Log';           File = "$raw\10_dock_audit_log.tsv";    Hint = 'TABLOCK' }
)

Log-Line "=== Step 3: Bulk Loading Seed-9 TSV files via bcp.exe ==="
foreach ($job in $bcpJobs) {
    $t0 = Get-Date
    $args = @(
        $job.Table, 'in', $job.File,
        '-c', '-C', '65001', '-t', "`t", '-r', "0x0a",
        '-E', '-k', '-T', '-u', '-q', '-b', '50000',
        '-S', '.\SQLEXPRESS', '-d', 'CRLP_DB'
    )
    if ($job.Hint -ne '') {
        $args += @('-h', $job.Hint)
    }
    $res = & bcp.exe @args 2>&1
    if ($LASTEXITCODE -ne 0) {
        $res | ForEach-Object { Log-Line $_ }
        throw "bcp failed for $($job.Table)"
    }
    $dt = ((Get-Date) - $t0).TotalSeconds
    $copied = ($res | Where-Object { $_ -match 'rows copied' }) -join '; '
    Log-Line ("Loaded {0,-30} in {1,6:N2}s -> {2}" -f $job.Table, $dt, $copied)
}

Log-Line "=== Step 4: Drop helper view, deploy Views/Functions/Procs/Triggers (DDL only), and UPDATE STATISTICS ==="
$vptFull = [System.IO.File]::ReadAllText("$root\02_Relational_SQL\03_views_procs_triggers.sql")
$vptDdlOnly = ($vptFull -split '-- =+\r?\n-- 5\. SELF-CONTAINED')[0]
$cleanupAndDdl = @"
USE CRLP_DB;
GO
DROP VIEW IF EXISTS dbo.vw_bcp_Dock_Reservations;
GO
"@ + $vptDdlOnly + @"
GO
EXEC sp_updatestats;
GO
"@
$tmpDdl = "$env:TEMP\crlp_vpt_ddl.sql"
[System.IO.File]::WriteAllText($tmpDdl, $cleanupAndDdl, (New-Object System.Text.UTF8Encoding($false)))
$ddlOut = sqlcmd -S .\SQLEXPRESS -E -C -I -b -i $tmpDdl 2>&1
Remove-Item $tmpDdl -ErrorAction SilentlyContinue
if ($LASTEXITCODE -ne 0) { $ddlOut | ForEach-Object { Log-Line $_ }; throw "Programmability DDL deployment failed." }

Log-Line "=== Step 5: Verify Row Counts, Skew (1% -> ~40%), and Messy Telemetry (>= 5%) ==="
$verifySql = @"
SET NOCOUNT ON;
USE CRLP_DB;
SELECT Table_Name, Row_Count
FROM (
    SELECT 1 AS Ord, 'Hubs' AS Table_Name, COUNT_BIG(*) AS Row_Count FROM dbo.Hubs
    UNION ALL SELECT 2, 'Loading_Docks', COUNT_BIG(*) FROM dbo.Loading_Docks
    UNION ALL SELECT 3, 'Reefer_Units', COUNT_BIG(*) FROM dbo.Reefer_Units
    UNION ALL SELECT 4, 'Customers', COUNT_BIG(*) FROM dbo.Customers
    UNION ALL SELECT 5, 'Shipments', COUNT_BIG(*) FROM dbo.Shipments
    UNION ALL SELECT 6, 'Dock_Reservations', COUNT_BIG(*) FROM dbo.Dock_Reservations
    UNION ALL SELECT 7, 'Cargo_Manifests', COUNT_BIG(*) FROM dbo.Cargo_Manifests
    UNION ALL SELECT 8, 'ColdChain_Telemetry_Logs', COUNT_BIG(*) FROM dbo.ColdChain_Telemetry_Logs
    UNION ALL SELECT 9, 'Compliance_Breach_Alerts', COUNT_BIG(*) FROM dbo.Compliance_Breach_Alerts
    UNION ALL SELECT 10, 'Dock_Audit_Log', COUNT_BIG(*) FROM dbo.Dock_Audit_Log
) t
ORDER BY Ord;

SELECT
    COUNT_BIG(*) AS Total_Telemetry_Rows,
    SUM(CASE WHEN Reefer_ID <= 35 THEN 1 ELSE 0 END) AS Top_1Pct_Reefer_Rows,
    CAST(100.0 * SUM(CASE WHEN Reefer_ID <= 35 THEN 1 ELSE 0 END) / COUNT_BIG(*) AS DECIMAL(5,2)) AS Top_1Pct_Skew_Pct,
    SUM(CASE WHEN Is_Duplicate_Flag = 1 THEN 1 ELSE 0 END) AS Duplicate_Rows,
    SUM(CASE WHEN Is_Duplicate_Flag = 0 AND DATEDIFF(SECOND, Recorded_At_UTC, Received_At_UTC) > 120 THEN 1 ELSE 0 END) AS Late_Rows,
    SUM(CASE WHEN JSON_VALUE(Sensor_Payload_JSON, '$.ingest_state') = 'OUT_OF_ORDER' THEN 1 ELSE 0 END) AS Out_Of_Order_Rows,
    CAST(100.0 * SUM(CASE WHEN JSON_VALUE(Sensor_Payload_JSON, '$.ingest_state') <> 'CLEAN' THEN 1 ELSE 0 END) / COUNT_BIG(*) AS DECIMAL(5,2)) AS Total_Dirty_Pct
FROM dbo.ColdChain_Telemetry_Logs;
"@
$verifyOut = $verifySql | sqlcmd -S .\SQLEXPRESS -E -C -I -b 2>&1
if ($LASTEXITCODE -ne 0) { $verifyOut | ForEach-Object { Log-Line $_ }; throw "Verification query failed." }
$verifyOut | ForEach-Object { Log-Line $_ }

$totalSec = ((Get-Date) - $tStart).TotalSeconds
Log-Line ("=== Total End-to-End Load & Verification Time: {0:N2}s ===" -f $totalSec)
[System.IO.File]::WriteAllLines($logFile, $logs, (New-Object System.Text.UTF8Encoding($false)))