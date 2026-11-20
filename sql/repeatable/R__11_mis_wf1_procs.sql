-- R__11: WF-1 (Inputs) procedures.
--
-- SQL owns durable state and the business ARITHMETIC. The 15 structural checks are produced by the
-- builder service and RECORDED here; the reconciliation is computed here, judged by the central
-- INR 100 policy via mis.usp_resolve_tolerance + mis.fn_within_tolerance (R__10), so no threshold
-- is hard-coded in this file.
--
-- Fail closed: a missing tolerance policy THROWs; a NULL verdict is never treated as a pass; a run
-- whose validation did not pass cannot be finished as PASS.

-- ---- open / route -----------------------------------------------------------------------------------------------------------------------
-- Idempotent intake. Returns the action the caller should take, in the style of usp_wf02_open:
--   RUN                -> proceed, a fresh result row is waiting
--   ALREADY_COMPLETED  -> this run already reached a terminal state; do nothing
CREATE OR ALTER PROCEDURE mis.usp_wf1_open
    @run_id              nvarchar(40),
    @reporting_period    nvarchar(40),
    @raw_tb_source_sheet nvarchar(120) = N'RAW TB',
    @budget_source_sheet nvarchar(120) = N'Budget 26-27',
    @source_kind         varchar(24)   = 'FIXTURE',
    @source_file         nvarchar(400) = NULL,
    @source_sha256       char(64)      = NULL,
    @config_version      nvarchar(40)  = NULL
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id)
        THROW 50220, N'mis.usp_wf1_open: unknown run_id - the run must be created first.', 1;

    IF @raw_tb_source_sheet IS NULL OR LTRIM(RTRIM(@raw_tb_source_sheet)) = N''
       OR @budget_source_sheet IS NULL OR LTRIM(RTRIM(@budget_source_sheet)) = N''
       OR @raw_tb_source_sheet = @budget_source_sheet
        THROW 50221, N'mis.usp_wf1_open: D-074 - source sheet names must be non-blank and distinct.', 1;

    DECLARE @existing varchar(12) = (SELECT status FROM calc.wf1_result WHERE run_id = @run_id);

    IF @existing IN ('PASS', 'REVIEW', 'FAIL')
    BEGIN
        SELECT run_id = @run_id, open_action = 'ALREADY_COMPLETED', status = @existing;
        RETURN;
    END

    DELETE calc.wf1_reconciliation WHERE run_id = @run_id;
    DELETE calc.wf1_raw_tb_unit    WHERE run_id = @run_id;
    DELETE calc.wf1_raw_tb_line    WHERE run_id = @run_id;
    DELETE calc.wf1_check          WHERE run_id = @run_id;
    DELETE stg.wf1_cell            WHERE run_id = @run_id;
    DELETE calc.wf1_result         WHERE run_id = @run_id;

    INSERT calc.wf1_result (run_id, reporting_period, config_version, raw_tb_source_sheet,
                            budget_source_sheet, source_file, source_sha256, source_kind, status)
    VALUES (@run_id, @reporting_period, @config_version, @raw_tb_source_sheet,
            @budget_source_sheet, @source_file, @source_sha256, @source_kind, 'RUNNING');

    -- run_id is returned here (not via a separate SELECT against calc.wf1_result in the caller)
    -- because mis_n8n_app holds EXECUTE ONLY on schema mis -- no direct table SELECT (B-07,
    -- INSPECT_B_mis_login_readonly.sql); a raw SELECT from n8n against calc.wf1_result was found to
    -- fail live with "SELECT permission was denied" (2026-10-26 live run).
    SELECT run_id = @run_id, open_action = 'RUN', status = 'RUNNING';
END
GO

-- ---- stage the source cells -------------------------------------------------------------------------------------------------------------
-- @cells_json: [{"s":"RAW_TB","r":6,"c":4,"v":"1100000"}, ...]  (blank cells are never sent;
-- absence means blank, which is how the executed JS treats them).
-- The BUILDER stays stateless: it parses the workbook and returns the cells, n8n passes them here.
-- That is the same split the deployed WF-0.1 v2 uses (Intake SAP Input -> Stage SAP Input).
CREATE OR ALTER PROCEDURE mis.usp_wf1_stage_cells
    @run_id     nvarchar(40),
    @cells_json nvarchar(max)
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf1_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50227, N'mis.usp_wf1_stage_cells: no RUNNING WF-1 result for this run - call mis.usp_wf1_open first.', 1;

    DELETE stg.wf1_cell WHERE run_id = @run_id;

    INSERT stg.wf1_cell (run_id, source_code, row_no, col_no, value_text)
    SELECT @run_id, j.s, j.r, j.c, j.v
    FROM OPENJSON(@cells_json) WITH (
        s varchar(10)   '$.s',
        r int           '$.r',
        c int           '$.c',
        v nvarchar(400) '$.v'
    ) j
    WHERE j.s IN ('RAW_TB','BUDGET') AND j.r IS NOT NULL AND j.c IS NOT NULL;

    DECLARE @n int = (SELECT COUNT(*) FROM stg.wf1_cell WHERE run_id = @run_id);
    IF @n = 0
        THROW 50228, N'mis.usp_wf1_stage_cells: no cells were staged - the source matrices were empty or malformed.', 1;

    -- No result set here (deliberately): the n8n node 'Stage Cells + Record Checks' runs this proc
    -- and mis.usp_wf1_record_checks in ONE batch, and a SQL Server batch surfaces each SELECT as a
    -- separate n8n item; a second item here left 'Validation Passed?' evaluating $json against
    -- whichever item happened to be current, splitting the two downstream branches across items in
    -- the same execution (found live, 2026-10-26). usp_wf1_record_checks's result set is the only
    -- one this node's caller needs (validation_ok), so it is now the batch's only SELECT.
