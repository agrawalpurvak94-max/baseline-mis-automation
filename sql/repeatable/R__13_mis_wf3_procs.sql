-- R__13: WF-3 (Mapping + Currency + Budget Ingestion) procedures.
--
-- SQL owns durable state and the business ARITHMETIC: typed lines, exclusions, triple-carry
-- classification, currency conversion, budget normalisation, count-based reconciliation and run
-- lineage. n8n orchestrates only (a single consolidated mssql node calls all of these in sequence
-- -- see n8n/build_mis_wf3.py). Source of the shape: services/mis_workbook_builder/
-- mis_wf3_mapping.py (the offline oracle) and the EXECUTED Google WF-3 it documents.
--
-- Fail closed: an invalid FX rate THROWs rather than falling back to 1.00; a NULL verdict is never
-- treated as a pass; a run with an unmapped PL GL, a fractional GL, GL 3104000 present-but-wrong,
-- or a blocking budget key collision cannot be finished as PASS or PASS_WITH_WARNINGS.

-- ---- open / route (mirrors mis.usp_wf2_open) -------------------------------------------------------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf3_open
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
        THROW 50340, N'mis.usp_wf3_open: unknown run_id - the run must be created first.', 1;

    IF @raw_tb_source_sheet IS NULL OR LTRIM(RTRIM(@raw_tb_source_sheet)) = N''
       OR @budget_source_sheet IS NULL OR LTRIM(RTRIM(@budget_source_sheet)) = N''
        THROW 50341, N'mis.usp_wf3_open: raw_tb_source_sheet and budget_source_sheet must both be non-blank.', 1;

    DECLARE @existing varchar(20) = (SELECT status FROM calc.wf3_result WHERE run_id = @run_id);

    IF @existing IN ('PASS', 'PASS_WITH_WARNINGS', 'FAIL')
    BEGIN
        SELECT run_id = @run_id, open_action = 'ALREADY_COMPLETED', status = @existing;
        RETURN;
    END

    DELETE calc.wf3_budget_cell WHERE run_id = @run_id;
    DELETE calc.wf3_currency    WHERE run_id = @run_id;
    DELETE calc.wf3_mapping     WHERE run_id = @run_id;
    DELETE calc.wf3_line        WHERE run_id = @run_id;
    DELETE stg.wf3_cell         WHERE run_id = @run_id;
    DELETE calc.wf3_result      WHERE run_id = @run_id;

    INSERT calc.wf3_result (run_id, reporting_period, config_version, raw_tb_source_sheet,
                            budget_source_sheet, source_file, source_sha256, source_kind, status)
    VALUES (@run_id, @reporting_period, @config_version, @raw_tb_source_sheet,
            @budget_source_sheet, @source_file, @source_sha256, @source_kind, 'RUNNING');

    SELECT run_id = @run_id, open_action = 'RUN', status = 'RUNNING';
END
GO

-- ---- stage BOTH RAW_TB and BUDGET cells; the structural-validation gate is enforced HERE
--      (in SQL, not an n8n IF node) -- @validation_ok comes straight off the shared builder's own
--      HTTP response (the same 15-check gate WF-1/WF-2 already use), so a structurally invalid
--      input can never reach usp_wf3_build_lines. ------------------------------------------------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf3_stage_cells
    @run_id         nvarchar(40),
    @cells_json     nvarchar(max),
    @validation_ok  bit,
    -- Additive, disclosed (2026-11-04 five-month live test): default 1 preserves every
    -- already-validated run's exact prior behaviour. 0 is for real monthly RAW TB exports
    -- supplied with no separate Budget tab at all; downstream budget ingestion already
    -- tolerates an empty BUDGET cell set (0 rows), never fabricated.
    @require_budget bit = 1
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf3_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50342, N'mis.usp_wf3_stage_cells: no RUNNING WF-3 result for this run - call mis.usp_wf3_open first.', 1;

    IF ISNULL(@validation_ok, 0) = 0
        THROW 50343, N'mis.usp_wf3_stage_cells: the shared builder''s structural validation did not pass (validation_ok is false or NULL) - WF-3 cannot proceed on an unvalidated input (fail closed).', 1;

    DELETE stg.wf3_cell WHERE run_id = @run_id;

    INSERT stg.wf3_cell (run_id, source_code, row_no, col_no, value_text)
    SELECT @run_id, j.s, j.r, j.c, j.v
    FROM OPENJSON(@cells_json) WITH (
        s varchar(10)   '$.s',
        r int           '$.r',
        c int           '$.c',
        v nvarchar(400) '$.v'
    ) j
    WHERE j.s IN ('RAW_TB', 'BUDGET') AND j.r IS NOT NULL AND j.c IS NOT NULL;

    IF NOT EXISTS (SELECT 1 FROM stg.wf3_cell WHERE run_id = @run_id AND source_code = 'RAW_TB')
        THROW 50344, N'mis.usp_wf3_stage_cells: no RAW_TB cells were staged - the source matrix was empty or malformed.', 1;
    IF ISNULL(@require_budget, 1) = 1 AND NOT EXISTS (SELECT 1 FROM stg.wf3_cell WHERE run_id = @run_id AND source_code = 'BUDGET')
        THROW 50345, N'mis.usp_wf3_stage_cells: no BUDGET cells were staged - the source matrix was empty or malformed.', 1;
