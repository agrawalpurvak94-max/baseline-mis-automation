/* =====================================================================================================================
   DRAFT V3 -- REVIEW ONLY -- NOT EXECUTED -- DO NOT RUN WITHOUT OWNER APPROVAL (Gate 1 stays NO-GO; Q-011 / Q-012)
   =====================================================================================================================
   Review revision of DRAFT_01 (V2 bundle reviewed line by line; findings in docs/sql/SQL_DRAFT_V2_REVIEW_AND_RECONCILIATION.md).
   THIS SCRIPT HAS NEVER BEEN EXECUTED and its syntax and semantics are UNVALIDATED: no SQL Server parser or instance has checked them. Constructs marked
   [U] in that review note (SQLCMD expansion rules, EXECUTE AS LOGIN permission checks, catalog column semantics) are unverified.

   Purpose : one-time, fail-closed creation of the MIS development database and ONE least-privilege SQL login on the existing shared
             instance (DL-008). Owner-run (Q-011 decision: owner-run privileged setup, then a MIS-owned PowerShell client).
   Does NOT: change authentication mode, instance configuration, any other database, any Inventory object, any existing password;
             adopt any pre-existing object that cannot be proven to match the expected shape; clean up anything automatically.

   OPERATOR INPUTS (nothing here is a secret except the password environment variable)
     1. Environment variable MIS_LOGIN_PASSWORD -- the ONLY secret. It is referenced exactly once in this file, inside the CREATE LOGIN
        statement of its own batch (sqlcmd resolves environment variables as scripting variables; it also expands scripting
        variables inside comments, so this header deliberately never writes the variable in its expandable form).
        Constraints enforced by the operator BEFORE running (the script cannot check them without exposing the value): 24-64 characters
        from [A-Za-z0-9] only, at least one upper-case, one lower-case, one digit; no quote, dollar sign, bracket, semicolon or space.
        Never pass it with -v, -P, -e or on a command line; never print it; never commit it.
     2. sqlcmd variable MIS_EXPECTED_LOGIN_SID (not secret): the literal NONE on the FIRST run; on any re-run the login SID recorded in the
        evidence by the first run (0x...). A re-run with NONE while the login exists, or a mismatching SID, aborts.
        Example (illustrative, not executed): sqlcmd -S <server> -E -b -v MIS_EXPECTED_LOGIN_SID=NONE -i DRAFT_01_..._REVIEW_V3.sql
        The -b switch is required so that a failing batch ends with a non-zero exit code.

   ADMINISTRATIVE ASSUMPTIONS (confirm before running)
     A1  Run by a human DBA/owner with sysadmin rights; the 'sa' password and Inventory credentials are never used or requested.
     A2  SQL authentication is already enabled (checked below; the script ABORTS if it is not and never enables it -- Q-020).
     A3  The names MedreichMIS_Dev / mis_n8n_dev belong to no other application; nothing is adopted unless it matches the checks below.
     A4  Storage (OWNER-REVIEW OPTION, new in V3): the database is created with SIMPLE recovery and capped data/log file sizes so that it
         cannot fill the shared volume (instance default would inherit the model database: FULL recovery, effectively unbounded growth).
         Change the two size variables or remove the block only by a reviewed edit. Durability/backup design is a later gate.
     A5  The ownership marker (database extended property) is evidence of intent, NOT cryptographic proof; it can be forged by anyone
         with rights in the database. Login ownership is therefore established by the SID recorded at creation (input 2).
     A6  Schemas ref/run/stg/calc/ctl/out/mis are the PROVISIONAL layer layout (OQ-D-1); created empty.
     A7  Only EXECUTE on schema mis is granted. No table DML, no db_owner, no server permission beyond CONNECT SQL.

   PARTIAL-FAILURE RECOVERY (manual; the script never repairs or deletes automatically)
     R1  Failure between CREATE DATABASE and its marker/settings: the database exists UNMARKED. A re-run aborts (not adopted).
         The CATCH block prints the database create_date. The owner/DBA confirms the database was created by this run, then completes
         the marker/settings by hand or removes it with a reviewed manual command.
     R2  Failure after CREATE LOGIN: the login exists. Re-run with MIS_EXPECTED_LOGIN_SID set to the SID printed by the failing run
         (batch 3 prints it before any later step). If the SID was not captured, the owner reads it from the catalog and decides.
     R3  Failure inside the database-level batches: re-run is idempotent only if every pre-existing object matches the expected shape;
         otherwise it aborts with a specific error number (51030-51099).
   ===================================================================================================================== */

