# Client feedback on the April 2026 MIS (engine file `MED_INDIA_MIS_April-2026_8d1cec33.xlsx`) -- 2026-11-23

Reference for checks and formatting: `Trial MIS\MIS\Medreich India - April 26 V2.xlsx`. Four items, all on the engine output. Owner decisions the
same day: (1) dormant units -- follow the client, (2) complete the changes and deploy once, then run every month end to end, (3) Sales Promotion --
follow the client's rule, (4) the formatting of the UPLOAD is the truth.

Everything below was read from the client's own workbooks (April-September 2026 MIS, their `Budget 26 -27.xlsx`) and from the engine's output.

## 1. PL INR C12 (Other Operational Income R & D) -- Budget link  -- DONE, verified in all 6 months

Client formulas (same pattern Apr-Sep): C12 `=Budget!C28` (April), E12 `=D28` (May -- the cell the client calls "D28"), G12 `=E28` (June); from July
`I12 = G28+G30`, `K12 = H28+H30`, `M12 = I28+I30`. Budget row 28 = "R & D Income - Direct"; row 30 = "R & D Income - IC - Med Plc" (0 until July).
* Crosswalk `ooi_rd` -> CONFIRMED (`wf4_report_config.json` -> `R__14`); the July row-30 addition is `mis_wf6a_pl_statements.BUDGET_EXTRA_ROWS`.
* The old test that used `ooi_rd` as its "ambiguous" example now uses `fin_fe` (Budget row 87, still pending).

## 2. PL INR checkpoint (client AT101 = `'PL '!F3/100000 + Net PAT`, must be 0)  -- DONE

* Written by `write_tb_check` after the `PL ` sheet; label + cell note; same address as the client's.
* It found two real engine gaps, both fixed (April PAT was 0.1716 lakh = INR 17,157 off the TB):
  * **Manufacturing Admin Overheads (AT36)** -- the client folds the Manufacturing share of every grouping that has no Manufacturing line
    (Legal & Professional, Sales Promotion, Travelling, Communication; their `Mapping!D9/D15/D16/D18`) into it. `mfg_admin` now has those 4 components.
  * **Dormant units (OQ-P2-02, resolved by the owner: follow the client)** -- units 1120/1150/1460/1715/1799 are Manufacturing in the client's
    `Current month PL` (`G = SUM(L:S)+SUM(X:Y)`). `usp_wf4_build_facts` now defaults to the `CLIENT_WORKBOOK` variant; config `function_units`,
    the builder's `FUNCTION_UNITS`, the oracle and the disclosed-item catalog (R__18) follow. `GOOGLE_CONFIG` stays in `ref.function_unit` for audit.
* Result (generated workbooks, cached values): AT101 = -0.0003 .. +0.0003 lakh in all six months; real Excel recalculation of September: 0 differences
  in 3,058 numeric cells including AT101.

## 3. Budget tab -- formatting of the upload is the truth  -- DONE

The engine only staged the Budget's cell values; the upload's formatting was lost before the workbook was built. New path:
`tools/mis_tester_ui/budget_format.py` reads the upload (hidden rows, row heights, column widths + outline levels, tab colour, gridlines, every cell's
font / fill / number format / borders / alignment, its formulas, cells outside A..S) when a run starts and records it append-only in
`ctl.budget_sheet_format` (V0031, R__28). `usp_wf6_prepare_workbook_payload` (R__22) returns the newest record of the run's period as
`wf4_budget_format`; `mis_wf4_workbook.apply_budget_format` / `_write_budget_exact` rebuild the tab from it (new `StyledSheet.write_exact`,
`claim_all_cells`, `force_col`, `force_row`). Without a captured format (older runs) the zero-row rule `budget_hidden_rows` is the fallback:
it reproduces the client's hidden rows exactly in all six months (hide a number line whose April..current months are all zero; headers and
"FE Revaluation loss" / "Minority lnterest" stay).
* Hidden rows (31): 5-15, 19-24, 29-34, 36, 42, 57-58, 70, 91-92, 94. NOTE: the client un-hides row 30 by hand from July in their MIS; the engine
  follows the UPLOAD (row 30 hidden) as instructed -- the zero-row rule alone would have un-hidden it from July.
* Cell-by-cell comparison, upload vs generated April Budget tab (2,205 cells): number formats, borders, fonts, bold, alignment -- 0 differences.
  Remaining "differences" are cells that are now live formulas where the comparison read the upload's cached value, a theme-colour fill that is the same
  colour as the generated RGB, and trailing spaces the staging strips from two labels.

