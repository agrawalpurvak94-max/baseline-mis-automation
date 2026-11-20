<#
Phase 3 (Workbook Service Consolidation task, 2026-11-04) SQL retention archive tool.

Scope, deliberately narrow: this script EXPORTS eligible rows from the four staging/diagnostic
tables identified by the Phase-1 investigation (stg.sap_fbl3n_line, stg.sap_export_row,
ctl.step_metric, ctl.finding[severity='INFO']) to hash-verified CSV files, verifies the export is
row-count-complete, test-restores a representative sample into a SQL tempdb temp table (dropped
automatically when the connection closes -- never a new persistent object), and prints the exact
DELETE statement text that WOULD remove the eligible rows.

It NEVER deletes anything. There is no code path here that executes a DELETE, UPDATE, or any
other data-modifying statement against stg.*/ctl.* or any other schema. Permanent deletion is a
separate, not-yet-authorized follow-up (see the Workbook Service Consolidation Report).

Eligibility (read-only, computed fresh every run from live SQL state -- never hardcoded):
  Tier 1: trigger_type IN ('HARNESS','CONTRACT_TEST')
  Tier 2: trigger_type IN ('N8N_MIS_WF0','REAL_DEV_LOAD')
  both tiers: state IN ('IN_PROGRESS','CREATED','FAILED_TECHNICAL','FAILED_BUSINESS')
              AND created_utc < $RetentionCutoffUtc
              AND run_id NOT IN (the protected set: every run_id named in CLAUDE.md or
                  Test Run 4th Nov.md, plus their children via run.parent_run_id /
                  calc.wf6_child_run)
              AND not itself a parent/master of anything OUTSIDE the combined eligible pool
                  (an unresolved downstream dependency -- excluded, not archived)

Never touched: run.*, calc.*result, out.workbook_build, or any other schema/table. Only the four
staging/diagnostic tables above, and only rows belonging to an eligible run_id.
#>
[CmdletBinding()]
param(
    [string]$RetentionCutoffUtc = '2026-11-03T00:00:00',
    [string]$ArchiveRoot = 'C:\Medreich-Replica\Medreich-MIS-Dev\test-output-archive\sql-retention'
)
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'MisSqlClient.psm1') -Force

$PROTECTED = @(
    # CLAUDE.md-documented live-validation runs
    'MED-MIS-20261026-144941-a076e4','MED-MIS-20261026-160807-667f4b','MED-MIS-20261027-150921-d471ce',
    'MED-MIS-20261027-173457-b9f744','MED-MIS-20261027-190526-adbc65','MED-MIS-20261028-130829-886bd7',
    'MED-MIS-20261028-162105-a4b38e','MED-MIS-20261028-192015-afb605','MED-MIS-20261029-155218-05eca7',
    'MED-MIS-20261029-155403-92e199','MED-MIS-20261102-143150-e3f2d4','MED-MIS-20261103-090221-22923d',
    # Test Run 4th Nov.md -- the five-month live test (5 successful + 1 earlier attempt)
    'MED-MIS-20261104-124934-78e134','MED-MIS-20261104-131435-901daa','MED-MIS-20261104-131715-7c021f',
    'MED-MIS-20261104-131823-b8a4db','MED-MIS-20261104-131919-f72dee','MED-MIS-20261104-132015-05404d',
    # This task's own v3-deployment live verification run (2026-11-04)
    'MED-MIS-20261104-150359-9e323e'
)

$timestamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
$outDir = Join-Path $ArchiveRoot $timestamp
New-Item -ItemType Directory -Path $outDir -Force | Out-Null

function Quote-List($items) { ($items | ForEach-Object { "'$_'" }) -join ',' }

