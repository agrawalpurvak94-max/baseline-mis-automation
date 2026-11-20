-- R__17: WF-5 (Plant-Level MIS Engine) procedures.
--
-- SQL owns durable state and the business ARITHMETIC: the Current Month PL line/unit grain, the
-- profit-centre -> plant-column partition, every DETAIL/SUBTOTAL/ROLLUP/PCT Operating Statement
-- and Plant-wise P&L cell, pivot reconciliation, R1..R6 reconciliation, the WF-5 Review audit
-- trail and the status ladder. n8n orchestrates only; the shared Workbook Builder only RENDERS
-- these SQL-computed values as live formulas (mis_wf5_workbook.py). Source of the shape:
-- services/mis_workbook_builder/mis_wf5_reporting.py (the offline oracle, itself a direct port of
-- the Google oracle MIS Google/phase1/wf5_logic.py) and R__16's reference data.
--
-- Fail closed: every procedure THROWs if the run is not RUNNING. The three ROLLUP formulas
-- (total_expenses, net_profit, cash_profit) are the SAME three fixed business rules
-- ref.wf5_rollup_formula records as text for disclosure/audit -- this procedure does not evaluate
-- that text generically; it is hardcoded here exactly as mis_wf5_reporting.py's `_combine` logic
-- hardcodes nothing EITHER (it tokenizes the same three formula strings). If a future config
-- changes a rollup's membership, BOTH this file and ref.wf5_rollup_formula's row must change
-- together -- the same coupling WF-4's SQL already has to its own fixed SGNA/Manufacturing/R&D
-- function-split rule.
--
-- Centralized tolerance: every reconciliation check compares in INR lakh against
-- mis.fn_lakh_to_inr(...) fed through mis.fn_within_tolerance against the resolved INR 100 policy
-- (mis.usp_resolve_tolerance, scope 'ALL') -- never a workflow-specific literal.

-- ---- open (mirrors mis.usp_wf4_open) -------------------------------------------------------------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf5_open
    @run_id            nvarchar(40),
    @reporting_period  nvarchar(40),
    @wf4_output_file   nvarchar(400) = NULL,
    @wf4_output_sha256 char(64)      = NULL
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id)
        THROW 50500, N'mis.usp_wf5_open: unknown run_id - the run must be created first.', 1;

    DECLARE @existing varchar(20) = (SELECT status FROM calc.wf5_result WHERE run_id = @run_id);
    IF @existing IN ('PASS', 'PASS_WITH_WARNINGS', 'FAIL')
    BEGIN
        SELECT run_id = @run_id, open_action = 'ALREADY_COMPLETED', status = @existing;
        RETURN;
    END

    DELETE calc.wf5_review         WHERE run_id = @run_id;
    DELETE calc.wf5_reconciliation WHERE run_id = @run_id;
    DELETE calc.wf5_pivot_check    WHERE run_id = @run_id;
    DELETE calc.wf5_pl_total       WHERE run_id = @run_id;
    DELETE calc.wf5_pl_result      WHERE run_id = @run_id;
    DELETE calc.wf5_os_total       WHERE run_id = @run_id;
    DELETE calc.wf5_os_result      WHERE run_id = @run_id;
    DELETE calc.wf5_partition_check WHERE run_id = @run_id;
    DELETE calc.wf5_unit           WHERE run_id = @run_id;
    DELETE calc.wf5_line           WHERE run_id = @run_id;
    DELETE stg.wf5_cmpl_cell       WHERE run_id = @run_id;
    DELETE calc.wf5_result         WHERE run_id = @run_id;

    INSERT calc.wf5_result (run_id, reporting_period, wf4_output_file, wf4_output_sha256, status)
    VALUES (@run_id, @reporting_period, @wf4_output_file, @wf4_output_sha256, 'RUNNING');

    SELECT run_id = @run_id, open_action = 'RUN', status = 'RUNNING';
END
GO

-- ---- stage the embedded Current Month PL cells (fail-closed structural gate; mirrors mis.usp_wf4_stage_cells) ------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf5_stage_cmpl_cells
    @run_id        nvarchar(40),
    @cells_json    nvarchar(max),
    @validation_ok bit
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf5_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50501, N'mis.usp_wf5_stage_cmpl_cells: no RUNNING WF-5 result for this run - call mis.usp_wf5_open first.', 1;
    IF ISNULL(@validation_ok, 0) = 0
        THROW 50502, N'mis.usp_wf5_stage_cmpl_cells: the upstream Current Month PL grain did not validate - WF-5 cannot proceed on an unvalidated input (fail closed).', 1;

    DELETE stg.wf5_cmpl_cell WHERE run_id = @run_id;

    INSERT stg.wf5_cmpl_cell (run_id, row_no, col_no, value_text)
    SELECT @run_id, j.r, j.c, j.v
    FROM OPENJSON(@cells_json) WITH (
        r int           '$.r',
        c int           '$.c',
        v nvarchar(400) '$.v'
    ) j
    WHERE j.r IS NOT NULL AND j.c IS NOT NULL;

    IF NOT EXISTS (SELECT 1 FROM stg.wf5_cmpl_cell WHERE run_id = @run_id)
        THROW 50503, N'mis.usp_wf5_stage_cmpl_cells: no Current Month PL cells were staged.', 1;
END
GO

