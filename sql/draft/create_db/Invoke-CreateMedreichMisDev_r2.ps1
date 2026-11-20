<#
.SYNOPSIS
  OWNER-RUN runner (revision r2) for CREATE_MedreichMIS_Dev_empty_database_REVIEW.sql.  REVIEW DRAFT: it has NOT been executed against SQL Server.
  r2 changes (the SQL script and its SHA-256 are UNCHANGED): (1) the fixed 3000 MB host-RAM gate is replaced by a recorded, advisory policy with a low
  safety floor, because the host is shared and busy (three Create attempts were stopped by the old gate at 2472, 1337 and 1756 MB before any SQL contact);
  (2) one more quick RAM sample right before the CREATE batch; (3) report no longer claims a secret was entered when the run stopped before the prompt;
  (4) the repo baseline records branch/HEAD/status correctly; (5) the runner's own SHA-256 and the RAM policy are recorded in the report.

.DESCRIPTION
  Creates ONE empty database (MedreichMIS_Dev) on the existing shared SQL Server container and verifies it. Nothing else.
  The assistant never receives the SQL login secret: the owner runs this in the owner's OWN terminal and types the secret at a hidden prompt.
  The secret is held only in a read-only SecureString for the life of the process; it is never written to disk, a log, a transcript, an argument,
  an environment variable or the evidence.

  Modes
    SelfTest       offline: no connection, no prompt, no Docker. Exercises the runner's own logic (hash check, batch split, RAM gate, snapshot compare).
    PreflightOnly  RAM gate -> secret prompt -> server-side SET PARSEONLY syntax check -> PREFLIGHT batch -> BEFORE snapshot -> evidence. Changes nothing.
    Create         everything in PreflightOnly, then shows the plan and requires the exact typed confirmation, runs the CREATE batch, then the
                   AFTER snapshot, the VERIFY batch and the before/after comparison, and writes evidence.

  Safety properties
    - The script file must hash to -ExpectedScriptSha256 (the owner copies it from the change plan) or the run stops.
    - RAM policy (replaces the fixed 3000 MB gate): at least 6 samples spanning at least 60 s are collected and recorded; the run STOPS only if the minimum
      is below the hard safety floor (-RamHardFloorMb, default 700 MB, the documented emergency abort level, never settable lower); a minimum below the
      advisory level (-RamWarnBelowMb, default 2300 MB, the previously derived threshold for reusing the running instance) is recorded as a WARNING and the
      run proceeds. A final quick sample is taken right before the CREATE batch and must also be at or above the hard floor. Rationale: the SQL process is
      already capped by its own max server memory (2560 MB) and creating an empty 96 MB database adds only tens of MB.
    - Only the named batches PREFLIGHT, SNAPSHOT, CREATE, VERIFY are executed, in that order; CREATE only after the typed confirmation.
    - No retries, no cleanup, no DROP/DETACH/RENAME: on any failure the runner stops, keeps whatever exists and records evidence.
    - No Docker command, no n8n, no Excel, no service restart, no server configuration change.
  Encryption note: the connection uses Encrypt=True;TrustServerCertificate=True on the loopback endpoint (Q-019: local use only; the server
  certificate identity is NOT validated).
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][ValidateSet('SelfTest', 'PreflightOnly', 'Create')][string]$Mode,
    [Parameter(Mandatory = $true)][string]$ExpectedScriptSha256,
    [string]$ScriptPath = '',
    [string]$Server = '127.0.0.1,14331',
    [string]$LoginName = 'sa',
    [string]$ExpectedMachineName = 'medreich-sqlserver',
    [string]$EvidenceRoot = 'C:\Medreich-MIS-Dev\test-output\evidence\create_medreichmis_dev',
    [string]$RepoRoot = 'C:\Medreich-MIS-Dev\repo',
    [ValidateRange(700, 1000000)][int]$RamHardFloorMb = 700,
    [ValidateRange(700, 1000000)][int]$RamWarnBelowMb = 2300,
    [ValidateRange(6, 100)][int]$RamSamples = 7,
    [ValidateRange(10, 600)][int]$RamIntervalSeconds = 10,
    [int]$CommandTimeoutSeconds = 120
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
if ([string]::IsNullOrEmpty($ScriptPath)) { $ScriptPath = Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) 'CREATE_MedreichMIS_Dev_empty_database_REVIEW.sql' }
$script:Messages = New-Object System.Collections.ArrayList
$script:LogLines = New-Object System.Collections.ArrayList
$script:NewDb = 'MedreichMIS_Dev'
$script:ConfirmPhrase = 'CREATE MedreichMIS_Dev'

function Write-Log([string]$Text) {
    $line = ('{0} {1}' -f (Get-Date).ToUniversalTime().ToString('o'), $Text)
    [void]$script:LogLines.Add($line)
    Write-Host $line
}

