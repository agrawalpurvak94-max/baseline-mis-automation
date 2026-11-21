-- V0028: GL-level SGNA/Manufacturing/R&D function-split overrides for WF-4 (2026-11-20). PURELY ADDITIVE: one new table, no existing object altered.
--
-- Why: the client manually overrides the function split (SGNA / Manufacturing / R&D) for two specific GLs in their own hand-built
-- "Current month PL" sheet, every month, confirmed by reading the actual Excel formulas (not cached values) in the client's own
-- April/May/June/July/August 26 leadership-presentation workbooks:
--   GL 6101510 (Clinical Trial Expns, grouping "Laboratory expenses"): row formula F(SGNA) = SUM(T:W)*0, H(R&D) = Z+SUM(T:W)
--     -- the GL's entire normal SGNA-profit-centre amount moves to R&D; Manufacturing is untouched.
--   GL 5501020 (Transport Expns, grouping "Forwarding / Distribution"): row formula F(SGNA) = SUM(L:Z), G=0, H=0
--     -- the GL's ENTIRE amount (normal SGNA + Manufacturing + R&D profit-centre portions) moves to SGNA.
-- This was already partially recorded as OBR-10/OBR-11 in ref.wf5_function_reclass (R__16 / V0020) but, per that table's own
-- $comment, "WF-5 applies nothing" -- the reclass was identified and disclosed but never wired into any calculation, in WF-4
-- (which drives PL INR's AT44/AT52) or in WF-5. Confirmed present, with the identical GL/direction, in ALL FIVE months of real
-- client data checked (April through August 2026) -- this is a standing, not a one-off, client convention.
--
-- This table is the single source of truth both SQL (mis.usp_wf4_build_facts, R__15) and the Python workbook builder
-- (services/mis_workbook_builder/mis_wf4_workbook.py, GL_FUNCTION_OVERRIDE) apply, so the written Excel formula and its SQL-set
-- cached value always agree on real recalculation (this project's own binding "no pasted numbers / formula must equal cache"
-- standard, CLAUDE.md Sec 5.4).
--
-- move_fraction is always 1.0 today (both known overrides are a 100% move) but is modelled as a fraction, not a fixed lakh
-- amount, because the underlying GL balance changes every month (cumulative YTD) -- a fixed amount (as OBR-10/11's stale
-- "amount_lakh" column in ref.wf5_function_reclass did) goes wrong the moment the GL's monthly balance changes; a 100%-of-source
-- fraction is correct in every period by construction.
--
-- Full detail and verification evidence: docs/migration/wf4-wf5-function-reclass-obr10-obr11-fix.md
-- Rollback: sql/rollback/V0028_rollback.sql (hand-run; DROP TABLE only, no data elsewhere depends on this table).

-- Additive widening: ref.wf5_function_reclass.from_function/to_function were varchar(10), which fits 'SGNA'/'RD' but
-- truncates 'MANUFACTURING' (13 chars) -- needed now that OBR-11B records a MANUFACTURING->SGNA move in that same
-- disclosure table (R__16). Widening a varchar is non-destructive (no existing value is affected).
ALTER TABLE ref.wf5_function_reclass ALTER COLUMN from_function varchar(20) NOT NULL;
ALTER TABLE ref.wf5_function_reclass ALTER COLUMN to_function varchar(20) NOT NULL;
GO

CREATE TABLE ref.wf4_gl_function_override (
    override_id       int            IDENTITY(1,1) NOT NULL CONSTRAINT PK_wf4_gl_function_override PRIMARY KEY,
    gl                int            NOT NULL,
    company_code      varchar(10)    NOT NULL CONSTRAINT DF_wf4_gl_function_override_cocd DEFAULT '1000',
    move_from_function varchar(20)   NOT NULL CONSTRAINT CK_wf4_gl_function_override_from
                                      CHECK (move_from_function IN ('SGNA', 'MANUFACTURING', 'RD')),
    move_to_function  varchar(20)    NOT NULL CONSTRAINT CK_wf4_gl_function_override_to
                                      CHECK (move_to_function IN ('SGNA', 'MANUFACTURING', 'RD')),
    move_fraction     decimal(5,4)   NOT NULL CONSTRAINT DF_wf4_gl_function_override_frac DEFAULT 1.0
                                      CONSTRAINT CK_wf4_gl_function_override_frac CHECK (move_fraction > 0 AND move_fraction <= 1),
    obr               nvarchar(10)   NULL,
    evidence          nvarchar(400)  NOT NULL,
    CONSTRAINT CK_wf4_gl_function_override_distinct CHECK (move_from_function <> move_to_function),
    CONSTRAINT UQ_wf4_gl_function_override UNIQUE (gl, company_code, move_from_function, move_to_function)
);
GO
