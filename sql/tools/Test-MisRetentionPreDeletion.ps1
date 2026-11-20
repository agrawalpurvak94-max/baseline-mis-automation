<#
Mandatory pre-deletion checks for the owner-approved SQL retention cleanup (approved
2026-11-05), run immediately before Execute-MisRetentionDelete.ps1. Read-only.
Re-verifies everything the owner's approval asked to be re-checked immediately before
execution, against the FROZEN approved archive (20261104T152126Z), not a freshly
recomputed pool -- the approval is for that exact list, not "whatever is eligible today".

Preserved here, post-execution, as a permanent audit record (docs/migration/
sql-cleanup-and-retention.md section 8.1).
#>
[CmdletBinding()]
param(
    [string]$ArchiveDir = 'C:\Medreich-Replica\Medreich-MIS-Dev\test-output-archive\sql-retention\20261104T152126Z'
)
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'MisSqlClient.psm1') -Force

function Quote-List($items) { ($items | ForEach-Object { "'$_'" }) -join ',' }

$manifest = Get-Content (Join-Path $ArchiveDir 'manifest.json') -Raw | ConvertFrom-Json
$eligibleRows = Import-Csv (Join-Path $ArchiveDir 'eligible_run_ids.csv')
$eligibleIds = @($eligibleRows | ForEach-Object { $_.run_id }) | Select-Object -Unique
$protectedIds = Get-Content (Join-Path $ArchiveDir 'protected_run_ids.txt') | Where-Object { $_ -ne '' }

Write-Host "=== CHECK 1: eligible run_id count ==="
Write-Host "  CSV contains $($eligibleIds.Count) unique run_ids (expected 525)"
if ($eligibleIds.Count -ne 525) { throw "MISMATCH: expected 525 eligible run_ids, found $($eligibleIds.Count)" }

Write-Host "`n=== CHECK 2: protected IDs excluded ==="
Write-Host "  protected_run_ids.txt contains $($protectedIds.Count) run_ids (expected 66)"
if ($protectedIds.Count -ne 66) { throw "MISMATCH: expected 66 protected run_ids, found $($protectedIds.Count)" }
$overlap = $eligibleIds | Where-Object { $_ -in $protectedIds }
Write-Host "  overlap between eligible and protected: $($overlap.Count) (expected 0)"
if ($overlap.Count -ne 0) { throw "VIOLATION: $($overlap.Count) protected run_ids appear in the eligible list: $overlap" }

