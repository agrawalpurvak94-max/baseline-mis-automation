<#
Portable MIS database bootstrap -- creates the database, the two application logins (mis_dev_app, mis_n8n_app),
the seven layer schemas, and their least-privilege grants, on a brand-new SQL Server instance. This is the
ONE-TIME step that must run, by an administrator holding sysadmin on the target instance, BEFORE the first
`sql\migrate\Invoke-MisMigrate.ps1 -Mode Apply` against that instance.

Runs the same statements as the accompanying Initialize-MisDatabase.sql (kept there as a human-readable,
sqlcmd-runnable reference for a DBA who prefers sqlcmd) via System.Data.SqlClient directly -- the same client
sql\tools\MisSqlClient.psm1 already uses -- so it needs no sqlcmd install on the host running this script.

Idempotent and non-destructive: never drops, alters or adopts anything that already exists under a different
name; re-running it against an already-bootstrapped instance reports everything as already present and
changes nothing.

Passwords are read ONLY from environment variables, never from a parameter, never printed, never written to
this script, a log, or git:
  MIS_ADMIN_PASSWORD   the administrator/sysadmin connecting to run this script (skip with -AdminTrusted)
  MIS_DEV_PASSWORD     the new mis_dev_app login's password
  MIS_N8N_PASSWORD     the new mis_n8n_app login's password

Example (disposable/new instance, SQL auth as sa):
    $env:MIS_ADMIN_PASSWORD = '...'; $env:MIS_DEV_PASSWORD = '...'; $env:MIS_N8N_PASSWORD = '...'
    .\Initialize-MisDatabase.ps1 -Server '127.0.0.1' -Port 14399 -Database 'MedreichMIS' `
        -AdminLogin 'sa' -OutSecretsFile 'C:\secure\mis_dev_app.connection.txt'
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Server,
    [int]$Port = 1433,
    [string]$Database = 'MedreichMIS',
    [string]$DevLogin = 'mis_dev_app',
    [string]$N8nLogin = 'mis_n8n_app',
    [string]$AdminLogin = 'sa',
    [switch]$AdminTrusted,
    [string]$OutSecretsFile
)
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot '..\tools\MisSqlClient.psm1') -Force

function Get-RequiredEnv([string]$Name) {
    $v = [System.Environment]::GetEnvironmentVariable($Name)
    if ([string]::IsNullOrEmpty($v)) { throw "Environment variable $Name is not set. Set it before running this script -- a password is never a command-line parameter here." }
    return $v
}
function Quote-Ident([string]$Name) { '[' + ($Name -replace ']', ']]') + ']' }
function Quote-Lit([string]$Value) { "N'" + ($Value -replace "'", "''") + "'" }

$devPassword = Get-RequiredEnv 'MIS_DEV_PASSWORD'
$n8nPassword = Get-RequiredEnv 'MIS_N8N_PASSWORD'
$serverSpec = if ($Port -ne 1433) { "$Server,$Port" } else { $Server }
$csBase = "Server=$serverSpec;Encrypt=True;TrustServerCertificate=True;Connect Timeout=15;Application Name=MIS-Bootstrap;Pooling=False"

if ($AdminTrusted) {
    $adminConn = New-Object System.Data.SqlClient.SqlConnection(($csBase + ';Integrated Security=True'))
} else {
    $adminPassword = Get-RequiredEnv 'MIS_ADMIN_PASSWORD'
    $secure = New-Object System.Security.SecureString
    foreach ($ch in $adminPassword.ToCharArray()) { $secure.AppendChar($ch) }
    $secure.MakeReadOnly()
    $adminConn = New-Object System.Data.SqlClient.SqlConnection($csBase, (New-Object System.Data.SqlClient.SqlCredential($AdminLogin, $secure)))
}
$adminConn.Open()
Write-Host "Connected as administrator to $serverSpec."

try {
    # ---- Batch 0: preflight -------------------------------------------------------------------------------------
    $isSysadmin = (Invoke-MisQuery $adminConn "SELECT IS_SRVROLEMEMBER(N'sysadmin') AS ok")[0].ok
    if ($isSysadmin -ne 1) { throw "The connecting login is not a sysadmin on this instance. Aborting; nothing was changed." }

    # ---- Batch 1: database (create only if missing) -------------------------------------------------------------
    $dbId = (Invoke-MisQuery $adminConn ("SELECT DB_ID(N'{0}') AS id" -f $Database))[0].id
    if ($null -eq $dbId) {
        Invoke-MisNonQuery $adminConn ("DECLARE @s nvarchar(max) = N'CREATE DATABASE ' + QUOTENAME(N'{0}'); EXEC(@s);" -f $Database)
        Write-Host "Created database $Database."
    } else { Write-Host "Database $Database already exists; left unchanged." }

    # ---- Batch 2: the two server-level logins (create only if missing; never reset an existing password) --------
    foreach ($pair in @(@{login = $DevLogin; pw = $devPassword}, @{login = $N8nLogin; pw = $n8nPassword})) {
        $exists = (Invoke-MisQuery $adminConn ("SELECT SUSER_ID(N'{0}') AS id" -f $pair.login))[0].id
        if ($null -eq $exists) {
            $sql = "CREATE LOGIN {0} WITH PASSWORD = {1}, DEFAULT_DATABASE = {2}, CHECK_POLICY = ON, CHECK_EXPIRATION = OFF;" -f `
                (Quote-Ident $pair.login), (Quote-Lit $pair.pw), (Quote-Ident $Database)
            Invoke-MisNonQuery $adminConn $sql
            Write-Host "Created login $($pair.login) (password not shown)."
        } else { Write-Host "Login $($pair.login) already exists; password NOT changed." }
    }

    # ---- Batch 3: inside the MIS database -- schemas, users, grants ---------------------------------------------
    # Each statement re-issues its own USE: this one admin connection is reused throughout rather than opened
    # again per database, and SqlConnection.ChangeDatabase would not survive the earlier CREATE DATABASE call
    # cleanly on every driver version, so USE is explicit in every batch below instead.
    foreach ($schema in @('ref', 'run', 'stg', 'calc', 'out', 'ctl', 'mis')) {
        $sql = @"
USE $(Quote-Ident $Database);
IF SCHEMA_ID(N'$schema') IS NULL EXEC (N'CREATE SCHEMA $(Quote-Ident $schema) AUTHORIZATION [dbo];');
"@
        Invoke-MisNonQuery $adminConn $sql
    }
    Write-Host "Schemas ref/run/stg/calc/out/ctl/mis confirmed present."

    foreach ($pair in @(@{login = $DevLogin; schema = 'dbo'}, @{login = $N8nLogin; schema = 'mis'})) {
        $sql = @"
USE $(Quote-Ident $Database);
IF DATABASE_PRINCIPAL_ID(N'$($pair.login)') IS NULL
    CREATE USER $(Quote-Ident $pair.login) FOR LOGIN $(Quote-Ident $pair.login) WITH DEFAULT_SCHEMA = $(Quote-Ident $pair.schema);
"@
        Invoke-MisNonQuery $adminConn $sql
    }

    foreach ($role in @('db_ddladmin', 'db_datareader', 'db_datawriter')) {
        $sql = @"
USE $(Quote-Ident $Database);
IF NOT EXISTS (SELECT 1 FROM sys.database_role_members rm
               WHERE rm.role_principal_id = DATABASE_PRINCIPAL_ID(N'$role') AND rm.member_principal_id = DATABASE_PRINCIPAL_ID(N'$DevLogin'))
    ALTER ROLE $(Quote-Ident $role) ADD MEMBER $(Quote-Ident $DevLogin);
"@
        Invoke-MisNonQuery $adminConn $sql
    }
    Invoke-MisNonQuery $adminConn ("USE {0}; GRANT EXECUTE ON SCHEMA::{1} TO {2};" -f (Quote-Ident $Database), (Quote-Ident 'mis'), (Quote-Ident $DevLogin))
    Invoke-MisNonQuery $adminConn ("USE {0}; GRANT EXECUTE ON SCHEMA::{1} TO {2};" -f (Quote-Ident $Database), (Quote-Ident 'mis'), (Quote-Ident $N8nLogin))
    Write-Host "Grants applied: $DevLogin = db_ddladmin+db_datareader+db_datawriter+EXECUTE(mis); $N8nLogin = EXECUTE(mis) only."

    # ---- Verification (no secrets) -------------------------------------------------------------------------------
    Invoke-MisNonQuery $adminConn ("USE {0};" -f (Quote-Ident $Database))
    $grants = Invoke-MisQuery $adminConn @"
