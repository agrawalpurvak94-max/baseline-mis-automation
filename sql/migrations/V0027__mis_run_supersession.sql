-- V0027: Finance-controlled supersession (soft deletion) of a MIS run (2026-11-20). PURELY ADDITIVE: three new tables, no existing object altered.
--
-- Why: a Finance user must be able to take an incorrect or failed run out of ACTIVE reporting and start a corrected run for the same period,
-- without an administrator and without erasing anything. Nothing here deletes or updates a financial record: a run is never removed, its
-- calc.* / run.* / out.* rows, its input files and its n8n executions stay exactly as they were. This file only RECORDS the decision.
--
--   ctl.run_supersession       one row per superseded/deleted submission (job): who, when, why, and the run state at that moment
--   ctl.run_supersession_run   the SQL run_ids that submission produced (WF-6 master, WF-4 pre-run, WF-1..WF-5 children, WF-0), so SQL-side
--                              selections ("latest successful run of a month") can leave them out (see R__23, applied only after review)
--   ctl.run_replacement_link   which later submission replaced it (STARTED, then FINISHED with the new master run id)
--
-- All three are append-only (INSTEAD OF UPDATE/DELETE triggers, like ctl.manual_input_set). The submission ("job") id is the UI's own 32-hex
-- submission id; it exists because a run that failed before WF-6 opened has NO SQL run row at all, so the job id is the only handle.
-- The pilot UI has no authentication: `actor` is the Windows user running the application and `identity_basis` says so. No approval
-- segregation exists and none is claimed.
-- Rollback: sql/rollback/V0027_rollback.sql (hand-run; refuses while any supersession is on file unless the operator confirms an export).

CREATE TABLE ctl.run_supersession (
    supersession_id   int           IDENTITY(1,1) NOT NULL CONSTRAINT PK_run_supersession PRIMARY KEY,
    job_id            char(32)      NOT NULL CONSTRAINT UQ_run_supersession_job UNIQUE
                                    CONSTRAINT CK_run_supersession_job CHECK (job_id NOT LIKE '%[^0-9a-f]%'),
    reporting_period  char(7)       NOT NULL CONSTRAINT CK_run_supersession_period CHECK (reporting_period LIKE '[0-9][0-9][0-9][0-9]-[0-1][0-9]'),
    action            varchar(12)   NOT NULL CONSTRAINT CK_run_supersession_action CHECK (action IN ('SUPERSEDED', 'DELETED')),
    reason            nvarchar(1000) NOT NULL CONSTRAINT CK_run_supersession_reason CHECK (LEN(LTRIM(RTRIM(reason))) >= 5),
    mode              varchar(10)   NULL,
    job_state         varchar(20)   NOT NULL,            -- the submission's own state when it was superseded (completed / review / failed / interrupted)
    master_run_id     nvarchar(40)  NULL,                -- calc.wf6_result.run_id, when the run got that far
    output_file       nvarchar(260) NULL,                -- the published workbook, when there was one (the file itself is NOT touched)
    output_sha256     char(64)      NULL,
    actor             nvarchar(128) NOT NULL,
    identity_basis    nvarchar(80)  NOT NULL,
    action_utc        datetime2(3)  NOT NULL CONSTRAINT DF_run_supersession_utc DEFAULT SYSUTCDATETIME(),
    n8n_check         nvarchar(300) NULL                 -- what was verified about n8n / SQL before this was allowed
);
GO

CREATE TABLE ctl.run_supersession_run (
    supersession_id int           NOT NULL CONSTRAINT FK_run_supersession_run_s REFERENCES ctl.run_supersession (supersession_id),
    run_id          nvarchar(40)  NOT NULL,
    role            nvarchar(40)  NOT NULL,              -- MASTER | WF4_PRESTAGE | WF-1 .. WF-5 | WF-0
    CONSTRAINT PK_run_supersession_run PRIMARY KEY (supersession_id, run_id)
);
GO
CREATE INDEX IX_run_supersession_run_run ON ctl.run_supersession_run (run_id);
GO

CREATE TABLE ctl.run_replacement_link (
    link_id               int          IDENTITY(1,1) NOT NULL CONSTRAINT PK_run_replacement_link PRIMARY KEY,
    supersession_id       int          NOT NULL CONSTRAINT FK_run_replacement_link_s REFERENCES ctl.run_supersession (supersession_id),
    replacement_job_id    char(32)     NOT NULL CONSTRAINT CK_run_replacement_link_job CHECK (replacement_job_id NOT LIKE '%[^0-9a-f]%'),
    stage                 varchar(10)  NOT NULL CONSTRAINT CK_run_replacement_link_stage CHECK (stage IN ('STARTED', 'FINISHED')),
    replacement_state     varchar(20)  NULL,
    replacement_master_run_id nvarchar(40) NULL,
    actor                 nvarchar(128) NOT NULL,
    link_utc              datetime2(3) NOT NULL CONSTRAINT DF_run_replacement_link_utc DEFAULT SYSUTCDATETIME(),
    CONSTRAINT UQ_run_replacement_link UNIQUE (supersession_id, replacement_job_id, stage)
);
GO

-- append-only, exactly like ctl.manual_input_set: a recorded decision is never edited or removed (only a reviewed rollback may drop these)
CREATE TRIGGER ctl.trg_run_supersession_immutable ON ctl.run_supersession INSTEAD OF UPDATE, DELETE
AS THROW 50990, N'ctl.run_supersession is append-only: a recorded supersession is never edited or deleted.', 1;
GO
CREATE TRIGGER ctl.trg_run_supersession_run_immutable ON ctl.run_supersession_run INSTEAD OF UPDATE, DELETE
AS THROW 50991, N'ctl.run_supersession_run is append-only: a recorded supersession is never edited or deleted.', 1;
GO
CREATE TRIGGER ctl.trg_run_replacement_link_immutable ON ctl.run_replacement_link INSTEAD OF UPDATE, DELETE
AS THROW 50992, N'ctl.run_replacement_link is append-only: a recorded link is never edited or deleted.', 1;
GO
