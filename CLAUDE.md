# On-Prem MIS — Project Operating Memory

**Last updated:** 2026-11-03 (WF-6 Finalize: the final merged 10-tab customer workbook — its
assembly (`mis_wf6_finalize.py`), publication, and the dormant/disputed-profit-centre audit — is
now wired into the SAME live n8n orchestrator as a 4-node finalization chain (17 → 21 nodes) and
**run live end-to-end successfully**: HTTP 200, 21s, master run `MED-MIS-20261103-090221-22923d`,
`status=REVIEW`, `chain_completed=True`, `failure_count=0`, published
`MIS_FINAL_REPORT_40ed6cbe7bc7.xlsx` (SHA-256 `40ed6cbe7bc717c0...`), independently SQL- and
File-Service-hash-confirmed. The dormant audit ran automatically within this same chain for the
first time ever: 6 rows, net impact −6,448.90 INR, matching the project's own prior −6,448.87
figure. Three real live-execution defects found and fixed along the way (a stale WF-4→WF-5
Input-zone hand-off file; an `executeOnce` node placed on the wrong node on the first attempt,
corrected on the second). `mis.usp_wf6_record_publication` hardened with the SAME
`@verified_match` hash-verification gate every other publication proc already has. Workbook
Builder image cut over `mis-v6` → `mis-v7` (rollback preserved). `wf6b_excel_integrity_audit.py`
and `wf6c_dormant_audit_report.py` run live for the very first time ever — 10 + 1 real defects
found and fixed, none previously exercised against real data. Full offline suite
**1,575/0/7/1**. Full detail: `docs/migration/phase-10-wf6-finalize-live-production.md`;
top-level status: `FINAL_MIS_PRODUCTION_COMPLETION_REPORT.md` (repo root). The one remaining
Excel-COM gap (a pivot-refresh pass on the LIVE-run artifact specifically) is disclosed, not a
workbook defect — see that doc §5.4/§7.2.)

**Previous update (2026-11-02, earlier session):** WF-6 Master Orchestrator: the one blocker from the prior session —
WF-1/WF-2's failure-recorder "Unknown run_id" crash — is FIXED (root cause: `$('NodeName')`
cross-node references throw when resolved from a node reached via another node's error output, an
n8n platform behaviour; fix reads `$json.run_id` first). Extended to all five phases (WF-1..WF-5
shared the identical defect). A second defect (multi-item fan-out causing concurrent duplicate
child executions) also found and fixed (`executeOnce` on WF-6's own Record nodes). **Full green
live orchestration run achieved and independently SQL-verified**: master run
`MED-MIS-20261102-143150-e3f2d4`, `status=REVIEW`, `chain_completed=True`, `failure_count=0`, all
5 children PASS/WARN/REVIEW exactly matching their own historical baselines, 0 fan-out (exactly 6
`run.run` rows for 1 master + 5 children). Full offline suite 1,405/0/7/1. The final merged 8-tab
workbook, its Excel-COM audit, and the dormant-PC audit remain NOT done — a genuinely bigger scope
than first thought, since the approved deliverable's `PL `/`BS ` tabs have never been built by any
phase's workbook builder (found by inspection, not assumed). Full detail:
`docs/migration/phase-8-wf6-offline.md` §9.x/§14.)

**Previous update (2026-10-29, earlier session):** WF-6 Master Orchestrator: SQL coordination layer
LIVE-VALIDATED both ways — PASS/REVIEW against real historical WF-1..WF-5 data, FAIL against a
genuine synthetic failure. n8n master workflow built (17 nodes, disclosed departure) and run live
three times, each time fixing a real defect; the orchestration MECHANISM is proven working — a
real WF-1 child genuinely completed end-to-end as an orchestrated sub-workflow for the first time
in this project's history. Blocked short of a full green run by one disclosed, pre-existing defect
in WF-1's/WF-2's OWN failure-recorder node wiring (not WF-6's) — **now resolved, see above**. One
disclosed, additive SQL exception made: `run_id` added to WF-1..WF-4's own `usp_wfN_finish` SELECT.

**Previous update (2026-10-29, earlier session):** File Service `Output`-zone read-back gap closed:
added `GET /files/output/:name` content route, isolated from Inventory Automation via a new `mis-v2`
image tag — never touching the shared `medreich-file-service:local` tag. 26/26 new offline tests,
28/28 pre-existing live contract tests (unaffected), 14/14 new live round-trip checks, full offline
suite still 1,326/0/7/1 (unchanged). Full detail: `docs/migration/file-service-output-read.md`.
Also recorded, NOT implemented: a future WF-6 post-run dormant/disputed-profit-centre audit
requirement — `docs/migration/wf6-dormant-profit-centre-audit-requirement.md`.)

**Previous update (2026-10-29, earlier session):** WF-5, Plant-Level MIS Engine: full
implementation, SQL, n8n, a genuine 3-level native pivot, and LIVE n8n execution — PASSED,
`business_validated=True` after its content audit landed. Found and fixed before any live success:
a `material_consumption` subtotal written as a live SUM formula over two N/A text member cells
(`#VALUE!` on real Excel recalculation, caught by `tools/verify/wf5_excel_recalc_audit.py` before
the first standalone build even shipped); the File Service's `Output` zone turned out to be
publish-only (no route to read a published file back — WF-5 reads its upstream WF-4 artifact from
`Input` instead, after a disclosed filesystem-level hand-off copy — **now resolved, see above**);
and an n8n expression-parser truncation on the embedded config JSON (adjacent `}}` braces ended the
`{{ }}` expression early). Full detail: `docs/migration/phase-7-wf5-offline.md`. WF-1 through WF-4
remain live-validated, unchanged.

> Read the shared repository instructions at the **parent** `CLAUDE.md` first — it carries the
> three-project isolation rule. This file is authoritative for On-Prem MIS.

---

## 1. Authoritative paths

**Workspace migration (2026-10-25):** the isolated workspace moved from `C:\Medreich-MIS-Dev` to
`C:\Medreich-Replica\Medreich-MIS-Dev` — copy verified byte-for-byte (858 dirs / 3,951 files /
692,547,547 bytes; full count+hash match). **Both locations run the full suite green** (952/0/7/1);
the new one is authoritative going forward, the old one is preserved, not retired. Full detail:
`docs/migration/medreich-mis-dev-migration.md`.

