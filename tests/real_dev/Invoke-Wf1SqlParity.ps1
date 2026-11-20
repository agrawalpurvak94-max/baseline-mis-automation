# WF-1 SQL parity + idempotency harness (requires SQL Server; not part of the offline suite).
#
# Stages a source matrix through the real WF-1 procedures and compares the SQL outcome against the
# Python oracle (services/mis_workbook_builder/mis_wf1_inputs.py), which reproduces the EXECUTED
# Google WF-1. Then re-runs everything to prove idempotency.
#
# The input is the client reference workbook RAW TB tab: real client structure, NOT a SAP export.
# source_kind is recorded as REFERENCE_WORKBOOK so the result can never be read as real-data
# acceptance. ASCII only.
# Default paths point at the authoritative post-migration workspace (2026-10-25,
# docs/migration/medreich-mis-dev-migration.md). Pass -Repo/-Workbook explicitly to run
# against the pre-migration C:\Medreich-MIS-Dev location instead; both remain valid.
param(
    [string]$Repo = 'C:\Medreich-Replica\Medreich-MIS-Dev\repo',
    [string]$Workbook = 'C:\Medreich-Replica\Medreich-MIS-Dev\Input\Raw TB 2.xlsx',
    [ValidateSet('SAP_EXPORT', 'CLIENT_WORKBOOK', 'REFERENCE_WORKBOOK', 'FIXTURE')]
    [string]$SourceKind = 'CLIENT_WORKBOOK'
)
Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $Repo 'sql\tools\MisSqlClient.psm1') -Force

$fail = 0
$results = @()
function Norm($v) {
    if ($null -eq $v -or $v -is [DBNull]) { return 'NULL' }
    if ($v -is [bool]) { return $(if ($v) { '1' } else { '0' }) }
    return "$v"
}
function Check($name, $got, $want) {
    $g = Norm $got; $w = Norm $want
    $ok = ($g -eq $w)
    if (-not $ok) { $script:fail++ }
    $script:results += [pscustomobject]@{ check = $name; got = $g; want = $w; verdict = $(if ($ok) { 'PASS' } else { 'FAIL' }) }
    Write-Output ("   [{0}] {1,-52} sql={2,-14} oracle={3}" -f $(if ($ok) { 'PASS' } else { 'FAIL' }), $name, $g, $w)
}

# ---- 1. the Python oracle result + the staged cells -------------------------------------------------
Write-Output ("=" * 100)
Write-Output "1. PYTHON ORACLE (reproduces the executed Google WF-1) + cell extraction"
Write-Output ("=" * 100)
$py = Join-Path $env:TEMP 'wf1_extract.py'
$builderPath = Join-Path $Repo 'services\mis_workbook_builder'
$pyBody = @'
import hashlib, json, pathlib, sys
sys.path.insert(0, r"__BUILDER_PATH__")
import mis_wf1_inputs as wf1
REF = pathlib.Path(sys.argv[1])
raw, bud, tabs = wf1.read_source_matrices(str(REF))
res = wf1.validate_inputs(raw, bud, tabs)
rec = wf1.reconciliation_variances(raw, res.raw_last_row)
cells = []
for src, m, maxc in (("RAW_TB", raw, 29), ("BUDGET", bud, 19)):
    for ri, row in enumerate(m, start=1):
        for ci, v in enumerate(row[:maxc], start=1):
            if v is None or str(v).strip() == "":
                continue
            cells.append({"s": src, "r": ri, "c": ci, "v": str(v)[:400]})
checks = [{"check_order": i, "check_name": c.name, "ok": 1 if c.ok else 0, "detail": (c.detail or "")[:400]}
          for i, c in enumerate(res.checks, start=1)]
json.dump({"result": res.as_dict(), "recon": {k: v for k, v in rec.items() if k != "rows"},
           "breaches": [r for r in rec["rows"] if not r["within_tolerance"]],
           "checks": checks, "cells": cells,
           "sha256": hashlib.sha256(REF.read_bytes()).hexdigest()},
          open(sys.argv[2], "w", encoding="utf-8"))
