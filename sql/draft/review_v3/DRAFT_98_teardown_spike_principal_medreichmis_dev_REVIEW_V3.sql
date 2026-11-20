/* =====================================================================================================================
   DRAFT V3 -- REVIEW ONLY -- NOT EXECUTED -- DESTRUCTIVE (removes ONLY the Spike 1 objects, principals, schema spk and the spike login)
   =====================================================================================================================
   Review revision of DRAFT_98 (V2 reviewed line by line; findings in docs/sql/SQL_DRAFT_V2_REVIEW_AND_RECONCILIATION.md).
   THIS SCRIPT HAS NEVER BEEN EXECUTED; syntax and SQL Server semantics are unvalidated ([U] items in the review note).

   Scope   : rollback of DRAFT_02 (V3). Keeps the database, its schemas, role mis_exec_role and the mis_n8n_dev login (DRAFT_01) intact.
             It never references the Inventory database, any Inventory login or any instance setting, and never drops a database.
   Order   : (1) ALL preflight checks, none destructive; (2) one transaction that drops database-level objects and principals;
             (3) the server-level login drop as a separate step; (4) verification. Nothing is deleted automatically if any check is unclear.

   OPERATOR INPUTS (none is a secret)
     MIS_CONFIRM_DROP              must equal  YES-DROP-SPIKE-MedreichMIS_Dev  (YES-DROP-SPIKE- followed by the database name)
     MIS_EXPECTED_SPIKE_LOGIN_SID  the SID recorded by DRAFT_02 (0x...); NONE is not accepted -- the login is removed only if its SID matches
     Example (illustrative, not executed):
       sqlcmd -S <server> -E -b -v MIS_CONFIRM_DROP=YES-DROP-SPIKE-MedreichMIS_Dev MIS_EXPECTED_SPIKE_LOGIN_SID=0x... -i DRAFT_98_..._REVIEW_V3.sql
   A variable that is not supplied makes sqlcmd stop with an error (fail closed) [U: confirm the exact sqlcmd behaviour].

   WHAT THE PREFLIGHT BLOCKS (specific error numbers 51200-51299; each means: nothing was changed, resolve manually)
     - sysadmin, name guards, confirmation token, SID format, database marker/state, spike login identity (SID, type, enabled, default db,
       no credential, no server role, only a plain CONNECT SQL grant, nothing granted on it, owns no database, NO active session)
     - schema spk owner is the spike owner user; every principal (user, role, owner user) matches the exact expected shape and SID mapping
     - unexpected permissions on spk or on any spk object for a principal other than the spike role
     - any object type other than tables, views, procedures and scalar/table functions at the top level; any child object other than
       PK/UQ/default/check/foreign-key constraints and DML triggers; user types, sequences, synonyms, XML schema collections in spk
     - SCHEMABINDING modules in spk; any object OUTSIDE spk that depends on an spk object (expression dependencies or foreign keys)
   Intra-schema references (procedures/views/functions referring to spk tables) are NOT blocking: the drop order removes procedures, views and
   functions first, foreign keys between spk tables next, then tables.

   PARTIAL-FAILURE HANDLING
     - Database-level work is ONE transaction (XACT_ABORT ON + TRY/CATCH + ROLLBACK): either everything in spk/principals is removed or nothing.
     - The login drop is a separate server-level operation. If it fails after the database cleanup committed, the database state is clean and the
       login remains: a re-run is supported (database-level preflight accepts the absent spk objects; the login SID is re-verified). Do not
       work around a failure by changing the preflight; the owner investigates (typically an open session: ask the user to disconnect;
       this script never kills sessions).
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
    THROW 51200, N'Spike teardown requires an authorised administrator. Nothing changed.', 1;
IF N'$(MIS_DB)' NOT LIKE N'MedreichMIS[_]%' OR N'$(MIS_DB)' IN (N'master', N'model', N'msdb', N'tempdb', N'MedreichInventoryDev')
    THROW 51201, N'Database name guard failed. Nothing changed.', 1;
IF N'$(MIS_SPIKE_LOGIN)' NOT LIKE N'mis[_]%' OR LOWER(N'$(MIS_SPIKE_LOGIN)') = N'sa'
    THROW 51202, N'Login name guard failed (must be mis_*). Nothing changed.', 1;
IF N'$(MIS_CONFIRM_DROP)' <> N'YES-DROP-SPIKE-$(MIS_DB)'
    THROW 51203, N'Confirmation token missing/incorrect. Nothing changed.', 1;
IF N'$(MIS_EXPECTED_SPIKE_LOGIN_SID)' NOT LIKE N'0x[0-9A-Fa-f][0-9A-Fa-f]%' OR LEN(N'$(MIS_EXPECTED_SPIKE_LOGIN_SID)') NOT BETWEEN 10 AND 200
    THROW 51204, N'MIS_EXPECTED_SPIKE_LOGIN_SID must be the recorded 0x... SID. Nothing changed.', 1;
DECLARE @val sql_variant, @sql nvarchar(max);
IF DB_ID(N'$(MIS_DB)') IS NULL
    THROW 51205, N'MIS database not found. Nothing changed.', 1;
SET @sql = N'SELECT @v = value FROM ' + QUOTENAME(N'$(MIS_DB)') + N'.sys.extended_properties WHERE class = 0 AND name = N''MIS_PROJECT'';';
EXEC sys.sp_executesql @sql, N'@v sql_variant OUTPUT', @v = @val OUTPUT;
IF @val IS NULL OR CONVERT(nvarchar(128), @val) <> N'$(MIS_MARKER)'
    THROW 51206, N'Database does not carry the MIS marker. Nothing changed.', 1;
IF EXISTS (SELECT 1 FROM sys.databases WHERE name = N'$(MIS_DB)' AND (state_desc <> N'ONLINE' OR user_access_desc <> N'MULTI_USER' OR is_read_only = 1))
    THROW 51207, N'The MIS database is not ONLINE/MULTI_USER/read-write. Nothing changed.', 1;
DECLARE @lid int, @lsid varbinary(85);
SELECT @lid = principal_id, @lsid = sid FROM sys.server_principals WHERE name = N'$(MIS_SPIKE_LOGIN)';
IF @lid IS NOT NULL
BEGIN
    IF UPPER(CONVERT(nvarchar(200), @lsid, 1)) <> UPPER(N'$(MIS_EXPECTED_SPIKE_LOGIN_SID)')
        THROW 51210, N'Login SID differs from the recorded SID: this is not the login created by DRAFT_02. Nothing changed.', 1;
    IF NOT EXISTS (SELECT 1 FROM sys.server_principals WHERE principal_id = @lid AND type = N'S' AND is_disabled = 0
                   AND ISNULL(default_database_name, N'') = N'$(MIS_DB)' AND ISNULL(credential_id, 0) = 0)
        THROW 51211, N'Spike login identity/default database/credential state is unexpected. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.server_role_members WHERE member_principal_id = @lid)
        THROW 51212, N'Spike login is in a server role. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.server_permissions WHERE grantee_principal_id = @lid
               AND NOT (class_desc = N'SERVER' AND permission_name = N'CONNECT SQL' AND state_desc = N'GRANT'))
        THROW 51213, N'Spike login has server permissions other than a plain CONNECT SQL GRANT. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.server_permissions WHERE class_desc = N'SERVER_PRINCIPAL' AND major_id = @lid)
        THROW 51214, N'Permissions are granted ON the spike login. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.databases WHERE owner_sid = @lsid)
        THROW 51215, N'Spike login owns a database. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.dm_exec_sessions WHERE login_name = N'$(MIS_SPIKE_LOGIN)')
        THROW 51216, N'The spike login has an active session. Ask the user to disconnect; this script never kills sessions. Nothing changed.', 1;
END
GO

/* ---- Batch 1: database-level preflight (still read-only) ---------------------------------------------------------- */
USE [$(MIS_DB)];
GO
IF NOT EXISTS (SELECT 1 FROM sys.extended_properties WHERE class = 0 AND name = N'MIS_PROJECT' AND CONVERT(nvarchar(128), value) = N'$(MIS_MARKER)')
    THROW 51220, N'Target database does not carry the MIS marker. Nothing changed.', 1;
