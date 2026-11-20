# Source-to-Target Mapping and Shared Workflow Contract

**Date:** 2026-10-25
**Purpose:** define the shared run contract and the per-workflow target design for WF-1 … WF-6, before any implementation.
**Constraints honoured:** n8n stays a thin orchestrator (no business logic in Code nodes) · SQL Server is the system of record · the Python oracles in `…\MIS Google\phase1\` are the executable specification · **≤ 14 nodes per workflow** · WF-0.1/WF-0.2 untouched.

---

## 1. Architectural inversion

| | Google (source) | On-prem (target) |
|---|---|---|
| Shared state between workflows | the **output spreadsheet** (mutable) | **SQL tables** |
| Processing engine | Google Sheets formula chains | SQL Server procedures |
| Business logic location | ≈706 KB of JS in n8n Code nodes | versioned SQL objects + builder contract |
| Output | a new Google Spreadsheet | a rendered, validated `.xlsx` |
| Pivots | native Google pivots | **template pivots + `refreshOnLoad`** (proven — see `phase-1-validation-evidence.md` E-4) |
| Lineage | run id written onto tabs | `run_id` FK through every row, file and ledger entry |

The workbook stops being the medium of computation and becomes a rendered artefact. Every number is computed and reconciled in SQL **before** any workbook is built.

---

## 2. Shared workflow / run contract

### 2.1 Required fields (mandate §5) and where each lives

Existing infrastructure already supplies much of this: `run.run` (545 rows), `run.run_step`, `run.run_event`, `run.run_input_file`, `run.run_version_pin`, `ctl.finding`, `ctl.step_metric`, `out.workbook_build`, `ref.workflow_step`, `ref.ref_version`, `ref.tolerance_policy`.

| Contract field | Target | Notes |
|---|---|---|
| `run_id` | `run.run.run_id` | single lineage key; `FK_run_parent` already supports parent/child |
| `reporting_period` | `run.run` | period label + FY start + period end |
| `raw_tb_ref` | `run.run_input_file` | path + **SHA-256** + row count |
| `config_version` | `run.run_version_pin` → `ref.ref_version` | pins which reference generation a run used |
| `input_status` | `run.run_step` | per-step state |
| `workflow_name` | `ref.workflow_step.workflow` | extend from 8 → 14 rows for WF-1…WF-6 |
| `workflow_version` | `run.run_version_pin` | generator/definition version |
| `status` | `run.run_step.status` | `PENDING` · `RUNNING` · `PASS` · `REVIEW` · `FAIL` |
| `output_ref` | `out.workbook_build` | file name + SHA-256 + size |
| `execution_id` | `run.run_event` | n8n execution id |
| `error_code` | `ctl.finding.code` | stable codes; no free text as the primary key |
| `findings` | `ctl.finding` | severity + code + context, FK to run and workflow step |

### 2.2 Required extensions

| Extension | Reason |
|---|---|
| `run.run_dependency` (`run_id`, `depends_on_run_id`, `required_status`) | WF-6 must gate on upstream status; current self-FK alone cannot express "WF-3 needs WF-2 PASS" |
| `run.run_step.idempotency_key` + unique index | re-running a step must be a no-op, not a duplicate |
| `ctl.reconciliation` (`run_id`, `check_code`, `scope`, `expected`, `actual`, `variance`, `tolerance_applied`, `verdict`) | reconciliation results are first-class evidence; `tolerance_applied` records **which** threshold was used (OQ-P1-01) |
| `ctl.step_metric` — add `input_rows`, `output_rows` | mandate requires row-count reconciliation per stage |
| `mis.run_override` (`run_id`, `name`, `value`, `unit`, `source`, `approver`) | the four POC parameters become auditable parameters, each raising a Review entry |

### 2.3 Status semantics (fail-closed)

- `PASS` — every hard check passed, no active override.
- `REVIEW` — all hard checks passed but ≥1 disclosed override or soft finding is active. **This is the expected healthy outcome while POC parameters are in use**; it is not a failure.
- `FAIL` — any hard check failed, or control data was missing, empty, partial or unverifiable.

Missing or unverifiable control data is **always** `FAIL`, never "zero mismatches" (design principle 3). A `FAIL` returned through a correct branch is a correctly handled execution, **not** a business-process pass.

### 2.4 Restart policy

Each workflow is independently executable and restartable. A re-invocation with the same `(period, workflow, idempotency_key)`:
- re-opens the existing run if it is incomplete → resumes from the first non-`PASS` step;
- returns `ALREADY_COMPLETED` if it already reached `PASS`/`REVIEW`;
- never duplicates staged rows (enforced by the unique idempotency index, the pattern `usp_wf01_open_submission` already uses).

Intermediate outputs persist in SQL. **No business dataset is passed between workflows through n8n node payloads** — n8n carries only `run_id`, status and small scalars.

---

## 3. Reference data to load first (Phase 2 step 1)

All counts are **verified**, not estimated (`phase-1-file-inventory.md` §2).

| Table | Rows | Source | Verification |
|---|---:|---|---|
| `mis.coa` | **299** | `Chart of Accounts.xlsx [Sheet1]` | identical to BS_PL `[PL]`, 0 conflicts |
| `mis.pl_bs_mapping` (PL side) | **299** | `Medreich India - BS_PL.xlsx [PL]` | 299 = 299, 0 duplicates, 0 missing keys |
| `mis.pl_bs_mapping` (BS side) | **553** | `Medreich India - BS_PL.xlsx [BS]` | 18 distinct `MIS format` buckets |
| `mis.section_map` | **7** | BS_PL `[PL]` main groupings | Expenses 152 · Cogs 70 · Sales 36 · Finance 19 · Depreciation 15 · Non Operational Income 4 · Tax 3 |
| `mis.function_units` | **11** | `SOP for MIS.docx` step 7 | SG&A 1000/1010/1900/1910 · Mfg 1410/1130/1700/1170/1180 · R&D 1510 |
| `mis.plant_column` | **8** (proposed) | plant mapping doc | **OQ-P1-03** — unparsed; do not build until confirmed |

**Literal-fidelity requirement.** The loader must store these strings byte-exact, typos included: `'Sales Promotlon'`, `'lnterest'`, `'Manfacturing '`, `'R & D'`, `'TBL  '`, and every tab name with trailing spaces (`'PL INR '`, `'BS '`, `'Mapping '`, `'TB Current month '`). A test will assert the literals. Correcting them silently would break every downstream lookup and all parity against the reference workbook.

---

## 4. Per-workflow target design

Node budgets are planned to the **≤14** limit with business logic in SQL, not in Code nodes.

### WF-1 — Input validation and TBCM preparation

| | |
|---|---|
| **Oracle** | `phase1/validate.py` (+ `wf0_logic.py` for the RAW TB contract) |
| **Input** | SAP F.08 trial balance + FBL3N unit-wise export from `C:\Medreich-MIS-Dev\Input\` |
| **Rules** | SOP steps 1–5: TB → cols C…K · GL bifurcation col B (**BS < 2999999**, **PL ≥ 3000000**) · FBL3N → cols N…AB · reconcile Σ(N:AB) vs accumulated PL, variance → col AC |
| **SQL** | `stg.raw_tb_line`*, `run.run_input_file`*, `ctl.finding`*, new `ctl.reconciliation` |
| **Procedures** | `usp_mis_wf1_open`, `usp_mis_wf1_stage`, `usp_mis_wf1_validate`, `usp_mis_wf1_reconcile`, `usp_mis_wf1_finish` |
| **Output** | validated TB staged in SQL + WF-1 findings; no workbook |
| **FAIL when** | header/shape mismatch · GL outside 1000000–9999999 · non-numeric in G:J · reconciliation variance beyond the governing tolerance (**OQ-P1-01**) · duplicate submission |
| **Nodes (10)** | Trigger → Set run params → SQL `wf1_open` → Switch(route) → File Service read → SQL `wf1_stage` → SQL `wf1_validate` → SQL `wf1_reconcile` → IF(verdict) → SQL `wf1_finish` |

\* table already exists.

### WF-2 — TB Current month (TBCM)

| | |
|---|---|
| **Oracle** | `phase1/wf2_logic.py` |
| **Input** | WF-1 staged TB (by `run_id`) + `mis.coa` |
| **Rules** | SOP step 6 (VLOOKUP equivalent → SQL JOIN; `#N/A`/new-GL completeness scan) and step 7 (Nature col E; Function cols F–G) |
| **SQL** | new `mis.tbcm_row`, `mis.unmapped_gl` |
| **Procedures** | `usp_mis_wf2_open`, `usp_mis_wf2_build_tbcm`, `usp_mis_wf2_scan_unmapped`, `usp_mis_wf2_finish` |
| **Output** | `mis.tbcm_row` + unmapped-GL register |
| **FAIL when** | any PL GL absent from `mis.coa` (unmapped ⇒ exception, **never guessed**) · row-count reconciliation mismatch |
| **Nodes (9)** | Trigger → Set → SQL `wf2_open` → Switch → SQL `build_tbcm` → SQL `scan_unmapped` → IF → SQL `wf2_finish` → Error branch |

