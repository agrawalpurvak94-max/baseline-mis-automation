/* =====================================================================================================================
   DRAFT V2 -- REVIEW ONLY -- NOT EXECUTED -- DESTRUCTIVE (removes ONLY the Spike 1 objects, principal and schema [spk])
   Rollback companion of DRAFT_02. Keeps database MedreichMIS_Dev, its schemas and the mis_n8n_dev login (DRAFT_01) intact.
   Needs its own owner approval and the confirmation variable:
     sqlcmd -S <server> -E -b -v MIS_CONFIRM_DROP=YES-DROP-SPIKE-MedreichMIS_Dev -i DRAFT_98_teardown_spike_principal_medreichmis_dev.sql
   It touches only objects in schema [spk] of a database carrying the MIS ownership marker, and the login `mis_spike_dev`.
   ===================================================================================================================== */
:on error exit
:setvar MIS_DB     MedreichMIS_Dev
:setvar MIS_SPIKE_LOGIN mis_spike_dev
:setvar MIS_SPIKE_ROLE  mis_spike_role
:setvar MIS_MARKER MedreichMIS
SET NOCOUNT ON;
SET XACT_ABORT ON;
GO
IF IS_SRVROLEMEMBER(N'sysadmin') <> 1 THROW 50030, N'Spike teardown requires an authorised administrator. Nothing changed.', 1;
IF N'$(MIS_CONFIRM_DROP)' <> N'YES-DROP-SPIKE-$(MIS_DB)' THROW 50031, N'Confirmation token missing/incorrect. Nothing changed.', 1;
DECLARE @val sql_variant, @sql nvarchar(max);
IF DB_ID(N'$(MIS_DB)') IS NULL THROW 50032, N'MIS database not found. Nothing changed.', 1;
SET @sql = N'SELECT @v = value FROM ' + QUOTENAME(N'$(MIS_DB)') + N'.sys.extended_properties WHERE class = 0 AND name = N''MIS_PROJECT'';';
EXEC sys.sp_executesql @sql, N'@v sql_variant OUTPUT', @v = @val OUTPUT;
IF @val IS NULL OR CONVERT(nvarchar(128), @val) <> N'$(MIS_MARKER)' THROW 50033, N'Database is not MIS-owned. Nothing changed.', 1;
GO
USE [$(MIS_DB)];
GO
IF NOT EXISTS (SELECT 1 FROM sys.extended_properties WHERE class = 0 AND name = N'MIS_PROJECT' AND CONVERT(nvarchar(128), value) = N'$(MIS_MARKER)')
    THROW 50034, N'Target database is not MIS-owned. Nothing changed.', 1;
GO
/* Full preflight before the first destructive statement. Login ownership cannot be proven by name alone;
   require the expected SQL-login type/default DB and no server role or unexpected server permission. */
IF SUSER_ID(N'$(MIS_SPIKE_LOGIN)') IS NOT NULL
BEGIN
    IF NOT EXISTS (SELECT 1 FROM sys.server_principals WHERE name = N'$(MIS_SPIKE_LOGIN)' AND type = N'S' AND default_database_name = N'$(MIS_DB)')
        THROW 50035, N'Spike login identity/default database is unexpected. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.server_role_members m JOIN sys.server_principals p ON p.principal_id = m.member_principal_id WHERE p.name = N'$(MIS_SPIKE_LOGIN)')
        THROW 50036, N'Spike login is in a server role. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.server_permissions sp JOIN sys.server_principals p ON p.principal_id = sp.grantee_principal_id
               WHERE p.name = N'$(MIS_SPIKE_LOGIN)' AND (sp.permission_name <> N'CONNECT SQL' OR sp.state_desc = N'DENY'))
        THROW 50037, N'Spike login has unexpected server permissions. Nothing changed.', 1;
END
USE [$(MIS_DB)];
GO
IF SCHEMA_ID(N'spk') IS NOT NULL
BEGIN
    IF (SELECT principal_id FROM sys.schemas WHERE schema_id = SCHEMA_ID(N'spk')) <> DATABASE_PRINCIPAL_ID(N'dbo')
        THROW 50038, N'Schema spk is not dbo-owned. Nothing changed.', 1;
    IF EXISTS (
        SELECT 1 FROM sys.objects o
        WHERE o.schema_id = SCHEMA_ID(N'spk')
          AND o.type NOT IN (N'U',N'V',N'P',N'FN',N'IF',N'TF')
    )
        THROW 50039, N'Unexpected object type exists in spk. Nothing changed.', 1;
    /* Dependency check: do not begin destructive cleanup when schema-scoped objects depend on one another.
       This deliberately fails closed; a reviewed dependency-aware drop plan is then required. */
    IF EXISTS (
        SELECT 1
        FROM sys.sql_expression_dependencies d
        JOIN sys.objects referencing ON referencing.object_id = d.referencing_id
        JOIN sys.objects referenced ON referenced.object_id = d.referenced_id
        WHERE referencing.schema_id = SCHEMA_ID(N'spk')
          AND referenced.schema_id = SCHEMA_ID(N'spk')
          AND referencing.object_id <> referenced.object_id
    )
        THROW 50040, N'Intra-schema dependencies exist. No objects were dropped; prepare a reviewed dependency-aware teardown.', 1;
