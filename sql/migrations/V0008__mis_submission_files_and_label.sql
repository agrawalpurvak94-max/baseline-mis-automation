-- V0008: compact-workflow support (DL-034).
-- (1) run.run_submission_file: the three input files (name, sha-256, size) a run was opened with. Recorded once at open time, so every later identity check
--     (the bytes the builder intake read for FBL3N / KE5Z / RAW TB) is decided in SQL against the submission itself, not against values carried through n8n.
-- (2) run.run.submission_label: an optional, explicit label that is part of the submission key. Empty by default (identical files => the same run, as before);
--     a non-empty label is a deliberate, recorded re-processing of the same files (e.g. a controlled comparison run). It never changes a business rule.
CREATE TABLE run.run_submission_file (
    run_id        nvarchar(40)  NOT NULL CONSTRAINT FK_subfile_run REFERENCES run.run (run_id),
    logical_name  varchar(30)   NOT NULL CONSTRAINT CK_subfile_logical CHECK (logical_name IN ('FBL3N','KE5Z','RAW_TB')),
    file_name     nvarchar(260) NOT NULL,
    sha256        char(64)      NOT NULL,
    bytes         bigint        NULL,
    recorded_utc  datetime2(3)  NOT NULL CONSTRAINT DF_subfile_utc DEFAULT SYSUTCDATETIME(),
    CONSTRAINT PK_run_submission_file PRIMARY KEY (run_id, logical_name)
);
ALTER TABLE run.run ADD submission_label nvarchar(40) NOT NULL CONSTRAINT DF_run_submission_label DEFAULT N'';
