-- R__18: WF-6 (Master Orchestrator) procedures. See V0021 and docs/migration/phase-8-wf6-offline.md
-- for the design rationale, in particular why run_id consistency is FK-verified here rather than
-- scraped (the Google defect this deliberately does not reproduce).

-- ---- generic run-lineage helper (lives alongside mis.usp_run_create in spirit; added here rather
--      than editing R__03 in place, to keep this migration's own diff self-contained) --------------
--      Sets run.run.parent_run_id for an EXISTING child run. parent_run_id has existed on run.run
--      since V0002 and was NULL for every run until now -- WF-1..WF-5 mint their own run_id
--      autonomously and have never been told their parent. This lets WF-6 record the lineage
--      AFTER the fact, without altering a single byte of any child's own validated run/result
--      row. Idempotent for the SAME parent; refuses to silently reassign a different parent
--      (a child run belongs to at most one master run, ever).
CREATE OR ALTER PROCEDURE mis.usp_run_set_parent
    @run_id        nvarchar(40),
    @parent_run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id)
        THROW 50600, N'mis.usp_run_set_parent: unknown run_id.', 1;
    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @parent_run_id)
        THROW 50601, N'mis.usp_run_set_parent: unknown parent_run_id.', 1;
    IF @run_id = @parent_run_id
        THROW 50602, N'mis.usp_run_set_parent: a run cannot be its own parent.', 1;

    DECLARE @existing nvarchar(40) = (SELECT parent_run_id FROM run.run WHERE run_id = @run_id);
    IF @existing IS NOT NULL AND @existing <> @parent_run_id
        THROW 50603, N'mis.usp_run_set_parent: this run already has a DIFFERENT parent_run_id -- a child run belongs to exactly one master run.', 1;

    UPDATE run.run SET parent_run_id = @parent_run_id WHERE run_id = @run_id AND parent_run_id IS NULL;
END
GO

-- ---- ONE ACTIVE RUN / ONE CURRENT REPORT PER REPORTING PERIOD (2026-11-21) --------------------------
-- The single rule, used by every caller: usp_wf6_open (the hard stop, below), the Finance UI / headless runner (pipeline._run) and the
-- e2e driver (before any WF-4 pre-run or WF-0), so no path can create a second report behind the UI's back.
--   RUNNING        another WF-6 master of the period started in the last 30 minutes and is still RUNNING (older RUNNING rows are
--                  abandoned attempts and are ignored, the same 30-minute convention the application already uses)
--   CURRENT_REPORT the period's NEWEST finished, published master (PASS/REVIEW, output_published = 1) has not been deleted or superseded
--                  (ctl.run_supersession_run, V0027/R__25). If the newest one WAS superseded the period has no current report (every
--                  older one predates it), so a replacement may run.
-- Returns NULL when the period is free, else '<KIND>: <message>'.
CREATE OR ALTER FUNCTION mis.fn_period_run_block (@reporting_period nvarchar(40), @self_run_id nvarchar(40))
RETURNS nvarchar(400)
AS
BEGIN
    DECLARE @r nvarchar(400) = NULL;
    SELECT TOP (1) @r = N'RUNNING: another run for ' + @reporting_period + N' (' + w.run_id + N', started '
                        + CONVERT(varchar(16), w.started_utc, 120) + N' UTC) is still in progress. Only one run per reporting period can be active.'
      FROM calc.wf6_result w
     WHERE w.reporting_period = @reporting_period AND w.status = 'RUNNING'
       AND w.started_utc >= DATEADD(minute, -30, SYSUTCDATETIME())
       AND (@self_run_id IS NULL OR w.run_id <> @self_run_id)
     ORDER BY w.started_utc DESC;
    IF @r IS NOT NULL RETURN @r;
    SELECT TOP (1) @r = CASE WHEN EXISTS (SELECT 1 FROM ctl.run_supersession_run s WHERE s.run_id = w.run_id) THEN NULL
                             ELSE N'CURRENT_REPORT: a report for ' + @reporting_period + N' already exists (' + w.run_id + N', '
                                  + CONVERT(varchar(16), w.started_utc, 120) + N' UTC). Delete or supersede it first (a reason is required); nothing is erased.' END
      FROM calc.wf6_result w
     WHERE w.reporting_period = @reporting_period AND w.status IN ('PASS', 'REVIEW') AND w.output_published = 1
       AND (@self_run_id IS NULL OR w.run_id <> @self_run_id)
     ORDER BY w.started_utc DESC;
    RETURN @r;
