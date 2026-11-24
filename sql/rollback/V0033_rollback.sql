-- ROLLBACK for V0033 (manual-entry key prefix allow-list table). Run by hand, in this order, ONLY after review. Never run by
-- the migration runner.
--
-- Before dropping the table, R__24's mis.usp_manual_input_load must first be reverted to a copy that validates against the
-- hardcoded LIKE chain instead of ref.manual_entry_key_prefix (kept at
-- rollback/2026-11-24_manual_entry_key_prefixes/R__24_mis_manual_input_procs.ORIGINAL.sql), otherwise the next upload call
-- fails at OBJECT_ID resolution time (or, worse, silently accepts everything if the revert is incomplete). Re-apply that
-- original file, THEN run the statements below.
--
-- Dropping this table is a DESTRUCTIVE act (the project rule forbids it in a migration, and tests/test_sql_objects_static.py
-- enforces that) -- this file is the disclosed, hand-run exception, same convention as every other rollback here.

IF OBJECT_ID(N'ref.manual_entry_key_prefix') IS NOT NULL DROP TABLE ref.manual_entry_key_prefix;
GO
-- the migration journal row is cleared by the operator so the file can be re-applied: DELETE FROM ctl.schema_migration WHERE file_name = N'V0033__mis_manual_entry_key_prefixes.sql';
