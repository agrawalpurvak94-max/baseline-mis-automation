# WF-6 — the correct reference run and workflow versions

## The orchestration chain (deployed, confirmed identical to what ran)

| Workflow | n8n id | versionId |
|---|---|---|
| WF-6 Master Orchestrator | `uFfe6CNEK7r39KNS` | `95f1a5ee-…` |
| WF-1-Inputs | `1ztywnj2bwbRLtUb` | `8b058eaa-…` |
| WF-2-TBCM (Final) | `yxTzu1rsR0jIvKXk` | `7adf8c02-…` |
| WF-3 Mapping+Currency+Budget | `Q8RyFZgmpwcUPJHe` | `543d18de-…` |
| WF-4 Consolidated MIS Reporting | `883K93gKSxLiyOLe` | `9b9c9176-…` |
| WF-5 Plant-Level MIS | `ygBkKMIQE7ioyLUj` | `b017be2d-…` |

WF-6 chain: Execute WF-1 → WF-2 → WF-3 → WF-4 → WF-5 (WF-0.1/WF-0.2 are NOT called by WF-6).

## Which run is "the correct one"

**Trial-4 (2026-09-08, run_id `MED-MIS-20260908-103717-b41652`)** is the accepted golden/reference
output — child results: **WF-1 PASS, WF-2 PASS, WF-3 PASS_WITH_WARNINGS, WF-4
PASS_WITH_WARNINGS (22 review items), WF-5 PASS_WITH_WARNINGS (28 review items)**.

Trial-4's own n8n execution record has been pruned (retention), so it can't be re-fetched. But a
**reproduction run, execution 10110 (2026-10-21, run_id `MED-MIS-20261021-145350-b47a8c`)**, used
the SAME deployed workflow versions (confirmed: `workflowVersionId` in every execution equals the
current deployed `versionId`, for all 6 workflows) and reproduced Trial-4's Run Ledger **field for
field** (same 5 child statuses, same review/failure counts, same overrides). So execution 10110 is
the trustworthy stand-in for Trial-4.

## The catch: WF-6's own top-level verdict says FAIL — but it's a false negative

`WF-6 Result.status = FAIL` ("Do not publish this run"), both for Trial-4 and for 10110. Root
cause, fully diagnosed: WF-6's `Read Final Controls` node sends 14 repeated `ranges` query
parameters to Google Sheets; n8n's HTTP node collapses repeated keys so **only the last range is
sent**, so the control only sees 1 of 14 tabs and reports every workflow's run_id as "missing" —
labelled (misleadingly) as a `run_id` **mismatch**. Confirmed empty `mismatches: {}`, not a real
inconsistency; confirmed (Google Drive read) that **all tabs/run-ids were actually present and
consistent** in the real output workbook. This is a bug in WF-6's own cross-check node, not a
business-logic defect in WF-1…WF-5.

**Bottom line:** the correct per-workflow answers are WF-1 PASS / WF-2 PASS / WF-3
PASS_WITH_WARNINGS / WF-4 PASS_WITH_WARNINGS / WF-5 PASS_WITH_WARNINGS — genuine, reproducible, and
business-correct. WF-6's own "FAIL" label on top of them is a known, diagnosed false negative
(the `Read Final Controls` repeated-`ranges` bug), not a sign that the child workflows are wrong.

Full detail: `M0-Baseline/WF6_EXECUTION_FORENSICS.md` (root-cause trace) and
`M0-Baseline/WF6_WORKFLOW_PROVENANCE.md` (version/deployment confirmation).
