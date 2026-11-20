<#
Live SQL side of the WF-0.1 oracle parity harness. For every synthetic case in <InDir>\cases_meta.json it creates a TEST run in MedreichMIS_Dev (as mis_dev_app),
bulk-loads the staged rows (<InDir>\stage.jsonl), registers the two input files, executes mis.usp_wf01_run and reads back findings / selection / metrics.
Writes <OutDir>\sql_results.json. Synthetic data only. Prints no secrets.
#>
[CmdletBinding()]
param([Parameter(Mandatory)][string]$InDir, [Parameter(Mandatory)][string]$OutDir)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Import-Module (Join-Path (Split-Path -Parent (Split-Path -Parent $here)) 'sql\tools\MisSqlClient.psm1') -Force
if (-not (Test-Path -LiteralPath $OutDir)) { New-Item -ItemType Directory -Path $OutDir | Out-Null }
if (Test-Path -LiteralPath (Join-Path $OutDir 'sql_results.json')) { throw 'sql_results.json already exists (never overwritten)' }

$meta = Get-Content -LiteralPath (Join-Path $InDir 'cases_meta.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$stage = @{}
foreach ($line in [System.IO.File]::ReadLines((Join-Path $InDir 'stage.jsonl'))) {
    $o = $line | ConvertFrom-Json
    $k = $o.case
    if (-not $stage.ContainsKey($k)) { $stage[$k] = New-Object System.Collections.Generic.List[object] }
    $stage[$k].Add($o)
}

$conn = New-MisConnection -ApplicationName 'MIS-Wf01Parity'
$results = [ordered]@{}
try {
    foreach ($c in $meta) {
        $rows = $stage[$c.name]
        $p = @{ company_code = [string]$c.company_code; mode = 'TEST'; trigger_type = 'HARNESS' }
        if ($null -ne $c.period) {
            $p.period_label = [string]$c.period.label; $p.fy_start = [datetime]$c.period.fy_start; $p.period_end = [datetime]$c.period.period_end
            $p.ke5z_period_from = [int]$c.period.ke5z_period_from; $p.ke5z_period_to = [int]$c.period.ke5z_period_to
        }
        $run = (Invoke-MisQuery $conn 'EXEC mis.usp_run_create @company_code=@company_code, @mode=@mode, @trigger_type=@trigger_type, @period_label=@period_label, @fy_start=@fy_start, @period_end=@period_end, @ke5z_period_from=@ke5z_period_from, @ke5z_period_to=@ke5z_period_to' @{
                company_code = $p.company_code; mode = $p.mode; trigger_type = $p.trigger_type; period_label = $p.period_label; fy_start = $p.fy_start; period_end = $p.period_end; ke5z_period_from = $p.ke5z_period_from; ke5z_period_to = $p.ke5z_period_to })[0].run_id
        # bulk load the staged rows
        $dt = New-Object System.Data.DataTable
        [void]$dt.Columns.Add('run_id', [string]); [void]$dt.Columns.Add('source_code', [string]); [void]$dt.Columns.Add('source_row', [int])
        1..50 | ForEach-Object { [void]$dt.Columns.Add(('c{0:D2}' -f $_), [string]) }
        foreach ($r in $rows) {
            $dr = $dt.NewRow(); $dr['run_id'] = $run; $dr['source_code'] = $r.source; $dr['source_row'] = [int]$r.row
            for ($i = 0; $i -lt 50; $i++) { $v = $r.cells[$i]; $dr[('c{0:D2}' -f ($i + 1))] = $(if ($null -eq $v) { [DBNull]::Value } else { [string]$v }) }
            $dt.Rows.Add($dr)
        }
        if ($dt.Rows.Count -gt 0) {
            $bc = New-Object System.Data.SqlClient.SqlBulkCopy($conn); $bc.DestinationTableName = 'stg.sap_export_row'; $bc.BatchSize = 1000
            foreach ($col in $dt.Columns) { [void]$bc.ColumnMappings.Add($col.ColumnName, $col.ColumnName) }
            $bc.WriteToServer($dt); $bc.Close()
        }
        foreach ($src in 'FBL3N', 'KE5Z') {
            $n = @($rows | Where-Object { $_.source -eq $src }).Count
            $sha = ([BitConverter]::ToString([System.Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes("$($c.name)|$src|$n"))) -replace '-', '').ToLowerInvariant()
            [void](Invoke-MisQuery $conn 'EXEC mis.usp_run_register_file @run_id=@r, @logical_name=@l, @file_name=@f, @sha256=@s, @bytes=@b, @rows_in_file=@n, @storage_zone=@z' @{ r = $run; l = $src; f = "synthetic_$src"; s = $sha; b = [long]0; n = $n; z = 'HARNESS' })
        }
        $res = (Invoke-MisQuery $conn 'EXEC mis.usp_wf01_run @run_id=@r' @{ r = $run })[0]
        $findings = @(Invoke-MisQuery $conn "SELECT step_code, seq, code, severity, source, sheet_or_table AS sheet, row_ref AS row, field FROM ctl.finding WHERE run_id=@r AND workflow_code='WF-0.1' ORDER BY seq" @{ r = $run })
        $sel = @(Invoke-MisQuery $conn "SELECT gl, profit_centre, source_code AS source, CAST(amount AS varchar(40)) AS amount, expected_source, source_decision, validation_status, exception_code FROM calc.sap_source_selection WHERE run_id=@r ORDER BY gl, profit_centre, source_code" @{ r = $run })
        $met = @(Invoke-MisQuery $conn "SELECT metric, CAST(value AS varchar(40)) AS value FROM ctl.step_metric WHERE run_id=@r AND workflow_code='WF-0.1'" @{ r = $run })
        $st = (Invoke-MisQuery $conn "SELECT state FROM run.run WHERE run_id=@r" @{ r = $run })[0].state
        $stp = (Invoke-MisQuery $conn "SELECT status, proceed FROM run.run_step WHERE run_id=@r AND workflow_code='WF-0.1'" @{ r = $run })[0]
        $results[$c.name] = [ordered]@{ run_id = $run; result = $res; run_state = $st; run_step = $stp; findings = $findings; selection = $sel; metrics = $met }
        Write-Host ("{0,-40} run={1} status={2} findings={3} selected={4}" -f $c.name, $run, $res.status, $findings.Count, $sel.Count)
    }
} finally { $conn.Dispose() }
($results | ConvertTo-Json -Depth 8) | Set-Content -LiteralPath (Join-Path $OutDir 'sql_results.json') -Encoding UTF8
Write-Host "Wrote sql_results.json for $($results.Count) case(s)."
