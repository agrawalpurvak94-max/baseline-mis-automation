/* =====================================================================================================================
   DRAFT V3 -- REVIEW ONLY -- NOT EXECUTED -- DO NOT RUN WITHOUT OWNER APPROVAL (Gate 1 stays NO-GO; Q-011 / Q-012 / Q-022)
   =====================================================================================================================
   Review revision of DRAFT_02 (V2 reviewed line by line; findings in docs/sql/SQL_DRAFT_V2_REVIEW_AND_RECONCILIATION.md).
   THIS SCRIPT HAS NEVER BEEN EXECUTED; its syntax and SQL Server semantics are unvalidated ([U] items in the review note).

   Purpose : creates ONE restricted login mis_spike_dev (Q-022) that may create/alter/drop objects ONLY inside schema spk of the MIS-owned
             database, for the synthetic Spike 1 prototypes. Prerequisite: DRAFT_01 (V3 or an equivalent reviewed state) was run by the owner.

   DESIGN CHANGES FROM V2 (each is an owner-review item)
     D1  Schema spk is owned by a LOGIN-LESS database user (mis_spk_owner), not by dbo. Reason: ownership chaining. If spk were dbo-owned,
         a procedure created by the spike user in spk that reads an object in another dbo-owned schema would bypass the permission check
         on that object, defeating the confinement. With a different owner the chain is broken at the schema boundary.
     D2  The spike role receives an EXPLICIT list on schema spk (ALTER, SELECT, INSERT, UPDATE, DELETE, EXECUTE, REFERENCES) instead of
         CONTROL, so it cannot grant rights on spk to other principals. The four database-level CREATE grants are kept.
     D3  Existing role/user/owner-user/schema objects are adopted only if every property below matches; any mismatch aborts with a specific
         error number (51100-51199). Login ownership is established by a recorded SID, not by its name.
     D4  After creation the script asserts EFFECTIVE permissions of the new login by impersonation (read-only) and aborts on any deviation.

   OPERATOR INPUTS
     1. Environment variable MIS_SPIKE_PASSWORD -- the only secret. It is referenced exactly once in this file, in the CREATE LOGIN batch
        (sqlcmd expands scripting/environment variables even inside comments, so it is never written in expandable form elsewhere).
        Same constraints as DRAFT_01: 24-64 characters from [A-Za-z0-9] only with upper, lower and digit; never on a command line.
     2. sqlcmd variable MIS_EXPECTED_SPIKE_LOGIN_SID: NONE on the first run, otherwise the SID recorded by the first run.
        Example (illustrative, not executed): sqlcmd -S <server> -E -b -v MIS_EXPECTED_SPIKE_LOGIN_SID=NONE -i DRAFT_02_..._REVIEW_V3.sql

   ASSUMPTIONS: A1-A3 of DRAFT_01 apply (sysadmin operator, SQL authentication already enabled and never changed here, names owned by nobody
     else). A9 The spike principal is temporary and is removed by DRAFT_98 (V3). A10 Spike objects must not be SCHEMABINDING, must not use
     foreign keys to or from other schemas, and must not create types, sequences, synonyms or XML schema collections (DRAFT_98 fails closed).
     A11 No right on dbo/ref/run/stg/calc/ctl/out/mis, no db_owner, no server role, no server permission.

   PARTIAL-FAILURE RECOVERY (manual): re-run is idempotent only if every pre-existing object matches the expected shape; otherwise it aborts.
     If the login was created but a later step failed, re-run with MIS_EXPECTED_SPIKE_LOGIN_SID set to the SID printed in batch 3.
   ===================================================================================================================== */

:on error exit
:setvar MIS_DB          MedreichMIS_Dev
:setvar MIS_SPIKE_LOGIN mis_spike_dev
:setvar MIS_SPIKE_ROLE  mis_spike_role
:setvar MIS_SPIKE_OWNER mis_spk_owner
:setvar MIS_MARKER      MedreichMIS

SET NOCOUNT ON;
SET XACT_ABORT ON;
GO

