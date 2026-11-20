-- V0011: WF-1..WF-6 reference tables. DDL + the small evidence-transcribed seeds only.
-- The large per-GL datasets (COA, PL/BS mapping) are loaded by R__09_mis_reference_data.sql,
-- which is generated from the source workbooks by sql/tools/gen_mis_reference.py.
--
-- Schema placement follows the project rule enforced by
-- tests/test_sql_objects_static.py::test_no_table_lives_in_the_runtime_schema...:
-- tables live in ref/run/stg/calc/ctl/out and NEVER in the mis runtime schema, which holds only
-- procedures (mis.usp_*) and functions (mis.fn_*).
--
-- Sources (each verified by execution on 2026-10-25; see docs/migration/phase-2-*.md):
--   section_name / section_sign  : MIS Google/config/wf4-report-config.json (D-062)
--   main_grouping literals       : Chart of Accounts.xlsx AND the reference workbook 'PL ' tab,
--                                  which agree byte-exactly (incl. the trailing spaces on
--                                  N'Finance ' and N'Non Operational Income ')
--   function split (client)      : reference workbook 'Current month PL' cols F/G/H formulas
--   function split (google)      : MIS Google/config/wf4-report-config.json function_units
--   profit centres               : already in ref.approved_profit_centre (V0004, 15 rows)
--   tolerance INR 100            : already in ref.tolerance_policy (V0004, scope 'ALL')
--
-- NOT seeded here, deliberately: a single authoritative PL classification. Three sources disagree
-- (80 Grouping conflicts + 1 extra GL between the reference 'PL ' tab and COA). D-062 names the
-- reference 'PL ' tab the single final authority; the Phase 2 directive names the BS_PL workbook.
-- Both are loaded as separate, INACTIVE authorities and neither is activated until the owner rules.
-- No row is invented to satisfy an expected count.

-- ---- reference: chart of accounts -------------------------------------------------------------------------------------------------------
CREATE TABLE ref.coa (
    version_id    int           NOT NULL CONSTRAINT FK_ref_coa_version REFERENCES ref.ref_version (version_id),
    cocd          varchar(10)   NOT NULL,
    gl            int           NOT NULL,
    short_text    nvarchar(200) NOT NULL,
    main_grouping nvarchar(100) NOT NULL,              -- stored VERBATIM (source spelling/spacing preserved)
    grouping_name nvarchar(100) NOT NULL,              -- stored VERBATIM, e.g. N'Sales Promotlon', N'lnterest'
    CONSTRAINT PK_ref_coa PRIMARY KEY (version_id, cocd, gl)
);

-- ---- reference: PL / BS classification, multi-authority ---------------------------------------------------------------------------------
-- side = 'PL' uses main_grouping + grouping_name; side = 'BS' uses mis_format + mapping_name.
-- source_authority keeps the competing sources apart so they can be compared, never silently merged.
CREATE TABLE ref.pl_bs_mapping (
    version_id       int           NOT NULL CONSTRAINT FK_ref_plbs_version REFERENCES ref.ref_version (version_id),
    source_authority varchar(32)   NOT NULL CONSTRAINT CK_ref_plbs_authority
                                       CHECK (source_authority IN ('REFERENCE_WORKBOOK_PL_TAB','BS_PL_WORKBOOK')),
    side             char(2)       NOT NULL CONSTRAINT CK_ref_plbs_side CHECK (side IN ('PL','BS')),
    cocd             varchar(10)   NOT NULL,
    gl               int           NOT NULL,
    short_text       nvarchar(200) NOT NULL,
    main_grouping    nvarchar(100) NULL,               -- PL side only, VERBATIM
    grouping_name    nvarchar(100) NULL,               -- PL side only, VERBATIM
    responsible      nvarchar(100) NULL,               -- BS side only
    schedule_name    nvarchar(100) NULL,               -- BS side only
    mis_format       nvarchar(100) NULL,               -- BS side only, VERBATIM
    mapping_name     nvarchar(100) NULL,               -- BS side only, VERBATIM
    CONSTRAINT PK_ref_plbs PRIMARY KEY (version_id, source_authority, side, cocd, gl),
    CONSTRAINT CK_ref_plbs_pl_cols CHECK (side <> 'PL' OR (main_grouping IS NOT NULL AND grouping_name IS NOT NULL)),
    CONSTRAINT CK_ref_plbs_bs_cols CHECK (side <> 'BS' OR (mis_format IS NOT NULL AND mapping_name IS NOT NULL))
);