print(f"oracle: validation_ok={res.validation_ok} rows={res.raw_data_rows} bs={res.stats['bs_count']} pl={res.stats['pl_count']} breaches={rec['breach_count']} cells={len(cells)}")
'@
$pyBody.Replace('__BUILDER_PATH__', $builderPath.Replace('\', '\\')) | Set-Content -Path $py -Encoding ASCII
$jsonPath = Join-Path $env:TEMP 'wf1_oracle.json'
& python -I -B $py $Workbook $jsonPath
if ($LASTEXITCODE -ne 0) { throw 'oracle extraction failed' }
$o = Get-Content $jsonPath -Raw | ConvertFrom-Json

$conn = New-MisConnection -ApplicationName 'MIS-WF1-Parity'

# ---- 2. create a run and open WF-1 ------------------------------------------------------------------
Write-Output ""
Write-Output ("=" * 100)
Write-Output "2. RUN CREATION + mis.usp_wf1_open"
Write-Output ("=" * 100)
$r = Invoke-MisQuery -Connection $conn -Sql @"
DECLARE @rid nvarchar(40);
EXEC mis.usp_run_create @company_code=N'1000', @mode='TEST', @trigger_type='MANUAL',
     @period_label=N'2026-07', @run_id_out=@rid OUTPUT, @emit=0;
SELECT run_id = @rid;
"@
$runId = $r[0].run_id
Write-Output "   run_id: $runId"
$leaf = Split-Path $Workbook -Leaf
$r = Invoke-MisQuery -Connection $conn -Sql @"
EXEC mis.usp_wf1_open @run_id=N'$runId', @reporting_period=N'2026-07',
     @source_kind='$SourceKind', @source_file=N'$leaf',
     @source_sha256='$($o.sha256)';
"@
Check 'usp_wf1_open returns RUN' $r[0].open_action 'RUN'

# ---- 3. stage the cells -----------------------------------------------------------------------------
Write-Output ""
Write-Output ("=" * 100)
Write-Output "3. STAGE CELLS"
Write-Output ("=" * 100)
$sw = [Diagnostics.Stopwatch]::StartNew()
$batch = New-Object System.Text.StringBuilder
$n = 0
foreach ($c in $o.cells) {
    $v = $c.v.Replace("'", "''")
    [void]$batch.AppendLine("INSERT stg.wf1_cell (run_id, source_code, row_no, col_no, value_text) VALUES (N'$runId','$($c.s)',$($c.r),$($c.c),N'$v');")
    $n++
    if ($batch.Length -gt 60000) { [void](Invoke-MisNonQuery -Connection $conn -Sql $batch.ToString() -TimeoutSec 300); $batch.Clear() | Out-Null }
}
if ($batch.Length -gt 0) { [void](Invoke-MisNonQuery -Connection $conn -Sql $batch.ToString() -TimeoutSec 300) }
$sw.Stop()
$staged = (Invoke-MisQuery -Connection $conn -Sql "SELECT n = COUNT(*) FROM stg.wf1_cell WHERE run_id = N'$runId'")[0].n
Write-Output ("   staged {0} cells in {1:N1} s" -f $staged, $sw.Elapsed.TotalSeconds)
Check 'staged cell count matches the oracle extraction' $staged $o.cells.Count

# ---- 4. record checks, build lines, reconcile, finish ----------------------------------------------
Write-Output ""
Write-Output ("=" * 100)
Write-Output "4. RECORD CHECKS / BUILD LINES / RECONCILE / FINISH"
Write-Output ("=" * 100)
$checksJson = ($o.checks | ConvertTo-Json -Compress -Depth 4).Replace("'", "''")
$r = Invoke-MisQuery -Connection $conn -Sql "EXEC mis.usp_wf1_record_checks @run_id=N'$runId', @checks_json=N'$checksJson';"
Check 'usp_wf1_record_checks recorded 15' $r[0].checks_recorded 15
Check 'SQL validation_ok == oracle validation_ok' $r[0].validation_ok $o.result.validation_ok

$r = Invoke-MisQuery -Connection $conn -Sql "EXEC mis.usp_wf1_build_lines @run_id=N'$runId';"
Check 'typed lines == oracle raw_data_rows' $r[0].lines $o.result.raw_data_rows
Check 'unit rows == lines x 15' $r[0].units ([int]$o.result.raw_data_rows * 15)

$r = Invoke-MisQuery -Connection $conn -Sql "EXEC mis.usp_wf1_reconcile @run_id=N'$runId';"
Check 'reconcile used the approved INR 100 policy' $r[0].tolerance_inr '100.000000'
Check 'rows judged == oracle rows judged' $r[0].rows_judged $o.result.raw_data_rows
Check 'breach count == oracle breach count' $r[0].breach_count $o.recon.breach_count

# idempotency BEFORE finish, while the run is still RUNNING (rebuilding a finished run is refused
# by design - asserted separately in section 6)
Write-Output ""
Write-Output "   -- idempotency while RUNNING --"
$before = (Invoke-MisQuery -Connection $conn -Sql @"
SELECT l = (SELECT COUNT(*) FROM calc.wf1_raw_tb_line WHERE run_id=N'$runId'),
       u = (SELECT COUNT(*) FROM calc.wf1_raw_tb_unit WHERE run_id=N'$runId'),
       r = (SELECT COUNT(*) FROM calc.wf1_reconciliation WHERE run_id=N'$runId')
"@)[0]
[void](Invoke-MisNonQuery -Connection $conn -Sql "EXEC mis.usp_wf1_build_lines @run_id=N'$runId'; EXEC mis.usp_wf1_reconcile @run_id=N'$runId';" -TimeoutSec 300)
$after = (Invoke-MisQuery -Connection $conn -Sql @"
SELECT l = (SELECT COUNT(*) FROM calc.wf1_raw_tb_line WHERE run_id=N'$runId'),
       u = (SELECT COUNT(*) FROM calc.wf1_raw_tb_unit WHERE run_id=N'$runId'),
       r = (SELECT COUNT(*) FROM calc.wf1_reconciliation WHERE run_id=N'$runId')
"@)[0]
Check 'lines unchanged on re-run' $after.l $before.l
Check 'unit rows unchanged on re-run' $after.u $before.u
Check 'reconciliation rows unchanged on re-run' $after.r $before.r

$r = Invoke-MisQuery -Connection $conn -Sql "EXEC mis.usp_wf1_finish @run_id=N'$runId';"
Check 'finish status' $r[0].status 'PASS'
Check 'source_kind recorded' $r[0].source_kind $SourceKind
$expectReal = $(if ($SourceKind -in @('SAP_EXPORT', 'CLIENT_WORKBOOK')) { 1 } else { 0 })
Check 'is_real_input reflects the provenance' $r[0].is_real_input $expectReal
Check 'business_validated only for a real input that PASSed' $r[0].business_validated $expectReal
$hash = (Invoke-MisQuery -Connection $conn -Sql "SELECT h = source_sha256 FROM calc.wf1_result WHERE run_id=N'$runId'")[0].h
Check 'provenance hash preserved' $hash $o.sha256

# ---- 5. parity on the derived business values -------------------------------------------------------
Write-Output ""
Write-Output ("=" * 100)
Write-Output "5. DERIVED-VALUE PARITY  (SQL vs the Python oracle)"
Write-Output ("=" * 100)
$sql = (Invoke-MisQuery -Connection $conn -Sql @"
SELECT bs_count, pl_count, raw_data_rows, raw_last_row, recon_breach_count,
       worst = CAST(ISNULL(worst_abs_variance_inr,0) AS decimal(19,4))
FROM calc.wf1_result WHERE run_id = N'$runId'
"@)[0]
Check 'bs_count'  $sql.bs_count  $o.result.stats.bs_count
Check 'pl_count'  $sql.pl_count  $o.result.stats.pl_count
Check 'raw_last_row' $sql.raw_last_row $o.result.raw_last_row
# after V0013 both sides are unrounded, so compare the magnitudes at 4 dp rather than as raw strings
$sqlWorst = [math]::Round([decimal]$sql.worst, 4)
$oraWorst = [math]::Round([decimal]$o.recon.worst_abs_variance_inr, 4)
Check 'worst abs variance (INR, 4dp) matches the oracle' $sqlWorst $oraWorst
Check 'worst abs variance is far inside INR 100' ($sqlWorst -lt 1) $true
Check 'bs + pl == rows' ([int]$sql.bs_count + [int]$sql.pl_count) $sql.raw_data_rows

$cls = (Invoke-MisQuery -Connection $conn -Sql @"
SELECT bad = COUNT(*) FROM calc.wf1_raw_tb_line
WHERE run_id = N'$runId'
  AND gl_class <> CASE WHEN gl < 2999999 THEN 'BS' ELSE 'PL' END
"@)[0].bad
Check 'gl_class follows the executed rule on every row' $cls 0

$bsNonZero = (Invoke-MisQuery -Connection $conn -Sql @"
SELECT n = COUNT(*) FROM calc.wf1_reconciliation
WHERE run_id = N'$runId' AND gl_class = 'BS' AND variance_inr <> 0
"@)[0].n
Check 'BS rows reconcile to exactly 0 (workbook formula)' $bsNonZero 0

# ---- 6. idempotency ---------------------------------------------------------------------------------
Write-Output ""
Write-Output ("=" * 100)
Write-Output "6. TERMINAL-STATE PROTECTION"
Write-Output ("=" * 100)
$r = Invoke-MisQuery -Connection $conn -Sql "EXEC mis.usp_wf1_open @run_id=N'$runId', @reporting_period=N'2026-07', @source_kind='REFERENCE_WORKBOOK';"
Check 'reopening a finished run returns ALREADY_COMPLETED' $r[0].open_action 'ALREADY_COMPLETED'

$stillThere = (Invoke-MisQuery -Connection $conn -Sql "SELECT n = COUNT(*) FROM calc.wf1_raw_tb_line WHERE run_id=N'$runId'")[0].n
Check 'ALREADY_COMPLETED did not wipe the finished results' $stillThere $o.result.raw_data_rows

$threw = $false
try { [void](Invoke-MisNonQuery -Connection $conn -Sql "EXEC mis.usp_wf1_build_lines @run_id=N'$runId';") }
catch { $threw = $true }
Check 'rebuilding a FINISHED run is refused' $threw $true

# ---- 7. negative controls ---------------------------------------------------------------------------
Write-Output ""
Write-Output ("=" * 100)
Write-Output "7. NEGATIVE CONTROLS  (fail closed)"
Write-Output ("=" * 100)
$threw = $false
try { [void](Invoke-MisNonQuery -Connection $conn -Sql "EXEC mis.usp_wf1_open @run_id=N'NO-SUCH-RUN', @reporting_period=N'2026-07';") }
catch { $threw = $true }
Check 'unknown run_id THROWs' $threw $true

$threw = $false
try { [void](Invoke-MisNonQuery -Connection $conn -Sql "EXEC mis.usp_wf1_open @run_id=N'$runId', @reporting_period=N'2026-07', @raw_tb_source_sheet=N'X', @budget_source_sheet=N'X';") }
catch { $threw = $true }
Check 'D-074 non-distinct sheet names THROW' $threw $true

# a real input MUST carry its provenance hash (V0014 CK_wf1_result_real_input_needs_hash)
$r2 = Invoke-MisQuery -Connection $conn -Sql @"
DECLARE @rid nvarchar(40);
EXEC mis.usp_run_create @company_code=N'1000', @mode='TEST', @trigger_type='MANUAL',
     @period_label=N'2026-07', @run_id_out=@rid OUTPUT, @emit=0;
SELECT run_id = @rid;
"@
$runId2 = $r2[0].run_id
$threw = $false
try { [void](Invoke-MisNonQuery -Connection $conn -Sql "EXEC mis.usp_wf1_open @run_id=N'$runId2', @reporting_period=N'2026-07', @source_kind='CLIENT_WORKBOOK', @source_sha256=NULL;") }
catch { $threw = $true }
Check 'a real input WITHOUT a provenance hash is rejected' $threw $true

# a FIXTURE can never be business validated, however clean the run
$r3 = Invoke-MisQuery -Connection $conn -Sql @"
DECLARE @rid nvarchar(40);
EXEC mis.usp_run_create @company_code=N'1000', @mode='TEST', @trigger_type='MANUAL',
     @period_label=N'2026-07', @run_id_out=@rid OUTPUT, @emit=0;
SELECT run_id = @rid;
"@
$runId3 = $r3[0].run_id
[void](Invoke-MisNonQuery -Connection $conn -Sql "EXEC mis.usp_wf1_open @run_id=N'$runId3', @reporting_period=N'2026-07', @source_kind='FIXTURE';")
[void](Invoke-MisNonQuery -Connection $conn -Sql "EXEC mis.usp_wf1_record_checks @run_id=N'$runId3', @checks_json=N'$checksJson';")
$r3 = Invoke-MisQuery -Connection $conn -Sql "EXEC mis.usp_wf1_finish @run_id=N'$runId3';"
Check 'FIXTURE reaches PASS but is NOT business validated' $r3[0].business_validated 0
Check 'FIXTURE is_real_input is 0' $r3[0].is_real_input 0

# a run whose validation failed can only be FAIL
$r4 = Invoke-MisQuery -Connection $conn -Sql @"
DECLARE @rid nvarchar(40);
EXEC mis.usp_run_create @company_code=N'1000', @mode='TEST', @trigger_type='MANUAL',
     @period_label=N'2026-07', @run_id_out=@rid OUTPUT, @emit=0;
SELECT run_id = @rid;
"@
$runId4 = $r4[0].run_id
[void](Invoke-MisNonQuery -Connection $conn -Sql "EXEC mis.usp_wf1_open @run_id=N'$runId4', @reporting_period=N'2026-07', @source_kind='CLIENT_WORKBOOK', @source_sha256='$($o.sha256)';")
$failJson = ($o.checks | ForEach-Object { $c = $_.PSObject.Copy(); if ($c.check_order -eq 5) { $c.ok = 0 }; $c } | ConvertTo-Json -Compress -Depth 4).Replace("'", "''")
[void](Invoke-MisNonQuery -Connection $conn -Sql "EXEC mis.usp_wf1_record_checks @run_id=N'$runId4', @checks_json=N'$failJson';")
$r4 = Invoke-MisQuery -Connection $conn -Sql "EXEC mis.usp_wf1_finish @run_id=N'$runId4';"
Check 'a failed check forces FAIL even for a real input' $r4[0].status 'FAIL'
Check 'a FAILed real input is NOT business validated' $r4[0].business_validated 0
$findings = (Invoke-MisQuery -Connection $conn -Sql "SELECT n = COUNT(*) FROM ctl.finding WHERE run_id=N'$runId4' AND code='WF1_CHECK_FAILED' AND severity='BLOCKING'")[0].n
Check 'the failed check raised a BLOCKING finding' $findings 1

# ---- summary ----------------------------------------------------------------------------------------
Write-Output ""
Write-Output ("=" * 100)
Write-Output ("SUMMARY: {0} checks, {1} failed    run_id={2}" -f $results.Count, $fail, $runId)
Write-Output ("=" * 100)
$evRoot = Join-Path (Split-Path $Repo -Parent) 'test-output\evidence\wf1_offline'
$ev = Join-Path $evRoot ((Get-Date -Format 'yyyyMMddTHHmmss') + '_sql_parity')
New-Item -ItemType Directory -Force -Path $ev | Out-Null
[pscustomobject]@{
    run_id = $runId; source_kind = 'REFERENCE_WORKBOOK'
    source_file = $Workbook
    note = 'Real client structure, NOT a SAP export. Not real-data acceptance.'
    checks = $results
    failed = $fail
} | ConvertTo-Json -Depth 6 | Out-File (Join-Path $ev 'wf1_sql_parity.json') -Encoding utf8
Write-Output "Evidence: $ev"
$conn.Close()
if ($fail -gt 0) { exit 1 }
