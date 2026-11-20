<#
SIMULATION ONLY - NOT n8n EVIDENCE. Executes the WF-0.1 / WF-0.2 procedures DIRECTLY in SQL (as mis_dev_app) on a SEPARATE set of prepared runs, passing fake execution ids
('SIM-n'), so that verify_live.py can be exercised end to end before the real n8n executions. Never run this against the runs.json used for the live n8n validation.
#>
[CmdletBinding()]
param([Parameter(Mandatory)][string]$RunsJson)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Import-Module (Join-Path (Split-Path -Parent (Split-Path -Parent $here)) 'sql\tools\MisSqlClient.psm1') -Force
$runs = Get-Content -LiteralPath $RunsJson -Raw -Encoding UTF8 | ConvertFrom-Json
$conn = New-MisConnection -ApplicationName 'MIS-LiveDryRun'
$n = 0
try {
    foreach ($p in $runs.runs.PSObject.Properties) {
        $r = $p.Value.run_id
        $n++; [void](Invoke-MisQuery $conn 'EXEC mis.usp_wf01_run @run_id=@r, @n8n_execution_id=@x' @{ r = $r; x = "SIM-$n" })
        if ($p.Value.workflow -eq 'WF-0.2') { $n++; [void](Invoke-MisQuery $conn 'EXEC mis.usp_wf02_run @run_id=@r, @n8n_execution_id=@x' @{ r = $r; x = "SIM-$n" }) }
    }
} finally { $conn.Dispose() }
Write-Host "SIMULATED $n execution(s) in SQL (not n8n)"
