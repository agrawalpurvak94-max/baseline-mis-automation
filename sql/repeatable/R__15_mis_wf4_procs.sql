-- R__15: WF-4 (Consolidated MIS Reporting Engine) procedures.
--
-- SQL owns durable state and the business ARITHMETIC: typed PL facts (classification + function
-- split + section), the 58-line PL INR hierarchy (components/adjustments/subtotals/KPIs,
-- actual + budget via the deterministic crosswalk), Mapping Pivot reconciliation, the 4-level
-- Budget waterfall, PL reconciliation and the status ladder. n8n orchestrates only. Source of the
-- shape: services/mis_workbook_builder/mis_wf4_reporting.py (the offline oracle, itself a direct
-- port of the Google oracle MIS Google/phase1/wf4_logic.py) and R__14's reference data.
--
-- Fail closed: every procedure THROWs if the run is not RUNNING; a budget line with no crosswalk
-- entry is reported explicitly (CLIENT_BUDGET_ZERO), never silently treated as unmapped.

-- ---- open (mirrors mis.usp_wf3_open) -----------------------------------------------------------------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf4_open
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
        THROW 50440, N'mis.usp_wf4_open: unknown run_id - the run must be created first.', 1;

    DECLARE @existing varchar(20) = (SELECT status FROM calc.wf4_result WHERE run_id = @run_id);

    IF @existing IN ('PASS', 'PASS_WITH_WARNINGS', 'FAIL')
    BEGIN
        SELECT run_id = @run_id, open_action = 'ALREADY_COMPLETED', status = @existing;
        RETURN;
    END

    -- 2026-11-22: a STANDALONE run of this stage is the newest successful run of its month and so becomes that month's HISTORY source
    -- (R__23). Refuse it, before anything is written, when the period already has a CURRENT published report (R__19 mis.fn_period_run_block).
    -- A child of a RUNNING master is not refused (no published report exists yet), a replacement after supersession is not refused, and a
    -- finished run re-opened above returns early. The RUNNING kind is deliberately not applied here: the child of the period's own master
    -- would trip it; usp_wf6_open serialises masters per period.
    DECLARE @period_block nvarchar(400) = mis.fn_period_run_block(@reporting_period, NULL);
    IF @period_block IS NOT NULL AND LEFT(@period_block, 14) = N'CURRENT_REPORT'
    BEGIN
        DECLARE @period_block_msg nvarchar(500) = N'mis.usp_wf4_open: ' + @period_block;
        THROW 50614, @period_block_msg, 1;
    END

    DELETE calc.wf4_pivot_check    WHERE run_id = @run_id;
    DELETE calc.wf4_pl_inr_result WHERE run_id = @run_id;
    DELETE calc.wf4_budget_cell    WHERE run_id = @run_id;
    DELETE calc.wf4_fact_unit      WHERE run_id = @run_id;
    DELETE calc.wf4_fact           WHERE run_id = @run_id;
    DELETE calc.wf4_unit           WHERE run_id = @run_id;
    DELETE calc.wf4_line           WHERE run_id = @run_id;
    DELETE stg.wf4_cell            WHERE run_id = @run_id;
    DELETE calc.wf4_result         WHERE run_id = @run_id;

    INSERT calc.wf4_result (run_id, reporting_period, config_version, raw_tb_source_sheet,
                            budget_source_sheet, source_file, source_sha256, source_kind, status)
    VALUES (@run_id, @reporting_period, @config_version, @raw_tb_source_sheet,
            @budget_source_sheet, @source_file, @source_sha256, @source_kind, 'RUNNING');

    SELECT run_id = @run_id, open_action = 'RUN', status = 'RUNNING';
END
GO

-- ---- stage BOTH RAW_TB and BUDGET cells; fail-closed structural gate (mirrors mis.usp_wf3_stage_cells) --------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf4_stage_cells
    @run_id        nvarchar(40),
    @cells_json    nvarchar(max),
    @validation_ok bit,
    -- Additive, disclosed (2026-11-04 five-month live test): default 1 preserves every
    -- already-validated run's exact prior behaviour (BUDGET cells still required). 0 is for real
    -- monthly RAW TB exports supplied with no separate Budget tab at all -- downstream budget
    -- figures then stay at their degenerate 0 (usp_wf4_ingest_budget/_reconcile already tolerate
    -- an empty BUDGET cell set without crashing), never fabricated.
    @require_budget bit = 1
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf4_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50441, N'mis.usp_wf4_stage_cells: no RUNNING WF-4 result for this run - call mis.usp_wf4_open first.', 1;
    IF ISNULL(@validation_ok, 0) = 0
        THROW 50442, N'mis.usp_wf4_stage_cells: the shared builder''s structural validation did not pass - WF-4 cannot proceed on an unvalidated input (fail closed).', 1;

    DELETE stg.wf4_cell WHERE run_id = @run_id;

    INSERT stg.wf4_cell (run_id, source_code, row_no, col_no, value_text)
    SELECT @run_id, j.s, j.r, j.c, j.v
    FROM OPENJSON(@cells_json) WITH (
        s varchar(10)   '$.s',
        r int           '$.r',
        c int           '$.c',
        v nvarchar(400) '$.v'
    ) j
    WHERE j.s IN ('RAW_TB', 'BUDGET') AND j.r IS NOT NULL AND j.c IS NOT NULL;

    IF NOT EXISTS (SELECT 1 FROM stg.wf4_cell WHERE run_id = @run_id AND source_code = 'RAW_TB')
        THROW 50443, N'mis.usp_wf4_stage_cells: no RAW_TB cells were staged.', 1;
    IF ISNULL(@require_budget, 1) = 1 AND NOT EXISTS (SELECT 1 FROM stg.wf4_cell WHERE run_id = @run_id AND source_code = 'BUDGET')
        THROW 50444, N'mis.usp_wf4_stage_cells: no BUDGET cells were staged.', 1;
END
GO

-- ---- build one row per DISTINCT GL from RAW_TB (both BS and PL; mirrors mis.usp_wf3_build_lines) --------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf4_build_lines
    @run_id         nvarchar(40),
    @first_data_row int = 6,
    @unit_first_col int = 14
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf4_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50445, N'mis.usp_wf4_build_lines: no RUNNING WF-4 result for this run.', 1;

    DELETE calc.wf4_fact_unit WHERE run_id = @run_id;
    DELETE calc.wf4_fact      WHERE run_id = @run_id;
    DELETE calc.wf4_unit      WHERE run_id = @run_id;
    DELETE calc.wf4_line      WHERE run_id = @run_id;

    SELECT row_no, col_no, value_text
    INTO #cell
    FROM stg.wf4_cell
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

    INSERT calc.wf4_line (run_id, gl, row_no, gl_class, short_text, crcy, company_total)
    SELECT @run_id, r.gl, r.row_no,
           CASE WHEN r.gl < 2999999 THEN 'BS' ELSE 'PL' END,
           r.short_text, r.crcy, r.bal + r.debit - r.credit
    FROM #ranked r
    WHERE r.rn = 1;

    INSERT calc.wf4_unit (run_id, gl, profit_centre, position_no, amount)
    SELECT @run_id, l.gl, pc.code, pc.position_no,
           ISNULL(mis.fn_parse_decimal(c.value_text), 0)
    FROM calc.wf4_line l
    JOIN ref.approved_profit_centre pc
      ON pc.version_id = (SELECT version_id FROM ref.ref_version WHERE ref_type = 'approved_profit_centre' AND is_active = 1)
    LEFT JOIN stg.wf4_cell c
      ON c.run_id = @run_id AND c.source_code = 'RAW_TB' AND c.row_no = l.row_no
     AND c.col_no = @unit_first_col + pc.position_no - 1
    WHERE l.run_id = @run_id;

    UPDATE calc.wf4_result
       SET pl_fact_count = (SELECT COUNT(*) FROM calc.wf4_line WHERE run_id = @run_id AND gl_class = 'PL')
     WHERE run_id = @run_id;
END
GO