END
GO

-- ---- open / idempotent-restart guard (same shape as every usp_wfN_open) -------------------------
-- 2026-11-21: also the hard stop for one active run / one current report per reporting period (errors 50611-50613).
-- 2026-11-22: 50614 = a standalone WF-2/WF-4 open refused for a period with a current report (R__12/R__15); 50615 = invalid request here.
CREATE OR ALTER PROCEDURE mis.usp_wf6_open
    @run_id           nvarchar(40),
    @reporting_period nvarchar(40),
    @company_code     nvarchar(10)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;

    IF NOT EXISTS (SELECT 1 FROM run.run WHERE run_id = @run_id)
        THROW 50610, N'mis.usp_wf6_open: unknown run_id - the run must be created first.', 1;

    -- 2026-11-22: validate the request BEFORE anything is opened or locked: an invalid period or company must never open a master (and so can
    -- never reach a child workflow). The n8n node creates the run record in the same batch just before this call, so a refused request leaves
    -- only that control row family (run.run / run_version_pin / run_event) - nothing financial.
    IF @reporting_period IS NULL OR @reporting_period NOT LIKE '[0-9][0-9][0-9][0-9]-[0-1][0-9]'
       OR TRY_CAST(RIGHT(@reporting_period, 2) AS int) NOT BETWEEN 1 AND 12
       OR @company_code IS NULL OR LEN(LTRIM(RTRIM(@company_code))) = 0
        THROW 50615, N'mis.usp_wf6_open: reporting_period must be YYYY-MM (month 01-12) and company_code must be given.', 1;

    DECLARE @existing varchar(20) = (SELECT status FROM calc.wf6_result WHERE run_id = @run_id);
    IF @existing IN ('PASS', 'REVIEW', 'FAIL')
    BEGIN
        SELECT run_id = @run_id, open_action = 'ALREADY_COMPLETED', status = @existing;
        RETURN;
    END

    -- one active run / one current report per period: serialised per period (application lock, released at COMMIT/ROLLBACK) so two
    -- simultaneous opens cannot both pass the check, then refused by the rule above. A refusal rolls back and writes nothing.
    BEGIN TRAN;
    DECLARE @lock_res nvarchar(200) = N'mis_wf6_open:' + @reporting_period, @lock_rc int;
    EXEC @lock_rc = sp_getapplock @Resource = @lock_res, @LockMode = 'Exclusive', @LockOwner = 'Transaction', @LockTimeout = 10000;
    IF @lock_rc < 0
        THROW 50613, N'mis.usp_wf6_open: could not take the per-period lock - another run for this reporting period is being opened. Try again.', 1;
    DECLARE @block nvarchar(400) = mis.fn_period_run_block(@reporting_period, @run_id);
    IF @block IS NOT NULL
    BEGIN
        DECLARE @block_msg nvarchar(500) = N'mis.usp_wf6_open: ' + @block;
        IF LEFT(@block, 7) = N'RUNNING' THROW 50611, @block_msg, 1;
        THROW 50612, @block_msg, 1;
    END

    EXEC mis.usp_run_ensure_step @run_id = @run_id, @workflow_code = 'WF-6';

    DELETE calc.wf6_review     WHERE run_id = @run_id;
    DELETE calc.wf6_control    WHERE run_id = @run_id;
    DELETE calc.wf6_child_run  WHERE run_id = @run_id;
    DELETE calc.wf6_result     WHERE run_id = @run_id;

    INSERT calc.wf6_result (run_id, reporting_period, company_code, status)
    VALUES (@run_id, @reporting_period, @company_code, 'RUNNING');
    COMMIT;

    SELECT run_id = @run_id, open_action = 'RUN', status = 'RUNNING';
END
GO

