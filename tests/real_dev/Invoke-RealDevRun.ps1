<#
Loads ONE period's real input files into MedreichMIS_Dev (as mis_dev_app) through the production path - open run for the declared period (idempotent per submission),
register files, stage the builder-intake batches (mis.usp_stage_rows_batch) - and executes the WF-0.1 / WF-0.2 stages ONE PROCEDURE PER STAGE (as the rebuilt n8n
workflows do), then the output payload. Real-data runs are classified REAL_DEV. Writes <OutDir>\run.json + payload.json. Prints counts, never secrets.
#>
[CmdletBinding()]
param([Parameter(Mandatory)][string]$IntakeDir, [Parameter(Mandatory)][string]$Period, [Parameter(Mandatory)][string]$OutDir,
      [string]$Classification = 'REAL_DEV', [string]$Tag = 'run')
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Import-Module (Join-Path (Split-Path -Parent (Split-Path -Parent $here)) 'sql\tools\MisSqlClient.psm1') -Force
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$sum = Get-Content (Join-Path $IntakeDir 'intake_summary.json') -Raw | ConvertFrom-Json
$conn = New-MisConnection -ApplicationName 'MIS-RealDevRun'
$log = [ordered]@{ tag = $Tag; period = $Period; stages = New-Object System.Collections.ArrayList }
function Q([string]$sql, [hashtable]$p = @{}) { return @(Invoke-MisQuery $conn $sql $p -TimeoutSec 600) }
function Stage([string]$name, [string]$sql, [hashtable]$p) {
    $t = [Diagnostics.Stopwatch]::StartNew(); $r = @(Q $sql $p)            # @(...) at the call site: a single row is otherwise unrolled
    $row = if ($r.Length -gt 0) { $r[0] } else { $null }
    [void]$log.stages.Add([ordered]@{ stage = $name; ms = $t.ElapsedMilliseconds; result = $row })
    Write-Host ("{0,-34} {1,6} ms  {2}" -f $name, $t.ElapsedMilliseconds, $(if ($row) { ($row.PSObject.Properties | Where-Object { $_.Name -ne 'payload' } | ForEach-Object { "$($_.Name)=$($_.Value)" }) -join ' ' } else { '' }))
    return $row
}
try {
    $open = Stage 'open run for period' 'EXEC mis.usp_run_open_for_period @period_code=@p, @mode=''TEST'', @data_classification=@c, @fbl3n_file=@f1, @fbl3n_sha256=@s1, @ke5z_file=@f2, @ke5z_sha256=@s2, @rawtb_file=@f3, @rawtb_sha256=@s3, @trigger_type=''REAL_DEV_LOAD''' @{
        p = $Period; c = $Classification; f1 = $sum.FBL3N.file; s1 = $sum.FBL3N.sha256; f2 = $sum.KE5Z.file; s2 = $sum.KE5Z.sha256; f3 = $sum.RAWTB.file; s3 = $sum.RAWTB.sha256 }
    $run = $open.run_id; $log.run_id = $run; $log.reused = $open.reused
    foreach ($k in @(@('FBL3N', 'FBL3N'), @('KE5Z', 'KE5Z'), @('RAWTB', 'RAW_TB'))) {
        $info = $sum.($k[0])
        [void](Stage ("register " + $k[1]) 'EXEC mis.usp_run_register_file @run_id=@r, @logical_name=@l, @file_name=@f, @sha256=@s, @bytes=@b, @rows_in_file=@n, @storage_zone=''MIS_FILE_SERVICE_INPUT''' @{
            r = $run; l = $k[1]; f = $info.file; s = $info.sha256; b = [long](Get-Item (Join-Path 'C:\Medreich-Replica\files\MedreichMIS\Input' $info.file)).Length; n = [int]$info.rows_in_file })
        $intake = Get-Content (Join-Path $IntakeDir ("intake_" + $k[0] + ".json")) -Raw | ConvertFrom-Json
        $ins = 0; $pres = 0
        foreach ($b in $intake.batches) {
            $x = (Q 'EXEC mis.usp_stage_rows_batch @run_id=@r, @source_code=@s, @batch_no=@n, @rows_json=@j' @{ r = $run; s = $k[1]; n = [int]$b.batch_no; j = [string]$b.rows_json })[0]
            $ins += $x.rows_inserted; $pres += $x.rows_already_present
        }
        [void]$log.stages.Add([ordered]@{ stage = "stage " + $k[1]; batches = @($intake.batches).Count; rows_inserted = $ins; rows_already_present = $pres })
        Write-Host ("{0,-34} batches={1} inserted={2} already_present={3}" -f ("stage " + $k[1]), @($intake.batches).Count, $ins, $pres)
    }
    [void](Stage 'WF-0.1 begin' 'EXEC mis.usp_run_begin_step @run_id=@r, @workflow_code=''WF-0.1''; SELECT 1 AS begun' @{ r = $run })
    [void](Stage 'WF-0.1 Clean + Validate FBL3N' 'EXEC mis.usp_wf01_load_fbl3n @run_id=@r' @{ r = $run })
    [void](Stage 'WF-0.1 Clean + Validate KE5Z' 'EXEC mis.usp_wf01_load_ke5z @run_id=@r' @{ r = $run })
    [void](Stage 'WF-0.1 Validate rows + run context' 'EXEC mis.usp_wf01_validate @run_id=@r' @{ r = $run })
    [void](Stage 'WF-0.1 Aggregate' 'EXEC mis.usp_wf01_aggregate @run_id=@r' @{ r = $run })
    [void](Stage 'WF-0.1 Select source (D-095)' 'EXEC mis.usp_wf01_select_source @run_id=@r' @{ r = $run })
    [void](Stage 'WF-0.1 Result' 'EXEC mis.usp_wf01_finish @run_id=@r' @{ r = $run })
    [void](Stage 'WF-0.2 begin' 'EXEC mis.usp_run_begin_step @run_id=@r, @workflow_code=''WF-0.2''; SELECT 1 AS begun' @{ r = $run })
    [void](Stage 'WF-0.2 Clean + Validate RAW TB' 'EXEC mis.usp_wf02_load_raw_tb @run_id=@r' @{ r = $run })
    [void](Stage 'WF-0.2 Validate agg + lookup' 'EXEC mis.usp_wf02_validate_join @run_id=@r' @{ r = $run })
    [void](Stage 'WF-0.2 Enrich + Reconcile' 'EXEC mis.usp_wf02_enrich @run_id=@r' @{ r = $run })
    [void](Stage 'WF-0.2 Release gate' 'EXEC mis.usp_wf02_release @run_id=@r' @{ r = $run })
    $pl = Stage 'WF-0.2 output payload' 'EXEC mis.usp_wf02_output_payload @run_id=@r' @{ r = $run }
    [IO.File]::WriteAllText((Join-Path $OutDir 'payload.json'), [string]$pl.payload, (New-Object Text.UTF8Encoding($false)))
    $exp = [ordered]@{}; foreach ($p in $pl.PSObject.Properties) { if ($p.Name -ne 'payload') { $exp[$p.Name] = $p.Value } }
    $log.expected = $exp
} finally { $conn.Dispose() }
($log | ConvertTo-Json -Depth 6) | Set-Content (Join-Path $OutDir 'run.json') -Encoding UTF8
Write-Host "run $($log.run_id) reused=$($log.reused) -> $OutDir"
