# WF-4/WF-5 GL-level function-split fix: OBR-10 / OBR-11 / OBR-11B applied (2026-11-20)

## Background

The client reported that `PL INR !AT44` (Utilities) and `AT52` (R&D Expenses) did not match
their own leadership-presentation MIS workbook for April 2026 (engine: AT44=65.53 lakh,
AT52=590.77 lakh; client: AT44=80, AT52=576). Both lines are built from the GL-level SGNA /
Manufacturing / R&D function split computed by WF-4 and written into the `Current month PL`
sheet, which the `Mapping ` pivot (and in turn AT44/AT52's `GETPIVOTDATA` formulas) reads.

## Root cause

The client hand-overrides the function split for two specific GLs in their own `Current month PL`
sheet, every month. This was confirmed by reading the **actual Excel formulas** (not cached
values) in the client's own real workbooks:

- **GL 6101510** ("Clinical Trial Expns", grouping "Laboratory expenses"), row 263 in the April
  file: `F263 (SGNA) = SUM(T263:W263)*0` (forced to zero) and `H263 (R&D) = Z263+SUM(T263:W263)`.
  Net effect: the GL's entire normal SGNA-profit-centre amount moves to R&D; Manufacturing (`G`)
  is untouched.
- **GL 5501020** ("Transport Expns", grouping "Forwarding / Distribution"), row 179 in the August
  file: `F179 (SGNA) = SUM(L179:Z179)` (the whole profit-centre range), `G179 = 0`, `H179 = 0`.
  Net effect: the GL's entire amount (normal SGNA + Manufacturing + R&D) moves to SGNA.

This was **already partially recorded** in `ref.wf5_function_reclass` (R__16, from V0020) as
OBR-10 and OBR-11 — but that table's own `$comment` in `wf5_report_config.json` said explicitly
**"WF-5 applies nothing"**. The reclass had been identified and disclosed but never wired into any
calculation, in WF-4 (which drives PL INR) or in WF-5. The recorded amounts were also wrong:
OBR-10 was recorded as a fixed 4.1921 lakh (the real value is a flat **−14.4 lakh every month**,
since it's a one-time April posting carried forward in the GL's cumulative YTD balance — a fixed
amount is wrong the moment the GL's balance changes in a later month); OBR-11 was recorded as
RD→SGNA only, 0.4556 lakh (the client's own formula moves BOTH Manufacturing and R&D into SGNA,
not R&D alone — this half was never recorded at all, now split out as OBR-11B).

## Scope confirmation (all 5 months, April–August 2026)

A full per-GL diff of our engine's `calc.wf4_fact.sgna_lakh / manufacturing_lakh / rd_lakh`
against each client workbook's own `Current month PL` sheet (`Main grouping = 'Expenses'`) was run
for every month with real client data (April, May, June, July, August). Result: **GL 6101510 and
GL 5501020 are the only two GLs whose split differs in a way that affects the R&D total in any
month.** Several other GLs (3141200, 3111200, 6101040, 3141300, 3111300 — all "Forwarding /
Distribution") also show SGNA↔Manufacturing differences, but their combined-function line
(`sga_forwarding = SGNA + MANUFACTURING`) sums both, so the swap cancels to zero and is out of
scope here (not touched). GL 6100100 ("Sales Promotlon") shows a tiny (0.03–0.18 lakh) residual
affecting a *different* PL INR line (row 48) — also out of scope, flagged for a future round, not
applied.

GL 6101510's SGNA swing is a flat **−14.4 lakh every month** (April through August, byte-for-byte
identical) — consistent with a one-time April posting carried forward in cumulative YTD, exactly
as its own formula (`*0` plus an addition elsewhere) would produce. GL 5501020's swing grows with
monthly volume (0.152 → 0.715 → 1.242 → 1.565 → 1.997 lakh, April→August) — consistent with an
ongoing monthly item.

## The fix

1. **New table `ref.wf4_gl_function_override`** (migration `V0028`), modelled as a **fraction of
   the source function's computed amount** (`move_fraction`, both current rows = 1.0, i.e. a 100%
   move) rather than a fixed lakh amount — correct in every period by construction, since the
   underlying GL balance changes month to month. Seeded by the new hand-maintained repeatable
   `R__26_mis_wf4_gl_function_override_data.sql` (same convention as R__18's WF-6 disclosed-item
   catalog) with the two confirmed overrides (GL 5501020 needs two rows: MANUFACTURING→SGNA and
   RD→SGNA).
2. **`mis.usp_wf4_build_facts`** (`R__15_mis_wf4_procs.sql`) now applies the override to the
   SQL-computed `sgna_lakh` / `manufacturing_lakh` / `rd_lakh` before they're written to
   `calc.wf4_fact`, and logs an `INFO`-severity `ctl.finding` row (`WF4_GL_FUNCTION_OVERRIDE_APPLIED`)
   per overridden GL per run, disclosing exactly which move was applied and why.
3. **`services/mis_workbook_builder/mis_wf4_workbook.py`** (`_write_current_month_pl`) writes the
   **matching Excel formula** for these two GLs (`GL_SGNA_TO_RD_OVERRIDE = {6101510}`,
   `GL_FULL_TO_SGNA_OVERRIDE = {5501020}`), mirroring the client's own row-specific formula
   structure, so the written formula and its SQL-set cached value agree on real Excel
   recalculation — this project's own binding "no pasted numbers, formula must equal cache"
   standard (CLAUDE.md §5.4). This was necessary because `Current month PL`'s SGNA/Manufacturing/
   R&D columns are **live SUMIFS formulas over RAW TB**, independently computed from the cached
   value at write time — fixing only the SQL truth without also fixing the formula would have
   produced a published file whose values looked correct until Excel recalculated it, repeating
   exactly the class of defect this project's own WF-4 history already records twice (the CoCd
   pivot-cache bug and the unqualified-sheet-range bug, both phase-6 round two/three).
