# Rollback: standalone-run guard and WF-6 request validation (2026-11-22)

**What changed in SQL (additive, repeatable procedures only - no table, column, data or migration):**

| File | Change |
|---|---|
| `sql/repeatable/R__12_mis_wf2_procs.sql` | `mis.usp_wf2_open` refuses a standalone open for a period that already has a CURRENT report (error 50614). |
| `sql/repeatable/R__15_mis_wf4_procs.sql` | `mis.usp_wf4_open`: the same refusal (50614). |
| `sql/repeatable/R__19_mis_wf6_procs.sql` | `mis.usp_wf6_open`: invalid `reporting_period` / `company_code` is refused before anything is opened or locked (50615). |

All three reuse the existing rule `mis.fn_period_run_block` (R__19). The RUNNING kind is deliberately NOT applied to WF-2/WF-4, so the children of a
period's own running master are never refused.

**Files here** are the procedure files exactly as they were applied before this change (`*.PRE_CHANGE.sql`, CRLF).
`R__12` and `R__15` reproduce the journal hash of the applied bytes exactly. `R__19`'s journal hash was taken from a working copy whose line endings
were mixed (git normalised them); its content is identical to the committed file, only the byte form differs.

**To roll back** (hand-run, no data is touched - these are `CREATE OR ALTER`): run the three `*.PRE_CHANGE.sql` files, in the order R__19, R__12, R__15,
against `MedreichMIS_Dev` as `mis_dev_app`, e.g. with `sql\tools\Inspect-MisDb.ps1`/`sqlcmd -i`. Then restore the three repository files from the previous
commit so that `Invoke-MisMigrate.ps1 -Mode Status` shows them as applied again.
Nothing else depends on 50614/50615: the UI and the e2e driver use `fn_period_run_block` directly, as before.
