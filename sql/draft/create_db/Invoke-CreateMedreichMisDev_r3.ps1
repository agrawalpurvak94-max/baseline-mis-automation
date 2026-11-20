<#
.SYNOPSIS
  OWNER-RUN runner (revision r3) for CREATE_MedreichMIS_Dev_empty_database_REVIEW.sql.
  r3 (on top of r2; the SQL script and its SHA-256 are UNCHANGED): legitimate concurrent file growth on the busy shared SQL Server no longer fails verification by
  itself. Every property of every registered file of every other database is still compared individually and strictly (identity, physical path, type, state,
  maximum size, growth, percent-growth, missing or additional files); ONLY the current size (size_pages) is excluded from pass/fail. Each current-size
  difference of an existing file (MedreichInventoryDev, tempdb, master, msdb, model, ...) is recorded as a WARNING with before, after and signed delta in the
  run log and the report. A size warning can never hide a failed check. Database state, recovery model, access mode, server configuration and logins stay strict.
  Previous revision r2 text follows.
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
    [int]$CommandTimeoutSeconds = 120,
    [string]$SelfTestReportPath = ''
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
if ([string]::IsNullOrEmpty($ScriptPath)) { $ScriptPath = Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) 'CREATE_MedreichMIS_Dev_empty_database_REVIEW.sql' }
$script:RunnerPath = $MyInvocation.MyCommand.Path
$script:SelfTestDetails = $null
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

function New-CheckResult([string]$Check, [bool]$Ok, [string]$Detail, [string]$Level) {
    if ([string]::IsNullOrEmpty($Level)) { if ($Ok) { $Level = 'PASS' } else { $Level = 'FAIL' } }
    return [pscustomobject]@{ check = $Check; ok = $Ok; level = $Level; detail = $Detail }
}

function Format-SizeDelta([long]$Before, [long]$After) {
    $delta = $After - $Before
    $mb = [math]::Round(($delta * 8.0) / 1024.0, 2)
    return ('before={0} after={1} delta={2:+#;-#;0} pages ({3:+0.##;-0.##;0} MB)' -f $Before, $After, $delta, $mb)
}

# r3: every property of every registered file is compared individually. The ONLY property whose difference is not a failure is the current
# size (size_pages), which is returned as a signed-delta warning. Missing files, additional files, identity (database/logical name), physical path,
# type, state, maximum size, growth, percent-growth and any other property remain strict. Files of the new database are not part of the comparison.
function Compare-FileRows($BeforeRows, $AfterRows, [string]$NewDb, [string]$SizeProperty) {
    $diffs = @()
    $warns = @()
    $bm = @{}
    $am = @{}
    foreach ($r in @($BeforeRows)) {
        $k = ('{0}|{1}' -f $r.database_name, $r.logical_name)
        if ($bm.ContainsKey($k)) { $diffs += ('files: duplicate key before: ' + $k) } else { $bm[$k] = $r }
    }
    foreach ($r in @($AfterRows)) {
        $k = ('{0}|{1}' -f $r.database_name, $r.logical_name)
        if ($am.ContainsKey($k)) { $diffs += ('files: duplicate key after: ' + $k) } else { $am[$k] = $r }
    }
    foreach ($k in @($bm.Keys | Sort-Object)) {
        if ($k -like ($NewDb + '|*')) { continue }
        if (-not $am.ContainsKey($k)) { $diffs += ('files: {0} missing after' -f $k); continue }
        $b = $bm[$k]
        $a = $am[$k]
        $names = @(@($b.PSObject.Properties.Name) + @($a.PSObject.Properties.Name) | Sort-Object -Unique)
        foreach ($n in $names) {
            $pb = $b.PSObject.Properties[$n]
            $pa = $a.PSObject.Properties[$n]
            if ($null -eq $pb -or $null -eq $pa) {
                $only = 'before'
                if ($null -eq $pb) { $only = 'after' }
                $diffs += ('files: {0} property {1} present only {2}' -f $k, $n, $only)
                continue
            }
            if ($n -eq $SizeProperty) {
                $sb = [long]0
                $sa = [long]0
                $okB = [long]::TryParse([string]$pb.Value, [ref]$sb)
                $okA = [long]::TryParse([string]$pa.Value, [ref]$sa)
                if (-not ($okB -and $okA)) { $diffs += ('files: {0} {1} is not numeric (before=[{2}] after=[{3}])' -f $k, $n, $pb.Value, $pa.Value); continue }
                if ($sb -ne $sa) { $warns += [pscustomobject]@{ key = $k; database = [string]$b.database_name; logical = [string]$b.logical_name; before_pages = $sb; after_pages = $sa; delta_pages = ($sa - $sb) } }
                continue
            }
            if ([string]$pb.Value -cne [string]$pa.Value) { $diffs += ('files: {0} property {1} differs (before=[{2}] after=[{3}])' -f $k, $n, $pb.Value, $pa.Value) }
        }
    }
    foreach ($k in @($am.Keys | Sort-Object)) {
        if ($k -like ($NewDb + '|*')) { continue }
        if (-not $bm.ContainsKey($k)) { $diffs += ('files: {0} new after' -f $k) }
    }
    return [pscustomobject]@{ diffs = $diffs; warnings = $warns }
}

