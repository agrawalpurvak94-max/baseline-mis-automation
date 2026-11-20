/* =====================================================================================================================
   DRAFT V3 -- REVIEW ONLY -- NOT EXECUTED -- DESTRUCTIVE (drops the MIS development DATABASE and the MIS n8n login)
   =====================================================================================================================
   Review revision of DRAFT_99 (V2 reviewed line by line; findings in docs/sql/SQL_DRAFT_V2_REVIEW_AND_RECONCILIATION.md).
   THIS SCRIPT HAS NEVER BEEN EXECUTED; syntax and SQL Server semantics are unvalidated ([U] items in the review note).
   Requires its own explicit owner approval, an idle window, and the operator inputs below. Rollback companion of DRAFT_01 (V3).

   Scope   : drops database MedreichMIS_Dev and login mis_n8n_dev ONLY. Never references or touches the Inventory database, any Inventory
             login, any instance setting or the spike login (DRAFT_98 must have been completed first; the script refuses otherwise).
   Changes from V2: (a) NO "SINGLE_USER WITH ROLLBACK IMMEDIATE": that statement force-disconnects every session and rolls back their work.
             The script instead REFUSES to proceed while any other session uses the database, and DROP DATABASE itself fails if the
             database is in use -- fail closed, nothing is killed. (b) The login is removed only if its SID equals the SID recorded at
             creation, in addition to type/permission/ownership/session checks; a name match or the database marker alone is not proof.
             (c) Explicit operator attestations for backup and evidence retention. (d) The database is never the current context of the
             script (no USE), so DROP DATABASE is not blocked by the script's own connection.

   OPERATOR INPUTS (none is a secret)
     MIS_CONFIRM_DROP         must equal  YES-DROP-MedreichMIS_Dev   (YES-DROP- followed by the database name)
     MIS_EXPECTED_LOGIN_SID   the SID of mis_n8n_dev recorded by DRAFT_01 (0x...); NONE is not accepted
     MIS_BACKUP_DECISION      BACKUP-TAKEN  or  SYNTHETIC-ONLY-NO-BACKUP-NEEDED. With the second value the script additionally refuses if any
                              user table outside schema spk contains rows (it cannot verify a backup; the value is an attestation printed to the log)
     MIS_EVIDENCE_RETAINED    must equal YES (the operator confirms that evidence directories and transcripts are preserved; they are never deleted)
     Example (illustrative, not executed):
       sqlcmd -S <server> -E -b -v MIS_CONFIRM_DROP=YES-DROP-MedreichMIS_Dev MIS_EXPECTED_LOGIN_SID=0x... MIS_BACKUP_DECISION=BACKUP-TAKEN MIS_EVIDENCE_RETAINED=YES -i DRAFT_99_..._REVIEW_V3.sql

   PARTIAL-FAILURE RECOVERY
     - If DROP DATABASE succeeds and the login drop then fails (typically an open session), the database is gone and the login remains. Re-run the
       SAME command: the database phase is skipped (database absent), the login phase re-verifies the recorded SID and retries. The database
       marker cannot be used any more, so the recorded SID is the only ownership evidence in that state -- if the SID does not match, STOP.
     - If DROP DATABASE fails (database in use, or any error), nothing was dropped; the script has already stopped. Resolve the cause manually.
     - Unexpected or ambiguous state at any check => the script stops before the first destructive statement.
   ===================================================================================================================== */

:on error exit
:setvar MIS_DB     MedreichMIS_Dev
:setvar MIS_LOGIN  mis_n8n_dev
:setvar MIS_MARKER MedreichMIS

SET NOCOUNT ON;
SET XACT_ABORT ON;
GO

/* ---- Batch 0: ALL preflight checks (read-only). The first destructive statement is in batch 1. ------------------- */
IF ISNULL(IS_SRVROLEMEMBER(N'sysadmin'), 0) <> 1
    THROW 51300, N'Teardown requires an authorised administrator. Nothing changed.', 1;
IF N'$(MIS_DB)' NOT LIKE N'MedreichMIS[_]%' OR N'$(MIS_DB)' IN (N'master', N'model', N'msdb', N'tempdb', N'MedreichInventoryDev')
    THROW 51301, N'Database name guard failed (must be MedreichMIS_*, never a system or Inventory database). Nothing changed.', 1;
IF N'$(MIS_LOGIN)' NOT LIKE N'mis[_]%' OR LOWER(N'$(MIS_LOGIN)') = N'sa'
    THROW 51302, N'Login name guard failed (must be mis_*). Nothing changed.', 1;
IF N'$(MIS_CONFIRM_DROP)' <> N'YES-DROP-$(MIS_DB)'
    THROW 51303, N'Confirmation token missing/incorrect. Nothing changed.', 1;