SELECT pr.name AS principal, dp.permission_name + N' ' + dp.state_desc + N' ON ' + dp.class_desc +
       ISNULL(N' ' + SCHEMA_NAME(dp.major_id), N'') AS detail
FROM sys.database_permissions dp JOIN sys.database_principals pr ON pr.principal_id = dp.grantee_principal_id
WHERE pr.name IN (N'$DevLogin', N'$N8nLogin') ORDER BY pr.name;
"@
    $roles = Invoke-MisQuery $adminConn @"
SELECT pr.name AS principal, r.name AS role FROM sys.database_role_members rm
JOIN sys.database_principals pr ON pr.principal_id = rm.member_principal_id
JOIN sys.database_principals r ON r.principal_id = rm.role_principal_id
WHERE pr.name IN (N'$DevLogin', N'$N8nLogin') ORDER BY pr.name;
"@
    Write-Host "`nGrants:"; $grants | Format-Table -AutoSize | Out-String | Write-Host
    Write-Host "Role memberships:"; $roles | Format-Table -AutoSize | Out-String | Write-Host

    if ($OutSecretsFile) {
        $dir = Split-Path -Parent $OutSecretsFile
        if ($dir -and -not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
        @(
            "# MIS SQL connection details -- generated by Initialize-MisDatabase.ps1. Never commit this file."
            "Server=$serverSpec"
            "Database=$Database"
            "Login=$DevLogin"
            "Password=$devPassword"
        ) | Set-Content -LiteralPath $OutSecretsFile -Encoding UTF8
        Write-Host "`nWrote $OutSecretsFile (mis_dev_app connection details -- the login Invoke-MisMigrate.ps1 and the Finance UI use)."
        Write-Host "Secure/restrict this file's permissions immediately; it is not git-ignored by virtue of this script alone."
    }
    Write-Host "`nBootstrap complete. Next: sql\migrate\Invoke-MisMigrate.ps1 -Mode Apply -SecretsFile <the file above>."
} finally {
    $adminConn.Dispose()
}