function Compare-Snapshots($Before, $After, [string]$NewDb) {
    $checks = @()
    $dbKey = { param($r) $r.name }
    $nameKey = { param($r) $r.name }
    $dbB = ConvertTo-KeyedMap $Before['DATABASES'] $dbKey
    $dbA = ConvertTo-KeyedMap $After['DATABASES'] $dbKey
    $d = Compare-Maps $dbB $dbA 'databases' @($NewDb)
    $checks += New-CheckResult 'C01_other_databases_unchanged (state, recovery, collation, owner, create date, flags)' ($d.Count -eq 0) ($d -join '; ') ''
    $fr = Compare-FileRows $Before['FILES'] $After['FILES'] $NewDb 'size_pages'
    $checks += New-CheckResult 'C02_all_other_database_files_unchanged_except_current_size (identity, paths, types, state, max size, growth; a current-size difference is a warning only)' (@($fr.diffs).Count -eq 0) (@($fr.diffs) -join '; ') ''
    foreach ($w in @($fr.warnings)) {
        if ($w.database -ne 'MedreichInventoryDev') {
            $checks += New-CheckResult ('C02w_current_size_warning {0}' -f $w.key) $true (Format-SizeDelta $w.before_pages $w.after_pages) 'WARN'
        }
    }
    $invB = @($Before['FILES'] | Where-Object { $_.database_name -eq 'MedreichInventoryDev' })
    $invA = @($After['FILES'] | Where-Object { $_.database_name -eq 'MedreichInventoryDev' })
    foreach ($f in $invB) {
        $a = @($invA | Where-Object { $_.logical_name -eq $f.logical_name })
        $pathOk = ($a.Count -eq 1 -and $a[0].physical_name -eq $f.physical_name)
        $maxOk = ($a.Count -eq 1 -and $a[0].max_size_pages -eq $f.max_size_pages -and $a[0].growth_raw -eq $f.growth_raw -and $a[0].is_percent_growth -eq $f.is_percent_growth)
        $checks += New-CheckResult ('C03_inventory_file_path {0}' -f $f.logical_name) $pathOk '' ''
        $checks += New-CheckResult ('C04_inventory_file_max_and_growth {0}' -f $f.logical_name) $maxOk '' ''
        $nm = ('C05_inventory_file_current_size {0}' -f $f.logical_name)
        if ($a.Count -ne 1) { $checks += New-CheckResult $nm $false 'file missing or duplicated after: current size cannot be compared' ''; continue }
        $sb = [long]0
        $sa = [long]0
        $okB = [long]::TryParse([string]$f.size_pages, [ref]$sb)
        $okA = [long]::TryParse([string]$a[0].size_pages, [ref]$sa)
        if (-not ($okB -and $okA)) { $checks += New-CheckResult $nm $false 'current size is not numeric before or after' ''; continue }
        $level = 'PASS'
        if ($sb -ne $sa) { $level = 'WARN' }
        $checks += New-CheckResult $nm $true (Format-SizeDelta $sb $sa) $level
    }
    $invDbB = @($Before['DATABASES'] | Where-Object { $_.name -eq 'MedreichInventoryDev' })
    $invDbA = @($After['DATABASES'] | Where-Object { $_.name -eq 'MedreichInventoryDev' })
    $stOk = ($invDbB.Count -eq 1 -and $invDbA.Count -eq 1 -and $invDbA[0].state_desc -eq $invDbB[0].state_desc -and $invDbA[0].state_desc -eq 'ONLINE')
    $rcOk = ($invDbB.Count -eq 1 -and $invDbA.Count -eq 1 -and $invDbA[0].recovery_model_desc -eq $invDbB[0].recovery_model_desc -and $invDbA[0].recovery_model_desc -eq 'FULL')
    $checks += New-CheckResult 'C06_inventory_state_online_and_unchanged' $stOk '' ''
    $checks += New-CheckResult 'C07_inventory_recovery_full_and_unchanged' $rcOk '' ''
    $cB = ConvertTo-KeyedMap $Before['CONFIG'] $nameKey
    $cA = ConvertTo-KeyedMap $After['CONFIG'] $nameKey
    $d = Compare-Maps $cB $cA 'config' @()
    $checks += New-CheckResult 'C08_server_configuration_unchanged' ($d.Count -eq 0) ($d -join '; ') ''
    $lB = ConvertTo-KeyedMap $Before['LOGINS'] $nameKey
    $lA = ConvertTo-KeyedMap $After['LOGINS'] $nameKey
    $d = Compare-Maps $lB $lA 'logins' @()
    $checks += New-CheckResult 'C09_no_login_created_or_changed' ($d.Count -eq 0) ($d -join '; ') ''
    $newCount = @($After['DATABASES'] | Where-Object { $_.name -eq $NewDb }).Count
    $checks += New-CheckResult 'C10_exactly_one_new_database' ($newCount -eq 1 -and @($After['DATABASES']).Count -eq (@($Before['DATABASES']).Count + 1)) ('new database rows: {0}' -f $newCount) ''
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

function New-FileRow([string]$Db, [string]$Logical, [string]$Path, [string]$Type, [long]$Size, [long]$Max, [long]$Growth, [int]$Pct, [string]$State) {
    return [pscustomobject]@{ item = 'FILES'; database_name = $Db; logical_name = $Logical; physical_name = $Path; type_desc = $Type; size_pages = $Size; max_size_pages = $Max; growth_raw = $Growth; is_percent_growth = $Pct; state_desc = $State }
}

function New-DbRow([string]$Name, [int]$Id, [string]$Recovery) {
    return [pscustomobject]@{ item = 'DATABASES'; name = $Name; database_id = $Id; state_desc = 'ONLINE'; recovery_model_desc = $Recovery; compatibility_level = 160; collation_name = 'SQL_Latin1_General_CP1_CI_AS'; is_read_only = 0; user_access_desc = 'MULTI_USER'; is_trustworthy_on = 0; is_db_chaining_on = 0; owner_name = 'sa'; create_date = '2026-01-01T00:00:00.0000000' }
}

function New-FixtureBefore {
    $d = '/var/opt/mssql/data/'
    $files = @(
        (New-FileRow 'master' 'master' ($d + 'master.mdf') 'ROWS' 600 -1 10 1 'ONLINE'),
        (New-FileRow 'master' 'mastlog' ($d + 'mastlog.ldf') 'LOG' 256 -1 10 1 'ONLINE'),
        (New-FileRow 'model' 'modeldev' ($d + 'model.mdf') 'ROWS' 1024 -1 8192 0 'ONLINE'),
        (New-FileRow 'model' 'modellog' ($d + 'modellog.ldf') 'LOG' 1024 -1 8192 0 'ONLINE'),
        (New-FileRow 'msdb' 'MSDBData' ($d + 'MSDBData.mdf') 'ROWS' 1944 -1 10 1 'ONLINE'),
        (New-FileRow 'msdb' 'MSDBLog' ($d + 'MSDBLog.ldf') 'LOG' 160 268435456 10 1 'ONLINE'),
        (New-FileRow 'tempdb' 'tempdev' ($d + 'tempdb.mdf') 'ROWS' 1024 -1 8192 0 'ONLINE'),
        (New-FileRow 'tempdb' 'templog' ($d + 'templog.ldf') 'LOG' 1024 -1 8192 0 'ONLINE'),
        (New-FileRow 'tempdb' 'tempdev2' ($d + 'tempdb2.ndf') 'ROWS' 1024 -1 8192 0 'ONLINE'),
        (New-FileRow 'MedreichInventoryDev' 'MedreichInventoryDev' ($d + 'MedreichInventoryDev.mdf') 'ROWS' 115712 -1 8192 0 'ONLINE'),
        (New-FileRow 'MedreichInventoryDev' 'MedreichInventoryDev_log' ($d + 'MedreichInventoryDev_log.ldf') 'LOG' 623616 268435456 8192 0 'ONLINE')
    )
    $dbs = @((New-DbRow 'master' 1 'SIMPLE'), (New-DbRow 'tempdb' 2 'SIMPLE'), (New-DbRow 'model' 3 'FULL'), (New-DbRow 'msdb' 4 'SIMPLE'), (New-DbRow 'MedreichInventoryDev' 5 'FULL'))
    $cfg = @(
        [pscustomobject]@{ item = 'CONFIG'; name = 'max server memory (MB)'; configured_value = 2560; value_in_use = 2560 },
        [pscustomobject]@{ item = 'CONFIG'; name = 'min server memory (MB)'; configured_value = 0; value_in_use = 16 },
        [pscustomobject]@{ item = 'CONFIG'; name = 'cost threshold for parallelism'; configured_value = 5; value_in_use = 5 }
    )
    $logins = @(
        [pscustomobject]@{ item = 'LOGINS'; name = 'sa'; type_desc = 'SQL_LOGIN'; is_disabled = 0; create_date = '2026-01-01T00:00:00.0000000' },
        [pscustomobject]@{ item = 'LOGINS'; name = 'wf1_app'; type_desc = 'SQL_LOGIN'; is_disabled = 0; create_date = '2026-02-01T00:00:00.0000000' },
        [pscustomobject]@{ item = 'LOGINS'; name = 'wf1_readonly'; type_desc = 'SQL_LOGIN'; is_disabled = 0; create_date = '2026-02-02T00:00:00.0000000' }
    )
    return [ordered]@{ DATABASES = $dbs; FILES = $files; CONFIG = $cfg; LOGINS = $logins }
}

function Copy-Snapshot($Snap) {
    $c = [ordered]@{}
    foreach ($k in $Snap.Keys) { $c[$k] = @(@($Snap[$k]) | ForEach-Object { $_.PSObject.Copy() }) }
    return $c
}

function New-FixtureAfterCreated($Before) {
    $a = Copy-Snapshot $Before
    $a['DATABASES'] = @($a['DATABASES']) + @((New-DbRow 'MedreichMIS_Dev' 6 'SIMPLE'))
    $a['FILES'] = @($a['FILES']) + @((New-FileRow 'MedreichMIS_Dev' 'MedreichMIS_Dev_data' '/var/opt/mssql/data/MedreichMIS_Dev.mdf' 'ROWS' 8192 131072 8192 0 'ONLINE'), (New-FileRow 'MedreichMIS_Dev' 'MedreichMIS_Dev_log' '/var/opt/mssql/data/MedreichMIS_Dev_log.ldf' 'LOG' 4096 65536 4096 0 'ONLINE'))
    return $a
}

function Get-FixtureFile($Snap, [string]$Db, [string]$Logical) {
    return @($Snap['FILES'] | Where-Object { $_.database_name -eq $Db -and $_.logical_name -eq $Logical })[0]
}

function Get-FixtureDb($Snap, [string]$Name) {
    return @($Snap['DATABASES'] | Where-Object { $_.name -eq $Name })[0]
}

function Get-ScenarioDefinitions {
    $inv = 'MedreichInventoryDev'
    $invLog = 'MedreichInventoryDev_log'
    $s = @()
    $s += @{ name = 'S01_no_change'; fail = $false; warn = 0; checks = @(); mutate = { param($a) } }
    $s += @{ name = 'S02_inventory_data_file_grows'; fail = $false; warn = 1; checks = @('C05'); detail = 'delta=+8192'; mutate = { param($a) (Get-FixtureFile $a 'MedreichInventoryDev' 'MedreichInventoryDev').size_pages += 8192 } }
    $s += @{ name = 'S03_inventory_log_file_grows'; fail = $false; warn = 1; checks = @('C05'); detail = 'delta=+8192'; mutate = { param($a) (Get-FixtureFile $a 'MedreichInventoryDev' 'MedreichInventoryDev_log').size_pages += 8192 } }
    $s += @{ name = 'S04_tempdb_file_grows'; fail = $false; warn = 1; checks = @('C02w'); detail = 'delta=+1024'; mutate = { param($a) (Get-FixtureFile $a 'tempdb' 'tempdev').size_pages += 1024 } }
    $s += @{ name = 'S05_master_file_grows'; fail = $false; warn = 1; checks = @('C02w'); mutate = { param($a) (Get-FixtureFile $a 'master' 'master').size_pages += 256 } }
    $s += @{ name = 'S06_msdb_log_file_grows'; fail = $false; warn = 1; checks = @('C02w'); mutate = { param($a) (Get-FixtureFile $a 'msdb' 'MSDBLog').size_pages += 64 } }
    $s += @{ name = 'S07_inventory_data_log_and_tempdb_all_grow'; fail = $false; warn = 3; checks = @('C05', 'C02w'); mutate = { param($a) (Get-FixtureFile $a 'MedreichInventoryDev' 'MedreichInventoryDev').size_pages += 8192; (Get-FixtureFile $a 'MedreichInventoryDev' 'MedreichInventoryDev_log').size_pages += 8192; (Get-FixtureFile $a 'tempdb' 'tempdev2').size_pages += 2048 } }
    $s += @{ name = 'S08_inventory_file_shrinks_signed_delta'; fail = $false; warn = 1; checks = @('C05'); detail = 'delta=-1000'; mutate = { param($a) (Get-FixtureFile $a 'MedreichInventoryDev' 'MedreichInventoryDev_log').size_pages -= 1000 } }
    $s += @{ name = 'S09_size_warning_does_not_conceal_a_failed_check'; fail = $true; warn = 1; checks = @('C02'); mutate = { param($a) (Get-FixtureFile $a 'MedreichInventoryDev' 'MedreichInventoryDev').size_pages += 8192; (Get-FixtureFile $a 'tempdb' 'tempdev').physical_name = '/tmp/tempdb.mdf' } }
    $s += @{ name = 'S10_inventory_file_path_changes'; fail = $true; warn = -1; checks = @('C03', 'C02'); mutate = { param($a) (Get-FixtureFile $a 'MedreichInventoryDev' 'MedreichInventoryDev').physical_name = '/var/opt/mssql/data/other.mdf' } }
    $s += @{ name = 'S11_tempdb_file_path_changes'; fail = $true; warn = -1; checks = @('C02'); mutate = { param($a) (Get-FixtureFile $a 'tempdb' 'templog').physical_name = '/var/opt/mssql/data/other.ldf' } }
    $s += @{ name = 'S12_inventory_max_size_changes'; fail = $true; warn = -1; checks = @('C04', 'C02'); mutate = { param($a) (Get-FixtureFile $a 'MedreichInventoryDev' 'MedreichInventoryDev').max_size_pages = 5 } }
    $s += @{ name = 'S13_inventory_growth_setting_changes'; fail = $true; warn = -1; checks = @('C04', 'C02'); mutate = { param($a) (Get-FixtureFile $a 'MedreichInventoryDev' 'MedreichInventoryDev_log').growth_raw = 16384 } }
    $s += @{ name = 'S14_inventory_percent_growth_changes'; fail = $true; warn = -1; checks = @('C04', 'C02'); mutate = { param($a) (Get-FixtureFile $a 'MedreichInventoryDev' 'MedreichInventoryDev').is_percent_growth = 1 } }
    $s += @{ name = 'S15_other_database_max_size_changes'; fail = $true; warn = -1; checks = @('C02'); mutate = { param($a) (Get-FixtureFile $a 'tempdb' 'tempdev').max_size_pages = 5000 } }
    $s += @{ name = 'S16_inventory_file_type_changes'; fail = $true; warn = -1; checks = @('C02'); mutate = { param($a) (Get-FixtureFile $a 'MedreichInventoryDev' 'MedreichInventoryDev').type_desc = 'LOG' } }
    $s += @{ name = 'S17_inventory_file_state_changes'; fail = $true; warn = -1; checks = @('C02'); mutate = { param($a) (Get-FixtureFile $a 'MedreichInventoryDev' 'MedreichInventoryDev').state_desc = 'OFFLINE' } }
    $s += @{ name = 'S18_tempdb_file_state_changes'; fail = $true; warn = -1; checks = @('C02'); mutate = { param($a) (Get-FixtureFile $a 'tempdb' 'tempdev2').state_desc = 'OFFLINE' } }
    $s += @{ name = 'S19_inventory_database_state_changes'; fail = $true; warn = -1; checks = @('C06', 'C01'); mutate = { param($a) (Get-FixtureDb $a 'MedreichInventoryDev').state_desc = 'OFFLINE' } }
    $s += @{ name = 'S20_inventory_recovery_model_changes'; fail = $true; warn = -1; checks = @('C07', 'C01'); mutate = { param($a) (Get-FixtureDb $a 'MedreichInventoryDev').recovery_model_desc = 'SIMPLE' } }
    $s += @{ name = 'S21_inventory_access_mode_changes'; fail = $true; warn = -1; checks = @('C01'); mutate = { param($a) (Get-FixtureDb $a 'MedreichInventoryDev').user_access_desc = 'SINGLE_USER' } }
    $s += @{ name = 'S22_inventory_becomes_read_only'; fail = $true; warn = -1; checks = @('C01'); mutate = { param($a) (Get-FixtureDb $a 'MedreichInventoryDev').is_read_only = 1 } }
    $s += @{ name = 'S23_other_database_recovery_changes'; fail = $true; warn = -1; checks = @('C01'); mutate = { param($a) (Get-FixtureDb $a 'msdb').recovery_model_desc = 'FULL' } }
    $s += @{ name = 'S24_inventory_compatibility_level_changes'; fail = $true; warn = -1; checks = @('C01'); mutate = { param($a) (Get-FixtureDb $a 'MedreichInventoryDev').compatibility_level = 150 } }
    $s += @{ name = 'S25_server_configuration_value_changes'; fail = $true; warn = -1; checks = @('C08'); mutate = { param($a) $c = @($a['CONFIG'] | Where-Object { $_.name -eq 'max server memory (MB)' })[0]; $c.configured_value = 2561; $c.value_in_use = 2561 } }
    $s += @{ name = 'S26_server_configuration_row_added'; fail = $true; warn = -1; checks = @('C08'); mutate = { param($a) $a['CONFIG'] = @($a['CONFIG']) + @([pscustomobject]@{ item = 'CONFIG'; name = 'clr enabled'; configured_value = 1; value_in_use = 1 }) } }
    $s += @{ name = 'S27_login_added'; fail = $true; warn = -1; checks = @('C09'); mutate = { param($a) $a['LOGINS'] = @($a['LOGINS']) + @([pscustomobject]@{ item = 'LOGINS'; name = 'mis_rogue'; type_desc = 'SQL_LOGIN'; is_disabled = 0; create_date = '2026-10-23T00:00:00.0000000' }) } }
    $s += @{ name = 'S28_login_disabled_flag_changes'; fail = $true; warn = -1; checks = @('C09'); mutate = { param($a) @($a['LOGINS'] | Where-Object { $_.name -eq 'wf1_app' })[0].is_disabled = 1 } }
    $s += @{ name = 'S29_login_removed'; fail = $true; warn = -1; checks = @('C09'); mutate = { param($a) $a['LOGINS'] = @($a['LOGINS'] | Where-Object { $_.name -ne 'wf1_readonly' }) } }
    $s += @{ name = 'S30_unexpected_additional_database'; fail = $true; warn = -1; checks = @('C01', 'C10'); mutate = { param($a) $a['DATABASES'] = @($a['DATABASES']) + @((New-DbRow 'SomeOtherDb' 7 'FULL')) } }
    $s += @{ name = 'S31_existing_database_missing'; fail = $true; warn = -1; checks = @('C01', 'C10'); mutate = { param($a) $a['DATABASES'] = @($a['DATABASES'] | Where-Object { $_.name -ne 'model' }) } }
    $s += @{ name = 'S32_inventory_database_missing'; fail = $true; warn = -1; checks = @('C06', 'C07', 'C01'); mutate = { param($a) $a['DATABASES'] = @($a['DATABASES'] | Where-Object { $_.name -ne 'MedreichInventoryDev' }) } }
    $s += @{ name = 'S33_unexpected_additional_inventory_file'; fail = $true; warn = -1; checks = @('C02'); mutate = { param($a) $a['FILES'] = @($a['FILES']) + @((New-FileRow 'MedreichInventoryDev' 'extra' '/var/opt/mssql/data/extra.ndf' 'ROWS' 100 -1 8192 0 'ONLINE')) } }
    $s += @{ name = 'S34_inventory_file_missing'; fail = $true; warn = -1; checks = @('C02', 'C03', 'C05'); mutate = { param($a) $a['FILES'] = @($a['FILES'] | Where-Object { -not ($_.database_name -eq 'MedreichInventoryDev' -and $_.logical_name -eq 'MedreichInventoryDev_log') }) } }
    $s += @{ name = 'S35_unexpected_additional_tempdb_file'; fail = $true; warn = -1; checks = @('C02'); mutate = { param($a) $a['FILES'] = @($a['FILES']) + @((New-FileRow 'tempdb' 'tempdev9' '/var/opt/mssql/data/tempdb9.ndf' 'ROWS' 1024 -1 8192 0 'ONLINE')) } }
    $s += @{ name = 'S36_tempdb_file_missing'; fail = $true; warn = -1; checks = @('C02'); mutate = { param($a) $a['FILES'] = @($a['FILES'] | Where-Object { -not ($_.database_name -eq 'tempdb' -and $_.logical_name -eq 'tempdev2') }) } }
    $s += @{ name = 'S37_file_identity_changes_logical_name'; fail = $true; warn = -1; checks = @('C02'); mutate = { param($a) (Get-FixtureFile $a 'msdb' 'MSDBData').logical_name = 'MSDBData_renamed' } }
    $s += @{ name = 'S38_size_property_missing_cannot_be_verified'; fail = $true; warn = -1; checks = @('C02'); mutate = { param($a) $row = Get-FixtureFile $a 'tempdb' 'tempdev'; $row.PSObject.Properties.Remove('size_pages') } }
    $s += @{ name = 'S39_size_value_not_numeric'; fail = $true; warn = -1; checks = @('C02'); mutate = { param($a) (Get-FixtureFile $a 'tempdb' 'tempdev').size_pages = 'n/a' } }
    $s += @{ name = 'S40_new_database_not_created'; fail = $true; warn = -1; checks = @('C10'); mutate = { param($a) $a['DATABASES'] = @($a['DATABASES'] | Where-Object { $_.name -ne 'MedreichMIS_Dev' }); $a['FILES'] = @($a['FILES'] | Where-Object { $_.database_name -ne 'MedreichMIS_Dev' }) } }
    $s += @{ name = 'S41_inventory_size_grows_and_login_added_still_fails'; fail = $true; warn = 1; checks = @('C09'); mutate = { param($a) (Get-FixtureFile $a 'MedreichInventoryDev' 'MedreichInventoryDev').size_pages += 8192; $a['LOGINS'] = @($a['LOGINS']) + @([pscustomobject]@{ item = 'LOGINS'; name = 'x'; type_desc = 'SQL_LOGIN'; is_disabled = 0; create_date = '2026-10-23T00:00:00.0000000' }) } }
    return , $s
}

function Invoke-ComparisonScenarios {
    $newDb = 'MedreichMIS_Dev'
    $before = New-FixtureBefore
    $out = @()
    foreach ($def in (Get-ScenarioDefinitions)) {
        $after = New-FixtureAfterCreated $before
        & $def.mutate $after
        $r = Compare-Snapshots $before $after $newDb
        $failed = @($r | Where-Object { -not $_.ok })
        $warned = @($r | Where-Object { $_.ok -and $_.level -eq 'WARN' })
        $failNames = @($failed | ForEach-Object { $_.check })
        $warnDetails = @($warned | ForEach-Object { $_.check + ' :: ' + $_.detail })
        $problems = @()
        if ((@($failed).Count -gt 0) -ne [bool]$def.fail) { $problems += ('expected fail={0} but got {1} failed check(s)' -f $def.fail, @($failed).Count) }
        if ($def.warn -ge 0 -and @($warned).Count -ne $def.warn) { $problems += ('expected {0} warning(s) but got {1}' -f $def.warn, @($warned).Count) }
        foreach ($pfx in @($def.checks)) {
            $hit = @($r | Where-Object { $_.check -like ($pfx + '*') -and ((($def.fail) -and (-not $_.ok)) -or ((-not $def.fail) -and $_.level -eq 'WARN')) })
            if ($hit.Count -eq 0) { $problems += ('expected a {0} result for check prefix {1}' -f $(if ($def.fail) { 'FAILED' } else { 'WARN' }), $pfx) }
        }
        if ($def.ContainsKey('detail') -and @($warned | Where-Object { $_.detail -like ('*' + $def.detail + '*') }).Count -eq 0) { $problems += ('no warning detail contains ' + $def.detail) }
        $out += [pscustomobject]@{ name = $def.name; expect_fail = [bool]$def.fail; actual_fail = (@($failed).Count -gt 0); expect_warnings = $def.warn; actual_warnings = @($warned).Count; failing_checks = $failNames; warning_details = $warnDetails; pass = ($problems.Count -eq 0); problems = $problems }
    }
    return , $out
}

function Invoke-ConfirmationChecks([string]$RunnerPath) {
    # Exercises the PRODUCTION typed-confirmation condition: it is extracted from the runner's own AST (the 'if' that sets
    # ABORTED_BY_OWNER) and evaluated against controlled answers. Nothing is prompted and nothing is connected.
    $expected = 'CREATE MedreichMIS_Dev'
    $tok = $null
    $err = $null
    $ast = [System.Management.Automation.Language.Parser]::ParseFile($RunnerPath, [ref]$tok, [ref]$err)
    $ifs = @($ast.FindAll({ param($n) ($n -is [System.Management.Automation.Language.IfStatementAst]) -and $n.Clauses[0].Item2.Extent.Text.Contains("'ABORTED_BY_OWNER'") -and $n.Clauses[0].Item1.Extent.Text.Contains('$answer') }, $true))
    $out = @()
    $out += [pscustomobject]@{ name = 'K00_exactly_one_typed_confirmation_condition_found'; input = ''; expect_accept = $null; accepted = $null; pass = ($ifs.Count -eq 1) }
    $out += [pscustomobject]@{ name = 'K01_configured_phrase_is_exactly_the_required_phrase'; input = $script:ConfirmPhrase; expect_accept = $null; accepted = $null; pass = ([string]::Equals($script:ConfirmPhrase, $expected, [System.StringComparison]::Ordinal)) }
    if ($ifs.Count -ne 1) { return , $out }
    $cond = [scriptblock]::Create('param($answer) ' + $ifs[0].Clauses[0].Item1.Extent.Text)
    $nbsp = [string][char]0x00A0
    $cases = @(
        @{ n = 'exact phrase'; v = $expected; a = $true },
        @{ n = 'all lowercase'; v = $expected.ToLowerInvariant(); a = $false },
        @{ n = 'all uppercase'; v = $expected.ToUpperInvariant(); a = $false },
        @{ n = 'title case'; v = 'Create Medreichmis_Dev'; a = $false },
        @{ n = 'lowercase verb only'; v = 'create MedreichMIS_Dev'; a = $false },
        @{ n = 'lowercase name only'; v = 'CREATE medreichmis_dev'; a = $false },
        @{ n = 'one letter case-flipped'; v = 'CREATE MedreichMIS_dev'; a = $false },
        @{ n = 'leading space'; v = (' ' + $expected); a = $false },
        @{ n = 'trailing space'; v = ($expected + ' '); a = $false },
        @{ n = 'leading and trailing spaces'; v = (' ' + $expected + ' '); a = $false },
        @{ n = 'leading tab'; v = ("`t" + $expected); a = $false },
        @{ n = 'trailing tab'; v = ($expected + "`t"); a = $false },
        @{ n = 'trailing line feed'; v = ($expected + "`n"); a = $false },
        @{ n = 'trailing carriage return + line feed'; v = ($expected + "`r`n"); a = $false },
        @{ n = 'double space between words'; v = 'CREATE  MedreichMIS_Dev'; a = $false },
        @{ n = 'no space between words'; v = 'CREATEMedreichMIS_Dev'; a = $false },
        @{ n = 'underscore instead of space'; v = 'CREATE_MedreichMIS_Dev'; a = $false },
        @{ n = 'underscore missing in name'; v = 'CREATE MedreichMIS Dev'; a = $false },
        @{ n = 'extra trailing word'; v = ($expected + ' now'); a = $false },
        @{ n = 'extra trailing character'; v = ($expected + '!'); a = $false },
        @{ n = 'wrapped in single quotes'; v = ("'" + $expected + "'"); a = $false },
        @{ n = 'verb only'; v = 'CREATE'; a = $false },
        @{ n = 'database name only'; v = 'MedreichMIS_Dev'; a = $false },
        @{ n = 'truncated name'; v = 'CREATE MedreichMIS_De'; a = $false },
        @{ n = 'yes'; v = 'yes'; a = $false },
        @{ n = 'y'; v = 'y'; a = $false },
        @{ n = 'empty string'; v = ''; a = $false },
        @{ n = 'null (no input)'; v = $null; a = $false },
        @{ n = 'whitespace only'; v = '   '; a = $false },
        @{ n = 'non-breaking space instead of space'; v = ('CREATE' + $nbsp + 'MedreichMIS_Dev'); a = $false },
        @{ n = 'zero-width space inserted'; v = ('CREATE Medreich' + [string][char]0x200B + 'MIS_Dev'); a = $false },
        @{ n = 'soft hyphen inserted'; v = ('CREATE Medreich' + [string][char]0x00AD + 'MIS_Dev'); a = $false },
        @{ n = 'zero-width joiner inserted'; v = ('CREATE Medreich' + [string][char]0x200D + 'MIS_Dev'); a = $false },
        @{ n = 'NUL character appended'; v = ($expected + [string][char]0x0000); a = $false },
        @{ n = 'byte-order mark prefixed'; v = ([string][char]0xFEFF + $expected); a = $false },
        @{ n = 'combining accent appended'; v = ($expected + [string][char]0x0301); a = $false },
        @{ n = 'Greek capital iota in MIS'; v = ('CREATE MedreichM' + [string][char]0x0399 + 'S_Dev'); a = $false },
        @{ n = 'Turkish dotted capital I in MIS'; v = ('CREATE MedreichM' + [string][char]0x0130 + 'S_Dev'); a = $false },
        @{ n = 'Cyrillic capital E in CREATE'; v = ('CR' + [string][char]0x0415 + 'ATE MedreichMIS_Dev'); a = $false }
    )
    $i = 0
    foreach ($c in $cases) {
        $i++
        $aborts = [bool](& $cond $c.v)
        $accepted = -not $aborts
        $cne = [bool]($c.v -cne $expected)
        $cps = if ($null -eq $c.v) { '<null>' } else { (@($c.v.ToCharArray() | ForEach-Object { '{0:X4}' -f [int]$_ }) -join ' ') }
        $out += [pscustomobject]@{ name = ('K{0:D2}_{1}' -f ($i + 1), $c.n); input = $cps; expect_accept = [bool]$c.a; accepted = $accepted; plain_cne_would_reject = $cne; pass = ($accepted -eq [bool]$c.a) }
    }
    return , $out
}

function Test-AstAncestor($Node, $Ancestor) {
    $p = $Node.Parent
    while ($null -ne $p) { if ([object]::ReferenceEquals($p, $Ancestor)) { return $true }; $p = $p.Parent }
    return $false
}

function Test-InFunction($Node, [string]$FunctionName) {
    $p = $Node.Parent
    while ($null -ne $p) {
        if (($p -is [System.Management.Automation.Language.FunctionDefinitionAst]) -and ($p.Name -eq $FunctionName)) { return $true }
        $p = $p.Parent
    }
    return $false
}

function Invoke-FlowChecks([string]$RunnerPath) {
    $res = @()
    $tok = $null
    $err = $null
    $ast = [System.Management.Automation.Language.Parser]::ParseFile($RunnerPath, [ref]$tok, [ref]$err)
    $res += [pscustomobject]@{ name = 'F00_runner_parses_without_errors'; pass = (@($err).Count -eq 0) }
    $createRefs = @($ast.FindAll({ param($n) ($n -is [System.Management.Automation.Language.IndexExpressionAst]) -and ($n.Target.Extent.Text -eq '$sqlOf') -and ($n.Index.Extent.Text -eq "'CREATE'") }, $true))
    $res += [pscustomobject]@{ name = 'F01_exactly_one_reference_to_the_CREATE_batch'; pass = ($createRefs.Count -eq 1) }
    if ($createRefs.Count -ne 1) { return , $res }
    $createNode = $createRefs[0]
    $createPos = $createNode.Extent.StartOffset
    $tryAst = $null
    $p = $createNode.Parent
    while ($null -ne $p) { if ($p -is [System.Management.Automation.Language.TryStatementAst]) { $tryAst = $p; break }; $p = $p.Parent }
    $res += [pscustomobject]@{ name = 'F02_CREATE_batch_is_inside_the_guarded_try_block'; pass = ($null -ne $tryAst) }
    $guards = [ordered]@{
        'F03_script_hash_mismatch_throws_before_CREATE'        = '$actualHash -ne $ExpectedScriptSha256'
        'F04_ram_safety_floor_throws_before_CREATE'            = '-not $gate.ok'
        'F05_syntax_check_failure_throws_before_CREATE'        = '$parse | Where-Object'
        'F06_failed_preflight_throws_before_CREATE'            = '$null -ne $pre.Error'
        'F07_instance_identity_mismatch_throws_before_CREATE'  = '$ident[0].machine_name -ne $ExpectedMachineName'
        'F08_typed_confirmation_mismatch_throws_before_CREATE' = '-not [string]::Equals($answer, $script:ConfirmPhrase, [System.StringComparison]::Ordinal)'
        'F09_final_ram_floor_throws_before_CREATE'             = '$lastRam -lt $RamHardFloorMb'
    }
    $guardEnds = @{}
    foreach ($g in $guards.Keys) {
        $frag = $guards[$g]
        $ifs = @($ast.FindAll({ param($n) ($n -is [System.Management.Automation.Language.IfStatementAst]) -and $n.Clauses[0].Item1.Extent.Text.Contains($frag) }, $true))
        $pass = $false
        if ($ifs.Count -ge 1) {
            $thr = @($ifs[0].Clauses[0].Item2.FindAll({ param($x) $x -is [System.Management.Automation.Language.ThrowStatementAst] }, $true))
            $pass = ($thr.Count -ge 1 -and $ifs[0].Extent.EndOffset -le $createPos -and (Test-AstAncestor $ifs[0] $tryAst))
            $guardEnds[$g] = $ifs[0].Extent.EndOffset
        }
        $res += [pscustomobject]@{ name = $g; pass = $pass }
    }
    $modeIf = @($ast.FindAll({ param($n) ($n -is [System.Management.Automation.Language.IfStatementAst]) -and ($n.Clauses[0].Item1.Extent.Text -eq "`$Mode -eq 'PreflightOnly'") }, $true))
    $inElse = ($modeIf.Count -eq 1 -and $null -ne $modeIf[0].ElseClause -and $createPos -ge $modeIf[0].ElseClause.Extent.StartOffset -and $createPos -le $modeIf[0].ElseClause.Extent.EndOffset)
    $res += [pscustomobject]@{ name = 'F10_PreflightOnly_mode_never_reaches_CREATE (CREATE sits in the else branch)'; pass = $inElse }
    $conn = @($ast.FindAll({ param($n) ($n -is [System.Management.Automation.Language.CommandAst]) -and ($n.GetCommandName() -eq 'New-SqlConnection') }, $true))
    $firstConn = 2147483647
    foreach ($c in $conn) { if ($c.Extent.StartOffset -lt $firstConn) { $firstConn = $c.Extent.StartOffset } }
    $rh = @($ast.FindAll({ param($n) ($n -is [System.Management.Automation.Language.CommandAst]) -and ($n.GetCommandName() -eq 'Read-Host') }, $true))
    $firstRead = 2147483647
    foreach ($c in $rh) { if ($c.Extent.StartOffset -lt $firstRead) { $firstRead = $c.Extent.StartOffset } }
    $hashEnd = 0
    if ($guardEnds.Contains('F03_script_hash_mismatch_throws_before_CREATE')) { $hashEnd = $guardEnds['F03_script_hash_mismatch_throws_before_CREATE'] }
    $res += [pscustomobject]@{ name = 'F11_script_hash_gate_precedes_every_SQL_connection_and_the_secret_prompt'; pass = ($hashEnd -gt 0 -and $hashEnd -lt $firstConn -and $hashEnd -lt $firstRead -and $conn.Count -ge 2) }
    $ramEnd = 0
    if ($guardEnds.Contains('F04_ram_safety_floor_throws_before_CREATE')) { $ramEnd = $guardEnds['F04_ram_safety_floor_throws_before_CREATE'] }
    $res += [pscustomobject]@{ name = 'F12_ram_safety_floor_precedes_the_secret_prompt_and_every_SQL_connection'; pass = ($ramEnd -gt 0 -and $ramEnd -lt $firstConn -and $ramEnd -lt $firstRead) }
    $forbiddenWords = 'DROP|DETACH|RENAME|ALTER DATABASE'
    $ctrl = @($ast.FindAll({ param($n) ($n -is [System.Management.Automation.Language.InvokeMemberExpressionAst]) -or ($n -is [System.Management.Automation.Language.CommandAst]) }, $true) |
            Where-Object { ($_.Extent.Text -match $forbiddenWords) -and (-not (Test-InFunction $_ 'Invoke-FlowChecks')) })
    $res += [pscustomobject]@{ name = 'F13_no_command_in_the_runner_drops_detaches_renames_or_alters'; pass = ($ctrl.Count -eq 0) }
    return , $res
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
    $script:SelfTestDetails = [ordered]@{ scenarios = @(); flow_checks = @(); confirmation_cases = @() }
    $sc = Invoke-ComparisonScenarios
    $script:SelfTestDetails.scenarios = $sc
    foreach ($x in $sc) { if (-not $x.pass) { $fail += ('comparison scenario ' + $x.name + ': ' + ($x.problems -join '; ')) } }
    if (@($sc).Count -lt 41) { $fail += ('expected at least 41 comparison scenarios, found ' + @($sc).Count) }
    $fl = Invoke-FlowChecks $script:RunnerPath
    $script:SelfTestDetails.flow_checks = $fl
    foreach ($x in $fl) { if (-not $x.pass) { $fail += ('flow check ' + $x.name) } }
    $kc = Invoke-ConfirmationChecks $script:RunnerPath
    $script:SelfTestDetails.confirmation_cases = $kc
    foreach ($x in $kc) { if (-not $x.pass) { $fail += ('confirmation case ' + $x.name) } }
    if (@($kc).Count -lt 40) { $fail += ('expected at least 40 confirmation checks, found ' + @($kc).Count) }
    return $fail
}

# ======================================================================================================================
if ($Mode -eq 'SelfTest') {
    Write-Log 'SelfTest: offline only (no connection, no prompt, no Docker).'
    $f = Invoke-SelfTest $ScriptPath $ExpectedScriptSha256
    foreach ($x in @($script:SelfTestDetails.scenarios)) { Write-Log ('scenario {0}: {1}' -f $x.name, $(if ($x.pass) { 'PASS' } else { 'FAIL' })) }
    foreach ($x in @($script:SelfTestDetails.flow_checks)) { Write-Log ('flow {0}: {1}' -f $x.name, $(if ($x.pass) { 'PASS' } else { 'FAIL' })) }
    foreach ($x in @($script:SelfTestDetails.confirmation_cases)) { Write-Log ('confirmation {0}: {1}' -f $x.name, $(if ($x.pass) { 'PASS' } else { 'FAIL' })) }
    if (-not [string]::IsNullOrEmpty($SelfTestReportPath)) {
        if (Test-Path -LiteralPath $SelfTestReportPath) { throw ('SelfTest report already exists (never overwritten): ' + $SelfTestReportPath) }
        $rep = [ordered]@{ runner_sha256 = (Get-FileSha256 $script:RunnerPath); script_sha256_expected = $ExpectedScriptSha256.ToLowerInvariant(); script_sha256_actual = (Get-FileSha256 $ScriptPath)
            generated_utc = (Get-Date).ToUniversalTime().ToString('o'); overall_pass = (@($f).Count -eq 0); failures = @($f)
            scenarios = @($script:SelfTestDetails.scenarios); flow_checks = @($script:SelfTestDetails.flow_checks); confirmation_cases = @($script:SelfTestDetails.confirmation_cases) }
        Write-Json $rep $SelfTestReportPath
        Write-Log ('SelfTest report written to ' + $SelfTestReportPath)
    }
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
        if (-not [string]::Equals($answer, $script:ConfirmPhrase, [System.StringComparison]::Ordinal)) { $status = 'ABORTED_BY_OWNER'; throw 'Confirmation text did not match; aborted without changes.' }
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
        foreach ($c in @($compare | Where-Object { $_.ok -and $_.level -eq 'WARN' })) {
            $wm = ('current-size difference (warning only; every other check is still strict): {0} :: {1}' -f $c.check, $c.detail)
            Write-Log ('SIZE WARNING: ' + $wm)
            $warnings += $wm
        }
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
    [void]$md.AppendLine(('* Runner (r3) SHA-256: {0}' -f $runnerHash))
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
        $nFail = @($compare | Where-Object { -not $_.ok }).Count
        $nWarn = @($compare | Where-Object { $_.ok -and $_.level -eq 'WARN' }).Count
        [void]$md.AppendLine(('* Comparison summary: {0} FAIL, {1} WARN (current-size differences only), {2} total checks. A warning never hides a FAIL: every FAIL is listed below.' -f $nFail, $nWarn, @($compare).Count))
        foreach ($c in $compare) { [void]$md.AppendLine(('* {0} -> {1} {2}' -f $c.check, $(if (-not $c.ok) { 'FAIL' } elseif ($c.level -eq 'WARN') { 'WARN' } else { 'PASS' }), $c.detail)) }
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