-- ---- record one child's adjudicated result -------------------------------------------------------
-- Called once per child AFTER its Execute-Workflow node returns. @child_run_id is whatever run_id
-- the child itself reported in its own Result -- this procedure NEVER trusts that value: it
-- re-queries the child's OWN calc.wfN_result row by that id and refuses to proceed if the row does
-- not exist (the child lied, or the id was mistyped/mis-threaded) or if the row's own status
-- disagrees with what was passed in (defence in depth against a stale/wrong n8n payload).
CREATE OR ALTER PROCEDURE mis.usp_wf6_record_child
    @run_id          nvarchar(40),
    @workflow_code    varchar(12),
    @child_run_id     nvarchar(40),
    @claimed_status   varchar(30) = NULL,   -- what the n8n payload says; cross-checked, not trusted alone
    @proceed_flag     bit = NULL
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;

    IF (SELECT status FROM calc.wf6_result WHERE run_id = @run_id) <> 'RUNNING'
        THROW 50620, N'mis.usp_wf6_record_child: the master run is not RUNNING (unknown, or already terminal).', 1;

    DECLARE @step_order tinyint = (SELECT step_order FROM ref.workflow_step WHERE workflow_code = @workflow_code);
    IF @step_order IS NULL OR @workflow_code NOT IN ('WF-1','WF-2','WF-3','WF-4','WF-5')
        THROW 50621, N'mis.usp_wf6_record_child: workflow_code must be one of WF-1..WF-5.', 1;

    -- idempotent retry of the SAME child for the SAME slot
    IF EXISTS (SELECT 1 FROM calc.wf6_child_run WHERE run_id = @run_id AND workflow_code = @workflow_code AND child_run_id = @child_run_id)
    BEGIN
        SELECT run_id = @run_id, workflow_code = @workflow_code, record_action = 'ALREADY_RECORDED',
               verdict = (SELECT verdict FROM calc.wf6_child_run WHERE run_id = @run_id AND workflow_code = @workflow_code);
        RETURN;
    END
    IF EXISTS (SELECT 1 FROM calc.wf6_child_run WHERE run_id = @run_id AND workflow_code = @workflow_code AND child_run_id <> @child_run_id)
        THROW 50622, N'mis.usp_wf6_record_child: this slot already recorded a DIFFERENT child run_id for this master run.', 1;

    -- a downstream slot cannot be recorded once an earlier slot already FAILed for this master run
    IF EXISTS (SELECT 1 FROM calc.wf6_child_run cr JOIN ref.workflow_step w ON w.workflow_code = cr.workflow_code
               WHERE cr.run_id = @run_id AND w.step_order < @step_order AND cr.verdict = 'FAIL')
        THROW 50623, N'mis.usp_wf6_record_child: an earlier child in the chain already FAILed - the chain must halt, not continue.', 1;
    -- and the chain must be recorded IN ORDER (no skipping a slot)
    IF EXISTS (SELECT 1 FROM ref.workflow_step w WHERE w.workflow_code IN ('WF-1','WF-2','WF-3','WF-4','WF-5') AND w.step_order < @step_order
               AND NOT EXISTS (SELECT 1 FROM calc.wf6_child_run cr WHERE cr.run_id = @run_id AND cr.workflow_code = w.workflow_code))
        THROW 50624, N'mis.usp_wf6_record_child: an earlier child in the chain has not been recorded yet - the chain must run in order.', 1;

    -- a child run_id can belong to at most one master run (enforced by UQ too; checked here for a clean THROW message)
    IF EXISTS (SELECT 1 FROM calc.wf6_child_run WHERE child_run_id = @child_run_id AND run_id <> @run_id)
        THROW 50625, N'mis.usp_wf6_record_child: this child run_id already belongs to a DIFFERENT master run.', 1;

    DECLARE @actual_status varchar(30), @actual_business_validated bit = NULL,
            @actual_output_file nvarchar(260) = NULL, @actual_output_sha256 char(64) = NULL;

    IF @workflow_code = 'WF-1'
        -- calc.wf1_result has no persisted business_validated column (it is a SELECT-time alias
        -- inside mis.usp_wf1_finish's own result set, not a stored fact) -- left NULL here rather
        -- than re-deriving that business rule a second time.
        SELECT @actual_status = status
        FROM calc.wf1_result WHERE run_id = @child_run_id;
    ELSE IF @workflow_code = 'WF-2'
        SELECT @actual_status = status
        FROM calc.wf2_result WHERE run_id = @child_run_id;
    ELSE IF @workflow_code = 'WF-3'
        SELECT @actual_status = status
        FROM calc.wf3_result WHERE run_id = @child_run_id;
    ELSE IF @workflow_code = 'WF-4'
        SELECT @actual_status = status, @actual_output_file = output_file_name, @actual_output_sha256 = output_sha256
        FROM calc.wf4_result WHERE run_id = @child_run_id;
    ELSE IF @workflow_code = 'WF-5'
        SELECT @actual_status = status, @actual_business_validated = business_validated,
               @actual_output_file = output_file_name, @actual_output_sha256 = output_sha256
        FROM calc.wf5_result WHERE run_id = @child_run_id;

    IF @actual_status IS NULL
        THROW 50626, N'mis.usp_wf6_record_child: no such child_run_id in that workflow''s own calc.wfN_result - refusing to record an unverifiable child (fail closed).', 1;
    IF @claimed_status IS NOT NULL AND @claimed_status <> @actual_status
        THROW 50627, N'mis.usp_wf6_record_child: the claimed status disagrees with the child''s own recorded status - refusing to trust the caller over the child''s own SQL row.', 1;

    DECLARE @verdict varchar(10) = CASE
        WHEN @actual_status IN ('PASS') THEN 'PASS'
        WHEN @actual_status IN ('PASS_WITH_WARNINGS','WARN','REVIEW') THEN 'REVIEW'
        ELSE 'FAIL'   -- FAIL, PENDING, RUNNING, NULL, or any unrecognised value -- fail closed
    END;

    INSERT calc.wf6_child_run (run_id, workflow_code, child_run_id, raw_status, verdict, proceed_ok, business_validated, output_file, output_sha256, sequence_no)
    VALUES (@run_id, @workflow_code, @child_run_id, @actual_status, @verdict, @proceed_flag, @actual_business_validated, @actual_output_file, @actual_output_sha256, @step_order);

    EXEC mis.usp_run_set_parent @run_id = @child_run_id, @parent_run_id = @run_id;

    IF @verdict = 'FAIL'
    BEGIN
        UPDATE calc.wf6_result SET chain_halted_at = @workflow_code WHERE run_id = @run_id;
        -- THROW immediately (after recording, for audit) rather than only refusing a LATER
        -- downstream record -- this lets the n8n master workflow use the SAME onError ->
        -- continueErrorOutput -> failure-recorder -> stopAndError convention every other node
        -- already uses (CLAUDE.md Sec.6), so the chain halts at THIS node without a separate IF
        -- gate per child, and the n8n graph never calls the next child's Execute Workflow node.
        THROW 50635, N'mis.usp_wf6_record_child: this child FAILed - halting the chain here.', 1;
    END

    SELECT run_id = @run_id, workflow_code = @workflow_code, record_action = 'RECORDED', verdict = @verdict, raw_status = @actual_status;
END
GO

-- ---- cross-workflow controls (aggregated, never recomputed) --------------------------------------
CREATE OR ALTER PROCEDURE mis.usp_wf6_check_controls
    @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf6_result WHERE run_id = @run_id)
        THROW 50628, N'mis.usp_wf6_check_controls: unknown WF-6 run.', 1;

    DELETE calc.wf6_control WHERE run_id = @run_id;

    -- chain_completed: exactly 5 children recorded, none FAIL
    DECLARE @child_count int = (SELECT COUNT(*) FROM calc.wf6_child_run WHERE run_id = @run_id);
    DECLARE @fail_count int = (SELECT COUNT(*) FROM calc.wf6_child_run WHERE run_id = @run_id AND verdict = 'FAIL');
    DECLARE @chain_completed bit = CASE WHEN @child_count = 5 AND @fail_count = 0 THEN 1 ELSE 0 END;
    UPDATE calc.wf6_result SET chain_completed = @chain_completed WHERE run_id = @run_id;
    INSERT calc.wf6_control (run_id, control_name, ok, detail)
    VALUES (@run_id, 'chain_completed', @chain_completed,
            CONCAT(N'children_recorded=', @child_count, N' fail_count=', @fail_count));

    -- run_id_consistency: structurally guaranteed by mis.usp_wf6_record_child's own FK-verified
    -- re-query (V0021 comment) -- recorded here for ledger parity with Google's control shape,
    -- never scraped. "ok" iff every recorded child's lineage pointer was actually set.
    DECLARE @unlinked int = (
        SELECT COUNT(*) FROM calc.wf6_child_run cr JOIN run.run r ON r.run_id = cr.child_run_id
        WHERE cr.run_id = @run_id AND (r.parent_run_id IS NULL OR r.parent_run_id <> @run_id));
    INSERT calc.wf6_control (run_id, control_name, ok, detail)
    VALUES (@run_id, 'run_id_consistency', CASE WHEN @unlinked = 0 THEN 1 ELSE 0 END,
            CONCAT(N'unlinked_children=', @unlinked, N' of ', @child_count));

    -- output_workbook_consistency: every child that published an output did so with a real,
    -- non-empty sha256. (Cross-file lineage -- e.g. that WF-5 consumed exactly WF-4's published
    -- file -- is already independently enforced inside WF-5's own run via wf4_output_sha256,
    -- CLAUDE.md Sec.5.5; this control re-asserts it is still recorded, never re-derives it.)
    DECLARE @bad_output int = (
        SELECT COUNT(*) FROM calc.wf6_child_run
        WHERE run_id = @run_id AND output_file IS NOT NULL AND (output_sha256 IS NULL OR LEN(output_sha256) <> 64));
    INSERT calc.wf6_control (run_id, control_name, ok, detail)
    VALUES (@run_id, 'output_workbook_consistency', CASE WHEN @bad_output = 0 THEN 1 ELSE 0 END,
            CONCAT(N'children_with_output=',
                   (SELECT COUNT(*) FROM calc.wf6_child_run WHERE run_id = @run_id AND output_file IS NOT NULL),
                   N' bad=', @bad_output));

    -- tolerance_consistency: the SAME centralized policy every phase already resolves against
    -- (CLAUDE.md Sec.3 "Settled business rules") -- fail closed if resolution itself fails.
    DECLARE @tol decimal(19,6), @policy_id int;
    EXEC mis.usp_resolve_tolerance @scope = 'ALL', @tolerance_inr = @tol OUTPUT, @policy_id = @policy_id OUTPUT;
    INSERT calc.wf6_control (run_id, control_name, ok, detail)
    VALUES (@run_id, 'tolerance_consistency', CASE WHEN @tol = 100 THEN 1 ELSE 0 END,
            CONCAT(N'resolved_tolerance_inr=', @tol, N' policy_id=', @policy_id));

    SELECT control_name, ok, detail FROM calc.wf6_control WHERE run_id = @run_id ORDER BY control_name;