| Role | Path |
|---|---|
| **Runnable code + tests (authoritative)** | `C:\Medreich-Replica\Medreich-MIS-Dev\repo` |
| Runnable code + tests (preserved, pre-migration) | `C:\Medreich-MIS-Dev\repo` — still fully green |
| **Mirror (OneDrive)** | `C:\Users\suruc\OneDrive\Documents\Medreich AI\On-Prem MIS` |
| Evidence root | `<workspace>\test-output` (`ROOT`-relative; all provenance pins resolve at either location) |
| Spike 0 artefacts | `<workspace>\jobs\out` |
| **Customer drop zone** | `<workspace>\Input` (currently `Raw TB 2.xlsx` + `README.md`, present at both locations) |
| **File Service served root (unchanged by the migration)** | `C:\Medreich-Replica\files\MedreichMIS` → `/data` (`Input/`, `Output/`, `Reference/`) |
| SQL secret | `<workspace>\repo\secrets\mis_dev_app.connection.txt` |
| API keys | `C:\Medreich-Replica\secrets\` |
| Google source of record | `…\Medreich AI\MIS Google` (read-only reference) |

> **The customer drop zone is NOT the File Service root — still true after the migration.** There
> is no sync between them; moving `Medreich-MIS-Dev` under `C:\Medreich-Replica` does **not**
> change the File Service's Docker bind mount (verified live: it still sees only
> `C:\Medreich-Replica\files\MedreichMIS`, confirmed by `docker inspect`). A file in
> `<workspace>\Input` is not visible to the services until placed in
> `C:\Medreich-Replica\files\MedreichMIS\Input`. See INT-01 in `docs/migration/phase-3-wf1-offline.md`
> and §4 of the migration report.

Tests run from either location — `tests/conftest.py` asserts the parent directory is named
`Medreich-MIS-Dev` (checks the leaf name only, so it already tolerated this), and
`tests/test_isolation_and_determinism.py` accepts either full path explicitly.

---

## 2. The binding engineering rule: OFFLINE FIRST, n8n SECOND

**For every phase, in this order. Do not create or wire a phase's n8n workflow until its underlying
implementation has passed offline testing.**

1. Inspect and specify from the **executed** Google workflow
2. Implement offline (Python oracle / SQL procedures / builder service)
3. Test offline — unit, fixtures, boundaries, negative cases
4. Validate business results against the authoritative reference
5. Integration-test offline where possible (SQL contracts, idempotency, service interfaces)
6. Pass the phase's offline acceptance gate, with recorded commands and counts
7. **Only then** build the thin n8n workflow
8. Validate the exported JSON offline
9. Controlled n8n integration test
10. Capture evidence; record offline and n8n results **separately**

Always distinguish **offline tests** from **controlled integration tests** from **real business
acceptance**. A green offline suite is not business acceptance.

---

## 3. Business-behaviour authority

**The EXECUTED Google MIS workflow is the source of truth for behaviour.** Precedence:

1. The live deployed definition **and its execution payload** —
   `M0-Baseline/snapshots/20261021T152346Z/definitions/`, `…/raw_execution_payloads/`
2. The configuration and workbook tabs that workflow actually consumed
3. The Python oracles in `MIS Google/phase1/` — **secondary**; they differ from what ran
4. The hand exports in `MIS Google/docs/n8n/` — corroboration only (they predate D-074/079/081/082)

On-Prem changes **how** the process runs and stores results, never the **business meaning**.
Phase 2 reference tables must reproduce source behaviour; they are not a competing rule source.

**Correction (2026-10-27, WF-3 phase):** §3's own prior wording ("PL classification authority: the
reference workbook's `PL ` tab, under D-062") describes what D-062's TEXT says, not what any
executed Google workflow has actually DONE. The EXECUTED WF-2 (2026-08-31) and the EXECUTED WF-3
(2026-10-21, `execution_10113`, a real dynamic n8n run — see §5.3) both behave as though their
"operational/authoritative" mapping source is the **BS_PL-workbook family** (299 PL + 553 BS rows),
never the 300-row reference-workbook `PL ` tab D-062 names. Per precedence rule 1 above (the
execution payload outranks the hand-written doc), **the executed behaviour is what this project
reproduces** — both authorities stay loaded in `ref.pl_bs_mapping` for audit, but WF-2/WF-3 do not
pick the reference tab by default; see `docs/migration/phase-4-wf2-offline.md` §2 and
`docs/migration/phase-5-wf3-offline.md` §1.3/§6 for the full evidence trail.

**OQ-P2-01 RESOLVED (owner decision, 2026-10-29):** the project adopts **BS_PL_WORKBOOK** as the
single PL classification authority going forward — the source Google MIS itself actually operates
on (§3 correction above), and the only one of the two that is internally conflict-free (`Main
grouping` already had 0 conflicts against the reference `PL ` tab; the 80 `Grouping`-level
disagreements only exist because the reference tab was being compared against it, not because
BS_PL_WORKBOOK disagrees with itself). This confirms, rather than changes, WF-2 through WF-5's
existing behaviour (all five already default to BS_PL_WORKBOOK) and removes the blocker on WF-6's
final report content. `ref.parameter.pl_authority_unresolved` should be set to `0` and
`REFERENCE_WORKBOOK_PL_TAB` rows in `ref.pl_bs_mapping` kept load-bearing only as a disclosed,
non-blocking comparison dimension (`oq_p2_01_disagreement`), never as a selectable authority.

### Settled business rules

| Rule | Value |
|---|---|
| **Reconciliation tolerance** | **INR 100**, `ABS(diff) <= value`, basis `EXACT_UNROUNDED` |
| Where it lives | `ref.tolerance_policy` (scope `ALL`) + `mis.fn_within_tolerance` / `mis.usp_resolve_tolerance` (R__10) |
| **NOT used** | Google's `recon_tolerance_lakh = 0.01` (= **INR 1,000**, 10× looser) |
| **PL classification authority** | **the reference workbook's `PL ` tab, under D-062** |
| D-062 wording | COA, `Chart_of_Accounts_Mapping_Rules.md` and the BS_PL mapping **must never override** the `PL ` tab |
| Chain | WF-3 reads `PL ` → `op_main` = col D `Main grouping`, `op_mapping` = col E `Grouping`, **verbatim** |
| Section rollup | from `Main grouping` via `section_by_main` — never from COA |
| GL bifurcation | `gl < 2999999` → **BS**, else **PL** (so 2999999 is PL), matching `IF($D<2999999,"BS","PL")` |
| Lakh divisor | 100000, applied at the report boundary **only** — never before a tolerance comparison |
| **Customer deliverable** | the approved **8-tab** MIS workbook |
| 8 tabs (exact, trailing spaces are part of the name) | `PL INR `, `Mapping `, `PL `, `BS `, `Current month PL`, `Plant wise P&L`, `Plant wise`, `Plant wise income and exp pivot` |
| **Audit workbook** | generated **only after** the full WF-1…WF-6 run reaches a terminal state |
| Pivots | genuine Excel pivots via the template + `refreshOnLoad`; **never** a `SUMIFS` substitute |

Source literals are stored **verbatim**, typos included: `Sales Promotlon`, `lnterest`,
`Manfacturing `, `TBL  `, `Finance ` (8 chars), `Non Operational Income ` (23 chars).

---

## 4. SQL state — migrations V0001 … V0018

| Migration | Content |
|---|---|
| V0001–V0010 | WF-0 schema, reference data, staging/calc, contract, compression |
| **V0011** | WF-1…WF-6 reference tables + seeds |
| **V0012** | WF-1 staging, checks, lines, units, reconciliation, result |
| **V0013** | WF-1 precision fix — monetary columns widened to `decimal(38,10)` |
| **V0014** | `CLIENT_WORKBOOK` provenance + real-input-needs-hash constraint |
| **V0015** | WF-2 staging, lines, units, reconciliation, dual-authority mapping, result |
| **V0016** | WF-3 staging (RAW_TB+BUDGET), lines, triple-carry mapping, currency, budget cells, result; `ref.wf3_approved_exclusion`, `ref.wf3_budget_subtotal_label`, `ref.parameter` FX rows |
| **V0017** | WF-4 reference tables (`ref.wf4_pl_inr_line/_component/_adjustment/_subtotal_member`, `ref.wf4_budget_crosswalk/_not_consumed`), staging (`stg.wf4_cell`), calc tables (`calc.wf4_line/_unit/_fact/_fact_unit/_budget_cell/_pl_inr_result/_pivot_check/_result`), `ref.parameter` POC hardcode rows |
| **V0018** | WF-4 output publication columns (`output_file_name`, `output_sha256`, `output_bytes`, `output_published` on `calc.wf4_result`) — enforces §6's binding publication rule |
| **V0019** | WF-4 content-audit columns (`content_audit_passed`, `content_audit_evidence_path` on `calc.wf4_result`) + `mis.usp_wf4_record_content_audit` — a separate, later-arriving fact `business_validated` also requires; `status` itself is not gated on it (§5.4, §10 of the WF-4 phase doc) |
| **V0020** | WF-5 reference tables (`ref.wf5_plant_column[_member]`, `ref.wf5_line_fold[_term][_grouping]`, `ref.wf5_os_row`, `ref.wf5_pl_row`, `ref.wf5_subtotal_member`, `ref.wf5_rollup_formula`, `ref.wf5_kpi`, `ref.wf5_manual_adjustment_register`, `ref.wf5_function_reclass`), staging (`stg.wf5_cmpl_cell`), calc tables (`calc.wf5_line/_unit/_partition_check/_os_result/_os_total/_pl_result/_pl_total/_pivot_check/_reconciliation/_review/_result`) |
| **V0021** | WF-6 reference table (`ref.wf6_disclosed_item`) + calc tables (`calc.wf6_result/_child_run/_control/_review`) — master-run coordination, the disclosed-item catalog, and the control/review ledgers |

Repeatables: `R__01`–`R__08` (WF-0), **`R__09`** reference data (generated), **`R__10`** tolerance,
**`R__11`** WF-1 procedures (amended 2026-10-29, additive `run_id` in `usp_wf1_finish`'s own
SELECT — WF-6 Sec.4.x), **`R__12`** WF-2 procedures (same additive amendment),
**`R__13`** WF-3 procedures (same), **`R__14`** WF-4 reference data (generated: 58 pl_inr lines,
35 components, 14 adjustments, 37 subtotal members, 31 crosswalk rows), **`R__15`** WF-4
procedures (`usp_wf4_open / _stage_cells / _build_lines / _build_facts / _ingest_budget /
_build_pl_inr / _check_pivot / _reconcile / _prepare_workbook_payload / _record_publication /
_finish`; same additive amendment), **`R__16`** WF-5 reference data
(generated: 8 plant columns, every income/mfg-expense/support/depreciation line fold, 33 Operating
Statement rows + 34 Plant-wise P&L rows, 11 manual-adjustment-register entries, 2 OBR-10/OBR-11
function-reclass rows), **`R__17`** WF-5 procedures (`usp_wf5_open / _stage_cmpl_cells /
_build_lines / _build_partition / _build_os_pl / _check_pivot / _reconcile / _build_review /
_prepare_workbook_payload / _record_publication / _record_content_audit / _finish`),
**`R__18`** WF-6 disclosed-item catalog (5 rows, hand-maintained), **`R__19`** WF-6 procedures
(`usp_run_set_parent` (new, generic) + `usp_wf6_open / _record_child / _check_controls /
_build_review_registry / _finish / _record_publication / _record_content_audit /
_record_audit_report`; `_record_publication` amended 2026-11-03, additive
`@verified_match bit = NULL` hash-verification gate — §8's second disclosed exception),
**`R__20`** WF-6A TB Current Month procedures, **`R__21`** WF-6A PL/BS procedures, **`R__22`**
WF-6C dormant-profit-centre-audit procedures (`usp_wf6c_run_dormant_audit /
_get_audit_summary / _get_audit_detail`).

**Schema rule, enforced by `tests/test_sql_objects_static.py`:** tables live in
`ref / run / stg / calc / ctl / out`. The **`mis` schema holds only `mis.usp_*` and `mis.fn_*`** —
never a table.

| Reference table | Rows |
|---|---|
| `ref.coa` | 299 |
| `ref.pl_bs_mapping` | 1,152 = 299 (BS_PL/PL) + 553 (BS_PL/BS) + 300 (reference `PL ` tab) |
| `ref.section_map` | 7 |
| `ref.function_unit` | 30 (2 variants × 15) |
| `ref.approved_profit_centre` | 15 (V0004) |
| `ctl.reference_load` | load audit with source SHA-256 |

`ref.pl_bs_mapping` holds **both competing authorities** side by side under `source_authority`, and
**neither `ref.ref_version` row is active** — see the open decisions in §7.

---

## 5.1 WF-1 (Inputs) — current state

**Offline gate: PASSED, including real-input validation.**

| Component | Path |
|---|---|
| Business logic / oracle | `services/mis_workbook_builder/mis_wf1_inputs.py` |
| Builder route | `POST /v1/phases/mis_wf1_inputs/validate` (registered in `mis_app.py`, **additive**) |
| SQL procedures | `mis.usp_wf1_open / _stage_cells / _record_checks / _build_lines / _reconcile / _finish` |
| n8n workflow | `n8n/workflows/MIS-WF-1 - Inputs.json` — **13 nodes, inactive** |
| Generator | `n8n/build_mis_wf1.py` (deterministic, uuid5-derived ids) |
| Offline tests | `tests/test_mis_wf1_inputs.py` (80) · `tests/test_mis_wf1_workflow_static.py` (29) |
| SQL parity harness | `tests/real_dev/Invoke-Wf1SqlParity.ps1` (36 checks) |

**15 structural checks** reproduced with their executed names. `validation_ok = every check passed`.
**Strict header validation is the DEFAULT** (OQ-P3-01): a missing, blank or whitespace-only required
header FAILS. The Google defect (a blank header passing, because `expected.startsWith("") === true`)
is **not** carried into production, and stays reproducible behind `strict_header_labels=False`.

### Verified RAW TB input

| Property | Value |
|---|---|
| Owner-supplied | `C:\Medreich-MIS-Dev\Input\Raw TB 2.xlsx` |
| **SHA-256** | **`77c089b1673b0af6281acfd7f03d08281d424dc222aba028131c8af418bda674`** |
| Size | 284,554 bytes · tabs `RAW TB`, `Budget 26-27` |
| Served copy | `C:\Medreich-Replica\files\MedreichMIS\Input\MIS_RAWTB_2026-07.xlsx` (byte-identical) |
| Verified results | **386 data rows · 213 BS / 173 PL · 0 reconciliation breaches · worst 0.000001 INR** |
| Budget | 103 rows, 88 labelled, 1,414 numeric cells — **structural validation only, no arithmetic** |

> The File Service **rejects any filename containing a space** (400 `FILENAME_NOT_ALLOWED`), so the
> served name follows `MIS_<KIND>_<YYYY-MM>.xlsx`. The original is never modified or renamed.

**Provenance vs business validation** (`calc.wf1_result.source_kind`):

| `source_kind` | Real input | Business-validatable |
|---|---|---|
| `SAP_EXPORT` | yes | yes, if PASS |
| `CLIENT_WORKBOOK` | yes | yes, if PASS |
| `REFERENCE_WORKBOOK` / `FIXTURE` | no | **never** |

`business_validated = 1` requires a real-input kind **and** `PASS` **and** `validation_ok` **and**
zero breaches. A real input without its `source_sha256` is rejected by CHECK constraint.

**GL 2999999 is absent from the supplied workbook** (nearest PL GL is 3101100). The boundary rule is
unit-tested but **not exercised by real data** — do not claim otherwise.

**LIVE RUN PASSED end-to-end (2026-10-26).** n8n execution `10796`, run_id
`MED-MIS-20261026-144941-a076e4`. Builder cut over `mis-v3` → `mis-v4` (INT-03 resolved) to add the
`mis_wf1_inputs` route. SQL-confirmed: `status=PASS`, 213 BS / 173 PL / 386 rows, 0 breaches, worst
variance 0.0000009683 INR. Full detail: `docs/migration/phase-3-wf1-offline.md`.

---

## 5.2 WF-2 (TB Current Month) — current state

**LIVE RUN PASSED on its first attempt (2026-10-26).** Full detail:
`docs/migration/phase-4-wf2-offline.md`.

| Component | Path |
|---|---|
| Offline oracle | `services/mis_workbook_builder/mis_wf2_tbcm.py` (not a builder HTTP phase) |
| SQL procedures | `mis.usp_wf2_open / _stage_cells / _build_lines / _classify / _reconcile / _finish` (R__12) |
| n8n workflow | `n8n/workflows/MIS-WF-2 - TB Current Month.json` — **13 nodes**, id `FEqOXBkCFOgbdfHu` |
| Generator | `n8n/build_mis_wf2.py` |
| Offline tests | `tests/test_mis_wf2_tbcm.py` (35) + `tests/test_mis_wf2_workflow_static.py` (33) |

Independent of WF-1: own `run_id`, own `calc.wf2_*` tables, no FK to `calc.wf1_*`. Carries BOTH
`ref.pl_bs_mapping` authorities side by side per GL (OQ-P2-01, §3's correction above), flags
disagreement as non-blocking WARN, collapses nothing.

**Live PASS evidence** (run `MED-MIS-20261026-160807-667f4b`, n8n execution `10798`,
SQL-confirmed): `status=WARN` (40 real authority disagreements, OQ-P2-01) · 386/213/173 (matches
WF-1 exactly) · 0 unmapped PL GLs · 0 reconciliation breaches · GL 3104000 OK · `business_validated=1`.

---

## 5.3 WF-3 (Mapping + Currency + Budget Ingestion) — current state

**LIVE RUN PASSED on its first attempt (2026-10-27).** Authority: the EXECUTED Google WF-3
(workflow id `Q8RyFZgmpwcUPJHe`), **its real execution payload** (`execution_10113`, a genuine
dynamic n8n run, `status=success` — the design doc's "PENDING MANUAL RETEST" note is stale and
superseded by it). Full detail: `docs/migration/phase-5-wf3-offline.md`.

| Component | Path |
|---|---|
| Offline oracle | `services/mis_workbook_builder/mis_wf3_mapping.py` (not a builder HTTP phase) |
| SQL procedures | `mis.usp_wf3_open / _stage_cells / _build_lines / _apply_exclusions / _classify / _convert_currency / _ingest_budget / _reconcile / _finish` (R__13) |
| n8n workflow | `n8n/workflows/MIS-WF-3 - Mapping Currency Budget.json` — **10 nodes** (strict 8–10 limit, no IF gates), id `FY19NJQCef6fMlh1` |
| Generator | `n8n/build_mis_wf3.py` |
| Offline tests | `tests/test_mis_wf3_mapping.py` (53) + `tests/test_mis_wf3_workflow_static.py` (36) |
| SQL smoke harness | `tests/real_dev/Invoke-Wf3SqlSmoke.ps1` |

Independent of WF-1/WF-2: own `run_id`, own `calc.wf3_*` tables, no FK to `calc.wf1_*`/`calc.wf2_*`,
no Execute-Workflow edge to either. Re-derives the GL universe directly from RAW TB (no "TB Current
month" tab exists on-prem yet); `wf2_contract_ok` reported as
`NOT_APPLICABLE_ON_PREM_INDEPENDENT_BUILD`, never fabricated as true.

**Mapping authority (evidenced, not assumed):** operational (PRIMARY) = `ref.pl_bs_mapping`
`source_authority='BS_PL_WORKBOOK'` — matches the executed Google WF-3's own index sizes (299
PL / 553 BS) exactly, confirmed by the executed run's `authority_disagreement_count=2` being
whitespace-only (the known COA-vs-BS_PL pattern), not the ~80-conflict pattern a reference-tab
comparison would show. COA (`ref.coa`) is PL-only enrichment. `REFERENCE_WORKBOOK_PL_TAB` (the
D-062-named tab) is read and compared as a THIRD, non-blocking `oq_p2_01_disagreement` dimension
the executed Google run itself never computed — added so D-062's named authority is never silently
dropped from the record. See §3's correction above.

**Node budget:** 10 (limit 10, target 8 — not reachable without dropping an established
two-trigger/two-step-transfer convention). The structural-validation and already-completed gates
that WF-1/WF-2 implement as separate n8n IF nodes are pushed into SQL here instead
(`mis.usp_wf3_stage_cells(@validation_ok)` THROWs; every procedure THROWs if not `RUNNING`) — a
genuine simplification, not a corner cut.

**Live PASS evidence** (run `MED-MIS-20261027-150921-d471ce`, n8n execution HTTP 200/9s,
SQL-confirmed, identical to the pre-live SQL smoke test): `status=PASS_WITH_WARNINGS` ·
386/213/173 (matches WF-1/WF-2 exactly) · 1 exclusion (GL 2799998, D-053) · 0 unmapped PL GLs ·
2 authority disagreements (GL 4015000, 4055000) · 40 OQ-P2-01 disagreements (matches WF-2's
independently-measured figure for the same roster) · GL 3104000 OK · FX rate OK (93.68) · budget
89 source rows / 1513 normalized / 948 join-eligible / 553 subtotal, 0 duplicate/conflicting keys ·
`business_validated=1`. Controlled failure path tested directly in SQL: `usp_wf3_stage_cells` with
`@validation_ok=0` THROWs and leaves the run in `RUNNING` (no corruption).

**Disclosed, not a defect:** budget `join_eligible`/`subtotal` (948/553) differs from the executed
Google figures (951/550) by exactly 3 cells — a `=(SUM(...))/1` formula quirk on one Budget row
that a cell-level SUM regex (Google's own apparent method) misses; this build's whole-row,
label-based method is more internally consistent. No status or monetary impact. Full root-cause:
`docs/migration/phase-5-wf3-offline.md` §4.1.

---

## 5.4 WF-4 (Consolidated MIS Reporting Engine) — current state

**LIVE-VALIDATED, including FOUR real defects found across three verification rounds (all
2026-10-27/28), all fixed and re-verified on the actual republished deliverable.** Full detail:
`docs/migration/phase-6-wf4-offline.md` (§5 round one, §9 round two, §9.5 round three). Shared
builder capability inventory across every phase: `docs/migration/mis-workbook-builder-inventory.md`.

**The hard, explicit client requirement that shaped this phase:** *"whatever tabs we create inside
workbook, everything should be formula tracing, client doesn't want a number, they want to trace it
with calculation, formula's."* Every numeric cell in every WF-4 tab is a live Excel formula or a
genuine native PivotTable — never a pasted, untraceable number — except the nine disclosed,
yellow-highlighted POC-configured constants (OQ-P1-08 convention).

| Component | Path |
|---|---|
| Offline oracle | `services/mis_workbook_builder/mis_wf4_reporting.py` — port of Google's `wf4_logic.py`, derived directly from the real input (RAW_TB-independent, matching WF-3's precedent) |
| SQL procedures | `mis.usp_wf4_open / _stage_cells / _build_lines / _build_facts / _ingest_budget / _build_pl_inr / _check_pivot / _reconcile / _prepare_workbook_payload / _record_publication / _finish` (R__15) |
| **Output workbook builder** | `services/mis_workbook_builder/mis_wf4_workbook.py` — NEW builder phase `mis_wf4_reporting`, `POST /v1/phases/mis_wf4_reporting/build`. 5 sheets: `RAW TB`, `Budget 26-27` (embedded source, values), `Current Month PL` (live `SUMIFS` formulas), `PL INR` (58-line hierarchy, live formulas + 9 disclosed POC constants), `Mapping Pivot` (genuine native Excel PivotTable, authored as OOXML, no Excel COM) |
| n8n workflow | `n8n/workflows/MIS-WF-4 - Aggregation Report Generation.json`, id `nqpHmpoiKZlcBles`, **12 nodes** (limit 12, target 10 not reached — a disclosed trade-off: the first workflow to both aggregate/reconcile AND generate+publish a deliverable, forcing a single-trigger design — see §6) |
| Generator | `n8n/build_mis_wf4.py` |
| Offline tests | `tests/test_mis_wf4_reporting.py` (31) · `tests/test_mis_wf4_workbook.py` (13, grew from 9 across the second and third defect rounds — see below) · `tests/test_mis_wf4_workflow_static.py` (39) — full suite **1,205 passed, 7 skipped, 1 xfailed, 0 failed** |
| SQL smoke test | `tests/real_dev/Invoke-Wf4SqlSmoke.ps1` |

Independent of WF-1/WF-2/WF-3: own `run_id`, own `calc.wf4_*` tables, no FK to any other WF's calc
tables, no Execute-Workflow edge. Reuses the existing, stateless `mis_wf1_inputs` builder phase
purely to parse RAW TB + Budget — no new intake phase. Uses BS_PL_WORKBOOK for its own
classification, same as WF-3 (§3 correction) — not the reference `PL ` tab.

**A real defect was found during final, independent verification, not caught by SQL/File-Service/
hash checks:** the `Mapping Pivot`'s `CoCd` field (a STRING company code) was wrongly treated as
numeric, and Python's `!r` (repr) formatting wrapped its computed min/max in literal quote
characters (`minValue="'1000'"`) — invalid XML that `openpyxl`'s strict reader rejected, though
xlsxwriter's write path and Excel's own lenient reader both tolerated it. **This reached a
published, hash-verified, SQL-confirmed "successful" live deliverable** before a genuinely final
`openpyxl` content inspection caught it. Fixed: `CoCd` added to the string-shared-items set, every
`!r` replaced with plain string interpolation across the pivot XML. Full remediation sequence (fix
→ full regression → image rebuild → live re-run → independent re-verification from all four
angles: SQL, builder headers, File Service metadata, on-disk hash, AND this time a clean `openpyxl`
load) and the standing lesson for future workbook-authoring phases — **a builder phase that writes
a NEW file format needs its OWN dedicated content-level test module from the start, not retrofitted
after a live defect** — `docs/migration/phase-6-wf4-offline.md` §5.

**Builder cutover: `mis-v4` → `mis-v5`** (adds `mis_wf4_workbook.py`), then rebuilt in place FIVE
times more within this same phase (the CoCd/pivot fix, removing temporary debug `print()` logging,
the RAW TB/lakh-division fix, and the sheet-qualifier fix below) — every rebuild kept the same
`mis-v5` tag, since each is a forward-fix to the same cutover, not a new version boundary. The
`mis-v4` rollback container remains the preserved fallback.

**A SECOND round of real defects (2026-10-28), reported by the owner against the published file**
(`MIS_WF4_REPORT_8f56f40ac2aa.xlsx`, the file this section had previously declared final and
clean) — preserved as evidence before any action, then root-caused with no guessing:

1. **The embedded RAW TB tab silently dropped all 213 BS lines.** `usp_wf4_prepare_workbook_payload`'s
   `raw_rows` query filtered `calc.wf4_line` to `gl_class = 'PL'` — correct for `facts` (Current
   Month PL genuinely is PL-only), wrong for the embedded tab, whose job is to be a faithful copy
   of the real 386-line source. The 173 PL rows that remained sat at their ORIGINAL source row
   numbers (219–391, where PL lines happen to fall in the real file) — 213 genuinely blank rows
   below the header, exactly matching the "headers but no data" report. **Fix:** removed the
   `gl_class = 'PL'` filter; `l.row_no` is used unchanged (it is already contiguous 6…391 for the
   full 386-line set, since `usp_wf4_build_lines` restricts staged rows to `row_no >= 6`). A first
   attempt instead re-sequenced `row_no` from 1 via `ROW_NUMBER()` — this was WRONG (collided with
   the header row) and was caught by a full-sheet scan before shipping anywhere live.
2. **Every Current Month PL amount formula was missing the lakh conversion.** Google's own
   `wf4_logic.py` states its convention in its own first lines — "Amounts are INR lakhs" — which
   the cached values correctly followed, but the `SUMIFS` formulas summed RAW TB's un-lakhed
   rupee columns directly, computing 100,000× too large on any real Excel recalculation. **Fix:**
   every amount formula in `_write_current_month_pl` now divides by a new `LAKH_DIVISOR = 100000`
   constant.

Neither defect was caught by the §5 fix's own test module, because that module checked that a
formula EXISTS and has the right SHAPE, never that its value is independently correct. Three new
tests close that gap, the key one (`test_current_month_pl_amounts_match_independent_recompute_from_raw_tb`)
independently recomputing all 2,595 fact×unit amounts in plain Python from the raw input and
asserting they match the cached value — never trusting the workbook to grade itself.

**Round-two live PASS evidence** (run `MED-MIS-20261027-190526-adbc65`, output
`MIS_WF4_REPORT_727c8c343e87.xlsx`): all SQL/File-Service/hash checks passed, but §9's own claim
that this file was "correct" was premature — see round three.

**A THIRD defect (2026-10-28), found only when the owner opened `MIS_WF4_REPORT_727c8c343e87.xlsx`
in real Microsoft Excel:** every amount in `Current Month PL`, `PL INR`, and `Mapping Pivot`
genuinely showed `0`. Root cause: `_range()` built RAW TB range references (`$D$6:$D$1048576`)
with NO sheet-name prefix, so every `SUMIFS` searched the CURRENT sheet (`Current Month PL` itself,
where column D is text, never a GL number) instead of `RAW TB` — evaluating to 0 the instant Excel
recalculated. **No check in rounds one or two could have caught this**, because every one of them
— `openpyxl` cached-value reads, independent recomputation from raw input, substring checks —
operates on the CACHED value, which is set independently from SQL truth in Python and is correct
regardless of whether the formula text could ever reproduce it. `openpyxl` never evaluates a
formula, and no formula-evaluation engine (Excel COM, LibreOffice, a Python library) is available
in this environment — the owner's own Excel was the only thing capable of catching it. **Fix:**
`_range()` now returns a sheet-qualified range; a dead, unused sibling helper that already had the
correct logic was deleted rather than left beside the bug as a landmine. New test
(`test_current_month_pl_formulas_are_sheet_qualified`) independently reconstructs the EXACT
expected formula text from first principles and asserts exact equality — the only test in this
module that checks what a formula's range references actually point at, not merely whether a
cached number agrees with one.

**Final live PASS evidence, post-third-fix** (run `MED-MIS-20261028-130829-886bd7`, output
`MIS_WF4_REPORT_3ace20320bf2.xlsx`; independently confirmed from SQL + File Service metadata +
on-disk SHA-256 + an audit of EVERY `SUMIFS` formula in the published file — 3,067 found, 0 missing
the sheet qualifier; `PL INR` cached values now genuinely non-zero, e.g. `Total Sales = 8869.6458`,
matching the pre-live SQL smoke test exactly): `status=PASS_WITH_WARNINGS` ·
`output_published=True` · `pivot_reconciled=True` · `budget_residual_within_tolerance=True` ·
`pl_reconciliation_ok=True` · `unmapped_pl_gl_count=0` · workflow restored to `active=false`
afterward. Both `MIS_WF4_REPORT_8f56f40ac2aa.xlsx` and `MIS_WF4_REPORT_727c8c343e87.xlsx` remain on
disk (no-deletion policy) but are both now KNOWN defective and superseded.

**Infrastructure note, unrelated to this defect:** Docker Desktop itself was found stopped at the
start of this third round (not just a single stopped container, the recurring pattern §5.2/§5.3
already document) — restarted, and `medreich-mis-workbook-builder`/`medreich-mis-file-service`/
`n8n` (none configured to restart automatically) were brought back up manually before rebuilding.

**Controlled failure path, tested directly against SQL** (disposable run
`MED-MIS-20261027-173457-b9f744`, left `RUNNING`, not cleaned up per the standing no-deletion
policy): `mis.usp_wf4_stage_cells(@validation_ok=0)` THROWs error 50442,
`"the shared builder's structural validation did not pass - WF-4 cannot proceed on an unvalidated
input (fail closed)"`, and leaves the run's status unchanged — the same proven pattern as WF-3's own
failure-path test.

