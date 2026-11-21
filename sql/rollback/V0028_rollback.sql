-- ROLLBACK for V0028 (GL-level function-split overrides). Run by hand, in this order, ONLY after review. Never run by the migration runner.
--
-- Before dropping the table, R__15's mis.usp_wf4_build_facts must first be reverted to a copy that does not reference
-- ref.wf4_gl_function_override (kept at rollback/2026-11-20_obr10_obr11_fix/R__15_mis_wf4_procs.ORIGINAL.sql), otherwise the
-- next WF-4 run fails at OBJECT_ID resolution time. Re-apply that original file, THEN run the statements below.
--
-- Dropping this table is a DESTRUCTIVE act (the project rule forbids it in a migration, and tests/test_sql_objects_static.py
-- enforces that) -- this file is the disclosed, hand-run exception, same convention as every other rollback here.

IF OBJECT_ID(N'ref.wf4_gl_function_override') IS NOT NULL DROP TABLE ref.wf4_gl_function_override;
GO
-- the migration journal row is cleared by the operator so the file can be re-applied: DELETE FROM ctl.schema_migration WHERE file_name = N'V0028__mis_wf4_gl_function_override.sql';
