# 01 — Existing Workflow → Target Architecture Mapping

**Basis:** `phase1/wf0…wf6_logic.py` (read), `phase1/validate.py`, `config/*.json`, `CLAUDE.md`, the deployed definitions preserved in `M0-Baseline/snapshots/`, and the Trial-4 export. Tags **[F]/[I]/[M]** as in file 00.
Target roles: **SQL** = versioned stored procedures/set-based logic; **n8n** = trigger, sequencing, file hand-off, call SQL/builder, route on returned status, notify; **Builder** = Excel Workbook Builder Service (template + contract, recalculation, validation, atomic publish).

## 0a. Approved decisions applied in this revision (2026-10-21)
- **Two deliverables per run:** an **8-tab client workbook** and a **separate audit workbook** (file 05 §3A). The Google single 25-tab workbook is *not* the target shape; its tabs are redistributed: client tabs → client workbook; `RAW TB`, `Budget 26-27`, `Config`, `Control`, `COA`, `TB Current month`, `TB Review`, `WF-3 *`, `WF-4 Config/Recon/Review`, `WF-5 Config/Review`, `WF-6 Run Ledger` → audit workbook (exact membership pending OQ-W-1/OQ-W-3). Working tabs that the client's pivots/formulas depend on (e.g. `Current Month PL`, the pivot source) must live where the client workbook's formulas and **native pivot caches** can reach them — see file 05 §3A.3.
- **Tolerance INR 100** applies to **every** reconciliation, including WF-4/WF-5 (Google used 0.01 lakh = ₹1,000 there; that is a defect not carried over).
- **WF-0.2 → WF-1 hand-off confirmed:** WF-0.2's released RAW TB *is* WF-1's input (DD-3 confirmed, file 04).
- **Native pivots required** (WF-4 `Mapping Pivot`, WF-5 `Plant-wise Income & Expense Pivot`, and any other client pivot confirmed in OQ-W-1).
- **Nature mismatch:** behaviour that preserves the expected client report format/values; severity pending the residual approval (file 02 D-1).
- **Reference artefacts** for layout, pivots, formulas, values and golden tests: file 10 §7.

## 0. Overview
| Existing | Google-era role | Target | Notes |
|---|---|---|---|
| WF-0.1 `RbcRWjehIlYJVNaR` (10 nodes) | clean/validate/aggregate FBL3N + KE5Z, route by KE5Z GL master, D-095 source selection | **OPMIS-WF-0.1** | SQL does all rules |
| WF-0.2 `4nf2Ik7FhDjO7qvf` (14 nodes) | join onto RAW TB by (GL,PC); K, M, AC; ₹100 reconciliation; release gate | **OPMIS-WF-0.2** | |
| WF-1 `1ztywnj2bwbRLtUb` (23) | validate RAW TB + Budget, create output spreadsheet, copy/format | **OPMIS-WF-1** | no spreadsheet to create — becomes *run initialisation + input registration + workbook staging* |
| WF-2 `yxTzu1rsR0jIvKXk` (16, LOCKED) | TB Current month, COA, TB Review | **OPMIS-WF-2** | locked behaviour = contract to match, not code to copy |
| WF-3 `Q8RyFZgmpwcUPJHe` (38) | mapping (Reference PL/BS), exclusions, FX, budget | **OPMIS-WF-3** | |
| WF-4 `883K93gKSxLiyOLe` (33) | Current Month PL, PL INR, Mapping Pivot, budget recon | **OPMIS-WF-4** | |
| WF-5 `ygBkKMIQE7ioyLUj` (30) | plant reports, R1–R6 | **OPMIS-WF-5** | |
| WF-6 `uFfe6CNEK7r39KNS` (30) | orchestrator, controls, ledger, registry | **OPMIS-WF-6** | **redesigned controls** (file 04 §6); the Google WF-6 is not corrected |
| WF-Main / WF-Error | legacy skeleton / error | OPMIS-WF-99 (error/notify, provisional) | |