:on error exit
:setvar MIS_DB          MedreichMIS_Dev
:setvar MIS_LOGIN       mis_n8n_dev
:setvar MIS_ROLE        mis_exec_role
:setvar MIS_MARKER      MedreichMIS
:setvar MIS_DATA_MAX_MB 1024
:setvar MIS_LOG_MAX_MB  512

SET NOCOUNT ON;
SET XACT_ABORT ON;
GO

/* ---- Batch 0: server-level preflight (read-only) ------------------------------------------------------------------ */
IF ISNULL(IS_SRVROLEMEMBER(N'sysadmin'), 0) <> 1
    THROW 51000, N'MIS bootstrap must be run by an authorised administrator (sysadmin). Nothing was changed.', 1;
IF N'$(MIS_DB)' NOT LIKE N'MedreichMIS[_]%' OR N'$(MIS_DB)' IN (N'master', N'model', N'msdb', N'tempdb', N'MedreichInventoryDev')
    THROW 51001, N'Database name guard failed (must be MedreichMIS_*, never a system or Inventory database). Nothing was changed.', 1;
IF N'$(MIS_LOGIN)' NOT LIKE N'mis[_]%' OR LOWER(N'$(MIS_LOGIN)') = N'sa'
    THROW 51002, N'Login name guard failed (must be mis_*). Nothing was changed.', 1;
IF ISNULL(CONVERT(int, SERVERPROPERTY(N'IsIntegratedSecurityOnly')), 1) = 1
    THROW 51003, N'SQL authentication is not available (Windows-only mode or unknown). This script never changes authentication mode (Q-020). Nothing was changed.', 1;
IF N'$(MIS_EXPECTED_LOGIN_SID)' <> N'NONE'
   AND (N'$(MIS_EXPECTED_LOGIN_SID)' NOT LIKE N'0x[0-9A-Fa-f][0-9A-Fa-f]%' OR LEN(N'$(MIS_EXPECTED_LOGIN_SID)') NOT BETWEEN 10 AND 200)
    THROW 51004, N'MIS_EXPECTED_LOGIN_SID must be NONE (first run) or a recorded 0x... SID. Nothing was changed.', 1;
DECLARE @lsid varbinary(85) = (SELECT sid FROM sys.server_principals WHERE name = N'$(MIS_LOGIN)');
IF @lsid IS NULL AND N'$(MIS_EXPECTED_LOGIN_SID)' <> N'NONE'
    THROW 51005, N'A recorded SID was supplied but the login does not exist. Stop for manual review. Nothing was changed.', 1;
IF @lsid IS NOT NULL AND N'$(MIS_EXPECTED_LOGIN_SID)' = N'NONE'
    THROW 51006, N'The login already exists but no recorded SID was supplied: it is NOT adopted. Nothing was changed.', 1;
IF @lsid IS NOT NULL AND UPPER(CONVERT(nvarchar(200), @lsid, 1)) <> UPPER(N'$(MIS_EXPECTED_LOGIN_SID)')
    THROW 51007, N'The existing login SID differs from the recorded SID (a same-named foreign login?). Not adopted. Nothing was changed.', 1;
SELECT @@SERVERNAME AS server_name, CONVERT(nvarchar(128), SERVERPROPERTY(N'ProductVersion')) AS product_version,
       CONVERT(nvarchar(128), SERVERPROPERTY(N'Edition')) AS edition, CONVERT(nvarchar(128), SERVERPROPERTY(N'Collation')) AS server_collation,
       CONVERT(nvarchar(128), SERVERPROPERTY(N'IsIntegratedSecurityOnly')) AS is_integrated_security_only, SYSUTCDATETIME() AS checked_utc, N'PREFLIGHT_ONLY' AS mode;
