<#
One-command live suite for the foundation + WF-0.1 + WF-0.2 against MedreichMIS_Dev (as mis_dev_app; synthetic data only):
  1. migration status (nothing may be pending)      2. WF-0.1 oracle -> SQL -> compare -> negative controls
  3. WF-0.2 oracle -> SQL -> compare -> negative controls  4. SQL contract + failure-path tests (foundation, WF-0.1, WF-0.2, runtime-login permissions)
Evidence goes to a NEW folder test-output\evidence\wf0_sql\<utc>\ with manifest.json (sha256 of every SQL object file, harness file and result file).
Exit code 0 only if every stage passed. Prints no secrets.
#>
[CmdletBinding()]
param([string]$EvidenceRoot = 'C:\Medreich-MIS-Dev\test-output\evidence\wf0_sql')
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$repo = Split-Path -Parent (Split-Path -Parent $here)
$stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmss')
$ev = Join-Path $EvidenceRoot $stamp
if (Test-Path -LiteralPath $ev) { throw "Evidence directory already exists (never overwritten): $ev" }
New-Item -ItemType Directory -Path $ev | Out-Null
$stages = New-Object System.Collections.Generic.List[object]
function Stage-Result([string]$name, [bool]$ok, [string]$detail) { $stages.Add([pscustomobject]@{ stage = $name; ok = $ok; detail = $detail }); Write-Host ("{0} {1} {2}" -f $(if ($ok) { 'PASS' } else { 'FAIL' }), $name, $detail) }
function Run-Ps([string]$file, [string[]]$args2) { $o = & powershell -NoProfile -ExecutionPolicy Bypass -File $file @args2 2>&1; return @{ code = $LASTEXITCODE; out = ($o | Out-String) } }

# 1. migration status
$m = Run-Ps (Join-Path $repo 'sql\migrate\Invoke-MisMigrate.ps1') @('-Mode', 'Status', '-EvidenceRoot', (Join-Path $ev 'migrations'))
$pending = @(($m.out -split "`r?`n") | Where-Object { $_ -match '\sPENDING\s' }).Count
Stage-Result 'migrations' ($m.code -eq 0 -and $pending -eq 0) ("pending=$pending")
$m.out | Set-Content -LiteralPath (Join-Path $ev 'migration_status.txt') -Encoding UTF8

foreach ($wf in 'wf01', 'wf02') {
    $d = Join-Path $ev ($wf + '_parity'); New-Item -ItemType Directory -Path $d | Out-Null
    $o = & python -I -B (Join-Path $here ($wf + '_oracle.py')) $d 2>&1 | Out-String
    Stage-Result "$wf oracle" ($LASTEXITCODE -eq 0) $o.Trim()
    $p = Run-Ps (Join-Path $here ('Invoke-' + $(if ($wf -eq 'wf01') { 'Wf01' } else { 'Wf02' }) + 'Parity.ps1')) @('-InDir', $d, '-OutDir', $d)
    $p.out | Set-Content -LiteralPath (Join-Path $d 'sql_run_log.txt') -Encoding UTF8
    Stage-Result "$wf sql run" ($p.code -eq 0 -and (Test-Path (Join-Path $d 'sql_results.json'))) ''
    $c = & python -I -B (Join-Path $here ($wf + '_compare.py')) (Join-Path $d 'oracle.json') (Join-Path $d 'sql_results.json') (Join-Path $d 'compare_report.json') 2>&1 | Out-String
    Stage-Result "$wf oracle-vs-sql compare" ($LASTEXITCODE -eq 0) $c.Trim()
    if ($wf -eq 'wf01') {
        $n = & python -I -B (Join-Path $here 'wf01_negative_controls.py') $d (Join-Path $d 'negative_controls.json') 2>&1 | Out-String
        Stage-Result 'wf01 negative controls (comparison is not vacuous)' ($LASTEXITCODE -eq 0) ''
    }
}
$cd = Join-Path $ev 'contract'; New-Item -ItemType Directory -Path $cd | Out-Null
$t1 = Run-Ps (Join-Path $here 'Invoke-SqlContractTests.ps1') @('-OutDir', $cd)
$t1.out | Set-Content -LiteralPath (Join-Path $cd 'contract_log.txt') -Encoding UTF8
Stage-Result 'contract tests (foundation + WF-0.1 + runtime login)' ($t1.code -eq 0) (($t1.out -split "`r?`n" | Where-Object { $_ -match '^TOTAL' }) -join '')
$t2 = Run-Ps (Join-Path $here 'Invoke-Wf02ContractTests.ps1') @('-OutDir', $cd)
$t2.out | Set-Content -LiteralPath (Join-Path $cd 'wf02_contract_log.txt') -Encoding UTF8
Stage-Result 'contract tests (WF-0.2)' ($t2.code -eq 0) (($t2.out -split "`r?`n" | Where-Object { $_ -match '^TOTAL' }) -join '')

# manifest: hashes bind the evidence to the exact SQL objects and harness that produced it
Import-Module (Join-Path $repo 'sql\tools\MisSqlClient.psm1') -Force
$conn = New-MisConnection -ApplicationName 'MIS-Suite'
try { $srv = (Invoke-MisQuery $conn "SELECT DB_NAME() AS db, SUSER_SNAME() AS login_name, CAST(SERVERPROPERTY('ProductVersion') AS nvarchar(40)) AS v")[0]
      $jr = @(Invoke-MisQuery $conn "SELECT kind, file_name, sha256 FROM ctl.schema_migration ORDER BY journal_id") } finally { $conn.Dispose() }
$hash = [ordered]@{}
foreach ($f in (Get-ChildItem -LiteralPath (Join-Path $repo 'sql\migrations') -Filter '*.sql'), (Get-ChildItem -LiteralPath (Join-Path $repo 'sql\repeatable') -Filter '*.sql'), (Get-ChildItem -LiteralPath $here -File | Where-Object { $_.Extension -in '.ps1', '.py' })) {
    foreach ($x in $f) { $hash[('repo/' + $x.FullName.Substring($repo.Length + 1).Replace('\', '/'))] = Get-FileSha256Hex $x.FullName }
}
foreach ($x in (Get-ChildItem -LiteralPath $ev -Recurse -File | Where-Object { $_.Name -in 'oracle.json', 'sql_results.json', 'compare_report.json', 'negative_controls.json', 'contract_results.json', 'wf02_contract_results.json', 'stage.jsonl', 'cases_meta.json' })) {
    $hash[$x.FullName.Substring($ev.Length + 1).Replace('\', '/')] = Get-FileSha256Hex $x.FullName
}
$ok = $true
foreach ($s in $stages.ToArray()) { if (-not $s.ok) { $ok = $false } }
$manifest = [ordered]@{ generated_utc = (Get-Date).ToUniversalTime().ToString('o'); database = $srv.db; login = $srv.login_name; server_version = $srv.v; overall_pass = $ok
                        stages = $stages.ToArray(); journal = @($jr); sha256 = $hash }
($manifest | ConvertTo-Json -Depth 6) | Set-Content -LiteralPath (Join-Path $ev 'manifest.json') -Encoding UTF8
Write-Host ("EVIDENCE {0}  OVERALL {1}" -f $ev, $(if ($ok) { 'PASS' } else { 'FAIL' }))
if (-not $ok) { exit 1 }