### WF-3 — Mapping, FX and budget

| | |
|---|---|
| **Oracles** | `wf3_logic.py`, `wf3_fx_logic.py`, `wf3_mapping_logic.py` |
| **Input** | `mis.tbcm_row` + `mis.pl_bs_mapping` + budget file + FX parameters |
| **Rules** | normalisation against PL/BS mapping · approved GL exclusion (GL 2799998) · FX held as a run parameter · budget keyed by MIS line, INR lakhs |
| **SQL** | new `mis.normalized_row`, `mis.budget_line`, `mis.fx_rate`, `mis.excluded_gl` |
| **Procedures** | `usp_mis_wf3_open`, `usp_mis_wf3_normalize`, `usp_mis_wf3_apply_fx`, `usp_mis_wf3_load_budget`, `usp_mis_wf3_finish` |
| **Output** | normalised PL/BS rows, budget rows, FX pinned to the run |
| **FAIL when** | unmapped key after normalisation · missing/zero FX where required · budget key not in the crosswalk · duplicate budget line |
| **Nodes (11)** | Trigger → Set → SQL `wf3_open` → Switch → File Service (budget) → SQL `load_budget` → SQL `normalize` → SQL `apply_fx` → IF → SQL `wf3_finish` → Error |
| **Note** | **not** blocked on the Google sheet (OQ-P1-R1 resolved) |