-- ---- classify + build the REPORTING FACTS (operational mapping = BS_PL_WORKBOOK, the authority
--      already confirmed working -- docs/migration/pl-classification-working-authority.md);
--      function split = ref.function_unit variant CLIENT_WORKBOOK (CHANGED 2026-11-23, owner decision,
--      OQ-P2-02 resolved: "follow what the client does" -- the five units the Google config called dormant
--      (1120/1150/1460/1715/1799) are Manufacturing in the client's own Current month PL, and their TB check
--      PL INR AT101 is 0 only that way). The old GOOGLE_CONFIG variant stays in ref.function_unit for audit. ------------------------------------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf4_build_facts
    @run_id          nvarchar(40),
    @company_code    varchar(10) = '1000',
    @function_variant varchar(24) = 'CLIENT_WORKBOOK'
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf4_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50446, N'mis.usp_wf4_build_facts: no RUNNING WF-4 result for this run.', 1;

    DELETE calc.wf4_fact_unit WHERE run_id = @run_id;
    DELETE calc.wf4_fact      WHERE run_id = @run_id;

    DECLARE @v_bspl int = (SELECT version_id FROM ref.ref_version WHERE ref_type = 'pl_bs_mapping_bs_pl_workbook' AND version_no = 1);
    IF @v_bspl IS NULL
        THROW 50447, N'mis.usp_wf4_build_facts: the BS_PL_WORKBOOK reference version is missing - apply V0011/R__09 first.', 1;

    -- operational classification: PL lines only (WF-4's own scope, matching the executed Google WF-4)
    -- ad-hoc fallback (V0029, 2026-11-21): same convention as WF-2's usp_wf2_classify -- a GL that
    -- post-dates the frozen BS_PL_WORKBOOK source file falls back to ref.gl_classification_override
    -- rather than being silently dropped from every section (its contribution was invisibly 0 before,
    -- which happened to be correct for GL 5501990's net-0 balance, but is not something to rely on).
    SELECT l.gl, l.row_no, l.company_total,
           ISNULL(op.main_grouping, ov.main_grouping) AS op_main,
           ISNULL(op.grouping_name, ov.grouping_name) AS op_mapping
    INTO #classified
    FROM calc.wf4_line l
    LEFT JOIN ref.pl_bs_mapping op
      ON op.version_id = @v_bspl AND op.source_authority = 'BS_PL_WORKBOOK'
     AND op.side = 'PL' AND op.cocd = @company_code AND op.gl = l.gl
    LEFT JOIN ref.gl_classification_override ov
      ON ov.company_code = @company_code AND ov.gl = l.gl AND ov.is_active = 1
    WHERE l.run_id = @run_id AND l.gl_class = 'PL';

    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source,
                        sheet_or_table, row_ref, field, message)
    SELECT @run_id, 'WF-4', 'WF4_CLASSIFY', ROW_NUMBER() OVER (ORDER BY c.row_no),
           'WF4_UNMAPPED_PL_GL', 'BLOCKING', 'SQL', N'RAW TB', c.row_no, N'D',
           CONCAT(N'GL ', c.gl, N' is a PL GL with no row in the operational (BS_PL_WORKBOOK) mapping authority - UNMAPPED - WF-4 FAIL')
    FROM #classified c
    WHERE c.op_main IS NULL;

    DECLARE @section_sign TABLE (section nvarchar(60) PRIMARY KEY, sign smallint);
    INSERT @section_sign SELECT section_name, section_sign FROM ref.section_map;

    -- section() : from op_main via ref.section_map's main_grouping key (D-062, never COA)
    SELECT c.gl, c.row_no, c.company_total, c.op_main, c.op_mapping,
           section = ISNULL(sm.section_name, N'UNMAPPED')
    INTO #sectioned
    FROM #classified c
    LEFT JOIN ref.section_map sm ON sm.main_grouping = c.op_main
    WHERE c.op_main IS NOT NULL;

    -- GL-level function-split overrides (client feedback 2026-11-20, OBR-10/OBR-11, ref.wf4_gl_function_override /
    -- V0028): the client hand-overrides the SGNA/Manufacturing/R&D split for two specific GLs in their own
    -- "Current month PL" sheet every month (confirmed identical April through August 2026) -- this moves the
    -- SQL-computed amounts the SAME way before the lakh columns are set, so the cached figure here matches the
    -- formula services/mis_workbook_builder/mis_wf4_workbook.py writes for these two GLs. See
    -- docs/migration/wf4-wf5-function-reclass-obr10-obr11-fix.md.
    INSERT calc.wf4_fact (run_id, gl, company_code, section, op_main, op_mapping, report_sign,
                          sgna_lakh, manufacturing_lakh, rd_lakh, tbl_lakh, split_sum_lakh,
                          total_lakh, diff_lakh)
    SELECT @run_id, s.gl, @company_code, s.section, s.op_main, s.op_mapping,
           ISNULL(ss.sign, 1),
           CASE WHEN s.section = N'Operating Expenses' THEN
               (ISNULL(sgna.amt, 0) * (1 - ov.sgna_to_rd - ov.sgna_to_mfg) + ISNULL(mfg.amt, 0) * ov.mfg_to_sgna + ISNULL(rd.amt, 0) * ov.rd_to_sgna) / 100000.0
           ELSE 0 END,
           CASE WHEN s.section = N'Operating Expenses' THEN
               (ISNULL(mfg.amt, 0) * (1 - ov.mfg_to_sgna - ov.mfg_to_rd) + ISNULL(sgna.amt, 0) * ov.sgna_to_mfg + ISNULL(rd.amt, 0) * ov.rd_to_mfg) / 100000.0
           ELSE 0 END,
           CASE WHEN s.section = N'Operating Expenses' THEN
               (ISNULL(rd.amt, 0) * (1 - ov.rd_to_sgna - ov.rd_to_mfg) + ISNULL(sgna.amt, 0) * ov.sgna_to_rd + ISNULL(mfg.amt, 0) * ov.mfg_to_rd) / 100000.0
           ELSE 0 END,
           s.company_total / 100000.0,
           CASE WHEN s.section = N'Operating Expenses' THEN (ISNULL(sgna.amt, 0) + ISNULL(mfg.amt, 0) + ISNULL(rd.amt, 0)) / 100000.0 ELSE 0 END,
           ISNULL(tot.amt, 0) / 100000.0,
           s.company_total / 100000.0 - ISNULL(tot.amt, 0) / 100000.0
    FROM #sectioned s
    LEFT JOIN @section_sign ss ON ss.section = s.section
    -- RD override: mapping = 'R & D Expenses' folds the WHOLE split into RD (mfg=sgna=0)
    OUTER APPLY (SELECT amt = SUM(u.amount) FROM calc.wf4_unit u
                 JOIN ref.function_unit fu ON fu.variant = @function_variant AND fu.profit_centre = u.profit_centre AND fu.function_code = 'MANUFACTURING'
                 WHERE u.run_id = @run_id AND u.gl = s.gl AND s.op_mapping <> N'R & D Expenses') mfg
    OUTER APPLY (SELECT amt = SUM(u.amount) FROM calc.wf4_unit u
                 JOIN ref.function_unit fu ON fu.variant = @function_variant AND fu.profit_centre = u.profit_centre AND fu.function_code = 'SGNA'
                 WHERE u.run_id = @run_id AND u.gl = s.gl AND s.op_mapping <> N'R & D Expenses') sgna
    OUTER APPLY (SELECT amt = SUM(u.amount) FROM calc.wf4_unit u
                 WHERE u.run_id = @run_id AND u.gl = s.gl
                   AND (
                        (s.op_mapping = N'R & D Expenses' AND u.profit_centre IN (SELECT profit_centre FROM ref.function_unit WHERE variant = @function_variant AND function_code IN ('MANUFACTURING','SGNA','RD')))
                        OR (s.op_mapping <> N'R & D Expenses' AND u.profit_centre IN (SELECT profit_centre FROM ref.function_unit WHERE variant = @function_variant AND function_code = 'RD'))
                       )) rd
    OUTER APPLY (SELECT amt = SUM(u.amount) FROM calc.wf4_unit u WHERE u.run_id = @run_id AND u.gl = s.gl) tot
    OUTER APPLY (SELECT
                   sgna_to_rd  = ISNULL((SELECT SUM(move_fraction) FROM ref.wf4_gl_function_override WHERE gl = s.gl AND company_code = @company_code AND move_from_function = 'SGNA' AND move_to_function = 'RD'), 0),
                   sgna_to_mfg = ISNULL((SELECT SUM(move_fraction) FROM ref.wf4_gl_function_override WHERE gl = s.gl AND company_code = @company_code AND move_from_function = 'SGNA' AND move_to_function = 'MANUFACTURING'), 0),
                   -- Sales Promotion (client rule, 2026-11-23): their Current month PL has F = SUM(L:Z), G = 0, H = 0 for every Sales
                   -- Promotlon GL (6100100, 6101120) -- the whole grouping is SGNA, so Manufacturing and R&D move 100% to SGNA.
                   mfg_to_sgna = CASE WHEN s.op_mapping = N'Sales Promotlon' THEN 1 ELSE
                                 ISNULL((SELECT SUM(move_fraction) FROM ref.wf4_gl_function_override WHERE gl = s.gl AND company_code = @company_code AND move_from_function = 'MANUFACTURING' AND move_to_function = 'SGNA'), 0) END,
                   mfg_to_rd   = ISNULL((SELECT SUM(move_fraction) FROM ref.wf4_gl_function_override WHERE gl = s.gl AND company_code = @company_code AND move_from_function = 'MANUFACTURING' AND move_to_function = 'RD'), 0),
                   rd_to_sgna  = CASE WHEN s.op_mapping = N'Sales Promotlon' THEN 1 ELSE
                                 ISNULL((SELECT SUM(move_fraction) FROM ref.wf4_gl_function_override WHERE gl = s.gl AND company_code = @company_code AND move_from_function = 'RD' AND move_to_function = 'SGNA'), 0) END,
                   rd_to_mfg   = ISNULL((SELECT SUM(move_fraction) FROM ref.wf4_gl_function_override WHERE gl = s.gl AND company_code = @company_code AND move_from_function = 'RD' AND move_to_function = 'MANUFACTURING'), 0)
                ) ov;

    -- disclose every GL this run actually overrode (INFO, non-blocking -- same pattern as every other ctl.finding insert in this proc)
    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source,
                        sheet_or_table, row_ref, field, message)
    SELECT @run_id, 'WF-4', 'WF4_CLASSIFY', 1000 + ROW_NUMBER() OVER (ORDER BY o.gl, o.move_from_function),
           'WF4_GL_FUNCTION_OVERRIDE_APPLIED', 'INFO', 'SQL', N'Current month PL', NULL, N'F/G/H',
           CONCAT(N'GL ', o.gl, N' (', o.obr, N'): ', o.move_from_function, N' -> ', o.move_to_function,
                  N' applied per client''s own hand-overridden formula - ', o.evidence)
    FROM ref.wf4_gl_function_override o
    JOIN #sectioned s ON s.gl = o.gl AND s.section = N'Operating Expenses'
    WHERE o.company_code = @company_code;

    INSERT calc.wf4_fact_unit (run_id, gl, profit_centre, amount_lakh)
    SELECT @run_id, u.gl, u.profit_centre, u.amount / 100000.0
    FROM calc.wf4_unit u
    JOIN calc.wf4_fact f ON f.run_id = @run_id AND f.gl = u.gl
    WHERE u.run_id = @run_id;

    UPDATE calc.wf4_result
       SET pl_fact_count = (SELECT COUNT(*) FROM calc.wf4_fact WHERE run_id = @run_id),
           unmapped_pl_gl_count = (SELECT COUNT(*) FROM ctl.finding WHERE run_id = @run_id AND code = 'WF4_UNMAPPED_PL_GL'),
           function_split_dropped_lakh = (SELECT ISNULL(SUM(tbl_lakh - split_sum_lakh), 0) FROM calc.wf4_fact WHERE run_id = @run_id AND section = N'Operating Expenses')
     WHERE run_id = @run_id;
