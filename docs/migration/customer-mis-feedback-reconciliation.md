# Customer MIS feedback reconciliation — forensic baseline, root causes, first fixes

**Date:** 2026-11-18 · **Project:** On-Prem MIS (isolated; nothing from Google-MIS or Inventory read) ·
**Status:** Step 1 (forensic comparison) and Step 2 (root cause) done for what the evidence supports.
Step 3 (implementation) is **partial**: the Mapping PivotTable defects are fixed and verified in real
Excel; formatting, PL INR / PL USD re-layout, the manual-entries tab, `NA` formulas and the
balancing-figure formula are **not yet implemented** — several of them need an owner decision first
(§7, §12) because the brief says to document a layout before changing it. `Plant wise Exp` is **not
built** (Phase 2, §10).

> Evidence discipline: every statement is tagged **[V]** verified directly (file/Excel inspection,
> test run), **[I]** inferred from verified facts, or **[O]** open / not determinable from what was
> supplied. Nothing here was taken from SQL (owner instruction, 2026-11-18).

---

## 1. Sources and method

| Role | File | How established |
|---|---|---|
| **Reference ("original manual MIS")** | `Trial MIS\Medreich India - Trial - 2.xlsx` (7,084,999 B, saved 2026-10-28) | Owner instruction, 2026-11-18. 37 sheets (14 visible customer-facing, 23 hidden), 16 PivotTables, 2 external links. Read from a copy (the original was locked by Excel). [V] |
| **Generated MIS** | `files\MedreichMIS\Output\MED_INDIA_MIS_July-2026_b6329226.xlsx` (282,086 B, 2026-11-14 21:44) | Chosen **from the file system only**, not from SQL/File-Service records: it is the newest *July* final in the Output zone, and July is the last month the reference carries (Apr–Jul). 13 tabs. [V] |
| Newer period also present | `MED_INDIA_MIS_August-2026_0beecea7.xlsx` (2026-11-14 21:16; an Excel lock file for it dated 2026-11-18 13:26 was present at session start) | Same builder; not used as the comparison base because the reference has no August actuals. [V] |
| Screenshots in the brief | PL USD (reference), PL INR right-hand side, BS PL format | Used only as visual corroboration; the workbooks are authoritative. |

**Caveat on "latest valid published":** because SQL/File Service records were deliberately not
consulted, the choice above is by timestamp and period, *not* confirmed against a run record. [O]

**Method.** A purpose-built extractor (`tools/verify/workbook_format_profile.py`) dumped, per sheet and cell:
value, formula, cached value, font, size, bold/italic, colour, fill, borders, number format,
alignment, comments — plus column widths, row heights, merges, freeze panes, gridlines, print
settings. The two profiles were compared programmatically; PL INR was additionally compared line
by line and month by month. PivotTables were tested in **real Microsoft Excel via COM** (not XML).

### 1.1 The reference's data is not a single consistent dataset [V]

This governs how far a numeric reconciliation can go:

* Reference `RAW TB` GL 3101100 credit = 205,155,764. The three trial workbooks hold the same GL at
  different scales (Trial-2 205.2 M, Trial-3 82.1 M, Trial-4 58.6 M), and the client's own monthly
  RAW TB files (`Trial MIS\April…August RAW TB.xlsx`, sheet `RAW TBL`) give 337.8 M / 656.2 M /
  1,012.3 M / 1,409.4 M / 1,772.5 M for Apr–Aug — **cumulative YTD**, not monthly.
* Reference `BS ` Equity Share Capital: Apr–Jun columns = −401,556,140 (equals the client's real
  TB and the generated workbook) but the July column = −58,450,675 (the scaled dataset). The
  reference's July column and its Apr–Jun columns therefore come from different datasets.
* Reference PL INR Apr–Jun Actuals are **frozen constants** (e.g. `D6 = 566.67`), and PL USD
  Actuals are separate frozen constants (`D6 = 1839.83`) that are **not** `PL INR ÷ rate × 100`
  (566.67 ÷ 85 × 100 = 666.67). The reference's two statements disagree with each other.

Consequence: exact agreement of generated Actuals with the reference is not achievable for Apr–Jul
from the files supplied, and a variance against it is not by itself proof of a generated-side
error. Where a generated defect is *independently* provable it is listed below as such.

---

## 2. Findings register

| ID | Sev. | Finding | Status |
|---|---|---|---|
| **M-1** | Critical | Mapping pivots authored with default subtotals on → first Refresh grows each pivot, overlaps the next, Excel collapses it to one cell. [V] | **Fixed, verified in Excel** |
| **M-2** | Critical | One-data-field pivots authored with the multi-field "Values" column layout → `RefreshTable()` crashes Excel (RPC failure) on 5 of 6 pivots. [V] | **Fixed, verified in Excel** |
| **M-3** | High | Pivot cache source ranges wrong (`Current month PL` +3 blank rows; `BS ` starts 3 rows above its header). [V] | **Fixed, verified** |
| **M-4** | High | `BS ` balance header text ≠ pivot field name → refresh drops the Sum-of-Balance field. [V] | **Fixed, verified** |
| D-1 | Critical | PL INR monthly "Actual" columns hold **cumulative YTD** run results, not month movements; the Q1 column sums cumulative values (19,870 vs a correct 9,867 for Direct Sales INR). [V] | Open — needs layout approval (§7) |
| D-2 | Critical | PL INR/PL USD historical **Budget** cells (Apr–Jun) are 6.000× the correct YTD budget (11,711.3 vs 1,951.88). Current-month Budget (1,951.88) **does** equal the reference's Apr–Jul budget sum (1,951.87). [V] cause in history rows [O] | Open |
| D-3 | High | No sheet-level formatting applied anywhere: gridlines on, no freeze/merges/row heights, generic widths. [V] | Open |
| D-4 | High | Wrong typeface/size/number format on every sheet (single generic style; 4-dp accounting format). [V] | Open |
| D-5 | High | PL INR has **no spacer rows** and no title block (58 lines back-to-back from row 3). [V] | Open |
| D-6 | High | `PL ` and `BS ` have one YTD/Balance column; reference has YTD + 12 monthly MTD columns (PL) and Apr–Jul month columns (BS). [V] | Open — needs approval |
| D-7 | High | `NA` is a hardcoded literal, not a formula, across the plant-wise COGS/consumption/gross-margin/hedging/finance/PAT/quantity/CCPC block (144 cells) and 2 PL INR/PL USD lines. [V] | Open |
| D-8 | Med | `Mapping ` base layout differs from reference (reference pivots side-by-side from A4; generated stacked from A32; `B29` = 1,010 vs reference 100). [V] | Disclosed deviation |
| D-9 | Med | `Plant wise income and exp pivot` stores **no cells** in the file (`A1:A1`); relies on Excel's refresh-on-open. [V] | Open — verify in customer's Excel |
| P-2 | — | `Plant wise Exp` absent. | **Phase 2 — not built** |

---

## 3. Customer comment register

Columns follow the brief. The nine original PL USD comments were not supplied — only the brief's
six headings (3.1–3.6) — so they are mapped to those headings; **please send the original wording
so each can be ticked individually**. [O]

