-- V0020: WF-5 (Plant-Level MIS Engine) reference data + durable staging/calc tables.
--
-- Source of the shape: the EXECUTED Google WF-5 ("WF-5 - Plant-Level MIS Engine (Medreich MIS
-- Phase 5)", workflow id ygBkKMIQE7ioyLUj, M0-Baseline/snapshots/20261021T152346Z/
-- raw_execution_payloads/execution_10115__WF-5.json, n8n execution 10115, status=success) and
-- MIS Google/phase1/wf5_logic.py / config/wf5-config.json (the Google oracle/config this is
-- ported from -- see services/mis_workbook_builder/mis_wf5_reporting.py / wf5_report_config.json).
--
-- WF-5 is independent of WF-1/WF-2/WF-3/WF-4: its own stg.wf5_cmpl_cell / calc.wf5_* tables, its
-- own run lifecycle, no foreign key to any calc.wf1_*/calc.wf2_*/calc.wf3_*/calc.wf4_* table. Its
-- ONE upstream input is the latest VALIDATED WF-4 output workbook's own "Current Month PL" tab,
-- consumed READ-ONLY (never modified -- CLAUDE.md Sec.8 / reconciliation check R5) and re-staged
-- here as this phase's own copy, the same "own copy of shared logic" convention WF-2/WF-3/WF-4
-- already each follow.
--
-- Tables live in ref/stg/calc per the project rule; the mis schema holds only usp_/fn_ objects.
--
-- The 15-profit-centre order already has an APPROVED reference table (ref.approved_profit_centre,
-- V0004) -- WF-5 reuses it for the FIXED on-prem unit-column position (Current Month PL's
-- unit-first column is always L, same convention as WF-4's own Current Month PL writer), rather
-- than re-deriving a dynamic header scan in SQL. The Python oracle (mis_wf5_reporting.py) still
-- independently re-validates the profit-centre header guard (BUG-1: a header is accepted only if
-- it is a 3-5 digit numeric code) before staging, as a defensive, no-trust-the-caller check.

-- ---- reference: plant-column model (profit-centre -> plant column; GENERATED from -------------
--      wf5_report_config.json by sql/tools/gen_mis_wf5_reference.py, R__16) ----------------------
CREATE TABLE ref.wf5_plant_column (
    plant_column_code varchar(10)  NOT NULL CONSTRAINT PK_ref_wf5_plant_column PRIMARY KEY,
    label              nvarchar(60) NOT NULL,
    column_group       varchar(10) NOT NULL CONSTRAINT CK_ref_wf5_plant_column_group CHECK (column_group IN ('MFG','RD','CO','OTHER')),
    poc_validated      bit         NOT NULL CONSTRAINT DF_ref_wf5_plant_column_poc DEFAULT 0,
    display_order      int         NOT NULL,
    CONSTRAINT UQ_ref_wf5_plant_column_order UNIQUE (display_order)
);

CREATE TABLE ref.wf5_plant_column_member (
    plant_column_code varchar(10) NOT NULL CONSTRAINT FK_ref_wf5_pcm_column REFERENCES ref.wf5_plant_column (plant_column_code),
    profit_centre      varchar(10) NOT NULL,
    CONSTRAINT PK_ref_wf5_plant_column_member PRIMARY KEY (plant_column_code, profit_centre)
);

-- ---- reference: computation-line fold definitions (income / mfg-expense / support / depreciation)
--      one row per line KEY; `term`/`grouping` child tables express the SUMIFS-equivalent fold,
--      including `other_income`'s cross-section fold into "Non Operational Income" (a term with
--      NO grouping rows means "whole main grouping, no Grouping filter"). -------------------------
CREATE TABLE ref.wf5_line_fold (
    line_key     varchar(40)   NOT NULL CONSTRAINT PK_ref_wf5_line_fold PRIMARY KEY,
    label        nvarchar(100) NOT NULL,
    sign         smallint      NOT NULL CONSTRAINT CK_ref_wf5_line_fold_sign CHECK (sign IN (-1, 1)),
    client_facing bit          NOT NULL CONSTRAINT DF_ref_wf5_line_fold_cf DEFAULT 1
);

CREATE TABLE ref.wf5_line_fold_term (
    line_key     varchar(40)  NOT NULL CONSTRAINT FK_ref_wf5_term_line REFERENCES ref.wf5_line_fold (line_key),
    term_seq     int          NOT NULL,
    main_grouping nvarchar(60) NOT NULL,
    CONSTRAINT PK_ref_wf5_line_fold_term PRIMARY KEY (line_key, term_seq)
);

