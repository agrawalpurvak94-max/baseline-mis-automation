-- ROLLBACK for V0029 (ad-hoc GL classification override). Run by hand, in this order, ONLY after review. Never run by the migration runner.
--
-- Before dropping the table, R__12's mis.usp_wf2_classify and R__15's mis.usp_wf4_build_facts must first be reverted to copies
-- that do not reference ref.gl_classification_override (kept at
-- rollback/2026-11-21_gl_classification_override/R__12_mis_wf2_procs.ORIGINAL.sql and
-- rollback/2026-11-21_gl_classification_override/R__15_mis_wf4_procs.ORIGINAL.sql), otherwise the next WF-2/WF-4 run fails
-- at OBJECT_ID resolution time. Re-apply those original files, THEN run the statements below.
--
-- Dropping this table is a DESTRUCTIVE act (the project rule forbids it in a migration, and tests/test_sql_objects_static.py
-- enforces that) -- this file is the disclosed, hand-run exception, same convention as every other rollback here.

IF OBJECT_ID(N'ref.gl_classification_override') IS NOT NULL DROP TABLE ref.gl_classification_override;
GO
-- the migration journal row is cleared by the operator so the file can be re-applied: DELETE FROM ctl.schema_migration WHERE file_name = N'V0029__mis_gl_classification_override.sql';
