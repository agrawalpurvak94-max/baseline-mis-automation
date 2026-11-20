/* =====================================================================================================================
   REVIEW SCRIPT -- NOT EXECUTED UNTIL THE OWNER CONFIRMS -- creates ONE empty database: MedreichMIS_Dev
   =====================================================================================================================
   Scope   : create the empty database MedreichMIS_Dev on the EXISTING SQL Server container (medreich-sqlserver, endpoint 127.0.0.1,14331),
             set SIMPLE recovery, cap the files (data 1024 MB, log 512 MB), verify the result. NOTHING ELSE.
   Never   : alters MedreichInventoryDev or any other database; changes any server-level configuration; creates logins, users, schemas,
             tables, views, procedures, credentials or workflows; deletes or renames anything; attaches or adopts an existing file;
             cleans up automatically after a failure.
   Status  : drafted 2026-10-22. Syntax and SQL Server semantics are UNVALIDATED here (no SQL parser or instance was available offline). The
             owner-run runner (Invoke-CreateMedreichMisDev.ps1) performs a server-side SET PARSEONLY check of every batch BEFORE anything is
             created; that check changes nothing. This script contains no SQLCMD directives (the runner executes it through System.Data.SqlClient).
   Batches : the runner executes named batches, separated by GO lines, in this order (the name is the marker on the first line of each batch):
               PREFLIGHT  read-only checks that must all pass          (error numbers 52000-52010)
               SNAPSHOT   read-only metadata snapshot (run before and after)
               CREATE     the only batch that changes anything          (error numbers 52020-52029; PRE-CREATION vs PARTIAL messages)
               VERIFY     read-only verification with explicit expected values (error number 52080)
   Constants (documented; every one is also asserted by VERIFY):
               database            MedreichMIS_Dev
               data file           logical MedreichMIS_Dev_data   /var/opt/mssql/data/MedreichMIS_Dev.mdf
                                   SIZE 64MB (8,192 pages), FILEGROWTH 64MB fixed (8,192 pages), MAXSIZE 1024MB = 131,072 pages
               log file            logical MedreichMIS_Dev_log    /var/opt/mssql/data/MedreichMIS_Dev_log.ldf
                                   SIZE 32MB (4,096 pages), FILEGROWTH 32MB fixed (4,096 pages), MAXSIZE 512MB = 65,536 pages
               recovery model      SIMPLE (decision Q-026; SIMPLE is NOT a backup, retention or recovery strategy)
             sys.master_files.size / max_size / growth are counted in 8-KB pages (1 MB = 128 pages). The initial sizes exceed the model database's
             files; the 64 MB / 32 MB growth steps are modest and fixed (not percent). The caps stop growth of the MIS files; they do not create a
             disk quota and they do not limit memory.
   Failure : a failure before the CREATE DATABASE statement is reported as PRE-CREATION FAILURE (nothing was created). A failure during or after it
             is reported as PARTIAL / POST-CREATION and the database (and any files) are LEFT IN PLACE for the owner to inspect: this script never
             drops, detaches, renames or deletes.
   ===================================================================================================================== */

-- @BATCH: PREFLIGHT
SET NOCOUNT ON;
IF DB_NAME() <> N'master'
    THROW 52000, N'PRE-CREATION FAILURE: the script must run in master. Nothing was created.', 1;
IF ISNULL(IS_SRVROLEMEMBER(N'sysadmin'), 0) <> 1
    THROW 52001, N'PRE-CREATION FAILURE: the caller is not sysadmin. Nothing was created.', 1;
IF EXISTS (SELECT 1 FROM sys.databases WHERE LOWER(name) = N'medreichmis_dev')
    THROW 52002, N'PRE-CREATION FAILURE: a database named MedreichMIS_Dev already exists. Nothing was created, adopted or changed.', 1;
IF NOT EXISTS (SELECT 1 FROM sys.databases WHERE name = N'MedreichInventoryDev' AND state_desc = N'ONLINE' AND recovery_model_desc = N'FULL')
    THROW 52003, N'PRE-CREATION FAILURE: MedreichInventoryDev is not ONLINE with FULL recovery, so this may not be the intended instance. Nothing was created.', 1;