END
GO

-- ---- record the structural checks -------------------------------------------------------------------------------------------------------
-- @checks_json: [{"check_order":1,"check_name":"T2_raw_tb_sheet_exists","ok":1,"detail":"..."}, ...]
CREATE OR ALTER PROCEDURE mis.usp_wf1_record_checks
    @run_id      nvarchar(40),
    @checks_json nvarchar(max)
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf1_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50222, N'mis.usp_wf1_record_checks: no RUNNING WF-1 result for this run - call mis.usp_wf1_open first.', 1;

    DELETE calc.wf1_check WHERE run_id = @run_id;

    INSERT calc.wf1_check (run_id, check_order, check_name, ok, detail)
    SELECT @run_id, j.check_order, j.check_name, j.ok, j.detail
    FROM OPENJSON(@checks_json) WITH (
        check_order tinyint       '$.check_order',
        check_name  varchar(60)   '$.check_name',
        ok          bit           '$.ok',
        detail      nvarchar(400) '$.detail'
    ) j;

    DECLARE @n int = (SELECT COUNT(*) FROM calc.wf1_check WHERE run_id = @run_id);
    IF @n <> 15
        THROW 50223, N'mis.usp_wf1_record_checks: expected exactly 15 structural checks (the executed WF-1 set).', 1;

    -- every failed check becomes a BLOCKING finding, so a failure can never be silent
    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source,
                        sheet_or_table, field, message)
    SELECT @run_id, 'WF-1', 'WF1_VALIDATE', c.check_order, 'WF1_CHECK_FAILED', 'BLOCKING', 'BUILDER',
           NULL, c.check_name,
           CONCAT(N'check ', c.check_name, N' failed: ', ISNULL(c.detail, N''))
    FROM calc.wf1_check c
    WHERE c.run_id = @run_id AND c.ok = 0;

    UPDATE calc.wf1_result
       SET validation_ok = CASE WHEN EXISTS (SELECT 1 FROM calc.wf1_check WHERE run_id = @run_id AND ok = 0)
                                THEN 0 ELSE 1 END
     WHERE run_id = @run_id;

    SELECT validation_ok = (SELECT validation_ok FROM calc.wf1_result WHERE run_id = @run_id),
           checks_recorded = @n,
           failed_checks = (SELECT COUNT(*) FROM calc.wf1_check WHERE run_id = @run_id AND ok = 0);
END
GO

