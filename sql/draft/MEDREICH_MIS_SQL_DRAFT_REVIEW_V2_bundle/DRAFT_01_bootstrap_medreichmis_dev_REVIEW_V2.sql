/* =====================================================================================================================
   DRAFT V2 -- REVIEW ONLY -- NOT EXECUTED -- DO NOT RUN WITHOUT OWNER APPROVAL (Gate 1 / Q-011)
   =====================================================================================================================
   Purpose   : one-time, idempotent creation of the MIS development database and ONE dedicated least-privilege login on the
               existing shared SQL Server instance (decision DL-008). Nothing else on the instance is created or changed.
   Status    : drafted 2026-10-22 from docs/design/03_SQL_DATA_CONTRACT_AND_PROCEDURES.md (section 1 schemas, section 7
               principals) and docs/open-questions.md Q-011. It has NEVER been executed; no connection to any SQL Server was made.
               Q-011 (SQL administration path) stays BLOCKED until the owner approves how/with which identity this is run.
               Q-012 (memory gate) stays NO-GO; this script does not change any instance setting. V2 adds fail-closed reuse checks; SQL syntax/runtime remains unvalidated.

   ADMINISTRATIVE ASSUMPTIONS (each must be confirmed by the DBA/owner before the script is run) -----------------------
     A1  It is run by a human DBA / the owner who already holds legitimate sysadmin rights on the target instance. The script
         never uses, requests, stores or guesses the 'sa' password and never reads Inventory configuration.
     A2  It is run with sqlcmd (SQLCMD mode, required for :setvar/:on error). Exact invocation (illustrative, not executed):
             sqlcmd -S <server> -E|-U <admin> -b -i DRAFT_01_bootstrap_medreichmis_dev.sql
         The new login's password is supplied ONLY through the environment variable MIS_LOGIN_PASSWORD, which sqlcmd resolves as
         $(MIS_LOGIN_PASSWORD). It is never a command-line argument, never in this file, never echoed (do NOT use sqlcmd -e,
         -v for it, or -x with it). If the variable is not set sqlcmd stops with a "variable not defined" error (fail closed).
     A3  The password was generated randomly by the operator, satisfies the instance password policy and is stored only in the
         approved credential store (never in git, n8n workflow JSON, logs or reports).
     A4  Database name 'MedreichMIS_Dev' and login 'mis_n8n_dev' do not belong to any Inventory/other application. If either
         already exists the script verifies it is MIS-owned (marker / no extra privileges) and otherwise ABORTS; it never adopts
         or alters a foreign object and never resets an existing password.
     A5  Collation, recovery model, file locations and size use the instance defaults (instance facts are UNKNOWN [M], AD-1).
         Any change is a deliberate, reviewed edit of this draft, not a script default.
     A6  Schemas ref/run/stg/calc/ctl/out/mis follow the PROVISIONAL layer-based layout (OQ-D-1). They are created empty; no
         table, view or procedure is created here (that is Gate 2/4 work).
     A7  Only EXECUTE on schema [mis] is granted (design file 03 section 7: n8n gets EXEC on mis.usp_* and no table DML).
         The builder/reader/admin principals of that design are NOT created here (later gate, own approval).
     A8  No instance-level configuration (sp_configure, max server memory, trace flags), no server role membership, no
         server-level permission other than the default CONNECT SQL, and no change to any other database.
   ===================================================================================================================== */

:on error exit
:setvar MIS_DB     MedreichMIS_Dev
:setvar MIS_LOGIN  mis_n8n_dev
:setvar MIS_ROLE   mis_exec_role
:setvar MIS_MARKER MedreichMIS

SET NOCOUNT ON;
SET XACT_ABORT ON;
GO

/* ---- Batch 0: preflight (read-only) ------------------------------------------------------------------------------ */
IF IS_SRVROLEMEMBER(N'sysadmin') <> 1
    THROW 50000, N'MIS bootstrap must be run by an authorised administrator (sysadmin). Aborting; nothing was changed.', 1;
SELECT  @@SERVERNAME AS server_name, CONVERT(sysname, SERVERPROPERTY('ProductVersion')) AS product_version,
        CONVERT(sysname, SERVERPROPERTY('Edition')) AS edition, CONVERT(sysname, SERVERPROPERTY('Collation')) AS server_collation,
        SYSUTCDATETIME() AS checked_utc, N'PREFLIGHT_ONLY' AS mode;
GO