END
GO

-- ---- build one row per DISTINCT GL from RAW_TB (first occurrence wins) -------------------------------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf3_build_lines
    @run_id         nvarchar(40),
    @first_data_row int = 6
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf3_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50346, N'mis.usp_wf3_build_lines: no RUNNING WF-3 result for this run.', 1;

    DELETE calc.wf3_budget_cell WHERE run_id = @run_id;
    DELETE calc.wf3_currency    WHERE run_id = @run_id;
    DELETE calc.wf3_mapping     WHERE run_id = @run_id;
    DELETE calc.wf3_line        WHERE run_id = @run_id;

    SELECT row_no, col_no, value_text
    INTO #cell
    FROM stg.wf3_cell
    WHERE run_id = @run_id AND source_code = 'RAW_TB' AND row_no >= @first_data_row;

    SELECT c.row_no,
           gl_raw     = MAX(CASE WHEN c.col_no = 4 THEN mis.fn_parse_decimal(c.value_text) END),
           short_text = MAX(CASE WHEN c.col_no = 5 THEN c.value_text END),
           crcy       = MAX(CASE WHEN c.col_no = 6 THEN c.value_text END),
           bal        = ISNULL(MAX(CASE WHEN c.col_no = 7 THEN mis.fn_parse_decimal(c.value_text) END), 0),
           debit      = ISNULL(MAX(CASE WHEN c.col_no = 8 THEN mis.fn_parse_decimal(c.value_text) END), 0),
           credit     = ISNULL(MAX(CASE WHEN c.col_no = 9 THEN mis.fn_parse_decimal(c.value_text) END), 0)
    INTO #candidate
    FROM #cell c
    WHERE c.row_no IN (SELECT DISTINCT row_no FROM #cell WHERE col_no = 4 AND LTRIM(RTRIM(value_text)) <> N'')
    GROUP BY c.row_no;

    SELECT row_no, gl_raw, short_text, crcy, bal, debit, credit,
           gl = CAST(gl_raw AS int),
           rn = ROW_NUMBER() OVER (PARTITION BY CAST(gl_raw AS int) ORDER BY row_no)
    INTO #ranked
    FROM #candidate
    WHERE gl_raw IS NOT NULL AND gl_raw = FLOOR(gl_raw);

    INSERT calc.wf3_line (run_id, gl, row_no, gl_class, short_text, crcy, company_total)
    SELECT @run_id, r.gl, r.row_no,
           CASE WHEN r.gl < 2999999 THEN 'BS' ELSE 'PL' END,         -- the executed rule
           r.short_text, r.crcy, r.bal + r.debit - r.credit
    FROM #ranked r
    WHERE r.rn = 1;

    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source,
                        sheet_or_table, row_ref, field, actual_value, message)
    SELECT @run_id, 'WF-3', 'WF3_BUILD', ROW_NUMBER() OVER (ORDER BY r.row_no),
           'WF3_DUPLICATE_GL', 'WARNING', 'SQL', N'RAW TB', r.row_no, N'D',
           CAST(r.gl AS nvarchar(20)),
           CONCAT(N'GL ', r.gl, N' at row ', r.row_no, N' duplicates an earlier row for the same GL; the earlier row is the line of record')
    FROM #ranked r
    WHERE r.rn > 1;

    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source,
                        sheet_or_table, row_ref, field, actual_value, message)
    SELECT @run_id, 'WF-3', 'WF3_BUILD', ROW_NUMBER() OVER (ORDER BY f.row_no),
           'WF3_FRACTIONAL_GL', 'BLOCKING', 'SQL', N'RAW TB', f.row_no, N'D',
           CAST(f.gl_raw AS nvarchar(40)),
           CONCAT(N'row ', f.row_no, N' has a fractional GL (', CAST(f.gl_raw AS nvarchar(40)), N') - excluded, never truncated')
    FROM #candidate f
    WHERE f.gl_raw IS NOT NULL AND f.gl_raw <> FLOOR(f.gl_raw);

    UPDATE calc.wf3_result
       SET raw_tb_gl_count     = (SELECT COUNT(*) FROM calc.wf3_line WHERE run_id = @run_id),
           bs_gl_count         = (SELECT COUNT(*) FROM calc.wf3_line WHERE run_id = @run_id AND gl_class = 'BS'),
           pl_gl_count         = (SELECT COUNT(*) FROM calc.wf3_line WHERE run_id = @run_id AND gl_class = 'PL'),
           duplicate_gl_count  = (SELECT COUNT(*) FROM ctl.finding WHERE run_id = @run_id AND code = 'WF3_DUPLICATE_GL'),
           fractional_gl_count = (SELECT COUNT(*) FROM ctl.finding WHERE run_id = @run_id AND code = 'WF3_FRACTIONAL_GL')
     WHERE run_id = @run_id;