-- ---- build the typed lines and the profit-centre split ----------------------------------------------------------------------------------
-- Derives gl_class with the EXECUTED rule (gl < 2999999 -> BS, else PL) and stores one row per
-- profit centre. Reads only staged cells, so it is replayable and idempotent.
CREATE OR ALTER PROCEDURE mis.usp_wf1_build_lines
    @run_id          nvarchar(40),
    @header_row      int = 5,
    @first_data_row  int = 6,
    @unit_first_col  int = 14
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf1_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50224, N'mis.usp_wf1_build_lines: no RUNNING WF-1 result for this run.', 1;

    DELETE calc.wf1_reconciliation WHERE run_id = @run_id;
    DELETE calc.wf1_raw_tb_unit    WHERE run_id = @run_id;
    DELETE calc.wf1_raw_tb_line    WHERE run_id = @run_id;

    ;WITH cell AS (
        SELECT row_no, col_no, value_text
        FROM stg.wf1_cell
        WHERE run_id = @run_id AND source_code = 'RAW_TB' AND row_no >= @first_data_row
    ),
    anchored AS (                       -- column D is the data-presence anchor
        SELECT DISTINCT row_no FROM cell WHERE col_no = 4 AND LTRIM(RTRIM(value_text)) <> N''
    )
    INSERT calc.wf1_raw_tb_line (run_id, row_no, nature, cocd, gl, short_text, crcy,
                                 bal_carryforward, debit_rept_period, credit_report_per,
                                 accumulated_balance, total_k, total_from_tbcm, difference_m, gl_class)
    SELECT @run_id,
           a.row_no,
           MAX(CASE WHEN c.col_no = 2  THEN c.value_text END),
           MAX(CASE WHEN c.col_no = 3  THEN c.value_text END),
           CAST(mis.fn_parse_decimal(MAX(CASE WHEN c.col_no = 4 THEN c.value_text END)) AS int),
           MAX(CASE WHEN c.col_no = 5  THEN c.value_text END),
           MAX(CASE WHEN c.col_no = 6  THEN c.value_text END),
           mis.fn_parse_decimal(MAX(CASE WHEN c.col_no = 7  THEN c.value_text END)),
           mis.fn_parse_decimal(MAX(CASE WHEN c.col_no = 8  THEN c.value_text END)),
           mis.fn_parse_decimal(MAX(CASE WHEN c.col_no = 9  THEN c.value_text END)),
           mis.fn_parse_decimal(MAX(CASE WHEN c.col_no = 10 THEN c.value_text END)),
           mis.fn_parse_decimal(MAX(CASE WHEN c.col_no = 11 THEN c.value_text END)),
           mis.fn_parse_decimal(MAX(CASE WHEN c.col_no = 12 THEN c.value_text END)),
           mis.fn_parse_decimal(MAX(CASE WHEN c.col_no = 13 THEN c.value_text END)),
           CASE WHEN CAST(mis.fn_parse_decimal(MAX(CASE WHEN c.col_no = 4 THEN c.value_text END)) AS int) < 2999999
                THEN 'BS' ELSE 'PL' END
    FROM anchored a
    JOIN cell c ON c.row_no = a.row_no
    GROUP BY a.row_no;

    INSERT calc.wf1_raw_tb_unit (run_id, row_no, profit_centre, position_no, amount)
    SELECT @run_id, l.row_no, pc.code, pc.position_no,
           ISNULL(mis.fn_parse_decimal(c.value_text), 0)
    FROM calc.wf1_raw_tb_line l
    JOIN ref.approved_profit_centre pc
      ON pc.version_id = (SELECT version_id FROM ref.ref_version
                          WHERE ref_type = 'approved_profit_centre' AND is_active = 1)
    LEFT JOIN stg.wf1_cell c
      ON c.run_id = @run_id AND c.source_code = 'RAW_TB'
     AND c.row_no = l.row_no AND c.col_no = @unit_first_col + pc.position_no - 1
    WHERE l.run_id = @run_id;

    DECLARE @rows int = (SELECT COUNT(*) FROM calc.wf1_raw_tb_line WHERE run_id = @run_id);
    UPDATE calc.wf1_result
       SET raw_data_rows = @rows,
           raw_last_row  = (SELECT MAX(row_no) FROM calc.wf1_raw_tb_line WHERE run_id = @run_id),
           bs_count      = (SELECT COUNT(*) FROM calc.wf1_raw_tb_line WHERE run_id = @run_id AND gl_class = 'BS'),
           pl_count      = (SELECT COUNT(*) FROM calc.wf1_raw_tb_line WHERE run_id = @run_id AND gl_class = 'PL')
     WHERE run_id = @run_id;

    SELECT lines = @rows,
           units = (SELECT COUNT(*) FROM calc.wf1_raw_tb_unit WHERE run_id = @run_id);
END
GO