/* ---- Batch 0: server-level preflight (read-only) ------------------------------------------------------------------ */
IF ISNULL(IS_SRVROLEMEMBER(N'sysadmin'), 0) <> 1
    THROW 51100, N'Must be run by an authorised administrator (sysadmin). Nothing was changed.', 1;
IF N'$(MIS_DB)' NOT LIKE N'MedreichMIS[_]%' OR N'$(MIS_DB)' IN (N'master', N'model', N'msdb', N'tempdb', N'MedreichInventoryDev')
    THROW 51101, N'Database name guard failed. Nothing was changed.', 1;
IF N'$(MIS_SPIKE_LOGIN)' NOT LIKE N'mis[_]%' OR LOWER(N'$(MIS_SPIKE_LOGIN)') = N'sa'
    THROW 51102, N'Login name guard failed (must be mis_*). Nothing was changed.', 1;
IF ISNULL(CONVERT(int, SERVERPROPERTY(N'IsIntegratedSecurityOnly')), 1) = 1
    THROW 51103, N'SQL authentication is not available. This script never changes authentication mode (Q-020). Nothing was changed.', 1;
IF N'$(MIS_EXPECTED_SPIKE_LOGIN_SID)' <> N'NONE'
   AND (N'$(MIS_EXPECTED_SPIKE_LOGIN_SID)' NOT LIKE N'0x[0-9A-Fa-f][0-9A-Fa-f]%' OR LEN(N'$(MIS_EXPECTED_SPIKE_LOGIN_SID)') NOT BETWEEN 10 AND 200)
    THROW 51104, N'MIS_EXPECTED_SPIKE_LOGIN_SID must be NONE (first run) or a recorded 0x... SID. Nothing was changed.', 1;
DECLARE @lsid varbinary(85) = (SELECT sid FROM sys.server_principals WHERE name = N'$(MIS_SPIKE_LOGIN)');
IF @lsid IS NULL AND N'$(MIS_EXPECTED_SPIKE_LOGIN_SID)' <> N'NONE'
    THROW 51105, N'A recorded SID was supplied but the login does not exist. Stop for manual review.', 1;
IF @lsid IS NOT NULL AND N'$(MIS_EXPECTED_SPIKE_LOGIN_SID)' = N'NONE'
    THROW 51106, N'The spike login already exists but no recorded SID was supplied: it is NOT adopted.', 1;
IF @lsid IS NOT NULL AND UPPER(CONVERT(nvarchar(200), @lsid, 1)) <> UPPER(N'$(MIS_EXPECTED_SPIKE_LOGIN_SID)')
    THROW 51107, N'The existing spike login SID differs from the recorded SID. Not adopted.', 1;
DECLARE @val sql_variant, @sql nvarchar(max);
IF DB_ID(N'$(MIS_DB)') IS NULL
    THROW 51108, N'MIS database does not exist (run the reviewed bootstrap first). Nothing was changed.', 1;
SET @sql = N'SELECT @v = value FROM ' + QUOTENAME(N'$(MIS_DB)') + N'.sys.extended_properties WHERE class = 0 AND name = N''MIS_PROJECT'';';
EXEC sys.sp_executesql @sql, N'@v sql_variant OUTPUT', @v = @val OUTPUT;
IF @val IS NULL OR CONVERT(nvarchar(128), @val) <> N'$(MIS_MARKER)'
    THROW 51109, N'Database does not carry the MIS marker. Nothing was changed.', 1;
IF EXISTS (SELECT 1 FROM sys.databases WHERE name = N'$(MIS_DB)'
           AND (state_desc <> N'ONLINE' OR user_access_desc <> N'MULTI_USER' OR is_read_only = 1 OR is_trustworthy_on = 1 OR is_db_chaining_on = 1))
    THROW 51110, N'The MIS database is not ONLINE/MULTI_USER/read-write, or TRUSTWORTHY/DB_CHAINING is ON. Nothing was changed.', 1;
GO

