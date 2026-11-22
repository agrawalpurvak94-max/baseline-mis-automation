-- V0029: ad-hoc PL/BS classification for GLs discovered in real operation that post-date the frozen reference-data source files (2026-11-21). PURELY ADDITIVE: one new table, no existing object altered.
--
-- Why: ref.pl_bs_mapping is generated from two FROZEN source workbooks (Medreich India - BS_PL.xlsx, Trial - 2.xlsx's "PL "
-- tab) -- sql\tools\gen_mis_reference.py. A genuinely new GL that first appears in a live monthly RAW TB (one the client's
-- SAP chart of accounts added after those source files were captured) has no row in EITHER authority and fails WF-2's
-- structural completeness gate (mis.usp_wf2_classify's WF2_UNMAPPED_PL_GL, BLOCKING) and is silently excluded from WF-4's
-- own section build (mis.usp_wf4_build_facts), even when its net amount is immaterial.
--
-- First real case: GL 5501990 "Prop Dividend (P&L)", first seen in the 2026-09 RAW TB (debit and credit both exactly
-- 622,522,878 -- a pure wash entry, net INR 0 this period). Classified Main grouping='Tax', Grouping='Tax' by owner
-- instruction (2026-11-21), by analogy to the adjacent GL 5502000 "Dividend Tax (P&L)" (same existing classification in
-- ref.coa) -- Finance has been separately asked to confirm or correct this; a reclassification is a data change to this
-- table only (UPDATE the row), nothing in SQL or workbook code needs to change.
--
-- This is also the backend seed for a planned PRODUCT feature (not yet built, see CLAUDE.md Sec 7 / "Future product
-- update"): a Finance-facing UI field to add a new GL's classification directly, so an unmapped GL in a live RAW TB
-- never has to block a whole month's run waiting on a code/reference-data change from this team.
--
-- Full detail: docs/migration/wf2-wf4-gl-classification-override.md
-- Rollback: sql/rollback/V0029_rollback.sql (hand-run; DROP TABLE only, no data elsewhere depends on this table).

CREATE TABLE ref.gl_classification_override (
    override_id   int            IDENTITY(1,1) NOT NULL CONSTRAINT PK_gl_classification_override PRIMARY KEY,
    gl            int            NOT NULL,
    company_code  varchar(10)    NOT NULL CONSTRAINT DF_gl_classification_override_cocd DEFAULT '1000',
    main_grouping nvarchar(60)   NOT NULL,
    grouping_name nvarchar(60)   NOT NULL,
    status        varchar(20)    NOT NULL CONSTRAINT DF_gl_classification_override_status DEFAULT 'PROVISIONAL'
                                  CONSTRAINT CK_gl_classification_override_status CHECK (status IN ('PROVISIONAL', 'CONFIRMED')),
    added_by      nvarchar(100)  NOT NULL,
    reason        nvarchar(400)  NOT NULL,
    added_utc     datetime2(3)   NOT NULL CONSTRAINT DF_gl_classification_override_added_utc DEFAULT SYSUTCDATETIME(),
    CONSTRAINT UQ_gl_classification_override UNIQUE (gl, company_code)
);
GO
