-- R__12: WF-2 (TB Current month) procedures.
--
-- SQL owns durable state and the business ARITHMETIC: typed lines, the per-GL reconciliation
-- against the approved INR 100 tolerance, dual-authority classification, findings and run
-- lineage. n8n orchestrates only. Source of the shape: services/mis_workbook_builder/
-- mis_wf2_tbcm.py (the offline oracle) and the EXECUTED Google WF-2 it documents.
--
-- Fail closed: a missing tolerance policy THROWs; a NULL verdict is never treated as a pass; a run
-- whose classification found an unmapped PL GL cannot be finished as PASS or WARN.

-- ---- open / route (mirrors mis.usp_wf1_open exactly) -------------------------------------------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf2_open
    @run_id              nvarchar(40),
    @reporting_period    nvarchar(40),
    @raw_tb_source_sheet nvarchar(120) = N'RAW TB',
    @source_kind         varchar(24)   = 'FIXTURE',
    @source_file         nvarchar(400) = NULL,
    @source_sha256       char(64)      = NULL,
    @config_version      nvarchar(40)  = NULL
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id)
        THROW 50240, N'mis.usp_wf2_open: unknown run_id - the run must be created first.', 1;

    IF @raw_tb_source_sheet IS NULL OR LTRIM(RTRIM(@raw_tb_source_sheet)) = N''
        THROW 50241, N'mis.usp_wf2_open: raw_tb_source_sheet must be non-blank.', 1;

    DECLARE @existing varchar(12) = (SELECT status FROM calc.wf2_result WHERE run_id = @run_id);

    IF @existing IN ('PASS', 'WARN', 'FAIL')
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
        DECLARE @period_block_msg nvarchar(500) = N'mis.usp_wf2_open: ' + @period_block;
        THROW 50614, @period_block_msg, 1;
    END

    DELETE calc.wf2_mapping       WHERE run_id = @run_id;
    DELETE calc.wf2_reconciliation WHERE run_id = @run_id;
    DELETE calc.wf2_unit           WHERE run_id = @run_id;
    DELETE calc.wf2_line           WHERE run_id = @run_id;
    DELETE stg.wf2_cell            WHERE run_id = @run_id;
    DELETE calc.wf2_result         WHERE run_id = @run_id;

    INSERT calc.wf2_result (run_id, reporting_period, config_version, raw_tb_source_sheet,
                            source_file, source_sha256, source_kind, status)
    VALUES (@run_id, @reporting_period, @config_version, @raw_tb_source_sheet,
            @source_file, @source_sha256, @source_kind, 'RUNNING');

    SELECT run_id = @run_id, open_action = 'RUN', status = 'RUNNING';
END
GO

-- ---- stage the source cells (RAW_TB only; a BUDGET cell in the same payload is silently ignored,
--      since WF-2 reuses the WF-1 structural-validate route purely for its cell extraction) -----------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf2_stage_cells
    @run_id     nvarchar(40),
    @cells_json nvarchar(max)
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf2_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50242, N'mis.usp_wf2_stage_cells: no RUNNING WF-2 result for this run - call mis.usp_wf2_open first.', 1;

    DELETE stg.wf2_cell WHERE run_id = @run_id;

    INSERT stg.wf2_cell (run_id, source_code, row_no, col_no, value_text)
    SELECT @run_id, 'RAW_TB', j.r, j.c, j.v
    FROM OPENJSON(@cells_json) WITH (
        s varchar(10)   '$.s',
        r int           '$.r',
        c int           '$.c',
        v nvarchar(400) '$.v'
    ) j
    WHERE j.s = 'RAW_TB' AND j.r IS NOT NULL AND j.c IS NOT NULL;

    IF NOT EXISTS (SELECT 1 FROM stg.wf2_cell WHERE run_id = @run_id)
        THROW 50243, N'mis.usp_wf2_stage_cells: no RAW_TB cells were staged - the source matrix was empty or malformed.', 1;
END
GO

