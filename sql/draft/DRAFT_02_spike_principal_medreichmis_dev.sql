/* =====================================================================================================================
   DRAFT -- REVIEW ONLY -- NOT EXECUTED -- DO NOT RUN WITHOUT OWNER APPROVAL (Gate 1 / Q-011 / Q-022)
   =====================================================================================================================
   Purpose   : creates ONE additional login `mis_spike_dev` that may create and drop objects ONLY inside schema [spk] of the
               MIS-owned database MedreichMIS_Dev, so that the synthetic Spike 1 prototypes (SPIKE_* tables/procedures) can be built
               without giving any principal db_owner or any right on the production-intended schemas. Prerequisite: DRAFT_01 has been
               reviewed, approved and run by the owner/DBA (this script re-checks the MIS ownership marker and aborts otherwise).
   Status    : drafted 2026-10-22; never executed; no connection to any SQL Server was made. Q-011 stays BLOCKED; Q-012 stays NO-GO.
   ASSUMPTIONS (confirm before running): A1-A5 of DRAFT_01 apply unchanged (sysadmin operator, SQLCMD mode, password only from the
     environment variable MIS_SPIKE_PASSWORD -> $(MIS_SPIKE_PASSWORD), names not owned by anyone else, instance defaults).
     A9  The spike principal is temporary: it is removed by DRAFT_98 (or implicitly by DRAFT_99 together with the database + a login drop).
     A10 Spike tables must not use foreign keys to objects outside [spk]; DRAFT_98 drops objects in a fixed order and fails closed otherwise.
     A11 Rights granted: CREATE TABLE/VIEW/PROCEDURE/FUNCTION (database-level, harmless without schema rights elsewhere) and CONTROL on schema
         [spk] only. No db_owner, no server role, no server permission, no right on dbo/ref/run/stg/calc/ctl/out/mis.
   ===================================================================================================================== */

:on error exit
:setvar MIS_DB     MedreichMIS_Dev
:setvar MIS_SPIKE_LOGIN mis_spike_dev
:setvar MIS_SPIKE_ROLE  mis_spike_role
:setvar MIS_MARKER MedreichMIS

SET NOCOUNT ON;
SET XACT_ABORT ON;
GO

/* ---- Batch 0: preflight (read-only) ------------------------------------------------------------------------------ */
IF IS_SRVROLEMEMBER(N'sysadmin') <> 1
    THROW 50020, N'Must be run by an authorised administrator. Nothing was changed.', 1;
DECLARE @val sql_variant, @sql nvarchar(max);
IF DB_ID(N'$(MIS_DB)') IS NULL
    THROW 50021, N'MIS database does not exist (run the reviewed bootstrap first). Nothing was changed.', 1;
SET @sql = N'SELECT @v = value FROM ' + QUOTENAME(N'$(MIS_DB)') + N'.sys.extended_properties WHERE class = 0 AND name = N''MIS_PROJECT'';';
EXEC sys.sp_executesql @sql, N'@v sql_variant OUTPUT', @v = @val OUTPUT;
IF @val IS NULL OR CONVERT(nvarchar(128), @val) <> N'$(MIS_MARKER)'
    THROW 50022, N'Database is not MIS-owned. Aborting without changes.', 1;
GO

/* ---- Batch 1: login (create only if missing; never alter an existing login) ---------------------------------------- */
IF SUSER_ID(N'$(MIS_SPIKE_LOGIN)') IS NULL
BEGIN
    CREATE LOGIN [$(MIS_SPIKE_LOGIN)] WITH PASSWORD = N'$(MIS_SPIKE_PASSWORD)', DEFAULT_DATABASE = [$(MIS_DB)],
                                           CHECK_POLICY = ON, CHECK_EXPIRATION = ON;
    PRINT N'Created login $(MIS_SPIKE_LOGIN) (password not shown).';
END
ELSE
BEGIN
    IF EXISTS (SELECT 1 FROM sys.server_role_members m JOIN sys.server_principals p ON p.principal_id = m.member_principal_id WHERE p.name = N'$(MIS_SPIKE_LOGIN)')
        THROW 50023, N'Existing spike login is a member of a server role. Not adopted. Aborting.', 1;
    IF EXISTS (SELECT 1 FROM sys.server_permissions sp JOIN sys.server_principals p ON p.principal_id = sp.grantee_principal_id
               WHERE p.name = N'$(MIS_SPIKE_LOGIN)' AND sp.permission_name <> N'CONNECT SQL')
        THROW 50024, N'Existing spike login holds server-level permissions beyond CONNECT SQL. Not adopted. Aborting.', 1;
    PRINT N'Login $(MIS_SPIKE_LOGIN) already exists with minimal privileges; password NOT changed.';
END
GO

/* ---- Batch 2: inside the MIS database only ----------------------------------------------------------------------- */
USE [$(MIS_DB)];
GO
IF NOT EXISTS (SELECT 1 FROM sys.extended_properties WHERE class = 0 AND name = N'MIS_PROJECT' AND CONVERT(nvarchar(128), value) = N'$(MIS_MARKER)')
    THROW 50025, N'Target database is not MIS-owned. Aborting without changes.', 1;
GO
IF SCHEMA_ID(N'spk') IS NULL EXEC (N'CREATE SCHEMA [spk] AUTHORIZATION [dbo];');
GO
IF DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_ROLE)') IS NULL CREATE ROLE [$(MIS_SPIKE_ROLE)] AUTHORIZATION [dbo];
IF DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_LOGIN)') IS NULL CREATE USER [$(MIS_SPIKE_LOGIN)] FOR LOGIN [$(MIS_SPIKE_LOGIN)] WITH DEFAULT_SCHEMA = [spk];
GO
IF NOT EXISTS (SELECT 1 FROM sys.database_role_members rm
               WHERE rm.role_principal_id = DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_ROLE)') AND rm.member_principal_id = DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_LOGIN)'))
    ALTER ROLE [$(MIS_SPIKE_ROLE)] ADD MEMBER [$(MIS_SPIKE_LOGIN)];
GRANT CREATE TABLE, CREATE VIEW, CREATE PROCEDURE, CREATE FUNCTION TO [$(MIS_SPIKE_ROLE)];
GRANT CONTROL ON SCHEMA::[spk] TO [$(MIS_SPIKE_ROLE)];      -- confined to the spike schema; no right on any other schema
GO

/* ---- Batch 3: verification report (no secrets) ------------------------------------------------------------------- */
SELECT N'schema' AS check_item, s.name FROM sys.schemas s WHERE s.name = N'spk';
SELECT N'spike_principal_permissions' AS check_item, pr.name AS principal_name, dp.permission_name, dp.state_desc, dp.class_desc,
       CASE WHEN dp.class = 3 THEN SCHEMA_NAME(dp.major_id) ELSE N'' END AS schema_name
FROM sys.database_permissions dp JOIN sys.database_principals pr ON pr.principal_id = dp.grantee_principal_id
WHERE pr.name IN (N'$(MIS_SPIKE_ROLE)', N'$(MIS_SPIKE_LOGIN)') ORDER BY dp.permission_name;
SELECT N'spike_login_server_roles' AS check_item, COUNT(*) AS member_of_server_roles
FROM sys.server_role_members m JOIN sys.server_principals p ON p.principal_id = m.member_principal_id WHERE p.name = N'$(MIS_SPIKE_LOGIN)';
PRINT N'Spike principal draft finished. Expected: schema spk; 4 database CREATE grants + CONTROL on schema spk; 0 server roles. Then run INSPECT_C as mis_spike_dev.';
GO