-- ---- reference: P&L section rollup + report sign ----------------------------------------------------------------------------------------
CREATE TABLE ref.section_map (
    main_grouping nvarchar(100) NOT NULL CONSTRAINT PK_ref_section_map PRIMARY KEY,   -- VERBATIM 'PL' tab Main grouping
    section_name  nvarchar(60)  NOT NULL,
    section_sign  smallint      NOT NULL CONSTRAINT CK_ref_section_sign CHECK (section_sign IN (-1, 0, 1)),
    display_order tinyint       NOT NULL CONSTRAINT UQ_ref_section_order UNIQUE,
    source        nvarchar(300) NOT NULL
);

-- ---- reference: function split (SGNA / Manufacturing / R&D), multi-variant -------------------------------------------------------------
-- Two variants exist and they DISAGREE on 5 profit centres. Both are recorded; see the header.
CREATE TABLE ref.function_unit (
    variant       varchar(24)   NOT NULL CONSTRAINT CK_ref_fu_variant
                      CHECK (variant IN ('CLIENT_WORKBOOK','GOOGLE_CONFIG')),
    profit_centre varchar(10)   NOT NULL,
    function_code varchar(16)   NOT NULL CONSTRAINT CK_ref_fu_function
                      CHECK (function_code IN ('SGNA','MANUFACTURING','RD','DROP')),
    source        nvarchar(300) NOT NULL,
    CONSTRAINT PK_ref_function_unit PRIMARY KEY (variant, profit_centre)
);

-- ---- control: what a reference load actually did ----------------------------------------------------------------------------------------
CREATE TABLE ctl.reference_load (
    load_id       int IDENTITY(1,1) NOT NULL CONSTRAINT PK_ctl_reference_load PRIMARY KEY,
    dataset       varchar(60)   NOT NULL,
    expected_rows int           NOT NULL,
    actual_rows   int           NOT NULL,
    source_file   nvarchar(400) NOT NULL,
    source_sha256 char(64)      NULL,
    verdict       varchar(12)   NOT NULL CONSTRAINT CK_ctl_reference_load_verdict
                      CHECK (verdict IN ('PASS','FAIL')),
    note          nvarchar(600) NULL,
    loaded_utc    datetime2(3)  NOT NULL CONSTRAINT DF_ctl_reference_load_utc DEFAULT SYSUTCDATETIME()
);

-- ---- seeds: reference versions ---------------------------------------------------------------------------------------------------------
-- is_active = 0 for both mapping authorities: the PL classification conflict is unresolved.
INSERT ref.ref_version (ref_type, version_no, source, approved_by, approved_on, is_active) VALUES
 ('coa', 1,
  N'Chart of Accounts.xlsx [Sheet1], 299 data rows; content-identical to Medreich India - BS_PL.xlsx [PL] (56 byte differences, all whitespace)',
  N'PENDING - loaded as evidence; activation awaits the PL-authority ruling', NULL, 0),
 ('pl_bs_mapping_bs_pl_workbook', 1,
  N'Medreich India - BS_PL.xlsx [PL] 299 rows + [BS] 553 rows; trailing spaces stripped in this source',
  N'PENDING - Phase 2 directive names this source; conflicts with D-062', NULL, 0),
 ('pl_bs_mapping_reference_workbook', 1,
  N'Trial MIS/Medreich India - Trial - 2.xlsx [PL ] 300 rows (D-062 single final PL authority)',
  N'PENDING - D-062 names this source final; conflicts with the Phase 2 directive', NULL, 0);