-- ---- build one row per DISTINCT GL (first occurrence wins), flagging duplicates and fractional
--      GLs as non-fatal findings rather than silently truncating/dropping them --------------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf2_build_lines
    @run_id         nvarchar(40),
    @first_data_row int = 6,
    @unit_first_col int = 14
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf2_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50244, N'mis.usp_wf2_build_lines: no RUNNING WF-2 result for this run.', 1;

    DELETE calc.wf2_mapping       WHERE run_id = @run_id;
    DELETE calc.wf2_reconciliation WHERE run_id = @run_id;
    DELETE calc.wf2_unit           WHERE run_id = @run_id;
    DELETE calc.wf2_line           WHERE run_id = @run_id;

    -- Materialised once into a temp table: a CTE's scope is a single statement, and this candidate
    -- set is needed by three separate INSERTs below (wf2_line, two ctl.finding scans).
    SELECT row_no, col_no, value_text
    INTO #cell
    FROM stg.wf2_cell
    WHERE run_id = @run_id AND row_no >= @first_data_row;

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

    INSERT calc.wf2_line (run_id, gl, row_no, gl_class, short_text, crcy,
                          bal_carryforward, debit, credit, company_total, unit_sum)
    SELECT @run_id, r.gl, r.row_no,
           CASE WHEN r.gl < 2999999 THEN 'BS' ELSE 'PL' END,         -- the executed rule (ref.parameter.gl_bifurcation_bs_below)
           r.short_text, r.crcy, r.bal, r.debit, r.credit,
           r.bal + r.debit - r.credit,
           ISNULL((SELECT SUM(mis.fn_parse_decimal(c.value_text))
                   FROM #cell c
                   WHERE c.row_no = r.row_no
                     AND c.col_no BETWEEN @unit_first_col AND @unit_first_col + 14), 0)
    FROM #ranked r
    WHERE r.rn = 1;

    -- WF2_DUPLICATE_GL: every occurrence AFTER the first (non-blocking -- the first is already the
    -- line of record; the SOP never says which duplicate should win, so "first seen" is the only
    -- deterministic, order-stable rule available and it matches the executed Google WF-2's own
    -- "first occurrence used" behaviour, table 9 row C).
    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source,
                        sheet_or_table, row_ref, field, actual_value, message)
    SELECT @run_id, 'WF-2', 'WF2_BUILD', ROW_NUMBER() OVER (ORDER BY r.row_no),
           'WF2_DUPLICATE_GL', 'WARNING', 'SQL', N'RAW TB', r.row_no, N'D',
           CAST(r.gl AS nvarchar(20)),
           CONCAT(N'GL ', r.gl, N' at row ', r.row_no, N' duplicates an earlier row for the same GL; the earlier row is the line of record')
    FROM #ranked r
    WHERE r.rn > 1;

    -- WF2_FRACTIONAL_GL: flagged and EXCLUDED, never silently truncated to an integer GL.
    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source,
                        sheet_or_table, row_ref, field, actual_value, message)
    SELECT @run_id, 'WF-2', 'WF2_BUILD', ROW_NUMBER() OVER (ORDER BY f.row_no),
           'WF2_FRACTIONAL_GL', 'BLOCKING', 'SQL', N'RAW TB', f.row_no, N'D',
           CAST(f.gl_raw AS nvarchar(40)),
           CONCAT(N'row ', f.row_no, N' has a fractional GL (', CAST(f.gl_raw AS nvarchar(40)), N') - excluded, never truncated')
    FROM #candidate f
    WHERE f.gl_raw IS NOT NULL AND f.gl_raw <> FLOOR(f.gl_raw);

    -- #cell / #candidate / #ranked are left to drop automatically at the end of this procedure
    -- (standard SQL Server temp-table lifetime); an explicit DROP TABLE is unnecessary here.

    INSERT calc.wf2_unit (run_id, gl, profit_centre, position_no, amount)
    SELECT @run_id, l.gl, pc.code, pc.position_no,
           ISNULL(mis.fn_parse_decimal(c.value_text), 0)
    FROM calc.wf2_line l
    JOIN ref.approved_profit_centre pc
      ON pc.version_id = (SELECT version_id FROM ref.ref_version
                          WHERE ref_type = 'approved_profit_centre' AND is_active = 1)
    LEFT JOIN stg.wf2_cell c
      ON c.run_id = @run_id AND c.row_no = l.row_no AND c.col_no = @unit_first_col + pc.position_no - 1
    WHERE l.run_id = @run_id;

    UPDATE calc.wf2_result
       SET raw_tb_gl_count     = (SELECT COUNT(*) FROM calc.wf2_line WHERE run_id = @run_id),
           bs_gl_count         = (SELECT COUNT(*) FROM calc.wf2_line WHERE run_id = @run_id AND gl_class = 'BS'),
           pl_gl_count         = (SELECT COUNT(*) FROM calc.wf2_line WHERE run_id = @run_id AND gl_class = 'PL'),
           duplicate_gl_count  = (SELECT COUNT(*) FROM ctl.finding WHERE run_id = @run_id AND code = 'WF2_DUPLICATE_GL'),
           fractional_gl_count = (SELECT COUNT(*) FROM ctl.finding WHERE run_id = @run_id AND code = 'WF2_FRACTIONAL_GL')
     WHERE run_id = @run_id;
