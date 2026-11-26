-- R__25 (2026-11-20): Finance-controlled supersession (soft deletion) of a MIS run. Tables: V0027 (append-only).
-- Error numbers 50980-50989 are reserved for this file. Nothing here updates or deletes a stored row: a decision is only ever ADDED.
-- A run's own rows (run.*, calc.*, out.*, stg.*) and the n8n executions behind it are never touched.

-- Record that a submission is no longer the report of record. @run_ids is a JSON array of {"run_id": "...", "role": "..."} listing every
-- SQL run the submission produced (WF-6 master, WF-4 pre-run, WF-1..WF-5, WF-0). Everything is checked first; a failed check writes nothing.
CREATE OR ALTER PROCEDURE mis.usp_run_supersede
    @job_id           char(32),
    @reporting_period char(7),
    @action           varchar(12),
    @reason           nvarchar(1000),
    @actor            nvarchar(128),
    @identity_basis   nvarchar(80),
    @job_state        varchar(20),
    @mode             varchar(10)   = NULL,
    @master_run_id    nvarchar(40)  = NULL,
    @output_file      nvarchar(260) = NULL,
    @output_sha256    char(64)      = NULL,
    @n8n_check        nvarchar(300) = NULL,
    @run_ids          nvarchar(max) = N'[]',
    @force            bit           = 0,
    @force_note       nvarchar(400) = NULL
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @job_id IS NULL OR @job_id LIKE '%[^0-9a-f]%' OR LEN(@job_id) <> 32
        THROW 50980, N'mis.usp_run_supersede: @job_id must be the 32-character submission id.', 1;
    IF @reporting_period IS NULL OR @reporting_period NOT LIKE '[0-9][0-9][0-9][0-9]-[0-1][0-9]'
        THROW 50980, N'mis.usp_run_supersede: @reporting_period must be YYYY-MM.', 1;
    IF @action IS NULL OR @action NOT IN ('SUPERSEDED', 'DELETED')
        THROW 50980, N'mis.usp_run_supersede: @action must be SUPERSEDED or DELETED.', 1;
    IF @reason IS NULL OR LEN(LTRIM(RTRIM(@reason))) < 5
        THROW 50981, N'mis.usp_run_supersede: a reason (at least 5 characters) is required.', 1;
    IF @actor IS NULL OR LEN(LTRIM(RTRIM(@actor))) = 0 OR @identity_basis IS NULL
        THROW 50982, N'mis.usp_run_supersede: @actor and @identity_basis are required.', 1;
    IF @job_state = 'running'
        THROW 50984, N'mis.usp_run_supersede: a run that is actively processing cannot be deleted or superseded.', 1;
    IF @job_state IS NULL OR @job_state NOT IN ('completed', 'review', 'failed', 'interrupted')
        THROW 50983, N'mis.usp_run_supersede: only a completed, review, failed or interrupted run can be superseded.', 1;
    IF ISJSON(@run_ids) <> 1
        THROW 50988, N'mis.usp_run_supersede: @run_ids is not valid JSON.', 1;
    IF EXISTS (SELECT 1 FROM ctl.run_supersession WHERE job_id = @job_id)
        THROW 50985, N'mis.usp_run_supersede: this submission has already been deleted or superseded.', 1;

    DECLARE @r TABLE (run_id nvarchar(40) NOT NULL PRIMARY KEY, role nvarchar(40) NOT NULL);
    INSERT @r (run_id, role)
    SELECT run_id, MAX(role) FROM OPENJSON(@run_ids) WITH (run_id nvarchar(40) '$.run_id', role nvarchar(40) '$.role')
    WHERE run_id IS NOT NULL AND LEN(run_id) > 0 GROUP BY run_id;
    IF @master_run_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM @r WHERE run_id = @master_run_id)
        INSERT @r (run_id, role) VALUES (@master_run_id, N'MASTER');

    -- a run id that does not exist is a typo or a different database: refuse rather than record a dangling reference
    IF EXISTS (SELECT 1 FROM @r x WHERE NOT EXISTS (SELECT 1 FROM run.run rr WHERE rr.run_id = x.run_id))
        THROW 50989, N'mis.usp_run_supersede: a listed run id is not a known run - nothing was recorded.', 1;
    -- the database's own guard against deleting a run that is still executing (the application checks too; this one cannot be bypassed) --
    -- UNLESS @force = 1: a crashed chain can leave this row stuck at RUNNING forever (it never reached mis.usp_wf6_finish), and Finance
    -- must be able to get an authoritative decision through once they have confirmed (outside this check) that nothing is really running.
    -- The live n8n-running-execution check the application performs is NEVER bypassed by @force -- only this stale SQL-row guard is.
    IF @force = 0 AND EXISTS (SELECT 1 FROM calc.wf6_result w JOIN @r x ON x.run_id = w.run_id
               WHERE w.status = 'RUNNING' AND w.started_utc >= DATEADD(minute, -30, SYSUTCDATETIME()))
        THROW 50986, N'mis.usp_run_supersede: this submission still has a WF-6 master run in progress (started in the last 30 minutes). Wait for it to finish, or force the decision through after confirming in n8n that nothing is actually running.', 1;
    IF @force = 1 AND (@force_note IS NULL OR LEN(LTRIM(RTRIM(@force_note))) < 5)
        THROW 50986, N'mis.usp_run_supersede: a forced decision requires its own note (at least 5 characters) confirming what was checked.', 1;
    IF @master_run_id IS NOT NULL AND EXISTS (SELECT 1 FROM calc.wf6_result w WHERE w.run_id = @master_run_id AND w.reporting_period <> @reporting_period)
        THROW 50987, N'mis.usp_run_supersede: the master run belongs to a different reporting period.', 1;

    BEGIN TRAN;
    INSERT ctl.run_supersession (job_id, reporting_period, action, reason, mode, job_state, master_run_id, output_file, output_sha256,
                                 actor, identity_basis, n8n_check, force_override, force_note)
    VALUES (@job_id, @reporting_period, @action, LTRIM(RTRIM(@reason)), @mode, @job_state, @master_run_id, @output_file, @output_sha256,
            LTRIM(RTRIM(@actor)), @identity_basis, @n8n_check, @force, LTRIM(RTRIM(@force_note)));
    DECLARE @sid int = SCOPE_IDENTITY();
    INSERT ctl.run_supersession_run (supersession_id, run_id, role) SELECT @sid, run_id, role FROM @r;
    COMMIT;

    -- what was recorded, with the n8n execution each run belongs to (run.run keeps it) so the audit trail names them
    SELECT supersession_id = @sid, run_id = x.run_id, role = x.role, n8n_execution_id = rr.n8n_execution_id
    FROM @r x LEFT JOIN run.run rr ON rr.run_id = x.run_id ORDER BY x.role, x.run_id;