CREATE TABLE ref.wf5_line_fold_grouping (
    line_key      varchar(40)   NOT NULL,
    term_seq      int           NOT NULL,
    grouping_name nvarchar(100) NOT NULL,
    CONSTRAINT PK_ref_wf5_line_fold_grouping PRIMARY KEY (line_key, term_seq, grouping_name),
    CONSTRAINT FK_ref_wf5_fold_grouping_term FOREIGN KEY (line_key, term_seq) REFERENCES ref.wf5_line_fold_term (line_key, term_seq)
);

-- ---- reference: the two client-facing report row structures (D-066) + the subtotal/rollup/kpi
--      definitions that back them. `kind`: header|detail|na|subtotal|rollup|pct (Operating
--      Statement) / header|na|ref_os|ref_os_key (Plant-wise P&L). --------------------------------
CREATE TABLE ref.wf5_os_row (
    seq                 int           NOT NULL CONSTRAINT PK_ref_wf5_os_row PRIMARY KEY,
    kind                varchar(12)   NOT NULL CONSTRAINT CK_ref_wf5_os_row_kind CHECK (kind IN ('header','detail','na','subtotal','rollup','pct')),
    line_key            varchar(40)   NULL,
    label               nvarchar(100) NOT NULL,
    obr                 varchar(20)   NULL,
    na_if_any_member_na bit           NOT NULL CONSTRAINT DF_ref_wf5_os_row_naif DEFAULT 0,
    is_pct              bit           NOT NULL CONSTRAINT DF_ref_wf5_os_row_pct DEFAULT 0
);

CREATE TABLE ref.wf5_pl_row (
    seq      int           NOT NULL CONSTRAINT PK_ref_wf5_pl_row PRIMARY KEY,
    kind     varchar(12)   NOT NULL CONSTRAINT CK_ref_wf5_pl_row_kind CHECK (kind IN ('header','na','ref_os','ref_os_key')),
    line_key varchar(40)   NULL,
    os_key   varchar(40)   NULL,
    label    nvarchar(100) NOT NULL,
    obr      varchar(20)   NULL
);

CREATE TABLE ref.wf5_subtotal_member (
    parent_key varchar(40) NOT NULL,
    seq        int         NOT NULL,
    member_key varchar(40) NOT NULL,
    CONSTRAINT PK_ref_wf5_subtotal_member PRIMARY KEY (parent_key, seq)
);

CREATE TABLE ref.wf5_rollup_formula (
    line_key    varchar(40)   NOT NULL CONSTRAINT PK_ref_wf5_rollup_formula PRIMARY KEY,
    formula_text nvarchar(200) NOT NULL
);

CREATE TABLE ref.wf5_kpi (
    line_key varchar(40) NOT NULL CONSTRAINT PK_ref_wf5_kpi PRIMARY KEY,
    num_key  varchar(40) NOT NULL,
    den_key  varchar(40) NOT NULL
);

-- ---- reference: the forensic manual-adjustment register + OBR-10/OBR-11 function-reclass -------
--      carry-forward (DISCLOSED in WF-5 Review, never applied to a calculation). -----------------
CREATE TABLE ref.wf5_manual_adjustment_register (
    entry_id       varchar(10)   NOT NULL CONSTRAINT PK_ref_wf5_register PRIMARY KEY,
    cells          nvarchar(200) NOT NULL,
    what           nvarchar(400) NOT NULL,
    adj_class      varchar(10)   NOT NULL,
    amount_lakh    decimal(19,4) NULL,
    wf5_treatment  nvarchar(400) NOT NULL,
    review_category varchar(30) NOT NULL,
    obr            varchar(20)   NULL
);

CREATE TABLE ref.wf5_function_reclass (
    obr           varchar(20)   NOT NULL CONSTRAINT PK_ref_wf5_function_reclass PRIMARY KEY,
    gl            int           NOT NULL,
    company_code  varchar(10)   NOT NULL,
    short_text    nvarchar(100) NOT NULL,
    from_function varchar(10)   NOT NULL,
    to_function   varchar(10)   NOT NULL,
    amount_lakh   decimal(19,4) NOT NULL,
    effect        nvarchar(200) NOT NULL
);