END
GO
/* Drop only after the preflight above. DDL is transactional; login drop remains a separate server operation. */
BEGIN TRANSACTION;
IF SCHEMA_ID(N'spk') IS NOT NULL
BEGIN
    DECLARE @drop nvarchar(max) = N'';
    SELECT @drop += N'DROP PROCEDURE ' + QUOTENAME(N'spk') + N'.' + QUOTENAME(name) + N';' FROM sys.procedures WHERE schema_id = SCHEMA_ID(N'spk');
    SELECT @drop += N'DROP VIEW ' + QUOTENAME(N'spk') + N'.' + QUOTENAME(name) + N';' FROM sys.views WHERE schema_id = SCHEMA_ID(N'spk');
    SELECT @drop += N'DROP FUNCTION ' + QUOTENAME(N'spk') + N'.' + QUOTENAME(name) + N';' FROM sys.objects WHERE schema_id = SCHEMA_ID(N'spk') AND type IN (N'FN', N'IF', N'TF');
    SELECT @drop += N'DROP TABLE ' + QUOTENAME(N'spk') + N'.' + QUOTENAME(name) + N';' FROM sys.tables WHERE schema_id = SCHEMA_ID(N'spk');
    IF LEN(@drop) > 0 EXEC (@drop);
    /* Remove only the expected role grants; abort if an unexpected grant/deny is present. */
    IF DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_ROLE)') IS NOT NULL
    BEGIN
        IF EXISTS (
            SELECT 1 FROM sys.database_permissions dp
            WHERE dp.grantee_principal_id = DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_ROLE)')
              AND NOT (
                (dp.class = 0 AND dp.state_desc = N'GRANT' AND dp.permission_name IN (N'CREATE TABLE',N'CREATE VIEW',N'CREATE PROCEDURE',N'CREATE FUNCTION'))
                OR (dp.class = 3 AND dp.major_id = SCHEMA_ID(N'spk') AND dp.permission_name = N'CONTROL' AND dp.state_desc = N'GRANT')
              )
        )
            THROW 50041, N'Spike role has unexpected permissions. Transaction aborted.', 1;
        REVOKE CREATE TABLE FROM [$(MIS_SPIKE_ROLE)];
        REVOKE CREATE VIEW FROM [$(MIS_SPIKE_ROLE)];
        REVOKE CREATE PROCEDURE FROM [$(MIS_SPIKE_ROLE)];
        REVOKE CREATE FUNCTION FROM [$(MIS_SPIKE_ROLE)];
        REVOKE CONTROL ON SCHEMA::[spk] FROM [$(MIS_SPIKE_ROLE)];
    END
    IF DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_LOGIN)') IS NOT NULL DROP USER [$(MIS_SPIKE_LOGIN)];
    IF DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_ROLE)') IS NOT NULL DROP ROLE [$(MIS_SPIKE_ROLE)];
    IF SCHEMA_ID(N'spk') IS NOT NULL DROP SCHEMA [spk];
END
COMMIT TRANSACTION;
GO
/* Server-level drop is after database cleanup; if it fails, database cleanup is complete but login remains. */
IF SUSER_ID(N'$(MIS_SPIKE_LOGIN)') IS NOT NULL
BEGIN
    IF EXISTS (SELECT 1 FROM sys.server_role_members m JOIN sys.server_principals p ON p.principal_id = m.member_principal_id WHERE p.name = N'$(MIS_SPIKE_LOGIN)')
        THROW 50042, N'Spike login is in a server role; database cleanup completed but login remains. Manual review required.', 1;
    DROP LOGIN [$(MIS_SPIKE_LOGIN)];
    PRINT N'Dropped spike login.';
END
SELECT N'remaining_spk_objects' AS check_item, COUNT(*) AS objects FROM sys.objects WHERE schema_id = SCHEMA_ID(N'spk');
GO
