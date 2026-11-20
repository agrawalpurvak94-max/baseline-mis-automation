# 04 — New n8n Workflow Dependency Graph and Control Design (PROVISIONAL names)

**No workflow JSON is created by this document.** Names `OPMIS-WF-*` are provisional (Gate 2). n8n version, hosting, SQL node availability and credential store are **unknown [M]** (M1_01, AD-3); the design uses only capabilities every n8n version has (Execute Workflow, IF/Switch, HTTP Request, a SQL-capable node or HTTP-to-SQL-gateway, Manual/Schedule/file trigger, Error Trigger).

## 1. Design decisions (for approval — DD-n)
| ID | Decision | Rationale [F]/[I] |
|---|---|---|
| DD-1 | Workflows exchange **no business data**; only `run_id`, ids/hashes and procedure return codes | removes the Google "re-read previous tab" coupling that produced F-1 |
| DD-2 | **One workbook build** per run, after OPMIS-WF-5, driven entirely from SQL | the workbook is a rendering, not a processing stage; avoids per-stage partial workbooks |
| DD-3 | WF-0's released `calc.raw_tb_enriched` **is** the RAW TB used by WF-1/WF-2 (no re-upload) | resolves OQ-W0-3 / DX-14 (two RAW TB shapes). **CONFIRMED by the owner 2026-10-21** ("WF-0.2 produces the RAW TB consumed by WF-1 in the intended production flow"); conformance of the two shapes is a T6 test |
| DD-4 | `run_id` minted **in SQL** (`usp_run_create`), not in n8n | single source; format compatible with BR-60 |
| DD-5 | OPMIS-WF-6 calls children via Execute Workflow passing only `{run_id}` (+ `step`) | mirrors Google WF-6; each child reads its parameters from SQL |
| DD-6 | **Two-phase ledger**: build (ledger shows `PENDING`) → validate → SQL decides → builder `finalise` stamps the final status and re-validates → publish | the final status depends on the workbook's own validation (no circularity) |
| DD-7 | Separate **business FAIL** (procedure returned `status=FAIL`) from **technical failure** (exception/timeout/unreachable); both stop the chain; different run states and notifications | Google collapsed them (WF-6 returns, children throw) |
| DD-9 | **Two deliverables, one build pair:** the builder builds the CLIENT and AUDIT workbooks from the same run in one orchestrated step, validates both, and publishes both atomically or neither | owner decision D5 (2026-10-21); keeps client numbers and audit evidence in lock-step |
| DD-10 | **Pivot refresh is an explicit, verified step** (build → refresh/populate pivot caches → recalculate → validate pivot manifest) — never assumed to happen on open | owner decision D3 (native pivots); client pivots are calculation-critical if `GETPIVOTDATA` is used (file 10 §4) |
| DD-8 | No business `Code` nodes; a static test rejects any Code node containing arithmetic over financial fields or classification logic | requirement A.1 |

## 2. Dependency graph
```
                       ┌──────────────────────────── OPMIS-WF-99 (error / notify) ◄── Error Trigger on every workflow
 trigger(file/manual/schedule)
        │
        ▼
 OPMIS-WF-6 (orchestrator)
   1 usp_run_create → state CREATED
   2 register files (hash)            ──► SAP exports, RAW TB (if separate), Budget, Reference mapping, Template
   3 OPMIS-WF-0.1 ─proceed?─► (no) ─► collect → decide(FAIL) → registry
   4 OPMIS-WF-0.2 ─proceed?─► (no) ─►        "
   5 OPMIS-WF-1   ─proceed?─► (no) ─►        "
   6 OPMIS-WF-2   ─proceed?─► (no) ─►        "
   7 OPMIS-WF-3   ─proceed?─► (no) ─►        "
   8 OPMIS-WF-4   ─proceed?─► (no) ─►        "
   9 OPMIS-WF-5   ─proceed?─► (no) ─►        "
  10 Builder: build CLIENT + AUDIT → create/refresh native pivots → recalculate → validate both (error scan of
     every contract sheet, pivot manifest, SQL parity at INR 100)
  11 usp_run_collect_controls → usp_run_decide
  12 Builder: finalise (audit ledger sheet + properties on both) → re-validate → publish the PAIR (atomic, both or neither)
  13 usp_run_ledger + usp_run_registry_append (inside completion; failure ⇒ visible FAIL)
  14 notify (success/REVIEW/FAIL)
```
Gate nodes are **IF on the returned `proceed`** (and on technical-failure outcome). A FALSE branch goes to step 11 (controls on what exists; missing datasets are reported as `MISSING` ⇒ explicit FAIL, never skipped).
*Differences vs Google [F]:* WF-0.x are now part of the chain (Google WF-6 never called WF-0 — DX-14); WF-1 does not create a spreadsheet; the builder replaces the per-workflow tab writes.