**A FOURTH round (2026-10-28), owner-directed independent re-audit, found and fixed via a REAL
Excel recalculation for the first time** (`tools/verify/wf4_excel_recalc_audit.py`, pywin32 COM
automation — Excel Desktop turned out to be installed on the dev machine the whole time, only
`pywin32` was missing): (1) PL INR's component join compared a component's `section` (WF-4 report
section) against `op_main` (the raw BS_PL vocabulary) — different vocabularies that never match, so
every DETAIL component's SUMIFS evaluated to 0 on real recalculation; fixed to join on the correct
`section` field (now also selected into the payload) via a GL-exact `SUM(SUMIF(...))`, not a
fragile label-text match. (2) RAW TB row 5 was missing every plant/unit code header. (3) A Budget
SUBTOTAL formula's `IFERROR($C$n,0)` didn't catch a literal `"N/A"` sibling, cascading a `#VALUE!`
through EBITDA/EBIT/PBT/PAT; fixed with `IFERROR(N($C$n),0)`. (4) A DETAIL line defined only by
adjustments (no components, no hardcode) fell through every branch and left its Actual cell blank,
which Excel treats as 0 — a real, wrong PBT/PAT on recalculation. All five fixed; 4,137 PL
INR/Current Month PL formula cells re-checked against a real Excel recalculation, 0 mismatches.
Live re-validated: run `MED-MIS-20261028-162105-a4b38e`, published `MIS_WF4_REPORT_849f894fe5a5.xlsx`
(SHA-256 `849f894fe5a5...`, independently confirmed), `status=PASS_WITH_WARNINGS` ·
`content_audit_passed=True` · `business_validated=True`. Full detail:
`docs/migration/phase-6-wf4-offline.md` §10.