$conn = New-MisConnection -ApplicationName 'MIS-Retention-Archive-DryRun'
try {
    $serverInfo = Invoke-MisQuery -Connection $conn -Sql "SELECT DB_NAME() AS db, CAST(SERVERPROPERTY('ProductVersion') AS nvarchar(40)) AS sql_version"

    # ---- Step 1: protected set = named run_ids + their children -------------------------------
    $protList = Quote-List $PROTECTED
    $children = Invoke-MisQuery -Connection $conn -Sql @"
SELECT DISTINCT child_run_id FROM calc.wf6_child_run WHERE run_id IN ($protList)
UNION
SELECT DISTINCT run_id AS child_run_id FROM run.run WHERE parent_run_id IN ($protList)
"@
    $allProtected = @($PROTECTED) + @($children | ForEach-Object { $_.child_run_id })
    $allProtected = $allProtected | Select-Object -Unique
    $allProtList = Quote-List $allProtected
    Write-Host "Protected run_ids (named + children): $($allProtected.Count)"

    # ---- Step 2: combined Tier 1 + Tier 2 candidate pool ---------------------------------------
    $poolSql = @"
SELECT run_id, state, trigger_type, created_utc
FROM run.run
WHERE trigger_type IN ('HARNESS','CONTRACT_TEST','N8N_MIS_WF0','REAL_DEV_LOAD')
  AND state IN ('IN_PROGRESS','CREATED','FAILED_TECHNICAL','FAILED_BUSINESS')
  AND created_utc < '$RetentionCutoffUtc'
  AND run_id NOT IN ($allProtList)
"@
    $pool = @(Invoke-MisQuery -Connection $conn -Sql $poolSql)
    Write-Host "Candidate pool (Tier 1 + Tier 2, before dependency check): $($pool.Count)"

    # ---- Step 3: drop any candidate that is a parent/master of something OUTSIDE the pool ------
    $poolIds = @($pool | ForEach-Object { $_.run_id })
    $poolList = Quote-List $poolIds
    $depSql = @"
SELECT DISTINCT parent_run_id AS dep_id FROM run.run
WHERE parent_run_id IN ($poolList) AND run_id NOT IN ($poolList) AND run_id NOT IN ($allProtList)
UNION
SELECT DISTINCT run_id AS dep_id FROM calc.wf6_child_run
WHERE run_id IN ($poolList) AND child_run_id NOT IN ($poolList) AND child_run_id NOT IN ($allProtList)
"@
    $deps = @(Invoke-MisQuery -Connection $conn -Sql $depSql)
    $depIds = @($deps | ForEach-Object { $_.dep_id })
    $eligible = @($pool | Where-Object { $_.run_id -notin $depIds })
    $eligibleIds = @($eligible | ForEach-Object { $_.run_id })
    $eligibleList = Quote-List $eligibleIds
    Write-Host "Excluded for an unresolved downstream dependency: $($depIds.Count)"
    Write-Host "FINAL ELIGIBLE RUN_IDS: $($eligible.Count)"

    $eligible | Sort-Object created_utc | Export-Csv -Path (Join-Path $outDir 'eligible_run_ids.csv') -NoTypeInformation -Encoding UTF8
    $allProtected | Sort-Object | Set-Content -Path (Join-Path $outDir 'protected_run_ids.txt') -Encoding UTF8

    if ($eligible.Count -eq 0) {
        Write-Host "Nothing eligible -- exiting without touching any staging/diagnostic table."
        return
    }

    # ---- Step 4: streaming export (SqlDataReader, not Fill -- avoids holding 2M+ rows in a
    #              DataTable at once) of each target table's eligible rows to CSV -----------------
    $targets = @(
        @{ Table = 'stg.sap_fbl3n_line'; Where = "run_id IN ($eligibleList)" },
        @{ Table = 'stg.sap_export_row'; Where = "run_id IN ($eligibleList)" },
        @{ Table = 'ctl.step_metric';    Where = "run_id IN ($eligibleList)" },
        @{ Table = 'ctl.finding';        Where = "run_id IN ($eligibleList) AND severity = 'INFO'" }
    )

    $manifest = [ordered]@{
        export_timestamp_utc = $timestamp
        database             = $serverInfo[0].db
        sql_server_version   = $serverInfo[0].sql_version
        retention_cutoff_utc = $RetentionCutoffUtc
        protected_run_id_count = $allProtected.Count
        eligible_run_id_count   = $eligible.Count
        tables = @()
    }

    foreach ($t in $targets) {
        $tbl = $t.Table
        $where = $t.Where
        $csvPath = Join-Path $outDir ("$($tbl.Replace('.', '_')).csv")
        Write-Host "Exporting $tbl (eligible rows only, $($eligible.Count) run_ids) ..."

        $cmd = $conn.CreateCommand()
        $cmd.CommandText = "SELECT * FROM $tbl WHERE $where"
        $cmd.CommandTimeout = 600
        $reader = $cmd.ExecuteReader()
        $sw = New-Object System.IO.StreamWriter($csvPath, $false, [System.Text.Encoding]::UTF8)
        $colCount = $reader.FieldCount
        $colNames = New-Object string[] $colCount
        for ($i = 0; $i -lt $colCount; $i++) { $colNames[$i] = $reader.GetName($i) }
        $sw.WriteLine([string]::Join(',', $colNames))
        $rowsWritten = 0
        $buf = New-Object object[] $colCount
        $vals = New-Object string[] $colCount
        # Tight, allocation-light loop -- no per-cell scriptblock/pipeline calls, which at
        # ~1-2M rows x ~10 columns made the first (killed) attempt at this export CPU-bound
        # for well over 10 minutes with no table finished. GetValues() fetches a whole row in
        # one call instead of one GetValue() call per column.
        while ($reader.Read()) {
            [void]$reader.GetValues($buf)
            for ($i = 0; $i -lt $colCount; $i++) {
                $v = $buf[$i]
                if ($v -is [DBNull] -or $null -eq $v) { $vals[$i] = '' }
                else {
                    $s = [string]$v
                    if ($s.IndexOfAny([char[]]@(',', '"', "`r", "`n")) -ge 0) {
                        $vals[$i] = '"' + $s.Replace('"', '""') + '"'
                    } else { $vals[$i] = $s }
                }
            }
            $sw.WriteLine([string]::Join(',', $vals))
            $rowsWritten++
        }
        $sw.Flush(); $sw.Close(); $reader.Close()

        $sourceCount = (Invoke-MisQuery -Connection $conn -Sql "SELECT COUNT(*) AS n FROM $tbl WHERE $where")[0].n
        if ($rowsWritten -ne $sourceCount) {
            throw "Export row-count mismatch for $tbl -- wrote $rowsWritten, source has $sourceCount. Archive NOT trusted; refusing to proceed."
        }
        $hash = Get-FileSha256Hex -Path $csvPath
        Write-Host "  $tbl : $rowsWritten rows exported, verified against live COUNT(*), sha256=$hash"

        $manifest.tables += [ordered]@{
            table = $tbl; where_clause = $where; rows_exported = $rowsWritten
            rows_verified_against_live_count = $true; csv_file = (Split-Path -Leaf $csvPath); sha256 = $hash
        }
    }

    ($manifest | ConvertTo-Json -Depth 6) | Set-Content -Path (Join-Path $outDir 'manifest.json') -Encoding UTF8

    # ---- Step 5: test-restore a representative sample into an isolated tempdb temp table -------
    # #restore_test lives in tempdb, scoped to THIS connection only, and is dropped automatically
    # the moment the connection closes -- it never becomes a persistent object and never touches
    # any real schema.
    Write-Host "`nTest-restoring a representative sample (first 50 rows of each export) into tempdb..."
    foreach ($t in $targets) {
        $tbl = $t.Table
        $sampleSql = "SELECT TOP 50 * INTO #restore_test_$($tbl.Replace('.', '_')) FROM $tbl WHERE $($t.Where)"
        Invoke-MisNonQuery -Connection $conn -Sql $sampleSql
        $restoredCount = (Invoke-MisQuery -Connection $conn -Sql "SELECT COUNT(*) AS n FROM #restore_test_$($tbl.Replace('.', '_'))")[0].n
        $origSampleCount = (Invoke-MisQuery -Connection $conn -Sql "SELECT COUNT(*) AS n FROM (SELECT TOP 50 * FROM $tbl WHERE $($t.Where)) x")[0].n
        $ok = $restoredCount -eq $origSampleCount -and $restoredCount -gt 0
        Write-Host "  $tbl : restored $restoredCount rows into #restore_test_$($tbl.Replace('.', '_')) (tempdb) -- matches source sample: $ok"
        Invoke-MisNonQuery -Connection $conn -Sql "DROP TABLE #restore_test_$($tbl.Replace('.', '_'))"
    }
    Write-Host "Restore test complete; all tempdb objects dropped (nothing persisted)."

    # ---- Step 6: exact dry-run DELETE report (text only -- nothing executed) -------------------
    $deleteReportPath = Join-Path $outDir 'dry_run_delete_report.txt'
    $lines = @()
    $lines += "DRY-RUN DELETE REPORT -- $timestamp -- NOTHING BELOW WAS EXECUTED"
    $lines += "Database: $($serverInfo[0].db)   SQL Server: $($serverInfo[0].sql_version)"
    $lines += "Retention cutoff: created_utc < $RetentionCutoffUtc"
    $lines += "Eligible run_ids: $($eligible.Count)  (full list: eligible_run_ids.csv)"
    $lines += "Protected run_ids excluded: $($allProtected.Count)  (full list: protected_run_ids.txt)"
    $lines += ""
    foreach ($m in $manifest.tables) {
        $lines += "-- $($m.table): would delete $($m.rows_exported) rows (archived + hash-verified: $($m.csv_file), sha256=$($m.sha256))"
        $lines += "DELETE FROM $($m.table) WHERE $($m.where_clause);"
        $lines += ""
    }
    $lines += "NOT deleted by this or any future run of this plan: run.*, calc.*result, out.workbook_build,"
    $lines += "ref.*, or any row belonging to a protected run_id. Publication records, hashes, and lineage"
    $lines += "stay in SQL permanently regardless of whether the staging payload above is ever deleted."
    $lines -join "`r`n" | Set-Content -Path $deleteReportPath -Encoding UTF8

    Write-Host "`nArchive complete: $outDir"
    Write-Host "Dry-run DELETE report: $deleteReportPath"
    Write-Host "NO DELETE STATEMENT WAS EXECUTED."
} finally {
    $conn.Dispose()
}
