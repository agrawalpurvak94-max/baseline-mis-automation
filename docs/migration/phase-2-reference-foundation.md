# Phase 2 — Reference-Table Foundation

**Date:** 2026-10-25
**Scope:** reference data, the central INR 100 tolerance, the 8-tab deliverable scope, the plant model.
**Rule observed:** offline first — no n8n workflow was created, and none may be until this gate passes.
**Status:** **implementation complete; two NEW blocking business conflicts found and escalated.**

---

## 1. What was built

| Artifact | Purpose |
|---|---|
| `sql/migrations/V0011__mis_reference_tables.sql` | DDL + evidence-transcribed seeds (section map, function split, versions, parameters) |
| `sql/tools/gen_mis_reference.py` | deterministic generator: reads the approved workbooks, emits the loader |
| `sql/repeatable/R__09_mis_reference_data.sql` | **generated** idempotent loader, 1,515 lines, with THROW assertions |
| `sql/repeatable/R__10_mis_tolerance.sql` | the single INR 100 comparison implementation |
| `tests/test_mis_reference_foundation.py` | 24 offline tests pinning every Phase 2 fact |

**Applied and journalled:** V0011 (154 ms), R__09 (724 ms), R__10 (108 ms) in `MedreichMIS_Dev` as `mis_dev_app`.

### 1.1 Schema placement — corrected mid-phase

The directive named the tables `mis.*`. The repository's own guardrail
(`tests/test_sql_objects_static.py::test_no_table_lives_in_the_runtime_schema_...`) forbids tables in
the `mis` schema, which holds only `mis.usp_*` procedures and `mis.fn_*` functions. Tables belong to
`ref/run/stg/calc/ctl/out`.

The first implementation violated this and the suite caught it. Final placement:

| Directive name | Actual object | Rows |
|---|---|---|
| `mis.coa` | **`ref.coa`** | 299 |
| `mis.pl_bs_mapping` | **`ref.pl_bs_mapping`** | 1,152 (299 + 553 + 300) |
| `mis.section_map` | **`ref.section_map`** | 7 |
| `mis.function_units` | **`ref.function_unit`** | 30 (2 variants × 15) |
| — | **`ctl.reference_load`** | load audit |

The `mis.*` tables created by the first attempt were exported (299/1,152/7/30/12 rows) then dropped
after confirming no foreign key referenced them; evidence in
`test-output/evidence/phase2_reference/20261025T180710_schema_repoint/`.

---

## 2. OQ-P1-01 — tolerance: INR 100, implemented centrally

`ref.tolerance_policy` already carried the approved row from V0004 (`scope 'ALL'`, `value 100`,
`unit 'INR'`, `comparison 'ABS(diff) <= value passes'`, `basis 'EXACT_UNROUNDED'`). Phase 2 added the
**comparison implementation** so that no workflow can hard-code a threshold:

| Object | Behaviour |
|---|---|
| `mis.fn_within_tolerance(@variance_inr, @tolerance_inr)` | `1` when `ABS(variance) <= tolerance`; `0` above; **`NULL` if either argument is NULL** |
| `mis.fn_lakh_to_inr(@lakh)` | exact `decimal` conversion, ×100000 |
| `mis.fn_inr_to_lakh(@inr)` | inverse |
| `mis.usp_resolve_tolerance(@scope, …)` | scope row → `'ALL'` row → **THROW 50210**; never a silent default |

The comparison functions are **pure** (no table read), so they stay deterministic, unit-testable and
place no `SCHEMABINDING` dependency on the WF-0 tolerance table.

### 2.1 Boundary proof — executed, 23/23 checks

| Variance (INR) | Verdict | |
|---|---|---|
| 0 | PASS | |
| ±50 | PASS | |
| +99.999999 | PASS | |
| **±100** | **PASS** | at the boundary passes |
| **±100.000001** | **FAIL** | just above |
| ±150 | FAIL | |
| **1000** | **FAIL** | the Google `0.01` lakh threshold, rejected by the approved rule |
| NULL (either arg) | **NULL** | fail-closed; never treated as "no mismatch" |

Sign symmetry verified: `-x` and `+x` agree at and beyond the boundary. `0.01` lakh converts to
exactly `1000.000000` INR, and `INR 100` to `0.0010000000` lakh — so the Google threshold is **10×
looser** than approved and is explicitly not used.

> The three conflicting thresholds are recorded in the `R__10` header so the distinction cannot be
> lost: SOP step 5 says variance zero, DL-001 says INR 100 (**governing**), Google config says
> `recon_tolerance_lakh = 0.01` = INR 1,000. The Google config also carries `recon_tolerance_inr = 100`,
> so both values exist upstream — which is how the 10× discrepancy survived unnoticed.