END
GO

-- ---- apply the one client-approved exclusion (D-053) BEFORE mapping --------------------------------------------------------------------------
-- ref.wf3_approved_exclusion's own schema (PK on gl, NOT NULL description/reason, a CHECK on
-- status) already guarantees config validity by construction -- there is no malformed-entry case
-- to validate at runtime the way the executed Google WF-3 has to for its JSON config.
CREATE OR ALTER PROCEDURE mis.usp_wf3_apply_exclusions
    @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf3_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50347, N'mis.usp_wf3_apply_exclusions: no RUNNING WF-3 result for this run.', 1;

    UPDATE l
       SET excluded = 1
    FROM calc.wf3_line l
    JOIN ref.wf3_approved_exclusion e ON e.gl = l.gl
    WHERE l.run_id = @run_id;

    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source,
                        sheet_or_table, row_ref, field, actual_value, message)
    SELECT @run_id, 'WF-3', 'WF3_EXCLUDE', ROW_NUMBER() OVER (ORDER BY l.gl), 'WF3_APPROVED_EXCLUSION',
           'INFO', 'SQL', N'RAW TB', l.row_no, N'D', CAST(l.gl AS nvarchar(20)),
           CONCAT(N'GL ', l.gl, N' (', e.description, N') excluded per client-approved business rule: ', e.reason)
    FROM calc.wf3_line l
    JOIN ref.wf3_approved_exclusion e ON e.gl = l.gl
    WHERE l.run_id = @run_id;

    UPDATE calc.wf3_result
       SET excluded_gl_count = (SELECT COUNT(*) FROM calc.wf3_line WHERE run_id = @run_id AND excluded = 1),
           exclusion_config_valid = 1       -- guaranteed by ref.wf3_approved_exclusion's own schema constraints
     WHERE run_id = @run_id;
END
GO

