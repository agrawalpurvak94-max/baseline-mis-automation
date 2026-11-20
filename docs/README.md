# MIS repository documentation index

Single index of the living documents required by the master execution prompt, mapped to the existing structure (no duplicate competing documents).

| Required living document | Status | Where the content is today |
|---|---|---|
| `requirements-register.md` | **created (Gate 0)** | `docs/requirements-register.md` |
| `open-questions.md` | **created (Gate 0)** | `docs/open-questions.md` (historical OQ-* ids: `design/08_…`) |
| `decision-log.md` | **created (Gate 0)** | `docs/decision-log.md` |
| `business-rules.md` | not yet created | `design/02_RULE_AND_ORACLE_TRACEABILITY.md` (BR-01…BR-64) — consolidate at Gate 2 |
| `source-to-target-mapping.md` | not yet created | `design/01_WORKFLOW_TO_TARGET_MAPPING.md`, `design/03_SQL_DATA_CONTRACT_AND_PROCEDURES.md` |
| `workbook-formula-inventory.md` | not yet created | `design/10_CLIENT_WORKBOOK_COMPARISON_AND_REFERENCE_HIERARCHY.md` §3–5 |
| `reconciliation-matrix.md` | not yet created | `design/07_VALIDATION_AND_ACCEPTANCE_MATRIX.md`, `spike0/SPIKE0_CLOSURE_FINDINGS.md` §6 |
| `architecture.md` | not yet created | `design/00`, `04`, `05`, `06` (+ `spike1/SPIKE1_READINESS_ASSESSMENT.md`) |
| `test-strategy.md` | not yet created | `design/07` |
| `deployment-runbook.md`, `rollback-runbook.md` | not yet created | `design/06`, `design/09`, Spike 1 assessment §7 — written at Gate 3 |
| `acceptance-report.md` | not yet created | Gate 5 |
Other: `gate0/GATE0_READINESS_REPORT.md` · `spike0/SPIKE0_CLOSURE_FINDINGS.md` · `spike1/SPIKE1_READINESS_ASSESSMENT.md`.
Regression suite (2026-10-22): `regression/SPIKE0_REGRESSION_SUITE.md` (command, results, coverage, gaps) · code `repo/mis_checks/`, tests `repo/tests/` · review-only SQL drafts `repo/sql/draft/` (NOT executed) · SQL draft review note `sql/SQL_BOOTSTRAP_REVIEW_NOTE.md`.
Spike 1 on the shared instance (B-4, 2026-10-22, PLAN ONLY — nothing executed): `spike1/SPIKE1_SHARED_INSTANCE_PLAN.md` (access-method evaluation, recommendation, prerequisites, risks, approvals) · `spike1/SQL_READONLY_ACCESS_PROTOCOL.md` · `spike1/SPIKE1_TEST_PLAN_AND_ACCEPTANCE.md` · read-only inspection queries `sql/readonly/INSPECT_A|B|C_*.sql` · drafts `sql/draft/DRAFT_02…` (spike principal) and `DRAFT_98…` (its rollback).
SQL draft review (2026-10-22, review only, nothing executed): `sql/SQL_DRAFT_V2_REVIEW_AND_RECONCILIATION.md` (V2 findings matrix, V3 changes, uncertainties, approvals) · V3 review scripts `repo/sql/draft/review_v3/*_REVIEW_V3.sql` · V2 bundle under `repo/sql/draft/MEDREICH_MIS_SQL_DRAFT_REVIEW_V2_bundle/` (preserved unchanged).
Q-026 / Q-027 design (2026-10-22, design and offline review only, nothing executed): `sql/MIS_CLAUDE_SQL_DEV_ACCESS_DESIGN.md` (SIMPLE-recovery decision, dedicated Claude SQL development identity, shared-n8n blocker, isolation analysis, owner control, SID trust record, client/credentials, VT-01..VT-32 matrix, findings on the four V3 scripts incl. the `max_size` units check).
Create `MedreichMIS_Dev` (2026-10-22, drafted and validated OFFLINE, NOT executed, awaiting the owner's final confirmation): `sql/CREATE_MEDREICHMIS_DEV_CHANGE_PLAN.md` · script and owner-run runner `repo/sql/draft/create_db/` · evidence `test-output/evidence/create_medreichmis_dev/`.
RAM-gate revision for the MedreichMIS_Dev creation (2026-10-23, offline-validated, NOT executed): `sql/CREATE_MEDREICHMIS_DEV_RAM_POLICY_REVISION.md` · runner `repo/sql/draft/create_db/Invoke-CreateMedreichMisDev_r2.ps1`.
Runner r3 for the MedreichMIS_Dev creation (2026-10-23, offline-validated, NOT executed): `sql/CREATE_MEDREICHMIS_DEV_RUNNER_R3_SIZE_WARNING_REVISION.md` · `repo/sql/draft/create_db/Invoke-CreateMedreichMisDev_r3.ps1`.