END
GO

-- ---- budget ingestion (WF-4's own copy of the D-054 is_subtotal/join_eligible rule; mirrors
--      mis.usp_wf3_ingest_budget). join_eligible is kept for structural parity/audit only -- WF-4's
--      OWN consumption filter (mis.usp_wf4_build_pl_inr) is period-based, not join_eligible-gated
--      (row 25 "Total IC Sale" is a subtotal row the crosswalk explicitly targets by row number). ---------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf4_ingest_budget
    @run_id           nvarchar(40),
    @first_data_row   int = 3,
    @ident_col        int = 2,
    @first_period_col int = 3
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf4_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50448, N'mis.usp_wf4_ingest_budget: no RUNNING WF-4 result for this run.', 1;

    DELETE calc.wf4_budget_cell WHERE run_id = @run_id;

    SELECT row_no, col_no, value_text
    INTO #bcell
    FROM stg.wf4_cell
    WHERE run_id = @run_id AND source_code = 'BUDGET' AND row_no >= @first_data_row;

    SELECT row_no, label = LTRIM(RTRIM(MAX(CASE WHEN col_no = @ident_col THEN value_text END)))
    INTO #blabel
    FROM #bcell
    GROUP BY row_no;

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

    INSERT calc.wf4_budget_cell (run_id, row_no, period_index, period, mis_line, amount_inr_lakh,
                                 is_subtotal, join_eligible)
    SELECT @run_id, s.row_no, p.idx, p.period, ISNULL(bl.label, N''),
           mis.fn_parse_decimal(c.value_text),
           CASE WHEN p.is_qfy = 1 OR EXISTS (SELECT 1 FROM ref.wf3_budget_subtotal_label sl WHERE sl.label = bl.label) THEN 1 ELSE 0 END,
           CASE WHEN p.is_qfy = 0 AND NOT EXISTS (SELECT 1 FROM ref.wf3_budget_subtotal_label sl WHERE sl.label = bl.label)
                     AND ISNULL(bl.label, N'') <> N'' THEN 1 ELSE 0 END
    FROM #bsource s
    LEFT JOIN #blabel bl ON bl.row_no = s.row_no
    CROSS JOIN @periods p
    LEFT JOIN #bcell c ON c.row_no = s.row_no AND c.col_no = p.colnum;
END
GO