DECLARE @dd nvarchar(512) = CONVERT(nvarchar(512), SERVERPROPERTY(N'InstanceDefaultDataPath'));
DECLARE @ld nvarchar(512) = CONVERT(nvarchar(512), SERVERPROPERTY(N'InstanceDefaultLogPath'));
IF ISNULL(@dd, N'') <> N'/var/opt/mssql/data/' OR ISNULL(@ld, N'') <> N'/var/opt/mssql/data/'
    THROW 52004, N'PRE-CREATION FAILURE: the default data/log directory is not /var/opt/mssql/data/. Nothing was created.', 1;
IF EXISTS (SELECT 1 FROM sys.master_files AS mf WHERE mf.database_id = DB_ID(N'MedreichInventoryDev') AND mf.physical_name NOT LIKE N'/var/opt/mssql/%')
    THROW 52005, N'PRE-CREATION FAILURE: MedreichInventoryDev has files outside /var/opt/mssql/ (unexpected layout). Nothing was created.', 1;
IF EXISTS (SELECT 1 FROM sys.master_files WHERE LOWER(physical_name) IN (N'/var/opt/mssql/data/medreichmis_dev.mdf', N'/var/opt/mssql/data/medreichmis_dev_log.ldf'))
    THROW 52006, N'PRE-CREATION FAILURE: a registered database file already uses a target path. Nothing was created.', 1;
DECLARE @n int = -1;
BEGIN TRY
    SELECT @n = COUNT(*) FROM sys.dm_os_enumerate_filesystem(N'/var/opt/mssql/data', N'*')
    WHERE LOWER(file_or_directory_name) LIKE N'medreichmis[_]dev%';
END TRY
BEGIN CATCH
    THROW 52007, N'PRE-CREATION FAILURE: the data directory could not be enumerated, so a file-path collision cannot be ruled out. Nothing was created. The owner must decide how to verify.', 1;
END CATCH
IF @n <> 0
    THROW 52008, N'PRE-CREATION FAILURE: a file whose name starts with MedreichMIS_Dev exists in /var/opt/mssql/data. It is NOT overwritten, attached, renamed, deleted or adopted. Nothing was created.', 1;
IF NOT EXISTS (SELECT 1 FROM sys.configurations WHERE name = N'max server memory (MB)' AND CONVERT(bigint, value_in_use) = 2560)
    THROW 52009, N'PRE-CREATION FAILURE: effective max server memory (MB) is not 2560. Nothing was created.', 1;
DECLARE @free bigint = (SELECT TOP (1) vs.available_bytes FROM sys.master_files AS mf
                        CROSS APPLY sys.dm_os_volume_stats(mf.database_id, mf.file_id) AS vs
                        WHERE mf.database_id = DB_ID(N'MedreichInventoryDev') AND mf.type = 0);
IF @free IS NULL OR @free < 4294967296
    THROW 52010, N'PRE-CREATION FAILURE: less than 4 GiB is available on the data volume (or it could not be read). Nothing was created.', 1;
SELECT N'IDENTITY' AS item, @@SERVERNAME AS server_name, CONVERT(nvarchar(128), SERVERPROPERTY(N'MachineName')) AS machine_name,
       CONVERT(nvarchar(128), SERVERPROPERTY(N'ProductVersion')) AS product_version, CONVERT(nvarchar(128), SERVERPROPERTY(N'ProductLevel')) AS product_level,
       CONVERT(nvarchar(128), SERVERPROPERTY(N'Edition')) AS edition, @dd AS default_data_path, @ld AS default_log_path, SUSER_SNAME() AS caller, SYSUTCDATETIME() AS checked_utc;
SELECT N'INVENTORY_FILES' AS item, mf.name AS logical_name, mf.physical_name, mf.type_desc, mf.size AS size_pages, mf.max_size AS max_size_pages, mf.growth AS growth_raw, mf.is_percent_growth
FROM sys.master_files AS mf WHERE mf.database_id = DB_ID(N'MedreichInventoryDev') ORDER BY mf.file_id;
SELECT N'DATA_VOLUME' AS item, @free AS available_bytes_before, CONVERT(bigint, 4294967296) AS required_bytes;
SELECT N'MEMORY' AS item, CONVERT(bigint, value) AS configured_mb, CONVERT(bigint, value_in_use) AS in_use_mb FROM sys.configurations WHERE name IN (N'max server memory (MB)', N'min server memory (MB)');
SELECT N'PREFLIGHT_OK' AS item, N'all PREFLIGHT conditions held' AS detail;
GO