Neither OQ-P2-01 nor OQ-P2-02 blocks WF-4's technical gate (§7) — both remain owner/Finance
decisions that affect only its PL INR figures' final content, not its internal consistency.

---

## 5.5 WF-5 (Plant-Level MIS Engine) — current state

**LIVE-VALIDATED (2026-10-29), `business_validated=True`.** Full detail:
`docs/migration/phase-7-wf5-offline.md`.

| Component | Path |
|---|---|
| Offline oracle | `services/mis_workbook_builder/mis_wf5_reporting.py` — direct port of Google's `wf5_logic.py` |
| Business config | `services/mis_workbook_builder/wf5_report_config.json` (verbatim from Google's `wf5-config.json` except the centralized INR 100 tolerance and the Excel-31-char-safe pivot tab name) |
| SQL procedures | `mis.usp_wf5_open / _stage_cmpl_cells / _build_lines / _build_partition / _build_os_pl / _check_pivot / _reconcile / _build_review / _prepare_workbook_payload / _record_publication / _record_content_audit / _finish` (R__17) |
| **Output workbook builder** | `services/mis_workbook_builder/mis_wf5_workbook.py` — NEW builder phase `mis_wf5_reporting`, `POST /v1/phases/mis_wf5_reporting/parse` (xlsx → cell JSON, keeps parsing out of n8n) + `POST .../build`. 6 tabs: embedded read-only `Current Month PL`, `Plant-wise Operating Statement` (live formulas), `Plant-wise P&L` (live cross-sheet references), `WF-5 Config` / `WF-5 Review` (disclosure values), `Plant wise income and exp pivot` (genuine native 3-level pivot — Main grouping > Grouping > GL rows) |
| n8n workflow | `n8n/workflows/MIS-WF-5 - Plant-Level Reporting.json`, **12 nodes** (limit 12, target 10 — same floor WF-4 established for aggregate+publish workflows) |
| Generator | `n8n/build_mis_wf5.py` |
| Offline tests | `tests/test_mis_wf5_reporting.py` (57) · `tests/test_mis_wf5_workbook.py` (18, content-level, written from the start) · `tests/test_mis_wf5_workflow_static.py` (35) |
| SQL smoke test | `tests/real_dev/Invoke-Wf5SqlSmoke.ps1` |
| Excel recalc audit | `tools/verify/wf5_excel_recalc_audit.py` |

Independent of WF-1/WF-2/WF-3/WF-4: own `run_id`, own `calc.wf5_*` tables, no FK to any other
WF's calc tables, no Execute-Workflow edge. **Input contract:** the latest validated On-Prem WF-4
output workbook's own `Current Month PL` tab, READ ONLY, consumed via a NEW builder `/parse`
route (keeps xlsx parsing out of n8n Code nodes). Classification (Main grouping / Grouping) is
carried VERBATIM from `Current Month PL` — WF-5 never re-derives it.

**A real defect found by this phase's own content-level test module, before any live run:** the
`material_consumption` SUBTOTAL (whose two members are themselves N/A text cells, per-plant COGS
being out of scope, OBR-12) was written as a live `SUM` formula over those text cells —
`#VALUE!` on real Excel recalculation despite a correct-looking cached value of `0.0`. Fixed: the
subtotal writer now renders `"N/A"` across every column whenever any member — or the SQL-computed
`total_is_na` flag — says the row itself is N/A. After the fix: **0 mismatches across 374 formula
cells**, confirmed on both the standalone build and the final live-run artifact; the pivot's own
materialized grand-total row (Excel builds the visible grid from the authored cache on open) was
independently compared to the oracle's per-profit-centre totals — exact match on all 15 profit
centres.

**A real infrastructure constraint found live, not assumed:** the File Service's `Output` zone was
**publish-only** — `GET /files/output/<name>` (content, not `/metadata`, which works) returned 404
`NO_SUCH_ROUTE` by design; `PUT /files/input/` and any `/files/reference/` route are likewise not
exposed via the API. WF-5 therefore read its upstream WF-4 artifact from the `Input` zone instead,
after a disclosed, filesystem-level copy of the validated WF-4 output into
`Input\MIS_WF4OUTPUT_2026-07.xlsx` (byte-identical, SHA-256 verified) — the SAME mechanism that
already populates every other `Input`-zone file here.

**RESOLVED 2026-10-29 (same day, later session):** the File Service now exposes
`GET /files/output/:name` content read-back, scoped to `OUTPUT_DIR` with the same auth/path-safety
controls every other route already uses, built into a new MIS-only image tag
(`medreich-file-service:mis-v2`) that never touches the shared `:local` tag Inventory Automation's
own containers reference. Full root cause, route contract, and verification evidence (26/26 new
offline tests, 28/28 pre-existing live contract tests unaffected, 14/14 new live round-trip
checks): `docs/migration/file-service-output-read.md`. WF-5's own run above predates this fix and
used the filesystem hand-off; that evidence stands unchanged. **A future WF-6 build should read a
published WF-4/WF-5 Output artifact directly via the new route** rather than repeating the
hand-off.

**Live PASS evidence** (workflow id `Z9D4vogubOz4ltkw`, run `MED-MIS-20261028-192015-afb605`, n8n
execution HTTP 200/~5s, SQL-confirmed independently of the n8n response): `wf4_output_sha256`
matches the real upstream file exactly · `pl_fact_count=173` (matches WF-1..WF-4 exactly) ·
`partition_ok=True` · `reconciled=True` · `hard_fail_count=0` · `warning_count=1` (R2, dormant
profit centres, same pattern every prior run showed) · `status=PASS_WITH_WARNINGS` ·
`output_published=True` · published file `MIS_WF5_REPORT_ebbe03318c67.xlsx` (51,781 bytes, SHA-256
`ebbe03318c676c64efd2b255603e9b40c71aad074e2d9429f7363d1807fba17e`) verified byte-for-byte on the
File Service's served root · real Excel recalculation on that EXACT published file: 0 mismatches ·
`content_audit_passed=True` and `business_validated=True` after `mis.usp_wf5_finish`'s deliberate
re-callability let it recompute once the content audit landed · workflow restored to `active=false`
afterward. Controlled failure path tested directly in SQL: `usp_wf5_stage_cmpl_cells` with
`@validation_ok=0` THROWs error 50502 and leaves the run's status unchanged.

Every manual/external/unresolved item from the client's own `Plant wise` / `Plant wise P&L` /
`Plant wise income and exp pivot` workbook tabs (export reallocation, per-plant RM-PM, the
company-level COGS plug, the Hedging row, the Japan carve-out, CCPC/quantity, MTD/prior-period
columns, the CO `*0` difference, and the OBR-10/OBR-11 function-reclass carry-forward) is disclosed
in `WF-5 Review`, never applied — neither OQ-P2-01 nor OQ-P2-02 blocks WF-5's technical gate.

---

## 5.6 WF-6 (Master Orchestrator) — current state

**FULL GREEN LIVE RUN ACHIEVED AND INDEPENDENTLY SQL-VERIFIED (2026-11-02).** Master run
`MED-MIS-20261102-143150-e3f2d4`: `status=REVIEW`, `chain_completed=True`, `failure_count=0`,
`review_count=33`; children WF-1 PASS / WF-2 WARN / WF-3,4,5 PASS_WITH_WARNINGS, each recorded
exactly once (6 `run.run` rows total for the whole orchestration — 1 master + 5 children, no
fan-out), all 5 lineage-linked. Two real defects found and fixed to get here (full root cause,
fix, and evidence: `docs/migration/phase-8-wf6-offline.md` §9.x): (1) `$('NodeName')` cross-node
references throw when resolved from a node reached via another node's error output (an n8n
platform behaviour) — fixed in WF-1 through WF-5's own failure recorders by reading `$json.run_id`
first; (2) a child's multi-item terminal SQL output fanned out into 2-3 CONCURRENT re-invocations
of the next child — fixed via `executeOnce` on WF-6's own Record nodes. **Final merged 8-tab
workbook, its Excel-COM audit, and the dormant-PC audit remain NOT done** — see §14 of that doc:
the approved deliverable's `PL `/`BS ` tabs have never been built by any phase's workbook builder,
a materially bigger scope than "merge existing artifacts."

