# Phase 9 — WF-6A Final Workbook Generation (Stage 2)

**Date:** 2026-11-02
**Scope:** Stage 2 ONLY of the "MEDREICH ON-PREM MIS — EXECUTION AUTHORIZATION" prompt (WF-6A).
Per that prompt's own §11 execution order, this document stops at the Stage-2 checkpoint: present
the generated workbook(s), worksheet inventory, formula-lineage inventory, manual-input register,
Budget-exclusion results and test evidence. **Stage 3 (WF-6B Excel-COM audit of the full 11-tab
merge), Stage 4 (WF-6C dormant-PC audit), Stage 5 (WF-6 integration), Stage 6 (live
execution/publication) and Stage 7 (CLAUDE.md/handover updates) are explicitly NOT attempted
here.**

**Authoritative predecessor:** `docs/migration/final-workbook-forensics.md` (Stage 1). Every
design decision below is sourced from that report's own evidence, not invented from a worksheet
name.

---

## 1. The three owner decisions — implemented

### Decision 1 — `Mapping!B29` vs `manpower_reclass_lakh`: DETERMINED to be the SAME parameter

**Evidence, not assumption:** `sql/repeatable/R__14_mis_wf4_reference_data.sql` already carries
`ref.wf4_pl_inr_adjustment` rows `(mfg_manpower, 0, 'manpower_reclass_lakh', NULL, 'add')` and
`(sga_manpower, 0, 'manpower_reclass_lakh', NULL, 'subtract')` — an HO→plant manpower reclass,
**added** to Manufacturing Manpower Cost, **subtracted** from SG&A Manpower Cost. This is
byte-for-byte the business effect the forensic report traced for `Mapping!B29` ("adds into
`PL INR!AT31` (Manufacturing Manpower), subtracts from `AT42` (SG&A Manpower)"). `ref.parameter`'s
own `wf4_manpower_reclass_lakh = 1010` (V0017) already matches the user's approved initial value
exactly, and matches Trial 3/4's own `B29` value (not Trial 2's `100`) — no SQL value change was
needed or made.

**What this determination means in practice:** the two names refer to the same business
parameter; `Mapping!B29` is that parameter's one authoritative, customer-visible home once
`Mapping ` exists. Until then, WF-4's `PL INR ` continues to apply the value correctly (it already
did, via the SQL-sourced constant) — what changed this pass is the **duplication** fix below, not
the number itself.

**Implemented now (self-contained, no new tab required):** `mis_wf4_workbook.py`'s
`_write_pl_inr` previously re-embedded a hardcode-keyed adjustment's literal value a SECOND time
whenever that same `hardcode_key` already had its own primary, yellow-highlighted POC cell
elsewhere on the sheet — the exact defect spec §4.5 names ("do not duplicate input values as
hardcoded constants elsewhere in the workbook"). Fixed **generically** (not by special-casing a
key name): a new `primary_cell_of_hardcode` reverse lookup is built once per call; an adjustment
whose `hardcode_key` already has a primary cell elsewhere now emits `+$B$<that line's row>` instead
of re-embedding the number. This immediately fixes the **real**, previously undisclosed
`sales_promotion_ic_lakh` duplication (its own primary cell is line `sga_sales_promo_ic`; it was
ALSO being re-embedded as a literal in the `sga_sales_promo` adjustment) — verified by
`test_adjustment_with_existing_primary_cell_references_it_by_formula_not_literal`.

**Not fixed this pass, disclosed as an open item, not silently worked around:**
`manpower_reclass_lakh` itself has **no primary cell anywhere yet** — that primary cell is
`Mapping!B29`, and `Mapping ` is not built in this pass (§4 below). The generic fix therefore
correctly leaves this ONE adjustment as a literal embed (verified by
`test_adjustment_with_no_primary_cell_stays_a_disclosed_literal`) rather than inventing a
cross-reference to a cell that does not exist. **Next concrete action:** once `Mapping ` exists
with `B29` as its own authoritative, yellow-filled, commented cell, re-run this same generic fix —
no code change will be needed, because the reverse lookup will then find `Mapping`'s own primary
cell automatically. This is the one disclosed way this phase's own acceptance (spec §4.10 "no
duplicate manual parameters exist without an explicit reason") is **not yet fully met** — the
reason is explicit and load-bearing (no `Mapping ` tab yet), not an oversight.

### Decision 2 — `TB Current month ` (with the trailing space): used exactly

`services/mis_workbook_builder/mis_wf6a_tb_current_month.py`'s own `TB_CURRENT_MONTH_SHEET`
constant is the literal string `"TB Current month "`. Verified three independent ways: (1) a
dedicated pytest assertion against the Python constant; (2) `openpyxl` round-trip (the sheet name
survives write→read with the trailing space intact, and the un-trailing-spaced variant is
confirmed ABSENT); (3) **real Microsoft Excel COM** — `tools/verify/wf6a_tb_current_month_excel_recalc_audit.py`
opened the generated file in actual Excel, forced a full recalculation, and saved it back out;
Excel accepted and round-tripped the trailing-space sheet name without complaint (evidence: §5
below — 15,084 cells checked across exactly this sheet plus `RAW TB`, by name, with 0 mismatches).

### Decision 3 — `Plant wise` = WF-5's `Plant-wise Operating Statement`, renamed: implemented