END
GO

-- ---- build the Review Registry: every active disclosed item + a per-child review-count rollup ---
CREATE OR ALTER PROCEDURE mis.usp_wf6_build_review_registry
    @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf6_result WHERE run_id = @run_id)
        THROW 50629, N'mis.usp_wf6_build_review_registry: unknown WF-6 run.', 1;

    DELETE calc.wf6_review WHERE run_id = @run_id;

    DECLARE @n int = 0;

    ;WITH items AS (
        SELECT item_key, workflow_code, category, description, future_production_source, owner_ref,
               ROW_NUMBER() OVER (ORDER BY item_key) AS rn
        FROM ref.wf6_disclosed_item WHERE active = 1
    )
    INSERT calc.wf6_review (run_id, review_id, item_key, workflow_code, category, description, source, status, resolution_required)
    SELECT @run_id, CONCAT(N'WF6-REV-', FORMAT(rn, '000')), item_key, workflow_code, category, description,
           future_production_source, 'ACTIVE', 1
    FROM items;

    SET @n = (SELECT COUNT(*) FROM calc.wf6_review WHERE run_id = @run_id);

    -- fold in WF-5's OWN disclosed review rows (calc.wf5_review), one WF-6 review row per WF-5
    -- review row, numbered continuing from @n -- WF-6 aggregates these, it does not invent them.
    INSERT calc.wf6_review (run_id, review_id, item_key, workflow_code, category, description, value, status, resolution_required)
    SELECT @run_id, CONCAT(N'WF6-REV-', FORMAT(@n + ROW_NUMBER() OVER (ORDER BY wf5r.control_id), '000')),
           NULL, 'WF-5', wf5r.category,
           CONCAT(wf5r.control_id, N' [', wf5r.report, N'/', wf5r.plant, N'] ', wf5r.line, N' -- ', wf5r.explanation),
           CAST(wf5r.variance AS nvarchar(100)), 'ACTIVE', 1
    FROM calc.wf5_review wf5r
    JOIN calc.wf6_child_run cr ON cr.run_id = @run_id AND cr.workflow_code = 'WF-5' AND cr.child_run_id = wf5r.run_id;

    DECLARE @review_count int = (SELECT COUNT(*) FROM calc.wf6_review WHERE run_id = @run_id AND status = 'ACTIVE');
    UPDATE calc.wf6_result SET review_count = @review_count WHERE run_id = @run_id;

    SELECT review_id, workflow_code, category, description FROM calc.wf6_review WHERE run_id = @run_id ORDER BY review_id;