-- ---- the PL INR engine: 58 lines, actual + budget, in strict dependency order. -----------------------------------------------------------------
-- Pass order (matches services/mis_workbook_builder/mis_wf4_reporting.py aggregate_pl_inr exactly):
--   ACTUAL:  1 zero/hardcode-only/component DETAIL bases -> 2 hardcode adjustments -> 3 line
--            adjustments -> 4 subtotals (details-only members) -> 5 total_expenses (mixed members)
--            -> 6..13 the 8 KPIs, one UPDATE each, in formula-dependency order.
--   BUDGET:  same shape, via the crosswalk + ref.wf4_budget_not_consumed, independent of actual.
--   FINAL:   variance = actual - budget; variance_pct.
CREATE OR ALTER PROCEDURE mis.usp_wf4_build_pl_inr
    @run_id       nvarchar(40),
    @ytd_from     nvarchar(20) = N'Apr''26',   -- informational; the YTD window is the 4 named periods below
    @company_code varchar(10) = '1000'
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf4_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50449, N'mis.usp_wf4_build_pl_inr: no RUNNING WF-4 result for this run.', 1;

    -- 2026-11-20: the manual inputs come from the latest accepted Manual Entries set of this run's reporting period (V0025/R__24).
    -- The run is bound to that set and the calculation refuses to run without a complete one (no POC default is ever used).
    DECLARE @mi_period nvarchar(40) = (SELECT reporting_period FROM calc.wf4_result WHERE run_id = @run_id);
    DECLARE @mi_set int = (SELECT TOP (1) set_id FROM ctl.manual_input_set WHERE reporting_period = @mi_period ORDER BY set_id DESC);
    IF @mi_set IS NULL
        THROW 50450, N'mis.usp_wf4_build_pl_inr: no Manual Entries have been loaded for this reporting period. Upload the completed Manual Entries tab first.', 1;
    UPDATE calc.wf4_result SET manual_input_set_id = @mi_set WHERE run_id = @run_id;
    IF EXISTS (SELECT 1 FROM mis.fn_manual_required_keys() q
               WHERE mis.fn_manual_value(@run_id, q.k) IS NULL)
        THROW 50451, N'mis.usp_wf4_build_pl_inr: the bound Manual Entries set is missing a required input.', 1;

    DELETE calc.wf4_pl_inr_result WHERE run_id = @run_id;
    INSERT calc.wf4_pl_inr_result (run_id, line_key)
    SELECT @run_id, line_key FROM ref.wf4_pl_inr_line;

    DECLARE @ytd TABLE (period nvarchar(20) PRIMARY KEY);
    INSERT @ytd VALUES (N'Apr''26'), (N'May''26'), (N'Jun''26'), (N'Jul''26');

    -- ===== ACTUAL =====================================================================================================================
    -- 1a. zero lines
    UPDATE r SET actual_lakh = 0
    FROM calc.wf4_pl_inr_result r JOIN ref.wf4_pl_inr_line l ON l.line_key = r.line_key
    WHERE r.run_id = @run_id AND l.zero_line = 1;

    -- 1b. hardcode-only DETAIL lines (no components)
    UPDATE r SET actual_lakh = mis.fn_manual_value(@run_id, l.hardcode_key)
    FROM calc.wf4_pl_inr_result r
    JOIN ref.wf4_pl_inr_line l ON l.line_key = r.line_key
    WHERE r.run_id = @run_id AND l.row_type = 'DETAIL' AND l.hardcode_key IS NOT NULL;

    -- 1c. component-based DETAIL lines: section_sign x SUM(component values)
    UPDATE r
       SET actual_lakh = ISNULL(agg.total, 0) * ISNULL(sm.section_sign, 1)
    FROM calc.wf4_pl_inr_result r
    JOIN ref.wf4_pl_inr_line l ON l.line_key = r.line_key
    LEFT JOIN ref.section_map sm ON sm.section_name = l.section
    JOIN (
        SELECT c.line_key,
               total = SUM(CASE c.function_code
                            WHEN 'TBL' THEN f.tbl_lakh WHEN 'SGNA' THEN f.sgna_lakh
                            WHEN 'MANUFACTURING' THEN f.manufacturing_lakh WHEN 'RD' THEN f.rd_lakh END)
        FROM ref.wf4_pl_inr_component c
        JOIN calc.wf4_fact f ON f.run_id = @run_id AND f.section = c.section
                             AND (c.mapping = N'*' OR f.op_mapping = c.mapping)
        GROUP BY c.line_key
    ) agg ON agg.line_key = r.line_key
    WHERE r.run_id = @run_id AND l.row_type = 'DETAIL';

    -- any DETAIL line with neither components nor hardcode nor zero (should not exist; defensive)
    UPDATE r SET actual_lakh = 0
    FROM calc.wf4_pl_inr_result r JOIN ref.wf4_pl_inr_line l ON l.line_key = r.line_key
    WHERE r.run_id = @run_id AND l.row_type = 'DETAIL' AND r.actual_lakh IS NULL;

    -- 2. hardcode adjustments (add/subtract a parameter)
    UPDATE r
       SET actual_lakh = ISNULL(r.actual_lakh, 0) + ISNULL((
             SELECT SUM(CASE WHEN a.op = 'add' THEN ISNULL(mis.fn_manual_value(@run_id, a.hardcode_key), 0) ELSE -ISNULL(mis.fn_manual_value(@run_id, a.hardcode_key), 0) END)
             FROM ref.wf4_pl_inr_adjustment a
             WHERE a.line_key = r.line_key AND a.hardcode_key IS NOT NULL
           ), 0)
    FROM calc.wf4_pl_inr_result r
    WHERE r.run_id = @run_id;

    -- 3. line adjustments (add/subtract another, already-resolved DETAIL line's actual)
    UPDATE r
       SET actual_lakh = ISNULL(r.actual_lakh, 0) + ISNULL((
             SELECT SUM(CASE WHEN a.op = 'add' THEN r2.actual_lakh ELSE -r2.actual_lakh END)
             FROM ref.wf4_pl_inr_adjustment a
             JOIN calc.wf4_pl_inr_result r2 ON r2.run_id = r.run_id AND r2.line_key = a.ref_line_key
             WHERE a.line_key = r.line_key AND a.ref_line_key IS NOT NULL
           ), 0)
    FROM calc.wf4_pl_inr_result r
    WHERE r.run_id = @run_id;

    -- 4. SUBTOTAL (details-only members; excludes total_expenses)
    UPDATE r
       SET actual_lakh = agg.total
    FROM calc.wf4_pl_inr_result r
    JOIN ref.wf4_pl_inr_line l ON l.line_key = r.line_key
    JOIN (
        SELECT sm.line_key, total = SUM(ISNULL(r2.actual_lakh, 0))
        FROM ref.wf4_pl_inr_subtotal_member sm
        JOIN calc.wf4_pl_inr_result r2 ON r2.run_id = @run_id AND r2.line_key = sm.member_key
        WHERE sm.line_key <> 'total_expenses'
        GROUP BY sm.line_key
    ) agg ON agg.line_key = r.line_key
    WHERE r.run_id = @run_id AND l.row_type = 'SUBTOTAL' AND l.line_key <> 'total_expenses';

    -- 5. total_expenses (members include subtotals resolved in pass 4)
    UPDATE r
       SET actual_lakh = agg.total
    FROM calc.wf4_pl_inr_result r
    JOIN (
        SELECT sm.line_key, total = SUM(ISNULL(r2.actual_lakh, 0))
        FROM ref.wf4_pl_inr_subtotal_member sm
        JOIN calc.wf4_pl_inr_result r2 ON r2.run_id = @run_id AND r2.line_key = sm.member_key
        WHERE sm.line_key = 'total_expenses'
        GROUP BY sm.line_key
    ) agg ON agg.line_key = r.line_key
    WHERE r.run_id = @run_id AND r.line_key = 'total_expenses';

    -- 6..13. the 8 KPIs, one UPDATE each, strict dependency order
    UPDATE calc.wf4_pl_inr_result SET actual_lakh =
        (SELECT actual_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'total_income') +
        (SELECT actual_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'total_operational_income')
    WHERE run_id = @run_id AND line_key = 'total_sales';

    UPDATE calc.wf4_pl_inr_result SET actual_lakh =
        (SELECT actual_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'total_income') -
        (SELECT actual_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'cogs_subtotal')
    WHERE run_id = @run_id AND line_key = 'gross_margin';

    UPDATE calc.wf4_pl_inr_result SET actual_lakh =
        CASE WHEN (SELECT actual_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'total_income') = 0 THEN 0
             ELSE (SELECT actual_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'gross_margin')
                  / (SELECT actual_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'total_income') * 100.0 END
    WHERE run_id = @run_id AND line_key = 'gross_margin_pct';

    UPDATE calc.wf4_pl_inr_result SET actual_lakh =
        (SELECT actual_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'total_sales') -
        (SELECT actual_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'cogs_subtotal') -
        (SELECT actual_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'mfg_subtotal') -
        (SELECT actual_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'sga_subtotal')
    WHERE run_id = @run_id AND line_key = 'ebitda';

    UPDATE calc.wf4_pl_inr_result SET actual_lakh =
        (SELECT actual_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'ebitda') -
        (SELECT actual_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'depreciation') -
        (SELECT actual_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'amortisation')
    WHERE run_id = @run_id AND line_key = 'ebit';

    UPDATE calc.wf4_pl_inr_result SET actual_lakh =
        (SELECT actual_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'ebit') -
        (SELECT actual_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'fin_subtotal') +
        (SELECT actual_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'other_non_op_income') -
        (SELECT actual_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'extraordinary_expenses') +
        (SELECT actual_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'dividend_income')
    WHERE run_id = @run_id AND line_key = 'pbt';

    UPDATE calc.wf4_pl_inr_result SET actual_lakh =
        (SELECT actual_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'pbt') -
        (SELECT actual_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'tax')
    WHERE run_id = @run_id AND line_key = 'pat';

    UPDATE calc.wf4_pl_inr_result SET actual_lakh =
        (SELECT actual_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'pat') -
        (SELECT actual_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'interim_dividend')
    WHERE run_id = @run_id AND line_key = 'net_pat';

    -- ===== BUDGET (independent of actual; same pass shape) ============================================================================
    -- NOTE: deliberately NOT filtered by join_eligible -- see mis_wf4_reporting.py's
    -- aggregate_pl_inr docstring note / R__15 header. Only "is this a YTD MONTH period" matters.
    SELECT row_no, total = SUM(amount_inr_lakh)
    INTO #budget_by_row
    FROM calc.wf4_budget_cell
    WHERE run_id = @run_id AND period IN (SELECT period FROM @ytd) AND amount_inr_lakh IS NOT NULL
    GROUP BY row_no;

    -- DETAIL budget via crosswalk (pre-aggregated per line, then joined into the UPDATE --
    -- UPDATE...FROM does not support GROUP BY directly in T-SQL).
    SELECT x.pl_inr_key,
           any_ambiguous = MAX(CASE WHEN x.status = 'AMBIGUOUS_PENDING_CLIENT' THEN 1 ELSE 0 END),
           total = SUM(ISNULL(b.total, 0))
    INTO #detail_budget
    FROM ref.wf4_budget_crosswalk x
    LEFT JOIN #budget_by_row b ON b.row_no = x.budget_row
    GROUP BY x.pl_inr_key;

    UPDATE r
       SET budget_lakh = CASE WHEN db.any_ambiguous = 1 THEN NULL ELSE db.total END,
           budget_status = CASE WHEN db.any_ambiguous = 1 THEN 'N/A_AMBIGUOUS' ELSE 'OK' END
    FROM calc.wf4_pl_inr_result r
    JOIN ref.wf4_pl_inr_line l ON l.line_key = r.line_key
    JOIN #detail_budget db ON db.pl_inr_key = r.line_key
    WHERE r.run_id = @run_id AND l.row_type = 'DETAIL';

    UPDATE r SET budget_lakh = 0, budget_status = 'CLIENT_BUDGET_ZERO'
    FROM calc.wf4_pl_inr_result r
    JOIN ref.wf4_pl_inr_line l ON l.line_key = r.line_key
    WHERE r.run_id = @run_id AND l.row_type = 'DETAIL' AND r.budget_status IS NULL;

    -- SUBTOTAL budget (excl total_expenses)
    UPDATE r
       SET budget_lakh = agg.total,
           budget_status = CASE WHEN agg.any_na = 1 THEN 'OK_SOME_NA_MEMBERS' ELSE 'OK' END
    FROM calc.wf4_pl_inr_result r
    JOIN ref.wf4_pl_inr_line l ON l.line_key = r.line_key
    JOIN (
        SELECT sm.line_key, total = SUM(ISNULL(r2.budget_lakh, 0)),
               any_na = MAX(CASE WHEN r2.budget_lakh IS NULL THEN 1 ELSE 0 END)
        FROM ref.wf4_pl_inr_subtotal_member sm
        JOIN calc.wf4_pl_inr_result r2 ON r2.run_id = @run_id AND r2.line_key = sm.member_key
        WHERE sm.line_key <> 'total_expenses'
        GROUP BY sm.line_key
    ) agg ON agg.line_key = r.line_key
    WHERE r.run_id = @run_id AND l.row_type = 'SUBTOTAL' AND l.line_key <> 'total_expenses';

    UPDATE r
       SET budget_lakh = agg.total,
           budget_status = CASE WHEN agg.any_na = 1 THEN 'OK_SOME_NA_MEMBERS' ELSE 'OK' END
    FROM calc.wf4_pl_inr_result r
    JOIN (
        SELECT sm.line_key, total = SUM(ISNULL(r2.budget_lakh, 0)),
               any_na = MAX(CASE WHEN r2.budget_lakh IS NULL THEN 1 ELSE 0 END)
        FROM ref.wf4_pl_inr_subtotal_member sm
        JOIN calc.wf4_pl_inr_result r2 ON r2.run_id = @run_id AND r2.line_key = sm.member_key
        WHERE sm.line_key = 'total_expenses'
        GROUP BY sm.line_key
    ) agg ON agg.line_key = r.line_key
    WHERE r.run_id = @run_id AND r.line_key = 'total_expenses';

    -- 8 KPI budgets, NULL members treated as 0, same dependency order as actual
    UPDATE calc.wf4_pl_inr_result SET budget_lakh =
        ISNULL((SELECT budget_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'total_income'), 0) +
        ISNULL((SELECT budget_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'total_operational_income'), 0),
        budget_status = 'OK'
    WHERE run_id = @run_id AND line_key = 'total_sales';

    UPDATE calc.wf4_pl_inr_result SET budget_lakh =
        ISNULL((SELECT budget_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'total_income'), 0) -
        ISNULL((SELECT budget_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'cogs_subtotal'), 0),
        budget_status = 'OK'
    WHERE run_id = @run_id AND line_key = 'gross_margin';

    UPDATE calc.wf4_pl_inr_result SET budget_lakh =
        CASE WHEN ISNULL((SELECT budget_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'total_income'), 0) = 0 THEN 0
             ELSE ISNULL((SELECT budget_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'gross_margin'), 0)
                  / (SELECT budget_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'total_income') * 100.0 END,
        budget_status = 'OK'
    WHERE run_id = @run_id AND line_key = 'gross_margin_pct';

    UPDATE calc.wf4_pl_inr_result SET budget_lakh =
        ISNULL((SELECT budget_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'total_sales'), 0) -
        ISNULL((SELECT budget_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'cogs_subtotal'), 0) -
        ISNULL((SELECT budget_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'mfg_subtotal'), 0) -
        ISNULL((SELECT budget_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'sga_subtotal'), 0),
        budget_status = 'OK'
    WHERE run_id = @run_id AND line_key = 'ebitda';

    UPDATE calc.wf4_pl_inr_result SET budget_lakh =
        ISNULL((SELECT budget_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'ebitda'), 0) -
        ISNULL((SELECT budget_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'depreciation'), 0) -
        ISNULL((SELECT budget_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'amortisation'), 0),
        budget_status = 'OK'
    WHERE run_id = @run_id AND line_key = 'ebit';

    UPDATE calc.wf4_pl_inr_result SET budget_lakh =
        ISNULL((SELECT budget_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'ebit'), 0) -
        ISNULL((SELECT budget_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'fin_subtotal'), 0) +
        ISNULL((SELECT budget_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'other_non_op_income'), 0) -
        ISNULL((SELECT budget_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'extraordinary_expenses'), 0) +
        ISNULL((SELECT budget_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'dividend_income'), 0),
        budget_status = 'OK'
    WHERE run_id = @run_id AND line_key = 'pbt';

    UPDATE calc.wf4_pl_inr_result SET budget_lakh =
        ISNULL((SELECT budget_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'pbt'), 0) -
        ISNULL((SELECT budget_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'tax'), 0),
        budget_status = 'OK'
    WHERE run_id = @run_id AND line_key = 'pat';

    UPDATE calc.wf4_pl_inr_result SET budget_lakh =
        ISNULL((SELECT budget_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'pat'), 0) -
        ISNULL((SELECT budget_lakh FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND line_key = 'interim_dividend'), 0),
        budget_status = 'OK'
    WHERE run_id = @run_id AND line_key = 'net_pat';

    -- ===== FINAL: variance ==============================================================================================================
    UPDATE calc.wf4_pl_inr_result
       SET variance_lakh = CASE WHEN actual_lakh IS NOT NULL AND budget_lakh IS NOT NULL THEN actual_lakh - budget_lakh END,
           variance_pct   = CASE WHEN actual_lakh IS NULL OR budget_lakh IS NULL THEN NULL
                                  WHEN budget_lakh = 0 THEN 0
                                  ELSE (actual_lakh - budget_lakh) / ABS(budget_lakh) * 100.0 END
     WHERE run_id = @run_id;

    -- findings: duplicate budget-row consumption (a crosswalk defect, should never occur -- defensive)
    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source, message)
    SELECT @run_id, 'WF-4', 'WF4_PL_INR', ROW_NUMBER() OVER (ORDER BY x.budget_row), 'WF4_DUPLICATE_BUDGET_CONSUMPTION',
           'BLOCKING', 'SQL', CONCAT(N'Budget row ', x.budget_row, N' is referenced by more than one PL INR line')
    FROM ref.wf4_budget_crosswalk x
    GROUP BY x.budget_row
    HAVING COUNT(*) > 1;

    UPDATE calc.wf4_result
       SET ambiguous_budget_line_count = (SELECT COUNT(*) FROM calc.wf4_pl_inr_result WHERE run_id = @run_id AND budget_status = 'N/A_AMBIGUOUS'),
           duplicate_budget_consumption_count = (SELECT COUNT(*) FROM ctl.finding WHERE run_id = @run_id AND code = 'WF4_DUPLICATE_BUDGET_CONSUMPTION')
     WHERE run_id = @run_id;