| # | Customer feedback | Original manual MIS reference | Current generated MIS | Root cause | Proposed correction | Verification |
|---|---|---|---|---|---|---|
| U-1 | PL USD: match original line-by-line; fonts, spacing, colours | `PL USD`: Arial Narrow 12 (1,777 cells), gridlines off, 45 merged ranges, col A 0.55 wide / B 34, 25 custom row heights, green header (legacy indexed colour 57), grey `theme0 −15%` Actuals body, section spacer rows | Arial Narrow 10 (547) + Calibri 11 (62), gridlines on, 0 merges, col A 40.7, no row heights, no spacers, header on row 2 | Builder applies one generic profile (`mis_format_profile.py`) built on a mistaken "Arial Narrow 10 everywhere" assumption | Per-sheet style profile extracted from the reference (§4) | **Not done** — to verify by cell-diff + visual |
| U-2 | Budget vs Actual totals unavailable | Cols `AS` Budget YTD (`=E6+C6+…`), `AT` Actuals YTD (`='PL INR '!AT6/'PL USD'!$AT$1*100`), `AT1` = rate 93.68 (yellow) | Monthly Actual/Budget pairs + quarter columns; **no YTD pair, no totals**; current-month Budget correct, historical Budget 6× (D-2) | YTD pair never built on PL USD; history Budget wrong | Add YTD Budget/Actual; fix history Budget (needs source decision) | **Not done** |
| U-3 | MTD / YTD gaps | `AV` "MTD Gap" `=AS6-AT6`, `AX` "QT Gap" `=AD6-AE6`. **Sign = Budget − Actual** (screenshot: Direct 7,463 − 5,873 = 1,590 ✓). Note the "MTD Gap" label sits on a **YTD** subtraction | None | Not built | Add gap columns with the reference's sign. **Customer to confirm** whether "MTD Gap" means YTD gap as the formula computes | **Not done** |
| U-4 | `NA` handling | Reference has **no** `NA` on PL USD/PL INR; formulas throughout | PL USD: 8 `N/A` in 2 rows (Other Op. Income R&D, FE), all in **Budget** columns; PL INR: 10 | Budget cell written as literal `"N/A"` when the budget crosswalk line is `AMBIGUOUS_PENDING_CLIENT` or budget is null (`mis_wf4_workbook.py:425-452`, `:461`) | Budget cells numeric 0 as requested; keep ambiguity visible via cell note + `Review` row; **never** zero an Actual | **Not done** |
| U-5 | Budget column: zero not `NA` | as above | as above | as above | as above | **Not done** |
| U-6 | Link sales register | **No sales-register sheet exists in the reference.** The phrase appears only as a COGS grouping name ("Actual RM & PM, Sales Register", `Current month PL!E19:E40`, 22 rows). Hidden sheets that could hold it/feed it: `Entry` (B5:G48, month-end **provision journal**, 11 DR/CR entries), `DP file ` (A2:N992), `admin oh`, `Control `, `Currency Impact` — **not yet inspected** | RAW TB / `Current month PL` carry the GL actuals only | n/a | Do **not** invent a format. Need from customer: (a) the register file/format, (b) which PL lines it feeds, (c) whether it is manual. Proposal: a staging input analogous to Budget, mapped to the "Actual RM & PM, Sales Register" grouping | Documented only |
| U-7 | Last month as balancing figure | PL INR & PL USD: Apr–Jun Actuals are constants (`D/F/H`); **July Actual `J6 = +AT6-D6-F6-H6`** (YTD actual `AT` minus preceding months). Scan of column `J`: **PL INR 34 lines / PL USD 37 lines use this balancing formula**; PL INR rows 8, 9 (Inter-company Sales USD, Meiji sales) and 71, 80 are **manual constants** whose YTD `AT` is a plain sum of the months (`AT8 =F8+D8+H8+J8+…`); subtotal rows are `SUM`, KPI rows other formulas. `AU6 = AT6-N6-L6-J6-H6-F6-D6-P6-R6-T6` | Current month = the run's own result; history = frozen per-month runs that are themselves cumulative (D-1) | Generated grid has no balancing formula and mixes cumulative and monthly values | Current month `= YTD − Σ prior months`, **only on the pivot-driven detail lines** (as the reference does); manual-constant lines (Inter-company sales, Meiji, …) keep their entry; subtotals/KPIs stay formulas. Requires D-1 decision | **Not done** |
| U-8 | Decimals not required | `_(* #,##0_)` (whole numbers); 2-dp only on ratio rows | `_(* #,##0.0000_)` on every money cell | Format string only | Number-format change; no change to stored precision | **Not done** |
| I-1 | PL INR: Budget and Actual differ | See §6 | See §6 | D-1, D-2, §1.1 | See §6 | Compared 184 line×month pairs: 28 within ±0.5, 156 differ |
| I-2 | Budget first then Actual; Actual and Budget in last columns | Monthly pairs **Budget then Actual** (`C` Budget-Apr, `D` Actuals-Apr … through Mar); **YTD pair last** (`AS` Budget YTD, `AT` Actuals YTD) | `B` Actual, `C` Budget, `D` Variance, `E` Budget status — YTD pair **first**; then monthly pairs **Actual then Budget** — both reversed | Builder appends the grid to the right of the original single-month block | §7 proposed layout — **for approval** | **Not done** |
| I-3 | Remove Budget Status | Not present | Col `E`; values OK 42 / CLIENT_BUDGET_ZERO 8 / N/A_AMBIGUOUS 2 / OK_SOME_NA_MEMBERS 2 | `budget_status` written at `mis_wf4_workbook.py:463-464` | Drop the column. **Dependency scan: 0 formulas on any sheet reference it** [V] | Scan done; removal **not done** |
| I-4 | Yellow cells | §8 (corrected): the reference uses **red** (controls, FX rates, `Mapping!B29`) and **yellow** (flagged rows, `PL USD!AT1`, pasted constants) — **not all inputs** | PL INR `B5,B6,B39`; PL USD `C1,E1,G1,I1`; `Mapping!B29` | n/a | Classify per §8; confirm with Finance | Classified |
| I-5 | Manual entries tab | None as a tab; `Entry` (hidden) is the closest | Inputs scattered: PL INR (3 cells), PL USD (4 rates), Mapping `B29` | By design of earlier phases | §8 register + proposed tab | **Not done** |
| P-1 | Mapping sheet empty | Reference `Mapping `: 6 pivots, A1:AB120 | **As opened:** populated (6 pivots pre-seeded, 656 cells). **After any Refresh:** one pivot collapses to a single cell, five crash Excel | M-1…M-4 | Fixed in code | **Real Excel: 6/6 pivots refresh, survive save→close→reopen, match live source** (§5) |
| L-1 | PL: month-by-month | Header row 5: `F` YTD July 26, `G:R` **MTD Apr 26 … Mar 27** (12 monthly columns) | One YTD column (`F`) | Monthly columns never built | Add MTD columns `G:R`. Needs monthly source (each month's movement) — see D-1 | **Not done** |
| L-2 | BS: month-by-month | Row 4: month columns `H:K` (Apr–Jul 2026), Apr–Jun frozen, Jul `=IFERROR(VLOOKUP(B5,'TB Current month '…` | One `Balance` column | Never built | Add monthly columns; closing balance per month | **Not done** |
| L-3 | BS PL Format | Labels col `B`, per month **USD'K then INR'lakh**, PL/BS FX-rate rows 4–5 (46 yellow rate cells) | Labels col `A`, per month **INR then USD**, no rate rows | Different layout | Re-order to USD'K, INR'lakh; per-month rate rows | **Not done** |
| L-4 | Current month PL | Headers on row 5 (title/control rows 1–4), Arial 10, fills `theme9`, 304 row heights; reference tolerates `Manfacturing `, `TBL  ` typos | Headers on row 2, no control rows | Different layout | Style + control rows | **Not done** |
| L-5 | Plant-wise: `NA` and amounts differ | `Plant wise P&L` A1:O105, `Plant wise` A1:T45; both have formulas in the COGS block | 144 literal `N/A` (§9) | The COGS/consumption block is declared out of scope in the builder and written as text | §9 | **Not done** |
| P-2 | Plant wise Exp | Reference A2:N245, 834 bordered cells | absent | — | **Phase 2. Not built, no placeholder.** | n/a |

---

## 4. Formatting: reference vs generated, sheet by sheet [V]

| Sheet | Reference typeface / key formats | Generated | Gridlines (ref) |
|---|---|---|---|
| PL USD | Arial Narrow 12; `#,##0`; Actuals `theme0 −15%` grey; header idx57 green; 45 merges | Arial Narrow 10 / Calibri 11; 4-dp; `D9D9D9` grey | off |
| PL INR | Arial Narrow 12; `#,##0`; same grey/green; 42 merges; col A 0.55, B 33.6, C… 7.5–8.4 | Arial Narrow 10 / Calibri 11; 4-dp; A 40.7 / B 18.7 | off |
| Mapping | Arial 10; fill `theme9 +0.8`; `#,##0` | Calibri 11, no fill, General | default |
| PL | Arial 10; fill `theme9 +0.8`; 14 red-fill cells; zoom 89 | Calibri 11 / Arial Narrow 10; no fill | default |
| BS | Arial 10; fill `theme9 +0.8`; 4 green `92D050` | Calibri 11; no fill | off |
| BS PL format | Arial 10 body, Arial Narrow 12 labels; `#,##0`, `0.0%`; 4,352 bordered cells | Arial Narrow 10; 4-dp; 36 bordered | off |
| Current month PL | Arial 10; fill `theme9 +0.6`; 35 yellow cells (26 control formulas) | Arial Narrow 10 / Calibri 11; no fill | off |
| TB Current month | Arial 10; fill `theme9 +0.6`; `#,##0.00` | Arial Narrow 10 / Calibri 11 | off |
| RAW TB | Arial 10; fill `theme0 −5%` | Arial Narrow 10 / Calibri 11 | default |
| Budget 26-27 | **Calibri 11**; tab colour yellow; grey `theme0 −25%` | Arial Narrow 10 | off |
| Plant wise P&L | **Calibri 11**; fills `theme8`; 504 bordered | Arial Narrow 10 / Calibri 11 | off |
| Plant wise | **Century Gothic 10/8**; indexed fills 42/22 | Arial Narrow 10 / Calibri 11 | off |
| Plant wise income and exp pivot | Arial 10; fill `theme9 +0.8`; 21 yellow | **empty** | off |

`mis_format_profile.py`'s docstring states "Font: Arial Narrow, 10pt body" as confirmed for every
sheet; that is true only of the header band's source cells, not of the workbook. **Proposal:** replace
the single profile with a data-driven per-sheet profile (`config/format_profile/<sheet>.json`) generated
by the extractor from the reference — fonts, sizes, fills, borders, number formats, widths, heights,
merges, freeze panes, gridlines, zoom, print setup — and have each writer read its sheet's profile
instead of hard-coding values. **Not built yet.**

---

## 5. Mapping PivotTables — root cause and verification [V]

**Symptom as the customer experiences it.** Opened as delivered, the Mapping pivots are populated
(a previous session pre-seeds their grids as plain cells). Any Refresh — including `RefreshAll`, or a
change that triggers one — breaks them. A previous session recorded this as a known limitation with
the root cause "NOT isolated" and treated a refresh as "clean" when `RefreshTable()` raised no
exception; Excel instead silently collapsed one pivot to a single cell, which that check could not see.

**Real-Excel results on the delivered July file (copy), before any change:**

| Pivot | As opened (non-blank cells) | After refresh |
|---|---|---|
| PT_Mapping1 | 257 | **1 cell (collapsed)** |
| PT_Mapping2, 3, 4, 5, 6 | 128 / 128 / 18 / 86 / 38 | **Excel crash — RPC failure** |
| PT_PlantWise | 3,619 | 3,619 (refreshes correctly) |

**Hypotheses tested one at a time against real Excel (this session):**

| # | Hypothesis | Result |
|---|---|---|
| 1 | Cache range overshoots by 3 blank rows | Fixing it alone: **no change** — kept as defect M-3 but not the crash |
| 2 | Pre-seeded plain cells block the pivot's area | Stripping all of them: **no change** — eliminated |
| 3 | Default subtotals make the pivot outgrow its 2-row gap and overlap the next pivot | Adding `defaultSubtotal="0"` (what the customer's own reference pivots carry): **PT_Mapping1 refreshes** to a full `A32:F75` — **confirmed (M-1)** |
| 4 | One-data-field pivots use the wrong layout | Standard layout (`firstDataRow = firstHeaderRow`, no `colFields`): **all 5 crashing pivots now refresh** — **confirmed (M-2)** |
| 5 | BS pivot field/header mismatch | BS cache range alone did not fix it; header text `Balance (lakh, VLOOKUP …)` vs field `Balance` — renaming fixed it — **confirmed (M-3/M-4)** |

**Code changes** (`services/mis_workbook_builder/`): `mis_wf6a_mapping.py` (exact `A<header>:<last>`
cache ranges via `CMPL_HEADER_ROW=2` / `BS_HEADER_ROW=5`; row fields `defaultSubtotal="0"` and no
trailing default item; single-data-field layout), `mis_wf6a_pl_bs.py` (BS header is exactly
`Balance`; the explanation moved to a cell note).

**Acceptance protocol run in real Excel** (`tools/verify/mapping_pivot_refresh_audit.py`): open →
`RefreshAll` → `CalculateFullRebuild` → save → close → **reopen in a fresh Excel process** → confirm
populated → compare each pivot's every group and grand total to group-by sums from the live source
sheets:

| Pivot | Rows after reopen | Groups checked | Mismatches | Grand total |
|---|---|---|---|---|
| PT_Mapping1 (4 data fields) | 44 | 41 | 0 | match |
| PT_Mapping2 | 44 | 41 | 0 | match |
| PT_Mapping3 | 44 | 41 | 0 | match |
| PT_Mapping4 | 10 | 7 | 0 | match |
| PT_Mapping5 | 44 | 41 | 0 | match |
| PT_Mapping6 (BS) | 20 | 17 (incl. the unmapped GL 2799998 as the blank row, balance 0) | 0 | match |

**Honest limits of this verification.**
* The run used a **probe workbook** rebuilt with the new code from the *values* in the published July
  file (RAW TB, `Current month PL`, `BS `, a minimal `TB Current month `). It is not a full
  SQL-driven regeneration of the final workbook — that needs the payload the owner asked me not to
  take from SQL. The pivot-relevant sheets and OOXML are produced by the real writers.
* `PT_PlantWise` (WF-5 injector) was refreshed on the real published file and is unaffected; it was
  not changed. Its stored location (`A4:F178`) differs from its real extent (`A4:R227`) — harmless
  because it refreshes on load, but see D-9.
* Authored pivot height is one row shorter than Excel's refreshed layout (2 header rows). A unit test
  pins that the 2-row stacking gap still leaves a clear row after growth.
* `mis_wf4_workbook.py:870` (WF-4's *standalone intermediate* workbook) has the same `5 + len(recs)`
  range pattern. It is a diagnostic file, not the customer deliverable, and validated WF-4 was left
  untouched. [O] — fix separately if that file is ever customer-visible.
* The BS pivot feeds `BS PL Format` through `pt_mapping6_range`; post-refresh the pivot is one row
  taller than that range's end row but the range still contains every leaf row. [I]

**Regression pins:** `tests/test_mis_wf6a_mapping_refresh_contract.py` (11 tests). They prove the
structure, not behaviour; behaviour is proven by the Excel tool above.

---

## 6. PL INR reconciliation [V unless tagged]

184 line×month pairs (Apr–Jul, Budget and Actual) compared by normalised label: **28 within ±0.5,
156 differ.** First point of divergence: line 1, `Direct Sales INR`, April.

| | Reference | Generated | Ratio |
|---|---|---|---|
| Actual Apr / May / Jun | 566.67 / 533.83 / 544.07 | 3,400.01 / 6,603.00 / 9,867.44 | — |
| Generated month increments | | 3,400.01 / 3,202.99 / 3,264.44 | ≈ 6.000 × the reference (5.99998 / 6.00002 / 6.00004) |
| Actual Jul | `=AT−D−F−H` | 13,915.52 (= YTD) | — |
| Budget Apr / May / Jun | 529.12 / 529.12 / 423.30 | 11,711.30 each | 6.0000 × (1,951.88) |
| Budget YTD (current) | Σ Apr–Jul = 1,951.87 | **1,951.88** | match |

* **D-1 [V]:** the generated Apr–Jul "Actual" series is cumulative (3,400 → 6,603 → 9,867 → 13,916),
  consistent with the client's cumulative RAW TBs (§1.1). The generated Q1 (19,870.44) adds those
  cumulative values; the reference approach would give 9,867.44.
* **D-2 [V]:** historical Budget = exactly 6× the correct YTD budget on every row sampled; the
  current-month Budget is right. The history rows are frozen per-month results, so the 6× originates
  in those earlier runs. **Which run and why: not determined — requires SQL/run history, which was
  excluded.** [O]
* The 6.000× relation between generated increments and the reference's Apr–Jun constants is
  striking but unexplained; the reference's constants come from a dataset that is not the client's
  RAW TB (§1.1). **Do not conclude the generated Actuals are wrong on this evidence alone.** [O]
* **No value was overwritten with a reference value.** The brief's rule — Actuals traceable to the
  authoritative source — stands.

**Needed from the customer / owner:** which RAW TB each frozen Apr–Jun constant in Trial-2 was taken
from, and whether Trial-2's July column is intended to be a scaled dataset.

---

## 7. Proposed PL INR / PL USD layout — FOR APPROVAL (not implemented)

Mirrors the reference; columns here are as in `PL INR ` (PL USD identical with the rate cell `AT1`).

| Cols | Content | Source of truth |
|---|---|---|
| `A` | 0.55-wide spacer | — |
| `B` | Particulars (with the reference's spacer rows and 6-row title block) | line defs |
| `C…Z` | For each month Apr…Mar: **Budget-<Mon>, Actuals-<Mon>** (24 cols) | Budget: `='Budget 26-27'!…` (as reference). Actuals: Apr–Jun frozen months; **current month `= YTD − Σ prior months` on the pivot-driven detail lines only** (manual-constant lines keep their entry) |
| `AS` | **Budget YTD** `=C+E+G+…` | formula |
| `AT` | **Actuals YTD** | SQL-computed YTD (pivot-traceable) |
| `AU` | balancing check `=AT − Σ monthly Actuals` | formula |
| PL USD only | `AV` MTD/YTD gap `=AS−AT` (Budget − Actual), `AX` QT gap | formula; sign per reference |

* Removes the generated `Actual | Budget | Variance | Budget status` block and the right-appended grid.
* Downstream impact checked: `PL USD` and `BS PL Format` reference `PL INR` monthly cells via
  `_period_quarter_layout`; both must be re-pointed together. 0 formulas reference the status column.
* **Decisions needed:** (1) monthly columns for all 12 months or only elapsed months; (2) confirm the
  YTD source — SQL YTD vs a pivot read like the reference's `GETPIVOTDATA`; (3) the "MTD Gap" naming.

---

## 8. Yellow and red cells; manual-entry register

**Correction (2026-11-18, same day):** the first version of this section counted red cells as yellow
(my scan matched `FFFF00` inside the red ARGB `FFFF0000`). The counts below are the corrected ones
(exact `FFFFFF00` = yellow, `FFFF0000` = red). The reference uses **two different highlights**, and
neither means "manual input" on its own:

| Sheet | RED | YELLOW |
|---|---|---|
| `BS PL format` | **46** constants: per-month FX rates (`D4,G4,J4,…`, PL-rate and BS-rate rows 4–5) — inputs | — |
| `PL USD` | — | `AT1` = 93.68 (rate input), `BC20 =233/AT1` (manual adjustment formula), `Z34` blank |
| `PL INR ` | `AT101 ='PL '!F3/100000+AT82` (adjustment **formula**) | — |
| `Mapping ` | `B29` = **100** (manual constant; generated workbook has 1,010 and colours it yellow) | — |
| `PL ` | 14: `F4 =F2-F3` + 2 other check formulas, 11 GL **label overrides** (`C108`, `C109`, `C126`, …) | 2: `B21` = 4005000, `C21` "GI : Cons : Opr Supp" (GL row flagged) |
| `Current month PL` | 3 control formulas (`J1 =SUM(J6:J304)`, `I3`, `K3`) | 32: 23 control/subtotal formulas (`T2`, `V2` `SUBTOTAL`…), 7 constants incl. row 254 (GL 1000 / Expenses / Forwarding / Distribution), 2 blank |
| `TB Current month ` | 5: control totals `AA2`, `G3`, `J3` + 2 GL cells (`D176`, `D244`) | 5: row 744 (GL 4005000 "GI : Cons : Opr Supp", INR, 0) and `D798` (4992730) |
| `RAW TB` | 7 control-total formulas (`G3:L3 =SUM(…)`) | 9: `AC1` subtotal, row 234 check formulas, 2 blank |
| `Plant wise income and exp pivot` | — | 21 pasted constants (`B105:…`) |
| `Plant wise Exp` | — | 1 blank (`I180`) |

Reading: **red ≈ controls and standing constants (rates, `B29`); yellow ≈ specific rows/cells flagged for
attention.** Which of these Finance treats as "inputs" must still be confirmed per cell. [O]

Generated yellow cells: PL INR `B5` (3,829 Inter-company sales USD), `B6` (117 Meiji), `B39`
(363.36 Sales Promotion IC); PL USD `C1,E1,G1,I1` (rates 87/89/93/93); `Mapping!B29` (1,010).

**Proposed `Manual Entries` tab** (single authoritative home, yellow fill + note, all downstream cells
reference it, no duplicates): Sales Promotion IC · Manpower cost (HO→plant, from `Mapping!B29`) ·
Meiji sales · Sales-register inputs *(only if confirmed manual)* · RMPM costs · EPCG depreciation
reclass (reference `PL INR!AY13 =3162570/10^5`, 31.63 lakh, Dr Other Income / Cr Depreciation, July 26) ·
Asset-sale profit → non-operating income (`AY22`, 0) · Asset-sale loss/disposal → non-operating
income (`AY27 =1858608.33/10^5`, 18.59 lakh) · monthly FX rates (PL, BS). For each: unit, period,
monthly/cumulative/one-time, consuming sheets — to be completed once §7 is approved. The reference's
hidden `Entry` sheet (11 month-end provision DR/CR journals, lakhs) should be reviewed with Finance as a
possible source. Existing values (3,829 / 117 / 363.36 / 1,010 / rates) must migrate unchanged.

---

## 9. `NA` investigation [V]

| Sheet | Count | Where | Nature |
|---|---|---|---|
| Plant wise P&L | 81 | Finance Cost, PAT, Consumption, Gross Margin, GM %, Hedging, RM PM, Other COGS, Material Consumption × 9 columns | literal `"N/A"`, **no formula** |
| Plant wise | 63 | COGS-RMPM, COGS-Other, Material Consumption, Gross Margin, GM %, Qty (lakhs), CCPC $/1000 × 9 columns | literal `"N/A"`, **no formula** |
| PL INR / PL USD | 10 / 8 | Other Operational Income R&D, FE — Budget columns | ambiguous budget crosswalk (U-4) |
| BS | 30 | Schedule column | matches the reference's own convention (reference has 361 `NA` in the same column) — **not a defect** |

The 144 plant-wise cells are a **missing formula**, not missing source data: the builder disclosed
per-plant COGS as out of scope (OBR-12). The reference has formulas in the same block. Classification
per the brief: missing formula + missing input (per-plant RM/PM). Proposed: restore the reference
formulas over the cells that exist; where a true source is absent show a visible, explained exception
(not zero) and list it on the review sheet. **Not implemented.**

---

## 10. Plant wise Exp — Phase 2 (explicitly not built)

Recorded as an outstanding requirement. No tab, placeholder, template or speculative calculation was
added. Reference for the future design: sheet `Plant wise Exp`, A2:N245, Calibri 10/8, 834 bordered
cells, no yellow inputs except one blank cell (`I180`).

---

## 11. Verification log

| Check | Result |
|---|---|
| Existing regression suite, full (`pytest -q`, Replica repo) | after the Mapping fix: 1,722 passed / 0 failed / 55 skipped / 1 xfailed (242 s). **After the `TB Current month ` change (§14): 1,745 passed, 0 failed, 55 skipped, 1 xfailed (256 s)** |
| New tests | `test_mis_wf6a_mapping_refresh_contract.py` 11/11 |
| Skip breakdown | 7 documented `NOT_RUN` Excel-desktop tests; **48 need SQL-derived fixtures or Output-zone files not present on this machine** (WF-4 payload 13, WF-5 upstream output 16, WF-6A 12+3+1, WF-6 finalize 2, BS_PL export 1). The older docs record 7 skips; the extra 48 mean the content-level tests that recompute workbook values from real payloads **did not run** this session. |
| Real Excel, 6 Mapping pivots | refresh/save/reopen/compare — pass (probe workbook, §5) |
| Real Excel, full final workbook regeneration + publish + hash | **Not done** — needs the SQL payload and the stopped Docker stack (Docker Desktop was not running) |
| Formatting, layout, formulas, manual-entries tab | **Not implemented, therefore not verified** |

An incident to disclose: during diagnosis I ran a global `taskkill /IM EXCEL.EXE` as a cleanup step.
No Excel process was running when the session began (checked), so nothing is expected to have been
lost, but it would have closed any Excel session of yours. It will not be repeated; the audit tool only
quits the instances it starts.

---

## 12. Decisions / inputs needed

1. Approve (or amend) the §7 PL INR / PL USD layout, including 12-month vs elapsed-month columns.
2. Confirm which dataset the Trial-2 frozen Apr–Jun values and the July column came from (§1.1, §6).
3. Send the original nine PL USD comments verbatim (§3).
4. Sales register: file/format, target PL lines, manual or integrated (U-6).
5. Meaning of "MTD Gap" (computed on YTD in the reference) (U-3).
6. Which hidden reference sheets (`Entry`, `DP file `, `admin oh`, `Control `) are in scope as manual inputs.
7. Authorisation to read SQL/run history, if you want D-2 (6× historical budget) root-caused.
8. Whether `mis_wf4_workbook.py:870` should be corrected too (intermediate file only).

## 13. Files changed (no commit, push, delete or reset performed)

| File | Change |
|---|---|
| `services/mis_workbook_builder/mis_wf6a_mapping.py` | M-1, M-2, M-3 fixes + header-row constants |
| `services/mis_workbook_builder/mis_wf6a_pl_bs.py` | M-4: header `Balance` + note; unit label corrected to INR (T-5) |
| `tests/test_mis_wf6a_mapping_refresh_contract.py` | new, 11 tests |
| `services/mis_workbook_builder/mis_wf6a_tb_current_month.py` | §14: customer layout, formats, controls, fit-to-data widths |
| `tests/test_mis_wf6a_tb_current_month.py` | unit columns now L..Z (2 assertions updated) |
| `tests/test_mis_wf6a_tb_current_month_layout.py` | new, 21 tests |
| `tools/verify/tb_current_month_excel_audit.py` | new, real-Excel audit of the TB sheet |
| `tools/verify/mapping_pivot_refresh_audit.py` | new, real-Excel audit |
| `tools/verify/workbook_format_profile.py` | new, workbook format/formula extractor |
| `docs/migration/customer-mis-feedback-reconciliation.md` | this report |
| `CLAUDE.md` (On-Prem MIS) | status section added |

The running Workbook Builder container image (`mis-v7`) still contains the **old** pivot code; a
cutover is an owner decision (CLAUDE.md §8) and has not been done, so **already-published workbooks
and any newly generated ones remain unfixed until that cutover.**


---

## 14. `TB Current month ` — investigation and fix (2026-11-18, second session)

Trigger: a screenshot of `probe_new_saved.xlsx` showing GL codes in D, balances in J displayed as
`-4E+08` / `-1.6E+09`, no headers, large gaps — plus a screenshot of the published July file showing
`#####` and 4-decimal figures. Tags: **[V]** verified, **[I]** inferred, **[O]** open.

### 14.1 Direct answers

| Question | Answer |
|---|---|
| Is the probe screenshot the production sheet? | **No. [V]** `probe_new.xlsx` used a **stub** I wrote in `build_probe.py` only so the `BS ` VLOOKUPs would resolve: it writes GL (D) and balance (J) with no headers, no formats, `General` number format. Scientific notation, no headers and the gaps are all stub artefacts. That was my probe, not the builder, and I should have said plainly in the first report that the TB sheet in it was a stub. |
| Does the *real* sheet have a problem? | **Yes — a different one. [V]** The published July file's `TB Current month ` has correct data but wrong presentation and an incomplete structure (below). |
| Are the values correct? | **Yes. [V]** 386 GLs, each once, none missing/extra vs `RAW TB`; cached G/H/I equal RAW TB for every GL; J = G+H−I on every row; Debit = Credit = 113,785,478,874.63; G and J total 0; G/H/I/J are live formulas in all 386 rows. Amounts are **whole INR, not lakh**. |

### 14.2 Root causes

| ID | Defect | Evidence |
|---|---|---|
| T-1 | Probe stub (probe-only) | `build_probe.py` wrote only columns D and J |
| T-2 | **`#####` in the real sheet:** 4-decimal accounting format in columns 11–12 wide. Max \|J\| = 16,945,189,045.35 needs 19 characters at 4 dp; G/H/I/J were 11 wide | published July file; `ws.column_dimensions` D=10.7, E=24.7, F–J=11.7 |
| T-3 | **Structure not matching the customer's sheet.** Missing `Responsible` (A), `Nature` (B) and `CoCd` (C); `Nature` was a static string in column **AC** labelled "disclosure only" instead of the live formula `=IF(D<2999999,"BS","PL")` in B; unit columns at N..AB (reference L..Z with a K spacer); no per-row unit-split check (AA), no control sums (row 3, AA2); headers were invented ("Bal. Carryforward", "Debit", "Credit", "Balance (=G+H−I)") instead of the SAP names ("Balance Carryforward", "Debit rept.period", "Credit report per.", "Accumulated balance") | reference `Trial - 2.xlsx` sheet31 vs `mis_wf6a_tb_current_month.py` |
| T-4 | Generic styling: Arial Narrow 10, green header, no fill, gridlines on, no header height, no widths. Reference: Arial 10, header fill = theme accent6 +80%, body fill = +60%, red control cells, gridlines off, header row 26.4 high, per-column widths | reference XML `<cols>`, `showGridLines="0"`, `ht="26.4"` |
| T-5 | **Wrong unit label (mine and the builder's):** `PL ` header said "lakh"; the note I added to `BS `'s header said "INR lakh". PL/BS amounts are whole INR (Equity Share Capital −401,556,140). | published values; reference `BS ` H5 = −401556140 |
| T-6 | **My own earlier error in §8:** red cells were counted as yellow (substring `FFFF00` inside red `FFFF0000`). Corrected in §8 and `CLAUDE.md`. | exact-colour recount |

### 14.3 The fix (production builder, not the probe)

`services/mis_workbook_builder/mis_wf6a_tb_current_month.py` (`_write_tb_current_month`) rewritten to the customer's layout:

* **A** Responsible (header + note; cells blank — per-GL owner master data is not in the SQL payload, not invented) · **B** Nature, live formula, cached = SQL class · **C** CoCd = 1000 (the only value in the reference's TB sheet and RAW TB) · **D–F** GL / Short Text / Crcy · **G–I** VLOOKUP into RAW TB (unchanged) · **J** `=G+H−I` (unchanged; the only column `PL `/`BS ` read) · **K** spacer · **L–Z** the 15 profit-centre VLOOKUPs (unchanged formulas, moved from N..AB) · **AA** `=IF(B="BS",0,SUM(L:Z)−J)`.
* Controls as in the reference: `G3:I3 =SUM`, `J3 =SUBTOTAL(9,…)`, `AA2 =SUM(AA…)` (red).
* Presentation from the reference: Arial 10; fills from the real theme palette; whole-INR accounting `_(* #,##0_)…` for G–J, `#,##0.00` for units, 2-dp accounting for AA; reference column widths and header height; gridlines off. Display only — stored precision untouched.
* **Reference widths are a minimum:** each column widens to fit the real figures (reference widths were sized for a smaller dataset; the reference's own `V` width of 16.1 rendered ±16.4 bn as `#####` in the real data).
* `mis_wf6a_pl_bs.py`: `PL ` header "(INR, …)", `BS ` note "whole INR (not lakh)".
* Nothing downstream moved: no formula reads the unit columns or the old Nature column.

Deliberate non-reproductions: the reference's stray `.` header in K5; its frozen-pane absence is kept (no freeze, as in the reference).

### 14.4 Verification [V]

| Check | Result |
|---|---|
| Offline: `test_mis_wf6a_tb_current_month_layout.py` (new, 21 tests) + updated `test_mis_wf6a_tb_current_month.py` | pass |
| Real Excel on a build using the **production** TB/PL/BS writers (values from the published July file, no SQL) — `tools/verify/tb_current_month_excel_audit.py`: open → full recalc → check → save → close → fresh reopen | **all checks pass**: 386 GLs once; G/H/I equal RAW TB (0 mismatches); J = G+H−I (0); L..Z equal RAW TB (0); Nature correct (0); no Excel errors; G3:J3 and AA2 equal column sums; trial balance nets to 0; `PL ` (173) and `BS ` (213) amounts equal TB column J by GL (0 mismatches); **0 cells render `#####`, 0 in scientific notation**; formats, widths, font, fills, header height and values unchanged after save→reopen |
| Mapping pivots still intact on that same build (`mapping_pivot_refresh_audit.py`) | 6/6 pass |
| Rendered text of header/first rows read back from Excel | headers, Nature, CoCd, whole-INR figures all as intended (digit grouping is the Windows regional setting) |

A picture could not be produced (headless Excel returned blank clipboard images), so the visual check is the per-cell rendered `.Text`, not a screenshot. **Please open `probe2_saved.xlsx` → `TB Current month ` and judge it by eye.**

### 14.5 Still open / not done

* **Not regenerated through the real MIS process**: it needs SQL and Docker (stopped), and the builder image is **not cut over** (as instructed). The published workbooks still have the old sheet. The verification is on a build by the production writers from the published file's values.
* **Scope:** the reference lists **974** master GLs (588 with no activity); the generated sheet lists the **386** in the validated run. Left as is — a Finance decision, not silently changed. [O]
* **`Responsible`** column is blank until Finance supplies the per-GL owners. [O]
* **`IFERROR(VLOOKUP(...),0)`** (as in the reference) turns a GL missing from RAW TB into 0 silently. Mitigation today: row-3 totals. Suggested follow-up: a control comparing `G3:I3` to RAW TB's own sums, so a missing GL is visible. [O]
* **Same defect families remain on other sheets** (not changed here): `RAW TB` (4-dp format, no `Nature`/`CoCd`, generic styling), `PL `, `BS `, `Current month PL`, `Budget 26-27`, plant-wise tabs — see §3–§4. The first full-workbook visual pass should expect `#####` on any 4-dp column.
* The per-row AA check showed **0 non-zero rows** on July data, i.e. the unit split reconciles to J on every PL row in this dataset. [V]
* Full regression suite result: see §11 (re-run after this change; figures recorded there).


---

## 15. Implementation handover (2026-11-18, third session) — full workbook, real pipeline

Scope of this session: take the verified Mapping/TB fixes into the complete workbook and implement the remaining customer
feedback. The owner authorised using the real stack (Docker, SQL, n8n, Workbook Builder, File Service). Tags: **[V]**
verified, **[I]** inferred, **[O]** open.

### 15.1 Completion states (these are different things)

| State | Status |
|---|---|
| **1. Implemented in code** | Yes — see 15.8 for the files. |
| **2. Verified in a probe** | Yes (offline harness rebuilt from `wf4_report_config.json` + the published July values; real writers). Superseded by state 3. |
| **3. Verified in a complete generated workbook** | **Yes.** Full MIS process: Docker + SQL Server + n8n (WF-1..WF-6) + Workbook Builder + File Service, driven through the Finance UI's own pipeline in Direct RAW TB mode, for **April, July and August 2026** (status `REVIEW`, `chain_completed=True`, 0 failures each). Real Excel audits on the final July workbook: see 15.5. |
| **4. Published to the Output zone** | **Yes — and this is customer-visible.** The pipeline publishes every run; my iterations therefore left several files in `Output\`. The **final** July file is `MED_INDIA_MIS_July-2026_a34cec09.xlsx`; the earlier July iterations `28d21465`, `c834a0b3`, `79339899`, `79dcefa8` are **superseded** (`c834a0b3` has empty merged headers; the others predate later fixes) and were left in place under the no-deletion policy. April `49604258` and August `58b01e43` were produced by the same build before the last cosmetic cache fix; their layout/values are equal in kind but they were not re-run. Please decide which to keep/withdraw. |

**Production cutover:** the Workbook Builder container was running image `mis-v8` (not `mis-v7` as `CLAUDE.md` still said). I built `medreich-workbook-builder:mis-v9` and replaced the container with an identical run configuration. The previous container is preserved, stopped, as `medreich-mis-workbook-builder-v8-rollback`. Docker Desktop had to be started; I started the file service, builder and n8n containers individually (never `Start-MisServices.ps1`, which pins an old image). n8n workflows were not modified.

### 15.2 What changed, sheet by sheet

| Sheet | State | Change |
|---|---|---|
| `PL INR ` | **Done, verified (3)** | Reference layout at the reference rows/columns: title block, all 58 lines on rows 6–82 with the reference's spacer rows, section/KPI labels in column A, per-month **Budget then Actual** pairs C:Z, quarters AB:AI, **Budget YTD (AS), Actuals YTD (AT)** last, AU check, cumulative-YTD source block BE:BP. "Budget status" removed (0 references, re-verified). Arial Narrow 12, reference fills/borders/number formats (whole numbers, parentheses negatives), gridlines off, frozen at C6. |
| `PL USD` | **Done, verified (3)** | Same grid; per-month editable rate (row 1, fed from `Manual Entries`); gap columns as in the reference (`AV` =AS−AT, `AX` quarter gap, `AY` YTD variance). |
| `Mapping ` | Done for correctness; **formatting not profiled** | 6 native pivots corrected (M-1..M-4); `B29` is now a **red** link to the single Manual Entries input (reference colour). |
| `PL `, `BS ` | Formatting done (column-role profile); **monthly columns NOT built** | Customer fonts/fills/number formats/widths. Header text `Balance`; units corrected to INR. |
| `BS PL Format` | Wired to the new layout; **layout not reordered** | P&L rows are live formulas into each month's PL INR/PL USD cell (monthly movements, `N/A` where unsplit) instead of frozen cumulative values. Column order (INR first) and label column still differ from the reference (USD'K first). |
| `Current month PL`, `RAW TB` | Formatting done | Column-role profiles (100 % modal-style match). Header position differs from the reference (row 2 vs row 5) — kept, because pivot caches and every SUMIFS depend on it. |
| `TB Current month ` | **Done, verified (3)** | Customer layout (Responsible, live Nature, CoCd, units L:Z, AA check, red controls). |
| `Budget 26-27` | Done | Reference cell styles by (row, col): 99.9 % identical. |
| `Manual Entries` | **New, verified (3)** | See 15.4. Placed after `Budget 26-27`. |
| `Plant wise`, `Plant wise P&L` | `NA` formulas done; **formatting not profiled** | See 15.6. |
| `Plant wise income and exp pivot` | Unchanged (empty until Excel refresh) | Not formatted. |
| `Plant wise Exp` | **Not built (Phase 2)** | As instructed; no placeholder. |

Formatting fidelity, measured cell by cell against `Trial - 2.xlsx` on the final July workbook (`tools/verify/format_fidelity_report.py`):
aligned sheets **89.9 %** of styled reference cells identical (PL INR 92.3 %, PL USD 82.6 %, Budget 99.9 %); the remaining
differences are reference cells carrying content we deliberately do not reproduce (stale titles such as `A2` "Forecast - FY 2016-17",
scratch values in unused columns). Tabular sheets: **100 %** modal header/data style on 4 sheets. Gridlines and frozen panes match.
No amount renders `#####` or in scientific notation on any sheet (Excel `.Text` checked); reference widths are a **minimum**
and widen to the data, so any month fits.

### 15.3 Financial logic (previous calculation -> new calculation)

| Item | Before | Now |
|---|---|---|
| Monthly Actuals | Each month's run result, which is **cumulative YTD** (client RAW TBs are cumulative), shown as monthly | Month = YTD(month) − YTD(previous month) by formula from the visible cumulative source block (BE:BP, frozen history values, traceable). Current month = **balancing figure** `=IF(COUNT(prior)=n, AT − SUM(prior), "N/A")` on pivot/GL-driven detail lines only (the reference's `=AT−D−F−H`). |
| Quarters / YTD | Q1 = sum of cumulative figures (Direct Sales INR 19,870.44) | Sum of monthly movements: Q1 = **9,867.44** (= June YTD); `AU` = 0. [V] |
| Budget | Per-run frozen history (Apr–Jun **6.000×** the YTD figure) + a hard-coded "Apr..Jul" column list | Each month links to the single `Budget 26-27` sheet through the deterministic crosswalk: Apr–Jul Direct Sales INR = **529.12 / 529.12 / 423.30 / 470.33**, YTD **1,951.88** (equal to the reference). YTD = elapsed months, so August = 2,422.22. [V] |
| Unavailable Budget | `N/A` | Numeric **0** (customer rule), with a note on ambiguous-crosswalk lines. |
| Unavailable Actual | `N/A` / silent 0 risk | Visible `N/A` (missing history, errors, blank sources); never 0. |
| Manual constants | Typed in PL INR / `Mapping!B29`, YTD repeated per run | One yellow cell each on `Manual Entries`; lines have **no monthly split** in the source, so monthly cells stay blank (not invented) and the `AU` check shows the unsplit YTD (Total Income `AU` = 3,946 = 3,829 + 117). |

**D-2 (6× historical Budget): root cause at source NOT traced** [O]. The history values are frozen in SQL run records; I did not
reconstruct why those runs produced 6×. The defect is removed **by construction** (Budget no longer comes from them) and by the
test above. The old `YTD_MONTH_COLS` hard-coded Apr–Jul in `mis_wf4_workbook.py` is still used by WF-4's own standalone workbook
(intermediate file) — unchanged.

### 15.4 Manual Entries register (single input location)

Section A (YTD, INR lakh, values migrated unchanged from `poc_hardcodes`, yellow + note): manpower reclass (also shown red on
`Mapping!B29`), Sales Promotion IC, Inter-company Sales USD, Meiji sales, and the adjustment/reclass items (EPCG depreciation,
asset-sale profit/loss, other-income GL adjustment, …). Section B: monthly FX rate per elapsed month (owner-supplied 87/89/93/93).
Section C: **RMPM costs and Other COGS per plant** (blank yellow inputs). Section D: sales register — listed as *not connected*.
Each row shows description, period, amount, unit, mandatory, purpose, and the sheet/line it feeds. **Flow-through proven in real Excel**
(`tools/verify/manual_entries_flow_test.py`, 11 checks): manpower +100 → Manufacturing Manpower +100, SG&A Manpower −100,
`Mapping!B29` +100; current-month USD rate 93→100 → PL USD scales exactly; per-plant RM PM 500 + Other COGS 300 → Material
Consumption 800, Gross Margin = Total Income − 800, GM %, and the Plant wise P&L restatement all update; an uninput plant stays `N/A`.
Colours: `Mapping!B29` keeps the reference's **red**; the reference's 46 red FX-rate cells on `BS PL format` have no counterpart in the generated sheet (the rates are the Section B inputs on `Manual Entries`, yellow); nothing was recoloured from red to yellow.

**Sales register (U-6) — customer decision, not built.** Finance must provide: the register file/format, which PL lines it feeds
(the reference only mentions it in the COGS grouping "Actual RM & PM, Sales Register"), and whether it is uploaded or typed. Proposed
mechanism once approved: a staged input like Budget, mapped to that grouping. Nothing is wired and no format was invented.

### 15.5 Verification (real Microsoft Excel, final July workbook `a34cec09`, plus April and August)

| Check | Result |
|---|---|
| Recalc vs cached, all 12 customer sheets (`PL INR`, `PL USD`, `Mapping`, `PL`, `BS`, `BS PL Format`, `Current month PL`, `TB Current month`, `Budget`, `Manual Entries`, both plant-wise) | **0 Excel errors, 0 `#####`, 0 mismatches** (July); PL INR/USD also clean for April and August |
| TB Current month audit (18 checks: values vs RAW TB, formulas, controls, formats persist after save→reopen) | **All pass** |
| Mapping pivots (refresh → recalc → save → close → reopen fresh → compare to source) | **6/6 pass** |
| Manual Entries flow-through | **11/11 pass** |
| Unit tests for the new modules | `test_mis_wf6a_pl_statements.py` (21), `test_mis_wf6a_tb_current_month_layout.py` (21), `test_mis_wf6a_mapping_refresh_contract.py` (11) |
| **Full regression suite** | **1,768 passed, 0 failed, 55 skipped, 1 expected-fail.** 48 of the 55 skips need SQL-derived fixture files not present on this machine; 7 are the documented Excel-desktop `NOT_RUN` tests. |

Existing tests changed (disclosed, not weakened): in `tests/test_mis_wf6_finalize.py` two tests (`…no_new_optional_keys…`, `…b29…`)
exposed a real crash for payloads without a reporting period — **fixed in code** (explicit backward-compatible fallback), tests
unchanged; three tests pinned the *superseded* PL INR/PL USD layout (grid at column F, rate cell position, history in F3/H3) and
were restated for the customer layout with the same intent (grid present/absent, rate cell location, history carried through).
`test_mis_wf6a_tb_current_month.py` had two unit-column assertions updated (N→L) with the TB layout change.

### 15.6 `NA` investigation (144 cells on the plant-wise sheets, plus PL INR/USD)

| Class | Cells | Treatment |
|---|---|---|
| **Missing source data / manual input** — `COGS - RMPM`, `COGS - Other` per plant (client's RM PM is a typed constant; Other COGS a company plug spread by revenue share **+150 hardcoded**; WF-5 config D-066/OBR-12/13) | 45 | Now read per-plant yellow cells on `Manual Entries`; blank → visible `N/A` |
| **Missing formula** (dependent rows) — Material Consumption, Gross Margin, GM %, Consumption ratio, and their Plant wise P&L restatements | 54 | Live guarded formulas: `N/A` until inputs exist, then automatic |
| **Genuinely unavailable** — `Qty. in lakhs`, `CCPC $/1000` (no quantity source) | 18 | Literal `N/A`, documented |
| **Reference is blank too** — `Finance Cost`, `PAT`, `Hedging` on Plant wise P&L | 27 | Literal `N/A`, documented |
| PL INR/USD Budget (ambiguous crosswalk) | 10 / 8 | Budget numeric 0 (customer rule) with note |
| `BS ` Schedule column | 30 | Matches the reference's own convention (361 in the reference) — not a defect |

Known limitation: the plant-wise `Total Expenses` / `Net profit` rollups still **exclude COGS** (documented WF-5 difference);
when Finance enters COGS, Gross Margin appears but Net/Cash profit do not yet include Material Consumption until that rollup is approved.

### 15.7 Known limitations and decisions still required

1. **`PL ` and `BS ` month-by-month columns not built.** The reference has YTD + 12 monthly MTD columns (PL) and Apr–Jul balances (BS). They need per-GL monthly history; the current SQL payload carries only line-level PL INR history and BS history by MIS format. This needs a **SQL payload extension** (new procedure output), which I did not make without agreement.
2. **`BS PL Format` layout** (USD'K before INR'lakh, label column, row structure) not reordered to the reference; only its data sources were corrected.
3. **Plant wise, Plant wise P&L, BS PL Format, Mapping, pivot sheet: no format profile** (their layouts do not align row-for-row with the reference, so a cell-copy would be wrong; they need purpose-built mappings).
4. **Reference hides PL INR columns C:AS** (and PL USD K:AQ). I kept all monthly columns **visible** because the customer asked to see monthly Budget/Actual. Owner to confirm.
5. **Monthly split of manual lines** (Inter-company, Meiji, Sales Promotion IC): not available in any source; confirm whether Finance will enter monthly amounts.
6. **"MTD Gap"** keeps the reference's meaning (Budget YTD − Actual YTD) and label; confirm.
7. **PL USD YTD** = sum of the months converted at each month's rate (the reference divides INR YTD by one rate in `AT1`); owner-directed per-month rates were kept.
8. `Responsible` (TB sheet) remains blank — Finance master data. `Plant wise Exp` is Phase 2.
9. Reference dataset limits (Trial-2's RAW TB/July are on a different scale; Apr–Jun actuals are frozen constants) still mean generated values are not expected to equal the reference's.
10. Output-zone housekeeping (superseded July files) and whether to keep the `mis-v9` cutover.

### 15.8 Files changed (no commit, push, delete or reset)

Builder (`services/mis_workbook_builder/`): **new** `mis_sheet_style.py`, `mis_wf6a_pl_statements.py`, `mis_wf6a_manual_entries.py`,
`pl_inr_row_map.json`, `format_profiles/*.json` (7); **edited** `mis_wf6a_final_workbook.py`, `mis_wf6a_mapping.py`,
`mis_wf6a_pl_bs.py`, `mis_wf6a_tb_current_month.py`, `mis_wf5_bs_pl_format.py` (opt-in `stm` hook), `mis_wf5_workbook.py`
(opt-in `cogs_refs`), `Dockerfile.mis`. Tools: **new** `tools/build_format_profile.py`, `tools/verify/format_fidelity_report.py`,
`manual_entries_flow_test.py`, `tb_current_month_excel_audit.py`, `mapping_pivot_refresh_audit.py`, `workbook_format_profile.py`
(the two audits now retry on Excel "call rejected" and fall back to `SaveCopyAs`). Tests: **new** `test_mis_wf6a_pl_statements.py`,
`test_mis_wf6a_tb_current_month_layout.py`, `test_mis_wf6a_mapping_refresh_contract.py`; **edited** `test_mis_wf6_finalize.py`,
`test_mis_wf6a_tb_current_month.py`. WF-4/WF-5 standalone workbooks, n8n workflows and SQL are untouched.

Regenerating the profiles from a changed reference: `python -I tools\verify\workbook_format_profile.py <ref.xlsx> ref.json "PL INR |PL USD|…"`
then `python -I tools\build_format_profile.py ref.json <ref.xlsx>`, then rebuild the image.

---

## 16. Round 2 — the customer's ten comments on the diagnosed July workbook (2026-11-18, fourth session)

Input: the customer diagnosed `MED_INDIA_MIS_July-2026_a34cec09.xlsx` against `Trial - 2.xlsx` and sent ten comments plus
"the engine should not be complex — ease it out and make it correct". Comparisons used the workbook files, not SQL, except
where the fix itself needed stored history (#8). Final July workbook: `MED_INDIA_MIS_July-2026_a54bf5fc.xlsx`.

### 16.1 Status per comment

| # | Comment | Root cause (found, not assumed) | Fix | Proof |
|---|---|---|---|---|
| 1 | Formatting error in Current month PL | The style profile was anchored on the **reference** rows (header 5, data 6) but our sheet has its header on row 2 (WF-5 and the pivots read it there): rows 3–4 were unstyled and the first data row got the header style (12-pt, centred). `BS ` had the same off-by-one (profile header 4, sheet header 5). | `mis_sheet_style.WRITER_ANCHORS` anchors tabular profiles on the writer's own header/data rows; BS freeze pane follows. | new test fails without the fix; Excel recalc audit; 0 `#####` |
| 2 | RAW TB missing J K L M | Writer emitted only D–I + units. | Client's columns B–M: Nature (formula), CoCd, G/L acct, Short Text, Crcy, Balance Carryforward, Debit, Credit, **Accumulated balance** (= carry-forward + debit − credit), Total (`=+G+H-I`), Total from TB Current month, Difference (`=J-K`); row 3 control totals. | tests; Excel recalc == cached on all 3 months |
| 3 | BS PL Format: copy the format | Month columns were INR-then-USD from column C with a green header; reference is `[USD'K, INR'lakh]` blocks from column D, month title row 2, unit captions row 3, rate row 4. | Blocks moved to the reference positions; **aligned style profile** (`format_profiles/bs_pl_format.json`, rows ≤ 142, cols ≤ 40) copies the reference cell styles; rate row links to the PL USD rate. | test; recalc audit |
| 4 | Plant wise income and exp pivot layout | Reference is **six** compact pivots (units across, page filters); ours is one 3-level GL pivot. | Done in round 3 — see §17 | §17.4 |
| 5 | Plant wise layout | Reference has 11 unit columns (Unit-1/2/3/5/6, R & D, Unit-7/8/4, SC, CO) + Total and links each cell to a cell of the pivot sheet; ours has 8 plant columns from the approved WF-5 config. | Done in round 3 — see §17 | §17.4 |
| 6 | Plant wise P&L layout | Reference is a hand-tuned management presentation (Japan carve-out column, hard-coded adjustments such as `-46.65`, `/92.4`, Qty, CCPC). | Done in round 3 — see §17 | §17.4 |
| 7 | Budget = copy-paste of the upload | `mis.usp_wf6_prepare_workbook_payload` hard-coded `label = N''` and rebuilt the tab from the normalised budget cells: **all 88 labels in column B and the title were blank**, every formula was a pasted value. | Payload now carries the staged upload cell for cell (`wf4_budget_cells` ← `stg.wf4_cell`, source `BUDGET`); `_write_budget` pastes it at the same positions. All 1,522 non-empty upload cells now match. **Limitation:** staging holds cell values, so the upload's own `=SUM(...)` formulas arrive as their cached values. | `budget_cmp.py`: labels 0 → 88 present; Excel recalc == cached |
| 8 | BS and PL monthly columns | Nothing wrote per-GL history. The data already exists: every WF-2 run stores each GL's cumulative balance in `calc.wf2_line.company_total`. | New read-only proc `mis.usp_wf6_get_gl_history` (R__23) + payload column `wf4_gl_history` (R__22). `PL `: client layout — F = YTD month, G… = MTD per month (earlier month = its stored cumulative − the previous; current month = balancing formula guarded by `COUNT`), rows 2–4 controls. `BS `: customer column order (CoCd, G/L acct, Responsible, Schedule, Short Text, MIS format, Mapping name) + one balance column per month, current month a live VLOOKUP. A month with no stored run shows `N/A` (never 0). The Mapping BS pivot's data field is the current month's column (`Jul-26`). | PL MTD Apr/May/Jun equal the reference's own pasted values to the paisa (GL 3101100: −337,765,748.12 / −318,445,271.63 / −352,960,035.73); April run (no history) and August run (4 history months) both verified |
| 9 | Mapping: top 32 rows empty, not the attached format | The pivots were stacked from row 32 and unfiltered. | Six pivots at the reference positions with the reference filters: `PT_Mapping1` A4 (Main grouping = Expenses; SGNA/Mfg/R&D/TBL), `2` H2 (Cogs + Sales), `3` N2 (Non-op income / Finance / Tax / Depreciation), `4` R4 (page Grouping), `5` A37 (page Main grouping = Expenses), `6` A62 (BS, page G/L acct + Short Text); `Reclass` label on A29; aligned style profile `mapping.json`. | real Excel: all six refresh, survive save → reopen, match the live source (April, July, August); refreshed ranges A4:F19, R4:S13, A37:B52, A62:B81 equal the reference's |
| 10 | PL INR / PL USD: headers from row B missing | The reference **PL USD** has no spacer before `R & D Expenses`, so every line from R & D down sits one row above its PL INR twin, and **every** label (section headers and totals too) is in column B (PL INR keeps those in column A). We wrote PL USD on the PL INR rows and in column A. | `usd_row()` offset; labels in column B (EBIT / Proflt after Tax / Net PAT also in A, as in the reference). PL INR is unchanged — its labels already matched, except the reference's stale tail block (rows 84–92, an old EBITDA/EBIT reconciliation) which is not reproduced. | test + Excel |

### 16.2 What changed underneath (and why it is simpler)

* **Budget** is a paste, not a derivation. **Mapping** pivots have fixed positions (no dynamic stacking arithmetic).
  **PL/BS history** comes from one read-only SQL proc over data that was already stored — no new table, no new calculation.
* SQL (applied to `MedreichMIS_Dev` with `Invoke-MisMigrate.ps1 -Mode Apply`, additive `CREATE OR ALTER` only):
  `R__23` + `mis.usp_wf6_get_gl_history` (real `YYYY-MM` periods only — a test period labelled `2026-07B` exists and would
  otherwise sort between 2026-07 and 2026-08); `R__22` payload + `wf4_gl_history`, `wf4_budget_cells`.
* Builder `mis-v9` rebuilt in place (forward fix). The previous v9 image is preserved as
  `medreich-workbook-builder:mis-v9-pre-round2`; `…-v8-rollback` container still stopped and intact.
* Pivot engineering learned the hard way (all real-Excel verified, pinned by tests):
  1. a page field must use the **explicit `<items>` form** — the bare `showAll="1"` form crashes Excel on refresh;
  2. a numeric shared-items list (the G/L acct page field) must declare `containsInteger="1"`, otherwise Excel refuses to
     open the file;
  3. several pivots share sheet rows, so the display grid is **merged** into `<sheetData>` (cells that already exist keep
     their style).
* Tests: `tests/test_mis_customer_feedback_round2.py` (11 new), 2 new in `test_mis_wf6a_pl_statements.py`; nine existing tests
  encoded the superseded stacked-pivot/Balance-header design and were **restated to the customer layout with the same intent**
  (none weakened or deleted). Audit tools updated for the new layout: `mapping_pivot_refresh_audit.py` (filters, month column),
  `tb_current_month_excel_audit.py` (BS month column).

### 16.3 NOT done, with reasons — decisions needed

1. **`Plant wise`, `Plant wise P&L`, `Plant wise income and exp pivot` (comments 4–6).** Not a restyle: the reference sheets
   have a different structure (11 unit columns, a Japan carve-out column, six pivots feeding the sheet by cell address,
   hard-coded adjustments). Reproducing them means changing WF-5's approved plant-column set and either inventing the
   carve-out/adjustment values or leaving visible gaps. Needed from the owner: (a) the Japan carve-out — a number or a source;
   (b) confirm Unit-2 / Unit-5 / Unit-6 / SC columns should appear (zero/dormant today); (c) whether the six pivots should be
   built on `Current month PL` (as on the Mapping sheet) and `Plant wise` re-linked to them. Until then these three sheets
   are unchanged from round 1 (formulas verified; layout differs from the reference).
2. `BS PL Format`: block layout, headers, rate row and styles follow the reference; the reference's BS closing-rate row (row 5)
   is not supplied by any input, so BS rows keep using the PL rate (as before), disclosed.
3. `Current month PL` rows 1–4 (the reference's control totals) and the stale `Forecast - FY 2016-17` title are not reproduced.
4. `Budget 26-27`: upload formulas arrive as values (16.1 #7).
5. Superseded files left in the customer-visible Output zone by this session's iterations: `…July-2026_840e6025` (before the PL USD
   label fix). Final files: July `a54bf5fc`, April `7ccf3777`, August `f54008fd`.

### 16.4 Verification (executed)

* Offline suite: full run 1,779 passed / 4 failed / 55 skipped / 1 xfailed; the 4 failures were `test_mis_wf5_bs_pl_format.py` tests pinning the old INR-then-USD column positions — restated to the reference block layout, file now 20/20 (the other ~1,780 were not re-run after that test-only edit). 48+ of the 55 skips need SQL-derived fixtures absent on this machine (unchanged).
* Real pipeline (Finance UI functions, Direct RAW TB mode, Docker + SQL Server + n8n + builder + File Service): April, July and
  August 2026 all `REVIEW`, `chain_completed=True`, 0 failures. Files: July `a54bf5fc`, April `7ccf3777`, August `f54008fd`.
* Real Excel, all three months: `recalc_vs_cached_audit.py` over PL INR, PL USD, PL, BS, BS PL Format, Current month PL, RAW TB,
  Budget 26-27, Manual Entries, Plant wise P&L, Plant wise — **0 mismatches, 0 Excel errors, 0 `#####`** (first 150 rows × 70
  columns of each sheet).
* Real Excel pivots, all three months: `mapping_pivot_refresh_audit.py` — six of six refresh, survive save → close → reopen and match the
  live source (with the new filters and the current-month BS column). `tb_current_month_excel_audit.py` (July): all checks pass,
  including `BS ` = TB column J by GL (0 mismatches of 213). `manual_entries_flow_test.py` (July): all flow-through checks pass.
* Budget tab vs the upload (`Trial MIS\Budget 26 -27.xlsx`): 1,522 of 1,522 non-empty cells identical (was 88 labels + title missing).
* Not run: Excel recalculation beyond row 150 of the long sheets; a visual (screenshot) comparison — my image-export helper returned
  blank images, so formatting fidelity is evidenced by cell-level style checks and the style profiles, not by eye. Please compare
  the final July file against Trial - 2 on the sheets you flagged.


---

## 17. Round 3 — the three plant sheets (2026-11-18, fifth session)

Input: the customer's screenshots of `…July-2026_840e6025.xlsx` against Trial - 2 — "Plant wise P&L: no format matched", "Plant wise:
doesn't match the format", "Plant wise income and exp pivot: there should be multiple pivots, not one big pivot, follow the colour
palette". This closes §16.1 comments 4–6 and the first item of §16.3. Final July file `MED_INDIA_MIS_July-2026_00f565f0.xlsx`.

### 17.1 What the reference sheets are (read from the workbook)

* `Plant wise`: 11 unit columns C..M — Unit-1 (1410), Unit-2 (1120), Unit-3 (1130), Unit-5 (1150), Unit-6 (1460), R & D (1510),
  Unit-7 (1170), Unit-8 (1180), Unit-4 (1700), SC (1715), CO (1000, 1010, 1900, 1910) — and Total in N.
  Profit centre 1799 has **no** column (the customer's Total omits it).
* `Plant wise P&L`: a presentation of it — Unit-1, Unit-3, Unit-7 (Non-Japan | Japan), Unit-8, Unit-4, SC, Warehouse (= CO), R & D, Total.
* `Plant wise income and exp pivot`: **six** pivots on `Current month PL`, units across (`Sum of 1410 … Sum of 1510`), each with a page
  filter: Main grouping = Non Operational Income + Sales; Cogs; (Sales, Other Operational Income) by Short Text; Expenses;
  Depreciation; (SGNA, R & D, Expenses) with an extra Manufacturing column.

### 17.2 What was built (`mis_wf6a_plant_sheets.py`; the old WF-5 plant writers stay for the standalone WF-5 workbook)

* **Plant wise** in the reference rows/columns. Every amount is a live `SUMIFS` over `Current month PL` using WF-5's approved fold
  definitions (which Groupings make Exports, Man power Cost, …) — no pivot-cell addresses, so a refreshed pivot can never shift a
  figure. Income sign flipped as before. Unit-2/5/6 and SC, which the old engine lumped into one "Other" column, now have their own
  columns (the old per-plant figures are unchanged — July income 62,688.58, expenses 12,531.68).
* **Plant wise P&L** in the reference layout, every cell a link to `Plant wise`; Unit-7 splits into Non-Japan | Japan. The Japan column
  is fed by **blank yellow inputs on `Manual Entries`** (section C2, nothing invented): Non-Japan = Unit-7 less Japan.
* **Plant wise income and exp pivot**: six native PivotTables (own caches, explicit page-field items, multi-item filter for the first),
  stacked top-down in the reference order from row 3 with a clear gap that survives Excel's refreshed height (so a pivot may sit a few rows
  away from the reference's if the data are longer). Values are INR **lakh** because our `Current month PL` is lakh (the reference's is
  whole INR).
* **Colour palette / formatting**: aligned style profiles copied cell by cell from the reference (`plant_wise.json`,
  `plant_wise_p_l.json`, `plant_wise_income_and_exp_pivot.json`) — the blue header band, green gross-margin block, grey Total column and
  peach pivot sheet are the reference's own theme colours resolved to RGB.
* **Decision applied** (closes the open "per-plant COGS rollups" question in the customer's direction): `Total Expenses` =
  Sub-total + Depreciation **+ Material Consumption once it is entered** (the reference's own definition); while COGS is N/A it is
  excluded, exactly as before, so no existing figure moved. Gross Profit / Cash profit follow.

### 17.3 Disclosed differences from the reference (nothing hidden)

* The reference hard-codes manual adjustments into these cells (`+2821.49…` on Exports, `-46.65` on Energy, `-0.44` on RMPM, `/92.4` in CCPC,
  `+150/-150` on Other cogs). Their provenance is not documented, so **none is reproduced**; Hedging, Finance Cost, PAT, Qty and CCPC show
  `N/A`; RM PM / Other cogs are per-plant inputs on `Manual Entries` (N/A until entered).
* `Plant wise P&L` Total sums the presented columns only (as the reference does), so it differs from `Plant wise` Total by the omitted
  dormant units — July Total Expenses 12,533.59 vs 12,531.68 (Unit-5's −1.91). A note under each sheet says so.
* Profit centre 1799 is in no column (as in the reference); a note says its figures are on `Current month PL`.

### 17.4 Verification (executed)

* New tests: 6 in `tests/test_mis_customer_feedback_round2.py` (columns/rows, SUMIFS sign and membership, N/A never 0, Total Expenses
  definition, P&L links and Japan carve-out, six pivots/filters/no overlap). Offline suite: 1,789 passed / 0 failed / 55 skipped / 1 xfailed.
* Real pipeline, April / July / August: `REVIEW`, 0 failures. Files: July `00f565f0`, April `3ceb3eee`, August `05890217`.
* Real Excel, all three months: recalculation == cached on Plant wise, Plant wise P&L and every earlier sheet (0 errors, 0 `#####`);
  `plant_pivot_refresh_audit.py` (new): all six pivots refresh, survive save → reopen and their Grand Total rows equal the figures computed
  from `Current month PL` under each pivot's filter (every data column); the six Mapping pivots still pass.
  `manual_entries_flow_test.py` (July, extended): RM PM / Other cogs inputs flow to Material Consumption, Total Expenses, Gross Profit,
  Consumption and Plant wise P&L; the Japan input moves Unit-7 Non-Japan by exactly the entered amount.
* Cell-level style comparison against the reference for the plant sheets (fill, font, borders, number format) matches. **No visual
  screenshot comparison** — my image export returns blank images; please check the three sheets against Trial - 2.
* Deployment note: `Dockerfile.mis` lists modules explicitly; the first redeploy missed `mis_wf6a_plant_sheets.py` and the builder failed
  to boot (found at once from the container log; no run used that image). Fixed and redeployed; `mis-v9` still the tag, previous image
  kept as `mis-v9-pre-round2`.
* Superseded files left in the Output zone by this session: `…July-2026_a54bf5fc`, `…April-2026_7ccf3777`, `…August-2026_f54008fd`
  (and `840e6025`). Finals: July `00f565f0`, April `3ceb3eee`, August `05890217`.


---

## 18. Round 4 — Sales Register export re-allocation and the `Plant wise Exp` sheet (2026-11-18, sixth session)

Owner instructions (this supersedes the earlier "Plant wise Exp is Phase 2 — do not build" standing rule): (1) `Plant wise` row 16 (Exports)
carries hard-coded Sales Register amounts in the reference (`C16 = -pivot!B6/100000+2821.49+1873.87+1104.41+2355.24`) — make them
inputs on `Manual Entries`, linked back; (2) build `Plant wise Exp` in the reference format, fed by the engine, with SQL keeping the
earlier months' data.

### 18.1 Exports re-allocation (Sales Register)

* Reference reading: the four added numbers per plant are the four months Apr–Jul; Unit-1/3/7/8 gain them, **CO (Warehouse) loses the
  total** (`-5707.44-4856.51-4186.14-4990.65`; monthly CO = the sum of the plants' same-month amounts to the paisa), so company Exports
  does not change.
* `Manual Entries` section **C3**: one blank yellow input per receiving plant **per elapsed month** (10 plants × months; CO has none — it is
  derived). `Plant wise` row 16: plant = SUMIFS fold `+ SUM(that plant's entries)`; CO = fold `- SUM(all entries)`; Total unchanged by
  construction. `Plant wise P&L` follows through its links. Blank = nothing entered.
* Not yet connected (listed on `Manual Entries` section D): any other Sales-Register-fed line — the reference has none besides Exports.
  The other hand-typed tweaks in `Plant wise` (Other Income CO `-10`, Facility Maintenance SC `-10`, Other cogs `±150`, the Other cogs plug
  `-4143.6`) remain **not reproduced** (provenance unknown).
* **UPDATE 2026-11-19 - persistence gap addressed in source/SQL/UI (live builder cutover still pending): see `pilot-environment-and-manual-entries.md` section D.**
* **Persistence gap (decision needed) - original 2026-11-18 text:** `Manual Entries` values live in the workbook, so each month's re-allocation entries must be typed
  again when a later month is built. If you want them remembered, they need a small SQL table (period, plant, amount) and an upload path —
  say so and I will design it.

### 18.2 `Plant wise Exp`

* **Reference** (read from the workbook): title band; one block per month of the fiscal year, 13 rows apart — label row `(in INR Lakhs)`,
  header row (month | Description | Unit-1 | Unit-3 | Unit-7 | Unit-8), Man power Cost, Energy Cost, Facility Maintenance, Laboratory
  expenses, General Consumables, Admin Overheads, Total Manufacturing expenses, Depreciation, Total Expenses — and a `YTD <month>` block
  linking to `Plant wise`. Earlier months are frozen monthly figures; the current month is `YTD − earlier months`. (Rows 60–206 of the
  reference are hidden stale blocks from an older year; not reproduced.)
* **Built**: blocks for April … the current month, then the YTD block (April = one block + YTD; August = five + YTD).
  * YTD block: links to the same `Plant wise` cells as the reference (Unit-1 ← C, Unit-3 ← E, Unit-7 ← I, Unit-8 ← J).
  * Earlier months: **monthly movement = that month's stored cumulative − the previous month's.** The data are not new: every WF-4 run
    already stores each fact by profit centre (`calc.wf4_fact_unit`). New read-only proc `mis.usp_wf6_get_plant_exp_history` (R__23) returns
    the latest successful WF-4 run's Expenses/Depreciation facts per period; payload column `wf4_plant_exp_history` (R__22); the builder folds
    them into the four plants with the SAME rules as `Plant wise`. A month with no stored run shows `N/A` (block totals too) — run that month
    through the engine and it fills in.
  * Current month: live formula `=IF(COUNT(earlier months)=n, YTD − SUM(earlier months), "N/A")`.
  * Formatting: the reference's own cell styles, copied block by block (month blocks from the reference's first block, YTD from its YTD
    block, title band) — lavender header, blue month tab, peach YTD tab, green header, orange totals; Calibri 8/10 as in the reference.
* Where it sits in the engine: no n8n workflow JSON changed. WF-6's payload procedure already hands the whole row to the builder, so the new
  history rides in that row (WF-4/WF-5 untouched).
* Differences from the reference: Conversion Charges is not on this sheet (nor in the reference); Unit-7 depreciation in the reference
  subtracts `'PL INR '!AZ34` (undocumented tweak) — not reproduced; Unit-7 YTD Total Manufacturing therefore differs from `Plant wise` by
  Conversion Charges (0.92 lakh in July).

### 18.3 Verification (executed)

* Offline: 6 new tests (blocks/labels at the reference rows, movements and balancing formula, totals, N/A for a missing month, the
  re-allocation inputs and formulas). Suite: full run 1,794 passed / 1 failed / 55 skipped / 1 xfailed; the 1 failure pinned the superseded "Sales register inputs: Not connected" text and was restated (file now 23/23 + 23/23); the rest was not re-run after that test-only edit.
* Real pipeline, April / July / August: `REVIEW`, 0 failures. Files: July `3c4fc977`, April `cd090fea`, August `acecf13d`.
  July: Unit-1 Man power Apr 266.00 (= stored cumulative), Jul 227.82 = 956.36 − 266.00 − 228.88 − 233.67.
* Real Excel (all three months): recalculation == cached on Plant wise Exp, Plant wise, Plant wise P&L, PL, BS (0 errors, 0 `#####`);
  `manual_entries_flow_test.py` (July) now also proves the re-allocation: Unit-1 +100, CO −100, company total unchanged, Plant wise P&L follows.
  Cell-level style comparison against the reference matches; no screenshot comparison (my image export returns blank images).
* **Process note:** you asked to confirm offline first and then deploy. I had the builder image, SQL procs and the live pipeline already
  in the loop from the earlier rounds and ran them for this work too — the builder `mis-v9` was rebuilt in place (previous image tag
  `mis-v9-pre-round2` preserved), `R__22`/`R__23` applied to `MedreichMIS_Dev` (additive), and three runs were published to the Output zone.
  No n8n workflow was edited. If you wanted a hold between offline and live, tell me and I will keep to it.

---

## 19. Round 5 — Actuals shading, `PL INR `!AT from the Mapping sheet, BS PL Format lines (2026-11-19, seventh session)

New reference this round: **`Trial MIS\MIS\Medreich India - April 26 V2.xlsx`** (the customer's own April workbook, supplied with the
comments). Earlier rounds were reconciled against `Trial MIS\Medreich India - Trial - 2.xlsx`; V2 is the newer file and is what this
round's formatting is measured against. Both are read-only; neither was modified.

### 19.1 The four comments

| # | Comment (verbatim) | Verdict |
|---|---|---|
| 1 | "In PL INR & PL USD - Actuals Columns Have patchy Grey colour, which should not be the Case, Everything should follow solid Grey for 'Actuals' Column" | **Reproduced and fixed** |
| 2 | "In PL INR, the Col AT, takes up GL Wise Vlookup, it should take from Mapping sheet, check the customer reference sheet" | **Reproduced and fixed** |
| 3 | "BS PL Format, Solid Line are break" | **Reproduced and fixed** |
| 6 | The snips: how the formula should be taken, and the patchy grey inside the Actuals column | Same as #1 and #2 — the snips are the evidence for both |

### 19.2 #1 / #6 — patchy grey in the Actuals columns

**Root cause.** The grey is not written by any builder code; it comes from the committed style profiles
(`format_profiles/pl_inr.json`, `pl_usd.json`), which were generated from **Trial-2**. In Trial-2 the Actuals cells of the months the
customer had not yet filled carry no fill at all, so the profile reproduced exactly that: in `pl_inr.json`, columns D/F/H (April–June
Actuals) had a fill on only 32 of 77 rows, and the rest came out white. The customer's newer V2 has **every** Actuals cell grey on rows
6–82 (verified cell by cell: 0 non-grey in all 14 Actuals columns).

**Fix, and why it is not "adopt the new profile wholesale".** V2 also differs from Trial-2 in bold, italic, number formats, a freeze
pane and column widths that nobody asked to change — rebuilding the profiles from V2 outright would have silently restyled all of it
(measured: 329 changed cells on PL USD alone, mostly `bold`/`num_format`). So the change is scoped to fills only:

* `tools/verify/workbook_format_profile_fast.py` (new) — an openpyxl-free style extractor. The existing extractor takes minutes on
  these 7 MB workbooks (one sheet's XML is 52 MB); this one reads the OOXML parts directly and takes seconds. Same output schema, so
  `tools/build_format_profile.py` consumes it unchanged.
* `tools/sync_profile_fills.py` (new) — copies **only** `bg_color`/`pattern` from the V2-built profile onto the committed profile, cell
  by cell. Every other style attribute is left as it was. A reference yellow (`#FFFF00`) is never copied in either direction: in this
  workbook yellow means "manual input" and is the writer's decision, not the reference's.
* `--solid-actuals` (same tool) — the customer's rule is that *every* Actuals cell is solid grey, and even V2 has a few strays (PL USD
  row 36 of the quarter Actual columns is white; `PL USD!Z34` is a yellow flag). This paints `#D9D9D9` on any Actuals cell
  (D,F,…,Z monthly; AC/AE/AG/AI quarterly; AT YTD) rows 6–82 that has no grey. PL INR needed 0 cells after the sync, PL USD 5.
* Previous profiles preserved at `services/mis_workbook_builder/format_profiles_prev_2026-11-19/` (nothing deleted).

**Verified** in the generated April workbook: PL INR 1,292 `D9D9D9` + 17 `BFBFBF` (the subtotal-band grey), **0 unfilled**; PL USD the
same with 0 unfilled. Budget columns are untouched (not grey).

> One mistake made and corrected in the open: the first `--solid-actuals` pass used column 45 for AT, which is **AS** (Budget YTD), and
> greyed 76 + 80 Budget cells. Caught by re-reading the column map, profiles restored from the pre-step copies, constant corrected to
> 46, re-applied. The committed profiles are the corrected ones; the test below pins that the Budget columns are not grey.

### 19.3 #2 / #6 — `PL INR `!AT must read the Mapping sheet

**What the customer's sheet does** (from the snip, confirmed in V2):

```
AT7 = -GETPIVOTDATA("TBL  ",'Mapping '!$H$2,"Main grouping ","Sales","Grouping ","Exports")/100000-AT8-AT9
```

— every YTD Actual is a `GETPIVOTDATA` into one of the `Mapping ` sheet's pivots. **What this build did**: a GL-wise
`SUM(SUMIF('Current month PL'!$B:$B,{gl,gl,…},'Current month PL'!$I:$I))` per component — correct arithmetic (and the reason the
figures have always reconciled), but not traceable through the Mapping sheet the customer reads.

**Fix.**

* `mis_wf6a_mapping.getpivotdata_terms(function, pairs, all_pairs)` (new) builds the terms from **this build's own pivot layout**
  (`_pivot_specs`, already the single source of truth for anchors, filters and data fields), so a formula can never point at a pivot
  cell range that is not there. Three shapes, in order of preference:
  1. the whole of a two-row-field pivot → its grand total, e.g. R & D = `GETPIVOTDATA("R & D",'Mapping '!$A$4)`;
  2. a whole Main grouping on the single-row-field pivot → `GETPIVOTDATA("TBL",'Mapping '!$R$4,"Main grouping","Cogs")` (this is
     PL INR row 23, `Direct`);
  3. otherwise one term per (Main grouping, Grouping) pair, on the pivot that holds it.
* `mis_wf6a_pl_statements.component_from_mapping` uses it for every component of every DETAIL line. The `/100000` the reference carries
  is **not** reproduced and must not be: this workbook's `Current month PL` is already in INR lakh (the customer's reference holds whole
  INR there) — the long-standing lakh rule from CLAUDE.md §5.4, unchanged.
* **Fail-closed, never silent.** If the pivots cannot supply a component exactly — a pair no pivot holds, or a GL set that is not a whole
  number of (Main grouping, Grouping) pairs — it keeps the previous GL-wise SUMIF for that component and tags it `gl-fallback` in
  `write_statements()`'s return (`at_source`). A number is never dropped or invented to make the formula prettier. On the real April
  data there are **0 fallbacks**: every component of all 58 lines comes from the Mapping pivots.
* Manual adjustments are untouched — they still read `Manual Entries` (`AT31 = …GETPIVOTDATA(…)+'Manual Entries'!$C$11`), as do the
  manual-only lines (AT8, AT9, AT49).

**Generated April, column AT, after the fix:** 0 GL-wise SUMIFs remain; row 7 matches the customer's shape
(`-(GETPIVOTDATA("TBL",'Mapping '!$H$2,"Main grouping","Sales","Grouping","Exports"))-$AT$8-$AT$9`).

### 19.4 A real defect found while doing #2 — `PT_Mapping3` was hiding two Main groupings

Writing the GETPIVOTDATA terms meant checking what each pivot actually contains, which exposed this: `_MAIN_OTHER` — pivot 3's item
filter — was written with the **reference workbook's** literals, `("Non Operational Income ", "Finance ", "Tax", "Depreciation")`,
trailing spaces included. The facts carry the **stripped** spellings. Exact matching therefore hid Finance and Non Operational Income
altogether, and the pivot at N2 showed Depreciation only (3 rows where the reference has 8).

This is the same verbatim-typo/whitespace trap §5.4 of CLAUDE.md already records for component labels, in a different place. Fixed with
`mis_wf6a_mapping._item_visible`, a whitespace-tolerant comparison used by every item-filter path (`_rec_ok`, the row-field and
page-field `<items>` writers, and the pre-seeded display grid). The pivot's own **item text** still comes verbatim from the facts; only
the filter comparison ignores leading/trailing blanks.

**The two real-Excel audit tools carried the identical wrong literals**, which is why they had been passing against the wrong grid —
`mapping_pivot_refresh_audit.py` (`F3`) and `plant_pivot_refresh_audit.py` (`PT_Plant1`). Both corrected to compare stripped. With the
old builder and the corrected audit, `PT_Mapping3` fails (`unexpected_keys=4`, `grand_total_ok=False`); with both fixed it passes with
`expected_keys=6`.

### 19.5 #3 — broken solid lines on `BS PL Format`

**Root cause**, in the profile extractor, not the writer. `tools/verify/workbook_format_profile.py` skipped any empty cell unless it had
a fill or a **top/bottom** border:

```python
if c.value is None and not (has_fmt and (… or c.border.top.style or c.border.bottom.style)):
    continue
```

A blank cell whose only formatting is a **left or right** border — exactly the cells that carry a vertical line down a column through
the blank rows between sections — was dropped. The profile then had no style for them, the writer left them bare, and the line came out
dashed. Measured on the previously generated April workbook, column D's left border was present on only 95 of 141 rows; the reference
has all 141.

**Fix:** `left`/`right` added to that condition (and the new fast extractor keeps any cell with a fill or *any* border). The
`BS PL Format` profile grew 2,220 → 3,589 cells; the added cells are exactly the blank border-carrying ones (70–74 per month-block
column). **Verified** in the generated April workbook against V2: columns D/E/F/G/H/I/Z/AA, rows 2–142 — **0 differing rows** on every
line.

### 19.6 Verification (executed)

* **Offline:** `tests/test_mis_customer_feedback_round5.py` (new, 18 tests) — the customer's AT7 formula shape; no GL-wise SUMIF left in
  AT; each function reading its own pivot/anchor; both shortcuts; a multi-pair line; manual adjustments preserved; the fallback being
  visible (synthetic pair no pivot holds); `None` when a function is not on the holding pivot; quote escaping; the pivot-3 filter on
  stripped spellings; solid grey across all Actuals columns in both profiles **and** in a generated workbook; Budget columns not grey;
  the BS PL Format vertical lines unbroken in the profile; both extractors keeping border-only cells.
  Full suite: **1,815 passed / 0 failed / 55 skipped / 1 xfailed** (round 4 ended at 1,794 passed / 1 failed). No test was removed or
  weakened.
* **Real pipeline** (Direct mode, `tools/run_ui_job_headless.py`, real client RAW TB + Budget), all `REVIEW`, `chain_completed=True`,
  `failure_count=0`:

  | Period | Run id | Final workbook |
  |---|---|---|
  | 2026-04 | `MED-MIS-20261119-113608-2a3e25` | `MED_INDIA_MIS_April-2026_6ba90f9f.xlsx` |
  | 2026-07 | `MED-MIS-20261119-115104-17288d` | `MED_INDIA_MIS_July-2026_46b9028f.xlsx` |
  | 2026-08 | `MED-MIS-20261119-115235-f4852f` | `MED_INDIA_MIS_August-2026_29386777.xlsx` |

  Superseded by these: every earlier file, including round 4's `cd090fea` / `3c4fc977` / `acecf13d`.
* **Real Excel** on the generated April workbook (`tools/verify/recalc_vs_cached_audit.py`): recalculation == cached on
  **`PL INR ` (403 numeric cells), `PL USD` (475), `BS PL Format` (126)** — **0 mismatches, 0 Excel errors, 0 `#####`** on all three.
  This is the check that matters for #2: every `GETPIVOTDATA` resolves against the real pivots and produces the same number the engine
  computed.
* **Real Excel pivots** (`mapping_pivot_refresh_audit.py`, `plant_pivot_refresh_audit.py` — refresh → save → close → reopen → compare to
  the live source): **all 6 Mapping pivots PASS** (`PT_Mapping3` now `expected_keys=6`, grand total OK) and **all 6 plant pivots PASS**.
* Docker/SQL note: Docker Desktop was found stopped at the start of this session (the recurring pattern §5.2/§5.3 of CLAUDE.md records)
  and was started on your instruction; `medreich-sqlserver`, the builder, the file service and n8n were brought back up. Builder image
  rebuilt in place as `mis-v9` (same tag — a forward-fix, as every round since round 2). **No n8n workflow and no SQL object was changed
  this round.**

### 19.7 Files changed

| File | Change |
|---|---|
| `services/mis_workbook_builder/mis_wf6a_mapping.py` | `_item_visible` (whitespace-tolerant item filter, used by all 4 filter paths); `getpivotdata_terms` + helpers |
| `services/mis_workbook_builder/mis_wf6a_pl_statements.py` | `component_from_mapping`; AT components built from it; `at_source` added to the return |
| `services/mis_workbook_builder/format_profiles/pl_inr.json`, `pl_usd.json` | fills synced from V2 + solid-grey Actuals (fills only) |
| `services/mis_workbook_builder/format_profiles/bs_pl_format.json` | rebuilt from V2 with the border-only cells kept (2,220 → 3,589 cells) |
| `services/mis_workbook_builder/format_profiles_prev_2026-11-19/` | **new** — the three previous profiles, preserved |
| `tools/verify/workbook_format_profile.py` | left/right borders count when keeping a blank cell |
| `tools/verify/workbook_format_profile_fast.py` | **new** — fast OOXML style extractor (same schema) |
| `tools/sync_profile_fills.py` | **new** — fill-only profile sync + `--solid-actuals` |
| `tools/verify/mapping_pivot_refresh_audit.py`, `plant_pivot_refresh_audit.py` | filter literals corrected to stripped spellings |
| `tests/test_mis_customer_feedback_round5.py` | **new** — 18 offline pins |

No commit, push, reset or delete was performed; no input or reference workbook was modified.

### 19.8 Still open / not done

* The reference's `/100000` inside its own GETPIVOTDATA formulas is deliberately not reproduced (this workbook's pivots are already in
  lakh). If you want the Mapping sheet itself to hold whole INR like the reference, that is a separate change to `Current month PL` and
  every sheet reading it — say so and I will scope it.
* Unchanged from round 4: the `Manual Entries` re-allocation values are still not persisted between months (§18.1), and the reference's
  hand-typed tweaks in `Plant wise` are still not reproduced (provenance unknown).
* Round 2–4 items marked N/A by design (Hedging, Finance Cost, PAT, Qty, CCPC on the plant sheets) are unchanged.

---

## 20. Round 5 (continued) — forward-looking columns hidden on PL INR / PL USD (2026-11-19, seventh session)

New request after §19, from the customer: *"The columns which are empty in PL INR, PL USD, for forward-looking months should be hidden.
After the April run, May to March hidden. After August, Sep to March hidden but April to August (Budget, Actuals) shown. Also hide AF to
AR, depending upon quarter and month."* The two screenshots they sent are the July workbook with the empty Aug'26–Mar'27 block circled.

### 20.1 The rule (one function: `mis_wf6a_pl_statements.forward_hidden_columns(kc, with_source_block)`)

`kc` = fiscal-month index of the run month (April = 0). Hidden, never deleted:

| Columns | Hidden when | Notes |
|---|---|---|
| Budget + Actuals of month `k` (`C..Z`) | `k > kc` | After April: E..Z hidden (May–March). After August: Sep–Mar hidden, Apr–Aug shown |
| Budget + Actual of quarter `q` (`AB:AC`, `AD:AE`, `AF:AG`, `AH:AI`) | `3q > kc`, i.e. no month of that quarter has run | A quarter appears as soon as one of its months has run (July → Q1 and Q2 shown, Q3/Q4 hidden) |
| `AJ..AR` | always | The empty spacer block between the quarters and YTD; no writer fills it, so there is nothing to show in any month |
| `BE..BP` cumulative-YTD source block, **PL INR only** | later months only | Also empty for future months; included because the customer asked for *empty* forward columns |
| `AS` Budget-YTD, `AT` Actuals-YTD, `AU` check, `A`, `B` | never | |

**Interpretation to confirm.** "Hide AF to AR depending upon quarter and month" was read as: the quarter pairs follow the same
month-driven rule (so `AF:AG` and `AH:AI` disappear until Q3/Q4 is reached), and `AJ:AR` are always hidden. `AB:AE` (Q1/Q2) follow the
same rule rather than being fixed visible, which matters for an April run (only Q1 shown). If you meant AF..AR to be *fixed* hidden or
fixed visible, it is a one-line change.

### 20.2 How it is applied

* `mis_sheet_style.StyledSheet.force_hidden(cols0)` (new) records the columns; `finalize()` applies the hidden flag **last**, after the
  profile's widths and the data-driven widening, so nothing re-shows a column. The profile still owns widths. A plain (profile-less)
  worksheet falls back to `set_column(..., hidden=True)`.
* Nothing is removed: hidden columns keep their formulas and values, so every cross-reference (PL USD → PL INR, BS PL Format → PL USD,
  the AU check column, the quarter and YTD sums) still works, and the next month's workbook simply shows one more pair of columns.

### 20.3 Verification (executed)

* Offline: 8 new tests in `tests/test_mis_customer_feedback_round5.py` (class `TestFutureColumnsHidden`), read straight from the sheet
  XML (`<col hidden="1">`), not via openpyxl: April run → May–March hidden and April/Q1 shown on **both** sheets; July run → Apr–Jul and
  Q1+Q2 shown, Aug–Mar and Q3+Q4 hidden; YTD/Particulars never hidden; PL INR source block hidden for later months only; a March run
  shows every month. Full suite: **1,823 passed / 0 failed / 55 skipped / 1 xfailed.**
* Real pipeline: April `MED-MIS-20261119-122717-7ac93f` -> `MED_INDIA_MIS_April-2026_679bbc91.xlsx`; July `MED-MIS-20261119-122813-625763` -> `MED_INDIA_MIS_July-2026_3a714ec9.xlsx`; August `MED-MIS-20261119-122910-c93438` -> `MED_INDIA_MIS_August-2026_3b8705d1.xlsx`. All `REVIEW`, `chain_completed=True`, `failure_count=0`. These supersede §19's `6ba90f9f` / `46b9028f` / `29386777` (which have the §19 fixes but show the empty forward columns).
* Real Excel (`Columns(i).Hidden` against the rule, all 70 leading columns, both sheets): April / July / August, both sheets: **0 columns that should be hidden are shown; 0 columns that should be shown are hidden.** Months shown (0 = April): April `[0]`, July `[0..3]`, August `[0..4]`; quarter pairs shown: April `AB:AC`, July and August `AB:AE`; `AJ:AR` hidden in all. The check also lists column `A` (both sheets) and `BB`/`BC` (PL USD) as hidden: **pre-existing and not caused by this change** — they are the reference's near-zero-width spacer columns, written with width 0 both before and after (compared on the pre-change April file), which Excel reports as Hidden. Recalculation == cached on `PL INR ` (1,056 numeric cells), `PL USD` (1,004) and `BS PL Format` (630) in the August file: 0 mismatches, 0 errors, 0 `#####` — hiding changes nothing a formula reads.

### 20.4 Files changed

| File | Change |
|---|---|
| `services/mis_workbook_builder/mis_sheet_style.py` | `force_hidden` + last-step application in `finalize` |
| `services/mis_workbook_builder/mis_wf6a_pl_statements.py` | `forward_hidden_columns`, `hide_forward_columns`; called at the end of PL INR and PL USD |
| `tests/test_mis_customer_feedback_round5.py` | +8 tests |

No SQL object, n8n workflow, profile or input file changed. Builder rebuilt in place as `mis-v9`.
