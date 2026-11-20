-- V0019: WF-4 content-level audit tracking. Three real defects (pivot-cache XML, missing lakh
-- division, missing sheet qualifier -- docs/migration/phase-6-wf4-offline.md) and a further two
-- found in this round (PL INR component join using the wrong classification field; a Budget
-- SUBTOTAL formula and an adjustments-only DETAIL line that broke on real Excel recalculation)
-- all reached a published, hash-verified, SQL-confirmed "successful" deliverable, because nothing
-- in the publication gate (CLAUDE.md Sec.6) checked the workbook's CONTENT -- only that a file
-- existed, its hash matched, and SQL's own cached numbers were self-consistent. This migration
-- adds the columns that let `mis.usp_wf4_finish` also require a content audit (independent
-- recompute + exact formula-text reconstruction, `tests/test_mis_wf4_workbook.py`; optionally a
-- real-Excel recalculation, `tools/verify/wf4_excel_recalc_audit.py`) to have been run and PASSED
-- against the actually-published file before a run can report PASS/PASS_WITH_WARNINGS.

ALTER TABLE calc.wf4_result ADD
    content_audit_passed         bit            NULL,
    content_audit_evidence_path  nvarchar(400)  NULL;
