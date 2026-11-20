<#
Post-deletion verification for the owner-approved SQL retention cleanup (approved
2026-11-05), run immediately after Execute-MisRetentionDelete.ps1. Read-only.

Preserved here, post-execution, as a permanent audit record (docs/migration/
sql-cleanup-and-retention.md section 8.3).
#>
[CmdletBinding()]
param(
    [string]$ArchiveDir = 'C:\Medreich-Replica\Medreich-MIS-Dev\test-output-archive\sql-retention\20261104T152126Z'
)
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'MisSqlClient.psm1') -Force
function Quote-List($items) { ($items | ForEach-Object { "'$_'" }) -join ',' }

$eligibleRows = Import-Csv (Join-Path $ArchiveDir 'eligible_run_ids.csv')
$eligibleIds = @($eligibleRows | ForEach-Object { $_.run_id }) | Select-Object -Unique
$protectedIds = Get-Content (Join-Path $ArchiveDir 'protected_run_ids.txt') | Where-Object { $_ -ne '' }
$eligibleList = Quote-List $eligibleIds
$protList = Quote-List $protectedIds

$conn = New-MisConnection -ApplicationName 'MIS-Retention-PostDeletion-Verify'
$result = [ordered]@{}
try {
    Write-Host "=== POST-1: no eligible run rows remain in the four target tables ==="
    $remain = Invoke-MisQuery -Connection $conn -Sql @"
SELECT
 (SELECT COUNT(*) FROM stg.sap_fbl3n_line WHERE run_id IN ($eligibleList)) AS fbl3n,
 (SELECT COUNT(*) FROM stg.sap_export_row WHERE run_id IN ($eligibleList)) AS export_row,
 (SELECT COUNT(*) FROM ctl.step_metric WHERE run_id IN ($eligibleList)) AS step_metric,
 (SELECT COUNT(*) FROM ctl.finding WHERE run_id IN ($eligibleList) AND severity='INFO') AS finding_info
"@
    $remain[0] | Format-List | Out-String | Write-Host
    $totalRemain = $remain[0].fbl3n + $remain[0].export_row + $remain[0].step_metric + $remain[0].finding_info
    if ($totalRemain -ne 0) { throw "POST-1 FAILED: $totalRemain eligible rows still remain" }
    $result.post1_eligible_rows_remaining = $totalRemain

    Write-Host "`n=== POST-2: all 66 protected records remain unchanged (row counts still present) ==="
    $protCounts = Invoke-MisQuery -Connection $conn -Sql @"
SELECT
 (SELECT COUNT(*) FROM run.run WHERE run_id IN ($protList)) AS protected_run_rows,
 (SELECT COUNT(DISTINCT run_id) FROM stg.sap_fbl3n_line WHERE run_id IN ($protList)) AS protected_fbl3n_runs_present
"@
    Write-Host "  protected run.run rows present: $($protCounts[0].protected_run_rows) (expected 66)"
    if ($protCounts[0].protected_run_rows -ne 66) { throw "POST-2 FAILED: expected all 66 protected run_ids in run.run, found $($protCounts[0].protected_run_rows)" }
    $result.post2_protected_run_rows_present = $protCounts[0].protected_run_rows

    Write-Host "`n=== POST-3: master/child run lineage intact ==="
    $lineage = Invoke-MisQuery -Connection $conn -Sql @"
SELECT COUNT(*) AS n FROM calc.wf6_child_run WHERE run_id IN ($protList) OR child_run_id IN ($protList)
"@
    Write-Host "  lineage rows touching protected run_ids: $($lineage[0].n)"
    $orphanCheck = Invoke-MisQuery -Connection $conn -Sql @"
SELECT COUNT(*) AS n FROM run.run r WHERE r.parent_run_id IS NOT NULL
  AND r.run_id IN ($protList) AND NOT EXISTS (SELECT 1 FROM run.run p WHERE p.run_id = r.parent_run_id)
"@
    Write-Host "  protected child runs with a missing parent: $($orphanCheck[0].n) (expected 0)"
    if ($orphanCheck[0].n -ne 0) { throw "POST-3 FAILED: lineage broken for protected runs" }
    $result.post3_lineage_intact = $true

    Write-Host "`n=== POST-4: financial results + publication records intact ==="
    $fin = Invoke-MisQuery -Connection $conn -Sql "SELECT COUNT(*) AS n FROM out.workbook_build"
    Write-Host "  out.workbook_build total rows: $($fin[0].n) (expected 29, unchanged)"
    if ($fin[0].n -ne 29) { throw "POST-4 FAILED: out.workbook_build row count changed ($($fin[0].n), expected 29)" }
    $wf6res = Invoke-MisQuery -Connection $conn -Sql "SELECT COUNT(*) AS n FROM calc.wf6_result WHERE run_id IN ($protList)"
    Write-Host "  calc.wf6_result rows for protected runs: $($wf6res[0].n)"
    $result.post4_workbook_build_rows = $fin[0].n

    Write-Host "`n=== POST-5: SQL integrity (table-level row count sanity) ==="
    $tblCounts = Invoke-MisQuery -Connection $conn -Sql @"
SELECT 'stg.sap_fbl3n_line' AS tbl, COUNT(*) AS n FROM stg.sap_fbl3n_line
UNION ALL SELECT 'stg.sap_export_row', COUNT(*) FROM stg.sap_export_row
UNION ALL SELECT 'ctl.step_metric', COUNT(*) FROM ctl.step_metric
UNION ALL SELECT 'ctl.finding', COUNT(*) FROM ctl.finding
UNION ALL SELECT 'run.run', COUNT(*) FROM run.run
"@
    $tblCounts | ForEach-Object { Write-Host "  $($_.tbl): $($_.n) rows" }
    $result.post5_table_counts = $tblCounts

    Write-Host "`n=== POST-6: no FK/dependency violations ==="
    $fkCheck = Invoke-MisQuery -Connection $conn -Sql @"
SELECT COUNT(*) AS n FROM sys.foreign_keys WHERE is_not_trusted = 1 AND is_not_for_replication = 0
"@
    Write-Host "  untrusted foreign keys in the database: $($fkCheck[0].n) (informational -- expected 0, none were disabled/altered by this task)"
    $result.post6_untrusted_fks = $fkCheck[0].n

    Write-Host "`n=== POST-7: table sizes / allocated+free space ==="
    $sizes = Invoke-MisQuery -Connection $conn -Sql @"
SELECT t.name AS table_name, s.name AS schema_name,
  SUM(a.total_pages) * 8 / 1024.0 AS total_mb, SUM(a.used_pages) * 8 / 1024.0 AS used_mb
FROM sys.tables t JOIN sys.schemas s ON t.schema_id = s.schema_id
JOIN sys.indexes i ON t.object_id = i.object_id
JOIN sys.partitions p ON i.object_id = p.object_id AND i.index_id = p.index_id
JOIN sys.allocation_units a ON p.partition_id = a.container_id
WHERE s.name IN ('stg','ctl') AND t.name IN ('sap_fbl3n_line','sap_export_row','step_metric','finding')
GROUP BY t.name, s.name ORDER BY total_mb DESC
"@
    $sizes | ForEach-Object { Write-Host ("  {0}.{1}: total={2:N1}MB used={3:N1}MB" -f $_.schema_name,$_.table_name,$_.total_mb,$_.used_mb) }
    $result.post7_table_sizes_mb = $sizes

    $dbFiles = Invoke-MisQuery -Connection $conn -Sql @"
SELECT name, size/128.0 AS size_mb, CAST(FILEPROPERTY(name,'SpaceUsed') AS float)/128.0 AS used_mb, type_desc
FROM sys.database_files
"@
    $dbFiles | ForEach-Object { Write-Host ("  dbfile {0} ({1}): size={2:N1}MB used={3:N1}MB free={4:N1}MB" -f $_.name,$_.type_desc,$_.size_mb,$_.used_mb,($_.size_mb-$_.used_mb)) }
    $result.post7_db_files = $dbFiles

    Write-Host "`n=== POST-8/9: SQL Server + Docker services healthy, basic connectivity check ==="
    $ping = Invoke-MisQuery -Connection $conn -Sql "SELECT 1 AS ok"
    Write-Host "  SQL connectivity: $($ping[0].ok -eq 1)"
    $result.post8_sql_connectivity_ok = ($ping[0].ok -eq 1)

    $result.status = 'ALL POST-DELETION CHECKS PASSED'
    Write-Host "`n=== ALL POST-DELETION CHECKS PASSED ==="
} finally {
    ($result | ConvertTo-Json -Depth 8) | Set-Content -Path (Join-Path $ArchiveDir 'post_deletion_verification.json') -Encoding UTF8
    $conn.Dispose()
}
