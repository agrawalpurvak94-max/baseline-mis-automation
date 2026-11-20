-- R__03: run lineage procedures (docs/design/03 section 4, "run" rows). Errors are RAISED (THROW) for contract violations; business outcomes are result sets.
CREATE OR ALTER PROCEDURE mis.usp_run_create
    @company_code nvarchar(10),
    @mode varchar(24) = 'TEST',
    @trigger_type varchar(20) = 'MANUAL',
    @period_label nvarchar(40) = NULL,
    @fy_start date = NULL,
    @period_end date = NULL,
    @ke5z_period_from int = NULL,
    @ke5z_period_to int = NULL,
    @parent_run_id nvarchar(40) = NULL,
    @n8n_execution_id nvarchar(60) = NULL,
    @run_id_out nvarchar(40) = NULL OUTPUT,
    @emit bit = 1
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @mode NOT IN ('PRODUCTION','PARALLEL_VALIDATION','TEST') THROW 50003, N'mode must be PRODUCTION, PARALLEL_VALIDATION or TEST', 1;
    IF (@fy_start IS NULL AND @period_end IS NOT NULL) OR (@fy_start IS NOT NULL AND @period_end IS NULL) THROW 50004, N'fy_start and period_end must be supplied together', 1;
    DECLARE @now datetime2(0) = SYSUTCDATETIME();
    -- ID format MED-MIS-YYYYMMDD-HHMMSS-<rand6> (compatible with the Google-era BR-60 format); minted here, in SQL (DD-4)
    DECLARE @run_id nvarchar(40) = N'MED-MIS-' + FORMAT(@now, 'yyyyMMdd') + N'-' + FORMAT(@now, 'HHmmss') + N'-' + LOWER(LEFT(REPLACE(CONVERT(varchar(36), NEWID()), '-', ''), 6));
    BEGIN TRAN;
    INSERT run.run (run_id, company_code, mode, trigger_type, state, period_label, fy_start, period_end, ke5z_period_from, ke5z_period_to, parent_run_id, n8n_execution_id)
    VALUES (@run_id, @company_code, @mode, @trigger_type, 'CREATED', @period_label, @fy_start, @period_end,
            CASE WHEN @fy_start IS NULL THEN NULL ELSE COALESCE(@ke5z_period_from, 1) END,
            CASE WHEN @fy_start IS NULL THEN NULL ELSE COALESCE(@ke5z_period_to, 1) END, @parent_run_id, @n8n_execution_id);
    INSERT run.run_version_pin (run_id, ref_type, version_id)
    SELECT @run_id, ref_type, version_id FROM ref.ref_version WHERE is_active = 1;
    INSERT run.run_event (run_id, event_type, detail) VALUES (@run_id, 'RUN_CREATED', CONCAT(N'mode=', @mode, N'; trigger=', @trigger_type));
    COMMIT;
    SET @run_id_out = @run_id;
    IF @emit = 1 SELECT @run_id AS run_id, CAST('CREATED' AS varchar(24)) AS state;
END;
GO
CREATE OR ALTER PROCEDURE mis.usp_run_register_file
    @run_id nvarchar(40), @logical_name varchar(30), @file_name nvarchar(260), @sha256 char(64), @bytes bigint,
    @rows_in_file int = NULL, @storage_zone varchar(30) = NULL
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) THROW 50001, N'Unknown run_id', 1;
    -- idempotent for a retry of the SAME file (same name, sha-256 and row count); a different file for the same slot is refused (inputs are immutable)
    IF EXISTS (SELECT 1 FROM run.run_input_file WHERE run_id = @run_id AND logical_name = @logical_name AND file_name = @file_name AND sha256 = LOWER(@sha256)
               AND ((rows_in_file IS NULL AND @rows_in_file IS NULL) OR rows_in_file = @rows_in_file))
    BEGIN
        SELECT CAST(1 AS bit) AS already_registered, @logical_name AS logical_name, @rows_in_file AS rows_in_file;
        RETURN;
    END
    IF EXISTS (SELECT 1 FROM run.run_input_file WHERE run_id = @run_id AND logical_name = @logical_name) THROW 50020, N'Input file already registered for this run (inputs are immutable once registered)', 1;
    INSERT run.run_input_file (run_id, logical_name, file_name, sha256, bytes, rows_in_file, storage_zone)
    VALUES (@run_id, @logical_name, @file_name, LOWER(@sha256), @bytes, @rows_in_file, @storage_zone);
    INSERT run.run_event (run_id, event_type, detail) VALUES (@run_id, 'FILE_REGISTERED', CONCAT(@logical_name, N' rows=', COALESCE(CAST(@rows_in_file AS nvarchar(20)), N'?')));
    SELECT CAST(0 AS bit) AS already_registered, @logical_name AS logical_name, @rows_in_file AS rows_in_file;
