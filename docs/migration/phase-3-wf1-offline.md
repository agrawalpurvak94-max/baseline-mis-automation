# WF-1 (Inputs) — Offline Implementation and Evidence

**Date:** 2026-10-25
**Rule observed:** offline first — **no n8n workflow has been created**, and none may be until this gate is accepted.
**Authority:** the EXECUTED Google WF-1, not the Phase 2 reference-table assumptions.

---

## 1. Source trace — what actually ran

| Artifact | Path | Role |
|---|---|---|
| **Live deployed definition** | `M0-Baseline/snapshots/20261021T152346Z/definitions/WF-1__1ztywnj2bwbRLtUb.json` | **primary authority** — 24 nodes, `active: false` |
| Recorded execution | `…/raw_execution_payloads/execution_10111__WF-1.json` (833 KB) | proof it ran |
| Hand export | `MIS Google/docs/n8n/WF-1-Inputs (Medreich MIS Phase 1).json` | corroboration |
| Python oracle | `MIS Google/phase1/validate.py` | secondary — differs in 6 places (§3) |
| Config | `MIS Google/config/project-config.json` → `raw_tb_structure`, `budget_structure` | agrees with the Code nodes |

### 1.1 Executed node sequence

```
Manual Trigger ─┬─> Load Config ─> Get input file metadata ─> Get input spreadsheet
When Exec'd ────┘        │            (immutability anchor BEFORE)
  by WF-6                ▼
            Get RAW TB values ─> Get Budget values ─> Get RAW TB formulas ─> Get Budget formulas
                                                                                   │
                                                                                   ▼
                                                                              validate  (15 checks)
                                                                                   │
                                                                          IF validation passed
                                              out0 ──────────────────────┘        └────── out1
                                               │                                          │
         Create output spreadsheet ─> Move output to folder ─> Build write payload   Stop - validation
           ─> Write output values ─> Format output ─> Re-get input metadata            failed
           ─> Read back RAW TB / Budget / Config / Control ─> WF-1 Result            (stopAndError)
```

`WF-1 Result1` (2,635 chars) is an **entry node with no inbound and no outbound connection — dead
code**, confirming the orphan-node observation in forensic doc 00. It is not reproduced.

### 1.2 Structural contract (`Load Config` + `project-config.json`, which agree)

| Item | Value |
|---|---|
| RAW TB header row / first data row | 5 / 6 |
| RAW TB columns | B Nature · C CoCd · **D G/L acct (data anchor)** · E Short Text · F Crcy · G Balance Carryforward · H Debit rept.period · I Credit report per. · J Accumulated balance · K Total · L Total from TB Current month · M Difference |
| Unit columns | **N…AB (14…28)**, 15 profit centres in fixed order |
| Reconciliation column | **AC (29)** |
| Data-row bounds | **300 … 1200** (`expected_data_rows_approx` 386) |
| GL plausible range | **1 000 000 … 9 999 999** |
| BS/PL split | **`gl < 2999999` → BS, else PL** |
| Budget header / first data row | 2 / 3 |
| Budget identifier column | **B (2)**, amounts **C…S (3…19)** |
| Budget row bounds / min numeric cells | 40 … 400 / **20** |
| `recon_tolerance_inr` | **100** |
| run_id format | `MED-MIS-{period}-{YYYYMMDDHHMMSS}-{rand6}` |
| D-074 | source sheet names are trial-overridable; **output** sheet names never are |
| D-067 | WF-6 may inject period, company_code, spreadsheet id, source sheets, run_id |

Regeneration templates (WF-1 writes these back as **formulas**, it does not compute their values) —
byte-identical to the reference workbook and pinned by test:

```
B  = IF($D{r}<2999999,"BS","PL")
K  = +G{r}+H{r}-I{r}
M  = J{r}-K{r}
AC = IF($B{r}="BS",0,(SUM($N{r}:$AB{r})-$K{r}))
L  carried as-is
```

---

## 2. The 15 executed checks

Reproduced with their executed names, in order, so traceability back to the Google workflow survives:

