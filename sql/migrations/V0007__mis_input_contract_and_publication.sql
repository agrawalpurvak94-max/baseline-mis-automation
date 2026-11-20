-- V0007: production input contract (separate files per run + declared reporting period), real-data identification, workbook publication record.
-- Reporting-period semantics are the client-confirmed ones (WF0-BR-2 / WF0-BR-3, config/wf0-raw-tb-config.json): FBL3N window = 01.04.<fiscal year> .. last day of the
-- period month (cumulative YTD); KE5Z posting periods = 1 .. fiscal period number ("August -> periods 1 to 5"); the fiscal year starts on 1 April.

ALTER TABLE run.run ADD data_classification varchar(12) NOT NULL CONSTRAINT DF_run_data_class DEFAULT 'SYNTHETIC'
    CONSTRAINT CK_run_data_class CHECK (data_classification IN ('SYNTHETIC','REAL_DEV'));
ALTER TABLE run.run ADD submission_key char(64) NULL;      -- sha-256 of (period, mode, classification, the three input-file hashes): a re-submission of the SAME files reuses the run
GO
CREATE INDEX IX_run_submission ON run.run (submission_key) WHERE submission_key IS NOT NULL;

INSERT ref.parameter (param_name, param_value, source, approved_by, note) VALUES
 ('fiscal_year_start_month', N'4', N'WF0-BR-2 (FBL3N window from 01.04.<FY>) / WF0-BR-3 (August = KE5Z periods 1 to 5)', N'CLIENT CONFIRMED 2026-09-18', N'fiscal period number = months since April + 1'),
 ('mis_input_file_names', N'MIS_FBL3N_<YYYY-MM>.xlsx | MIS_KE5Z_<YYYY-MM>.xlsx | MIS_RAWTB_<YYYY-MM>.xlsx', N'MIS input contract (docs/implementation/04_MIS_WF0_IMPLEMENTATION.md)', N'Project owner decision 2026-10-24 (separate files per run + declared period)', N'the period in the file name must equal the declared period');

-- one row per built workbook (MIS File Service output); a PUBLISHED row requires builder validation + verified upload with identical hashes
CREATE TABLE out.workbook_build (
    build_id                  int IDENTITY(1,1) NOT NULL CONSTRAINT PK_workbook_build PRIMARY KEY,
    run_id                    nvarchar(40)  NOT NULL CONSTRAINT FK_build_run REFERENCES run.run (run_id),
    workflow_code             varchar(12)   NOT NULL,
    output_file_name          nvarchar(260) NOT NULL,
    builder_sha256            char(64)      NULL,
    file_service_sha256       char(64)      NULL,
    bytes                     bigint        NULL,
    builder_validation_passed bit           NOT NULL,
    upload_verified           bit           NOT NULL,
    status                    varchar(12)   NOT NULL CONSTRAINT CK_build_status CHECK (status IN ('PUBLISHED','FAILED')),
    detail                    nvarchar(2000) NULL,
    n8n_execution_id          nvarchar(60)  NULL,
    created_utc               datetime2(3)  NOT NULL CONSTRAINT DF_build_utc DEFAULT SYSUTCDATETIME(),
    CONSTRAINT CK_build_published_is_verified CHECK (status <> 'PUBLISHED' OR (builder_validation_passed = 1 AND upload_verified = 1 AND builder_sha256 = file_service_sha256))
);