IF N'$(MIS_EXPECTED_LOGIN_SID)' NOT LIKE N'0x[0-9A-Fa-f][0-9A-Fa-f]%' OR LEN(N'$(MIS_EXPECTED_LOGIN_SID)') NOT BETWEEN 10 AND 200
    THROW 51304, N'MIS_EXPECTED_LOGIN_SID must be the recorded 0x... SID. Nothing changed.', 1;
IF N'$(MIS_BACKUP_DECISION)' NOT IN (N'BACKUP-TAKEN', N'SYNTHETIC-ONLY-NO-BACKUP-NEEDED')
    THROW 51305, N'MIS_BACKUP_DECISION must be BACKUP-TAKEN or SYNTHETIC-ONLY-NO-BACKUP-NEEDED. Nothing changed.', 1;
IF N'$(MIS_EVIDENCE_RETAINED)' <> N'YES'
    THROW 51306, N'MIS_EVIDENCE_RETAINED must be YES (evidence is retained, never deleted). Nothing changed.', 1;
-- the spike login must already be gone (DRAFT_98); this script does not remove it
IF EXISTS (SELECT 1 FROM sys.server_principals WHERE name = N'mis_spike_dev')
    THROW 51307, N'The spike login mis_spike_dev still exists. Run the reviewed DRAFT_98 first. Nothing changed.', 1;
-- login identity (when it exists)
DECLARE @lid int, @lsid varbinary(85);
SELECT @lid = principal_id, @lsid = sid FROM sys.server_principals WHERE name = N'$(MIS_LOGIN)';
IF @lid IS NOT NULL
BEGIN
    IF UPPER(CONVERT(nvarchar(200), @lsid, 1)) <> UPPER(N'$(MIS_EXPECTED_LOGIN_SID)')
        THROW 51310, N'Login SID differs from the recorded SID: this is not the login created by the bootstrap. Nothing changed.', 1;
    IF NOT EXISTS (SELECT 1 FROM sys.server_principals WHERE principal_id = @lid AND type = N'S' AND is_disabled = 0
                   AND ISNULL(default_database_name, N'') = N'$(MIS_DB)' AND ISNULL(credential_id, 0) = 0)
        THROW 51311, N'Login type/state/default database/credential is unexpected. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.server_role_members WHERE member_principal_id = @lid)
        THROW 51312, N'Login is a member of a server role. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.server_permissions WHERE grantee_principal_id = @lid
               AND NOT (class_desc = N'SERVER' AND permission_name = N'CONNECT SQL' AND state_desc = N'GRANT'))
        THROW 51313, N'Login holds server permissions other than a plain CONNECT SQL GRANT. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.server_permissions WHERE class_desc = N'SERVER_PRINCIPAL' AND major_id = @lid)
        THROW 51314, N'Permissions are granted ON this login. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.databases WHERE owner_sid = @lsid)
        THROW 51315, N'The login owns a database (including possibly a non-MIS one). Nothing changed; manual review required.', 1;
    IF EXISTS (SELECT 1 FROM sys.dm_exec_sessions WHERE login_name = N'$(MIS_LOGIN)')
        THROW 51316, N'The MIS login has an active session. Ask the user to disconnect; this script never kills sessions. Nothing changed.', 1;