| # | Check | Rule |
|---|---|---|
| 1 | `T2_raw_tb_sheet_exists` | RAW TB tab present |
| 2 | `T3_budget_sheet_exists` | Budget tab present |
| 3 | `source_sheet_names_distinct_and_nonblank` | D-074: both non-blank and distinct |
| 4 | `both_source_ranges_returned` | both matrices non-empty |
| 5 | `raw_header_labels` | 12 labels at B…M, prefix-tolerant (see defect D6) |
| 6 | `raw_unit_columns_order` | 15 unit headers equal the fixed order |
| 7 | `raw_data_region` | 300 ≤ rows ≤ 1200 |
| 8 | `raw_gl_column_populated` | no bad/blank GL; count equals the region |
| 9 | `raw_gl_range` | min ≥ 1 000 000, max ≤ 9 999 999 |
| 10 | `raw_bs_and_pl_present` | both classes non-empty |
| 11 | `raw_numeric_columns` | G/H/I/J parse numerically (blanks skipped) |
| 12 | `budget_period_header` | header matches `Apr|May|Jun|Jul|Q1|26|27|FY` |
| 13 | `budget_data_region` | 40 ≤ rows ≤ 400 |
| 14 | `budget_identifier_column` | labelled rows ≥ half the region |
| 15 | `budget_amounts_present` | ≥ 20 numeric cells, `=`-prefixed strings excluded |

`validation_ok = every check passed` — **fail closed**. On failure the executed workflow routed to
`stopAndError` and created no output workbook.

---

## 3. Discrepancies between the executed JS and `phase1/validate.py`

Resolved in favour of the executed workflow, per the directive's authority hierarchy. All six are
recorded in the module docstring and covered by tests.

| ID | Difference | Resolution |
|---|---|---|
| **D1** | **BS/PL boundary.** JS: `gl < 2999999 → BS else PL`, so **GL 2999999 is PL** — identical to the workbook formula. The oracle uses `bs = g < 2999999` and `pl = g >= 3000000`, leaving **GL 2999999 in neither bucket**. | JS rule. Test asserts bs+pl == gl_count with 2999999 landing in PL. |
| **D2** | **Last-data-row scan.** JS scans the whole matrix for the last non-blank column D, no blank tolerance. The oracle stops after 5 consecutive blanks. | JS rule, so an interior gap cannot truncate the region. |
| **D3** | **Blank numeric cells.** JS skips them; the oracle's `_is_number` returns True for blank. | Same outcome; implemented as the JS skip. |
| **D4** | **Budget identifier column.** JS uses the fixed column B; the oracle auto-detects between candidates. | Fixed column B. |
| **D5** | Oracle-only checks never executed: `sheet_not_empty`, `column_span_reaches_recon_col`, `accumulated_balance_sum`. | Not reproduced as checks. |
| **D6** | **DEFECT IN THE EXECUTED WORKFLOW.** `raw_header_labels` cannot detect a **missing** label. The test is `actual !== expected && !actual.startsWith(expected) && !expected.startsWith(actual)`; for a blank cell `actual == ""` and `expected.startsWith("")` is always true, so the check passes. The oracle's trailing `if a else False` does fail a blank. | **RESOLVED 2026-10-25 (OQ-P3-01): strict validation is REQUIRED and is now the DEFAULT.** A missing, blank or whitespace-only required header FAILS. The defect is **not** carried into production; `strict_header_labels=False` is retained solely so the defect stays reproducible in a test. |

---

## 4. Implementation

| Component | Path | Responsibility |
|---|---|---|
| Business logic / oracle | `services/mis_workbook_builder/mis_wf1_inputs.py` | the 15 structural checks + reconciliation arithmetic, reproducing the executed JS |
| Tables | `sql/migrations/V0012__mis_wf1_tables.sql` | `stg.wf1_cell`, `calc.wf1_check`, `calc.wf1_raw_tb_line`, `calc.wf1_raw_tb_unit`, `calc.wf1_reconciliation`, `calc.wf1_result` |
| Precision fix | `sql/migrations/V0013__mis_wf1_precision_fix.sql` | widen monetary columns to `decimal(38,10)` (§6.1) |
| Procedures | `sql/repeatable/R__11_mis_wf1_procs.sql` | `mis.usp_wf1_open`, `…_record_checks`, `…_build_lines`, `…_reconcile`, `…_finish` |
| Offline tests | `tests/test_mis_wf1_inputs.py` | 60 tests |
| SQL parity harness | `tests/real_dev/Invoke-Wf1SqlParity.ps1` | 28 checks |

### 4.1 Division of responsibility

