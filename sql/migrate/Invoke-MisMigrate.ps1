<#
MIS migration runner for MedreichMIS_Dev (connects as mis_dev_app via the git-ignored secrets file; never prints the secret).

  sql\migrations\V####__name.sql   versioned, applied once, in order; the sha256 is journalled and a CHANGED applied file is refused.
  sql\repeatable\R__name.sql       CREATE OR ALTER objects (procedures, functions, views); re-applied whenever the sha256 changes, in name order.

Every file runs in ONE transaction (GO-split batches); any error rolls the file back and stops the run. The journal is ctl.schema_migration.
Bootstrap (the only DDL not in a migration file): schema ctl + the journal table, created here if absent so the journal can exist before V0001.
Modes: Status (read-only) | Apply.   Evidence: a NEW folder per run with a plain-text report (no secrets, no row data).
#>
[CmdletBinding()]
param(
    [ValidateSet('Status', 'Apply')][string]$Mode = 'Status',
    [string]$MigrationsDir = '',
    [string]$RepeatableDir = '',
    [string]$EvidenceRoot = 'C:\Medreich-Replica\Medreich-MIS-Dev\test-output\evidence\migrations',
    # 2026-11-27: additive. Previously New-MisConnection was called with no -SecretsFile, so this script could only
    # ever target its own hard-coded dev-laptop default path -- there was no way to point it at a different
    # instance (e.g. a disposable blank-DB test) without risking the real secrets file. Omitting it keeps the
    # exact prior behaviour (New-MisConnection's own default).
    [string]$SecretsFile = ''
)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$sqlRoot = Split-Path -Parent $here
if (-not $MigrationsDir) { $MigrationsDir = Join-Path $sqlRoot 'migrations' }
if (-not $RepeatableDir) { $RepeatableDir = Join-Path $sqlRoot 'repeatable' }
Import-Module (Join-Path $sqlRoot 'tools\MisSqlClient.psm1') -Force

$stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmss')
$ev = Join-Path $EvidenceRoot ($stamp + '_' + $Mode)
if (Test-Path -LiteralPath $ev) { throw "Evidence directory already exists (never overwritten): $ev" }
New-Item -ItemType Directory -Path $ev | Out-Null
$log = New-Object System.Collections.Generic.List[string]
function Say([string]$m) { $line = '{0} {1}' -f (Get-Date).ToUniversalTime().ToString('o'), $m; $log.Add($line); Write-Host $line }

