# Run control: standalone-run guard, WF-6 request validation, and end-to-end validation (2026-11-22)

Builds on `manual-entries-upload-and-run-supersede-2026-11-20.md` (one active run / one current report per reporting period).
Scope of this change: close the two gaps found when a workflow is called **directly** (a webhook, a manual n8n run, a script) instead of through the UI.

## 1. The gaps (both reproduced before the fix)

| Gap | What happened | Evidence |
|---|---|---|
| Standalone WF-2 / WF-4 open was unguarded | A direct WF-4 call for a period that already had a published report ran, finished, and became the newest WF-4 run of that month, so it **displaced the report's WF-4 run as the history source** for later months (figure 100.0 -> 999.0). | `tests/live_services/mis_webhook_guard_sql_live.py` (a mutation check: 23 of its original 35 tests fail on the pre-fix SQL). |
| `usp_wf6_open` accepted any `reporting_period` / `company_code` | A malformed period (`2033-13`, `203304`, `2033-04 `, empty ...) opened a master and could reach the child workflows. | Same module, class `TestD_InvalidRequests`. |

## 2. The fix (SQL only, three repeatable procedures, reuses the existing rule)

* **`mis.usp_wf6_open`** (R__19): the unknown-run check (50610), then **request validation (50615)**, then the per-period `sp_getapplock`, then `mis.fn_period_run_block` (50611 RUNNING / 50612 CURRENT_REPORT / 50613 lock) - all before the first DELETE/INSERT.
* **`mis.usp_wf2_open`** (R__12) and **`mis.usp_wf4_open`** (R__15): after the idempotent ALREADY_COMPLETED return and before any write, `mis.fn_period_run_block(period, NULL)` is consulted and a `CURRENT_REPORT` answer is refused with **50614**.
  The `RUNNING` kind is deliberately **not** applied here: the children of a period's own running master (WF-2, WF-4) open while that master is RUNNING and must not be refused. Replacement runs after a supersession, retries after FAIL and the idempotent ALREADY_COMPLETED path are unchanged.
* No new table, column, setting or mechanism. `pipeline._run` and `tools/run_five_month_e2e_live.py` keep calling the same `fn_period_run_block` first.
* Rollback: `rollback/2026-11-22_webhook_guard/README.md` (pre-change procedure files, hand-run `CREATE OR ALTER`; nothing is data).

## 3. What a refused direct call leaves behind

The WF-6 n8n node runs `usp_run_create` and `usp_wf6_open` as one batch; `usp_run_create` autocommits first. A refused open therefore leaves **only the run-record rows** (`run.run`, `run.run_version_pin`, `run.run_event`), never any `calc` / `stg` / `out` / `ctl` financial row. `usp_wf6_open` itself refuses before any write and a refusal persists nothing (checked against the committed database, not only inside a transaction). Closing the run-record rows would need an n8n node change (create the run only after the guard) and is not part of this change.

## 4. The "same-second pre-run" race - investigated, not a defect in the report or its history

The engine runs WF-4 once on its own (the *pre-run*) before the master opens, so two submissions of one period that start together can both pass the pre-flight check and both pre-run. Measured result (`TestSimultaneousPreRuns`): both pre-runs are accepted (nothing exists yet to refuse), the first master opens (the second would be refused: `TestC_Concurrency`), and the history proc - which orders by `run.created_utc` - always picks the master's **own** WF-4 child, which is created after the master opens and so after every pre-run that passed the check. Neither stray pre-run reaches the report or the history. What can remain is one extra *completed* WF-4 run row for the refused submission (ordinary, nothing erased; it is superseded together with its period if Finance supersedes the report). Eliminating even that row needs the period to be claimed before the pre-run (a change to the e2e/n8n flow), which is a separate decision.

## 5. Validation performed (synthetic periods only; real engine, real UI in Chrome, real Excel)