END
GO

-- ---- dual-authority classification: BOTH ref.pl_bs_mapping authorities, side='PL', cocd='1000',
--      never merged, never silently picked. See the migration header and
--      docs/migration/phase-4-wf2-offline.md Sec.2 for the OQ-P2-01 context. ---------------------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf2_classify
    @run_id      nvarchar(40),
    @company_code varchar(10) = '1000'
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf2_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50245, N'mis.usp_wf2_classify: no RUNNING WF-2 result for this run.', 1;

    DELETE calc.wf2_mapping WHERE run_id = @run_id;

    DECLARE @v_ref int  = (SELECT version_id FROM ref.ref_version WHERE ref_type = 'pl_bs_mapping_reference_workbook' AND version_no = 1);
    DECLARE @v_bspl int = (SELECT version_id FROM ref.ref_version WHERE ref_type = 'pl_bs_mapping_bs_pl_workbook'      AND version_no = 1);
    IF @v_ref IS NULL OR @v_bspl IS NULL
        THROW 50246, N'mis.usp_wf2_classify: a pl_bs_mapping reference version row is missing - apply V0011/R__09 first.', 1;

    -- ad-hoc fallback (V0029, 2026-11-21): a GL that post-dates both frozen reference-data source files
    -- (e.g. GL 5501990, first seen in the 2026-09 RAW TB) has no row in either authority above; if it has
    -- been given a provisional/confirmed classification in ref.gl_classification_override, that counts as
    -- MAPPED rather than blocking the whole run -- never silently invented, always a disclosed, named row.
    INSERT calc.wf2_mapping (run_id, gl, mapping_status, ref_main_grouping, ref_grouping,
                             bspl_main_grouping, bspl_grouping, authority_agree)
    SELECT @run_id, l.gl,
           CASE WHEN l.gl_class = 'BS' THEN 'BS_NOT_IN_COA'
                WHEN r.gl IS NULL AND b.gl IS NULL AND ov.gl IS NULL THEN 'REVIEW_UNMAPPED_PL_GL'
                ELSE 'MAPPED' END,
           ISNULL(r.main_grouping, ov.main_grouping), ISNULL(r.grouping_name, ov.grouping_name),
           ISNULL(b.main_grouping, ov.main_grouping), ISNULL(b.grouping_name, ov.grouping_name),
           CASE WHEN l.gl_class <> 'PL' OR r.gl IS NULL OR b.gl IS NULL THEN NULL
                WHEN r.main_grouping = b.main_grouping AND r.grouping_name = b.grouping_name THEN 1
                ELSE 0 END
    FROM calc.wf2_line l
    LEFT JOIN ref.pl_bs_mapping r
      ON r.version_id = @v_ref AND r.source_authority = 'REFERENCE_WORKBOOK_PL_TAB'
     AND r.side = 'PL' AND r.cocd = @company_code AND r.gl = l.gl
    LEFT JOIN ref.pl_bs_mapping b
      ON b.version_id = @v_bspl AND b.source_authority = 'BS_PL_WORKBOOK'
     AND b.side = 'PL' AND b.cocd = @company_code AND b.gl = l.gl
    LEFT JOIN ref.gl_classification_override ov
      ON ov.company_code = @company_code AND ov.gl = l.gl AND ov.is_active = 1
    WHERE l.run_id = @run_id;

    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source,
                        sheet_or_table, row_ref, field, message)
    SELECT @run_id, 'WF-2', 'WF2_CLASSIFY', ROW_NUMBER() OVER (ORDER BY l.row_no),
           'WF2_UNMAPPED_PL_GL', 'BLOCKING', 'SQL', N'TB Current month', l.row_no, N'AA/AB',
           CONCAT(N'GL ', l.gl, N' is a PL GL with no row in EITHER PL-classification authority ' +
                  N'(REFERENCE_WORKBOOK_PL_TAB or BS_PL_WORKBOOK) - REVIEW - UNMAPPED PL GL - WF-2 FAIL')
    FROM calc.wf2_mapping m
    JOIN calc.wf2_line l ON l.run_id = m.run_id AND l.gl = m.gl
    WHERE m.run_id = @run_id AND m.mapping_status = 'REVIEW_UNMAPPED_PL_GL';

    -- WF2_AUTHORITY_DISAGREEMENT: logged, NEVER blocking (mirrors WF-3's own documented
    -- "operational Mapping != COA grouping -> logged, NON-blocking" rule, applied one phase
    -- earlier, which is exactly where the executed Google WF-2 writes these columns).
    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source,
                        sheet_or_table, row_ref, field, actual_value, expected_value, message)
    SELECT @run_id, 'WF-2', 'WF2_CLASSIFY', ROW_NUMBER() OVER (ORDER BY l.row_no),
           'WF2_AUTHORITY_DISAGREEMENT', 'WARNING', 'SQL', N'TB Current month', l.row_no, N'AA/AB',
           CONCAT(N'ref=', m.ref_main_grouping, N'/', m.ref_grouping),
           CONCAT(N'bs_pl=', m.bspl_main_grouping, N'/', m.bspl_grouping),
           CONCAT(N'GL ', l.gl, N' classification disagrees between the two unresolved authorities ' +
                  N'(OQ-P2-01) - not a WF-2 defect, awaiting the owner/Finance ruling')
    FROM calc.wf2_mapping m
    JOIN calc.wf2_line l ON l.run_id = m.run_id AND l.gl = m.gl
    WHERE m.run_id = @run_id AND m.authority_agree = 0;

    UPDATE calc.wf2_result
       SET unmapped_pl_gl_count          = (SELECT COUNT(*) FROM calc.wf2_mapping WHERE run_id = @run_id AND mapping_status = 'REVIEW_UNMAPPED_PL_GL'),
           authority_disagreement_count  = (SELECT COUNT(*) FROM calc.wf2_mapping WHERE run_id = @run_id AND authority_agree = 0),
           gl_3104000_present = CASE WHEN EXISTS (SELECT 1 FROM calc.wf2_line WHERE run_id = @run_id AND gl = 3104000) THEN 1 ELSE 0 END,
           gl_3104000_ok = (SELECT CASE WHEN NOT EXISTS (SELECT 1 FROM calc.wf2_line WHERE run_id = @run_id AND gl = 3104000) THEN NULL
                                  ELSE CAST(MAX(CASE WHEN (m.ref_main_grouping = 'Sales' AND m.ref_grouping = 'Other Operational Income Toll')
                                                       OR (m.bspl_main_grouping = 'Sales' AND m.bspl_grouping = 'Other Operational Income Toll')
                                                  THEN 1 ELSE 0 END) AS bit) END
                            FROM calc.wf2_mapping m WHERE m.run_id = @run_id AND m.gl = 3104000)
     WHERE run_id = @run_id;
