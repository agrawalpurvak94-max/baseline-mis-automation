-- V0015: WF-2 (TB Current month) durable staging, classification and reconciliation.
--
-- Source of the shape: the EXECUTED Google WF-2 ("WF-2-TBCM (Final Medreich MIS Phase 2)", tested
-- + LOCKED 2026-08-31, MIS Google/docs/n8n/02-wf2-design.md AS-BUILT section) -- per-GL nature,
-- COA-style classification (Main grouping / Grouping), mapping status, the INR-100 per-GL
-- reconciliation, and the PASS/WARN/FAIL status contract.
--
-- ONE deliberate departure from the executed workflow: OQ-P2-01 (which source governs PL
-- classification) is UNRESOLVED (docs/migration/phase-2-reference-foundation.md Sec.5;
-- docs/migration/phase-4-wf2-offline.md Sec.2). The executed Google WF-2 used COA (the BS_PL
-- family) exclusively -- but that predates the 80-GL conflict's discovery. Rather than carry that
-- single-authority choice into a schema that could silently decide an open business question, both
-- `ref.pl_bs_mapping` authorities are read and stored side by side per GL here, exactly as Phase 2
-- already carries both (neither `ref.ref_version` row is active). No row is invented, no authority
-- is picked.
--
-- WF-2 is independent of WF-1: its own stg.wf2_cell / calc.wf2_* tables, its own run lifecycle. It
-- re-parses the RAW TB workbook via the EXISTING stateless builder route
-- (POST /v1/phases/mis_wf1_inputs/validate) rather than reading WF-1's calc.wf1_* tables or sharing
-- a run_id with it -- so this migration adds no foreign key to any WF-1 table.
--
-- Tables live in stg/calc per the project rule; the mis schema holds only usp_/fn_ objects.

-- ---- staged source matrix (RAW_TB cells only -- WF-2 never needs the Budget sheet) -----------------------------------------------------
CREATE TABLE stg.wf2_cell (
    run_id      nvarchar(40)  NOT NULL CONSTRAINT FK_wf2_cell_run REFERENCES run.run (run_id),
    source_code varchar(10)   NOT NULL CONSTRAINT CK_wf2_cell_source CHECK (source_code = 'RAW_TB'),
    row_no      int           NOT NULL,
    col_no      int           NOT NULL,
    value_text  nvarchar(400) NOT NULL,
    CONSTRAINT PK_wf2_cell PRIMARY KEY (run_id, row_no, col_no)
) WITH (DATA_COMPRESSION = PAGE);

-- ---- one row per DISTINCT GL (first occurrence wins; every later occurrence is a WF2_DUPLICATE_GL
--      finding, not a second row here) -------------------------------------------------------------------------------------------------
CREATE TABLE calc.wf2_line (
    run_id           nvarchar(40)  NOT NULL CONSTRAINT FK_wf2_line_run REFERENCES run.run (run_id),
    gl               int           NOT NULL,
    row_no           int           NOT NULL,            -- the first occurrence's row
    gl_class         char(2)       NOT NULL CONSTRAINT CK_wf2_line_class CHECK (gl_class IN ('BS','PL')),
    short_text       nvarchar(200) NULL,
    crcy             nvarchar(10)  NULL,
    bal_carryforward decimal(19,4) NOT NULL,
    debit            decimal(19,4) NOT NULL,
    credit           decimal(19,4) NOT NULL,
    company_total    decimal(19,4) NOT NULL,            -- = bal_carryforward + debit - credit
    unit_sum         decimal(19,4) NOT NULL,             -- SUM of the 15 profit-centre columns
    CONSTRAINT PK_wf2_line PRIMARY KEY (run_id, gl),
    CONSTRAINT UQ_wf2_line_row UNIQUE (run_id, row_no)
) WITH (DATA_COMPRESSION = ROW);

-- ---- the 15 profit-centre amounts per GL, normalised (mirrors calc.wf1_raw_tb_unit) -----------------------------------------------------
CREATE TABLE calc.wf2_unit (
    run_id        nvarchar(40)  NOT NULL,
    gl            int           NOT NULL,
    profit_centre varchar(10)   NOT NULL,
    position_no   tinyint       NOT NULL,
    amount        decimal(19,4) NOT NULL,
    CONSTRAINT PK_wf2_unit PRIMARY KEY (run_id, gl, profit_centre),
    CONSTRAINT FK_wf2_unit_line FOREIGN KEY (run_id, gl) REFERENCES calc.wf2_line (run_id, gl)
) WITH (DATA_COMPRESSION = ROW);

