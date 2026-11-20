# 05 — Excel Workbook Builder Service Contract (PROVISIONAL — revision 2)

**No builder code is created.** The engine/library is **not selected**: it is a Gate-3 outcome of compatibility spikes (§8). Host OS, Excel licence/version and service account are **unknown [M]** (AD-4/AD-5, OQ-X-4).
**Revision 2 (2026-10-21)** applies the owner's decisions: **native Excel pivot tables required**, **8-tab client workbook + separate audit workbook**, naming convention `MIS Report For "Month-Year"`, INR 100 tolerance; and the client-workbook forensics of file 10. Superseded from revision 1: the "33-character sheet name" item (OQ-X-5), the optional "formula-driven pivot equivalent" (OQ-X-1) and the single 25-tab deliverable (OQ-S-2).
**Evidence base [F]:** four client workbooks and the Google POC export (file 10), `config/wf6-config.json → output_contract`, generator/oracle layouts (`phase1/wf2…wf5_logic.py`, `docs/n8n/build_wf*.py`), forensic doc 04 (earlier, provisional).

## 1. Role and non-negotiables
1. The builder is a **renderer and verifier**, not a calculator of business results: every number is either (a) a value read from SQL (`calc.*`/`out.*` views, read-only login) or (b) a **formula written exactly as the contract specifies**, then evaluated by a formula engine and independently verified.
2. **A workbook is never trusted because it was written.** It is accepted only after (i) independent recalculation, (ii) full-sheet error scan, (iii) comparison of formula/pivot results with SQL values at **INR 100**, (iv) structural conformance to the contract. Fail-closed (§6).
3. **Staged write + atomic publish of the PAIR** (client + audit) — no partial file, and never one without the other, is visible in the published zone.
4. **No assumption that a library recalculates or can create pivots.** openpyxl-style writers store formulas without cached results and cannot create native pivot tables. Any engine must *prove* both (§8) or the contract cannot be met.
5. Financial data are read directly from SQL by the builder, **not** passed through n8n payloads (n8n execution storage retains payloads — M0 finding). The builder returns only manifests.
6. **Pivots are genuine native PivotTables** (pivot cache + pivot table parts), never static tables or values-only output (§3.6).

## 2. Service interface (logical)
| Operation | Input | Output | Idempotency |
|---|---|---|---|
| `build` | `run_id`, `pair_id`, `build_id` per deliverable (`CLIENT`, `AUDIT`), `contract_version`, `template_sha256`, mode, staging path | staging files, manifest v1 per workbook (sheets, rows, cols, formula counts, pivots) | same `build_id` ⇒ same result or refusal |
| `refresh_pivots` | `build_id` | pivot manifest (per pivot: source range, cache records, refresh timestamp, grand totals) | repeatable |
| `validate` | `build_id` | validation report (§6) + manifest v2 (adds recalculated checks, `error_token_count` per sheet, pivot checks, SQL parity at INR 100) | repeatable, read-only on files |
| `finalise` | `pair_id`, final status from SQL, decision hash | updates **only** the audit `WF-6 Run Ledger` sheet + document properties of both workbooks; re-runs `validate` on both | refuses if already finalised with a different value |
| `publish` | `pair_id` | moves **both** to published paths with final names; sidecar manifests (+ SHA-256) | refuses to overwrite; refuses if either workbook failed validation |
| `status` | `build_id`/`pair_id` | state | — |
Transport: internal HTTP (authenticated, TLS via internal CA — AD-8) or a command-line contract; the **same JSON request/response**. Errors are structured (`code`, `phase`, `sheet`, `cell`, `message`) and never contain cell values.

## 3. Workbook contract
The contract is a versioned document (`workbook-contract.json`, **one per deliverable**) plus approved templates (`client-template.xlsx`, `audit-template.xlsx`). It is **derived** from the client workbooks (layout, pivots, formats — file 10) and the generators/oracles (calculation), then **frozen**; later changes are versioned and pinned per run (`run.run_version_pin`).