/* ---- Batch 1: database (create only if missing; never adopt a foreign database) ---------------------------------- */
DECLARE @db sysname = N'$(MIS_DB)', @marker sysname = N'$(MIS_MARKER)', @val sql_variant, @sql nvarchar(max);
IF DB_ID(@db) IS NULL
BEGIN
    SET @sql = N'CREATE DATABASE ' + QUOTENAME(@db) + N';';          -- instance defaults (assumption A5)
    EXEC (@sql);
    SET @sql = N'USE ' + QUOTENAME(@db) + N'; EXEC sys.sp_addextendedproperty @name = N''MIS_PROJECT'', @value = N''' + @marker + N''';';
    EXEC (@sql);
    PRINT N'Created database ' + @db + N' with MIS ownership marker.';
END
ELSE
BEGIN
    SET @sql = N'SELECT @v = value FROM ' + QUOTENAME(@db) + N'.sys.extended_properties WHERE class = 0 AND name = N''MIS_PROJECT'';';
    EXEC sys.sp_executesql @sql, N'@v sql_variant OUTPUT', @v = @val OUTPUT;
    IF @val IS NULL OR CONVERT(nvarchar(128), @val) <> @marker
        THROW 50001, N'A database with the MIS name already exists but carries no MIS ownership marker. It is NOT adopted. Aborting.', 1;
    PRINT N'Database ' + @db + N' already exists and is MIS-owned; left unchanged.';
END
GO

/* ---- Batch 2: login (create only if missing; never alter or reset an existing login) ----------------------------- */
/* The statement below is deliberately NOT dynamic SQL so that SQL Server's trace/XE masking of CREATE LOGIN ... PASSWORD
   applies to the batch text. The password value is substituted by sqlcmd from the environment (assumption A2). */
IF SUSER_ID(N'$(MIS_LOGIN)') IS NULL
BEGIN
    CREATE LOGIN [$(MIS_LOGIN)] WITH PASSWORD = N'$(MIS_LOGIN_PASSWORD)', DEFAULT_DATABASE = [$(MIS_DB)],
                                      CHECK_POLICY = ON, CHECK_EXPIRATION = ON;
    PRINT N'Created login $(MIS_LOGIN) (password not shown).';
END
ELSE
BEGIN
    /* existing login: must hold NO server role other than public and NO server permission beyond CONNECT SQL, else abort */
    IF EXISTS (SELECT 1 FROM sys.server_role_members m JOIN sys.server_principals p ON p.principal_id = m.member_principal_id
               WHERE p.name = N'$(MIS_LOGIN)')
        THROW 50002, N'Existing MIS login is a member of a server role. Not adopted. Aborting.', 1;
    IF EXISTS (
        SELECT 1
        FROM sys.server_permissions sp
        JOIN sys.server_principals p ON p.principal_id = sp.grantee_principal_id
        WHERE p.name = N'$(MIS_LOGIN)'
          AND (sp.permission_name <> N'CONNECT SQL' OR sp.state_desc = N'DENY')
    )
        THROW 50003, N'Existing MIS login has unexpected server permissions or a DENY. Not adopted. Aborting.', 1;
    IF EXISTS (
        SELECT 1 FROM sys.server_principals p
        WHERE p.name = N'$(MIS_LOGIN)' AND (p.type <> N'S' OR p.default_database_name <> N'$(MIS_DB)')
    )
        THROW 50005, N'Existing MIS login is not the expected SQL login/default database. Not adopted. Aborting.', 1;
    PRINT N'Login $(MIS_LOGIN) already exists with minimal privileges; password NOT changed.';
END
GO

/* ---- Batch 3: inside the MIS database only ----------------------------------------------------------------------- */
USE [$(MIS_DB)];
GO
IF NOT EXISTS (SELECT 1 FROM sys.extended_properties WHERE class = 0 AND name = N'MIS_PROJECT' AND CONVERT(nvarchar(128), value) = N'$(MIS_MARKER)')
    THROW 50004, N'Target database is not MIS-owned. Aborting without changes.', 1;
GO
-- Provisional layer-based schemas (OQ-D-1). Reused schemas must already be dbo-owned;
-- unexpected owners abort rather than being silently adopted.
IF EXISTS (
    SELECT 1 FROM sys.schemas
    WHERE name IN (N'ref',N'run',N'stg',N'calc',N'ctl',N'out',N'mis')
      AND principal_id <> DATABASE_PRINCIPAL_ID(N'dbo')
)
    THROW 50006, N'An expected MIS schema has a non-dbo owner. Stop for manual review.', 1;

IF SCHEMA_ID(N'ref')  IS NULL EXEC (N'CREATE SCHEMA [ref]  AUTHORIZATION [dbo];');
IF SCHEMA_ID(N'run')  IS NULL EXEC (N'CREATE SCHEMA [run]  AUTHORIZATION [dbo];');
IF SCHEMA_ID(N'stg')  IS NULL EXEC (N'CREATE SCHEMA [stg]  AUTHORIZATION [dbo];');
IF SCHEMA_ID(N'calc') IS NULL EXEC (N'CREATE SCHEMA [calc] AUTHORIZATION [dbo];');
IF SCHEMA_ID(N'ctl')  IS NULL EXEC (N'CREATE SCHEMA [ctl]  AUTHORIZATION [dbo];');
IF SCHEMA_ID(N'out')  IS NULL EXEC (N'CREATE SCHEMA [out]  AUTHORIZATION [dbo];');
IF SCHEMA_ID(N'mis')  IS NULL EXEC (N'CREATE SCHEMA [mis]  AUTHORIZATION [dbo];');        -- procedure entry points (mis.usp_*)
GO
IF DATABASE_PRINCIPAL_ID(N'$(MIS_ROLE)') IS NOT NULL
   AND EXISTS (
       SELECT 1 FROM sys.database_permissions dp
       WHERE dp.grantee_principal_id = DATABASE_PRINCIPAL_ID(N'$(MIS_ROLE)')
         AND NOT (dp.class = 3 AND dp.major_id = SCHEMA_ID(N'mis')
                  AND dp.permission_name = N'EXECUTE' AND dp.state_desc = N'GRANT')
   )
    THROW 50007, N'Existing MIS role has unexpected permissions. Not adopted.', 1;

IF DATABASE_PRINCIPAL_ID(N'$(MIS_ROLE)') IS NULL CREATE ROLE [$(MIS_ROLE)] AUTHORIZATION [dbo];

IF DATABASE_PRINCIPAL_ID(N'$(MIS_LOGIN)') IS NOT NULL
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM sys.database_principals dp
        JOIN sys.server_principals sp ON sp.sid = dp.sid
        WHERE dp.principal_id = DATABASE_PRINCIPAL_ID(N'$(MIS_LOGIN)')
          AND sp.name = N'$(MIS_LOGIN)'
    )
        THROW 50008, N'Existing database user does not map to the expected server login. Not adopted.', 1;
    IF EXISTS (
        SELECT 1 FROM sys.database_role_members rm
        WHERE rm.member_principal_id = DATABASE_PRINCIPAL_ID(N'$(MIS_LOGIN)')
          AND rm.role_principal_id <> DATABASE_PRINCIPAL_ID(N'$(MIS_ROLE)')
    )
        THROW 50009, N'Existing MIS user belongs to an unexpected database role. Not adopted.', 1;
END
ELSE
    CREATE USER [$(MIS_LOGIN)] FOR LOGIN [$(MIS_LOGIN)] WITH DEFAULT_SCHEMA = [mis];
GO
IF NOT EXISTS (SELECT 1 FROM sys.database_role_members rm
               WHERE rm.role_principal_id = DATABASE_PRINCIPAL_ID(N'$(MIS_ROLE)') AND rm.member_principal_id = DATABASE_PRINCIPAL_ID(N'$(MIS_LOGIN)'))
    ALTER ROLE [$(MIS_ROLE)] ADD MEMBER [$(MIS_LOGIN)];
IF NOT EXISTS (
    SELECT 1 FROM sys.database_permissions
    WHERE grantee_principal_id = DATABASE_PRINCIPAL_ID(N'$(MIS_ROLE)')
      AND class = 3 AND major_id = SCHEMA_ID(N'mis')
      AND permission_name = N'EXECUTE' AND state_desc = N'GRANT'
)
    GRANT EXECUTE ON SCHEMA::[mis] TO [$(MIS_ROLE)];     -- the ONLY grant: no table DML, no db_owner, no CONTROL, no server rights
GO

/* ---- Batch 4: verification report (no secrets) ------------------------------------------------------------------- */
SELECT N'database' AS check_item, DB_NAME() AS name,
       (SELECT CONVERT(nvarchar(128), value) FROM sys.extended_properties WHERE class = 0 AND name = N'MIS_PROJECT') AS detail;
SELECT N'schema' AS check_item, s.name, N'' AS detail FROM sys.schemas s WHERE s.name IN (N'ref',N'run',N'stg',N'calc',N'ctl',N'out',N'mis') ORDER BY s.name;
SELECT N'login_database_permissions' AS check_item, pr.name AS principal, dp.permission_name + N' ' + dp.state_desc + N' ON ' + dp.class_desc + N' ' +
       ISNULL(OBJECT_SCHEMA_NAME(dp.major_id), CASE WHEN dp.class = 3 THEN SCHEMA_NAME(dp.major_id) END) AS detail
FROM sys.database_permissions dp JOIN sys.database_principals pr ON pr.principal_id = dp.grantee_principal_id
WHERE pr.name IN (N'$(MIS_ROLE)', N'$(MIS_LOGIN)');
SELECT N'login_server_roles' AS check_item, COUNT(*) AS member_of_server_roles
FROM sys.server_role_members m JOIN sys.server_principals p ON p.principal_id = m.member_principal_id WHERE p.name = N'$(MIS_LOGIN)';
PRINT N'Bootstrap draft finished. Review the four result sets above; expected: marker=MedreichMIS, 7 schemas, one EXECUTE grant on schema mis, 0 server roles.';
GO