-- ---- per-GL reconciliation against the central INR 100 policy (mirrors calc.wf1_reconciliation) ------------------------------------------
-- variance_inr = 0 for BS rows; for PL rows = unit_sum - company_total (the same quantity the
-- workbook's own K formula computes: IF($B="BS",0,(SUM(unit)-J))).
CREATE TABLE calc.wf2_reconciliation (
    run_id           nvarchar(40)  NOT NULL,
    gl               int           NOT NULL,
    gl_class         char(2)       NOT NULL,
    unit_sum_inr     decimal(19,4) NOT NULL,
    company_total_inr decimal(19,4) NOT NULL,
    variance_inr     decimal(19,4) NOT NULL,
    tolerance_inr    decimal(19,6) NOT NULL,
    policy_id        int           NULL,
    within_tolerance bit           NOT NULL,
    CONSTRAINT PK_wf2_reconciliation PRIMARY KEY (run_id, gl),
    CONSTRAINT FK_wf2_recon_line FOREIGN KEY (run_id, gl) REFERENCES calc.wf2_line (run_id, gl)
) WITH (DATA_COMPRESSION = ROW);

-- ---- dual-authority classification per PL GL (BS rows are always BS_NOT_IN_COA -- the PL-only
--      authorities are never consulted for them, matching the executed Google WF-2's own COA-is-
--      PL-only behaviour) ------------------------------------------------------------------------------------------------------------------
-- mapping_status: MAPPED (>=1 authority has a PL-side row for this GL) | REVIEW_UNMAPPED_PL_GL
--                 (neither authority has it -- BLOCKING) | BS_NOT_IN_COA (a BS GL; expected)
-- authority_agree: NULL when fewer than 2 authorities are present for this GL (nothing to compare);
--                  1/0 when both are present, by whether main_grouping AND grouping_name match
--                  exactly. 0 is recorded (WF2_AUTHORITY_DISAGREEMENT) but NEVER blocks the run --
--                  OQ-P2-01 decides which value is final, not this table.
CREATE TABLE calc.wf2_mapping (
    run_id             nvarchar(40)  NOT NULL,
    gl                 int           NOT NULL,
    mapping_status     varchar(24)   NOT NULL CONSTRAINT CK_wf2_mapping_status
                           CHECK (mapping_status IN ('MAPPED','REVIEW_UNMAPPED_PL_GL','BS_NOT_IN_COA')),
    ref_main_grouping  nvarchar(100) NULL,               -- REFERENCE_WORKBOOK_PL_TAB, verbatim
    ref_grouping       nvarchar(100) NULL,
    bspl_main_grouping nvarchar(100) NULL,               -- BS_PL_WORKBOOK, verbatim
    bspl_grouping      nvarchar(100) NULL,
    authority_agree    bit           NULL,
    CONSTRAINT PK_wf2_mapping PRIMARY KEY (run_id, gl),
    CONSTRAINT FK_wf2_mapping_line FOREIGN KEY (run_id, gl) REFERENCES calc.wf2_line (run_id, gl)
);

-- ---- WF-2 result header -------------------------------------------------------------------------------------------------------------------
CREATE TABLE calc.wf2_result (
    run_id                      nvarchar(40)  NOT NULL CONSTRAINT PK_wf2_result PRIMARY KEY
                                    CONSTRAINT FK_wf2_result_run REFERENCES run.run (run_id),
    reporting_period            nvarchar(40)  NOT NULL,
    config_version              nvarchar(40)  NULL,
    raw_tb_source_sheet         nvarchar(120) NOT NULL,
    source_file                 nvarchar(400) NULL,
    source_sha256                char(64)      NULL,
    source_kind                  varchar(24)   NOT NULL CONSTRAINT CK_wf2_result_source_kind
                                    CHECK (source_kind IN ('SAP_EXPORT','CLIENT_WORKBOOK','FIXTURE','REFERENCE_WORKBOOK')),
    raw_tb_gl_count               int           NULL,
    bs_gl_count                  int           NULL,
    pl_gl_count                   int           NULL,
    duplicate_gl_count            int           NULL,
    fractional_gl_count          int           NULL,
    unmapped_pl_gl_count          int           NULL,
    authority_disagreement_count int           NULL,
    recon_breach_count            int           NULL,
    worst_abs_variance_inr        decimal(19,4) NULL,
    gl_3104000_present            bit           NULL,
    gl_3104000_ok                 bit           NULL,
    status                        varchar(12)   NULL CONSTRAINT CK_wf2_result_status
                                    CHECK (status IN ('PENDING','RUNNING','PASS','WARN','FAIL')),
    created_utc                   datetime2(3)  NOT NULL CONSTRAINT DF_wf2_result_utc DEFAULT SYSUTCDATETIME()
);

-- source_kind includes CLIENT_WORKBOOK from the start (WF-1 needed a follow-up migration, V0014,
-- to add it; WF-2 does not repeat that gap).
