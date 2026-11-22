# PL USD Budget-side FX rate fix (client feedback PL USD item 1)

**2026-11-21.** Resolves the last open item from the April MIS client feedback (round ten): *"In
column C the foreign current rate will be separate, please don't link with the same actual
exchange rate."*

## Root cause

Confirmed by reading the client's own real `PL USD` Budget-column formulas directly (not cached
values), across all 6 real months of 2026 data:

| Month | Budget column | Formula |
|---|---|---|
| April | C | `=+'PL INR '!C12/85*100` |
| May | E | `=+'PL INR '!E12/85*100` |
| June | G | `=+'PL INR '!G12/85*100` |
| July | I | `=+'PL INR '!I12/85*100` |
| August | K | `=+'PL INR '!K12/85*100` |
| September | M | `=+'PL INR '!M12/85*100` |

The Budget-side rate is a **literal constant, 85, identical in every month** — a single fixed
assumption for the whole fiscal year, unlike the Actual-side rate (`ref.parameter
wf6_pl_usd_current_rate`, V0023), which genuinely changes month to month (92.4 / 93.3 / 93.6 /
93.68 / 93.88 / 93.92 across the same six months). Owner-confirmed 2026-11-21: since it is fixed
across every month of real data available, model it as fixed, not monthly.

Our engine's bug (`services/mis_workbook_builder/mis_wf6a_pl_statements.py`, `_write_usd()`): the
`conv()` helper was used for both Budget (`m_bud(k)`) and Actual (`m_act(k)`) columns, both
referencing `${L(m_act(k))}$1` — so Budget wrongly floated with that month's own Actual rate.

## Fix

- **New `ref.parameter` row** (`pl_usd_budget_rate` = `85`), migration **V0030**, additive — the
  same centralized-constant convention this project already uses for `wf6_pl_usd_current_rate`
  (V0023) and the WF-3 FX lock (V0016). Rollback: `sql/rollback/V0030_rollback.sql`.
- **`mis.usp_wf6_prepare_workbook_payload`** (R__22) reads it and returns a new payload column,
  `wf4_pl_usd_budget_rate`, alongside the existing `wf4_pl_usd_current_rate`/
  `wf4_pl_usd_rate_history`.
- **`mis_wf6_finalize.py`** threads it into `wf4p["pl_usd_budget_rate"]`.
- **`mis_wf6a_manual_entries.py`**: a new single row, "Budget USD rate (fixed for the fiscal
  year)", in section B, sourced from `wf4p.get("pl_usd_budget_rate")`, with its own
  `refs["budget_rate"]` — genuinely ONE row, not one per period, since this is one fixed
  assumption for the year. It never gets an "Input key" cell value (`skey`), the same convention
  the existing per-period Actual-rate rows already use, so the separate Manual-Entries-upload
  reader (a different session's scope) simply ignores it, unaffected.
- **`mis_wf6a_pl_statements.py`**: the Budget rate is written at cell **C1** (directly above the
  April Budget column, unused at row 1 until now) as a live formula referencing the Manual
  Entries cell — never a pasted number. A new `conv_budget()` helper mirrors `conv()` but always
  references `$C$1`, never that month's own Actual-rate cell. The ONE call site that converts
  `m_bud(k)` now calls `conv_budget()` instead of `conv()`. `AS_COL` (Budget YTD) and `q_bud`
  (quarterly Budget) needed no separate fix — both only `SUM()` the already-converted monthly
  Budget cells, confirmed by reading that code directly, not assumed.
- **`tools/mis_tester_ui/pipeline.py`**: new `budget_usd_rate()`, mirroring the existing
  `current_usd_rate()` pattern, reading `ref.parameter` directly.
- **`tools/mis_tester_ui/manual_template.py`**: `build()` gained an optional `budget_usd_rate`
  parameter, defaulting to `pipeline.budget_usd_rate()` when not supplied — the downloadable
  per-month template now shows this value without every caller needing to pass it explicitly.

**Out of scope, left untouched, informational only:** `services/mis_workbook_builder/
mis_wf4_workbook.py`'s own, separate `_write_pl_usd()` (WF-4's internal/diagnostic workbook,
published to the non-customer-visible `Intermediate` File Service zone — never the customer-facing
final workbook) has the **identical latent bug** — its Budget column (`b_col`) also reuses that
period's own `rate_cell_ref[period]` (the Actual rate). Not fixed here; flagged for whoever owns
that workbook next, since it's outside the April-feedback list's scope (customer-facing final
workbook only).

## Verification

- Targeted + full offline suite: **2,012 passed**, the same 3 pre-existing, unrelated WF-0
  failures (confirmed via earlier `git stash` runs this same day), 55 skipped, 1 xfailed — no
  regressions. New regression test:
  `tests/test_mis_wf6a_pl_statements.py::TestPlUsd::test_budget_column_converts_at_the_fixed_budget_rate_not_the_monthly_actual_rate`.
- Migration applied (`V0030`, `R__22`) to the pilot DB; `ref.parameter.pl_usd_budget_rate = 85`
  confirmed.
- **Real engine run** (not just offline tests): builder image rebuilt
  (`medreich-workbook-builder:mis-v12`, from the now-fixed code), swapped in under the production
  container name/network (the same proven technique used earlier this same day for the OBR-10/11
  and GL-classification fixes — a side container on the default bridge network does not exercise
  the real orchestration, since n8n resolves the builder by Docker DNS name on `mis-net`).
  September 2026 run through the full WF-1..WF-6 chain: `status=REVIEW, chain_completed=True,
  failure_count=0`. In the published output:
  - `PL USD!C1` = `='Manual Entries'!$C$17` = **85.0** (the fixed Budget rate).
  - `PL USD!D1` = `='Manual Entries'!$C$18` = 89.0 (September's own Actual rate — genuinely
    different from the Budget rate, proving the two are no longer linked).
  - Every Budget column across every month (`C42`, `K42`, `M42` checked) now references `$C$1`
    — never `$D$1` or any other month's own Actual-rate cell.
  - The OBR-10/11 GL function-split fix (AT44/AT52) remains intact, unaffected.
  - Cutover is **permanent** — this is now the live production image. Previous image preserved as
    `medreich-workbook-builder:mis-v11-rollback-pre-pl-usd-budget-rate-20261121` (stopped container
    `medreich-mis-workbook-builder-v11-rollback`).

**Cleanup note (unrelated housekeeping found and fixed while swapping containers):** an earlier
session's own OBR-10/11 cutover left its rollback container misnamed `medreich-mis-workbook-
builder-temp` instead of `-v10-rollback` (the established convention every other rollback
container uses) — renamed to `medreich-mis-workbook-builder-v10-rollback` in passing; nothing was
deleted or lost, purely a naming fix.