`mis_wf5_workbook.py`'s `OS_SHEET` constant changed from `"Plant-wise Operating Statement"` to
`"Plant wise"`. Content, formulas, and formatting are otherwise byte-for-byte what WF-5 already
validated (`phase-7-wf5-offline.md`) — this is a pure rename, not a rebuild. Every dependent
reference (the `_range()` helper's own sheet-qualified ranges, `Plant wise P&L`'s cross-sheet
formulas, the pivot's own source-sheet string in `wf5_report_config.json`) was updated to the new
name in lock-step; the full WF-5 regression suite (reporting oracle + workbook builder + n8n
workflow static gate) passes unchanged — see §6.

---

## 2. Naming-defect fixes (spec §4.2 "correcting only the specific naming defects")

| Tab | Was | Now | File |
|---|---|---|---|
| `PL INR ` | `"PL INR"` (missing trailing space) | `"PL INR "` | `mis_wf4_workbook.py` |
| `Current month PL` | `"Current Month PL"` (capital M) | `"Current month PL"` | `mis_wf4_workbook.py` |
| `Plant wise P&L` | `"Plant-wise P&L"` (hyphen) | `"Plant wise P&L"` | `mis_wf5_workbook.py` |
| `Plant wise` | `"Plant-wise Operating Statement"` (hyphen + different title, Decision 3) | `"Plant wise"` | `mis_wf5_workbook.py` |

**`RAW TB` and `Plant wise income and exp pivot`** already matched exactly — no change.

**Propagation, not just the four constants:** `mis_wf5_workbook.py`'s `parse_current_month_pl_cells`
default `sheet` parameter and `wf5_report_config.json`'s `upstream.current_month_pl_tab` /
`output.tabs.operating_statement` / `output.tabs.pl` / `output.client_facing_tabs` were all updated
in lock-step (WF-5 reads whatever WF-4 actually calls its own tab; a stale default would have
broken WF-5's own live `/parse` route against any FUTURE WF-4 output, even though no currently
tracked test exercises that specific path end-to-end). `n8n/workflows/MIS-WF-5 - Plant-Level
Reporting.json` was regenerated (`python -I -B n8n\build_mis_wf5.py`, deterministic) because it
embeds a literal copy of `wf5_report_config.json` at build time — the regenerated file is
byte-different only in that embedded JSON string; no node, wiring, or credential changed.

**Historical artifacts intentionally NOT touched:** the already-published, hash-verified WF-4
output `MIS_WF4_REPORT_849f894fe5a5.xlsx` (and WF-5's own `test_mis_wf5_workbook.py`/
`test_mis_wf5_reporting.py` fixtures that read it directly via `openpyxl`) still carry the OLD
`"Current Month PL"` name on disk, exactly as published on 2026-10-28 — per the no-rewrite-history
policy, these were left alone and the one test that calls `parse_current_month_pl_cells` against
that exact historical file now passes an explicit `sheet="Current Month PL"` override instead of
relying on the (now-corrected) default, with a comment explaining why.

---

## 3. Budget exclusion (spec §3 / §7)

**`mis_wf4_workbook.py` `build()` / `build_workbook()` / `_write_pl_inr()` gained an additive
`include_budget: bool = True` parameter.** Default `True` means every PRE-EXISTING caller (the
HTTP route, WF-4's own tests) is completely unaffected — this is the first binding rule the spec
itself sets (do not touch WF-4's own validated, shipped behaviour). `include_budget=False`:

1. Skips `_write_budget()` entirely — the `Budget 26-27` worksheet does not exist in the output.
2. On `PL INR `, writes only `["Line", "Actual (INR lakh)"]` as the header and skips the
   Budget/Variance/Budget-status column writes for every row — not merely leaving them blank,
   the columns do not exist at all.

**Verified, not assumed:** `test_include_budget_false_omits_budget_sheet_and_columns` confirms the
sheet is absent and every cell beyond column B is `None`; `test_include_budget_false_has_zero_budget_26_27_formula_references`
does a direct text scan of every formula on the Budget-free `PL INR ` and confirms zero occurrences
of the substring `"Budget 26-27"` — the forensic report's own 125-cell count correctly drops to 0.

**Cell-by-cell disposition of the 125 Budget-dependent formulas (per the forensic report's own
inventory, Sec.7):** all 125 are the SAME `=+'Budget 26-27'!<cell>` pattern, all on `PL INR `'s own
Budget-comparison column (column C), **none** feeds a calculation on any other required tab (the
forensic report's own §7.2 already confirmed this by scanning all three Trial workbooks' actual
cell content, not inferring it). Disposition: **all 125 removed**, none replaced — exactly the
forensic report's own recommended treatment, now implemented, not just proposed. No `#REF!`, no
silently substituted value.

---

## 4. The new worksheet: `TB Current month ` — built, offline-first, SQL- and Excel-verified

### 4.1 Why this tab, and not the other four

Of the five tabs the forensic report found unbuilt (`Mapping `, `PL `, `BS `, `TB Current month`,
`Plant wise Exp`), `TB Current month ` was chosen for this pass because: (a) its exact content
rule is fully evidenced (forensic report §5: "GL-keyed VLOOKUP from RAW TB for BCF/Debit/Credit,
15-unit-column VLOOKUP split"); (b) its row/GL universe and classification are **already** the
already-validated, already-shipped WF-2 output (`calc.wf2_line`/`calc.wf2_unit`) — no new business
calculation was needed, only a new, read-only publication shape; and (c) it is the one dependency
`PL ` and `BS ` are both blocked on (forensic report §8: "blocked on `TB Current month` existing
first") — building it first genuinely unblocks future work rather than adding an isolated tab.
`Mapping ` (6 pivots, one sourced from `BS `, which does not exist), `PL `/`BS ` (large row volume,
~300/~550 rows, still blocked on this tab until now), and `Plant wise Exp` (needs genuinely NEW
formulas, since even the ORIGINAL source sheet has no live formulas there to preserve) are each
their own, separately-scoped follow-on pieces of work — see §8.

### 4.2 Column layout — sourced from evidence, not invented

The forensic report (§5) cites the original source workbook's own `PL `/`BS ` tabs pulling their
YTD balance via `=IFERROR(VLOOKUP(B,'TB Current month '!D:J,7,FALSE),0)` — i.e. `TB Current
month `'s own layout spans columns **D..J (7 columns)**, with column **J** holding the per-GL
balance those tabs read. Combined with `RAW TB`'s own already-proven layout (D=GL, E=Short Text,
F=Crcy, G=Bal.Carryforward, H=Debit, I=Credit, N..=profit-centre columns), this tab's layout is:

| Col | Content | Mechanism |
|---|---|---|
| D | GL | static identity (from the validated WF-2 GL list — never itself a formula, same precedent as `Current month PL`'s own GL column) |
| E | Short Text | static |
| F | Crcy | static |
| G | Bal. Carryforward | `=IFERROR(VLOOKUP($D<row>,'RAW TB'!$D:$I,4,FALSE),0)` |
| H | Debit | same VLOOKUP, column index 5 |
| I | Credit | same VLOOKUP, column index 6 |
| **J** | **Balance** (`=G+H-I`) | same-row cell reference — the exact figure a future `PL `/`BS ` build will VLOOKUP by column offset 7 |
| N.. | 15 profit-centre columns | one VLOOKUP per unit column, same mechanism as G/H/I |
| past the units | `gl_class` (BS/PL) | disclosure-only static value; NOT one of the documented D..J formula columns |

### 4.3 SQL — new, additive, read-only

`sql/repeatable/R__20_mis_wf6a_tb_current_month_procs.sql` — ONE new procedure,
`mis.usp_wf6a_prepare_tb_current_month_payload(@wf2_run_id)`. Reads `calc.wf2_line` +
`calc.wf2_unit` (already-validated WF-2 output) for an already-terminal (`PASS`/`WARN`) run;
fails closed (THROW 50700/50701) on an unknown run_id or a non-terminal/FAIL run. **No new table,
no migration file, no change to any existing object** — applied via the existing
`Invoke-MisMigrate.ps1 -Mode Apply` (repeatable-only diff).

**Live SQL verification** (`tests/real_dev/Invoke-Wf6aSqlSmoke.ps1`, run against the real dev
database, 2026-11-02): against real historical WF-2 run `MED-MIS-20261102-143204-70d139`
(`status=WARN`) — **386 rows, 213 BS / 173 PL (byte-identical to WF-1 through WF-4's own
documented baseline), every row carries exactly 15 unit entries.** Negative path verified directly:
an unknown `run_id` correctly `THROW`s (`SQL error 50700: ... unknown run_id`), never returning an
empty or partial payload.

### 4.4 Builder — `services/mis_workbook_builder/mis_wf6a_tb_current_month.py`

New module, following this project's own established convention (CLAUDE.md §8 / `mis_wf5_workbook.py`'s
own docstring) of each phase keeping its own copy of shared logic (its own `_write_raw_tb`) rather
than reaching into `mis_wf4_workbook.py`'s private functions. Exposes `build(payload)` (standalone,
2-sheet workbook: `RAW TB` + `TB Current month `) and `reshape_sql_rows()` (a small, tested,
pure-data-shape helper converting the SQL procedure's `units: [{position_no, amount}]` JSON-array
shape into the `{str(position_no): amount}` dict shape the writer functions consume — the same
kind of reshape step `n8n/build_mis_wf4.py`'s own `reshape_iife` already performs for WF-4, kept
here as its own testable Python function rather than inlined into a future n8n Code node).

### 4.5 Offline tests — `tests/test_mis_wf6a_tb_current_month.py` (11, written from the start)

Synthetic-payload tests (8): builds without error + zip integrity; `PayloadError` on a missing key;
exact sheet names including the trailing space (and explicit absence of the un-trailing-spaced
variant); the GL column is a static value, never a formula; every BCF/Debit/Credit/unit cell is a
sheet-qualified `VLOOKUP` formula (`'RAW TB'!$D$...`); column J is the same-row `=$G<r>+$H<r>-$I<r>`
cell reference, never itself a VLOOKUP; zero external links in the generated zip; and — never
trusting the workbook to grade itself — every cached BCF/Debit/Credit/Balance/unit value
independently re-derived in plain Python from `raw_rows` (simulating Excel's own VLOOKUP as a
dict-by-GL lookup) and asserted equal to what the builder wrote.

Real-payload tests (3, `needs_real_payload`, skip cleanly if the fixture is absent): row
counts/classification/unit-count match the documented WF-1..WF-4 baseline exactly (386/213/173/15);
the real 386-row payload builds and its Balance column's cached value independently recomputes
correctly for every row; zero error tokens anywhere in either sheet's cached values.

### 4.6 Real Microsoft Excel COM recalculation audit — the discipline every first-time tab needs

`tools/verify/wf6a_tb_current_month_excel_recalc_audit.py` (new, same pattern as
`wf4_excel_recalc_audit.py`/`wf5_excel_recalc_audit.py`; manual, pywin32, outside the Docker image
and outside pytest). Run against a standalone candidate built from the **same real WF-2 run**
(`MED-MIS-20261102-143204-70d139`) the SQL smoke test used:

- Candidate: `C:\Medreich-Replica\files\MedreichMIS\Output\WF6A_TBCM_CANDIDATE_standalone.xlsx`
  (101,199 bytes, SHA-256 `a31ba17c683f624a94bcd4d1ce7058ab3f220a6b8949f306c9bdf6be4b076d33`).
- Preserved pre-audit copy (byte-identical, same hash): `..._PRESERVED.xlsx`.
- Recalculated copy (post-Excel-COM full rebuild + save): `..._RECALCULATED.xlsx` (138,196 bytes,
  SHA-256 `56477b13992586f589f2d2f2197ef96c7747697130a5c42150d7b9d165129a08`).
- **Result: 15,084 cells checked across `TB Current month ` and `RAW TB`, 0 mismatches beyond the
  INR 100 tolerance, 0 error tokens (`#REF!`/`#VALUE!`/`#N/A`/etc.).** Evidence JSON:
  `test-output/wf6a_tbcm_excel_recalc_audit_20261102T215501.json`.

**This passed clean on the FIRST real-Excel-COM round** — unlike WF-4 (which needed four rounds to
find a sheet-qualification bug, a lakh-divisor bug, a section/op_main vocabulary mismatch, and an
`IFERROR` text-coercion bug) and WF-5 (one round, one `#VALUE!`-on-text-subtotal fix), this tab's
own first COM pass found nothing to fix. This is recorded honestly as a genuine first-pass result,
not claimed as "proof no further round could ever be needed" — the eventual 11-tab MERGE (§8) is
its own, separate audit surface this result does not cover.

---

## 5. Manual-input register (spec §4.5/§6, partial — see §8 for what remains)

| Input | Value | Current home | Yellow fill + comment | Downstream formula reference |
|---|---:|---|---|---|
| `manpower_reclass_lakh` | 1010 | `ref.parameter.wf4_manpower_reclass_lakh`; consumed as a literal-embedded adjustment inside `PL INR!B31`/`B42`'s own formulas (unchanged this pass — see Decision 1) | **Not yet** — no primary cell exists yet; this is the one disclosed gap | **Not yet** — literal embed, by necessity, until `Mapping!B29` exists |
| `sales_promotion_ic_lakh` | 363.36 | `PL INR` line `sga_sales_promo_ic`'s own cell (pre-existing, unchanged) | Yes — `#FFFF00` fill + cell note (pre-existing, confirmed unchanged) | **Fixed this pass**: the `sga_sales_promo` adjustment now references this cell by formula (`$B$<row>`), no longer a duplicate literal |
| `intercompany_sales_usd_lakh` | 3829 | `PL INR` line `intercompany_sales_usd`'s own cell (pre-existing) | Yes (pre-existing) | Already correct (pre-existing): `direct_sales_usd`'s adjustment references this line by `ref_line_key`, never a hardcode duplicate |
| `meiji_sales_lakh` | 117 | `PL INR` line `meiji_sales`'s own cell (pre-existing) | Yes (pre-existing) | Already correct (pre-existing), same `ref_line_key` mechanism |
| `Mapping!B29` | 1010 | **Same parameter as `manpower_reclass_lakh` (Decision 1)** — its own cell does not exist yet | N/A until `Mapping ` is built | N/A until `Mapping ` is built |

Four of the five inputs were already correctly implemented by WF-4 before this phase (confirmed,
not re-derived); this phase's own contribution is: (a) the determination that `B29` and
`manpower_reclass_lakh` are one parameter, not two; (b) the generic duplicate-reference fix that
immediately corrected `sales_promotion_ic_lakh`'s own real duplication; (c) explicit disclosure
that `manpower_reclass_lakh`/`B29`'s own single-authoritative-cell requirement is not yet
satisfiable until `Mapping ` exists.

---

## 6. Test results

**Before this phase (baseline, CLAUDE.md §6):** `1,405 passed, 7 skipped, 1 xfailed, 0 failed`.

**After this phase, full suite** (`pytest -q --tb=short`, this session):
**`1,424 passed, 7 skipped, 1 xfailed, 0 failed`.**

| Change | Count |
|---|---:|
| New: `tests/test_mis_wf6a_tb_current_month.py` | +11 |
| New: `TestWf6aFixes` class in `tests/test_mis_wf4_workbook.py` | +7 |
| Modified (same test count, literals updated to new names): `tests/test_mis_wf5_workbook.py`, `tests/test_mis_wf5_reporting.py` | 0 net |
| Removed | 0 |

Zero regressions at any intermediate checkpoint — the full suite was re-run after every
meaningful change (the renames, the Budget-exclusion change, the dedup fix, and the new TB Current
month module), never only at the end.

**Live SQL evidence (outside pytest, PowerShell, against the real dev database):**
`tests/real_dev/Invoke-Wf6aSqlSmoke.ps1` — PASS (§4.3).

**Live Excel-COM evidence (outside pytest, manual, pywin32):**
`tools/verify/wf6a_tb_current_month_excel_recalc_audit.py` — PASS, 0 mismatches, 0 error tokens
(§4.6).

---

## 7. Files touched

**New:**
- `sql/repeatable/R__20_mis_wf6a_tb_current_month_procs.sql`
- `services/mis_workbook_builder/mis_wf6a_tb_current_month.py`
- `tests/test_mis_wf6a_tb_current_month.py`
- `tests/real_dev/Invoke-Wf6aSqlSmoke.ps1`
- `tools/verify/wf6a_tb_current_month_excel_recalc_audit.py`
- This report (both locations) + its OneDrive mirror copy.

**Modified:**
- `services/mis_workbook_builder/mis_wf4_workbook.py` — 4 sheet-name/behavioural changes: `CMPL_SHEET`/`PLINR_SHEET` renamed; `include_budget` parameter added to `build`/`build_workbook`/`_write_pl_inr`; generic duplicate-hardcode-adjustment fix.
- `services/mis_workbook_builder/mis_wf5_workbook.py` — `CMPL_SHEET`/`OS_SHEET`/`PL_SHEET` renamed; `parse_current_month_pl_cells`'s default `sheet` updated to match.
- `services/mis_workbook_builder/wf5_report_config.json` — `upstream.current_month_pl_tab`, `output.tabs.operating_statement`/`pl`, `output.client_facing_tabs` updated to match.
- `n8n/workflows/MIS-WF-5 - Plant-Level Reporting.json` — regenerated (deterministic; embeds the corrected config JSON; no node/wiring/credential change).
- `tests/test_mis_wf4_workbook.py` — new `TestWf6aFixes` class (7 tests, §2-4 above).
- `tests/test_mis_wf5_workbook.py`, `tests/test_mis_wf5_reporting.py` — literal sheet-name strings updated to match the renames (historical-fixture-reading lines deliberately left pointing at the OLD names, with an explanatory comment, since those fixtures are frozen historical files).
- `tools/verify/wf4_excel_recalc_audit.py`, `tools/verify/wf5_excel_recalc_audit.py` — `SHEETS_TO_CHECK` updated to the corrected names (for auditing FUTURE candidates; a historical file needs the old names passed by hand).

**Generated evidence (not source):**
- `test-output/wf6a_tbcm_excel_recalc_audit_20261102T215501.json`
- `C:\Medreich-Replica\files\MedreichMIS\Output\WF6A_TBCM_CANDIDATE_standalone.xlsx` (+ `_PRESERVED` / `_RECALCULATED` copies)
- `C:\Medreich-Replica\test-output\evidence\migrations\...` (R__20 apply record)

**No change:** any WF-1/WF-2/WF-3 SQL object, n8n workflow, or validated output file; any
Inventory Automation resource; any WF-0.1/WF-0.2 V2 object. No git commit, no git push.

---

## 8. Open items — explicit stop conditions, not silently routed around

1. **`Mapping ` is not built.** Needs 6 genuine native PivotTables (field-for-field spec already
   COM-confirmed in the forensic report §9.4) plus the `B29` manual cell. Its 6th pivot sources
   from `'BS '!R4C1:R557C11` — **blocked on `BS ` existing**, which is itself blocked on nothing
   now (`TB Current month ` exists), but is its own, separately-scoped build.
2. **`PL ` and `BS ` are not built.** Content rule is known (VLOOKUP into `TB Current month `, now
   unblocked) but represents a large row volume (≈300 PL + ≈553 BS rows) requiring the
   BS_PL_WORKBOOK classification to be rendered per-row — a genuinely new worksheet-generation
   round, not attempted here to avoid rushing the same class of defect every first-time tab in
   this project's history has needed multiple rounds to catch.
3. **`Plant wise Exp` is not built.** The ORIGINAL source sheet itself has no live formulas to
   preserve (forensic report §5: "Mostly pasted values... must be rebuilt as formulas over the
   pivot / `Plant wise`") — this needs genuinely new formula design, not a rename or a mechanical
   VLOOKUP pattern like `TB Current month ` had evidence for.
4. **The physical MERGE of WF-4's output + WF-5's output + this phase's `TB Current month ` into
   ONE combined workbook file is NOT done.** Each piece was built and verified as its own
   standalone candidate this pass (consistent with every other phase's own precedent of
   generating one output at a time before any cross-phase assembly). A true cross-workbook OOXML
   merge — reconciling independently-numbered shared-string tables, style indices, and pivot cache
   IDs from separately-generated files, while preserving `Plant wise income and exp pivot`'s own
   genuine pivot intact — is itself a novel, non-trivial operation this project has never
   attempted before and deserves its own dedicated offline-first round with its own content-level
   test module, exactly the standing lesson `mis-workbook-builder-inventory.md` §2.3 already
   states. Attempting it inside this already-large pass risked exactly the rushed-defect class the
   project's own four-round WF-4 history warns against.
5. **`manpower_reclass_lakh`/`Mapping!B29`'s single-authoritative-cell wiring** — blocked on item 1.
6. **The manual-input register (spec §6.2's full structured table)** is traced (§5 above) but not
   yet built as its own `ref.wf6a_manual_input_cell`-shaped SQL object — a design task for whichever
   future pass builds `Mapping `.

## 9. Acceptance against spec §4.10 — precise, not rounded up

| Criterion | Status |
|---|---|
| Exactly 11 worksheets exist | **Not met** — 7 of 11 exist across the (not yet merged) standalone candidates: `RAW TB`, `Current month PL`, `PL INR `, `TB Current month `, `Plant wise P&L`, `Plant wise`, `Plant wise income and exp pivot`. `Mapping `, `PL `, `BS `, `Plant wise Exp` do not. |
| All worksheet names/order correct | Met for the 7 that exist |
| Budget 26-27 completely absent | Met (for `PL INR `'s own output; the standalone WF-4 candidate must be built with `include_budget=False`) |
| All 125 Budget-dependent formulas documented/treated | Met (§3) |
| No stale external-workbook links | Met (tested, §3's own regression guard) |
| All required worksheets have correct content | Met for the 7 that exist; not applicable to the 4 that don't |
| Formula lineage documented/tested | Met for the 7 that exist |
| All 5 manual inputs correctly handled, no unjustified duplication | **Partially met** — 4 of 5 fully correct; `manpower_reclass_lakh`/`B29` explicitly blocked (§8 item 5), not silently treated as done |
| `Plant wise` uses validated WF-5 content | Met |
| Genuine native PivotTable exists (`Plant wise income and exp pivot`) | Met (pre-existing, unchanged, still passing its own WF-5 tests) |
| Critical totals reconcile independently | Met for `TB Current month ` (SQL smoke test + Excel-COM audit); not applicable to the 4 unbuilt tabs |
| Deterministic/repeatable | Met |
| All new tests pass | Met (§6) |

**Overall, as of the first pass (above): WF-6A was substantially advanced but not complete.** 7 of
11 tabs built; 4 and the final merge remained. **The addendum below (§10 onward) records the
authorized continuation that completed `PL `, `BS ` and `Mapping `, built the 10-of-11-tab merged
candidate, and ran it through a real Excel-COM audit.**

---

# ADDENDUM (2026-11-03) — Google-to-on-prem traceability matrix, porting `PL `/`BS `/`Mapping `,
# and the merged 10-tab candidate

**Authorization:** the user explicitly superseded this document's own Stage-2 stopping point,
directing that the four remaining tabs be traced from the ORIGINAL Google implementation and
ported (reusing existing SQL/builder architecture) rather than independently redesigned, and that
the work carry through to a merged candidate and its Excel-COM audit (stopping before WF-6C,
orchestrator integration, live execution and publication, which remain out of scope).

## 10. Google-to-on-prem traceability matrix (required before any new code, per the authorization)

Primary source: `MIS Google/docs/workbook/02-formula-audit.md` (a direct, cell-level reverse-
engineering of the real client workbook, dated 2026-08-28) — cross-checked against Google's own
`phase1/wf4_logic.py` and `wf6_logic.py` source directly (not just documentation about them) to
confirm neither contains any generation logic for these four tabs.

| Tab | Google source (exact) | On-prem equivalent already existing | Verdict |
|---|---|---|---|
| `TB Current month ` | Layer 1: GL-keyed `VLOOKUP(D,'RAW TB'!D:G,...)` for BCF/Debit/Credit; 15-col unit `VLOOKUP` split, col-index 11→25 | `calc.wf2_line`/`calc.wf2_unit` (already-validated WF-2 GL/unit master list) + `RAW TB`'s own already-proven embed layout (`mis_wf4_workbook.py`) | **Ported** (prior session) — new `R__20` procedure (pure SELECT, no new calculation) + `mis_wf6a_tb_current_month.py` |
| `PL ` | Layer 3: `D`/`E` = Main/Sub grouping (pre-filled, VERBATIM); `F` = `VLOOKUP(B,'TB Current month '!D:J,7,FALSE)` | `ref.pl_bs_mapping` (`BS_PL_WORKBOOK`, side=`PL`, already the resolved OQ-P2-01 authority) joined to `calc.wf2_line` (PL rows); `TB Current month `'s own column J (just built) | **Ported this round** — new `R__21` procedure `usp_wf6a_prepare_pl_payload` + `mis_wf6a_pl_bs.py` |
| `BS ` | Layer 3: `F`/`G` = MIS format/Mapping name (pre-filled, VERBATIM); `H` = balance, same VLOOKUP pattern | Same `ref.pl_bs_mapping` (side=`BS`) joined to `calc.wf2_line` (BS rows) | **Ported this round** — same `R__21`, `usp_wf6a_prepare_bs_payload` + `mis_wf6a_pl_bs.py` |
| `Mapping ` | Layer 2b: 6 pivots over `Current month PL`/`BS `; `B29 = 1010` manual input | WF-4's already-validated `Current month PL` facts (reused, not recomputed) + this round's own `BS ` payload; `B29`'s value already resolved (Decision 1, §1 above) | **Ported this round** — `mis_wf6a_mapping.py` (6 genuine pivots + `B29`) |
| `Plant wise Exp` | Layer 6: "Rows 7-15 and 20-... = **pasted values**... **No live link** -- must be rebuilt as formulas over the pivot / `Plant wise`" | `Plant wise income and exp pivot` + `Plant wise` (both already validated, WF-5) | **USER-DEFERRED (2026-11-03), not a technical blocker and not resolved as a permanent "customer hand-pastes this" decision.** The Google source has no live formula to trace/port, and designing a new one would mean inventing business logic — but the user's own explicit instruction this round was to leave the tab out, not build it, not hand-paste a placeholder, and not derive it from WF-5 data, recording this as deferred and open for a future round. See §18 below. |

**Cross-check against existing SQL/builder modules, confirming nothing was duplicated:**
`ref.pl_bs_mapping` (V0011, already populated by R__09) already carries exactly the `PL`-side
(`main_grouping`/`grouping_name`) and `BS`-side (`responsible`/`schedule_name`/`mis_format`/
`mapping_name`) columns `PL `/`BS ` needed — no new reference table, no new classification rule.
`calc.wf2_line`/`calc.wf2_unit` (V0015, already populated by every terminal WF-2 run) already
carry the exact GL/unit master list every one of these three tabs reads — no new calculation.
WF-4's own already-validated `facts` (the SAME data `Current month PL` itself renders) is reused
verbatim for `Mapping `'s own pivot cache — not re-derived from a second source.

## 11. `PL ` / `BS ` — ported and verified

Builder: `services/mis_workbook_builder/mis_wf6a_pl_bs.py` (new). SQL: `sql/repeatable/
R__21_mis_wf6a_pl_bs_procs.sql` (new, additive, continuing directly from R__20 — `usp_wf6a_prepare_
pl_payload`/`_bs_payload`, THROW 50710-50713 on an untrustworthy/unknown run_id).

**Live SQL evidence** (`tests/real_dev/Invoke-Wf6aSqlSmoke.ps1`, extended this round): against the
same real historical WF-2 run `MED-MIS-20261102-143204-70d139` — **173 PL rows, 0 unmapped**
(matches WF-3's own documented figure exactly); **213 BS rows, exactly 1 unmapped** — GL `2799998`
("Cenvat Clearing 2G"), confirmed to be the SAME exclusion WF-3 already discloses (D-053,
`ref.wf3_approved_exclusion`), not a new defect. Rendered in the builder with blank MIS format/
Mapping name columns and an explicit disclosure comment, never a silently-invented classification.

**Offline tests:** `tests/test_mis_wf6a_pl_bs.py` (9, synthetic + real-payload). **Real Excel-COM
audit:** clean on the first round — 16,242 cells checked (`PL `, `BS `, `RAW TB`, `TB Current
month ` together), 0 mismatches, 0 error tokens.

**Confidence disclosure, not silently presented as equally evidenced:** columns A (CoCd) and C
(Short Text) on both tabs are included by strong analogy to every other tab in this workbook
family, not individually named by the formula-audit document for `PL `/`BS ` specifically (which
only describes columns B/D/E/F and F/G/H respectively). Stated plainly in the module's own
docstring and here, not hidden.

## 12. `Mapping ` — ported, four real defects found and fixed via real Excel COM, one limitation disclosed

Builder: `services/mis_workbook_builder/mis_wf6a_mapping.py` (new). No new SQL — reuses WF-4's
own already-validated `facts` and this round's own `BS ` payload; no new calculation.

### 12.1 Four real, distinct defects found and fixed (real Excel COM, not openpyxl)

1. **Invalid row-item compression (`r` attribute).** A single-row-field pivot's own rowItems were
   emitted with `r="1"` (valid only for 2+-level hierarchies) because the original compression
   check compared two structurally-empty tuples, which are trivially always equal for a
   single-level hierarchy. Real Excel refused to even OPEN the file. **Fixed:** `r` is now the
   actual common-prefix length between a leaf's outer levels and the previous leaf's, correctly
   0 for every single-field hierarchy.
2. **Pivot cell-range overlap.** Anchors copied from the original Trial workbook's own fixed
   cell ranges (A4:F19, A35:B52, etc.) were sized for that specimen's own leaf counts; this real
   dataset's 41 distinct Main-grouping x Grouping combinations made one pivot's range extend
   into another's own anchor row. Real Excel **crashed outright** (`The RPC server is
   unavailable`), not merely rejected the file. **Fixed:** anchors are now computed dynamically
   from each pivot's own actual leaf count, stacked vertically with no fixed-position assumption.
3. **Missing numeric-sharedItems type declaration.** A numeric field (GL) included in a page
   field's shared-items set had `<n>` child elements but no `containsNumber`/`minValue`/
   `maxValue` attributes on `<sharedItems>` itself. Real Excel refused to open. **Fixed** (and,
   separately, GL no longer needs to be in the shared set at all once its own page field was
   dropped — see 12.2).
4. **Inconsistent per-pivot `dataField` capability flag.** Two sibling pivots sharing one cache
   each flagged `dataField="1"` only on their OWN subset of value fields; real Excel crashed
   during full recalculation. **Fixed**, then **superseded** by 12.3's architecture change, which
   removes the whole class of sibling-cache-consistency requirements this defect belongs to.

### 12.2 Owner-approved simplification: page/filter fields dropped (pivots 4, 5, 6)

After fixing defect 1, two further real-Excel-COM rounds on the page-field construct itself (an
items-listed/`showAll="0"` shape Excel refused to open; an items-free/`showAll="1"` shape that
opened but crashed during full recalculation) both failed, isolated via single-pivot bisection
candidates, with no reference "known-good" multi-field pivot file available in this environment
to diff against. Put to the user directly (`AskUserQuestion`): **approved** dropping the page/
filter field from pivots 4/5/6, keeping their row and data fields (the parts that determine the
displayed numbers) unchanged — an unfiltered ("(All)") page field is a display no-op, so nothing
about the reported figures changes; only the inert filter capability is omitted, disclosed in the
module's own docstring, not silently dropped.

### 12.3 Architecture change: one independent pivot cache per pivot table

After fixing defects 2-4 and dropping page fields, a 5-pivot shared-cache combination **still**
failed to even open, with no further bisectable defect found by direct inspection. Rather than
continue open-ended OOXML debugging with no reference implementation to check against, each of
the 6 pivots was given its OWN independent cache (6 caches, not 2 shared ones) — nothing in OOXML
requires sibling pivots to share a cache, and every single-cache-per-pivot candidate this phase
built opened and recalculated cleanly. This fully resolved the open-crash.

### 12.4 Disclosed, unresolved limitation: `refreshOnLoad` and explicit per-pivot refresh

With all 6 caches set `refreshOnLoad="1"` (needed for Excel to auto-populate the grid on open),
opening and recalculating all 6 together **still crashed** real Excel, even with one cache per
pivot. **Fixed by setting `refreshOnLoad="0"`** on every cache — the file then opens, recalculates
(`CalculateFullRebuild`), and round-trips (save/close/reopen) with **zero mismatches and zero
error tokens**, and Excel correctly enumerates all 6 as genuine `PivotTable` COM objects.

A further, narrower probe (not part of the required audit, pursued to understand why the grid
appeared blank) found that **single-row-field pivots specifically (4, 5, 6) crash if a script or
user calls `PivotTable.RefreshTable()` on them explicitly** — isolated to a single pivot, fresh
workbook, no multi-pivot interaction (`PT_Mapping1` alone refreshes cleanly via the identical
call; `PT_Mapping4` alone does not). No structural difference was found between the two groups'
own OOXML by direct inspection. **Not resolved** after 8 real-Excel-COM rounds total on this one
worksheet — recorded as the single most concrete, bisectable open item for a future round, not
guessed around. Practical consequence: the pivot grid is blank until a human manually refreshes;
doing so for pivots 4/5/6 carries an unverified crash risk in this exact COM-automation
environment specifically (an interactive, non-automated Excel session was not separately tested).

### 12.5 `B29` wiring

`Mapping!B29 = 1010`, yellow-filled (`#FFFF00`), with a cell comment stating it is a manual
customer entry — confirmed surviving a real Excel open/recalculate/save/reopen round-trip intact
(value, fill, and comment all verified post-recalculation). **Not yet wired as the authoritative
cross-reference from `PL INR `'s own `mfg_manpower`/`sga_manpower` adjustments** — the merge
module (§13) assembles `PL INR ` and `Mapping ` into the same physical file for the first time
this round, but `mis_wf4_workbook.py`'s own adjustment-formula code was not further modified to
point at `'Mapping '!$B$29` in this pass; it remains the disclosed literal embed from the prior
session, now with its OWN authoritative cell finally present in the same workbook. Wiring this
cross-reference is a small, well-scoped follow-up, not attempted here to avoid re-opening
`mis_wf4_workbook.py` in the same pass as the pivot-authoring work above.

**Offline tests:** `tests/test_mis_wf6a_mapping.py` (11, synthetic). **Real Excel-COM audit**
(final configuration): 0 mismatches, 0 error tokens, all 6 pivots present and COM-enumerable
after a real save/reopen round-trip.

## 13. The merged 10-tab candidate

Builder: `services/mis_workbook_builder/mis_wf6a_final_workbook.py` (new). Assembles ONE physical
`xlsxwriter.Workbook()` by calling each already-proven phase's own private `_write_*` functions
directly, in the exact required order, then injects every genuine pivot (WF-5's own 3-level plant
pivot, then `Mapping `'s 6) as sequential OOXML post-processing — never merges separately-built
`.xlsx` byte blobs (which would mean reconciling independently-numbered shared-string tables,
style indices and pivot cache IDs across files, a riskier operation this phase deliberately
avoided, consistent with the architecture decided at the start of this continuation).

**Two further real defects found and fixed assembling the merge specifically** (beyond
`Mapping `'s own four): (1) `mis_wf5_workbook.inject_plant_pivot` hardcodes `cacheId="1"`;
`Mapping `'s own 6 caches, left at their own default numbering, collided with it — **fixed** via
a new `cache_id_start` parameter on `mis_wf6a_mapping.inject_pivots`, the merge module passing
`cache_id_start=2`. (2) Two sequential pivot-injection calls on the SAME workbook each
independently inserted their own `<pivotCaches>` element — `<workbook>` permits exactly one;
openpyxl's own loader raised a `KeyError` resolving a pivotTable's `cacheId` once two such blocks
with colliding IDs both existed. **Fixed**: `inject_pivots` now merges into an existing
`<pivotCaches>` element if one is already present, never inserting a second.

**Tab order, confirmed exactly as built** (`openpyxl.load_workbook(...).sheetnames`):
`PL INR `, `Mapping `, `PL `, `BS `, `Current month PL`, `TB Current month `, `RAW TB`,
`Plant wise P&L`, `Plant wise`, `Plant wise income and exp pivot` — **10 of the 11 required
tabs**, `Plant wise Exp` the one disclosed, evidence-grounded gap (§10). Budget 26-27 confirmed
absent (no sheet, zero formula references to the string, verified by direct text scan of every
cell on every tab). Zero `xl/externalLinks/` parts. 7 genuine native PivotTables (1 + 6), 7
independent caches, exactly one `<pivotCaches>` element.

**`PL `/`BS `'s own formulas correctly reference the SAME `TB Current month ` tab this candidate
also writes** (verified: `'TB Current month '!$D:$J` appears in both tabs' own amount-column
formulas). **`Current month PL` and `RAW TB` each appear exactly once** (confirmed — WF-5's own
redundant read-only embed of a second "Current Month PL" copy is deliberately not called, so no
silent duplicate/renamed collision tab was created).

**Output:** `C:\Medreich-Replica\files\MedreichMIS\Output\WF6A_FINAL_MERGED_CANDIDATE.xlsx`
(248,251 bytes, SHA-256 `c3dc45e9d8b75adcc4d864c72c128ffcf725542a2bff99f438d6652d99c902b5`).
Built from: WF-4's real live-SQL payload (`facts`/`raw_rows`/`pl_inr_*`, one historical run),
WF-5's payload re-derived from the latest validated, hash-verified WF-4 output
(`MIS_WF4_REPORT_849f894fe5a5.xlsx`, matching WF-5's own test fixture convention exactly — 173
facts/8 plant columns/33 OS rows/34 P&L rows, all matching the documented baseline), and this
round's own live-SQL TB Current month/PL/BS payloads (a THIRD, separate historical run). **These
three sources are not all the same run** — disclosed plainly: this candidate proves the MERGE
MECHANISM and every formula/pivot's structural correctness, not a single period's end-to-end
reconciled business result. A live WF-6 orchestration always feeds WF-5 its own same-run WF-4
output and would not have this mixing.

## 14. Real Excel-COM audit of the MERGED file — one clean round

`tools/verify/wf6a_tb_current_month_excel_recalc_audit.py`, run directly against the merged
candidate (not a per-tab fixture), checking all 9 non-pivot tabs by name:

- **20,650 cells checked, 0 mismatches beyond the INR 100 tolerance, 0 error tokens**
  (`#REF!`/`#VALUE!`/`#N/A`/etc.) — first attempt, no fix needed at the merge level itself (every
  defect this round found was isolated and fixed at the COMPONENT level — `Mapping `'s own pivots,
  the cache-ID/pivotCaches collisions — before this merge-level round ran).
- Full round-trip confirmed: save → close → reopen → recalculate again. All 10 sheets present,
  unchanged names/order. All 7 pivot table parts present. `Mapping!B29` = 1010, yellow fill, and
  its comment text all survived intact.
- Pre-audit SHA-256 `c3dc45e9d8b75adcc4d864c72c128ffcf725542a2bff99f438d6652d99c902b5`; post-
  recalculation-and-save SHA-256 `115cfeb57f54cb2ce006382857ff3bff1201d41b3026a4da4dd05e472f40af24`
  (expected to differ — Excel's own save always rewrites internal XML regardless of content
  change; both files retained, no-deletion policy).
- Evidence: `test-output/wf6a_tbcm_excel_recalc_audit_20261103T081341.json`.

**Total real-Excel-COM rounds this continuation, by component:** `PL `/`BS ` — 1 (clean).
`Mapping ` — 8 (4 real defects fixed one at a time, 1 approved simplification, 1 architecture
change, 1 disclosed unresolved limitation, final configuration clean). The merge itself — 1
(clean, after every component was independently verified first). **17 total real Microsoft Excel
COM sessions** across this continuation's own diagnostic work (including isolation/bisection
candidates not all individually itemized above) — recorded as the actual count, not rounded to a
conventional "four rounds."

## 15. Test results, this continuation

| Stage | pytest result |
|---|---|
| Baseline (end of prior session) | 1,424 passed, 7 skipped, 1 xfailed, 0 failed |
| **After this continuation** | **1,461 passed, 7 skipped, 1 xfailed, 0 failed** |

New: `tests/test_mis_wf6a_pl_bs.py` (9), `tests/test_mis_wf6a_mapping.py` (11),
`tests/test_mis_wf6a_final_workbook.py` (11). `tests/real_dev/Invoke-Wf6aSqlSmoke.ps1` extended
with the `PL `/`BS ` payload checks (both PASS against the same real historical WF-2 run). Zero
regressions at every checkpoint — the full suite was re-run after every meaningful code change
through this continuation, not only at the end.

## 16. Manual-input register — final state (superseded by §18 — now ZERO open items)

See §18 for the closed-out register. This section's own table (below) is preserved as the
historical record of the state at the end of §10–§17's own pass, before the B29 wiring fix:

| Input | Value | Home | Yellow + comment | Downstream reference |
|---|---:|---|---|---|
| `manpower_reclass_lakh` | 1010 | `ref.parameter`; `PL INR!B31`/`B42` (literal embed, unchanged) | N/A (not its own cell yet) | Literal embed — **still** blocked on the §12.5 cross-reference wiring, now that `Mapping!B29` exists in the same file but has not yet been pointed to |
| `Mapping!B29` | 1010 | `Mapping ` tab, own cell | **Yes** — confirmed surviving a real Excel round-trip | Not yet consumed by `PL INR ` (§12.5) |
| `sales_promotion_ic_lakh` | 363.36 | `PL INR` line `sga_sales_promo_ic` | Yes (prior session) | Fixed prior session (cross-reference, not duplicate) |
| `intercompany_sales_usd_lakh` | 3829 | `PL INR` line `intercompany_sales_usd` | Yes (pre-existing) | Already correct (pre-existing `ref_line_key` mechanism) |
| `meiji_sales_lakh` | 117 | `PL INR` line `meiji_sales` | Yes (pre-existing) | Already correct (pre-existing) |

## 17. Next concrete action (superseded by §18's own "Next concrete action")

1. ~~Wire `PL INR `'s own `mfg_manpower`/`sga_manpower` adjustments to reference
   `'Mapping '!$B$29`~~ — **done, see §18.**
2. ~~`Plant wise Exp` remains the one undiscovered tab~~ — **status updated to USER-DEFERRED,
   see §10's own row and §18.**
3. The `Mapping ` pivot-refresh limitation (§12.4) is this phase's single most concrete remaining
   defect candidate — a future round with access to a reference "known-good" multi-cache Excel
   file to diff against would be the fastest way to close it. Still open.
4. WF-6B (the task's own FULL, formal Excel-COM audit stage), WF-6C (dormant-PC audit), WF-6
   orchestrator integration, live execution and File Service publication all remain explicitly
   out of scope. Still open.

---

# CLOSING ADDENDUM (2026-11-03, same day) — `Mapping!B29` wiring completed; `Plant wise Exp`
# status corrected to user-deferred

**Authorization:** the coordinator closed out this checkpoint with two final instructions: (1)
record `Plant wise Exp` as a USER-DEFERRED decision, not a technical blocker and not a permanent
"customer hand-pastes it" resolution; (2) finish the `PL INR ` → `Mapping!B29` cross-reference
wiring flagged as the one open item in §12.5/§16/§17 above, then re-run the full regression suite,
regenerate the merged candidate, and re-run its Excel-COM audit.

## 18. `Mapping!B29` wiring — completed, verified, zero open items remain

**Code change:** `mis_wf4_workbook._write_pl_inr` gained an additive `external_primary_cells`
parameter (`{hardcode_key: full cross-sheet cell reference string}`), checked BEFORE the existing
same-sheet `primary_cell_of_hardcode` lookup and before the literal-embed fallback — the same "do
not duplicate a hardcoded input" rule `sales_promotion_ic_lakh`'s own fix already applied in the
prior session, now extended to a cross-SHEET primary cell rather than only a same-sheet one.
Default `None` leaves every pre-existing caller (the standalone WF-4 HTTP route, its own tests)
completely unaffected. `mis_wf6a_final_workbook.py`'s own merge step computes the cell reference
from `mis_wf6a_mapping.py`'s own `MAPPING_SHEET`/`B29_ROW`/`B29_COL` constants (`'Mapping '!$B$29`)
— never hand-typed — and passes `external_primary_cells={"manpower_reclass_lakh": b29_cell_ref}`.

**Verified, not assumed:** `tests/test_mis_wf6a_final_workbook.py`'s new
`test_manpower_reclass_cross_references_mapping_b29_no_duplicate_literal` confirms both
`mfg_manpower`'s and `sga_manpower`'s own Actual-column formulas now contain `'Mapping '!$B$29`
and do NOT contain the old literal float rendering (`1010.0`) anywhere in the formula text
(guarding specifically against the false-positive of GL codes like `5101000`/`5101010` that
happen to contain the bare substring `"1010"`). **Real Excel-COM confirmation** (this round, not
merely structural): the recalculated merged candidate shows `mfg_manpower` = **1697.0459...** and
`sga_manpower` = **−700.7173...** — non-zero, non-error, plausible real figures, confirming the
cross-sheet formula genuinely recalculates in real Excel, not just parses.

**No duplicate hardcoded value remains anywhere:** confirmed by the same test (formula-text scan)
and by inspection — the ONLY place `1010` is now hardcoded as a hand-typed hardcode is
`ref.parameter.wf4_manpower_reclass_lakh`'s own already-existing SQL row (the one place it is
SUPPOSED to be the canonical seed value) feeding `Mapping!B29` itself; every OTHER consumer
reaches it exclusively by formula.

## 19. `Plant wise Exp` — status corrected: USER-DEFERRED, not a technical blocker

Per the coordinator's explicit instruction: `Plant wise Exp` is **deferred by user decision**, not
built, not hand-pasted as a placeholder, not derived from WF-5/pivot data as a workaround. This is
NOT the same as "resolved — customer will hand-paste it permanently"; it remains genuinely open
for a future round to pick up (whether that future round designs new formulas with explicit
sign-off, or the deferral is revisited some other way). The merged candidate's own tab count and
order are unchanged by this correction — it was already excluded, for a related but distinct
reason (no Google-side formula existed to port); what changes here is only the STATUS LABEL this
report attaches to that exclusion — from "stop condition pending a future build" to "explicitly
deferred by the user, open for a future round" — a disclosure correction, not a workbook change.

## 20. Final regression, final candidate, final manual-input register

**Regression suite**, full run after the B29 wiring change:

| Stage | pytest result |
|---|---|
| Before this closing addendum | 1,461 passed, 7 skipped, 1 xfailed, 0 failed |
| **After (final)** | **1,462 passed, 7 skipped, 1 xfailed, 0 failed** |

(+1: the new `test_manpower_reclass_cross_references_mapping_b29_no_duplicate_literal` test.)

**Final merged candidate**, regenerated with the B29 wiring fix:
`C:\Medreich-Replica\files\MedreichMIS\Output\WF6A_FINAL_MERGED_CANDIDATE.xlsx`
(248,259 bytes, SHA-256 `7e5728f229794ebfe52849acbbd1a7d0431cccd21cee2303c6eb835f5734a6a9`).

**Final real Excel-COM audit** (this exact file, confirmatory round — not skipped despite the
expectation of a clean pass): **20,650 cells checked, 0 mismatches, 0 error tokens**, identical in
scope and outcome to §14's own round. Full save/close/reopen/recalculate round-trip confirmed
again; post-recalculation SHA-256 `4a7cc92b43453c502cad0bcb06855f3a5f9fb367ac0d66e2be3858cad4675afd`
(both the pre- and post-recalculation copies retained, no-deletion policy).

**Final manual-input register — ZERO open items:**

| Input | Value | Home | Yellow + comment | Downstream reference |
|---|---:|---|---|---|
| `manpower_reclass_lakh` / `Mapping!B29` | 1010 | **One authoritative cell**: `Mapping!B29` | **Yes** — confirmed surviving a real Excel round-trip | **Done** — `PL INR `'s `mfg_manpower` (+) / `sga_manpower` (−) reference `'Mapping '!$B$29` by formula; real-Excel-recalculated to non-zero, correct-magnitude figures |
| `sales_promotion_ic_lakh` | 363.36 | `PL INR` line `sga_sales_promo_ic` | Yes | Done (prior session) |
| `intercompany_sales_usd_lakh` | 3829 | `PL INR` line `intercompany_sales_usd` | Yes | Done (pre-existing) |
| `meiji_sales_lakh` | 117 | `PL INR` line `meiji_sales` | Yes | Done (pre-existing) |

All 5 manual inputs: single authoritative cell each, yellow-filled, commented as a manual customer
entry, referenced by every downstream formula exclusively via cross-cell/cross-sheet reference,
zero duplicate hardcoded literals anywhere in the workbook. **No open items remain in this
register.**

## 21. Next concrete action (final, supersedes §17)

1. `Plant wise Exp` — USER-DEFERRED (§19), open for a future round; not attempted.
2. The `Mapping ` single-row-field pivot explicit-refresh limitation (§12.4) — still open, the
   single most concrete remaining defect candidate for a future round.
3. WF-6B (the task's own FULL, formal Excel-COM audit stage), WF-6C (dormant-PC audit), WF-6
   orchestrator integration, live execution and File Service publication — still explicitly out
   of scope, per every authorization received in this phase to date.