-- ---- triple-carry classification: operational (BS_PL_WORKBOOK, PRIMARY) decides MAPPED/UNMAPPED;
--      COA (ref.coa, PL-only enrichment) and REFERENCE_WORKBOOK_PL_TAB (PL-only, OQ-P2-01 carry)
--      are compared, logged, NEVER overriding. See mis_wf3_mapping.py's module docstring for why
--      BS_PL_WORKBOOK, not the reference tab, is the faithful reproduction of the executed Google
--      WF-3's own behaviour. --------------------------------------------------------------------------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf3_classify
    @run_id       nvarchar(40),
    @company_code varchar(10) = '1000'
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf3_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50348, N'mis.usp_wf3_classify: no RUNNING WF-3 result for this run.', 1;

    DELETE calc.wf3_mapping WHERE run_id = @run_id;

    DECLARE @v_bspl int = (SELECT version_id FROM ref.ref_version WHERE ref_type = 'pl_bs_mapping_bs_pl_workbook'      AND version_no = 1);
    DECLARE @v_ref  int = (SELECT version_id FROM ref.ref_version WHERE ref_type = 'pl_bs_mapping_reference_workbook' AND version_no = 1);
    DECLARE @v_coa  int = (SELECT version_id FROM ref.ref_version WHERE ref_type = 'coa'                              AND version_no = 1);
    IF @v_bspl IS NULL OR @v_ref IS NULL OR @v_coa IS NULL
        THROW 50349, N'mis.usp_wf3_classify: a required reference version row is missing - apply V0011/R__09 first.', 1;

    -- ad-hoc fallback (V0029, 2026-11-21): same convention as WF-2's usp_wf2_classify and WF-4's
    -- usp_wf4_build_facts -- a GL that post-dates the frozen BS_PL_WORKBOOK source file falls back
    -- to ref.gl_classification_override rather than blocking the whole run.
    INSERT calc.wf3_mapping (run_id, gl, mapping_status,
                             operational_main_grouping, operational_grouping,
                             coa_status, coa_main_grouping, coa_grouping,
                             reference_main_grouping, reference_grouping,
                             authority_disagreement, oq_p2_01_disagreement)
    SELECT @run_id, l.gl,
           CASE WHEN op.gl IS NULL AND ov.gl IS NULL THEN 'UNMAPPED' ELSE 'MAPPED' END,
           ISNULL(op.main_grouping, ov.main_grouping), ISNULL(op.grouping_name, ov.grouping_name),
           CASE WHEN l.gl_class <> 'PL' THEN NULL WHEN coa.gl IS NULL THEN 'NOT_IN_COA' ELSE 'PRESENT' END,
           coa.main_grouping, coa.grouping_name,
           ref.main_grouping, ref.grouping_name,
           CASE WHEN l.gl_class = 'PL' AND op.gl IS NOT NULL AND coa.gl IS NOT NULL
                     AND (op.main_grouping <> coa.main_grouping OR op.grouping_name <> coa.grouping_name)
                THEN 1 ELSE 0 END,
           CASE WHEN l.gl_class = 'PL' AND op.gl IS NOT NULL AND ref.gl IS NOT NULL
                     AND (op.main_grouping <> ref.main_grouping OR op.grouping_name <> ref.grouping_name)
                THEN 1 ELSE 0 END
    FROM calc.wf3_line l
    LEFT JOIN ref.pl_bs_mapping op
      ON op.version_id = @v_bspl AND op.source_authority = 'BS_PL_WORKBOOK'
     AND op.side = l.gl_class AND op.cocd = @company_code AND op.gl = l.gl
    LEFT JOIN ref.coa coa
      ON l.gl_class = 'PL' AND coa.version_id = @v_coa AND coa.cocd = @company_code AND coa.gl = l.gl
    LEFT JOIN ref.pl_bs_mapping ref
      ON l.gl_class = 'PL' AND ref.version_id = @v_ref AND ref.source_authority = 'REFERENCE_WORKBOOK_PL_TAB'
     AND ref.side = 'PL' AND ref.cocd = @company_code AND ref.gl = l.gl
    LEFT JOIN ref.gl_classification_override ov
      ON ov.company_code = @company_code AND ov.gl = l.gl AND ov.is_active = 1
    WHERE l.run_id = @run_id AND l.excluded = 0;

    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source,
                        sheet_or_table, row_ref, field, message)
    SELECT @run_id, 'WF-3', 'WF3_CLASSIFY', ROW_NUMBER() OVER (ORDER BY l.row_no),
           'WF3_UNMAPPED_PL_GL', 'BLOCKING', 'SQL', N'RAW TB', l.row_no, N'D',
           CONCAT(N'GL ', l.gl, N' is a PL GL with no row in the operational (BS_PL_WORKBOOK) mapping authority - UNMAPPED - never guessed - WF-3 FAIL')
    FROM calc.wf3_mapping m
    JOIN calc.wf3_line l ON l.run_id = m.run_id AND l.gl = m.gl
    WHERE m.run_id = @run_id AND m.mapping_status = 'UNMAPPED' AND l.gl_class = 'PL';

    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source,
                        sheet_or_table, row_ref, field, message)
    SELECT @run_id, 'WF-3', 'WF3_CLASSIFY', ROW_NUMBER() OVER (ORDER BY l.row_no),
           'WF3_UNMAPPED_BS_GL', 'WARNING', 'SQL', N'RAW TB', l.row_no, N'D',
           CONCAT(N'GL ', l.gl, N' is a BS GL with no row in the operational (BS_PL_WORKBOOK) mapping authority - informational, non-blocking')
    FROM calc.wf3_mapping m
    JOIN calc.wf3_line l ON l.run_id = m.run_id AND l.gl = m.gl
    WHERE m.run_id = @run_id AND m.mapping_status = 'UNMAPPED' AND l.gl_class = 'BS';

    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source,
                        sheet_or_table, row_ref, field, actual_value, expected_value, message)
    SELECT @run_id, 'WF-3', 'WF3_CLASSIFY', ROW_NUMBER() OVER (ORDER BY l.row_no),
           'WF3_AUTHORITY_DISAGREEMENT', 'WARNING', 'SQL', N'RAW TB', l.row_no, N'D',
           CONCAT(N'operational=', m.operational_main_grouping, N'/', m.operational_grouping),
           CONCAT(N'coa=', m.coa_main_grouping, N'/', m.coa_grouping),
           CONCAT(N'GL ', l.gl, N' operational-vs-COA text differs - operational value stands - not a WF-3 defect')
    FROM calc.wf3_mapping m
    JOIN calc.wf3_line l ON l.run_id = m.run_id AND l.gl = m.gl
    WHERE m.run_id = @run_id AND m.authority_disagreement = 1;

    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source,
                        sheet_or_table, row_ref, field, actual_value, expected_value, message)
    SELECT @run_id, 'WF-3', 'WF3_CLASSIFY', ROW_NUMBER() OVER (ORDER BY l.row_no),
           'WF3_OQ_P2_01_DISAGREEMENT', 'WARNING', 'SQL', N'RAW TB', l.row_no, N'D',
           CONCAT(N'operational=', m.operational_main_grouping, N'/', m.operational_grouping),
           CONCAT(N'reference_workbook=', m.reference_main_grouping, N'/', m.reference_grouping),
           CONCAT(N'GL ', l.gl, N' operational-vs-reference-workbook(D-062) text differs - OQ-P2-01 unresolved - operational value stands, NOT a WF-3 defect, awaiting the owner/Finance ruling')
    FROM calc.wf3_mapping m
    JOIN calc.wf3_line l ON l.run_id = m.run_id AND l.gl = m.gl
    WHERE m.run_id = @run_id AND m.oq_p2_01_disagreement = 1;

    UPDATE calc.wf3_result
       SET unmapped_pl_gl_count         = (SELECT COUNT(*) FROM calc.wf3_mapping m JOIN calc.wf3_line l ON l.run_id = m.run_id AND l.gl = m.gl WHERE m.run_id = @run_id AND m.mapping_status = 'UNMAPPED' AND l.gl_class = 'PL'),
           unmapped_bs_gl_count         = (SELECT COUNT(*) FROM calc.wf3_mapping m JOIN calc.wf3_line l ON l.run_id = m.run_id AND l.gl = m.gl WHERE m.run_id = @run_id AND m.mapping_status = 'UNMAPPED' AND l.gl_class = 'BS'),
           authority_disagreement_count = (SELECT COUNT(*) FROM calc.wf3_mapping WHERE run_id = @run_id AND authority_disagreement = 1),
           oq_p2_01_disagreement_count  = (SELECT COUNT(*) FROM calc.wf3_mapping WHERE run_id = @run_id AND oq_p2_01_disagreement = 1),
           gl_3104000_present = CASE WHEN EXISTS (SELECT 1 FROM calc.wf3_line WHERE run_id = @run_id AND gl = 3104000 AND excluded = 0) THEN 1 ELSE 0 END,
           gl_3104000_ok = (SELECT CASE WHEN NOT EXISTS (SELECT 1 FROM calc.wf3_line WHERE run_id = @run_id AND gl = 3104000 AND excluded = 0) THEN NULL
                                  ELSE CAST(MAX(CASE WHEN m.operational_main_grouping = 'Sales' AND m.operational_grouping = 'Other Operational Income Toll'
                                                 THEN 1 ELSE 0 END) AS bit) END
                            FROM calc.wf3_mapping m WHERE m.run_id = @run_id AND m.gl = 3104000)
     WHERE run_id = @run_id;