### WF-4 — PL INR and the Mapping pivots

| | |
|---|---|
| **Oracle** | `phase1/wf4_logic.py` |
| **Input** | `mis.normalized_row`, `mis.budget_line`, `mis.fx_rate` |
| **Rules** | SOP steps 8–12: three Mapping pivots (Expenses by nature × function · Income & COGS · Balance Sheet) · PL INR col AT links YTD **in lakhs** (divisor 100000) · **MTD = YTD − prior-month YTD** · budget variance absolute + % · PL USD at **SBI average**, USD '000s, **MTD USD = USD YTD − prior USD YTD** · BSPL format **dual-rate** (PL average, BS closing) |
| **SQL** | new `mis.current_month_pl`, `mis.pl_inr_line`, `mis.pivot_source` |
| **Procedures** | `usp_mis_wf4_open`, `usp_mis_wf4_build_cmpl`, `usp_mis_wf4_build_pl_inr`, `usp_mis_wf4_reconcile`, `usp_mis_wf4_finish` |
| **Output** | PL INR / PL USD / BSPL datasets + pivot **source ranges**; workbook rendered by the builder from the template |
| **Pivots** | **genuine**, from the template; `refreshOnLoad="1"`. No `SUMIFS` substitute (D3 + SOP steps 8/12b) |
| **FAIL when** | PAT ≠ Mapping grand total · PL/BS reconciliation beyond tolerance · prior-period YTD absent where MTD is required (show **N/A**, never 0) |
| **Nodes (12)** | Trigger → Set → SQL `wf4_open` → Switch → SQL `build_cmpl` → SQL `build_pl_inr` → SQL `reconcile` → IF → HTTP builder `/build` → SQL `record_build` → SQL `wf4_finish` → Error |