END
GO

-- ---- Mapping Pivot reconciliation (grand totals; the genuine pivot is authored into the output
--      workbook by the builder, not here -- see services/mis_workbook_builder) ------------------------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf4_check_pivot
    @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf4_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50450, N'mis.usp_wf4_check_pivot: no RUNNING WF-4 result for this run.', 1;

    DECLARE @tol decimal(19,6) = (SELECT value FROM ref.tolerance_policy WHERE scope = 'ALL' AND is_active = 1) / 100000.0;
    IF @tol IS NULL
        THROW 50451, N'mis.usp_wf4_check_pivot: no active ALL-scope tolerance policy found.', 1;

    DELETE calc.wf4_pivot_check WHERE run_id = @run_id;

    DECLARE @gt_tbl decimal(19,6), @gt_total decimal(19,6), @gt_diff decimal(19,6), @pop decimal(19,6);
    SELECT @gt_tbl = SUM(tbl_lakh), @gt_total = SUM(total_lakh), @gt_diff = SUM(diff_lakh), @pop = SUM(tbl_lakh)
    FROM calc.wf4_fact WHERE run_id = @run_id;

    INSERT calc.wf4_pivot_check (run_id, check_name, lhs, rhs, diff, within_tolerance) VALUES
     (@run_id, N'Sum of TBL grand total == included PL population', ISNULL(@gt_tbl,0), ISNULL(@pop,0), ISNULL(@gt_tbl,0)-ISNULL(@pop,0), CASE WHEN ABS(ISNULL(@gt_tbl,0)-ISNULL(@pop,0)) <= @tol THEN 1 ELSE 0 END),
     (@run_id, N'Sum of diff grand total ~= 0', ISNULL(@gt_diff,0), 0, ISNULL(@gt_diff,0), CASE WHEN ABS(ISNULL(@gt_diff,0)) <= @tol THEN 1 ELSE 0 END);

    INSERT calc.wf4_pivot_check (run_id, check_name, lhs, rhs, diff, within_tolerance)
    SELECT @run_id, N'Sum of TOTAL grand total == sum of per-unit grand totals', ISNULL(@gt_total,0),
           ISNULL(SUM(amount_lakh), 0), ISNULL(@gt_total,0) - ISNULL(SUM(amount_lakh), 0),
           CASE WHEN ABS(ISNULL(@gt_total,0) - ISNULL(SUM(amount_lakh), 0)) <= @tol THEN 1 ELSE 0 END
    FROM calc.wf4_fact_unit WHERE run_id = @run_id;

    -- per-unit grand total == RAW TB unit column total (calc.wf4_unit, independent of classification)
    INSERT calc.wf4_pivot_check (run_id, check_name, lhs, rhs, diff, within_tolerance)
    SELECT @run_id, CONCAT(N'Sum of ', fu.profit_centre, N' grand total == RAW TB unit column total'),
           ISNULL(fu_sum.amt, 0), ISNULL(raw_sum.amt, 0) / 100000.0,
           ISNULL(fu_sum.amt, 0) - ISNULL(raw_sum.amt, 0) / 100000.0,
           CASE WHEN ABS(ISNULL(fu_sum.amt, 0) - ISNULL(raw_sum.amt, 0) / 100000.0) <= @tol THEN 1 ELSE 0 END
    FROM (SELECT DISTINCT profit_centre FROM calc.wf4_unit WHERE run_id = @run_id) fu
    OUTER APPLY (SELECT amt = SUM(amount_lakh) FROM calc.wf4_fact_unit WHERE run_id = @run_id AND profit_centre = fu.profit_centre) fu_sum
    OUTER APPLY (SELECT amt = SUM(u.amount) FROM calc.wf4_unit u JOIN calc.wf4_fact f ON f.run_id = @run_id AND f.gl = u.gl
                 WHERE u.run_id = @run_id AND u.profit_centre = fu.profit_centre) raw_sum;

    UPDATE calc.wf4_result
       SET pivot_reconciled = CAST(CASE WHEN EXISTS (SELECT 1 FROM calc.wf4_pivot_check WHERE run_id = @run_id AND within_tolerance = 0) THEN 0 ELSE 1 END AS bit),
           pivot_diff_lakh = ISNULL(@gt_tbl, 0) - ISNULL(@pop, 0)
     WHERE run_id = @run_id;