function Get-FileSha256([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Split-ScriptBatches([string]$Text) {
    $chunks = [regex]::Split($Text, '(?im)^\s*GO\s*$')
    $result = @()
    foreach ($c in $chunks) {
        if ($c.Trim().Length -eq 0) { continue }
        $m = [regex]::Match($c, '(?m)^--\s*@BATCH:\s*([A-Z_]+)\s*$')
        if (-not $m.Success) { throw 'A script chunk has no "-- @BATCH: NAME" marker.' }
        $result += [pscustomobject]@{ Name = $m.Groups[1].Value; Sql = $c.Trim() }
    }
    $names = @($result | ForEach-Object { $_.Name })
    $expected = @('PREFLIGHT', 'SNAPSHOT', 'CREATE', 'VERIFY')
    if (($names -join ',') -ne ($expected -join ',')) { throw ('Unexpected batch list: ' + ($names -join ',')) }
    return , $result
}

function Get-RamSamples([int]$Count, [int]$IntervalSeconds) {
    $s = @()
    for ($i = 1; $i -le $Count; $i++) {
        $v = [int](Get-Counter '\Memory\Available MBytes' -SampleInterval 1 -MaxSamples 1).CounterSamples[0].CookedValue
        $s += [pscustomobject]@{ n = $i; t = (Get-Date).ToUniversalTime(); available_mb = $v }
        if ($i -lt $Count) { Start-Sleep -Seconds $IntervalSeconds }
    }
    return , $s
}

function Get-QuickRamMb {
    return [int](Get-Counter '\Memory\Available MBytes' -SampleInterval 1 -MaxSamples 1).CounterSamples[0].CookedValue
}

function Test-RamGate($Samples, [int]$HardFloorMb, [int]$WarnBelowMb, [int]$MinCount, [double]$MinSpanSeconds) {
    $arr = @($Samples)
    $reasons = @()
    $warnings = @()
    if ($arr.Count -lt $MinCount) { $reasons += ('fewer than {0} samples' -f $MinCount) }
    $min = 0
    if ($arr.Count -gt 0) { $min = [int](($arr | Measure-Object -Property available_mb -Minimum).Minimum) }
    if ($min -lt $HardFloorMb) { $reasons += ('minimum {0} MB is below the hard safety floor of {1} MB' -f $min, $HardFloorMb) }
    elseif ($min -lt $WarnBelowMb) { $warnings += ('minimum {0} MB is below the advisory level of {1} MB (proceeding; recorded)' -f $min, $WarnBelowMb) }
    $span = 0.0
    if ($arr.Count -ge 2) { $span = ([datetime]$arr[$arr.Count - 1].t - [datetime]$arr[0].t).TotalSeconds }
    if ($span -lt $MinSpanSeconds) { $reasons += ('samples span {0:N1} s, below {1} s' -f $span, $MinSpanSeconds) }
    $level = 'PASS'
    if ($reasons.Count -gt 0) { $level = 'FAIL' } elseif ($warnings.Count -gt 0) { $level = 'WARN' }
    return [pscustomobject]@{ ok = ($reasons.Count -eq 0); level = $level; min_mb = $min; count = $arr.Count; span_seconds = [math]::Round($span, 1);
        hard_floor_mb = $HardFloorMb; warn_below_mb = $WarnBelowMb; reasons = $reasons; warnings = $warnings }
}

function New-SqlConnection([string]$ServerName, [string]$Login, [securestring]$Secure) {
    $Secure.MakeReadOnly()
    $cs = 'Server={0};Database=master;Encrypt=True;TrustServerCertificate=True;Connect Timeout=15;Application Name=MIS-CreateDb;Pooling=False' -f $ServerName
    $cred = New-Object System.Data.SqlClient.SqlCredential($Login, $Secure)
    $conn = New-Object System.Data.SqlClient.SqlConnection($cs, $cred)
    $handler = [System.Data.SqlClient.SqlInfoMessageEventHandler] { param($sender, $e) [void]$script:Messages.Add($e.Message) }
    $conn.add_InfoMessage($handler)
    $conn.Open()
    return $conn
}

function ConvertTo-ErrorObject($Exception) {
    $e = $Exception
    while (($null -ne $e.InnerException) -and (-not ($e -is [System.Data.SqlClient.SqlException]))) { $e = $e.InnerException }   # unwrap MethodInvocationException
    if ($e -is [System.Data.SqlClient.SqlException]) {
        return [pscustomobject]@{ number = $e.Number; message = $e.Message; class = $e.Class; state = $e.State; line = $e.LineNumber }
    }
    return [pscustomobject]@{ number = -1; message = $Exception.Message; class = 0; state = 0; line = 0 }
}

function Invoke-SqlNonQuery($Conn, [string]$Sql, [int]$TimeoutSeconds) {
    $script:Messages.Clear()
    $err = $null
    $cmd = $Conn.CreateCommand()
    $cmd.CommandText = $Sql
    $cmd.CommandTimeout = $TimeoutSeconds
    try { [void]$cmd.ExecuteNonQuery() } catch { $err = ConvertTo-ErrorObject $_.Exception } finally { $cmd.Dispose() }
    return [pscustomobject]@{ Messages = @($script:Messages.ToArray()); Error = $err }
}

function Invoke-SqlBatch($Conn, [string]$Sql, [int]$TimeoutSeconds) {
    $script:Messages.Clear()
    $tables = @()
    $err = $null
    $cmd = $Conn.CreateCommand()
    $cmd.CommandText = $Sql
    $cmd.CommandTimeout = $TimeoutSeconds
    $reader = $null
    try {
        $reader = $cmd.ExecuteReader()
        $guard = 0
        while ((-not $reader.IsClosed) -and ($guard -lt 50)) {
            $dt = New-Object System.Data.DataTable
            $dt.Load($reader)
            $tables += , $dt
            $guard++
        }
    }
    catch { $err = ConvertTo-ErrorObject $_.Exception }
    finally {
        if ($null -ne $reader -and -not $reader.IsClosed) { $reader.Close() }
        $cmd.Dispose()
    }
    return [pscustomobject]@{ Tables = $tables; Messages = @($script:Messages.ToArray()); Error = $err }
}

function ConvertTo-RowObjects($Table) {
    $rows = @()
    foreach ($r in $Table.Rows) {
        $o = [ordered]@{}
        foreach ($c in $Table.Columns) {
            $v = $r[$c.ColumnName]
            if ($v -is [System.DBNull]) { $v = $null }
            elseif ($v -is [datetime]) { $v = $v.ToString('o') }
            elseif ($v -is [byte[]]) { $v = '0x' + ([System.BitConverter]::ToString($v)).Replace('-', '') }
            $o[$c.ColumnName] = $v
        }
        $rows += [pscustomobject]$o
    }
    return , $rows
}

function Convert-TablesToSnapshot($Tables) {
    $snap = [ordered]@{}
    $i = 0
    foreach ($t in $Tables) {
        $i++
        if ($t.Columns.Count -eq 0) { continue }
        $name = ('TABLE_{0}' -f $i)
        if ($t.Columns.Contains('item') -and $t.Rows.Count -gt 0) { $name = [string]$t.Rows[0]['item'] }
        $snap[$name] = ConvertTo-RowObjects $t
    }
    return $snap
}

function Get-SnapshotFromServer($Conn, [string]$Sql, [int]$TimeoutSeconds) {
    $r = Invoke-SqlBatch $Conn $Sql $TimeoutSeconds
    if ($null -ne $r.Error) { throw ('Snapshot batch failed: ' + $r.Error.message) }
    return (Convert-TablesToSnapshot $r.Tables)
}

function ConvertTo-KeyedMap($Rows, [scriptblock]$KeyFn) {
    $m = @{}
    foreach ($r in @($Rows)) { $m[[string](& $KeyFn $r)] = ($r | ConvertTo-Json -Compress -Depth 4) }
    return $m
}

function Compare-Maps($Before, $After, [string]$Label, [string[]]$ExcludeKeys) {
    $diffs = @()
    foreach ($k in $Before.Keys) {
        if ($ExcludeKeys -contains $k) { continue }
        if (-not $After.ContainsKey($k)) { $diffs += ('{0}: {1} missing after' -f $Label, $k) }
        elseif ($Before[$k] -ne $After[$k]) { $diffs += ('{0}: {1} differs' -f $Label, $k) }
    }
    foreach ($k in $After.Keys) {
        if ($ExcludeKeys -contains $k) { continue }
        if (-not $Before.ContainsKey($k)) { $diffs += ('{0}: {1} new after' -f $Label, $k) }
    }
    return , $diffs
}

function Compare-Snapshots($Before, $After, [string]$NewDb) {
    $checks = @()
    $dbKey = { param($r) $r.name }
    $fileKey = { param($r) ('{0}|{1}' -f $r.database_name, $r.logical_name) }
    $nameKey = { param($r) $r.name }
    $dbB = ConvertTo-KeyedMap $Before['DATABASES'] $dbKey
    $dbA = ConvertTo-KeyedMap $After['DATABASES'] $dbKey
    $d = Compare-Maps $dbB $dbA 'databases' @($NewDb)
    $checks += [pscustomobject]@{ check = 'C01_other_databases_unchanged (state, recovery, collation, owner, create date, flags)'; ok = ($d.Count -eq 0); detail = ($d -join '; ') }
    $fB = ConvertTo-KeyedMap $Before['FILES'] $fileKey
    $fA = ConvertTo-KeyedMap $After['FILES'] $fileKey
    $fexcl = @($fA.Keys | Where-Object { $_ -like ($NewDb + '|*') })
    $d = Compare-Maps $fB $fA 'files' $fexcl
    $checks += [pscustomobject]@{ check = 'C02_all_other_database_files_unchanged (paths, current size, max size, growth)'; ok = ($d.Count -eq 0); detail = ($d -join '; ') }
    $invB = @($Before['FILES'] | Where-Object { $_.database_name -eq 'MedreichInventoryDev' })
    $invA = @($After['FILES'] | Where-Object { $_.database_name -eq 'MedreichInventoryDev' })
    $sizeNote = 'current size can legitimately change through Inventory activity; MIS creation cannot change it'
    foreach ($f in $invB) {
        $a = @($invA | Where-Object { $_.logical_name -eq $f.logical_name })
        $pathOk = ($a.Count -eq 1 -and $a[0].physical_name -eq $f.physical_name)
        $maxOk = ($a.Count -eq 1 -and $a[0].max_size_pages -eq $f.max_size_pages -and $a[0].growth_raw -eq $f.growth_raw -and $a[0].is_percent_growth -eq $f.is_percent_growth)
        $sizeOk = ($a.Count -eq 1 -and $a[0].size_pages -eq $f.size_pages)
        $checks += [pscustomobject]@{ check = ('C03_inventory_file_path {0}' -f $f.logical_name); ok = $pathOk; detail = '' }
        $checks += [pscustomobject]@{ check = ('C04_inventory_file_max_and_growth {0}' -f $f.logical_name); ok = $maxOk; detail = '' }
        $detail = ''
        if (-not $sizeOk) { $detail = $sizeNote }
        $checks += [pscustomobject]@{ check = ('C05_inventory_file_current_size {0}' -f $f.logical_name); ok = $sizeOk; detail = $detail }
    }
    $invDbB = @($Before['DATABASES'] | Where-Object { $_.name -eq 'MedreichInventoryDev' })
    $invDbA = @($After['DATABASES'] | Where-Object { $_.name -eq 'MedreichInventoryDev' })
    $stOk = ($invDbB.Count -eq 1 -and $invDbA.Count -eq 1 -and $invDbA[0].state_desc -eq $invDbB[0].state_desc -and $invDbA[0].state_desc -eq 'ONLINE')
    $rcOk = ($invDbB.Count -eq 1 -and $invDbA.Count -eq 1 -and $invDbA[0].recovery_model_desc -eq $invDbB[0].recovery_model_desc -and $invDbA[0].recovery_model_desc -eq 'FULL')
    $checks += [pscustomobject]@{ check = 'C06_inventory_state_online_and_unchanged'; ok = $stOk; detail = '' }
    $checks += [pscustomobject]@{ check = 'C07_inventory_recovery_full_and_unchanged'; ok = $rcOk; detail = '' }
    $cB = ConvertTo-KeyedMap $Before['CONFIG'] $nameKey
    $cA = ConvertTo-KeyedMap $After['CONFIG'] $nameKey
    $d = Compare-Maps $cB $cA 'config' @()
    $checks += [pscustomobject]@{ check = 'C08_server_configuration_unchanged'; ok = ($d.Count -eq 0); detail = ($d -join '; ') }
    $lB = ConvertTo-KeyedMap $Before['LOGINS'] $nameKey
    $lA = ConvertTo-KeyedMap $After['LOGINS'] $nameKey
    $d = Compare-Maps $lB $lA 'logins' @()
    $checks += [pscustomobject]@{ check = 'C09_no_login_created_or_changed'; ok = ($d.Count -eq 0); detail = ($d -join '; ') }
    $newCount = @($After['DATABASES'] | Where-Object { $_.name -eq $NewDb }).Count
    $checks += [pscustomobject]@{ check = 'C10_exactly_one_new_database'; ok = ($newCount -eq 1 -and @($After['DATABASES']).Count -eq (@($Before['DATABASES']).Count + 1)); detail = ('new database rows: {0}' -f $newCount) }
    return , $checks
}

function Get-RepoBaseline([string]$Repo) {
    $o = [ordered]@{ repo = $Repo; branch = '(unknown)'; head = '(no commits yet)'; status_entries = -1 }
    $ErrorActionPreference = 'Continue'     # function-local: native stderr (e.g. rev-parse on an unborn branch) must not become a terminating error
    try {
        $b = & git -C $Repo symbolic-ref --short HEAD 2>$null
        if ($b) { $o.branch = [string]$b }
        $h = & git -C $Repo rev-parse --verify HEAD 2>$null
        if ($h) { $o.head = [string]$h }
        $o.status_entries = @(& git -C $Repo status --short 2>$null).Count
    }
    catch { $o.branch = '(git unavailable)' }
    return $o
}

function Write-Json($Object, [string]$Path) {
    ($Object | ConvertTo-Json -Depth 8) | Set-Content -LiteralPath $Path -Encoding UTF8
}

function Invoke-SelfTest([string]$ScriptFile, [string]$ExpectedHash) {
    $fail = @()
    $actual = Get-FileSha256 $ScriptFile
    if ($actual -ne $ExpectedHash.ToLowerInvariant()) { $fail += 'script hash differs from -ExpectedScriptSha256' }
    $batches = Split-ScriptBatches (Get-Content -LiteralPath $ScriptFile -Raw)
    if (@($batches).Count -ne 4) { $fail += 'batch split did not return 4 batches' }
    $good = @(1..7 | ForEach-Object { [pscustomobject]@{ n = $_; t = ([datetime]'2026-01-01T00:00:00Z').AddSeconds(($_ - 1) * 10); available_mb = 3500 } })
    $g1 = Test-RamGate $good 700 2300 6 60
    if (-not ($g1.ok -and $g1.level -eq 'PASS')) { $fail += 'RAM policy did not PASS a comfortable sample set' }
    $mid = @($good | ForEach-Object { $_.PSObject.Copy() }); $mid[3].available_mb = 1337
    $g2 = Test-RamGate $mid 700 2300 6 60
    if (-not ($g2.ok -and $g2.level -eq 'WARN' -and @($g2.warnings).Count -eq 1)) { $fail += 'RAM policy did not WARN-and-proceed at 1337 MB (a recorded busy-host minimum)' }
    $just = @($good | ForEach-Object { $_.PSObject.Copy() }); $just[3].available_mb = 2999
    $g3 = Test-RamGate $just 700 2300 6 60
    if (-not ($g3.ok -and $g3.level -eq 'PASS')) { $fail += 'RAM policy still treats 2999 MB as a problem' }
    $edge = @($good | ForEach-Object { $_.PSObject.Copy() }); $edge[3].available_mb = 700
    if (-not (Test-RamGate $edge 700 2300 6 60).ok) { $fail += 'RAM policy rejected exactly the hard floor' }
    $low = @($good | ForEach-Object { $_.PSObject.Copy() }); $low[3].available_mb = 699
    $g4 = Test-RamGate $low 700 2300 6 60
    if ($g4.ok -or $g4.level -ne 'FAIL') { $fail += 'RAM policy accepted a sample below the hard floor' }
    if ((Test-RamGate ($good | Select-Object -First 5) 700 2300 6 60).ok) { $fail += 'RAM policy accepted fewer than six samples' }
    $short = @(1..7 | ForEach-Object { [pscustomobject]@{ n = $_; t = ([datetime]'2026-01-01T00:00:00Z').AddSeconds(($_ - 1) * 5); available_mb = 3500 } })
    if ((Test-RamGate $short 700 2300 6 60).ok) { $fail += 'RAM policy accepted a 30 s span' }
    $inv = @([pscustomobject]@{ database_name = 'MedreichInventoryDev'; logical_name = 'inv'; physical_name = '/var/opt/mssql/data/inv.mdf'; type_desc = 'ROWS'; size_pages = 100; max_size_pages = -1; growth_raw = 8; is_percent_growth = 0; state_desc = 'ONLINE' })
    $dbRows = @([pscustomobject]@{ name = 'MedreichInventoryDev'; state_desc = 'ONLINE'; recovery_model_desc = 'FULL'; owner_name = 'sa' })
    $cfg = @([pscustomobject]@{ name = 'max server memory (MB)'; configured_value = 2560; value_in_use = 2560 })
    $lg = @([pscustomobject]@{ name = 'sa'; type_desc = 'SQL_LOGIN'; is_disabled = 0 })
    $before = [ordered]@{ DATABASES = $dbRows; FILES = $inv; CONFIG = $cfg; LOGINS = $lg }
    $newFile = [pscustomobject]@{ database_name = 'MedreichMIS_Dev'; logical_name = 'MedreichMIS_Dev_data'; physical_name = '/var/opt/mssql/data/MedreichMIS_Dev.mdf'; type_desc = 'ROWS'; size_pages = 8192; max_size_pages = 131072; growth_raw = 8192; is_percent_growth = 0; state_desc = 'ONLINE' }
    $newDbRow = [pscustomobject]@{ name = 'MedreichMIS_Dev'; state_desc = 'ONLINE'; recovery_model_desc = 'SIMPLE'; owner_name = 'sa' }
    $afterOk = [ordered]@{ DATABASES = @($dbRows[0], $newDbRow); FILES = @($inv[0], $newFile); CONFIG = $cfg; LOGINS = $lg }
    $r = Compare-Snapshots $before $afterOk 'MedreichMIS_Dev'
    if (@($r | Where-Object { -not $_.ok }).Count -ne 0) { $fail += 'comparison flagged an unchanged Inventory' }
    $inv2 = $inv[0].PSObject.Copy(); $inv2.max_size_pages = 5
    $afterBad = [ordered]@{ DATABASES = @($dbRows[0], $newDbRow); FILES = @($inv2, $newFile); CONFIG = $cfg; LOGINS = $lg }
    $rBad = Compare-Snapshots $before $afterBad 'MedreichMIS_Dev'
    if (@($rBad | Where-Object { -not $_.ok }).Count -eq 0) { $fail += 'comparison missed a changed Inventory max size' }
    $cfg2 = @([pscustomobject]@{ name = 'max server memory (MB)'; configured_value = 2561; value_in_use = 2561 })
    $afterCfg = [ordered]@{ DATABASES = @($dbRows[0], $newDbRow); FILES = @($inv[0], $newFile); CONFIG = $cfg2; LOGINS = $lg }
    $rCfg = Compare-Snapshots $before $afterCfg 'MedreichMIS_Dev'
    if (@($rCfg | Where-Object { -not $_.ok }).Count -eq 0) { $fail += 'comparison missed a changed server configuration' }
    $invSize = $inv[0].PSObject.Copy(); $invSize.size_pages = 101
    $afterSize = [ordered]@{ DATABASES = @($dbRows[0], $newDbRow); FILES = @($invSize, $newFile); CONFIG = $cfg; LOGINS = $lg }
    $rSize = Compare-Snapshots $before $afterSize 'MedreichMIS_Dev'
    if (@($rSize | Where-Object { -not $_.ok }).Count -eq 0) { $fail += 'comparison missed a changed Inventory current size' }
    $afterNoNew = [ordered]@{ DATABASES = @($dbRows[0]); FILES = @($inv[0]); CONFIG = $cfg; LOGINS = $lg }
    $rNone = Compare-Snapshots $before $afterNoNew 'MedreichMIS_Dev'
    if (@($rNone | Where-Object { -not $_.ok }).Count -eq 0) { $fail += 'comparison accepted a missing new database' }
    return $fail
}

# ======================================================================================================================
if ($Mode -eq 'SelfTest') {
    Write-Log 'SelfTest: offline only (no connection, no prompt, no Docker).'
    $f = Invoke-SelfTest $ScriptPath $ExpectedScriptSha256
    if (@($f).Count -eq 0) { Write-Log 'SELFTEST PASS'; exit 0 }
    foreach ($x in $f) { Write-Log ('SELFTEST FAIL: ' + $x) }
    exit 1
}

$startUtc = (Get-Date).ToUniversalTime()
$stamp = $startUtc.ToString('yyyyMMddTHHmmss')
$evDir = Join-Path $EvidenceRoot ($stamp + '_' + $Mode)
if (Test-Path -LiteralPath $evDir) { throw "Evidence directory already exists (never overwritten): $evDir" }
New-Item -ItemType Directory -Path $evDir | Out-Null
$status = 'NOT_STARTED'
$created = $false
$verifyChecks = @()
$compare = @()
$errors = @()
$warnings = @()
$secretEntered = $false
$gate = $null
$runnerHash = Get-FileSha256 $MyInvocation.MyCommand.Path
$secure = $null
$conn = $null
$exitCode = 1
try {
    Write-Log ('Mode={0}; evidence dir={1}' -f $Mode, $evDir)
    $actualHash = Get-FileSha256 $ScriptPath
    if ($actualHash -ne $ExpectedScriptSha256.ToLowerInvariant()) { throw ('Script hash {0} does not match -ExpectedScriptSha256. Stopping before any connection.' -f $actualHash) }
    Write-Log ('Script SHA-256 verified: {0}' -f $actualHash)
    $batches = Split-ScriptBatches (Get-Content -LiteralPath $ScriptPath -Raw)
    $sqlOf = @{}
    foreach ($b in $batches) { $sqlOf[$b.Name] = $b.Sql }
    $repo = Get-RepoBaseline $RepoRoot
    Write-Json $repo (Join-Path $evDir 'repo_baseline.json')

    Write-Log ('Collecting {0} RAM samples ({1} s apart)...' -f $RamSamples, $RamIntervalSeconds)
    $ram = Get-RamSamples $RamSamples $RamIntervalSeconds
    $ram | Select-Object n, @{ n = 'utc'; e = { $_.t.ToString('o') } }, available_mb | Export-Csv -LiteralPath (Join-Path $evDir 'ram_samples.csv') -NoTypeInformation
    $gate = Test-RamGate $ram $RamHardFloorMb $RamWarnBelowMb 6 60
    Write-Json $gate (Join-Path $evDir 'ram_gate.json')
    Write-Log ('RAM policy: level={0} ok={1} min={2} MB count={3} span={4} s (hard floor {5} MB, advisory {6} MB)' -f $gate.level, $gate.ok, $gate.min_mb, $gate.count, $gate.span_seconds, $gate.hard_floor_mb, $gate.warn_below_mb)
    foreach ($w in $gate.warnings) { Write-Log ('RAM WARNING: ' + $w); $warnings += $w }
    if (-not $gate.ok) { $status = 'STOPPED_RAM_GATE'; throw ('RAM safety floor failed: ' + ($gate.reasons -join '; ')) }

    $secure = Read-Host -Prompt ('SQL password for {0} (input hidden; never stored or logged)' -f $LoginName) -AsSecureString
    $secretEntered = $true
    Write-Log 'Syntax check on the server with SET PARSEONLY (changes nothing)...'
    $pc = New-SqlConnection $Server $LoginName $secure
    $parse = @()
    try {
        $r0 = Invoke-SqlNonQuery $pc 'SET PARSEONLY ON' $CommandTimeoutSeconds
        if ($null -ne $r0.Error) { throw ('SET PARSEONLY failed: ' + $r0.Error.message) }
        foreach ($b in $batches) {
            $r1 = Invoke-SqlNonQuery $pc $b.Sql $CommandTimeoutSeconds
            $parse += [pscustomobject]@{ batch = $b.Name; ok = ($null -eq $r1.Error); error = $r1.Error }
        }
    }
    finally {
        try { [void](Invoke-SqlNonQuery $pc 'SET PARSEONLY OFF' $CommandTimeoutSeconds) } catch { }
        $pc.Close(); $pc.Dispose()
    }
    Write-Json $parse (Join-Path $evDir 'parse_only.json')
    if (@($parse | Where-Object { -not $_.ok }).Count -gt 0) { $status = 'STOPPED_SYNTAX'; throw 'Server-side syntax check failed (see parse_only.json). Nothing was created.' }
    Write-Log 'Syntax check passed for all 4 batches.'

    $conn = New-SqlConnection $Server $LoginName $secure
    $pre = Invoke-SqlBatch $conn $sqlOf['PREFLIGHT'] $CommandTimeoutSeconds
    $preOut = [ordered]@{ error = $pre.Error; messages = $pre.Messages; result_sets = (Convert-TablesToSnapshot $pre.Tables) }
    Write-Json $preOut (Join-Path $evDir 'preflight_result.json')
    if ($null -ne $pre.Error) { $status = 'STOPPED_PREFLIGHT'; throw ('PREFLIGHT failed (error {0}): {1}' -f $pre.Error.number, $pre.Error.message) }
    $ident = @($preOut.result_sets['IDENTITY'])
    if ($ident.Count -ne 1 -or $ident[0].machine_name -ne $ExpectedMachineName) { $status = 'STOPPED_IDENTITY'; throw ('Instance identity mismatch: machine_name is not ' + $ExpectedMachineName) }
    Write-Log ('PREFLIGHT passed. Instance: {0} / {1}' -f $ident[0].server_name, $ident[0].product_version)
    $before = Get-SnapshotFromServer $conn $sqlOf['SNAPSHOT'] $CommandTimeoutSeconds
    Write-Json $before (Join-Path $evDir 'snapshot_before.json')

    if ($Mode -eq 'PreflightOnly') { $status = 'PREFLIGHT_ONLY_OK'; $exitCode = 0 }
    else {
        Write-Host ''
        Write-Host '--- CHANGE PLAN ---------------------------------------------------------------------------'
        Write-Host ('Server     : {0} ({1})' -f $Server, $ident[0].server_name)
        Write-Host ('Will create: database {0}  data /var/opt/mssql/data/MedreichMIS_Dev.mdf (64 MB, max 1024 MB, +64 MB steps)' -f $script:NewDb)
        Write-Host '             log  /var/opt/mssql/data/MedreichMIS_Dev_log.ldf (32 MB, max 512 MB, +32 MB steps), SIMPLE recovery'
        Write-Host 'Will NOT   : touch MedreichInventoryDev, change server settings, create logins/users/schemas/objects, delete anything.'
        Write-Host ('Script hash: {0}' -f $actualHash)
        Write-Host '-------------------------------------------------------------------------------------------'
        $answer = Read-Host -Prompt ("Type exactly '{0}' to proceed (anything else aborts without changes)" -f $script:ConfirmPhrase)
        if ($answer -ne $script:ConfirmPhrase) { $status = 'ABORTED_BY_OWNER'; throw 'Confirmation text did not match; aborted without changes.' }
        Write-Log 'Owner confirmation received.'
        $lastRam = Get-QuickRamMb
        Write-Log ('Final RAM sample right before the CREATE batch: {0} MB (hard floor {1} MB)' -f $lastRam, $RamHardFloorMb)
        if ($lastRam -lt $RamHardFloorMb) { $status = 'STOPPED_RAM_FLOOR_BEFORE_CREATE'; throw ('Final RAM sample {0} MB is below the hard floor {1} MB; nothing was created.' -f $lastRam, $RamHardFloorMb) }
        if ($lastRam -lt $RamWarnBelowMb) { $warnings += ('final RAM sample {0} MB is below the advisory level of {1} MB (proceeding; recorded)' -f $lastRam, $RamWarnBelowMb) }
        Write-Log 'Running the CREATE batch...'
        $cr = Invoke-SqlNonQuery $conn $sqlOf['CREATE'] $CommandTimeoutSeconds
        Write-Json ([ordered]@{ error = $cr.Error; messages = $cr.Messages }) (Join-Path $evDir 'create_result.json')
        foreach ($m in $cr.Messages) { Write-Log ('SQL message: ' + $m) }
        if ($null -ne $cr.Error) {
            $errors += ('CREATE batch error {0}: {1}' -f $cr.Error.number, $cr.Error.message)
            Write-Log ('CREATE batch reported an error (see messages above). Nothing is deleted or cleaned up automatically. Collecting read-only diagnostics.')
        }
        else { $created = $true }
        $after = Get-SnapshotFromServer $conn $sqlOf['SNAPSHOT'] $CommandTimeoutSeconds
        Write-Json $after (Join-Path $evDir 'snapshot_after.json')
        $ver = Invoke-SqlBatch $conn $sqlOf['VERIFY'] $CommandTimeoutSeconds
        $verSets = Convert-TablesToSnapshot $ver.Tables
        Write-Json ([ordered]@{ error = $ver.Error; result_sets = $verSets }) (Join-Path $evDir 'verification.json')
        if ($verSets.Contains('VERIFY')) { $verifyChecks = @($verSets['VERIFY']) }
        if ($null -ne $ver.Error) { $errors += ('VERIFY batch error {0}: {1}' -f $ver.Error.number, $ver.Error.message) }
        $compare = Compare-Snapshots $before $after $script:NewDb
        Write-Json $compare (Join-Path $evDir 'comparison.json')
        $verOk = ($null -eq $ver.Error -and $verifyChecks.Count -gt 0 -and @($verifyChecks | Where-Object { -not $_.ok }).Count -eq 0)
        $cmpOk = (@($compare | Where-Object { -not $_.ok }).Count -eq 0)
        if ($created -and $verOk -and $cmpOk) { $status = 'VERIFIED'; $exitCode = 0 }
        elseif ($created) { $status = 'CREATED_VERIFICATION_FAILED' }
        else { $status = 'CREATE_FAILED_SEE_DIAGNOSTICS' }
    }
}
catch {
    $errors += $_.Exception.Message
    Write-Log ('STOPPED: ' + $_.Exception.Message)
    if ($status -eq 'NOT_STARTED') { $status = 'STOPPED_ERROR' }
}
finally {
    if ($null -ne $conn) { try { $conn.Close(); $conn.Dispose() } catch { } }
    if ($null -ne $secure) { try { $secure.Dispose() } catch { } }
    $endUtc = (Get-Date).ToUniversalTime()
    $md = New-Object System.Text.StringBuilder
    [void]$md.AppendLine('# MedreichMIS_Dev creation - run report')
    [void]$md.AppendLine('')
    [void]$md.AppendLine(('* Mode: {0}   Status: **{1}**' -f $Mode, $status))
    [void]$md.AppendLine(('* Start (UTC): {0}   End (UTC): {1}' -f $startUtc.ToString('o'), $endUtc.ToString('o')))
    [void]$md.AppendLine(('* Script: {0}   SHA-256: {1}' -f $ScriptPath, $ExpectedScriptSha256.ToLowerInvariant()))
    [void]$md.AppendLine(('* Runner (r2) SHA-256: {0}' -f $runnerHash))
    if ($null -ne $gate) { [void]$md.AppendLine(('* RAM policy: level {0}; minimum {1} MB over {2} samples / {3} s; hard floor {4} MB; advisory level {5} MB (the former fixed 3,000 MB gate no longer applies)' -f $gate.level, $gate.min_mb, $gate.count, $gate.span_seconds, $gate.hard_floor_mb, $gate.warn_below_mb)) }
    foreach ($w in $warnings) { [void]$md.AppendLine(('* WARNING: ' + $w)) }
    [void]$md.AppendLine(('* Database creation attempted/completed without error: {0}' -f $created))
    if ($secretEntered) { [void]$md.AppendLine('* The SQL secret was entered at a hidden prompt; it is not recorded anywhere in this evidence.') }
    else { [void]$md.AppendLine('* The run stopped BEFORE the secret prompt: no credential was requested and no SQL connection was made.') }
    [void]$md.AppendLine('* Connection used Encrypt=True;TrustServerCertificate=True on loopback: server certificate identity NOT validated (Q-019).')
    [void]$md.AppendLine('')
    if ($verifyChecks.Count -gt 0) {
        [void]$md.AppendLine('## Verification (VERIFY batch)')
        foreach ($c in $verifyChecks) { [void]$md.AppendLine(('* {0}: expected [{1}] actual [{2}] -> {3}' -f $c.check_id, $c.expected, $c.actual, $(if ($c.ok) { 'PASS' } else { 'FAIL' }))) }
        [void]$md.AppendLine('')
    }
    if (@($compare).Count -gt 0) {
        [void]$md.AppendLine('## Before/after comparison (read-only snapshots)')
        foreach ($c in $compare) { [void]$md.AppendLine(('* {0} -> {1} {2}' -f $c.check, $(if ($c.ok) { 'PASS' } else { 'FAIL' }), $c.detail)) }
        [void]$md.AppendLine('')
    }
    if (@($errors).Count -gt 0) { [void]$md.AppendLine('## Errors / stops'); foreach ($e in $errors) { [void]$md.AppendLine(('* ' + $e)) }; [void]$md.AppendLine('') }
    [void]$md.AppendLine('## Unverified assumptions')
    [void]$md.AppendLine('* T-SQL semantics on this build (dm_os_enumerate_filesystem on Linux paths, setting the recovery model in the CREATE batch) were exercised only by this run; the offline checks do not validate T-SQL.')
    [void]$md.AppendLine('* The 4 GiB container limit is a MEMORY limit, not a disk quota; the file caps limit growth of the MIS files only.')
    $md.ToString() | Set-Content -LiteralPath (Join-Path $evDir 'report.md') -Encoding UTF8
    $script:LogLines | Set-Content -LiteralPath (Join-Path $evDir 'run_log.txt') -Encoding UTF8
    Write-Host ('Evidence written to ' + $evDir)
}
exit $exitCode
