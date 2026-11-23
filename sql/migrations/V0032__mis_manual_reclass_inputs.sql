-- V0032 (2026-11-23): four OPTIONAL typed reclass inputs on the Manual Entries tab -- the amounts the client types straight into the AT formulas of
-- Direct COGS, Laboratory expenses, Forwarding / Distribution and R & D Expenses (Aug/Sep 2026: -37.55, -50, +75.1, -37.55 / +12.45).
-- Additive: only the default parameter rows. They are NOT in mis.fn_manual_required_keys(), so earlier input sets stay valid.
IF NOT EXISTS (SELECT 1 FROM ref.parameter WHERE param_name = N'wf4_reclass_cogs_direct_lakh')
INSERT ref.parameter (param_name, param_value, source, approved_by, note) VALUES
 ('wf4_reclass_cogs_direct_lakh', N'0', N'PL INR AT23 (e.g. -37.55 in Aug/Sep 2026)', N'Finance (owner decision 2026-11-23)', N'Optional typed reclass, cumulative YTD INR lakh added to the line; blank/0 = none. Entered on the Manual Entries tab.'),
 ('wf4_reclass_lab_lakh', N'0', N'PL INR AT34 (e.g. -50 in Sep 2026)', N'Finance (owner decision 2026-11-23)', N'Optional typed reclass, cumulative YTD INR lakh added to the line; blank/0 = none. Entered on the Manual Entries tab.'),
 ('wf4_reclass_forwarding_lakh', N'0', N'PL INR AT50 (e.g. +75.1 in Aug/Sep 2026)', N'Finance (owner decision 2026-11-23)', N'Optional typed reclass, cumulative YTD INR lakh added to the line; blank/0 = none. Entered on the Manual Entries tab.'),
 ('wf4_reclass_rd_expenses_lakh', N'0', N'PL INR AT52 (e.g. -37.55 Aug, +12.45 Sep 2026)', N'Finance (owner decision 2026-11-23)', N'Optional typed reclass, cumulative YTD INR lakh added to the line; blank/0 = none. Entered on the Manual Entries tab.');
GO