**Important structural change [F]:** in the Google design every stage re-reads the previous stage's spreadsheet tabs and carries values as text/arrays in n8n. In the target, stages communicate **only through SQL tables keyed by `run_id`**; the workbook is a *rendering* of SQL results produced once, by the builder (file 05). This removes the re-read/range-limit class of defect (WF-6 H1, file 02 §F-1).

---
## WF-0.1 — SAP Input Processing → OPMIS-WF-0.1
- **Business responsibility [F]:** turn the SAP exports FBL3N (line items) and KE5Z (CO-PA/profit-centre totals) into one clean `(GL, Profit Centre) → amount` source, each GL taken from its **authoritative source** (`ke5z_gl_list` membership → KE5Z, else FBL3N); pending exceptions handed to WF-0.2.
- **Inputs [F]:** FBL3N and KE5Z sheets (Google sheets, SAP layout with junk/blank/total rows), run context (`run_id`, company code `1000`, optional reporting period), config `config/wf0-raw-tb-config.json` (`ke5z_gl_list`, 15 approved profit centres, precision decimals = 3).
- **Outputs [F]:** `AggregatedRecord(gl, pc, source, amount[3dp], expected_source, source_decision, validation_status, exception_code)`, findings (`ValidationError`: code/severity/source/sheet/row/field/actual/expected/message), cleanup and aggregation summaries, `status` PASS/FAIL, `proceed`.
- **Rules / transformations [F]:** `clean_sap_rows` (blank / non-data rows excluded with INFO finding, key = plausible GL); required-column location by header alias (`_locate_columns`); GL numeric; profit centre ∈ approved 15 (`_pc_code` normalisation); amount numeric non-blank (thousand separators stripped); posting date `DD.MM.YYYY` and, if a period is declared, within `fy_start..period_end`; per-row company code if a column exists, else the declared run company code with a **recorded limitation**; `aggregate_*` = keyed SUM by (GL,PC), order-independent, `round_money` (3 dp) at the aggregation boundary only; `resolve_source_selection` rules 1–3 (authoritative used; non-authoritative discarded with INFO; absent authoritative + present other ⇒ `EXCEPTION_PENDING`, handed to WF-0.2); `validate_run_context` (company code = 1000; period well-formed). **Any BLOCKING finding ⇒ FAIL, `proceed=false`.**
- **Google-specific [F]:** reads two named tabs of a Google spreadsheet via Sheets API; "fbl3n/ke5z spreadsheet-id equality" redundancy check; Google credential nodes.
- **Moves to SQL:** all of the above as set-based procedures over staged rows (file 03 §4). Row identity (`source_row`) is preserved for findings.
- **Stays in n8n:** detect file arrival/manual trigger, call register-file and process procedures, route on returned `proceed`, notify.
- **Builder generates:** nothing (WF-0 feeds SQL; the RAW TB working output is produced in WF-0.2/WF-1 context — see OQ-W0-3).
- **Required tests:** equivalence vs `run_wf0_1` on `test_wf0_logic.py` (109), `test_wf0_1.py` (33) fixtures; the live-data case (35,792 FBL3N rows → 473 + 69 = 542 aggregated records, doc 08 M4-1); order-shuffle invariance; 7401000 routing cases.
- **Unknowns / approvals:** SAP export **format delivered** (xlsx/csv/txt, header stability) — OQ-F-2 [M]; whether a per-row Company Code exists in production; reporting-period declaration source; POC FBL3N rows for 7401000 (OQ-W0-2).

