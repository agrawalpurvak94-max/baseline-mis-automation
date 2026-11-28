-- V0037 rollback (hand-run, never by the migrator): removes ONLY the six rows V0037 added. Run AFTER reverting
-- R__14 to a copy without the new adj_pl_mfg_manpower_lakh/mfg_admin/sga_manpower/sga_sales_promo/
-- other_non_op_income/extraordinary_expenses adjustment rows (otherwise WF-4 still reads the keys, which then
-- resolve to NULL = 0, harmlessly). Does NOT touch the 'adj\_pl\_' prefix row or any of V0036's own rows.
DELETE FROM ref.parameter WHERE param_name IN (
    N'wf4_adj_pl_mfg_manpower_lakh', N'wf4_adj_pl_mfg_admin_lakh', N'wf4_adj_pl_sga_manpower_lakh',
    N'wf4_adj_pl_sga_sales_promo_lakh', N'wf4_adj_pl_other_non_op_income_lakh', N'wf4_adj_pl_extraordinary_expenses_lakh');
-- the migration journal row is cleared by the operator so the file can be re-applied:
-- DELETE FROM ctl.schema_migration WHERE file_name = N'V0037__mis_pl_inr_line_adjustments_round2.sql';
GO