END
GO

-- Link the replacement submission to the one it replaces (append-only; STARTED when it begins, FINISHED when it ends). Idempotent per stage.
CREATE OR ALTER PROCEDURE mis.usp_run_replacement_link
    @original_job_id           char(32),
    @replacement_job_id        char(32),
    @stage                     varchar(10),
    @replacement_state         varchar(20)  = NULL,
    @replacement_master_run_id nvarchar(40) = NULL,
    @actor                     nvarchar(128)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF @stage IS NULL OR @stage NOT IN ('STARTED', 'FINISHED')
        THROW 50980, N'mis.usp_run_replacement_link: @stage must be STARTED or FINISHED.', 1;
    DECLARE @sid int = (SELECT supersession_id FROM ctl.run_supersession WHERE job_id = @original_job_id);
    IF @sid IS NULL
        THROW 50985, N'mis.usp_run_replacement_link: the original submission has not been superseded, so nothing can replace it.', 1;
    IF @replacement_job_id IS NULL OR @replacement_job_id LIKE '%[^0-9a-f]%' OR LEN(@replacement_job_id) <> 32 OR @replacement_job_id = @original_job_id
        THROW 50980, N'mis.usp_run_replacement_link: @replacement_job_id must be a different 32-character submission id.', 1;
    IF NOT EXISTS (SELECT 1 FROM ctl.run_replacement_link WHERE supersession_id = @sid AND replacement_job_id = @replacement_job_id AND stage = @stage)
        INSERT ctl.run_replacement_link (supersession_id, replacement_job_id, stage, replacement_state, replacement_master_run_id, actor)
        VALUES (@sid, @replacement_job_id, @stage, @replacement_state, @replacement_master_run_id, @actor);
    SELECT supersession_id = @sid, replacement_job_id = @replacement_job_id, stage = @stage;
END
GO

-- Every recorded supersession of a reporting period (newest first), with the runs it covers and its replacement links. Read-only.
CREATE OR ALTER PROCEDURE mis.usp_run_supersession_list
    @reporting_period char(7) = NULL
AS
BEGIN
    SET NOCOUNT ON;
    SELECT s.supersession_id, s.job_id, s.reporting_period, s.action, s.reason, s.job_state, s.master_run_id, s.output_file, s.output_sha256,
           s.actor, s.identity_basis, s.action_utc, s.n8n_check, s.force_override, s.force_note,
           run_count = (SELECT COUNT(*) FROM ctl.run_supersession_run r WHERE r.supersession_id = s.supersession_id),
           replacement_job_id = (SELECT TOP (1) l.replacement_job_id FROM ctl.run_replacement_link l WHERE l.supersession_id = s.supersession_id ORDER BY l.link_id DESC),
           replacement_stage  = (SELECT TOP (1) l.stage FROM ctl.run_replacement_link l WHERE l.supersession_id = s.supersession_id ORDER BY l.link_id DESC)
    FROM ctl.run_supersession s
    WHERE @reporting_period IS NULL OR s.reporting_period = @reporting_period
    ORDER BY s.supersession_id DESC;
END
GO
