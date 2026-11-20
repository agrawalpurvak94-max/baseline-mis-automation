<#
Stop-MIS-Pilot.ps1 -- release the laptop's RAM/CPU after an MIS session, preserving every byte of data.

Stops, in this order:  MIS UI (python app.py) -> Workbook Builder -> File Service -> n8n -> (SQL Server only if NOT shared).
Uses `docker stop` ONLY (graceful: 30 s for n8n, which flushes state; 5 s for the stateless Builder/File Service).  It never deletes or recreates a container, image, volume, database, run record, report
or evidence, never touches Inventory containers, never changes restart policies, and never stops Docker Desktop.

Safety checks (all are reported, none are silent):
  * An MIS run in progress (tools\mis_tester_ui\results\*\job.json with state "running") BLOCKS shutdown unless -Force.
  * n8n is SHARED (it also holds the Inventory workflows).  It is stopped only when it has no running execution
    (checked through its API; the key file is read, never printed).  The active workflows have only manual / webhook /
    sub-workflow triggers - nothing scheduled is missed while it is down.  Use -KeepN8n to leave it running.
  * SQL Server hosts MedreichInventoryDev as well as MedreichMIS_Dev, so it is SHARED and is LEFT RUNNING.  If a future
    server held only MIS databases it would be stopped; if the check cannot run it is treated as shared.

Usage:   powershell -ExecutionPolicy Bypass -File deploy\Stop-MIS-Pilot.ps1 [-KeepN8n] [-Force]
#>
[CmdletBinding()]
param([switch]$KeepN8n, [switch]$Force)
$ErrorActionPreference = 'Stop'
$Repo    = Split-Path -Parent $PSScriptRoot
$UiDir   = Join-Path $Repo 'tools\mis_tester_ui'
$PidFile = Join-Path $UiDir 'mis-ui.pid'
$Inspect = Join-Path $Repo 'sql\tools\Inspect-MisDb.ps1'
$N8nKey  = 'C:\Medreich-Replica\secrets\n8n_api_key.txt'
$Summary = New-Object System.Collections.Generic.List[string]
function Say([string]$m) { Write-Host ('{0} {1}' -f (Get-Date).ToString('HH:mm:ss'), $m) }
function Container-State([string]$n) { $s = & docker inspect -f '{{.State.Status}}' $n 2>$null; if ($LASTEXITCODE -ne 0) { return 'missing' }; return $s }
function Stop-Container([string]$n, [int]$grace = 30) {
    $s = Container-State $n
    if ($s -ne 'running') { $Summary.Add(('{0,-32} {1}' -f $n, "not running ($s) - nothing to do")); return }
    Say "docker stop $n (grace ${grace}s)"; & docker stop -t $grace $n | Out-Null
    $Summary.Add(('{0,-32} {1}' -f $n, $(if ((Container-State $n) -ne 'running') { 'STOPPED' } else { 'STILL RUNNING' })))
}

# 0. Is a run in progress?
$running = @()
Get-ChildItem (Join-Path $UiDir 'results') -Directory -ErrorAction SilentlyContinue | ForEach-Object {
    $j = Join-Path $_.FullName 'job.json'
    if (Test-Path $j) { try { if ((Get-Content $j -Raw | ConvertFrom-Json).state -eq 'running') { $running += $_.Name } } catch { } }
}
if ($running.Count -gt 0 -and -not $Force) {
    Write-Host "An MIS run is still in progress (job $($running -join ', ')). Wait for it to finish, or re-run with -Force (the run is then marked INTERRUPTED, never re-run)."
    exit 2
}