END;
GO
-- starts (or restarts) a workflow step for a run. Refused when a DOWNSTREAM step has already completed for this run (re-run needs an authorised reset).
CREATE OR ALTER PROCEDURE mis.usp_run_begin_step
    @run_id nvarchar(40), @workflow_code varchar(12), @n8n_execution_id nvarchar(60) = NULL
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id) THROW 50001, N'Unknown run_id', 1;
    DECLARE @ord tinyint = (SELECT step_order FROM ref.workflow_step WHERE workflow_code = @workflow_code);
    IF @ord IS NULL THROW 50005, N'Unknown workflow_code', 1;
    IF EXISTS (SELECT 1 FROM run.run_step s JOIN ref.workflow_step w ON w.workflow_code = s.workflow_code
               WHERE s.run_id = @run_id AND w.step_order > @ord AND s.status IN ('PASS','FAIL'))
        THROW 50030, N'A downstream step has already completed for this run; the step cannot be re-run without an authorised reset', 1;
    BEGIN TRAN;
    DELETE FROM run.run_step WHERE run_id = @run_id AND workflow_code = @workflow_code;
    INSERT run.run_step (run_id, workflow_code, status, started_utc, n8n_execution_id) VALUES (@run_id, @workflow_code, 'RUNNING', SYSUTCDATETIME(), @n8n_execution_id);
    UPDATE run.run SET state = 'IN_PROGRESS' WHERE run_id = @run_id AND state IN ('CREATED','IN_PROGRESS','FAILED_BUSINESS','FAILED_TECHNICAL');
    INSERT run.run_event (run_id, event_type, detail) VALUES (@run_id, 'STEP_STARTED', @workflow_code);
    COMMIT;
END;
GO
-- begins the step only if it is not already RUNNING (sub-steps of one workflow call this)
CREATE OR ALTER PROCEDURE mis.usp_run_ensure_step
    @run_id nvarchar(40), @workflow_code varchar(12)
AS
BEGIN
    SET NOCOUNT ON;
    IF EXISTS (SELECT 1 FROM run.run_step WHERE run_id = @run_id AND workflow_code = @workflow_code AND status = 'RUNNING') RETURN;
    EXEC mis.usp_run_begin_step @run_id = @run_id, @workflow_code = @workflow_code;
END;
GO
CREATE OR ALTER PROCEDURE mis.usp_run_end_step
    @run_id nvarchar(40), @workflow_code varchar(12), @status varchar(12), @proceed bit, @blocking_count int, @info_count int,
    @rows_in int = NULL, @rows_out int = NULL, @message nvarchar(1000) = NULL, @technical_failure bit = 0
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @status NOT IN ('PASS','FAIL') THROW 50006, N'status must be PASS or FAIL', 1;
    IF NOT EXISTS (SELECT 1 FROM run.run_step WHERE run_id = @run_id AND workflow_code = @workflow_code AND status = 'RUNNING') THROW 50031, N'Step is not RUNNING for this run', 1;
    BEGIN TRAN;
    UPDATE run.run_step SET status = @status, proceed = @proceed, blocking_count = @blocking_count, info_count = @info_count, rows_in = @rows_in, rows_out = @rows_out,
           message = @message, ended_utc = SYSUTCDATETIME()
    WHERE run_id = @run_id AND workflow_code = @workflow_code;
    UPDATE run.run SET state = CASE WHEN @technical_failure = 1 THEN 'FAILED_TECHNICAL' WHEN @status = 'FAIL' THEN 'FAILED_BUSINESS' ELSE 'IN_PROGRESS' END WHERE run_id = @run_id;
    INSERT run.run_event (run_id, event_type, detail) VALUES (@run_id, 'STEP_FINISHED', CONCAT(@workflow_code, N' ', @status));
    COMMIT;
END;