Mirrors how WF-0 already works in this project, so nothing new is invented:

- **Builder service (Python)** reads the workbook and runs the structural checks. Prefix-tolerant
  label matching and matrix geometry are natural there and awkward in T-SQL — and WF-0's structural
  logic already lives in `mis_wf0_raw_tb.py`.
- **SQL** owns durable state and the business **arithmetic**: typed lines, the 15-way profit-centre
  split, the reconciliation, findings, run lineage. The threshold is resolved centrally through
  `mis.usp_resolve_tolerance` + `mis.fn_within_tolerance` (R__10) — **no threshold is hard-coded**.
- **n8n** will orchestrate only. Not yet built.

### 4.2 Contract and provenance

`calc.wf1_result` carries `run_id`, `reporting_period`, `config_version`, both source sheet names,
`source_file`, `source_sha256`, row/class counts, `validation_ok`, `recon_breach_count`,
`worst_abs_variance_inr` and `status ∈ {PENDING,RUNNING,PASS,REVIEW,FAIL}`.

`source_kind ∈ {SAP_EXPORT, FIXTURE, REFERENCE_WORKBOOK}` is **NOT NULL with no default**, so a run
must declare what it was fed. `usp_wf1_finish` returns `business_validated = 1` only when
`source_kind = 'SAP_EXPORT'` and the status is PASS — a fixture result can never be mistaken for
real-data acceptance.

Every failed check and every reconciliation breach is written to `ctl.finding` as **BLOCKING**, so a
failure can never be silent.

---

## 5. Test evidence

### 5.1 Offline suite

```
tests/test_mis_wf1_inputs.py          60 passed in 1.7 s
full offline suite                   899 passed, 7 skipped, 1 xfailed in 149.5 s
```

Baseline progression: **815 → 839 (Phase 2) → 899 (WF-1)**.

Coverage: happy path · the 15 check names pinned in order · fail-closed behaviour · determinism ·
empty/missing matrices · missing sheets · D-074 name rules (4 cases) · wrong header label · **the D6
blank-label defect and its strict-mode counterpart** · prefix tolerance both directions · unit order
and numeric/text/padded header normalisation · row-count boundaries **299/300/386/1200/1201** and
**39/40/400/401** · interior-gap scan (D2) · blank and malformed GLs · GL range boundaries
**999999/1000000/9999999/10000000** · thousands separators · BS-only and PL-only inputs ·
**GL 2999999 → PL** · every GL in exactly one bucket · non-numeric G/H/I/J · blank numerics skipped ·
budget header tokens (7 cases) · identifier-column half-rows boundary **29/30** · ≥20 numeric cells ·
`=`-prefixed strings excluded · reconciliation at **0/99/100/100.01/5000** · output-contract fields ·
regeneration templates · structural constants.

### 5.1a REAL SUPPLIED INPUT — `C:\Medreich-MIS-Dev\Input\Raw TB 2.xlsx`

The owner supplied the real input on 2026-10-25. The directory was rechecked (it no longer contains
only `README.md`). The file was opened **read-only and never modified**.

| Property | Value |
|---|---|
| Size | **284,554 bytes** |
| SHA-256 | **`77c089b1673b0af6281acfd7f03d08281d424dc222aba028131c8af418bda674`** |
| Modified | 2026-10-25 21:07:24 |
| Container | `504b0304` — valid OOXML |
| Tabs | **`RAW TB`, `Budget 26-27`** — exactly the two WF-1 expects, canonical names |
| Formulas / pivots | 2,698 / 0 |

**It is a genuine client workbook, not a fixture:** real GL account names (`Equity Share Capital`,
`Depr : Office Eqpmnt`, `Loss Sale Aset/Scrap`), full-precision unmrounded balances, the source typos
`'Differnce '` (row 1) and `'Partiulars'` (Budget header), and a `TRIAL BALANCE` title row.

**Both tabs match the WF-1 contract exactly.** `RAW TB` row 5 carries all 12 required labels
(`'   Balance Carryforward'`, `'Total from TB Current month '`, … leading/trailing spaces included)
with the 15 profit centres in the fixed `N…AB` order. `Budget 26-27` has its identifier in column B
and amounts in **C…S (3…19)**, precisely `cfg.budget.num_first_col/num_last_col`.