END
GO

-- ---- reconcile against the approved INR 100 policy (mirrors mis.usp_wf1_reconcile) ---------------------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf2_reconcile
    @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf2_result WHERE run_id = @run_id AND status = 'RUNNING')
        THROW 50247, N'mis.usp_wf2_reconcile: no RUNNING WF-2 result for this run.', 1;

    DECLARE @tol decimal(19,6), @policy int;
    EXEC mis.usp_resolve_tolerance @scope = 'WF-2', @tolerance_inr = @tol OUTPUT, @policy_id = @policy OUTPUT;

    DELETE calc.wf2_reconciliation WHERE run_id = @run_id;

    INSERT calc.wf2_reconciliation (run_id, gl, gl_class, unit_sum_inr, company_total_inr,
                                    variance_inr, tolerance_inr, policy_id, within_tolerance)
    SELECT l.run_id, l.gl, l.gl_class, l.unit_sum, l.company_total,
           v.variance, @tol, @policy,
           ISNULL(mis.fn_within_tolerance(v.variance, @tol), 0)        -- NULL verdict -> NOT within (fail closed)
    FROM calc.wf2_line l
    CROSS APPLY (SELECT variance = CASE WHEN l.gl_class = 'BS' THEN 0
                                        ELSE l.unit_sum - l.company_total END) v
    WHERE l.run_id = @run_id;

    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source,
                        sheet_or_table, row_ref, field, actual_value, expected_value, message)
    SELECT @run_id, 'WF-2', 'WF2_RECONCILE', ROW_NUMBER() OVER (ORDER BY r.gl),
           'WF2_RECON_BREACH', 'BLOCKING', 'SQL', N'TB Current month', NULL, N'K',
           CAST(r.variance_inr AS nvarchar(40)),
           CONCAT(N'ABS(variance) <= ', CAST(r.tolerance_inr AS nvarchar(40))),
           CONCAT(N'GL ', r.gl, N' variance ', CAST(r.variance_inr AS nvarchar(40)),
                  N' INR exceeds the approved tolerance ', CAST(r.tolerance_inr AS nvarchar(40)))
    FROM calc.wf2_reconciliation r
    WHERE r.run_id = @run_id AND r.within_tolerance = 0;

    UPDATE calc.wf2_result
       SET recon_breach_count     = (SELECT COUNT(*) FROM calc.wf2_reconciliation WHERE run_id = @run_id AND within_tolerance = 0),
           worst_abs_variance_inr = (SELECT MAX(ABS(variance_inr)) FROM calc.wf2_reconciliation WHERE run_id = @run_id)
     WHERE run_id = @run_id;
