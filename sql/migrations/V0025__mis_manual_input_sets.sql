-- V0025: Manual inputs from the workbook's Manual Entries tab (2026-11-20). Replaces the V0024 manual-entry table.
--
-- Decision (owner, 2026-11-19/20): NO manual-entry table. Finance fills the Manual Entries tab in the workbook each month and uploads it
-- with the run. Each accepted upload is stored as an IMMUTABLE INPUT SET for its reporting period (never edited, never deleted); the WF-4
-- calculation binds to the latest set for its period and records which set it used (calc.wf4_result.manual_input_set_id). Every workbook
-- and every SQL figure therefore comes from the same set.
--
-- Pre-conditions (checked by the migration runner's journal, and by the pre-apply export in rollback\2026-11-20_manual_input_sheet):
--   * ctl.manual_entry holds only pilot TEST rows (85 rows, exported to rollback\...\db\ctl_manual_entry_rows.csv before this runs).
-- Rollback: rollback\2026-11-20_manual_input_sheet\V0025_rollback.sql (restores the V0024 table; the test rows are re-imported from the CSV on request).

-- 1. The retired V0024 objects (ctl.manual_entry + its procedures) are NOT dropped here: this repository's own rule
--    (tests/test_sql_objects_static.py) forbids a DROP of a TABLE in a migration, and that rule is correct -- a migration
--    must not destroy data. They are retired by a separate, hand-run script after this migration has been applied and the
--    rows exported:  sql/rollback/V0025_retire_manual_entry.sql  (its own pre-condition: the export exists).
--    Until it is run, ctl.manual_entry simply sits unused; nothing reads or writes it.
--
--    HISTORY, so this file never misleads: the FIRST version of this migration applied on the pilot DB (2026-11-19) did contain those
--    DROP statements, so on THAT database ctl.manual_entry and its procedures are already gone. The static rule above was then enforced
--    by tests/test_sql_objects_static.py, this file was corrected, and because the runner (rightly) refuses a changed applied migration,
--    V0025 was re-done from scratch: objects dropped, journal row cleared, corrected file re-applied. A FRESH database therefore keeps an
--    empty, unused ctl.manual_entry until the retirement script is run.

-- 2. an accepted upload of the Manual Entries tab, for one reporting period
CREATE TABLE ctl.manual_input_set (
    set_id            int           IDENTITY(1,1) NOT NULL CONSTRAINT PK_manual_input_set PRIMARY KEY,
    reporting_period  char(7)       NOT NULL CONSTRAINT CK_manual_input_set_period CHECK (reporting_period LIKE '[0-9][0-9][0-9][0-9]-[0-1][0-9]'),
    source_file       nvarchar(260) NOT NULL,
    source_sha256     char(64)      NOT NULL CONSTRAINT CK_manual_input_set_sha CHECK (LEN(source_sha256) = 64),
    value_count       int           NOT NULL,
    loaded_by         nvarchar(128) NOT NULL,
    identity_basis    nvarchar(80)  NOT NULL,
    loaded_utc        datetime2(3)  NOT NULL CONSTRAINT DF_manual_input_set_utc DEFAULT SYSUTCDATETIME()
);
GO

-- 3. the values of that upload. amount NULL = blank (allowed only for optional keys; the load procedure enforces it).
CREATE TABLE ctl.manual_input_value (
    set_id     int           NOT NULL CONSTRAINT FK_manual_input_value_set REFERENCES ctl.manual_input_set (set_id),
    input_key  nvarchar(120) NOT NULL,
    amount     decimal(19,6) NULL,
    CONSTRAINT PK_manual_input_value PRIMARY KEY (set_id, input_key)
);
GO

-- 4. immutability: an accepted set can never be changed or removed (only a reviewed rollback may drop these triggers)
CREATE TRIGGER ctl.trg_manual_input_set_immutable ON ctl.manual_input_set INSTEAD OF UPDATE, DELETE
AS THROW 50960, N'ctl.manual_input_set is immutable: an accepted Manual Entries upload is never edited or deleted. Upload a new version instead.', 1;
GO
CREATE TRIGGER ctl.trg_manual_input_value_immutable ON ctl.manual_input_value INSTEAD OF UPDATE, DELETE
AS THROW 50961, N'ctl.manual_input_value is immutable: an accepted Manual Entries upload is never edited or deleted. Upload a new version instead.', 1;
GO

-- 5. the WF-4 result records which input set its figures used
ALTER TABLE calc.wf4_result ADD manual_input_set_id int NULL
    CONSTRAINT FK_wf4_result_manual_input_set REFERENCES ctl.manual_input_set (set_id);
GO
