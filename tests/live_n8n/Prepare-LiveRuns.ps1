<#
Creates ONE fresh MIS run per live case in MedreichMIS_Dev (as mis_dev_app) through the intended path: mis.usp_run_create -> bulk-load the staged synthetic rows ->
mis.usp_run_register_file. It does NOT execute any workflow procedure (n8n must do that) and does not fabricate any result state.
Reads <PreDir>\cases_meta.json + stage.jsonl; writes <OutDir>\runs.json (case id -> SQL run id). Refuses to run twice into the same OutDir.
#>
[CmdletBinding()]
param([Parameter(Mandatory)][string]$PreDir, [Parameter(Mandatory)][string]$OutDir)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Import-Module (Join-Path (Split-Path -Parent (Split-Path -Parent $here)) 'sql\tools\MisSqlClient.psm1') -Force
if (-not (Test-Path -LiteralPath $OutDir)) { New-Item -ItemType Directory -Path $OutDir | Out-Null }
$outFile = Join-Path $OutDir 'runs.json'
if (Test-Path -LiteralPath $outFile) { throw 'runs.json already exists (never overwritten)' }
$expSha = (Get-FileHash -LiteralPath (Join-Path $PreDir 'expected.json') -Algorithm SHA256).Hash.ToLower()
$pinned = (Get-Content -LiteralPath (Join-Path $PreDir 'expected.sha256') -Raw).Trim().ToLower()
if ($expSha -ne $pinned) { throw 'expected.json does not match its pinned hash: expectations must be fixed BEFORE preparing/executing' }
$meta = Get-Content -LiteralPath (Join-Path $PreDir 'cases_meta.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$stage = @{}
foreach ($line in [System.IO.File]::ReadLines((Join-Path $PreDir 'stage.jsonl'))) { $o = $line | ConvertFrom-Json; if (-not $stage.ContainsKey($o.case)) { $stage[$o.case] = New-Object System.Collections.Generic.List[object] }; $stage[$o.case].Add($o) }
$conn = New-MisConnection -ApplicationName 'MIS-LivePrep'
$runs = [ordered]@{}
try {
    foreach ($c in $meta) {
        $run = (Invoke-MisQuery $conn 'EXEC mis.usp_run_create @company_code=@cc, @mode=''TEST'', @trigger_type=''LIVE_N8N_VALIDATION'', @period_label=@pl, @fy_start=@fs, @period_end=@pe, @ke5z_period_from=@kf, @ke5z_period_to=@kt' @{
                cc = [string]$c.company_code; pl = [string]$c.period.label; fs = [datetime]$c.period.fy_start; pe = [datetime]$c.period.period_end; kf = [int]$c.period.ke5z_period_from; kt = [int]$c.period.ke5z_period_to })[0].run_id
        $dt = New-Object System.Data.DataTable
        [void]$dt.Columns.Add('run_id', [string]); [void]$dt.Columns.Add('source_code', [string]); [void]$dt.Columns.Add('source_row', [int])
        1..50 | ForEach-Object { [void]$dt.Columns.Add(('c{0:D2}' -f $_), [string]) }
        foreach ($r in $stage[$c.name].ToArray()) {
            $dr = $dt.NewRow(); $dr['run_id'] = $run; $dr['source_code'] = $r.source; $dr['source_row'] = [int]$r.row
            for ($i = 0; $i -lt 50; $i++) { $v = $r.cells[$i]; $dr[('c{0:D2}' -f ($i + 1))] = $(if ($null -eq $v) { [DBNull]::Value } else { [string]$v }) }
            $dt.Rows.Add($dr)
        }
        $bc = New-Object System.Data.SqlClient.SqlBulkCopy($conn); $bc.DestinationTableName = 'stg.sap_export_row'
        foreach ($col in $dt.Columns) { [void]$bc.ColumnMappings.Add($col.ColumnName, $col.ColumnName) }
        $bc.WriteToServer($dt); $bc.Close()
        foreach ($src in $c.sources) {
            $n = 0; foreach ($q in $stage[$c.name].ToArray()) { if ($q.source -eq $src) { $n++ } }
            $sha = ([BitConverter]::ToString([System.Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes("$($c.name)|$src|$n"))) -replace '-', '').ToLowerInvariant()
            [void](Invoke-MisQuery $conn 'EXEC mis.usp_run_register_file @run_id=@r, @logical_name=@l, @file_name=@f, @sha256=@s, @bytes=0, @rows_in_file=@n, @storage_zone=''LIVE_N8N_SYNTHETIC''' @{ r = $run; l = $src; f = "synthetic_$($c.name)_$src"; s = $sha; n = $n })
        }
        $runs[$c.name] = [ordered]@{ run_id = $run; workflow = $c.workflow; kind = $c.kind; sources = $c.sources }
        Write-Host ("{0} workflow={1} kind={2} run_id={3} staged={4}" -f $c.name, $c.workflow, $c.kind, $run, $stage[$c.name].Count)
    }
    $state = @(Invoke-MisQuery $conn "SELECT run_id, state FROM run.run WHERE run_id IN ('$((($runs.Values | ForEach-Object { $_.run_id }) -join "','"))')")
    foreach ($s in $state) { if ($s.state -ne 'CREATED') { throw "run $($s.run_id) is not in state CREATED" } }
    $steps = (Invoke-MisQuery $conn "SELECT COUNT(*) AS n FROM run.run_step WHERE run_id IN ('$((($runs.Values | ForEach-Object { $_.run_id }) -join "','"))')")[0].n
    if ($steps -ne 0) { throw 'a prepared run already has a step row' }
} finally { $conn.Dispose() }
([ordered]@{ prepared_utc = (Get-Date).ToUniversalTime().ToString('o'); expected_sha256 = $expSha; runs = $runs } | ConvertTo-Json -Depth 5) | Set-Content -LiteralPath $outFile -Encoding UTF8
Write-Host "prepared $($runs.Count) runs (state CREATED, no step executed) -> $outFile"