END
GO

-- ---- finish -------------------------------------------------------------------------------------------------------------------------------
-- Terminal state. FAIL on any unmapped PL GL, any reconciliation breach, any fractional GL, or GL
-- 3104000 present-but-wrong. WARN (never FAIL) on a duplicate GL or an authority disagreement with
-- no FAIL condition present. PASS otherwise. A run that already FAILed on a blocking condition can
-- only be FAIL: the procedure refuses to record PASS or WARN over it.
CREATE OR ALTER PROCEDURE mis.usp_wf2_finish
    @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @unmapped int, @breaches int, @fractional int, @duplicate int, @disagree int, @gl3104000_ok bit;
    SELECT @unmapped = unmapped_pl_gl_count, @breaches = recon_breach_count,
           @fractional = fractional_gl_count, @duplicate = duplicate_gl_count,
           @disagree = authority_disagreement_count, @gl3104000_ok = gl_3104000_ok
    FROM calc.wf2_result WHERE run_id = @run_id;

    IF @unmapped IS NULL
        THROW 50248, N'mis.usp_wf2_finish: classification has not been recorded for this run.', 1;
    IF @breaches IS NULL
        THROW 50249, N'mis.usp_wf2_finish: reconciliation has not been recorded for this run.', 1;

    DECLARE @status varchar(12) =
        CASE WHEN ISNULL(@unmapped, 0) > 0 OR ISNULL(@breaches, 0) > 0 OR ISNULL(@fractional, 0) > 0
                  OR @gl3104000_ok = 0
             THEN 'FAIL'
             WHEN ISNULL(@duplicate, 0) > 0 OR ISNULL(@disagree, 0) > 0
             THEN 'WARN'
             ELSE 'PASS' END;

    UPDATE calc.wf2_result SET status = @status WHERE run_id = @run_id;

    DECLARE @kind varchar(24) = (SELECT source_kind FROM calc.wf2_result WHERE run_id = @run_id);

    -- business_validated requires a real input, a non-FAIL status, and zero of every blocking count.
    -- REFERENCE_WORKBOOK and FIXTURE can never be business validated, however clean the run is.
    -- run_id ADDED 2026-10-29 (WF-6 Sec.4.x, docs/migration/phase-8-wf6-offline.md) -- additive
    -- only, same rationale as usp_wf1_finish's own identical addition.
    SELECT run_id = @run_id,
           status = @status,
           unmapped_pl_gl_count = ISNULL(@unmapped, 0),
           recon_breach_count = ISNULL(@breaches, 0),
           fractional_gl_count = ISNULL(@fractional, 0),
           duplicate_gl_count = ISNULL(@duplicate, 0),
           authority_disagreement_count = ISNULL(@disagree, 0),
           gl_3104000_ok = @gl3104000_ok,
           source_kind = @kind,
           is_real_input = CAST(CASE WHEN @kind IN ('SAP_EXPORT','CLIENT_WORKBOOK') THEN 1 ELSE 0 END AS bit),
           business_validated = CAST(CASE WHEN @kind IN ('SAP_EXPORT','CLIENT_WORKBOOK')
                                            AND @status IN ('PASS','WARN')
                                            AND ISNULL(@unmapped, 0) = 0 AND ISNULL(@breaches, 0) = 0
                                            AND ISNULL(@fractional, 0) = 0
                                          THEN 1 ELSE 0 END AS bit);
END
GO