-- ---- staged source matrix: the embedded, READ-ONLY copy of the upstream WF-4 "Current Month PL"
--      tab (one cell per row/col, mirrors stg.wf4_cell's shape). ----------------------------------
CREATE TABLE stg.wf5_cmpl_cell (
    run_id     nvarchar(40)  NOT NULL CONSTRAINT FK_wf5_cell_run REFERENCES run.run (run_id),
    row_no     int           NOT NULL,
    col_no     int           NOT NULL,
    value_text nvarchar(400) NULL,
    CONSTRAINT PK_wf5_cmpl_cell PRIMARY KEY (run_id, row_no, col_no)
) WITH (DATA_COMPRESSION = PAGE);

-- ---- one row per GL as carried in Current Month PL (already-classified: Main grouping / Grouping
--      are the WF-4 operational classification, carried through VERBATIM, never re-derived). ------
CREATE TABLE calc.wf5_line (
    run_id             nvarchar(40)  NOT NULL CONSTRAINT FK_wf5_line_run REFERENCES run.run (run_id),
    gl                 int           NOT NULL,
    row_no             int           NOT NULL,
    company_code       int           NOT NULL,
    short_text         nvarchar(200) NULL,
    main_grouping      nvarchar(60)  NOT NULL,
    grouping_name      nvarchar(100) NOT NULL,
    sgna_lakh          decimal(19,6) NOT NULL,
    manufacturing_lakh decimal(19,6) NOT NULL,
    rd_lakh            decimal(19,6) NOT NULL,
    tbl_lakh           decimal(19,6) NOT NULL,
    diff_lakh          decimal(19,6) NOT NULL,
    total_lakh         decimal(19,6) NOT NULL,
    CONSTRAINT PK_wf5_line PRIMARY KEY (run_id, gl),
    CONSTRAINT UQ_wf5_line_row UNIQUE (run_id, row_no)
) WITH (DATA_COMPRESSION = ROW);

CREATE TABLE calc.wf5_unit (
    run_id        nvarchar(40)  NOT NULL,
    gl            int           NOT NULL,
    profit_centre varchar(10)   NOT NULL,
    amount_lakh   decimal(19,6) NOT NULL,
    CONSTRAINT PK_wf5_unit PRIMARY KEY (run_id, gl, profit_centre),
    CONSTRAINT FK_wf5_unit_line FOREIGN KEY (run_id, gl) REFERENCES calc.wf5_line (run_id, gl)
) WITH (DATA_COMPRESSION = ROW);

-- ---- profit-centre -> plant-column partition diagnostics (R3's own basis, and the hard-fail
--      "every profit centre covered exactly once" guard). ----------------------------------------
CREATE TABLE calc.wf5_partition_check (
    run_id        nvarchar(40) NOT NULL CONSTRAINT FK_wf5_partition_run REFERENCES run.run (run_id),
    profit_centre varchar(10)  NOT NULL,
    column_count  int          NOT NULL,
    CONSTRAINT PK_wf5_partition_check PRIMARY KEY (run_id, profit_centre)
);

-- ---- Operating Statement computed results (DETAIL/SUBTOTAL/ROLLUP/PCT rows; NULL = N/A, never
--      a fabricated 0). One row per (line_key, plant_column); the Total column is `calc.wf5_os_total`.
CREATE TABLE calc.wf5_os_result (
    run_id             nvarchar(40)  NOT NULL CONSTRAINT FK_wf5_os_result_run REFERENCES run.run (run_id),
    line_key           varchar(40)   NOT NULL,
    plant_column_code  varchar(10)   NOT NULL,
    amount_lakh        decimal(19,6) NULL,
    CONSTRAINT PK_wf5_os_result PRIMARY KEY (run_id, line_key, plant_column_code)
);

CREATE TABLE calc.wf5_os_total (
    run_id     nvarchar(40)  NOT NULL CONSTRAINT FK_wf5_os_total_run REFERENCES run.run (run_id),
    line_key   varchar(40)   NOT NULL,
    total_lakh decimal(19,6) NULL,
    is_na      bit           NOT NULL,
    CONSTRAINT PK_wf5_os_total PRIMARY KEY (run_id, line_key)
);

-- ---- Plant-wise P&L computed results (a pure re-presentation of the Operating Statement). -------
CREATE TABLE calc.wf5_pl_result (
    run_id             nvarchar(40)  NOT NULL CONSTRAINT FK_wf5_pl_result_run REFERENCES run.run (run_id),
    line_key           varchar(40)   NOT NULL,
    plant_column_code  varchar(10)   NOT NULL,
    amount_lakh        decimal(19,6) NULL,
    CONSTRAINT PK_wf5_pl_result PRIMARY KEY (run_id, line_key, plant_column_code)
);

CREATE TABLE calc.wf5_pl_total (
    run_id     nvarchar(40)  NOT NULL CONSTRAINT FK_wf5_pl_total_run REFERENCES run.run (run_id),
    line_key   varchar(40)   NOT NULL,
    total_lakh decimal(19,6) NULL,
    is_na      bit           NOT NULL,
    CONSTRAINT PK_wf5_pl_total PRIMARY KEY (run_id, line_key)
);

-- ---- pivot reconciliation (R4's basis -- the genuine native pivot itself is authored into the
--      output workbook by the builder from this SAME staged data, not by SQL). --------------------
CREATE TABLE calc.wf5_pivot_check (
    run_id           nvarchar(40)  NOT NULL CONSTRAINT FK_wf5_pivot_run REFERENCES run.run (run_id),
    profit_centre    varchar(10)   NOT NULL,
    pivot_total_lakh decimal(19,6) NOT NULL,
    cmpl_total_lakh  decimal(19,6) NOT NULL,
    diff_lakh        decimal(19,6) NOT NULL,
    within_tolerance bit           NOT NULL,
    CONSTRAINT PK_wf5_pivot_check PRIMARY KEY (run_id, profit_centre)
);

-- ---- reconciliation R1..R6 (classify, never force). ----------------------------------------------
CREATE TABLE calc.wf5_reconciliation (
    run_id     nvarchar(40)   NOT NULL CONSTRAINT FK_wf5_recon_run REFERENCES run.run (run_id),
    control_id varchar(4)     NOT NULL,
    check_name nvarchar(300)  NOT NULL,
    lhs        decimal(19,4)  NULL,
    rhs        decimal(19,4)  NULL,
    diff       decimal(19,4)  NULL,
    ok         bit            NOT NULL,
    hard_fail  bit            NOT NULL,
    note       nvarchar(1000) NULL,
    CONSTRAINT PK_wf5_reconciliation PRIMARY KEY (run_id, control_id)
);

-- ---- WF-5 Review -- the audit trail (every forensic register entry + every reconciliation
--      outcome + every structural/scope disclosure, classified, never hidden). ---------------------
CREATE TABLE calc.wf5_review (
    run_id           nvarchar(40)   NOT NULL CONSTRAINT FK_wf5_review_run REFERENCES run.run (run_id),
    control_id       varchar(10)    NOT NULL,
    category         varchar(30)    NOT NULL,
    report           nvarchar(100)  NOT NULL,
    plant            nvarchar(60)   NOT NULL,
    line             nvarchar(300)  NOT NULL,
    gl               int            NULL,
    auto_amount      decimal(19,4)  NULL,
    client_amount    decimal(19,4)  NULL,
    variance         decimal(19,4)  NULL,
    source_class     nvarchar(80)   NOT NULL,
    explanation      nvarchar(1500) NOT NULL,
    action_required  nvarchar(300)  NOT NULL,
    poc_status       varchar(30)    NOT NULL,
    CONSTRAINT PK_wf5_review PRIMARY KEY (run_id, control_id)
);

-- ---- WF-5 result header ---------------------------------------------------------------------------
CREATE TABLE calc.wf5_result (
    run_id                nvarchar(40)  NOT NULL CONSTRAINT PK_wf5_result PRIMARY KEY
                             CONSTRAINT FK_wf5_result_run REFERENCES run.run (run_id),
    reporting_period      nvarchar(40)  NOT NULL,
    wf4_output_file        nvarchar(400) NULL,
    wf4_output_sha256      char(64)      NULL,
    pl_fact_count          int           NULL,
    partition_ok           bit           NULL,
    reconciled             bit           NULL,
    hard_fail_count        int           NULL,
    warning_count          int           NULL,
    business_validated     bit           NOT NULL CONSTRAINT DF_wf5_result_bv DEFAULT 0,
    output_file_name       nvarchar(200) NULL,
    output_sha256          char(64)      NULL,
    output_bytes           bigint        NULL,
    output_published       bit           NOT NULL CONSTRAINT DF_wf5_result_pub DEFAULT 0,
    content_audit_passed    bit          NULL,
    content_audit_evidence_path nvarchar(400) NULL,
    status                 varchar(20)   NULL CONSTRAINT CK_wf5_result_status
                             CHECK (status IN ('PENDING','RUNNING','PASS','PASS_WITH_WARNINGS','FAIL')),
    created_utc            datetime2(3)  NOT NULL CONSTRAINT DF_wf5_result_utc DEFAULT SYSUTCDATETIME(),
    finished_utc           datetime2(3)  NULL
);