-- ---- reconcile against the approved INR 100 policy --------------------------------------------------------------------------------------
-- variance = 0 for BS rows (workbook formula), else SUM(N:AB) - K. In RUPEES, so the policy value
-- applies directly. The threshold is resolved centrally; this procedure hard-codes nothing.
CREATE OR ALTER PROCEDURE mis.usp_wf1_reconcile
    @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf1_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50225, N'mis.usp_wf1_reconcile: no RUNNING WF-1 result for this run.', 1;

    DECLARE @tol decimal(19,6), @policy int;
    EXEC mis.usp_resolve_tolerance @scope = 'ALL', @tolerance_inr = @tol OUTPUT, @policy_id = @policy OUTPUT;

    DELETE calc.wf1_reconciliation WHERE run_id = @run_id;

    INSERT calc.wf1_reconciliation (run_id, row_no, gl, gl_class, unit_sum_inr, total_k_inr,
                                    variance_inr, tolerance_inr, policy_id, within_tolerance)
    SELECT l.run_id, l.row_no, l.gl, l.gl_class,
           u.unit_sum,
           ISNULL(l.total_k, 0),
           v.variance,
           @tol, @policy,
           ISNULL(mis.fn_within_tolerance(v.variance, @tol), 0)   -- NULL verdict -> NOT within (fail closed)
    FROM calc.wf1_raw_tb_line l
    CROSS APPLY (SELECT unit_sum = ISNULL((SELECT SUM(amount) FROM calc.wf1_raw_tb_unit
                                           WHERE run_id = l.run_id AND row_no = l.row_no), 0)) u
    CROSS APPLY (SELECT variance = CASE WHEN l.gl_class = 'BS' THEN 0
                                        ELSE u.unit_sum - ISNULL(l.total_k, 0) END) v
    WHERE l.run_id = @run_id;

    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source,
                        sheet_or_table, row_ref, field, actual_value, expected_value, message)
    SELECT @run_id, 'WF-1', 'WF1_RECONCILE', ROW_NUMBER() OVER (ORDER BY r.row_no),
           'WF1_RECON_BREACH', 'BLOCKING', 'SQL',
           N'RAW TB', r.row_no, N'AC',
           CAST(r.variance_inr AS nvarchar(40)),
           CONCAT(N'ABS(variance) <= ', CAST(r.tolerance_inr AS nvarchar(40))),
           CONCAT(N'GL ', r.gl, N' row ', r.row_no, N' variance ', CAST(r.variance_inr AS nvarchar(40)),
                  N' INR exceeds the approved tolerance ', CAST(r.tolerance_inr AS nvarchar(40)))
    FROM calc.wf1_reconciliation r
    WHERE r.run_id = @run_id AND r.within_tolerance = 0;

    DECLARE @breaches int = (SELECT COUNT(*) FROM calc.wf1_reconciliation WHERE run_id = @run_id AND within_tolerance = 0);
    UPDATE calc.wf1_result
       SET recon_breach_count = @breaches,
           worst_abs_variance_inr = (SELECT MAX(ABS(variance_inr)) FROM calc.wf1_reconciliation WHERE run_id = @run_id)
     WHERE run_id = @run_id;

    SELECT tolerance_inr = @tol, policy_id = @policy, breach_count = @breaches,
           rows_judged = (SELECT COUNT(*) FROM calc.wf1_reconciliation WHERE run_id = @run_id);
END
GO

-- ---- finish -----------------------------------------------------------------------------------------------------------------------------
-- Terminal state. PASS requires validation_ok = 1 AND no reconciliation breach. A run that failed
-- validation can only be FAIL: the procedure refuses to record PASS over a failed check.
CREATE OR ALTER PROCEDURE mis.usp_wf1_finish
    @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @ok bit, @breaches int;
    SELECT @ok = validation_ok, @breaches = recon_breach_count
    FROM calc.wf1_result WHERE run_id = @run_id;

    IF @ok IS NULL
        THROW 50226, N'mis.usp_wf1_finish: validation has not been recorded for this run.', 1;

    DECLARE @status varchar(12) =
        CASE WHEN @ok = 0 THEN 'FAIL'
             WHEN ISNULL(@breaches, 0) > 0 THEN 'FAIL'
             ELSE 'PASS' END;

    UPDATE calc.wf1_result SET status = @status WHERE run_id = @run_id;

    DECLARE @kind varchar(24) = (SELECT source_kind FROM calc.wf1_result WHERE run_id = @run_id);

    -- business_validated requires BOTH a real input AND a genuine PASS.
    --   real input  : SAP_EXPORT (from the SAP system) or CLIENT_WORKBOOK (an approved client file)
    --   genuine PASS: status = 'PASS', which already demands validation_ok = 1 and zero breaches
    -- REFERENCE_WORKBOOK and FIXTURE can NEVER be business validated, however clean the run is.
    -- run_id ADDED 2026-10-29 (WF-6 Sec.4.x, docs/migration/phase-8-wf6-offline.md): purely
    -- additive -- no existing column, value or business rule above changed. Without it, WF-6
    -- (which calls this workflow via Execute Workflow and never mints this run_id itself, since
    -- WF-1 mints its own) has no way to identify which calc.wf1_result row this execution
    -- produced, short of scraping by timestamp -- exactly the class of fragility this project
    -- avoids (see that doc Sec.2 on the Google run_id-scraping defect this is NOT repeating).
    SELECT run_id = @run_id,
           status = @status,
           validation_ok = @ok,
           recon_breach_count = ISNULL(@breaches, 0),
           source_kind = @kind,
           is_real_input = CAST(CASE WHEN @kind IN ('SAP_EXPORT','CLIENT_WORKBOOK') THEN 1 ELSE 0 END AS bit),
           business_validated = CAST(CASE WHEN @kind IN ('SAP_EXPORT','CLIENT_WORKBOOK')
                                            AND @status = 'PASS'
                                            AND @ok = 1
                                            AND ISNULL(@breaches, 0) = 0
                                          THEN 1 ELSE 0 END AS bit);
END
GO