END
-- database state (when it exists)
DECLARE @db sysname = N'$(MIS_DB)', @val sql_variant, @sql nvarchar(max), @n bigint;
IF DB_ID(@db) IS NOT NULL
BEGIN
    SET @sql = N'SELECT @v = value FROM ' + QUOTENAME(@db) + N'.sys.extended_properties WHERE class = 0 AND name = N''MIS_PROJECT'';';
    EXEC sys.sp_executesql @sql, N'@v sql_variant OUTPUT', @v = @val OUTPUT;
    IF @val IS NULL OR CONVERT(nvarchar(128), @val) <> N'$(MIS_MARKER)'
        THROW 51320, N'Database does not carry the MIS marker. It will NOT be dropped. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.databases WHERE name = @db AND (state_desc <> N'ONLINE' OR user_access_desc <> N'MULTI_USER' OR is_read_only = 1))
        THROW 51321, N'The MIS database is not ONLINE/MULTI_USER/read-write. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.dm_exec_sessions WHERE database_id = DB_ID(@db) AND session_id <> @@SPID)
        THROW 51322, N'Other sessions are using the MIS database. Wait for them to finish or ask the users to disconnect; nothing is killed. Nothing changed.', 1;
    -- the spike schema must already be gone (DRAFT_98)
    SET @sql = N'SELECT @c = COUNT(*) FROM ' + QUOTENAME(@db) + N'.sys.schemas WHERE name = N''spk'';';
    EXEC sys.sp_executesql @sql, N'@c bigint OUTPUT', @c = @n OUTPUT;
    IF @n <> 0 THROW 51323, N'Schema spk still exists. Run the reviewed DRAFT_98 first. Nothing changed.', 1;
    -- a database user named like the login but with a different SID is a foreign object
    SET @sql = N'SELECT @c = COUNT(*) FROM ' + QUOTENAME(@db) + N'.sys.database_principals WHERE name = N''$(MIS_LOGIN)'' AND sid <> CONVERT(varbinary(85), ''$(MIS_EXPECTED_LOGIN_SID)'', 1);';
    EXEC sys.sp_executesql @sql, N'@c bigint OUTPUT', @c = @n OUTPUT;
    IF @n <> 0 THROW 51324, N'A database user with the MIS login name maps to a different SID. Nothing changed.', 1;
    -- content guard for the "no backup needed" attestation
    IF N'$(MIS_BACKUP_DECISION)' = N'SYNTHETIC-ONLY-NO-BACKUP-NEEDED'
    BEGIN
        SET @sql = N'SELECT @c = ISNULL(SUM(ps.row_count), 0) FROM ' + QUOTENAME(@db) + N'.sys.dm_db_partition_stats AS ps '
                 + N'JOIN ' + QUOTENAME(@db) + N'.sys.objects AS o ON o.object_id = ps.object_id '
                 + N'WHERE o.type = N''U'' AND o.is_ms_shipped = 0 AND ps.index_id IN (0, 1) AND SCHEMA_NAME(o.schema_id) <> N''spk'';';
        EXEC sys.sp_executesql @sql, N'@c bigint OUTPUT', @c = @n OUTPUT;
        IF @n <> 0 THROW 51325, N'User tables outside spk contain rows but SYNTHETIC-ONLY-NO-BACKUP-NEEDED was attested. Take and attest a backup (BACKUP-TAKEN) or stop. Nothing changed.', 1;
    END
END
PRINT N'PREFLIGHT PASSED. Attestations: backup decision = $(MIS_BACKUP_DECISION); evidence retained = $(MIS_EVIDENCE_RETAINED).';
GO

/* ---- Batch 1: drop the database (no SINGLE_USER, no forced disconnects; fails if the database is in use) ------------ */
DECLARE @db2 sysname = N'$(MIS_DB)', @sql2 nvarchar(max);
IF DB_ID(@db2) IS NOT NULL
BEGIN
    SET @sql2 = N'DROP DATABASE ' + QUOTENAME(@db2) + N';';
    EXEC (@sql2);
    PRINT N'Dropped MIS database.';
END
ELSE
    PRINT N'MIS database already absent; continuing with the login phase.';
GO

/* ---- Batch 2: drop the login (SID and state re-verified immediately before the drop) -------------------------------- */
DECLARE @lid2 int, @lsid2 varbinary(85);
SELECT @lid2 = principal_id, @lsid2 = sid FROM sys.server_principals WHERE name = N'$(MIS_LOGIN)';
IF @lid2 IS NOT NULL
BEGIN
    IF UPPER(CONVERT(nvarchar(200), @lsid2, 1)) <> UPPER(N'$(MIS_EXPECTED_LOGIN_SID)')
        THROW 51340, N'Login SID differs from the recorded SID. The database is gone; the login remains. Manual review required.', 1;
    IF EXISTS (SELECT 1 FROM sys.server_role_members WHERE member_principal_id = @lid2)
        OR EXISTS (SELECT 1 FROM sys.server_permissions WHERE grantee_principal_id = @lid2 AND NOT (class_desc = N'SERVER' AND permission_name = N'CONNECT SQL' AND state_desc = N'GRANT'))
        OR EXISTS (SELECT 1 FROM sys.databases WHERE owner_sid = @lsid2)
        OR EXISTS (SELECT 1 FROM sys.dm_exec_sessions WHERE login_name = N'$(MIS_LOGIN)')
        THROW 51341, N'Login state changed since the preflight (role/permission/owner/session). The login remains. Manual review required; re-run the same command after resolving.', 1;
    DROP LOGIN [$(MIS_LOGIN)];
    PRINT N'Dropped MIS login.';
END
GO

/* ---- Batch 3: verification (expected values in the check names) ------------------------------------------------------ */
SELECT N'mis_database_expect_0' AS check_item, COUNT(*) AS n FROM sys.databases WHERE name = N'$(MIS_DB)';
SELECT N'mis_login_expect_0' AS check_item, COUNT(*) AS n FROM sys.server_principals WHERE name = N'$(MIS_LOGIN)';
SELECT N'remaining_databases_informational' AS check_item, name, state_desc FROM sys.databases ORDER BY database_id;
GO
