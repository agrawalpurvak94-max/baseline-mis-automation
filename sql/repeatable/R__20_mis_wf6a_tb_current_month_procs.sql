-- R__20: WF-6A (Final Workbook Generation) -- the FIRST of the five brand-new worksheets the
-- forensic report (docs/migration/final-workbook-forensics.md Sec.4/5) found had never been
-- rendered by any phase's workbook builder: `TB Current month `. Added 2026-11-02.
--
-- NEW, additive object only. Touches no existing WF-1..WF-5 table, procedure, or validated
-- behaviour -- it only READS the already-validated, already-shipped calc.wf2_line / calc.wf2_unit
-- rows a terminal WF-2 run already produced (CLAUDE.md Sec.8: "do not modify WF-1, WF-2, or WF-3's
-- validated behaviour" -- this does not; it is a pure, read-only SELECT).
--
-- Why calc.wf2_line/calc.wf2_unit and not calc.wf1_line: WF-2 is the ON-PREM workflow whose own
-- domain concept IS "TB Current month" (CLAUDE.md Sec.5.2's own heading), already produces exactly
-- the GL-deduplicated (first-occurrence-wins), BS/PL-classified, 15-profit-centre-split row set
-- the original source `TB Current month ` tab's own formulas need (docs/migration/
-- final-workbook-forensics.md Sec.5: "GL-keyed VLOOKUP from RAW TB for BCF/Debit/Credit, 15-unit-
-- column VLOOKUP split") -- it was simply never rendered as a worksheet. This procedure renders
-- the SQL SHAPE only; every numeric cell in the actual worksheet is a live VLOOKUP formula against
-- the embedded RAW TB tab, never a value copied from this payload (the project's own standing
-- "formula tracing, not a pasted number" requirement, CLAUDE.md Sec.5.4) -- the cached values this
-- payload carries exist ONLY so the builder can set a correct cached value next to each formula
-- and so an independent recompute test can verify the formula text is right, exactly the same
-- division of labour as every prior phase's own SUMIFS-based tab.

-- ---- WF-6A final-workbook payload: TB Current month row/unit data from an already-terminal WF-2
--      run (PASS or WARN -- a WF-2 run that reached FAIL, RUNNING, or PENDING has no trustworthy
--      row set to publish from; fail closed rather than publish a partial/unvalidated TB). -------
CREATE OR ALTER PROCEDURE mis.usp_wf6a_prepare_tb_current_month_payload
    @wf2_run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @wf2_run_id)
        THROW 50700, N'mis.usp_wf6a_prepare_tb_current_month_payload: unknown run_id.', 1;

    IF NOT EXISTS (SELECT 1 FROM calc.wf2_result WHERE run_id = @wf2_run_id AND status IN ('PASS', 'WARN'))
        THROW 50701, N'mis.usp_wf6a_prepare_tb_current_month_payload: the given run_id has no WF-2 result in a trustworthy terminal state (PASS/WARN).', 1;

    DECLARE @tb_rows nvarchar(max);

    SELECT @tb_rows = (
        SELECT l.row_no,
               l.gl,
               l.gl_class,
               l.short_text,
               l.crcy,
               bal    = l.bal_carryforward,
               debit  = l.debit,
               credit = l.credit,
               units  = (SELECT u.position_no, amount = u.amount
                         FROM calc.wf2_unit u
                         WHERE u.run_id = l.run_id AND u.gl = l.gl
                         FOR JSON PATH, INCLUDE_NULL_VALUES)
        FROM calc.wf2_line l
        WHERE l.run_id = @wf2_run_id
        ORDER BY l.row_no
        FOR JSON PATH, INCLUDE_NULL_VALUES
    );

    SELECT wf2_run_id = @wf2_run_id,
           tb_rows    = ISNULL(@tb_rows, N'[]');
END
GO