END
GO

-- ---- PL reconciliation (source population -> Current Month PL [trivially equal by construction])
--      + the 4-level Budget waterfall. ------------------------------------------------------------------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf4_reconcile
    @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf4_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50452, N'mis.usp_wf4_reconcile: no RUNNING WF-4 result for this run.', 1;

    DECLARE @tol decimal(19,6) = (SELECT value FROM ref.tolerance_policy WHERE scope = 'ALL' AND is_active = 1) / 100000.0;

    -- ---- Budget 4-level waterfall ----
    SELECT row_no, total = SUM(amount_inr_lakh)
    INTO #per_row
    FROM calc.wf4_budget_cell
    WHERE run_id = @run_id AND period IN (N'Apr''26', N'May''26', N'Jun''26', N'Jul''26') AND amount_inr_lakh IS NOT NULL
    GROUP BY row_no;

    DECLARE @excl TABLE (budget_row int PRIMARY KEY);
    INSERT @excl SELECT budget_row FROM ref.wf4_budget_not_consumed WHERE reason IN ('subtotal', 'kpi', 'section_header');

    DECLARE @level1 decimal(19,4) = (SELECT ISNULL(SUM(total), 0) FROM #per_row WHERE row_no NOT IN (SELECT budget_row FROM @excl));
    DECLARE @level2 decimal(19,4) = (SELECT ISNULL(SUM(pr.total), 0) FROM #per_row pr WHERE pr.row_no IN (SELECT DISTINCT budget_row FROM ref.wf4_budget_crosswalk));
    DECLARE @level3 decimal(19,4) = (SELECT ISNULL(SUM(pr.total), 0) FROM #per_row pr
                                      WHERE pr.row_no IN (SELECT budget_row FROM ref.wf4_budget_not_consumed WHERE reason IN ('n/c-dead', 'n/c-zero', 'n/c-nohome')));
    DECLARE @residual decimal(19,4) = @level1 - @level2 - @level3;

    UPDATE calc.wf4_result
       SET budget_level1_lakh = @level1, budget_level2_lakh = @level2, budget_level3_lakh = @level3,
           budget_level4_residual_lakh = @residual,
           budget_residual_within_tolerance = CAST(CASE WHEN ABS(@residual) <= @tol THEN 1 ELSE 0 END AS bit)
     WHERE run_id = @run_id;

    IF ABS(@residual) > @tol
        INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source, message)
        VALUES (@run_id, 'WF-4', 'WF4_RECONCILE', 1, 'WF4_BUDGET_RESIDUAL_NOT_ZERO', 'BLOCKING', 'SQL',
                CONCAT(N'Budget Level-4 residual not zero: ', CAST(@residual AS nvarchar(40)), N' lakh'));

    -- ---- PL reconciliation: source population == Current Month PL per section (true by
    --      construction -- calc.wf4_fact.tbl_lakh is derived directly from calc.wf4_line.
    --      company_total with no transformation in between) -- asserted anyway, defensively. ----
    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source, message)
    SELECT @run_id, 'WF-4', 'WF4_RECONCILE', 2, 'WF4_PL_POPULATION_MISMATCH', 'BLOCKING', 'SQL',
           N'source population vs Current Month PL population diverged - internal consistency breach'
    WHERE EXISTS (
        SELECT 1
        FROM (SELECT gl, company_total / 100000.0 AS v FROM calc.wf4_line WHERE run_id = @run_id AND gl_class = 'PL') src
        JOIN calc.wf4_fact f ON f.run_id = @run_id AND f.gl = src.gl
        WHERE ABS(src.v - f.tbl_lakh) > 0.000001
    );

    UPDATE calc.wf4_result
       SET pl_reconciliation_breach_count = (SELECT COUNT(*) FROM ctl.finding WHERE run_id = @run_id AND code IN ('WF4_PL_POPULATION_MISMATCH')),
           pl_reconciliation_ok = CAST(CASE WHEN EXISTS (SELECT 1 FROM ctl.finding WHERE run_id = @run_id AND code = 'WF4_PL_POPULATION_MISMATCH') THEN 0 ELSE 1 END AS bit)
     WHERE run_id = @run_id;
