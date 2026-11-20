-- V0005: WF-0.1 staging and calculation tables (docs/design/03 sections 1 and 3).
-- stg.sap_export_row holds the SAP export exactly as read by the loader: source_row 1 = the header row, 2.. = data rows (the oracle's rows[0]/rows[1:]).
-- Cells are text (NULL for an empty cell); the loader refuses a file with more than 50 non-empty columns. Append-only per run (loaded once).
CREATE TABLE stg.sap_export_row (
    run_id     nvarchar(40) NOT NULL CONSTRAINT FK_sap_export_run REFERENCES run.run (run_id),
    source_code varchar(5)  NOT NULL CONSTRAINT CK_sap_export_source CHECK (source_code IN ('FBL3N','KE5Z')),
    source_row int          NOT NULL CONSTRAINT CK_sap_export_row CHECK (source_row >= 1),
    c01 nvarchar(500) NULL,
    c02 nvarchar(500) NULL,
    c03 nvarchar(500) NULL,
    c04 nvarchar(500) NULL,
    c05 nvarchar(500) NULL,
    c06 nvarchar(500) NULL,
    c07 nvarchar(500) NULL,
    c08 nvarchar(500) NULL,
    c09 nvarchar(500) NULL,
    c10 nvarchar(500) NULL,
    c11 nvarchar(500) NULL,
    c12 nvarchar(500) NULL,
    c13 nvarchar(500) NULL,
    c14 nvarchar(500) NULL,
    c15 nvarchar(500) NULL,
    c16 nvarchar(500) NULL,
    c17 nvarchar(500) NULL,
    c18 nvarchar(500) NULL,
    c19 nvarchar(500) NULL,
    c20 nvarchar(500) NULL,
    c21 nvarchar(500) NULL,
    c22 nvarchar(500) NULL,
    c23 nvarchar(500) NULL,
    c24 nvarchar(500) NULL,
    c25 nvarchar(500) NULL,
    c26 nvarchar(500) NULL,
    c27 nvarchar(500) NULL,
    c28 nvarchar(500) NULL,
    c29 nvarchar(500) NULL,
    c30 nvarchar(500) NULL,
    c31 nvarchar(500) NULL,
    c32 nvarchar(500) NULL,
    c33 nvarchar(500) NULL,
    c34 nvarchar(500) NULL,
    c35 nvarchar(500) NULL,
    c36 nvarchar(500) NULL,
    c37 nvarchar(500) NULL,
    c38 nvarchar(500) NULL,
    c39 nvarchar(500) NULL,
    c40 nvarchar(500) NULL,
    c41 nvarchar(500) NULL,
    c42 nvarchar(500) NULL,
    c43 nvarchar(500) NULL,
    c44 nvarchar(500) NULL,
    c45 nvarchar(500) NULL,
    c46 nvarchar(500) NULL,
    c47 nvarchar(500) NULL,
    c48 nvarchar(500) NULL,
    c49 nvarchar(500) NULL,
    c50 nvarchar(500) NULL,
    CONSTRAINT PK_sap_export_row PRIMARY KEY (run_id, source_code, source_row)
);

-- typed result of cleanup + normalisation for each row that survived cleanup (a validation failure never drops the row)
CREATE TABLE stg.sap_fbl3n_line (
    run_id              nvarchar(40)  NOT NULL CONSTRAINT FK_fbl3n_run REFERENCES run.run (run_id),
    source_row          int           NOT NULL,
    gl                  int           NULL,
    profit_centre_raw   nvarchar(500) NULL,
    profit_centre       nvarchar(500) NOT NULL,
    amount_raw          nvarchar(500) NULL,
    amount_local        decimal(38,10) NULL,
    amount_status       varchar(12)   NOT NULL CONSTRAINT CK_fbl3n_amt CHECK (amount_status IN ('OK','BLANK','NOT_NUMERIC')),
    posting_date_raw    nvarchar(500) NULL,
    posting_date        date          NULL,
    date_error          nvarchar(200) NULL,
    company_code_raw    nvarchar(500) NULL,
    company_code        nvarchar(500) NULL,
    company_code_source varchar(8)    NOT NULL CONSTRAINT CK_fbl3n_ccs CHECK (company_code_source IN ('column','declared')),
    CONSTRAINT PK_sap_fbl3n_line PRIMARY KEY (run_id, source_row)
);

CREATE TABLE stg.sap_ke5z_line (
    run_id                   nvarchar(40)  NOT NULL CONSTRAINT FK_ke5z_run REFERENCES run.run (run_id),
    source_row               int           NOT NULL,
    gl                       int           NULL,
    profit_centre_raw        nvarchar(500) NULL,
    profit_centre            nvarchar(500) NOT NULL,
    amount_raw               nvarchar(500) NULL,
    amount_pclc              decimal(38,10) NULL,
    amount_status            varchar(12)   NOT NULL CONSTRAINT CK_ke5z_amt CHECK (amount_status IN ('OK','BLANK','NOT_NUMERIC')),
    company_code_raw         nvarchar(500) NULL,
    company_code             nvarchar(500) NULL,
    company_code_source      varchar(8)    NOT NULL CONSTRAINT CK_ke5z_ccs CHECK (company_code_source IN ('column','declared')),
    posting_period           nvarchar(20)  NULL,
    is_ke5z_gl_master_member bit           NULL,       -- set by usp_wf01_validate
    CONSTRAINT PK_sap_ke5z_line PRIMARY KEY (run_id, source_row)
);

-- keyed SUM by (GL, profit centre); amount_exact is the unrounded decimal sum, amount is round(amount_exact, 3) (D-091, output boundary)
CREATE TABLE calc.sap_aggregate (
    run_id        nvarchar(40)  NOT NULL CONSTRAINT FK_sap_agg_run REFERENCES run.run (run_id),
    source_code   varchar(5)    NOT NULL,
    gl            int           NOT NULL,
    profit_centre nvarchar(500) NOT NULL,
    amount_exact  decimal(38,10) NOT NULL,
    amount        decimal(28,3) NOT NULL,
    CONSTRAINT PK_sap_aggregate PRIMARY KEY (run_id, source_code, gl, profit_centre)
);

-- handoff to WF-0.2 (oracle AggregatedRecord); source_decision/validation_status per D-095
CREATE TABLE calc.sap_source_selection (
    run_id            nvarchar(40)  NOT NULL CONSTRAINT FK_sap_sel_run REFERENCES run.run (run_id),
    gl                int           NOT NULL,
    profit_centre     nvarchar(500) NOT NULL,
    source_code       varchar(5)    NOT NULL,
    amount            decimal(28,3) NOT NULL,
    expected_source   varchar(5)    NOT NULL,
    source_decision   varchar(30)   NOT NULL CONSTRAINT CK_sel_decision CHECK (source_decision IN ('AUTHORITATIVE_SOURCE_USED','EXCEPTION_PENDING')),
    validation_status varchar(10)   NOT NULL CONSTRAINT CK_sel_status CHECK (validation_status IN ('PASS','PENDING')),
    exception_code    varchar(60)   NULL,
    CONSTRAINT PK_sap_source_selection PRIMARY KEY (run_id, gl, profit_centre, source_code)
);