**The budget's role was traced, not assumed:** `Load Config` declares `budget_source_sheet` and
`cfg.budget` geometry, and the executed `validate` node runs four budget checks (12–15) over it.
WF-1 validates the budget's structure and carries it forward; it performs no budget arithmetic —
that is WF-3/WF-4 work.

**An inflated dimension had to be handled.** The sheet declares `<dimension> A1:AU1048334` and
`ws.max_row` reports 1,048,334, but only **782 `<row>` elements** exist and column D has **no
interior gaps**, ending at row 391. `read_source_matrices` therefore bounds the read by
`MAX_SCAN_ROWS = 5000` rather than trusting `max_row`. The bound deliberately sits **above**
`FIRST_DATA_ROW + DATA_ROWS_MAX`, so an over-long input still fails `raw_data_region` honestly
instead of being truncated into the allowed band. Bounding is faithful to the source: the executed
JS received a bounded Google Sheets range, never an unbounded sheet.

**Result — all 15 checks PASS under strict validation:**

| Metric | Value |
|---|---|
| `validation_ok` | **True** (strict headers ON) |
| `raw_data_rows` | **386** — supported by the actual workbook; equals `expected_data_rows_approx` |
| `raw_last_row` | 391 |
| BS / PL | **213 / 173** (= 386) — identical to the reference workbook |
| GL min / max | 1 100 000 / 7 401 000 |
| Budget rows / labelled / numeric cells | 103 / 88 / 1 414 |
| Reconciliation | **386 rows judged, 0 breaches, worst absolute variance 0.000001 INR** |

0.000001 INR is floating-point dust — eight orders of magnitude inside the approved tolerance.

**Strict validation changed nothing on this file.** Strict and as-executed both return
`validation_ok = True` with zero failures, because the real workbook has no blank required header.
The D6 blind spot is closed at no cost to parity.

**GL 2999999 is absent from this dataset.** The nearest PL GL is **3101100**; GLs jump straight from
the 2.x BS range to 3.1M. The boundary rule is implemented and unit-tested, but it is **not**
exercised by real data, and that is recorded rather than glossed over.

Evidence: `test-output/evidence/wf1_real_input/20261025T211230/`.

### 5.2 Real client structure (NOT a SAP export)

Oracle run over the `RAW TB` and `Budget 26-27` tabs of `Medreich India - Trial - 2.xlsx`:

| Metric | Value |
|---|---|
| `validation_ok` | **True — all 15 checks PASS** |
| `raw_data_rows` | **386** — equals `expected_data_rows_approx` in project-config |
| `raw_last_row` | 391 |
| BS / PL | **213 / 173** (= 386) |
| GL min / max | 1 100 000 / 7 401 000 |
| Budget rows / labelled / numeric cells | 103 / 88 / 1 414 |
| Reconciliation | **386 rows judged, 0 breaches, worst absolute variance 0.0000 INR** |

### 5.3 SQL parity and idempotency — 28 checks, 0 failed

12,384 cells staged through the real procedures. SQL matched the oracle on `validation_ok`,
`raw_data_rows` (386), unit rows (5,790 = 386 × 15), `bs_count` (213), `pl_count` (173),
`raw_last_row` (391), breach count (0) and worst variance (0.0000). Also verified: the approved
INR 100 policy was the one used; `gl_class` follows the executed rule on **every** row; BS rows
reconcile to exactly 0; re-running build+reconcile while RUNNING changes no counts; reopening a
finished run returns `ALREADY_COMPLETED` **without wiping results**; rebuilding a finished run is
refused; an unknown `run_id` THROWs; non-distinct D-074 sheet names THROW.

Evidence: `test-output/evidence/wf1_offline/20261025T205708_sql_parity/`,
`…/wf1_offline/20261025T190531/`, `test-output/evidence/migrations/20261025T152557_Apply/`.

---

## 6. Defects found and fixed during implementation

### 6.1 Rounding before a tolerance comparison (fixed, V0013)

`V0012` stored amounts as `decimal(19,4)` while `mis.fn_parse_decimal` returns `decimal(38,10)`, so
each value was rounded to 4 dp on the way in. A RAW TB line sums **15** profit-centre amounts, and
those roundings accumulated: SQL reported a worst absolute variance of **0.0002 INR** where the
full-precision oracle gives **0.0000**.

