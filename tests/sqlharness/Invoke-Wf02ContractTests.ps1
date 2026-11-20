<#
Live SQL contract + failure-path tests for WF-0.2 (T2 / T5) and the runtime-login permissions on the WF-0.2 procedures.
Runs against MedreichMIS_Dev as mis_dev_app. Temporarily changes two reference rows (nature_mismatch_severity, tolerance policy) and ALWAYS restores them (asserted).
Writes <OutDir>\wf02_contract_results.json. Synthetic data only.
#>
[CmdletBinding()]
param([Parameter(Mandatory)][string]$OutDir)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Import-Module (Join-Path (Split-Path -Parent (Split-Path -Parent $here)) 'sql\tools\MisSqlClient.psm1') -Force
if (-not (Test-Path -LiteralPath $OutDir)) { New-Item -ItemType Directory -Path $OutDir | Out-Null }
$outFile = Join-Path $OutDir 'wf02_contract_results.json'
if (Test-Path -LiteralPath $outFile) { throw 'wf02_contract_results.json already exists (never overwritten)' }
$conn = New-MisConnection -ApplicationName 'MIS-Wf02ContractTests'
$tests = New-Object System.Collections.Generic.List[object]
function Rec([string]$id, [string]$name, [bool]$ok, [string]$detail) { $tests.Add([pscustomobject]@{ id = $id; name = $name; pass = $ok; detail = $detail }); Write-Host ("{0} {1,-6} {2}" -f $(if ($ok) { 'PASS' } else { 'FAIL' }), $id, $name) }
function Q([string]$sql, [hashtable]$p = @{}) { return @(Invoke-MisQuery $conn $sql $p) }
function Try-Sql([string]$sql, [hashtable]$p = @{}) { try { [void](Invoke-MisQuery $conn $sql $p); return $null } catch { return (Get-SqlExceptionText $_.Exception) } }
function Try-Runtime([string]$sql, [hashtable]$p = @{}) {
    try { [void](Invoke-MisQuery $conn ("EXECUTE AS USER = 'mis_n8n_app'; " + $sql) $p); return $null }
    catch { return (Get-SqlExceptionText $_.Exception) }
    finally { try { [void](Invoke-MisNonQuery $conn 'REVERT;') } catch { } }
}
function Stage([string]$run, [string]$src, [object[]]$rows) {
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
$HR = @('Nature', 'G/L acct', 'Short Text', 'Balance Carryforward', 'Debit rept.period', 'Credit report per.', 'Accumulated balance')
function Wf2-Run([string]$mode = 'TEST', [object[]]$rawRows = $null, [bool]$regRaw = $true, [bool]$runWf01 = $true) {
    $r = (Q 'EXEC mis.usp_run_create @company_code=''1000'', @mode=@m, @trigger_type=''CONTRACT_TEST''' @{ m = $mode })[0].run_id
    Stage $r 'FBL3N' @($HF, @(3101100, 1410, 100, '01.05.2026')); Stage $r 'KE5Z' @(, $HK); Reg $r 'FBL3N' 2; Reg $r 'KE5Z' 1
    if ($null -eq $rawRows) { $rawRows = @(, @('PL', 3101100, 't', 100, 0, 0, 100)) }
    Stage $r 'RAW_TB' (@(, $HR) + @($rawRows))
    if ($regRaw) { Reg $r 'RAW_TB' (1 + @($rawRows).Count) }
    if ($runWf01) { [void](Q 'EXEC mis.usp_wf01_run @run_id=@r' @{ r = $r }) }
    return $r
}
try {
    $e = Try-Sql 'EXEC mis.usp_wf02_run @run_id=@r' @{ r = 'NO-SUCH-RUN' }
    Rec 'W2-01' 'WF-0.2: unknown run_id is RAISED (50001)' ($e -match '50001') $e
    $r = Wf2-Run
    $x = (Q 'EXEC mis.usp_wf02_run @run_id=@r' @{ r = $r })[0]
    Rec 'W2-02' 'WF-0.2: balanced minimal RAW TB PASSes and releases (proceed=1)' ($x.status -eq 'PASS' -and $x.proceed) $x.message
    $f1 = (Q 'SELECT COUNT(*) AS n FROM ctl.finding WHERE run_id=@r AND workflow_code=''WF-0.2''' @{ r = $r })[0].n
    $x2 = (Q 'EXEC mis.usp_wf02_run @run_id=@r' @{ r = $r })[0]
    $f2 = (Q 'SELECT COUNT(*) AS n FROM ctl.finding WHERE run_id=@r AND workflow_code=''WF-0.2''' @{ r = $r })[0].n
    $en = (Q 'SELECT COUNT(*) AS n FROM calc.raw_tb_enriched WHERE run_id=@r' @{ r = $r })[0].n
    Rec 'W2-03' 'WF-0.2: re-run is idempotent (findings and enriched rows rewritten, not duplicated)' ($f1 -eq $f2 -and $en -eq 1 -and $x2.status -eq 'PASS') "findings $f1 -> $f2; enriched=$en"
    $r = Wf2-Run -mode 'PRODUCTION'
    $e = Try-Sql 'EXEC mis.usp_wf02_run @run_id=@r' @{ r = $r }
    $steps = (Q 'SELECT COUNT(*) AS n FROM run.run_step WHERE run_id=@r AND workflow_code=''WF-0.2''' @{ r = $r })[0].n
    Rec 'W2-04' 'WF-0.2: PRODUCTION mode refuses to run while nature_mismatch_severity is unset (50050); no step is started' ($e -match '50050' -and $steps -eq 0) "$e steps=$steps"
    $r = Wf2-Run -rawRows @(, @('BS', 3101100, 't', 100, 0, 0, 100))
    [void](Q "UPDATE ref.parameter SET param_value = N'BLOCKING' WHERE param_name = 'nature_mismatch_severity'")
    try { $x = (Q 'EXEC mis.usp_wf02_run @run_id=@r' @{ r = $r })[0]; $sev = (Q "SELECT severity FROM ctl.finding WHERE run_id=@r AND code='WF0_NATURE_MISMATCH'" @{ r = $r })[0].severity } finally { [void](Q "UPDATE ref.parameter SET param_value = NULL WHERE param_name = 'nature_mismatch_severity'") }
    Rec 'W2-05' 'WF-0.2: nature_mismatch_severity=BLOCKING turns a Nature disagreement into a blocking finding (FAIL)' ($sev -eq 'BLOCKING' -and $x.status -eq 'FAIL') "$sev / $($x.status)"
    $r = Wf2-Run
    [void](Q "UPDATE ref.parameter SET param_value = N'MAYBE' WHERE param_name = 'nature_mismatch_severity'")
    try { $e = Try-Sql 'EXEC mis.usp_wf02_run @run_id=@r' @{ r = $r } } finally { [void](Q "UPDATE ref.parameter SET param_value = NULL WHERE param_name = 'nature_mismatch_severity'") }
    Rec 'W2-06' 'WF-0.2: an invalid nature_mismatch_severity value is rejected (50051)' ($e -match '50051') $e
    $np = (Q "SELECT param_value FROM ref.parameter WHERE param_name='nature_mismatch_severity'")[0].param_value
    Rec 'W2-07' 'nature_mismatch_severity is restored to UNSET after the parameter tests' ($null -eq $np) 'unset'
    $r = Wf2-Run
    [void](Q "UPDATE ref.tolerance_policy SET is_active = 0 WHERE scope = 'ALL'")
    try { $e = Try-Sql 'EXEC mis.usp_wf02_run @run_id=@r' @{ r = $r } } finally { [void](Q "UPDATE ref.tolerance_policy SET is_active = 1 WHERE scope = 'ALL'") }
    $ts = (Q "SELECT st.status FROM run.run_step st WHERE st.run_id=@r AND st.workflow_code='WF-0.2'" @{ r = $r })[0].status
    Rec 'W2-08' 'WF-0.2: no active tolerance policy => the step refuses to run (50042), recorded as a technical failure' ($e -match '50042' -and $ts -eq 'FAIL') "$e / step=$ts"
    $tp = (Q "SELECT COUNT(*) AS n FROM ref.tolerance_policy WHERE scope='ALL' AND is_active=1")[0].n
    Rec 'W2-09' 'tolerance policy restored to active after the test' ($tp -eq 1) "active=$tp"
    $r = Wf2-Run -runWf01 $false
    $x = (Q 'EXEC mis.usp_wf02_run @run_id=@r' @{ r = $r })[0]
    $c = (Q "SELECT COUNT(*) AS n FROM ctl.finding WHERE run_id=@r AND code='WF0_UPSTREAM_WF01_NOT_PASSED' AND severity='BLOCKING'" @{ r = $r })[0].n
    Rec 'W2-10' 'WF-0.2: WF-0.1 never ran => WF0_UPSTREAM_WF01_NOT_PASSED, FAIL, proceed=0' ($x.status -eq 'FAIL' -and -not $x.proceed -and $c -eq 1) "$($x.status) upstream findings=$c"
    $r = Wf2-Run -regRaw $false
    $x = (Q 'EXEC mis.usp_wf02_run @run_id=@r' @{ r = $r })[0]
    $c = (Q "SELECT COUNT(*) AS n FROM ctl.finding WHERE run_id=@r AND workflow_code='WF-0.2' AND code='WF0_INPUT_FILE_MISSING'" @{ r = $r })[0].n
    Rec 'W2-11' 'WF-0.2: unregistered RAW TB file => WF0_INPUT_FILE_MISSING, FAIL' ($x.status -eq 'FAIL' -and $c -eq 1) "$($x.status) findings=$c"
    $r = Wf2-Run
    [void](Q "UPDATE run.run_input_file SET rows_in_file = 99 WHERE run_id=@r AND logical_name='RAW_TB'" @{ r = $r })
    $x = (Q 'EXEC mis.usp_wf02_run @run_id=@r' @{ r = $r })[0]
    $c = (Q "SELECT COUNT(*) AS n FROM ctl.finding WHERE run_id=@r AND workflow_code='WF-0.2' AND code='OPMIS_STG_COUNT_MISMATCH'" @{ r = $r })[0].n
    Rec 'W2-12' 'WF-0.2: staged RAW TB row count != loader count => OPMIS_STG_COUNT_MISMATCH, FAIL' ($x.status -eq 'FAIL' -and $c -eq 1) "$($x.status) findings=$c"
    $r = Wf2-Run
    [void](Q "INSERT calc.sap_source_selection (run_id, gl, profit_centre, source_code, amount, expected_source, source_decision, validation_status) VALUES (@r, 3101100, N'1410', 'KE5Z', 5, 'FBL3N', 'AUTHORITATIVE_SOURCE_USED', 'PASS')" @{ r = $r })
    $x = (Q 'EXEC mis.usp_wf02_run @run_id=@r' @{ r = $r })[0]
    $c = (Q "SELECT COUNT(*) AS n FROM ctl.finding WHERE run_id=@r AND code='WF0_DUPLICATE_AGGREGATE_KEY' AND severity='BLOCKING'" @{ r = $r })[0].n
    Rec 'W2-13' 'WF-0.2: two non-pending hand-off records for one (GL, profit centre) => WF0_DUPLICATE_AGGREGATE_KEY, FAIL' ($x.status -eq 'FAIL' -and $c -eq 1) "$($x.status) findings=$c"
    $r = Wf2-Run
    [void](Q 'EXEC mis.usp_run_begin_step @run_id=@r, @workflow_code=''WF-0.2''' @{ r = $r })
    $e = Try-Sql 'EXEC mis.usp_wf02_release @run_id=@r' @{ r = $r }
    Rec 'W2-14' 'WF-0.2: release on an incomplete step raises 50040 (fail closed)' ($e -match '50040') $e
    $r = Wf2-Run
    [void](Q 'EXEC mis.usp_run_begin_step @run_id=@r, @workflow_code=''WF-1''' @{ r = $r })
    [void](Q 'EXEC mis.usp_run_end_step @run_id=@r, @workflow_code=''WF-1'', @status=''PASS'', @proceed=1, @blocking_count=0, @info_count=0' @{ r = $r })
    $e = Try-Sql 'EXEC mis.usp_wf02_run @run_id=@r' @{ r = $r }
    Rec 'W2-15' 'WF-0.2 cannot be re-run after WF-1 completed (50030)' ($e -match '50030') $e
    $r = Wf2-Run
    $okExec = Try-Runtime 'EXEC mis.usp_wf02_run @run_id=@r;' @{ r = $r }
    Rec 'W2-16' 'mis_n8n_app can EXECUTE the WF-0.2 procedure' ($null -eq $okExec) $okExec
    $d = Try-Runtime 'SELECT TOP 1 * FROM calc.raw_tb_enriched;'
    Rec 'W2-17' 'mis_n8n_app has NO direct SELECT on calc.raw_tb_enriched' ($d -match '229|permission was denied') $d
    $left = (Q 'SELECT USER_NAME() AS u')[0].u
    Rec 'W2-18' 'session is back on mis_dev_app after the impersonation tests' ($left -eq 'mis_dev_app') $left
} finally { $conn.Dispose() }
try {
    $passed = 0; $failed = 0
    foreach ($x in $tests) { if ($x.pass) { $passed++ } else { $failed++ } }
    $summary = [ordered]@{ generated_utc = (Get-Date).ToUniversalTime().ToString('o'); total = $tests.Count; passed = $passed; failed = $failed; tests = $tests.ToArray() }
    ($summary | ConvertTo-Json -Depth 5) | Set-Content -LiteralPath $outFile -Encoding UTF8
    Write-Host ("TOTAL {0}  PASSED {1}  FAILED {2}" -f $summary.total, $summary.passed, $summary.failed)
    if ($failed -gt 0) { exit 1 }
} catch { Write-Host ("SUMMARY ERROR: " + $_.Exception.Message); exit 2 }
