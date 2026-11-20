/* =====================================================================================================================
   DRAFT -- REVIEW ONLY -- NOT EXECUTED -- READ-ONLY INSPECTION (SELECT only)
   INSPECT_C : verifies that the spike principal `mis_spike_dev` (DRAFT_02) can create objects ONLY in schema [spk].
               RUN-AS: `mis_spike_dev`, connected to MedreichMIS_Dev, by the MIS-owned host client.
   ===================================================================================================================== */
SET NOCOUNT ON;
SET LOCK_TIMEOUT 5000;
GO

-- C-01  who am I.  EXPECTED: login/user mis_spike_dev, db MedreichMIS_Dev, is_sysadmin=0, is_db_owner=0.  STOP otherwise.
SELECT N'C-01' AS check_id, SUSER_SNAME() AS login_name, USER_NAME() AS user_name, DB_NAME() AS db_name,
       IS_SRVROLEMEMBER(N'sysadmin') AS is_sysadmin, IS_MEMBER(N'db_owner') AS is_db_owner, IS_MEMBER(N'mis_spike_role') AS is_mis_spike_role;
GO

-- C-02  DDL confinement.  EXPECTED: alter_on_spk=1, create_table=1, create_procedure=1;
--       alter_on_dbo=0, alter_on_ref=0, alter_on_run=0, alter_on_stg=0, alter_on_calc=0, alter_on_ctl=0, alter_on_out=0, alter_on_mis=0,
--       view_server_state=0, control_server=0, alter_any_login=0.  ANY deviation => STOP.
SELECT N'C-02' AS check_id,
       ISNULL(HAS_PERMS_BY_NAME(N'spk',  N'SCHEMA', N'ALTER'), 0) AS alter_on_spk,
       ISNULL(HAS_PERMS_BY_NAME(DB_NAME(), N'DATABASE', N'CREATE TABLE'), 0)     AS create_table,
       ISNULL(HAS_PERMS_BY_NAME(DB_NAME(), N'DATABASE', N'CREATE PROCEDURE'), 0) AS create_procedure,
       ISNULL(HAS_PERMS_BY_NAME(N'dbo',  N'SCHEMA', N'ALTER'), 0) AS alter_on_dbo,
       ISNULL(HAS_PERMS_BY_NAME(N'ref',  N'SCHEMA', N'ALTER'), 0) AS alter_on_ref,
       ISNULL(HAS_PERMS_BY_NAME(N'run',  N'SCHEMA', N'ALTER'), 0) AS alter_on_run,
       ISNULL(HAS_PERMS_BY_NAME(N'stg',  N'SCHEMA', N'ALTER'), 0) AS alter_on_stg,
       ISNULL(HAS_PERMS_BY_NAME(N'calc', N'SCHEMA', N'ALTER'), 0) AS alter_on_calc,
       ISNULL(HAS_PERMS_BY_NAME(N'ctl',  N'SCHEMA', N'ALTER'), 0) AS alter_on_ctl,
       ISNULL(HAS_PERMS_BY_NAME(N'out',  N'SCHEMA', N'ALTER'), 0) AS alter_on_out,
       ISNULL(HAS_PERMS_BY_NAME(N'mis',  N'SCHEMA', N'ALTER'), 0) AS alter_on_mis,
       ISNULL(HAS_PERMS_BY_NAME(NULL, NULL, N'VIEW SERVER STATE'), 0) AS view_server_state,
       ISNULL(HAS_PERMS_BY_NAME(NULL, NULL, N'CONTROL SERVER'), 0)    AS control_server,
       ISNULL(HAS_PERMS_BY_NAME(NULL, NULL, N'ALTER ANY LOGIN'), 0)   AS alter_any_login;
GO

-- C-03  isolation from Inventory.  EXPECTED: inventory_db_access = 0 (same rule and STOP as B-04).
SELECT N'C-03' AS check_id, ISNULL(HAS_DBACCESS(N'MedreichInventoryDev'), -1) AS inventory_db_access;
GO

-- C-04  spike object inventory (used by the rollback rehearsal).  EXPECTED: before the spike 0 rows; during the spike only schema spk; after rollback 0 rows.
SELECT N'C-04' AS check_id, SCHEMA_NAME(o.schema_id) AS schema_name, o.type_desc, COUNT(*) AS objects
FROM sys.objects AS o WHERE o.is_ms_shipped = 0 GROUP BY o.schema_id, o.type_desc ORDER BY 2, 3;
GO
