-- ROLLBACK for V0024 / R__24 (Manual Entries persistence).  NOT run by the migration runner; run by hand, deliberately.
-- It REMOVES the saved Manual Entries and their audit history.  It therefore refuses to run while ctl.manual_entry holds rows,
-- unless you first export them (SELECT * FROM ctl.manual_entry) and set @i_have_exported_the_rows = 1 below.
-- Also revert sql\repeatable\R__22_mis_wf6c_procs.sql from rollback\2026-11-19_pilot_manual_entries\ and re-run Invoke-MisMigrate.ps1 -Mode Apply
-- (that restores the payload procedure without the wf4_manual_entries column).
DECLARE @i_have_exported_the_rows bit = 0;
IF OBJECT_ID(N'ctl.manual_entry') IS NOT NULL AND EXISTS (SELECT 1 FROM ctl.manual_entry) AND @i_have_exported_the_rows = 0
    THROW 50939, N'ctl.manual_entry holds saved entries. Export them, then set @i_have_exported_the_rows = 1 to proceed.', 1;
DROP PROCEDURE IF EXISTS mis.usp_manual_entry_carry_forward;
DROP PROCEDURE IF EXISTS mis.usp_manual_entry_history;
DROP PROCEDURE IF EXISTS mis.usp_manual_entry_get;
DROP PROCEDURE IF EXISTS mis.usp_manual_entry_approve;
DROP PROCEDURE IF EXISTS mis.usp_manual_entry_save;
DROP TABLE IF EXISTS ctl.manual_entry;
-- journal: forget the two files so a later Apply can re-create them
DELETE FROM ctl.schema_migration WHERE file_name IN (N'V0024__mis_manual_entries.sql', N'R__24_mis_manual_entry_procs.sql');