## WF-0.2 — RAW TB Build, Reconciliation & Release → OPMIS-WF-0.2
- **Responsibility [F]:** join the aggregated source onto the existing **RAW TB** by (GL, PC) to build unit columns N:AB, compute `K = G+H−I`, `M = J−K`, `AC = PlantTotal − K` for PL rows, reconcile within **₹100** (full-precision comparison, rounding only for display), release gate.
- **Inputs [F]:** `RAW TB` tab (header detected within first 10 rows), aggregated source, run context, `wf0_cfg.reconciliation.tolerance_inr = 100`.
- **Outputs [F]:** `EnrichedRawTbRow` (gl, nature, company code, G,H,I,J,K,M, `plant_values{pc→amount|None}`, plant_total, AC, recon_status PASS/FAIL/NOT_APPLICABLE, short_text, source_row), `Wf02Result` with `status`, `proceed`, `reconciliation_summary`.
- **Rules [F]:** Nature **always** derived (`classify_bs_pl`: GL < 2,999,999 ⇒ BS else PL); supplied Nature differing ⇒ **INFO** `WF0_NATURE_MISMATCH` + auto-correct (see file 02 §D-1); duplicate RAW TB GL ⇒ BLOCKING; `build_gl_pc_lookup` (duplicate key / malformed ⇒ BLOCKING; PENDING records excluded); `check_aggregate_gl_universe` (aggregate GL absent from RAW TB ⇒ BLOCKING); **blank (no aggregate) ≠ zero** for a profit-centre cell but contributes 0 to the total; D-095 pending exceptions accepted only if `|pending_total − K| ≤ tolerance` (INFO `EXCEPTION_ACCEPTED`) else BLOCKING `…_REJECTED`; BS rows ⇒ `AC = 0`, `NOT_APPLICABLE`; upstream WF-0.1 not passed ⇒ BLOCKING `UPSTREAM_WF01_NOT_PASSED`.
- **Google-specific:** Sheets read/write of RAW TB; cell-address row math.
- **SQL:** all; the RAW TB lines become `stg.raw_tb_line` + `calc.raw_tb_enriched` with the unit matrix held **long** (`gl, pc, amount`) and pivoted only by the builder.
- **n8n:** call procedures, route on release gate.
- **Builder:** the `RAW TB` sheet (K, M, AC, N:AB) as part of the workbook (file 05 §3).
- **Tests:** equivalence vs `run_wf0_2` (`test_wf0_2.py` 40 tests): tolerance boundary (100.0004 stays FAIL), accept/reject exception scenarios, blank-vs-zero, BS NOT_APPLICABLE, duplicate GL.
- **Unknowns:** meaning of RAW TB column L (OQ-B-6/OQ-W0-1, carried as-is); `RAW TB!AD:AE` helper formulas provenance (OQ-T-9); **RESOLVED (owner 2026-10-21): WF-0.2 produces the RAW TB consumed by WF-1** (OQ-W0-3 closed; DD-3, file 04). Residual detail: the exact RAW TB shape WF-1 validates (header labels B..M, unit columns N..AB) must equal the WF-0.2 output shape — a conformance test (file 07, T6) rather than a question.

## WF-1 — Inputs → OPMIS-WF-1
- **Responsibility [F]:** validate the two inputs (RAW TB structure, Budget 26-27 structure), create a **new** output spreadsheet (never mutate input), copy/format tabs, write `Config` + `Control`, read back four tabs, `WF-1 Result` PASS/FAIL.
- **Rules [F]:** header labels B..M tolerant-prefix match; 15 unit headers N..AB in the exact order `1410,1120,1130,1150,1460,1700,1715,1799,1000,1010,1900,1910,1170,1180,1510`; data-row count within configured bounds; GL column integer-like; Budget identifier column/row bounds (`phase1/validate.py`: `validate_raw_tb`, `validate_budget`); write guard (output id exists and ≠ input id); validation before create; `Control` initial status `VALIDATION PASS`.
- **Google-specific [F]:** Drive create/copy/move, `values.get` single-range reads (quota lesson D-036), output-sheet title expression (BUG-5 `={{ }}` leakage — defect, **not** carried).
- **SQL:** structural validation of staged RAW TB/Budget (header labels, unit order, counts), input registration (hash, size, source), run creation (`run_id`), immutability (input hashed before/after).
- **n8n:** accept the input files, call register/validate, create the run folder (file 06), start children.
- **Builder:** *workbook staging* — instantiates **both** approved templates (client workbook, audit workbook) into the run's staging folder; no business content. The client-facing tab name(s) follow `MIS Report For "Month-Year"` (scope pending OQ-W-2) and the month/year values come from the run's reporting period (SQL), never from the system clock.
- **Tests:** equivalence vs `validate.py` (`test_phase1.py` 43 tests incl. WF-1 generator assertions mapped to equivalent target assertions); hash-before/after immutability; title never contains an unresolved expression (target: title is built by SQL/builder and asserted resolved).
- **Unknowns:** whether RAW TB/Budget arrive as separate files or inside one workbook; whether the Budget sheet layout is stable (OQ-X-…); naming of the run output (client convention).