# 1. MIS UI: only the python process listening on 5151 whose command line is app.py
$listener = Get-NetTCPConnection -LocalPort 5151 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if ($listener) {
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
    if ($proc -and $proc.Name -match '^python' -and $proc.CommandLine -match 'app\.py') {
        Say "stopping MIS UI (pid $($proc.ProcessId))"; Stop-Process -Id $proc.ProcessId -Force
        Start-Sleep -Seconds 2
        $Summary.Add(('{0,-32} {1}' -f 'MIS UI (5151)', $(if (Get-NetTCPConnection -LocalPort 5151 -State Listen -ErrorAction SilentlyContinue) { 'STILL LISTENING' } else { 'STOPPED' })))
    } else { $Summary.Add(('{0,-32} {1}' -f 'MIS UI (5151)', "port 5151 is held by another program ($($proc.Name)) - NOT touched")) }
} else { $Summary.Add(('{0,-32} {1}' -f 'MIS UI (5151)', 'not running - nothing to do')) }
Remove-Item $PidFile -ErrorAction SilentlyContinue

# 2. Builder, File Service
# Builder and File Service are stateless and their PID 1 is a shell wrapper that ignores SIGTERM (exit 137 is expected after the
# grace period; the image fix is a rebuild and is out of scope) -> short grace.  n8n flushes state on SIGTERM -> full 30 s.
Stop-Container 'medreich-mis-workbook-builder' 5
Stop-Container 'medreich-mis-file-service' 5

# 3. n8n (shared): only when idle
if ($KeepN8n) { $Summary.Add(('{0,-32} {1}' -f 'n8n', 'left running (-KeepN8n)')) }
elseif ((Container-State 'n8n') -ne 'running') { $Summary.Add(('{0,-32} {1}' -f 'n8n', 'not running - nothing to do')) }
else {
    $busy = $null
    try {
        $key = (Get-Content $N8nKey -Raw).Trim()
        $r = Invoke-RestMethod -Uri 'http://localhost:5678/api/v1/executions?status=running&limit=5' -Headers @{ 'X-N8N-API-KEY' = $key } -TimeoutSec 10
        $busy = @($r.data).Count
    } catch { $busy = -1 }
    if ($busy -eq 0 -or $Force) { Stop-Container 'n8n' }
    elseif ($busy -gt 0) { $Summary.Add(('{0,-32} {1}' -f 'n8n', "LEFT RUNNING - $busy execution(s) in progress (shared with Inventory)")) }
    else { $Summary.Add(('{0,-32} {1}' -f 'n8n', 'LEFT RUNNING - could not confirm it is idle (use -Force to stop anyway)')) }
}

# 4. SQL Server: stop only if it holds MIS databases and nothing else
$shared = $true; $others = ''
if ((Container-State 'medreich-sqlserver') -eq 'running') {
    try {
        $q = "SELECT CAST(COUNT(*) AS varchar(5)) + ':' + ISNULL(STRING_AGG(name, ','), '') AS r FROM sys.databases WHERE database_id>4 AND name NOT LIKE 'MedreichMIS%'"
        $o = & powershell -NoProfile -ExecutionPolicy Bypass -File $Inspect -Sql $q 2>&1 | Out-String
        $m = [regex]::Match($o, '(\d+):(\S*)')
        if ($m.Success -and $o -notmatch 'Exception') { $others = $m.Groups[2].Value; $shared = ([int]$m.Groups[1].Value -gt 0) } else { $shared = $true; $others = 'check could not run' }
    } catch { $shared = $true }
    if ($shared) { $Summary.Add(('{0,-32} {1}' -f 'medreich-sqlserver', "LEFT RUNNING - shared (other databases: $others)")) }
    else { Stop-Container 'medreich-sqlserver' }
} else { $Summary.Add(('{0,-32} {1}' -f 'medreich-sqlserver', 'not running - nothing to do')) }

Write-Host ''; Write-Host '=== MIS pilot shutdown ==='
$Summary | ForEach-Object { $_ }
Write-Host 'Nothing was deleted: containers, images, volumes, databases, run history and reports are intact.'
Write-Host 'Inventory containers: not touched.   Docker Desktop: left running (SQL Server needs it).'