GO

/* ---- Batch 1: database (create if absent; never adopt a foreign or unmarked database) ----------------------------- */
DECLARE @db sysname = N'$(MIS_DB)', @marker sysname = N'$(MIS_MARKER)', @val sql_variant, @sql nvarchar(max), @who nvarchar(256) = REPLACE(SUSER_SNAME(), N'''', N'''''');
IF DB_ID(@db) IS NULL
BEGIN
    BEGIN TRY
        SET @sql = N'CREATE DATABASE ' + QUOTENAME(@db) + N';';
        EXEC (@sql);
        SET @sql = N'USE ' + QUOTENAME(@db) + N'; EXEC sys.sp_addextendedproperty @name = N''MIS_PROJECT'', @value = N''' + @marker + N'''; '
                 + N'EXEC sys.sp_addextendedproperty @name = N''MIS_CREATED_BY'', @value = N''' + @who + N'''; '
                 + N'EXEC sys.sp_addextendedproperty @name = N''MIS_CREATED_UTC'', @value = N''' + CONVERT(nvarchar(30), SYSUTCDATETIME(), 126) + N''';';
        EXEC (@sql);
        -- owner-review option A4: bounded files + SIMPLE recovery for the development database on the shared volume
        SET @sql = N'';
        SELECT @sql += N'ALTER DATABASE ' + QUOTENAME(@db) + N' MODIFY FILE (NAME = ' + QUOTENAME(mf.name, N'''') + N', MAXSIZE = '
                     + CONVERT(nvarchar(20), CASE mf.type WHEN 1 THEN $(MIS_LOG_MAX_MB) ELSE $(MIS_DATA_MAX_MB) END) + N'MB); '
        FROM sys.master_files AS mf WHERE mf.database_id = DB_ID(@db);
        SET @sql += N'ALTER DATABASE ' + QUOTENAME(@db) + N' SET RECOVERY SIMPLE;';
        EXEC (@sql);
        PRINT N'Created database ' + @db + N' with MIS marker, bounded files and SIMPLE recovery.';
    END TRY
    BEGIN CATCH
        DECLARE @msg nvarchar(2000) = ERROR_MESSAGE();
        IF DB_ID(@db) IS NOT NULL
            PRINT N'MANUAL RECOVERY REQUIRED (R1): database ' + @db + N' (create_date '
                + CONVERT(nvarchar(30), (SELECT create_date FROM sys.databases WHERE name = @db), 126)
                + N') exists but may lack the marker/settings. It is NOT adopted by a re-run. Owner/DBA: confirm it was created by this run, then complete it by hand or remove it by a reviewed manual command. Original error: ' + @msg;
        THROW;
    END CATCH
END
ELSE
BEGIN
    SET @sql = N'SELECT @v = value FROM ' + QUOTENAME(@db) + N'.sys.extended_properties WHERE class = 0 AND name = N''MIS_PROJECT'';';
    EXEC sys.sp_executesql @sql, N'@v sql_variant OUTPUT', @v = @val OUTPUT;
    IF @val IS NULL OR CONVERT(nvarchar(128), @val) <> @marker
        THROW 51010, N'A database with the MIS name exists but carries no MIS ownership marker. It is NOT adopted.', 1;
    PRINT N'Database ' + @db + N' already exists and carries the MIS marker (not proof of ownership; see A5).';
END
IF EXISTS (SELECT 1 FROM sys.databases WHERE name = @db
           AND (state_desc <> N'ONLINE' OR user_access_desc <> N'MULTI_USER' OR is_read_only = 1 OR is_trustworthy_on = 1 OR is_db_chaining_on = 1))
    THROW 51011, N'The MIS database is not ONLINE/MULTI_USER/read-write, or TRUSTWORTHY or DB_CHAINING is ON. Stop for manual review.', 1;
GO

/* ---- Batch 2: CREATE LOGIN alone (the only batch that carries the password; kept minimal on purpose) ---------------- */
IF NOT EXISTS (SELECT 1 FROM sys.server_principals WHERE name = N'$(MIS_LOGIN)')
    CREATE LOGIN [$(MIS_LOGIN)] WITH PASSWORD = N'$(MIS_LOGIN_PASSWORD)', DEFAULT_DATABASE = [$(MIS_DB)], CHECK_POLICY = ON, CHECK_EXPIRATION = ON;
GO

/* ---- Batch 3: validate the login (new or pre-existing) and print the identity to RECORD for teardown ---------------- */
DECLARE @lid int, @lsid2 varbinary(85);
SELECT @lid = principal_id, @lsid2 = sid FROM sys.server_principals WHERE name = N'$(MIS_LOGIN)';
IF @lid IS NULL THROW 51020, N'The MIS login does not exist after the create step. Stop for manual review.', 1;
IF N'$(MIS_EXPECTED_LOGIN_SID)' <> N'NONE' AND UPPER(CONVERT(nvarchar(200), @lsid2, 1)) <> UPPER(N'$(MIS_EXPECTED_LOGIN_SID)')
    THROW 51021, N'Login SID differs from the recorded SID. Not adopted.', 1;
IF NOT EXISTS (SELECT 1 FROM sys.server_principals WHERE principal_id = @lid AND type = N'S' AND is_disabled = 0
               AND ISNULL(default_database_name, N'') = N'$(MIS_DB)' AND ISNULL(credential_id, 0) = 0)
    THROW 51022, N'Login is not an enabled SQL login with the expected default database and no mapped credential. Not adopted.', 1;
IF NOT EXISTS (SELECT 1 FROM sys.sql_logins WHERE principal_id = @lid AND is_policy_checked = 1 AND is_expiration_checked = 1)
    THROW 51023, N'Login does not have CHECK_POLICY and CHECK_EXPIRATION ON. Not adopted.', 1;
IF EXISTS (SELECT 1 FROM sys.server_role_members WHERE member_principal_id = @lid)
    THROW 51024, N'Login is a member of a server role. Not adopted.', 1;
IF EXISTS (SELECT 1 FROM sys.server_permissions WHERE grantee_principal_id = @lid
           AND NOT (class_desc = N'SERVER' AND permission_name = N'CONNECT SQL' AND state_desc = N'GRANT'))
    THROW 51025, N'Login holds server permissions other than a plain CONNECT SQL GRANT (including any DENY or GRANT OPTION). Not adopted.', 1;
IF EXISTS (SELECT 1 FROM sys.server_permissions WHERE class_desc = N'SERVER_PRINCIPAL' AND major_id = @lid)
    THROW 51026, N'Permissions (e.g. IMPERSONATE/CONTROL) are granted ON this login to other principals. Not adopted.', 1;
IF EXISTS (SELECT 1 FROM sys.databases WHERE owner_sid = @lsid2)
    THROW 51027, N'Login owns a database. Not adopted.', 1;
SELECT N'RECORD_FOR_TEARDOWN' AS check_item, name AS login_name, CONVERT(nvarchar(200), sid, 1) AS login_sid_hex, create_date AS login_create_date_server_time,
       (SELECT create_date FROM sys.databases WHERE name = N'$(MIS_DB)') AS database_create_date_server_time,
       (SELECT database_id FROM sys.databases WHERE name = N'$(MIS_DB)') AS database_id
FROM sys.server_principals WHERE principal_id = @lid;
GO

/* ---- Batch 4: inside the MIS database -- ownership marker and preflight of every pre-existing object -------------- */
USE [$(MIS_DB)];
GO
IF NOT EXISTS (SELECT 1 FROM sys.extended_properties WHERE class = 0 AND name = N'MIS_PROJECT' AND CONVERT(nvarchar(128), value) = N'$(MIS_MARKER)')
    THROW 51030, N'Target database does not carry the MIS marker. Aborting without database-level changes.', 1;
IF EXISTS (SELECT 1 FROM sys.triggers WHERE parent_class = 0)
    THROW 51031, N'Database-level DDL triggers exist. Stop for manual review.', 1;
IF EXISTS (SELECT 1 FROM sys.schemas WHERE name IN (N'ref', N'run', N'stg', N'calc', N'ctl', N'out', N'mis') AND principal_id <> ISNULL(DATABASE_PRINCIPAL_ID(N'dbo'), -1))
    THROW 51032, N'An expected MIS schema has a non-dbo owner. Not adopted.', 1;
-- explicit permissions of unknown grantees (class 0 database / class 3 schema; CONNECT ignored). An unexpected false positive stops safely.
IF EXISTS (SELECT 1 FROM sys.database_permissions AS p
           WHERE p.class IN (0, 3) AND p.permission_name <> N'CONNECT'
             AND p.grantee_principal_id NOT IN (ISNULL(DATABASE_PRINCIPAL_ID(N'dbo'), -1), ISNULL(DATABASE_PRINCIPAL_ID(N'$(MIS_ROLE)'), -1), ISNULL(DATABASE_PRINCIPAL_ID(N'mis_spike_role'), -1)))
    THROW 51033, N'Explicit permissions exist for a principal that is not part of the MIS design. Stop for manual review.', 1;
IF DATABASE_PRINCIPAL_ID(N'$(MIS_ROLE)') IS NOT NULL
BEGIN
    DECLARE @rid int = DATABASE_PRINCIPAL_ID(N'$(MIS_ROLE)');
    IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE principal_id = @rid AND type = N'R' AND is_fixed_role = 0 AND owning_principal_id = ISNULL(DATABASE_PRINCIPAL_ID(N'dbo'), -1))
        THROW 51034, N'Existing MIS role is not a dbo-owned user-defined database role. Not adopted.', 1;
    IF EXISTS (SELECT 1 FROM sys.database_permissions
               WHERE grantee_principal_id = @rid
                 AND NOT (class = 3 AND major_id = SCHEMA_ID(N'mis') AND permission_name = N'EXECUTE' AND state_desc = N'GRANT'))
        THROW 51035, N'Existing MIS role has permissions/DENYs other than EXECUTE on schema mis. Not adopted.', 1;
    IF EXISTS (SELECT 1 FROM sys.database_role_members WHERE role_principal_id = @rid AND member_principal_id <> ISNULL(DATABASE_PRINCIPAL_ID(N'$(MIS_LOGIN)'), -1))
        THROW 51036, N'Existing MIS role has members other than the MIS user. Not adopted.', 1;
    IF EXISTS (SELECT 1 FROM sys.database_role_members WHERE member_principal_id = @rid)
        THROW 51037, N'Existing MIS role is a member of another role (privilege inheritance). Not adopted.', 1;
