-- V0013: WF-1 (Inputs) durable staging, validation findings and reconciliation.
--
-- Division of responsibility, matching how WF-0 already works in this project:
--   * reading the source workbook and running the 15 STRUCTURAL checks happens in the builder
--     service (services/mis_workbook_builder/mis_wf1_inputs.py), exactly as WF-0's structural work
--     lives in mis_wf0_raw_tb.py. Prefix-tolerant label matching and matrix geometry are natural
--     there and awkward in T-SQL.
--   * SQL owns the durable state and the business ARITHMETIC: typed lines, the per-profit-centre
--     split, the reconciliation against the approved INR 100 tolerance, findings and run lineage.
--   * n8n orchestrates only.
--
-- Source of the geometry and rules: the EXECUTED Google WF-1 (`validate` + `Load Config` Code nodes
-- in M0-Baseline/snapshots/20261021T152346Z/definitions/WF-1__1ztywnj2bwbRLtUb.json), corroborated
-- by MIS Google/config/project-config.json raw_tb_structure / budget_structure.
--
-- Tables live in stg/calc per the project rule; the mis schema holds only usp_/fn_ objects.

-- ---- staged source matrices ------------------------------------------------------------------------------------------------------------
-- One row per non-blank source cell, so the exact matrix can be replayed and audited. Blank cells
-- are NOT stored; absence means blank, which is how the executed JS treats them.
CREATE TABLE stg.wf1_cell (
    run_id      nvarchar(40) NOT NULL CONSTRAINT FK_wf1_cell_run REFERENCES run.run (run_id),
    source_code varchar(10)  NOT NULL CONSTRAINT CK_wf1_cell_source CHECK (source_code IN ('RAW_TB','BUDGET')),
    row_no      int          NOT NULL,
    col_no      int          NOT NULL,
    value_text  nvarchar(400) NOT NULL,
    CONSTRAINT PK_wf1_cell PRIMARY KEY (run_id, source_code, row_no, col_no)
) WITH (DATA_COMPRESSION = PAGE);

-- ---- the 15 structural checks, as reported by the builder -------------------------------------------------------------------------------
CREATE TABLE calc.wf1_check (
    run_id      nvarchar(40) NOT NULL CONSTRAINT FK_wf1_check_run REFERENCES run.run (run_id),
    check_order tinyint      NOT NULL,
    check_name  varchar(60)  NOT NULL,
    ok          bit          NOT NULL,
    detail      nvarchar(400) NULL,
    CONSTRAINT PK_wf1_check PRIMARY KEY (run_id, check_name),
    CONSTRAINT UQ_wf1_check_order UNIQUE (run_id, check_order)
);

-- ---- typed RAW TB lines (columns B..M) ---------------------------------------------------------------------------------------------------
-- gl_class is derived with the EXECUTED rule: gl < 2999999 -> 'BS', else 'PL'. GL 2999999 is PL,
-- matching the workbook formula IF($D<2999999,"BS","PL"). phase1/validate.py would leave 2999999 in
-- neither bucket; the executed rule governs.
CREATE TABLE calc.wf1_raw_tb_line (
    run_id              nvarchar(40)  NOT NULL CONSTRAINT FK_wf1_line_run REFERENCES run.run (run_id),
    row_no              int           NOT NULL,
    nature              nvarchar(20)  NULL,          -- B (regenerated formula in the output)
    cocd                nvarchar(10)  NULL,          -- C
    gl                  int           NOT NULL,      -- D, the data-presence anchor
    short_text          nvarchar(200) NULL,          -- E
    crcy                nvarchar(10)  NULL,          -- F
    bal_carryforward    decimal(19,4) NULL,          -- G
    debit_rept_period   decimal(19,4) NULL,          -- H
    credit_report_per   decimal(19,4) NULL,          -- I
    accumulated_balance decimal(19,4) NULL,          -- J
    total_k             decimal(19,4) NULL,          -- K = G + H - I
    total_from_tbcm     decimal(19,4) NULL,          -- L (carried as-is)
    difference_m        decimal(19,4) NULL,          -- M = J - K
    gl_class            char(2)       NOT NULL CONSTRAINT CK_wf1_line_class CHECK (gl_class IN ('BS','PL')),
    CONSTRAINT PK_wf1_raw_tb_line PRIMARY KEY (run_id, row_no),
    CONSTRAINT UQ_wf1_raw_tb_line_gl UNIQUE (run_id, gl)
) WITH (DATA_COMPRESSION = ROW);