END
GO

-- ---- final acceptance ladder + ledger row, idempotent/re-callable (same pattern as usp_wf5_finish,
--      which allowed business_validated to flip True once a LATER content audit landed) -----------
CREATE OR ALTER PROCEDURE mis.usp_wf6_finish
    @run_id nvarchar(40)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;

    IF NOT EXISTS (SELECT 1 FROM calc.wf6_result WHERE run_id = @run_id)
        THROW 50630, N'mis.usp_wf6_finish: unknown WF-6 run.', 1;

    EXEC mis.usp_wf6_check_controls @run_id = @run_id;
    EXEC mis.usp_wf6_build_review_registry @run_id = @run_id;

    DECLARE @chain_completed bit = (SELECT chain_completed FROM calc.wf6_result WHERE run_id = @run_id);
    DECLARE @fail_count int = (SELECT COUNT(*) FROM calc.wf6_child_run WHERE run_id = @run_id AND verdict = 'FAIL');
    DECLARE @controls_bad int = (SELECT COUNT(*) FROM calc.wf6_control WHERE run_id = @run_id AND ok = 0);
    DECLARE @review_count int = (SELECT review_count FROM calc.wf6_result WHERE run_id = @run_id);
    DECLARE @output_published bit = (SELECT output_published FROM calc.wf6_result WHERE run_id = @run_id);
    DECLARE @content_audit_passed bit = (SELECT content_audit_passed FROM calc.wf6_result WHERE run_id = @run_id);

    DECLARE @failure_reason nvarchar(2000) = N'';
    IF @fail_count > 0
        SET @failure_reason = CONCAT(@failure_reason, (SELECT STRING_AGG(CONCAT(workflow_code, N' FAILED (', raw_status, N')'), N' | ')
                                                         FROM calc.wf6_child_run WHERE run_id = @run_id AND verdict = 'FAIL'));
    IF ISNULL(@chain_completed, 0) = 0 AND @fail_count = 0
        SET @failure_reason = CONCAT(@failure_reason, CASE WHEN @failure_reason = '' THEN '' ELSE ' | ' END, N'the WF-1..WF-5 chain did not complete');
    IF @controls_bad > 0
        SET @failure_reason = CONCAT(@failure_reason, CASE WHEN @failure_reason = '' THEN '' ELSE ' | ' END,
            (SELECT STRING_AGG(CONCAT(control_name, N' failed: ', ISNULL(detail, N'')), N' | ') FROM calc.wf6_control WHERE run_id = @run_id AND ok = 0));

    DECLARE @status varchar(20) = CASE
        WHEN @failure_reason <> '' THEN 'FAIL'
        WHEN @review_count > 0 THEN 'REVIEW'
        ELSE 'PASS'
    END;
    -- a run that reaches the point of asserting an output file but has not published/audited it
    -- cannot be PASS/REVIEW -- fail closed (the "final output exists" gate, Sec.11 of the task).
    IF (SELECT output_file FROM calc.wf6_result WHERE run_id = @run_id) IS NOT NULL
       AND (ISNULL(@output_published, 0) = 0 OR ISNULL(@content_audit_passed, 0) = 0)
    BEGIN
        SET @status = 'FAIL';
        SET @failure_reason = CONCAT(@failure_reason, CASE WHEN @failure_reason = '' THEN '' ELSE ' | ' END,
            N'an output file is recorded but publication/content-audit verification did not pass');
    END

    UPDATE calc.wf6_result
       SET status = @status,
           failure_count = @fail_count,
           failure_reason = NULLIF(@failure_reason, N''),
           business_validated = CASE WHEN @status IN ('PASS','REVIEW') AND ISNULL(content_audit_passed, 0) = 1 THEN 1 ELSE 0 END,
           finished_utc = SYSUTCDATETIME()
     WHERE run_id = @run_id;

    -- EXEC's own parameter-value grammar does not accept a bare CASE expression inline
    -- ("Incorrect syntax near 'CASE'") -- compute into locals first, then pass those.
    DECLARE @step_status varchar(12) = CASE WHEN @status = 'FAIL' THEN 'FAIL' ELSE 'PASS' END;
    DECLARE @step_proceed bit = CASE WHEN @status = 'FAIL' THEN 0 ELSE 1 END;
    EXEC mis.usp_run_end_step @run_id = @run_id, @workflow_code = 'WF-6',
         @status = @step_status, @proceed = @step_proceed,
         @blocking_count = @fail_count, @info_count = @review_count,
         @message = @failure_reason;

    SELECT run_id = @run_id, status = @status, chain_completed = @chain_completed,
           failure_count = @fail_count, review_count = @review_count, failure_reason = @failure_reason;