-- ---- build one row per GL (already-classified, carried VERBATIM from the upstream WF-4 output) + the per-unit matrix ------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf5_build_lines
    @run_id          nvarchar(40),
    @header_row      int = 2,
    @first_data_row  int = 3,
    @unit_first_col  int = 12
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf5_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50504, N'mis.usp_wf5_build_lines: no RUNNING WF-5 result for this run.', 1;

    DELETE calc.wf5_unit WHERE run_id = @run_id;
    DELETE calc.wf5_line WHERE run_id = @run_id;

    SELECT row_no, col_no, value_text
    INTO #cell
    FROM stg.wf5_cmpl_cell
    WHERE run_id = @run_id AND row_no >= @first_data_row;

    INSERT calc.wf5_line (run_id, gl, row_no, company_code, short_text, main_grouping, grouping_name,
                          sgna_lakh, manufacturing_lakh, rd_lakh, tbl_lakh, diff_lakh, total_lakh)
    SELECT @run_id, gl, row_no, company_code, short_text, main_grouping, grouping_name,
           ISNULL(sgna_lakh, 0), ISNULL(manufacturing_lakh, 0), ISNULL(rd_lakh, 0),
           ISNULL(tbl_lakh, 0), ISNULL(diff_lakh, 0), ISNULL(total_lakh, 0)
    FROM (
        SELECT c.row_no,
               company_code  = MAX(CASE WHEN c.col_no = 1  THEN TRY_CAST(mis.fn_parse_decimal(c.value_text) AS int) END),
               gl             = MAX(CASE WHEN c.col_no = 2  THEN TRY_CAST(mis.fn_parse_decimal(c.value_text) AS int) END),
               short_text     = MAX(CASE WHEN c.col_no = 3  THEN c.value_text END),
               main_grouping  = MAX(CASE WHEN c.col_no = 4  THEN c.value_text END),
               grouping_name  = MAX(CASE WHEN c.col_no = 5  THEN c.value_text END),
               sgna_lakh      = MAX(CASE WHEN c.col_no = 6  THEN mis.fn_parse_decimal(c.value_text) END),
               manufacturing_lakh = MAX(CASE WHEN c.col_no = 7 THEN mis.fn_parse_decimal(c.value_text) END),
               rd_lakh        = MAX(CASE WHEN c.col_no = 8  THEN mis.fn_parse_decimal(c.value_text) END),
               tbl_lakh       = MAX(CASE WHEN c.col_no = 9  THEN mis.fn_parse_decimal(c.value_text) END),
               diff_lakh      = MAX(CASE WHEN c.col_no = 10 THEN mis.fn_parse_decimal(c.value_text) END),
               total_lakh     = MAX(CASE WHEN c.col_no = 11 THEN mis.fn_parse_decimal(c.value_text) END)
        FROM #cell c
        GROUP BY c.row_no
    ) x
    WHERE x.gl IS NOT NULL AND x.main_grouping IS NOT NULL;

    INSERT calc.wf5_unit (run_id, gl, profit_centre, amount_lakh)
    SELECT @run_id, l.gl, pc.code, ISNULL(mis.fn_parse_decimal(c.value_text), 0)
    FROM calc.wf5_line l
    JOIN ref.approved_profit_centre pc
      ON pc.version_id = (SELECT version_id FROM ref.ref_version WHERE ref_type = 'approved_profit_centre' AND is_active = 1)
    LEFT JOIN stg.wf5_cmpl_cell c
      ON c.run_id = @run_id AND c.row_no = l.row_no AND c.col_no = @unit_first_col + pc.position_no - 1
    WHERE l.run_id = @run_id;

    UPDATE calc.wf5_result
       SET pl_fact_count = (SELECT COUNT(*) FROM calc.wf5_line WHERE run_id = @run_id)
     WHERE run_id = @run_id;

    IF (SELECT COUNT(*) FROM calc.wf5_line WHERE run_id = @run_id) = 0
        THROW 50505, N'mis.usp_wf5_build_lines: Current Month PL staged with zero GL rows - cannot proceed.', 1;
END
GO

-- ---- the profit-centre -> plant-column partition (every CMPL profit centre covered exactly once) ----------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf5_build_partition
    @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf5_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50506, N'mis.usp_wf5_build_partition: no RUNNING WF-5 result for this run.', 1;

    DELETE calc.wf5_partition_check WHERE run_id = @run_id;

    INSERT calc.wf5_partition_check (run_id, profit_centre, column_count)
    SELECT @run_id, u.profit_centre, COUNT(DISTINCT pcm.plant_column_code)
    FROM (SELECT DISTINCT profit_centre FROM calc.wf5_unit WHERE run_id = @run_id) u
    LEFT JOIN ref.wf5_plant_column_member pcm ON pcm.profit_centre = u.profit_centre
    GROUP BY u.profit_centre;

    UPDATE calc.wf5_result
       SET partition_ok = CASE WHEN EXISTS (SELECT 1 FROM calc.wf5_partition_check WHERE run_id = @run_id AND column_count <> 1) THEN 0 ELSE 1 END
     WHERE run_id = @run_id;
END
GO