-- principals
IF DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_OWNER)') IS NOT NULL
BEGIN
    DECLARE @oid int = DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_OWNER)');
    IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE principal_id = @oid AND type = N'S' AND authentication_type_desc = N'NONE')
        THROW 51221, N'Spike owner principal is not a login-less SQL user. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.database_role_members WHERE member_principal_id = @oid)
        THROW 51222, N'Spike owner user belongs to a database role. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.database_permissions WHERE grantee_principal_id = @oid AND NOT (class = 0 AND permission_name = N'CONNECT' AND state_desc = N'GRANT'))
        THROW 51223, N'Spike owner user has direct permissions or DENYs. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.schemas WHERE principal_id = @oid AND name <> N'spk') OR EXISTS (SELECT 1 FROM sys.database_principals WHERE owning_principal_id = @oid)
        THROW 51224, N'Spike owner user owns something other than schema spk. Nothing changed.', 1;
END
IF DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_ROLE)') IS NOT NULL
BEGIN
    DECLARE @rid int = DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_ROLE)');
    IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE principal_id = @rid AND type = N'R' AND is_fixed_role = 0 AND owning_principal_id = ISNULL(DATABASE_PRINCIPAL_ID(N'dbo'), -1))
        THROW 51225, N'Spike role is not a dbo-owned user-defined database role. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.database_permissions WHERE grantee_principal_id = @rid
               AND NOT ( (class = 0 AND state_desc = N'GRANT' AND permission_name IN (N'CREATE TABLE', N'CREATE VIEW', N'CREATE PROCEDURE', N'CREATE FUNCTION'))
                      OR (class = 3 AND major_id = ISNULL(SCHEMA_ID(N'spk'), -1) AND state_desc = N'GRANT'
                          AND permission_name IN (N'ALTER', N'SELECT', N'INSERT', N'UPDATE', N'DELETE', N'EXECUTE', N'REFERENCES')) ))
        THROW 51226, N'Spike role has permissions or DENYs outside the expected set. Nothing changed; manual review required.', 1;
    IF EXISTS (SELECT 1 FROM sys.database_role_members WHERE role_principal_id = @rid AND member_principal_id <> ISNULL(DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_LOGIN)'), -1))
        THROW 51227, N'Spike role has members other than the spike user. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.database_role_members WHERE member_principal_id = @rid)
        THROW 51228, N'Spike role is a member of another role. Nothing changed.', 1;
END
IF DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_LOGIN)') IS NOT NULL
BEGIN
    DECLARE @uid int = DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_LOGIN)');
    IF NOT EXISTS (SELECT 1 FROM sys.database_principals AS dpr
                   WHERE dpr.principal_id = @uid AND dpr.type = N'S' AND dpr.authentication_type_desc = N'INSTANCE'
                     AND dpr.sid = CONVERT(varbinary(85), '$(MIS_EXPECTED_SPIKE_LOGIN_SID)', 1))
        THROW 51229, N'Spike database user is not the SQL user with the recorded SID. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.database_role_members WHERE member_principal_id = @uid AND role_principal_id <> ISNULL(DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_ROLE)'), -1))
        THROW 51230, N'Spike user belongs to a role other than the spike role. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.database_permissions WHERE grantee_principal_id = @uid AND NOT (class = 0 AND permission_name = N'CONNECT' AND state_desc = N'GRANT'))
        THROW 51231, N'Spike user has direct permissions or DENYs. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.schemas WHERE principal_id = @uid) OR EXISTS (SELECT 1 FROM sys.database_principals WHERE owning_principal_id = @uid)
        THROW 51232, N'Spike user owns a schema or role. Nothing changed.', 1;