# Same configured database name New-MisConnection itself validated against (Phase B2.2):
# $env:MIS_SQL_DATABASE if set, else the backward-compatible 'MedreichMIS_Dev' default.
$expectedDb = if ($env:MIS_SQL_DATABASE) { $env:MIS_SQL_DATABASE } else { 'MedreichMIS_Dev' }
$connArgs = @{ ApplicationName = 'MIS-Migrate' }
if ($SecretsFile) { $connArgs['SecretsFile'] = $SecretsFile }
$conn = New-MisConnection @connArgs
$failed = $null
$applied = 0
try {
    $who = Invoke-MisQuery $conn "SELECT DB_NAME() AS db, SUSER_SNAME() AS login_name"
    if ($who[0].db -ne $expectedDb) { throw "Connected database is '$($who[0].db)', not the configured database '$expectedDb'." }
    Say ("Connected: database={0} login={1} mode={2}" -f $who[0].db, $who[0].login_name, $Mode)

    # bootstrap (idempotent): schema ctl + journal
    if ($Mode -eq 'Apply') {
        Invoke-MisNonQuery $conn "IF SCHEMA_ID(N'ctl') IS NULL EXEC(N'CREATE SCHEMA ctl AUTHORIZATION dbo');"
        Invoke-MisNonQuery $conn @"
IF OBJECT_ID(N'ctl.schema_migration') IS NULL
CREATE TABLE ctl.schema_migration (
    journal_id   int IDENTITY(1,1) NOT NULL CONSTRAINT PK_schema_migration PRIMARY KEY,
    kind         varchar(10)  NOT NULL CONSTRAINT CK_schema_migration_kind CHECK (kind IN ('VERSIONED','REPEATABLE')),
    file_name    nvarchar(260) NOT NULL,
    sha256       char(64)     NOT NULL,
    applied_utc  datetime2(3) NOT NULL CONSTRAINT DF_schema_migration_utc DEFAULT SYSUTCDATETIME(),
    applied_by   sysname      NOT NULL CONSTRAINT DF_schema_migration_by DEFAULT SUSER_SNAME(),
    duration_ms  int          NOT NULL
);
"@
    }
    $journalExists = (@(Invoke-MisQuery $conn "SELECT 1 AS x WHERE OBJECT_ID(N'ctl.schema_migration') IS NOT NULL").Count -gt 0)
    $journal = @()
    if ($journalExists) { $journal = @(Invoke-MisQuery $conn "SELECT kind, file_name, sha256, applied_utc FROM ctl.schema_migration ORDER BY journal_id") }

    $plan = @()
    foreach ($f in (Get-ChildItem -LiteralPath $MigrationsDir -Filter 'V*.sql' | Sort-Object Name)) {
        $h = Get-FileSha256Hex $f.FullName
        $row = @($journal | Where-Object { $_.kind -eq 'VERSIONED' -and $_.file_name -eq $f.Name })
        if ($row.Count -gt 1) { throw "Journal has duplicate rows for $($f.Name)" }
        if ($row.Count -eq 1) {
            if ($row[0].sha256 -ne $h) { throw "REFUSED: applied migration $($f.Name) has changed (journal $($row[0].sha256.Substring(0,12))... vs file $($h.Substring(0,12))...). Add a new migration instead." }
            $plan += [pscustomobject]@{ kind = 'VERSIONED'; file = $f; sha = $h; action = 'APPLIED' }
        } else { $plan += [pscustomobject]@{ kind = 'VERSIONED'; file = $f; sha = $h; action = 'PENDING' } }
    }
    foreach ($f in (Get-ChildItem -LiteralPath $RepeatableDir -Filter 'R__*.sql' -ErrorAction SilentlyContinue | Sort-Object Name)) {
        $h = Get-FileSha256Hex $f.FullName
        $same = @($journal | Where-Object { $_.kind -eq 'REPEATABLE' -and $_.file_name -eq $f.Name -and $_.sha256 -eq $h })
        $plan += [pscustomobject]@{ kind = 'REPEATABLE'; file = $f; sha = $h; action = $(if ($same.Count -ge 1) { 'APPLIED' } else { 'PENDING' }) }
    }
    # a pending versioned file below an applied one is an out-of-order migration
    $maxApplied = ($plan | Where-Object { $_.kind -eq 'VERSIONED' -and $_.action -eq 'APPLIED' } | Select-Object -Last 1)
    foreach ($p in ($plan | Where-Object { $_.kind -eq 'VERSIONED' -and $_.action -eq 'PENDING' })) {
        if ($null -ne $maxApplied -and $p.file.Name -lt $maxApplied.file.Name) { throw "REFUSED: pending migration $($p.file.Name) sorts before applied $($maxApplied.file.Name)." }
    }
    foreach ($p in $plan) { Say ("{0,-10} {1,-8} {2}  {3}" -f $p.kind, $p.action, $p.file.Name, $p.sha.Substring(0, 12)) }

    if ($Mode -eq 'Apply') {
        foreach ($p in ($plan | Where-Object { $_.action -eq 'PENDING' })) {
            $sw = [System.Diagnostics.Stopwatch]::StartNew()
            $text = Get-Content -LiteralPath $p.file.FullName -Raw -Encoding UTF8
            $tx = $conn.BeginTransaction()
            try {
                foreach ($b in (Split-SqlGoBatches $text)) { Invoke-MisNonQuery $conn $b -Transaction $tx }
                Invoke-MisNonQuery $conn "INSERT ctl.schema_migration (kind, file_name, sha256, duration_ms) VALUES (@k, @f, @s, @d)" @{ k = $p.kind; f = $p.file.Name; s = $p.sha; d = [int]$sw.ElapsedMilliseconds } -Transaction $tx
                $tx.Commit()
                $applied++
                Say ("APPLIED {0} ({1} ms)" -f $p.file.Name, $sw.ElapsedMilliseconds)
            } catch {
                try { $tx.Rollback() } catch { }
                throw ("{0}: {1}" -f $p.file.Name, (Get-SqlExceptionText $_.Exception))
            }
        }
        Say ("Applied {0} file(s)." -f $applied)
    }
} catch {
    $failed = $_.Exception.Message
    Say ("FAILED: " + $failed)
} finally { $conn.Dispose() }
$log | Set-Content -LiteralPath (Join-Path $ev 'migrate_log.txt') -Encoding UTF8
if ($failed) { exit 1 }
Say ("Evidence: " + $ev)