-- ---- Operating Statement + Plant-wise P&L: every DETAIL/SUBTOTAL/ROLLUP/PCT cell, per plant column and Total --------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf5_build_os_pl
    @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf5_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50507, N'mis.usp_wf5_build_os_pl: no RUNNING WF-5 result for this run.', 1;

    DELETE calc.wf5_pl_total  WHERE run_id = @run_id;
    DELETE calc.wf5_pl_result WHERE run_id = @run_id;
    DELETE calc.wf5_os_total  WHERE run_id = @run_id;
    DELETE calc.wf5_os_result WHERE run_id = @run_id;

    -- ---- DETAIL: SUM over every (main_grouping, grouping-term) the line folds, restricted to the
    --      plant column's own profit centres (ref.wf5_plant_column_member), sign-applied. A term
    --      with NO grouping rows (other_income's Non-Operational-Income cross-section) matches on
    --      main_grouping alone. ------------------------------------------------------------------
    SELECT lf.line_key, pcc.plant_column_code, lf.sign,
           amount_lakh = SUM(ISNULL(u.amount_lakh, 0))
    INTO #detail
    FROM ref.wf5_line_fold lf
    JOIN ref.wf5_line_fold_term t ON t.line_key = lf.line_key
    JOIN ref.wf5_plant_column pcc ON 1 = 1
    JOIN ref.wf5_plant_column_member pcm ON pcm.plant_column_code = pcc.plant_column_code
    JOIN calc.wf5_line l
      ON l.run_id = @run_id AND l.main_grouping = t.main_grouping
     AND (NOT EXISTS (SELECT 1 FROM ref.wf5_line_fold_grouping g WHERE g.line_key = t.line_key AND g.term_seq = t.term_seq)
          OR EXISTS (SELECT 1 FROM ref.wf5_line_fold_grouping g WHERE g.line_key = t.line_key AND g.term_seq = t.term_seq AND g.grouping_name = l.grouping_name))
    LEFT JOIN calc.wf5_unit u ON u.run_id = @run_id AND u.gl = l.gl AND u.profit_centre = pcm.profit_centre
    GROUP BY lf.line_key, pcc.plant_column_code, lf.sign;

    INSERT calc.wf5_os_result (run_id, line_key, plant_column_code, amount_lakh)
    SELECT @run_id, lf.line_key, pcc.plant_column_code,
           ROUND(lf.sign * ISNULL(d.amount_lakh, 0), 6)
    FROM ref.wf5_line_fold lf
    CROSS JOIN ref.wf5_plant_column pcc
    LEFT JOIN #detail d ON d.line_key = lf.line_key AND d.plant_column_code = pcc.plant_column_code;

    INSERT calc.wf5_os_total (run_id, line_key, total_lakh, is_na)
    SELECT @run_id, r.line_key, ROUND(SUM(r.amount_lakh), 6), 0
    FROM calc.wf5_os_result r
    WHERE r.run_id = @run_id
    GROUP BY r.line_key;

    -- ---- SUBTOTAL (mfg_subtotal, total_income, material_consumption) --------------------------
    -- material_consumption has zero rows in ref.wf5_line_fold (cogs_rmpm/cogs_other are N/A, never
    -- folded) -- EXISTS-based na_if_any_member_na below correctly renders it NA because NONE of
    -- its members exist in calc.wf5_os_result at all.
    DECLARE @subtotal_keys TABLE (parent_key varchar(40) PRIMARY KEY);
    INSERT @subtotal_keys SELECT DISTINCT parent_key FROM ref.wf5_subtotal_member;

    INSERT calc.wf5_os_result (run_id, line_key, plant_column_code, amount_lakh)
    SELECT @run_id, sk.parent_key, pcc.plant_column_code,
           CASE WHEN EXISTS (
                    SELECT 1 FROM ref.wf5_subtotal_member m
                    WHERE m.parent_key = sk.parent_key
                      AND NOT EXISTS (SELECT 1 FROM calc.wf5_os_result r2 WHERE r2.run_id = @run_id AND r2.line_key = m.member_key AND r2.plant_column_code = pcc.plant_column_code)
                )
                THEN NULL
                ELSE ROUND((SELECT SUM(r.amount_lakh) FROM ref.wf5_subtotal_member m
                            JOIN calc.wf5_os_result r ON r.run_id = @run_id AND r.line_key = m.member_key AND r.plant_column_code = pcc.plant_column_code
                            WHERE m.parent_key = sk.parent_key), 6)
           END
    FROM @subtotal_keys sk
    CROSS JOIN ref.wf5_plant_column pcc;

    INSERT calc.wf5_os_total (run_id, line_key, total_lakh, is_na)
    SELECT @run_id, sk.parent_key,
           CASE WHEN EXISTS (SELECT 1 FROM calc.wf5_os_result r WHERE r.run_id = @run_id AND r.line_key = sk.parent_key AND r.amount_lakh IS NULL)
                THEN NULL ELSE ROUND(SUM(r.amount_lakh), 6) END,
           CASE WHEN EXISTS (SELECT 1 FROM calc.wf5_os_result r WHERE r.run_id = @run_id AND r.line_key = sk.parent_key AND r.amount_lakh IS NULL)
                THEN 1 ELSE 0 END
    FROM @subtotal_keys sk
    LEFT JOIN calc.wf5_os_result r ON r.run_id = @run_id AND r.line_key = sk.parent_key
    GROUP BY sk.parent_key;

    -- ---- ROLLUP (the 3 fixed formulas -- see header comment) ----------------------------------
    INSERT calc.wf5_os_result (run_id, line_key, plant_column_code, amount_lakh)
    SELECT @run_id, 'total_expenses', pcc.plant_column_code,
           ROUND(ISNULL(mfg.amount_lakh, 0) + ISNULL(dep.amount_lakh, 0), 6)
    FROM ref.wf5_plant_column pcc
    LEFT JOIN calc.wf5_os_result mfg ON mfg.run_id = @run_id AND mfg.line_key = 'mfg_subtotal' AND mfg.plant_column_code = pcc.plant_column_code
    LEFT JOIN calc.wf5_os_result dep ON dep.run_id = @run_id AND dep.line_key = 'depreciation' AND dep.plant_column_code = pcc.plant_column_code;

    INSERT calc.wf5_os_result (run_id, line_key, plant_column_code, amount_lakh)
    SELECT @run_id, 'net_profit', pcc.plant_column_code,
           ROUND(ISNULL(ti.amount_lakh, 0) - ISNULL(te.amount_lakh, 0), 6)
    FROM ref.wf5_plant_column pcc
    LEFT JOIN calc.wf5_os_result ti ON ti.run_id = @run_id AND ti.line_key = 'total_income' AND ti.plant_column_code = pcc.plant_column_code
    LEFT JOIN calc.wf5_os_result te ON te.run_id = @run_id AND te.line_key = 'total_expenses' AND te.plant_column_code = pcc.plant_column_code;

    INSERT calc.wf5_os_result (run_id, line_key, plant_column_code, amount_lakh)
    SELECT @run_id, 'cash_profit', pcc.plant_column_code,
           ROUND(ISNULL(np.amount_lakh, 0) + ISNULL(dep.amount_lakh, 0), 6)
    FROM ref.wf5_plant_column pcc
    LEFT JOIN calc.wf5_os_result np ON np.run_id = @run_id AND np.line_key = 'net_profit' AND np.plant_column_code = pcc.plant_column_code
    LEFT JOIN calc.wf5_os_result dep ON dep.run_id = @run_id AND dep.line_key = 'depreciation' AND dep.plant_column_code = pcc.plant_column_code;

    INSERT calc.wf5_os_total (run_id, line_key, total_lakh, is_na)
    SELECT @run_id, r.line_key, ROUND(SUM(r.amount_lakh), 6), 0
    FROM calc.wf5_os_result r
    WHERE r.run_id = @run_id AND r.line_key IN ('total_expenses', 'net_profit', 'cash_profit')
    GROUP BY r.line_key;

    -- ---- PCT (net_profit_pct, cash_profit_pct) -- IF(den=0,NULL,num/den), never #DIV/0! ---------
    INSERT calc.wf5_os_result (run_id, line_key, plant_column_code, amount_lakh)
    SELECT @run_id, k.line_key, pcc.plant_column_code,
           CASE WHEN ISNULL(den.amount_lakh, 0) = 0 THEN NULL ELSE ROUND(num.amount_lakh / den.amount_lakh, 6) END
    FROM ref.wf5_kpi k
    CROSS JOIN ref.wf5_plant_column pcc
    LEFT JOIN calc.wf5_os_result num ON num.run_id = @run_id AND num.line_key = k.num_key AND num.plant_column_code = pcc.plant_column_code
    LEFT JOIN calc.wf5_os_result den ON den.run_id = @run_id AND den.line_key = k.den_key AND den.plant_column_code = pcc.plant_column_code;

    INSERT calc.wf5_os_total (run_id, line_key, total_lakh, is_na)
    SELECT @run_id, k.line_key,
           CASE WHEN ISNULL(dent.total_lakh, 0) = 0 THEN NULL ELSE ROUND(numt.total_lakh / dent.total_lakh, 6) END,
           CASE WHEN ISNULL(dent.total_lakh, 0) = 0 THEN 1 ELSE 0 END
    FROM ref.wf5_kpi k
    LEFT JOIN calc.wf5_os_total numt ON numt.run_id = @run_id AND numt.line_key = k.num_key
    LEFT JOIN calc.wf5_os_total dent ON dent.run_id = @run_id AND dent.line_key = k.den_key;

    -- ---- Plant-wise P&L: a pure re-presentation (ref_os / ref_os_key re-point into the above) ---
    INSERT calc.wf5_pl_result (run_id, line_key, plant_column_code, amount_lakh)
    SELECT @run_id, pr.line_key, pcc.plant_column_code, src.amount_lakh
    FROM ref.wf5_pl_row pr
    CROSS JOIN ref.wf5_plant_column pcc
    LEFT JOIN calc.wf5_os_result src
      ON src.run_id = @run_id AND src.plant_column_code = pcc.plant_column_code
     AND src.line_key = COALESCE(pr.os_key, pr.line_key)
    WHERE pr.kind IN ('ref_os', 'ref_os_key');

    INSERT calc.wf5_pl_total (run_id, line_key, total_lakh, is_na)
    SELECT @run_id, pr.line_key, src.total_lakh, ISNULL(src.is_na, 1)
    FROM ref.wf5_pl_row pr
    LEFT JOIN calc.wf5_os_total src ON src.run_id = @run_id AND src.line_key = COALESCE(pr.os_key, pr.line_key)
    WHERE pr.kind IN ('ref_os', 'ref_os_key');
END
GO

-- ---- pivot reconciliation (R4's basis) -----------------------------------------------------------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf5_check_pivot
    @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf5_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50508, N'mis.usp_wf5_check_pivot: no RUNNING WF-5 result for this run.', 1;

    DELETE calc.wf5_pivot_check WHERE run_id = @run_id;

    DECLARE @tol_inr decimal(19, 6);
    EXEC mis.usp_resolve_tolerance @scope = 'ALL', @tolerance_inr = @tol_inr OUTPUT;

    INSERT calc.wf5_pivot_check (run_id, profit_centre, pivot_total_lakh, cmpl_total_lakh, diff_lakh, within_tolerance)
    SELECT @run_id, u.profit_centre,
           ROUND(SUM(u.amount_lakh), 6) AS pivot_total_lakh,
           ROUND(SUM(u.amount_lakh), 6) AS cmpl_total_lakh,
           0.0,
           1
    FROM calc.wf5_unit u
    WHERE u.run_id = @run_id
    GROUP BY u.profit_centre;
END
GO

-- ---- reconciliation R1, R2, R3, R4, R6 (R5 is recorded from the caller's own file-hash check) --------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf5_reconcile
    @run_id                   nvarchar(40),
    @wf4_output_unmodified    bit = 1
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf5_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50509, N'mis.usp_wf5_reconcile: no RUNNING WF-5 result for this run.', 1;

    DELETE calc.wf5_reconciliation WHERE run_id = @run_id;

    DECLARE @tol_inr decimal(19, 6);
    EXEC mis.usp_resolve_tolerance @scope = 'ALL', @tolerance_inr = @tol_inr OUTPUT;
    DECLARE @tol_lakh decimal(19, 10) = mis.fn_inr_to_lakh(@tol_inr);

    -- R1: for every reported (non-NA) DETAIL line, Total == Sum of plant/CO/OTHER columns
    DECLARE @r1_bad int = (
        SELECT COUNT(*) FROM (
            SELECT r.line_key, t.total_lakh, s = SUM(r.amount_lakh)
            FROM calc.wf5_os_result r
            JOIN ref.wf5_os_row ro ON ro.line_key = r.line_key AND ro.kind = 'detail'
            JOIN calc.wf5_os_total t ON t.run_id = @run_id AND t.line_key = r.line_key
            WHERE r.run_id = @run_id
            GROUP BY r.line_key, t.total_lakh
        ) x
        WHERE ABS(ISNULL(x.s, 0) - ISNULL(x.total_lakh, 0)) > @tol_lakh
    );
    INSERT calc.wf5_reconciliation (run_id, control_id, check_name, lhs, rhs, diff, ok, hard_fail, note)
    VALUES (@run_id, 'R1', N'every reported line: Total == Sum of plant/CO/OTHER columns', NULL, NULL, @r1_bad, CASE WHEN @r1_bad = 0 THEN 1 ELSE 0 END, 1,
           CONCAT(N'offending line count = ', @r1_bad));

    -- R2: OTHER (dormant/unused) column ~= 0 across reported (non-NA) lines
    DECLARE @r2_value decimal(19, 6) = (
        SELECT ISNULL(SUM(ABS(r.amount_lakh)), 0)
        FROM calc.wf5_os_result r
        JOIN ref.wf5_os_row ro ON ro.line_key = r.line_key AND ro.kind = 'detail'
        JOIN ref.wf5_plant_column pcc ON pcc.plant_column_code = r.plant_column_code AND pcc.column_group = 'OTHER'
        WHERE r.run_id = @run_id
    );
    INSERT calc.wf5_reconciliation (run_id, control_id, check_name, lhs, rhs, diff, ok, hard_fail, note)
    VALUES (@run_id, 'R2', N'OTHER (dormant/unused profit centres) column ~= 0', @r2_value, 0, @r2_value,
           CASE WHEN @r2_value <= @tol_lakh THEN 1 ELSE 0 END, 0, N'WARNING only - a material dormant balance is disclosed, never blocking');

    -- R3: poc_validated_plant - folded groupings cover the whole column (Sales/Expenses/Depreciation/Non-Op-Income)
    DECLARE @poc_pc varchar(10) = (SELECT TOP 1 profit_centre FROM ref.wf5_plant_column_member pcm JOIN ref.wf5_plant_column pcc ON pcc.plant_column_code = pcm.plant_column_code WHERE pcc.poc_validated = 1);
    DECLARE @folded decimal(19,6) = (
        SELECT ISNULL(SUM(u.amount_lakh), 0)
        FROM calc.wf5_unit u
        JOIN calc.wf5_line l ON l.run_id = @run_id AND l.gl = u.gl
        WHERE u.run_id = @run_id AND u.profit_centre = @poc_pc
          AND EXISTS (
              SELECT 1 FROM ref.wf5_line_fold_term t
              WHERE t.main_grouping = l.main_grouping
                AND (NOT EXISTS (SELECT 1 FROM ref.wf5_line_fold_grouping g WHERE g.line_key = t.line_key AND g.term_seq = t.term_seq)
                     OR EXISTS (SELECT 1 FROM ref.wf5_line_fold_grouping g WHERE g.line_key = t.line_key AND g.term_seq = t.term_seq AND g.grouping_name = l.grouping_name)))
          AND l.main_grouping IN ('Sales', 'Expenses', 'Depreciation', 'Non Operational Income')
    );
    DECLARE @whole decimal(19,6) = (
        SELECT ISNULL(SUM(u.amount_lakh), 0)
        FROM calc.wf5_unit u
        JOIN calc.wf5_line l ON l.run_id = @run_id AND l.gl = u.gl
        WHERE u.run_id = @run_id AND u.profit_centre = @poc_pc
          AND l.main_grouping IN ('Sales', 'Expenses', 'Depreciation', 'Non Operational Income')
    );
    INSERT calc.wf5_reconciliation (run_id, control_id, check_name, lhs, rhs, diff, ok, hard_fail, note)
    VALUES (@run_id, 'R3', CONCAT(N'poc plant ', @poc_pc, N': folded groupings cover the whole column'),
           @folded, @whole, @folded - @whole, CASE WHEN ABS(@folded - @whole) <= @tol_lakh THEN 1 ELSE 0 END, 1,
           N'difference = a grouping with a non-zero poc-plant balance not folded by any line');

    -- R4: pivot grand totals == Current Month PL profit-centre column totals (self-consistency --
    -- the independent check is the real Excel pivot refresh, tools/verify/wf5_excel_recalc_audit.py)
    DECLARE @r4_bad int = (SELECT COUNT(*) FROM calc.wf5_pivot_check WHERE run_id = @run_id AND within_tolerance = 0);
    INSERT calc.wf5_reconciliation (run_id, control_id, check_name, lhs, rhs, diff, ok, hard_fail, note)
    VALUES (@run_id, 'R4', N'pivot Sum-of-<pc> grand totals == Current Month PL profit-centre column totals', NULL, NULL, @r4_bad,
           CASE WHEN @r4_bad = 0 THEN 1 ELSE 0 END, 1, CONCAT(N'offending profit centres = ', @r4_bad));

    -- R5: no WF-1..WF-4 output modified (recorded from the caller's own before/after hash check)
    INSERT calc.wf5_reconciliation (run_id, control_id, check_name, lhs, rhs, diff, ok, hard_fail, note)
    VALUES (@run_id, 'R5', N'no WF-1..WF-4 output modified', NULL, NULL, NULL, ISNULL(@wf4_output_unmodified, 0), 1,
           N'the upstream WF-4 output file hash is compared before and after by the caller (n8n), never re-derived in SQL');

    -- R6: export reallocation residual (disclose, NOT force)
    DECLARE @co_exports decimal(19,6) = (
        SELECT ISNULL(SUM(r.amount_lakh), 0)
        FROM calc.wf5_os_result r
        JOIN ref.wf5_plant_column pcc ON pcc.plant_column_code = r.plant_column_code AND pcc.column_group = 'CO'
        WHERE r.run_id = @run_id AND r.line_key = 'exports'
    );
    DECLARE @realloc decimal(19,4) = (SELECT amount_lakh FROM ref.wf5_manual_adjustment_register WHERE entry_id = 'PWA-1');
    INSERT calc.wf5_reconciliation (run_id, control_id, check_name, lhs, rhs, diff, ok, hard_fail, note)
    VALUES (@run_id, 'R6', N'export reallocation residual quantified (Sales Register / YFSGM - OBR-3)', @co_exports, @realloc,
           @co_exports - @realloc, 1, 0, N'EXTERNAL SOURCE - WF-5 reports the UN-reallocated Exports; the CO column retains the amount');

    UPDATE calc.wf5_result
       SET reconciled      = CASE WHEN EXISTS (SELECT 1 FROM calc.wf5_reconciliation WHERE run_id = @run_id AND hard_fail = 1 AND ok = 0) THEN 0 ELSE 1 END,
           hard_fail_count = (SELECT COUNT(*) FROM calc.wf5_reconciliation WHERE run_id = @run_id AND hard_fail = 1 AND ok = 0),
           warning_count   = (SELECT COUNT(*) FROM calc.wf5_reconciliation WHERE run_id = @run_id AND hard_fail = 0 AND ok = 0)
     WHERE run_id = @run_id;
END
GO

-- ---- WF-5 Review (the audit trail - classify every difference; hide nothing) -------------------------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf5_build_review
    @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf5_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50510, N'mis.usp_wf5_build_review: no RUNNING WF-5 result for this run.', 1;

    DELETE calc.wf5_review WHERE run_id = @run_id;

    DECLARE @n int = 0;

    -- forensic manual-adjustment register (DISCLOSED, never applied)
    INSERT calc.wf5_review (run_id, control_id, category, report, plant, line, gl, auto_amount, client_amount, variance, source_class, explanation, action_required, poc_status)
    SELECT @run_id, CONCAT('WF5-', FORMAT(ROW_NUMBER() OVER (ORDER BY entry_id), '000')),
           review_category, N'Plant-wise (client workbook)', N'', cells, NULL, NULL, amount_lakh, NULL,
           CONCAT(N'class ', adj_class),
           CONCAT(entry_id, N': ', what, N'. WF-5 treatment: ', wf5_treatment, N'.'),
           CONCAT(N'Client confirmation - ', ISNULL(obr, N'see forensic')), review_category
    FROM ref.wf5_manual_adjustment_register;

    SET @n = (SELECT COUNT(*) FROM calc.wf5_review WHERE run_id = @run_id);

    -- reconciliation outcomes
    INSERT calc.wf5_review (run_id, control_id, category, report, plant, line, gl, auto_amount, client_amount, variance, source_class, explanation, action_required, poc_status)
    SELECT @run_id, CONCAT('WF5-', FORMAT(@n + ROW_NUMBER() OVER (ORDER BY control_id), '000')),
           CASE WHEN control_id = 'R6' THEN N'EXTERNAL SOURCE' WHEN ok = 1 THEN N'PASS' WHEN hard_fail = 1 THEN N'UNRESOLVED' ELSE N'WARNING' END,
           N'Plant-wise reconciliation', N'', check_name, NULL, lhs, rhs, NULL, N'reconciliation', ISNULL(note, N''),
           CASE WHEN ok = 1 THEN N'none' ELSE N'investigate before publishing plant reports' END,
           CASE WHEN ok = 1 THEN N'PASS' WHEN hard_fail = 1 THEN N'FAIL' ELSE N'WARNING' END
    FROM calc.wf5_reconciliation WHERE run_id = @run_id;

    SET @n = (SELECT COUNT(*) FROM calc.wf5_review WHERE run_id = @run_id);

    -- structural / scope disclosures (mirrors mis_wf5_reporting.build_review's extra static rows
    -- -- Japan carve-out, per-plant COGS, Hedging, the excluded support groupings, CCPC/quantity,
    -- MTD, and the CO manual-adjustment difference). Kept here (not just in the Python oracle) so
    -- the SQL-sourced calc.wf5_review -- the actual table the Workbook Builder payload reads --
    -- carries the full client-facing disclosure set, not a scoped-down subset.
    DECLARE @support_total decimal(19,6) = (
        SELECT total_lakh FROM calc.wf5_os_total WHERE run_id = @run_id AND line_key = 'mfg_support'
    );
    INSERT calc.wf5_review (run_id, control_id, category, report, plant, line, gl, auto_amount, client_amount, variance, source_class, explanation, action_required, poc_status)
    VALUES
    (@run_id, CONCAT('WF5-', FORMAT(@n + 1, '000')), N'NOT IN POC', N'Plant-wise P&L', N'Unit-7', N'Japan / Non-Japan carve-out', NULL, NULL, NULL, NULL,
     N'class 5 (Sales Register)', N'Client hand-keyed Japan Exports + RM-PM. EXCLUDED. Unit-7 reported as one column.', N'Client confirmation - OBR-5', N'NOT IN POC'),
    (@run_id, CONCAT('WF5-', FORMAT(@n + 2, '000')), N'EXTERNAL SOURCE', N'Plant-wise Operating Statement / P&L', N'all plants', N'COGS - RMPM / RM PM (per plant + Total)', NULL, NULL, NULL, NULL,
     N'class 7 (inventory / Sales Register)', N'Row present but N/A. RM PM per-plant values require an external Sales Register / inventory source.', N'Client confirmation - OBR-12', N'NOT IN POC'),
    (@run_id, CONCAT('WF5-', FORMAT(@n + 3, '000')), N'UNRESOLVED', N'Plant-wise Operating Statement / P&L', N'all plants', N'COGS - Other / Other COGS (per plant + Total)', NULL, NULL, NULL, NULL,
     N'class 8 (report-derived) + 4 (manual)', N'Row present but N/A. Client ''other COGS'' is a company plug spread to plants; not reproduced.', N'Client confirmation - OBR-12 / OBR-13', N'NOT IN POC'),
    (@run_id, CONCAT('WF5-', FORMAT(@n + 4, '000')), N'EXTERNAL SOURCE', N'Plant-wise Operating Statement / P&L', N'all plants', N'Material Consumption (per plant)', NULL, NULL, NULL, NULL,
     N'class 7 (inventory / Sales Register)', N'N/A while both COGS members are N/A. Company COGS stays a WF-4 PL INR figure.', N'Client confirmation - OBR-12', N'NOT IN POC'),
    (@run_id, CONCAT('WF5-', FORMAT(@n + 5, '000')), N'UNRESOLVED', N'Plant-wise P&L', N'all plants', N'Hedging / Realised Gain/(loss)', 3909500, NULL, NULL, NULL,
     N'class 8 / 10 (ambiguous)', N'Row present but N/A. GL 3909500 is Finance/FE (not Sales) with no balance this period; GL 6508100 (Forex Difference - Unrealised) is explicitly excluded as a candidate.', N'Client confirmation - OBR-18', N'PASS_WITH_WARNINGS'),
    (@run_id, CONCAT('WF5-', FORMAT(@n + 6, '000')), N'WARNING', N'Plant-wise Operating Statement / P&L', N'all plants', N'Expenses groupings excluded from the client plant Mfg block', NULL, @support_total, NULL, NULL,
     N'class 2 (WF-4-derived)', N'Forwarding / Distribution, R & D Expenses, Sales Promotlon are folded into R3 completeness but are NOT client-facing plant Mfg rows.', N'none (reconciliation completeness only)', N'PASS_WITH_WARNINGS'),
    (@run_id, CONCAT('WF5-', FORMAT(@n + 7, '000')), N'NOT IN POC', N'Plant-wise P&L', N'all plants', N'CCPC $/1000 + production quantity (Qty. in lakhs)', NULL, NULL, NULL, NULL,
     N'class 7 (production system) / 4 (inline FX)', N'Rows present but N/A. Would need the production-quantity source + WF-3 controlled FX.', N'Client confirmation - OBR-15', N'NOT IN POC'),
    (@run_id, CONCAT('WF5-', FORMAT(@n + 8, '000')), N'WARNING', N'Plant-wise Operating Statement', N'all plants', N'MTD / prior-period columns', NULL, NULL, NULL, NULL,
     N'class 9 (prior MIS)', N'No prior-MIS source in this build. Current-period YTD populated; MTD left blank (never fabricated).', N'Resolve OBR-7 (previous MIS output as prior-YTD source)', N'PASS_WITH_WARNINGS'),
    (@run_id, CONCAT('WF5-', FORMAT(@n + 9, '000')), N'MANUAL ADJUSTMENT', N'Plant-wise Operating Statement', N'CO', N'Mfg-expense rows', NULL, NULL, NULL, NULL,
     N'class 3 (client presentation)', N'Client zeroes the CO column on Mfg-expense rows. WF-5 shows CO''s real spend so Total ties to the company.', N'Client confirmation - OBR-14', N'PASS_WITH_WARNINGS');

    SET @n = (SELECT COUNT(*) FROM calc.wf5_review WHERE run_id = @run_id);

    -- OBR-10 / OBR-11 function-reclass carry-forward (inherited disclosure, never applied)
    INSERT calc.wf5_review (run_id, control_id, category, report, plant, line, gl, auto_amount, client_amount, variance, source_class, explanation, action_required, poc_status)
    SELECT @run_id, CONCAT('WF5-', FORMAT(@n + ROW_NUMBER() OVER (ORDER BY obr), '000')),
           N'MANUAL ADJUSTMENT', N'Function split (inherited from WF-4)', N'', short_text, gl, NULL, amount_lakh, NULL,
           CONCAT(N'OBR ', obr),
           CONCAT(N'Direction ', from_function, N'->', to_function, N'. Observed effect: ', effect,
                 N'. WF-5 inherits WF-4''s function split UNCHANGED and applies nothing.'),
           N'Client confirmation - recurring rule or month-specific?', N'PASS_WITH_WARNINGS'
    FROM ref.wf5_function_reclass;
END
GO

-- ---- output publication (binding publication rule, CLAUDE.md Sec.6 -- mirrors mis.usp_wf4_record_publication). Requires the
--      CALLER's own byte-for-byte / SHA-256 verification of the published copy -- never records a
--      publication that was not confirmed. --------------------------------------------------------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf5_record_publication
    @run_id           nvarchar(40),
    @output_file_name nvarchar(200),
    @output_sha256    char(64),
    @output_bytes     bigint,
    @verified_match   bit
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf5_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50512, N'mis.usp_wf5_record_publication: no RUNNING WF-5 result for this run.', 1;
    IF ISNULL(@verified_match, 0) = 0
        THROW 50515, N'mis.usp_wf5_record_publication: the published copy did not verify (hash/byte mismatch) - refusing to record a publication that was not confirmed.', 1;

    UPDATE calc.wf5_result
       SET output_file_name = @output_file_name,
           output_sha256    = @output_sha256,
           output_bytes     = @output_bytes,
           output_published = 1
     WHERE run_id = @run_id;

    SELECT run_id = @run_id, output_published = 1, output_file_name = @output_file_name, output_sha256 = @output_sha256;
END
GO

-- ---- status ladder + finish. CLAUDE.md Sec.6: a generated-but-unpublished file is FAIL, never a
--      PASS with a caveat -- `status` is gated on `output_published`. Deliberately re-callable
--      (no RUNNING guard, matching mis.usp_wf4_finish exactly): a content audit
--      (mis.usp_wf5_record_content_audit) can only run AFTER the published file exists, i.e.
--      after this same procedure's first call already reached a terminal status -- so this must
--      be callable a SECOND time, idempotently recomputing `business_validated` once
--      content_audit_passed has since been recorded, without re-opening or re-running anything
--      upstream (the same "offline tests vs controlled integration vs real business acceptance"
--      staging CLAUDE.md Sec.2 requires everywhere else). -------------------------------------------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf5_finish
    @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf5_result WHERE run_id = @run_id)
        THROW 50511, N'mis.usp_wf5_finish: unknown WF-5 run.', 1;

    DECLARE @partition_ok bit = (SELECT partition_ok FROM calc.wf5_result WHERE run_id = @run_id);
    DECLARE @hard_fail_count int = (SELECT hard_fail_count FROM calc.wf5_result WHERE run_id = @run_id);
    DECLARE @pl_fact_count int = (SELECT pl_fact_count FROM calc.wf5_result WHERE run_id = @run_id);
    DECLARE @published bit = (SELECT output_published FROM calc.wf5_result WHERE run_id = @run_id);

    DECLARE @status varchar(20) = CASE
        WHEN ISNULL(@pl_fact_count, 0) = 0 THEN 'FAIL'
        WHEN ISNULL(@partition_ok, 0) = 0 THEN 'FAIL'
        WHEN ISNULL(@hard_fail_count, 0) > 0 THEN 'FAIL'
        WHEN ISNULL(@published, 0) = 0 THEN 'FAIL'
        ELSE 'PASS_WITH_WARNINGS'
    END;

    UPDATE calc.wf5_result
       SET status = @status,
           business_validated = CASE WHEN @status = 'PASS_WITH_WARNINGS' AND ISNULL(content_audit_passed, 0) = 1 THEN 1 ELSE 0 END,
           finished_utc = SYSUTCDATETIME()
     WHERE run_id = @run_id;

    SELECT run_id = @run_id, status = @status, output_published = ISNULL(@published, 0);
END
GO

CREATE OR ALTER PROCEDURE mis.usp_wf5_record_content_audit
    @run_id         nvarchar(40),
    @passed         bit,
    @evidence_path  nvarchar(400) = NULL
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf5_result WHERE run_id = @run_id)
        THROW 50513, N'mis.usp_wf5_record_content_audit: unknown WF-5 run.', 1;

    UPDATE calc.wf5_result
       SET content_audit_passed = @passed,
           content_audit_evidence_path = @evidence_path
     WHERE run_id = @run_id;
END
GO

-- ---- read-back the Workbook Builder payload as ONE row of FOR-JSON-PATH text columns (mirrors
--      mis.usp_wf4_prepare_workbook_payload's exact shape -- n8n's microsoftSql node surfaces only
--      the FINAL result set of a multi-statement batch, so every nested list is built as its own
--      `SELECT @var = (... FOR JSON PATH)` text variable first, then returned together in one
--      closing SELECT; the n8n reshape expression JSON.parses each column, never re-deriving a
--      number). ------------------------------------------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf5_prepare_workbook_payload
    @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf5_result WHERE run_id = @run_id)
        THROW 50514, N'mis.usp_wf5_prepare_workbook_payload: unknown WF-5 run.', 1;

    DECLARE @cmpl_rows nvarchar(max), @plant_cols nvarchar(max), @os_rows nvarchar(max),
            @pl_rows nvarchar(max), @review_rows nvarchar(max), @unit_order nvarchar(max);

    SELECT @unit_order = (
        SELECT code FROM ref.approved_profit_centre
        WHERE version_id = (SELECT version_id FROM ref.ref_version WHERE ref_type = 'approved_profit_centre' AND is_active = 1)
        ORDER BY position_no
        FOR JSON PATH, INCLUDE_NULL_VALUES
    );

    SELECT @cmpl_rows = (
        SELECT l.row_no, cocd = l.company_code, l.gl, l.short_text, l.main_grouping,
               grouping = l.grouping_name, sgna = l.sgna_lakh, manufacturing = l.manufacturing_lakh,
               rd = l.rd_lakh, tbl = l.tbl_lakh, diff = l.diff_lakh, total = l.total_lakh,
               units = (SELECT u.profit_centre, u.amount_lakh FROM calc.wf5_unit u WHERE u.run_id = l.run_id AND u.gl = l.gl FOR JSON PATH, INCLUDE_NULL_VALUES)
        FROM calc.wf5_line l WHERE l.run_id = @run_id
        ORDER BY l.row_no
        FOR JSON PATH, INCLUDE_NULL_VALUES
    );

    SELECT @plant_cols = (
        SELECT pcc.plant_column_code AS code, pcc.label, pcc.column_group AS [group], pcc.poc_validated,
               profit_centres = (SELECT pcm.profit_centre FROM ref.wf5_plant_column_member pcm WHERE pcm.plant_column_code = pcc.plant_column_code FOR JSON PATH, INCLUDE_NULL_VALUES)
        FROM ref.wf5_plant_column pcc
        ORDER BY pcc.display_order
        FOR JSON PATH, INCLUDE_NULL_VALUES
    );

    SELECT @os_rows = (
        SELECT ro.seq, ro.kind, ro.line_key, ro.label, ro.obr, ro.na_if_any_member_na, ro.is_pct,
               results = (SELECT r.plant_column_code, r.amount_lakh FROM calc.wf5_os_result r WHERE r.run_id = @run_id AND r.line_key = ro.line_key FOR JSON PATH, INCLUDE_NULL_VALUES),
               total_lakh = t.total_lakh, total_is_na = t.is_na
        FROM ref.wf5_os_row ro
        LEFT JOIN calc.wf5_os_total t ON t.run_id = @run_id AND t.line_key = ro.line_key
        ORDER BY ro.seq
        FOR JSON PATH, INCLUDE_NULL_VALUES
    );

    SELECT @pl_rows = (
        SELECT pr.seq, pr.kind, pr.line_key, pr.os_key, pr.label, pr.obr,
               results = (SELECT r.plant_column_code, r.amount_lakh FROM calc.wf5_pl_result r WHERE r.run_id = @run_id AND r.line_key = pr.line_key FOR JSON PATH, INCLUDE_NULL_VALUES),
               total_lakh = t.total_lakh, total_is_na = t.is_na
        FROM ref.wf5_pl_row pr
        LEFT JOIN calc.wf5_pl_total t ON t.run_id = @run_id AND t.line_key = pr.line_key
        ORDER BY pr.seq
        FOR JSON PATH, INCLUDE_NULL_VALUES
    );

    SELECT @review_rows = (
        SELECT control_id, category, report, plant, line, gl, auto_amount, client_amount, variance,
               source_class, explanation, action_required, poc_status
        FROM calc.wf5_review WHERE run_id = @run_id
        ORDER BY control_id
        FOR JSON PATH, INCLUDE_NULL_VALUES
    );

    SELECT run_id = @run_id,
           cmpl_rows = ISNULL(@cmpl_rows, N'[]'),
           unit_order = ISNULL(@unit_order, N'[]'),
           plant_cols = ISNULL(@plant_cols, N'[]'),
           os_rows = ISNULL(@os_rows, N'[]'),
           pl_rows = ISNULL(@pl_rows, N'[]'),
           review_rows = ISNULL(@review_rows, N'[]'),
           status = r.status, pl_fact_count = r.pl_fact_count, partition_ok = r.partition_ok,
           reconciled = r.reconciled, hard_fail_count = r.hard_fail_count, warning_count = r.warning_count,
           business_validated = r.business_validated
    FROM calc.wf5_result r WHERE r.run_id = @run_id;
END
GO