## 4. BS PL Format -- only processed months visible  -- DONE

`bs_pl_format_columns`: months up to the reporting month visible (USD'K, INR'lakh, spacer); every other column to col 120 hidden (the profile from the
client's multi-year sheet had hidden D:BT -- April itself -- and left stray columns visible). New `StyledSheet.force_visible`.

## Also fixed (found by the real-Excel audit on the way)

* April only: the cached twin of subtotal rows left the two manual YTD lines (Inter-company Sales, Meiji) out of the monthly column although the formula
  includes them, so D10/D20/D27/D28/D54 were stored 7,157 lakh short until Excel recalculated (Excel does recalculate on open). Pre-existing; fixed in
  `mis_wf6a_pl_statements` with a regression test.
* `R__14` and `R__18` were `DELETE`+`INSERT` files; once runs exist the foreign keys (`calc.wf4_pl_inr_result`, `calc.wf6_review`) make that fail.
  Both are now upserts (`MERGE`); the R__14 generator emits it.

## Deployment record (2026-11-23)

* SQL (pilot DB `MedreichMIS_Dev`): V0031; R__14, R__15, R__18, R__22, R__28 applied. Originals kept in `rollback/2026-11-23_budget_format_dormant_units/`.
* Builder: running image tagged `medreich-workbook-builder:mis-v12-rollback-pre-client-feedback-20261123`; new image `mis-v13`; old container kept
  stopped as `medreich-mis-workbook-builder-v12-rollback`; cutover script `tools/redeploy_workbook_builder_v13.py`.
* Runs (through the UI pipeline, real SQL/n8n/File Service/Builder), all `REVIEW`, `chain_completed`, 0 failures: April-September 2026.
  Earlier current reports were superseded with a reason (append-only; legacy harness runs recorded under an md5 of their master run id).
* `tools/run_months_headless.py` (new): supersede + run months in order.

## What still differs from the client's own workbooks

* PL INR AT: April-July match the client's sheet on every line. August and September differ only in amounts the client types by hand and that exist in
  no data: Direct COGS +37.55 lakh (both months), Forwarding -75.1 (both), R&D +37.55 (Aug) / -12.45 (Sep), Laboratory +50.0 (Sep). They need Manual Entries fields (decision).
* USD rates frozen in SQL for these months are test values (89 / 89 / 93 / 93 / 93 / 89) against the client's own 92.4 / 93.3 / 93.6 / 93.68 / 93.88 / 93.92.
  A frozen rate cannot be changed by design; PL USD and BS PL Format USD columns use them. Needs a decision.

## Follow-up decisions (owner, same day) -- IMPLEMENTED and deployed, NOT committed

1. **Typed reclasses are Manual Entries rows (section A2, optional, cumulative YTD, ADDED to the line):** `reclass_cogs_direct_lakh` (PL INR Direct, AT23),
   `reclass_lab_lakh` (Laboratory expenses, AT34), `reclass_forwarding_lakh` (Forwarding / Distribution, AT50), `reclass_rd_expenses_lakh` (R & D Expenses, AT52).
   Client values: Aug COGS -37.55 / Forwarding +75.1 / R&D -37.55; Sep COGS -37.55 / Lab -50 / Forwarding +75.1 / R&D +12.45 (the client types them inside the AT formula).
   Config (`poc_hardcodes` + line `adjustments`) -> R__14 (regenerated), V0032 (default parameter rows), R__15 (ISNULL for sets that pre-date the keys), R__24 (key allowed,
   NOT required, so every earlier input set stays valid), `manual_input_file` (upload reader), `mis_wf6a_manual_entries` (tab + downloadable template).
   Existing Aug/Sep input sets are immutable and do not hold these keys: supersede the report and upload the Manual Entries file with the values above.
2. **USD rate is mandatory** in the UI for a month with no locked rate (`pipeline._usd_rate_plan` now errors; a rate left on file is never used). Months already locked
   (Apr-Sep carry the old test values 89/89/93/93/93/89) cannot be changed by design.
3. **Budget row 30 stays hidden** (the upload is the truth) -- no change.
4. **Plant wise rows 8-9 and Plant wise P&L rows 9-10 (Finance Cost, PAT) are hidden** (`mis_wf6a_plant_sheets._hide_rows`; hidden, not deleted).
Deployed: V0032, R__14/15/24 applied; builder image `mis-v13` rebuilt (previous = tag `mis-v13-pre-reclass-20261123`); UI restarted. Offline suite green apart from the
tests re-stated for the mandatory USD rate / new A2 cell.