-- @BATCH: SNAPSHOT
SET NOCOUNT ON;
SELECT N'DATABASES' AS item, d.name, d.database_id, d.state_desc, d.recovery_model_desc, d.compatibility_level, d.collation_name, d.is_read_only, d.user_access_desc,
       d.is_trustworthy_on, d.is_db_chaining_on, SUSER_SNAME(d.owner_sid) AS owner_name, d.create_date
FROM sys.databases AS d ORDER BY d.name;
SELECT N'FILES' AS item, DB_NAME(mf.database_id) AS database_name, mf.name AS logical_name, mf.physical_name, mf.type_desc, mf.size AS size_pages, mf.max_size AS max_size_pages,
       mf.growth AS growth_raw, mf.is_percent_growth, mf.state_desc
FROM sys.master_files AS mf ORDER BY DB_NAME(mf.database_id), mf.file_id;
SELECT N'CONFIG' AS item, c.name, CONVERT(bigint, c.value) AS configured_value, CONVERT(bigint, c.value_in_use) AS value_in_use FROM sys.configurations AS c ORDER BY c.name;
SELECT N'LOGINS' AS item, p.name, p.type_desc, p.is_disabled, p.create_date FROM sys.server_principals AS p ORDER BY p.name;
SELECT N'IDENTITY' AS item, @@SERVERNAME AS server_name, CONVERT(nvarchar(128), SERVERPROPERTY(N'MachineName')) AS machine_name,
       CONVERT(nvarchar(128), SERVERPROPERTY(N'ProductVersion')) AS product_version, SYSUTCDATETIME() AS captured_utc;
GO

-- @BATCH: CREATE
SET NOCOUNT ON;
DECLARE @phase nvarchar(40) = N'PRE_CREATE';
BEGIN TRY
    -- re-assert the essential preconditions immediately before the only changing statement
    IF DB_NAME() <> N'master'
        THROW 52020, N'The script must run in master.', 1;
    IF EXISTS (SELECT 1 FROM sys.databases WHERE LOWER(name) = N'medreichmis_dev')
        THROW 52021, N'MedreichMIS_Dev already exists.', 1;
    IF EXISTS (SELECT 1 FROM sys.master_files WHERE LOWER(physical_name) IN (N'/var/opt/mssql/data/medreichmis_dev.mdf', N'/var/opt/mssql/data/medreichmis_dev_log.ldf'))
        THROW 52022, N'A registered database file already uses a target path.', 1;
    SET @phase = N'CREATE_DATABASE';
    CREATE DATABASE [MedreichMIS_Dev]
    ON PRIMARY
    (
        NAME = N'MedreichMIS_Dev_data',
        FILENAME = N'/var/opt/mssql/data/MedreichMIS_Dev.mdf',
        SIZE = 64MB,
        MAXSIZE = 1024MB,
        FILEGROWTH = 64MB
    )
    LOG ON
    (
        NAME = N'MedreichMIS_Dev_log',
        FILENAME = N'/var/opt/mssql/data/MedreichMIS_Dev_log.ldf',
        SIZE = 32MB,
        MAXSIZE = 512MB,
        FILEGROWTH = 32MB
    );
    SET @phase = N'SET_RECOVERY_SIMPLE';
    ALTER DATABASE [MedreichMIS_Dev] SET RECOVERY SIMPLE;
    SET @phase = N'DONE';
    PRINT N'CREATE batch completed. This is NOT a verification: the VERIFY batch decides.';
