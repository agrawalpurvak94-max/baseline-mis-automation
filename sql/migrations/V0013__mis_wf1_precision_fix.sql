-- V0013: widen the WF-1 monetary columns so no rounding happens BEFORE a tolerance comparison.
--
-- WHY. V0012 stored amounts as decimal(19,4). mis.fn_parse_decimal returns decimal(38,10), so every
-- value was rounded to 4 dp on the way in, and a RAW TB line sums 15 profit-centre amounts. Those
-- 15 roundings accumulate: measured against the client reference workbook the SQL worst absolute
-- variance came out as 0.0002 INR where the full-precision oracle gives 0.0000.
--
-- That contradicts the project's own rule, recorded on ref.parameter.monetary_round_decimals:
--     "rounding applies at the aggregation/output boundary only, never before a tolerance comparison"
-- and the approved policy basis EXACT_UNROUNDED (ref.tolerance_policy).
--
-- The 0.0002 discrepancy is far inside the INR 100 tolerance, so no verdict changed and no business
-- result was wrong. It is corrected anyway, because a reconciliation must compare unrounded values
-- for the comparison to mean what the policy says it means - and because a 15-term accumulation is
-- the kind of error that grows with data volume.
--
-- decimal(38,10) matches mis.fn_parse_decimal exactly, so parsing -> storing -> summing is lossless.

SET XACT_ABORT, NOCOUNT ON;
BEGIN TRAN;

-- amounts feeding the reconciliation sum
ALTER TABLE calc.wf1_raw_tb_unit ALTER COLUMN amount decimal(38,10) NOT NULL;

ALTER TABLE calc.wf1_raw_tb_line ALTER COLUMN bal_carryforward    decimal(38,10) NULL;
ALTER TABLE calc.wf1_raw_tb_line ALTER COLUMN debit_rept_period   decimal(38,10) NULL;
ALTER TABLE calc.wf1_raw_tb_line ALTER COLUMN credit_report_per   decimal(38,10) NULL;
ALTER TABLE calc.wf1_raw_tb_line ALTER COLUMN accumulated_balance decimal(38,10) NULL;
ALTER TABLE calc.wf1_raw_tb_line ALTER COLUMN total_k             decimal(38,10) NULL;
ALTER TABLE calc.wf1_raw_tb_line ALTER COLUMN total_from_tbcm     decimal(38,10) NULL;
ALTER TABLE calc.wf1_raw_tb_line ALTER COLUMN difference_m        decimal(38,10) NULL;

-- the reconciliation itself: unit_sum, K and the variance must all stay unrounded
ALTER TABLE calc.wf1_reconciliation ALTER COLUMN unit_sum_inr decimal(38,10) NOT NULL;
ALTER TABLE calc.wf1_reconciliation ALTER COLUMN total_k_inr  decimal(38,10) NOT NULL;
ALTER TABLE calc.wf1_reconciliation ALTER COLUMN variance_inr decimal(38,10) NOT NULL;

ALTER TABLE calc.wf1_result ALTER COLUMN worst_abs_variance_inr decimal(38,10) NULL;

-- assert the widening actually took effect
DECLARE @bad int = (
    SELECT COUNT(*)
    FROM sys.columns c
    JOIN sys.tables t ON t.object_id = c.object_id
    JOIN sys.schemas s ON s.schema_id = t.schema_id
    WHERE s.name = 'calc'
      AND ((t.name = 'wf1_raw_tb_unit'    AND c.name = 'amount')
        OR (t.name = 'wf1_reconciliation' AND c.name IN ('unit_sum_inr','total_k_inr','variance_inr')))
      AND (c.precision <> 38 OR c.scale <> 10)
);
IF @bad <> 0
    THROW 50230, N'V0013: a WF-1 reconciliation column is not decimal(38,10) - rounding before the tolerance comparison would remain possible.', 1;

COMMIT TRAN;
