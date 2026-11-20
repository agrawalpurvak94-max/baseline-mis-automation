-- Retire the superseded V0024 Manual Entries objects. RUN BY HAND, after V0025 is applied and the rows are exported.
-- Not a migration: this repository's rule (tests/test_sql_objects_static.py) forbids dropping a table from a migration file,
-- so the destructive step is deliberate, separate, and never runs automatically.
--
-- Pre-condition: rollback\2026-11-20_manual_input_sheet\db\ctl_manual_entry_rows.csv holds every row (85 pilot TEST rows,
-- exported 2026-11-19; periods >= 2100 only, no real reporting period). Confirm that file exists before running this.
-- To undo: re-apply V0024 (remove its journal row first) and re-import the CSV.
DECLARE @rows_exported bit = 0;        -- set to 1 only when you have confirmed the CSV above
IF OBJECT_ID(N'ctl.manual_entry') IS NOT NULL AND EXISTS (SELECT 1 FROM ctl.manual_entry) AND @rows_exported = 0
    THROW 50971, N'ctl.manual_entry still holds rows. Confirm the export, then set @rows_exported = 1.', 1;
IF EXISTS (SELECT 1 FROM ctl.manual_entry WHERE reporting_period < '2100-01')
    THROW 50972, N'ctl.manual_entry holds rows in a REAL reporting period. Stop and review before retiring it.', 1;
GO
DROP PROCEDURE IF EXISTS mis.usp_manual_entry_carry_forward;
DROP PROCEDURE IF EXISTS mis.usp_manual_entry_history;
DROP PROCEDURE IF EXISTS mis.usp_manual_entry_get;
DROP PROCEDURE IF EXISTS mis.usp_manual_entry_approve;
DROP PROCEDURE IF EXISTS mis.usp_manual_entry_save;
GO
DROP TABLE IF EXISTS ctl.manual_entry;
GO