END TRY
BEGIN CATCH
    DECLARE @msg nvarchar(2000) = ERROR_MESSAGE();
    DECLARE @num int = ERROR_NUMBER();
    IF @phase = N'PRE_CREATE'
    BEGIN
        PRINT N'PRE-CREATION FAILURE (error ' + CONVERT(nvarchar(20), @num) + N'): ' + @msg + N' CREATE DATABASE was not attempted; nothing was created.';
    END
    ELSE IF @phase = N'CREATE_DATABASE'
    BEGIN
        PRINT N'FAILURE DURING CREATE DATABASE (error ' + CONVERT(nvarchar(20), @num) + N'): ' + @msg + N' The database and its files MAY exist in a partial state. NOTHING was deleted or cleaned up. The owner must inspect sys.databases, sys.master_files and /var/opt/mssql/data.';
    END
    ELSE
    BEGIN
        PRINT N'PARTIAL POST-CREATION FAILURE at step ' + @phase + N' (error ' + CONVERT(nvarchar(20), @num) + N'): ' + @msg + N' The database EXISTS. NOTHING was deleted or cleaned up. Do not re-run this script; the owner reviews the database.';
    END;
    THROW;
END CATCH
GO

-- @BATCH: VERIFY
SET NOCOUNT ON;
DECLARE @dbid int = DB_ID(N'MedreichMIS_Dev');
DECLARE @state nvarchar(60), @rec nvarchar(60), @ro bit, @acc nvarchar(60), @tw bit, @ch bit, @owner nvarchar(256);
SELECT @state = d.state_desc, @rec = d.recovery_model_desc, @ro = d.is_read_only, @acc = d.user_access_desc, @tw = d.is_trustworthy_on, @ch = d.is_db_chaining_on, @owner = SUSER_SNAME(d.owner_sid)
FROM sys.databases AS d WHERE d.name = N'MedreichMIS_Dev';
DECLARE @nfiles int = (SELECT COUNT(*) FROM sys.master_files WHERE database_id = @dbid);
DECLARE @ndata int = (SELECT COUNT(*) FROM sys.master_files WHERE database_id = @dbid AND type = 0);
DECLARE @nlog int = (SELECT COUNT(*) FROM sys.master_files WHERE database_id = @dbid AND type = 1);
DECLARE @dn nvarchar(260), @dp nvarchar(260), @dmax int, @dsize int, @dgrow int, @dpct bit;
SELECT @dn = name, @dp = physical_name, @dmax = max_size, @dsize = size, @dgrow = growth, @dpct = is_percent_growth FROM sys.master_files WHERE database_id = @dbid AND type = 0;
DECLARE @ln nvarchar(260), @lp nvarchar(260), @lmax int, @lsize int, @lgrow int, @lpct bit;
SELECT @ln = name, @lp = physical_name, @lmax = max_size, @lsize = size, @lgrow = growth, @lpct = is_percent_growth FROM sys.master_files WHERE database_id = @dbid AND type = 1;
DECLARE @uo int = -1, @up int = -1, @sql nvarchar(max);
IF @dbid IS NOT NULL
BEGIN
    BEGIN TRY
        SET @sql = N'SELECT @c = COUNT(*) FROM [MedreichMIS_Dev].sys.objects WHERE is_ms_shipped = 0;';
        EXEC sys.sp_executesql @sql, N'@c int OUTPUT', @c = @uo OUTPUT;
        SET @sql = N'SELECT @c = COUNT(*) FROM [MedreichMIS_Dev].sys.database_principals WHERE is_fixed_role = 0 AND name NOT IN (N''dbo'', N''guest'', N''INFORMATION_SCHEMA'', N''sys'', N''public'');';
        EXEC sys.sp_executesql @sql, N'@c int OUTPUT', @c = @up OUTPUT;
    END TRY
    BEGIN CATCH
        SET @uo = -1; SET @up = -1;
    END CATCH