-- ---- seeds: section map (7 rows) -------------------------------------------------------------------------------------------------------
-- main_grouping is byte-faithful to Chart of Accounts.xlsx / the reference 'PL ' tab: N'Finance '
-- and N'Non Operational Income ' carry a trailing space that the client's GETPIVOTDATA anchors use.
-- section_name/section_sign come from wf4-report-config.json. The sign applies in the PL INR fold
-- ONLY - 'Current month PL' carries the raw TB sign.
INSERT ref.section_map (main_grouping, section_name, section_sign, display_order, source) VALUES
 (N'Sales',                   N'Revenue',                      -1, 1, N'COA/reference PL tab (literal); wf4-report-config.json (name+sign, D-062)'),
 (N'Cogs',                    N'COGS',                          1, 2, N'COA/reference PL tab (literal); wf4-report-config.json (name+sign, D-062)'),
 (N'Expenses',                N'Operating Expenses',            1, 3, N'COA/reference PL tab (literal); wf4-report-config.json (name+sign, D-062)'),
 (N'Depreciation',            N'Depreciation & Amortisation',   1, 4, N'COA/reference PL tab (literal); wf4-report-config.json (name+sign, D-062)'),
 (N'Finance ',                N'Finance',                       1, 5, N'COA/reference PL tab (literal, trailing space); wf4-report-config.json (name+sign)'),
 (N'Non Operational Income ', N'Other Income',                 -1, 6, N'COA/reference PL tab (literal, trailing space); wf4-report-config.json (name+sign)'),
 (N'Tax',                     N'Tax',                           1, 7, N'COA/reference PL tab (literal); wf4-report-config.json (name+sign, D-062)');