END
GO

-- ---- currency conversion: INR -> USD at the LOCKED POC rate (ref.parameter, never a literal) --------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf3_convert_currency
    @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf3_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50350, N'mis.usp_wf3_convert_currency: no RUNNING WF-3 result for this run.', 1;

    DELETE calc.wf3_currency WHERE run_id = @run_id;

    DECLARE @rate   decimal(19,6) = TRY_CONVERT(decimal(19,6), (SELECT param_value FROM ref.parameter WHERE param_name = 'wf3_fx_rate'));
    DECLARE @source varchar(24)   = (SELECT param_value FROM ref.parameter WHERE param_name = 'wf3_fx_source');
    DECLARE @rtype  varchar(24)   = (SELECT param_value FROM ref.parameter WHERE param_name = 'wf3_fx_rate_type');
    DECLARE @rate_ok bit = CASE WHEN @rate IS NOT NULL AND @rate > 0 THEN 1 ELSE 0 END;

    INSERT calc.wf3_currency (run_id, gl, source_currency, amount_inr, fx_rate, amount_usd, status)
    SELECT @run_id, l.gl, ISNULL(l.crcy, N'INR'), l.company_total, ISNULL(@rate, 0),
           CASE WHEN @rate_ok = 1 AND (l.crcy IS NULL OR UPPER(LTRIM(RTRIM(l.crcy))) IN (N'', N'INR'))
                THEN CAST(l.company_total / @rate AS decimal(19,2)) END,
           CASE WHEN @rate_ok = 0 THEN 'FX_RATE_INVALID'
                WHEN UPPER(LTRIM(RTRIM(ISNULL(l.crcy, N'INR')))) = N'USD' THEN 'ALREADY_USD'
                WHEN l.crcy IS NOT NULL AND UPPER(LTRIM(RTRIM(l.crcy))) NOT IN (N'', N'INR', N'USD') THEN 'UNKNOWN_SOURCE_CURRENCY'
                ELSE 'OK' END
    FROM calc.wf3_line l
    WHERE l.run_id = @run_id AND l.excluded = 0;

    UPDATE calc.wf3_result
       SET fx_source = @source, fx_rate = @rate, fx_rate_type = @rtype, fx_rate_ok = @rate_ok,
           currency_error_count = (SELECT COUNT(*) FROM calc.wf3_currency WHERE run_id = @run_id AND status <> 'OK')
     WHERE run_id = @run_id;
