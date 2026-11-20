-- V0016: WF-3 (Mapping + Currency + Budget Ingestion) durable staging, classification, currency
-- and budget tables.
--
-- Source of the shape: the EXECUTED Google WF-3 ("WF-3 - Mapping + Currency + Budget Ingestion
-- (Medreich MIS Phase 3)", workflow id Q8RyFZgmpwcUPJHe), its real execution payload
-- (M0-Baseline/snapshots/20261021T152346Z/raw_execution_payloads/execution_10113__WF-3.json,
-- n8n execution 10113, status=success, finished=true -- a REAL dynamic run, superseding the
-- design doc's stale "DYNAMIC N8N EXECUTION IS PENDING MANUAL RETEST" note) and
-- docs/migration/phase-5-wf3-offline.md.
--
-- OQ-P2-01 is carried forward, NOT resolved, exactly as WF-2 already does (docs/migration/
-- phase-4-wf2-offline.md Sec.2): calc.wf3_mapping stores the operational (BS_PL_WORKBOOK, PRIMARY
-- authority -- the executed workflow's own behaviour, evidenced in the oracle module docstring),
-- COA (ref.coa, enrichment) and REFERENCE_WORKBOOK_PL_TAB (the D-062-named tab, which the executed
-- run's own behaviour shows it did NOT actually consult) values side by side. No authority is
-- picked; both disagreement dimensions are logged as non-blocking findings.
--
-- WF-3 is independent of WF-1 and WF-2: its own stg.wf3_cell / calc.wf3_* tables, its own run
-- lifecycle (mis.usp_run_create, never reusing another workflow's run_id), no foreign key to any
-- calc.wf1_* or calc.wf2_* table. It re-derives the GL universe from RAW TB directly (the same
-- cells WF-1/WF-2 validate) rather than reading a "TB Current month" output tab, because no such
-- tab exists on-prem yet (WF-1's output-workbook writing is not implemented -- OQ-P1-02).
--
-- Tables live in ref/stg/calc per the project rule; the mis schema holds only usp_/fn_ objects.

-- ---- reference: the one client-approved GL exclusion (D-053) --------------------------------------------------------------------------------
-- The ONE controlled source of truth (config/project-config.json -> approved_gl_exclusions).
-- Never a generic escape hatch: a GL that is neither mapped nor listed here still resolves to
-- UNMAPPED and blocks (PL) or warns (BS).
CREATE TABLE ref.wf3_approved_exclusion (
    gl          int           NOT NULL CONSTRAINT PK_ref_wf3_exclusion PRIMARY KEY,
    description nvarchar(200) NOT NULL,
    reason      nvarchar(300) NOT NULL,
    status      varchar(24)   NOT NULL CONSTRAINT CK_ref_wf3_exclusion_status CHECK (status = 'EXCLUDED_BY_CLIENT'),
    source      nvarchar(300) NOT NULL
);
INSERT ref.wf3_approved_exclusion (gl, description, reason, status, source) VALUES
 (2799998, N'Cenvat Clearing 3G', N'Client confirmed GL will not be used (2026-09-01)', 'EXCLUDED_BY_CLIENT',
  N'MIS Google/config/project-config.json -> approved_gl_exclusions (D-053)');

-- ---- reference: Budget 26-27 template rows that are SUM-aggregate rollups --------------------------------------------------------------------
-- See services/mis_workbook_builder/mis_wf3_mapping.py's DEFAULT_SUBTOTAL_LABELS docstring: the
-- shared builder route returns cell VALUES only (openpyxl data_only=True), never formula text, so
-- is_subtotal is decided from this versioned, evidenced reference list rather than a live formula
-- read (a builder-image change was deliberately avoided, per the WF-3 directive Sec.6). Evidenced
-- 2026-10-27 against the real workbook's formulas: exactly these 5 labels cover the sheet's 9
-- `=SUM(...)` rows (Sub-Total occurs 5 times). If the client's Budget 26-27 template changes its
-- subtotal-row structure, this table must be re-verified -- it is not self-updating.
CREATE TABLE ref.wf3_budget_subtotal_label (
    label  nvarchar(100) NOT NULL CONSTRAINT PK_ref_wf3_subtotal_label PRIMARY KEY,
    source nvarchar(300) NOT NULL
);
INSERT ref.wf3_budget_subtotal_label (label, source) VALUES
 (N'Total Direct Sale',          N'Budget 26-27 row 16  =SUM(C3:C5)   evidenced 2026-10-27'),
 (N'Total IC Sale',              N'Budget 26-27 row 25  =SUM(C17:C22) evidenced 2026-10-27'),
 (N'Other operational income',   N'Budget 26-27 row 38  =SUM(C28:C37) evidenced 2026-10-27'),
 (N'Material Consumption',       N'Budget 26-27 row 45  =SUM(C42:C44) evidenced 2026-10-27'),
 (N'Sub-Total',                  N'Budget 26-27 rows 59/73/79/88/95  =SUM(...)  evidenced 2026-10-27');

-- ---- staged source matrix (RAW_TB + BUDGET -- WF-3 is the first WF-1/WF-2-family phase that
--      genuinely needs both sheets from the shared builder's response) ------------------------------------------------------------------------
CREATE TABLE stg.wf3_cell (
    run_id      nvarchar(40)  NOT NULL CONSTRAINT FK_wf3_cell_run REFERENCES run.run (run_id),
    source_code varchar(10)   NOT NULL CONSTRAINT CK_wf3_cell_source CHECK (source_code IN ('RAW_TB','BUDGET')),
    row_no      int           NOT NULL,
    col_no      int           NOT NULL,
    value_text  nvarchar(400) NOT NULL,
    CONSTRAINT PK_wf3_cell PRIMARY KEY (run_id, source_code, row_no, col_no)
) WITH (DATA_COMPRESSION = PAGE);

-- ---- one row per DISTINCT GL (first occurrence wins; same dedup rule as calc.wf2_line) --------------------------------------------------------
CREATE TABLE calc.wf3_line (
    run_id        nvarchar(40)  NOT NULL CONSTRAINT FK_wf3_line_run REFERENCES run.run (run_id),
    gl            int           NOT NULL,
    row_no        int           NOT NULL,
    gl_class      char(2)       NOT NULL CONSTRAINT CK_wf3_line_class CHECK (gl_class IN ('BS','PL')),
    short_text    nvarchar(200) NULL,
    crcy          nvarchar(10)  NULL,
    company_total decimal(19,4) NOT NULL,             -- = bal_carryforward + debit - credit
    excluded      bit           NOT NULL CONSTRAINT DF_wf3_line_excluded DEFAULT 0,
    CONSTRAINT PK_wf3_line PRIMARY KEY (run_id, gl),
    CONSTRAINT UQ_wf3_line_row UNIQUE (run_id, row_no)
) WITH (DATA_COMPRESSION = ROW);

-- ---- triple-carry classification: operational (PRIMARY, decides MAPPED/UNMAPPED) + COA
--      (PL-only enrichment) + REFERENCE_WORKBOOK_PL_TAB (PL-only, OQ-P2-01 carry). Neither
--      enrichment layer ever overrides the operational value. ---------------------------------------------------------------------------------
CREATE TABLE calc.wf3_mapping (
    run_id                    nvarchar(40)  NOT NULL,
    gl                        int           NOT NULL,
    mapping_status            varchar(12)   NOT NULL CONSTRAINT CK_wf3_mapping_status CHECK (mapping_status IN ('MAPPED','UNMAPPED')),
    operational_main_grouping nvarchar(100) NULL,               -- BS_PL_WORKBOOK, verbatim
    operational_grouping      nvarchar(100) NULL,
    coa_status                varchar(12)   NULL CONSTRAINT CK_wf3_mapping_coa_status CHECK (coa_status IN ('PRESENT','NOT_IN_COA')),
    coa_main_grouping         nvarchar(100) NULL,               -- ref.coa, verbatim; PL only
    coa_grouping              nvarchar(100) NULL,
    reference_main_grouping   nvarchar(100) NULL,               -- REFERENCE_WORKBOOK_PL_TAB, verbatim; PL only
    reference_grouping        nvarchar(100) NULL,
    authority_disagreement    bit           NOT NULL CONSTRAINT DF_wf3_mapping_auth_disagree DEFAULT 0,  -- operational vs COA
    oq_p2_01_disagreement     bit           NOT NULL CONSTRAINT DF_wf3_mapping_oq_disagree DEFAULT 0,     -- operational vs REFERENCE_WORKBOOK_PL_TAB
    CONSTRAINT PK_wf3_mapping PRIMARY KEY (run_id, gl),
    CONSTRAINT FK_wf3_mapping_line FOREIGN KEY (run_id, gl) REFERENCES calc.wf3_line (run_id, gl)
);

-- ---- currency conversion, one row per included GL -----------------------------------------------------------------------------------------
CREATE TABLE calc.wf3_currency (
    run_id         nvarchar(40)   NOT NULL,
    gl             int            NOT NULL,
    source_currency varchar(10)   NOT NULL CONSTRAINT DF_wf3_currency_src DEFAULT 'INR',
    amount_inr     decimal(19,4)  NULL,
    fx_rate        decimal(19,6)  NOT NULL,
    amount_usd     decimal(19,2)  NULL,
    status         varchar(24)    NOT NULL CONSTRAINT CK_wf3_currency_status
                       CHECK (status IN ('OK','MISSING_AMOUNT','INVALID_AMOUNT','ALREADY_USD','UNKNOWN_SOURCE_CURRENCY','FX_RATE_INVALID')),
    CONSTRAINT PK_wf3_currency PRIMARY KEY (run_id, gl),
    CONSTRAINT FK_wf3_currency_line FOREIGN KEY (run_id, gl) REFERENCES calc.wf3_line (run_id, gl)
) WITH (DATA_COMPRESSION = ROW);

-- ---- normalised budget, one row per MIS-line x period cell (D-054 join_eligible / is_subtotal) ------------------------------------------------
CREATE TABLE calc.wf3_budget_cell (
    run_id         nvarchar(40)   NOT NULL CONSTRAINT FK_wf3_budget_run REFERENCES run.run (run_id),
    row_no         int            NOT NULL,
    period_index   tinyint        NOT NULL,          -- 0..16, column order C..S
    period         nvarchar(20)   NOT NULL,
    mis_line       nvarchar(200)  NOT NULL,           -- '' when the source label is blank
    company_code   varchar(10)    NOT NULL CONSTRAINT DF_wf3_budget_cocd DEFAULT '1000',
    amount_inr_lakh decimal(19,6) NULL,
    is_subtotal    bit            NOT NULL,
    join_eligible  bit            NOT NULL,
    status         varchar(16)    NOT NULL CONSTRAINT CK_wf3_budget_status
                       CHECK (status IN ('OK','ZERO','BLANK_BUDGET','NEGATIVE_BUDGET','TEXT_BUDGET')),
    CONSTRAINT PK_wf3_budget_cell PRIMARY KEY (run_id, row_no, period_index)
) WITH (DATA_COMPRESSION = PAGE);

-- ---- WF-3 result header --------------------------------------------------------------------------------------------------------------------
CREATE TABLE calc.wf3_result (
    run_id                       nvarchar(40)  NOT NULL CONSTRAINT PK_wf3_result PRIMARY KEY
                                     CONSTRAINT FK_wf3_result_run REFERENCES run.run (run_id),
    reporting_period             nvarchar(40)  NOT NULL,
    config_version               nvarchar(40)  NULL,
    raw_tb_source_sheet          nvarchar(120) NOT NULL,
    budget_source_sheet          nvarchar(120) NOT NULL,
    source_file                  nvarchar(400) NULL,
    source_sha256                char(64)      NULL,
    source_kind                  varchar(24)   NOT NULL CONSTRAINT CK_wf3_result_source_kind
                                     CHECK (source_kind IN ('SAP_EXPORT','CLIENT_WORKBOOK','FIXTURE','REFERENCE_WORKBOOK')),
    wf2_contract_ok               varchar(40)   NOT NULL CONSTRAINT DF_wf3_result_wf2
                                     DEFAULT 'NOT_APPLICABLE_ON_PREM_INDEPENDENT_BUILD',
    raw_tb_gl_count               int           NULL,
    bs_gl_count                   int           NULL,
    pl_gl_count                   int           NULL,
    duplicate_gl_count            int           NULL,
    fractional_gl_count           int           NULL,
    excluded_gl_count             int           NULL,
    exclusion_config_valid        bit           NULL,
    unmapped_pl_gl_count          int           NULL,
    unmapped_bs_gl_count          int           NULL,
    authority_disagreement_count  int           NULL,
    oq_p2_01_disagreement_count   int           NULL,
    gl_3104000_present            bit           NULL,
    gl_3104000_ok                 bit           NULL,
    fx_source                     varchar(24)   NULL,
    fx_rate                       decimal(19,6) NULL,
    fx_rate_type                  varchar(24)   NULL,
    fx_rate_ok                    bit           NULL,
    currency_error_count          int           NULL,
    budget_source_rows            int           NULL,
    budget_normalized_rows        int           NULL,
    budget_join_eligible_rows     int           NULL,
    budget_subtotal_rows          int           NULL,
    budget_duplicate_key_count    int           NULL,
    budget_conflicting_key_count  int           NULL,
    status                        varchar(20)   NULL CONSTRAINT CK_wf3_result_status
                                     CHECK (status IN ('PENDING','RUNNING','PASS','PASS_WITH_WARNINGS','FAIL')),
    created_utc                   datetime2(3)  NOT NULL CONSTRAINT DF_wf3_result_utc DEFAULT SYSUTCDATETIME()
);

-- ---- the LOCKED POC FX configuration, stored centrally (never a literal in a procedure) -------------------------------------------------------
-- Matches the executed Google WF-3 exactly: fx_source=POC_STATIC, fx_rate=93.68, fx_rate_type=
-- TT_SELL, direction="USD = INR / rate" (divide, never multiply). MIS Google/docs/n8n/
-- 03-wf3-design.md Sec.7 ("POC FX methodology -- LOCKED").
INSERT ref.parameter (param_name, param_value, source, approved_by, note) VALUES
 ('wf3_fx_source',     N'POC_STATIC', N'MIS Google/docs/n8n/03-wf3-design.md Sec.7 (LOCKED)', N'LOCKED - POC decision', N'one controlled point; the engine reads this, never a hard-coded 93.68'),
 ('wf3_fx_rate',       N'93.68',      N'MIS Google/docs/n8n/03-wf3-design.md Sec.7 (LOCKED)', N'LOCKED - POC decision', N'USD/INR TT SELL; validated > 0 before every use; no fallback on invalid'),
 ('wf3_fx_rate_type',  N'TT_SELL',    N'MIS Google/docs/n8n/03-wf3-design.md Sec.7 (LOCKED)', N'LOCKED - POC decision', NULL),
 ('wf3_fx_pair',       N'USD/INR',    N'MIS Google/docs/n8n/03-wf3-design.md Sec.7 (LOCKED)', N'LOCKED - POC decision', NULL);
