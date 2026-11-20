/* =====================================================================================================================
   DRAFT -- REVIEW ONLY -- NOT EXECUTED -- READ-ONLY INSPECTION (SELECT only)
   INSPECT_B : post-bootstrap verification and ISOLATION checks. RUN-AS: the MIS login `mis_n8n_dev` (NOT an administrator),
               connected to database MedreichMIS_Dev (its default database), by the MIS-owned host client described in
               docs/spike1/SQL_READONLY_ACCESS_PROTOCOL.md. No server-level permission is required or wanted: if any query below needs one,
               that is a finding, not a reason to grant it.
   RULES     : same as INSPECT_A. No USE, no EXEC, no write, no probing of other databases by attempting access.
   ===================================================================================================================== */
SET NOCOUNT ON;
SET LOCK_TIMEOUT 5000;
GO

-- B-01  who am I.  EXPECTED: login_name=mis_n8n_dev, user_name=mis_n8n_dev, db_name=MedreichMIS_Dev, is_sysadmin=0, is_db_owner=0.  STOP otherwise.
SELECT N'B-01' AS check_id, SUSER_SNAME() AS login_name, USER_NAME() AS user_name, DB_NAME() AS db_name,
       IS_SRVROLEMEMBER(N'sysadmin') AS is_sysadmin, IS_MEMBER(N'db_owner') AS is_db_owner, IS_MEMBER(N'mis_exec_role') AS is_mis_exec_role, @@SPID AS spid;
GO

-- B-02  ownership marker.  EXPECTED: one row, value = MedreichMIS.
SELECT N'B-02' AS check_id, ep.name, CONVERT(nvarchar(128), ep.value) AS value
FROM sys.extended_properties AS ep WHERE ep.class = 0 AND ep.name = N'MIS_PROJECT';
GO

-- B-03  effective permissions of this login.  EXPECTED: view_server_state=0, control_server=0, alter_any_login=0, alter_any_database=0,
--       exec_on_mis=1, alter_on_mis=0, select_on_ref=0, select_on_ctl=0, create_table=0 (this principal cannot create objects).
--       ANY unexpected 1 => STOP, report, run rollback level L1 review.
SELECT N'B-03' AS check_id,
       ISNULL(HAS_PERMS_BY_NAME(NULL, NULL, N'VIEW SERVER STATE'), 0)  AS view_server_state,
       ISNULL(HAS_PERMS_BY_NAME(NULL, NULL, N'CONTROL SERVER'), 0)     AS control_server,
       ISNULL(HAS_PERMS_BY_NAME(NULL, NULL, N'ALTER ANY LOGIN'), 0)    AS alter_any_login,
       ISNULL(HAS_PERMS_BY_NAME(NULL, NULL, N'ALTER ANY DATABASE'), 0) AS alter_any_database,
       ISNULL(HAS_PERMS_BY_NAME(N'mis', N'SCHEMA', N'EXECUTE'), 0)     AS exec_on_mis,
       ISNULL(HAS_PERMS_BY_NAME(N'mis', N'SCHEMA', N'ALTER'), 0)       AS alter_on_mis,
       ISNULL(HAS_PERMS_BY_NAME(N'ref', N'SCHEMA', N'SELECT'), 0)      AS select_on_ref,
       ISNULL(HAS_PERMS_BY_NAME(N'ctl', N'SCHEMA', N'SELECT'), 0)      AS select_on_ctl,
       ISNULL(HAS_PERMS_BY_NAME(DB_NAME(), N'DATABASE', N'CREATE TABLE'), 0) AS create_table;
GO

-- B-04  ISOLATION from the Inventory database (evaluates access rights WITHOUT attempting to open the database).
--       EXPECTED: inventory_db_access = 0.  If 1 the Inventory database has an enabled guest user (or equivalent): STOP, notify the owner,
--       do not run any further test until the owner decides.  master/msdb/tempdb are informational (guest access to them is the SQL Server default).
SELECT N'B-04' AS check_id, ISNULL(HAS_DBACCESS(N'MedreichInventoryDev'), -1) AS inventory_db_access,
       ISNULL(HAS_DBACCESS(N'master'), -1) AS master_access, ISNULL(HAS_DBACCESS(N'msdb'), -1) AS msdb_access, ISNULL(HAS_DBACCESS(N'tempdb'), -1) AS tempdb_access;
GO

-- B-05  database names visible to this login (default: every name is visible through the public VIEW ANY DATABASE).  INFORMATIONAL.
--       EXPECTED: names only, no object data.  Hardening option Q-021 (DENY VIEW ANY DATABASE) is NOT applied by any draft.
SELECT N'B-05' AS check_id, d.name FROM sys.databases AS d ORDER BY d.name;
GO

-- B-06  role membership.  EXPECTED: mis_n8n_dev member of mis_exec_role only (plus public).
SELECT N'B-06' AS check_id, r.name AS role_name, m.name AS member_name
FROM sys.database_role_members AS rm
JOIN sys.database_principals AS r ON r.principal_id = rm.role_principal_id
JOIN sys.database_principals AS m ON m.principal_id = rm.member_principal_id
WHERE m.name = USER_NAME() OR r.name = N'mis_exec_role' ORDER BY r.name, m.name;
GO

-- B-07  explicit grants.  EXPECTED: exactly one row: mis_exec_role EXECUTE GRANT on SCHEMA mis (plus the implicit CONNECT).
SELECT N'B-07' AS check_id, pr.name AS principal_name, dp.permission_name, dp.state_desc, dp.class_desc,
       CASE WHEN dp.class = 3 THEN SCHEMA_NAME(dp.major_id) ELSE N'' END AS schema_name
FROM sys.database_permissions AS dp JOIN sys.database_principals AS pr ON pr.principal_id = dp.grantee_principal_id
WHERE pr.name IN (N'mis_exec_role', USER_NAME()) ORDER BY pr.name, dp.permission_name;
GO

-- B-08  object inventory of the MIS database by schema.  EXPECTED pre-spike: 0 rows for every schema (the bootstrap creates schemas only).
SELECT N'B-08' AS check_id, SCHEMA_NAME(o.schema_id) AS schema_name, o.type_desc, COUNT(*) AS objects
FROM sys.objects AS o WHERE o.is_ms_shipped = 0 GROUP BY o.schema_id, o.type_desc ORDER BY 2, 3;
GO

-- B-09  this connection.  EXPECTED: encrypt_option = TRUE (the client requests encryption), auth_scheme SQL.
SELECT N'B-09' AS check_id, c.encrypt_option, c.auth_scheme, c.net_transport, c.client_net_address FROM sys.dm_exec_connections AS c WHERE c.session_id = @@SPID;
GO
