# Manual Entries live in the workbook (2026-11-20)

Owner decision, 2026-11-20 (this supersedes the upload design written earlier the same day): **the Manual Entries workbook is not uploaded
with a run.** The engine runs, the customer downloads the workbook, and types this month's values into its `Manual Entries` tab. Every
dependent sheet updates by live formula, which is what the tab is for. Feeding the typed values back into SQL is a **later revision phase**,
after deployment.

It also supersedes the V0024 table design of 2026-11-19 (`pilot-environment-and-manual-entries.md` §D), where Finance typed values into the UI.

---

## 1. How a run gets its manual values

A run never asks the customer for them. It makes sure its reporting period has an **input set** (`mis.usp_manual_input_ensure`):

| Situation | What happens | What the tab says |
|---|---|---|
| The period already has a set | that set is used; **nothing is created or changed** | the set's own origin |
| No set, but an earlier month has one | the latest earlier month's values are **carried forward** | `CARRIED FORWARD from 2026-11 - confirm or overtype for this month` |
| No earlier month at all | every required input starts at **0** | `NOT ENTERED - no earlier month on file; type this month's value here` |
| Seeded from the client's own file | §2 | `Seeded from the client's own monthly workbook (input set N)` |

So a December run shows November's figures, clearly marked as last month's, and the customer overtypes the ones that changed. WF-4 calculates
from the same set (`calc.wf4_result.manual_input_set_id`), so SQL and the workbook agree on what the run was computed with.

**Why SQL needs a value at all:** later months' monthly columns are derived from each month's stored run. If December's stored run carried no
manual adjustment while December's YTD column did, a January run would push the whole year's adjustment into one column.

**Carry-forward is a starting point, never a fact.** The client's own figures prove it: the asset-sale loss reclass runs 17.27, 17.27, 17.27,
18.59, 18.59, then **falls to 14.73** in September. These values do not only rise, so each month genuinely needs confirming.

**What is NOT yet closed:** the values the customer types into the downloaded workbook do not come back to SQL. Until the revision phase,
SQL holds the carried-forward figures while the delivered workbook holds the typed ones. That is a **known, deliberate gap**, not a defect —
but it means the stored figures for a month are only as good as its input set.

## 2. Seeding April to September

The first months have nothing to carry forward, so they are seeded once from the client's own workbooks with
`tools/seed_manual_inputs.py` (dry run by default; `--apply` writes). It reads the client's own cells — `Mapping!B29` and `PL INR` `AT49`,
`AT8`, `AT9`, `AX13`, `AX22`, `AX27`, `AX33`, `AT71` — checks every required input is present, and stores one immutable set per month with
origin `SEEDED`. A period that already has a set is skipped, never replaced.

Seeded: **2026-04 … 2026-09** (sets 3–8). **RAW TBs exist only for April–August**, so September's values are stored but that month cannot be
run until its RAW TB arrives. October and November are not seeded — the client has not supplied those files.

## 3. The inputs

**Required** (nine; blank is refused, type 0 when there is none). Wording taken from the client's own April 26 V2 sheet:

| Input key | The client's line |
|---|---|
| `manpower_reclass_lakh` | HO to plant manpower reclass (also `Mapping!B29`, which links to this cell) |
| `sales_promotion_ic_lakh` | Sales Promotion IC |
| `intercompany_sales_usd_lakh` | Inter-company Sales USD |
| `meiji_sales_lakh` | Meiji sales |
| `adj_ay13_lakh` | Reclass of EPCG depreciation — Dr Other Income, Cr Depreciation |
| `adj_ay22_lakh` | Reclass of asset-sale **profit** — Dr Other Income, Cr Non-Operational Income |
| `adj_ay27_residual_lakh` | Reclass of asset-sale **loss/disposal** — Dr Non-Operational Income, Cr Loss on sale of asset |
| `adj_ay33_lakh` | the client's row 33 (unlabelled; blank in Apr–Aug, entered as 0) |
| `other_income_gl_adj_lakh` | Other income GL adjustment (AT71; 0 in Apr–Aug) |

**Optional** (blank allowed, shows N/A): `cogs_rmpm:<plant>`, `cogs_other:<plant>`, `japan:<line>`, `exports_realloc:<plant>:<period>`.

**EPCG / asset-sale mapping — now evidenced, not guessed.** The earlier report said this was unconfirmed. The client's April 26 V2 sheet
settles it: the three labelled blocks at AW12/AW20/AW25 carry `AX13` (EPCG, 7.78), `AX22` (asset-sale profit, 0) and `AX27` (asset-sale
loss, 17.27), and the sheet's own `AT73 = AY28+AY34` puts the **loss on Extraordinary Expenses** — which is where this engine already puts
it. Finance should still confirm the wording of row 33 (`adj_ay33_lakh`), which the client sheet leaves unlabelled and blank.

## 4. What changed

| File | Change |
|---|---|
| `sql/migrations/V0025__mis_manual_input_sets.sql` | **new, additive**: `ctl.manual_input_set` / `_value` (immutable via INSTEAD OF triggers), `calc.wf4_result.manual_input_set_id` |
| `sql/migrations/V0026__mis_manual_input_origin.sql` | **new, additive**: `origin` (`UPLOAD`/`SEEDED`/`CARRIED_FORWARD`/`EMPTY`) and `carried_from`, so the tab states the truth instead of presenting a carried figure as confirmed |
| `sql/repeatable/R__24_mis_manual_input_procs.sql` | **new**: `fn_manual_required_keys`, `fn_manual_value`, `usp_manual_input_load`, `usp_manual_input_values`, and **`usp_manual_input_ensure`** (the carry-forward, idempotent) |
| `sql/repeatable/R__15_mis_wf4_procs.sql` | WF-4 binds to the period's set and reads every manual value from it instead of `ref.parameter`; refuses with `THROW 50450` when the period has no set |
| `sql/repeatable/R__22_mis_wf6c_procs.sql` | the payload returns the period's set (and its `origin`/`carried_from`) |
| `sql/rollback/V0025_rollback.sql`, `V0026_rollback.sql`, `V0025_retire_manual_entry.sql` | **new**: undo scripts, and the hand-run retirement of the superseded V0024 table (kept out of a migration because this repo forbids `DROP TABLE` there) |
| `services/mis_workbook_builder/mis_wf6a_manual_entries.py` | values come only from the set; client wording; `Load status` says CARRIED FORWARD / NOT ENTERED / Seeded; `Input key` column; period note |
| `services/mis_workbook_builder/mis_wf6a_pl_statements.py` | the temporary cached-value "delta bridge" removed — SQL and the workbook agree by construction |
| `tools/mis_tester_ui/pipeline.py` | **`ensure_manual_set()`** before WF-4; the upload check and its start gate are gone |
| `tools/mis_tester_ui/app.py`, `templates/index.html` | no upload field, in either mode |
| `tools/mis_tester_ui/manual_store.py`, `templates/manual.html` | `/manual` is a read-only view of the accepted sets |
| `tools/seed_manual_inputs.py` | **new**: one-off seeding from the client's own monthly workbooks |
| `tools/run_ui_job_headless.py` | reports the **job state** first (a failed publication used to read as success) |
| `tools/mis_tester_ui/manual_input_file.py` + `tests/test_mis_manual_input_file.py` | kept, green, **not wired** — the reader for the revision phase |
| `tests/test_mis_manual_entries_builder.py` | rewritten for the input-set model (16 pins) |

Retired, kept under `rollback/2026-11-20_manual_input_sheet/`: `R__24_mis_manual_entry_procs.sql`, `manual_carry.html`, `manual_history.html`.

## 5. Verified (executed)

* **Regression:** July re-run with the pre-change values as its input set matched the pre-change baseline on **all 58 PL INR lines, 0
  differences**. The change moves no figure by itself.
* **April–August run end to end with no upload**, each using its seeded set: job state `review`, `chain_completed=True`,
  `failure_count=0`, a workbook produced for every month.
* **Against the client's own sheets**, every manual-driven line matches to **0.0000** on all five months (inter-company sales, Meiji, Sales
  Promotion IC, the reclasses, Total Income, Total Sales, Depreciation) — the same result the upload design gave.
* **Real Excel** (August): recalculation == cached on `PL INR ` (1,056 cells), `PL USD` (1,004), `BS PL Format` (630), `Plant wise` (252) —
  0 mismatches, 0 errors, 0 `#####`.
