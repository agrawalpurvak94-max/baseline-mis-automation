-- V0036 rollback (hand-run, never by the migrator): removes ONLY the rows V0036 added. Run AFTER reverting R__14 to a copy without the
-- adj_pl_* adjustment rows (otherwise WF-4 still reads the keys, which then resolve to NULL = 0, harmlessly).
DELETE FROM ref.manual_entry_key_prefix WHERE prefix = N'adj\_pl\_';
DELETE FROM ref.parameter WHERE param_name LIKE N'wf4\_adj\_pl\_%' ESCAPE N'\';
-- the migration journal row is cleared by the operator so the file can be re-applied:
-- DELETE FROM ctl.schema_migration WHERE file_name = N'V0036__mis_pl_inr_line_adjustments.sql';
GO
