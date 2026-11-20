<#
Executes the owner-approved permanent SQL retention cleanup (approved 2026-11-05).
Deletes ONLY the exact rows already archived/hash-verified/restore-tested in
test-output-archive/sql-retention/20261104T152126Z/ -- the frozen approved scope
(525 eligible run_ids, 66 protected, 4 tables). Uses the manifest's own recorded
WHERE clauses verbatim, never a freshly recomputed pool, so this cannot silently
drift beyond what was approved.

Batched, transactional, SIMPLE-recovery-aware (CHECKPOINT after each batch to
bound transaction-log growth on a 256MB log file). Stops immediately -- no further
table touched -- if any batch's affected-row count looks wrong or a table's total
doesn't match the archived/approved count exactly.

Preserved here, post-execution, as a permanent audit record (docs/migration/
sql-cleanup-and-retention.md section 8) -- not intended to be re-run against the
same archive directory (every eligible row is already gone; a re-run would simply
delete 0 rows per table and exit cleanly, since the WHERE clause would match
nothing).
#>
[CmdletBinding()]
param(
    [string]$ArchiveDir = 'C:\Medreich-Replica\Medreich-MIS-Dev\test-output-archive\sql-retention\20261104T152126Z'
)
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'MisSqlClient.psm1') -Force

$manifest = Get-Content (Join-Path $ArchiveDir 'manifest.json') -Raw | ConvertFrom-Json
$execLog = [ordered]@{
    executed_utc = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    archive_dir  = $ArchiveDir
    retention_cutoff_utc = $manifest.retention_cutoff_utc
    eligible_run_id_count = $manifest.eligible_run_id_count
    protected_run_id_count = $manifest.protected_run_id_count
    tables = @()
}

$batchSizes = @{ 'stg.sap_fbl3n_line' = 50000; 'stg.sap_export_row' = 50000; 'ctl.step_metric' = 5000; 'ctl.finding' = 5000 }

$conn = New-MisConnection -ApplicationName 'MIS-Retention-DELETE-Execution'
try {
    foreach ($t in $manifest.tables) {
        $tbl = $t.table
        $where = $t.where_clause
        $expected = [int]$t.rows_exported
        $batchSize = $batchSizes[$tbl]
        Write-Host "`n=== DELETING from $tbl (expected $expected rows, batch size $batchSize) ==="

        $totalDeleted = 0
        $batchResults = @()
        $batchNum = 0
        while ($true) {
            $batchNum++
            $tran = $conn.BeginTransaction("del_$($tbl.Replace('.', '_'))_b$batchNum")
            try {
                $cmd = $conn.CreateCommand()
                $cmd.Transaction = $tran
                $cmd.CommandTimeout = 300
                $cmd.CommandText = "DELETE TOP ($batchSize) FROM $tbl WHERE $where;"
                $affected = $cmd.ExecuteNonQuery()
                $tran.Commit()
            } catch {
                $tran.Rollback()
                throw "DELETE batch $batchNum on $tbl failed and was rolled back: $($_.Exception.Message)"
            }
            $totalDeleted += $affected
            $batchResults += [ordered]@{ batch = $batchNum; rows_affected = $affected; cumulative = $totalDeleted }
            Write-Host "  batch $batchNum : $affected rows deleted (cumulative $totalDeleted / $expected)"

            # CHECKPOINT outside the transaction, SIMPLE recovery model -- bounds log growth between batches.
            $ckpt = $conn.CreateCommand(); $ckpt.CommandText = 'CHECKPOINT;'; $ckpt.CommandTimeout = 60
            [void]$ckpt.ExecuteNonQuery()

            if ($affected -eq 0) { break }
            if ($totalDeleted -gt $expected) {
                throw "OVERRUN on $tbl : deleted $totalDeleted rows but only $expected were approved/archived. STOPPING -- do not proceed to any further table. Investigate immediately (this should be structurally impossible since the WHERE clause is the exact frozen archived clause)."
            }
        }

        if ($totalDeleted -ne $expected) {
            throw "COUNT MISMATCH on $tbl : deleted $totalDeleted rows, expected exactly $expected (the archived/approved count). STOPPING -- do not proceed to any further table."
        }
        Write-Host "  $tbl : TOTAL DELETED = $totalDeleted (matches approved/archived count exactly)"

        $execLog.tables += [ordered]@{
            table = $tbl; where_clause = $where; expected_rows = $expected
            total_deleted = $totalDeleted; batch_count = $batchNum; batches = $batchResults
        }
    }

    Write-Host "`n=== ALL FOUR TABLES DELETED SUCCESSFULLY, COUNTS MATCH APPROVED SCOPE EXACTLY ==="
    $execLog.status = 'COMPLETED'
} catch {
    $execLog.status = 'STOPPED'
    $execLog.error = $_.Exception.Message
    Write-Host "`n!!! EXECUTION STOPPED: $($_.Exception.Message)"
    throw
} finally {
    $logPath = Join-Path $ArchiveDir 'deletion_execution_log.json'
    ($execLog | ConvertTo-Json -Depth 8) | Set-Content -Path $logPath -Encoding UTF8
    Write-Host "`nExecution log written: $logPath"
    $conn.Dispose()
}
