-- V0014: recognise an approved CLIENT_WORKBOOK as a real business input, without pretending it is
-- an SAP-system export.
--
-- WHY. V0012 modelled only SAP_EXPORT as capable of business validation, so the real input the owner
-- supplied (C:\Medreich-MIS-Dev\Input\Raw TB 2.xlsx - RAW TB + Budget 26-27, sha256 77c089b1...)
-- could only be recorded as FIXTURE or REFERENCE_WORKBOOK. Both would be wrong: it is neither
-- synthetic nor the Trial comparison workbook.
--
-- The distinction kept here is between PROVENANCE and BUSINESS VALIDATION:
--   provenance          - where the data came from (SAP system, approved client workbook,
--                         the Trial reference workbook, or a synthetic fixture)
--   business validation - whether a real input actually passed every check and reconciliation
--
-- SAP_EXPORT         real input, provenance = the SAP system itself
-- CLIENT_WORKBOOK    real input, provenance = an approved client workbook (NEW)
-- REFERENCE_WORKBOOK comparison artefact - never business validation
-- FIXTURE            synthetic - never business validation
--
-- business_validated is NOT granted by source_kind alone: the run must also reach PASS, which
-- requires validation_ok = 1 AND zero reconciliation breaches. See R__11 mis.usp_wf1_finish.

SET XACT_ABORT, NOCOUNT ON;
BEGIN TRAN;

ALTER TABLE calc.wf1_result DROP CONSTRAINT CK_wf1_result_source_kind;

ALTER TABLE calc.wf1_result ADD CONSTRAINT CK_wf1_result_source_kind
    CHECK (source_kind IN ('SAP_EXPORT','CLIENT_WORKBOOK','REFERENCE_WORKBOOK','FIXTURE'));

-- A real input must carry its provenance hash, so a business-validated result is always traceable
-- to an exact file. Fixtures and the reference workbook are exempt.
ALTER TABLE calc.wf1_result ADD CONSTRAINT CK_wf1_result_real_input_needs_hash
    CHECK (source_kind NOT IN ('SAP_EXPORT','CLIENT_WORKBOOK') OR source_sha256 IS NOT NULL);

DECLARE @n int = (
    SELECT COUNT(*) FROM sys.check_constraints
    WHERE parent_object_id = OBJECT_ID('calc.wf1_result')
      AND name IN ('CK_wf1_result_source_kind','CK_wf1_result_real_input_needs_hash')
);
IF @n <> 2
    THROW 50240, N'V0014: both source_kind constraints must exist on calc.wf1_result.', 1;

COMMIT TRAN;