END
IF DATABASE_PRINCIPAL_ID(N'$(MIS_LOGIN)') IS NOT NULL
BEGIN
    DECLARE @uid int = DATABASE_PRINCIPAL_ID(N'$(MIS_LOGIN)');
    IF NOT EXISTS (SELECT 1 FROM sys.database_principals AS dpr JOIN sys.server_principals AS sp ON sp.sid = dpr.sid
                   WHERE dpr.principal_id = @uid AND dpr.type = N'S' AND dpr.authentication_type_desc = N'INSTANCE'
                     AND sp.name = N'$(MIS_LOGIN)' AND ISNULL(dpr.default_schema_name, N'') = N'mis')
        THROW 51040, N'Existing database user is not the SQL user mapped (by SID) to the MIS login with default schema mis. Not adopted.', 1;
    IF EXISTS (SELECT 1 FROM sys.database_role_members WHERE member_principal_id = @uid AND role_principal_id <> ISNULL(DATABASE_PRINCIPAL_ID(N'$(MIS_ROLE)'), -1))
        THROW 51041, N'Existing MIS user belongs to a role other than the MIS role. Not adopted.', 1;
    IF EXISTS (SELECT 1 FROM sys.database_permissions WHERE grantee_principal_id = @uid AND NOT (class = 0 AND permission_name = N'CONNECT' AND state_desc = N'GRANT'))
        THROW 51042, N'Existing MIS user has direct permissions or DENYs. Not adopted.', 1;
    IF EXISTS (SELECT 1 FROM sys.schemas WHERE principal_id = @uid) OR EXISTS (SELECT 1 FROM sys.database_principals WHERE owning_principal_id = @uid)
        THROW 51043, N'Existing MIS user owns a schema or role. Not adopted.', 1;