END
GO

-- ---- assemble the single JSON payload services/mis_workbook_builder/mis_wf4_workbook.py's
--      build() route expects: raw_rows, budget_rows, facts, unit_order, pl_inr_line_defs,
--      pl_inr_results, crosswalk_by_key, poc_hardcodes. One proc, one result set, called as the
--      LAST statement of the big aggregation batch so n8n's SQL node carries exactly one item. ---
CREATE OR ALTER PROCEDURE mis.usp_wf4_prepare_workbook_payload
    @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf4_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50457, N'mis.usp_wf4_prepare_workbook_payload: no RUNNING WF-4 result for this run.', 1;

    DECLARE @raw_rows        nvarchar(max);
    DECLARE @budget_rows     nvarchar(max);
    DECLARE @facts           nvarchar(max);
    DECLARE @unit_order      nvarchar(max);
    DECLARE @pl_inr_line_defs nvarchar(max);
    DECLARE @pl_inr_results   nvarchar(max);
    DECLARE @crosswalk        nvarchar(max);
    DECLARE @poc_hardcodes    nvarchar(max);

    -- The embedded "RAW TB" tab must be a FAITHFUL, COMPLETE copy of the real source (all 386
    -- BS+PL lines, not a PL-filtered subset -- found live, 2026-10-28: filtering to gl_class='PL'
    -- here left 213 BS rows out of the embedded tab entirely). `l.row_no` is the line's ORIGINAL
    -- row number in the real source workbook, which `usp_wf4_build_lines` already restricts to
    -- >= @first_data_row (6) -- for the full BS+PL set this is naturally contiguous 6..391 with no
    -- gaps, exactly matching this tab's own RAW_TB_FIRST_DATA_ROW=6 convention, so it is used
    -- UNCHANGED (a prior fix attempt re-sequenced it from 1, which collided with the header row --
    -- corrected here, never shipped live). SUMIFS formulas in Current Month PL match by GL value,
    -- never by row position, so row placement does not affect their correctness either way.
    SELECT @raw_rows = (
        SELECT l.row_no,
               l.gl,
               l.short_text,
               l.crcy,
               bal = (SELECT TOP 1 mis.fn_parse_decimal(value_text) FROM stg.wf4_cell WHERE run_id = l.run_id AND source_code = 'RAW_TB' AND row_no = l.row_no AND col_no = 7),
               debit = (SELECT TOP 1 mis.fn_parse_decimal(value_text) FROM stg.wf4_cell WHERE run_id = l.run_id AND source_code = 'RAW_TB' AND row_no = l.row_no AND col_no = 8),
               credit = (SELECT TOP 1 mis.fn_parse_decimal(value_text) FROM stg.wf4_cell WHERE run_id = l.run_id AND source_code = 'RAW_TB' AND row_no = l.row_no AND col_no = 9),
               units = (SELECT u.position_no, amount = u.amount FROM calc.wf4_unit u WHERE u.run_id = l.run_id AND u.gl = l.gl FOR JSON PATH, INCLUDE_NULL_VALUES)
        FROM calc.wf4_line l WHERE l.run_id = @run_id
        FOR JSON PATH, INCLUDE_NULL_VALUES
    );

    SELECT @budget_rows = (
        SELECT row_no,
               label = N'',
               values_ = (SELECT amount_inr_lakh FROM calc.wf4_budget_cell b2 WHERE b2.run_id = b1.run_id AND b2.row_no = b1.row_no ORDER BY period_index FOR JSON PATH, INCLUDE_NULL_VALUES)
        FROM (SELECT DISTINCT run_id, row_no FROM calc.wf4_budget_cell WHERE run_id = @run_id) b1
        FOR JSON PATH, INCLUDE_NULL_VALUES
    );

    SELECT @facts = (
        -- `section` added 2026-10-28: the workbook builder's PL INR component join needs the WF-4
        -- report section (D-062, via ref.section_map), not op_main (the raw BS_PL Main grouping) --
        -- they are different vocabularies ("Operating Expenses" vs "Expenses") and comparing a PL
        -- INR component's section against op_main never matches, so every GL-exact SUMIF built from
        -- it silently summed zero on real Excel recalculation despite a correct SQL-sourced cached
        -- value (same "looks right until recalculated" failure class as the three prior live defects).
        SELECT f.gl, cocd = f.company_code, short_text = N'', section = f.section, op_main = f.op_main, op_mapping = f.op_mapping,
               sgna = f.sgna_lakh, manufacturing = f.manufacturing_lakh, rd = f.rd_lakh, tbl = f.tbl_lakh,
               diff = f.diff_lakh, total = f.total_lakh,
               units = (SELECT fu.profit_centre AS [key], fu.amount_lakh AS value FROM calc.wf4_fact_unit fu WHERE fu.run_id = f.run_id AND fu.gl = f.gl FOR JSON PATH, INCLUDE_NULL_VALUES)
        FROM calc.wf4_fact f WHERE f.run_id = @run_id
        FOR JSON PATH, INCLUDE_NULL_VALUES
    );

    SELECT @unit_order = (SELECT code FROM ref.approved_profit_centre
                          WHERE version_id = (SELECT version_id FROM ref.ref_version WHERE ref_type = 'approved_profit_centre' AND is_active = 1)
                          ORDER BY position_no FOR JSON PATH, INCLUDE_NULL_VALUES);

    SELECT @pl_inr_line_defs = (
        SELECT l.line_key, l.label, l.row_type, l.section, section_sign = ISNULL(sm.section_sign, 1),
               zero_line = l.zero_line, hardcode_key = l.hardcode_key, formula = l.formula,
               components = (SELECT c.section, c.mapping, c.function_code AS [function] FROM ref.wf4_pl_inr_component c WHERE c.line_key = l.line_key ORDER BY c.seq FOR JSON PATH, INCLUDE_NULL_VALUES),
               adjustments = (SELECT a.hardcode_key, a.ref_line_key, a.op FROM ref.wf4_pl_inr_adjustment a WHERE a.line_key = l.line_key ORDER BY a.seq FOR JSON PATH, INCLUDE_NULL_VALUES),
               sum_keys = (SELECT m.member_key FROM ref.wf4_pl_inr_subtotal_member m WHERE m.line_key = l.line_key ORDER BY m.seq FOR JSON PATH, INCLUDE_NULL_VALUES)
        FROM ref.wf4_pl_inr_line l
        LEFT JOIN ref.section_map sm ON sm.section_name = l.section
        ORDER BY l.line_order
        FOR JSON PATH, INCLUDE_NULL_VALUES
    );

    SELECT @pl_inr_results = (
        SELECT line_key, actual_lakh, budget_lakh, variance_lakh, variance_pct, budget_status
        FROM calc.wf4_pl_inr_result WHERE run_id = @run_id
        FOR JSON PATH, INCLUDE_NULL_VALUES
    );

    SELECT @crosswalk = (
        SELECT x.pl_inr_key AS [key],
               budget_rows = (SELECT x2.budget_row FROM ref.wf4_budget_crosswalk x2 WHERE x2.pl_inr_key = x.pl_inr_key FOR JSON PATH, INCLUDE_NULL_VALUES),
               status = MAX(x.status)
        FROM ref.wf4_budget_crosswalk x
        GROUP BY x.pl_inr_key
        FOR JSON PATH, INCLUDE_NULL_VALUES
    );

    SELECT @poc_hardcodes = (
        SELECT REPLACE(param_name, 'wf4_', '') AS [key], value = ISNULL(mis.fn_manual_value(@run_id, REPLACE(param_name, 'wf4_', '')), 0),
               label = note, source = source, status = approved_by
        FROM ref.parameter WHERE param_name LIKE 'wf4_%'
        FOR JSON PATH, INCLUDE_NULL_VALUES
    );

    SELECT run_id = @run_id,
           raw_rows = ISNULL(@raw_rows, N'[]'),
           budget_rows = ISNULL(@budget_rows, N'[]'),
           facts = ISNULL(@facts, N'[]'),
           unit_order = ISNULL(@unit_order, N'[]'),
           pl_inr_line_defs = ISNULL(@pl_inr_line_defs, N'[]'),
           pl_inr_results = ISNULL(@pl_inr_results, N'[]'),
           crosswalk = ISNULL(@crosswalk, N'[]'),
           poc_hardcodes = ISNULL(@poc_hardcodes, N'[]');