### WF-5 — Plant-wise reporting

| | |
|---|---|
| **Oracle** | `phase1/wf5_logic.py` |
| **Input** | `mis.current_month_pl`, `mis.tbcm_row`, plant model |
| **Rules** | SOP steps 12b–15: plant-wise income & expense pivot (nature × function × plant) → `Plant wise` → `Plant wise P & L` and `Plant wise expenses` |
| **SQL** | new `mis.plant_pl_line`, `mis.plant_pivot_source` |
| **Procedures** | `usp_mis_wf5_open`, `usp_mis_wf5_build_plant`, `usp_mis_wf5_reconcile`, `usp_mis_wf5_finish` |
| **Output** | plant datasets + plant pivot source; plant tabs rendered from the template |
| **N/A by design** | per-plant COGS (OBR-12/13), Hedging (OBR-18), Finance Cost, PAT, CCPC/Qty (OBR-15) — rendered **N/A**, never 0, as no data source exists |
| **FAIL when** | Σ plant P&L ≠ company P&L beyond tolerance · plant not in the approved model |
| **Nodes (11)** | Trigger → Set → SQL `wf5_open` → Switch → SQL `build_plant` → SQL `reconcile` → IF → HTTP builder `/build` → SQL `record_build` → SQL `wf5_finish` → Error |
| **Blocked on** | **OQ-P1-03** (plant model authority) |

### WF-6 — Orchestration and end-to-end MIS

| | |
|---|---|
| **Oracle** | `phase1/wf6_logic.py` |
| **Input** | period + run request + overrides |
| **Rules** | sequential WF-1 → WF-5 via persisted outputs; gate each on status; PASS/REVIEW/FAIL verdict; run ledger + registry; prevent duplicate/unsafe reruns |
| **SQL** | new `mis.run_registry`, `run.run_dependency`, `mis.run_override` |
| **Procedures** | `usp_mis_wf6_open`, `usp_mis_wf6_gate`, `usp_mis_wf6_adjudicate`, `usp_mis_wf6_finish` |
| **Output** | final MIS workbook + run manifest + reconciliation report + audit evidence |
| **Nodes (13)** | Trigger → Set(period/overrides) → SQL `wf6_open` → Switch → Execute WF-1 → Execute WF-2 → Execute WF-3 → Execute WF-4 → Execute WF-5 → SQL `gate` → SQL `adjudicate` → SQL `wf6_finish` → Error |
| **Note** | gating reads **SQL status**, not node payloads, so any child can be re-run independently |

**Node budget summary:** WF-1 10 · WF-2 9 · WF-3 11 · WF-4 12 · WF-5 11 · WF-6 13 — all **≤ 14**, target ≤12 met for five of six. No monolithic Code node is used to achieve this; every business rule sits in a named SQL procedure.

---

## 5. Builder contract additions

The builder currently exposes `POST /build` with an `X-Expected` header (422 on mismatch). Required additions, **MIS-specific and backward-compatible** — no shared route or Inventory behaviour is altered:

| Addition | Behaviour |
|---|---|
| template-based render | load the approved MIS template, write **only** the data sheets, never author pivot XML by hand |
| `refreshOnLoad` enforcement | set `refreshOnLoad="1"` on every `pivotCacheDefinition` before save |
| pivot preservation assertion | after save, re-open and assert pivotTable/pivotCache part counts are unchanged; refuse to publish on loss |
| formula-fidelity assertion | assert the formula count matches the template (±the cells deliberately written) |
| yellow parameter cells | render customer-maintained cells with a yellow fill plus label and instruction (mandate §9) |
| recalculation handoff | mark the artefact `REQUIRES_RECALC`; an unrecalculated workbook may **never** be published as business-final |

**Known and accepted losses** (measured, E-4.3): cached values, `calcChain.xml`, `sharedStrings.xml`, 46 `printerSettings` parts. Formulas and visible formatting are unaffected (100% / 100%). Print setup loss is cosmetic and must be disclosed in the builder contract.

---

## 6. Dependency order

