-- V0001: layer schemas. `mis` already exists (owner-created; holds ONLY procedures/functions/views = the runtime surface of mis_n8n_app).
-- `ctl` is created by the migration runner bootstrap (it holds the journal). No tables live in `mis`.
IF SCHEMA_ID(N'ref')  IS NULL EXEC(N'CREATE SCHEMA ref  AUTHORIZATION dbo');
IF SCHEMA_ID(N'run')  IS NULL EXEC(N'CREATE SCHEMA run  AUTHORIZATION dbo');
IF SCHEMA_ID(N'stg')  IS NULL EXEC(N'CREATE SCHEMA stg  AUTHORIZATION dbo');
IF SCHEMA_ID(N'calc') IS NULL EXEC(N'CREATE SCHEMA calc AUTHORIZATION dbo');
IF SCHEMA_ID(N'out')  IS NULL EXEC(N'CREATE SCHEMA out  AUTHORIZATION dbo');
IF SCHEMA_ID(N'ctl')  IS NULL EXEC(N'CREATE SCHEMA ctl  AUTHORIZATION dbo');
