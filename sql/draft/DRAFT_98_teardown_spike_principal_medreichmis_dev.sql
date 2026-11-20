/* =====================================================================================================================
   DRAFT -- REVIEW ONLY -- NOT EXECUTED -- DESTRUCTIVE (removes ONLY the Spike 1 objects, principal and schema [spk])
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
-- drop spike objects in dependency-safe order (procedures/functions/views before tables); only schema [spk]
IF SCHEMA_ID(N'spk') IS NOT NULL
BEGIN
    DECLARE @drop nvarchar(max) = N'';
    SELECT @drop += N'DROP PROCEDURE ' + QUOTENAME(N'spk') + N'.' + QUOTENAME(name) + N';' FROM sys.procedures WHERE schema_id = SCHEMA_ID(N'spk');
    SELECT @drop += N'DROP VIEW ' + QUOTENAME(N'spk') + N'.' + QUOTENAME(name) + N';' FROM sys.views WHERE schema_id = SCHEMA_ID(N'spk');
    SELECT @drop += N'DROP FUNCTION ' + QUOTENAME(N'spk') + N'.' + QUOTENAME(name) + N';' FROM sys.objects WHERE schema_id = SCHEMA_ID(N'spk') AND type IN (N'FN', N'IF', N'TF');
    SELECT @drop += N'DROP TABLE ' + QUOTENAME(N'spk') + N'.' + QUOTENAME(name) + N';' FROM sys.tables WHERE schema_id = SCHEMA_ID(N'spk');
    IF LEN(@drop) > 0 EXEC (@drop);
    PRINT N'Dropped spike objects.';
END
GO
IF DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_LOGIN)') IS NOT NULL DROP USER [$(MIS_SPIKE_LOGIN)];
IF DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_ROLE)')  IS NOT NULL DROP ROLE [$(MIS_SPIKE_ROLE)];
IF SCHEMA_ID(N'spk') IS NOT NULL DROP SCHEMA [spk];       -- fails closed if anything is left in it
GO
IF SUSER_ID(N'$(MIS_SPIKE_LOGIN)') IS NOT NULL
BEGIN
    IF EXISTS (SELECT 1 FROM sys.server_role_members m JOIN sys.server_principals p ON p.principal_id = m.member_principal_id WHERE p.name = N'$(MIS_SPIKE_LOGIN)')
        THROW 50035, N'Login is in a server role; it is not the spike login created by DRAFT_02. Not dropped.', 1;
    DROP LOGIN [$(MIS_SPIKE_LOGIN)];
    PRINT N'Dropped spike login.';
END
SELECT N'remaining_spk_objects' AS check_item, COUNT(*) AS objects FROM sys.objects WHERE schema_id = SCHEMA_ID(N'spk');
GO