END
GO

-- ---- record the FINAL assembled customer workbook's publication (same pattern as every other
--      phase's publication rule, CLAUDE.md Sec.6) -- a separate, explicit step so a run can reach
--      a terminal PASS/REVIEW/FAIL verdict on chain+control grounds even before (or without) a
--      future increment that actually builds the merged final workbook. --------------------------
-- @verified_match (additive, 2026-11-03): mirrors mis.usp_wf4_record_publication /
-- mis.usp_wf5_record_publication's own gate (CLAUDE.md Sec.6 rule 5 -- "a publication whose hash
-- does not match is a run FAIL, not a PASS with a caveat"). Optional with a safe default so no
-- pre-existing caller signature breaks; this proc has had zero live callers to date (the WF-6
-- finalize route is the first), so hardening the gate now, before first use, is additive in
-- effect as well as in signature.
CREATE OR ALTER PROCEDURE mis.usp_wf6_record_publication
    @run_id         nvarchar(40),
    @output_file    nvarchar(260),
    @output_sha256  char(64),
    @verified_match bit = NULL
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF NOT EXISTS (SELECT 1 FROM calc.wf6_result WHERE run_id = @run_id)
        THROW 50631, N'mis.usp_wf6_record_publication: unknown WF-6 run.', 1;
    IF ISNULL(@verified_match, 0) = 0
        THROW 50636, N'mis.usp_wf6_record_publication: the published copy did not verify (hash/byte mismatch) - refusing to record a publication that was not confirmed.', 1;
    UPDATE calc.wf6_result
       SET output_file = @output_file, output_sha256 = LOWER(@output_sha256), output_published = 1
     WHERE run_id = @run_id;
    SELECT run_id = @run_id, output_file = @output_file, output_sha256 = LOWER(@output_sha256);