## WF-2 — TB Current Month → OPMIS-WF-2 (behaviour LOCKED in Google)
- **Responsibility [F]:** build `TB Current month` (company-wide per-GL record with unit split), include COA lookup, `TB Review`; **actual** layout header row 4, first data row 5, last = `5 + glCount − 1`.
- **Rules [F]:** RAW_TB_DRIVEN universe (GL set = RAW TB GLs, BS asc then PL asc); `classify_bs_pl`; per-PL-GL reconciliation `|(G+H−I) − Σunits| ≤ 100` (`reconcile_pl`; equality passes); unmapped PL GL against the 299-row COA ⇒ FAIL; COA-only PL GL ⇒ informational; GL 3104000 ⇒ Sales / Other Operational Income Toll; universe-complete check; deterministic status ladder (`evaluate_status`). Row-boundary lessons (`lastRow = firstDataRow + n − 1`, canonical row variable, phantom-row guard) become **tests of the builder**, not SQL concerns (SQL has no row offsets).
- **Google-specific:** formula writes with A1 addresses (the H390→$D391 bug class); `TB Current month` AA:AB:AC (COA VLOOKUP by GL only + derived status) — **WF-2 invention, not in the client's own sheet** (D-064c); export shows cached `#NAME?` (`_xludf.IFNA`).
- **SQL:** TB Current month rows, COA join, review findings, reconciliation, status.
- **Builder:** the `TB Current month`, `COA`/`TB Review` sheets with live formulas as per contract; AA:AC treatment is a **decision** (OQ-T-3).
- **Tests:** `test_wf2_logic.py` (25) + `test_wf2.py` (24) equivalents; the 299-row COA byte-equality as a reference-data load check.
- **Unknowns:** AA/AB/AC keep-or-drop (OQ-T-3); whether to key by CoCd+GL (D-064c recommendation, deferred).

## WF-3 — Mapping + Currency + Budget → OPMIS-WF-3
- **Responsibility [F]:** apply approved GL exclusions (GL 2799998), validate the client's **Reference PL/BS mapping** (PL tab D/E, BS tab F/G), two-layer mapping (operational primary, COA enrichment), `AUTHORITY_DISAGREEMENT` (non-blocking) vs genuine `CONFLICT` (blocking) vs `UNMAPPED` (FAIL), FX (POC_STATIC 93.68 TT_SELL, `USD = INR / rate`), budget normalisation (`join_eligible`, duplicate/conflicting key checks), regenerate controlled `PL` / `BS` tabs with **live SUMIFS** amount columns into `TB Current month`.
- **Rules [F]:** `apply_mapping`, `resolve_gl_mapping`, `validate_operational_records`, `build_operational_index`, `normalize_budget`, `convert_inr_to_usd` (2 dp), `evaluate_wf3_status`; nature selects the source sheet (PL GL → PL index only); wrong-sheet mapping ⇒ blocking. **BUDGET FX (85/80) recorded, never applied; ACTUAL FX never applied to budget.** FX provider nodes exist but are **not wired** (future SBI feed).
- **Google-specific:** reads the Reference PL/BS **Google Sheet**; SBI CSV on GitHub (unwired); `PL`/`BS` tabs.
- **SQL:** `ref.mapping_pl/mapping_bs/approved_gl_exclusion/coa_gl/fx_rate` (versioned), `calc.mapping_resolved`, `calc.gl_amount_fx`, `calc.budget_normalized`, findings.
- **n8n:** load reference snapshot (file) → call SQL; no logic.
- **Builder:** `PL`, `BS`, `WF-3 Normalized`, `WF-3 Budget`, `WF-3 Review`, `WF-3 FX` sheets.
- **Tests:** `test_wf3_logic.py` (50), `test_wf3_mapping_logic.py` (16), `test_wf3_fx_logic.py` (17), `test_wf3.py` (47) equivalents; real-data counts (PL 300 / BS 553 / TB 386 → excluded 1 → included 385 → mapped 385, unmapped 0, authority disagreements 40 — **flagged: OQ-T-4/C-05**).
- **Unknowns:** how the Reference PL/BS mapping is maintained outside Google (OQ-R-1); live Reference sheet vs COA divergences (OQ-T-4); **WF-3 `Section` from COA vs WF-4 section from `op_main` via `section_by_main`** — two derivations of a similarly-named attribute (file 02 §D-2); FX source in production (POC rate is a locked POC convention only).

