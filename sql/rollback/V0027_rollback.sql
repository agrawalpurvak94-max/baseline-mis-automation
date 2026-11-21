-- ROLLBACK for V0027 + R__25 (run supersession). Run by hand, in this order, ONLY after review. Never run by the migration runner.
--
-- 1. If R__23 was applied with the supersession exclusion, first re-apply the ORIGINAL R__23 (sha256 943aec7a4b6f...; a copy is kept
--    in rollback/2026-11-20_run_supersession/R__23_mis_wf6_pl_inr_history_procs.ORIGINAL.sql) - otherwise the history procedures
--    would fail at run time once the table below is gone.
-- 2. The tables hold the audit record of every superseded run. They refuse to drop while any row exists unless the operator confirms
--    that an export was taken:  SELECT * FROM ctl.run_supersession / ctl.run_supersession_run / ctl.run_replacement_link.
--
-- Dropping these tables is a DESTRUCTIVE act (the project rule forbids it in a migration, and tests/test_sql_objects_static.py enforces that).
DECLARE @exported_first bit = 0;       -- set to 1 only after the three tables have been exported
IF OBJECT_ID(N'ctl.run_supersession') IS NOT NULL AND EXISTS (SELECT 1 FROM ctl.run_supersession) AND @exported_first = 0
    THROW 50993, N'ctl.run_supersession holds recorded decisions. Export the three tables, then set @exported_first = 1.', 1;

IF OBJECT_ID(N'mis.usp_run_supersession_list') IS NOT NULL DROP PROCEDURE mis.usp_run_supersession_list;
IF OBJECT_ID(N'mis.usp_run_replacement_link') IS NOT NULL DROP PROCEDURE mis.usp_run_replacement_link;
IF OBJECT_ID(N'mis.usp_run_supersede') IS NOT NULL DROP PROCEDURE mis.usp_run_supersede;
GO
-- the append-only triggers must go before their tables can be emptied and dropped
IF OBJECT_ID(N'ctl.trg_run_replacement_link_immutable') IS NOT NULL DROP TRIGGER ctl.trg_run_replacement_link_immutable;
IF OBJECT_ID(N'ctl.trg_run_supersession_run_immutable') IS NOT NULL DROP TRIGGER ctl.trg_run_supersession_run_immutable;
IF OBJECT_ID(N'ctl.trg_run_supersession_immutable') IS NOT NULL DROP TRIGGER ctl.trg_run_supersession_immutable;
GO
IF OBJECT_ID(N'ctl.run_replacement_link') IS NOT NULL DROP TABLE ctl.run_replacement_link;
IF OBJECT_ID(N'ctl.run_supersession_run') IS NOT NULL DROP TABLE ctl.run_supersession_run;
IF OBJECT_ID(N'ctl.run_supersession') IS NOT NULL DROP TABLE ctl.run_supersession;
GO
-- the migration journal row is cleared by the operator so the file can be re-applied: DELETE FROM ctl.schema_migration WHERE file_name = N'V0027__mis_run_supersession.sql';