4. **WF-5 inherits the fix automatically** — it reads WF-4's own `Current month PL` tab verbatim
   (`ref.wf5_function_reclass`'s own `$comment`: "WF-5 inherits from Current Month PL UNCHANGED").
   No WF-5 SQL procedure independently recomputes the function split (confirmed: no
   `FUNCTION_UNITS` / GL-keyed logic found in `mis_wf5_workbook.py`, `mis_wf5_bs_pl_format.py`, or
   `R__17_mis_wf5_procs.sql`), so once `Current month PL`'s own values are correct, WF-5's
   `Plant-wise Operating Statement` / `Plant-wise P&L` pick it up with no separate change.
5. **`ref.wf5_function_reclass` corrected** (via `wf5_report_config.json` → regenerated
   `R__16_mis_wf5_reference_data.sql`): OBR-10's stale amount fixed, OBR-11 split into OBR-11
   (RD→SGNA) and the newly-recorded OBR-11B (MANUFACTURING→SGNA), `wf4_applies`/`wf5_applies`
   flipped to `true`, and the disclosure columns `from_function`/`to_function` widened from
   `varchar(10)` to `varchar(20)` (additive) since "MANUFACTURING" (13 chars) didn't fit.

## Verification evidence

**GL-level ground truth, all 5 months** (SQL `calc.wf4_fact` vs. the client's own `Current month
PL` row, post-fix): exact match on GL 6101510 and GL 5501020's SGNA/Manufacturing/R&D split in
every month checked.

**AT44 / AT52 vs. the client's own PL INR cell, all 5 months** (engine, post-fix, vs. client's
actual `PL INR !AT44`/`AT52` cached cell value):

| Month | AT44 (engine) | AT44 (client) | AT52 (engine) | AT52 (client) |
|---|---|---|---|---|
| April | 79.9306 | 79.9306181 | 576.2134 | 576.2134446 |
| May | 139.2502 | 139.250182 | 1293.4564 | 1293.4564001 |
| June | 189.2407 | 189.2406863 | 1737.7248 | 1737.7248016 |
| July | 235.8435 | 235.8434711 | 2065.1287 | 2065.1287367 |
| August | 291.7453 | 291.7453224 | 2477.7135 | **2440.1635** |

All five months re-run through the real, live engine end to end (not just the offline oracle) via
`tools/run_ui_job_headless.py`, run_ids `MED-MIS-20261120-182028-c8cd9c` (April),
`MED-MIS-20261120-183544-756c0f` (May), `MED-MIS-20261120-183715-cdd88b` (June),
`MED-MIS-20261120-183858-1a350f` (July), `MED-MIS-20261120-182722-95f7fc` (August) — every one
`status=REVIEW`, `chain_completed=True`, `failure_count=0`. Four of five months match the client's
own actual `PL INR !AT44`/`AT52` cell value to within normal floating-point/rounding noise; August's
AT52 is the one disclosed exception, below.

**Disclosed, not fixed — August's AT52 cell appears stale in the client's own file.** August is
the only month where the client's own cached `AT52` cell (2440.1635) disagrees with the figure the
same consistent formula produces from their own `Current month PL` GL-level data (2477.7135) — a
37.55 lakh gap. April/May/June/July's actual cells match the GL-level computation essentially
exactly (all within rounding). This is the same class of issue already documented elsewhere in
this project as **OQ-V-1** (different `GETPIVOTDATA`/pivot-cache refresh states producing
different results from identical underlying data) — it is not evidence against this fix (August's
AT44 and every GL-level figure checked for August DOES match), and forcing our engine's output to
match the stale cell would mean deliberately reproducing the client's own cache-staleness, not
their intended figure. Recommend the client re-refresh their August workbook's pivots before using
it as a comparison reference; no engine change is warranted for this one cell.

## Real engine verification (not just offline tests)

Offline-green does not prove the real orchestration exercises a fix — this was learned the hard
way earlier the same day (a side-by-side test container on the default bridge network was
silently bypassed by n8n, which resolves the builder by Docker DNS name on the `mis-net` network).
This fix was verified the correct way:

1. Builder image rebuilt from the current `Dockerfile.mis` (the 2026-11-20 standalone-base
   isolation refactor) with this fix's code, tagged `medreich-workbook-builder:mis-v11-obr-fix-test`.
   Previous running image (`mis-v10`) tagged as rollback:
   `medreich-workbook-builder:mis-v10-rollback-pre-obr-fix-20261120` (confirmed byte-identical to
   the running image before cutover).
2. Reversible swap: stopped `medreich-mis-workbook-builder`, renamed aside (nothing deleted),
   started the new image under the exact same container name on `mis-net` (same port/mount/env),
   confirmed `/healthz` HTTP 200.
3. Ran April (`MED-MIS-20261120-182028-c8cd9c`, `status=REVIEW`, `chain_completed=True`,
   `failure_count=0`) and August (`MED-MIS-20261120-182722-95f7fc`, same) through the real
   `tools/run_ui_job_headless.py` Direct-mode pipeline — the actual production code path, not a
   standalone build.
4. Inspected the real published `.xlsx` files: GL-level split, `AT44`, `AT52` all confirmed as
   above.
5. **Real Excel-COM recalculation audit** (`tools/verify/recalc_vs_cached_audit.py`, pywin32 — the
   same gold-standard check this project has used since phase 6) on the April output: **0
   mismatches across 3,404 `Current month PL` cells and 409 `PL INR ` cells.** This confirms the
   written formula and its cached value agree on genuine Excel recalculation, not just that the
   cached number looks right.
6. Cutover made permanent: `mis-v11-obr-fix-test` also tagged `medreich-workbook-builder:mis-v11`
   and left running as the production builder (not reverted). Confirmed the new `ctl.finding`
   disclosure rows actually fired on the real April run (`WF4_GL_FUNCTION_OVERRIDE_APPLIED`,
   `INFO`, one row per override direction — GL 5501020's two moves and GL 6101510's one).
7. Local job result folders from this verification run deleted
   (`tools/mis_tester_ui/results/8c6b3e6a.../`, `.../c73af54c.../`) — no SQL run rows were deleted
   (project no-deletion policy on `run.run`/`calc.*`).

## Offline test suite

Full suite before and after: see the session's final report for exact counts. No regression
expected beyond the 3 already-documented, pre-existing WF-0 failures (confirmed unrelated via
`git stash` earlier the same day: `test_mis_wf0_v2_evidence.py::test_v1_workflows_unchanged_since_the_backup`,
`test_mis_wf0_workflows_static.py::test_inactive_and_isolated` ×2 — n8n URL-constant drift vs. a
frozen evidence hash, unrelated to WF-4/WF-5/the function split).

## Files changed

- `sql/migrations/V0028__mis_wf4_gl_function_override.sql` (new)
- `sql/rollback/V0028_rollback.sql` (new)
- `sql/repeatable/R__26_mis_wf4_gl_function_override_data.sql` (new)
- `sql/repeatable/R__15_mis_wf4_procs.sql` (amended: `usp_wf4_build_facts`)
- `sql/repeatable/R__16_mis_wf5_reference_data.sql` (regenerated from config, not hand-edited)
- `sql/tools/gen_mis_wf5_reference.py` (comment text corrected)
- `services/mis_workbook_builder/wf5_report_config.json` (OBR-10/11/11B corrected)
- `services/mis_workbook_builder/mis_wf4_workbook.py` (`_write_current_month_pl`: two new override
  branches)
- Pre-change copies preserved: `rollback/2026-11-20_obr10_obr11_fix/*.ORIGINAL.*`

## Not touched (explicitly out of scope)

- GL 6100100 ("Sales Promotlon") — a small (0.03–0.18 lakh) residual affecting PL INR row 48, a
  different line than AT44/AT52. Flagged for a future round.
- The "Forwarding / Distribution" GLs' SGNA↔Manufacturing differences (3141200, 3111200, 6101040,
  3141300, 3111300) — these cancel to zero in `sga_forwarding`'s own SGNA+Manufacturing formula,
  so they don't affect any reported figure; not applied.
- OQ-P2-02 (the dormant-unit Manufacturing split, `GOOGLE_CONFIG` vs `CLIENT_WORKBOOK` variant) —
  a separate, already-documented, still-open owner/Finance decision. Not touched by this fix.
