# 10 — Client Workbook Forensics, Comparison and Reference Hierarchy

**Prepared:** 2026-10-21 · **Authority:** Gate 1/2 approval message of 2026-10-21 (§B, §C). **Mode:** read-only. The four client workbooks were opened with `zipfile` in read mode and parsed as OOXML (streaming); **no library loaded and re-saved them**, nothing was renamed, moved or modified (SHA-256 re-confirmed identical before and after — see §2). Scripts and raw parse output live in the session scratchpad (outside the repository); this report cites counts, names and addresses only, **no row-level financial data**.
Evidence tags: **[F]** observed · **[I]** inferred · **[M]** not determined.

## 1. What was inspected, and what could not be
| Inspected [F] | Method |
|---|---|
| File size, mtime, SHA-256; docProps dates and application name (author/creator fields deliberately not recorded) | file system + `docProps` |
| Sheet names/order/visibility; dimension; cell, formula, shared/array formula counts; error-typed cells; merged ranges; frozen panes; column definitions; defined names; external links; tables; drawings | `xl/workbook.xml`, sheet parts |
| Function use, cross-sheet reference graph, number-format distribution, `N/A` text cells, zero cells | streamed parse of every sheet |
| **Native pivot definitions**: location, row/column/page/data fields, layout flags, **cache source sheet+range, record count, refresh date, refreshOnLoad, cache field names** | `xl/pivotTables/*`, `xl/pivotCache/pivotCacheDefinition*` |
| Cell-level differences between the four workbooks (formula text and cached values, per sheet, numeric tolerance 1e-9) | pair-wise comparison |
| Lineage of the Google POC "Trial 4" export versus the client files (value-set containment on RAW TB) | §6 |
| **Not inspected / could not be determined [M]** | |
| Visual rendering (colours, fonts, borders, conditional-format appearance) — styles were counted, not rendered; no Excel instance was used | no Excel automation authorised |
| **Pivot cache records** (the cached source rows) were not decoded; therefore whether each pivot's displayed values equal its source data **is not verified** (§5.4) | out of scope for a structural pass |
| Pivot item selections (filters/page-field choices), calculated fields/items, slicers (none present: 0 slicer parts) | not decoded |
| Row-level business-value comparison beyond the headline lines in §6.3 | would require row-level data handling |
| Hidden-sheet content beyond structure (legacy/scratch sheets) | structure only |

## 2. Inventory of the four client files (+ the Google POC export for contrast)
| | **Trial** | **Trial-2** | **Trial-3** | **Trial-4** | *POC export (Google output, not a client file)* |
|---|---|---|---|---|---|
| Path | `Medreich India - Trial.xlsx` | `Trial MIS\…Trial - 2.xlsx` | `…Trial - 3.xlsx` | `…Trial - 4.xlsx` | `Trial MIS\Medreich MIS POC - 2026-07 - Trial 4.xlsx` |
| Bytes | 7,112,129 | 7,085,665 | 7,286,811 | 7,098,882 | 998,051 |
| File mtime (local, +05:30) | 2026-09-03 21:45 | 2026-09-03 21:07 | 2026-09-01 12:38 | 2026-09-18 20:13 | 2026-09-08 19:24 |
| SHA-256 | `fd8e0232efe7bc556dcd8874df2806708abc6079bec44e0fd3b68ac2a80fdb3a` | `253cdad19e67e2209460e264b0ec90dc63c0e6b637440a6f915116805559963c` | `043d9dc2d330cf8aca70a458dc53548835276b9305437b5037471eb43757760a` | `eaaf21d68c128c492aa0a5b595dd35697b096996b4c8e48ea42147db2e79ff39` | `fd3bb1f062756e3a5f95a0de3bc0d2c695c584e3a1aebca0679b3610409821da` |
| Saved by (docProps) | Excel 16 | Excel 16 | **Excel 14** | Excel 16 | Excel 16 (Google export re-saved) |
| docProps created / modified (UTC) | 2017-05-10 / 2026-09-03 16:15 | 2017-05-10 / 2026-09-03 15:37 | 2017-05-10 / 2026-09-01 07:08 | 2017-05-10 / 2026-09-18 14:43 | — / 2026-09-08 13:54 |
| Sheets (visible + hidden) | 38 (15 + 23) | 37 (14 + 23) | 37 (14 + 23) | 37 (14 + 23) | 25 (25 + 0) |
| Formula cells | 29,216 | 29,019 | 29,019 | 29,019 | 17,061 |
| Non-empty cells (incl. styled blanks) | 1,192,806 | 1,191,585 | 1,224,845 | 1,191,588 | 213,684 |
| Error-typed cells (cached) | 1,658 | 1,658 | 1,658 | 1,658 | 1,158 |
| Merged ranges | 162 | 162 | 162 | 162 | 0 |
| Native pivot tables / caches | **18 / 7** | **16 / 5** | **16 / 5** | **16 / 5** | **2 / 1** |
| Defined names (hidden) | 499 (481) | 499 (481) | 499 (481) | 499 (481) | 0 |
| External links / tables / drawings | 2 / 1 / 1 | 2 / 1 / 1 | 2 / 1 / 1 | 2 / 1 / 1 | 0 / 0 / 0 |
| VBA, charts, slicers | none | none | none | none | none |
Files were re-hashed after inspection (all five): hashes, sizes and modified times are unchanged. **Naming hazard [F]:** the client's `Medreich India - Trial - 4.xlsx` and the automation's `Medreich MIS POC - 2026-07 - Trial 4.xlsx` are different artefacts; "Trial-4" in earlier documents of this project refers to the **latter** (the Google run output). This report uses *Client Trial-4* and *POC export* to separate them.

