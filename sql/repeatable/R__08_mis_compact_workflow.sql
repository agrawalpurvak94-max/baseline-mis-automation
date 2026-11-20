-- R__08: stage-level procedures for the COMPACT MIS-WF-0.1 / MIS-WF-0.2 workflows (DL-034). Each one groups a cohesive set of the proven procedures behind one
-- call with one result contract; none re-implements a business rule (they call the R__03..R__07 procedures, which carry the proven logic).
--   mis.usp_wf01_open_submission   request validation + input presence + open/reuse run + plan WF-0.1          (replaced 2 IFs, 1 Stop, 2 SQL calls, 2 result nodes)
--   mis.usp_stage_input_file       identity check vs the submission + register + stage every batch + count check (replaced 6 nodes and 1 call per batch)
--   mis.usp_wf01_finish_result     close WF-0.1 + the common WF-0.1 result row                                    (replaced the gate IF and 3 result nodes)
--   mis.usp_wf02_open              WF-0.1 release check + plan WF-0.2 + publication state -> route               (replaced 2 IFs, 1 SQL call, 2 result nodes)
--   mis.usp_wf02_release_and_payload  release (if still running) + the builder payload + the builder's expectation
--   mis.usp_wf02_record_publication   verify the upload against the built file, record PUBLISHED / FAILED; RAISES on FAILED (never a quiet non-publication)
-- Result contract of the WF-0.1 procedures: workflow, action, run_id, reused, period, data_classification, mode, status, proceed, blocking_count, info_count,
-- rows_in, rows_out, message, rawtb_file, rawtb_sha256 (+ intake_kind, logical_name, file_name for the RUN rows of the open call).
-- Result contract of the WF-0.2 procedures: workflow, route, action, run_id, status, proceed, data_rows, pl_rows, recon_pass, recon_fail, published, build_id,
-- output_file_name, output_sha256, message (+ rawtb_file for the RUN route).

-- WF-0.2 summary of a run (used by every WF-0.2 result row)
CREATE OR ALTER FUNCTION mis.fn_wf02_summary(@run_id nvarchar(40))
RETURNS TABLE
AS RETURN
SELECT s.status, s.proceed,
       (SELECT COUNT(*) FROM calc.raw_tb_enriched e WHERE e.run_id = @run_id) AS data_rows,
       (SELECT COUNT(*) FROM calc.raw_tb_enriched e WHERE e.run_id = @run_id AND e.nature = 'PL') AS pl_rows,
       (SELECT COUNT(*) FROM calc.raw_tb_enriched e WHERE e.run_id = @run_id AND e.nature = 'PL' AND e.recon_status = 'PASS') AS recon_pass,
       (SELECT COUNT(*) FROM calc.raw_tb_enriched e WHERE e.run_id = @run_id AND e.nature = 'PL' AND e.recon_status = 'FAIL') AS recon_fail,
       CAST(CASE WHEN b.build_id IS NOT NULL THEN 1 ELSE 0 END AS bit) AS published, b.build_id, b.output_file_name, b.file_service_sha256 AS output_sha256
FROM (SELECT 1 AS one) o
LEFT JOIN run.run_step s ON s.run_id = @run_id AND s.workflow_code = 'WF-0.2'
LEFT JOIN (SELECT TOP 1 build_id, output_file_name, file_service_sha256 FROM out.workbook_build WHERE run_id = @run_id AND workflow_code = 'WF-0.2' AND status = 'PUBLISHED'
           ORDER BY build_id DESC) b ON 1 = 1;