END
-- schema spk and its contents
IF SCHEMA_ID(N'spk') IS NOT NULL
BEGIN
    DECLARE @sid_spk int = SCHEMA_ID(N'spk');
    IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE schema_id = @sid_spk AND principal_id = ISNULL(DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_OWNER)'), -1))
        THROW 51233, N'Schema spk is not owned by the spike owner user. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.database_permissions WHERE class = 3 AND major_id = @sid_spk AND grantee_principal_id <> ISNULL(DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_ROLE)'), -1))
        THROW 51234, N'Schema spk carries permissions for a principal other than the spike role. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.database_permissions AS p JOIN sys.objects AS o ON o.object_id = p.major_id
               WHERE p.class = 1 AND o.schema_id = @sid_spk)
        THROW 51235, N'Explicit permissions exist on objects inside spk. Nothing changed; manual review required.', 1;
    IF EXISTS (SELECT 1 FROM sys.objects WHERE schema_id = @sid_spk AND parent_object_id = 0 AND type NOT IN (N'U', N'V', N'P', N'FN', N'IF', N'TF'))
        THROW 51236, N'An unexpected top-level object type exists in spk. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.objects WHERE schema_id = @sid_spk AND parent_object_id <> 0 AND type NOT IN (N'PK', N'UQ', N'D', N'C', N'F', N'TR'))
        THROW 51237, N'An unexpected child object type exists in spk. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.types WHERE schema_id = @sid_spk AND is_user_defined = 1)
       OR EXISTS (SELECT 1 FROM sys.sequences WHERE schema_id = @sid_spk)
       OR EXISTS (SELECT 1 FROM sys.synonyms WHERE schema_id = @sid_spk)
       OR EXISTS (SELECT 1 FROM sys.xml_schema_collections WHERE schema_id = @sid_spk)
        THROW 51238, N'User types, sequences, synonyms or XML schema collections exist in spk. Nothing changed.', 1;
    IF EXISTS (SELECT 1 FROM sys.sql_modules AS m JOIN sys.objects AS o ON o.object_id = m.object_id WHERE o.schema_id = @sid_spk AND m.is_schema_bound = 1)
        THROW 51239, N'SCHEMABINDING modules exist in spk. Nothing changed; a reviewed dependency-aware teardown is required.', 1;
    IF EXISTS (SELECT 1 FROM sys.sql_expression_dependencies AS d
               JOIN sys.objects AS referenced ON referenced.object_id = d.referenced_id
               JOIN sys.objects AS referencing ON referencing.object_id = d.referencing_id
               WHERE referenced.schema_id = @sid_spk AND referencing.schema_id <> @sid_spk)
        THROW 51240, N'An object outside spk depends on an spk object. Nothing changed; manual review required.', 1;
    IF EXISTS (SELECT 1 FROM sys.foreign_keys AS fk
               JOIN sys.objects AS ref_t ON ref_t.object_id = fk.referenced_object_id
               JOIN sys.objects AS par_t ON par_t.object_id = fk.parent_object_id
               WHERE ref_t.schema_id = @sid_spk AND par_t.schema_id <> @sid_spk)
        THROW 51241, N'A foreign key from outside spk references an spk table. Nothing changed; manual review required.', 1;