| Run | Period | Result |
|---|---|---|
| Full MIS Processing + Manual Entries file | 2033-04 | `review`, chain completed, 0 failures; 36 SQL/file/workbook checks, 0 differences |
| Direct RAW TB + Manual Entries file | 2034-07 | `review`, 0 failures; 41 checks, 0 differences (earlier months' Sales Register entries inherited from SQL) |
| Direct RAW TB, **no** Manual Entries | 2034-08 | `review`, 0 failures; the previous month's set carried forward and acknowledged on the review page; 29 checks, 0 differences |
| Supersede (reason required) + replacement with a new Manual Entries file | 2034-08 | old download 410, supersession recorded for all 7 runs (pre-run, master, WF-1..WF-5), replacement `review`, 43 checks, 0 differences; history source = the replacement's own WF-4 run only |
| Real Excel recalculation of the replacement workbook | 2034-08 | `PL INR` 1,056 + `PL USD` 1,002 + `BS PL Format` 630 numeric cells: 0 Excel errors, 0 `#####`, 0 recalculated-vs-cached differences |
| Duplicate / invalid direct calls against the live period 2034-08 (rolled back) | 2034-08 | duplicate master refused 50612, stray WF-4 refused 50614, invalid period refused 50615; committed row counts unchanged |

Concurrency is proved in SQL (two connections, one winner, nothing partial: `TestC_Concurrency`), not with two live engine runs: the live n8n harness activates and then restores shared workflows, so two simultaneous real runs would interfere with each other by design.

## 5a. Release decision on the two known n8n run-record limitations (2026-11-22)

Both are **accepted for release and not fixed**, because fixing either means editing the validated WF-6 n8n workflow (a live-imported graph) to remove run-record rows that carry no financial meaning:

| Limitation | Why it is not release-blocking |
|---|---|
| A refused WF-6 call leaves its `run.run` / `run.run_version_pin` / `run.run_event` rows (the node creates the run, then the guard refuses). | Inert: no `calc` / `stg` / `out` / `ctl` row, no workbook. The run-control rule reads `calc.wf6_result` only, so these rows never block a retry or count as a run (tested: `TestE_FailureAndRetry`). The tables are append-only by policy. |
| A refused concurrent submission can leave one extra *completed* WF-4 row from the engine's pre-run. | It can never become the report or the history source (the master's own WF-4 child is always newest: `TestSimultaneousPreRuns`), and it is superseded together with its period. |

Revisit only if Finance wants a spotless audit trail: create the run after the guard in the WF-6 node, or claim the period before the pre-run in `pipeline._run`.

## 6. Tests

* Offline: `tests/test_mis_webhook_path.py` (12 structural pins: no standing webhook, the harness path is random and deleted, nothing persistent before the master-run node, the guard ordering inside the procedures, a single rule used by every path).
* Live (real database, every write rolled back; synthetic periods): `tests/live_services/mis_webhook_guard_sql_live.py` (36). `mis_period_guard_sql_live.py` and `mis_run_lifecycle_sql_live.py` were hardened against residue left by real engine tests (earlier synthetic years, other sessions' supersession rows) and a stray `commit()` was removed.
* The live guard tests use the reserved synthetic year **2031** (plus `2032-01`); real-engine E2E runs must use other years (the 2033-2034 periods hold real-engine results). They moved from 2033 once an E2E run had legitimately used `2033-04`.
* `tests/test_mis_wf0_v2_evidence.py::test_v1_workflows_unchanged_since_the_backup` is replaced by `test_the_pre_refactor_backup_is_intact`: it demanded that the repository's WF-0 files equal the pre-refactor backup byte for byte, which stopped being true at the customer-neutral release (`b5142a5`). The backup is still checked against its own `SHA256SUMS`; the repository's current WF-0 files are pinned by `test_mis_wf0_workflows_static.test_generator_is_deterministic_and_files_are_current`.
* `tests/test_mis_wf0_workflows_static.py` was updated: the WF-0 generator's service URLs have been overridable (`$env.MIS_FILE_SERVICE_URL || '<default>'`) since the customer-neutral release; the test still demanded the bare string. It now pins the default endpoint inside the expression (still the isolated MIS service).
