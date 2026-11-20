/* =====================================================================================================================
   DRAFT -- REVIEW ONLY -- NOT EXECUTED -- READ-ONLY INSPECTION (SELECT of catalog views / DMVs only)
   INSPECT_A : instance facts for the shared SQL Server. RUN-AS: the OWNER / DBA with their own administrative tool
               (needs VIEW SERVER STATE + VIEW ANY DEFINITION; the MIS principals deliberately never get these).
   WHEN      : (1) before the bootstrap (baseline), (2) after the bootstrap, (3) after the spike, (4) after rollback.
               Outputs are saved by the owner into a NEW timestamped evidence directory and compared (see
               docs/spike1/SQL_READONLY_ACCESS_PROTOCOL.md section 6). Nothing here changes any state.
   RULES     : no INSERT/UPDATE/DELETE/MERGE/CREATE/ALTER/DROP/GRANT/DENY/REVOKE/EXEC/sp_configure/RECONFIGURE/USE/DBCC and no xp_ procedures;
               no password hashes (sys.sql_logins.password_hash is NEVER selected); no SQL text of other sessions
               (sys.dm_exec_sql_text / sys.dm_exec_query_stats are NOT used); no row data of any Inventory table.
   "EXPECTED" lines below are the values recorded in Gate 0 evidence or inferred; a deviation is a finding to classify, not an
   automatic failure, unless the line says STOP.
   ===================================================================================================================== */
SET NOCOUNT ON;
SET LOCK_TIMEOUT 5000;
GO

-- A-01  execution context.  EXPECTED: the owner/DBA login; is_sysadmin=1 (STOP if 0: the remaining queries would be incomplete).
SELECT N'A-01' AS check_id, SUSER_SNAME() AS login_name, IS_SRVROLEMEMBER(N'sysadmin') AS is_sysadmin,
       HAS_PERMS_BY_NAME(NULL, NULL, N'VIEW SERVER STATE') AS has_view_server_state,
       HAS_PERMS_BY_NAME(NULL, NULL, N'VIEW ANY DEFINITION') AS has_view_any_definition,
       @@SPID AS spid, SYSUTCDATETIME() AS utc_now;
GO

-- A-02  server facts.  EXPECTED (Gate 0 / image evidence): ProductVersion 16.0.4305.x, Developer Edition, EngineEdition 3,
--       IsClustered 0, IsHadrEnabled 0.  IsIntegratedSecurityOnly MUST be 0 (mixed mode) for SQL logins to work -> if 1, STOP: Q-020.
SELECT N'A-02' AS check_id, CONVERT(nvarchar(128), SERVERPROPERTY(N'ProductVersion')) AS product_version,
       CONVERT(nvarchar(128), SERVERPROPERTY(N'ProductLevel')) AS product_level, CONVERT(nvarchar(128), SERVERPROPERTY(N'Edition')) AS edition,
       CONVERT(nvarchar(128), SERVERPROPERTY(N'EngineEdition')) AS engine_edition, CONVERT(nvarchar(128), SERVERPROPERTY(N'Collation')) AS server_collation,
       CONVERT(nvarchar(128), SERVERPROPERTY(N'IsIntegratedSecurityOnly')) AS is_integrated_security_only,
       CONVERT(nvarchar(128), SERVERPROPERTY(N'IsClustered')) AS is_clustered, CONVERT(nvarchar(128), SERVERPROPERTY(N'IsHadrEnabled')) AS is_hadr_enabled,
       CONVERT(nvarchar(512), SERVERPROPERTY(N'InstanceDefaultDataPath')) AS default_data_path,
       CONVERT(nvarchar(512), SERVERPROPERTY(N'InstanceDefaultLogPath')) AS default_log_path, @@VERSION AS version_banner;
GO