END
GO

/* ---- Batch 2: ONE transaction -- drop spike objects, grants, schema, principals ---------------------------------- */
BEGIN TRY
    BEGIN TRANSACTION;
    DECLARE @spk int = SCHEMA_ID(N'spk');
    DECLARE @drop nvarchar(max) = N'';
    IF @spk IS NOT NULL
    BEGIN
        -- 1. foreign keys between spk tables (their parent and referenced tables are both in spk, proved by the preflight)
        SELECT @drop += N'ALTER TABLE ' + QUOTENAME(N'spk') + N'.' + QUOTENAME(t.name) + N' DROP CONSTRAINT ' + QUOTENAME(fk.name) + N';'
        FROM sys.foreign_keys AS fk JOIN sys.tables AS t ON t.object_id = fk.parent_object_id WHERE t.schema_id = @spk;
        -- 2. procedures, views, functions (they only reference tables; SCHEMABINDING was excluded by the preflight)
        SELECT @drop += N'DROP PROCEDURE ' + QUOTENAME(N'spk') + N'.' + QUOTENAME(name) + N';' FROM sys.procedures WHERE schema_id = @spk;
        SELECT @drop += N'DROP VIEW ' + QUOTENAME(N'spk') + N'.' + QUOTENAME(name) + N';' FROM sys.views WHERE schema_id = @spk;
        SELECT @drop += N'DROP FUNCTION ' + QUOTENAME(N'spk') + N'.' + QUOTENAME(name) + N';' FROM sys.objects WHERE schema_id = @spk AND type IN (N'FN', N'IF', N'TF');
        -- 3. tables (constraints and DML triggers go with them)
        SELECT @drop += N'DROP TABLE ' + QUOTENAME(N'spk') + N'.' + QUOTENAME(name) + N';' FROM sys.tables WHERE schema_id = @spk;
        IF LEN(@drop) > 0 EXEC (@drop);
    END
    -- 4. explicit revocation BEFORE any principal is removed (only the expected grants; the preflight proved there are no others)
    IF DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_ROLE)') IS NOT NULL
    BEGIN
        REVOKE CREATE TABLE, CREATE VIEW, CREATE PROCEDURE, CREATE FUNCTION FROM [$(MIS_SPIKE_ROLE)];
        IF @spk IS NOT NULL
            REVOKE ALTER, SELECT, INSERT, UPDATE, DELETE, EXECUTE, REFERENCES ON SCHEMA::[spk] FROM [$(MIS_SPIKE_ROLE)];
    END
    -- 5. schema, then the users, then the role, then the schema owner user
    IF @spk IS NOT NULL DROP SCHEMA [spk];
    IF DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_LOGIN)') IS NOT NULL DROP USER [$(MIS_SPIKE_LOGIN)];
    IF DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_ROLE)')  IS NOT NULL DROP ROLE [$(MIS_SPIKE_ROLE)];
    IF DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_OWNER)') IS NOT NULL DROP USER [$(MIS_SPIKE_OWNER)];
    COMMIT TRANSACTION;
    PRINT N'Database-level spike cleanup committed.';
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    PRINT N'DATABASE-LEVEL CLEANUP FAILED AND WAS ROLLED BACK (nothing in the database changed). Original error: ' + ERROR_MESSAGE();
    THROW;
