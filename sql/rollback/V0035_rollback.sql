-- ROLLBACK for V0035 (force-supersede audit columns). Run by hand, ONLY after review. Never run by the
-- migration runner. mis.usp_run_supersede must first be reverted to its pre-V0035 copy (no @force parameter,
-- no reference to force_override/force_note) or this DROP COLUMN fails.

ALTER TABLE ctl.run_supersession DROP COLUMN IF EXISTS force_override, force_note;
GO
-- DELETE FROM ctl.schema_migration WHERE file_name = N'V0035__mis_run_supersede_force.sql';