END
GO

-- ---- budget ingestion: normalise Budget 26-27, is_subtotal / join_eligible (D-054) -------------------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf3_ingest_budget
    @run_id          nvarchar(40),
    @first_data_row  int = 3,
    @ident_col       int = 2,
    @first_period_col int = 3,
    @company_code    varchar(10) = '1000'
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf3_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50351, N'mis.usp_wf3_ingest_budget: no RUNNING WF-3 result for this run.', 1;

    DELETE calc.wf3_budget_cell WHERE run_id = @run_id;

    SELECT row_no, col_no, value_text
    INTO #bcell
    FROM stg.wf3_cell
    WHERE run_id = @run_id AND source_code = 'BUDGET' AND row_no >= @first_data_row;

    SELECT row_no,
           label = LTRIM(RTRIM(MAX(CASE WHEN col_no = @ident_col THEN value_text END)))
    INTO #blabel
    FROM #bcell
    GROUP BY row_no;

    -- a "source row" has a non-blank label OR at least one non-blank period cell (the one stray
    -- zero-value row with a blank label is NOT discarded -- "nothing is discarded", D-054 context)
    SELECT DISTINCT row_no
    INTO #bsource
    FROM #bcell
    WHERE col_no >= @first_period_col AND LTRIM(RTRIM(value_text)) <> N''
    UNION
    SELECT row_no FROM #blabel WHERE ISNULL(label, N'') <> N'';

    DECLARE @periods TABLE (idx tinyint PRIMARY KEY, period nvarchar(20), colnum int, is_qfy bit);
    INSERT @periods VALUES
     (0,N'Apr''26',3,0),(1,N'May''26',4,0),(2,N'Jun''26',5,0),(3,N'Q1',6,1),
     (4,N'Jul''26',7,0),(5,N'Aug''26',8,0),(6,N'Sep''26',9,0),(7,N'Q2',10,1),
     (8,N'Oct''26',11,0),(9,N'Nov''26',12,0),(10,N'Dec''26',13,0),(11,N'Q3',14,1),
     (12,N'Jan''27',15,0),(13,N'Feb''27',16,0),(14,N'Mar''27',17,0),(15,N'Q4',18,1),
     (16,N'FY2026-27',19,1);

    INSERT calc.wf3_budget_cell (run_id, row_no, period_index, period, mis_line, company_code,
                                 amount_inr_lakh, is_subtotal, join_eligible, status)
    SELECT @run_id, s.row_no, p.idx, p.period, ISNULL(bl.label, N''), @company_code,
           mis.fn_parse_decimal(c.value_text),
           CASE WHEN p.is_qfy = 1 OR EXISTS (SELECT 1 FROM ref.wf3_budget_subtotal_label sl WHERE sl.label = bl.label) THEN 1 ELSE 0 END,
           CASE WHEN p.is_qfy = 0 AND NOT EXISTS (SELECT 1 FROM ref.wf3_budget_subtotal_label sl WHERE sl.label = bl.label)
                     AND ISNULL(bl.label, N'') <> N'' THEN 1 ELSE 0 END,
           CASE WHEN c.value_text IS NOT NULL AND LTRIM(RTRIM(c.value_text)) <> N'' AND mis.fn_parse_decimal(c.value_text) IS NULL THEN 'TEXT_BUDGET'
                WHEN c.value_text IS NULL OR LTRIM(RTRIM(c.value_text)) = N'' THEN 'BLANK_BUDGET'
                WHEN mis.fn_parse_decimal(c.value_text) = 0 THEN 'ZERO'
                WHEN mis.fn_parse_decimal(c.value_text) < 0 THEN 'NEGATIVE_BUDGET'
                ELSE 'OK' END
    FROM #bsource s
    LEFT JOIN #blabel bl ON bl.row_no = s.row_no
    CROSS JOIN @periods p
    LEFT JOIN #bcell c ON c.row_no = s.row_no AND c.col_no = p.colnum;

    -- duplicate/conflicting business key, scoped to join_eligible rows ONLY (D-054) -- the 5
    -- Sub-Total rows are entirely is_subtotal / not join_eligible and never reach this check.
    SELECT company_code, UPPER(mis_line) AS mis_line_u, period,
           cnt = COUNT(*), distinct_amounts = COUNT(DISTINCT amount_inr_lakh)
    INTO #budgetkeys
    FROM calc.wf3_budget_cell
    WHERE run_id = @run_id AND join_eligible = 1 AND mis_line <> N''
    GROUP BY company_code, UPPER(mis_line), period
    HAVING COUNT(*) > 1;

    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source,
                        sheet_or_table, field, actual_value, message)
    SELECT @run_id, 'WF-3', 'WF3_BUDGET', ROW_NUMBER() OVER (ORDER BY k.mis_line_u, k.period),
           CASE WHEN k.distinct_amounts > 1 THEN 'WF3_CONFLICTING_BUDGET_KEY' ELSE 'WF3_DUPLICATE_BUDGET_KEY' END,
           'BLOCKING', 'SQL', N'Budget 26-27', N'B',
           CONCAT(k.company_code, N'|', k.mis_line_u, N'|', k.period),
           CONCAT(N'business key ', k.company_code, N'|', k.mis_line_u, N'|', k.period, N' occurs ', k.cnt, N' times among join-eligible rows')
    FROM #budgetkeys k;

    UPDATE calc.wf3_result
       SET budget_source_rows          = (SELECT COUNT(*) FROM #bsource),
           budget_normalized_rows      = (SELECT COUNT(*) FROM calc.wf3_budget_cell WHERE run_id = @run_id),
           budget_join_eligible_rows   = (SELECT COUNT(*) FROM calc.wf3_budget_cell WHERE run_id = @run_id AND join_eligible = 1),
           budget_subtotal_rows        = (SELECT COUNT(*) FROM calc.wf3_budget_cell WHERE run_id = @run_id AND is_subtotal = 1),
           budget_duplicate_key_count  = (SELECT COUNT(*) FROM ctl.finding WHERE run_id = @run_id AND code = 'WF3_DUPLICATE_BUDGET_KEY'),
           budget_conflicting_key_count = (SELECT COUNT(*) FROM ctl.finding WHERE run_id = @run_id AND code = 'WF3_CONFLICTING_BUDGET_KEY')
     WHERE run_id = @run_id;
END
GO

-- ---- count-based reconciliation (mirrors the executed Google WF-3's own set-algebra checks --
--      these are internal-consistency invariants, never a monetary tolerance comparison; WF-3
--      owns no per-GL variance the way WF-1/WF-2 do). A breach here can only mean a genuine bug in
--      an earlier step; it is recorded as a BLOCKING finding, never silently ignored. -----------------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf3_reconcile
    @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf3_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50352, N'mis.usp_wf3_reconcile: no RUNNING WF-3 result for this run.', 1;

    DECLARE @total int, @included int, @excluded int, @mapped int, @unmapped int,
            @currency_total int, @currency_ok int, @currency_err int;

    SELECT @total = COUNT(*) FROM calc.wf3_line WHERE run_id = @run_id;
    SELECT @excluded = COUNT(*) FROM calc.wf3_line WHERE run_id = @run_id AND excluded = 1;
    SELECT @included = COUNT(*) FROM calc.wf3_line WHERE run_id = @run_id AND excluded = 0;
    SELECT @mapped = COUNT(*) FROM calc.wf3_mapping WHERE run_id = @run_id AND mapping_status = 'MAPPED';
    SELECT @unmapped = COUNT(*) FROM calc.wf3_mapping WHERE run_id = @run_id AND mapping_status = 'UNMAPPED';
    SELECT @currency_total = COUNT(*) FROM calc.wf3_currency WHERE run_id = @run_id;

    IF @total <> @included + @excluded
        INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source, message)
        VALUES (@run_id, 'WF-3', 'WF3_RECONCILE', 1, 'WF3_RECON_INCLUDED_EXCLUDED', 'BLOCKING', 'SQL',
                N'included + excluded <> total GL count - internal consistency breach');

    IF @included <> @mapped + @unmapped
        INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source, message)
        VALUES (@run_id, 'WF-3', 'WF3_RECONCILE', 2, 'WF3_RECON_MAPPED_UNMAPPED', 'BLOCKING', 'SQL',
                N'mapped + unmapped <> included GL count - internal consistency breach');

    IF @included <> @currency_total
        INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source, message)
        VALUES (@run_id, 'WF-3', 'WF3_RECONCILE', 3, 'WF3_RECON_CURRENCY_COVERAGE', 'BLOCKING', 'SQL',
                N'currency rows <> included GL count - internal consistency breach');