/* ---- Batch 1: CREATE LOGIN alone (the only batch that carries the password) --------------------------------------- */
IF NOT EXISTS (SELECT 1 FROM sys.server_principals WHERE name = N'$(MIS_SPIKE_LOGIN)')
    CREATE LOGIN [$(MIS_SPIKE_LOGIN)] WITH PASSWORD = N'$(MIS_SPIKE_PASSWORD)', DEFAULT_DATABASE = [$(MIS_DB)], CHECK_POLICY = ON, CHECK_EXPIRATION = ON;
GO

/* ---- Batch 2: validate the login (new or pre-existing) and print the identity to RECORD ---------------------------- */
DECLARE @lid int, @lsid2 varbinary(85);
SELECT @lid = principal_id, @lsid2 = sid FROM sys.server_principals WHERE name = N'$(MIS_SPIKE_LOGIN)';
IF @lid IS NULL THROW 51120, N'The spike login does not exist after the create step. Stop for manual review.', 1;
IF N'$(MIS_EXPECTED_SPIKE_LOGIN_SID)' <> N'NONE' AND UPPER(CONVERT(nvarchar(200), @lsid2, 1)) <> UPPER(N'$(MIS_EXPECTED_SPIKE_LOGIN_SID)')
    THROW 51121, N'Spike login SID differs from the recorded SID. Not adopted.', 1;
IF NOT EXISTS (SELECT 1 FROM sys.server_principals WHERE principal_id = @lid AND type = N'S' AND is_disabled = 0
               AND ISNULL(default_database_name, N'') = N'$(MIS_DB)' AND ISNULL(credential_id, 0) = 0)
    THROW 51122, N'Spike login is not an enabled SQL login with the expected default database and no mapped credential. Not adopted.', 1;
IF NOT EXISTS (SELECT 1 FROM sys.sql_logins WHERE principal_id = @lid AND is_policy_checked = 1 AND is_expiration_checked = 1)
    THROW 51123, N'Spike login does not have CHECK_POLICY and CHECK_EXPIRATION ON. Not adopted.', 1;
IF EXISTS (SELECT 1 FROM sys.server_role_members WHERE member_principal_id = @lid)
    THROW 51124, N'Spike login is a member of a server role. Not adopted.', 1;
IF EXISTS (SELECT 1 FROM sys.server_permissions WHERE grantee_principal_id = @lid
           AND NOT (class_desc = N'SERVER' AND permission_name = N'CONNECT SQL' AND state_desc = N'GRANT'))
    THROW 51125, N'Spike login holds server permissions other than a plain CONNECT SQL GRANT (including DENY or GRANT OPTION). Not adopted.', 1;
IF EXISTS (SELECT 1 FROM sys.server_permissions WHERE class_desc = N'SERVER_PRINCIPAL' AND major_id = @lid)
    THROW 51126, N'Permissions are granted ON this login to other principals. Not adopted.', 1;
IF EXISTS (SELECT 1 FROM sys.databases WHERE owner_sid = @lsid2)
    THROW 51127, N'Spike login owns a database. Not adopted.', 1;
SELECT N'RECORD_FOR_TEARDOWN' AS check_item, name AS login_name, CONVERT(nvarchar(200), sid, 1) AS login_sid_hex, create_date AS login_create_date_server_time
FROM sys.server_principals WHERE principal_id = @lid;
GO

/* ---- Batch 3: inside the MIS database -- marker and preflight of every pre-existing object ------------------------- */
USE [$(MIS_DB)];
GO
IF NOT EXISTS (SELECT 1 FROM sys.extended_properties WHERE class = 0 AND name = N'MIS_PROJECT' AND CONVERT(nvarchar(128), value) = N'$(MIS_MARKER)')
    THROW 51130, N'Target database does not carry the MIS marker. Aborting without database-level changes.', 1;
IF EXISTS (SELECT 1 FROM sys.triggers WHERE parent_class = 0)
    THROW 51131, N'Database-level DDL triggers exist. Stop for manual review.', 1;
