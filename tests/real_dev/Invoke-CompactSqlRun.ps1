<#
OFFLINE proof of the COMPACT workflows' SQL contract (DL-034) on the real data, as mis_dev_app: executes EXACTLY the SQL calls MIS-WF-0.1 v2 / MIS-WF-0.2 v2 make,
in the same order and with the same inputs (the File Service metadata of the three files; the Workbook Builder intake responses recorded in <IntakeDir>), under a
fresh run labelled -Label. Then the negative paths at SQL level. Writes <OutDir>\compact_run.json (+ payload.json). Counts SQL round trips. Prints no secrets.
#>
[CmdletBinding()]
param([Parameter(Mandatory)][string]$IntakeDir, [Parameter(Mandatory)][string]$Period, [Parameter(Mandatory)][string]$OutDir, [Parameter(Mandatory)][string]$Label,
      [string]$Mode = 'TEST', [string]$Classification = 'REAL_DEV', [string]$InputDir = 'C:\Medreich-Replica\files\MedreichMIS\Input')
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Import-Module (Join-Path (Split-Path -Parent (Split-Path -Parent $here)) 'sql\tools\MisSqlClient.psm1') -Force
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$sum = Get-Content (Join-Path $IntakeDir 'intake_summary.json') -Raw | ConvertFrom-Json
$conn = New-MisConnection -ApplicationName 'MIS-CompactSqlRun'
$log = [ordered]@{ label = $Label; period = $Period; mode = $Mode; calls = New-Object System.Collections.ArrayList; negative = [ordered]@{} }
$script:rt = 0
function Q([string]$name, [string]$sql, [hashtable]$p = @{}) {
    $t = [Diagnostics.Stopwatch]::StartNew(); $script:rt++
    $r = @(Invoke-MisQuery $conn $sql $p -TimeoutSec 900)
    $row = if ($r.Length -gt 0) { $r[-1] } else { $null }
    [void]$log.calls.Add([ordered]@{ call = $name; ms = $t.ElapsedMilliseconds; rows = $r.Length; status = $(if ($row) { $row.status } else { $null }); action = $(if ($row -and $row.PSObject.Properties['action']) { $row.action } else { $null }) })
    Write-Host ("{0,-40} {1,6} ms  rows={2} {3}" -f $name, $t.ElapsedMilliseconds, $r.Length, $(if ($row) { (($row.PSObject.Properties | Where-Object { $_.Name -notin 'payload','expected_json' } | Select-Object -First 9 | ForEach-Object { "$($_.Name)=$($_.Value)" }) -join ' ') } else { '' }))
    return ,$r
}
function Expect-Throw([string]$name, [string]$sql, [hashtable]$p, [string]$code) {
    try { [void](Invoke-MisQuery $conn $sql $p -TimeoutSec 900); $log.negative[$name] = [ordered]@{ ok = $false; detail = 'no error raised' } }
    catch { $m = $_.Exception.Message; $log.negative[$name] = [ordered]@{ ok = ($m -match $code); detail = $m.Substring(0, [Math]::Min(300, $m.Length)) } }
    Write-Host ("NEG {0,-46} {1}" -f $name, $(if ($log.negative[$name].ok) { 'PASS' } else { 'FAIL ' + $log.negative[$name].detail }))
}
function Inputs([string]$period, [string[]]$missing = @()) {
    $a = foreach ($k in @(@('FBL3N','FBL3N'), @('KE5Z','KE5Z'), @('RAW_TB','RAWTB'))) {
        $fn = "MIS_$($k[1])_$period.xlsx"; $p = Join-Path $InputDir $fn
        if ((Test-Path $p) -and ($missing -notcontains $k[0])) { [ordered]@{ logical_name = $k[0]; file_name = $fn; http_status = 200; sha256 = (Get-FileHash $p -Algorithm SHA256).Hash.ToLower(); size = (Get-Item $p).Length } }
        else { [ordered]@{ logical_name = $k[0]; file_name = $fn; http_status = 404; sha256 = $null; size = $null } }
    }
    return (ConvertTo-Json @($a) -Compress)
}
$OPEN_SQL = 'EXEC mis.usp_wf01_open_submission @period_code=@p, @mode=@m, @data_classification=@c, @inputs_json=@i, @submission_label=@l, @n8n_execution_id=N''offline'''
try {
    $intake = @{ FBL3N = Get-Content (Join-Path $IntakeDir 'intake_FBL3N.json') -Raw; KE5Z = Get-Content (Join-Path $IntakeDir 'intake_KE5Z.json') -Raw; RAW_TB = Get-Content (Join-Path $IntakeDir 'intake_RAWTB.json') -Raw }
    # ---------------- WF-0.1 v2: the SQL calls in node order ----------------
    $open = Q 'Open Submission' $OPEN_SQL @{ p = $Period; m = $Mode; c = $Classification; i = (Inputs $Period); l = $Label }
    $run = $open[0].run_id; $log.run_id = $run
    if (@($open | Where-Object { $_.action -eq 'RUN' }).Count -ne 2) { throw "expected 2 RUN rows (FBL3N, KE5Z), got: $(@($open | ForEach-Object { $_.action }) -join ',')" }
    foreach ($row in $open) { [void](Q ("Stage SAP Input [" + $row.logical_name + "]") 'EXEC mis.usp_stage_input_file @run_id=@r, @logical_name=@n, @intake_json=@j' @{ r = $run; n = $row.logical_name; j = $intake[$row.logical_name] }) }
    [void](Q 'Clean + Validate FBL3N' 'EXEC mis.usp_run_begin_step @run_id=@r, @workflow_code=''WF-0.1'', @n8n_execution_id=N''offline''; EXEC mis.usp_wf01_load_fbl3n @run_id=@r' @{ r = $run })
    [void](Q 'Clean + Validate KE5Z' 'EXEC mis.usp_wf01_load_ke5z @run_id=@r' @{ r = $run })
    [void](Q 'Validate Rows + Run Context' 'EXEC mis.usp_wf01_validate @run_id=@r' @{ r = $run })
    [void](Q 'Aggregate + Build Clean Source' 'EXEC mis.usp_wf01_aggregate @run_id=@r, @emit=0; EXEC mis.usp_wf01_select_source @run_id=@r' @{ r = $run })
    $fin = Q 'Finish WF-0.1' 'EXEC mis.usp_wf01_finish_result @run_id=@r' @{ r = $run }
    $log.wf01_result = $fin[0] | Select-Object *
    $log.wf01_round_trips = $script:rt
    # ---------------- WF-0.2 v2 ----------------
    $rt0 = $script:rt
    $o2 = Q 'Open WF-0.2' 'EXEC mis.usp_wf02_open @run_id=@r, @wf01_message=@m' @{ r = $run; m = [string]$fin[0].message }
    if ($o2[0].route -ne 'RUN') { throw "expected route RUN, got $($o2[0].route)" }
    [void](Q 'Stage RAW TB' 'EXEC mis.usp_stage_input_file @run_id=@r, @logical_name=''RAW_TB'', @intake_json=@j' @{ r = $run; j = $intake['RAW_TB'] })
    [void](Q 'Clean + Validate RAW TB' 'EXEC mis.usp_run_begin_step @run_id=@r, @workflow_code=''WF-0.2'', @n8n_execution_id=N''offline''; EXEC mis.usp_wf02_load_raw_tb @run_id=@r' @{ r = $run })
    [void](Q 'Validate Aggregated Source + Build Lookup' 'EXEC mis.usp_wf02_validate_join @run_id=@r' @{ r = $run })
    [void](Q 'Enrich RAW TB + Reconcile' 'EXEC mis.usp_wf02_enrich @run_id=@r' @{ r = $run })
    $pl = Q 'Release Gate + Build Output Payload' 'EXEC mis.usp_wf02_release_and_payload @run_id=@r' @{ r = $run }
    [IO.File]::WriteAllText((Join-Path $OutDir 'payload.json'), [string]$pl[0].payload, (New-Object Text.UTF8Encoding($false)))
    [IO.File]::WriteAllText((Join-Path $OutDir 'expected.json'), [string]$pl[0].expected_json, (New-Object Text.UTF8Encoding($false)))
    $log.payload_counts = $pl[0] | Select-Object run_id, data_rows, aggregated_rows, finding_rows, pl_rows, recon_pass, recon_fail, proceed, tolerance_inr, output_file_name
    $log.wf02_round_trips_before_publication = $script:rt - $rt0
    # ---------------- duplicates / routing (positive) ----------------
    $dup = Q 'Open Submission (duplicate)' $OPEN_SQL @{ p = $Period; m = $Mode; c = $Classification; i = (Inputs $Period); l = $Label }
    $log.duplicate = [ordered]@{ ok = ($dup.Length -eq 1 -and $dup[0].action -eq 'ALREADY_COMPLETED' -and $dup[0].run_id -eq $run -and $dup[0].status -eq 'PASS'); action = $dup[0].action; run_id = $dup[0].run_id }
    $o2b = Q 'Open WF-0.2 (completed, unpublished)' 'EXEC mis.usp_wf02_open @run_id=@r, @wf01_message=N''x''' @{ r = $run }
    $log.publish_route = [ordered]@{ ok = ($o2b[0].route -eq 'PUBLISH'); route = $o2b[0].route }
    $plb = Q 'Release Gate + Build Output Payload (again)' 'EXEC mis.usp_wf02_release_and_payload @run_id=@r' @{ r = $run }
    $log.payload_idempotent = [ordered]@{ ok = ([string]$plb[0].payload -eq [string]$pl[0].payload); }
    # ---------------- negative paths at SQL level ----------------
    $bad = Q 'Open Submission (invalid period 2026-13)' $OPEN_SQL @{ p = '2026-13'; m = $Mode; c = $Classification; i = (Inputs '2026-13'); l = $Label }
    $log.negative['invalid period -> REQUEST_INVALID, no run'] = [ordered]@{ ok = ($bad[0].action -eq 'REQUEST_INVALID' -and $bad[0].status -eq 'FAIL' -and -not $bad[0].run_id); detail = [string]$bad[0].message }
    $miss = Q 'Open Submission (missing files 2026-09)' $OPEN_SQL @{ p = '2026-09'; m = $Mode; c = $Classification; i = (Inputs '2026-09'); l = $Label }
    $log.negative['missing files -> INPUT_MISSING, no run'] = [ordered]@{ ok = ($miss[0].action -eq 'INPUT_MISSING' -and -not $miss[0].run_id -and ([string]$miss[0].message) -match 'MIS_FBL3N_2026-09.xlsx \(HTTP 404\)'); detail = [string]$miss[0].message }
    $bm = Q 'Open Submission (bad mode)' $OPEN_SQL @{ p = $Period; m = 'LIVE'; c = $Classification; i = (Inputs $Period); l = $Label }
    $log.negative['invalid mode -> REQUEST_INVALID'] = [ordered]@{ ok = ($bm[0].action -eq 'REQUEST_INVALID'); detail = [string]$bm[0].message }
    Expect-Throw 'bad submission label -> 50064' $OPEN_SQL @{ p = $Period; m = $Mode; c = $Classification; i = (Inputs $Period); l = 'bad label!' } 'submission_label may only contain'
    Expect-Throw 'wrong file staged as FBL3N -> 50103' 'EXEC mis.usp_stage_input_file @run_id=@r, @logical_name=''FBL3N'', @intake_json=@j' @{ r = $run; j = $intake['KE5Z'] } 'Input identity check failed'
    Expect-Throw 'intake not JSON -> 50101' 'EXEC mis.usp_stage_input_file @run_id=@r, @logical_name=''FBL3N'', @intake_json=N''<html>502</html>''' @{ r = $run } 'intake_json is not valid JSON'
    # partial input failure (the two SAP files are parallel items in n8n): FBL3N failed, KE5Z staged -> the guard raises BEFORE WF-0.1 starts; the same submission is then retried
    $g = Q 'Open Submission (guard test, new label)' $OPEN_SQL @{ p = $Period; m = $Mode; c = $Classification; i = (Inputs $Period); l = ($Label + '-guard') }
    $grun = $g[0].run_id; $log.guard_run_id = $grun
    [void](Q 'Stage SAP Input [KE5Z only]' 'EXEC mis.usp_stage_input_file @run_id=@r, @logical_name=''KE5Z'', @intake_json=@j' @{ r = $grun; j = $intake['KE5Z'] })
    Expect-Throw 'guard: FBL3N missing -> raises before WF-0.1 starts' 'EXEC mis.usp_wf01_assert_inputs_staged @run_id=@r' @{ r = $grun } 'FBL3N \(not registered\)'
    $steps0 = @(Invoke-MisQuery $conn 'SELECT COUNT(*) AS n FROM run.run_step WHERE run_id=@r' @{ r = $grun })[0].n
    $log.negative['guard raised before any step was started'] = [ordered]@{ ok = ($steps0 -eq 0); detail = "run_step rows: $steps0" }
    $again = Q 'Open Submission (retry same submission)' $OPEN_SQL @{ p = $Period; m = $Mode; c = $Classification; i = (Inputs $Period); l = ($Label + '-guard') }
    $log.negative['same submission is retryable (reused run, action RUN)'] = [ordered]@{ ok = ($again[0].run_id -eq $grun -and $again[0].action -eq 'RUN' -and [bool]$again[0].reused); detail = "$($again[0].run_id) $($again[0].action)" }
    [void](Q 'Stage SAP Input [FBL3N retry]' 'EXEC mis.usp_stage_input_file @run_id=@r, @logical_name=''FBL3N'', @intake_json=@j' @{ r = $grun; j = $intake['FBL3N'] })
    [void](Q 'Stage SAP Input [KE5Z retry, idempotent]' 'EXEC mis.usp_stage_input_file @run_id=@r, @logical_name=''KE5Z'', @intake_json=@j' @{ r = $grun; j = $intake['KE5Z'] })
    $ok = @(Invoke-MisQuery $conn 'EXEC mis.usp_wf01_assert_inputs_staged @run_id=@r; SELECT 1 AS passed' @{ r = $grun })
    $log.negative['guard passes once both files are staged'] = [ordered]@{ ok = ($ok.Length -ge 0); detail = 'no error raised' }
    $blk = Q 'Open WF-0.2 (no WF-0.1 run)' 'EXEC mis.usp_wf02_open @run_id=NULL, @wf01_message=N''Input file(s) missing''' @{}
    $log.negative['WF-0.2 without a released WF-0.1 -> BLOCKED'] = [ordered]@{ ok = ($blk[0].action -eq 'BLOCKED' -and $blk[0].status -eq 'FAIL' -and $blk[0].route -eq 'DONE'); detail = [string]$blk[0].message }
    $sha = [string](Get-Content (Join-Path $OutDir 'expected.json') -Raw).Length
    Expect-Throw 'unverified upload (sha mismatch) -> FAILED record + 50110' 'EXEC mis.usp_wf02_record_publication @run_id=@r, @output_file_name=@f, @builder_file_name=@f, @builder_sha256=@s, @builder_bytes=100, @builder_validation_passed=1, @upload_http_status=201, @upload_sha256=@s2, @upload_bytes=100, @open_action=''RUN''' @{ r = $run; f = [string]$pl[0].output_file_name; s = ('a' * 64); s2 = ('b' * 64) } 'Workbook NOT published'
    Expect-Throw 'name exists (409) -> FAILED record + 50110' 'EXEC mis.usp_wf02_record_publication @run_id=@r, @output_file_name=@f, @builder_file_name=@f, @builder_sha256=@s, @builder_bytes=100, @builder_validation_passed=1, @upload_http_status=409, @upload_sha256=NULL, @upload_bytes=NULL, @open_action=''RUN''' @{ r = $run; f = [string]$pl[0].output_file_name; s = ('a' * 64) } 'Workbook NOT published'
    Expect-Throw 'builder name differs from SQL name -> 50110' 'EXEC mis.usp_wf02_record_publication @run_id=@r, @output_file_name=@f, @builder_file_name=N''other.xlsx'', @builder_sha256=@s, @builder_bytes=100, @builder_validation_passed=1, @upload_http_status=201, @upload_sha256=@s, @upload_bytes=100, @open_action=''RUN''' @{ r = $run; f = [string]$pl[0].output_file_name; s = ('a' * 64) } 'Workbook NOT published'
    Expect-Throw 'builder validation not passed -> 50110' 'EXEC mis.usp_wf02_record_publication @run_id=@r, @output_file_name=@f, @builder_file_name=@f, @builder_sha256=@s, @builder_bytes=100, @builder_validation_passed=0, @upload_http_status=201, @upload_sha256=@s, @upload_bytes=100, @open_action=''RUN''' @{ r = $run; f = [string]$pl[0].output_file_name; s = ('a' * 64) } 'Workbook NOT published'
    $after = Q 'Open WF-0.2 (after failed publications)' 'EXEC mis.usp_wf02_open @run_id=@r, @wf01_message=N''x''' @{ r = $run }
    $log.negative['failed publications never count as published (route stays PUBLISH)'] = [ordered]@{ ok = ($after[0].route -eq 'PUBLISH' -and -not [bool]$after[0].published); detail = $after[0].route }
} finally { $conn.Dispose() }
$log.round_trips_total = $script:rt
$log.all_negative_ok = -not ($log.negative.Values | Where-Object { -not $_.ok })
($log | ConvertTo-Json -Depth 6) | Set-Content (Join-Path $OutDir 'compact_run.json') -Encoding UTF8
Write-Host "run $($log.run_id)  WF-0.1 round trips $($log.wf01_round_trips)  WF-0.2 (to payload) $($log.wf02_round_trips_before_publication)  duplicate_ok=$($log.duplicate.ok) publish_route_ok=$($log.publish_route.ok) negative_ok=$($log.all_negative_ok)"