END
GO

-- ---- finish -------------------------------------------------------------------------------------------------------------------------------
-- Terminal state. FAIL on any unmapped PL GL, any fractional GL, GL 3104000 present-but-wrong, an
-- invalid FX rate, any blocking budget key collision, or any WF3_RECON_* breach. PASS_WITH_WARNINGS
-- (never FAIL) on a duplicate GL, an unmapped BS GL, any authority_disagreement/oq_p2_01_disagreement,
-- or a currency warning with no FAIL condition present. PASS otherwise.
CREATE OR ALTER PROCEDURE mis.usp_wf3_finish
    @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @unmapped_pl int, @unmapped_bs int, @fractional int, @duplicate int,
            @auth_disagree int, @oq_disagree int, @gl3104000_ok bit, @fx_ok bit,
            @currency_err int, @budget_dup int, @budget_conflict int, @recon_breaches int;

    SELECT @unmapped_pl = unmapped_pl_gl_count, @unmapped_bs = unmapped_bs_gl_count,
           @fractional = fractional_gl_count, @duplicate = duplicate_gl_count,
           @auth_disagree = authority_disagreement_count, @oq_disagree = oq_p2_01_disagreement_count,
           @gl3104000_ok = gl_3104000_ok, @fx_ok = fx_rate_ok, @currency_err = currency_error_count,
           @budget_dup = budget_duplicate_key_count, @budget_conflict = budget_conflicting_key_count
    FROM calc.wf3_result WHERE run_id = @run_id;

    SELECT @recon_breaches = COUNT(*) FROM ctl.finding
     WHERE run_id = @run_id AND code LIKE 'WF3_RECON_%';

    IF @unmapped_pl IS NULL
        THROW 50353, N'mis.usp_wf3_finish: classification has not been recorded for this run.', 1;
    IF @fx_ok IS NULL
        THROW 50354, N'mis.usp_wf3_finish: currency conversion has not been recorded for this run.', 1;
    IF @budget_dup IS NULL
        THROW 50355, N'mis.usp_wf3_finish: budget ingestion has not been recorded for this run.', 1;

    DECLARE @status varchar(20) =
        CASE WHEN ISNULL(@unmapped_pl, 0) > 0 OR ISNULL(@fractional, 0) > 0 OR @gl3104000_ok = 0
                  OR ISNULL(@fx_ok, 0) = 0 OR ISNULL(@budget_conflict, 0) > 0 OR ISNULL(@budget_dup, 0) > 0
                  OR ISNULL(@recon_breaches, 0) > 0
             THEN 'FAIL'
             WHEN ISNULL(@duplicate, 0) > 0 OR ISNULL(@unmapped_bs, 0) > 0 OR ISNULL(@auth_disagree, 0) > 0
                  OR ISNULL(@oq_disagree, 0) > 0 OR ISNULL(@currency_err, 0) > 0
             THEN 'PASS_WITH_WARNINGS'
             ELSE 'PASS' END;

    UPDATE calc.wf3_result SET status = @status WHERE run_id = @run_id;

    DECLARE @kind varchar(24) = (SELECT source_kind FROM calc.wf3_result WHERE run_id = @run_id);

    -- run_id ADDED 2026-10-29 (WF-6 Sec.4.x, docs/migration/phase-8-wf6-offline.md) -- additive
    -- only, same rationale as usp_wf1_finish's own identical addition.
    SELECT run_id = @run_id,
           status = @status,
           unmapped_pl_gl_count = ISNULL(@unmapped_pl, 0),
           unmapped_bs_gl_count = ISNULL(@unmapped_bs, 0),
           fractional_gl_count = ISNULL(@fractional, 0),
           duplicate_gl_count = ISNULL(@duplicate, 0),
           authority_disagreement_count = ISNULL(@auth_disagree, 0),
           oq_p2_01_disagreement_count = ISNULL(@oq_disagree, 0),
           gl_3104000_ok = @gl3104000_ok,
           fx_rate_ok = @fx_ok,
           currency_error_count = ISNULL(@currency_err, 0),
           budget_duplicate_key_count = ISNULL(@budget_dup, 0),
           budget_conflicting_key_count = ISNULL(@budget_conflict, 0),
           reconciliation_breach_count = ISNULL(@recon_breaches, 0),
           source_kind = @kind,
           is_real_input = CAST(CASE WHEN @kind IN ('SAP_EXPORT','CLIENT_WORKBOOK') THEN 1 ELSE 0 END AS bit),
           business_validated = CAST(CASE WHEN @kind IN ('SAP_EXPORT','CLIENT_WORKBOOK')
                                            AND @status IN ('PASS','PASS_WITH_WARNINGS')
                                            AND ISNULL(@unmapped_pl, 0) = 0 AND ISNULL(@fractional, 0) = 0
                                            AND ISNULL(@recon_breaches, 0) = 0
                                          THEN 1 ELSE 0 END AS bit);
END
GO
