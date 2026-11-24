-- R__22: WF-6C dormant/disputed profit-centre audit procedures.
-- Implements docs/migration/wf6-dormant-profit-centre-audit-requirement.md.
-- All amounts stored at decimal(38,10) precision -- no premature rounding.
-- Callable only after a WF-6 master run has reached a terminal status (PASS/REVIEW/FAIL).
--
-- Data source: calc.wf4_unit (profit_centre-level amounts) joined to calc.wf4_line (GL class,
-- description) from WF-4's own child run recorded in calc.wf6_child_run. WF-4 is the earliest
-- phase that stores per-profit-centre unit amounts alongside PL GL classification; the amounts
-- match WF-1's raw TB data exactly (WF-4 re-stages the same source without reclassification).
-- The 5 dormant profit centres are those in ref.function_unit variant='GOOGLE_CONFIG' with
-- function_code='DROP' (recorded in V0004/R__09: 1120, 1150, 1460, 1715, 1799).

-- ---- run the dormant audit and insert rows into calc.wf6c_dormant_audit ---------------------
CREATE OR ALTER PROCEDURE mis.usp_wf6c_run_dormant_audit
    @master_run_id   nvarchar(40),
    @source_sha256   char(64)   = NULL,
    @output_sha256   char(64)   = NULL
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;

    -- Guard 1: master run must exist and be terminal
    DECLARE @wf6_status varchar(20) = (SELECT status FROM calc.wf6_result WHERE run_id = @master_run_id);
    IF @wf6_status IS NULL
        THROW 50700, N'mis.usp_wf6c_run_dormant_audit: unknown master_run_id.', 1;
    IF @wf6_status NOT IN ('PASS','REVIEW','FAIL')
        THROW 50701, N'mis.usp_wf6c_run_dormant_audit: master run has not reached a terminal status -- dormant-PC audit must run after the final report gate.', 1;

    -- Guard 2: idempotency -- if a summary row already exists, return it without re-running
    IF EXISTS (SELECT 1 FROM calc.wf6c_audit_summary WHERE master_run_id = @master_run_id)
    BEGIN
        SELECT s.master_run_id, s.audit_row_count, s.gross_positive_lakh, s.gross_negative_lakh,
               s.net_impact_lakh, s.dormant_with_activity_count, s.unresolved_count,
               s.source_workbook_sha256, s.output_workbook_sha256,
               audit_action = N'ALREADY_RUN'
          FROM calc.wf6c_audit_summary s WHERE s.master_run_id = @master_run_id;
        RETURN;
    END

    -- Find the WF-4 child run for this master run (source of profit-centre unit amounts)
    DECLARE @wf4_run_id nvarchar(40) = (
        SELECT TOP 1 cr.child_run_id
          FROM calc.wf6_child_run cr
         WHERE cr.run_id = @master_run_id
           AND cr.workflow_code = 'WF-4'
    );
    IF @wf4_run_id IS NULL
        THROW 50702, N'mis.usp_wf6c_run_dormant_audit: no WF-4 child run recorded for this master run.', 1;

    -- Dormant profit centres: those in GOOGLE_CONFIG with function_code = DROP
    DECLARE @DORMANT_PCS TABLE (profit_centre varchar(10) NOT NULL PRIMARY KEY);
    INSERT INTO @DORMANT_PCS (profit_centre)
    SELECT profit_centre FROM ref.function_unit
     WHERE variant = 'GOOGLE_CONFIG' AND function_code = 'DROP';

    IF NOT EXISTS (SELECT 1 FROM @DORMANT_PCS)
        THROW 50703, N'mis.usp_wf6c_run_dormant_audit: no GOOGLE_CONFIG DROP profit centres found in ref.function_unit -- ref data missing.', 1;

    -- Insert per-row detail.
    -- One row per (profit_centre, gl) pair that has non-zero activity in the dormant set.
    -- amount is stored in INR (not lakh) -- wf4_unit.amount is in INR per V0017 schema.
    -- The computed column amount_lakh in calc.wf6c_dormant_audit handles the lakh conversion.
    INSERT INTO calc.wf6c_dormant_audit (
        master_run_id, wf3_run_id, profit_centre_id, gl_account, gl_description,
        function_unit, amount_inr_exact, source_row_ref,
        classification_rule_version, source_workbook_sha256, output_workbook_sha256,
        disposition
    )
    SELECT
        @master_run_id,
        @wf4_run_id,       -- stored in wf3_run_id column -- semantically the source child run
        u.profit_centre,
        l.gl,
        l.short_text,
        fu.function_code,
        CAST(u.amount AS decimal(38,10)),
        N'calc.wf4_unit.run_id=' + @wf4_run_id
            + N',gl=' + CAST(l.gl AS nvarchar(20))
            + N',profit_centre=' + u.profit_centre,
        N'GOOGLE_CONFIG/DROP V0004',
        @source_sha256,
        @output_sha256,
        CASE
            WHEN ABS(u.amount) <= 100.0   THEN N'EXPECTED'
            ELSE N'DORMANT_WITH_ACTIVITY'
        END
      FROM calc.wf4_unit  u
      JOIN calc.wf4_line  l  ON l.run_id = u.run_id AND l.gl = u.gl
      JOIN @DORMANT_PCS   dp ON dp.profit_centre = u.profit_centre
      JOIN ref.function_unit fu ON fu.variant = 'GOOGLE_CONFIG' AND fu.profit_centre = u.profit_centre
     WHERE u.run_id = @wf4_run_id
       AND l.gl_class = 'PL'          -- dormant-PC issue is specifically about P&L function split
       AND ABS(u.amount) > 0.0;       -- zero amounts are unambiguously EXPECTED, skip them

    -- Rollup summary
    INSERT INTO calc.wf6c_audit_summary (
        master_run_id, audit_row_count,
        gross_positive_lakh, gross_negative_lakh, net_impact_lakh,
        dormant_with_activity_count, unresolved_count,
        source_workbook_sha256, output_workbook_sha256
    )
    SELECT
        @master_run_id,
        COUNT(*),
        COALESCE(SUM(CASE WHEN amount_inr_exact > 0 THEN amount_lakh ELSE 0.0 END), 0.0),
        COALESCE(SUM(CASE WHEN amount_inr_exact < 0 THEN amount_lakh ELSE 0.0 END), 0.0),
        COALESCE(SUM(amount_lakh), 0.0),
        SUM(CASE WHEN disposition = N'DORMANT_WITH_ACTIVITY' THEN 1 ELSE 0 END),
        SUM(CASE WHEN disposition = N'UNRESOLVED'            THEN 1 ELSE 0 END),
        @source_sha256,
        @output_sha256
      FROM calc.wf6c_dormant_audit
     WHERE master_run_id = @master_run_id;

    -- Return summary
    SELECT s.master_run_id, s.audit_row_count, s.gross_positive_lakh, s.gross_negative_lakh,
           s.net_impact_lakh, s.dormant_with_activity_count, s.unresolved_count,
           s.source_workbook_sha256, s.output_workbook_sha256,
           audit_action = N'RAN'
      FROM calc.wf6c_audit_summary s WHERE s.master_run_id = @master_run_id;