-- A-03  configuration: configured value vs value IN USE.  Answers Q-013.
--       EXPECTED: 'max server memory (MB)' value=2560; value_in_use=2560 if RECONFIGURE was run, or 2147483647 if it was NOT (Q-013).
--       EXPECTED: xp_cmdshell 0, cross db ownership chaining 0, clr enabled 0, Ole Automation Procedures 0, contained database authentication 0
--       (a value of 1 for any of these is a security finding to report to the owner; MIS never changes them).
SELECT N'A-03' AS check_id, c.name, CONVERT(bigint, c.value) AS configured_value, CONVERT(bigint, c.value_in_use) AS value_in_use,
       c.is_dynamic, c.is_advanced
FROM sys.configurations AS c
WHERE c.name IN (N'max server memory (MB)', N'min server memory (MB)', N'max degree of parallelism', N'cost threshold for parallelism',
                 N'user connections', N'xp_cmdshell', N'cross db ownership chaining', N'clr enabled', N'Ole Automation Procedures',
                 N'contained database authentication', N'remote admin connections', N'default trace enabled')
ORDER BY c.name;
GO

-- A-04  memory state (VIEW SERVER STATE).  EXPECTED: process_physical_memory_low=0, process_virtual_memory_low=0,
--       physical_memory_in_use_mb <= ~2,560 (about 1,282 MB at Gate 0).  STOP-AND-REPORT if process_physical_memory_low=1 (instance under pressure).
SELECT N'A-04' AS check_id, pm.physical_memory_in_use_kb / 1024 AS physical_memory_in_use_mb, pm.memory_utilization_percentage,
       pm.process_physical_memory_low, pm.process_virtual_memory_low,
       sm.total_physical_memory_kb / 1024 AS os_total_physical_mb, sm.available_physical_memory_kb / 1024 AS os_available_physical_mb,
       sm.system_memory_state_desc
FROM sys.dm_os_process_memory AS pm CROSS JOIN sys.dm_os_sys_memory AS sm;
GO
-- A-05  SQL Server memory targets / start time.  EXPECTED: committed_target_mb ~ <= max server memory; sqlserver_start_time ~ 2026-10-22 13:15 UTC (Gate 0).
SELECT N'A-05' AS check_id, si.sqlserver_start_time, si.cpu_count, si.physical_memory_kb / 1024 AS physical_memory_mb,
       si.committed_kb / 1024 AS committed_mb, si.committed_target_kb / 1024 AS committed_target_mb
FROM sys.dm_os_sys_info AS si;
GO

-- A-06  database inventory.  EXPECTED (pre-bootstrap): master, tempdb, model, msdb, MedreichInventoryDev (ONLINE, none read-only, none MIS).
--       POST-bootstrap: exactly one extra row MedreichMIS_Dev (ONLINE, owner = the bootstrap operator, is_trustworthy_on=0, is_db_chaining_on=0).
--       STOP if is_trustworthy_on=1 or is_db_chaining_on=1 on MedreichMIS_Dev.
SELECT N'A-06' AS check_id, d.name, d.database_id, d.state_desc, d.recovery_model_desc, d.collation_name, d.create_date, d.is_read_only,
       d.user_access_desc, d.is_trustworthy_on, d.is_db_chaining_on, SUSER_SNAME(d.owner_sid) AS owner_login
FROM sys.databases AS d ORDER BY d.database_id;
GO

-- A-07  name-collision pre-check.  EXPECTED pre-bootstrap: 0 and 0.  STOP (do not run the bootstrap) if either is > 0 and the owner cannot prove MIS ownership.
SELECT N'A-07' AS check_id,
       (SELECT COUNT(*) FROM sys.databases WHERE name LIKE N'MedreichMIS%') AS mis_named_databases,
       (SELECT COUNT(*) FROM sys.server_principals WHERE name LIKE N'mis[_]%') AS mis_named_logins;
GO