```
reference tables (coa, pl_bs_mapping, section_map, function_units)
        ↓
WF-1  intake + validation + reconciliation      ← needs tolerance decision for ACCEPTANCE (OQ-P1-01)
        ↓
WF-2  TBCM + unmapped-GL scan
        ↓
WF-3  normalisation + FX + budget               ← NOT blocked (OQ-P1-R1 resolved)
        ↓
WF-4  PL INR / PL USD / BSPL + Mapping pivots   ← needs template scope (OQ-P1-02)
        ↓
WF-5  plant-wise + plant pivot                  ← needs plant model (OQ-P1-03)
        ↓
WF-6  orchestration + final workbook + ledger
        ↓
Excel recalculation on the validated host       ← required before ANY numeric acceptance claim
        ↓
reconciliation vs Medreich India - Trial - 2.xlsx
```

Numeric order is also dependency order. The only out-of-band step is Excel recalculation, which must follow every workbook render.

---

## 7. WF-0.1 / WF-0.2 integration seam (built later, unchanged now)

Decision **D6**: WF-0.2 produces the RAW TB that WF-1 consumes. To honour "keep WF-0.x aside", WF-1 reads a **contract-shaped input** rather than calling WF-0.2:

- WF-1 accepts `raw_tb_ref` = (path, SHA-256, row count) from `run.run_input_file`.
- WF-0.2 already records its published artefact in `out.workbook_build`.
- The future adapter maps `out.workbook_build` → `run.run_input_file` for the next run. **No WF-0.x logic changes** — only a row is read.

This seam is documented now and implemented only when integration is explicitly authorised (**OQ-P1-06**).

---

## 8. Traceability — rule → oracle → target → test

| Rule | Authority | Oracle | Target object | Test |
|---|---|---|---|---|
| GL bifurcation BS<2999999 / PL≥3000000 | SOP 3 | `validate.py` | `usp_mis_wf1_validate` | boundary at 2999999 / 3000000 |
| Unit reconciliation Σ(N:AB) vs accumulated | SOP 5 | `wf0_logic.py` | `usp_mis_wf1_reconcile` | at 0 / 100 / 1000 (**OQ-P1-01**) |
| COA completeness, unmapped ⇒ exception | SOP 6 | `wf2_logic.py` | `usp_mis_wf2_scan_unmapped` | inject unknown GL ⇒ FAIL |
| Function split (SG&A / Mfg / R&D) | SOP 7 | `wf2_logic.py` | `mis.function_units` | 11 units exact |
| Three Mapping pivots | SOP 8 | `wf4_logic.py` | template + `pivot_source` | part counts preserved |
| YTD in lakhs; MTD = YTD − prior YTD | SOP 9 | `wf4_logic.py` | `usp_mis_wf4_build_pl_inr` | divisor 100000; prior absent ⇒ **N/A** |
| Budget variance absolute + % | SOP 10 | `wf4_logic.py` | `usp_mis_wf4_build_pl_inr` | crosswalk 29 confirmed / 2 ambiguous |
| USD at SBI average; MTD USD as balancing | SOP 11 | `wf3_fx_logic.py` | `usp_mis_wf3_apply_fx` | no direct MTD conversion |
| Dual-rate FX (PL avg, BS closing) | SOP 12 | `wf3_fx_logic.py` | `usp_mis_wf4_build_pl_inr` | two distinct rates applied |
| Plant pivot by nature × function × plant | SOP 12b | `wf5_logic.py` | template + `plant_pivot_source` | part counts preserved |
| Per-plant COGS unavailable ⇒ N/A | OBR-12/13 | `wf5_logic.py` | `usp_mis_wf5_build_plant` | asserts **N/A**, not 0 |
| Overrides disclosed ⇒ Review entry | D5 / MR-96 | `wf6_logic.py` | `mis.run_override` | each active override ⇒ 1 Review row |

---

## 9. What this document does not decide

- The governing reconciliation tolerance (**OQ-P1-01**).
- The template's tab list and pivot allocation (**OQ-P1-02**).
- The plant model (**OQ-P1-03**).
- The four POC parameter values and units (**OQ-P1-08**).

Each is an owner or Finance decision. None is resolved here by assumption, and none blocks building the reference-table foundation that Phase 2 starts with.