Legacy content common to all client files [F]: 2 external links to unrelated third-party workbooks (file paths on other clients' shares; target names not reproduced), 499 defined names of which 55 carry `#REF!` and 6 point at external workbooks. They are inherited workbook baggage, not MIS logic; **the target must not reproduce them**.

## 3. Sheets: order, role, content
Order and names are **identical in Trial-2/3/4**; Trial has one extra visible scratch sheet (`Sheet3`) inserted at position 31 and 18 vs 16 pivots. Names carry trailing spaces on several sheets (`PL INR `, `Mapping `, `PL `, `BS `, `TB Current month `, `Control `, `Financial Ratio `, `Budget USD `, `DP file `, `PL USD Meiji `); formulas and pivot sources use those exact names.

### 3.1 Visible sheets (14; 15 in Trial)
| # | Sheet | Role (project classification) | Formulas | Dimension | Notes [F] |
|---|---|---|---|---|---|
| 5 | `BS PL format` | **client report** (primary report 1) | 305 | A1:CH273 | VLOOKUP/IFERROR/SUM; accounting formats; frozen panes; **FX cells CB4/CB5 (86.28 / 92.4)** referenced; 12-month grid |
| 6 | `PL USD` | **client report** | 1,628 | A1:BI100 | 45 merged ranges; FX in `AT1` = 93.68; depends on `PL INR` (541 refs) |
| 7 | `PL INR ` | **client report** (the P&L the plant reports and ratios feed from) | 1,258 / 1,257 | A1:CA135 | **8 `GETPIVOTDATA` calls on the `Mapping ` pivots**, SUMIF ×28, depends on `Mapping ` (71), `Budget 26-27` (126); 42 merged ranges; **12 cached `#REF!` in row 87** |
| 8 | `Mapping ` | working: pivot host (6 native pivots), POC hard-code cells (e.g. B29) | 48 / 37 | A1:AB120 | pivots over `Current month PL` and `BS ` |
| 11 | `PL ` | working: per-GL PL classification (VLOOKUP into the Reference mapping) | 622 | A1:V674 | the "PL tab" authority of D-062 |
| 12 | `BS ` | working: per-GL BS mapping + 4 months | 553 | A1:L1174 | **361 literal `N/A` text cells** |
| 30 | `Current month PL` | working: GL × plant fact table (the pivot source) | 6,216 / 6,209 | A1:AG365 | VLOOKUP into `TB Current month ` (4,788 refs); header row 6 in Trial, row 5 in Trial-2/3/4 |
| 32 | `TB Current month ` | working/audit: TB per GL + unit split + reconciliation | 10,466 / 10,297 | A2:AC981 | `AC` per-line variance; Control pivot reads it |
| 33 | `RAW TB` | **input** | 2,111 | A1:AU1048334 | `AC` per-GL recon (`IF(B="BS",0,SUM(N:AB)-K)`), `AC1 = SUBTOTAL(9,AC6:AC391)`; one cached `#REF!` (`AE521`) |
| 34 | `Budget 26-27` | **input** | 587 | A1:U112 | |
| 35 | `Plant wise Exp` | **client report** (primary report 5) | 177 | A2:N245 | 18 merged ranges; mostly pasted values (existing finding) |
| 36 | `Plant wise P&L` | **client report** | 352 | A1:O105 | **64 cached `#REF!`, 8 `#DIV/0!`** (dead block + unguarded percentages) |
| 37 | `Plant wise` | working (plant operating statement; export reallocation inline) | 303 | A1:T45 | 4 `#DIV/0!`; 1 `GETPIVOTDATA` |
| 38 | `Plant wise income and exp pivot` | working: pivot host (6 native pivots); 13 formulas | 13 | A1:R119 | name is exactly **31 characters** |
(Trial only: `Sheet3`, scratch, 2 pivots, 9 formulas.)

### 3.2 Hidden sheets (23)
`Currency Impact`, `EBIT reco`, `admin oh`, `Entry`, `PL USD Meiji `, `Cash flow` (dimension to row 1,048,516), `Financial Ratio `, `Sheet2`, `DP file ` (3 pivots over `BS `), `Sheet6`, `Budget USD ` (known broken, unused), `Control ` (1 pivot over `TB Current month `, 7 formulas; stale 2019-20 per project notes), `Sheet4`, `Sheet5`, `Sheet7`…`Sheet16`. They hold legacy/analysis content; none is in the approved scope. Their presence matters for the target only as a **do-not-reproduce** list.

### 3.3 "Audit-related" content in the client files
There is **no dedicated audit/control workbook or sheet** in any client file. Audit-type content is embedded as: per-GL variance columns (`RAW TB!AC`, `TB Current month!AC`), the hidden `Control ` sheet (stale), the `Entry` sheet (stale), and the `EBIT reco` / `Currency Impact` hidden sheets. The **separate audit workbook** approved on 2026-10-21 is therefore a *new* artefact with no client layout precedent; its content must come from the automation's own control tabs (`Config`, `Control`, `TB Review`, `WF-3 *`, `WF-4 Config/Recon/Review`, `WF-5 Config/Review`, `WF-6 Run Ledger`) — requirement in file 05 §3A.

## 4. Formula and dependency forensics
**Functions (client report/working sheets) [F]:** `VLOOKUP`+`IFERROR` (PL, BS, Current month PL, TB Current month: ~13,000 pairs), `SUM`, `SUMIF` (PL INR 28), `SUBTOTAL`, `IF`, **`GETPIVOTDATA` (PL INR 8 calls, Mapping 6, Plant wise 1)**. No `SUMIFS`, `IFNA`, `AND`, `OR`, `ABS` in the client sheets. The POC export uses `SUMIFS`+`IFERROR`/`IFNA`/`VLOOKUP`/`AND`/`OR`/`ABS` and **no `GETPIVOTDATA`** (Google-era design D-062 avoided it). Cross-workbook consequence: *the same business number is computed by different formula families* (VLOOKUP by GL-only vs SUMIFS by CoCd+GL).
**Dependency graph (client, identical in all four) [F]:** `RAW TB → TB Current month (7,372 refs) → Current month PL (4,788) / PL (302) / BS (553) → Mapping pivots → PL INR (GETPIVOTDATA 71 refs to Mapping; Budget 26-27 126) → PL USD (541), Financial Ratio (30), PL USD Meiji (43)`; `Current month PL pivots → Plant wise income and exp pivot sheet → Plant wise (256) → Plant wise P&L (170) / Plant wise Exp (28)`; `BS PL format ↔ PL INR (31)`, `Cash flow`/`Financial Ratio ← BS PL format`.
**POC export graph [F]:** `RAW TB → TB Current month (6,963) → Current Month PL (11,334 SUMIFS refs) / PL (897) / BS (1,659) → PL INR (103) + WF-3 Budget (464) + WF-4 Config (15)`; `Current Month PL → Plant-wise Operating Statement (945) → Plant-wise P&L (189)`.
**Key structural consequence for "native pivots are required":** in the client design **the report numbers themselves are read out of pivot tables** (`PL INR!AT…` = `-GETPIVOTDATA("TBL  ", 'Mapping '!$H$2, "Main grouping ", …, "Grouping ", …)/100000`; the field names include the trailing spaces of the cache fields). So a native-pivot build is not only presentational: if the client's own formula family is reproduced, **correct pivot cache, field names and refresh state are calculation-critical**. Whether the target keeps `GETPIVOTDATA` (maximum parity, pivot-dependent) or the automation's `SUMIFS` (independent of the pivot, verified separately) is an **open decision (OQ-P-1)** — not assumed here.

## 5. Native pivot-table forensics
### 5.1 Client Trial-2/3/4 (identical definitions) [F]
| Sheet | # | Pivot (range) | Source cache | Rows / columns / pages / data |
|---|---|---|---|---|
| `Mapping ` | 6 | `PivotTable3` A4:F19 | `Current month PL!A5:Z304` (299 records, 26 fields) | rows Main grouping › Grouping; columns = Σ values; data: Sum of SGNA, Manfacturing, R & D, TBL (4) |
| | | `PivotTable4` H2:J28 | same | rows Main grouping › Grouping; data Sum of TBL |
| | | `PivotTable5` N2:P11 | same | same shape |
| | | `PivotTable6` R4:S13 | same | rows Main grouping; 1 page field |
| | | `PivotTable7` A37:B52 | same | rows Grouping; 1 page field |
| | | `PivotTable1` A62:B81 | `BS !A4:K557` (553 records, 11 fields) | rows MIS format…; 2 page fields |
| `Plant wise income and exp pivot` | 6 | `PivotTable6` A3:P13; `PivotTable7` A17:P36; `PivotTable1` A64:P79; `PivotTable2` A90:P94; `PivotTable4` A103:Q118 (16 data fields); `PivotTable8` A46:B55 | `Current month PL!A5:Z304` | rows Grouping; columns Σ values; **15 data fields = Sum of each profit centre 1410…1510**; 1–3 page fields; outline/tabular variants |
| `DP file ` (hidden) | 3 | A2:I39, A72:I86, A91:I96 | `BS !A4:G639` / `A4:K639` (554 records) | rows 3 fields |
| `Control ` (hidden) | 1 | A3:B6 | `TB Current month !A5:Z974` (969 records) | rows 1, data 1 |
Trial (not 2–4): same plus 2 pivots on `Sheet3`; sources `Current month PL!A6:Z305` (header one row lower). Layout flags: mostly tabular (`compact=0`), no explicit grand-total suppression; cache fields keep the client's **trailing spaces** (`'Main grouping '`, `'Grouping '`, `'Manfacturing '`, `'TBL  '`, `'TOTAL '`) and the 15 profit-centre headers as text.
### 5.2 POC export (automation) [F]
Two pivots, both on `Current Month PL!A2:Z175` (173 records, 26 fields, **`refreshOnLoad=1`**): `Mapping Pivot` (A1:X224; rows Main grouping › Grouping › GL; 21 data fields = Σ SGNA/Manufacturing/R&D/TBL/TOTAL/diff + 15 profit centres) and a sheet whose pivot is named `Plant-wise Income & Expense Piv` (A1:R224; same rows; 15 data fields). **Sheet name in the export is `Plant-wise Income & Expense Piv` (31 chars) — Google's export truncated the intended 33-character name** (corrects doc 05 v1, which stated the sheet existed with 33 characters). It has no client-style multi-pivot layout; it is one large flat pivot per sheet.
### 5.3 Differences that matter
- **Client = 12 report-relevant pivots in 2 sheets with specific shapes, source 299-GL fact table (zero rows included); POC = 2 large flat pivots over 173 non-zero rows.** The POC pivots are *not* a layout reference.
- Field names: client has trailing spaces and the misspelling `Manfacturing`; POC corrected spellings (`Manufacturing`). Any `GETPIVOTDATA` reproduction must use the exact client names or the formulas break.
- The client pivot caches have no `refreshOnLoad`; POC sets it.
### 5.4 Evidence limitation — refresh state of the client pivots
Pivot-cache refresh dates (converted from the stored serials) are: Trial `Current month PL` cache 2026-08-25 14:20 and `BS ` 2026-08-25 13:13; Trial-2 2026-09-01 11:17; Trial-3 2026-09-01 12:33; **Trial-4 2026-09-01 12:10 although the file was saved 2026-09-18**. Pivot *output* cells do differ between Trial-3 and Trial-4 (136 cells on `Mapping `), but the cache record contents were not decoded, so **whether Trial-4's pivots (and therefore `PL INR` values read from them) are consistent with Trial-4's source data is not verified [M]**. This must be resolved before Trial-4 is used as a numeric golden artefact (B-05b).

## 6. Differences between the four workbooks
### 6.1 What differs [F]
| Aspect | Finding |
|---|---|
| **Data** | **Trial-2/3/4 are the same dataset as Trial scaled uniformly:** every numeric input in `RAW TB` (1,744 values) and `Budget 26-27` (375 values) is exactly Trial ÷ 2 (Trial-2), ÷ 5 (Trial-3), ÷ 7 (Trial-4); GL numbers and other 973 non-amount numbers unchanged; `RAW TB!G1` holds a hard-coded 2 / 5 / 7 in Trial-2/3/4 (3.435 in Trial). Resulting `Current month PL!K1` (net P&L) = −282,273,965.81 (Trial) → −141,136,982.91 (÷2) → −56,454,793.16 (÷5) → −40,324,852.26 (÷7). **They are one reporting period (YTD Apr–Jul 2026-27 headers identical) at four scales, not four periods.** |
| **Layout/structure** | Visible-sheet names, order, dimensions, merged ranges, column definitions are identical in Trial-2/3/4; Trial additionally has `Sheet3`, a one-row-lower `Current month PL` header, 169 extra `TB Current month ` cells (rows 683–689…), 197 more formula cells, 2 more pivots, `Mapping ` 11 more formulas |
| **Formulas** | `RAW TB!AC6:AC391` rewritten between Trial and Trial-2/3 (shared formula ↔ explicit `(IF(B="BS",0,…))`; same logic), Trial-4 returns to the shared form; `Budget 26-27!O43:Q43` formulas edited in Trial-2/3/4; `PL INR ` rows 74–76 formulas edited across versions (≤ 9 cells); `PL USD`/`BS `/`Plant wise Exp` single-cell additions/moves (e.g. `H41`, `F59`, `D1`, `H1`, `B4`) |
| **Application** | Trial-3 was last saved by Excel 14 (older); others Excel 16; styles count differs (1,047 / 1,054 / 1,060 / 1,134) |
| **Pivots** | §5 |
| **Error tokens** | **Identical across all four:** 1,658 cached error cells — `PL INR ` row 87 (12 `#REF!`), `Plant wise P&L` (64 `#REF!` + 8 `#DIV/0!`), `Plant wise` (4 `#DIV/0!`), `RAW TB!AE521` (`#REF!`) and others in hidden sheets. **The client reference files themselves would fail a zero-error scan** — the scan requirement applies to the new output, not to these files. |
| **Value changes with same formula** | thousands of cached values differ because of the scaling; no structural meaning |
**Cell-level comparison summary (pair-wise, identical sheets / total):** Trial vs Trial-2 18/38; Trial-2 vs Trial-3 18/37; Trial-3 vs Trial-4 18/37; Trial-2 vs Trial-4 18/37. The 18 identical sheets are the hidden legacy sheets; every visible report sheet differs in cached values only (scale) except the formula edits listed.
### 6.2 What is the same
Sheet set/order (2–4), pivot definitions (2–4), calendar/FX assumptions (`PL USD!AT1` = 93.68, `BS PL format!CB4/CB5` = 86.28 / 92.4 in all four), period headers (`Budget-April'26`, `Actuals - YTD 2026-27`), the 14 visible sheets, hard-coded structures and error blocks.
### 6.3 Relationship to the Google POC export (lineage and headline values)
- **Input lineage [F]:** every one of the 902 distinct non-zero numeric values in the POC export's `RAW TB` (cols G–J) occurs in the **Client Trial-4** `RAW TB` (100 %), versus < 1 % for Trial, Trial-2 and Trial-3; the GL set (386) is identical. **The Google Trial-4 run therefore consumed the Client Trial-4 (÷7) input.** (Containment of value sets, not cell-by-cell identity of layout.)
- **Headline YTD actuals, lakh [F] (scaled test data):** Client Trial-4 `PL INR ` (col AT): Total Expenses 478.14 · Profit before tax 506.85 · Profit after tax 403.25 · Tax 103.60 · Other non-operational income 63.91 · Extraordinary 18.59 · Interest 0.94 · Bank charges 0.88 · FE (70.47). POC export `PL INR`: Total Expenses 478.08 · PBT 506.90 · PAT 403.30 · Tax 103.60 · same Other income, Extraordinary, Interest, Bank charges, FE. **Eight lines agree; three lines differ by 0.05–0.06 lakh (≈ ₹5,000–6,000).** The cause is **not established [M]**; candidates (not assumed): an overridden POC hard-code, the stale-pivot question of §5.4, the client's GETPIVOTDATA vs the automation's SUMIFS fold, or a manual cell in Client Trial-4.
- Because the data are scaled test data, **differences scale too**: Trial-4's differences are 1/7 of the Trial-scale equivalents. A ₹100 tolerance exercised on these files says little about a real period.
### 6.4 Separation of the WF-6 control failure from workbook correctness
The WF-6 failure of run 10110 (`run_id MISMATCH`) is a **control-retrieval defect** (see M0 forensics; hypothesis H1 unverified) and does **not** evidence that the POC export workbook is wrong. Equally, the PASS of every child workflow does not validate the export: the export contains **1,158 cached `#NAME?` cells in `TB Current month` AA:AC** (an `_xludf.IFNA` artefact) outside the 8 client tabs that WF-6 scans. The client files, for their part, are internally inconsistent in the ways listed above. **Neither the latest file nor the PASS/FAIL of the run decides which artefact is correct.**

## 7. Recommended reference hierarchy
| Purpose | Recommended artefact(s) | Evidence | Caveats / what is NOT being claimed |
|---|---|---|---|
| **1. Client-facing layout reference** | **Client Trial-4** (identical visible layout to Trial-2/3; latest, Excel 16) for sheet order, row/column structure, merges, number formats (accounting `_(* #,##0_)…` in whole units, `0%`, `0.0%`), freeze panes, labels. Take the *report* sheets only (§3.1 rows 5–7, 35–36 and the working report hosts); **exclude** the cached `#REF!`/`#DIV/0!` blocks, hidden legacy sheets, external links, defined names | 4/4 files share layout; Excel-16 saves; D-064b/D-066 already derived the plant layouts from this family | **Which 8 tabs form the client workbook is unresolved (OQ-W-1).** Layout is equal across files, so Trial vs Trial-4 choice is immaterial for layout; Trial-3 (Excel 14) avoided |
| **2. Pivot-table configuration reference** | **Client Trial-2/3/4 (identical)** — the 6 + 6 report pivots, cache sources, field names with exact spacing, data fields, page fields, tabular layout | identical definitions in 3 files; Trial's extra `Sheet3` pivots are scratch | **Refresh state of Trial-4 caches unverified (§5.4)**; whether all 12 pivots belong in the 8-tab client workbook or only some is unresolved (OQ-W-1/OQ-P-1). The POC export's 2 flat pivots are **not** a configuration reference |
| **3. Formula and calculation reference** | **Two layers:** (a) *intent/format*: the client workbook formulas (VLOOKUP-by-GL, GETPIVOTDATA fold, SUMIF) as read here; (b) *rules*: the Python oracles + decision log (D-062 single PL classification authority, D-082 AY geography, approved POC hard-codes as disclosed parameters). Where they differ, the approved rule wins and the difference is registered | oracle/test evidence (file 02); D-064b/c forensic | The client formulas carry defects (`#REF!`, inline hard-codes `PL INR!AT49`, `Mapping!B29=1010`, dead monthly grid) and **cannot be used verbatim** as the calculation specification |
| **4. Business-value reconciliation reference** | **Client Trial-4 report values for the same inputs** (as the client's own expected output), reconciled line-by-line with oracle output and the POC export; headline agreement on 8 of 11 compared lines, residual 0.05–0.06 lakh unexplained | §6.3 | **No authoritative expected value exists.** Trial-4's pivot freshness is unverified; the client file is scaled test data; finance must state which figure is accepted (OQ-B-22 / **OQ-V-1**) |
| **5. Golden test artefact (Microsoft implementation)** | **A composite golden set G-2, not a single file:** *input* = Client Trial-4 `RAW TB` + `Budget 26-27` (+ the Reference mapping used) — proven to be the Google run's input; *expected structure/format* = Client Trial-4 report tabs; *expected numbers* = oracle output re-run on that input (once authorised), cross-checked with the POC export and Client Trial-4 values; *accepted-differences register* for every known divergence (name, `_xludf`, error blocks, scaling, SUMIFS/GETPIVOTDATA) | lineage proof §6.3; sheet/pivot evidence §3–5 | **Status: CANDIDATE.** It becomes authoritative only after (a) the 0.05–0.06 lakh residual is explained, (b) pivot-cache/source consistency in Trial-4 is verified, (c) the 8-tab set and naming are fixed, (d) at least one **non-scaled, different-period** data set is added (Trial-2/3/4 are the same period). Trial (unscaled) is the preferred *numeric* baseline for the forensic history (D-064b used it) but is **not** the input of the Google Trial-4 run |
**Rejected as references, with reason:** Trial-3 (older Excel, differing styles; intermediate scale); the POC export as layout/pivot reference (different structure by design, truncated name, `#NAME?` cells); any single "latest file" shortcut.

## 8. Unresolved questions raised by this inspection
| ID | Question | Why it blocks |
|---|---|---|
| **OQ-W-1** | Exactly which **8 tabs** form the client workbook? Candidates: (i) the 8 WF-6 client-facing tabs (`PL`, `BS`, `Current Month PL`, `PL INR`, `Mapping Pivot`, 3 plant-wise); (ii) the client's primary reports (`BS PL format`, `PL USD`, `PL INR`, `Plant wise Exp`, `Plant wise P&L`) plus 3 others; (iii) another set | workbook contract (file 05), template, WF-6 contract |
| **OQ-W-2** | To which of the 8 tabs (or to the workbook/file) does the naming convention `MIS Report For "Month-Year"` apply? Eight tabs cannot all carry the same name; a per-tab prefix of this form leaves **no room** for a distinguishing suffix (longest value `MIS Report For "September-2026"` = **exactly 31** characters) | tab/formula/pivot-source naming |
| **OQ-P-1** | Does the target reproduce the client's `GETPIVOTDATA` read-out of pivots (parity) or keep SUMIFS with an independent pivot-total reconciliation? | calculation chain, pivot refresh criticality |
| **OQ-V-1** | Which figure does Finance accept for the compared lines (Client Trial-4 vs POC), and why do they differ by 0.05–0.06 lakh? | golden numeric baseline |
| **OQ-V-2** | Is a non-scaled, different-period data set available (a second real period)? | golden set; INR 100 tolerance evidence |
| OQ-V-3 | Are Trial-4's pivot caches consistent with its source data? | use of Client Trial-4 as numeric reference |
| OQ-W-3 | Content/purpose acceptance of the **audit workbook** (no client precedent) | file 05 §3A |