END CATCH
GO

/* ---- Batch 3: server-level login drop (separate step; re-verified immediately before the drop) -------------------- */
DECLARE @lid2 int, @lsid2 varbinary(85);
SELECT @lid2 = principal_id, @lsid2 = sid FROM sys.server_principals WHERE name = N'$(MIS_SPIKE_LOGIN)';
IF @lid2 IS NOT NULL
BEGIN
    IF UPPER(CONVERT(nvarchar(200), @lsid2, 1)) <> UPPER(N'$(MIS_EXPECTED_SPIKE_LOGIN_SID)')
        THROW 51250, N'Login SID differs from the recorded SID. Database cleanup is complete; the login remains. Manual review required.', 1;
    IF EXISTS (SELECT 1 FROM sys.server_role_members WHERE member_principal_id = @lid2)
        OR EXISTS (SELECT 1 FROM sys.server_permissions WHERE grantee_principal_id = @lid2 AND NOT (class_desc = N'SERVER' AND permission_name = N'CONNECT SQL' AND state_desc = N'GRANT'))
        OR EXISTS (SELECT 1 FROM sys.databases WHERE owner_sid = @lsid2)
        OR EXISTS (SELECT 1 FROM sys.dm_exec_sessions WHERE login_name = N'$(MIS_SPIKE_LOGIN)')
        THROW 51251, N'Login state changed since the preflight (role/permission/owner/session). Database cleanup is complete; the login remains. Manual review required.', 1;
    DROP LOGIN [$(MIS_SPIKE_LOGIN)];
    PRINT N'Dropped spike login.';
END
GO

/* ---- Batch 4: verification (all expected values 0 / absent) ------------------------------------------------------- */
SELECT N'remaining_spk_objects_expect_0' AS check_item, COUNT(*) AS objects FROM sys.objects WHERE schema_id = ISNULL(SCHEMA_ID(N'spk'), -1);
SELECT N'spk_schema_exists_expect_0' AS check_item, COUNT(*) AS n FROM sys.schemas WHERE name = N'spk';
SELECT N'spike_db_principals_expect_0' AS check_item, COUNT(*) AS n FROM sys.database_principals WHERE name IN (N'$(MIS_SPIKE_LOGIN)', N'$(MIS_SPIKE_ROLE)', N'$(MIS_SPIKE_OWNER)');
SELECT N'spike_login_expect_0' AS check_item, COUNT(*) AS n FROM sys.server_principals WHERE name = N'$(MIS_SPIKE_LOGIN)';
SELECT N'mis_database_marker_intact_expect_1' AS check_item, COUNT(*) AS n FROM sys.extended_properties WHERE class = 0 AND name = N'MIS_PROJECT' AND CONVERT(nvarchar(128), value) = N'$(MIS_MARKER)';
SELECT N'mis_exec_role_intact_expect_1' AS check_item, COUNT(*) AS n FROM sys.database_principals WHERE name = N'mis_exec_role' AND type = N'R';
GO
