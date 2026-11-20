# Read-only inspection of MedreichMIS_Dev (schemas, principals, objects, runtime-login grants). Prints no secrets.
param([string]$Sql = '')
Import-Module (Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) 'MisSqlClient.psm1') -Force
$conn = New-MisConnection -ApplicationName 'MIS-Inspect'
try {
    $q = @{
        'database'   = "SELECT DB_NAME() AS db, SUSER_SNAME() AS login_name, (SELECT recovery_model_desc FROM sys.databases WHERE name = DB_NAME()) AS recovery, (SELECT collation_name FROM sys.databases WHERE name = DB_NAME()) AS collation, CAST(SERVERPROPERTY('ProductVersion') AS nvarchar(40)) AS server_version"
        'schemas'    = "SELECT name FROM sys.schemas WHERE schema_id BETWEEN 5 AND 16383 ORDER BY name"
        'principals' = "SELECT name, type_desc, authentication_type_desc FROM sys.database_principals WHERE principal_id > 4 AND type IN ('S','U','R','E','X') AND name NOT LIKE '##%' ORDER BY name"
        'permissions'= "SELECT pr.name AS grantee, pe.state_desc, pe.permission_name, pe.class_desc, COALESCE(s.name, OBJECT_SCHEMA_NAME(pe.major_id), '') AS schema_name, COALESCE(OBJECT_NAME(pe.major_id), '') AS object_name FROM sys.database_permissions pe JOIN sys.database_principals pr ON pr.principal_id = pe.grantee_principal_id LEFT JOIN sys.schemas s ON pe.class = 3 AND s.schema_id = pe.major_id WHERE pr.name NOT IN ('public','dbo','guest') AND pr.principal_id > 4 ORDER BY pr.name, pe.permission_name"
        'role_members'= "SELECT r.name AS role_name, m.name AS member FROM sys.database_role_members rm JOIN sys.database_principals r ON r.principal_id = rm.role_principal_id JOIN sys.database_principals m ON m.principal_id = rm.member_principal_id WHERE m.principal_id > 4 ORDER BY 1, 2"
        'objects'    = "SELECT s.name AS schema_name, o.name, o.type_desc FROM sys.objects o JOIN sys.schemas s ON s.schema_id = o.schema_id WHERE o.is_ms_shipped = 0 ORDER BY 1, 2"
    }
    if ($Sql) { $q = @{ 'custom' = $Sql } }
    foreach ($k in $q.Keys) {
        "--- $k"
        $rows = Invoke-MisQuery -Connection $conn -Sql $q[$k]
        if (@($rows).Count -eq 0) { '(no rows)' } else { $rows | Format-Table -AutoSize | Out-String -Width 220 }
    }
} finally { $conn.Dispose() }
