/* =====================================================================================================================
   DRAFT V2 -- REVIEW ONLY -- NOT EXECUTED -- DESTRUCTIVE (drops the MIS development database and login)
   Rollback companion of DRAFT_01_bootstrap_medreichmis_dev.sql. Requires its own explicit owner approval, a verified backup
   decision, and the confirmation variable below. It only ever touches objects that carry the MIS ownership marker.
   Run (illustrative): sqlcmd -S <server> -E -b -v MIS_CONFIRM_DROP=YES-DROP-MedreichMIS_Dev -i DRAFT_99_teardown_medreichmis_dev.sql
   ===================================================================================================================== */
:on error exit
:setvar MIS_DB     MedreichMIS_Dev
:setvar MIS_LOGIN  mis_n8n_dev
:setvar MIS_MARKER MedreichMIS
SET NOCOUNT ON;
SET XACT_ABORT ON;
GO
IF IS_SRVROLEMEMBER(N'sysadmin') <> 1 THROW 50010, N'Teardown requires an authorised administrator. Nothing changed.', 1;
IF N'$(MIS_CONFIRM_DROP)' <> N'YES-DROP-$(MIS_DB)' THROW 50011, N'Confirmation token missing/incorrect. Nothing changed.', 1;
GO
DECLARE @db sysname = N'$(MIS_DB)', @val sql_variant, @sql nvarchar(max);
IF DB_ID(@db) IS NOT NULL
BEGIN
    SET @sql = N'SELECT @v = value FROM ' + QUOTENAME(@db) + N'.sys.extended_properties WHERE class = 0 AND name = N''MIS_PROJECT'';';
    EXEC sys.sp_executesql @sql, N'@v sql_variant OUTPUT', @v = @val OUTPUT;
    IF @val IS NULL OR CONVERT(nvarchar(128), @val) <> N'$(MIS_MARKER)'
        THROW 50012, N'Database is not MIS-owned. It will NOT be dropped.', 1;
END

/* Complete all foreseeable login checks before the first destructive statement.
   SQL Server has no independent cryptographic ownership marker for this login in the current bootstrap,
   so ambiguous login state must stop for manual review. */
IF SUSER_ID(N'$(MIS_LOGIN)') IS NOT NULL
BEGIN
    IF NOT EXISTS (SELECT 1 FROM sys.server_principals WHERE name = N'$(MIS_LOGIN)' AND type = N'S' AND default_database_name = N'$(MIS_DB)')
        THROW 50013, N'MIS login identity/default database is unexpected. No resources dropped.', 1;
    IF EXISTS (SELECT 1 FROM sys.server_role_members m JOIN sys.server_principals p ON p.principal_id = m.member_principal_id WHERE p.name = N'$(MIS_LOGIN)')
        THROW 50014, N'MIS login is in a server role. No resources dropped.', 1;
    IF EXISTS (SELECT 1 FROM sys.server_permissions sp JOIN sys.server_principals p ON p.principal_id = sp.grantee_principal_id
               WHERE p.name = N'$(MIS_LOGIN)' AND (sp.permission_name <> N'CONNECT SQL' OR sp.state_desc = N'DENY'))
        THROW 50015, N'MIS login has unexpected server permissions. No resources dropped.', 1;
END

/* Destructive action only after database marker and login preflight both pass. */
IF DB_ID(@db) IS NOT NULL
BEGIN
    SET @sql = N'ALTER DATABASE ' + QUOTENAME(@db) + N' SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE ' + QUOTENAME(@db) + N';';
    EXEC (@sql);
    PRINT N'Dropped MIS database.';
END
GO
IF SUSER_ID(N'$(MIS_LOGIN)') IS NOT NULL
BEGIN
    DROP LOGIN [$(MIS_LOGIN)];
    PRINT N'Dropped MIS login.';
END
GO
