-- R__05: WF-0.2 RAW TB Build, Reconciliation & Release (OPMIS-WF-0.2). Oracle: phase1/wf0_logic.py validate_raw_tb_source / build_gl_pc_lookup /
-- check_aggregate_gl_universe / partition_pending_source_exceptions / enrich_raw_tb / evaluate_recon / run_wf0_2.
-- Same procedure contract as WF-0.1 (fixed result set; THROW on contract violations; a re-run rewrites only this step's rows).
-- Known oracle hazard preserved on purpose: a non-numeric RAW TB balance cell is read as 0 (_num0). Documented in docs/implementation.

-- =====================================================================================================================================
-- LOAD RAW TB: header located BY CONTENT in the first N rows, cleanup, typed normalisation, Nature always derived, duplicate GL
-- =====================================================================================================================================
CREATE OR ALTER PROCEDURE mis.usp_wf02_load_raw_tb @run_id nvarchar(40), @emit bit = 1
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) THROW 50001, N'Unknown run_id', 1;
    DECLARE @mode varchar(24), @company nvarchar(10);
    SELECT @mode = mode, @company = company_code FROM run.run WHERE run_id = @run_id;
    DECLARE @nat_param nvarchar(200) = (SELECT param_value FROM ref.parameter WHERE param_name = 'nature_mismatch_severity');
    IF @mode = 'PRODUCTION' AND @nat_param IS NULL THROW 50050, N'PRODUCTION mode refuses to run while ref.parameter nature_mismatch_severity is unset (OQ-D1-1 / Q-004)', 1;
    IF @nat_param IS NOT NULL AND @nat_param NOT IN (N'INFO', N'BLOCKING') THROW 50051, N'ref.parameter nature_mismatch_severity must be INFO or BLOCKING', 1;
    DECLARE @nat_sev varchar(10) = CASE WHEN @nat_param = N'BLOCKING' THEN 'BLOCKING' ELSE 'INFO' END;
    EXEC mis.usp_run_ensure_step @run_id = @run_id, @workflow_code = 'WF-0.2';

    DECLARE @wf varchar(12) = 'WF-0.2', @step varchar(40) = 'LOAD_RAW_TB', @src varchar(8) = 'RAW_TB';
    DECLARE @glmin int = (SELECT CAST(param_value AS int) FROM ref.parameter WHERE param_name = 'gl_key_min');
    DECLARE @glmax int = (SELECT CAST(param_value AS int) FROM ref.parameter WHERE param_name = 'gl_key_max');
    DECLARE @thr int = (SELECT CAST(param_value AS int) FROM ref.parameter WHERE param_name = 'bs_pl_threshold');
    DECLARE @scan int = (SELECT CAST(param_value AS int) FROM ref.parameter WHERE param_name = 'raw_tb_header_scan_rows');
    DECLARE @expected_cc nvarchar(10) = (SELECT param_value FROM ref.parameter WHERE param_name = 'company_code');
    IF @glmin IS NULL OR @glmax IS NULL OR @thr IS NULL OR @scan IS NULL OR @expected_cc IS NULL THROW 50041, N'Missing reference parameter (fail closed)', 1;

    CREATE TABLE #f (ord int IDENTITY(1,1), sortkey bigint NOT NULL DEFAULT 0, code varchar(60), severity varchar(10), source varchar(30), sheet nvarchar(100), row_ref int, field nvarchar(100),
                     actual nvarchar(1000), expected nvarchar(1000), message nvarchar(2000));
    DECLARE @stop bit = 0, @file_found bit = 0, @file_rows int, @staged int, @hdr_row int, @missing int = 0;
    DECLARE @input_rows int = 0, @cleaned int = 0, @blank int = 0, @nondata int = 0;
    DECLARE @gl_idx int, @g_idx int, @h_idx int, @i_idx int, @j_idx int, @nat_idx int, @cc_idx int, @st_idx int;

    SELECT @file_found = 1, @file_rows = rows_in_file FROM run.run_input_file WHERE run_id = @run_id AND logical_name = @src;
    SELECT @staged = COUNT(*) FROM stg.sap_export_row WHERE run_id = @run_id AND source_code = @src;

    IF @file_found = 0
    BEGIN
        INSERT #f (code, severity, source, sheet, actual, expected, message)
        VALUES ('WF0_INPUT_FILE_MISSING', 'BLOCKING', 'RAW_TB', N'RAW TB', N'(not registered)', N'a registered input file', N'RAW TB input file is not registered for this run.');
        SET @stop = 1;
    END
    ELSE IF @file_rows IS NULL OR @file_rows <> @staged
    BEGIN
        INSERT #f (code, severity, source, sheet, actual, expected, message)
        VALUES ('OPMIS_STG_COUNT_MISMATCH', 'BLOCKING', 'RAW_TB', N'RAW TB', CAST(@staged AS nvarchar(20)), COALESCE(CAST(@file_rows AS nvarchar(20)), N'(rows_in_file not supplied)'),
                N'RAW TB: staged row count does not equal the row count the loader read from the file (completeness assertion).');
        SET @stop = 1;
    END
    ELSE IF @staged = 0
    BEGIN
        INSERT #f (code, severity, source, sheet, message) VALUES ('WF0_SHEET_MISSING', 'BLOCKING', 'RAW_TB', N'RAW TB', N'RAW TB: no rows found (expected a header row + data rows).');
        SET @stop = 1;
    END

    IF @stop = 0
    BEGIN
        SELECT TOP 1 @hdr_row = x.source_row FROM (
            SELECT c.source_row, COUNT(DISTINCT a.field_code) AS score
            FROM stg.v_sap_export_cell c
            JOIN ref.sap_header_alias a ON a.source_code = 'RAW_TB' AND a.is_required = 1 AND a.alias = mis.fn_norm_header(c.v)
            WHERE c.run_id = @run_id AND c.source_code = @src AND c.source_row <= @scan
            GROUP BY c.source_row) x
        ORDER BY x.score DESC, x.source_row ASC;
        IF @hdr_row IS NULL
        BEGIN
            INSERT #f (code, severity, source, sheet, row_ref, field, actual, expected, message)
            VALUES ('WF0_REQUIRED_COLUMN_MISSING', 'BLOCKING', 'RAW_TB', N'RAW TB', NULL, NULL, N'(no header row matched)',
                    (SELECT STRING_AGG(CAST(f.field_code AS nvarchar(40)), N', ') FROM (SELECT DISTINCT field_code FROM ref.sap_header_alias WHERE source_code = 'RAW_TB' AND is_required = 1) f),
                    CONCAT(N'RAW TB: no header row found in the first ', @scan, N' rows (unclear RAW TB column mapping - STOP, do not guess).'));
            SET @input_rows = CASE WHEN @staged - 1 > 0 THEN @staged - 1 ELSE 0 END;
            SET @stop = 1;
        END
    END

    IF @stop = 0
    BEGIN
        CREATE TABLE #map (field_code varchar(20) PRIMARY KEY, field_order tinyint, is_required bit, col_idx int NULL);
        INSERT #map (field_code, field_order, is_required)
        SELECT field_code, MIN(field_order), MAX(CAST(is_required AS int)) FROM ref.sap_header_alias WHERE source_code = 'RAW_TB' GROUP BY field_code;
        UPDATE m SET col_idx = (SELECT MIN(c.col_idx) FROM stg.v_sap_export_cell c JOIN ref.sap_header_alias a ON a.source_code = 'RAW_TB' AND a.field_code = m.field_code AND a.alias = mis.fn_norm_header(c.v)
                                WHERE c.run_id = @run_id AND c.source_code = @src AND c.source_row = @hdr_row)
        FROM #map m;
        SET @input_rows = (SELECT COUNT(*) FROM stg.sap_export_row WHERE run_id = @run_id AND source_code = @src AND source_row > @hdr_row);
        INSERT #f (sortkey, code, severity, source, sheet, row_ref, field, actual, expected, message)
        SELECT m.field_order, 'WF0_REQUIRED_COLUMN_MISSING', 'BLOCKING', 'RAW_TB', N'RAW TB', @hdr_row, m.field_code, N'(header row ' + CAST(@hdr_row AS nvarchar(10)) + N')',
               (SELECT STRING_AGG(a.alias, N' | ') FROM ref.sap_header_alias a WHERE a.source_code = 'RAW_TB' AND a.field_code = m.field_code),
               CONCAT(N'RAW TB required column for ''', m.field_code, N''' not found on the located header row ', @hdr_row, N'.')
        FROM #map m WHERE m.is_required = 1 AND m.col_idx IS NULL;
        SET @missing = @@ROWCOUNT;
        IF @missing > 0 SET @stop = 1;
    END

    IF @stop = 0
    BEGIN
        SELECT @gl_idx = MAX(CASE WHEN field_code = 'gl' THEN col_idx END), @g_idx = MAX(CASE WHEN field_code = 'bal_carryforward' THEN col_idx END),
               @h_idx = MAX(CASE WHEN field_code = 'debit' THEN col_idx END), @i_idx = MAX(CASE WHEN field_code = 'credit' THEN col_idx END),
               @j_idx = MAX(CASE WHEN field_code = 'accumulated_balance' THEN col_idx END), @nat_idx = MAX(CASE WHEN field_code = 'nature' THEN col_idx END),
               @cc_idx = MAX(CASE WHEN field_code = 'company_code' THEN col_idx END), @st_idx = MAX(CASE WHEN field_code = 'short_text' THEN col_idx END)
        FROM #map;

        CREATE TABLE #base (source_row int PRIMARY KEY, is_blank bit NOT NULL, key_v nvarchar(500) NULL, gl int NULL);
        INSERT #base (source_row, is_blank, key_v, gl)
        SELECT t.source_row, CASE WHEN LEN(t.row_text) = 0 THEN 1 ELSE 0 END, k.v, mis.fn_plausible_gl(k.v, @glmin, @glmax)
        FROM stg.v_sap_export_row_text t
        LEFT JOIN stg.v_sap_export_cell k ON k.run_id = t.run_id AND k.source_code = t.source_code AND k.source_row = t.source_row AND k.col_idx = @gl_idx
        WHERE t.run_id = @run_id AND t.source_code = @src AND t.source_row > @hdr_row;

        INSERT #f (sortkey, code, severity, source, sheet, row_ref, field, actual, expected, message)
        SELECT b.source_row * 10, CASE WHEN b.is_blank = 1 THEN 'WF0_BLANK_ROW_EXCLUDED' ELSE 'WF0_NON_DATA_ROW_EXCLUDED' END, 'INFO', 'RAW_TB', N'RAW TB', b.source_row,
               CASE WHEN b.is_blank = 1 THEN NULL ELSE N'key_column' END, CASE WHEN b.is_blank = 1 THEN NULL ELSE b.key_v END,
               CASE WHEN b.is_blank = 1 THEN NULL ELSE CONCAT(N'integer ', @glmin, N'..', @glmax) END,
               CASE WHEN b.is_blank = 1 THEN CONCAT(N'RAW_TB row ', b.source_row, N': blank row excluded from processing.')
                    ELSE CONCAT(N'RAW_TB row ', b.source_row, N': key column value is not a plausible GL number - excluded as a non-transaction row.') END
        FROM #base b WHERE b.is_blank = 1 OR b.gl IS NULL;
        SELECT @blank = COALESCE(SUM(CASE WHEN is_blank = 1 THEN 1 ELSE 0 END), 0), @nondata = COALESCE(SUM(CASE WHEN is_blank = 0 AND gl IS NULL THEN 1 ELSE 0 END), 0),
               @cleaned = COALESCE(SUM(CASE WHEN is_blank = 0 AND gl IS NOT NULL THEN 1 ELSE 0 END), 0) FROM #base;

        DELETE FROM stg.raw_tb_line WHERE run_id = @run_id;
        INSERT stg.raw_tb_line (run_id, source_row, gl, nature, supplied_nature, nature_source, nature_auto_corrected, company_code, company_code_source, g, h, i, j, short_text)
        SELECT @run_id, b.source_row, b.gl, CASE WHEN b.gl < @thr THEN 'BS' ELSE 'PL' END,
               CASE WHEN @nat_idx IS NOT NULL THEN COALESCE(CAST(mis.fn_trim(nv.v) AS nvarchar(100)), N'') END,
               CASE WHEN @nat_idx IS NOT NULL THEN 'column' ELSE 'derived' END,
               CASE WHEN @nat_idx IS NOT NULL AND (COALESCE(CAST(mis.fn_trim(nv.v) AS nvarchar(100)), N'') COLLATE Latin1_General_BIN2) <> (CASE WHEN b.gl < @thr THEN 'BS' ELSE 'PL' END) THEN 1 ELSE 0 END,
               CASE WHEN @cc_idx IS NOT NULL THEN COALESCE(CAST(mis.fn_trim(cv.v) AS nvarchar(500)), N'') ELSE @company END,
               CASE WHEN @cc_idx IS NOT NULL THEN 'column' ELSE 'declared' END,
               mis.fn_num0(gv.v), mis.fn_num0(hv.v), mis.fn_num0(iv.v), mis.fn_num0(jv.v), COALESCE(CAST(mis.fn_trim(sv.v) AS nvarchar(500)), N'')
        FROM #base b
        LEFT JOIN stg.v_sap_export_cell nv ON nv.run_id = @run_id AND nv.source_code = @src AND nv.source_row = b.source_row AND nv.col_idx = @nat_idx
        LEFT JOIN stg.v_sap_export_cell cv ON cv.run_id = @run_id AND cv.source_code = @src AND cv.source_row = b.source_row AND cv.col_idx = @cc_idx
        LEFT JOIN stg.v_sap_export_cell gv ON gv.run_id = @run_id AND gv.source_code = @src AND gv.source_row = b.source_row AND gv.col_idx = @g_idx
        LEFT JOIN stg.v_sap_export_cell hv ON hv.run_id = @run_id AND hv.source_code = @src AND hv.source_row = b.source_row AND hv.col_idx = @h_idx
        LEFT JOIN stg.v_sap_export_cell iv ON iv.run_id = @run_id AND iv.source_code = @src AND iv.source_row = b.source_row AND iv.col_idx = @i_idx
        LEFT JOIN stg.v_sap_export_cell jv ON jv.run_id = @run_id AND jv.source_code = @src AND jv.source_row = b.source_row AND jv.col_idx = @j_idx
        LEFT JOIN stg.v_sap_export_cell sv ON sv.run_id = @run_id AND sv.source_code = @src AND sv.source_row = b.source_row AND sv.col_idx = @st_idx
        WHERE b.is_blank = 0 AND b.gl IS NOT NULL;

        -- per-row validation (oracle order: Nature disclosure, company code, duplicate GL)
        INSERT #f (sortkey, code, severity, source, sheet, row_ref, field, actual, expected, message)
        SELECT l.source_row * 10 + k.n, k.code, k.sev, 'RAW_TB', N'RAW TB', l.source_row, k.field, k.actual, k.expected, k.msg
        FROM stg.raw_tb_line l
        OUTER APPLY (SELECT MIN(d.source_row) AS first_row FROM stg.raw_tb_line d WHERE d.run_id = l.run_id AND d.gl = l.gl) fr
        CROSS APPLY (VALUES
            (1, 'WF0_NATURE_MISMATCH', @nat_sev, N'Nature', CASE WHEN l.nature_auto_corrected = 1 THEN 1 ELSE 0 END, l.supplied_nature, l.nature,
                CONCAT(N'GL ', l.gl, N': supplied Nature differs from the deterministic rule (IF(GL<2999999,"BS","PL")); the canonical Nature used downstream is ', l.nature, N'.')),
            (2, 'WF0_COMPANY_CODE_MISMATCH', 'BLOCKING', N'Company Code', CASE WHEN l.company_code_source = 'column' AND (l.company_code COLLATE Latin1_General_BIN2) <> @expected_cc THEN 1 ELSE 0 END, l.company_code, @expected_cc,
                CONCAT(N'RAW TB row ', l.source_row, N': Company Code does not match the client-confirmed company code.')),
            (3, 'WF0_DUPLICATE_RAW_TB_GL', 'BLOCKING', N'G/L acct', CASE WHEN fr.first_row < l.source_row THEN 1 ELSE 0 END, CAST(l.gl AS nvarchar(1000)), N'unique per RAW TB',
                CONCAT(N'GL ', l.gl, N' duplicated at row ', l.source_row, N' (first seen at row ', fr.first_row, N'). WF-0.2''s GL-keyed join requires a unique GL per RAW TB row.'))
        ) k(n, code, sev, field, hit, actual, expected, msg)
        WHERE l.run_id = @run_id AND k.hit = 1;

        IF @nat_idx IS NULL
            INSERT #f (sortkey, code, severity, source, sheet, message) VALUES (2147483647, 'OPMIS_INPUT_CONTRACT_LIMITATION', 'INFO', 'RAW_TB', N'RAW TB',
                N'RAW TB INPUT CONTRACT LIMITATION: this sheet has no Nature column - Nature is derived fresh from the GL threshold rule for every row.');
        IF @cc_idx IS NULL
            INSERT #f (sortkey, code, severity, source, sheet, message) VALUES (2147483647, 'OPMIS_INPUT_CONTRACT_LIMITATION', 'INFO', 'RAW_TB', N'RAW TB',
                N'RAW TB INPUT CONTRACT LIMITATION: this sheet has no Company Code column - validated once against the declared run-level company_code instead of per row.');
    END

    IF @stop = 1 AND @missing > 0 SET @input_rows = (SELECT COUNT(*) FROM stg.sap_export_row WHERE run_id = @run_id AND source_code = @src AND source_row > @hdr_row);

    BEGIN TRAN;
    DELETE FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf AND step_code = @step;
    IF @stop = 1 DELETE FROM stg.raw_tb_line WHERE run_id = @run_id;
    DECLARE @seq0 int = (SELECT COALESCE(MAX(seq), 0) FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf);
    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source, sheet_or_table, row_ref, field, actual_value, expected_value, message)
    SELECT @run_id, @wf, @step, @seq0 + ROW_NUMBER() OVER (ORDER BY sortkey, ord), code, severity, source, sheet, row_ref, field, actual, expected, message FROM #f;
    DELETE FROM ctl.step_metric WHERE run_id = @run_id AND workflow_code = @wf AND metric IN ('raw_tb_input_row_count','raw_tb_cleaned_row_count','raw_tb_excluded_row_count','raw_tb_blank_row_count','raw_tb_non_data_row_count','raw_tb_header_row','raw_tb_first_data_row');
    INSERT ctl.step_metric (run_id, workflow_code, metric, value) VALUES
        (@run_id, @wf, 'raw_tb_input_row_count', @input_rows), (@run_id, @wf, 'raw_tb_cleaned_row_count', @cleaned), (@run_id, @wf, 'raw_tb_excluded_row_count', @blank + @nondata),
        (@run_id, @wf, 'raw_tb_blank_row_count', @blank), (@run_id, @wf, 'raw_tb_non_data_row_count', @nondata);
    IF @hdr_row IS NOT NULL AND @missing = 0 AND @stop = 0
        INSERT ctl.step_metric (run_id, workflow_code, metric, value) VALUES (@run_id, @wf, 'raw_tb_header_row', @hdr_row), (@run_id, @wf, 'raw_tb_first_data_row', @hdr_row + 1);
    COMMIT;

    IF @emit = 1
        SELECT CAST(CASE WHEN b.n > 0 THEN 'FAIL' ELSE 'PASS' END AS varchar(10)) AS status, CAST(CASE WHEN b.n > 0 THEN 0 ELSE 1 END AS bit) AS proceed, b.n AS blocking_count, i.n AS info_count,
               @input_rows AS rows_in, @cleaned AS rows_out, CAST(N'LOAD_RAW_TB completed' AS nvarchar(1000)) AS message
        FROM (SELECT COUNT(*) AS n FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf AND step_code = @step AND severity = 'BLOCKING') b,
             (SELECT COUNT(*) AS n FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf AND step_code = @step AND severity = 'INFO') i;
END;
GO
-- =====================================================================================================================================
-- VALIDATE / JOIN: upstream gate, run context, (GL, PC) lookup integrity, aggregate GL universe
-- =====================================================================================================================================
CREATE OR ALTER PROCEDURE mis.usp_wf02_validate_join @run_id nvarchar(40), @emit bit = 1
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) THROW 50001, N'Unknown run_id', 1;
    EXEC mis.usp_run_ensure_step @run_id = @run_id, @workflow_code = 'WF-0.2';
    DECLARE @wf varchar(12) = 'WF-0.2', @step varchar(40) = 'VALIDATE_JOIN';
    DECLARE @expected_cc nvarchar(10) = (SELECT param_value FROM ref.parameter WHERE param_name = 'company_code');
    DECLARE @company nvarchar(10), @fy_start date, @period_end date, @kf int, @kt int, @label nvarchar(40);
    SELECT @company = company_code, @fy_start = fy_start, @period_end = period_end, @kf = ke5z_period_from, @kt = ke5z_period_to, @label = period_label FROM run.run WHERE run_id = @run_id;
    IF @expected_cc IS NULL THROW 50041, N'Missing company_code parameter (fail closed)', 1;
    DECLARE @wf01_ok bit = CASE WHEN EXISTS (SELECT 1 FROM run.run_step WHERE run_id = @run_id AND workflow_code = 'WF-0.1' AND status = 'PASS' AND proceed = 1) THEN 1 ELSE 0 END;

    CREATE TABLE #f (ord int IDENTITY(1,1), sortkey bigint NOT NULL DEFAULT 0, code varchar(60), severity varchar(10), source varchar(30), sheet nvarchar(100), row_ref int, field nvarchar(100),
                     actual nvarchar(1000), expected nvarchar(1000), message nvarchar(2000));
    IF @wf01_ok = 0
        INSERT #f (sortkey, code, severity, source, actual, expected, message)
        VALUES (0, 'WF0_UPSTREAM_WF01_NOT_PASSED', 'BLOCKING', 'RUN_CONTEXT', N'False', N'True',
                N'WF-0.1 (SAP Input Processing) did not PASS/proceed for this run - WF-0.2 will not release a working output built from an aggregated source WF-0.1 itself did not validate.');
    IF @company <> @expected_cc
        INSERT #f (sortkey, code, severity, source, field, actual, expected, message)
        VALUES (1, 'WF0_COMPANY_CODE_MISMATCH', 'BLOCKING', 'RUN_CONTEXT', N'company_code', @company, @expected_cc, CONCAT(N'Declared run company_code ''', @company, N''' != client-confirmed ''', @expected_cc, N'''.'));
    IF @fy_start IS NOT NULL
    BEGIN
        IF @fy_start > @period_end
            INSERT #f (sortkey, code, severity, source, field, actual, message) VALUES (2, 'WF0_INVALID_PERIOD', 'BLOCKING', 'RUN_CONTEXT', N'reporting_period', @label,
                CONCAT(N'reporting_period.fy_start ', CONVERT(nvarchar(10), @fy_start, 23), N' is after period_end ', CONVERT(nvarchar(10), @period_end, 23)));
        IF @kf < 1
            INSERT #f (sortkey, code, severity, source, field, actual, message) VALUES (3, 'WF0_INVALID_PERIOD', 'BLOCKING', 'RUN_CONTEXT', N'reporting_period', @label, CONCAT(N'reporting_period.ke5z_period_from ', @kf, N' < 1'));
        IF @kt < @kf
            INSERT #f (sortkey, code, severity, source, field, actual, message) VALUES (4, 'WF0_INVALID_PERIOD', 'BLOCKING', 'RUN_CONTEXT', N'reporting_period', @label, CONCAT(N'reporting_period.ke5z_period_to ', @kt, N' < ke5z_period_from ', @kf));
    END
    -- build_gl_pc_lookup: more than one non-PENDING record for one (GL, profit centre) is a defect of the hand-off
    INSERT #f (sortkey, code, severity, source, field, actual, expected, message)
    SELECT 10 + ROW_NUMBER() OVER (ORDER BY s.gl, s.profit_centre), 'WF0_DUPLICATE_AGGREGATE_KEY', 'BLOCKING', 'AGGREGATED_SOURCE', NULL, CONCAT(N'(', s.gl, N', ''', s.profit_centre, N''')'), N'unique (gl, profit_centre)',
           CONCAT(N'Aggregated source has more than one record for GL ', s.gl, N' / Profit Centre ''', s.profit_centre, N''' - WF-0.1 must hand off exactly one summed amount per (GL, Profit Centre).')
    FROM calc.sap_source_selection s WHERE s.run_id = @run_id AND s.validation_status <> 'PENDING' GROUP BY s.gl, s.profit_centre HAVING COUNT(*) > 1;
    -- check_aggregate_gl_universe: an aggregated GL with no RAW TB row would silently never be joined
    INSERT #f (sortkey, code, severity, source, field, actual, expected, message)
    SELECT 100000 + ROW_NUMBER() OVER (ORDER BY g.gl), 'WF0_AGGREGATE_GL_NOT_IN_RAW_TB', 'BLOCKING', 'AGGREGATED_SOURCE', N'gl', CAST(g.gl AS nvarchar(1000)), N'present in RAW TB',
           CONCAT(N'GL ', g.gl, N' appears in the WF-0.1 aggregated source (FBL3N/KE5Z) but has no matching RAW TB row - this GL''s amount would never be joined into any RAW TB row.')
    FROM (SELECT DISTINCT gl FROM calc.sap_source_selection WHERE run_id = @run_id) g
    WHERE NOT EXISTS (SELECT 1 FROM stg.raw_tb_line l WHERE l.run_id = @run_id AND l.gl = g.gl);

    BEGIN TRAN;
    DELETE FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf AND step_code = @step;
    DECLARE @seq0 int = (SELECT COALESCE(MAX(seq), 0) FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf);
    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source, sheet_or_table, row_ref, field, actual_value, expected_value, message)
    SELECT @run_id, @wf, @step, @seq0 + ROW_NUMBER() OVER (ORDER BY sortkey, ord), code, severity, source, sheet, row_ref, field, actual, expected, message FROM #f;
    DELETE FROM ctl.step_metric WHERE run_id = @run_id AND workflow_code = @wf AND metric IN ('aggregated_source_record_count','aggregated_source_matched_count','validate_join_done');
    INSERT ctl.step_metric (run_id, workflow_code, metric, value)
    VALUES (@run_id, @wf, 'aggregated_source_record_count', (SELECT COUNT(*) FROM calc.sap_source_selection WHERE run_id = @run_id)),
           (@run_id, @wf, 'aggregated_source_matched_count', (SELECT COUNT(*) FROM (SELECT gl, profit_centre FROM calc.sap_source_selection WHERE run_id = @run_id AND validation_status <> 'PENDING' GROUP BY gl, profit_centre) q)),
           (@run_id, @wf, 'validate_join_done', 1);
    COMMIT;
    IF @emit = 1
        SELECT CAST(CASE WHEN b.n > 0 THEN 'FAIL' ELSE 'PASS' END AS varchar(10)) AS status, CAST(CASE WHEN b.n > 0 THEN 0 ELSE 1 END AS bit) AS proceed, b.n AS blocking_count, i.n AS info_count,
               (SELECT COUNT(*) FROM calc.sap_source_selection WHERE run_id = @run_id) AS rows_in, CAST(NULL AS int) AS rows_out, CAST(N'VALIDATE_JOIN completed' AS nvarchar(1000)) AS message
        FROM (SELECT COUNT(*) AS n FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf AND step_code = @step AND severity = 'BLOCKING') b,
             (SELECT COUNT(*) AS n FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf AND step_code = @step AND severity = 'INFO') i;
END;
GO
-- =====================================================================================================================================
-- ENRICH: keyed (GL, profit centre) join, K / M / plant total / AC, D-095 pending-exception resolution, INR tolerance reconciliation
-- =====================================================================================================================================
CREATE OR ALTER PROCEDURE mis.usp_wf02_enrich @run_id nvarchar(40), @emit bit = 1
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) THROW 50001, N'Unknown run_id', 1;
    EXEC mis.usp_run_ensure_step @run_id = @run_id, @workflow_code = 'WF-0.2';
    DECLARE @wf varchar(12) = 'WF-0.2', @step varchar(40) = 'ENRICH';
    DECLARE @v_pc int = (SELECT version_id FROM run.run_version_pin WHERE run_id = @run_id AND ref_type = 'approved_profit_centre');
    IF @v_pc IS NULL THROW 50041, N'Run is missing the pinned approved_profit_centre version (fail closed)', 1;
    -- the step refuses to run without an active tolerance policy (no hidden default); WF-0 scope wins over ALL
    DECLARE @tol decimal(19,6) = COALESCE((SELECT value FROM ref.tolerance_policy WHERE scope = 'WF-0' AND is_active = 1), (SELECT value FROM ref.tolerance_policy WHERE scope = 'ALL' AND is_active = 1));
    IF @tol IS NULL THROW 50042, N'No active tolerance policy (ref.tolerance_policy): the step refuses to run', 1;
    DECLARE @n_pc int = (SELECT COUNT(*) FROM ref.approved_profit_centre WHERE version_id = @v_pc);

    -- the (GL, profit centre) lookup: oracle build_gl_pc_lookup keeps the FIRST record of a duplicated key (the duplicate itself is a BLOCKING finding from validate_join)
    SELECT q.gl, q.profit_centre, q.amount INTO #lk
    FROM (SELECT gl, profit_centre, amount, ROW_NUMBER() OVER (PARTITION BY gl, profit_centre ORDER BY source_code) AS rn
          FROM calc.sap_source_selection WHERE run_id = @run_id AND validation_status <> 'PENDING') q WHERE q.rn = 1;

    CREATE TABLE #rec (source_row int PRIMARY KEY, gl int NOT NULL, nature varchar(2) NOT NULL, company_code nvarchar(500) NULL, g decimal(38,10), h decimal(38,10), i decimal(38,10), j decimal(38,10),
                       short_text nvarchar(500), k decimal(38,10), m decimal(38,10), lookup_total decimal(38,10), pend_n int, pend_total decimal(38,10), actual_src varchar(5), expected_src varchar(5),
                       accepted bit, plant_total decimal(38,10), ac decimal(38,10), status varchar(15));
    INSERT #rec (source_row, gl, nature, company_code, g, h, i, j, short_text, k, m, lookup_total, pend_n, pend_total, actual_src, expected_src)
    SELECT l.source_row, l.gl, l.nature, l.company_code, l.g, l.h, l.i, l.j, l.short_text, l.g + l.h - l.i, l.j - (l.g + l.h - l.i), COALESCE(lk.t, 0), pd.n, pd.t, pd.a, pd.e
    FROM stg.raw_tb_line l
    OUTER APPLY (SELECT SUM(s.amount) AS t FROM #lk s JOIN ref.approved_profit_centre p ON p.version_id = @v_pc AND p.code = s.profit_centre
                 WHERE s.gl = l.gl) lk
    OUTER APPLY (SELECT COUNT(*) AS n, SUM(s.amount) AS t, MIN(s.source_code) AS a, MIN(s.expected_source) AS e FROM calc.sap_source_selection s
                 WHERE s.run_id = l.run_id AND s.gl = l.gl AND s.validation_status = 'PENDING') pd
    WHERE l.run_id = @run_id;
    UPDATE #rec SET accepted = CASE WHEN pend_n > 0 AND ABS(pend_total - k) <= @tol THEN 1 ELSE 0 END;
    UPDATE #rec SET plant_total = lookup_total + CASE WHEN accepted = 1 THEN pend_total ELSE 0 END;
    UPDATE #rec SET ac = CASE WHEN nature = 'BS' THEN 0 ELSE plant_total - k END;
    UPDATE #rec SET status = CASE WHEN nature = 'BS' THEN 'NOT_APPLICABLE' WHEN ABS(ac) <= @tol THEN 'PASS' ELSE 'FAIL' END;   -- decision on the EXACT difference, before any rounding

    CREATE TABLE #f (ord int IDENTITY(1,1), sortkey bigint NOT NULL DEFAULT 0, code varchar(60), severity varchar(10), source varchar(30), sheet nvarchar(100), row_ref int, field nvarchar(100),
                     actual nvarchar(1000), expected nvarchar(1000), message nvarchar(2000));
    INSERT #f (sortkey, code, severity, source, sheet, row_ref, field, actual, expected, message)
    SELECT r.source_row * 10, CASE WHEN r.accepted = 1 THEN 'WF0_SOURCE_LOCATION_EXCEPTION' ELSE 'WF0_SOURCE_LOCATION_EXCEPTION_REJECTED' END, CASE WHEN r.accepted = 1 THEN 'INFO' ELSE 'BLOCKING' END,
           'RAW_TB', N'RAW TB', r.source_row, N'gl', CAST(ROUND(r.pend_total, 3) AS nvarchar(100)), CAST(ROUND(r.k, 3) AS nvarchar(100)),
           CASE WHEN r.accepted = 1
                THEN CONCAT(N'GL ', r.gl, N': expected source ', r.expected_src, N' had no usable records; ', r.actual_src, N' total ', ROUND(r.pend_total, 3), N' reconciles to RAW TB K ', ROUND(r.k, 3), N' within the INR ', CAST(@tol AS decimal(19,2)), N' tolerance - EXCEPTION_ACCEPTED.')
                ELSE CONCAT(N'GL ', r.gl, N': expected source ', r.expected_src, N' had no usable records; ', r.actual_src, N' total ', ROUND(r.pend_total, 3), N' does NOT reconcile to RAW TB K ', ROUND(r.k, 3), N' within the INR ', CAST(@tol AS decimal(19,2)), N' tolerance - EXCEPTION_REJECTED; not used.') END
    FROM #rec r WHERE r.pend_n > 0;
    INSERT #f (sortkey, code, severity, source, sheet, row_ref, field, actual, expected, message)
    SELECT r.source_row * 10 + 1, 'WF0_RECON_FAIL', 'BLOCKING', 'RAW_TB', N'RAW TB', r.source_row, N'AC', CAST(ROUND(r.ac, 3) AS nvarchar(100)), CONCAT(N'ABS(AC) <= ', CAST(@tol AS decimal(19,2))),
           CONCAT(N'GL ', r.gl, N': reconciliation difference ', ROUND(r.ac, 3), N' exceeds the tolerance of INR ', CAST(@tol AS decimal(19,2)), N'. Plant Total - K = ', ROUND(r.ac, 3), N'.')
    FROM #rec r WHERE r.status = 'FAIL';

    BEGIN TRAN;
    DELETE FROM calc.raw_tb_enriched_pc WHERE run_id = @run_id;
    DELETE FROM calc.raw_tb_enriched WHERE run_id = @run_id;
    INSERT calc.raw_tb_enriched (run_id, source_row, gl, nature, company_code, g, h, i, j, k, m, plant_total, ac, ac_exact, recon_status, short_text)
    SELECT @run_id, source_row, gl, nature, company_code, ROUND(g, 3), ROUND(h, 3), ROUND(i, 3), ROUND(j, 3), ROUND(k, 3), ROUND(m, 3), ROUND(plant_total, 3), ROUND(ac, 3), ac, status, short_text FROM #rec;
    INSERT calc.raw_tb_enriched_pc (run_id, source_row, profit_centre, amount)
    SELECT @run_id, r.source_row, s.profit_centre, ROUND(s.amount, 3)
    FROM #rec r JOIN #lk s ON s.gl = r.gl
    JOIN ref.approved_profit_centre p ON p.version_id = @v_pc AND p.code = s.profit_centre;
    INSERT calc.raw_tb_enriched_pc (run_id, source_row, profit_centre, amount)
    SELECT @run_id, r.source_row, s.profit_centre, ROUND(s.amount, 3)
    FROM #rec r JOIN calc.sap_source_selection s ON s.run_id = @run_id AND s.gl = r.gl AND s.validation_status = 'PENDING' WHERE r.accepted = 1;

    DELETE FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf AND step_code = @step;
    DECLARE @seq0 int = (SELECT COALESCE(MAX(seq), 0) FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf);
    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source, sheet_or_table, row_ref, field, actual_value, expected_value, message)
    SELECT @run_id, @wf, @step, @seq0 + ROW_NUMBER() OVER (ORDER BY sortkey, ord), code, severity, source, sheet, row_ref, field, actual, expected, message FROM #f;
    DELETE FROM ctl.step_metric WHERE run_id = @run_id AND workflow_code = @wf AND metric IN ('raw_tb_enriched_row_count','tolerance_inr','pl_row_count','bs_row_count','reconciliation_pass_count','reconciliation_fail_count','rows_with_at_least_one_missing_join','enrich_done');
    INSERT ctl.step_metric (run_id, workflow_code, metric, value)
    VALUES (@run_id, @wf, 'raw_tb_enriched_row_count', (SELECT COUNT(*) FROM #rec)), (@run_id, @wf, 'tolerance_inr', @tol),
           (@run_id, @wf, 'pl_row_count', (SELECT COUNT(*) FROM #rec WHERE nature = 'PL')), (@run_id, @wf, 'bs_row_count', (SELECT COUNT(*) FROM #rec WHERE nature = 'BS')),
           (@run_id, @wf, 'reconciliation_pass_count', (SELECT COUNT(*) FROM #rec WHERE nature = 'PL' AND status = 'PASS')),
           (@run_id, @wf, 'reconciliation_fail_count', (SELECT COUNT(*) FROM #rec WHERE nature = 'PL' AND status = 'FAIL')),
           (@run_id, @wf, 'rows_with_at_least_one_missing_join', (SELECT COUNT(*) FROM #rec r WHERE (SELECT COUNT(*) FROM calc.raw_tb_enriched_pc q JOIN ref.approved_profit_centre p ON p.version_id = @v_pc AND p.code = q.profit_centre
                                                                                                    WHERE q.run_id = @run_id AND q.source_row = r.source_row) < @n_pc)),
           (@run_id, @wf, 'enrich_done', 1);
    COMMIT;
    IF @emit = 1
        SELECT CAST(CASE WHEN b.n > 0 THEN 'FAIL' ELSE 'PASS' END AS varchar(10)) AS status, CAST(CASE WHEN b.n > 0 THEN 0 ELSE 1 END AS bit) AS proceed, b.n AS blocking_count, i.n AS info_count,
               (SELECT COUNT(*) FROM #rec) AS rows_in, (SELECT COUNT(*) FROM #rec) AS rows_out, CAST(N'ENRICH completed' AS nvarchar(1000)) AS message
        FROM (SELECT COUNT(*) AS n FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf AND step_code = @step AND severity = 'BLOCKING') b,
             (SELECT COUNT(*) AS n FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf AND step_code = @step AND severity = 'INFO') i;
END;
GO
-- =====================================================================================================================================
-- RELEASE: the gate. Any BLOCKING finding => FAIL / proceed = 0. Fail closed if a required sub-step did not execute.
-- =====================================================================================================================================
CREATE OR ALTER PROCEDURE mis.usp_wf02_release @run_id nvarchar(40), @emit bit = 1
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) THROW 50001, N'Unknown run_id', 1;
    DECLARE @wf varchar(12) = 'WF-0.2';
    IF NOT EXISTS (SELECT 1 FROM run.run_step WHERE run_id = @run_id AND workflow_code = @wf AND status = 'RUNNING') THROW 50031, N'WF-0.2 is not RUNNING for this run', 1;
    DECLARE @need TABLE (metric varchar(80));
    INSERT @need VALUES ('raw_tb_input_row_count'), ('validate_join_done'), ('enrich_done');
    IF EXISTS (SELECT 1 FROM @need n WHERE NOT EXISTS (SELECT 1 FROM ctl.step_metric m WHERE m.run_id = @run_id AND m.workflow_code = @wf AND m.metric = n.metric))
        THROW 50040, N'WF-0.2 is incomplete: a required sub-step (load RAW TB, validate/join, enrich) has not been executed (fail closed)', 1;
    DECLARE @blocking int = (SELECT COUNT(*) FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf AND severity = 'BLOCKING');
    DECLARE @info int = (SELECT COUNT(*) FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf AND severity = 'INFO');
    DECLARE @lim int = (SELECT COUNT(*) FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf AND code = 'OPMIS_INPUT_CONTRACT_LIMITATION');
    DECLARE @status varchar(10) = CASE WHEN @blocking > 0 THEN 'FAIL' ELSE 'PASS' END;
    DECLARE @proceed_bit bit = CASE WHEN @blocking = 0 THEN 1 ELSE 0 END;
    BEGIN TRAN;
    DELETE FROM ctl.step_metric WHERE run_id = @run_id AND workflow_code = @wf AND metric IN ('blocking_error_count','info_limitation_count');
    INSERT ctl.step_metric (run_id, workflow_code, metric, value) VALUES (@run_id, @wf, 'blocking_error_count', @blocking), (@run_id, @wf, 'info_limitation_count', @lim);
    DECLARE @rows_in int = (SELECT CAST(value AS int) FROM ctl.step_metric WHERE run_id = @run_id AND workflow_code = @wf AND metric = 'raw_tb_input_row_count');
    DECLARE @rows_out int = (SELECT CAST(value AS int) FROM ctl.step_metric WHERE run_id = @run_id AND workflow_code = @wf AND metric = 'raw_tb_enriched_row_count');
    DECLARE @msg nvarchar(1000) = CASE WHEN @blocking > 0 THEN CONCAT(N'WF-0.2 FAIL: ', @blocking, N' blocking finding(s); the RAW TB is NOT released.') ELSE N'WF-0.2 PASS: RAW TB built, reconciled and released.' END;
    EXEC mis.usp_run_end_step @run_id = @run_id, @workflow_code = @wf, @status = @status, @proceed = @proceed_bit, @blocking_count = @blocking, @info_count = @info, @rows_in = @rows_in, @rows_out = @rows_out, @message = @msg;
    COMMIT;
    IF @emit = 1
        SELECT @status AS status, @proceed_bit AS proceed, @blocking AS blocking_count, @info AS info_count, @rows_in AS rows_in, @rows_out AS rows_out, @msg AS message;
END;
GO
CREATE OR ALTER PROCEDURE mis.usp_wf02_run @run_id nvarchar(40), @n8n_execution_id nvarchar(60) = NULL
AS
BEGIN
    SET NOCOUNT ON;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) THROW 50001, N'Unknown run_id', 1;
    SET @n8n_execution_id = NULLIF(NULLIF(LTRIM(RTRIM(@n8n_execution_id)), N''), N'undefined');
    IF EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id AND mode = 'PRODUCTION') AND EXISTS (SELECT 1 FROM ref.parameter WHERE param_name = 'nature_mismatch_severity' AND param_value IS NULL)
        THROW 50050, N'PRODUCTION mode refuses to run while ref.parameter nature_mismatch_severity is unset (OQ-D1-1 / Q-004)', 1;
    BEGIN TRY
        EXEC mis.usp_run_begin_step @run_id = @run_id, @workflow_code = 'WF-0.2', @n8n_execution_id = @n8n_execution_id;
        EXEC mis.usp_wf02_load_raw_tb @run_id = @run_id, @emit = 0;
        EXEC mis.usp_wf02_validate_join @run_id = @run_id, @emit = 0;
        EXEC mis.usp_wf02_enrich @run_id = @run_id, @emit = 0;
        EXEC mis.usp_wf02_release @run_id = @run_id, @emit = 1;
    END TRY
    BEGIN CATCH
        DECLARE @err nvarchar(1000) = LEFT(CONCAT(N'WF-0.2 technical failure: ', ERROR_NUMBER(), N' ', ERROR_MESSAGE()), 1000);
        IF XACT_STATE() <> 0 ROLLBACK;
        IF EXISTS (SELECT 1 FROM run.run_step WHERE run_id = @run_id AND workflow_code = 'WF-0.2' AND status = 'RUNNING')
            EXEC mis.usp_run_end_step @run_id = @run_id, @workflow_code = 'WF-0.2', @status = 'FAIL', @proceed = 0, @blocking_count = NULL, @info_count = NULL, @message = @err, @technical_failure = 1;
        THROW;
    END CATCH
END;