GO
CREATE OR ALTER PROCEDURE mis.usp_wf01_open_submission
    @period_code nvarchar(20), @mode nvarchar(30), @data_classification nvarchar(20), @inputs_json nvarchar(max),
    @submission_label nvarchar(40) = N'', @n8n_execution_id nvarchar(60) = NULL
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    -- @inputs_json = the File Service metadata of the three files: [{"logical_name":"FBL3N","file_name":..,"http_status":200,"sha256":..,"size":..}, ...]
    IF ISJSON(@inputs_json) = 0 THROW 50100, N'inputs_json is not valid JSON', 1;
    DECLARE @in TABLE (logical_name varchar(30), file_name nvarchar(260), http_status int, sha256 varchar(100), size bigint);
    INSERT @in SELECT logical_name, file_name, http_status, LOWER(sha256), size
    FROM OPENJSON(@inputs_json) WITH (logical_name varchar(30), file_name nvarchar(260), http_status int, sha256 varchar(100), size bigint);
    DECLARE @reject nvarchar(1000) = NULL, @action varchar(30) = NULL;
    IF NOT EXISTS (SELECT 1 FROM mis.fn_period_window(@period_code))
        SELECT @action = 'REQUEST_INVALID', @reject = CONCAT(N'Invalid run request: the declared reporting period must be YYYY-MM with a month 01-12 (received ''', @period_code, N'''). No run was opened.');
    ELSE IF @mode NOT IN (N'TEST', N'PARALLEL_VALIDATION', N'PRODUCTION') OR @data_classification NOT IN (N'SYNTHETIC', N'REAL_DEV')
        SELECT @action = 'REQUEST_INVALID', @reject = CONCAT(N'Invalid run request: mode must be TEST|PARALLEL_VALIDATION|PRODUCTION and data_classification SYNTHETIC|REAL_DEV (received ''',
                                                             @mode, N''', ''', @data_classification, N'''). No run was opened.');
    ELSE IF (SELECT COUNT(DISTINCT logical_name) FROM @in WHERE logical_name IN ('FBL3N','KE5Z','RAW_TB')) <> 3
        SELECT @action = 'REQUEST_INVALID', @reject = N'Invalid run request: the metadata of exactly the three inputs FBL3N, KE5Z and RAW_TB is required. No run was opened.';
    ELSE IF EXISTS (SELECT 1 FROM @in WHERE http_status <> 200 OR http_status IS NULL OR sha256 IS NULL OR sha256 NOT LIKE REPLICATE('[0-9a-f]', 64))
        SELECT @action = 'INPUT_MISSING',
               @reject = CONCAT(N'Input file(s) missing from the MIS File Service Input folder for period ', @period_code, N': ',
                                (SELECT STRING_AGG(CONCAT(file_name, N' (HTTP ', ISNULL(CAST(http_status AS nvarchar(10)), N'?'), N')'), N', ')
                                        WITHIN GROUP (ORDER BY CASE logical_name WHEN 'FBL3N' THEN 1 WHEN 'KE5Z' THEN 2 ELSE 3 END)
                                 FROM @in WHERE http_status <> 200 OR http_status IS NULL OR sha256 IS NULL OR sha256 NOT LIKE REPLICATE('[0-9a-f]', 64)),
                                N'. No run was opened and nothing was staged.');
    IF @reject IS NOT NULL
    BEGIN
        SELECT 'WF-0.1' AS workflow, @action AS action, CAST(NULL AS nvarchar(40)) AS run_id, CAST(0 AS bit) AS reused, @period_code AS period,
               @data_classification AS data_classification, @mode AS mode, 'FAIL' AS status, CAST(0 AS bit) AS proceed, 1 AS blocking_count, 0 AS info_count,
               CAST(NULL AS int) AS rows_in, CAST(NULL AS int) AS rows_out, @reject AS message, CAST(NULL AS nvarchar(260)) AS rawtb_file, CAST(NULL AS char(64)) AS rawtb_sha256,
               CAST(NULL AS varchar(10)) AS intake_kind, CAST(NULL AS varchar(30)) AS logical_name, CAST(NULL AS nvarchar(260)) AS file_name;
        RETURN;
    END
    DECLARE @f1 nvarchar(260), @s1 char(64), @b1 bigint, @f2 nvarchar(260), @s2 char(64), @b2 bigint, @f3 nvarchar(260), @s3 char(64), @b3 bigint;
    SELECT @f1 = file_name, @s1 = sha256, @b1 = size FROM @in WHERE logical_name = 'FBL3N';
    SELECT @f2 = file_name, @s2 = sha256, @b2 = size FROM @in WHERE logical_name = 'KE5Z';
    SELECT @f3 = file_name, @s3 = sha256, @b3 = size FROM @in WHERE logical_name = 'RAW_TB';
    DECLARE @open TABLE (run_id nvarchar(40), reused bit, period_label nvarchar(40), fy_start varchar(10), period_end varchar(10), ke5z_period_from int, ke5z_period_to int,
                         data_classification varchar(12), mode varchar(24), state varchar(24), submission_key char(64));
    INSERT @open EXEC mis.usp_run_open_for_period @period_code = @period_code, @mode = @mode, @data_classification = @data_classification,
         @fbl3n_file = @f1, @fbl3n_sha256 = @s1, @ke5z_file = @f2, @ke5z_sha256 = @s2, @rawtb_file = @f3, @rawtb_sha256 = @s3,
         @trigger_type = 'N8N_MIS_WF0', @n8n_execution_id = @n8n_execution_id, @submission_label = @submission_label, @fbl3n_bytes = @b1, @ke5z_bytes = @b2, @rawtb_bytes = @b3;
    DECLARE @run_id nvarchar(40) = (SELECT run_id FROM @open);
    DECLARE @plan TABLE (run_id nvarchar(40), workflow_code varchar(12), action varchar(20), status varchar(12), proceed bit, blocking_count int, info_count int, rows_in int, rows_out int,
                         message nvarchar(2000), upstream_status varchar(12), upstream_proceed bit);
    INSERT @plan EXEC mis.usp_wf_step_plan @run_id = @run_id, @workflow_code = 'WF-0.1';
    SELECT 'WF-0.1' AS workflow, p.action, o.run_id, o.reused, o.period_label AS period, o.data_classification, o.mode, p.status, p.proceed, p.blocking_count, p.info_count,
           p.rows_in, p.rows_out, p.message, sf.file_name AS rawtb_file, sf.sha256 AS rawtb_sha256,
           k.intake_kind, k.logical_name, k.file_name
    FROM @open o CROSS JOIN @plan p
    JOIN run.run_submission_file sf ON sf.run_id = o.run_id AND sf.logical_name = 'RAW_TB'
    OUTER APPLY (SELECT v.intake_kind, v.logical_name, s.file_name FROM (VALUES ('fbl3n', 'FBL3N', 1), ('ke5z', 'KE5Z', 2)) v(intake_kind, logical_name, ord)
                 JOIN run.run_submission_file s ON s.run_id = o.run_id AND s.logical_name = v.logical_name
                 WHERE p.action = 'RUN') k
    ORDER BY CASE k.logical_name WHEN 'FBL3N' THEN 1 ELSE 2 END;
END;
GO
-- one input file, end to end in SQL: the builder intake result (@intake_json = the intake response: sha256, bytes, rows_in_file, batch_count, batches[]) must be the
-- file the run was opened with (name + sha-256 from run.run_submission_file); then register, stage every batch (proven usp_stage_rows_batch, idempotent) and
-- require staged rows = the file's rows. Any violation RAISES (the workflow's failure handler records it); nothing is half-reported as success.
CREATE OR ALTER PROCEDURE mis.usp_stage_input_file @run_id nvarchar(40), @logical_name varchar(30), @intake_json nvarchar(max)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) THROW 50001, N'Unknown run_id', 1;
    IF ISJSON(@intake_json) = 0 THROW 50101, N'intake_json is not valid JSON (the builder intake did not return its result)', 1;
    DECLARE @exp_name nvarchar(260), @exp_sha char(64);
    SELECT @exp_name = file_name, @exp_sha = sha256 FROM run.run_submission_file WHERE run_id = @run_id AND logical_name = @logical_name;
    IF @exp_name IS NULL THROW 50102, N'The run has no submitted file for this logical name', 1;
    DECLARE @name nvarchar(260) = JSON_VALUE(@intake_json, '$.file_name'), @sha varchar(100) = LOWER(JSON_VALUE(@intake_json, '$.sha256')),
            @bytes bigint = TRY_CAST(JSON_VALUE(@intake_json, '$.bytes') AS bigint), @rows int = TRY_CAST(JSON_VALUE(@intake_json, '$.rows_in_file') AS int),
            @nb int = TRY_CAST(JSON_VALUE(@intake_json, '$.batch_count') AS int);
    IF @name IS NULL OR @name <> @exp_name OR @sha IS NULL OR @sha <> @exp_sha
    BEGIN
        DECLARE @m1 nvarchar(1000) = CONCAT(N'Input identity check failed for ', @logical_name, N': the builder read ', ISNULL(@name, N'?'), N' sha256 ', ISNULL(@sha, N'?'),
                                            N' but the run was opened with ', @exp_name, N' sha256 ', @exp_sha, N' (file replaced after submission?)');
        THROW 50103, @m1, 1;
    END
    IF ISNULL(@rows, 0) < 1 OR ISNULL(@nb, 0) < 1 THROW 50104, N'The input file has no rows / no staging batches', 1;
    DECLARE @reg TABLE (already_registered bit, logical_name varchar(30), rows_in_file int);
    INSERT @reg EXEC mis.usp_run_register_file @run_id = @run_id, @logical_name = @logical_name, @file_name = @name, @sha256 = @sha, @bytes = @bytes, @rows_in_file = @rows,
         @storage_zone = 'MIS_FILE_SERVICE_INPUT';
    CREATE TABLE #b (batch_no int PRIMARY KEY, rows_json nvarchar(max));
    INSERT #b SELECT batch_no, rows_json FROM OPENJSON(@intake_json, '$.batches') WITH (batch_no int, rows_json nvarchar(max));
    IF (SELECT COUNT(*) FROM #b) <> @nb THROW 50105, N'The number of staging batches differs from the intake batch_count', 1;
    DECLARE @st TABLE (run_id nvarchar(40), source_code varchar(8), batch_no int, rows_in_batch int, rows_inserted int, rows_already_present int, staged_total int);
    DECLARE @n int, @j nvarchar(max);
    DECLARE c CURSOR LOCAL FAST_FORWARD FOR SELECT batch_no, rows_json FROM #b ORDER BY batch_no;
    OPEN c; FETCH NEXT FROM c INTO @n, @j;
    WHILE @@FETCH_STATUS = 0
    BEGIN
        INSERT @st EXEC mis.usp_stage_rows_batch @run_id = @run_id, @source_code = @logical_name, @batch_no = @n, @rows_json = @j;
        FETCH NEXT FROM c INTO @n, @j;
    END
    CLOSE c; DEALLOCATE c;
    DECLARE @staged int = (SELECT COUNT(*) FROM stg.sap_export_row WHERE run_id = @run_id AND source_code = @logical_name);
    IF @staged <> @rows
    BEGIN
        DECLARE @m2 nvarchar(400) = CONCAT(N'Staging incomplete for ', @logical_name, N': ', @staged, N' rows staged, the file has ', @rows);
        THROW 50106, @m2, 1;
    END
    INSERT run.run_event (run_id, event_type, detail) VALUES (@run_id, 'FILE_STAGED', CONCAT(@logical_name, N' rows=', @rows, N' batches=', @nb, N' inserted=',
        (SELECT SUM(rows_inserted) FROM @st), N' already_present=', (SELECT SUM(rows_already_present) FROM @st)));
    SELECT @run_id AS run_id, @logical_name AS logical_name, @name AS file_name, @sha AS sha256, @rows AS rows_in_file, @nb AS batch_count,
           (SELECT SUM(rows_inserted) FROM @st) AS rows_inserted, (SELECT SUM(rows_already_present) FROM @st) AS rows_already_present, @staged AS staged_total,
           (SELECT already_registered FROM @reg) AS already_registered;
END;
GO
-- Guard of the first WF-0.1 stage (same SQL batch as begin_step). The two SAP files travel through the workflow as parallel items; if ONE of them failed (read,
-- intake, identity, staging) the other one continues - this guard then RAISES before WF-0.1 is started, so no half-input run is ever processed and the SAME
-- submission can simply be retried (staging is idempotent). The raise reaches the failure handler: an input failure event, run state unchanged.
CREATE OR ALTER PROCEDURE mis.usp_wf01_assert_inputs_staged @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) THROW 50001, N'Unknown run_id', 1;
    DECLARE @bad nvarchar(400) = (SELECT STRING_AGG(CONCAT(v.logical_name, N' (', CASE WHEN f.run_id IS NULL THEN N'not registered' ELSE CONCAT(N'staged ', st.n, N' of ', f.rows_in_file, N' rows') END, N')'), N', ')
                                  FROM (VALUES ('FBL3N'), ('KE5Z')) v(logical_name)
                                  LEFT JOIN run.run_input_file f ON f.run_id = @run_id AND f.logical_name = v.logical_name
                                  OUTER APPLY (SELECT COUNT(*) AS n FROM stg.sap_export_row s WHERE s.run_id = @run_id AND s.source_code = v.logical_name) st
                                  WHERE f.run_id IS NULL OR f.rows_in_file IS NULL OR f.rows_in_file <> st.n);
    IF @bad IS NOT NULL
    BEGIN
        DECLARE @m nvarchar(600) = CONCAT(N'WF-0.1 not started: the SAP inputs are not completely staged - ', @bad, N'. Nothing was processed; the same submission can be retried.');
        THROW 50107, @m, 1;
    END
END;
GO
CREATE OR ALTER PROCEDURE mis.usp_wf01_finish_result @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) THROW 50001, N'Unknown run_id', 1;
    EXEC mis.usp_wf01_finish @run_id = @run_id, @emit = 0;
    SELECT 'WF-0.1' AS workflow, 'PROCESSED' AS action, r.run_id, CAST(0 AS bit) AS reused, r.period_label AS period, r.data_classification, r.mode,
           s.status, s.proceed, s.blocking_count, s.info_count, s.rows_in, s.rows_out, s.message, sf.file_name AS rawtb_file, sf.sha256 AS rawtb_sha256,
           CAST(NULL AS varchar(10)) AS intake_kind, CAST(NULL AS varchar(30)) AS logical_name, CAST(NULL AS nvarchar(260)) AS file_name
    FROM run.run r JOIN run.run_step s ON s.run_id = r.run_id AND s.workflow_code = 'WF-0.1'
    LEFT JOIN run.run_submission_file sf ON sf.run_id = r.run_id AND sf.logical_name = 'RAW_TB'
    WHERE r.run_id = @run_id;
END;
GO
-- route: RUN (process WF-0.2), PUBLISH (WF-0.2 completed earlier, its workbook not yet published), DONE (blocked, or already published - the recorded result)
CREATE OR ALTER PROCEDURE mis.usp_wf02_open @run_id nvarchar(40) = NULL, @wf01_message nvarchar(2000) = NULL
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    SET @run_id = NULLIF(LTRIM(RTRIM(@run_id)), N'');
    IF @run_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) THROW 50001, N'Unknown run_id', 1;   -- NULL = WF-0.1 produced no run (BLOCKED below); a given but unknown id is a contract violation
    DECLARE @up_status varchar(12), @up_proceed bit;
    SELECT @up_status = status, @up_proceed = proceed FROM run.run_step WHERE run_id = @run_id AND workflow_code = 'WF-0.1';
    IF @run_id IS NULL OR NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) OR NOT (@up_status = 'PASS' AND @up_proceed = 1)
    BEGIN
        IF @run_id IS NOT NULL AND EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id)
            INSERT run.run_event (run_id, event_type, detail) VALUES (@run_id, 'STEP_PLANNED', N'WF-0.2 BLOCKED');
        SELECT 'WF-0.2' AS workflow, 'DONE' AS route, 'BLOCKED' AS action, @run_id AS run_id, 'FAIL' AS status, CAST(0 AS bit) AS proceed,
               CAST(NULL AS int) AS data_rows, CAST(NULL AS int) AS pl_rows, CAST(NULL AS int) AS recon_pass, CAST(NULL AS int) AS recon_fail,
               CAST(0 AS bit) AS published, CAST(NULL AS int) AS build_id, CAST(NULL AS nvarchar(260)) AS output_file_name, CAST(NULL AS char(64)) AS output_sha256,
               LEFT(CONCAT(N'WF-0.2 not run: WF-0.1 did not release the run (WF-0.1 ', ISNULL(@up_status, N'not completed'), N'). WF-0.1: ', ISNULL(@wf01_message, N'-')), 2000) AS message,
               CAST(NULL AS nvarchar(260)) AS rawtb_file;
        RETURN;
    END
    DECLARE @plan TABLE (run_id nvarchar(40), workflow_code varchar(12), action varchar(20), status varchar(12), proceed bit, blocking_count int, info_count int, rows_in int, rows_out int,
                         message nvarchar(2000), upstream_status varchar(12), upstream_proceed bit);
    INSERT @plan EXEC mis.usp_wf_step_plan @run_id = @run_id, @workflow_code = 'WF-0.2';
    DECLARE @a varchar(20) = (SELECT action FROM @plan);
    SELECT 'WF-0.2' AS workflow,
           CASE WHEN @a = 'RUN' THEN 'RUN' WHEN w.published = 1 THEN 'DONE' ELSE 'PUBLISH' END AS route,
           CASE WHEN @a = 'RUN' THEN 'RUN' WHEN w.published = 1 THEN 'ALREADY_PUBLISHED' ELSE 'PUBLISH_FOR_COMPLETED_RUN' END AS action,
           @run_id AS run_id, w.status, w.proceed, w.data_rows, w.pl_rows, w.recon_pass, w.recon_fail, w.published, w.build_id, w.output_file_name, w.output_sha256,
           CASE WHEN @a = 'RUN' THEN N'WF-0.2 will run'
                WHEN w.published = 1 THEN CONCAT(N'Duplicate submission: WF-0.2 already completed and its workbook ', w.output_file_name, N' is already published (build ', w.build_id,
                                                 N'). Nothing rebuilt or overwritten.')
                ELSE N'WF-0.2 already completed for this run; its workbook is built and published now' END AS message,
           sf.file_name AS rawtb_file
    FROM mis.fn_wf02_summary(@run_id) w
    LEFT JOIN run.run_submission_file sf ON sf.run_id = @run_id AND sf.logical_name = 'RAW_TB';
END;
GO
CREATE OR ALTER PROCEDURE mis.usp_wf02_release_and_payload @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) THROW 50001, N'Unknown run_id', 1;
    IF EXISTS (SELECT 1 FROM run.run_step WHERE run_id = @run_id AND workflow_code = 'WF-0.2' AND status = 'RUNNING')
        EXEC mis.usp_wf02_release @run_id = @run_id, @emit = 0;
    DECLARE @p TABLE (run_id nvarchar(40), payload nvarchar(max), data_rows int, aggregated_rows int, finding_rows int, pl_rows int, recon_pass int, recon_fail int,
                      proceed bit, tolerance_inr decimal(19,6), output_file_name nvarchar(260));
    INSERT @p EXEC mis.usp_wf02_output_payload @run_id = @run_id;
    -- the builder must reproduce exactly these counts (X-Expected of POST /build)
    SELECT p.*, (SELECT p.data_rows, p.aggregated_rows, p.finding_rows, p.pl_rows, p.recon_pass, p.recon_fail, CAST(p.proceed AS bit) AS proceed, p.run_id,
                        CAST(p.tolerance_inr AS float) AS tolerance_inr FOR JSON PATH, WITHOUT_ARRAY_WRAPPER) AS expected_json
    FROM @p p;
END;
GO
CREATE OR ALTER PROCEDURE mis.usp_wf02_record_publication
    @run_id nvarchar(40), @output_file_name nvarchar(260), @builder_sha256 varchar(100) = NULL, @builder_bytes bigint = NULL, @builder_validation_passed bit = 0,
    @upload_http_status int = NULL, @upload_sha256 varchar(100) = NULL, @upload_bytes bigint = NULL, @detail nvarchar(2000) = NULL, @n8n_execution_id nvarchar(60) = NULL,
    @open_action varchar(30) = NULL, @builder_file_name nvarchar(260) = NULL
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    -- verified = created (201) under SQL's deterministic name, the name the builder produced is that name, and the File Service read-back (sha-256 + size of
    -- the stored file) equals the built file
    DECLARE @verified bit = CASE WHEN @upload_http_status = 201 AND LOWER(@upload_sha256) = LOWER(@builder_sha256) AND @upload_bytes = @builder_bytes
                                      AND @builder_file_name = @output_file_name THEN 1 ELSE 0 END;
    DECLARE @r TABLE (build_id int, status varchar(12), published bit, output_file_name nvarchar(260));
    INSERT @r EXEC mis.usp_out_record_build @run_id = @run_id, @output_file_name = @output_file_name, @builder_sha256 = @builder_sha256, @file_service_sha256 = @upload_sha256,
         @bytes = @upload_bytes, @builder_validation_passed = @builder_validation_passed, @upload_verified = @verified,
         @detail = @detail, @n8n_execution_id = @n8n_execution_id;
    IF (SELECT published FROM @r) = 0
    BEGIN
        DECLARE @m nvarchar(1000) = CONCAT(N'Workbook NOT published (build record ', (SELECT build_id FROM @r), N' = FAILED): ', @output_file_name, N'; builder validation ',
                                           CASE WHEN @builder_validation_passed = 1 THEN N'passed' ELSE N'NOT passed' END, N'; upload HTTP ', ISNULL(CAST(@upload_http_status AS nvarchar(10)), N'?'),
                                           CASE WHEN @upload_http_status = 409 THEN N' (name already exists - never overwritten)' ELSE N'' END,
                                           N'; read-back sha256/size ', CASE WHEN @verified = 1 THEN N'match' ELSE N'do not match the built file' END);
        THROW 50110, @m, 1;
    END
    SELECT 'WF-0.2' AS workflow, 'DONE' AS route, CASE WHEN @open_action = 'RUN' THEN 'PROCESSED' ELSE 'PUBLISHED_FOR_COMPLETED_RUN' END AS action,
           @run_id AS run_id, w.status, w.proceed, w.data_rows, w.pl_rows, w.recon_pass, w.recon_fail, w.published, w.build_id, w.output_file_name, w.output_sha256,
           CONCAT(CASE WHEN w.proceed = 1 THEN N'WF-0.2 PASS: RAW TB released; ' ELSE N'WF-0.2 FAIL: RAW TB NOT released (see WF0 Validation); ' END,
                  N'workbook ', w.output_file_name, N' published and verified (build ', w.build_id, N').') AS message,
           CAST(NULL AS nvarchar(260)) AS rawtb_file
    FROM mis.fn_wf02_summary(@run_id) w;
END;
GO