-- ---- the 15 profit-centre amounts per line (N..AB), normalised ---------------------------------------------------------------------------
CREATE TABLE calc.wf1_raw_tb_unit (
    run_id        nvarchar(40) NOT NULL,
    row_no        int          NOT NULL,
    profit_centre varchar(10)  NOT NULL,
    position_no   tinyint      NOT NULL,             -- 1..15, the N..AB order
    amount        decimal(19,4) NOT NULL,
    CONSTRAINT PK_wf1_raw_tb_unit PRIMARY KEY (run_id, row_no, profit_centre),
    CONSTRAINT FK_wf1_unit_line FOREIGN KEY (run_id, row_no) REFERENCES calc.wf1_raw_tb_line (run_id, row_no)
) WITH (DATA_COMPRESSION = ROW);

-- ---- reconciliation, one row per RAW TB line ---------------------------------------------------------------------------------------------
-- variance_inr reproduces column AC: 0 for BS rows, else SUM(N:AB) - K. It is in RUPEES, so the
-- approved INR 100 tolerance applies directly with no lakh conversion. tolerance_inr and policy_id
-- are stored per row so the evidence records WHICH policy version judged it.
CREATE TABLE calc.wf1_reconciliation (
    run_id        nvarchar(40)  NOT NULL,
    row_no        int           NOT NULL,
    gl            int           NOT NULL,
    gl_class      char(2)       NOT NULL,
    unit_sum_inr  decimal(19,4) NOT NULL,
    total_k_inr   decimal(19,4) NOT NULL,
    variance_inr  decimal(19,4) NOT NULL,
    tolerance_inr decimal(19,6) NOT NULL,
    policy_id     int           NULL,
    within_tolerance bit        NOT NULL,
    CONSTRAINT PK_wf1_reconciliation PRIMARY KEY (run_id, row_no),
    CONSTRAINT FK_wf1_recon_line FOREIGN KEY (run_id, row_no) REFERENCES calc.wf1_raw_tb_line (run_id, row_no)
) WITH (DATA_COMPRESSION = ROW);

-- ---- WF-1 result header ------------------------------------------------------------------------------------------------------------------
CREATE TABLE calc.wf1_result (
    run_id             nvarchar(40)  NOT NULL CONSTRAINT PK_wf1_result PRIMARY KEY
                           CONSTRAINT FK_wf1_result_run REFERENCES run.run (run_id),
    reporting_period   nvarchar(40)  NOT NULL,
    config_version     nvarchar(40)  NULL,
    raw_tb_source_sheet nvarchar(120) NOT NULL,
    budget_source_sheet nvarchar(120) NOT NULL,
    source_file        nvarchar(400) NULL,
    source_sha256      char(64)      NULL,
    source_kind        varchar(24)   NOT NULL CONSTRAINT CK_wf1_result_source_kind
                           CHECK (source_kind IN ('SAP_EXPORT','FIXTURE','REFERENCE_WORKBOOK')),
    raw_last_row       int           NULL,
    raw_data_rows      int           NULL,
    budget_last_row    int           NULL,
    budget_data_rows   int           NULL,
    bs_count           int           NULL,
    pl_count           int           NULL,
    validation_ok      bit           NULL,
    recon_breach_count int           NULL,
    worst_abs_variance_inr decimal(19,4) NULL,
    status             varchar(12)   NULL CONSTRAINT CK_wf1_result_status
                           CHECK (status IN ('PENDING','RUNNING','PASS','REVIEW','FAIL')),
    created_utc        datetime2(3)  NOT NULL CONSTRAINT DF_wf1_result_utc DEFAULT SYSUTCDATETIME()
);

-- source_kind is deliberately NOT NULL with no default: a run must declare whether it was fed a
-- real SAP export, a labelled fixture, or the client reference workbook, so fixture-based results
-- can never be mistaken for real-data validation.
