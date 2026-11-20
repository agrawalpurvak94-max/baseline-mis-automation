# MIS development SQL client helpers (host-side System.Data.SqlClient; the only SQL client on this host).
# Credentials: read from the git-ignored secrets file; the password goes straight into a read-only SecureString and
# SqlCredential. It is never printed, logged, put in a connection string or written to evidence.
# Connection: Encrypt=True;TrustServerCertificate=True on the loopback endpoint (Q-019: local use only; certificate identity NOT validated).
Set-StrictMode -Version 2

function Read-MisSecretsFile {
    param([Parameter(Mandatory)][string]$Path)
    $kv = @{}
    foreach ($line in (Get-Content -LiteralPath $Path)) {
        if ($line -match '^\s*#' -or $line -notmatch '=') { continue }
        $i = $line.IndexOf('='); $kv[$line.Substring(0, $i).Trim()] = $line.Substring($i + 1)
    }
    foreach ($k in 'Server', 'Database', 'Login', 'Password') {
        if (-not $kv.ContainsKey($k) -or [string]::IsNullOrEmpty($kv[$k].Trim())) { throw "Secrets file is missing a value for $k" }
    }
    return $kv
}

function New-MisConnection {
    # $DatabaseName: the one configuration variable for which database this is allowed to target.
    # Defaults to $env:MIS_SQL_DATABASE if set, else the backward-compatible 'MedreichMIS_Dev' --
    # a customer with a differently-named database sets MIS_SQL_DATABASE (or passes -DatabaseName)
    # rather than this function refusing every name but the original dev database (Phase B2.2).
    [CmdletBinding()]
    param(
        [string]$SecretsFile = 'C:\Medreich-MIS-Dev\repo\secrets\mis_dev_app.connection.txt',
        [string]$ApplicationName = 'MIS-Dev',
        [string]$DatabaseName = $(if ($env:MIS_SQL_DATABASE) { $env:MIS_SQL_DATABASE } else { 'MedreichMIS_Dev' })
    )
    $kv = Read-MisSecretsFile $SecretsFile
    if ($kv['Database'] -ne $DatabaseName) { throw "Refusing to connect: the secrets file targets '$($kv['Database'])', not the configured database '$DatabaseName' (set -DatabaseName or `$env:MIS_SQL_DATABASE to change which database is expected)." }
    $secure = New-Object System.Security.SecureString
    foreach ($ch in $kv['Password'].TrimEnd("`r", "`n").ToCharArray()) { $secure.AppendChar($ch) }
    $secure.MakeReadOnly()
    $kv['Password'] = $null
    $cs = 'Server={0};Database={1};Encrypt=True;TrustServerCertificate=True;Connect Timeout=15;Application Name={2};Pooling=False' -f $kv['Server'], $kv['Database'], $ApplicationName
    $conn = New-Object System.Data.SqlClient.SqlConnection($cs, (New-Object System.Data.SqlClient.SqlCredential($kv['Login'], $secure)))
    $conn.Open()
    return $conn
}

function Get-SqlExceptionText {
    param($Exception)
    $e = $Exception
    while ($null -ne $e.InnerException -and -not ($e -is [System.Data.SqlClient.SqlException])) { $e = $e.InnerException }
    if ($e -is [System.Data.SqlClient.SqlException]) { return ('SQL error {0} (line {1}): {2}' -f $e.Number, $e.LineNumber, $e.Message) }
    return ($e.GetType().Name + ': ' + $e.Message)
}

function Invoke-MisQuery {
    # Runs one batch and returns the rows of the FIRST result set as objects (all values as .NET types; DBNull -> $null).
    param([Parameter(Mandatory)]$Connection, [Parameter(Mandatory)][string]$Sql, [hashtable]$Parameters = @{}, [int]$TimeoutSec = 120)
    $cmd = $Connection.CreateCommand(); $cmd.CommandText = $Sql; $cmd.CommandTimeout = $TimeoutSec
    foreach ($k in $Parameters.Keys) {
        $v = $Parameters[$k]; if ($null -eq $v) { $v = [DBNull]::Value }
        [void]$cmd.Parameters.AddWithValue('@' + $k, $v)
    }
    $ds = New-Object System.Data.DataSet
    [void](New-Object System.Data.SqlClient.SqlDataAdapter($cmd)).Fill($ds)
    if ($ds.Tables.Count -eq 0) { return @() }
    $dt = $ds.Tables[0]
    return @($dt.Rows | ForEach-Object { $r = [ordered]@{}; foreach ($c in $dt.Columns) { $x = $_[$c.ColumnName]; $r[$c.ColumnName] = if ($x -is [DBNull]) { $null } else { $x } }; [pscustomobject]$r })
}

function Invoke-MisNonQuery {
    param([Parameter(Mandatory)]$Connection, [Parameter(Mandatory)][string]$Sql, [hashtable]$Parameters = @{}, [int]$TimeoutSec = 300, $Transaction = $null)
    $cmd = $Connection.CreateCommand(); $cmd.CommandText = $Sql; $cmd.CommandTimeout = $TimeoutSec
    if ($null -ne $Transaction) { $cmd.Transaction = $Transaction }
    foreach ($k in $Parameters.Keys) {
        $v = $Parameters[$k]; if ($null -eq $v) { $v = [DBNull]::Value }
        [void]$cmd.Parameters.AddWithValue('@' + $k, $v)
    }
    [void]$cmd.ExecuteNonQuery()
}

function Split-SqlGoBatches {
    # Splits on lines that contain only GO (case-insensitive), as sqlcmd/SSMS do. No SQLCMD directives are supported.
    param([Parameter(Mandatory)][string]$Text)
    $batches = New-Object System.Collections.Generic.List[string]
    $cur = New-Object System.Text.StringBuilder
    foreach ($line in ($Text -split "`r?`n")) {
        if ($line -match '^\s*GO\s*$') { if ($cur.ToString().Trim().Length -gt 0) { $batches.Add($cur.ToString()) }; [void]$cur.Clear() }
        else { [void]$cur.AppendLine($line) }
    }
    if ($cur.ToString().Trim().Length -gt 0) { $batches.Add($cur.ToString()) }
    return , @($batches)
}

function Get-FileSha256Hex {
    param([Parameter(Mandatory)][string]$Path)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try { $fs = [System.IO.File]::OpenRead($Path); try { return ([BitConverter]::ToString($sha.ComputeHash($fs)) -replace '-', '').ToLowerInvariant() } finally { $fs.Dispose() } } finally { $sha.Dispose() }
}

Export-ModuleMember -Function Read-MisSecretsFile, New-MisConnection, Get-SqlExceptionText, Invoke-MisQuery, Invoke-MisNonQuery, Split-SqlGoBatches, Get-FileSha256Hex