That contradicts the project's own rule on `ref.parameter.monetary_round_decimals` — *"rounding
applies at the aggregation/output boundary only, **never before a tolerance comparison**"* — and the
policy basis `EXACT_UNROUNDED`. The 0.0002 is far inside INR 100 so **no verdict changed and no
business result was wrong**, but it was corrected anyway: a 15-term accumulation grows with volume,
and the comparison must mean what the policy says. `V0013` widens every column feeding the
reconciliation to `decimal(38,10)` and asserts the widening took effect.

### 6.2 Invalid finding severity (fixed)

`R__11` initially inserted `severity = 'ERROR'`, which `ctl.finding`'s CHECK constraint
(`BLOCKING|WARNING|INFO`) rejects, and omitted the NOT NULL columns `step_code`, `seq`, `source`.
Both inserts were corrected to `BLOCKING` with full lineage columns before the harness ran.

### 6.3 Migration numbering (fixed)

After `V0012__mis_section_map_literal_fix.sql` was folded into V0011 and deleted, the WF-1 tables
were first written as `V0013`, leaving a gap that
`test_migrations_are_numbered_contiguously_and_named` forbids. Renamed to `V0012`; the journal
`file_name` was corrected in place because the content hash was unchanged.

---

## 7. Open items

| ID | Item | Severity |
|---|---|---|
| **OQ-P3-01** | **RESOLVED 2026-10-25.** Strict header validation is required and is now the default; a missing, blank or whitespace-only required header FAILS. The Google defect is not carried into production, and is still reproducible behind `strict_header_labels=False` with tests for both behaviours. Verified to change nothing on the real input. | **CLOSED** |
| **OQ-P3-02** | **RESOLVED 2026-10-25.** The real input `Raw TB 2.xlsx` was supplied, validated and SQL-reconciled; `business_validated = 1` under the new `CLIENT_WORKBOOK` provenance. | **CLOSED** |
| **OQ-P3-05** | GL **2999999** does not occur in the supplied input (nearest PL GL is 3101100), so the BS/PL boundary rule is proven by unit test only, **not by real data**. If a future period introduces a GL at exactly 2999999 it will classify as **PL** per the executed rule and the workbook formula. | Low — disclosure |
| OQ-P3-03 | The parity harness stages 12,384 cells with row-by-row inserts (~120 s). Acceptable for a harness; a set-based or TVP load is wanted before production volumes. | Low |
| OQ-P3-04 | WF-1's output-workbook writing (`Build write payload`, `Write output values`, `Format output`, the four read-backs) is **not yet implemented** — this phase covers intake, validation, staging and reconciliation. The output artifact is Workbook Builder work and depends on the template scope decision (OQ-P1-02). | Medium — scope note |
| OQ-P2-01 / OQ-P2-02 | Still open from Phase 2. **Neither affects WF-1**, which needs only the bifurcation rule and the tolerance — both settled. | Blocking for WF-2/WF-3 |

---

## 8. Gate status

| Criterion | Status |
|---|---|
| Source behaviour traced from the executed workflow | **PASS** |
| All 15 checks reproduced with executed names and semantics | **PASS** |
| Discrepancies documented, not silently resolved | **PASS** (D1–D6) |
| Shared run contract + durable SQL staging | **PASS** |
| Provenance, period, run_id, config version, counts, findings preserved | **PASS** |
| INR 100 tolerance used centrally wherever applicable | **PASS** |
| Offline tests pass | **PASS** — **921 green** (815 → 839 → 899 → 921) |
| SQL staging contract + idempotency | **PASS** — **36/36** against the real input |
| Reconciliation vs an independently established result | **PASS** — 0 breaches, worst 0.000001 INR |
| **Strict header validation (OQ-P3-01)** | **PASS** — default; all 12 required headers covered |
| **Real-input validation (OQ-P3-02)** | **PASS** — `Raw TB 2.xlsx`, `business_validated = 1` |
| Provenance distinguished from business validation | **PASS** — `CLIENT_WORKBOOK` ≠ `SAP_EXPORT`; FIXTURE can never be business validated |
| No n8n workflow created | **HELD** |
| Nothing committed or pushed; Inventory untouched; WF-0.1/0.2 unmodified | **HELD** |

### 8.1 Provenance and business-validation semantics (V0014)

`source_kind` now admits four values, separating **where data came from** from **whether it passed**:

