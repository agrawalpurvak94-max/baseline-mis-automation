/* =====================================================================================================================
   DRAFT -- REVIEW ONLY -- NOT EXECUTED -- DESTRUCTIVE (drops the MIS development database and login)
   Rollback companion of DRAFT_01_bootstrap_medreichmis_dev.sql. Requires its own explicit owner approval, a verified backup
   decision, and the confirmation variable below. It only ever touches objects that carry the MIS ownership marker.
   Run (illustrative): sqlcmd -S <server> -E -b -v MIS_CONFIRM_DROP=YES-DROP-MedreichMIS_Dev -i DRAFT_99_teardown_medreichmis_dev.sql
   ===================================================================================================================== */
:on error exit
:setvar MIS_DB     MedreichMIS_Dev
:setvar MIS_LOGIN  mis_n8n_dev
:setvar MIS_MARKER MedreichMIS
SET NOCOUNT ON;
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
    SET @sql = N'ALTER DATABASE ' + QUOTENAME(@db) + N' SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE ' + QUOTENAME(@db) + N';';
    EXEC (@sql);
    PRINT N'Dropped MIS database.';
END
GO
IF SUSER_ID(N'$(MIS_LOGIN)') IS NOT NULL
BEGIN
    IF EXISTS (SELECT 1 FROM sys.server_role_members m JOIN sys.server_principals p ON p.principal_id = m.member_principal_id WHERE p.name = N'$(MIS_LOGIN)')
        THROW 50013, N'Login is in a server role; it is not the MIS login created by the bootstrap. Not dropped.', 1;
    DROP LOGIN [$(MIS_LOGIN)];
    PRINT N'Dropped MIS login.';
END
GO