---

## 3. OQ-P1-02 — the 8-tab deliverable, settled from workbook behaviour

Determined from the reference workbook's own formula graph, not from tab names. All eight exist with
**exact** names (trailing spaces are part of the name):

| # | Exact name | Role | Formulas |
|---|---|---|---|
| 1 | `PL INR ` | primary client P&L (lakhs) | 1,257 |
| 2 | `Mapping ` | pivot host (Mapping pivots) | — |
| 3 | `PL ` | per-GL PL classification | 622 |
| 4 | `BS ` | per-GL BS mapping + monthly balances | 553 |
| 5 | `Current month PL` | GL × profit-centre fact table, pivot cache source | 6,209 |
| 6 | `Plant wise P&L` | client plant report | 352 |
| 7 | `Plant wise` | client plant operating statement | 303 |
| 8 | `Plant wise income and exp pivot` | plant pivot host (31 chars = Excel max) | — |

29 other tabs exist in the reference workbook and are **not** in the deliverable: `BS PL format`,
`PL USD`, `PL USD Meiji `, `Plant wise Exp`, `Currency Impact`, `EBIT reco`, `admin oh`, `Entry`,
`Cash flow`, `Financial Ratio `, `DP file `, `Budget USD `, `Control `, `TB Current month `, `RAW TB`,
`Budget 26-27`, and 13 `Sheet*` scratch tabs. Inputs and working tabs route to the **audit workbook**,
which is produced only after the full WF-1…WF-6 run reaches a terminal state.

### 3.1 The pivot specification (for Phase 5)

5 pivot caches / 16 pivot tables:

| Cache | Source | Records | Fields |
|---|---|---|---|
| 1 | `'TB Current month '!A5:Z974` | 969 | 26 |
| 2 | `'Current month PL'!A5:Z304` | **299** | 26 |
| 3 | `'BS '!A4:K557` | 553 | 11 |
| 4 | `'BS '!A4:K639` | 554 | 11 |
| 5 | `'BS '!A4:G639` | 554 | 7 |

`Mapping ` hosts the three SOP-mandated pivots — `A4:F19` (row fields `Main grouping `+`Grouping `;
data `Sum of SGNA `, `Sum of Manfacturing `, `Sum of R & D`, `Sum of TBL  `), `H2:J28`, `N2:P11`,
`R4:S13`, `A37:B52`, plus `A62:B81` over `BS ` (row field `MIS format `, data `Sum of Jul-26`).
`Plant wise income and exp pivot` hosts five pivots whose data fields are the **15 individual profit
centres** (`Sum of 1410` … `Sum of 1510`).

**Field names must be used verbatim** — `'Main grouping '`, `'Grouping '`, `'SGNA '`, `'Manfacturing '`
(missing the `u`), `'TBL  '` (two trailing spaces), `'TOTAL '` — because `GETPIVOTDATA` matches them exactly.

---

## 4. OQ-P1-03 — the plant model, derived from the workbook

`Plant wise` row 4 declares **11 plant columns** covering all 15 profit centres; nine map one-to-one
and two aggregate:

| Plant wise col | Label | Profit centre(s) |
|---|---|---|
| C | `Unit-1` | 1410 |
| D | `Unit-2` | 1120 |
| E | `Unit-3` | 1130 |
| F | `Unit-5` | 1150 |
| G | `Unit-6` | 1460 |
| H | `R & D` | 1510 |
| I | `Unit-7` | 1170 |
| J | `Unit-8` | 1180 |
| K | `Unit-4` | 1700 |
| L | `SC` | **1715 + 1799** |
| M | `CO` | **1000 + 1010 + 1900 + 1910** |
| N | `Total` | `SUM(C:M)` |

Values are pulled as `='Plant wise income and exp pivot'!<col><row>/100000` (lakhs).

`Plant wise P&L` presents a **subset of 8** columns, dropping `Unit-2`, `Unit-5`, `Unit-6` and
**renaming `CO` to `Warehouse`**: `Unit-1`, `Unit-3`, `Unit-7`, `Unit-8`, `Unit-4`, `SC`, `Warehouse`, `R & D`.

### 4.1 Contradictions found — recorded, not resolved

1. **The prior forensic record's "8-column model" is wrong.** It claimed `OTHER = 1120+1150+1460+1715+1799`.
   The workbook has `Unit-2`/`Unit-5`/`Unit-6` as separate columns and `SC = 1715+1799`. Its `CO`
   claim was correct.
2. **The SOP describes a different axis.** SOP step 7 gives a *function* split (SG&A / Manufacturing /
   R&D), not plant columns, and names only 10 of the 15 profit centres.