END
GO

-- ---- record output publication (CLAUDE.md Sec.6 -- binding for every workflow that generates a
--      deliverable): called ONLY after the File Service upload is verified byte-for-byte
--      (SHA-256 match). A generated-but-unpublished file, or a hash mismatch, is never silently
--      forgiven -- usp_wf4_finish below refuses PASS/PASS_WITH_WARNINGS without this row. --------------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf4_record_publication
    @run_id           nvarchar(40),
    @output_file_name nvarchar(260),
    @output_sha256    char(64),
    @output_bytes     bigint,
    @verified_match   bit                 -- the caller's own byte-for-byte / SHA-256 comparison result
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf4_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50455, N'mis.usp_wf4_record_publication: no RUNNING WF-4 result for this run.', 1;
    IF ISNULL(@verified_match, 0) = 0
        THROW 50456, N'mis.usp_wf4_record_publication: the published copy did not verify (hash/byte mismatch) - refusing to record a publication that was not confirmed.', 1;

    UPDATE calc.wf4_result
       SET output_file_name = @output_file_name, output_sha256 = @output_sha256,
           output_bytes = @output_bytes, output_published = 1
     WHERE run_id = @run_id;

    SELECT run_id = @run_id, output_published = 1, output_file_name = @output_file_name, output_sha256 = @output_sha256;
END
GO

-- ---- record content audit (V0019) -- a FOURTH and FIFTH real WF-4 defect (PL INR's component
--      join comparing the wrong classification field; a Budget SUBTOTAL formula and an
--      adjustments-only DETAIL line that broke under real Excel recalculation) reached a
--      published, hash-verified, SQL-confirmed "successful" deliverable in earlier rounds, because
--      nothing in the gate checked the workbook's CONTENT -- only that a file existed, its hash
--      matched, and SQL's own cached numbers agreed with themselves.
--
--      Unlike mis.usp_wf4_record_publication, this does NOT require the run to still be RUNNING,
--      and deliberately does NOT re-open or re-evaluate mis.usp_wf4_finish's `status`: content
--      auditing (independent recompute + exact formula-text reconstruction,
--      tests/test_mis_wf4_workbook.py; optionally a real Excel recalculation,
--      tools/verify/wf4_excel_recalc_audit.py) can only run AFTER the published file exists, which
--      is after the technical pipeline has already reached its terminal state -- the same
--      "distinguish offline tests from controlled integration tests from real business
--      acceptance" discipline this project already applies everywhere else (CLAUDE.md Sec.2).
--      `status` keeps meaning what it always meant here (the deterministic SQL pipeline
--      completed and reconciled); `content_audit_passed` is a separate, later-arriving fact a
--      report must check ALONGSIDE `status`, not a precondition folded into it. ------------------
CREATE OR ALTER PROCEDURE mis.usp_wf4_record_content_audit
    @run_id          nvarchar(40),
    @passed          bit,
    @evidence_path   nvarchar(400)
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf4_result WHERE run_id = @run_id AND ISNULL(output_published, 0) = 1)
        THROW 50458, N'mis.usp_wf4_record_content_audit: no published WF-4 output for this run - record publication first.', 1;

    UPDATE calc.wf4_result
       SET content_audit_passed = ISNULL(@passed, 0), content_audit_evidence_path = @evidence_path
     WHERE run_id = @run_id;

    SELECT run_id = @run_id, content_audit_passed = ISNULL(@passed, 0), content_audit_evidence_path = @evidence_path;
END
GO

-- ---- finish -------------------------------------------------------------------------------------------------------------------------------
-- WF-4 is the FIRST workflow here that generates an output workbook -- CLAUDE.md Sec.6's binding
-- rule applies: a generated-but-unpublished file (output_published IS NULL or 0) is FAIL, never a
-- PASS with a caveat. This procedure refuses to record PASS/PASS_WITH_WARNINGS without a verified
-- publication row from mis.usp_wf4_record_publication.
--
-- `status` deliberately does NOT also gate on `content_audit_passed` (V0019): a content audit can
-- only run AFTER the published file exists, i.e. after this same technical pipeline has already
-- reached ITS terminal state, so folding it into this same status would make `status` impossible
-- to compute correctly in one pass. `status` keeps meaning exactly what it always has for every
-- other workflow here (the deterministic SQL pipeline completed, reconciled and published);
-- `content_audit_passed` (also returned below) is a separate, later-arriving fact a report must
-- check ALONGSIDE `status` -- "distinguish offline tests from controlled integration tests from
-- real business acceptance" (CLAUDE.md Sec.2), not one field collapsing all three.
CREATE OR ALTER PROCEDURE mis.usp_wf4_finish
    @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @unmapped int, @dup_budget int, @residual_ok bit, @pl_ok bit, @pivot_ok bit, @ambiguous int,
            @dropped decimal(19,6), @published bit, @content_audit_ok bit;
    SELECT @unmapped = unmapped_pl_gl_count, @dup_budget = duplicate_budget_consumption_count,
           @residual_ok = budget_residual_within_tolerance, @pl_ok = pl_reconciliation_ok,
           @pivot_ok = pivot_reconciled, @ambiguous = ambiguous_budget_line_count,
           @dropped = function_split_dropped_lakh, @published = output_published,
           @content_audit_ok = content_audit_passed
    FROM calc.wf4_result WHERE run_id = @run_id;

    IF @residual_ok IS NULL
        THROW 50453, N'mis.usp_wf4_finish: budget reconciliation has not been recorded for this run.', 1;
    IF @pivot_ok IS NULL
        THROW 50454, N'mis.usp_wf4_finish: pivot reconciliation has not been recorded for this run.', 1;

    DECLARE @status varchar(20) =
        CASE WHEN ISNULL(@unmapped, 0) > 0 OR ISNULL(@dup_budget, 0) > 0 OR ISNULL(@residual_ok, 0) = 0
                  OR ISNULL(@pl_ok, 1) = 0 OR ISNULL(@pivot_ok, 0) = 0 OR ISNULL(@published, 0) = 0
             THEN 'FAIL'
             ELSE 'PASS_WITH_WARNINGS' END;      -- the POC-hardcodes-in-use warning always fires (matches the oracle)

    UPDATE calc.wf4_result SET status = @status WHERE run_id = @run_id;

    DECLARE @kind varchar(24) = (SELECT source_kind FROM calc.wf4_result WHERE run_id = @run_id);

    -- run_id ADDED 2026-10-29 (WF-6 Sec.4.x, docs/migration/phase-8-wf6-offline.md) -- additive
    -- only, same rationale as usp_wf1_finish's own identical addition.
    SELECT run_id = @run_id,
           status = @status,
           unmapped_pl_gl_count = ISNULL(@unmapped, 0),
           duplicate_budget_consumption_count = ISNULL(@dup_budget, 0),
           budget_residual_within_tolerance = @residual_ok,
           pl_reconciliation_ok = @pl_ok,
           pivot_reconciled = @pivot_ok,
           ambiguous_budget_line_count = ISNULL(@ambiguous, 0),
           function_split_dropped_lakh = ISNULL(@dropped, 0),
           output_published = ISNULL(@published, 0),
           content_audit_passed = ISNULL(@content_audit_ok, 0),
           source_kind = @kind,
           is_real_input = CAST(CASE WHEN @kind IN ('SAP_EXPORT', 'CLIENT_WORKBOOK') THEN 1 ELSE 0 END AS bit),
           business_validated = CAST(CASE WHEN @kind IN ('SAP_EXPORT', 'CLIENT_WORKBOOK')
                                            AND @status IN ('PASS', 'PASS_WITH_WARNINGS')
                                            AND ISNULL(@unmapped, 0) = 0 AND ISNULL(@dup_budget, 0) = 0
                                            AND ISNULL(@residual_ok, 0) = 1 AND ISNULL(@pl_ok, 1) = 1 AND ISNULL(@pivot_ok, 0) = 1
                                            AND ISNULL(@published, 0) = 1 AND ISNULL(@content_audit_ok, 0) = 1
                                          THEN 1 ELSE 0 END AS bit);
END
GO
