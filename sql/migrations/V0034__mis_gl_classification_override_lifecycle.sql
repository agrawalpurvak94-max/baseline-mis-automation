-- V0034: lifecycle + Finance-UI support for ref.gl_classification_override (2026-11-26). PURELY ADDITIVE:
-- new columns (all with defaults, so every existing V0029/R__27 seed row is unaffected), one new append-only
-- audit table, no existing object dropped or retyped.
--
-- Why: V0029 added ref.gl_classification_override as the backend for a disclosed, not-yet-built "Future Product
-- Update" (CLAUDE.md Sec.7 / docs note dated 2026-11-21): a Finance-facing field to classify a brand-new GL the
-- moment it appears in a live RAW TB, instead of needing a code/SQL change from this team. It had no BS-side
-- columns (WF-2/WF-3/WF-4 only ever consult it for PL GLs, but an "exhaustive" Finance-facing form should still
-- be able to record a BS classification for completeness/audit), no lifecycle (no way to retire an override once
-- added), and no management procedure at all -- only ever reseeded wholesale by hand-editing R__27.
--
-- This migration adds the columns and the audit trail; R__29 adds the procedures the new Finance UI tab calls.
-- Rollback: sql/rollback/V0034_rollback.sql (hand-run; see that file's own header for the required order).

ALTER TABLE ref.gl_classification_override ADD
    gl_class      varchar(2)    NOT NULL CONSTRAINT DF_gl_classification_override_class DEFAULT 'PL'
                                CONSTRAINT CK_gl_classification_override_class CHECK (gl_class IN ('PL', 'BS')),
    schedule_name nvarchar(60)  NULL,                  -- BS side only, mirrors ref.pl_bs_mapping.schedule_name
    mapping_name  nvarchar(60)  NULL,                  -- BS side only, mirrors ref.pl_bs_mapping.mapping_name
    responsible   nvarchar(60)  NULL,                  -- BS side only, mirrors ref.pl_bs_mapping.responsible
    is_active     bit           NOT NULL CONSTRAINT DF_gl_classification_override_active DEFAULT 1;
GO

-- Every existing row is PL (WF-2/WF-3/WF-4 never populated anything else) and is_active defaults to 1, so this
-- CHECK is satisfied by every row already present and changes nothing about today's behaviour.
ALTER TABLE ref.gl_classification_override ADD CONSTRAINT CK_gl_classification_override_sides
    CHECK (gl_class = 'PL' AND main_grouping IS NOT NULL AND grouping_name IS NOT NULL
           OR gl_class = 'BS' AND main_grouping IS NOT NULL AND mapping_name IS NOT NULL);
GO

-- Replace the old plain-unique constraint with a filtered unique index on the ACTIVE rows only, so a retired
-- GL can later be re-added (same (gl, company_code)) without colliding with the row it replaces.
ALTER TABLE ref.gl_classification_override DROP CONSTRAINT UQ_gl_classification_override;
GO
CREATE UNIQUE INDEX UQ_gl_classification_override_active ON ref.gl_classification_override (gl, company_code) WHERE is_active = 1;
GO

-- Append-only lifecycle audit: one row per ADD or RETIRE, carrying the full classification at that moment, so
-- "when was this GL added, by whom, and what was it classified as when it was later deleted" is a single SELECT
-- with no join back to the (mutable) current-state table. Same append-only idiom as ctl.run_supersession (V0027).
CREATE TABLE ctl.gl_classification_override_audit (
    audit_id      int           IDENTITY(1,1) NOT NULL CONSTRAINT PK_gl_classification_override_audit PRIMARY KEY,
    override_id   int           NOT NULL,
    gl            int           NOT NULL,
    company_code  varchar(10)   NOT NULL,
    action        varchar(10)   NOT NULL CONSTRAINT CK_gl_classification_override_audit_action CHECK (action IN ('ADDED', 'RETIRED')),
    gl_class      varchar(2)    NOT NULL,
    main_grouping nvarchar(60)  NOT NULL,
    grouping_name nvarchar(60)  NULL,
    schedule_name nvarchar(60)  NULL,
    mapping_name  nvarchar(60)  NULL,
    responsible   nvarchar(60)  NULL,
    status        varchar(20)   NOT NULL,
    actor         nvarchar(128) NOT NULL,
    reason        nvarchar(400) NOT NULL CONSTRAINT CK_gl_classification_override_audit_reason CHECK (LEN(LTRIM(RTRIM(reason))) >= 5),
    action_utc    datetime2(3)  NOT NULL CONSTRAINT DF_gl_classification_override_audit_utc DEFAULT SYSUTCDATETIME()
);
GO
CREATE INDEX IX_gl_classification_override_audit_gl ON ctl.gl_classification_override_audit (gl, action_utc DESC);
GO

CREATE TRIGGER ctl.trg_gl_classification_override_audit_immutable ON ctl.gl_classification_override_audit INSTEAD OF UPDATE, DELETE
AS THROW 50993, N'ctl.gl_classification_override_audit is append-only: a recorded lifecycle event is never edited or deleted.', 1;
GO

-- A one-time ADDED row for every pre-existing seeded override, so the audit trail covers them too (reason is the
-- seed's own reason column -- nothing invented).
INSERT ctl.gl_classification_override_audit (override_id, gl, company_code, action, gl_class, main_grouping, grouping_name,
                                              schedule_name, mapping_name, responsible, status, actor, reason, action_utc)
SELECT override_id, gl, company_code, 'ADDED', gl_class, main_grouping, grouping_name,
       schedule_name, mapping_name, responsible, status, added_by, reason, added_utc
FROM ref.gl_classification_override;
GO