* **The tab itself** carries each value with its provenance and the `Input key`, and tells the customer to overtype carried-forward figures.
* **Carry-forward, idempotency and non-replacement** proven inside a rolled-back transaction: a period with no set (2026-10) inherits
  September's values marked `CARRIED_FORWARD`; calling it again returns the same set and creates nothing; an existing month (2026-08) is
  returned untouched.
* **Offline suite: 1,866 passed / 0 failed / 55 skipped / 1 xfailed.** No test weakened.

### Two real defects this round, found and fixed

1. **WF-6 returned HTTP 500 and no workbook.** Adding `origin`/`carried_from` to `usp_manual_input_values` broke the payload procedure's
   `INSERT ... EXEC`, which requires an exact column match. Fixed in `R__22`, with a comment so the next person sees the trap.
2. **A failing run looked successful.** `run_ui_job_headless.py` printed the WF-6 status (`REVIEW`) while the **job** had failed at
   publication. It now prints the job state first, so a failure cannot read as a success.

## 6. Rollback

* **Builder image:** the pre-change image is tagged `medreich-workbook-builder:mis-v9-rollback-20261119-1822`; the new one is
  `mis-v9-manual-input-20261120`. Both verified to resolve to their own image IDs.
* **SQL:** `sql/rollback/V0025_rollback.sql` was **rehearsed inside a transaction that was rolled back** — every object dropped, the
  `calc.wf4_result` column dropped, then rolled back and all objects confirmed present again. It refuses to run while an input set holds
  data unless the operator confirms an export.