END
GO

/* ---- Batch 5: create what is missing (all existing objects have passed the checks above) -------------------------- */
IF SCHEMA_ID(N'ref')  IS NULL EXEC (N'CREATE SCHEMA [ref]  AUTHORIZATION [dbo];');
IF SCHEMA_ID(N'run')  IS NULL EXEC (N'CREATE SCHEMA [run]  AUTHORIZATION [dbo];');
IF SCHEMA_ID(N'stg')  IS NULL EXEC (N'CREATE SCHEMA [stg]  AUTHORIZATION [dbo];');
IF SCHEMA_ID(N'calc') IS NULL EXEC (N'CREATE SCHEMA [calc] AUTHORIZATION [dbo];');
IF SCHEMA_ID(N'ctl')  IS NULL EXEC (N'CREATE SCHEMA [ctl]  AUTHORIZATION [dbo];');
IF SCHEMA_ID(N'out')  IS NULL EXEC (N'CREATE SCHEMA [out]  AUTHORIZATION [dbo];');
IF SCHEMA_ID(N'mis')  IS NULL EXEC (N'CREATE SCHEMA [mis]  AUTHORIZATION [dbo];');        -- procedure entry points (mis.usp_*)
GO
IF DATABASE_PRINCIPAL_ID(N'$(MIS_ROLE)') IS NULL CREATE ROLE [$(MIS_ROLE)] AUTHORIZATION [dbo];
IF DATABASE_PRINCIPAL_ID(N'$(MIS_LOGIN)') IS NULL CREATE USER [$(MIS_LOGIN)] FOR LOGIN [$(MIS_LOGIN)] WITH DEFAULT_SCHEMA = [mis];
GO
IF NOT EXISTS (SELECT 1 FROM sys.database_role_members
               WHERE role_principal_id = DATABASE_PRINCIPAL_ID(N'$(MIS_ROLE)') AND member_principal_id = DATABASE_PRINCIPAL_ID(N'$(MIS_LOGIN)'))
    ALTER ROLE [$(MIS_ROLE)] ADD MEMBER [$(MIS_LOGIN)];
