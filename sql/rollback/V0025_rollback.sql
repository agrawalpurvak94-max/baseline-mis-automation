-- ROLLBACK for V0025 (Manual inputs from the workbook, 2026-11-20). Run BY HAND, deliberately. The migration runner does NOT run this.
-- What it does: removes the input-set tables, the value function, the load/read procedures and the calc.wf4_result column added by V0025.
-- What it does NOT do (do it in this order, then re-apply with Invoke-MisMigrate.ps1 -Mode Apply):
--   1. Stop the MIS UI first (Stop-MIS-Pilot.ps1).
--   2. Copy the superseded files back into the repository:
--        rollback\2026-11-20_manual_input_sheet\superseded\R__24_mis_manual_entry_procs.sql  ->  sql\repeatable\
--        rollback\2026-11-20_manual_input_sheet\sql\repeatable\R__15_mis_wf4_procs.sql       ->  sql\repeatable\   (overwrite)
--        rollback\2026-11-20_manual_input_sheet\sql\repeatable\R__22_mis_wf6c_procs.sql      ->  sql\repeatable\   (overwrite)
--        rollback\2026-11-20_manual_input_sheet\sql\migrations\V0024__mis_manual_entries.sql -> unchanged (kept in the repo)
--      and delete sql\migrations\V0025__mis_manual_input_sets.sql ONLY after this rollback has run.
--   3. Re-apply: the table ctl.manual_entry is re-created by V0024's own statements only if its journal row is removed; see step 4.
--   4. Journal: delete the V0025 and R__24 rows so the runner treats them as not applied, then Invoke-MisMigrate.ps1 -Mode Apply.
--
-- It refuses to run while an input set holds data, unless you have exported it first and set @exported_first = 1.
DECLARE @exported_first bit = 0;
IF EXISTS (SELECT 1 FROM ctl.manual_input_set) AND @exported_first = 0
    THROW 50970, N'ctl.manual_input_set holds accepted Manual Entries uploads. Export them (SELECT * FROM ctl.manual_input_set / manual_input_value), then set @exported_first = 1.', 1;

DROP TRIGGER IF EXISTS ctl.trg_manual_input_set_immutable;
DROP TRIGGER IF EXISTS ctl.trg_manual_input_value_immutable;
GO
IF EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = N'FK_wf4_result_manual_input_set')
    ALTER TABLE calc.wf4_result DROP CONSTRAINT FK_wf4_result_manual_input_set;
IF COL_LENGTH('calc.wf4_result', 'manual_input_set_id') IS NOT NULL
    ALTER TABLE calc.wf4_result DROP COLUMN manual_input_set_id;
GO
DROP PROCEDURE IF EXISTS mis.usp_manual_input_values;
DROP PROCEDURE IF EXISTS mis.usp_manual_input_load;
DROP FUNCTION IF EXISTS mis.fn_manual_value;
DROP FUNCTION IF EXISTS mis.fn_manual_required_keys;
DROP TABLE IF EXISTS ctl.manual_input_value;
DROP TABLE IF EXISTS ctl.manual_input_set;
GO
