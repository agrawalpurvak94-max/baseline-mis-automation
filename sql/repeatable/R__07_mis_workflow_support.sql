-- R__07: support procedures for the visible MIS-WF-0.1 / MIS-WF-0.2 n8n workflows (one SQL procedure per visible stage; these three decide only
-- workflow CONTROL - whether a stage must run, how a failure is recorded, whether a publication exists - never a business outcome).

-- What a workflow must do for this run: RUN (not yet completed, or an earlier attempt was interrupted while RUNNING), ALREADY_COMPLETED (a duplicate
-- submission of the same files: the recorded result is returned, nothing is reprocessed) or BLOCKED (its upstream step has not released the run).
-- The result row has the stage-result shape (status, proceed, blocking_count, info_count, rows_in, rows_out, message) so n8n can return it unchanged.
CREATE OR ALTER PROCEDURE mis.usp_wf_step_plan @run_id nvarchar(40), @workflow_code varchar(12)
AS
BEGIN
    SET NOCOUNT ON;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) THROW 50001, N'Unknown run_id', 1;
    IF @workflow_code NOT IN ('WF-0.1','WF-0.2') THROW 50005, N'workflow_code must be WF-0.1 or WF-0.2', 1;
    DECLARE @up varchar(12) = CASE @workflow_code WHEN 'WF-0.2' THEN 'WF-0.1' END;
    DECLARE @up_status varchar(12), @up_proceed bit;
    SELECT @up_status = status, @up_proceed = proceed FROM run.run_step WHERE run_id = @run_id AND workflow_code = @up;
    DECLARE @s TABLE (status varchar(12), proceed bit, blocking_count int, info_count int, rows_in int, rows_out int, message nvarchar(1000));
    INSERT @s SELECT status, proceed, blocking_count, info_count, rows_in, rows_out, message FROM run.run_step WHERE run_id = @run_id AND workflow_code = @workflow_code;
    DECLARE @action varchar(20) =
        CASE WHEN EXISTS (SELECT 1 FROM @s WHERE status IN ('PASS','FAIL')) THEN 'ALREADY_COMPLETED'
             WHEN @up IS NOT NULL AND NOT (@up_status = 'PASS' AND @up_proceed = 1) THEN 'BLOCKED'
             ELSE 'RUN' END;
    INSERT run.run_event (run_id, event_type, detail) VALUES (@run_id, 'STEP_PLANNED', CONCAT(@workflow_code, N' ', @action));
    SELECT @run_id AS run_id, @workflow_code AS workflow_code, @action AS action,
           CASE @action WHEN 'RUN' THEN NULL WHEN 'BLOCKED' THEN 'FAIL' ELSE s.status END AS status,
           CASE @action WHEN 'ALREADY_COMPLETED' THEN s.proceed ELSE CAST(0 AS bit) END AS proceed,
           CASE @action WHEN 'ALREADY_COMPLETED' THEN s.blocking_count WHEN 'BLOCKED' THEN 1 END AS blocking_count,
           CASE @action WHEN 'ALREADY_COMPLETED' THEN s.info_count END AS info_count,
           CASE @action WHEN 'ALREADY_COMPLETED' THEN s.rows_in END AS rows_in,
           CASE @action WHEN 'ALREADY_COMPLETED' THEN s.rows_out END AS rows_out,
           CASE @action WHEN 'RUN' THEN CONCAT(@workflow_code, N' will run')
                        WHEN 'BLOCKED' THEN CONCAT(@workflow_code, N' blocked: ', @up, N' has not released this run (status ', ISNULL(@up_status, N'not run'), N')')
                        ELSE CONCAT(N'Duplicate submission: ', @workflow_code, N' already completed for this run - recorded result returned, nothing reprocessed. ', s.message) END AS message,
           @up_status AS upstream_status, @up_proceed AS upstream_proceed
    FROM (SELECT 1 AS one) o LEFT JOIN @s s ON 1 = 1;
END;
GO
-- Records a failure raised by an n8n node (HTTP / builder / SQL error output). A RUNNING step is closed as a TECHNICAL failure (the run becomes
-- FAILED_TECHNICAL, so a resubmission opens a fresh run); a failure before the step began (file read / intake / staging) only records an event, and the
-- same submission can be retried (staging is idempotent). Always returns the recorded row; n8n then stops with an error - never a success.
CREATE OR ALTER PROCEDURE mis.usp_wf_record_failure
    @run_id nvarchar(40), @workflow_code varchar(12), @failed_node nvarchar(120), @message nvarchar(2000) = NULL, @n8n_execution_id nvarchar(60) = NULL
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) THROW 50001, N'Unknown run_id', 1;
    DECLARE @msg nvarchar(1000) = LEFT(CONCAT(@workflow_code, N' failed at node "', @failed_node, N'": ', ISNULL(NULLIF(@message, N''), N'(no message)')), 1000);
    DECLARE @was_running bit = CASE WHEN EXISTS (SELECT 1 FROM run.run_step WHERE run_id = @run_id AND workflow_code = @workflow_code AND status = 'RUNNING') THEN 1 ELSE 0 END;
    IF @was_running = 1
        EXEC mis.usp_run_end_step @run_id = @run_id, @workflow_code = @workflow_code, @status = 'FAIL', @proceed = 0, @blocking_count = NULL, @info_count = NULL,
             @message = @msg, @technical_failure = 1;
    INSERT run.run_event (run_id, event_type, detail)
    VALUES (@run_id, CASE WHEN @was_running = 1 THEN 'STEP_TECHNICAL_FAILURE' ELSE 'WORKFLOW_INPUT_FAILURE' END,
            LEFT(CONCAT(N'[n8n execution ', ISNULL(NULLIF(NULLIF(@n8n_execution_id, N''), N'undefined'), N'-'), N'] ', @msg), 1000));
    SELECT @run_id AS run_id, @workflow_code AS workflow_code, 'FAIL' AS status, CAST(0 AS bit) AS proceed, @was_running AS step_closed_as_technical_failure,
           (SELECT state FROM run.run WHERE run_id = @run_id) AS run_state, @msg AS message;
END;
GO
-- The latest publication record of the run's RAW TB workbook (a duplicate submission returns it instead of building again).
CREATE OR ALTER PROCEDURE mis.usp_out_latest_build @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) THROW 50001, N'Unknown run_id', 1;
    SELECT @run_id AS run_id,
           CAST(CASE WHEN b.status = 'PUBLISHED' THEN 1 ELSE 0 END AS bit) AS published,
           b.build_id, b.status, b.output_file_name, b.builder_sha256, b.file_service_sha256, b.bytes
    FROM (SELECT 1 AS one) o
    LEFT JOIN (SELECT TOP 1 * FROM out.workbook_build WHERE run_id = @run_id AND workflow_code = 'WF-0.2' ORDER BY CASE WHEN status = 'PUBLISHED' THEN 0 ELSE 1 END, build_id DESC) b ON 1 = 1;
END;
GO