GRANT EXECUTE ON SCHEMA::[mis] TO [$(MIS_ROLE)];     -- idempotent; the ONLY grant: no table DML, no db_owner, no CONTROL, no server rights
GO

/* ---- Batch 6: EFFECTIVE-permission assertions (impersonation is read-only; REVERT is guaranteed) ------------------ */
DECLARE @res TABLE (k nvarchar(60) NOT NULL, v int NOT NULL);
BEGIN TRY
    EXECUTE AS LOGIN = N'$(MIS_LOGIN)';
    INSERT INTO @res (k, v) VALUES
        (N'is_sysadmin',          ISNULL(IS_SRVROLEMEMBER(N'sysadmin'), -1)),
        (N'is_db_owner',          ISNULL(IS_MEMBER(N'db_owner'), -1)),
        (N'view_server_state',    ISNULL(HAS_PERMS_BY_NAME(NULL, NULL, N'VIEW SERVER STATE'), -1)),
        (N'control_server',       ISNULL(HAS_PERMS_BY_NAME(NULL, NULL, N'CONTROL SERVER'), -1)),
        (N'alter_any_login',      ISNULL(HAS_PERMS_BY_NAME(NULL, NULL, N'ALTER ANY LOGIN'), -1)),
        (N'alter_any_database',   ISNULL(HAS_PERMS_BY_NAME(NULL, NULL, N'ALTER ANY DATABASE'), -1)),
        (N'create_table',         ISNULL(HAS_PERMS_BY_NAME(DB_NAME(), N'DATABASE', N'CREATE TABLE'), -1)),
        (N'alter_on_mis',         ISNULL(HAS_PERMS_BY_NAME(N'mis',  N'SCHEMA', N'ALTER'), -1)),
        (N'select_on_mis',        ISNULL(HAS_PERMS_BY_NAME(N'mis',  N'SCHEMA', N'SELECT'), -1)),
        (N'select_on_ref',        ISNULL(HAS_PERMS_BY_NAME(N'ref',  N'SCHEMA', N'SELECT'), -1)),
        (N'select_on_run',        ISNULL(HAS_PERMS_BY_NAME(N'run',  N'SCHEMA', N'SELECT'), -1)),
        (N'select_on_stg',        ISNULL(HAS_PERMS_BY_NAME(N'stg',  N'SCHEMA', N'SELECT'), -1)),
        (N'select_on_calc',       ISNULL(HAS_PERMS_BY_NAME(N'calc', N'SCHEMA', N'SELECT'), -1)),
        (N'select_on_ctl',        ISNULL(HAS_PERMS_BY_NAME(N'ctl',  N'SCHEMA', N'SELECT'), -1)),
        (N'select_on_out',        ISNULL(HAS_PERMS_BY_NAME(N'out',  N'SCHEMA', N'SELECT'), -1)),
        (N'exec_on_mis',          ISNULL(HAS_PERMS_BY_NAME(N'mis',  N'SCHEMA', N'EXECUTE'), -1)),
        (N'non_mis_db_access',    (SELECT COUNT(*) FROM sys.databases AS d
                                   WHERE d.name NOT IN (N'$(MIS_DB)', N'master', N'model', N'msdb', N'tempdb') AND ISNULL(HAS_DBACCESS(d.name), 0) = 1));
    REVERT;