IF EXISTS (SELECT 1 FROM sys.database_permissions AS p
           WHERE p.class IN (0, 3) AND p.permission_name <> N'CONNECT'
             AND p.grantee_principal_id NOT IN (ISNULL(DATABASE_PRINCIPAL_ID(N'dbo'), -1), ISNULL(DATABASE_PRINCIPAL_ID(N'mis_exec_role'), -1), ISNULL(DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_ROLE)'), -1)))
    THROW 51132, N'Explicit permissions exist for a principal that is not part of the MIS design. Stop for manual review.', 1;
-- login-less schema owner
IF DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_OWNER)') IS NOT NULL
BEGIN
    DECLARE @oid int = DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_OWNER)');
    IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE principal_id = @oid AND type = N'S' AND authentication_type_desc = N'NONE')
        THROW 51133, N'Existing spike owner principal is not a login-less SQL user. Not adopted.', 1;
    IF EXISTS (SELECT 1 FROM sys.database_role_members WHERE member_principal_id = @oid)
        THROW 51134, N'Existing spike owner user belongs to a database role. Not adopted.', 1;
    IF EXISTS (SELECT 1 FROM sys.database_permissions WHERE grantee_principal_id = @oid AND NOT (class = 0 AND permission_name = N'CONNECT' AND state_desc = N'GRANT'))
        THROW 51135, N'Existing spike owner user has direct permissions or DENYs. Not adopted.', 1;
    IF EXISTS (SELECT 1 FROM sys.schemas WHERE principal_id = @oid AND name <> N'spk') OR EXISTS (SELECT 1 FROM sys.database_principals WHERE owning_principal_id = @oid)
        THROW 51136, N'Existing spike owner user owns something other than schema spk. Not adopted.', 1;
END
-- schema spk
IF SCHEMA_ID(N'spk') IS NOT NULL
BEGIN
    IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = N'spk' AND principal_id = ISNULL(DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_OWNER)'), -1))
        THROW 51137, N'Existing schema spk is not owned by the spike owner user. Not adopted.', 1;
    IF EXISTS (SELECT 1 FROM sys.database_permissions WHERE class = 3 AND major_id = SCHEMA_ID(N'spk')
               AND grantee_principal_id <> ISNULL(DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_ROLE)'), -1))
        THROW 51138, N'Schema spk carries permissions for a principal other than the spike role. Not adopted.', 1;
END
-- role
IF DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_ROLE)') IS NOT NULL
BEGIN
    DECLARE @rid int = DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_ROLE)');
    IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE principal_id = @rid AND type = N'R' AND is_fixed_role = 0 AND owning_principal_id = ISNULL(DATABASE_PRINCIPAL_ID(N'dbo'), -1))
        THROW 51139, N'Existing spike role is not a dbo-owned user-defined database role. Not adopted.', 1;
    IF EXISTS (SELECT 1 FROM sys.database_permissions WHERE grantee_principal_id = @rid
               AND NOT ( (class = 0 AND state_desc = N'GRANT' AND permission_name IN (N'CREATE TABLE', N'CREATE VIEW', N'CREATE PROCEDURE', N'CREATE FUNCTION'))
                      OR (class = 3 AND major_id = SCHEMA_ID(N'spk') AND state_desc = N'GRANT'
                          AND permission_name IN (N'ALTER', N'SELECT', N'INSERT', N'UPDATE', N'DELETE', N'EXECUTE', N'REFERENCES')) ))
        THROW 51140, N'Existing spike role has permissions or DENYs outside the expected set (CONTROL on spk is NOT accepted). Not adopted.', 1;
    IF EXISTS (SELECT 1 FROM sys.database_role_members WHERE role_principal_id = @rid AND member_principal_id <> ISNULL(DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_LOGIN)'), -1))
        THROW 51141, N'Existing spike role has members other than the spike user. Not adopted.', 1;
    IF EXISTS (SELECT 1 FROM sys.database_role_members WHERE member_principal_id = @rid)
        THROW 51142, N'Existing spike role is a member of another role (privilege inheritance). Not adopted.', 1;
END
-- spike user
IF DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_LOGIN)') IS NOT NULL
BEGIN
    DECLARE @uid int = DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_LOGIN)');
    IF NOT EXISTS (SELECT 1 FROM sys.database_principals AS dpr JOIN sys.server_principals AS sp ON sp.sid = dpr.sid
                   WHERE dpr.principal_id = @uid AND dpr.type = N'S' AND dpr.authentication_type_desc = N'INSTANCE'
                     AND sp.name = N'$(MIS_SPIKE_LOGIN)' AND ISNULL(dpr.default_schema_name, N'') = N'spk')
        THROW 51143, N'Existing database user is not the SQL user mapped (by SID) to the spike login with default schema spk. Not adopted.', 1;
    IF EXISTS (SELECT 1 FROM sys.database_role_members WHERE member_principal_id = @uid AND role_principal_id <> ISNULL(DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_ROLE)'), -1))
        THROW 51144, N'Existing spike user belongs to a role other than the spike role. Not adopted.', 1;
    IF EXISTS (SELECT 1 FROM sys.database_permissions WHERE grantee_principal_id = @uid AND NOT (class = 0 AND permission_name = N'CONNECT' AND state_desc = N'GRANT'))
        THROW 51145, N'Existing spike user has direct permissions or DENYs. Not adopted.', 1;
    IF EXISTS (SELECT 1 FROM sys.schemas WHERE principal_id = @uid) OR EXISTS (SELECT 1 FROM sys.database_principals WHERE owning_principal_id = @uid)
        THROW 51146, N'Existing spike user owns a schema or role. Not adopted.', 1;
END
GO

/* ---- Batch 4: create what is missing (order: owner user, role, schema, user) -------------------------------------- */
IF DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_OWNER)') IS NULL CREATE USER [$(MIS_SPIKE_OWNER)] WITHOUT LOGIN;
IF DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_ROLE)') IS NULL CREATE ROLE [$(MIS_SPIKE_ROLE)] AUTHORIZATION [dbo];
GO
IF SCHEMA_ID(N'spk') IS NULL EXEC (N'CREATE SCHEMA [spk] AUTHORIZATION [$(MIS_SPIKE_OWNER)];');
GO
IF DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_LOGIN)') IS NULL CREATE USER [$(MIS_SPIKE_LOGIN)] FOR LOGIN [$(MIS_SPIKE_LOGIN)] WITH DEFAULT_SCHEMA = [spk];
GO
IF NOT EXISTS (SELECT 1 FROM sys.database_role_members
               WHERE role_principal_id = DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_ROLE)') AND member_principal_id = DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_LOGIN)'))
    ALTER ROLE [$(MIS_SPIKE_ROLE)] ADD MEMBER [$(MIS_SPIKE_LOGIN)];
