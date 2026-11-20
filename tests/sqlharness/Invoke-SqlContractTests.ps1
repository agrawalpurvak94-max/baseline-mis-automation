<#
Live SQL contract tests for the foundation + WF-0.1 (T0 reference data, T2 procedure contract / idempotency / fail-closed, T5 failure paths, runtime-login permissions).
Runs against MedreichMIS_Dev as mis_dev_app; the runtime login is exercised with EXECUTE AS USER = 'mis_n8n_app' (no password needed, nothing printed).
Writes <OutDir>\contract_results.json. Synthetic data only; every test creates its own run (rows are left in place as evidence of the run).
#>
[CmdletBinding()]
param([Parameter(Mandatory)][string]$OutDir)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Import-Module (Join-Path (Split-Path -Parent (Split-Path -Parent $here)) 'sql\tools\MisSqlClient.psm1') -Force
if (-not (Test-Path -LiteralPath $OutDir)) { New-Item -ItemType Directory -Path $OutDir | Out-Null }
$outFile = Join-Path $OutDir 'contract_results.json'
if (Test-Path -LiteralPath $outFile) { throw 'contract_results.json already exists (never overwritten)' }
$conn = New-MisConnection -ApplicationName 'MIS-ContractTests'
$tests = New-Object System.Collections.Generic.List[object]
function Rec([string]$id, [string]$name, [bool]$ok, [string]$detail) { $tests.Add([pscustomobject]@{ id = $id; name = $name; pass = $ok; detail = $detail }); Write-Host ("{0} {1,-6} {2}" -f $(if ($ok) { 'PASS' } else { 'FAIL' }), $id, $name) }
function Q([string]$sql, [hashtable]$p = @{}) { return @(Invoke-MisQuery $conn $sql $p) }
function Try-Sql([string]$sql, [hashtable]$p = @{}) { try { [void](Invoke-MisQuery $conn $sql $p); return $null } catch { return (Get-SqlExceptionText $_.Exception) } }
function Try-Runtime([string]$sql, [hashtable]$p = @{}) {
    # runs $sql as the runtime user; ALWAYS reverts afterwards (an error can leave the impersonation active)
    try { [void](Invoke-MisQuery $conn ("EXECUTE AS USER = 'mis_n8n_app'; " + $sql) $p); return $null }
    catch { return (Get-SqlExceptionText $_.Exception) }
    finally { try { [void](Invoke-MisNonQuery $conn 'REVERT;') } catch { } }
}
function New-Run([string]$company = '1000') { return (Q 'EXEC mis.usp_run_create @company_code=@c, @mode=''TEST'', @trigger_type=''CONTRACT_TEST''' @{ c = $company })[0].run_id }
function Stage([string]$run, [string]$src, [object[][]]$rows) {
    $dt = New-Object System.Data.DataTable
    [void]$dt.Columns.Add('run_id', [string]); [void]$dt.Columns.Add('source_code', [string]); [void]$dt.Columns.Add('source_row', [int])
    1..50 | ForEach-Object { [void]$dt.Columns.Add(('c{0:D2}' -f $_), [string]) }
    $i = 0
    foreach ($r in $rows) { $i++; $dr = $dt.NewRow(); $dr['run_id'] = $run; $dr['source_code'] = $src; $dr['source_row'] = $i
        for ($k = 0; $k -lt $r.Count; $k++) { $dr[('c{0:D2}' -f ($k + 1))] = $(if ($null -eq $r[$k]) { [DBNull]::Value } else { [string]$r[$k] }) }
        $dt.Rows.Add($dr) }
    $bc = New-Object System.Data.SqlClient.SqlBulkCopy($conn); $bc.DestinationTableName = 'stg.sap_export_row'
    foreach ($col in $dt.Columns) { [void]$bc.ColumnMappings.Add($col.ColumnName, $col.ColumnName) }
    $bc.WriteToServer($dt); $bc.Close()
}
function Reg([string]$run, [string]$src, $n) { [void](Q 'EXEC mis.usp_run_register_file @run_id=@r, @logical_name=@l, @file_name=@f, @sha256=@s, @bytes=0, @rows_in_file=@n, @storage_zone=''TEST''' @{ r = $run; l = $src; f = "t_$src"; s = ('0' * 64); n = $n }) }
$HF = @('G/L Acct', 'Profit Ctr', 'Amount in Local Crcy', 'Pstng Date'); $HK = @('Account', 'Profit Ctr', 'In PCLC')
function Good-Run() {
    $r = New-Run
    Stage $r 'FBL3N' @(, $HF) ; Stage $r 'KE5Z' @(, $HK)
    return $r
}
try {
    # ---- T0 reference data and objects ------------------------------------------------------------------------------------------------
    $db = (Q 'SELECT DB_NAME() AS d, SUSER_SNAME() AS l')[0]
    Rec 'T0-01' 'connected to MedreichMIS_Dev as mis_dev_app (never to Inventory)' ($db.d -eq 'MedreichMIS_Dev' -and $db.l -eq 'mis_dev_app') "$($db.d) / $($db.l)"
    $pc = Q "SELECT STRING_AGG(code, ',') WITHIN GROUP (ORDER BY position_no) AS s, COUNT(*) AS n FROM ref.approved_profit_centre p JOIN ref.ref_version v ON v.version_id = p.version_id AND v.is_active = 1"
    Rec 'T0-02' '15 approved profit centres in the client order' ($pc[0].n -eq 15 -and $pc[0].s -eq '1410,1120,1130,1150,1460,1700,1715,1799,1000,1010,1900,1910,1170,1180,1510') $pc[0].s
    $ke = Q "SELECT COUNT(*) AS n, MIN(gl) AS lo, MAX(gl) AS hi, SUM(CASE WHEN gl = 7401000 THEN 1 ELSE 0 END) AS has7401 FROM ref.ke5z_gl_route r JOIN ref.ref_version v ON v.version_id = r.version_id AND v.is_active = 1"
    Rec 'T0-03' 'KE5Z GL master = 14 GLs, 7401000 NOT a member (D-094)' ($ke[0].n -eq 14 -and $ke[0].has7401 -eq 0 -and $ke[0].lo -eq 7101100 -and $ke[0].hi -eq 7409000) "n=$($ke[0].n)"
    $tp = Q "SELECT scope, value, unit, is_active FROM ref.tolerance_policy WHERE is_active = 1"
    Rec 'T0-04' 'one active tolerance policy: ALL = 100 INR' (@($tp).Count -eq 1 -and $tp[0].scope -eq 'ALL' -and [decimal]$tp[0].value -eq 100 -and $tp[0].unit -eq 'INR') "$($tp[0].scope) $($tp[0].value) $($tp[0].unit)"
    $ns = Q "SELECT param_value FROM ref.parameter WHERE param_name = 'nature_mismatch_severity'"
    Rec 'T0-05' 'nature_mismatch_severity exists and is UNSET (OQ-D1-1 open)' (@($ns).Count -eq 1 -and $null -eq $ns[0].param_value) 'unset'
    $ws = Q "SELECT COUNT(*) AS n FROM ref.workflow_step"
    Rec 'T0-06' '8 ordered workflow steps' ($ws[0].n -eq 8) "n=$($ws[0].n)"
    $al = Q "SELECT COUNT(DISTINCT source_code + field_code) AS n FROM ref.sap_header_alias"
    Rec 'T0-07' 'header aliases cover FBL3N (5 fields), KE5Z (5 fields) and RAW TB (8 fields)' ($al[0].n -eq 18) "n=$($al[0].n)"
    $mis = Q "SELECT o.type_desc, COUNT(*) AS n FROM sys.objects o WHERE o.schema_id = SCHEMA_ID('mis') AND o.is_ms_shipped = 0 GROUP BY o.type_desc"
    $tabInMis = @($mis | Where-Object { $_.type_desc -eq 'USER_TABLE' }).Count
    Rec 'T0-08' 'schema mis (runtime surface) contains no tables' ($tabInMis -eq 0) (($mis | ForEach-Object { "$($_.type_desc)=$($_.n)" }) -join ', ')
    $jr = Q "SELECT COUNT(*) AS n, COUNT(DISTINCT file_name) AS d FROM ctl.schema_migration WHERE kind = 'VERSIONED'"
    $dir = @(Get-ChildItem -LiteralPath (Join-Path (Split-Path -Parent (Split-Path -Parent $here)) 'sql\migrations') -Filter 'V*.sql').Count
    Rec 'T0-09' 'migration journal: one row per versioned migration file, no duplicates' ($jr[0].n -eq $dir -and $jr[0].d -eq $dir) "journal=$($jr[0].n) files=$dir"

    # ---- T2 procedure contract ---------------------------------------------------------------------------------------------------------
    $e = Try-Sql 'EXEC mis.usp_wf01_run @run_id=@r' @{ r = 'NO-SUCH-RUN' }
    Rec 'T2-01' 'unknown run_id is RAISED (50001), not returned' ($e -match '50001') $e
    $r = New-Run; Reg $r 'FBL3N' 1
    $e = Try-Sql 'EXEC mis.usp_run_register_file @run_id=@r, @logical_name=''FBL3N'', @file_name=''x'', @sha256=@s, @bytes=0' @{ r = $r; s = ('1' * 64) }
    Rec 'T2-02' 'an input file cannot be registered twice for a run (immutability, 50020)' ($e -match '50020') $e
    $r = Good-Run; Reg $r 'FBL3N' 1; Reg $r 'KE5Z' 1
    $e = Try-Sql 'EXEC mis.usp_wf01_finish @run_id=@r' @{ r = $r }
    Rec 'T2-03' 'finish refuses to run when a required sub-step was not executed (50031 not RUNNING)' ($e -match '5003[01]|50040') $e
    [void](Q 'EXEC mis.usp_run_begin_step @run_id=@r, @workflow_code=''WF-0.1''' @{ r = $r })
    $e = Try-Sql 'EXEC mis.usp_wf01_finish @run_id=@r' @{ r = $r }
    Rec 'T2-04' 'fail closed: finish on an incomplete WF-0.1 raises 50040 and never returns PASS' ($e -match '50040') $e
    $r = Good-Run; Reg $r 'FBL3N' 1; Reg $r 'KE5Z' 1
    $res1 = (Q 'EXEC mis.usp_wf01_run @run_id=@r' @{ r = $r })[0]
    $f1 = (Q "SELECT COUNT(*) AS n FROM ctl.finding WHERE run_id=@r" @{ r = $r })[0].n
    $res2 = (Q 'EXEC mis.usp_wf01_run @run_id=@r' @{ r = $r })[0]
    $f2 = (Q "SELECT COUNT(*) AS n FROM ctl.finding WHERE run_id=@r" @{ r = $r })[0].n
    Rec 'T2-05' 'result set carries the fixed contract columns' (($res1.PSObject.Properties.Name -join ',') -eq 'status,proceed,blocking_count,info_count,rows_in,rows_out,message') ($res1.PSObject.Properties.Name -join ',')
    Rec 'T2-06' 'idempotent: re-running WF-0.1 for the same run rewrites (does not duplicate) findings and the step row' ($f1 -eq $f2 -and $res1.status -eq $res2.status -and (Q "SELECT COUNT(*) AS n FROM run.run_step WHERE run_id=@r AND workflow_code='WF-0.1'" @{ r = $r })[0].n -eq 1) "findings $f1 -> $f2"
    $r2 = Good-Run; Reg $r2 'FBL3N' 1; Reg $r2 'KE5Z' 1
    [void](Q 'EXEC mis.usp_run_begin_step @run_id=@r, @workflow_code=''WF-0.2''' @{ r = $r2 })
    [void](Q 'EXEC mis.usp_run_end_step @run_id=@r, @workflow_code=''WF-0.2'', @status=''PASS'', @proceed=1, @blocking_count=0, @info_count=0' @{ r = $r2 })
    $e = Try-Sql 'EXEC mis.usp_wf01_run @run_id=@r' @{ r = $r2 }
    Rec 'T2-07' 'a step cannot be re-run after a downstream step completed (50030)' ($e -match '50030') $e
    $e = Try-Sql 'EXEC mis.usp_run_create @company_code=''1000'', @mode=''BOGUS''' @{}
    Rec 'T2-08' 'invalid run mode is rejected (50003)' ($e -match '50003') $e
    $e = Try-Sql 'EXEC mis.usp_run_create @company_code=''1000'', @fy_start=''2026-04-01''' @{}
    Rec 'T2-09' 'fy_start without period_end is rejected (50004)' ($e -match '50004') $e
    $rid = (Q 'EXEC mis.usp_run_create @company_code=''1000''')[0].run_id
    Rec 'T2-10' 'run id format MED-MIS-YYYYMMDD-HHMMSS-<rand6> minted in SQL' ($rid -match '^MED-MIS-\d{8}-\d{6}-[0-9a-f]{6}$') $rid
    $pins = (Q 'SELECT COUNT(*) AS n FROM run.run_version_pin WHERE run_id=@r' @{ r = $rid })[0].n
    Rec 'T2-11' 'every active reference version is pinned at run creation' ($pins -eq 2) "pins=$pins"

    $r = Good-Run; Reg $r 'FBL3N' 1; Reg $r 'KE5Z' 1
    [void](Q 'EXEC mis.usp_wf01_run @run_id=@r, @n8n_execution_id=@x' @{ r = $r; x = '987654' })
    $got = (Q "SELECT n8n_execution_id AS x FROM run.run_step WHERE run_id=@r AND workflow_code='WF-0.1'" @{ r = $r })[0].x
    Rec 'T2-12' 'the calling n8n execution id is recorded on the run step (lineage)' ($got -eq '987654') "$got"
    $r = Good-Run; Reg $r 'FBL3N' 1; Reg $r 'KE5Z' 1
    [void](Q 'EXEC mis.usp_wf01_run @run_id=@r, @n8n_execution_id=@x' @{ r = $r; x = 'undefined' })
    $got = (Q "SELECT n8n_execution_id AS x FROM run.run_step WHERE run_id=@r AND workflow_code='WF-0.1'" @{ r = $r })[0].x
    Rec 'T2-13' 'a blank / undefined execution id is stored as NULL, never invented' ($null -eq $got) "$got"

    # ---- T5 failure paths --------------------------------------------------------------------------------------------------------------
    $r = New-Run; Stage $r 'FBL3N' @(, $HF); Stage $r 'KE5Z' @(, $HK); Reg $r 'KE5Z' 1
    $x = (Q 'EXEC mis.usp_wf01_run @run_id=@r' @{ r = $r })[0]
    $c = (Q "SELECT COUNT(*) AS n FROM ctl.finding WHERE run_id=@r AND code='WF0_INPUT_FILE_MISSING' AND severity='BLOCKING'" @{ r = $r })[0].n
    Rec 'T5-01' 'unregistered FBL3N file => WF0_INPUT_FILE_MISSING, status FAIL, proceed=0' ($x.status -eq 'FAIL' -and -not $x.proceed -and $c -eq 1) "$($x.status) findings=$c"
    $r = New-Run; Stage $r 'FBL3N' @($HF, @(3101100, 1410, 5, '01.05.2026')); Stage $r 'KE5Z' @(, $HK); Reg $r 'FBL3N' 5; Reg $r 'KE5Z' 1
    $x = (Q 'EXEC mis.usp_wf01_run @run_id=@r' @{ r = $r })[0]
    $c = (Q "SELECT COUNT(*) AS n FROM ctl.finding WHERE run_id=@r AND code='OPMIS_STG_COUNT_MISMATCH'" @{ r = $r })[0].n
    Rec 'T5-02' 'staged row count != loader row count => OPMIS_STG_COUNT_MISMATCH, FAIL' ($x.status -eq 'FAIL' -and $c -eq 1) "$($x.status) mismatch findings=$c"
    $r = New-Run; Stage $r 'FBL3N' @($HF, @(3101100, 1410, 5, '01.05.2026')); Stage $r 'KE5Z' @(, $HK); Reg $r 'FBL3N' $null; Reg $r 'KE5Z' 1
    $x = (Q 'EXEC mis.usp_wf01_run @run_id=@r' @{ r = $r })[0]
    Rec 'T5-03' 'rows_in_file not supplied => completeness cannot be asserted => FAIL (fail closed)' ($x.status -eq 'FAIL') $x.status
    $r = New-Run; Stage $r 'FBL3N' @($HF, @(3101100, 1410, 5, '01.05.2026')); Stage $r 'KE5Z' @($HK, @(7101100, 1410, 2)); Reg $r 'FBL3N' 2; Reg $r 'KE5Z' 2
    $x = (Q 'EXEC mis.usp_wf01_run @run_id=@r' @{ r = $r })[0]
    Rec 'T5-04' 'a clean minimal run PASSes, proceed=1, and the step row agrees' ($x.status -eq 'PASS' -and $x.proceed -and (Q "SELECT status FROM run.run_step WHERE run_id=@r AND workflow_code='WF-0.1'" @{ r = $r })[0].status -eq 'PASS') $x.message
    $r = New-Run; Stage $r 'FBL3N' @($HF, @(3101100, 1410, 5, '01.05.2026')); Stage $r 'KE5Z' @($HK, @(7101100, 1410, 2)); Reg $r 'FBL3N' 2; Reg $r 'KE5Z' 2
    [void](Q "DELETE FROM run.run_version_pin WHERE run_id=@r AND ref_type='ke5z_gl_route'" @{ r = $r })
    $e = Try-Sql 'EXEC mis.usp_wf01_run @run_id=@r' @{ r = $r }
    $st = (Q 'SELECT state FROM run.run WHERE run_id=@r' @{ r = $r })[0].state
    $ss = (Q "SELECT status FROM run.run_step WHERE run_id=@r AND workflow_code='WF-0.1'" @{ r = $r })[0].status
    Rec 'T5-05' 'technical failure (missing pinned reference) is RAISED, step=FAIL, run=FAILED_TECHNICAL' ($e -match '50041' -and $st -eq 'FAILED_TECHNICAL' -and $ss -eq 'FAIL') "$st / $ss"
    $r = New-Run; Stage $r 'FBL3N' @($HF, @(3101100, 1410, 5, '01.05.2026')); Stage $r 'KE5Z' @($HK, @(7101100, 1410, 2)); Reg $r 'FBL3N' 2; Reg $r 'KE5Z' 2
    $x = (Q 'EXEC mis.usp_wf01_run @run_id=@r' @{ r = $r })[0]
    $bad = Try-Sql "INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source, message) VALUES (@r, 'WF-0.1', 'X', 1, 'T', 'FATAL', 'T', 'x')" @{ r = $r }
    Rec 'T5-06' 'the findings table rejects an unknown severity (check constraint)' ($bad -match '547') $bad

    # ---- runtime login (mis_n8n_app) -----------------------------------------------------------------------------------------------------
    $r = Good-Run; Reg $r 'FBL3N' 1; Reg $r 'KE5Z' 1
    $rt = Q @"
EXECUTE AS USER = 'mis_n8n_app';
DECLARE @who sysname = USER_NAME();
SELECT @who AS who;
REVERT;
"@
    Rec 'RT-01' 'impersonation of the runtime user works (permissions are testable without its password)' ($rt[0].who -eq 'mis_n8n_app') $rt[0].who
    $okExec = Try-Runtime 'EXEC mis.usp_wf01_run @run_id=@r;' @{ r = $r }
    Rec 'RT-02' 'mis_n8n_app can EXECUTE the workflow procedure (ownership chaining across schemas)' ($null -eq $okExec) $okExec
    foreach ($t in 'stg.sap_export_row', 'ref.parameter', 'run.run', 'ctl.finding', 'calc.sap_aggregate') {
        $d = Try-Runtime "SELECT TOP 1 * FROM $t;"
        Rec ('RT-03-' + $t) "mis_n8n_app has NO direct SELECT on $t" ($d -match '229|The SELECT permission was denied') $d
    }
    $d = Try-Runtime 'DELETE FROM ctl.finding;'
    Rec 'RT-04' 'mis_n8n_app cannot DELETE from ctl.finding' ($d -match '229|permission was denied') $d
    $d = Try-Runtime 'CREATE TABLE dbo.should_not_exist (a int);'
    Rec 'RT-05' 'mis_n8n_app cannot create objects' ($d -match '262|permission denied|CREATE TABLE permission') $d
    $left = (Q "SELECT USER_NAME() AS u")[0].u
    Rec 'RT-06' 'session is back on mis_dev_app after the impersonation tests' ($left -eq 'mis_dev_app') $left
} finally {
    $conn.Dispose()
}
try {
    $passed = 0; $failed = 0
    foreach ($x in $tests) { if ($x.pass) { $passed++ } else { $failed++ } }
    $summary = [ordered]@{ generated_utc = (Get-Date).ToUniversalTime().ToString('o'); total = $tests.Count; passed = $passed; failed = $failed; tests = $tests.ToArray() }
    ($summary | ConvertTo-Json -Depth 5) | Set-Content -LiteralPath $outFile -Encoding UTF8
    Write-Host ("TOTAL {0}  PASSED {1}  FAILED {2}" -f $summary.total, $summary.passed, $summary.failed)
    if ($failed -gt 0) { exit 1 }
} catch { Write-Host ("SUMMARY ERROR: " + $_.Exception.Message + " @ " + $_.InvocationInfo.PositionMessage); exit 2 }