## 3. Per-workflow specification
Common to all: trigger = `Execute Workflow` from OPMIS-WF-6 with `{run_id}` (also a Manual trigger **only** in non-production mode); inputs read from SQL by `run_id`; every call returns `status, proceed, counts`; error behaviour = DD-7; idempotency = re-calling a step for the same `run_id` rewrites only that step's rows (state guard prevents re-running a step after downstream steps completed unless the run is reset to that step by an authorised procedure).

| Workflow | Extra trigger / precondition | SQL procedures (file 03 §4) | File / builder interaction | Validations (blocking unless noted) | Outputs | Downstream |
|---|---|---|---|---|---|---|
| **OPMIS-WF-0.1** | state ≥ `CREATED`; FBL3N + KE5Z registered | `usp_wf01_load_fbl3n/ke5z`, `usp_wf01_validate`, `usp_wf01_aggregate`, `usp_wf01_select_source`, `usp_wf01_finish` | reads inbox copy of SAP files via the file loader (file 06) — loader parses file → bulk insert to `stg` with the file's row count; **no parsing in n8n Code** | BR-04/05/06; `STG_COUNT_MISMATCH` | `calc.sap_aggregate`, `calc.sap_source_selection`, findings, status | 0.2 |
| **OPMIS-WF-0.2** | WF-0.1 `proceed=true` (else BLOCKING `UPSTREAM_WF01_NOT_PASSED` — oracle behaviour: WF-0.2 still runs for diagnostics) | `usp_wf02_load_raw_tb`, `usp_wf02_validate_join`, `usp_wf02_enrich`, `usp_wf02_release` | RAW TB input file | BR-07…BR-14 | `calc.raw_tb_enriched` (long), findings, release gate | 1 |
| **OPMIS-WF-1** | WF-0.2 released; Budget + template registered | `usp_wf1_validate_inputs` | template presence + hash; creates run folder (file 06 §3) | BR-20/21/22; title resolved | validated input set, staging folder | 2 |
| **OPMIS-WF-2** | WF-1 `proceed` | `usp_wf2_build_tbcm`, `usp_wf2_reconcile`, `usp_wf2_review`, `usp_wf2_finish` | none | BR-23…26 | `calc.tb_current_month`, COA join, review | 3 |
| **OPMIS-WF-3** | WF-2 `proceed`; Reference mapping + COA + FX policy versions pinned | `usp_wf3_exclude`, `usp_wf3_map`, `usp_wf3_fx`, `usp_wf3_budget`, `usp_wf3_finish` | Reference mapping file loaded to `ref` by a separate **OPMIS-WF-R (reference load)** workflow (§4) | BR-30…35 | `calc.mapping_resolved`, `calc.gl_amount_fx`, `calc.budget_normalized`, review | 4 |
| **OPMIS-WF-4** | WF-3 `proceed`; POC parameters validated | `usp_wf4_facts`, `…_current_month_pl`, `…_pl_inr`, `…_budget_recon`, `…_pl_recon`, `…_review`, `…_finish` | none | BR-40…46 (recon residual ≠ 0 ⇒ FAIL) | facts, CMPL, PL INR, recon, review | 5 |
| **OPMIS-WF-5** | WF-4 `proceed` | `usp_wf5_*` | none | BR-50…53 | plant tables, R1–R6, review | 6 (builder) |
| **OPMIS-WF-6** | trigger; permits only one active run per `(company, period, mode)` (OQ-O-4) | `usp_run_*` | calls builder (file 05) | §6 controls | final status, ledger, registry, notification | — |
| **OPMIS-WF-R** (support, provisional) | scheduled/manual when the Reference mapping, COA, FX policy, tolerance policy, POC parameters change | `ref` loaders with version/hash/approver | reads Reference mapping file | schema checks, duplicate keys, approver present | new `ref` version (inactive until approved) | referenced by pin |
| **OPMIS-WF-99** (error/notify, provisional) | Error Trigger | `usp_run_record_technical_failure` (if SQL reachable) | writes a marker file to the run folder if SQL unreachable | — | run state `FAILED_TECHNICAL`, notification | — |

## 4. Reference-data workflow (new, needed because Google read the Reference sheet live)
The Google WF-3 read the client's Reference PL/BS Google Sheet on every run. The target **snapshots reference data into `ref` with a version, hash and approver**, and runs **pin** the version (BR-31 data). OPMIS-WF-R loads and validates a new version but does **not** activate it without an approval record (Gate-4 detail; approver role OQ-R-1). This also settles OQ-T-4 operationally: the run records the measured divergence count of the pinned version.