END
GO

-- ---- read-only summary retrieval (for n8n and for the orchestrator reporting) ---------------
CREATE OR ALTER PROCEDURE mis.usp_wf6c_get_audit_summary
    @master_run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;
    IF NOT EXISTS (SELECT 1 FROM calc.wf6c_audit_summary WHERE master_run_id = @master_run_id)
        THROW 50704, N'mis.usp_wf6c_get_audit_summary: no WF-6C audit summary for this master_run_id.', 1;

    SELECT s.master_run_id, s.audit_row_count, s.gross_positive_lakh, s.gross_negative_lakh,
           s.net_impact_lakh, s.dormant_with_activity_count, s.unresolved_count, s.completed_utc
      FROM calc.wf6c_audit_summary s
     WHERE s.master_run_id = @master_run_id;
END
GO

-- ---- detail retrieval (for the CLI report tool tools/verify/wf6c_dormant_audit_report.py) ---
CREATE OR ALTER PROCEDURE mis.usp_wf6c_get_audit_detail
    @master_run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;
    SELECT d.audit_id, d.master_run_id, d.wf3_run_id,
           d.profit_centre_id, d.gl_account, d.gl_description, d.function_unit,
           d.amount_inr_exact, d.amount_lakh,
           d.source_row_ref, d.classification_rule_version, d.disposition, d.audit_timestamp,
           d.source_workbook_sha256, d.output_workbook_sha256
      FROM calc.wf6c_dormant_audit d
     WHERE d.master_run_id = @master_run_id
     ORDER BY d.profit_centre_id, d.gl_account;