-- A-08  server principals (names/state only; NO password material).  EXPECTED: sa (and any Inventory application login, e.g. wf1_app, if it exists),
--       no MIS login pre-bootstrap; after the bootstrap exactly mis_n8n_dev (and, after DRAFT_02, mis_spike_dev), both is_disabled=0.
SELECT N'A-08' AS check_id, p.name, p.type_desc, p.is_disabled, p.create_date, p.default_database_name
FROM sys.server_principals AS p
WHERE p.type IN (N'S', N'U', N'G') AND p.name NOT LIKE N'##%' ORDER BY p.name;
GO

-- A-09  sysadmin members (names only).  EXPECTED: sa (+ owner/DBA).  STOP if any mis_* principal is listed.
SELECT N'A-09' AS check_id, r.name AS server_role, m.name AS member_name
FROM sys.server_role_members AS rm
JOIN sys.server_principals AS r ON r.principal_id = rm.role_principal_id
JOIN sys.server_principals AS m ON m.principal_id = rm.member_principal_id
WHERE r.name = N'sysadmin' ORDER BY m.name;
GO

-- A-10  files and free space of the volume that will hold MedreichMIS_Dev.  EXPECTED: data volume available_gb >= 2 (Spike 1 needs < 0.2 GB; 2 GB is the proposed minimum).
SELECT N'A-10' AS check_id, DB_NAME(mf.database_id) AS database_name, mf.type_desc, mf.size * 8 / 1024 AS size_mb,
       CASE mf.is_percent_growth WHEN 1 THEN CONVERT(varchar(20), mf.growth) + N' %' ELSE CONVERT(varchar(20), mf.growth * 8 / 1024) + N' MB' END AS growth,
       mf.max_size, mf.physical_name, vs.volume_mount_point, vs.total_bytes / 1073741824 AS volume_total_gb, vs.available_bytes / 1073741824 AS volume_available_gb
FROM sys.master_files AS mf CROSS APPLY sys.dm_os_volume_stats(mf.database_id, mf.file_id) AS vs
ORDER BY mf.database_id, mf.file_id;
GO

-- A-11  who is connected (aggregate only: no SQL text, no row data).  EXPECTED: Inventory application sessions only (builder / file service / n8n / owner tools);
--       pre-spike: zero sessions for any mis_* login.
SELECT N'A-11' AS check_id, s.login_name, ISNULL(s.program_name, N'') AS program_name, ISNULL(s.host_name, N'') AS host_name,
       COUNT(*) AS sessions, MAX(s.last_request_end_time) AS last_request_end_time
FROM sys.dm_exec_sessions AS s WHERE s.is_user_process = 1
GROUP BY s.login_name, s.program_name, s.host_name ORDER BY s.login_name, s.program_name;
GO

-- A-12  blocking snapshot.  EXPECTED: 0.  STOP the spike (do not start) if > 0 for a sustained period: Inventory is busy.
SELECT N'A-12' AS check_id, COUNT(*) AS blocked_requests FROM sys.dm_exec_requests WHERE blocking_session_id <> 0;
GO

-- A-13  this connection's transport.  EXPECTED: encrypt_option = TRUE when the client asked for encryption; auth_scheme SQL; net_transport TCP.
--       client_net_address is the Docker-NAT address of the host, not necessarily 127.0.0.1 (inference).
SELECT N'A-13' AS check_id, c.encrypt_option, c.auth_scheme, c.net_transport, c.protocol_type, c.client_net_address, c.local_net_address, c.local_tcp_port
FROM sys.dm_exec_connections AS c WHERE c.session_id = @@SPID;
GO

-- A-14  last backup per database (msdb catalog; informational for the rollback boundary / OQ-O-5).
--       EXPECTED: unknown; a dev instance may have none.  A missing backup is reported, not a failure.
SELECT N'A-14' AS check_id, d.name AS database_name, MAX(b.backup_finish_date) AS last_backup_finish, MAX(CASE WHEN b.type = N'D' THEN b.backup_finish_date END) AS last_full_backup
FROM sys.databases AS d LEFT JOIN msdb.dbo.backupset AS b ON b.database_name = d.name
GROUP BY d.name ORDER BY d.name;
GO