| `source_kind` | Real input | Can be business validated |
|---|---|---|
| `SAP_EXPORT` | yes — the SAP system | yes, if PASS |
| **`CLIENT_WORKBOOK`** | yes — an approved client file | yes, if PASS |
| `REFERENCE_WORKBOOK` | no — comparison artefact | **never** |
| `FIXTURE` | no — synthetic | **never** |

`business_validated = 1` requires a real-input kind **and** `status = 'PASS'` **and**
`validation_ok = 1` **and** zero reconciliation breaches. `CK_wf1_result_real_input_needs_hash`
additionally forces a real input to carry its `source_sha256`, so any business-validated result is
traceable to an exact file. All four rules are covered by negative controls in the harness:
a FIXTURE reaching PASS still reports `business_validated = 0`; a real input missing its hash is
rejected; a single failed check forces `FAIL` and raises a BLOCKING finding.

**Verdict: the WF-1 offline gate PASSES, including real-input validation.** The approved client
workbook validates cleanly under strict headers and reconciles with zero breaches at INR 100, and
SQL matches the executed-Google oracle on every derived value. The thin n8n workflow
(≤14 nodes, target ≤12) is the next step and has **not** been started.

---

## 9. WF-1 n8n workflow (added 2026-10-25, after the offline gate passed)

| Item | Value |
|---|---|
| Name | **`MIS-WF-1 - Inputs`** |
| Export | `n8n/workflows/MIS-WF-1 - Inputs.json` |
| Generator | `n8n/build_mis_wf1.py` — deterministic (uuid5-derived ids, verified byte-identical across runs) |
| **Node count** | **13** (limit 14) |
| Code nodes | **0** |
| Active on export | **false** |
| Offline JSON gate | **29/29 passed** — `tests/test_mis_wf1_workflow_static.py` |
| Import / live run | **NOT performed** — see INT-03 |

### 9.1 Flow

```
When Executed by WF-6 ─┐
Manual Trigger ────────┴─> Load WF-1 Config ─> Get Input Metadata ─> Create Run + Open WF-1
      ─> Submission Accepted? ─> Read Input Workbook ─> Validate + Stage Input
      ─> Stage Cells + Record Checks ─> Validation Passed? ─> Build + Reconcile + Finish
every error output / false branch ─> Record WF-1 Failure ─> Stop: WF-1 failed
```

**Why 13 and not 12.** The 13th node is the File Service read. The builder is never given
filesystem access, so input bytes travel the same two-step path the deployed WF-0.1 v2 already uses
(`Read SAP Input` → `Intake SAP Input`). Reaching 12 would have required an unproven
builder→File-Service dependency, so 13 is the practical minimum — the directive's "target 12 or
fewer **where practical**".

### 9.2 Division of responsibility

| Layer | Does |
|---|---|
| n8n | routing, gating, error capture. **No arithmetic, no classification, no thresholds.** |
| Builder (`POST /v1/phases/mis_wf1_inputs/validate`) | parses the workbook, runs the 15 strict checks, returns checks + geometry + cells. **Stateless** — writes nothing to SQL. |
| SQL (`mis.usp_wf1_*`) | stages cells, builds typed lines + the 15-way split, reconciles against the central INR 100 policy, records findings and the terminal state. |

`mis.usp_wf1_stage_cells` was added so the builder stays stateless — the same split WF-0.1 v2 uses.

### 9.3 What the JSON gate proves (static only)

≤14 nodes · unique names/ids · every connection resolves · **only node types already proven by the
deployed WF-0.1 v2** · every node reachable from a trigger · ships inactive · credentials by name
with `REPLACE_AT_IMPORT` · **no secrets, and the only host is 127.0.0.1** · no Inventory or WF-0
object referenced · **zero Code nodes** · no business arithmetic in any expression (`2999999`,
`100000`, `0.01`, `SUM(`, `tolerance` all absent) · only the 8 allow-listed procedures called ·
**every interpolated T-SQL literal quote-escaped** · provenance hash captured *before* the run opens
· `strict=1` pinned · full run lineage present · both gates fail closed to the recorder ·
`alwaysOutputData` on the recorder · **the success path cannot reach `stopAndError`** ·
terminal-state protection honoured · generator free of `uuid4`/`random`/clock.

> Static JSON validation does **not** prove live n8n compatibility. Node-parameter acceptance by the
> installed n8n version remains an **integration check** (INT-03).

