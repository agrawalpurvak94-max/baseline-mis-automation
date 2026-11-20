-- V0022: WF-6C dormant/disputed profit-centre audit tables.
-- Implements the requirement from docs/migration/wf6-dormant-profit-centre-audit-requirement.md.
-- All values stored at full decimal(38,10) precision (same as V0013 widening rule; never rounded
-- before insertion -- lakh conversion happens only in the display layer, never in the audit row).
-- Run-level provenance (source_workbook_sha256, output_workbook_sha256, master_run_id) is captured
-- at insert time so the audit is independently reproducible from any prior live run.

-- ---- per-row audit detail (one row per profit_centre x GL that carries activity) ----------------
CREATE TABLE calc.wf6c_dormant_audit (
    audit_id                  int           NOT NULL IDENTITY(1,1) CONSTRAINT PK_wf6c_dormant_audit PRIMARY KEY,
    -- linkage to the WF-6 master run that triggered this audit
    master_run_id             nvarchar(40)  NOT NULL
                                  CONSTRAINT FK_wf6c_dormant_run REFERENCES calc.wf6_result (run_id),
    -- the WF-3 run whose calc.wf3_line rows this audit read (the most complete GL-level dataset)
    wf3_run_id                nvarchar(40)  NOT NULL
                                  CONSTRAINT FK_wf6c_dormant_wf3 REFERENCES run.run (run_id),
    -- profit-centre and GL identity
    profit_centre_id          varchar(10)   NOT NULL,
    gl_account                int           NOT NULL,
    gl_description            nvarchar(200) NULL,
    function_unit             nvarchar(60)  NULL,     -- from ref.function_unit (GOOGLE_CONFIG variant)
    -- monetary amounts: stored at exact precision, never pre-divided into lakh
    amount_inr_exact          decimal(38,10) NOT NULL,
    amount_lakh               AS CAST(amount_inr_exact / 100000.0 AS decimal(19,6)),  -- persisted computed column
    -- source traceability
    source_row_ref            nvarchar(200) NULL,     -- e.g. 'calc.wf3_line.run_id=X, gl=Y, profit_centre=Z'
    classification_rule_version nvarchar(40) NULL,    -- e.g. 'GOOGLE_CONFIG V0011'
    -- provenance hashes (captured at audit runtime)
    source_workbook_sha256    char(64)      NULL,
    output_workbook_sha256    char(64)      NULL,
    -- disposition (open vocab: EXPECTED | DORMANT_WITH_ACTIVITY | DISPUTED | UNRESOLVED | + custom)
    disposition               nvarchar(60)  NOT NULL CONSTRAINT DF_wf6c_disposition DEFAULT N'UNRESOLVED',
    -- audit housekeeping
    audit_timestamp           datetime2(3)  NOT NULL CONSTRAINT DF_wf6c_audit_ts DEFAULT SYSUTCDATETIME(),
    CONSTRAINT CK_wf6c_disposition CHECK (disposition IN (
        'EXPECTED', 'DORMANT_WITH_ACTIVITY', 'DISPUTED', 'UNRESOLVED'
    ))
) WITH (DATA_COMPRESSION = ROW);

-- ---- per-master-run rollup (one row per master run; updated by usp_wf6c_run_dormant_audit) -----
CREATE TABLE calc.wf6c_audit_summary (
    master_run_id             nvarchar(40)  NOT NULL CONSTRAINT PK_wf6c_audit_summary PRIMARY KEY
                                  CONSTRAINT FK_wf6c_summary_run REFERENCES calc.wf6_result (run_id),
    audit_row_count           int           NOT NULL,
    gross_positive_lakh       decimal(19,6) NOT NULL,   -- SUM of positive amount_lakh rows
    gross_negative_lakh       decimal(19,6) NOT NULL,   -- SUM of negative amount_lakh rows (stored as negative)
    net_impact_lakh           decimal(19,6) NOT NULL,   -- gross_positive + gross_negative
    dormant_with_activity_count int         NOT NULL,   -- rows where disposition = 'DORMANT_WITH_ACTIVITY'
    unresolved_count          int           NOT NULL,
    source_workbook_sha256    char(64)      NULL,
    output_workbook_sha256    char(64)      NULL,
    completed_utc             datetime2(3)  NOT NULL CONSTRAINT DF_wf6c_summary_utc DEFAULT SYSUTCDATETIME()
) WITH (DATA_COMPRESSION = ROW);