## 5. Error behaviour matrix
| Event | Detection | State | Chain | Notification | Evidence |
|---|---|---|---|---|---|
| Procedure returns `status=FAIL` | return set | `FAILED_BUSINESS` | stop at gate, go to controls/decision | owner + finance (OQ-O-3) | findings in SQL |
| Procedure raises error | n8n error output | `FAILED_TECHNICAL` | stop, WF-99 | IT + owner | run_event |
| SQL unreachable | connect failure | (cannot write) | stop | IT | marker file + n8n execution log |
| Builder error / validation failure | HTTP status + manifest `validation` | `FAILED_BUILD` | stop; **no publish** | owner | builder log reference (no data) |
| Registry/ledger write failure | procedure error | `FAILED_REGISTRY` | run reported **FAIL/INCOMPLETE** (F-7), never silently OK | IT + owner | event |
| Input file changed during run | hash re-check | `FAILED_INPUT_CHANGED` | stop | owner | finding `OPMIS_INPUT_CHANGED_DURING_RUN` |
| Duplicate trigger for same period | state check | refused | — | requester | event |

## 6. Fail-closed control design (OPMIS-WF-6) — the WF-6 defect class eliminated
Mapped to the brief's critical controls:

1. **Validate completeness/structure of every control response before comparing (C-1).** `usp_run_collect_controls` builds each control dataset (file 03 §6) and sets `completeness ∈ {COMPLETE, MISSING, INCOMPLETE, MALFORMED}` using *expected-set* assertions (5 children, 25 sheets, 1 title, per-sheet row/column counts non-zero where the contract requires). Control retrieval is **one query per dataset against SQL**, not a multi-range HTTP request (F-1).
2. **Missing/malformed ⇒ explicit validation failure, never "zero mismatches" (C-2).** Comparison procedures take only `COMPLETE` datasets; otherwise the control result is `NOT_EVALUATED`, which the decision treats as **FAIL** with finding `OPMIS_CONTROL_DATA_*`. Tri-state replaces boolean-with-default (F-2).
3. **Run IDs compared only after all required control data is verified (C-3).** Order is enforced inside `usp_run_decide`: (a) all datasets `COMPLETE`; (b) then `run_id` identity across parent, 5 children, SQL step rows, builder manifest and workbook ledger property. Lineage by FK, comparison by query over the expected set (a missing child is a failure, not a skipped comparison — F-3).
4. **Scan every required client tab for error tokens (C-4).** The *builder* recalculates each workbook and reports, per sheet in the contract, `error_token_count` over every non-empty cell — **both** error-typed cells and literal tokens (`#N/A #REF! #VALUE! #DIV/0! #NAME? #NUM! #ERROR!`; `Err:` family if LibreOffice is the engine). **All 8 CLIENT tabs and every AUDIT tab in the contract must have `scanned=TRUE`**; an unscanned, absent or extra sheet = FAIL (the Google WF-6 scanned only the tabs it was handed, and let a 1,158-cell `#NAME?` block in an unscanned tab through — file 10 §6.4). A second independent scan runs on the SQL side (formula-text lint on the contract) and on a re-opened copy.
5. **Approved tolerance and units (C-5): INR 100.** All reconciliation comparisons are made in rupees from exact values; the threshold is read from `ref.tolerance_policy` (seed: ALL = 100 INR, `ABS(diff) <= 100` passes). Each child records the **policy version** it used; a child that used any other value or version ⇒ FAIL. Secondary "report-both" thresholds (the earlier Option C) are **not** part of the approved design and are not used for gating. The policy has no hidden default: **absent policy row ⇒ the step refuses to run**. Not claimed: that INR 100 has been proven across multiple periods.
6. **Failed Run Registry writes are visible errors (C-6).** `usp_run_registry_append` is the last statement of the run-completion transaction with the ledger insert; failure raises, run state `FAILED_REGISTRY`, notification, and the workbook is **not published** as final. Registry has a uniqueness constraint on `(run_id)` and is insert-only.
7. **Lineage preserved across parent, children, SQL and workbook (C-7).** Every `run_step` carries `run_id` + `n8n_execution_id`; builder manifest carries `run_id` + `build_id`; the workbook ledger sheet and document property carry both; `out.workbook_build` binds them with the file hash.
8. **No disclosed item causes FAIL; no defect is only REVIEW** (BR-63) is preserved; REVIEW reasons ↔ registry entries are a SQL foreign-key relation (no orphans).

## 7. n8n structure tests (to be written at Gate 4, derived from the existing `test_wf*.py` approach)
- Every workflow has exactly one trigger type; Execute Workflow children are reachable; no orphan nodes; error workflow bound.
- No `Code` node with financial arithmetic / classification keywords; no hard-coded GL, amount, tolerance, FX, ids.
- Credentials referenced by name only; JSON contains no secrets, no personal e-mail (M0 finding: current definitions embed the project owner's address in project metadata — exports must be sanitised before storage).
- Gate IFs read `proceed`; FALSE branch reaches `usp_run_collect_controls` (never terminates silently).
- Topological test that every referenced upstream node precedes the consumer (the D-064a regression class).

## 8. Open points
n8n version/hosting/queue mode; SQL node vs gateway; trigger model (OQ-O-2); notification channel (OQ-O-3); duplicate-run policy (OQ-O-4); who approves REVIEW (OQ-O-1). *(DD-3 is confirmed; DD-9/DD-10 follow from the owner's decisions; the builder transport and its pivot-refresh capability are Gate 3 outputs.)*
