-- R__04: WF-0.1 SAP Input Processing (OPMIS-WF-0.1). Oracle: phase1/wf0_logic.py validate_fbl3n_input / validate_ke5z_input / clean_sap_rows /
-- aggregate_* / resolve_source_selection / validate_run_context / run_wf0_1. Finding codes, severities, sources, row refs and fields are preserved verbatim.
-- Contract: every procedure takes @run_id, raises (THROW) on an unknown run / wrong state, and returns the fixed result set
--   status, proceed, blocking_count, info_count, rows_in, rows_out, message     (suppressed with @emit = 0 when called by mis.usp_wf01_run)
-- A re-run rewrites only that step's rows for the run, inside one transaction.

-- =====================================================================================================================================
-- LOAD: header location by name, row classification (blank / non-data / kept), typed normalisation, count assertion, limitations
-- =====================================================================================================================================
CREATE OR ALTER PROCEDURE mis.usp_wf01_load_source
    @run_id nvarchar(40), @source_code varchar(5), @emit bit = 1
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @source_code NOT IN ('FBL3N','KE5Z') THROW 50002, N'source_code must be FBL3N or KE5Z', 1;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) THROW 50001, N'Unknown run_id', 1;
    EXEC mis.usp_run_ensure_step @run_id = @run_id, @workflow_code = 'WF-0.1';

    DECLARE @wf varchar(12) = 'WF-0.1', @step varchar(40) = 'LOAD_' + @source_code, @pfx varchar(6) = LOWER(@source_code);
    DECLARE @glmin int = (SELECT CAST(param_value AS int) FROM ref.parameter WHERE param_name = 'gl_key_min');
    DECLARE @glmax int = (SELECT CAST(param_value AS int) FROM ref.parameter WHERE param_name = 'gl_key_max');
    DECLARE @company nvarchar(10), @fy_start date, @kf int, @kt int;
    SELECT @company = company_code, @fy_start = fy_start, @kf = ke5z_period_from, @kt = ke5z_period_to FROM run.run WHERE run_id = @run_id;

    CREATE TABLE #f (ord int IDENTITY(1,1), sortkey bigint NOT NULL DEFAULT 0, code varchar(60), severity varchar(10), source varchar(30), sheet nvarchar(100), row_ref int, field nvarchar(100),
                     actual nvarchar(1000), expected nvarchar(1000), message nvarchar(2000));
    DECLARE @stop bit = 0, @file_found bit = 0, @file_rows int, @staged int, @hdr_present int;
    DECLARE @input_rows int = 0, @cleaned int = 0, @blank int = 0, @nondata int = 0;
    DECLARE @gl_idx int, @pc_idx int, @amt_idx int, @date_idx int, @cc_idx int, @pp_idx int, @missing int = 0;

    SELECT @file_found = 1, @file_rows = rows_in_file FROM run.run_input_file WHERE run_id = @run_id AND logical_name = @source_code;
    SELECT @staged = COUNT(*), @hdr_present = SUM(CASE WHEN source_row = 1 THEN 1 ELSE 0 END) FROM stg.sap_export_row WHERE run_id = @run_id AND source_code = @source_code;
    SET @hdr_present = COALESCE(@hdr_present, 0);

    IF @file_found = 0
    BEGIN
        INSERT #f (code, severity, source, sheet, actual, expected, message)
        VALUES ('WF0_INPUT_FILE_MISSING', 'BLOCKING', @source_code, @source_code, N'(not registered)', N'a registered input file', CONCAT(@source_code, N' input file is not registered for this run.'));
        SET @stop = 1;
    END
    ELSE IF @file_rows IS NULL OR @file_rows <> @staged
    BEGIN
        INSERT #f (code, severity, source, sheet, actual, expected, message)
        VALUES ('OPMIS_STG_COUNT_MISMATCH', 'BLOCKING', @source_code, @source_code, CAST(@staged AS nvarchar(20)), COALESCE(CAST(@file_rows AS nvarchar(20)), N'(rows_in_file not supplied)'),
                CONCAT(@source_code, N': staged row count does not equal the row count the loader read from the file (completeness assertion).'));
        SET @stop = 1;
    END
    ELSE IF @staged = 0 OR @hdr_present = 0
    BEGIN
        INSERT #f (code, severity, source, sheet, message)
        VALUES ('WF0_SHEET_MISSING', 'BLOCKING', @source_code, @source_code, CONCAT(@source_code, N': no rows found (expected a header row + data rows).'));
        SET @stop = 1;
    END

    IF @stop = 0
    BEGIN
        SET @input_rows = @staged - 1;
        CREATE TABLE #hdr (col_idx int PRIMARY KEY, raw nvarchar(500), norm nvarchar(500));
        INSERT #hdr (col_idx, raw, norm)
        SELECT col_idx, v, mis.fn_norm_header(v) FROM stg.v_sap_export_cell WHERE run_id = @run_id AND source_code = @source_code AND source_row = 1;
        CREATE TABLE #map (field_code varchar(20) PRIMARY KEY, field_order tinyint, is_required bit, col_idx int NULL);
        INSERT #map (field_code, field_order, is_required)
        SELECT field_code, MIN(field_order), MAX(CAST(is_required AS int)) FROM ref.sap_header_alias WHERE source_code = @source_code GROUP BY field_code;
        UPDATE m SET col_idx = (SELECT MIN(h.col_idx) FROM #hdr h JOIN ref.sap_header_alias a ON a.source_code = @source_code AND a.field_code = m.field_code AND a.alias = h.norm)
        FROM #map m;

        DECLARE @hdrlist nvarchar(1000) = (SELECT STRING_AGG(CAST(COALESCE(raw, N'None') AS nvarchar(100)), N', ') WITHIN GROUP (ORDER BY col_idx) FROM #hdr);
        INSERT #f (sortkey, code, severity, source, sheet, row_ref, field, actual, expected, message)
        SELECT m.field_order, 'WF0_REQUIRED_COLUMN_MISSING', 'BLOCKING', @source_code, @source_code, 1, m.field_code, @hdrlist,
               (SELECT STRING_AGG(a.alias, N' | ') FROM ref.sap_header_alias a WHERE a.source_code = @source_code AND a.field_code = m.field_code),
               CONCAT(@source_code, N' required column for ''', m.field_code, N''' not found in the header row.')
        FROM #map m WHERE m.is_required = 1 AND m.col_idx IS NULL;
        SET @missing = @@ROWCOUNT;
        IF @missing > 0 SET @stop = 1;
    END

    IF @stop = 0
    BEGIN
        SELECT @gl_idx = MAX(CASE WHEN field_code = 'gl' THEN col_idx END), @pc_idx = MAX(CASE WHEN field_code = 'profit_centre' THEN col_idx END),
               @amt_idx = MAX(CASE WHEN field_code IN ('amount_local','amount_pclc') THEN col_idx END), @date_idx = MAX(CASE WHEN field_code = 'posting_date' THEN col_idx END),
               @cc_idx = MAX(CASE WHEN field_code = 'company_code' THEN col_idx END), @pp_idx = MAX(CASE WHEN field_code = 'posting_period' THEN col_idx END)
        FROM #map;

        CREATE TABLE #base (source_row int PRIMARY KEY, is_blank bit NOT NULL, key_v nvarchar(500) NULL, gl int NULL);
        INSERT #base (source_row, is_blank, key_v, gl)
        SELECT t.source_row, CASE WHEN LEN(t.row_text) = 0 THEN 1 ELSE 0 END, k.v, mis.fn_plausible_gl(k.v, @glmin, @glmax)
        FROM stg.v_sap_export_row_text t
        LEFT JOIN stg.v_sap_export_cell k ON k.run_id = t.run_id AND k.source_code = t.source_code AND k.source_row = t.source_row AND k.col_idx = @gl_idx
        WHERE t.run_id = @run_id AND t.source_code = @source_code AND t.source_row >= 2;

        INSERT #f (sortkey, code, severity, source, sheet, row_ref, field, actual, expected, message)
        SELECT b.source_row,
               CASE WHEN b.is_blank = 1 THEN 'WF0_BLANK_ROW_EXCLUDED' ELSE 'WF0_NON_DATA_ROW_EXCLUDED' END, 'INFO', @source_code, @source_code, b.source_row,
               CASE WHEN b.is_blank = 1 THEN NULL ELSE N'key_column' END, CASE WHEN b.is_blank = 1 THEN NULL ELSE b.key_v END,
               CASE WHEN b.is_blank = 1 THEN NULL ELSE CONCAT(N'integer ', @glmin, N'..', @glmax) END,
               CASE WHEN b.is_blank = 1 THEN CONCAT(@source_code, N' row ', b.source_row, N': blank row excluded from processing (SAP export spacer/separator).')
                    ELSE CONCAT(@source_code, N' row ', b.source_row, N': key column value is not a plausible GL/Account number - excluded as a non-transaction row (repeated header / footer / total / separator).') END
        FROM #base b WHERE b.is_blank = 1 OR b.gl IS NULL;

        SELECT @blank = COALESCE(SUM(CASE WHEN is_blank = 1 THEN 1 ELSE 0 END), 0), @nondata = COALESCE(SUM(CASE WHEN is_blank = 0 AND gl IS NULL THEN 1 ELSE 0 END), 0),
               @cleaned = COALESCE(SUM(CASE WHEN is_blank = 0 AND gl IS NOT NULL THEN 1 ELSE 0 END), 0) FROM #base;

        -- PERFORMANCE (DL-032): the four needed cells of every kept row in ONE pass over the staged rows, then each helper evaluated ONCE per row
        CREATE TABLE #cell (source_row int PRIMARY KEY, pc nvarchar(500) NULL, am nvarchar(500) NULL, dt nvarchar(500) NULL, cc nvarchar(500) NULL);
        INSERT #cell (source_row, pc, am, dt, cc)
        SELECT b.source_row, MAX(CASE WHEN c.col_idx = @pc_idx THEN c.v END), MAX(CASE WHEN c.col_idx = @amt_idx THEN c.v END),
               MAX(CASE WHEN c.col_idx = @date_idx THEN c.v END), MAX(CASE WHEN c.col_idx = @cc_idx THEN c.v END)
        FROM #base b
        LEFT JOIN stg.v_sap_export_cell c ON c.run_id = @run_id AND c.source_code = @source_code AND c.source_row = b.source_row AND c.col_idx IN (@pc_idx, @amt_idx, @date_idx, @cc_idx)
        WHERE b.is_blank = 0 AND b.gl IS NOT NULL
        GROUP BY b.source_row
        OPTION (RECOMPILE);
        CREATE TABLE #typed (source_row int PRIMARY KEY, pc_code nvarchar(500) NULL, amt decimal(38,10) NULL, am_blank bit NOT NULL, cc_trim nvarchar(500) NULL);
        INSERT #typed (source_row, pc_code, amt, am_blank, cc_trim)
        SELECT source_row, mis.fn_pc_code(pc), mis.fn_parse_decimal(am), CASE WHEN am IS NULL OR LEN(mis.fn_trim(am)) = 0 THEN 1 ELSE 0 END, CAST(mis.fn_trim(cc) AS nvarchar(500))
        FROM #cell;

        IF @source_code = 'FBL3N'
        BEGIN
            DELETE FROM stg.sap_fbl3n_line WHERE run_id = @run_id;
            INSERT stg.sap_fbl3n_line (run_id, source_row, gl, profit_centre_raw, profit_centre, amount_raw, amount_local, amount_status, posting_date_raw, posting_date, date_error,
                                       company_code_raw, company_code, company_code_source)
            SELECT @run_id, b.source_row, b.gl, c.pc, t.pc_code, c.am, t.amt,
                   CASE WHEN t.am_blank = 1 THEN 'BLANK' WHEN t.amt IS NULL THEN 'NOT_NUMERIC' ELSE 'OK' END,
                   c.dt, mis.fn_sap_date(c.dt), mis.fn_sap_date_error(c.dt), c.cc,
                   CASE WHEN @cc_idx IS NOT NULL THEN COALESCE(t.cc_trim, N'') ELSE @company END,
                   CASE WHEN @cc_idx IS NOT NULL THEN 'column' ELSE 'declared' END
            FROM #base b JOIN #cell c ON c.source_row = b.source_row JOIN #typed t ON t.source_row = b.source_row
            WHERE b.is_blank = 0 AND b.gl IS NOT NULL;
            IF @cc_idx IS NULL
                INSERT #f (sortkey, code, severity, source, sheet, message) VALUES (2147483647, 'OPMIS_INPUT_CONTRACT_LIMITATION', 'INFO', 'FBL3N', 'FBL3N',
                    N'FBL3N INPUT CONTRACT LIMITATION: no per-row Company Code column (EMPIRICAL); validated once against the declared run-level company_code instead of per row.');
            IF @fy_start IS NULL
                INSERT #f (sortkey, code, severity, source, sheet, message) VALUES (2147483647, 'OPMIS_INPUT_CONTRACT_LIMITATION', 'INFO', 'FBL3N', 'FBL3N',
                    N'FBL3N INPUT CONTRACT LIMITATION: no reporting_period was supplied, so Pstng Date values could not be range-checked against the cumulative/YTD posting-date window (WF0-BR-2); dates are still parsed and validated for well-formedness.');
        END
        ELSE
        BEGIN
            DELETE FROM stg.sap_ke5z_line WHERE run_id = @run_id;
            INSERT stg.sap_ke5z_line (run_id, source_row, gl, profit_centre_raw, profit_centre, amount_raw, amount_pclc, amount_status, company_code_raw, company_code, company_code_source, posting_period)
            SELECT @run_id, b.source_row, b.gl, c.pc, t.pc_code, c.am, t.amt,
                   CASE WHEN t.am_blank = 1 THEN 'BLANK' WHEN t.amt IS NULL THEN 'NOT_NUMERIC' ELSE 'OK' END,
                   c.cc, CASE WHEN @cc_idx IS NOT NULL THEN COALESCE(t.cc_trim, N'') ELSE @company END,
                   CASE WHEN @cc_idx IS NOT NULL THEN 'column' ELSE 'declared' END,
                   CASE WHEN @fy_start IS NOT NULL THEN CONCAT(@kf, N'-', @kt) END
            FROM #base b JOIN #cell c ON c.source_row = b.source_row JOIN #typed t ON t.source_row = b.source_row
            WHERE b.is_blank = 0 AND b.gl IS NOT NULL;
            IF @cc_idx IS NULL
                INSERT #f (sortkey, code, severity, source, sheet, message) VALUES (2147483647, 'OPMIS_INPUT_CONTRACT_LIMITATION', 'INFO', 'KE5Z', 'KE5Z',
                    N'KE5Z INPUT CONTRACT LIMITATION: no per-row Company Code column (EMPIRICAL); validated once against the declared run-level company_code instead of per row.');
            IF @pp_idx IS NULL
                INSERT #f (sortkey, code, severity, source, sheet, message) VALUES (2147483647, 'OPMIS_INPUT_CONTRACT_LIMITATION', 'INFO', 'KE5Z', 'KE5Z',
                    N'KE5Z INPUT CONTRACT LIMITATION: no posting-period column at all (EMPIRICAL); per-row period validation is not possible, only the declared run-level posting-period range is recorded.');
        END
    END

    IF @stop = 1 AND @missing > 0 SET @input_rows = @staged - 1;   -- oracle: input_rows = len(rows) - 1 on a missing column

    BEGIN TRAN;
    DELETE FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf AND step_code = @step;
    DECLARE @seq0 int = (SELECT COALESCE(MAX(seq), 0) FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf);
    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source, sheet_or_table, row_ref, field, actual_value, expected_value, message)
    SELECT @run_id, @wf, @step, @seq0 + ROW_NUMBER() OVER (ORDER BY sortkey, ord), code, severity, source, sheet, row_ref, field, actual, expected, message FROM #f;
    DELETE FROM ctl.step_metric WHERE run_id = @run_id AND workflow_code = @wf AND metric LIKE @pfx + '[_]%';
    INSERT ctl.step_metric (run_id, workflow_code, metric, value) VALUES
        (@run_id, @wf, @pfx + '_input_row_count', @input_rows), (@run_id, @wf, @pfx + '_cleaned_row_count', @cleaned),
        (@run_id, @wf, @pfx + '_excluded_row_count', @blank + @nondata), (@run_id, @wf, @pfx + '_blank_row_count', @blank), (@run_id, @wf, @pfx + '_non_data_row_count', @nondata);
    COMMIT;

    IF @emit = 1
        SELECT CAST(CASE WHEN b.n > 0 THEN 'FAIL' ELSE 'PASS' END AS varchar(10)) AS status, CAST(CASE WHEN b.n > 0 THEN 0 ELSE 1 END AS bit) AS proceed,
               b.n AS blocking_count, i.n AS info_count, @input_rows AS rows_in, @cleaned AS rows_out, CAST(CONCAT(@step, N' completed') AS nvarchar(1000)) AS message
        FROM (SELECT COUNT(*) AS n FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf AND step_code = @step AND severity = 'BLOCKING') b,
             (SELECT COUNT(*) AS n FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf AND step_code = @step AND severity = 'INFO') i;
END;
GO
CREATE OR ALTER PROCEDURE mis.usp_wf01_load_fbl3n @run_id nvarchar(40), @emit bit = 1 AS EXEC mis.usp_wf01_load_source @run_id = @run_id, @source_code = 'FBL3N', @emit = @emit;
GO
CREATE OR ALTER PROCEDURE mis.usp_wf01_load_ke5z @run_id nvarchar(40), @emit bit = 1 AS EXEC mis.usp_wf01_load_source @run_id = @run_id, @source_code = 'KE5Z', @emit = @emit;
GO
-- =====================================================================================================================================
-- VALIDATE: run context + per-row validation of the typed lines (a failure is a finding, never a dropped row)
-- =====================================================================================================================================
CREATE OR ALTER PROCEDURE mis.usp_wf01_validate @run_id nvarchar(40), @emit bit = 1
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) THROW 50001, N'Unknown run_id', 1;
    EXEC mis.usp_run_ensure_step @run_id = @run_id, @workflow_code = 'WF-0.1';
    DECLARE @wf varchar(12) = 'WF-0.1', @step varchar(40) = 'VALIDATE';
    DECLARE @expected_cc nvarchar(10) = (SELECT param_value FROM ref.parameter WHERE param_name = 'company_code');
    DECLARE @company nvarchar(10), @fy_start date, @period_end date, @kf int, @kt int, @label nvarchar(40);
    SELECT @company = company_code, @fy_start = fy_start, @period_end = period_end, @kf = ke5z_period_from, @kt = ke5z_period_to, @label = period_label FROM run.run WHERE run_id = @run_id;
    DECLARE @v_pc int = (SELECT version_id FROM run.run_version_pin WHERE run_id = @run_id AND ref_type = 'approved_profit_centre');
    DECLARE @v_ke int = (SELECT version_id FROM run.run_version_pin WHERE run_id = @run_id AND ref_type = 'ke5z_gl_route');
    IF @v_pc IS NULL OR @v_ke IS NULL OR @expected_cc IS NULL THROW 50041, N'Run is missing a pinned reference version or the company_code parameter (fail closed)', 1;
    DECLARE @pc_list nvarchar(1000) = (SELECT STRING_AGG(CAST(code AS nvarchar(10)), N', ') WITHIN GROUP (ORDER BY code) FROM ref.approved_profit_centre WHERE version_id = @v_pc);
    DECLARE @ke_list nvarchar(1000) = (SELECT STRING_AGG(CAST(gl AS nvarchar(10)), N', ') WITHIN GROUP (ORDER BY gl) FROM ref.ke5z_gl_route WHERE version_id = @v_ke);

    CREATE TABLE #f (ord int IDENTITY(1,1), sortkey bigint NOT NULL DEFAULT 0, code varchar(60), severity varchar(10), source varchar(30), sheet nvarchar(100), row_ref int, field nvarchar(100),
                     actual nvarchar(1000), expected nvarchar(1000), message nvarchar(2000));

    -- validate_run_context
    IF @company <> @expected_cc
        INSERT #f (sortkey, code, severity, source, field, actual, expected, message)
        VALUES (0, 'WF0_COMPANY_CODE_MISMATCH', 'BLOCKING', 'RUN_CONTEXT', N'company_code', @company, @expected_cc, CONCAT(N'Declared run company_code ''', @company, N''' != client-confirmed ''', @expected_cc, N''' (WF0-BR-2/WF0-BR-3).'));
    IF @fy_start IS NOT NULL
    BEGIN
        IF @fy_start > @period_end
            INSERT #f (sortkey, code, severity, source, field, actual, message) VALUES (1, 'WF0_INVALID_PERIOD', 'BLOCKING', 'RUN_CONTEXT', N'reporting_period', @label,
                CONCAT(N'reporting_period.fy_start ', CONVERT(nvarchar(10), @fy_start, 23), N' is after period_end ', CONVERT(nvarchar(10), @period_end, 23)));
        IF @kf < 1
            INSERT #f (sortkey, code, severity, source, field, actual, message) VALUES (2, 'WF0_INVALID_PERIOD', 'BLOCKING', 'RUN_CONTEXT', N'reporting_period', @label, CONCAT(N'reporting_period.ke5z_period_from ', @kf, N' < 1'));
        IF @kt < @kf
            INSERT #f (sortkey, code, severity, source, field, actual, message) VALUES (3, 'WF0_INVALID_PERIOD', 'BLOCKING', 'RUN_CONTEXT', N'reporting_period', @label, CONCAT(N'reporting_period.ke5z_period_to ', @kt, N' < ke5z_period_from ', @kf));
    END

    -- FBL3N rows (oracle order per row: gl, profit centre, amount, date, company code)
    INSERT #f (sortkey, code, severity, source, sheet, row_ref, field, actual, expected, message)
    SELECT 1000000000 + l.source_row * 10 + k.n, k.code, 'BLOCKING', 'FBL3N', 'FBL3N', l.source_row, k.field, k.actual, k.expected, CONCAT(N'FBL3N row ', l.source_row, N': ', k.msg)
    FROM stg.sap_fbl3n_line l
    CROSS APPLY (VALUES
        (1, 'WF0_INVALID_GL', N'G/L Acct', CASE WHEN l.gl IS NULL THEN 1 ELSE 0 END, CAST(NULL AS nvarchar(1000)), N'numeric GL', N'G/L Acct is not numeric.'),
        (2, 'WF0_INVALID_PROFIT_CENTRE', N'Profit Ctr', CASE WHEN NOT EXISTS (SELECT 1 FROM ref.approved_profit_centre p WHERE p.version_id = @v_pc AND p.code = l.profit_centre) THEN 1 ELSE 0 END, l.profit_centre_raw, @pc_list, N'Profit Centre is not in the approved 15-code list.'),
        (3, 'WF0_INVALID_AMOUNT', N'Amount in Local Crcy', CASE WHEN l.amount_status <> 'OK' THEN 1 ELSE 0 END, l.amount_raw, CASE WHEN l.amount_status = 'BLANK' THEN N'numeric, non-blank' ELSE N'numeric' END,
            CASE WHEN l.amount_status = 'BLANK' THEN N'Amount in Local Crcy is blank.' ELSE N'Amount in Local Crcy is not numeric.' END),
        (4, 'WF0_INVALID_DATE', N'Pstng Date', CASE WHEN l.date_error IS NOT NULL THEN 1 ELSE 0 END, l.posting_date_raw, N'DD.MM.YYYY', CONCAT(N'Pstng Date: ', l.date_error, N'.')),
        (5, 'WF0_INVALID_DATE', N'Pstng Date', CASE WHEN l.date_error IS NULL AND @fy_start IS NOT NULL AND (l.posting_date < @fy_start OR l.posting_date > @period_end) THEN 1 ELSE 0 END,
            CONVERT(nvarchar(10), l.posting_date, 23), CONCAT(CONVERT(nvarchar(10), @fy_start, 23), N'..', CONVERT(nvarchar(10), @period_end, 23)), N'Pstng Date is outside the declared cumulative posting-date range.'),
        (6, 'WF0_COMPANY_CODE_MISMATCH', N'Company Code', CASE WHEN l.company_code_source = 'column' AND l.company_code <> @expected_cc THEN 1 ELSE 0 END, l.company_code, @expected_cc, N'Company Code does not match the client-confirmed company code.')
    ) k(n, code, field, hit, actual, expected, msg)
    WHERE l.run_id = @run_id AND k.hit = 1;

    -- KE5Z rows (gl, profit centre, amount, company code, routing)
    INSERT #f (sortkey, code, severity, source, sheet, row_ref, field, actual, expected, message)
    SELECT 2000000000 + l.source_row * 10 + k.n, k.code, k.sev, 'KE5Z', 'KE5Z', l.source_row, k.field, k.actual, k.expected, CONCAT(N'KE5Z row ', l.source_row, N': ', k.msg)
    FROM stg.sap_ke5z_line l
    CROSS APPLY (VALUES
        (1, 'WF0_INVALID_GL', 'BLOCKING', N'Account', CASE WHEN l.gl IS NULL THEN 1 ELSE 0 END, CAST(NULL AS nvarchar(1000)), N'numeric GL', N'Account is not numeric.'),
        (2, 'WF0_INVALID_PROFIT_CENTRE', 'BLOCKING', N'Profit Ctr', CASE WHEN NOT EXISTS (SELECT 1 FROM ref.approved_profit_centre p WHERE p.version_id = @v_pc AND p.code = l.profit_centre) THEN 1 ELSE 0 END, l.profit_centre_raw, @pc_list, N'Profit Centre is not in the approved 15-code list.'),
        (3, 'WF0_INVALID_AMOUNT', 'BLOCKING', N'In PCLC', CASE WHEN l.amount_status <> 'OK' THEN 1 ELSE 0 END, l.amount_raw, CASE WHEN l.amount_status = 'BLANK' THEN N'numeric, non-blank' ELSE N'numeric' END,
            CASE WHEN l.amount_status = 'BLANK' THEN N'In PCLC is blank.' ELSE N'In PCLC is not numeric.' END),
        (4, 'WF0_COMPANY_CODE_MISMATCH', 'BLOCKING', N'Company Code', CASE WHEN l.company_code_source = 'column' AND l.company_code <> @expected_cc THEN 1 ELSE 0 END, l.company_code, @expected_cc, N'Company Code does not match the client-confirmed company code.'),
        (5, 'WF0_UNEXPECTED_KE5Z_GL', 'INFO', N'Account', CASE WHEN l.gl IS NOT NULL AND NOT EXISTS (SELECT 1 FROM ref.ke5z_gl_route r WHERE r.version_id = @v_ke AND r.gl = l.gl) THEN 1 ELSE 0 END, CAST(l.gl AS nvarchar(1000)), @ke_list,
            N'Account is not in the client-approved KE5Z-routed GL master (WF0-BR-1/1c) - excluded from KE5Z authority and logged as a routing exception; not blocking.')
    ) k(n, code, sev, field, hit, actual, expected, msg)
    WHERE l.run_id = @run_id AND k.hit = 1;

    BEGIN TRAN;
    UPDATE stg.sap_ke5z_line SET is_ke5z_gl_master_member = CASE WHEN gl IS NOT NULL AND EXISTS (SELECT 1 FROM ref.ke5z_gl_route r WHERE r.version_id = @v_ke AND r.gl = stg.sap_ke5z_line.gl) THEN 1 ELSE 0 END WHERE run_id = @run_id;
    DELETE FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf AND step_code = @step;
    DECLARE @seq0 int = (SELECT COALESCE(MAX(seq), 0) FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf);
    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source, sheet_or_table, row_ref, field, actual_value, expected_value, message)
    SELECT @run_id, @wf, @step, @seq0 + ROW_NUMBER() OVER (ORDER BY sortkey, ord), code, severity, source, sheet, row_ref, field, actual, expected, message FROM #f;
    DELETE FROM ctl.step_metric WHERE run_id = @run_id AND workflow_code = @wf AND metric = 'validate_done';
    INSERT ctl.step_metric (run_id, workflow_code, metric, value) VALUES (@run_id, @wf, 'validate_done', 1);
    COMMIT;

    IF @emit = 1
        SELECT CAST(CASE WHEN b.n > 0 THEN 'FAIL' ELSE 'PASS' END AS varchar(10)) AS status, CAST(CASE WHEN b.n > 0 THEN 0 ELSE 1 END AS bit) AS proceed,
               b.n AS blocking_count, i.n AS info_count,
               (SELECT COUNT(*) FROM stg.sap_fbl3n_line WHERE run_id = @run_id) + (SELECT COUNT(*) FROM stg.sap_ke5z_line WHERE run_id = @run_id) AS rows_in,
               CAST(NULL AS int) AS rows_out, CAST(N'VALIDATE completed' AS nvarchar(1000)) AS message
        FROM (SELECT COUNT(*) AS n FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf AND step_code = @step AND severity = 'BLOCKING') b,
             (SELECT COUNT(*) AS n FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf AND step_code = @step AND severity = 'INFO') i;
END;
GO
-- =====================================================================================================================================
-- AGGREGATE: keyed SUM by (GL, profit centre); skips a record with an unparseable GL/amount (already a blocking finding); rounds to 3 dp at this boundary (D-091)
-- =====================================================================================================================================
CREATE OR ALTER PROCEDURE mis.usp_wf01_aggregate @run_id nvarchar(40), @emit bit = 1
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) THROW 50001, N'Unknown run_id', 1;
    EXEC mis.usp_run_ensure_step @run_id = @run_id, @workflow_code = 'WF-0.1';
    DECLARE @wf varchar(12) = 'WF-0.1';
    DECLARE @dec int = (SELECT CAST(param_value AS int) FROM ref.parameter WHERE param_name = 'monetary_round_decimals');
    BEGIN TRAN;
    DELETE FROM calc.sap_aggregate WHERE run_id = @run_id;
    INSERT calc.sap_aggregate (run_id, source_code, gl, profit_centre, amount_exact, amount)
    SELECT @run_id, 'FBL3N', gl, profit_centre, SUM(amount_local), CAST(ROUND(SUM(amount_local), @dec) AS decimal(28,3))
    FROM stg.sap_fbl3n_line WHERE run_id = @run_id AND gl IS NOT NULL AND amount_local IS NOT NULL GROUP BY gl, profit_centre;
    INSERT calc.sap_aggregate (run_id, source_code, gl, profit_centre, amount_exact, amount)
    SELECT @run_id, 'KE5Z', gl, profit_centre, SUM(amount_pclc), CAST(ROUND(SUM(amount_pclc), @dec) AS decimal(28,3))
    FROM stg.sap_ke5z_line WHERE run_id = @run_id AND gl IS NOT NULL AND amount_pclc IS NOT NULL GROUP BY gl, profit_centre;
    DELETE FROM ctl.step_metric WHERE run_id = @run_id AND workflow_code = @wf AND metric IN ('fbl3n_aggregation_count','ke5z_aggregation_count','aggregate_done');
    INSERT ctl.step_metric (run_id, workflow_code, metric, value)
    VALUES (@run_id, @wf, 'fbl3n_aggregation_count', (SELECT COUNT(*) FROM calc.sap_aggregate WHERE run_id = @run_id AND source_code = 'FBL3N')),
           (@run_id, @wf, 'ke5z_aggregation_count',  (SELECT COUNT(*) FROM calc.sap_aggregate WHERE run_id = @run_id AND source_code = 'KE5Z')),
           (@run_id, @wf, 'aggregate_done', 1);
    COMMIT;
    IF @emit = 1
        SELECT CAST('PASS' AS varchar(10)) AS status, CAST(1 AS bit) AS proceed, 0 AS blocking_count, 0 AS info_count,
               (SELECT COUNT(*) FROM stg.sap_fbl3n_line WHERE run_id = @run_id) + (SELECT COUNT(*) FROM stg.sap_ke5z_line WHERE run_id = @run_id) AS rows_in,
               (SELECT COUNT(*) FROM calc.sap_aggregate WHERE run_id = @run_id) AS rows_out, CAST(N'AGGREGATE completed' AS nvarchar(1000)) AS message;
END;
GO
-- =====================================================================================================================================
-- SELECT SOURCE: D-095 rules 1-3, driven only by ke5z_gl_route membership (no GL-specific branch)
-- =====================================================================================================================================
CREATE OR ALTER PROCEDURE mis.usp_wf01_select_source @run_id nvarchar(40), @emit bit = 1
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) THROW 50001, N'Unknown run_id', 1;
    EXEC mis.usp_run_ensure_step @run_id = @run_id, @workflow_code = 'WF-0.1';
    DECLARE @wf varchar(12) = 'WF-0.1', @step varchar(40) = 'SELECT_SOURCE';
    DECLARE @v_ke int = (SELECT version_id FROM run.run_version_pin WHERE run_id = @run_id AND ref_type = 'ke5z_gl_route');
    IF @v_ke IS NULL THROW 50041, N'Run is missing the pinned ke5z_gl_route version (fail closed)', 1;
    DECLARE @dec int = (SELECT CAST(param_value AS int) FROM ref.parameter WHERE param_name = 'monetary_round_decimals');

    CREATE TABLE #gl (gl int PRIMARY KEY, expected_source varchar(5) NOT NULL, other_source varchar(5) NOT NULL, has_expected bit NOT NULL, other_total decimal(28,3) NOT NULL, other_n int NOT NULL);
    INSERT #gl (gl, expected_source, other_source, has_expected, other_total, other_n)
    SELECT g.gl, e.src, CASE WHEN e.src = 'KE5Z' THEN 'FBL3N' ELSE 'KE5Z' END,
           CASE WHEN EXISTS (SELECT 1 FROM calc.sap_aggregate a WHERE a.run_id = @run_id AND a.gl = g.gl AND a.source_code = e.src) THEN 1 ELSE 0 END,
           CAST(ROUND(COALESCE((SELECT SUM(a.amount) FROM calc.sap_aggregate a WHERE a.run_id = @run_id AND a.gl = g.gl AND a.source_code <> e.src), 0), @dec) AS decimal(28,3)),
           (SELECT COUNT(*) FROM calc.sap_aggregate a WHERE a.run_id = @run_id AND a.gl = g.gl AND a.source_code <> e.src)
    FROM (SELECT DISTINCT gl FROM calc.sap_aggregate WHERE run_id = @run_id) g
    CROSS APPLY (SELECT CASE WHEN EXISTS (SELECT 1 FROM ref.ke5z_gl_route r WHERE r.version_id = @v_ke AND r.gl = g.gl) THEN 'KE5Z' ELSE 'FBL3N' END AS src) e;

    BEGIN TRAN;
    DELETE FROM calc.sap_source_selection WHERE run_id = @run_id;
    INSERT calc.sap_source_selection (run_id, gl, profit_centre, source_code, amount, expected_source, source_decision, validation_status, exception_code)
    SELECT @run_id, a.gl, a.profit_centre, a.source_code, a.amount, h.expected_source,
           CASE WHEN a.source_code = h.expected_source THEN 'AUTHORITATIVE_SOURCE_USED' ELSE 'EXCEPTION_PENDING' END,
           CASE WHEN a.source_code = h.expected_source THEN 'PASS' ELSE 'PENDING' END,
           CASE WHEN a.source_code = h.expected_source THEN NULL ELSE 'WF0_SOURCE_LOCATION_EXCEPTION' END
    FROM calc.sap_aggregate a JOIN #gl h ON h.gl = a.gl
    WHERE a.run_id = @run_id AND (a.source_code = h.expected_source OR h.has_expected = 0);

    DELETE FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf AND step_code = @step;
    DECLARE @seq0 int = (SELECT COALESCE(MAX(seq), 0) FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf);
    INSERT ctl.finding (run_id, workflow_code, step_code, seq, code, severity, source, sheet_or_table, row_ref, field, actual_value, expected_value, message)
    SELECT @run_id, @wf, @step, @seq0 + ROW_NUMBER() OVER (ORDER BY gl),
           CASE WHEN has_expected = 1 THEN 'WF0_NONAUTHORITATIVE_SOURCE_PRESENT' ELSE 'WF0_SOURCE_LOCATION_EXCEPTION' END, 'INFO', 'AGGREGATED_SOURCE', NULL, NULL, N'gl', CAST(gl AS nvarchar(1000)), expected_source,
           CASE WHEN has_expected = 1
                THEN CONCAT(N'GL ', gl, N': present in both FBL3N and KE5Z. ', expected_source, N' is the authoritative source (ke5z_gl_route membership) - the ', other_source, N' amount (', other_total, N' across ', other_n,
                            N' Profit Centre(s)) is discarded, never summed with the authoritative source and never treated as a blocking conflict.')
                ELSE CONCAT(N'GL ', gl, N': expected source ', expected_source, N' has no usable records; ', other_source, N' has ', other_total, N' across ', other_n,
                            N' Profit Centre(s). PENDING WF-0.2 reconciliation against the RAW TB GL total (K) within the INR 100 tolerance before this amount may be used.') END
    FROM #gl WHERE other_n > 0 OR has_expected = 0;

    DELETE FROM ctl.step_metric WHERE run_id = @run_id AND workflow_code = @wf AND metric IN ('source_location_exception_count','nonauthoritative_source_present_count','total_aggregated_records','select_done');
    INSERT ctl.step_metric (run_id, workflow_code, metric, value)
    VALUES (@run_id, @wf, 'source_location_exception_count', (SELECT COUNT(*) FROM #gl WHERE has_expected = 0)),
           (@run_id, @wf, 'nonauthoritative_source_present_count', (SELECT COUNT(*) FROM #gl WHERE has_expected = 1 AND other_n > 0)),
           (@run_id, @wf, 'total_aggregated_records', (SELECT COUNT(*) FROM calc.sap_source_selection WHERE run_id = @run_id)),
           (@run_id, @wf, 'select_done', 1);
    COMMIT;
    IF @emit = 1
        SELECT CAST('PASS' AS varchar(10)) AS status, CAST(1 AS bit) AS proceed, 0 AS blocking_count,
               (SELECT COUNT(*) FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf AND step_code = @step) AS info_count,
               (SELECT COUNT(*) FROM calc.sap_aggregate WHERE run_id = @run_id) AS rows_in, (SELECT COUNT(*) FROM calc.sap_source_selection WHERE run_id = @run_id) AS rows_out,
               CAST(N'SELECT_SOURCE completed' AS nvarchar(1000)) AS message;
END;
GO
-- =====================================================================================================================================
-- FINISH: status ladder (any BLOCKING finding => FAIL; else PASS), summary metrics, run-step close. Fail closed if a required sub-step did not execute.
-- =====================================================================================================================================
CREATE OR ALTER PROCEDURE mis.usp_wf01_finish @run_id nvarchar(40), @emit bit = 1
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) THROW 50001, N'Unknown run_id', 1;
    DECLARE @wf varchar(12) = 'WF-0.1';
    IF NOT EXISTS (SELECT 1 FROM run.run_step WHERE run_id = @run_id AND workflow_code = @wf AND status = 'RUNNING') THROW 50031, N'WF-0.1 is not RUNNING for this run', 1;
    DECLARE @need TABLE (metric varchar(80));
    INSERT @need VALUES ('fbl3n_input_row_count'), ('ke5z_input_row_count'), ('validate_done'), ('aggregate_done'), ('select_done');
    IF EXISTS (SELECT 1 FROM @need n WHERE NOT EXISTS (SELECT 1 FROM ctl.step_metric m WHERE m.run_id = @run_id AND m.workflow_code = @wf AND m.metric = n.metric))
        THROW 50040, N'WF-0.1 is incomplete: a required sub-step (load FBL3N, load KE5Z, validate, aggregate, select source) has not been executed (fail closed)', 1;

    DECLARE @blocking int = (SELECT COUNT(*) FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf AND severity = 'BLOCKING');
    DECLARE @info int = (SELECT COUNT(*) FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf AND severity = 'INFO');
    DECLARE @lim int = (SELECT COUNT(*) FROM ctl.finding WHERE run_id = @run_id AND workflow_code = @wf AND code = 'OPMIS_INPUT_CONTRACT_LIMITATION');
    DECLARE @status varchar(10) = CASE WHEN @blocking > 0 THEN 'FAIL' ELSE 'PASS' END;
    DECLARE @proceed_bit bit = CASE WHEN @blocking = 0 THEN 1 ELSE 0 END;
    BEGIN TRAN;
    DELETE FROM ctl.step_metric WHERE run_id = @run_id AND workflow_code = @wf AND metric IN ('ke5z_routing_exclusion_count','blocking_error_count','info_limitation_count');
    INSERT ctl.step_metric (run_id, workflow_code, metric, value)
    VALUES (@run_id, @wf, 'ke5z_routing_exclusion_count', (SELECT COUNT(*) FROM stg.sap_ke5z_line WHERE run_id = @run_id AND COALESCE(is_ke5z_gl_master_member, 0) = 0)),
           (@run_id, @wf, 'blocking_error_count', @blocking), (@run_id, @wf, 'info_limitation_count', @lim);
    DECLARE @rows_in int = (SELECT CAST(SUM(value) AS int) FROM ctl.step_metric WHERE run_id = @run_id AND workflow_code = @wf AND metric IN ('fbl3n_input_row_count','ke5z_input_row_count'));
    DECLARE @rows_out int = (SELECT CAST(value AS int) FROM ctl.step_metric WHERE run_id = @run_id AND workflow_code = @wf AND metric = 'total_aggregated_records');
    DECLARE @msg nvarchar(1000) = CASE WHEN @blocking > 0 THEN CONCAT(N'WF-0.1 FAIL: ', @blocking, N' blocking finding(s); WF-0.2 must not proceed.') ELSE N'WF-0.1 PASS: aggregated source ready for WF-0.2.' END;
    EXEC mis.usp_run_end_step @run_id = @run_id, @workflow_code = @wf, @status = @status, @proceed = @proceed_bit, @blocking_count = @blocking, @info_count = @info, @rows_in = @rows_in, @rows_out = @rows_out, @message = @msg;
    COMMIT;
    IF @emit = 1
        SELECT @status AS status, CAST(CASE WHEN @blocking = 0 THEN 1 ELSE 0 END AS bit) AS proceed, @blocking AS blocking_count, @info AS info_count, @rows_in AS rows_in, @rows_out AS rows_out, @msg AS message;
END;
GO
-- =====================================================================================================================================
-- RUN: the one call n8n makes. Technical errors mark the step/run FAILED_TECHNICAL and are re-raised; business outcomes are returned.
-- =====================================================================================================================================
CREATE OR ALTER PROCEDURE mis.usp_wf01_run @run_id nvarchar(40), @n8n_execution_id nvarchar(60) = NULL
AS
BEGIN
    SET NOCOUNT ON;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) THROW 50001, N'Unknown run_id', 1;
    -- the calling n8n execution id (lineage); blank / 'undefined' (an unsaved manual execution) is stored as NULL, never invented
    SET @n8n_execution_id = NULLIF(NULLIF(LTRIM(RTRIM(@n8n_execution_id)), N''), N'undefined');
    BEGIN TRY
        EXEC mis.usp_run_begin_step @run_id = @run_id, @workflow_code = 'WF-0.1', @n8n_execution_id = @n8n_execution_id;
        EXEC mis.usp_wf01_load_fbl3n @run_id = @run_id, @emit = 0;
        EXEC mis.usp_wf01_load_ke5z @run_id = @run_id, @emit = 0;
        EXEC mis.usp_wf01_validate @run_id = @run_id, @emit = 0;
        EXEC mis.usp_wf01_aggregate @run_id = @run_id, @emit = 0;
        EXEC mis.usp_wf01_select_source @run_id = @run_id, @emit = 0;
        EXEC mis.usp_wf01_finish @run_id = @run_id, @emit = 1;
    END TRY
    BEGIN CATCH
        DECLARE @err nvarchar(1000) = LEFT(CONCAT(N'WF-0.1 technical failure: ', ERROR_NUMBER(), N' ', ERROR_MESSAGE()), 1000);
        IF XACT_STATE() <> 0 ROLLBACK;
        IF EXISTS (SELECT 1 FROM run.run_step WHERE run_id = @run_id AND workflow_code = 'WF-0.1' AND status = 'RUNNING')
            EXEC mis.usp_run_end_step @run_id = @run_id, @workflow_code = 'WF-0.1', @status = 'FAIL', @proceed = 0, @blocking_count = NULL, @info_count = NULL, @message = @err, @technical_failure = 1;
        THROW;
    END CATCH
END;