END
GO

CREATE OR ALTER PROCEDURE mis.usp_wf6_record_content_audit
    @run_id         nvarchar(40),
    @passed         bit,
    @evidence_path  nvarchar(400) = NULL
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF NOT EXISTS (SELECT 1 FROM calc.wf6_result WHERE run_id = @run_id)
        THROW 50632, N'mis.usp_wf6_record_content_audit: unknown WF-6 run.', 1;
    UPDATE calc.wf6_result
       SET content_audit_passed = @passed, content_audit_evidence_path = @evidence_path
     WHERE run_id = @run_id;
    SELECT run_id = @run_id, content_audit_passed = @passed;
END
GO

-- ---- record the post-run dormant/disputed profit-centre audit (docs/migration/
--      wf6-dormant-profit-centre-audit-requirement.md) -- callable ONLY after a terminal status,
--      never before (Sec.10 of the task: "generate this audit only after the final report and its
--      required calculations have passed their gates"). This records that the audit RAN and where
--      its evidence lives; the audit's own content logic is a future increment (see phase-8 doc). -
CREATE OR ALTER PROCEDURE mis.usp_wf6_record_audit_report
    @run_id       nvarchar(40),
    @report_path  nvarchar(400)
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    DECLARE @status varchar(20) = (SELECT status FROM calc.wf6_result WHERE run_id = @run_id);
    IF @status IS NULL
        THROW 50633, N'mis.usp_wf6_record_audit_report: unknown WF-6 run.', 1;
    IF @status NOT IN ('PASS','REVIEW','FAIL')
        THROW 50634, N'mis.usp_wf6_record_audit_report: the run has not reached a terminal status yet - the dormant-PC audit runs only after the final report gate (task Sec.10).', 1;
    UPDATE calc.wf6_result SET audit_report_generated = 1, audit_report_path = @report_path WHERE run_id = @run_id;
    SELECT run_id = @run_id, audit_report_generated = CAST(1 AS bit), audit_report_path = @report_path;
END
GO