* **Source:** `rollback/2026-11-20_manual_input_sheet/` holds a dated copy and SHA-256 of every pre-existing file changed, plus the live
  procedure definitions and the exported `ctl.manual_entry` rows.
* **One recovery was needed and is disclosed:** a `cp` of mine overwrote the pre-change `R__15` backup with the patched file. It was
  reconstructed by reversing the recorded patch pairs and **verified against the manifest hash `1b5d9710b432`** before being accepted.

## 7. Open items

1. **The typed values do not return to SQL.** The revision phase closes this. Until then, a month's stored figures are the carried-forward
   ones. `tools/mis_tester_ui/manual_input_file.py` and `tests/test_mis_manual_input_file.py` are the reader for that phase: written,
   tested (11 tests, green) and deliberately **not wired** into any run.
2. **October and November are not seeded** — the client has not supplied those workbooks. They are needed before the December hand-over.
3. **September has no RAW TB**, so its seeded values cannot be exercised yet.
4. **`adj_ay33_lakh`** is unlabelled and blank in every client month — Finance to confirm what it is.
5. **The ₹1.13 lakh July EBITDA/PBT/PAT gap vs the client sheet is NOT from this work**: the identical gap is in the pre-change baseline. It
   is the long-standing **OQ-V-1** variance, whose recorded cause is the client workbook's own `GETPIVOTDATA` calls reading pivot caches
   refreshed at different dates. That cause was **not re-verified here**.
6. **`ctl.manual_entry` is already gone** on the pilot database: the first version of V0025 dropped it before that statement was moved out
   (see the history note in V0025). A fresh database keeps an empty, unused copy until `sql/rollback/V0025_retire_manual_entry.sql` is run.
7. `ref.parameter.wf4_*` is no longer used by the calculation but is still read for the payload's labels and sources.
8. The pilot UI has no authentication, so `loaded_by` is the Windows user running it.
