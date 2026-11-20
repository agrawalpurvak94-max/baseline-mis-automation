# 00 — MIS Migration Blueprint: Index, Scope and Gates

**Project:** MIS Automation only (Inventory Automation excluded; only the three permitted *architectural principles* are reused — n8n as thin orchestrator, SQL Server as processing engine, a dedicated Excel Workbook Builder Service. No Inventory artefact is read, copied or referenced.)
**Prepared:** 2026-10-21 · **Revision 2 (2026-10-21):** incorporates the owner's **Gate 1 / Gate 2 approval with conditions** (§0) and the read-only forensics of the four client workbooks (file 10). **Status:** DESIGN APPROVED SUBJECT TO THE CONDITIONS IN §0 — **no executable code, SQL script/procedure, n8n workflow JSON or builder code has been created.** The Google reference workflows were not changed; no test, oracle, generator or workflow was run; the four client workbooks were opened read-only and are byte-identical afterwards.

## 0. Approval record and confirmed business decisions (owner message of 2026-10-21)
The owner approved Gates 1 and 2 for blueprint refinement, workbook inspection and completion of the architecture/traceability specifications. **Not authorised:** production implementation, live workflow execution, business-rule changes, any change to the Google implementation. Decisions incorporated (each is applied in the file named):
| # | Decision | Applied in |
|---|---|---|
| D1 | **Reconciliation tolerance = INR 100** (approved target rule). Not claimed as tested over multiple periods | 02 (BR-11/F-4), 03, 04 §6, 07, 08 |
| D2 | **Nature mismatch:** preserve the expected client report format and values; no unapproved classification/presentation/value change. Legacy discrepancy documented; **residual approval needed to fix the validation severity** | 02 §C D-1, 08 |
| D3 | **Native Excel pivot tables are required** (no static/values-only substitute) | 05 §3.6/§4, 07, 08 |
| D4 | Client-facing worksheet naming convention **`MIS Report For "Month-Year"`**; Excel's actual limit verified (31 chars, 7 forbidden characters; `"` is permitted) | 05 §3.2, 10 §8 (OQ-W-2) |
| D5 | **Deliverables = 8-tab client workbook + separate audit workbook** | 01, 03, 04, 05 §3A, 06, 07, 08 |
| D6 | **WF-0.2 produces the RAW TB consumed by WF-1** in the intended production flow | 01, 04 (DD-3 confirmed), 08 |
Conditions carried: the target stays File Server / SQL Server / n8n thin orchestrator / Excel Workbook Builder Service; **no final builder engine is selected** until compatibility is proven; native pivots, pivot-cache maintenance and refresh behaviour must be defined (05 §3.6); incomplete control data must be rejected (04 §6).
**Evidence tags:** **[F]** observed in code/tests/config/definitions · **[I]** inferred · **[M]** missing — needs a source, an owner decision or a proof.

## 1. What this blueprint is, and is not
- It is the **first deliverable** of the migration programme: a design precise enough to be implemented and tested, built **from the actual oracles (`phase1/wf*_logic.py`), their tests, config files, decision log and the Trial-4 artefacts**, not from the earlier forensic narrative alone.
- It does **not** resolve any open business rule by assumption. Where a source is unknown the item is marked **PROVISIONAL** and carried to `08_OPEN_DEPENDENCIES_AND_APPROVAL_GATES.md`.
- It relates to the earlier documents `On-Prem MIS/00…10` as follows: those remain the forensic record. Where this blueprint contradicts a provisional statement in docs 03/05/06/07/08, **the blueprint governs once approved**; until then both exist. Docs 02 and 05 received one correction each (Nature-mismatch severity, §D-1 in file 02).

