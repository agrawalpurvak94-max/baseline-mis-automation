-- ROLLBACK for V0026 (origin / carried_from on ctl.manual_input_set). Run by hand. Drops two nullable columns; no row is deleted.
IF EXISTS (SELECT 1 FROM sys.check_constraints WHERE name = N'CK_manual_input_set_origin')
    ALTER TABLE ctl.manual_input_set DROP CONSTRAINT CK_manual_input_set_origin;
IF COL_LENGTH('ctl.manual_input_set', 'origin') IS NOT NULL
    ALTER TABLE ctl.manual_input_set DROP COLUMN origin;
IF COL_LENGTH('ctl.manual_input_set', 'carried_from') IS NOT NULL
    ALTER TABLE ctl.manual_input_set DROP COLUMN carried_from;
GO