END TRY
BEGIN CATCH
    IF SUSER_SNAME() <> ORIGINAL_LOGIN() REVERT;
    THROW;
END CATCH
SELECT N'EFFECTIVE_PERMISSIONS' AS check_item, k AS name, v AS value, CASE WHEN k = N'exec_on_mis' THEN 1 ELSE 0 END AS expected FROM @res ORDER BY k;
IF EXISTS (SELECT 1 FROM @res WHERE (k = N'exec_on_mis' AND v <> 1) OR (k <> N'exec_on_mis' AND v <> 0))
    THROW 51060, N'Effective-permission assertion FAILED (see result set EFFECTIVE_PERMISSIONS; a non-zero non_mis_db_access means the login can open another database -- notify the owner). Do not proceed.', 1;
GO

/* ---- Batch 7: verification report (no secrets) ------------------------------------------------------------------- */
SELECT N'database' AS check_item, DB_NAME() AS name,
       (SELECT CONVERT(nvarchar(128), value) FROM sys.extended_properties WHERE class = 0 AND name = N'MIS_PROJECT') AS marker,
       (SELECT recovery_model_desc FROM sys.databases WHERE name = DB_NAME()) AS recovery_model,
       (SELECT COUNT(*) FROM sys.database_files WHERE max_size IN (-1, 268435456)) AS files_with_unbounded_growth_expect_0;
SELECT N'schema' AS check_item, s.name, USER_NAME(s.principal_id) AS owner_name FROM sys.schemas AS s
WHERE s.name IN (N'ref', N'run', N'stg', N'calc', N'ctl', N'out', N'mis') ORDER BY s.name;
SELECT N'explicit_permissions' AS check_item, pr.name AS principal_name, dp.permission_name, dp.state_desc, dp.class_desc,
       CASE WHEN dp.class = 3 THEN SCHEMA_NAME(dp.major_id) ELSE N'' END AS schema_name
FROM sys.database_permissions AS dp JOIN sys.database_principals AS pr ON pr.principal_id = dp.grantee_principal_id
WHERE pr.name IN (N'$(MIS_ROLE)', N'$(MIS_LOGIN)') ORDER BY pr.name, dp.permission_name;
SELECT N'login_server_roles' AS check_item, COUNT(*) AS member_of_server_roles
FROM sys.server_role_members AS m JOIN sys.server_principals AS p ON p.principal_id = m.member_principal_id WHERE p.name = N'$(MIS_LOGIN)';
PRINT N'V3 bootstrap draft finished (never executed in review). Expected: marker MedreichMIS, SIMPLE recovery, 0 unbounded files, 7 dbo-owned schemas, one EXECUTE GRANT on schema mis, 0 server roles, all EFFECTIVE_PERMISSIONS as expected. RECORD the RECORD_FOR_TEARDOWN row in the evidence directory.';
GO