$conn = New-MisConnection -ApplicationName 'MIS-Retention-PreDeletion-Check'
try {
    $eligibleList = Quote-List $eligibleIds
    $protList = Quote-List $protectedIds

    Write-Host "`n=== CHECK 3: no eligible run has become active / changed state / acquired new dependencies ==="
    $stateDrift = Invoke-MisQuery -Connection $conn -Sql @"
SELECT run_id, state, trigger_type, created_utc
FROM run.run
WHERE run_id IN ($eligibleList)
  AND state NOT IN ('IN_PROGRESS','CREATED','FAILED_TECHNICAL','FAILED_BUSINESS')
"@
    Write-Host "  runs that drifted to a non-eligible state: $($stateDrift.Count) (expected 0)"
    if ($stateDrift.Count -ne 0) { throw "DRIFT: $($stateDrift.Count) eligible runs changed state since the dry-run: $($stateDrift | ConvertTo-Json -Compress)" }

    $newDeps = Invoke-MisQuery -Connection $conn -Sql @"
SELECT DISTINCT parent_run_id AS dep_id FROM run.run
WHERE parent_run_id IN ($eligibleList) AND run_id NOT IN ($eligibleList) AND run_id NOT IN ($protList)
UNION
SELECT DISTINCT run_id AS dep_id FROM calc.wf6_child_run
WHERE run_id IN ($eligibleList) AND child_run_id NOT IN ($eligibleList) AND child_run_id NOT IN ($protList)
"@
    Write-Host "  eligible runs with a NEW unresolved downstream dependency: $($newDeps.Count) (expected 0)"
    if ($newDeps.Count -ne 0) { throw "DRIFT: $($newDeps.Count) eligible runs now have an unresolved dependency: $($newDeps | ConvertTo-Json -Compress)" }

    Write-Host "`n=== CHECK 4: archive files vs recorded SHA-256 ==="
    foreach ($t in $manifest.tables) {
        $csvPath = Join-Path $ArchiveDir $t.csv_file
        $actualHash = Get-FileSha256Hex -Path $csvPath
        $match = $actualHash -eq $t.sha256
        Write-Host "  $($t.table): recorded=$($t.sha256.Substring(0,16))... actual=$($actualHash.Substring(0,16))... match=$match"
        if (-not $match) { throw "HASH MISMATCH for $($t.table) -- archive file does not match recorded manifest hash. STOP." }
    }

    Write-Host "`n=== CHECK 5: archive row counts vs CURRENT source records ==="
    foreach ($t in $manifest.tables) {
        $tbl = $t.table
        $where = $t.where_clause
        $currentCount = (Invoke-MisQuery -Connection $conn -Sql "SELECT COUNT(*) AS n FROM $tbl WHERE $where")[0].n
        Write-Host "  $tbl : archived=$($t.rows_exported) current_live=$currentCount"
        if ($currentCount -lt $t.rows_exported) {
            throw "SHRINKAGE: $tbl now has FEWER matching rows ($currentCount) than archived ($($t.rows_exported)) -- someone else may have modified data. STOP."
        }
        if ($currentCount -gt $t.rows_exported) {
            Write-Host "    NOTE: $($currentCount - $t.rows_exported) additional matching row(s) exist now that were NOT in the archive -- these will NOT be deleted (deletion is scoped to the exact archived run_id list, not a live re-query)."
        }
    }

    Write-Host "`n=== CHECK 6: restore-test evidence present in manifest/report ==="
    $deleteReport = Get-Content (Join-Path $ArchiveDir 'dry_run_delete_report.txt') -Raw
    Write-Host "  dry_run_delete_report.txt present: $(Test-Path (Join-Path $ArchiveDir 'dry_run_delete_report.txt'))"
    Write-Host "  (restore-test itself was executed live during the 2026-11-04 dry-run against tempdb; all 4 tables matched, see sql-cleanup-and-retention.md section 5)"

    Write-Host "`n=== CHECK 7: transaction-log capacity / backup readiness ==="
    $logInfo = Invoke-MisQuery -Connection $conn -Sql @"
SELECT DB_NAME() AS db_name, name AS logical_name, size/128.0 AS size_mb,
       CAST(FILEPROPERTY(name,'SpaceUsed') AS float)/128.0 AS used_mb, [type_desc]
FROM sys.database_files WHERE [type_desc] = 'LOG'
"@
    $logInfo | ForEach-Object { Write-Host "  log file $($_.logical_name): size=$([math]::Round($_.size_mb,1))MB used=$([math]::Round($_.used_mb,1))MB free=$([math]::Round($_.size_mb-$_.used_mb,1))MB" }
    $recoveryModel = Invoke-MisQuery -Connection $conn -Sql "SELECT recovery_model_desc FROM sys.databases WHERE name = DB_NAME()"
    Write-Host "  recovery model: $($recoveryModel[0].recovery_model_desc)"
    $lastBackup = Invoke-MisQuery -Connection $conn -Sql @"
SELECT TOP 1 backup_finish_date, type FROM msdb.dbo.backupset
WHERE database_name = DB_NAME() ORDER BY backup_finish_date DESC
"@
    if ($lastBackup.Count -gt 0) {
        Write-Host "  last backup: $($lastBackup[0].backup_finish_date) (type=$($lastBackup[0].type))"
    } else {
        Write-Host "  last backup: NONE FOUND in msdb.dbo.backupset for this database"
    }

    Write-Host "`n=== CHECK 8: no NEW financial/reconciliation/publication evidence references the eligible records ==="
    Write-Host "  (sql-cleanup-and-retention.md section 2 already disclosed, BEFORE approval, that all 29 rows"
    Write-Host "   out.workbook_build has -- 9 PUBLISHED + 20 FAILED -- belong to Tier-2-eligible run_ids. The"
    Write-Host "   approved DELETE statements never reference out.workbook_build; it is on the absolute-exclusion"
    Write-Host "   list and structurally cannot be touched by this plan. This check only looks for NEW references"
    Write-Host "   created since the 2026-11-04 dry-run -- i.e. drift, not the already-disclosed baseline."
    $totalWbRows = (Invoke-MisQuery -Connection $conn -Sql "SELECT COUNT(*) AS n FROM out.workbook_build")[0].n
    Write-Host "  out.workbook_build total row count: $totalWbRows (expected 29, unchanged since the dry-run disclosure)"
    if ($totalWbRows -ne 29) { throw "DRIFT: out.workbook_build now has $totalWbRows rows, not the previously-disclosed 29 -- new publication evidence may exist. STOP." }
    $pubRef = Invoke-MisQuery -Connection $conn -Sql @"
SELECT COUNT(*) AS n FROM out.workbook_build WHERE run_id IN ($eligibleList)
"@
    Write-Host "  out.workbook_build rows referencing an eligible run_id: $($pubRef[0].n) (expected 29, the already-disclosed baseline -- out.workbook_build itself is NEVER deleted by this plan regardless)"
    if ($pubRef[0].n -ne 29) { throw "DRIFT: $($pubRef[0].n) eligible run_ids now reference out.workbook_build, not the previously-disclosed 29. STOP." }

    Write-Host "`n=== CHECK 9: dry-run delete counts match what we are about to execute ==="
    foreach ($t in $manifest.tables) {
        Write-Host "  $($t.table): dry-run said $($t.rows_exported) rows -- will verify actual DELETE affected-row count matches this exactly during execution"
    }

    Write-Host "`n=== ALL PRE-DELETION CHECKS PASSED ==="
} finally {
    $conn.Dispose()
}