---

## 10. Controlled integration test — partially completed

| Probe | Result |
|---|---|
| File Service `/healthz` | **200** `{"status":"ok","input_dir_ok":true,"output_dir_ok":true}` |
| File Service metadata for the real input | **200** — `{name,size,mtime,sha256}`, sha256 **identical** to the owner file |
| File Service download | **200** — 284,554 bytes, hash identical, magic `504b0304` |
| Builder `/healthz` + `/v1/phases` | **200** — `phase1_ymmage2`, `phase2_inventory_holding`, `mis_wf0_raw_tb` |
| Builder `/v1/phases/mis_wf1_inputs` | **404 UNKNOWN_PHASE** |
| n8n import / execution | **not performed** |

### INT-01 — the customer drop zone is not the File Service root

The File Service mounts **`C:\Medreich-Replica\files\MedreichMIS` → `/data`** (`Input/`, `Output/`,
`Reference/`). **`C:\Medreich-MIS-Dev\Input` is not mounted** and nothing syncs the two. A file a
customer drops is invisible to the services until it is copied into the served root. This is an
operational gap in the documented "customer file exchange" story and needs an owner decision
(a sync step, a mount change, or a documented manual copy).

### INT-02 — the File Service rejects filenames containing a space

Characterised empirically (400 = name rejected, 404 = name accepted but absent):

| Name | Result |
|---|---|
| `Raw TB 2.xlsx` | **400 NAME REJECTED** |
| `has space.xlsx` | **400 NAME REJECTED** |
| `Raw_TB_2.xlsx`, `RawTB2.xlsx`, `dash-ok.xlsx`, `dot.in.name.xlsx`, `MIS_RAWTB_2026-07.xlsx` | 404 — name accepted |

So the owner-supplied `Raw TB 2.xlsx` **cannot be served to WF-1 under that name**. A
**byte-identical** copy was staged as `…\MedreichMIS\Input\MIS_RAWTB_2026-07.xlsx`
(sha256 `77c089b1…`, verified through the service). The original was **not modified or renamed**, and
the customer drop zone was returned to exactly as supplied. The workflow default is now the
service-safe name, pinned by a test.

**Production implication:** customer files must arrive with service-safe names
(`MIS_<KIND>_<YYYY-MM>.xlsx`), or an intake step must rename them.

### INT-03 — the builder route needs an image rebuild (OWNER DECISION)

`Dockerfile.mis` now copies `mis_wf1_inputs.py` and `mis_app.py` registers the phase **additively**
(the WF-0 dispatch is untouched, handled by a separate `before_request` hook). Both files parse
cleanly and the entry point was verified in-process against the real workbook —
`validation_ok=True`, 386 rows, 213/173, 12,384 cells, and both malformed-body negative controls
raise `Wf1InputError`.

The route is **not live** because `medreich-workbook-builder:mis-v3` has not been rebuilt, and that
was **not** done unilaterally:

- the same image serves the **validated WF-0.1/WF-0.2**, which this work must not disturb;
- its configuration (1 GiB cap, `MALLOC_ARENA_MAX=2`, one gunicorn worker) and digest are pinned by
  the DL-035 memory-reduction evidence.

**Until the rebuild is authorised:** the WF-1 live run cannot complete. Everything either side of
the builder is proven — the File Service serves the real bytes, and SQL matches the oracle 36/36.

---

## 11. Final verification

| Check | Result |
|---|---|
| Full regression | **952 passed, 7 skipped, 1 xfailed, 0 failed** (99.1 s) |
| WF-1 offline unit tests | 80 passed |
| WF-1 n8n JSON gate | 29 passed |
| WF-1 SQL parity + idempotency | 36 checks, 0 failed |
| Migrations | V0001 … V0014 applied and journalled, contiguous |
| Owner-supplied input unmodified | sha256 still `77c089b1673b0af6281acfd7f03d08281d424dc222aba028131c8af418bda674` |
| Customer drop zone | restored to as-supplied (`Raw TB 2.xlsx` + `README.md`) |
| Authoritative workbooks | unmodified |
| Inventory resources | untouched |
| WF-0.1 / WF-0.2 V2 | unmodified (workflows, SQL, outputs, image not rebuilt) |
| Commit / push | none |

Baseline progression: **815 → 839 → 899 → 921 → 952**.
