/* =====================================================================================================================
   MIS DATABASE BOOTSTRAP -- creates the database, the two application logins/users, the seven layer schemas, and the
   least-privilege grants that `sql\migrate\Invoke-MisMigrate.ps1` and the application code (Finance UI, n8n) assume
   already exist. This is the ONE-TIME step that must run, by a DBA/administrator with sysadmin rights, BEFORE the
   first `Invoke-MisMigrate.ps1 -Mode Apply` on a brand-new SQL Server instance.

   Supersedes the unexecuted drafts under sql\draft\ (DRAFT_01/02/03, CREATE_MedreichMIS_Dev_empty_database_REVIEW):
   those assumed a single login (`mis_n8n_dev`, not the real `mis_n8n_app`), omitted the second login this project
   actually runs migrations and the Finance UI as (`mis_dev_app`), and one of them hard-coded preflight checks tied to
   the shared pilot container (another application's database existing, a fixed memory limit). This script creates
   BOTH real application logins under their real names, assumes nothing about any other database on the instance,
   and is idempotent: safe to re-run, never alters or adopts a pre-existing foreign login/database/schema.

   Run with sqlcmd in SQLCMD mode (required for :setvar / $(VAR) substitution), as an administrator holding sysadmin
   on the target instance:

       sqlcmd -S <server>[,<port>] -U <admin-login> -P <admin-password> -b \
              -v MIS_DB="MedreichMIS" -v MIS_DEV_LOGIN="mis_dev_app" -v MIS_N8N_LOGIN="mis_n8n_app" \
              -v MIS_DEV_PASSWORD="$(MIS_DEV_PASSWORD)" -v MIS_N8N_PASSWORD="$(MIS_N8N_PASSWORD)" \
              -i Initialize-MisDatabase.sql

   or, preferably, via the accompanying Initialize-MisDatabase.ps1 wrapper, which reads the two passwords from
   environment variables (MIS_DEV_PASSWORD / MIS_N8N_PASSWORD) so neither is ever a command-line argument or
   written to this file, a log, or git.

   Permission model actually implemented by this project (confirmed against the live pilot instance and the
   application code, 2026-11-27 -- the provisional 4-principal design in docs/design/03_SQL_DATA_CONTRACT_AND_
   PROCEDURES.md section 7 was never built; the real system collapsed it to these two):
     - mis_dev_app  : the single application/maintenance identity. Runs `Invoke-MisMigrate.ps1` (creates every
                      table/view/index in ref/run/stg/calc/out/ctl) AND is the identity the Finance UI
                      (tools/mis_tester_ui/pipeline.py) and admin tooling (sql/tools/MisSqlClient.psm1) connect as
                      for ordinary reads/writes and to call mis.usp_*/mis.fn_* procedures. Granted db_ddladmin +
                      db_datareader + db_datawriter (so it can create AND use every layer-schema object) plus
                      EXECUTE on schema [mis].
     - mis_n8n_app  : n8n's own SQL credential. EXECUTE on schema [mis] ONLY -- no table DML of any kind. This is
                      the credential most exposed (stored inside n8n's own credential store on a shared instance),
                      so it stays deliberately the most restricted.
   ===================================================================================================================== */

:on error exit
SET NOCOUNT ON;
GO

/* ---- Batch 0: preflight (read-only) -------------------------------------------------------------------------------- */
IF IS_SRVROLEMEMBER(N'sysadmin') <> 1
    THROW 50000, N'MIS bootstrap must be run by an administrator holding sysadmin on this instance. Aborting; nothing was changed.', 1;
SELECT @@SERVERNAME AS server_name, CONVERT(sysname, SERVERPROPERTY('ProductVersion')) AS product_version,
       CONVERT(sysname, SERVERPROPERTY('Edition')) AS edition, SYSUTCDATETIME() AS checked_utc;
GO

/* ---- Batch 1: database (create only if missing; never touches an existing database of any name) -------------------- */
IF DB_ID(N'$(MIS_DB)') IS NULL
BEGIN
    DECLARE @sql nvarchar(max) = N'CREATE DATABASE ' + QUOTENAME(N'$(MIS_DB)');   -- instance defaults: collation/recovery/sizing
    EXEC (@sql);
    PRINT N'Created database $(MIS_DB).';
END
ELSE PRINT N'Database $(MIS_DB) already exists; left unchanged.';
GO

/* ---- Batch 2: the two server-level logins (create only if missing; never reset an existing password) ---------------- */
IF SUSER_ID(N'$(MIS_DEV_LOGIN)') IS NULL
BEGIN
    CREATE LOGIN [$(MIS_DEV_LOGIN)] WITH PASSWORD = N'$(MIS_DEV_PASSWORD)', DEFAULT_DATABASE = [$(MIS_DB)],
                                          CHECK_POLICY = ON, CHECK_EXPIRATION = OFF;
    PRINT N'Created login $(MIS_DEV_LOGIN) (password not shown).';
END
ELSE PRINT N'Login $(MIS_DEV_LOGIN) already exists; password NOT changed.';
GO
IF SUSER_ID(N'$(MIS_N8N_LOGIN)') IS NULL
BEGIN
    CREATE LOGIN [$(MIS_N8N_LOGIN)] WITH PASSWORD = N'$(MIS_N8N_PASSWORD)', DEFAULT_DATABASE = [$(MIS_DB)],
                                          CHECK_POLICY = ON, CHECK_EXPIRATION = OFF;
    PRINT N'Created login $(MIS_N8N_LOGIN) (password not shown).';
END
ELSE PRINT N'Login $(MIS_N8N_LOGIN) already exists; password NOT changed.';
GO

/* ---- Batch 3: inside the MIS database -- schemas, users, grants ------------------------------------------------------ */
USE [$(MIS_DB)];
GO
-- the seven layer schemas this project uses (CLAUDE.md Sec.4: tables live in ref/run/stg/calc/ctl/out; mis holds
-- only mis.usp_*/mis.fn_* -- never a table). On the pilot, [mis] pre-existed as "owner-created"; on a brand-new
-- instance it does not exist yet, so this script creates it too (idempotent either way).
IF SCHEMA_ID(N'ref')  IS NULL EXEC (N'CREATE SCHEMA [ref]  AUTHORIZATION [dbo];');
IF SCHEMA_ID(N'run')  IS NULL EXEC (N'CREATE SCHEMA [run]  AUTHORIZATION [dbo];');
IF SCHEMA_ID(N'stg')  IS NULL EXEC (N'CREATE SCHEMA [stg]  AUTHORIZATION [dbo];');
IF SCHEMA_ID(N'calc') IS NULL EXEC (N'CREATE SCHEMA [calc] AUTHORIZATION [dbo];');
IF SCHEMA_ID(N'out')  IS NULL EXEC (N'CREATE SCHEMA [out]  AUTHORIZATION [dbo];');
IF SCHEMA_ID(N'ctl')  IS NULL EXEC (N'CREATE SCHEMA [ctl]  AUTHORIZATION [dbo];');
IF SCHEMA_ID(N'mis')  IS NULL EXEC (N'CREATE SCHEMA [mis]  AUTHORIZATION [dbo];');
GO

IF DATABASE_PRINCIPAL_ID(N'$(MIS_DEV_LOGIN)') IS NULL
    CREATE USER [$(MIS_DEV_LOGIN)] FOR LOGIN [$(MIS_DEV_LOGIN)] WITH DEFAULT_SCHEMA = [dbo];
IF DATABASE_PRINCIPAL_ID(N'$(MIS_N8N_LOGIN)') IS NULL
    CREATE USER [$(MIS_N8N_LOGIN)] FOR LOGIN [$(MIS_N8N_LOGIN)] WITH DEFAULT_SCHEMA = [mis];
GO

-- mis_dev_app: can create and use every layer-schema object (it is what runs every migration), plus call mis.*.
IF NOT EXISTS (SELECT 1 FROM sys.database_role_members rm
               WHERE rm.role_principal_id = DATABASE_PRINCIPAL_ID(N'db_ddladmin') AND rm.member_principal_id = DATABASE_PRINCIPAL_ID(N'$(MIS_DEV_LOGIN)'))
    ALTER ROLE [db_ddladmin] ADD MEMBER [$(MIS_DEV_LOGIN)];
IF NOT EXISTS (SELECT 1 FROM sys.database_role_members rm
               WHERE rm.role_principal_id = DATABASE_PRINCIPAL_ID(N'db_datareader') AND rm.member_principal_id = DATABASE_PRINCIPAL_ID(N'$(MIS_DEV_LOGIN)'))
    ALTER ROLE [db_datareader] ADD MEMBER [$(MIS_DEV_LOGIN)];
IF NOT EXISTS (SELECT 1 FROM sys.database_role_members rm
               WHERE rm.role_principal_id = DATABASE_PRINCIPAL_ID(N'db_datawriter') AND rm.member_principal_id = DATABASE_PRINCIPAL_ID(N'$(MIS_DEV_LOGIN)'))
    ALTER ROLE [db_datawriter] ADD MEMBER [$(MIS_DEV_LOGIN)];
GRANT EXECUTE ON SCHEMA::[mis] TO [$(MIS_DEV_LOGIN)];
GO

-- mis_n8n_app: EXECUTE on schema [mis] ONLY. No db_datareader/db_datawriter, no DDL role of any kind.
GRANT EXECUTE ON SCHEMA::[mis] TO [$(MIS_N8N_LOGIN)];
GO

/* ---- Batch 4: verification report (no secrets) ------------------------------------------------------------------- */
SELECT N'database' AS check_item, DB_NAME() AS name;
SELECT N'schema' AS check_item, s.name, N'' AS detail FROM sys.schemas s
    WHERE s.name IN (N'ref', N'run', N'stg', N'calc', N'ctl', N'out', N'mis') ORDER BY s.name;
SELECT N'grant' AS check_item, pr.name AS principal,
       dp.permission_name + N' ' + dp.state_desc + N' ON ' + dp.class_desc +
       ISNULL(N' ' + SCHEMA_NAME(dp.major_id), N'') AS detail
    FROM sys.database_permissions dp JOIN sys.database_principals pr ON pr.principal_id = dp.grantee_principal_id
    WHERE pr.name IN (N'$(MIS_DEV_LOGIN)', N'$(MIS_N8N_LOGIN)') ORDER BY pr.name;
SELECT N'role_membership' AS check_item, pr.name AS principal, r.name AS role
    FROM sys.database_role_members rm
    JOIN sys.database_principals pr ON pr.principal_id = rm.member_principal_id
    JOIN sys.database_principals r ON r.principal_id = rm.role_principal_id
    WHERE pr.name IN (N'$(MIS_DEV_LOGIN)', N'$(MIS_N8N_LOGIN)') ORDER BY pr.name;
PRINT N'Bootstrap finished. Review the result sets above; expected: 7 schemas, mis_dev_app in db_ddladmin/db_datareader/db_datawriter plus EXECUTE on mis, mis_n8n_app with EXECUTE on mis only.';
GO
