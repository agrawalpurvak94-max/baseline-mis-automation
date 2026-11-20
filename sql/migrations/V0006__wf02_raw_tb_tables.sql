-- V0006: WF-0.2 (RAW TB Build, Reconciliation & Release) tables. Oracle: phase1/wf0_logic.py validate_raw_tb_source / build_gl_pc_lookup /
-- check_aggregate_gl_universe / enrich_raw_tb / evaluate_recon / run_wf0_2.
-- The RAW TB is staged in the same generic export table as the SAP files (source_code = 'RAW_TB'); the unit matrix N:AB is held LONG (one row per
-- (RAW TB row, profit centre); a blank cell = ABSENT row, never zero - BR-09) and is only pivoted by the workbook builder.

-- widen source_code for 'RAW_TB' (drop/re-add the PKs that contain the column)
ALTER TABLE stg.sap_export_row DROP CONSTRAINT CK_sap_export_source;
ALTER TABLE stg.sap_export_row DROP CONSTRAINT PK_sap_export_row;
ALTER TABLE stg.sap_export_row ALTER COLUMN source_code varchar(8) NOT NULL;
ALTER TABLE stg.sap_export_row ADD CONSTRAINT PK_sap_export_row PRIMARY KEY (run_id, source_code, source_row);
ALTER TABLE stg.sap_export_row ADD CONSTRAINT CK_sap_export_source CHECK (source_code IN ('FBL3N','KE5Z','RAW_TB'));

ALTER TABLE ref.sap_header_alias DROP CONSTRAINT CK_alias_source;
ALTER TABLE ref.sap_header_alias DROP CONSTRAINT PK_sap_header_alias;
ALTER TABLE ref.sap_header_alias ALTER COLUMN source_code varchar(8) NOT NULL;
ALTER TABLE ref.sap_header_alias ADD CONSTRAINT PK_sap_header_alias PRIMARY KEY (source_code, field_code, alias);
ALTER TABLE ref.sap_header_alias ADD CONSTRAINT CK_alias_source CHECK (source_code IN ('FBL3N','KE5Z','RAW_TB'));

-- RAW TB header aliases (oracle RAW_TB_REQUIRED_HEADERS / RAW_TB_OPTIONAL_HEADERS), stored normalised
INSERT ref.sap_header_alias (source_code, field_code, field_order, is_required, alias) VALUES
 ('RAW_TB','gl',1,1,N'g/l acct'),
 ('RAW_TB','bal_carryforward',2,1,N'balance carryforward'),
 ('RAW_TB','debit',3,1,N'debit rept.period'),('RAW_TB','debit',3,1,N'debit rept. period'),
 ('RAW_TB','credit',4,1,N'credit report per.'),('RAW_TB','credit',4,1,N'credit report per'),
 ('RAW_TB','accumulated_balance',5,1,N'accumulated balance'),
 ('RAW_TB','nature',6,0,N'nature'),
 ('RAW_TB','company_code',7,0,N'cocd'),('RAW_TB','company_code',7,0,N'company code'),('RAW_TB','company_code',7,0,N'comp.code'),('RAW_TB','company_code',7,0,N'co code'),('RAW_TB','company_code',7,0,N'compcode'),
 ('RAW_TB','short_text',8,0,N'short text');

INSERT ref.parameter (param_name, param_value, source, approved_by, note) VALUES
 ('bs_pl_threshold', N'2999999', N'phase1/wf2_logic.py BS_PL_THRESHOLD (IF(GL<2999999,"BS","PL")); WF0-BR-5', N'CLIENT CONFIRMED 2026-09-18', N'2999999 itself is PL (strict less-than)'),
 ('raw_tb_header_scan_rows', N'10', N'config/wf0-raw-tb-config.json raw_tb_layout.raw_tb_header_scan_rows', N'DESIGN DECISION', N'header row is located by content within the first N rows');

CREATE TABLE stg.raw_tb_line (
    run_id                nvarchar(40)   NOT NULL CONSTRAINT FK_rawtb_run REFERENCES run.run (run_id),
    source_row            int            NOT NULL,
    gl                    int            NOT NULL,
    nature                varchar(2)     NOT NULL CONSTRAINT CK_rawtb_nature CHECK (nature IN ('BS','PL')),   -- ALWAYS the deterministic rule's output
    supplied_nature       nvarchar(100)  NULL,
    nature_source         varchar(8)     NOT NULL CONSTRAINT CK_rawtb_nsrc CHECK (nature_source IN ('column','derived')),
    nature_auto_corrected bit            NOT NULL,
    company_code          nvarchar(500)  NULL,
    company_code_source   varchar(8)     NOT NULL CONSTRAINT CK_rawtb_ccs CHECK (company_code_source IN ('column','declared')),
    g                     decimal(38,10) NOT NULL,     -- Balance Carryforward
    h                     decimal(38,10) NOT NULL,     -- Debit rept.period
    i                     decimal(38,10) NOT NULL,     -- Credit report per.
    j                     decimal(38,10) NOT NULL,     -- Accumulated balance
    short_text            nvarchar(500)  NOT NULL,
    CONSTRAINT PK_raw_tb_line PRIMARY KEY (run_id, source_row)
);

-- one row per RAW TB record with K / M / plant total / AC. Decision made on the EXACT values (ac_exact); the rounded columns are the displayed values (3 dp).
CREATE TABLE calc.raw_tb_enriched (
    run_id          nvarchar(40)   NOT NULL CONSTRAINT FK_enriched_run REFERENCES run.run (run_id),
    source_row      int            NOT NULL,
    gl              int            NOT NULL,
    nature          varchar(2)     NOT NULL,
    company_code    nvarchar(500)  NULL,
    g               decimal(28,3)  NOT NULL,
    h               decimal(28,3)  NOT NULL,
    i               decimal(28,3)  NOT NULL,
    j               decimal(28,3)  NOT NULL,
    k               decimal(28,3)  NOT NULL,
    m               decimal(28,3)  NOT NULL,
    plant_total     decimal(28,3)  NOT NULL,
    ac              decimal(28,3)  NOT NULL,
    ac_exact        decimal(38,10) NOT NULL,
    recon_status    varchar(15)    NOT NULL CONSTRAINT CK_enriched_status CHECK (recon_status IN ('PASS','FAIL','NOT_APPLICABLE')),
    short_text      nvarchar(500)  NOT NULL,
    CONSTRAINT PK_raw_tb_enriched PRIMARY KEY (run_id, source_row)
);

CREATE TABLE calc.raw_tb_enriched_pc (
    run_id        nvarchar(40)  NOT NULL,
    source_row    int           NOT NULL,
    profit_centre nvarchar(500) NOT NULL,
    amount        decimal(28,3) NOT NULL,
    CONSTRAINT PK_raw_tb_enriched_pc PRIMARY KEY (run_id, source_row, profit_centre),
    CONSTRAINT FK_enriched_pc FOREIGN KEY (run_id, source_row) REFERENCES calc.raw_tb_enriched (run_id, source_row)
);