END
DECLARE @r TABLE (check_id nvarchar(40) NOT NULL, expected nvarchar(300) NULL, actual nvarchar(300) NULL, ok bit NOT NULL);
INSERT INTO @r (check_id, expected, actual, ok) VALUES
    (N'V01_database_exists',        N'1',                  CONVERT(nvarchar(300), CASE WHEN @dbid IS NULL THEN 0 ELSE 1 END), CASE WHEN @dbid IS NULL THEN 0 ELSE 1 END),
    (N'V02_state_online',           N'ONLINE',             @state, CASE WHEN @state = N'ONLINE' THEN 1 ELSE 0 END),
    (N'V03_recovery_simple',        N'SIMPLE',             @rec,   CASE WHEN @rec = N'SIMPLE' THEN 1 ELSE 0 END),
    (N'V04_total_files',            N'2',                  CONVERT(nvarchar(300), @nfiles), CASE WHEN @nfiles = 2 THEN 1 ELSE 0 END),
    (N'V05_data_files',             N'1',                  CONVERT(nvarchar(300), @ndata),  CASE WHEN @ndata = 1 THEN 1 ELSE 0 END),
    (N'V06_log_files',              N'1',                  CONVERT(nvarchar(300), @nlog),   CASE WHEN @nlog = 1 THEN 1 ELSE 0 END),
    (N'V07_data_logical_name',      N'MedreichMIS_Dev_data', @dn,  CASE WHEN @dn = N'MedreichMIS_Dev_data' THEN 1 ELSE 0 END),
    (N'V08_data_physical_path',     N'/var/opt/mssql/data/MedreichMIS_Dev.mdf', @dp, CASE WHEN @dp = N'/var/opt/mssql/data/MedreichMIS_Dev.mdf' THEN 1 ELSE 0 END),
    (N'V09_data_max_size_pages',    N'131072',             CONVERT(nvarchar(300), @dmax),  CASE WHEN @dmax = 131072 THEN 1 ELSE 0 END),
    (N'V10_data_size_pages',        N'8192 and <= max',    CONVERT(nvarchar(300), @dsize), CASE WHEN @dsize = 8192 AND @dsize <= @dmax THEN 1 ELSE 0 END),
    (N'V11_data_growth_pages_fixed', N'8192 fixed',        CONVERT(nvarchar(300), @dgrow) + N' pct=' + CONVERT(nvarchar(10), @dpct), CASE WHEN @dgrow = 8192 AND @dpct = 0 THEN 1 ELSE 0 END),
    (N'V12_log_logical_name',       N'MedreichMIS_Dev_log', @ln,   CASE WHEN @ln = N'MedreichMIS_Dev_log' THEN 1 ELSE 0 END),
    (N'V13_log_physical_path',      N'/var/opt/mssql/data/MedreichMIS_Dev_log.ldf', @lp, CASE WHEN @lp = N'/var/opt/mssql/data/MedreichMIS_Dev_log.ldf' THEN 1 ELSE 0 END),
    (N'V14_log_max_size_pages',     N'65536',              CONVERT(nvarchar(300), @lmax),  CASE WHEN @lmax = 65536 THEN 1 ELSE 0 END),
    (N'V15_log_size_pages',         N'4096 and <= max',    CONVERT(nvarchar(300), @lsize), CASE WHEN @lsize = 4096 AND @lsize <= @lmax THEN 1 ELSE 0 END),
    (N'V16_log_growth_pages_fixed', N'4096 fixed',         CONVERT(nvarchar(300), @lgrow) + N' pct=' + CONVERT(nvarchar(10), @lpct), CASE WHEN @lgrow = 4096 AND @lpct = 0 THEN 1 ELSE 0 END),
    (N'V17_read_write_multi_user',  N'0 / MULTI_USER',     CONVERT(nvarchar(300), @ro) + N' / ' + ISNULL(@acc, N'NULL'), CASE WHEN @ro = 0 AND @acc = N'MULTI_USER' THEN 1 ELSE 0 END),
    (N'V18_trustworthy_and_chaining_off', N'0 / 0',        CONVERT(nvarchar(300), @tw) + N' / ' + CONVERT(nvarchar(300), @ch), CASE WHEN @tw = 0 AND @ch = 0 THEN 1 ELSE 0 END),
    (N'V19_no_user_objects',        N'0',                  CONVERT(nvarchar(300), @uo), CASE WHEN @uo = 0 THEN 1 ELSE 0 END),
    (N'V20_no_added_database_principals', N'0',            CONVERT(nvarchar(300), @up), CASE WHEN @up = 0 THEN 1 ELSE 0 END);
SELECT N'VERIFY' AS item, check_id, expected, actual, ok FROM @r ORDER BY check_id;
SELECT N'VERIFY_INFO' AS item, @owner AS database_owner, @dbid AS database_id;
IF EXISTS (SELECT 1 FROM @r WHERE ok = 0)
    THROW 52080, N'POST-CREATION VERIFICATION FAILED: at least one check did not match its expected value (see the VERIFY result set). The database, if it exists, is left in place.', 1;
GO