## WF-4 — Consolidated MIS Reporting Engine → OPMIS-WF-4
- **Responsibility [F]:** the client MIS package: `Current Month PL` (detailed GL × plant fact table, live SUMIFS into `TB Current month`), `Mapping Pivot` (native PivotTable, RAW sign), `PL INR` (fold lines transcribed from the client's own formulas; Actual via SUMIFS into `Current Month PL`; Budget via the static **crosswalk**), `WF-4 Config/Recon/Review`.
- **Rules [F]:** single PL classification authority = the `PL` tab via `WF-3 Normalized` (`op_main`, `op_mapping` verbatim); `section_of` via `section_by_main`; profit-centre header accepted only if `^\d{3,5}$` (BUG-1); function split MANUFACTURING {1410,1130,1700,1170,1180} / SGNA {1000,1010,1900,1910} / RD {1510}, dormant dropped; R&D Expenses = whole R&D column; COGS incl. Contra; Revenue/Other income sign −1; **POC hard-codes** (manpower ±1010 L Actual-side only; IC Sales USD 7603.76; Meiji 817; Sales Promotion IC 363.36; AY13 31.63, AY22 0, AY27 18.59, AY33 0 — D-082 geography); 4-level budget recon (Source − Consumed − Intentionally-unconsumed = **Residual 0**, else hard FAIL); PL recon identities incl. BUG-3 `opex_plinr == opex_folded − AY27`; function reclass OBR-10/11 **disclosed only**; MTD blank (OBR-7).
- **Precision [F]:** facts 6 dp, CMPL rows 2 dp, PL INR 4 dp (file 02 §C).
- **Google-specific:** `updateCells`/`pivotTable` batch; USER_ENTERED formula writes; `GETPIVOTDATA` avoided; tab read-backs with `FORMULA` render.
- **SQL:** `calc.reporting_fact`, `calc.current_month_pl`, `calc.pl_inr_line` (+ definition tables `ref.pl_inr_line_def`, `ref.pl_inr_fold_rule`, `ref.budget_crosswalk`), recon tables, review rows.
- **Builder:** `Current Month PL`, `PL INR`, `Mapping Pivot` (pivot + source range), `WF-4 *` tabs.
- **Tests:** `test_wf4_logic.py` (48), `test_wf4.py` (46), `test_wf4_pl_authority.py` (14), D-081/D-082 tests, etc.; Trial-4 PL INR parity.
- **Decided (2026-10-21):** tolerance **INR 100** for every WF-4 identity/recon (the Google 0.01 L = ₹1,000 comparison is not reproduced; comparisons run in rupees at full precision); **native pivots required** (pivot cache source = the `Current Month PL` fact range, maintained per file 05 §3.6).
- **Unknowns:** whether `PL INR` reads pivots with `GETPIVOTDATA` as the client file does, or via SUMIFS (OQ-P-1, file 10 §4); PAT/line differences of 0.05–0.06 lakh between Client Trial-4 and the POC export (OQ-V-1); Trial-4 negative `Direct Sales USD` (OQ-T-6); deployed WF-4 JSON version (OQ-T-7).

## WF-5 — Plant-Level MIS Engine → OPMIS-WF-5
- **Responsibility [F]:** `Plant-wise Income & Expense Pivot` (native pivot), `Plant-wise Operating Statement`, `Plant-wise P&L` (two **distinct** client row structures, D-066), `WF-5 Config/Review`; plant columns config-driven (Unit-1/3/4/7/8, R&D, CO, Other, Total; every profit centre in exactly one column; Japan excluded; Unit-7 = POC validated plant).
- **Rules [F]:** `parse_current_month_pl`, `build_plant_columns`, `build_pivot_spec`, `build_operating_statement`, `build_plant_pl`, `render_*_a1`, `scan_error_tokens`, `reconciliation` R1–R6, `build_review`, `evaluate_wf5_status`; per-plant COGS = N/A (OBR-12); plant MTD blank; hedging row N/A (OBR-18); export reallocation (Row 16) **not applied**, disclosed (OBR-3); `manual_adjustment_register` PWA-1…PWA-11 disclosed, none applied; percentages `=IF(den=0,"",num/den)`.
- **Precision [F]:** 4 dp.
- **SQL:** `calc.plant_fact`, `calc.plant_os_line`, `calc.plant_pl_line`, recon R1–R6, review.
- **Builder:** the five WF-5 tabs, **including the formula-driven row layout** from config.
- **Tests:** `test_wf5_logic.py` (50), `test_wf5.py` (35), `test_wf5_config.py` (14), `test_wf5_d066.py` (16), read-back/metadata (9).
- **Unknowns:** plant-layout sign-offs (OQ-B-5, -14, -18, -19, -20). *(Revision 2: the earlier "33-char name" item is replaced — the Google export itself truncated the name to 31 characters, and the client's own sheet `Plant wise income and exp pivot` is exactly 31; target tab names follow OQ-W-2.)* Native pivots are required (decided); which of the client's six plant-pivot shapes the target reproduces: OQ-W-1.

## WF-6 — Master Orchestrator → OPMIS-WF-6
- **Responsibility [F]:** mint one `run_id`, call WF-1…WF-5 sequentially with a run context, stop on a blocking failure (4 gates), **aggregate the children's existing results (recalculates nothing financial)**, independent controls, review registry, `WF-6 Run Ledger` tab + `MIS Run Registry` (separate central sheet, appended), return PASS/REVIEW/FAIL.
- **Google defects to eliminate [F] — details in file 02 §F and file 04 §6:** control data collection via repeated `ranges` parameters returned one sheet (run 10110 FAIL "run_id MISMATCH" while all tabs agree — hypothesis H1, unverified in UI); fail-open defaults in the oracle (`expected_tabs`/`title_resolved` default OK in `decide_final_status`; error scan only over tabs *present*; vacuous tolerance check; absent child keys not detected); stale status labels; ₹100 vs 0.01-lakh tolerance mismatch.
- **Target:** run orchestration in n8n (thin), **all control evaluation in SQL** over control data that is *complete-by-construction* (rows in SQL tables, with expected-count assertions), ledger as an immutable SQL table, "registry" as an append-only SQL table (visible failure on write error), workbook ledger tab by the builder.
- **Tests:** `test_wf6_logic.py` (50) / `test_wf6.py` (21) / config + trial tests as **positive** equivalence for the retained behaviour **plus a new negative-control suite** (file 07 §5) for every fail-open path.
- **Unknowns:** registry location/access in the target (SQL table vs a file); notification channel (OQ-O-3); who approves REVIEW runs (OQ-O-1).

## Cross-workflow data hand-offs (target)
`stg.* (per run)` → `calc.* (per run)` → `ctl.* (per run)`; the workbook is built from `calc.*` + `ref.*` snapshots **pinned by version hash in the run record**. The only values crossing the n8n boundary are: `run_id`, file ids/hashes, procedure return codes (`status`, `proceed`, counts), builder request/response manifests.