| Component | Path |
|---|---|
| SQL tables | `ref.wf6_disclosed_item`, `calc.wf6_result/_child_run/_control/_review` (V0021) |
| SQL procedures | `mis.usp_run_set_parent` (new, generic) + `mis.usp_wf6_open / _record_child / _check_controls / _build_review_registry / _finish / _record_publication / _record_content_audit / _record_audit_report` (R__19) |
| Offline oracle | `services/mis_workbook_builder/mis_wf6_orchestrator.py` — decision logic only (status normalisation, ordering, control ledger, PASS/REVIEW/FAIL ladder); WF-6 never recomputes a GL figure |
| n8n workflow | `n8n/workflows/MIS-WF-6 - Master Orchestrator.json`, id `zUbVurU4ScOb9WpO` — **17 nodes** (disclosed departure from the 10-12 target: 5 genuine children × 2 real nodes each) |
| Generator | `n8n/build_mis_wf6.py` |
| Offline tests | `tests/test_mis_wf6_orchestrator.py` (34) · `tests/test_mis_wf6_workflow_static.py` (31, +2 for the fan-out fix) |
| Live SQL smoke | `tests/real_dev/Invoke-Wf6SqlSmoke.ps1` — against REAL historical WF-1..WF-5 run data |
| Live n8n driver | `tests/live_n8n/mis_wf6_live.py` |

**Master run lineage, not a new mechanism:** `run.run.parent_run_id` has existed, unused, since
**V0002**; `ref.workflow_step` already seeded a `WF-6` row at `step_order=8` since **V0004** — this
project was designed for a master orchestrator from its very first migration. WF-6 mints its own
run_id with **no** `@parent_run_id` (top of the lineage) and links each child's run_id to it via
the new, generic `mis.usp_run_set_parent` — never touching a child's own result/review data.