GRANT CREATE TABLE, CREATE VIEW, CREATE PROCEDURE, CREATE FUNCTION TO [$(MIS_SPIKE_ROLE)];                              -- idempotent
GRANT ALTER, SELECT, INSERT, UPDATE, DELETE, EXECUTE, REFERENCES ON SCHEMA::[spk] TO [$(MIS_SPIKE_ROLE)];               -- explicit list, no CONTROL
GO

/* ---- Batch 5: structural proof + EFFECTIVE-permission assertions (impersonation is read-only; REVERT guaranteed) ---- */
IF EXISTS (SELECT 1 FROM sys.schemas AS a JOIN sys.schemas AS b ON b.principal_id = a.principal_id AND b.schema_id <> a.schema_id WHERE a.name = N'spk')
    THROW 51160, N'Another schema shares the owner of spk (ownership-chaining boundary not established). Do not proceed.', 1;
DECLARE @res TABLE (k nvarchar(60) NOT NULL, v int NOT NULL);
BEGIN TRY
    EXECUTE AS LOGIN = N'$(MIS_SPIKE_LOGIN)';
    INSERT INTO @res (k, v) VALUES
        (N'is_sysadmin',            ISNULL(IS_SRVROLEMEMBER(N'sysadmin'), -1)),
        (N'is_db_owner',            ISNULL(IS_MEMBER(N'db_owner'), -1)),
        (N'view_server_state',      ISNULL(HAS_PERMS_BY_NAME(NULL, NULL, N'VIEW SERVER STATE'), -1)),
        (N'control_server',         ISNULL(HAS_PERMS_BY_NAME(NULL, NULL, N'CONTROL SERVER'), -1)),
        (N'alter_any_login',        ISNULL(HAS_PERMS_BY_NAME(NULL, NULL, N'ALTER ANY LOGIN'), -1)),
        (N'alter_any_database',     ISNULL(HAS_PERMS_BY_NAME(NULL, NULL, N'ALTER ANY DATABASE'), -1)),
        (N'alter_any_schema',       ISNULL(HAS_PERMS_BY_NAME(DB_NAME(), N'DATABASE', N'ALTER ANY SCHEMA'), -1)),
        (N'create_schema',          ISNULL(HAS_PERMS_BY_NAME(DB_NAME(), N'DATABASE', N'CREATE SCHEMA'), -1)),
        (N'alter_any_user',         ISNULL(HAS_PERMS_BY_NAME(DB_NAME(), N'DATABASE', N'ALTER ANY USER'), -1)),
        (N'alter_any_role',         ISNULL(HAS_PERMS_BY_NAME(DB_NAME(), N'DATABASE', N'ALTER ANY ROLE'), -1)),
        (N'control_database',       ISNULL(HAS_PERMS_BY_NAME(DB_NAME(), N'DATABASE', N'CONTROL'), -1)),
        (N'control_on_spk',         ISNULL(HAS_PERMS_BY_NAME(N'spk', N'SCHEMA', N'CONTROL'), -1)),
        (N'alter_on_dbo',           ISNULL(HAS_PERMS_BY_NAME(N'dbo',  N'SCHEMA', N'ALTER'), -1)),
        (N'select_on_dbo',          ISNULL(HAS_PERMS_BY_NAME(N'dbo',  N'SCHEMA', N'SELECT'), -1)),
        (N'alter_on_ref',           ISNULL(HAS_PERMS_BY_NAME(N'ref',  N'SCHEMA', N'ALTER'), -1)),
        (N'select_on_ref',          ISNULL(HAS_PERMS_BY_NAME(N'ref',  N'SCHEMA', N'SELECT'), -1)),
        (N'alter_on_run',           ISNULL(HAS_PERMS_BY_NAME(N'run',  N'SCHEMA', N'ALTER'), -1)),
        (N'select_on_run',          ISNULL(HAS_PERMS_BY_NAME(N'run',  N'SCHEMA', N'SELECT'), -1)),
        (N'alter_on_stg',           ISNULL(HAS_PERMS_BY_NAME(N'stg',  N'SCHEMA', N'ALTER'), -1)),
        (N'select_on_stg',          ISNULL(HAS_PERMS_BY_NAME(N'stg',  N'SCHEMA', N'SELECT'), -1)),
        (N'alter_on_calc',          ISNULL(HAS_PERMS_BY_NAME(N'calc', N'SCHEMA', N'ALTER'), -1)),
        (N'select_on_calc',         ISNULL(HAS_PERMS_BY_NAME(N'calc', N'SCHEMA', N'SELECT'), -1)),
        (N'alter_on_ctl',           ISNULL(HAS_PERMS_BY_NAME(N'ctl',  N'SCHEMA', N'ALTER'), -1)),
        (N'select_on_ctl',          ISNULL(HAS_PERMS_BY_NAME(N'ctl',  N'SCHEMA', N'SELECT'), -1)),
        (N'alter_on_out',           ISNULL(HAS_PERMS_BY_NAME(N'out',  N'SCHEMA', N'ALTER'), -1)),
        (N'select_on_out',          ISNULL(HAS_PERMS_BY_NAME(N'out',  N'SCHEMA', N'SELECT'), -1)),
        (N'alter_on_mis',           ISNULL(HAS_PERMS_BY_NAME(N'mis',  N'SCHEMA', N'ALTER'), -1)),
        (N'execute_on_mis',         ISNULL(HAS_PERMS_BY_NAME(N'mis',  N'SCHEMA', N'EXECUTE'), -1)),
        (N'non_mis_db_access',      (SELECT COUNT(*) FROM sys.databases AS d
                                     WHERE d.name NOT IN (N'$(MIS_DB)', N'master', N'model', N'msdb', N'tempdb') AND ISNULL(HAS_DBACCESS(d.name), 0) = 1)),
        -- expected 1:
        (N'create_table',           ISNULL(HAS_PERMS_BY_NAME(DB_NAME(), N'DATABASE', N'CREATE TABLE'), -1)),
        (N'create_view',            ISNULL(HAS_PERMS_BY_NAME(DB_NAME(), N'DATABASE', N'CREATE VIEW'), -1)),
        (N'create_procedure',       ISNULL(HAS_PERMS_BY_NAME(DB_NAME(), N'DATABASE', N'CREATE PROCEDURE'), -1)),
        (N'create_function',        ISNULL(HAS_PERMS_BY_NAME(DB_NAME(), N'DATABASE', N'CREATE FUNCTION'), -1)),
        (N'alter_on_spk',           ISNULL(HAS_PERMS_BY_NAME(N'spk', N'SCHEMA', N'ALTER'), -1)),
        (N'select_on_spk',          ISNULL(HAS_PERMS_BY_NAME(N'spk', N'SCHEMA', N'SELECT'), -1)),
        (N'insert_on_spk',          ISNULL(HAS_PERMS_BY_NAME(N'spk', N'SCHEMA', N'INSERT'), -1)),
        (N'execute_on_spk',         ISNULL(HAS_PERMS_BY_NAME(N'spk', N'SCHEMA', N'EXECUTE'), -1));
    REVERT;
