<#
Read-only collection of what the n8n executions left in MedreichMIS_Dev for the prepared live runs (as mis_dev_app). Writes <OutFile> with, per case:
run state, run_step rows (incl. n8n_execution_id), findings, metrics, source selection, enriched RAW TB rows, run events. Changes nothing.
#>
[CmdletBinding()]
param([Parameter(Mandatory)][string]$RunsJson, [Parameter(Mandatory)][string]$OutFile)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Import-Module (Join-Path (Split-Path -Parent (Split-Path -Parent $here)) 'sql\tools\MisSqlClient.psm1') -Force
if (Test-Path -LiteralPath $OutFile) { throw 'output file already exists (never overwritten)' }
$runs = Get-Content -LiteralPath $RunsJson -Raw -Encoding UTF8 | ConvertFrom-Json
$conn = New-MisConnection -ApplicationName 'MIS-LiveCollect'
$out = [ordered]@{ collected_utc = (Get-Date).ToUniversalTime().ToString('o'); cases = [ordered]@{} }
function Q([string]$sql, [hashtable]$p) { return @(Invoke-MisQuery $conn $sql $p) }
try {
    $inv = Q "SELECT name, HAS_DBACCESS(name) AS has_access FROM sys.databases WHERE name = N'MedreichInventoryDev'" @{}
    $out.inventory_access_of_mis_dev_app = $inv
    foreach ($prop in $runs.runs.PSObject.Properties) {
        $id = $prop.Name; $r = $prop.Value.run_id
        $steps = Q "SELECT workflow_code, status, proceed, blocking_count, info_count, rows_in, rows_out, message, n8n_execution_id, started_utc, ended_utc FROM run.run_step WHERE run_id=@r ORDER BY workflow_code" @{ r = $r }
        $out.cases[$id] = [ordered]@{
            run_id = $r
            run = (Q "SELECT run_id, state, mode, trigger_type, company_code FROM run.run WHERE run_id=@r" @{ r = $r })[0]
            steps = $steps
            wf01_findings = Q "SELECT step_code, seq, code, severity, source, sheet_or_table AS sheet, row_ref AS row, field FROM ctl.finding WHERE run_id=@r AND workflow_code='WF-0.1' ORDER BY seq" @{ r = $r }
            wf01_metrics = Q "SELECT metric, CAST(value AS varchar(40)) AS value FROM ctl.step_metric WHERE run_id=@r AND workflow_code='WF-0.1'" @{ r = $r }
            selection = Q "SELECT gl, profit_centre, source_code AS source, CAST(amount AS varchar(40)) AS amount, expected_source, source_decision, validation_status, exception_code FROM calc.sap_source_selection WHERE run_id=@r ORDER BY gl, profit_centre, source_code" @{ r = $r }
            wf02_findings = Q "SELECT step_code, seq, code, severity, source, sheet_or_table AS sheet, row_ref AS row, field FROM ctl.finding WHERE run_id=@r AND workflow_code='WF-0.2' ORDER BY seq" @{ r = $r }
            wf02_metrics = Q "SELECT metric, CAST(value AS varchar(40)) AS value FROM ctl.step_metric WHERE run_id=@r AND workflow_code='WF-0.2'" @{ r = $r }
            enriched = Q "SELECT source_row, gl, nature, CAST(g AS varchar(40)) AS g, CAST(h AS varchar(40)) AS h, CAST(i AS varchar(40)) AS i, CAST(j AS varchar(40)) AS j, CAST(k AS varchar(40)) AS k, CAST(m AS varchar(40)) AS m, CAST(plant_total AS varchar(40)) AS plant_total, CAST(ac AS varchar(40)) AS ac, recon_status, short_text FROM calc.raw_tb_enriched WHERE run_id=@r ORDER BY source_row" @{ r = $r }
            enriched_pc = Q "SELECT source_row, profit_centre, CAST(amount AS varchar(40)) AS amount FROM calc.raw_tb_enriched_pc WHERE run_id=@r ORDER BY source_row, profit_centre" @{ r = $r }
            events = Q "SELECT event_type, detail, created_utc FROM run.run_event WHERE run_id=@r ORDER BY event_id" @{ r = $r }
        }
    }
} finally { $conn.Dispose() }
($out | ConvertTo-Json -Depth 8) | Set-Content -LiteralPath $OutFile -Encoding UTF8
Write-Host "collected $($out.cases.Count) case(s) -> $OutFile"
