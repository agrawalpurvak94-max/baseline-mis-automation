-- =====================================================================================================================================
-- Rollback for R__30_mis_sap_staging_fast.sql.  HAND-RUN ONLY -- never applied by Invoke-MisMigrate.
--
-- R__30 adds two NEW procedures and changes nothing that already exists:
--
--     mis.usp_stage_rows_batch_fast        beside the shipped mis.usp_stage_rows_batch   (R__06)
--     mis.usp_stage_input_file_fast        beside the shipped mis.usp_stage_input_file   (R__08)
--
-- So applying R__30 is INERT: nothing calls either of them until a caller is deliberately repointed (the WF-0.1
-- n8n node's SQL text, or R__08 itself). Rolling it back therefore has two levels, and the FIRST one is usually
-- all that is wanted:
--
--   1. REPOINT THE CALLER BACK.  If a caller has been repointed, change it back to mis.usp_stage_rows_batch /
--      mis.usp_stage_input_file. Nothing else is needed -- the staged rows are the same rows either way (proved
--      cell for cell by tools/verify/r30_acceptance.py), so no staged data has to be re-loaded, re-counted or
--      reconciled, and no run already recorded becomes wrong.
--
--   2. REMOVE THE OBJECTS (below). Only once no caller references them. Deleting the R__30 file from
--      sql/repeatable/ does NOT drop them -- the migration runner has no DROP path -- which is why this script
--      exists.
--
-- Not one row of stg.sap_export_row, run.*, calc.* or out.* is touched by either level. No table is dropped (the
-- project's own rule, enforced by tests/test_sql_objects_static.py, is that a migration never drops a table --
-- this file is a hand-run script and still drops none).
-- =====================================================================================================================================

IF OBJECT_ID('mis.usp_stage_input_file_fast', 'P') IS NOT NULL DROP PROCEDURE mis.usp_stage_input_file_fast;
IF OBJECT_ID('mis.usp_stage_rows_batch_fast', 'P') IS NOT NULL DROP PROCEDURE mis.usp_stage_rows_batch_fast;
GO

-- The journal row has to go too, or Invoke-MisMigrate still believes the repeatable is applied and will not
-- re-create the procedures when R__30 is wanted again. The table is the runner's own journal; nothing business.
DELETE ctl.schema_migration WHERE kind = 'REPEATABLE' AND file_name = 'R__30_mis_sap_staging_fast.sql';
GO

SELECT shipped_batch = OBJECT_ID('mis.usp_stage_rows_batch', 'P'),
       shipped_file   = OBJECT_ID('mis.usp_stage_input_file', 'P'),
       fast_batch     = OBJECT_ID('mis.usp_stage_rows_batch_fast', 'P'),
       fast_file      = OBJECT_ID('mis.usp_stage_input_file_fast', 'P'),
       journal_rows   = (SELECT COUNT(*) FROM ctl.schema_migration WHERE kind = 'REPEATABLE' AND file_name = 'R__30_mis_sap_staging_fast.sql');
-- expected after this script: the two shipped procedures still have ids, the two _fast ones are NULL, journal 0.
GO