END TRY
BEGIN CATCH
    IF SUSER_SNAME() <> ORIGINAL_LOGIN() REVERT;
    THROW;
END CATCH
SELECT N'EFFECTIVE_PERMISSIONS' AS check_item, k AS name, v AS value,
       CASE WHEN k IN (N'create_table', N'create_view', N'create_procedure', N'create_function', N'alter_on_spk', N'select_on_spk', N'insert_on_spk', N'execute_on_spk') THEN 1 ELSE 0 END AS expected
FROM @res ORDER BY k;
IF EXISTS (SELECT 1 FROM @res WHERE (k IN (N'create_table', N'create_view', N'create_procedure', N'create_function', N'alter_on_spk', N'select_on_spk', N'insert_on_spk', N'execute_on_spk') AND v <> 1)
                                OR  (k NOT IN (N'create_table', N'create_view', N'create_procedure', N'create_function', N'alter_on_spk', N'select_on_spk', N'insert_on_spk', N'execute_on_spk') AND v <> 0))
    THROW 51161, N'Effective-permission assertion FAILED (see result set EFFECTIVE_PERMISSIONS). The spike principal is NOT confined to schema spk. Do not proceed; the owner reviews and runs DRAFT_98.', 1;
GO

/* ---- Batch 6: verification report (no secrets) ------------------------------------------------------------------- */
SELECT N'schema_owner' AS check_item, s.name, USER_NAME(s.principal_id) AS owner_name FROM sys.schemas AS s WHERE s.name = N'spk';
SELECT N'explicit_permissions' AS check_item, pr.name AS principal_name, dp.permission_name, dp.state_desc, dp.class_desc,
       CASE WHEN dp.class = 3 THEN SCHEMA_NAME(dp.major_id) ELSE N'' END AS schema_name
FROM sys.database_permissions AS dp JOIN sys.database_principals AS pr ON pr.principal_id = dp.grantee_principal_id
WHERE pr.name IN (N'$(MIS_SPIKE_ROLE)', N'$(MIS_SPIKE_LOGIN)', N'$(MIS_SPIKE_OWNER)') ORDER BY pr.name, dp.permission_name;
SELECT N'spike_login_server_roles' AS check_item, COUNT(*) AS member_of_server_roles
FROM sys.server_role_members AS m JOIN sys.server_principals AS p ON p.principal_id = m.member_principal_id WHERE p.name = N'$(MIS_SPIKE_LOGIN)';
PRINT N'V3 spike principal draft finished (never executed in review). RECORD the RECORD_FOR_TEARDOWN row. Then run INSPECT_C as the spike login (owner-approved client).';
GO
