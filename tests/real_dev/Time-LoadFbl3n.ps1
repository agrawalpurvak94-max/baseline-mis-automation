<#
Times the heaviest WF-0.1 SQL stage (mis.usp_wf01_load_fbl3n, 35,793 staged rows) n times on one real-data run that has not yet started WF-0.1 (a guard-test run), as
mis_dev_app, and reports each duration. Read-only apart from the stage's own re-runnable output rows. Prints no secrets.
Usage: Time-LoadFbl3n.ps1 -RunId MED-MIS-... -Times 3 -Out file.json
#>
param([Parameter(Mandatory)][string]$RunId, [int]$Times = 3, [Parameter(Mandatory)][string]$Out)
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path (Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path))) 'sql\tools\MisSqlClient.psm1') -Force
$c = New-MisConnection -ApplicationName 'MIS-timing'
$ms = @()
try { foreach ($i in 1..$Times) { $t = [Diagnostics.Stopwatch]::StartNew(); [void](Invoke-MisQuery $c 'EXEC mis.usp_wf01_load_fbl3n @run_id=@r, @emit=0; SELECT 1 AS x' @{ r = $RunId } -TimeoutSec 900); $ms += $t.ElapsedMilliseconds } } finally { $c.Dispose() }
$res = [ordered]@{ run_id = $RunId; samples_ms = $ms; min_ms = ($ms | Measure-Object -Minimum).Minimum; median_ms = ($ms | Sort-Object)[[int][math]::Floor($ms.Count / 2)] }
($res | ConvertTo-Json) | Set-Content $Out -Encoding UTF8
"load_fbl3n samples (ms): " + ($ms -join ', ') + "  min=$($res.min_ms) median=$($res.median_ms)"
