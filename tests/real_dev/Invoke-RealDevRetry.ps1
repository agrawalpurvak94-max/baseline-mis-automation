<#
Retry / duplicate-submission proof (as mis_dev_app): re-submits the SAME period + files through the production intake path (open run for period, register
files, stage every intake batch) WITHOUT re-running the workflow stages. Expected: reused=1, already_registered=1 for every file, rows_inserted=0 and
rows_already_present = all rows; run state and staged counts unchanged. Writes <OutDir>\retry.json. Prints counts, never secrets.
#>
[CmdletBinding()]
param([Parameter(Mandatory)][string]$IntakeDir, [Parameter(Mandatory)][string]$Period, [Parameter(Mandatory)][string]$OutDir, [string]$Classification = 'REAL_DEV')
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Import-Module (Join-Path (Split-Path -Parent (Split-Path -Parent $here)) 'sql\tools\MisSqlClient.psm1') -Force
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$sum = Get-Content (Join-Path $IntakeDir 'intake_summary.json') -Raw | ConvertFrom-Json
$conn = New-MisConnection -ApplicationName 'MIS-RealDevRetry'
function Q([string]$sql, [hashtable]$p = @{}) { return @(Invoke-MisQuery $conn $sql $p -TimeoutSec 600) }
$res = [ordered]@{ period = $Period; files = [ordered]@{} }
try {
    $open = (Q 'EXEC mis.usp_run_open_for_period @period_code=@p, @mode=''TEST'', @data_classification=@c, @fbl3n_file=@f1, @fbl3n_sha256=@s1, @ke5z_file=@f2, @ke5z_sha256=@s2, @rawtb_file=@f3, @rawtb_sha256=@s3, @trigger_type=''REAL_DEV_RETRY''' @{
        p = $Period; c = $Classification; f1 = $sum.FBL3N.file; s1 = $sum.FBL3N.sha256; f2 = $sum.KE5Z.file; s2 = $sum.KE5Z.sha256; f3 = $sum.RAWTB.file; s3 = $sum.RAWTB.sha256 })[0]
    $run = $open.run_id; $res.run_id = $run; $res.reused = $open.reused; $res.state = $open.state
    $before = Q 'SELECT source_code, COUNT(*) AS n FROM stg.sap_export_row WHERE run_id=@r GROUP BY source_code ORDER BY source_code' @{ r = $run }
    foreach ($k in @(@('FBL3N', 'FBL3N'), @('KE5Z', 'KE5Z'), @('RAWTB', 'RAW_TB'))) {
        $info = $sum.($k[0])
        $reg = (Q 'EXEC mis.usp_run_register_file @run_id=@r, @logical_name=@l, @file_name=@f, @sha256=@s, @bytes=@b, @rows_in_file=@n, @storage_zone=''MIS_FILE_SERVICE_INPUT''' @{
            r = $run; l = $k[1]; f = $info.file; s = $info.sha256; b = [long](Get-Item (Join-Path 'C:\Medreich-Replica\files\MedreichMIS\Input' $info.file)).Length; n = [int]$info.rows_in_file })[0]
        $intake = Get-Content (Join-Path $IntakeDir ("intake_" + $k[0] + ".json")) -Raw | ConvertFrom-Json
        $ins = 0; $pres = 0
        foreach ($b in $intake.batches) {
            $x = (Q 'EXEC mis.usp_stage_rows_batch @run_id=@r, @source_code=@s, @batch_no=@n, @rows_json=@j' @{ r = $run; s = $k[1]; n = [int]$b.batch_no; j = [string]$b.rows_json })[0]
            $ins += $x.rows_inserted; $pres += $x.rows_already_present
        }
        $res.files[$k[1]] = [ordered]@{ already_registered = $reg.already_registered; rows_in_file = [int]$info.rows_in_file; rows_inserted = $ins; rows_already_present = $pres }
        Write-Host ("{0,-7} already_registered={1} inserted={2} already_present={3} of {4}" -f $k[1], $reg.already_registered, $ins, $pres, $info.rows_in_file)
    }
    $after = Q 'SELECT source_code, COUNT(*) AS n FROM stg.sap_export_row WHERE run_id=@r GROUP BY source_code ORDER BY source_code' @{ r = $run }
    $res.staged_before = $before; $res.staged_after = $after
    $res.run_after = (Q 'SELECT run_id, state, mode, data_classification, period_label FROM run.run WHERE run_id=@r' @{ r = $run })[0]
    $res.runs_for_submission = (Q 'SELECT COUNT(*) AS n FROM run.run WHERE submission_key = (SELECT submission_key FROM run.run WHERE run_id=@r)' @{ r = $run })[0].n
} finally { $conn.Dispose() }
($res | ConvertTo-Json -Depth 6) | Set-Content (Join-Path $OutDir 'retry.json') -Encoding UTF8
Write-Host "run $($res.run_id) reused=$($res.reused) state=$($res.run_after.state) runs_for_submission=$($res.runs_for_submission)"
