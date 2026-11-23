<#
Start-MIS-Pilot.ps1 -- start ONLY what the MIS pilot needs, in dependency order, and prove each piece is READY
(application answers), not merely that Docker says "running".   Pilot laptop: run it when you start work, run
Stop-MIS-Pilot.ps1 when you finish.  Nothing here is meant to stay up 24/7.

Order (each step waits for the previous one):
  Docker Desktop -> SQL Server container -> File Service -> Workbook Builder -> n8n -> MIS UI (http://127.0.0.1:5151/)
The same five pieces serve BOTH Direct RAW TB mode and Full SAP mode (WF-0.1/0.2 run through n8n + SQL + Builder + File Service;
tools/mis_tester_ui/pipeline.py has no other endpoint) -- so there is nothing mode-specific to start.

What it does NOT do: create/recreate/remove any container, image or volume (it only `docker start`s existing ones); touch Inventory
containers; change restart policies; register anything with Windows startup; read or print any secret.
SQL Server (medreich-sqlserver) is SHARED with Inventory (it also hosts MedreichInventoryDev) -- it is started if stopped, never
reconfigured.  Do NOT run deploy\Start-MisServices.ps1 (it recreates containers and pins an old builder image).

Usage:   powershell -ExecutionPolicy Bypass -File deploy\Start-MIS-Pilot.ps1 [-NoBrowser]
Exit code: 0 = every piece ready, 1 = at least one piece unavailable (the summary says which).
#>
[CmdletBinding()]
param([switch]$NoBrowser, [int]$DockerTimeoutSec = 240, [int]$ServiceTimeoutSec = 120)
$ErrorActionPreference = 'Stop'
$Repo     = Split-Path -Parent $PSScriptRoot
$UiDir    = Join-Path $Repo 'tools\mis_tester_ui'
$PidFile  = Join-Path $UiDir 'mis-ui.pid'
$Inspect  = Join-Path $Repo 'sql\tools\Inspect-MisDb.ps1'
$C = [ordered]@{ sql = 'medreich-sqlserver'; fs = 'medreich-mis-file-service'; wbb = 'medreich-mis-workbook-builder'; n8n = 'n8n' }
$Result = [ordered]@{}

function Say([string]$m) { Write-Host ('{0} {1}' -f (Get-Date).ToString('HH:mm:ss'), $m) }
function Http-Code([string]$url, [switch]$Insecure) {
    $a = @('-s', '-o', 'NUL', '-w', '%{http_code}', '--max-time', '5'); if ($Insecure) { $a += '-k' }
    try { return (& curl.exe @a $url) } catch { return '000' }
}
function Wait-Ready([string]$name, [scriptblock]$probe, [int]$timeout) {
    $t0 = Get-Date
    while (((Get-Date) - $t0).TotalSeconds -lt $timeout) {
        try { if (& $probe) { return $true } } catch { }
        Start-Sleep -Seconds 3
    }
    return $false
}
function Docker-Up { & docker info *> $null; return ($LASTEXITCODE -eq 0) }
function Container-State([string]$n) { $s = & docker inspect -f '{{.State.Status}}' $n 2>$null; if ($LASTEXITCODE -ne 0) { return 'missing' }; return $s }
function Start-Container([string]$n) {
    $s = Container-State $n
    if ($s -eq 'missing') { throw "Container '$n' does not exist. This script never creates containers; ask for the original container settings (see docs\migration)." }
    if ($s -ne 'running') { Say "docker start $n"; & docker start $n | Out-Null; if ($LASTEXITCODE -ne 0) { throw "docker start $n failed" } } else { Say "$n already running" }
}

# 0. Docker Desktop (everything depends on it; SQL's own restart policy brings SQL up with it)
if (-not (Docker-Up)) {
    $dd = 'C:\Program Files\Docker\Docker\Docker Desktop.exe'
    if (-not (Test-Path $dd)) { throw 'Docker is not running and Docker Desktop was not found.' }
    Say 'Docker is not running - starting Docker Desktop (this takes a minute or two)'
    Start-Process $dd | Out-Null
    if (-not (Wait-Ready 'docker' { Docker-Up } $DockerTimeoutSec)) { throw "Docker did not become ready within $DockerTimeoutSec s." }
}
Say 'Docker is ready'

# 1. SQL Server -> wait for a real query to succeed
Start-Container $C.sql
$Result['SQL Server (shared with Inventory)'] = Wait-Ready 'sql' {
    $o = & powershell -NoProfile -ExecutionPolicy Bypass -File $Inspect -Sql 'SELECT 1 AS ok' 2>&1 | Out-String
    ($o -match '\bok\b') -and ($o -notmatch 'Exception|error')
} $ServiceTimeoutSec

# 2/3. File Service, Workbook Builder (only after SQL is answering)
if ($Result['SQL Server (shared with Inventory)']) {
    Start-Container $C.fs;  $Result['File Service']      = Wait-Ready 'fs'  { (Http-Code 'https://127.0.0.1:18443/healthz' -Insecure) -eq '200' } $ServiceTimeoutSec
    Start-Container $C.wbb; $Result['Workbook Builder']  = Wait-Ready 'wbb' { (Http-Code 'https://127.0.0.1:18444/healthz' -Insecure) -eq '200' } $ServiceTimeoutSec
    Start-Container $C.n8n; $Result['n8n']               = Wait-Ready 'n8n' { (Http-Code 'http://localhost:5678/healthz') -eq '200' } $ServiceTimeoutSec
} else {
    foreach ($k in 'File Service', 'Workbook Builder', 'n8n') { $Result[$k] = $false }
    Say 'SQL Server is not answering - the other services were NOT started.'
}

# 4. MIS UI (only when everything it calls is ready)
$allBackend = $Result.Values -notcontains $false
if ($allBackend) {
    $listening = Get-NetTCPConnection -LocalPort 5151 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($listening) { Say "MIS UI already listening on 5151 (pid $($listening.OwningProcess))" }
    else {
        # Launched through WMI so the UI is fully detached: it inherits no handle from this shell (a piped/captured run of this
        # script would otherwise never see end-of-output) and keeps running after this window closes.
        $py = (Get-Command python -ErrorAction Stop).Source
        # pythonw has no console, so a stray Ctrl+C / console close (seen 2026-11-23: the UI died twice) cannot reach it
        $pyw = Join-Path (Split-Path $py) 'pythonw.exe'; if (Test-Path $pyw) { $py = $pyw }
        $env0 = if ($NoBrowser) { 'set MIS_UI_NO_BROWSER=1&& ' } else { '' }
        $cmd = 'cmd /c "cd /d "{0}" && {1}"{2}" app.py >> app_server.log 2>> app_server.err.log"' -f $UiDir, $env0, $py
        $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $cmd; CurrentDirectory = $UiDir }
        if ($r.ReturnValue -ne 0) { throw "Could not start the MIS UI (WMI return code $($r.ReturnValue))." }
        Say 'MIS UI starting'
    }
    $Result['MIS UI (http://127.0.0.1:5151/)'] = Wait-Ready 'ui' { (Http-Code 'http://127.0.0.1:5151/') -eq '200' } 60
    $l = Get-NetTCPConnection -LocalPort 5151 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($l) { Set-Content -Path $PidFile -Value $l.OwningProcess -Encoding ascii }
} else { $Result['MIS UI (http://127.0.0.1:5151/)'] = $false; Say 'MIS UI not started because a backend service is not ready.' }

# 5. Summary
Write-Host ''; Write-Host '=== MIS pilot readiness ==='
foreach ($k in $Result.Keys) { '{0,-40} {1}' -f $k, $(if ($Result[$k]) { 'READY' } else { 'UNAVAILABLE' }) }
Write-Host 'Inventory containers: not touched.   Restart policies: not changed.'
if ($Result.Values -contains $false) { Write-Host 'RESULT: NOT READY'; exit 1 }
Write-Host 'RESULT: READY - open http://127.0.0.1:5151/   (Stop-MIS-Pilot.ps1 when finished)'; exit 0
