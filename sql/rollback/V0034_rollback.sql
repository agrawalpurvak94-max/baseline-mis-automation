-- ROLLBACK for V0034 (GL classification override lifecycle: BS columns, is_active, audit table). Run by hand,
-- in this order, ONLY after review. Never run by the migration runner.
--
-- R__29's procedures (mis.usp_gl_override_add / _retire / _lookup / _history / _list_active) must first be
-- dropped (or reverted to pre-V0034 copies, if any exist) since they reference the audit table and the new
-- columns. R__12/R__13/R__15's joins must NOT be reverted for this rollback alone -- the `AND ov.is_active = 1`
-- clause they gained is harmless against the restored plain-unique table (every row becomes NOT NULL default 1
-- again implicitly once the column is dropped... no: dropping the column removes it from the SELECT list too,
-- so R__12/R__13/R__15 MUST be reverted to their pre-V0034 copies first, same as V0029's own rollback note.

DROP TRIGGER IF EXISTS ctl.trg_gl_classification_override_audit_immutable;
GO
IF OBJECT_ID(N'ctl.gl_classification_override_audit') IS NOT NULL DROP TABLE ctl.gl_classification_override_audit;
GO
DROP INDEX IF EXISTS UQ_gl_classification_override_active ON ref.gl_classification_override;
GO
ALTER TABLE ref.gl_classification_override ADD CONSTRAINT UQ_gl_classification_override UNIQUE (gl, company_code);
GO
ALTER TABLE ref.gl_classification_override DROP CONSTRAINT IF EXISTS CK_gl_classification_override_sides;
GO
ALTER TABLE ref.gl_classification_override DROP COLUMN IF EXISTS gl_class, schedule_name, mapping_name, responsible, is_active;
GO
-- the migration journal row is cleared by the operator so the file can be re-applied:
-- DELETE FROM ctl.schema_migration WHERE file_name = N'V0034__mis_gl_classification_override_lifecycle.sql';