3. **Two source defects in `Plant wise P&L`, pinned so they are never reproduced:**
   **27 broken `#REF!` formulas**, and `L7 = SUM(C7:J7)` which **omits column K (`R & D`)** from the Total.

---

## 5. NEW BLOCKING CONFLICTS

### OQ-P2-01 — which source is the PL classification authority? **BLOCKING**

`D-062` in `wf4-report-config.json` states the reference workbook's `PL ` tab is
*"the SINGLE AND FINAL authoritative source for PL classification"* and that
*"COA / … / previous BS_PL mapping … MUST NEVER override the `PL` tab."*
The Phase 2 directive names the BS_PL workbook. They disagree:

| Comparison | Rows | Whitespace-only | **Genuine content** |
|---|---|---|---|
| COA vs BS_PL `[PL]` | 299 vs 299 | **56** | **0** |
| COA vs reference `['PL ']` | 299 vs 300 | **0** | **80** |
| BS_PL vs reference `['PL ']` | 299 vs 300 | 30 | 80 |

- **80 `Grouping ` values differ**; e.g. GL 3111300 is `Forwarding / Distribution` in COA/BS_PL but
  `Sales Promotlon` in the reference tab; GL 3102000 is `Excise duty on sample, write off` vs `Contra`.
- **`Main grouping` has 0 conflicts**, so section rollups and `section_sign` are unaffected — the
  divergence hits **sub-line detail only**.
