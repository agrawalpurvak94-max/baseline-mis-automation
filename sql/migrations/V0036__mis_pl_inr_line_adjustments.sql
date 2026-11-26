-- V0036 (2026-11-26): optional PL INR line adjustments -- Manual Entries section E. One OPTIONAL input per PL INR DETAIL line that had no manual
-- input (20 lines; subtotal / KPI / zero lines get none). Cumulative YTD INR lakh, signed, ADDED to the engine value of that line (the
-- ref.wf4_pl_inr_adjustment rows come from R__14, generated); blank / 0 = no change.
-- PURELY ADDITIVE: default parameter rows (same shape as V0032) + one allowed key prefix (V0033 table). The keys are NOT in
-- mis.fn_manual_required_keys(), so every earlier input set stays valid. Nothing is dropped or altered.
-- Rollback: sql/rollback/V0036_rollback.sql (hand-run).
IF NOT EXISTS (SELECT 1 FROM ref.parameter WHERE param_name = N'wf4_adj_pl_direct_sales_inr_lakh')
INSERT ref.parameter (param_name, param_value, source, approved_by, note) VALUES
 ('wf4_adj_pl_direct_sales_inr_lakh', N'0', N'PL INR AT adjustment - Direct Sales INR', N'Finance (owner request 2026-11-26)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_direct_sales_usd_lakh', N'0', N'PL INR AT adjustment - Direct Sales USD', N'Finance (owner request 2026-11-26)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_ooi_rd_lakh', N'0', N'PL INR AT adjustment - Other Operational Income R & D', N'Finance (owner request 2026-11-26)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_ooi_toll_lakh', N'0', N'PL INR AT adjustment - Other Operational Income Toll', N'Finance (owner request 2026-11-26)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_ooi_export_lakh', N'0', N'PL INR AT adjustment - Other Operational Income export', N'Finance (owner request 2026-11-26)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_ooi_rmpm_lakh', N'0', N'PL INR AT adjustment - Other Operational Income RM & PM', N'Finance (owner request 2026-11-26)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_mfg_energy_lakh', N'0', N'PL INR AT adjustment - Energy Cost', N'Finance (owner request 2026-11-26)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_mfg_facility_lakh', N'0', N'PL INR AT adjustment - Facility Maintenance', N'Finance (owner request 2026-11-26)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_mfg_consumables_lakh', N'0', N'PL INR AT adjustment - General Consumables', N'Finance (owner request 2026-11-26)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_mfg_conversion_lakh', N'0', N'PL INR AT adjustment - Conversion Charges', N'Finance (owner request 2026-11-26)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_sga_communication_lakh', N'0', N'PL INR AT adjustment - Communication', N'Finance (owner request 2026-11-26)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_sga_utilities_lakh', N'0', N'PL INR AT adjustment - Utilities', N'Finance (owner request 2026-11-26)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_sga_legal_lakh', N'0', N'PL INR AT adjustment - Legal & Professional', N'Finance (owner request 2026-11-26)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_sga_admin_lakh', N'0', N'PL INR AT adjustment - Admin Overheads', N'Finance (owner request 2026-11-26)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_sga_travelling_lakh', N'0', N'PL INR AT adjustment - Travelling Expenses', N'Finance (owner request 2026-11-26)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_amortisation_lakh', N'0', N'PL INR AT adjustment - Amortisation', N'Finance (owner request 2026-11-26)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_fin_interest_lakh', N'0', N'PL INR AT adjustment - lnterest', N'Finance (owner request 2026-11-26)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_fin_bank_charges_lakh', N'0', N'PL INR AT adjustment - Bank Charges', N'Finance (owner request 2026-11-26)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_fin_fe_lakh', N'0', N'PL INR AT adjustment - FE', N'Finance (owner request 2026-11-26)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line; blank/0 = none. Entered on the Manual Entries tab, section E.'),
 ('wf4_adj_pl_tax_lakh', N'0', N'PL INR AT adjustment - Tax', N'Finance (owner request 2026-11-26)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line; blank/0 = none. Entered on the Manual Entries tab, section E.');
GO
IF NOT EXISTS (SELECT 1 FROM ref.manual_entry_key_prefix WHERE prefix = N'adj\_pl\_')
INSERT ref.manual_entry_key_prefix (prefix, description) VALUES
 (N'adj\_pl\_', N'Optional PL INR line adjustment (Manual Entries section E)');
GO
