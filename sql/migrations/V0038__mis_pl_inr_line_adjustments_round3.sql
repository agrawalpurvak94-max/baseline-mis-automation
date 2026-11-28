-- V0038 (2026-11-28, client feedback): one MORE optional PL INR line adjustment -- Manual Entries section E, same mechanism as
-- V0036/V0037, for PL INR row 15 "Other Operational Income" (ooi_other). Row 15 was missing from section E because it already
-- carried the EPCG (adj_ay13_lakh) and asset-sale (adj_ay22_lakh) reclasses; this adds a dedicated override ON TOP of them,
-- it does not touch or replace either reclass.
-- PURELY ADDITIVE: one new default parameter row (same shape as V0037). The 'adj\_pl\_' prefix row (V0036) already covers the new
-- key. The key is NOT in mis.fn_manual_required_keys(), so every earlier input set stays valid. Nothing is dropped or altered.
-- Rollback: sql/rollback/V0038_rollback.sql (hand-run).
IF NOT EXISTS (SELECT 1 FROM ref.parameter WHERE param_name = N'wf4_adj_pl_ooi_other_lakh')
INSERT ref.parameter (param_name, param_value, source, approved_by, note) VALUES
 ('wf4_adj_pl_ooi_other_lakh', N'0', N'PL INR AT adjustment - Other Operational Income', N'Finance (client feedback 2026-11-28)', N'Optional PL INR adjustment, cumulative YTD INR lakh ADDED to the line, on top of the existing EPCG / asset-sale reclasses; blank/0 = none. Entered on the Manual Entries tab, section E.');
GO
