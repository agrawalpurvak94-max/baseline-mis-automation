-- V0037 (2026-11-28): six MORE optional PL INR line adjustments -- Manual Entries section E, same mechanism as V0036
-- (2026-11-26), for six lines that already carried a DIFFERENT, shared manual adjustment (the HO-to-plant manpower
-- reclass, the asset-sale reclass, the Sales Promotion IC netting, the other-income GL adjustment): mfg_manpower,
-- mfg_admin, sga_manpower, sga_sales_promo, other_non_op_income, extraordinary_expenses. Client feedback
-- (2026-11-28): these rows looked "missing" because they had no DEDICATED override of their own, only the shared
-- one -- this adds the dedicated one ON TOP, exactly like every other section-E line; it does not touch or replace
-- the existing adjustment on any of these six lines.
-- PURELY ADDITIVE: six new default parameter rows (same shape as V0036). No new key prefix row is needed -- the
-- 'adj\_pl\_' prefix V0036 already inserted into ref.manual_entry_key_prefix covers these new keys too (same LIKE
-- pattern). The keys are NOT in mis.fn_manual_required_keys(), so every earlier input set stays valid. Nothing is
-- dropped or altered.
-- Rollback: sql/rollback/V0037_rollback.sql (hand-run).
IF NOT EXISTS (SELECT 1 FROM ref.parameter WHERE param_name = N'wf4_adj_pl_mfg_manpower_lakh')
INSERT ref.parameter (param_name, param_value, source, approved_by, note) VALUES
 ('wf4_adj_pl_mfg_manpower_lakh', N'0', N'PL INR AT adjustment - Manpower Cost (Manufacturing)', N'Finance (client feedback 2026-11-28)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line, on top of the existing HO-to-plant manpower reclass; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_mfg_admin_lakh', N'0', N'PL INR AT adjustment - Admin Overheads (Manufacturing)', N'Finance (client feedback 2026-11-28)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line, on top of the existing asset-sale reclass; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_sga_manpower_lakh', N'0', N'PL INR AT adjustment - Manpower Cost (Selling & Administrative)', N'Finance (client feedback 2026-11-28)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line, on top of the existing HO-to-plant manpower reclass; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_sga_sales_promo_lakh', N'0', N'PL INR AT adjustment - Sales Promotion', N'Finance (client feedback 2026-11-28)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line, on top of the existing Sales Promotion IC netting; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_other_non_op_income_lakh', N'0', N'PL INR AT adjustment - Other Non Operational Income', N'Finance (client feedback 2026-11-28)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line, on top of the existing other-income GL / asset-sale-profit reclasses; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_extraordinary_expenses_lakh', N'0', N'PL INR AT adjustment - Extraordinary Expenses', N'Finance (client feedback 2026-11-28)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line, on top of the existing asset-sale-loss reclasses; blank/0 = none. Entered on the Manual Entries tab, section E.');
GO