END
GO

-- ---- combined workbook-payload gather for WF-6 finalization (n8n Stage 4) -------------------
-- One proc, one SQL node: assembles all the JSON sub-payloads the mis_wf6_finalize builder
-- route needs. The WF-4 payload queries replicate mis.usp_wf4_prepare_workbook_payload (R__15)
-- exactly, except without the RUNNING status guard -- the WF-6 finalize step runs after WF-4
-- has already completed (PASS_WITH_WARNINGS) and its calc.wf4_* tables are immutable.
-- The TB/PL/BS payloads are captured via INSERT...EXEC from R__20/R__21's procedures.
-- Returns ONE row so the n8n MSSQL node carries exactly one item.
CREATE OR ALTER PROCEDURE mis.usp_wf6_prepare_workbook_payload
    @master_run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;

    -- Guard: master run must be terminal
    IF NOT EXISTS (SELECT 1 FROM calc.wf6_result WHERE run_id = @master_run_id
                   AND status IN ('PASS','REVIEW','FAIL'))
        THROW 50710, N'mis.usp_wf6_prepare_workbook_payload: master run must be terminal (PASS/REVIEW/FAIL).', 1;

    -- Child run IDs
    DECLARE @wf4_run_id nvarchar(40) = (
        SELECT TOP 1 child_run_id FROM calc.wf6_child_run
         WHERE run_id = @master_run_id AND workflow_code = 'WF-4');
    IF @wf4_run_id IS NULL
        THROW 50711, N'mis.usp_wf6_prepare_workbook_payload: no WF-4 child run recorded.', 1;

    DECLARE @wf2_run_id nvarchar(40) = (
        SELECT TOP 1 child_run_id FROM calc.wf6_child_run
         WHERE run_id = @master_run_id AND workflow_code = 'WF-2');
    IF @wf2_run_id IS NULL
        THROW 50712, N'mis.usp_wf6_prepare_workbook_payload: no WF-2 child run recorded.', 1;

    DECLARE @wf5_run_id nvarchar(40) = (
        SELECT TOP 1 child_run_id FROM calc.wf6_child_run
         WHERE run_id = @master_run_id AND workflow_code = 'WF-5');
    IF @wf5_run_id IS NULL
        THROW 50713, N'mis.usp_wf6_prepare_workbook_payload: no WF-5 child run recorded.', 1;

    -- WF-4 output metadata
    DECLARE @wf4_output_file_name nvarchar(260) = (
        SELECT output_file_name FROM calc.wf4_result WHERE run_id = @wf4_run_id);
    DECLARE @wf4_output_sha256 char(64) = (
        SELECT output_sha256 FROM calc.wf4_result WHERE run_id = @wf4_run_id);

    -- WF-4 payload sub-components (same queries as usp_wf4_prepare_workbook_payload, no status guard)
    DECLARE @raw_rows         nvarchar(max);
    DECLARE @budget_rows      nvarchar(max);
    DECLARE @facts            nvarchar(max);
    DECLARE @unit_order       nvarchar(max);
    DECLARE @pl_inr_line_defs nvarchar(max);
    DECLARE @pl_inr_results   nvarchar(max);
    DECLARE @crosswalk        nvarchar(max);
    DECLARE @poc_hardcodes    nvarchar(max);

    SELECT @raw_rows = (
        SELECT l.row_no, l.gl, l.short_text, l.crcy,
               bal    = (SELECT TOP 1 mis.fn_parse_decimal(value_text) FROM stg.wf4_cell
                          WHERE run_id = l.run_id AND source_code = 'RAW_TB'
                            AND row_no = l.row_no AND col_no = 7),
               debit  = (SELECT TOP 1 mis.fn_parse_decimal(value_text) FROM stg.wf4_cell
                          WHERE run_id = l.run_id AND source_code = 'RAW_TB'
                            AND row_no = l.row_no AND col_no = 8),
               credit = (SELECT TOP 1 mis.fn_parse_decimal(value_text) FROM stg.wf4_cell
                          WHERE run_id = l.run_id AND source_code = 'RAW_TB'
                            AND row_no = l.row_no AND col_no = 9),
               units  = (SELECT u.position_no, amount = u.amount
                           FROM calc.wf4_unit u
                          WHERE u.run_id = l.run_id AND u.gl = l.gl
                          FOR JSON PATH, INCLUDE_NULL_VALUES)
          FROM calc.wf4_line l WHERE l.run_id = @wf4_run_id
          FOR JSON PATH, INCLUDE_NULL_VALUES);

    SELECT @budget_rows = (
        SELECT row_no, label = N'',
               values_ = (SELECT amount_inr_lakh FROM calc.wf4_budget_cell b2
                           WHERE b2.run_id = b1.run_id AND b2.row_no = b1.row_no
                           ORDER BY period_index FOR JSON PATH, INCLUDE_NULL_VALUES)
          FROM (SELECT DISTINCT run_id, row_no FROM calc.wf4_budget_cell
                 WHERE run_id = @wf4_run_id) b1
          FOR JSON PATH, INCLUDE_NULL_VALUES);

    SELECT @facts = (
        SELECT f.gl, cocd = f.company_code, short_text = N'', section = f.section,
               op_main = f.op_main, op_mapping = f.op_mapping,
               sgna = f.sgna_lakh, manufacturing = f.manufacturing_lakh,
               rd = f.rd_lakh, tbl = f.tbl_lakh, diff = f.diff_lakh, total = f.total_lakh,
               units = (SELECT fu.profit_centre AS [key], fu.amount_lakh AS value
                           FROM calc.wf4_fact_unit fu
                          WHERE fu.run_id = f.run_id AND fu.gl = f.gl
                          FOR JSON PATH, INCLUDE_NULL_VALUES)
          FROM calc.wf4_fact f WHERE f.run_id = @wf4_run_id
          FOR JSON PATH, INCLUDE_NULL_VALUES);

    SELECT @unit_order = (SELECT code FROM ref.approved_profit_centre
                           WHERE version_id = (SELECT version_id FROM ref.ref_version
                                                WHERE ref_type = 'approved_profit_centre'
                                                  AND is_active = 1)
                           ORDER BY position_no FOR JSON PATH, INCLUDE_NULL_VALUES);

    SELECT @pl_inr_line_defs = (
        SELECT l.line_key, l.label, l.row_type, l.section,
               section_sign = ISNULL(sm.section_sign, 1),
               zero_line = l.zero_line, hardcode_key = l.hardcode_key, formula = l.formula,
               components = (SELECT c.section, c.mapping, c.function_code AS [function]
                               FROM ref.wf4_pl_inr_component c
                              WHERE c.line_key = l.line_key ORDER BY c.seq
                              FOR JSON PATH, INCLUDE_NULL_VALUES),
               adjustments = (SELECT a.hardcode_key, a.ref_line_key, a.op
                                FROM ref.wf4_pl_inr_adjustment a
                               WHERE a.line_key = l.line_key ORDER BY a.seq
                               FOR JSON PATH, INCLUDE_NULL_VALUES),
               sum_keys = (SELECT m.member_key FROM ref.wf4_pl_inr_subtotal_member m
                            WHERE m.line_key = l.line_key ORDER BY m.seq
                            FOR JSON PATH, INCLUDE_NULL_VALUES)
          FROM ref.wf4_pl_inr_line l
          LEFT JOIN ref.section_map sm ON sm.section_name = l.section
         ORDER BY l.line_order
          FOR JSON PATH, INCLUDE_NULL_VALUES);

    SELECT @pl_inr_results = (
        SELECT line_key, actual_lakh, budget_lakh, variance_lakh, variance_pct, budget_status
          FROM calc.wf4_pl_inr_result WHERE run_id = @wf4_run_id
          FOR JSON PATH, INCLUDE_NULL_VALUES);

    SELECT @crosswalk = (
        SELECT x.pl_inr_key AS [key],
               budget_rows = (SELECT x2.budget_row FROM ref.wf4_budget_crosswalk x2
                               WHERE x2.pl_inr_key = x.pl_inr_key
                               FOR JSON PATH, INCLUDE_NULL_VALUES),
               status = MAX(x.status)
          FROM ref.wf4_budget_crosswalk x
         GROUP BY x.pl_inr_key
          FOR JSON PATH, INCLUDE_NULL_VALUES);

    SELECT @poc_hardcodes = (
        SELECT REPLACE(param_name, 'wf4_', '') AS [key],
               value = CAST(param_value AS decimal(19,6)), label = note, source = source,
               status = approved_by
          FROM ref.parameter WHERE param_name LIKE 'wf4_%'
          FOR JSON PATH, INCLUDE_NULL_VALUES);

    -- WF-5 sub-payload: plant_cols, os_rows, pl_rows (same queries as usp_wf5_prepare_workbook_payload
    -- in R__17, without the RUNNING status guard -- WF-5 has already completed when WF-6 finalises)
    DECLARE @wf5_plant_cols nvarchar(max);
    SELECT @wf5_plant_cols = (
        SELECT pcc.plant_column_code AS code, pcc.label, pcc.column_group AS [group], pcc.poc_validated,
               profit_centres = (SELECT pcm.profit_centre FROM ref.wf5_plant_column_member pcm
                                  WHERE pcm.plant_column_code = pcc.plant_column_code
                                  FOR JSON PATH, INCLUDE_NULL_VALUES)
          FROM ref.wf5_plant_column pcc
         ORDER BY pcc.display_order
          FOR JSON PATH, INCLUDE_NULL_VALUES);

    DECLARE @wf5_unit_order nvarchar(max);
    SELECT @wf5_unit_order = (
        SELECT code FROM ref.approved_profit_centre
         WHERE version_id = (SELECT version_id FROM ref.ref_version
                              WHERE ref_type = 'approved_profit_centre' AND is_active = 1)
         ORDER BY position_no
          FOR JSON PATH, INCLUDE_NULL_VALUES);

    DECLARE @wf5_os_rows nvarchar(max);
    SELECT @wf5_os_rows = (
        SELECT ro.seq, ro.kind, ro.line_key, ro.label, ro.obr, ro.na_if_any_member_na, ro.is_pct,
               results = (SELECT r.plant_column_code, r.amount_lakh
                            FROM calc.wf5_os_result r
                           WHERE r.run_id = @wf5_run_id AND r.line_key = ro.line_key
                           FOR JSON PATH, INCLUDE_NULL_VALUES),
               total_lakh = t.total_lakh, total_is_na = t.is_na
          FROM ref.wf5_os_row ro
          LEFT JOIN calc.wf5_os_total t ON t.run_id = @wf5_run_id AND t.line_key = ro.line_key
         ORDER BY ro.seq
          FOR JSON PATH, INCLUDE_NULL_VALUES);

    DECLARE @wf5_pl_rows nvarchar(max);
    SELECT @wf5_pl_rows = (
        SELECT pr.seq, pr.kind, pr.line_key, pr.os_key, pr.label, pr.obr,
               results = (SELECT r.plant_column_code, r.amount_lakh
                            FROM calc.wf5_pl_result r
                           WHERE r.run_id = @wf5_run_id AND r.line_key = pr.line_key
                           FOR JSON PATH, INCLUDE_NULL_VALUES),
               total_lakh = t.total_lakh, total_is_na = t.is_na
          FROM ref.wf5_pl_row pr
          LEFT JOIN calc.wf5_pl_total t ON t.run_id = @wf5_run_id AND t.line_key = pr.line_key
         ORDER BY pr.seq
          FOR JSON PATH, INCLUDE_NULL_VALUES);

    -- ---- PL INR monthly history / PL USD (added 2026-11-05, board-workbook enhancement) ------
    -- Purely additive: three new output columns below, no existing column/value changed. Reuses
    -- R__23's own read-only procs (mis.usp_wf6_get_pl_inr_history / _get_usd_rate_history) via
    -- INSERT...EXEC into a table variable, the SAME pattern this procedure's own TB/PL/BS
    -- payload assembly already uses a few lines below.
    DECLARE @current_period nvarchar(7) = (
        SELECT reporting_period FROM calc.wf4_result WHERE run_id = @wf4_run_id);
    DECLARE @fy_start_period nvarchar(7) = (
        CASE WHEN TRY_CAST(RIGHT(@current_period, 2) AS int) >= 4
             THEN LEFT(@current_period, 4) + N'-04'
             ELSE CAST(CAST(LEFT(@current_period, 4) AS int) - 1 AS nvarchar(4)) + N'-04' END);

    DECLARE @pl_inr_history_tbl TABLE (
        reporting_period nvarchar(40), run_id nvarchar(40), status varchar(20),
        content_audit_passed bit, line_key varchar(40),
        actual_lakh decimal(19,4), budget_lakh decimal(19,4));
    INSERT INTO @pl_inr_history_tbl
        EXEC mis.usp_wf6_get_pl_inr_history @fy_start_period = @fy_start_period, @through_period = @current_period;
    DECLARE @pl_inr_history nvarchar(max) = (
        SELECT reporting_period, run_id, status, content_audit_passed, line_key, actual_lakh, budget_lakh
          FROM @pl_inr_history_tbl FOR JSON PATH, INCLUDE_NULL_VALUES);

    DECLARE @usd_rate_history_tbl TABLE (
        reporting_period nvarchar(40), usd_rate decimal(19,6),
        recorded_run_id nvarchar(40), recorded_utc datetime2(3));
    INSERT INTO @usd_rate_history_tbl
        EXEC mis.usp_wf6_get_usd_rate_history @fy_start_period = @fy_start_period, @through_period = @current_period;
    DECLARE @usd_rate_history nvarchar(max) = (
        SELECT reporting_period, usd_rate FROM @usd_rate_history_tbl FOR JSON PATH, INCLUDE_NULL_VALUES);

    -- Manually maintained, disclosed convention (same as every other wf4_* POC constant):
    -- ref.parameter.wf6_pl_usd_current_rate (seeded in V0023) is the CURRENT period's own
    -- authoritative USD rate; absent (NULL) leaves PL USD un-built entirely (mis_wf6_finalize.py
    -- already treats a missing/zero rate as "don't build PL USD"), never a fabricated default.
    DECLARE @current_usd_rate decimal(19,6) = (
        SELECT TRY_CAST(param_value AS decimal(19,6)) FROM ref.parameter
         WHERE param_name = N'wf6_pl_usd_current_rate');

    -- Found live, 2026-11-05 (five-month board-workbook E2E test): usp_wf6_record_usd_rate (R__23)
    -- was authored to freeze each period's own rate the first time its workbook is finalized --
    -- the exact mechanism every LATER period's own PL USD history read relies on -- but no caller
    -- ever actually invoked it, so ref.wf4_usd_rate_history stayed permanently empty and every
    -- historical month would show as a disclosed USD gap forever, never a real frozen rate. Fixed
    -- here, the one place this procedure already knows both the current period and its own child
    -- WF-4 run_id. Idempotent on a re-run of the SAME period at the SAME rate (the proc's own
    -- no-op branch); a later re-run at a genuinely DIFFERENT rate still THROWs by design, since a
    -- closed period's frozen rate must never be silently overwritten.
    IF @current_usd_rate IS NOT NULL
        EXEC mis.usp_wf6_record_usd_rate @reporting_period = @current_period,
             @usd_rate = @current_usd_rate, @run_id = @wf4_run_id;

    -- PL USD Budget-side rate (V0030, 2026-11-21): a SEPARATE, fixed-for-the-fiscal-year rate, never the
    -- period's own Actual rate above -- client feedback PL USD item 1. NULL (not a fabricated default) if
    -- the parameter is ever removed; mis_wf6_finalize.py/mis_wf6a_pl_statements.py already treat a missing
    -- rate as "show N/A", the same convention @current_usd_rate already follows.
    DECLARE @budget_usd_rate decimal(19,6) = (
        SELECT TRY_CAST(param_value AS decimal(19,6)) FROM ref.parameter
         WHERE param_name = N'pl_usd_budget_rate');

    -- BS PL Format's own monthly history (added 2026-11-05, same session, owner direction: "BS
    -- PL Format Sheet ... values for each month & Quarterly"). Uses the SAME @fy_start_period/
    -- @current_period already computed above for PL INR's own history.
    DECLARE @bs_history_tbl TABLE (
        reporting_period nvarchar(40), run_id nvarchar(40), mis_format nvarchar(200), balance decimal(19,4));
    INSERT INTO @bs_history_tbl
        EXEC mis.usp_wf6_get_bs_history @fy_start_period = @fy_start_period, @through_period = @current_period;
    DECLARE @bs_history nvarchar(max) = (
        SELECT reporting_period, run_id, mis_format, balance FROM @bs_history_tbl FOR JSON PATH, INCLUDE_NULL_VALUES);

    -- Per-GL monthly history for the PL / BS sheets (2026-11-18, customer feedback #8): cumulative balance per GL for
    -- every earlier month of the fiscal year, read from the latest successful WF-2 run of each period (R__23).
    DECLARE @gl_history_tbl TABLE (reporting_period nvarchar(40), gl int, balance decimal(19,4));
    INSERT INTO @gl_history_tbl
        EXEC mis.usp_wf6_get_gl_history @fy_start_period = @fy_start_period, @through_period = @current_period;
    DECLARE @gl_history nvarchar(max) = (
        SELECT reporting_period, gl, balance FROM @gl_history_tbl FOR JSON PATH, INCLUDE_NULL_VALUES);

    -- Plant wise Exp: earlier months' Expenses / Depreciation by profit centre (2026-11-18, customer request) -- read from the
    -- latest successful WF-4 run of each period (R__23); nothing new is stored.
    DECLARE @pexp_tbl TABLE (reporting_period nvarchar(40), profit_centre varchar(10), op_main nvarchar(100),
                             op_mapping nvarchar(100), amount_lakh decimal(19,6));
    INSERT INTO @pexp_tbl
        EXEC mis.usp_wf6_get_plant_exp_history @fy_start_period = @fy_start_period, @through_period = @current_period;
    DECLARE @pexp nvarchar(max) = (
        SELECT reporting_period, profit_centre, op_main, op_mapping, amount_lakh FROM @pexp_tbl FOR JSON PATH, INCLUDE_NULL_VALUES);

    -- Manual-entry monthly history (2026-11-24, client feedback item 1 / PL USD items 12+15): each earlier month's OWN accepted set's
    -- values for the fiscal year so far (R__24's mis.usp_wf6_get_manual_input_history) -- lets the workbook builder split the
    -- "manual_only" PL INR lines (e.g. intercompany_sales_usd_lakh, meiji_sales_lakh) by month for every run, not just April.
    DECLARE @me_hist_tbl TABLE (reporting_period nvarchar(40), input_key nvarchar(120), amount decimal(19,6));
    INSERT INTO @me_hist_tbl
        EXEC mis.usp_wf6_get_manual_input_history @fy_start_period = @fy_start_period, @through_period = @current_period;
    DECLARE @manual_entries_history nvarchar(max) = (
        SELECT reporting_period, input_key, amount FROM @me_hist_tbl FOR JSON PATH, INCLUDE_NULL_VALUES);

    -- Manual Entries (2026-11-20): the LATEST accepted input set of the run's period (V0025/R__24). The builder shows these values on the
    -- Manual Entries tab and links Mapping!B29 to them; the WF-4 calculation read the same rows (calc.wf4_result.manual_input_set_id).
    -- the column list MUST match mis.usp_manual_input_values exactly: INSERT ... EXEC fails outright on a mismatch (found live 2026-11-20
    -- when `origin`/`carried_from` were added to that proc but not here -- WF-6 returned HTTP 500).
    DECLARE @me_tbl TABLE (set_id int, reporting_period char(7), input_key nvarchar(120), amount decimal(19,6), source_file nvarchar(260),
                           source_sha256 char(64), loaded_by nvarchar(128), loaded_utc datetime2(3),
                           origin varchar(20), carried_from char(7));
    INSERT INTO @me_tbl (set_id, reporting_period, input_key, amount, source_file, source_sha256, loaded_by, loaded_utc, origin, carried_from)
        EXEC mis.usp_manual_input_values @reporting_period = @current_period;
    DECLARE @manual_entries nvarchar(max) = (
        SELECT set_id, reporting_period, input_key, amount, source_file, source_sha256, loaded_by, loaded_utc, origin, carried_from
        FROM @me_tbl FOR JSON PATH, INCLUDE_NULL_VALUES);

    -- The uploaded Budget sheet, cell for cell (2026-11-18, customer feedback #7: "Budget should be a copy paste from the
    -- upload sheet"). stg.wf4_cell already holds every cell of it; the old budget_rows payload dropped every label.
    DECLARE @budget_cells nvarchar(max) = (
        SELECT r = c.row_no, c = c.col_no, v = c.value_text
          FROM stg.wf4_cell c
         WHERE c.run_id = @wf4_run_id AND c.source_code = 'BUDGET'
         ORDER BY c.row_no, c.col_no
           FOR JSON PATH, INCLUDE_NULL_VALUES);

    -- The uploaded Budget sheet's own FORMATTING (hidden rows, column outline levels/widths, row heights, tab colour) -- client feedback
    -- 2026-11-23 item 3, "follow the formatting in the upload file". Recorded per reporting period by the Finance UI when the run starts
    -- (V0031 / R__28); the newest record wins. '{}' when none was captured (older runs): the builder then falls back to its zero-row rule.
    DECLARE @budget_format nvarchar(max) = (
        SELECT TOP (1) format_json FROM ctl.budget_sheet_format WHERE reporting_period = @current_period ORDER BY format_id DESC);

    -- TB/PL/BS payloads from R__20/R__21 (INSERT...EXEC is safe: those procs use no nested
    -- INSERT...EXEC themselves -- verified before writing this procedure)
    DECLARE @tb_result TABLE (wf2_run_id nvarchar(40), tb_rows nvarchar(max));
    INSERT INTO @tb_result (wf2_run_id, tb_rows)
        EXEC mis.usp_wf6a_prepare_tb_current_month_payload @wf2_run_id = @wf2_run_id;

    DECLARE @pl_result TABLE (wf2_run_id nvarchar(40), pl_rows nvarchar(max));
    INSERT INTO @pl_result (wf2_run_id, pl_rows)
        EXEC mis.usp_wf6a_prepare_pl_payload @wf2_run_id = @wf2_run_id;

    DECLARE @bs_result TABLE (wf2_run_id nvarchar(40), bs_rows nvarchar(max));
    INSERT INTO @bs_result (wf2_run_id, bs_rows)
        EXEC mis.usp_wf6a_prepare_bs_payload @wf2_run_id = @wf2_run_id;

    -- Return everything as one row
    SELECT
        wf4_run_id             = @wf4_run_id,
        wf2_run_id             = @wf2_run_id,
        wf4_output_file_name   = ISNULL(@wf4_output_file_name, N''),
        wf4_output_sha256      = ISNULL(@wf4_output_sha256, N''),
        wf4_raw_rows           = ISNULL(@raw_rows, N'[]'),
        wf4_budget_rows        = ISNULL(@budget_rows, N'[]'),
        wf4_facts              = ISNULL(@facts, N'[]'),
        wf4_unit_order         = ISNULL(@unit_order, N'[]'),
        wf4_pl_inr_line_defs   = ISNULL(@pl_inr_line_defs, N'[]'),
        wf4_pl_inr_results     = ISNULL(@pl_inr_results, N'[]'),
        wf4_crosswalk          = ISNULL(@crosswalk, N'[]'),
        wf4_poc_hardcodes      = ISNULL(@poc_hardcodes, N'[]'),
        tb_rows                = ISNULL((SELECT tb_rows FROM @tb_result), N'[]'),
        pl_rows                = ISNULL((SELECT pl_rows FROM @pl_result), N'[]'),
        bs_rows                = ISNULL((SELECT bs_rows FROM @bs_result), N'[]'),
        wf5_run_id             = @wf5_run_id,
        wf5_plant_cols         = ISNULL(@wf5_plant_cols, N'[]'),
        wf5_unit_order         = ISNULL(@wf5_unit_order, N'[]'),
        wf5_os_rows            = ISNULL(@wf5_os_rows, N'[]'),
        wf5_pl_rows            = ISNULL(@wf5_pl_rows, N'[]'),
        -- PL INR monthly history / PL USD (added 2026-11-05) -- all additive output columns;
        -- mis_wf6_finalize.py treats every one of these as optional (absent/NULL -> that
        -- feature is simply not built, never an error).
        wf4_pl_inr_current_period = @current_period,
        wf4_pl_inr_history         = ISNULL(@pl_inr_history, N'[]'),
        wf4_pl_usd_rate_history    = ISNULL(@usd_rate_history, N'[]'),
        wf4_pl_usd_current_rate    = @current_usd_rate,
        wf4_pl_usd_budget_rate     = @budget_usd_rate,
        wf4_bs_history             = ISNULL(@bs_history, N'[]'),
        wf4_gl_history             = ISNULL(@gl_history, N'[]'),
        wf4_budget_cells           = ISNULL(@budget_cells, N'[]'),
        wf4_budget_format          = ISNULL(@budget_format, N'{}'),
        wf4_plant_exp_history      = ISNULL(@pexp, N'[]'),
        wf4_manual_entries         = ISNULL(@manual_entries, N'[]'),
        wf4_manual_entries_history = ISNULL(@manual_entries_history, N'[]');
END
GO
