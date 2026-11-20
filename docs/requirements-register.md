# Requirements Register and Requirements-to-Evidence Traceability Matrix

**Created:** Gate 0, 2026-10-22 · **Owner:** MIS migration lead · **Living document** (update at every gate; never delete rows — mark `SUPERSEDED`).
**Status vocabulary (strict):** `VERIFIED` = executed, result captured, evidence path exists · `PROTOTYPED` = exercised in Spike 0 on synthetic data, not production code · `DESIGNED` = documented only · `NOT_STARTED` · `BLOCKED_PENDING_APPROVAL` · `NOT_RUN` = environment-dependent test not executed · `PRODUCTION_APPROVED` = business-accepted (none yet).
**Nothing in this register is `PRODUCTION_APPROVED`.** Paths are relative to `C:\Medreich-MIS-Dev\` unless stated.

## A. Platform and architecture
| ID | Requirement (source) | Status | Evidence / design reference | Gap / next action |
|---|---|---|---|---|
| R-001 | SQL Server owns all material business calculation, mapping, aggregation, reconciliation (master prompt §1.1, §5-3A) | DESIGNED | `repo/docs/design/03_SQL_DATA_CONTRACT_AND_PROCEDURES.md`; oracles in parent `phase1/wf0…wf6_logic.py` | no SQL object exists; Gate 1 prototypes |
| R-002 | n8n is a thin orchestrator in a **separate MIS deployment**, not the shared n8n (§2, §5-3D) | DESIGNED | design `04_N8N_WORKFLOW_DEPENDENCY_GRAPH.md` (OPMIS-WF-*, DD-1…DD-10) | no MIS n8n exists; logical WF-0…WF-5 + WF-Error must be reconciled with OPMIS-WF-0.1…6 (see `open-questions.md` Q-014) |
| R-003 | Dedicated MIS File Service (§1.3, §5-3B) | DESIGNED | design `06_FILE_SERVER_DESIGN.md` | no code; not Inventory's `medreich-file-service` |
| R-004 | Separate Workbook Builder Service on **Windows desktop Excel** only (§5-3C) | PROTOTYPED | Spike 0: `bin/excel_job.ps1`, `bin/Invoke-ExcelJob.ps1`, `repo/spike0/*`; `test-output/evidence/spike0/spike0_results.md` | prototype only; not a service; builder must run as a Windows host process (design 05 allowed HTTP service — deployment form to be fixed) |
| R-005 | Deliverables: **8-tab client workbook + separate audit workbook** (owner 2026-10-21) | DESIGNED | design 05 §3A, design 10 §7 | sheet names/order `BLOCKED_PENDING_APPROVAL` (R-030) |
| R-006 | Native PivotTables (no static substitutes) | PROTOTYPED | Spike 0 R2/R3 (`verify_j11_V0r_full.json`: 3 authored pivots refreshed in Excel, totals match at INR 100) | client's real pivot set (6+6, page-field variants) not reproduced |
| R-007 | `GETPIVOTDATA` behaviour preserved | PROTOTYPED | Spike 0 R6 (11 read-outs correct; probes) | read-out family (`GETPIVOTDATA` vs SUMIFS) undecided — OQ-P-1 |
| R-008 | WF-0.2 produces the RAW TB consumed by WF-1 | DESIGNED | owner decision D6; design 04 DD-3 | conformance test not written |
| R-009 | Reuse only: SQL Server engine, thin n8n, separate Workbook Builder | VERIFIED (boundary) | `test-output/evidence/gate0/20261022T194911/baseline_GATE0.json` shows no change to Inventory/shared-n8n resources by MIS work | continue per gate |

## B. Business contracts
| ID | Requirement | Status | Evidence | Gap |
|---|---|---|---|---|
| R-010 | Reconciliation tolerance INR 100 (owner D1) | BLOCKED_PENDING_APPROVAL (comparison levels) | design 02 BR-11, F-4; Spike 0 R7 | **level** (row / group / account / report) per check not decided — Q-003 |
| R-011 | Decimal precision and rounding at every boundary | BLOCKED_PENDING_APPROVAL | `test-output/synthetic/spike1/fx_a…fx_d*.json` (oracle expected); `docs/spike1/SPIKE1_READINESS_ASSESSMENT.md` §4 | Python float vs SQL DECIMAL differ on half cases (FX-A 3/10 groups, FX-D 3 values); JS behaviour unmeasured (B-03) — Q-001 |
| R-012 | Nature-mismatch severity and handling | BLOCKED_PENDING_APPROVAL | design 02 D-1; legacy BLOCKING vs used-path INFO (both tested in parent repo) | proposal `NATURE-1` lives only in parent `On-Prem MIS/design/11_…` (withheld) — Q-004 |
| R-013 | Source selection (D-095) incl. authoritative/non-authoritative/pending | DESIGNED | oracle `resolve_source_selection`; fixture FX-B | SQL not implemented |
| R-014 | Missing mapping ⇒ FAIL; duplicate keys ⇒ BLOCKING; null/zero/blank semantics (blank ≠ zero) | DESIGNED | design 02 BR-08/09/32; FX-C | some rules (unmapped treatment in reporting) need confirmation — Q-005 |
| R-015 | Filename convention `MIS Report For "Month-Year"` | BLOCKED_PENDING_APPROVAL | tested on this host: a literal `"` is rejected in Windows file names (OSError 22) — recorded in parent design 11 §2 (withheld) | Q-002 |
| R-016 | Historical PBT/PAT/Total-Expenses differences (₹4,700–₹5,520) | BLOCKED_PENDING_APPROVAL | parent design 12: decomposed; ₹12,480 Admin Overheads unexplained | Q-006 |
| R-017 | Audit workbook tabs, fields, controls, evidence | BLOCKED_PENDING_APPROVAL | design 05 §3A; parent design 11 §3 (proposal, withheld) | Q-007 |
| R-018 | Required PivotTables, source ranges, formulas, GETPIVOTDATA cells, **expected pivot footprints** | PARTIAL | design 10 §5; Spike 0 footprints for 3 shapes; `PT_Mapping_TBL` off by one row | footprint rule table per shape — Q-008 |
| R-019 | Control completeness; publish only if all controls executed and passed; REVIEW only when all controls executed | DESIGNED + PROTOTYPED | `docs/spike0/SPIKE0_CLOSURE_FINDINGS.md` §6, §8; `R8_failclosed_results.json` (17+2+22 cases pass, prototype) | production implementation absent |
| R-020 | Business-approved golden case | BLOCKED_PENDING_APPROVAL | candidate G-2 only (design 10 §7); no non-scaled second period (OQ-V-2) | Q-009 |

## C. Environment and operations
| ID | Requirement | Status | Evidence | Gap |
|---|---|---|---|---|
| R-030 | Exact names and order of the 8 client sheets | BLOCKED_PENDING_APPROVAL | proposal P-A (client names with trailing spaces) in parent design 11 §1 (withheld) | Q-010 |
| R-031 | Reuse shared SQL Server only for approved MIS work; dedicated DB `MedreichMIS_Dev`; dedicated least-privilege login | NOT_STARTED | Gate 0 environment check: no MIS database exists (SQL error-log); container 4 GiB cap, `max server memory` set to 2560 MB at 14:12 UTC (RECONFIGURE not confirmed) | **no MIS-owned administrative credential path** — Q-011. 2026-10-22 (B-4): shared-instance plan, read-only access protocol, inspection queries and spike-principal/teardown drafts prepared (`docs/spike1/SPIKE1_SHARED_INSTANCE_PLAN.md`; nothing executed). 2026-10-22: review-only bootstrap/teardown **drafts** prepared (`repo/sql/draft/`, never executed; text lint `tests/test_sql_bootstrap_draft_static.py`); Q-011 stays BLOCKED until the owner approves the SQL access method 2026-10-22 (Q-026/Q-027): SIMPLE recovery decided (DL-020); dedicated Claude development identity designed, not created (DL-021, `docs/sql/MIS_CLAUDE_SQL_DEV_ACCESS_DESIGN.md`). |
| R-032 | Memory preflight (Spike 1 assessment §1) | **NOT MET** | Gate 0: Available MB samples 2861–2926 (min **2861** < 3000 gate) | Q-012 (threshold for a shared, already-running instance). B-4 (2026-10-22) did **not** change the 3,000 MB threshold; owner options are listed in `SPIKE1_SHARED_INSTANCE_PLAN.md` §6 |
| R-033 | Separate MIS n8n (own container, volume, key), no attachment to shared n8n | NOT_STARTED | — | resources/isolation/rollback document + approval before creation 2026-10-22: shared-n8n blocker B-N8N-1 documented (DL-022, R-039); no MIS credential or workflow may be placed in the shared n8n. |
| R-034 | Credentials never in source, logs, exports, history, reports | VERIFIED so far | no credential has been created; scripts contain none | secret-pattern scan now part of the suite (`test_isolation_and_determinism.py`, library/tests/config/SQL drafts); continue |
| R-035 | No commits/pushes/remotes; parent repo untouched | VERIFIED | standalone repo: 0 commits, no remote; parent HEAD `473f99b`, 132 status entries unchanged | continue |
| R-036 | Evidence never overwritten; timestamped directories | VERIFIED | Gate 0 evidence in `test-output/evidence/gate0/20261022T194911/` (new); Spike 0 hashes re-checked | continue |
| R-037 | Excel automation validated only for tested interactive desktop environment | VERIFIED (limitation) | `SPIKE0_CLOSURE_FINDINGS.md` §5-9 | no unattended/server claim |
| R-038 | Dedicated least-privilege SQL development identity for Claude (provisional `mis_claude_dev`), confined to `MedreichMIS_Dev`, owner retains control, Inventory protected | DESIGNED (not created) | `docs/sql/MIS_CLAUDE_SQL_DEV_ACCESS_DESIGN.md`; DL-021; `tests/test_sql_q027_design_static.py` | owner approval of D1 scope, trust record, client; owner-run VT-01..VT-32 NOT_RUN; Q-028..Q-034 |
| R-039 | MIS workflows and credentials must not reside in the shared n8n; runtime SQL credential restricted to `EXECUTE` on owner-approved procedures | BLOCKED - B-N8N-1 | design note §3 (Gate 0 baseline: `/n8n` container, `C:\Users\suruc\.n8n` bind mount; On-Prem MIS evidence register: API key file use 2026-10-21); DL-022 | Q-028; separate MIS n8n (R-033) or alternative A0 |

## D. Spike 0 findings that must become regression tests (master prompt §3)
**Offline suite executed 2026-10-22:** 230 passed · 7 NOT_RUN (live Excel) · 1 strict xfail (disclosed gap) · 0 failed — see `docs/regression/SPIKE0_REGRESSION_SUITE.md` (exact command, per-finding coverage, gaps G-1…G-10). "COVERED (offline)" means model + recorded-evidence + fixture/static tests passed; it does **not** mean real Excel was exercised in this task.
| ID | Finding | Evidence | Regression test status |
|---|---|---|---|
| R-S0-1 | appended rows silently omitted when the source range is not expanded | `R4_excel_variants.json` (V2) | **COVERED (offline)** 2026-10-22 — `tests/test_s0_1_appended_rows.py` (model + fixture + recorded). Live Excel counterpart NOT_RUN |
| R-S0-2 | header rename drops pivot fields; `GETPIVOTDATA` → `#REF!` | `R4_excel_variants.json` (V4), j23 | **COVERED (offline)** — `tests/test_s0_2_header_rename_and_freshness.py`. Live Excel counterpart NOT_RUN |
| R-S0-3 | unrendered pivot ⇒ `GETPIVOTDATA` returns 0 | j01/j02 `dump_before`, `R4_excel_variants.json` | **COVERED (offline)** — `tests/test_s0_3_unrendered_pivot.py` (recorded evidence taken from j12 `dump_before`). Live Excel counterpart NOT_RUN |
| R-S0-4 | `IFERROR` conceals missing item/spacing defects | `verify_j11_V0r_full.json` (probes C40–C43) | **COVERED (offline)** — `tests/test_s0_4_iferror_masking.py` (static lint + recorded j11 probes). Live Excel counterpart NOT_RUN |
| R-S0-5 | Excel lingers after `Quit`; kill only a verified new PID | j10/j21 (forced kills), j31 (kill path), fix in `bin/excel_job.ps1` | **COVERED (offline)** — `tests/test_s0_5_process_lifecycle.py` (decision function, PowerShell static scan, recorded kills). Known gap: `diag_open.ps1` (strict xfail). Live Excel counterpart NOT_RUN |
| R-S0-6 | `PT_Mapping_TBL` footprint off by one row | `SPIKE0_CLOSURE_FINDINGS.md` §7 | **COVERED (offline)** — `tests/test_s0_6_footprint.py`; rule verified only for 6 observed combinations (docs/regression §5 G-2). Live Excel counterpart NOT_RUN |
| R-S0-7 | missing control outputs fail closed; REVIEW only if all controls executed | `R8_failclosed_results.json`; oracle contrast | **COVERED (offline)** — `tests/test_s0_7_failclosed_controls.py` (policy model + legacy characterisation). Production orchestrator implementation does not exist yet (G-5) |
| R-S0-8 | Excel validated only for interactive desktop | closure §5-9 | documentation requirement VERIFIED; **COVERED (offline)** — `tests/test_s0_8_environment_classification.py` + `config/validated_excel_environment.json`. Unattended/service/remote operation remains NOT_VALIDATED |

## E. Engineering standards (master prompt §6) — adopted as acceptance rules
R-E01 explicit DECIMAL types, no floating point for money · R-E02 parameterised SQL only; validated identifiers · R-E03 unit tests for SQL logic, integration and regression suites · R-E04 no business logic in n8n Code nodes · R-E05 structured logs and audit trail per execution · R-E06 a test is "passed" only if executed with captured result; otherwise `NOT_RUN` · R-E07 no real client financial data in fixtures. Status: `NOT_STARTED` for all (no production code yet).
