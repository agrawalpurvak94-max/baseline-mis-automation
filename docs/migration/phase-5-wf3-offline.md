# WF-3 (Mapping + Currency + Budget Ingestion) — Full Implementation, OQ-P2-01 Evidence, and Live Evidence

**Date:** 2026-10-27
**Rule observed:** offline first — the Python oracle and the SQL gate passed, with recorded
evidence, before the n8n workflow was built; the live run followed as a separate, later step.
**Authority:** the EXECUTED Google WF-3 ("WF-3 - Mapping + Currency + Budget Ingestion (Medreich
MIS Phase 3)", workflow id `Q8RyFZgmpwcUPJHe`) **and its real execution payload** —
`M0-Baseline/snapshots/20261021T152346Z/raw_execution_payloads/execution_10113__WF-3.json`, n8n
execution `10113`, `status=success`, `finished=true`. This is a real, dynamic n8n run — the design
doc's own "DYNAMIC N8N EXECUTION IS PENDING MANUAL RETEST" note (`MIS Google/docs/n8n/
03-wf3-design.md`) is stale, predates this 2026-10-21 execution, and is superseded by it per
CLAUDE.md's own precedence rule (execution payload outranks hand-written docs).

---

## 1. Google source evidence and business-rule traceability

### 1.1 The gap the directive asked to check for, and what was actually found

The directive's step 1 asked to locate the Google WF-3 workflow, its export, its execution
evidence, and existing tests — and to document the exact gap if any of that could not be located.
**No gap was found.** All four exist:

| Item | Location |
|---|---|
| Design doc | `MIS Google/docs/n8n/03-wf3-design.md` (612 lines, v4.1/D-056 is the latest revision) |
| Deployed definition | `M0-Baseline/snapshots/20261021T152346Z/definitions/WF-3__Q8RyFZgmpwcUPJHe.json` (39 nodes: 2 triggers + 36 wired + 2 disabled/unwired future-FX nodes) |
| **Real execution payload** | `M0-Baseline/snapshots/20261021T152346Z/raw_execution_payloads/execution_10113__WF-3.json` (4.97 MB; `runData` covers all 36 wired nodes, `error: null`) |
| Python oracle (Google-side) | `MIS Google/phase1/wf3_mapping_logic.py`, `wf3_logic.py`, `wf3_fx_logic.py` |
| Google-side tests | `MIS Google/phase1/tests/test_wf3*.py`, `test_wf3_fx_logic.py`, `test_wf3_mapping_logic.py` |

The deployed definition's 39 nodes match the design doc's v4.1 CONSOLIDATION description exactly
(one Phase-3 workflow, no WF-3A, Reference PL/BS Mapping sheet read directly, PL/BS output tabs
with live-formula amount columns). The design doc's "PENDING MANUAL RETEST" note refers to an
EARLIER, pre-consolidation draft state; the actual 2026-10-21 run post-dates and supersedes it.

### 1.2 The executed WF-3 Result — read directly from the payload, not inferred

Extracted via `data.resultData.runData["WF-3 Result"][0].data.main[0][0].json` (full JSON saved to
session scratchpad during this work, not committed — it is Google-side evidence already preserved
in `M0-Baseline`, not a new artefact this repo owns):

| Field | Value |
|---|---|
| `run_id` (Google-side) | `MED-MIS-20261021-145350-b47a8c` |
| `status` | `PASS_WITH_WARNINGS` |
| `proceed_to_wf4` | `true` |
| `input.normalized_gl_count` / `bs_count` / `pl_count` | 386 / 213 / 173 — **matches WF-1/WF-2's own verified split on the SAME real input exactly** |
| `exclusions` | 1 GL excluded: `2799998` ("Cenvat Clearing 3G", D-053) |
| `mapping.pl_operational_index_size` / `bs_operational_index_size` | **299 / 553** |
| `mapping.authority_disagreement_count` | **2** (GL `4015000`, `4055000`) |
| `mapping.coa_present_count` / `coa_not_in_coa_count` | 173 / 212 |
| `mapping.gl_3104000_present` / `_ok` | true / true |
| `currency.fx_source` / `fx_rate` / `fx_rate_type` / `conversion_direction` | `POC_STATIC` / `93.68` / `TT_SELL` / `"USD = INR / USD_INR_TT_SELL"` |
| `budget.source_rows` / `normalized_rows` / `join_eligible_rows` / `subtotal_rows` | 89 / 1513 / 951 / 550 |
| `validation.fail_count` | 0 |

### 1.3 The central finding: WF-3's "operational (authoritative)" mapping source is the BS_PL family, not the reference workbook's `PL ` tab

`mapping.pl_operational_index_size = 299` and `bs_operational_index_size = 553` are **exactly** the
BS_PL-workbook row counts already established in Phase 2
(`docs/migration/phase-2-reference-foundation.md` §5: `ref.pl_bs_mapping` holds 299 BS_PL/PL + 553
BS_PL/BS + 300 reference-workbook `PL ` rows) — **not** the reference workbook's 300-row `PL ` tab.
The `authority_disagreement_count = 2` corroborates this independently: Phase 2 measured "COA vs
BS_PL: 56 differences, all whitespace, 0 genuine content conflicts"; the executed WF-3's own 2
disagreements (`4015000`, `4055000`, both a double-space vs single-space difference in "Sampling -
BO material") are exactly that whitespace pattern, narrowed to the 2 of 56 that carry a balance
this period. If WF-3's operational authority had instead been the reference workbook's `PL ` tab,
the comparison against COA would show up to 80 genuine content conflicts (Phase 2's measured
figure for reference-tab-vs-COA), not 2 whitespace-only ones.

**This matters for OQ-P2-01** (`docs/migration/open-questions.md`, `phase-4-wf2-offline.md` §2):
D-062 (`MIS Google/config/wf4-report-config.json`) names "the workbook `PL` tab" as "the SINGLE AND
FINAL authoritative source for PL classification" and says COA/BS_PL/any prior mapping "MUST NEVER
override" it. Taken at face value this is **not** a contradiction with WF-3's own behaviour — D-062
literally names the *Reference PL/BS Mapping Google Sheet's* `PL` tab (the one WF-3 actually reads)
as authoritative, and D-062's own counts could describe that exact sheet. The genuine, still-open
question this project already carries (and does NOT resolve here) is whether that Google-Sheet `PL`
tab is the SAME document as the separate, local "reference workbook" (`Trial MIS/Medreich India -
Trial - 2.xlsx` `PL ` tab, 300 rows, trailing space, 80 genuine conflicts against COA) that Phase 2
loaded as `REFERENCE_WORKBOOK_PL_TAB`. The row-count evidence (299/553 vs 300) says they are **not**
the same document, or at minimum carry different content. Phase 4 (WF-2) already found the same
pattern one phase earlier for the executed WF-2. **This is now independently corroborated one phase
downstream, on a LATER execution (2026-10-21) than WF-2's (2026-08-31) and after D-062 was already
written** — so "D-062 postdates the test" (WF-2's hypothesis) cannot explain WF-3's case the same
way. OQ-P2-01 is reported as further evidenced, not resolved — see §6.

---

## 2. What was built

| Artifact | Purpose |
|---|---|
| `services/mis_workbook_builder/mis_wf3_mapping.py` | offline oracle (RAW TB parse/dedup/fractional, exclusions, triple-carry classification, currency conversion, budget normalisation, count reconciliation, PASS/PASS_WITH_WARNINGS/FAIL gate) — **not** a builder HTTP phase |
| `sql/migrations/V0016__mis_wf3_tables.sql` | `ref.wf3_approved_exclusion`, `ref.wf3_budget_subtotal_label`, `stg.wf3_cell`, `calc.wf3_line/_mapping/_currency/_budget_cell/_result`, `ref.parameter` FX rows |
| `sql/repeatable/R__13_mis_wf3_procs.sql` | `mis.usp_wf3_open/_stage_cells/_build_lines/_apply_exclusions/_classify/_convert_currency/_ingest_budget/_reconcile/_finish` |
| `n8n/build_mis_wf3.py` | deterministic generator (10 nodes, own uuid5 namespace) |
| `n8n/workflows/MIS-WF-3 - Mapping Currency Budget.json` | the generated export |
| `tests/live_n8n/mis_wf3_live.py` | live driver (`status`/`import`/`run`), scoped only to this workflow + its own temporary harness |
| `tests/real_dev/Invoke-Wf3SqlSmoke.ps1` | direct SQL smoke test against the real input (no n8n) |
| `tests/test_mis_wf3_mapping.py` | 53 offline oracle tests |
| `tests/test_mis_wf3_workflow_static.py` | 36 offline n8n-JSON static tests |

**WF-3 does not implement** (unchanged from the executed Google WF-3's own stated scope,
`03-wf3-design.md` §2): `Current month PL` function split, `Mapping` pivots, `PL`/`BS`/`PL
INR`/`PL USD`/`BS PL format`, MTD, budget variance, plant-wise anything, HO manpower reallocation,
Sales Promotion IC, YFSGM/export reallocation, any LLM classification, the live SBI FX provider
(disabled, not wired, exactly as the executed workflow leaves it). No LLM arithmetic. Never writes
a workbook — WF-3's own 6 Google-side tabs are a Google output; the on-prem build produces SQL
facts for WF-4 to consume, the same posture WF-1/WF-2 already take.

### 2.1 Two deliberate, documented departures from the executed Google WF-3

1. **No "TB Current month" read, no WF-2 contract check.** The executed Google WF-3 reads `TB
   Current month` (a WF-2 output tab) for diagnostic cross-reference only (its own AA/AB columns
   are "REFERENCE / DIAGNOSTIC ONLY — NOT used for mapping decisions", per the design doc §3). No
   such output-workbook tab exists on-prem yet (WF-1's output-workbook writing depends on OQ-P1-02,
   not yet implemented). Per the directive's explicit instruction not to couple WF-3 to WF-1/WF-2's
   calc tables, WF-3 re-derives the GL universe directly from RAW TB (the same cells WF-1/WF-2
   validate) and reports `wf2_contract_ok = 'NOT_APPLICABLE_ON_PREM_INDEPENDENT_BUILD'` — never
   fabricated as `true`.
2. **`is_subtotal` is reference data, not a live formula read.** The shared builder route
   (`POST /v1/phases/mis_wf1_inputs/validate`) parses the workbook with openpyxl
   `data_only=True` — values only, never formula text. Google's own WF-3 needed a SEPARATE "Read
   Budget formulas" node (FORMULA render) specifically to detect `=SUM(...)` rollup rows. Rather
   than rebuild/replace the shared builder image to add a second read path (avoided per the
   directive §6: "do not rebuild the builder unless a genuine missing capability is demonstrated" —
   this is one, but the lower-risk fix is reference data), `ref.wf3_budget_subtotal_label` records
   the 5 row labels that are `=SUM(...)` aggregates in the Budget 26-27 **template**, evidenced this
   session against the real workbook's formulas. See §4 for the exact verification and the one
   disclosed 3-cell divergence this causes from the executed Google figures.

---

## 3. Business rules, precisely

- **Nature / GL class:** the executed rule, unchanged — `gl < 2999999 -> BS, else PL`.
- **Dedup:** first occurrence (by row order) wins; every later occurrence is a non-blocking
  `WF3_DUPLICATE_GL` finding.
- **Fractional GL:** flagged (`WF3_FRACTIONAL_GL`, BLOCKING) and excluded, never truncated.
- **Exclusions (D-053):** the one client-approved GL, `2799998`, removed BEFORE mapping. Config
  validity is guaranteed by `ref.wf3_approved_exclusion`'s own schema constraints (PK on `gl`, `NOT
  NULL` description/reason, a `CHECK` on status) — there is no malformed-entry runtime case to
  validate the way the executed Google WF-3's JSON config needs to.
- **Classification — triple carry, never merged:**
  - **Operational (PRIMARY, decides MAPPED/UNMAPPED):** `ref.pl_bs_mapping` where
    `source_authority = 'BS_PL_WORKBOOK'`, matching the executed Google WF-3's own behaviour (§1.3).
  - **COA (PL-only enrichment):** `ref.coa`. Compared against operational for
    `WF3_AUTHORITY_DISAGREEMENT` (non-blocking WARN) — matches the executed run's own field name and
    behaviour exactly.
  - **`REFERENCE_WORKBOOK_PL_TAB` (PL-only, OQ-P2-01 carry, NOT consulted by the executed Google
    WF-3):** compared against operational for `WF3_OQ_P2_01_DISAGREEMENT` (non-blocking WARN) — an
    EXTRA comparison the executed run never computed, added specifically so D-062's named authority
    is never silently dropped from the record. Neither enrichment layer ever overrides the
    operational value.
  - **UNMAPPED PL GL:** blocking FAIL, never guessed. **UNMAPPED BS GL:** non-blocking WARN (the
    executed workflow's own BS coverage via BS_PL_WORKBOOK is complete in practice, so this should
    not occur on real data — confirmed: 0 on the real input).
- **GL 3104000:** explicit, named acceptance check (Sales / Other Operational Income Toll),
  confirmed by the operational authority.
- **Currency conversion:** INR → USD at the LOCKED POC rate (`ref.parameter.wf3_fx_rate = 93.68`,
  `wf3_fx_source = POC_STATIC`, `wf3_fx_rate_type = TT_SELL`), divide never multiply, no silent
  fallback on an invalid/missing rate (`FX_RATE_INVALID` is a FAIL condition).
- **Budget ingestion:** business key = `CompanyCode | MIS line (UPPER) | Period`. `is_subtotal` =
  (row label is a known SUM-aggregate label) OR (column is Q1/Q2/Q3/Q4/FY). `join_eligible` = `NOT
  is_subtotal AND MIS line not blank` (D-054). Duplicate/conflicting-key detection scoped to
  `join_eligible` rows ONLY — the 5 `Sub-Total` rows collide pairwise under the label-based key and
  must not be reported as duplicates.
- **Reconciliation:** count-based internal-consistency checks (included+excluded=total,
  mapped+unmapped=included, currency-rows=included) — mirroring the executed Google WF-3's own
  set-algebra reconciliation shape. WF-3 owns no per-GL monetary variance the way WF-1/WF-2 do.
- **Status gate:** `FAIL` on any unmapped PL GL, any fractional GL, GL 3104000 present-but-wrong, an
  invalid FX rate, any blocking budget key collision, or a reconciliation breach. `PASS_WITH_WARNINGS`
  (never escalated to FAIL) on a duplicate GL, an unmapped BS GL, any authority/OQ-P2-01
  disagreement, or a currency warning with no FAIL condition present. `PASS` otherwise.

---

## 4. Budget ingestion — verified cell-for-cell against the real workbook

Real file: `C:\Medreich-Replica\Medreich-MIS-Dev\Input\Raw TB 2.xlsx`, sha256
`77c089b1673b0af6281acfd7f03d08281d424dc222aba028131c8af418bda674` (re-verified this session —
unchanged). `Budget 26-27` tab: header row 2, data rows 3–105, identifier column B, 17 period
columns C..S (12 month + 4 quarter + 1 FY).

**Source rows: 89** = 88 non-blank-labelled rows + 1 stray row (row 100, blank label, 3 zero-value
cells) — independently re-derived this session, matching the executed WF-3 Result's `source_rows:
89` exactly.

**The 9 `=SUM(...)` rows in the template**, found by reading the workbook's formulas
(`data_only=False`), map to exactly 5 distinct labels:

| Row | Label | Formula |
|---|---|---|
| 16 | Total Direct Sale | `=SUM(C3:C5)` |
| 25 | Total IC Sale | `=SUM(C17:C22)` |
| 38 | Other operational income | `=SUM(C28:C37)` |
| 45 | Material Consumption | `=SUM(C42:C44)` |
| 59, 73, 79, 88, 95 | Sub-Total | `=SUM(...)` (5 distinct ranges) |

These 5 labels are recorded in `ref.wf3_budget_subtotal_label`. `is_subtotal` (per cell) = row
label is in that set, OR column is Q1/Q2/Q3/Q4/FY.

**Verified exactly** (Python, this session, against the real workbook):
`total=1513` cells, `unique_keys=1445` (1513 minus 68 raw collisions on the 5-way "Sub-Total"
label), `duplicate_keys=0` and `conflicting_keys=0` (scoped to `join_eligible`), `zero=555`,
`blank=99`, `negative=0`, `invalid_text=0` — **every one of these matches the executed Google WF-3
Result exactly.**

### 4.1 One disclosed 3-cell divergence: `join_eligible_rows` / `subtotal_rows`

The executed Google WF-3 Result reports `join_eligible_rows: 951`, `subtotal_rows: 550`. This
build's label-based method gives **948 / 553** — a 3-cell difference, root-caused this session:
row 45 "Material Consumption" writes its Jan/Feb/Mar'27 columns (O, P, Q) as
`=(SUM(O42:O44))/1` — note the wrapping parenthesis and the redundant `/1` — instead of the plain
`=SUM(...)` every other column/row in the sheet uses. A cell-level `/^=SUM\(/` regex (which the
executed Google figures imply is what produced 951/550) misses those 3 cells, so they leak into
Google's `join_eligible` population even though they belong to a subtotal row.

This build's label-based, whole-ROW classification treats all 17 of a subtotal row's cells
consistently, which is **more internally consistent**, not less correct. Following the same
precedent already set for OQ-P3-01 (the Google blank-header defect is "NOT carried into
production, and remains reproducible behind a flag"), the corrected behaviour (948/553) is the
DEFAULT here, with the 3-cell divergence fully disclosed rather than silently reproduced or
silently hidden. **No PASS/WARN/FAIL status and no monetary figure is affected** — `is_subtotal` /
`join_eligible` are informational classification fields only.

---

## 5. n8n workflow — the strict 8–10 node limit

**10 nodes** (`n8n/workflows/MIS-WF-3 - Mapping Currency Budget.json`), the honest floor given two
hard constraints that are both pre-existing, audited conventions: two trigger nodes (Manual +
Execute-Workflow-by-WF-6, matching WF-1/WF-2's convention and future-proofing a WF-6 wire-up without
a redesign) and the proven two-step File-Service-then-builder transfer (the builder never gets
filesystem access — the same pattern WF-0.1 v2 / WF-1 / WF-2 all use).

```
When Executed by WF-6 / Manual Trigger ─┬─> Load WF-3 Config ─> Get Input Metadata
                                         │
      ─> Create Run + Open WF-3 ─> Read Input Workbook ─> Parse Input (shared builder)
      ─> Stage + Build + Classify + Currency + Budget + Finish ──(success)──> [end]
                                                          └─(error)─> Record WF-3 Failure ─> Stop
```

**The genuine architectural simplification that makes 10 nodes possible:** unlike WF-1/WF-2, WF-3
has **no IF gate node at all**. WF-1/WF-2's "Submission Accepted?" and "Validation Passed?" gates
are replaced by SQL itself: `mis.usp_wf3_stage_cells(@validation_ok)` THROWs if the shared builder's
own structural gate did not pass (read directly off its HTTP response, compared as the string
`'true'` — a SQL `bit` surfaces in n8n as a native JS boolean; `String(true)` is never `'1'`, the
exact defect class WF-1 found live 2026-10-26, never reintroduced here), and every one of the eight
`mis.usp_wf3_*` procedures THROWs if the run is not `RUNNING`. The gate IS business logic, so SQL
Server — the business-processing engine — is the right place for it; this is not a corner cut,
it is reuse of the project's own stated architecture (`CLAUDE.md` principle 2) applied one layer
further than WF-1/WF-2 happened to need.

**ONE consolidated mssql node** (`Stage + Build + Classify + Currency + Budget + Finish`) batches
all eight `mis.usp_wf3_*` procedure calls plus `mis.usp_run_begin_step`; only the LAST statement
(`usp_wf3_finish`) returns a result set, so this node always carries exactly one n8n item downstream
— the lesson from WF-1's live 2026-10-26 defect (two `SELECT`s in one batch surfaced as two
separate items).

The static gate proves: 8–10 nodes, every connection resolves, only node types already proven by
WF-0.1 v2, every node reachable, no Code nodes, no business arithmetic in any expression, no
secrets, no WF-0/WF-1/WF-2/Inventory references (the deliberate `mis_wf1_inputs` builder-phase
reuse excepted), every SQL literal quote-escaped, provenance hash captured before the run opens,
every fallible node fail-closed to the same recorder, the success path cannot reach
`stopAndError`, terminal-state protection honoured, and the deterministic uuid5 generator shares no
namespace with WF-1 or WF-2.

---

## 6. OQ-P2-01 — preserved, further evidenced, not resolved

Per the directive §9: WF-3's technical processing proceeds WITHOUT resolving OQ-P2-01. The disputed
`REFERENCE_WORKBOOK_PL_TAB` authority is read, compared, and logged (`oq_p2_01_disagreement`,
non-blocking) — never merged, never silently picked, never allowed to change `mapping_status` or
the run's PASS/WARN/FAIL gate. Measured against the real 2026-07 period, SQL-confirmed (§8): **40
disagreements** between the operational authority (BS_PL_WORKBOOK) and `REFERENCE_WORKBOOK_PL_TAB`
— the exact same figure Phase 4 (WF-2) independently measured for the identical underlying
GL-roster comparison, a strong cross-check that both implementations are comparing the same two
tables the same way.

What this phase adds to the OQ-P2-01 record (§1.3): the executed Google WF-3 **itself** behaves as
though its "authoritative operational" source is the BS_PL family (299/553 rows), not the 300-row
reference-workbook `PL ` tab — independent corroboration of Phase 4's finding for WF-2, now one
phase downstream, on a later execution than D-062 predates. Nothing is decided by this; it is
additional evidence for whoever rules on OQ-P2-01, recorded precisely so the eventual ruling is a
one-line config change (`ref.ref_version.is_active`), exactly as Phase 4 §2.4 already proposed.

---

## 7. Offline test evidence

| Suite | Result |
|---|---|
| `tests/test_mis_wf3_mapping.py` | **53 passed** — gl_class boundary, dedup, fractional GL, exclusion config (valid/missing-reason/wrong-status), classification (mapped-all-agree / unmapped-PL blocking / authority-disagreement-whitespace / OQ-P2-01-disagreement-never-overrides / BS-never-consults-enrichment / unmapped-BS-non-blocking), GL 3104000 (ok/wrong/absent), currency (OK/zero/negative/missing/unknown-currency/already-USD/rate-invalid x2), budget (SUM-label row / month-vs-quarter-FY join-eligibility / blank-label-never-eligible / Sub-Total-collision-not-a-duplicate / duplicate-key-detected / conflicting-key-detected / text/blank/negative status), overall gate (PASS / FAIL x5 / WARN x3 / FAIL-over-WARN / empty-input), and a full real-input section reproducing EVERY one of the executed Google WF-3's budget figures (89 source rows, 1513 normalized, 1445 unique keys, 555 zero, 99 blank, 0 negative/text, 0 duplicate/conflicting) plus the RAW TB 386/213/173 split and GL 3104000 presence |
| `tests/test_mis_wf3_workflow_static.py` | **36 passed** — structure, reachability, no-IF-gate assertion, credentials, no secrets, host allowlist, WF-0/WF-1/WF-2/Inventory independence (reuse exception for `mis_wf1_inputs`), not wired to WF-6, no Code nodes, no duplicated business arithmetic, SQL-proc allowlist, quote-escaping, provenance-before-open, lineage fields, both source sheets passed to the builder, both cell sources staged unfiltered, fail-closed routing on every fallible node, the structural gate embedded in SQL (not an n8n IF node), every procedure's `RUNNING` guard and `THROW`, `isExecuted`-guarded failure recorder, terminal-state protection, deterministic generator, distinct UUID namespace from WF-1 and WF-2 |
| Full offline suite | **1,116 passed, 7 skipped, 1 xfailed, 0 failed** (baseline 1,024 + 53 + 36 + 3 generic SQL-static auto-coverage; no regression) |

---

## 8. SQL-level smoke test (direct, before n8n)

Run against the real input via `tests/real_dev/Invoke-Wf3SqlSmoke.ps1` (cells extracted by the
same `mis_wf1_inputs.read_source_matrices` reader WF-1/WF-2 use — no HTTP round trip needed for
this direct test):

```
run_id = MED-MIS-20261027-150037-0f7db5
status = PASS_WITH_WARNINGS
raw_tb_gl_count = 386   bs_gl_count = 213   pl_gl_count = 173   excluded_gl_count = 1
unmapped_pl_gl_count = 0   unmapped_bs_gl_count = 0   duplicate_gl_count = 0   fractional_gl_count = 0
authority_disagreement_count = 2   oq_p2_01_disagreement_count = 40
gl_3104000_ok = 1   fx_rate_ok = 1   currency_error_count = 0
budget_source_rows = 89   budget_normalized_rows = 1513   budget_join_eligible_rows = 948   budget_subtotal_rows = 553
budget_duplicate_key_count = 0   budget_conflicting_key_count = 0   reconciliation_breach_count = 0
business_validated = 1
```

Idempotency confirmed: re-opening the same, now-terminal `run_id` returns `ALREADY_COMPLETED` /
`PASS_WITH_WARNINGS` — no rework, no duplicate rows.

**Controlled failure path, tested directly against SQL** (a fresh disposable run, left in
`RUNNING` state, not cleaned up per the project's standing no-deletion policy): calling
`mis.usp_wf3_stage_cells(@validation_ok = 0)` THROWs
`"the shared builder's structural validation did not pass ... fail closed"` and leaves the run's
`calc.wf3_result.status` unchanged at `RUNNING` — proving the exact fail-closed gate the n8n node's
single consolidated SQL call depends on, with no corruption on a rejected call.

---

## 9. LIVE n8n execution — PASSED on the first attempt

Unlike WF-1 (five attempts to find three real defects live), and matching WF-2 (first-try clean,
because every WF-1 lesson was built in from the start): WF-3 also **passed its first live
execution**, carrying forward every one of those lessons (Docker-network hostnames never loopback
ports, exactly one SQL result set per n8n node, `'true'`-not-`'1'` boolean comparison, an
`isExecuted`-guarded failure recorder) plus its own new one (the structural gate embedded in SQL
rather than an n8n IF node, made necessary by the stricter node budget).

One genuine infrastructure issue was found and fixed before the run, **not caused by this
session's code**: the container literally named `medreich-mis-file-service` (the Docker-network
hostname this workflow calls) was stopped (`Exited (255)`) at session start — the same recurring
failure mode CLAUDE.md §5.2/§5.3 already documents from the WF-1 session. Restarted with
`docker start medreich-mis-file-service`; came up clean, `/healthz` `{"status":"ok", ...}`, no
repeat crash.

| Field | Value |
|---|---|
| n8n workflow id | `FY19NJQCef6fMlh1` |
| n8n execution | HTTP 200, 9 s, every node `success` |
| run_id | `MED-MIS-20261027-150921-d471ce` |

**Independently re-verified from SQL** (not inferred from n8n's own success signal), queried
directly against `calc.wf3_result`:

| Field | Value |
|---|---|
| `status` | `PASS_WITH_WARNINGS` |
| `source_kind` | `CLIENT_WORKBOOK` |
| `raw_tb_gl_count` / `bs_gl_count` / `pl_gl_count` | 386 / 213 / 173 |
| `excluded_gl_count` | 1 |
| `unmapped_pl_gl_count` / `unmapped_bs_gl_count` | 0 / 0 |
| `authority_disagreement_count` | 2 (matches the executed Google WF-3 exactly) |
| `oq_p2_01_disagreement_count` | 40 (matches WF-2's independently measured figure for the same roster) |
| `gl_3104000_ok` / `fx_rate_ok` | true / true |
| `budget_source_rows` / `normalized_rows` / `join_eligible_rows` / `subtotal_rows` | 89 / 1513 / 948 / 553 |
| `budget_duplicate_key_count` / `conflicting_key_count` | 0 / 0 |

Identical, field for field, to the SQL smoke-test figures above — the live n8n path and the direct
SQL path agree exactly. Evidence file:
`test-output/evidence/mis_wf3_live/live_wf3_20261027T1.json`. WF-3 was restored to `active = false`
after the run, the same terminal-state discipline WF-1/WF-2 use.

---

## 10. Known defects, limitations, and remaining blockers

1. **Disclosed, not a defect:** the 3-cell `join_eligible`/`subtotal` divergence from the executed
   Google figures (§4.1) — informational classification only, no status or monetary impact.
2. **`wf2_contract_ok`** is reported as `NOT_APPLICABLE_ON_PREM_INDEPENDENT_BUILD` — WF-3 does not
   read a "TB Current month" tab because none exists on-prem yet (§2.1 item 1). This is a
   disclosed scope boundary, not an unmeasured gap.
3. **`ref.wf3_budget_subtotal_label` is reference data evidenced against THIS Budget 26-27
   template**, not a live formula read. If the client's Budget 26-27 layout changes which rows are
   formula subtotals, this table must be re-verified — it is not self-updating. Flagged in both the
   migration and the oracle module docstring.
4. **OQ-P2-01 remains unresolved** (§6) — WF-3's technical gate does not need it; the final
   WF-3/WF-4 report content does.
5. **OQ-P2-02** (the five "dormant" units) is unaffected by WF-3 — it governs the function split,
   which WF-3 does not implement.
6. **Not done in this session, explicitly out of scope per the directive:** no inter-workflow
   wiring between WF-3 and WF-1/WF-2/WF-0.1/WF-0.2/WF-6; nothing committed or pushed; the future
   SBI FX provider stays unwired (not even scaffolded on-prem — out of scope, matching the
   executed Google workflow's own disabled/unwired nodes).

---

## 11. Next concrete action

**WF-3 is done and live-validated.** WF-4 (Consolidated MIS Reporting) is next, using the same
offline-first sequence. WF-4 is the first phase that must actually decide what to PRINT on the
customer-facing report where OQ-P2-01 and OQ-P2-02 bite — WF-3's triple-carry pattern (§3, §6) is
the template for keeping its own classification provisional until those rulings land, exactly as
WF-2's dual-carry pattern was the template for WF-3.

1. Owner/Finance decision on **OQ-P2-01** and **OQ-P2-02** — does not block WF-4's technical build
   start, only the final report content it must print.
2. **OQ-P1-02** (template tab scope) — needed before WF-4's output-workbook writing.
3. WF-1, WF-2 and WF-3 are all now live-validated end to end, each with a proven live-cutover +
   live-driver pattern (`tests/live_n8n/mis_wf{1,2,3}_live.py`) to reuse for WF-4.
