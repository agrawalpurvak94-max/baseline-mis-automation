<#
Read-only permission check of the MedreichMIS_Dev application login (mis_dev_app). Runs exactly the one query below, nothing else.
Reads Server/Database/Login/Password from the git-ignored secrets file; the password is turned into a read-only SecureString,
passed through SqlCredential, and is never printed, logged or placed on a command line. Evidence goes to a NEW folder.
Connection: Encrypt=True;TrustServerCertificate=True on the loopback endpoint (Q-019: local use only; certificate identity NOT validated).
#>
[CmdletBinding()]
param(
    [string]$SecretsFile = 'C:\Medreich-MIS-Dev\repo\secrets\mis_dev_app.connection.txt',
    [string]$EvidenceRoot = 'C:\Medreich-MIS-Dev\test-output\evidence\mis_dev_app_permission_check'
)
$ErrorActionPreference = 'Stop'
$Q1 = "SELECT DB_NAME() AS CurrentDatabase, SUSER_SNAME() AS ServerLogin, USER_NAME() AS DatabaseUser, IS_ROLEMEMBER('db_owner') AS IsDbOwner, HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'CREATE TABLE') AS CanCreateTable, HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'CREATE VIEW') AS CanCreateView, HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'CREATE PROCEDURE') AS CanCreateProcedure;"

$kv = @{}
foreach ($line in (Get-Content -LiteralPath $SecretsFile)) {
    if ($line -match '^\s*#' -or $line -notmatch '=') { continue }
    $i = $line.IndexOf('='); $kv[$line.Substring(0, $i).Trim()] = $line.Substring($i + 1)
}
foreach ($k in 'Server', 'Database', 'Login', 'Password') { if (-not $kv.ContainsKey($k) -or [string]::IsNullOrEmpty($kv[$k].Trim())) { throw "Secrets file is missing a value for $k" } }
$secure = New-Object System.Security.SecureString
foreach ($ch in $kv['Password'].TrimEnd("`r", "`n").ToCharArray()) { $secure.AppendChar($ch) }
$secure.MakeReadOnly()
$kv['Password'] = $null

$stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmss')
$ev = Join-Path $EvidenceRoot $stamp
if (Test-Path -LiteralPath $ev) { throw "Evidence directory already exists (never overwritten): $ev" }
New-Item -ItemType Directory -Path $ev | Out-Null

$result = [ordered]@{ generated_utc = (Get-Date).ToUniversalTime().ToString('o'); server = $kv['Server']; database = $kv['Database']; login = $kv['Login']; status = 'ERROR'; who = $null; objects = @(); error = $null }
$conn = $null
try {
    $cs = 'Server={0};Database={1};Encrypt=True;TrustServerCertificate=True;Connect Timeout=15;Application Name=MIS-AppPermCheck;Pooling=False' -f $kv['Server'], $kv['Database']
    $conn = New-Object System.Data.SqlClient.SqlConnection($cs, (New-Object System.Data.SqlClient.SqlCredential($kv['Login'], $secure)))
    $conn.Open()
    foreach ($pair in @(,@('who', $Q1))) {
        $cmd = $conn.CreateCommand(); $cmd.CommandText = $pair[1]; $cmd.CommandTimeout = 30
        $dt = New-Object System.Data.DataTable
        [void](New-Object System.Data.SqlClient.SqlDataAdapter($cmd)).Fill($dt)
        $rows = @($dt.Rows | ForEach-Object { $r = [ordered]@{}; foreach ($c in $dt.Columns) { $r[$c.ColumnName] = [string]$_[$c.ColumnName] }; [pscustomobject]$r })
        $result[$pair[0]] = $rows
    }
    $result.status = 'OK'
} catch {
    $e = $_.Exception
    while ($null -ne $e.InnerException -and -not ($e -is [System.Data.SqlClient.SqlException])) { $e = $e.InnerException }
    $result.error = if ($e -is [System.Data.SqlClient.SqlException]) { 'SQL error {0}: {1}' -f $e.Number, $e.Message } else { $e.GetType().Name + ': ' + $e.Message }
} finally {
    if ($null -ne $conn) { $conn.Dispose() }
}
($result | ConvertTo-Json -Depth 5) | Set-Content -LiteralPath (Join-Path $ev 'result.json') -Encoding UTF8
"Status: $($result.status)"
if ($result.error) { "Error: $($result.error)" }
if ($result.who) { 'Query 1:'; $result.who | Format-Table -AutoSize | Out-String -Width 200 }
"Evidence: $ev"