## 2. Contents
| File | Deliverable | Answers brief item |
|---|---|---|
| `01_WORKFLOW_TO_TARGET_MAPPING.md` | Existing workflow → target architecture, per-workflow analysis (responsibility, I/O, rules, Google-specific calls, SQL vs n8n vs builder, tests, unknowns) | 1 |
| `02_RULE_AND_ORACLE_TRACEABILITY.md` | Rule ↔ oracle function ↔ test ↔ target object; precision contract; discrepancies; defects **not** to be carried over | 2 |
| `03_SQL_DATA_CONTRACT_AND_PROCEDURES.md` | Provisional tables, procedures, findings model, run lineage | 3 |
| `04_N8N_WORKFLOW_DEPENDENCY_GRAPH.md` | OPMIS-WF-0.1 … 6 (+ support workflows): triggers, inputs, procedures, outputs, errors; **fail-closed control design** | 4 |
| `05_WORKBOOK_BUILDER_CONTRACT.md` | Builder service contract: sheets, formulas, formats, pivots, blank/zero/N/A, recalculation, validation | 5 |
| `06_FILE_SERVER_DESIGN.md` | Logical zones, lifecycle, idempotency, locking, concurrency, recovery (no assumed paths/permissions) | 6 |
| `07_VALIDATION_AND_ACCEPTANCE_MATRIX.md` | Test layers, acceptance matrix, parity method, negative/control tests | 7 |
| `08_OPEN_DEPENDENCIES_AND_APPROVAL_GATES.md` | Open items, owners, Gates 1–5 with exit criteria | 8 |
| `09_IMPLEMENTATION_BACKLOG.md` | Phased backlog with explicit prerequisites | 9 |
| `11_GATE3_PREPARATION_PROPOSALS.md` | **Gate 3 preparation (2026-10-21):** proposed eight client worksheet names, file-name convention, audit workbook contents, formula lineage + pivot/GETPIVOTDATA/SQL interplay, fail-closed Nature policy; approvals A-1…A-9 | Gate 3 prep items 1–5 |
| `12_PBT_PAT_TOTAL_EXPENSES_RESIDUAL_ANALYSIS.md` | the PBT/PAT/Total-Expenses differences, decomposed without changing anything; new questions OQ-V-4…V-7 | item 6 |
| `13_GATE3_SPIKE_PLAN.md` | spike catalogue S-00…S-12, environment options, synthetic-data spec, fail-closed matrix, evidence template; **not executed** | Gate 3 plan |
| `10_CLIENT_WORKBOOK_COMPARISON_AND_REFERENCE_HIERARCHY.md` | **Revision 2:** forensics of the four client workbooks (+ Google POC export), pivot definitions, differences, recommended reference/golden hierarchy, new open questions OQ-W/P/V | approval §B–C |

Proposed folder structure (adapted from the brief after inspection — existing folders and snapshots are **not** moved):
```
On-Prem MIS/
  00…10_*.md              existing forensic record (unchanged location)
  M0-Baseline/            evidence snapshots (read-only, untouched)
  M1-Requests/            admin/IT and Finance requests (untouched)
  design/                 THIS blueprint                                   [created]
  forensics/ sql/ workflows/ workbook-builder/ tests/ config/ docs/
                          reserved by the brief; NOT created until the relevant gate is approved
```
`forensics/` is not created because the forensic record already lives at the folder root and in `M0-Baseline/`; creating a parallel folder would duplicate it.

## 3. Governing principles carried into every file
1. **SQL Server is the system of record** for inputs-as-ingested, reference data, calculations, findings, run lineage and ledger. **n8n orchestrates only** (no business `Code` nodes; business rules live in versioned SQL objects and the builder contract).
2. **The Python oracles are the executable specification.** Every SQL procedure is accepted only on equivalence against its oracle on shared fixtures (file 07 §3). The oracle is not rewritten to match SQL.
3. **Fail closed.** Missing, empty, partial, malformed or unverifiable control data is an explicit **validation failure**, never "zero mismatches". No control defaults to OK (file 04 §6).
4. **No LLM arithmetic, no fuzzy/semantic classification.** Unmapped ⇒ exception, never guessed.
5. **Disclosed hard-codes stay disclosed** (POC overrides become parameters with source/approver/scope; every active one produces a Review entry).
6. **One lineage key** (`run_id`) from the parent run through every child step, SQL row, file, workbook cell-level manifest and ledger row.
7. **No sensitive-data duplication:** reports reference hashes, counts and run IDs; row-level financial data is not copied into Markdown, tickets or logs.
8. **Storage is the owner's choice (personal OneDrive accepted).** The design hardens *processing* against sync-client behaviour (file 06 §5) without asking for the storage to change.

## 4. Gate summary (full criteria in file 08)
| Gate | Name | Passes when |
|---|---|---|
| **1** | **Mapping approval** | Owner approves files 01–02 and the discrepancy/decision list (D-1…D-n); Finance decides tolerance (OQ-T-1) and Nature-mismatch severity; scope questions OQ-S-1/OQ-S-2/OQ-X-1 answered |
| **2** | **Design approval** | Owner approves files 03–07 (SQL contract, workflow graph, builder contract, file design, acceptance matrix) |
| **3** | **Technical proof** | Environment facts obtained (SQL Server, n8n, file share, Excel host) and the compatibility spikes CT-1…CT-10 pass, including builder pivot + recalculation proof |
| **4** | **Incremental implementation** | Each workflow slice is built, oracle-equivalent and independently approved before the next starts |
| **5** | **Parallel validation** | At least the agreed number of periods run old vs new with parity report and Finance sign-off; cut-over decision is separate |

**Status after approval:** Gates 1 and 2 were approved by the owner with conditions (§0). File 08 §5 records, criterion by criterion, which exit criteria are met and which remain open; the open items do **not** reopen the approved decisions but several must be closed **before the Gate 3 technical proof can be specified** (file 08 §6). Nothing beyond design is authorised or begun; **Gate 3 needs a separate explicit authorisation** (file 08 §7).