-- ---- seeds: function split, both variants ----------------------------------------------------------------------------------------------
-- CLIENT_WORKBOOK: transcribed from the dominant formulas in 'Current month PL' (Trial-2):
--   F (SGNA)          = SUM(T:W)          -> 1000,1010,1900,1910                                      [147 of 188 cells]
--   G (Manfacturing ) = SUM(L:S)+SUM(X:Y) -> 1410,1120,1130,1150,1460,1700,1715,1799 + 1170,1180      [148 cells]
--   H (R & D)         = Z                 -> 1510                                                     [148 cells]
INSERT ref.function_unit (variant, profit_centre, function_code, source) VALUES
 ('CLIENT_WORKBOOK','1000','SGNA',          N'Trial-2 ''Current month PL''!F = SUM(T:W)'),
 ('CLIENT_WORKBOOK','1010','SGNA',          N'Trial-2 ''Current month PL''!F = SUM(T:W)'),
 ('CLIENT_WORKBOOK','1900','SGNA',          N'Trial-2 ''Current month PL''!F = SUM(T:W)'),
 ('CLIENT_WORKBOOK','1910','SGNA',          N'Trial-2 ''Current month PL''!F = SUM(T:W)'),
 ('CLIENT_WORKBOOK','1410','MANUFACTURING', N'Trial-2 ''Current month PL''!G = SUM(L:S)+SUM(X:Y)'),
 ('CLIENT_WORKBOOK','1120','MANUFACTURING', N'Trial-2 ''Current month PL''!G = SUM(L:S)+SUM(X:Y)'),
 ('CLIENT_WORKBOOK','1130','MANUFACTURING', N'Trial-2 ''Current month PL''!G = SUM(L:S)+SUM(X:Y)'),
 ('CLIENT_WORKBOOK','1150','MANUFACTURING', N'Trial-2 ''Current month PL''!G = SUM(L:S)+SUM(X:Y)'),
 ('CLIENT_WORKBOOK','1460','MANUFACTURING', N'Trial-2 ''Current month PL''!G = SUM(L:S)+SUM(X:Y)'),
 ('CLIENT_WORKBOOK','1700','MANUFACTURING', N'Trial-2 ''Current month PL''!G = SUM(L:S)+SUM(X:Y)'),
 ('CLIENT_WORKBOOK','1715','MANUFACTURING', N'Trial-2 ''Current month PL''!G = SUM(L:S)+SUM(X:Y)'),
 ('CLIENT_WORKBOOK','1799','MANUFACTURING', N'Trial-2 ''Current month PL''!G = SUM(L:S)+SUM(X:Y)'),
 ('CLIENT_WORKBOOK','1170','MANUFACTURING', N'Trial-2 ''Current month PL''!G = SUM(L:S)+SUM(X:Y)'),
 ('CLIENT_WORKBOOK','1180','MANUFACTURING', N'Trial-2 ''Current month PL''!G = SUM(L:S)+SUM(X:Y)'),
 ('CLIENT_WORKBOOK','1510','RD',            N'Trial-2 ''Current month PL''!H = Z'),
 -- GOOGLE_CONFIG: wf4-report-config.json function_units. Drops 5 units it calls dormant; measured
 -- on Trial-2 they carry 1150 = -7,847.41 and 1799 = +1,398.54 (net -6,448.87 INR), i.e. NOT dormant.
 ('GOOGLE_CONFIG','1000','SGNA',          N'wf4-report-config.json function_units.SGNA'),
 ('GOOGLE_CONFIG','1010','SGNA',          N'wf4-report-config.json function_units.SGNA'),
 ('GOOGLE_CONFIG','1900','SGNA',          N'wf4-report-config.json function_units.SGNA'),
 ('GOOGLE_CONFIG','1910','SGNA',          N'wf4-report-config.json function_units.SGNA'),
 ('GOOGLE_CONFIG','1410','MANUFACTURING', N'wf4-report-config.json function_units.MANUFACTURING'),
 ('GOOGLE_CONFIG','1130','MANUFACTURING', N'wf4-report-config.json function_units.MANUFACTURING'),
 ('GOOGLE_CONFIG','1700','MANUFACTURING', N'wf4-report-config.json function_units.MANUFACTURING'),
 ('GOOGLE_CONFIG','1170','MANUFACTURING', N'wf4-report-config.json function_units.MANUFACTURING'),
 ('GOOGLE_CONFIG','1180','MANUFACTURING', N'wf4-report-config.json function_units.MANUFACTURING'),
 ('GOOGLE_CONFIG','1510','RD',            N'wf4-report-config.json function_units.RD'),
 ('GOOGLE_CONFIG','1120','DROP',          N'wf4-report-config.json function_units.DROP (claimed dormant)'),
 ('GOOGLE_CONFIG','1150','DROP',          N'wf4-report-config.json function_units.DROP (claimed dormant; measured -7,847.41 INR)'),
 ('GOOGLE_CONFIG','1460','DROP',          N'wf4-report-config.json function_units.DROP (claimed dormant)'),
 ('GOOGLE_CONFIG','1715','DROP',          N'wf4-report-config.json function_units.DROP (claimed dormant)'),
 ('GOOGLE_CONFIG','1799','DROP',          N'wf4-report-config.json function_units.DROP (claimed dormant; measured +1,398.54 INR)');

-- ---- seeds: scalar parameters ----------------------------------------------------------------------------------------------------------
INSERT ref.parameter (param_name, param_value, source, approved_by, note) VALUES
 ('lakh_divisor', N'100000', N'wf4-report-config.json lakh_divisor', N'DESIGN DECISION (client workbook /100000)',
  N'PL INR and plant reports are in INR lakhs; the divisor is applied at the report boundary only, never before a tolerance comparison'),
 ('gl_bifurcation_bs_below', N'2999999', N'Trial-2 ''RAW TB''!B = IF(D<2999999,"BS","PL")', N'SOP for MIS step 3 + reference workbook formula',
  N'STRICT less-than: GL 2999999 itself classifies as PL. The SOP wording (BS under 2999999, PL from 3000000) leaves the gap undefined; the workbook formula resolves it.'),
 ('pl_authority_unresolved', N'1', N'docs/migration/phase-2-reference-foundation.md OQ-P2-01', NULL,
  N'1 while the PL classification authority is undecided (80 Grouping conflicts + 1 extra GL between the reference PL tab and COA). WF-2/WF-3 must refuse to run in PRODUCTION while this is 1.');
