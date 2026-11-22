-- ROLLBACK for V0030 (PL USD Budget-side FX rate parameter). Run by hand, ONLY after review. Never run by the migration runner.
--
-- Before removing this row, R__22's mis.usp_wf6_prepare_workbook_payload must first be reverted to a copy that does
-- not reference ref.parameter 'pl_usd_budget_rate' (kept at
-- rollback/2026-11-21_pl_usd_budget_rate/R__22_mis_wf6c_procs.ORIGINAL.sql), otherwise the next WF-6 Finalize run
-- returns NULL/blank for wf4_pl_usd_budget_rate instead of failing loudly. Re-apply that original file, THEN run
-- the statement below.
--
-- This is a single-row DELETE from a shared reference table, not a DROP TABLE, so it carries no schema-static-test
-- exception; still hand-run only, by this project's own convention.

DELETE ref.parameter WHERE param_name = N'pl_usd_budget_rate';
GO
-- the migration journal row is cleared by the operator so the file can be re-applied: DELETE FROM ctl.schema_migration WHERE file_name = N'V0030__mis_pl_usd_budget_rate.sql';
