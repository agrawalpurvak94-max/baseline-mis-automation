-- V0038 rollback (hand-run, never by the migrator): removes ONLY the one row V0038 added. Run AFTER reverting R__14 to a copy
-- without the (N'ooi_other', 2, N'adj_pl_ooi_other_lakh', NULL, N'add') adjustment row (otherwise WF-4 still reads the key, which then
-- resolves to NULL = 0, harmlessly). Does NOT touch the 'adj\_pl\_' prefix row or any V0036/V0037 row.
DELETE FROM ref.parameter WHERE param_name = N'wf4_adj_pl_ooi_other_lakh';
-- the migration journal row is cleared by the operator so the file can be re-applied:
-- DELETE FROM ctl.schema_migration WHERE file_name = N'V0038__mis_pl_inr_line_adjustments_round3.sql';
GO
