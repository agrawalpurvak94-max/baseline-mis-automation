-- V0030: PL USD Budget-side FX rate, stored centrally (ref.parameter), never a literal in a procedure or in Python.
-- PURELY ADDITIVE: one new row in an existing table, no existing object altered.
--
-- Client feedback (PL USD item 1, 2026-11-20): "In column C the foreign current rate will be separate, please don't
-- link with the same actual exchange rate." Confirmed by reading the client's own PL USD Budget-column formulas
-- directly (not cached values) across ALL SIX real months of 2026 data:
--   April:     C12  = +'PL INR '!C12/85*100
--   May:       E12  = +'PL INR '!E12/85*100
--   June:      G12  = +'PL INR '!G12/85*100
--   July:      I12  = +'PL INR '!I12/85*100
--   August:    K12  = +'PL INR '!K12/85*100
--   September: M12  = +'PL INR '!M12/85*100
-- The Budget-side rate is a literal constant, 85, identical in every single month -- a single fixed assumption set
-- once for the whole fiscal year, unlike the Actual-side rate (ref.parameter 'wf6_pl_usd_current_rate', V0023),
-- which genuinely changes month to month (92.4 / 93.3 / 93.6 / 93.68 / 93.88 / 93.92 across the same six months).
-- Owner-confirmed 2026-11-21: since it is fixed across every month of real data available, model it as fixed, not
-- monthly -- update this ONE row if Finance sets a different budgeted rate for a future fiscal year; no code change
-- needed either way.
--
-- Engine bug this enables fixing (services/mis_workbook_builder/mis_wf6a_pl_statements.py, R__22's
-- usp_wf6_prepare_workbook_payload, mis_wf6_finalize.py): the Budget-column conversion was wrongly reusing that
-- month's own ACTUAL rate cell instead of this fixed one.
--
-- Full detail: docs/migration/pl-usd-budget-fx-rate-fix.md

INSERT ref.parameter (param_name, param_value, source, approved_by, note) VALUES
 ('pl_usd_budget_rate', N'85',
  N'Client PL USD Budget-column formula (=PL INR/85*100 in column C/E/G/I/K/M), confirmed byte-identical across all 6 real client workbooks April-September 2026',
  N'owner (2026-11-21)',
  N'Fixed for FY26-27 -- a single assumption for the whole fiscal year, not monthly like the Actual rate (wf6_pl_usd_current_rate). Update this one row if Finance sets a different budgeted rate for a future year; no code change needed.');
GO