**Deliberately NOT reproducing the Google WF-6 defect:** the executed Google WF-6's
`run_id_consistency` control scraped a run_id out of a 14-range sheet read and got a false
`MISMATCH` when the read silently collapsed to 1 range (`M0-Baseline/WF6_EXECUTION_FORENSICS.md`
RC-1/RC-2). On-prem, `mis.usp_wf6_record_child` re-queries the child's OWN `calc.wfN_result` row by
the run_id it itself returned — nothing is ever scraped, so this defect class cannot recur.

**One disclosed, additive SQL exception to "do not alter WF-1..WF-5":** `usp_wf1_finish` /
`usp_wf2_finish` / `usp_wf3_finish` / `usp_wf4_finish` never returned their own `run_id` in their
terminal SELECT (only WF-5's did) — without it WF-6 cannot identify which result row a given
Execute-Workflow call produced. Fixed by adding `run_id = @run_id` as one new column to each of
their existing final SELECTs — purely additive, no existing column/value/rule changed, verified
live against the real historical runs (unchanged statuses) and via two full live SQL smoke
re-runs (WF-3, WF-4 — figures byte-identical to what this file already documented).

**Live SQL verification, against real historical data (not fixtures):** master run opened; WF-1
(PASS), WF-2 (WARN→REVIEW), WF-3/4/5 (PASS_WITH_WARNINGS→REVIEW) all recorded, FK-verified, and
lineage-linked; controls all `ok` (`chain_completed`, `run_id_consistency`,
`output_workbook_consistency`, `tolerance_consistency=100`); Review Registry built 33 rows (5
disclosed-catalog + 28 real WF-5 review rows folded in); **final status = REVIEW** — chain
complete, 0 failures — matching the project's own stated goal (`WF6_NEXT_STEPS.md` decision C1(a):
the parity outcome a WORKING control would give, not Google's false FAIL. A separate synthetic-FAIL
scenario live-confirmed the other half of the ladder: the failing child IS recorded (audit trail
preserved) and the proc THROWs immediately, halting the chain, with `usp_wf6_finish` correctly
reporting `FAIL`.

**Live n8n verification — real progress, not yet a full green run:** three live attempts, each
fixing a genuine defect found live: (1) children must be activated BEFORE the parent that calls
them via Execute Workflow — the reverse of every prior phase's own requirement; (2) each child's
own `executeWorkflowTrigger` declares an input schema with empty-string defaults, so a caller must
supply every field that child's own standalone live driver already proves correct, not just
period/mode/company_code; (3) `waitForSubWorkflow` surfaces every result set a child's terminal
multi-EXEC SQL node produces as a separate item — the real run_id/status pair is the LAST one, not
the first (`.last()`, not `.first()`). After all three fixes: **a real WF-1 child genuinely
completed end-to-end as an orchestrated sub-workflow** (`status=PASS, business_validated=true`) —
the first genuine inter-workflow execution edge in this project's history — correctly recorded and
lineage-linked. The chain then reached WF-2, which **also** genuinely completed its own real
business pipeline correctly (`status=WARN, business_validated=true`, matching its own documented
baseline exactly) — but a pre-existing, never-before-exercised defect in WF-2's OWN
`Record WF-2 Failure` node wiring threw an unrelated SQL error in parallel, making the whole child
execution report as failed to n8n despite the real pipeline having already succeeded. **This is a
defect in WF-1's/WF-2's OWN shipped failure-recording wiring, not in WF-6** — fixing it needs
owner authorisation (it would touch validated WF-1/WF-2 node wiring beyond the one disclosed
additive change already made) and is recorded as the exact next blocker, not silently worked
around or hidden behind a vaguer "integration pending" note.

**Both attempted master runs left exactly as produced** (no cleanup, no-deletion policy):
`MED-MIS-20261029-155218-05eca7` and `MED-MIS-20261029-155403-92e199`, each `status=RUNNING` with
exactly one correctly-recorded child (WF-1, PASS). n8n and all six workflows (WF-6 + 5 children)
confirmed `active=false` after every attempt.

**RESOLVED 2026-11-03 (same-day continuation, WF-6 Finalize):** every item the paragraph above
once disclosed as not implemented is now implemented, wired into this SAME live orchestrator, and
**run live successfully end-to-end**. The final merged 10-tab customer workbook (`Plant wise Exp`
user-deferred per phase-9's own closing addendum — the approved deliverable is 10 tabs, not 8) is
assembled by a new builder route (`mis_wf6_finalize.py`, delegating to the already-Excel-COM-
audited `mis_wf6a_final_workbook.build()` from Phase 9), published through the File Service, and
followed by the dormant-profit-centre audit — all as 4 new nodes appended to WF-6's own workflow
(17 → 21 nodes): `Prepare Final Workbook Payload` → `Build Final Workbook` → `Publish Final
Workbook` → `Record Final Publication + Dormant Audit`. **Live run, 4th attempt (the first 3 each
found and fixed a real defect — a stale WF-4→WF-5 Input-zone hand-off file, then an `executeOnce`
node-placement mistake, corrected on retry): HTTP 200, 21s**, master run
`MED-MIS-20261103-090221-22923d`, `status=REVIEW`, `chain_completed=True`, `failure_count=0`,
`review_count=33`, all 5 children lineage-linked (WF-1 PASS, WF-2/3/4/5 REVIEW, 0 FAIL), all 4
controls `ok=True`. Published `MIS_FINAL_REPORT_40ed6cbe7bc7.xlsx` (248,577 bytes, SHA-256
`40ed6cbe7bc717c038bc931232624102c6f1f99e4870ec408137062329839451`) — independently confirmed via
a SEPARATE `GET /files/output/...` read-back (byte-for-byte match) and a SEPARATE SQL query
(never the n8n response alone). Re-opened with `openpyxl`: all 10 tabs present in the exact
required order; `PL INR !B14` ("Total Sales") = a genuine live formula, not a pasted number. The
dormant audit (`mis.usp_wf6c_run_dormant_audit`, V0022/R__22) ran AUTOMATICALLY within this same
chain for the first time ever (every prior run of it was a separate manual script call):
`audit_row_count=6`, `net_impact_lakh=-0.064489` (−6,448.90 INR, matching the project's own prior
−6,448.87 figure for OQ-P2-02 within rounding); its own report generated and
`mis.usp_wf6_record_audit_report` recorded (`audit_report_generated=True`). `mis.
usp_wf6_record_publication` hardened with an additive `@verified_match bit = NULL` parameter
(THROW 50636 if not explicitly 1) — the SAME hash-verification gate `usp_wf4_record_publication`/
`usp_wf5_record_publication` already had; safe to add since this proc had zero live callers before
this phase. Workbook Builder image cut over `mis-v6` → `mis-v7` (adds `mis_wf6_finalize.py` + its
`mis_wf6a_*` dependency closure + `wf5_report_config.json`; `mis-v6` preserved as
`medreich-mis-workbook-builder-v6-rollback`). `tools/verify/wf6b_excel_integrity_audit.py` (the
formal 31-step Excel-COM audit) and `tools/verify/wf6c_dormant_audit_report.py` were both run live
for the very first time ever this phase — neither had ever actually completed a successful
execution before. Ten real defects found and fixed in the former (a COM pivot-indexing bug, a
stale pywin32 type-library cache, a missing post-rebuild settle delay, wrong hardcoded
manual-input cell addresses, unrealistic formula-count thresholds, a wrong cross-sheet-dependency
assertion, a missed verbatim-typo label spelling, a hardcoded ODBC driver version not installed on
this machine, and a genuine SQL `TOP 1` bug that silently discarded 3 of 4 reconciliation
figures), one in the latter (the same ODBC-driver fix). After every fix: structural, manual-input,
and SQL-reconciliation checks all pass cleanly, including an exact 0.0-delta match on
`total_sales`/`ebitda`/`pbt`/`pat` against a genuinely Excel-recalculated copy. **The one disclosed
gap:** a full Excel-COM pivot-refresh pass specifically on the LIVE-run artifact remains
intermittently blocked by genuine host memory pressure on this dev machine (measured 2.36 GB free
of 15.34 GB, none of it Excel-attributable) — not a workbook defect; the SAME code path already
completed a full clean 20,650-cell, 0-mismatch Excel-COM audit on the Phase-9 standalone candidate
in an earlier session. Full detail: `docs/migration/phase-10-wf6-finalize-live-production.md`.

---

## 6. n8n architecture rules

- **n8n is a thin orchestrator. No business logic in any node.** WF-1 has **zero Code nodes**.
- **Maximum 14 nodes per workflow**, target ≤12 where practical. WF-1/WF-2 are 13: the 13th is the
  File Service read, so the builder never gets filesystem access (the proven WF-0.1 v2 two-step
  pattern). **WF-3's own directive set a stricter 8–10 node ceiling**; it hits exactly 10 by pushing
  both the structural-validation gate and the already-completed gate into SQL (THROW) instead of a
  separate n8n IF node per gate — see §5.3. **WF-4's own directive set a 8–12 ceiling** and it needs
  all 12: it is the first workflow to both aggregate/reconcile AND generate+publish a deliverable in
  the same graph, which forced dropping the usual second trigger (n8n refuses to activate a
  workflow whose only trigger is a bare Manual Trigger — found live, 2026-10-27) in favor of a
  single `executeWorkflowTrigger` — see §5.4. **WF-5's own directive set the same 8–12 ceiling**
  (the same two responsibilities as WF-4 — aggregate/reconcile AND generate+publish — land at the
  same 12-node floor; see §5.5). **WF-6's own directive is the same 10–12 target, with an explicit
  "do not evade the count by hiding processing in a child workflow or omitting error handling"
  instruction** — it discloses 21 (17 as of Phase 8, +4 for the Phase-10 finalization chain): 5
  genuine children × (one Execute Workflow call + one FK-verified SQL adjudication, never
  collapsed) = 10, plus 2 triggers + config + run-open + finish + a 2-node failure path = 17, plus
  the one-time final-workbook assembly/publish/dormant-audit chain (prepare payload → build →
  publish → record+audit) = 4 more; see §5.6. Treat per-workflow node budgets as set by that workflow's own
  directive, not a single global number.
- Credentials referenced **by name** with `id: "REPLACE_AT_IMPORT"`. No secret ever in an export.
- Node types restricted to those already proven by the deployed WF-0.1 v2 / WF-0.2 v2.
- Every fallible node routes `onError: continueErrorOutput` → failure recorder → `stopAndError`.
- Every interpolated T-SQL literal doubles the quote: `N'{{ String(x ?? '').replace(/'/g, "''") }}'`.
- Workflows ship **inactive**.

### Output-file publication (binding for every workflow that generates a deliverable)

**WF-4 is the first workflow to exercise this rule live** (2026-10-27, §5.4) — a real defect (§5.4's
CoCd/pivot-cache bug) reached a published, hash-verified deliverable before a content-level check
caught it, underlining that steps 4–5 below verify transport integrity, not internal well-formedness
— both are required. WF-5/WF-6 follow the same rule.

**Reading a published Output file back (2026-10-29):** the File Service now supports this directly
— `GET /files/output/:name`, same auth/path-safety contract as every other route — see
`docs/migration/file-service-output-read.md`. A phase that needs to CONSUME a prior phase's
published deliverable (the WF-4→WF-5 edge; any future WF-6 edge) should use this route rather than
a filesystem-level hand-off; WF-5's own live run predates this fix and used the hand-off
(disclosed, not retroactively changed — §5.5).

1. Generate the output into `<workspace>\Output\`.
2. **Publish it through the File Service** to the corresponding served location — never report a
   file as delivered just because it exists on the dev-workspace filesystem.
3. Use a **File Service-safe filename** — no spaces (verified: the File Service rejects any
   filename containing a space with `400 FILENAME_NOT_ALLOWED`; see INT-02 in
   `docs/migration/phase-3-wf1-offline.md`).
4. **Verify the published copy**: same size, same SHA-256 as the generated file. Record
   destination path, filename, hash, run_id and timestamp in run evidence.
5. **Success may be reported only after publication is verified.** A generated-but-unpublished
   file, or a publication whose hash does not match, is a run **FAIL**, not a PASS with a caveat.
6. Retries must not create misleading duplicates or corrupt a prior valid deliverable — reuse the
   established idempotent-finish pattern (`usp_wf1_finish`'s terminal-state protection is the model).
7. The audit workbook follows the same rule, but is generated **only after** the full WF-1…WF-6
   chain reaches a terminal state — never speculatively, never per-workflow.

---

## 7. Open decisions (owner / Finance)

| ID | Item | Blocks |
|---|---|---|
| ~~OQ-P2-01~~ | **RESOLVED (owner decision, 2026-10-29): BS_PL_WORKBOOK is the single PL classification authority.** D-062 had named the reference `PL ` tab instead; the Phase 2 directive named the BS_PL workbook. They differed on **80 `Grouping` values** plus 1 extra GL (5100450) — but `Main grouping` always had **0** conflicts, and BS_PL_WORKBOOK is internally conflict-free (the 80 disagreements only existed against the reference tab). Decision: adopt the source Google MIS itself actually operates on (§3 correction; the EXECUTED Google WF-3 behaves as though BS_PL_WORKBOOK is its real authority), matching what WF-2/WF-3/WF-4/WF-5 already default to. `ref.parameter.pl_authority_unresolved` to be set to `0`; `REFERENCE_WORKBOOK_PL_TAB` rows stay in `ref.pl_bs_mapping` as a disclosed, non-blocking comparison only. `docs/migration/pl-classification-working-authority.md` collects the full cross-phase evidence. | — (final report content for WF-6 can now assert BS_PL_WORKBOOK-classified figures) |
| **OQ-P2-02** | **The five "dormant" units are not dormant.** Google drops 1120/1150/1460/1715/1799 from the function split; the client workbook includes them in Manufacturing. Measured net **−6,448.87 INR** = 64× the tolerance. Both variants recorded in `ref.function_unit`. WF-4 uses the GOOGLE_CONFIG (dormant-dropped) variant, matching Google's executed behavior; WF-5 inherits this unchanged (its own reconciliation R2 independently measures the dormant OTHER column at 0.3091 lakh over the centralized tolerance, disclosed as a WARNING, never forced to zero). Unresolved otherwise. | **WF-6 report content** |
| ~~INT-03~~ | **RESOLVED 2026-10-26.** Builder cut over to `mis-v4`; WF-1 live run PASSED. | — |
| OQ-P1-02 | Template tab scope for the 8-tab deliverable + audit workbook | WF-5 |
| OQ-P1-05 | Run retention policy (545+ runs; pilot cleanup withheld) | housekeeping |
| OQ-P3-05 | GL 2999999 unexercised by real data — disclosure only | none |
| **OQ-V-1** | **PL INR variance, Client Trial-4 vs the POC export: Total Expenses +₹5,517, PBT/PAT −₹4,695.** Root-caused to the line-item level: 5 lines match exactly (plain-cell reads of the `Mapping ` pivot output); the lines that diverge all go through `GETPIVOTDATA` calls, pointing at multiple pivot-cache instances with different refresh states (caches dated 2025-04-22 through 2026-09-01 vs file save 2026-09-18). Full trace: `docs/migration/variance-6000-investigation.md`. **Recommendation: the automation/oracle figure is authoritative** (consistent with D-062's precedence and the already-documented client-formula defects) — not a rule change, a confirmation. | informs which figure the final report asserts against |

OQ-P2-01 is now RESOLVED (BS_PL_WORKBOOK, see above) and never blocked any technical gate. OQ-P2-02
likewise never blocked WF-1/WF-2/WF-3/WF-4/WF-5's technical gates, but still blocks the final report
CONTENT WF-6 must eventually print, pending an owner/Finance ruling. OQ-V-1 is Google-side/
client-workbook forensic, not an On-Prem defect — nothing to fix in this repo.

---

## 8. Constraints — non-negotiable

- ❌ **Do not commit or push** without an explicit instruction.
- ❌ **Do not modify Inventory** workflows, schemas, logins, containers or `MedreichInventoryDev`.
- ❌ **Do not modify WF-0.1 / WF-0.2 V2** business logic or their validated outputs.
- ❌ Do not print, log or document credentials, connection strings, API keys or tokens.
- ❌ Do not use the `sa` login — use `mis_dev_app` / `mis_n8n_app`.
- ❌ Do not overwrite evidence — new timestamped directories only.
- ❌ Do not alter shared SQL Server settings, Docker networks or global n8n configuration.
- ❌ Do not modify authoritative workbooks or the owner-supplied input.
- ❌ Do not claim a test, run or business validation that was not executed.
- ❌ Do not modify WF-1, WF-2, or WF-3's validated behaviour.
- ⚠️ **ONE disclosed exception (2026-10-29, WF-6 Sec.4.x):** `usp_wf1_finish` / `usp_wf2_finish` /
  `usp_wf3_finish` / `usp_wf4_finish` each gained `run_id = @run_id` as a new column in their own
  existing terminal SELECT — purely additive, no existing column/value/business rule changed,
  verified both offline (full suite, zero regression) and live (real historical runs reproduce
  identical statuses; two full live SQL smoke re-runs reproduce identical figures). Judged
  necessary because WF-6 cannot identify which result row an Execute-Workflow call produced
  without it, and judged safe by that verification — not a silent or unnecessary change. No n8n
  node, business rule, threshold, or classification in WF-1/WF-2/WF-3/WF-4 was touched.
- ⚠️ **A SECOND disclosed, additive SQL exception (2026-11-03, WF-6 Finalize):**
  `mis.usp_wf6_record_publication` gained `@verified_match bit = NULL` as a new parameter,
  THROWing if not explicitly `1` — the SAME hash-verification gate `usp_wf4_record_publication`/
  `usp_wf5_record_publication` already enforce (CLAUDE.md Sec.6 rule 5). Judged safe because this
  proc had ZERO live callers before this phase (the WF-6 finalize route is its first), so
  hardening its behaviour now, before first use, changes no prior caller's outcome. No WF-1
  through WF-5 node, business rule, threshold or classification touched.
- ⚠️ The shared MIS builder container was cut over `mis-v3` → `mis-v4` on 2026-10-26, then
  `mis-v4` → `mis-v5` on 2026-10-27 (owner-approved, §5.1/§5.4); each predecessor tag is preserved
  (image tag + a stopped, renamed rollback container) for instant rollback. Rebuilt in place a
  SIXTH time on 2026-10-28 for the §5.4/§10 round-four fixes (same `mis-v5` tag — a forward-fix,
  not a new version boundary). Cut over again, `mis-v5` → `mis-v6`, on 2026-10-29 to add WF-5's
  `mis_wf5_workbook.py` (§5.5) — the `mis-v5` container preserved as
  `medreich-mis-workbook-builder-v5-rollback`; rebuilt in place once more within the same phase to
  add the `/parse` route (same `mis-v6` tag). Cut over again, `mis-v6` → `mis-v7`, on 2026-11-03
  to add the WF-6 Finalize route (`mis_wf6_finalize.py` + its `mis_wf6a_*` dependency closure +
  `wf5_report_config.json`, needed on disk for the first time by this route) — the `mis-v6`
  container preserved as `medreich-mis-workbook-builder-v6-rollback`. Any further rebuild/cutover
  of this container is again an owner decision.
- ⚠️ A SECOND, previously-undocumented shared image, `medreich-file-service:local`, was cut over
  `local` → `mis-v2` on 2026-10-29 (recovered source, added the Output-read route — see
  `docs/migration/file-service-output-read.md`) via a NEW tag only; `local` itself was never
  rebuilt or retouched, since it is also referenced by Inventory Automation's own (non-`mis`-
  prefixed) file-service containers. The `medreich-mis-file-service` container was renamed to
  `medreich-mis-file-service-local-rollback` (stopped, preserved) rather than deleted before the
  recreate, the same rollback convention as every `mis-workbook-builder` cutover above.

---

## 9. Key commands

```powershell
cd C:\Medreich-Replica\Medreich-MIS-Dev\repo

pytest -q --tb=short                              # full offline suite (1,575 passed, 7 skipped, 1 xfailed, 2026-11-03)
pytest tests/test_mis_wf1_inputs.py -q            # WF-1 offline
pytest tests/test_mis_wf3_mapping.py -q           # WF-3 offline oracle
pytest tests/test_mis_wf3_workflow_static.py -q   # WF-3 n8n JSON gate
pytest tests/test_mis_wf4_reporting.py -q         # WF-4 offline oracle
pytest tests/test_mis_wf4_workbook.py -q          # WF-4 output workbook builder (content-level, 18 tests)
pytest tests/test_mis_wf4_workflow_static.py -q   # WF-4 n8n JSON gate
pytest tests/test_mis_wf5_reporting.py -q         # WF-5 offline oracle (57 tests)
pytest tests/test_mis_wf5_workbook.py -q          # WF-5 output workbook builder (content-level, 18 tests)
pytest tests/test_mis_wf5_workflow_static.py -q   # WF-5 n8n JSON gate (35 tests)

python tools\verify\wf4_excel_recalc_audit.py <path-to-xlsx>  # real Excel COM recalculation audit
python tools\verify\wf5_excel_recalc_audit.py <path-to-xlsx>  # (pywin32; manual, not in the Docker image)
python tools\verify\wf6b_excel_integrity_audit.py <path-to-xlsx>   # formal 31-step audit of the final merged workbook
python tools\verify\wf6c_dormant_audit_report.py <master_run_id>   # dormant-PC audit report (md+json); requires pyodbc

.\sql\migrate\Invoke-MisMigrate.ps1 -Mode Status  # migration state
.\sql\migrate\Invoke-MisMigrate.ps1 -Mode Apply

python -I -B n8n\build_mis_wf1.py                 # regenerate the WF-1 workflow (deterministic)
python -I -B n8n\build_mis_wf2.py                 # regenerate the WF-2 workflow (deterministic)
python -I -B n8n\build_mis_wf3.py                 # regenerate the WF-3 workflow (deterministic)
python -I -B n8n\build_mis_wf4.py                 # regenerate the WF-4 workflow (deterministic)
python -I -B n8n\build_mis_wf5.py                 # regenerate the WF-5 workflow (deterministic)
python -I -B n8n\build_mis_wf6.py                 # regenerate the WF-6 workflow (deterministic)
python -I -B sql\tools\gen_mis_reference.py       # regenerate R__09 (deterministic)
python -I -B sql\tools\gen_mis_wf4_reference.py   # regenerate R__14 (deterministic)
python -I -B sql\tools\gen_mis_wf5_reference.py   # regenerate R__16 (deterministic)

.\tests\real_dev\Invoke-Wf1SqlParity.ps1          # WF-1 SQL parity (needs SQL Server)
.\tests\real_dev\Invoke-Wf3SqlSmoke.ps1           # WF-3 SQL smoke test (needs SQL Server)
.\tests\real_dev\Invoke-Wf4SqlSmoke.ps1           # WF-4 SQL smoke test (needs SQL Server)
.\tests\real_dev\Invoke-Wf5SqlSmoke.ps1           # WF-5 SQL smoke test (needs SQL Server)
.\tests\real_dev\Invoke-Wf6SqlSmoke.ps1           # WF-6 SQL smoke test -- real historical WF-1..5 data (needs SQL Server)
.\deploy\Start-MisServices.ps1                    # recreate the two MIS containers

# live drivers (n8n public API; N8N_API_KEY env var or secrets\n8n_api_key.txt)
python tests\live_n8n\mis_wf3_live.py status
python tests\live_n8n\mis_wf3_live.py run --out <dir> --tag <t>   # temporary harness; restores WF-3 to inactive
python tests\live_n8n\mis_wf4_live.py status
python tests\live_n8n\mis_wf4_live.py run --out <dir> --tag <t>   # temporary harness; restores WF-4 to inactive
python tests\live_n8n\mis_wf5_live.py status
python tests\live_n8n\mis_wf5_live.py run --out <dir> --tag <t>   # temporary harness; restores WF-5 to inactive
python tests\live_n8n\mis_wf6_live.py status                     # also reports all 5 children's presence/active state
python tests\live_n8n\mis_wf6_live.py import --sql-credential-id ID --fas-credential-id ID --wbb-credential-id ID
python tests\live_n8n\mis_wf6_live.py import ... --update         # update an already-imported MIS-WF-6 in place (PUT, same id)
python tests\live_n8n\mis_wf6_live.py run --out <dir> --tag <t>   # activates all 5 children + WF-6 + harness, then restores everything
# NOTE (2026-11-03): the real n8n API key lives at C:\Medreich-Replica\secrets\n8n_api_key.txt,
# NOT at repo\secrets\n8n_api_key.txt (which does not exist) despite this script's own docstring --
# set $env:N8N_API_KEY = (Get-Content "C:\Medreich-Replica\secrets\n8n_api_key.txt" -Raw).Trim()

# File Service (services/mis_file_service/) — offline + live, see docs/migration/file-service-output-read.md
cd services\mis_file_service && node --test test\*.test.js   # 26 offline tests, no Docker needed
python -I -B tests\live_services\mis_file_service_live.py <base_url> <key_file> <ca_cert> <mis_root> <inv_root> <out.json>               # pre-existing contract, unaffected
python -I -B tests\live_services\mis_file_service_output_read_live.py <base_url> <key_file> <ca_cert> <mis_root> <out.json>              # new Output-read round trip
```

---

## 10. Where to read next

| Need | File |
|---|---|
| Phase 1 readiness and inventory | `docs/migration/phase-1-readiness.md`, `…/phase-1-file-inventory.md` |
| Phase 2 reference foundation | `docs/migration/phase-2-reference-foundation.md` |
| **WF-1 implementation + evidence** | `docs/migration/phase-3-wf1-offline.md` |
| **WF-2 implementation + OQ-P2-01 decision writeup + live evidence** | `docs/migration/phase-4-wf2-offline.md` |
| **WF-3 implementation + OQ-P2-01 further evidence + live evidence** | `docs/migration/phase-5-wf3-offline.md` |
| **WF-4 implementation, formula-tracing workbook, the CoCd/pivot defect, + live evidence** | `docs/migration/phase-6-wf4-offline.md` |
| **WF-5 implementation, 3-level native pivot, the File Service Output-zone finding, + live evidence** | `docs/migration/phase-7-wf5-offline.md` |
| **File Service Output-zone read-back fix (route, auth, evidence) — closes the WF-5 finding above** | `docs/migration/file-service-output-read.md` |
| **WF-6 implementation: SQL coordination, offline oracle, n8n master workflow, live findings** | `docs/migration/phase-8-wf6-offline.md` |
| **WF-6A: the final 10-tab merged workbook's own worksheet generation (PL /BS /Mapping/TB Current month), Excel-COM audited (20,650 cells, 0 mismatches)** | `docs/migration/phase-9-wf6a-final-workbook-generation.md` |
| **WF-6 Finalize: builder route, n8n integration, infra validation, the FIRST fully automated live production run through publication + dormant audit** | `docs/migration/phase-10-wf6-finalize-live-production.md` |
| **Top-level "is it done" status for the whole project** | `FINAL_MIS_PRODUCTION_COMPLETION_REPORT.md` (repo root) |
| **WF-6 post-run dormant/disputed-profit-centre audit — requirement doc (now implemented and live-run, see phase-10)** | `docs/migration/wf6-dormant-profit-centre-audit-requirement.md` |
| **Shared Workbook Builder capability inventory (WF-0.1…WF-5)** | `docs/migration/mis-workbook-builder-inventory.md` |
| **PL classification: which authority actually works (OQ-P2-01 evidence)** | `docs/migration/pl-classification-working-authority.md` |
| Open questions | `docs/migration/open-questions.md` |
| **Workspace migration (2026-10-25)** | `docs/migration/medreich-mis-dev-migration.md` |
| **PL INR variance investigation** | `docs/migration/variance-6000-investigation.md` |
| WF-1…WF-6 forensic set | `docs/migration/WF1-WF6_*.md` |
| Current handover | `docs/migration/SESSION_HANDOVER_2026-11-03_1441_IST.md` (previous: `…_2026-11-02_2009_IST.md`, `…_2026-10-29_2132_IST.md`, `…_2016_IST.md`, `…_0100_IST.md`, `SESSION_HANDOVER_2026-10-25.md`) |
| WF-0 decisions | `docs/decision-log.md` (DL-001…DL-035) |

---

## 11. Next concrete action

**WF-1 through WF-5 remain done and live-validated** (§5.1–§5.5). **WF-6's orchestration AND its
final-workbook assembly/publication/dormant-audit are now fully live-validated end to end**
(§5.6, `phase-10-wf6-finalize-live-production.md`) — a real, SQL- and hash-confirmed, HTTP-200
live run produced and published the approved 10-tab deliverable and ran the dormant audit, all
inside the same automated chain. What remains:

1. **A second independent live run**, to demonstrate the now-fixed chain is reliably repeatable,
   not a single clean pass — genuinely useful, not yet done (the host was resource-constrained
   running the Excel-COM audit work concurrently; see phase-10 §7).
2. **A real Excel-COM pivot-refresh pass specifically on the live-run artifact**
   (`MIS_FINAL_REPORT_40ed6cbe7bc7.xlsx`) — attempted, intermittently blocked by genuine host
   memory pressure on this dev machine, not a workbook defect (every other verification angle on
   this exact file already agrees it's correct, and the SAME code path completed a full clean
   Excel-COM audit on the Phase-9 standalone candidate in an earlier session).
3. **OQ-P2-02** — still the one open owner/Finance decision blocking final report CONTENT (not any
   technical gate), unchanged from every prior phase. This run's own measured net impact
   (−6,448.90 INR) is now confirmed through the fully automated chain, not just a standalone
   script.