- The reference tab carries **1 extra GL: 5100450 `Hospital Expenses` → `Expenses` / `Manpower Cost`**
  (which is why its `Expenses` count is 153 against COA's 152).

**Handling:** both authorities are loaded side by side under `ref.pl_bs_mapping.source_authority`, and
**neither `ref.ref_version` row is active** (`is_active = 0`). `ref.parameter.pl_authority_unresolved = 1`
is set so WF-2/WF-3 can refuse to run in PRODUCTION until this is ruled on. Nothing was merged and no
row was invented.

### OQ-P2-02 — the five "dormant" units are not dormant **BLOCKING**

`wf4-report-config.json function_units` drops profit centres **1120, 1150, 1460, 1715, 1799** from the
function split, commenting *"Dormant/excluded units … are DROPPED"*. The client workbook includes all
five in Manufacturing (`G = SUM(L:S)+SUM(X:Y)`). Measured on Trial-2:

| Profit centre | Sum (INR) | Non-zero cells |
|---|---:|---:|
| 1120 | 0.00 | 0 |
| **1150** | **−7,847.41** | 5 |
| 1460 | 0.00 | 0 |
| 1715 | 0.00 | 0 |
| **1799** | **+1,398.54** | 1 |
| **Net** | **−6,448.87** | 6 |

−6,448.87 INR is **64× the approved INR 100 tolerance** (and still 6× the looser Google threshold), so
the two implementations cannot both reconcile. Both variants are recorded in `ref.function_unit`
(`CLIENT_WORKBOOK` vs `GOOGLE_CONFIG`) with the 5 disagreements explicit.

### OQ-P2-03 — `Medreich India - BS_PL.xlsx` is a whitespace-stripped derivative **NON-BLOCKING**

This also **corrects a Phase 1 claim**. Phase 1 reported COA ≡ BS_PL with "0 conflicts"; that was true
only after whitespace normalisation. Byte-exactly there are **56 differences, every one whitespace**:

| Source | Groupings with a trailing space | Main groupings with one |
|---|---:|---:|
| `Chart of Accounts.xlsx` | 3 | 2 (`'Finance '`, `'Non Operational Income '`) |
| **`Medreich India - BS_PL.xlsx`** | **0** | **0** |
| reference `['PL ']` | 3 | 2 (same) |

COA and the reference workbook agree byte-exactly on whitespace; BS_PL has had it stripped. The
authentic convention is therefore COA/reference, and `ref.section_map` seeds `N'Finance '` (8 chars)
and `N'Non Operational Income '` (23 chars).

This mattered: the first V0011 seeded the trimmed config keys. SQL `=` ignores trailing spaces so
JOINs were never wrong, but these literals are **written back into the workbook**, where the client's
`GETPIVOTDATA` anchors match the exact string — emitting `N'Finance'` would have broken those formulas
silently. Corrected before the phase closed.

---

## 6. Loader design

- **Generated**, never hand-edited: `gen_mis_reference.py` → `R__09`. Byte-identical across runs
  (verified by running twice); an earlier revision used Python's per-process-randomised `hash()` for
  SQL variable names and was fixed, with a test now forbidding `hash(` in the generator.
- **Idempotent**: one `BEGIN TRAN` / `COMMIT TRAN` with `SET XACT_ABORT`, `DELETE` then re-`INSERT`
  per reference version. Re-execution verified: `ref.coa` 299 → 299, `ref.pl_bs_mapping` 1,152 → 1,152.
- **Asserted**: row counts checked in SQL with `THROW 50202` on mismatch; missing version rows
  `THROW 50201`. The generator itself aborts before writing if a source count or key uniqueness fails.
- **Verbatim literals**: 84 occurrences of the source typos (`Sales Promotlon`, `lnterest`,
  `Manfacturing `) preserved; only the SQL quote character is escaped.
- **Auditable**: `ctl.reference_load` records dataset, expected vs actual rows, source file, source
  SHA-256 and verdict for every load.

---

## 7. Evidence

| Check | Result |
|---|---|
| Full offline suite | **839 passed, 7 skipped, 1 xfailed, 0 failed** in 99.5 s (was 815) |
| Phase 2 offline tests | **24 passed** in 109 s |
| Tolerance + idempotency gate | **23 checks, 0 failed** |
| Row counts | 299 / 299 / 553 / 300 / 7 / 15 / 15 — all equal to expectation |
| Literal preservation in SQL Server | `'lnterest'` 9 GLs (8 chars), `'Sales Promotlon'` 16 GLs (15 chars) |
| Generator determinism | byte-identical across two runs |
| Migration journal | V0001…V0011 + R__01…R__10, all journalled by hash |

Evidence directories: `test-output/evidence/phase2_reference/20261025T181157/` (gate),
`…/20261025T180710_schema_repoint/` (schema move exports),
`test-output/evidence/migrations/20261025T123722_Apply/`.

### 7.1 Guardrails that caught real defects

The suite rejected four genuine problems in the first implementation. All were fixed at root cause:

| Guardrail | Defect | Fix |
|---|---|---|
| no tables in `mis` schema | tables created in `mis.*` | moved to `ref.*` / `ctl.*` |
| no forbidden SQL statements | GL short text `N'Defered Govt Grant'` matched `\bGRANT\b` | scan now strips string literals first — a quoted literal cannot be a statement, so the control's intent is unchanged |
| tests may not import `subprocess` | determinism test shelled out | replaced with a stronger in-process check that the committed loader matches the sources |
| recorded journal must match migrations | V0011 invalidated a WF-0 evidence pin | assertion scoped to the covered set; extras must be strictly newer, so editing or deleting a covered migration still fails |

---

## 8. Phase 2 exit criteria

| Criterion | Status |
|---|---|
| V0011 applied and journalled | **PASS** |
| Loader runs repeatedly without duplicate or destructive effect | **PASS** (counts unchanged) |
| COA / PL-BS / section / function data verified against sources | **PASS** for counts, literals, structure |
| Row counts, uniqueness, literal preservation, missing/conflicting keys | **PASS** — conflicts found, recorded, escalated |
| INR 100 tolerance central + boundary tests | **PASS** (23/23) |
| 8-tab deliverable + audit workbook scope documented from the workbook | **PASS** (§3) |
| Plant model traced; contradictions documented | **PASS** (§4) |
| Offline tests pass before any n8n workflow | **PASS** — 839 green; **no n8n workflow created** |
| Evidence recorded; Inventory untouched; nothing committed | **PASS** |

**Verdict: Phase 2 technically complete. Business acceptance of `ref.pl_bs_mapping` and
`ref.function_unit` is WITHHELD** pending OQ-P2-01 and OQ-P2-02. Both are owner/Finance decisions
about which classification governs; neither can be resolved by inspection, and guessing would silently
change every downstream report line.

---

## 9. What Phase 3 (WF-1) needs

WF-1 (intake + validation + reconciliation) is **not blocked** by OQ-P2-01/02: it validates the RAW TB
and reconciles `SUM(N:AB)` against `K` per GL, using only the bifurcation rule and the tolerance —
both settled. The authoritative formulas are pinned by test:

```
RAW TB  B6  = IF(D6<2999999,"BS","PL")      -- strict <, so GL 2999999 is PL
        K6  = +G6+H6-I6
        M6  = J6-K6
        AC6 = IF(B6="BS",0,SUM(N6:AB6)-K6)   -- in RUPEES, so INR 100 applies directly
        AC1 = SUBTOTAL(9,AC6:AC391)
```

`AC` is in rupees, not lakhs, so the approved tolerance applies without conversion at this stage.

**Still required before WF-1 business validation:** a real SAP export staged in
`C:\Medreich-MIS-Dev\Input\` (currently holds only `README.md`).