### 3A. The two deliverables (owner decision D5)
| | **CLIENT workbook (8 tabs)** | **AUDIT workbook (separate)** |
|---|---|---|
| **Purpose** | The management report package the client reads and distributes: P&L/plant reports in the client's own layout, with working tabs only as far as the client's formulas and pivots need them | The evidence and traceability package for Finance/audit/IT: inputs as received, intermediate calculations, mappings, reconciliations, findings, disclosures, control results, run lineage, build/validation manifests |
| **Audience** | CFO/Finance management (read-only) | Finance controller, internal/external audit, project owner, support |
| **Content** | exactly **8 tabs**; membership **unresolved — OQ-W-1** (candidates: the 8 tabs WF-6 treated as client-facing; or the client's primary reports + hosts). Names follow `MIS Report For "Month-Year"` where the convention applies — **scope unresolved, OQ-W-2** | `RAW TB`, `Budget 26-27`, `COA`, `TB Current month`, `TB Review`, `WF-3 Normalized/Budget/Review/FX`, `Config`, `Control`, `WF-4 Config/Recon/Review`, `WF-5 Config/Review`, `WF-6 Run Ledger` + new **Control Results**, **Pivot/Build Manifest**, **Disclosures** tabs; final list **OQ-W-3** |
| **Formulas** | preserved live **within the workbook**; no external links (client files contain 2 legacy external links — not reproduced) | preserved live within the workbook (e.g. `RAW TB → TB Current month` chain) |
| **Pivots** | native; the report pivots confirmed under OQ-W-1/OQ-P-1 | native only if an audit pivot is specified (none is required today) |
| **Layout reference** | file 10 §7 row 1 (client report tabs) | none exists in the client files (§3.3 of file 10) — audit layout is **new design**, approved at Gate 2/4 |
| **Acceptance criteria** | (1) sheet list/order/names = contract; (2) layout, merges, number formats, panes match the client reference within the accepted-differences register; (3) **zero** error-typed or literal-token cells on all 8 tabs; (4) every pivot present, native, cache = source rows, refreshed after data write, grand totals = SQL at INR 100; (5) every formula result = SQL value at INR 100 (independent recalculation); (6) blank/zero/N/A semantics per §3.5; (7) no hidden financial content outside the contract; (8) lineage ids in properties; (9) file opens in the client's Excel without repair/prompt beyond the standard Protected-View refresh notice | (1) sheet list = contract; (2) every client-workbook number is traceable to an audit row by key (GL/profit centre/line) — a **trace test**; (3) all reconciliations present at **INR 100**, each with inputs, difference in rupees, result; (4) all findings/disclosures (INFO/WARNING/BLOCKING) present with codes; (5) zero error tokens on formula-driven tabs (documented exceptions only); (6) control results complete (no `NOT_EVALUATED`); (7) `run_id`/`build_id`/version pins equal SQL and the client workbook; (8) no credentials or personal data |
| **Distribution** | to the client | restricted (Finance/audit); retention per OQ-O-5 |

### 3A.3 Open design issue created by the split — formula traceability across the two workbooks (OQ-W-4)
The client's own calculation chain is `RAW TB → TB Current month → Current month PL → pivots → PL INR → …` (file 10 §4). If the client workbook has only 8 tabs, upstream tabs are not all in it. Options (**not chosen here; owner decision**): **(A)** the 8 tabs include the upstream fact tab(s) the pivots and formulas need (e.g. `Current Month PL`) as live formulas into a minimal retained chain; **(B)** upstream layers appear in the client workbook as **SQL-sourced values** (fact table = values), with traceability carried by the audit workbook and by SQL keys — then "formula preservation" holds for the client's report formulas and pivots but not back to the TB; **(C)** additional hidden/very-hidden support tabs (breaks "8 tabs" if counted). External links between the two workbooks are **not** an option (fragile, security-sensitive, and absent from the Google output). Each option changes the cache source of the pivots and the parity criteria; the choice must precede Gate 3 spike specification (file 08 §6).

### 3.1 Sheet list (reference: the Google 25-tab output, for redistribution)
`RAW TB`, `Budget 26-27`, `Config`, `Control`, `COA`, `TB Current month`, `TB Review`, `PL`, `BS`, `WF-3 Normalized`, `WF-3 Budget`, `WF-3 Review`, `WF-3 FX`, `Current Month PL`, `PL INR`, `Mapping Pivot`, `WF-4 Config`, `WF-4 Recon`, `WF-4 Review`, `Plant-wise Income & Expense Pivot`, `Plant-wise Operating Statement`, `Plant-wise P&L`, `WF-5 Config`, `WF-5 Review`, `WF-6 Run Ledger`. The Google WF-6 treated 8 of these as client-facing (`PL`, `BS`, `Current Month PL`, `PL INR`, `Mapping Pivot`, the three plant-wise). The client's own visible report set differs (`BS PL format`, `PL USD`, `PL INR `, `Plant wise Exp`, `Plant wise P&L` + working hosts; file 10 §3.1). `PL USD`, `BS PL format`, `Plant wise Exp`, MIS BS were **never built** in Google (OQ-S-1 remains open as part of OQ-W-1).

> **Pending change (2026-10-21, file 11 §1–2):** the owner asked that **existing worksheet names be preserved** and whether `MIS Report For "Month-Year"` is a **workbook file-name** convention. If approved (A-1/A-2), the worksheet names are the client's names (file 11 §1.1; 31-character limit then irrelevant to naming logic) and the pattern applies to the **file name** (a straight `"` is illegal in Windows file names — tested). §3.2 below describes the earlier worksheet-name interpretation and is **superseded if A-2 is approved**.

### 3.2 Sheet naming — Excel rules verified, approved convention applied
**Verified Excel/OOXML rules [F, sources below]:** a sheet name must be **1–31 characters**; must not contain `\ / * [ ] : ?`; must not be blank; must be **unique case-insensitively**; must not begin or end with an apostrophe. The double-quote `"` **is permitted**. The 31-character cap is an Office rule (the ECMA-376 text itself sets no limit; Excel silently truncates or repairs longer names, and Google's own export truncated one name — file 10 §5.2). Formula references to such names need single-quote wrapping, e.g. `'MIS Report For "July-2026"'!A1`.
**Approved convention:** `MIS Report For "Month-Year"`. Computed lengths with a full month name and 4-digit year: Jan 29, Feb 30, Mar 27, Apr 27, May 25, Jun 26, Jul 26, Aug 28, **Sep 31**, Oct 29, Nov 30, Dec 30 (e.g. `MIS Report For "September-2026"` is exactly 31 — at the limit, no spare character). Consequences, each requiring the decisions in file 08:
1. The pattern can name **one** tab (or the workbook); eight tabs cannot all carry it, and a per-tab prefix of this form leaves **no room** for a distinguishing suffix in September (**OQ-W-2**).
2. The tab name **changes every month**: formulas, pivot cache sources (`worksheetSource sheet=`), `GETPIVOTDATA` references, the contract's expected-sheet list and the WF-6 sheet-manifest control must take the name from `ref.workbook_contract` + `fn_report_tab_name` (SQL), never from literals.
3. `fn_report_tab_name` fails the build if the result exceeds 31 characters or contains a forbidden character; the validation V-02 re-checks the written file.
4. Month and year come from the **reporting period** (SQL), not from the system date.
Sources: Microsoft Learn VBA example validating the 31-character limit and the seven forbidden characters ([learn.microsoft.com](https://learn.microsoft.com/office/vba/excel/concepts/workbooks-and-worksheets/name-a-worksheet-by-using-a-cell-value)); Microsoft's ISO/IEC 29500 implementation note on `sheet` names ([learn.microsoft.com](https://learn.microsoft.com/en-us/openspecs/office_standards/ms-oi29500/ebf12ea5-2bb4-4af5-ab26-563f22d3f895)); observed 31-char client sheet `Plant wise income and exp pivot` and Google's truncation (file 10).

### 3.3 Per sheet, the contract records
sheet order, name (pattern or literal), deliverable, audience, header row(s) and first-data row (e.g. `TB Current month` header row 4, first data row 5, last = `5 + glCount − 1`; Client `Current month PL` header row 5 data from 6), column set/order (profit-centre columns **dynamic** from SQL, validated `^\d{3,5}$`), frozen panes, column widths/row heights (to be extracted from the client files — backlog B-05), **number formats per cell class** (client report tabs use accounting formats `_(* #,##0_);_(* \(#,##0\);_(* "-"??_);_(@_)` in whole units, `0%`, `0.0%` — file 10; the Google export used one format `###,##0.00;\(###,##0.00\)` — **not** the client's), merged ranges (client `PL USD` 45, `PL INR ` 42, `Plant wise Exp` 18 — to be reproduced where in scope), fonts/fills/borders from the template, and for every formula cell: a **template with named placeholders** resolved by **one row-resolution function** (F-8), the expected function set, and the SQL view/column it must equal after recalculation.

### 3.4 Formulas (preserved, not hard-coded values)
Functions observed [F]: client sheets — `VLOOKUP, IFERROR, SUM, SUMIF, SUBTOTAL, IF, GETPIVOTDATA`; Google output — `SUMIFS, IFERROR, IFNA, VLOOKUP, IF, SUM, AND, OR, ABS, SUBTOTAL` (≈ 17,061 formula cells). Required behaviour:
- Cross-sheet references by name; whole-column references kept for parity unless bounded ranges are approved (OQ-X-3) and proven equal.
- Report-number read-out from pivots: **either** `GETPIVOTDATA` (client parity; pivot-state-dependent; field names exact incl. trailing spaces) **or** SUMIFS with independent pivot reconciliation — **OQ-P-1**, decided before the contract is frozen.
- `IFNA`: written natively (no `_xludf` prefix); builder asserts none remains. `TB Current month` AA:AC keep-or-drop = OQ-T-3.
- Dependency graph preserved per workbook; no cross-workbook links (§3A.3).
- **None** of: VBA, charts, slicers, merged cells outside the contract, conditional formatting/data validation outside the contract, defined names, external links, hidden legacy sheets. The builder asserts absence.

### 3.5 Blank / zero / N/A semantics
| Kind | Representation | Source |
|---|---|---|
| **blank** | empty cell or formula returning `""` (percentage guard) | BR-09; MTD blank (OBR-7) |
| **zero** | numeric 0 | computed zero |
| **N/A** | literal text `N/A` on disclosed rows (client `BS ` has 361; POC `BS` 361, Operating Statement 63, Plant P&L 81) | D-066, OBR-12/18/19 |
Formulas touching blank/N/A cells use guarded forms; the error scan (V-06) is the safety net, not the design.

### 3.6 Native pivot tables — definition, cache maintenance, refresh
**Required (D3).** What the builder must produce for each pivot in `ref.pivot_definition`:
1. **Pivot cache definition** (`pivotCacheDefinition`) with `cacheSource worksheetSource` = the fact range, **all cache fields with exact names** (client names carry trailing spaces and the spelling `Manfacturing`; target field names are contract data, not guessed), correct field data types; **pivot table definition** (`pivotTableDefinition`) with location, row/column/page/data fields, number formats, layout flags (tabular/outline), grand-total flags exactly as the contract states; workbook-level `pivotCaches` registration.
2. **Cache source range is computed per run**, never hard-coded: the builder writes the exact `A{header}:Z{last}` from the SQL row/column counts (client pivots use a fixed `A5:Z304`, 299 records including zero rows, which silently breaks when the GL count changes), or uses an Excel Table/named range that grows with the data. Whether zero-balance GLs stay in the source (client parity: 299 rows) or only non-zero (Google: 173) is decided by OQ-W-1/OQ-P-1; the manifest records `cache_records == source_rows`.
3. **Cache records**: either written (pre-populated, `saveData`) or omitted with `refreshOnLoad="1"`. **Neither is trusted alone:** `refreshOnLoad` is set as belt-and-braces, but the *delivered* file must already display correct pivot output because (a) Protected View/automation may not refresh on open and (b) any `GETPIVOTDATA` read-out depends on it.
4. **Pivot output cells** (the values a pivot displays) are ordinary sheet cells in the saved file. They must be produced by either (a) a real Excel refresh (Excel-native route) or (b) the builder computing the pivot layout/aggregation from the same SQL dataset and writing both the cache and the output cells (non-Excel route), with an independent check that the output equals SQL totals. **Which route is required is a Gate-3 determination (below), not assumed.**
5. **Refresh behaviour (DD-10):** `build → write cache + output → recalc → verify pivot manifest` as explicit steps; stale detection compares cache `recordCount` with source rows and cache refresh time with the data-write time (the Trial-4 client file shows caches dated before the save — file 10 §5.4 — a failure this check would catch).
6. **Grand totals** per function and per profit-centre column are reconciled to SQL at INR 100 (as the Google `Mapping Pivot` reconciliation did).
**Is Excel-native (server-side) automation required? — determination (not a decision).** *Not required by definition:* the OOXML pivot parts can be authored directly and output computed from SQL. *Required only if* the Gate-3 spikes show that no non-Excel route can (a) create pivots that open in the client's Excel without repair, (b) yield recalculated cached values for formulas that read pivots (`GETPIVOTDATA`), and (c) pass the independent verification. Risks if the Excel route is needed: Microsoft does not support unattended server-side Office automation (licence/stability/session constraints — to confirm with client IT), host dependency, performance. The spike set (§8) is designed to answer this with evidence; the **engine is chosen only after** it.

## 4. Recalculation engine (criteria — not decided)
| Option | Capability needed | Risk to verify |
|---|---|---|
| Microsoft Excel on a Windows host (automation) | exact Excel semantics, real pivot refresh | unattended-automation support/licensing, stability, session needs — confirm with client IT |
| LibreOffice headless | recalc + convert | function/format differences (`Err:5xx` codes), pivot fidelity, `IFNA`, whole-column performance |
| Formula-engine / OOXML library (.NET/Java/Python) | in-process recalc + authoring of pivot parts | supported function subset (incl. `GETPIVOTDATA` if chosen), whole-column behaviour, **pivot creation and output** |
| **Contract evaluator** (independent) | evaluate the contract's functions and pivot aggregation from SQL values | must be written/tested separately; **required in addition to, not instead of, an engine** |
**Design requirement:** *two independent verifications* at validate time — (1) engine recalculation of the written file (or real Excel refresh); (2) contract evaluator over SQL data — each compared to SQL `calc` values at INR 100 (file 02 §B). Disagreement ⇒ FAIL. `fullCalcOnLoad` is set; cached values required in the delivered files (OQ-X-2 default: yes).

## 5. Output files
- Deliverables: **client** `.xlsx` and **audit** `.xlsx`, name patterns pending client convention (include period and `run_id` suffix in the audit file; the client tab pattern is §3.2). Sidecar `…manifest.json` per file (hash, sheet manifest, pivot manifest, contract/template/builder versions, `run_id`, `pair_id`, `build_id`, final status).
- Lineage inside the files: audit `WF-6 Run Ledger` and document custom properties of **both** (`run_id`, `pair_id`, `build_id`, `contract_version`).
- No credentials, no personal data beyond report content. (n8n definition exports embed the project owner's address — not the workbooks.)

## 6. Builder validation (fail-closed) — each check returns PASS/FAIL, never a default
| ID | Check | Scope |
|---|---|---|
| V-01 | Opens; OOXML well-formed; no external links, VBA, defined names, slicers; merged cells only where contracted | both |
| V-02 | Sheet list, **order and names** = contract (incl. `fn_report_tab_name` result, ≤ 31, forbidden characters) | both |
| V-03 | Header/first/last data rows, column set/order = contract/SQL counts (`lastRow = firstDataRow + n − 1`; phantom-row guard) | both |
| V-04 | Formula count per sheet; every formula matches its template; no `_xludf`; no hard-coded numbers where formula required | both |
| V-05 | **Recalculation completed** (engine report or Excel refresh) | both |
| V-06 | **Error scan over every non-empty cell of every contract sheet**: error-typed cells ⇒ FAIL (audit: documented exceptions only); literal error-token text on a client sheet ⇒ FAIL; `scanned=TRUE` for **all 8 client tabs** and every audit tab | both |
| V-07 | Recalculated values = SQL values at **INR 100** (full for client tabs; all totals + sample for audit) | both |
| V-08 | Reconciliation lines in the audit workbook = SQL `ctl.reconciliation_result` | audit |
| V-09 | **Pivots:** present, native, definition = contract, source range = computed range, `cache_records == source_rows`, cache refreshed after data write, output grand totals = SQL at INR 100 | client (+audit if any) |
| V-10 | Number formats, widths, merges, panes per contract | client |
| V-11 | Blank/zero/N/A kinds respected | both |
| V-12 | Lineage ids in ledger and properties equal the manifest and SQL | both |
| V-13 | File hash stable between `validate` and `publish`; **pair integrity** (both validated, same `run_id`/`pair_id`) | pair |
| V-14 | **Trace test:** every client-workbook line/pivot total resolvable to ≥ 1 audit-workbook row by key | pair |
Any FAIL ⇒ no publish; the result is structured with sheet/cell coordinates but **no values**.

## 7. Failure, concurrency, security
- One build per `build_id`; per-run lock (file 06 §6). Timeouts/engine crashes ⇒ `FAILED_BUILD`; staging quarantined; re-build with a new `build_id`.
- Service account: read on SQL views, read/write only staging and published zones; no outbound network; temp files removed; logs contain ids, counts and codes only.

## 8. Compatibility spikes for Gate 3 (to be specified and run only after authorisation)
| ID | Question | Pass |
|---|---|---|
| CT-1 | Read the approved template and write 17k+ formulas preserving styles, merges, panes | identical on round-trip |
| CT-2 | Recalculate all contract functions (incl. `IFNA`, whole-column `SUMIFS`, and `GETPIVOTDATA` if OQ-P-1 chooses it) correctly and in time | matches contract evaluator |
| CT-3 | Error values identifiable by type | V-06 testable |
| CT-4 | Month-specific names (`MIS Report For "September-2026"` = 31 chars) in sheet names, formulas, pivot sources, `GETPIVOTDATA` | opens in client Excel, no repair, refs resolve |
| CT-5 | **Create native PivotTables** replicating the client pivot definitions (field names with exact spacing, tabular layout, 15 data fields, 1–3 page fields) over a **computed** range | opens in the client's Excel version without repair; totals correct |
| CT-6 | **Pivot cache maintenance and refresh:** records written vs `refreshOnLoad`; stale-cache detection; output cells correct without a manual refresh | pivot manifest all PASS |
| CT-7 | Engine-saved file with cached values opens without repair prompts | yes |
| CT-8 | Atomic **pair** publish under the chosen storage incl. the OneDrive sync client; no partial/locked/placeholder file visible | yes |
| CT-9 | Determinism: same inputs ⇒ same sheet values/formulas/pivot outputs | yes |
| CT-10 | Memory/time on realistic size (client workbooks are ~7 MB; whole-file load of them previously exhausted memory — never load client reference workbooks wholesale in the service) | within limits |
| CT-11 | **Excel-native determination:** can the non-Excel route satisfy CT-5/6/7 and independent verification? If not, can a supported Excel-automation host be provisioned? | evidence-based engine decision |
| CT-12 | Blank/zero/N/A fidelity; merged ranges; number formats | yes |
