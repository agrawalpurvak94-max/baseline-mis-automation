<#
Samples `docker stats` of the named MIS containers every ~0.7 s while a command runs and reports idle-before and PEAK memory (MiB). Read-only. Used to measure memory
before / after a change under the real workload (the builder live suite: intake of the three real files, build, validate).
Usage: Measure-ContainerPeak.ps1 -Containers a,b -Command { ... } -Out file.json
#>
param([Parameter(Mandatory)][string[]]$Containers, [Parameter(Mandatory)][scriptblock]$Command, [Parameter(Mandatory)][string]$Out)
$ErrorActionPreference = 'Stop'
function Mib([string]$s) { if ($s -match '^([\d.]+)\s*(KiB|MiB|GiB|B)') { $v = [double]$Matches[1]; switch ($Matches[2]) { 'KiB' { $v / 1024 } 'MiB' { $v } 'GiB' { $v * 1024 } 'B' { $v / 1MB } } } else { $null } }
function Sample { $r = @{}; foreach ($l in (docker stats --no-stream --format '{{.Name}}|{{.MemUsage}}' $Containers)) { $p = $l -split '\|'; $r[$p[0]] = [math]::Round((Mib (($p[1] -split ' / ')[0])), 1) }; return $r }
$before = Sample
$job = Start-Job -ScriptBlock { param($c, $names) $peak = @{}; while ($true) { foreach ($l in (docker stats --no-stream --format '{{.Name}}|{{.MemUsage}}' $names)) { $p = $l -split '\|'; $m = ($p[1] -split ' / ')[0]; if ($m -match '^([\d.]+)\s*(KiB|MiB|GiB)') { $v = [double]$Matches[1]; if ($Matches[2] -eq 'KiB') { $v /= 1024 } elseif ($Matches[2] -eq 'GiB') { $v *= 1024 }; if (-not $peak.ContainsKey($p[0]) -or $v -gt $peak[$p[0]]) { $peak[$p[0]] = [math]::Round($v, 1) } } }; Set-Content -Path $c -Value ($peak | ConvertTo-Json -Compress) } } -ArgumentList "$Out.peak.tmp", $Containers
try { & $Command | Out-Host } finally { Start-Sleep -Milliseconds 1500; Stop-Job $job; Remove-Job $job -Force }
$peak = Get-Content "$Out.peak.tmp" -Raw | ConvertFrom-Json; Remove-Item "$Out.peak.tmp"
$after = Sample
$res = [ordered]@{ idle_before_mib = $before; peak_mib = $peak; idle_after_mib = $after }
($res | ConvertTo-Json -Depth 4) | Set-Content $Out -Encoding UTF8
$res | ConvertTo-Json -Depth 4
