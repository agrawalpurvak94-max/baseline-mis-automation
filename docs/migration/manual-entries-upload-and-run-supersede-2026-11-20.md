# Manual Entries upload (current month only) and Finance-controlled Delete / Supersede Run — 2026-11-20

Status: **implemented in the pilot repository, NOT committed.** R__23 was held for review and then **applied on the owner's instruction** (section 9). **Design change after first review:** Manual Entries is an optional FIELD inside both run forms (Full MIS / Direct RAW TB), not a separate tab - sections 2 and 5 describe the final design.
This is the "revision phase" that `manual-entries-from-the-workbook.md` left open (typed values returning to SQL), plus Run History delete/supersede.
It supersedes that document's rule "nothing is uploaded"; everything else in it (immutable input sets, carry-forward, seeding) is reused unchanged.

## 1. What already existed and was reused

| Reused | Where |
|---|---|
| Persistence: immutable **input sets**, newest set of a period is the one a run uses, every upload kept as a version | `ctl.manual_input_set` / `_value` (V0025/V0026) |
| Loader with full validation | `mis.usp_manual_input_load` (R__24) — **extended**, not replaced |
| Carry-forward when nothing is uploaded | `mis.usp_manual_input_ensure` (R__24), unchanged |
| WF-4 binds to the period's set and records which one it used | `calc.wf4_result.manual_input_set_id`, `usp_wf4_build_pl_inr` (R__15), unchanged |
| The `Manual Entries` tab layout, wording, yellow cells, comments | `mis_wf6a_manual_entries.plan()` / `write()` — rendered by the template through these same functions |
| The upload reader, written earlier and not wired | `tools/mis_tester_ui/manual_input_file.py` — now wired and tightened |
| Immutability pattern, append-only triggers, rollback-script pattern, identity = Windows user | V0025 / `pipeline.py` |

**Two things in the brief do not match the repository, and the work follows the repository:**
* `ctl.manual_entry` and its Draft / Approved / amendment workflow were **retired on 2026-11-20** (V0025; the pilot DB no longer has the table). There is **no approval state** today. The "amendment process" is therefore implemented as: *a month that already has a current report is locked; supersede that run (reason required), upload the corrected file, run again.* Every upload is a new version; nothing is overwritten.
* The "delta-twin" (cached-value delta bridge) was **already removed** (see `manual-entries-from-the-workbook.md` §4). WF-4 already calculates from the period's input set and no POC default is used, so there is nothing to double-count. It was not re-introduced.

## 2. Exact UI components modified (`tools/mis_tester_ui/`)

| File | Change |
|---|---|
| `templates/index.html` | **optional "Manual Entries" file field in BOTH run forms** (below Budget), with a "Download Manual Entries template" link beside its label (uses the month/year already chosen in the form); **no third tab**. **Recent submissions** (Run History): status pill (Current report / Earlier run / Superseded / Deleted) and an inline **Delete / supersede…** expander in the existing Result/Action cells - no new screen. When replacing a run: a hidden field + "use the same file(s)" tick |
| `templates/status.html` | banner on a superseded run; download button hidden for it |
| `templates/base.html` | header link "Saved Manual Entries" -> the existing read-only `/manual` page |
| `app.py` | routes `/manual/template`, `/supersede/<job_id>`; `validate` reads the `manual_file` field; `validate` accepts `replaces` / `reuse_inputs`; `download` refuses a superseded run (HTTP 410) |
| `pipeline.py` | `attach_manual` (check at "Check files", kept with the run's hashed inputs), commit at run start, Manual Entries status lines at validation; one-active-run-per-period rule in `can_start`; replacement link in `start`/`_run`; `sql_call`, `actor`, `n8n_running_count` helpers |
| `manual_store.py`, `manual_input_file.py` | upload path, history, lock; reader rules |
| **new** `manual_template.py`, `run_lifecycle.py` | template builder; delete/supersede |

Not changed: RAW TB / Budget / SAP upload fields and their validation, run review page, status page flow, workbook download for current runs.

## 3. Template source and format preserved

The sample is the `Manual Entries` tab the engine writes into every generated workbook; the seven sample files left by the earlier upload design (`results/*/inputs/manual.xlsx`) are renderings of it. `manual_template.build()` calls the builder's own `plan()` + `write()`. **Verified:** all seven samples have the *identical* header row (9 columns, `Input … Input key`), column widths, title and freeze panes as the template, and a test pins header/widths/freeze/yellow fill equal to the builder's output. Rows (labels, yellow input cells, comments, `Input key` column) are the same code path.

Differences, by design: (a) **current month only** — the fiscal-year month list is cut to one month, so Section B has one FX row and Section C3 has only that month's re-allocation rows (the samples grow 65 → 98 → 109 rows as months accumulate; the template is 65 rows for any month); (b) the period line adds "CURRENT MONTH ONLY: enter <Month Year> values…" (one optional field, `period_suffix`, added to `write()`; absent from generated workbooks). Values are pre-filled with what a run would use: the month's own set if it exists, else the latest earlier month **labelled CARRIED FORWARD**, else blank. Downloading writes nothing to SQL.

## 4. Manual Entries validation rules

File: `.xlsx` ≤ 50 MB, real zip, `Manual Entries` tab present. **Period:** the tab's `Reporting period: YYYY-MM` line is mandatory and must equal the month chosen for the upload — a mismatch is refused (*"Manual Entries file is for 2026-10, but you are uploading for 2026-11…"*). Read by header and `Input key`, never by cell address. **Keys:** the nine required keys; `cogs_rmpm:`/`cogs_other:<known plant>`; `japan:<known line>`; `exports_realloc:<plant ≠ CO>:<YYYY-MM>`; anything else, a duplicate, or an unknown plant/line is refused. **Values:** numbers only (no text, no booleans), finite, |x| ≤ 1e8 lakh; the nine required must be present and non-blank (type 0); optional blanks are allowed and shown as N/A. **Current month only:** a Sales Register key for a *later* month is refused; for an *earlier* month it is refused unless it merely repeats what SQL already holds (the full workbook tab lists every month — repeating is ignored, changing is refused). **Warnings** (allowed, must be conscious): every required value identical to last month's. SQL re-validates all of it (`usp_manual_input_load`, including a new refusal, error 50937, of any key naming another month).

## 5. SQL persistence behaviour

The file is **checked** when "Check files" is pressed (period, keys, values, lock; errors stop the submission) and shown on the review page with its SHA-256 like the other inputs. When **Run MIS** starts, `commit_job_upload` re-checks it and calls `usp_manual_input_load(..., @origin='UPLOAD')` → **a new immutable set** (an identical file already stored as the latest version is reused, not duplicated): reporting period, source file name, SHA-256, `loaded_by` = Windows user, `identity_basis` = `WINDOWS_USER (local app, no authentication)`, UTC timestamp, value count. Triggers (50960/50961) forbid UPDATE/DELETE. A second upload of the same month is **version 2**; version 1 stays; the newest wins; WF-4 records which set it used. The checked file is kept in the run's own `inputs/manual.xlsx`. Period isolation proven live: a later month's upload never changes an earlier month's set.

**Lock / amendment:** while a month has a *current report* (its newest finished run is completed/review and not superseded) or a different run in progress, an attached file for it is refused with instructions; the check is repeated when the run starts.

## 6. Sales Register historical handling

**Found by inspection, not assumed:** before this work each month's re-allocation rows for *every* month of the year were stored inside the *current* period's set (the tab listed April…current). A current-month-only upload would therefore have silently dropped April…previous month. Now `usp_manual_input_load` **composes the history in SQL**: the new set = the uploaded values + every earlier month's `exports_realloc` entry inherited from the latest earlier set (the same set carry-forward copies from). Proven live: April–July uploaded month by month (each file containing only its own month) → the July set holds all four months, May's set never contains June, and an upload after a gap (April, July, then October) still inherits both. Finance never re-uploads history.
**Limitation (decision needed):** correcting an *earlier* month after later months exist is not propagated forward — later months' sets keep the value they inherited. It needs that month's report superseded and re-run, then later months re-uploaded. Not built; flagged in section 12.

## 7. WF-4 integration status

**Mechanism: unchanged and sufficient.** WF-4 (`usp_wf4_build_pl_inr`) reads the *latest set of the run's period* and records it; the uploaded set is that set, so approved current-period entries flow into WF-4 and the generated workbook exactly as carried-forward/seeded ones did. No static parameter is read, the delta-twin is gone (nothing to double-count). Runs started from the UI call `ensure_manual_set` after the file prepare step; it **reuses** the uploaded set and creates nothing. An upload cannot land between a submission's two WF-4 executions: the same period is locked while a run is active.
**Not executed this round:** a fresh end-to-end MIS run with an *uploaded* set (it publishes a customer-visible workbook to the Output zone, which the brief forbids, and a 2026-04 run was started on the pilot by someone else during testing). SQL-vs-Excel reconciliation therefore rests on the existing evidence (`manual-entries-from-the-workbook.md` §5: 0 differences, real-Excel recalculation == cached) and the offline pins that SQL and the tab agree by construction; **it was not re-proved with an uploaded set.** Proposed controlled proof: run one month through Direct mode with an uploaded file and compare PL INR lines to the uploaded values, then supersede that run.

## 8. Delete / Supersede Run

Eligible: completed, review, failed, interrupted. Refused: running (also the run this application is executing), checked-but-never-started, rejected, already superseded. Form (inline in Recent submissions): **Supersede** (I will run again) or **Delete** (no replacement), reason ≥ 5 characters, confirmation tick. **Soft only:** nothing is deleted or modified.

| Area | Effect |
|---|---|
| SQL run records (`run.*`, `calc.*`, `out.*`, `stg.*`) | untouched. A decision row is added: `ctl.run_supersession` (+ `_run` listing WF-6 master, WF-4 pre-run, WF-1…5, WF-0 run ids; + `ctl.run_replacement_link`). All three append-only (triggers 50990–50992) |
| n8n executions | untouched. Refused while SQL's master is RUNNING (<30 min) or, for a run that ended <30 min ago, n8n reports running executions. The execution ids (`run.run.n8n_execution_id`) are returned into the audit record |
| Run record / manifest (`job.json`) | every original field, input reference, hash, timestamp, run id kept; a `supersession` block is **added** + `supersession.json` written once. Log is append-only |
| Generated workbook | file kept in the run folder **and** in the File Service Output zone (no delete exists, none wanted). Not offered for download from the app (HTTP 410). Name + SHA-256 are on the decision row so an administrator can move it if the customer-visible folder must be tidied — **not automated** |
| Input file references | kept |
| Manual Entries sets / versions | never referenced, cannot be touched by this code (AST-checked) |
| Current-run selection | the period's *current report* = newest finished, non-superseded run; Run History labels Current report / Earlier run / Superseded / Deleted |
| Period uniqueness | `can_start` refuses a second run while another run of the period is in progress or the period has a current report ("supersede it first"). A failed run never blocks |
| Retry / rerun | the old "this exact submission already completed" rule now ignores superseded runs, so a corrected rerun of the *same files* is possible |
| Replacement | after Supersede the UI opens the same mode/month with a banner; "use the same file(s)" reuses the original inputs (read-only copy); the new submission carries `replaces`, and SQL links STARTED / FINISHED (best effort — a failure to link never stops the run) |

## 9. R__23 (SQL history selection) - APPLIED 2026-11-20 on the owner's instruction

The PL INR / PL USD / BS / plant-expense **history** procedures pick "the latest successful run of each month"; four `AND NOT EXISTS (... ctl.run_supersession_run ...)` lines make them skip a superseded run. Applied with nothing running on the pilot. **Measured on the live DB before and after: all four procedures returned identical row counts and content hashes** (348 / 1,125 / 1,898 / 96 rows) - no existing figure changed. Live (rolled-back) tests prove the exclusion: a superseded run leaves that month's history and the month falls back to the next successful run, or to no rows (N/A). Older legacy runs of the same month remain eligible as the fallback; supersede them too if they must not be used. Rollback: re-apply `rollback/2026-11-20_run_supersession/R__23_mis_wf6_pl_inr_history_procs.ORIGINAL.sql` (hash `943aec7a4b6f`).

## 10. Audit and permission behaviour

Recorded for every decision: submission id, period, Superseded/Deleted, **reason**, **who** (Windows user running the app), **how identity is known**, UTC time, the run's state, master run id, output file + SHA-256, what was checked about SQL/n8n. The pilot UI has **no authentication, roles or approval step**: any Finance user at the machine can do this without an administrator, and **no segregation of duties is implied or claimed.** The two writes are ordered SQL first, run record second; if the second fails the next attempt repairs the record from SQL (`reconcile`).

## 11. Test results — automated vs live (distinguished)

**Automated, offline (no SQL/n8n/network):**
* **Full suite: 1,997 passed / 3 failed / 55 skipped / 1 xfailed** (10 min 51 s) - baseline before this work was 1,866 passed / 0 failed. **The 3 failures are NOT from this work** and are not fixed here: `test_mis_wf0_v2_evidence::test_v1_workflows_unchanged_since_the_backup` (a hash pin) and `test_mis_wf0_workflows_static::test_inactive_and_isolated` x2 (they expect a literal File Service URL; the workflow JSON now carries an `$env` expression). They read `n8n/workflows/*.json`, which is unmodified in git (`git status -- n8n` is empty), and import none of the files changed here. Not re-proved against a clean checkout of HEAD, so "pre-existing" rests on that evidence only. The 55 skips are the known missing SQL-derived fixtures.
* New offline tests: `test_mis_manual_upload.py` (67) and `test_mis_run_supersede.py` (59), plus 2 adjusted existing tests (reader wording, offline fixture patch). `test_sql_objects_static.py` passes with the new SQL files.

**Live, against the real pilot SQL Server, every write rolled back (`tests/live_services/mis_run_lifecycle_sql_live.py`): 38 passed, 0 failed, 0 skipped** (re-run after R__23 was applied and after the in-form redesign). Covers: Manual Entries current-month refusal (future and earlier month), history inherited month by month and across a gap, versions, newest wins, immutability (UPDATE/DELETE refused), carry-forward still works and keeps history; run supersession recorded with all runs and **zero change to run/result/publication/Manual Entries rows**, n8n execution ids returned, refusals (twice, no reason, running, never-ran, unknown run, wrong period, running master), the database's own running-master guard, append-only triggers, replacement links idempotent; R__23 zero-impact on all four history procedures + exact exclusion; the real Finance-UI code against real SQL (template, check/save three months, supersede). A fresh connection afterwards confirms **nothing was left behind**. The V0027 rollback script was rehearsed in a rolled-back transaction (drops everything; ROLLBACK restores all nine objects).
**Not live-tested:** a full MIS run (WF-0…WF-6, n8n, Excel recalculation) with an uploaded set; the File Service; Full SAP vs Direct mode differences (the Manual Entries path is identical in both: both call the same `ensure_manual_set`/set); a real browser render of the new tab (HTML verified by the test client only).

## 12. Remaining Finance decisions

1. **Is the upload mandatory?** Today it is optional: a run without one shows a warning (needs the acknowledgement tick) and carries the previous month forward. Making it required is a one-line gate.
2. **Correcting an earlier month's Sales Register** after later months exist (section 6).
3. **Superseded workbooks stay in the customer-visible Output folder** (no delete route). Move to an archive folder by an administrator step?
4. ~~Apply R__23~~ - done.
5. Legacy duplicate runs per month: supersede them in bulk, or leave as "Earlier run".
6. `adj_ay33_lakh` is still unlabelled in the client sheet (carried over from the earlier round).
7. Month locking: a month whose run finished *without* an upload is locked for upload until its run is superseded. Confirm that is the wanted discipline.

## 13. Deployment dependencies and rollback

* **No image rebuild is needed or done.** Builder image untouched; the optional `period_suffix` change in `mis_wf6a_manual_entries.py` is source only (the running image renders the tab as before). It will be picked up at the next planned rebuild.
* **Applied to the pilot DB (additive):** V0027 (3 tables, 3 triggers), R__24 (`usp_manual_input_load` extended; output gained `uploaded_count`/`history_count`), R__25 (3 procedures). R__23 applied afterwards (section 9).
* **Restart needed:** the Finance UI process on :5151 (new routes, templates, modules). Whether the running process already has the new code is **not known** - it was not inspected or touched. No Docker, n8n or File Service change.
* **Observed, not run by me:** during testing a headless Direct run of 2026-04 (`tools/run_ui_job_headless.py`, job `f7298060`, started 16:20 UTC) executed through the modified `pipeline.py` (validation notes, `ensure_manual_set`, WF-1…WF-6, publication) and finished in state `review`. That is incidental evidence that the pipeline changes do not break a real run; it is **not** a test of the upload or supersede features, and it bypasses `start()`, so the one-run-per-period rule was not exercised by it.
* **Rollback:** UI/source — `git checkout` of the listed files (nothing is committed); SQL — `sql/rollback/V0027_rollback.sql` (hand-run; refuses while decisions exist unless an export is confirmed), pre-change R__24 in `rollback/2026-11-20_run_supersession/R__24_mis_manual_input_procs.PRE_CHANGE.sql` (hash = the journal's `656355e7f5cc`), original R__23 in the same folder.
* **Risks:** the one-run-per-period rule changes existing behaviour (a month with a finished run must be superseded before re-running); the pilot's April demo run (2026-04, started during testing) will lock April uploads until superseded; supersede cannot recall a workbook already sent to the customer.

---

## 14. Final cutover and engine validation (2026-11-21)

### 14.1 One active run / one current report per reporting period - now enforced on EVERY path
**Finding:** the rule lived only in `pipeline.start()`/`can_start`. `tools/run_ui_job_headless.py` calls `pipeline._run` directly, so it bypassed it: on 2026-11-20 four published April reports were created in one day (11:39, 16:21, 16:32, 18:20 UTC), none superseded. A second trap: the driver runs a WF-4 pre-run *before* WF-6 opens, and a passing WF-4 run becomes the month's history source even if the master is then refused.
**Fix (R__19, applied):** `mis.fn_period_run_block` is the single rule (a WF-6 master of the period RUNNING within 30 minutes, or the period's newest finished *published* master not deleted/superseded). It is enforced (1) in `mis.usp_wf6_open` as the hard stop for any caller, serialised per period with an application lock, errors 50611/50612/50613; (2) first thing in `pipeline._run` (UI **and** headless; before any SQL row, USD-rate change, WF-0 or WF-4); (3) at the top of `run_five_month_e2e_live.py`, before the WF-4 pre-run.
**Proved live:** a direct `_run` for 2034-05 created **0** rows in `run.run`/`calc.wf6_result`/`calc.wf4_result`/`ctl.manual_input_set` and left the USD rate untouched; the e2e driver stopped with `period guard: CURRENT_REPORT`; `POST /run` returned HTTP 409 with the instruction; two real database connections opening the same period were serialised (the second waits about 10 s, then is refused); older legacy runs need no bulk superseding (the newest decides); a failed run never blocks; superseding releases the period. 13 live tests (`tests/live_services/mis_period_guard_sql_live.py`) + 7 offline.
**Consequence for other sessions:** April-August 2026 each already have a current report, so any **re-run of those months now needs the earlier run superseded first** (with a reason), including verification re-runs by other sessions. September and later are free. Rollback: `rollback/2026-11-20_run_supersession/R__19_mis_wf6_procs.PRE_CHANGE.sql` (hash `9a9f803dbae0` = the previous journal entry).
**Residual:** a manual call to the WF-6 webhook cannot be refused earlier than `usp_wf6_open`, so it could still leave a stray WF-4 run in that one case (the master itself is refused). A simultaneous start from two processes in the same second could do the same.

### 14.2 Cutover state (verified, not assumed)
| Item | State |
|---|---|
| Services | All containers had stopped (machine restart); `Start-MIS-Pilot.ps1` brought SQL, File Service, Builder and n8n up; the UI was restarted by hand on :5151 with current code (the script's UI process had exited) |
| Builder | **No rebuild.** Running image `medreich-workbook-builder:mis-v11-obr-fix-test` (`380eeaffc311`); its builder modules are byte-identical to the repo for every module checked, including this work's `period_suffix` change |
| File Service / n8n | unchanged (`mis-v3`; 5 MIS workflows present and inactive, activated per run by the driver); **no workflow changed by this work** |
| SQL | V0001-V0028 and R__01-R__26 applied; this work added V0027, R__19 (guard), R__23, R__24, R__25. V0028/R__26 and the WF-4/WF-5 OBR changes belong to another session and are NOT part of this commit |
| Inventory | not touched. The SQL Server container was left as found (its `unless-stopped` policy pre-dates this work and is shared) |

### 14.3 Engine runs (real UI in real Chrome -> real n8n/SQL/Builder), controlled synthetic periods
**Isolation:** the real pilot has current reports for Apr-Aug 2026 and no spare real month with SAP files, so the tests ran in synthetic periods **2034-04/05/06** using the real April/May/June client files. WF-0.1 rejects a period whose posting dates fall outside it (35,790 `WF0_INVALID_DATE` findings), so for the Full-SAP test only the `Doc. Date`/`Pstng Date` text of a **copy** of the April FBL3N was shifted 2026 to 2034 (71,529 cells; every account, amount and row unchanged; the original kept). A first attempt at 2035-04 failed at WF-0, and its original-dated FBL3N is now in the Input zone, which WF-0 never overwrites, so 2035-04 is unusable for SAP and the chain moved to 2034. No customer workbook was sent anywhere; the pipeline's own publication step does place each workbook in the local File Service `Output` folder (listed in 14.8).

| Test | Period / path | Result | Master run | Manual Entries set |
|---|---|---|---|---|
| A | 2034-04 **Full MIS** (FBL3N + KE5Z + SAP TB + Budget + Manual file) | review, chain complete, 0 failures | `MED-MIS-20261121-065845-e819d7` | 1192 UPLOAD |
| B | 2034-05 **Direct RAW TB** + Manual file (May only) | review, 0 failures | `MED-MIS-20261121-071129-8ee248` | 1193 UPLOAD (April's Sales Register inherited from SQL) |
| C | 2034-06 Direct, **no Manual file**, carry-forward acknowledged | review, 0 failures | `MED-MIS-20261121-071355-96f169` | 1194 CARRIED_FORWARD from 2034-05 |
| D | 2034-06 superseded in the UI, then a **replacement** with the same files + a corrected Manual file | review, 0 failures | `MED-MIS-20261121-071853-725a69` | 1195 UPLOAD (1194 kept) |

### 14.4 Reconciliation (uploaded file -> SQL set -> WF-4 binding -> SQL PL INR -> workbook)
| Check | A | B | C | D |
|---|---|---|---|---|
| Uploaded values == stored set (hash + every value) | 12/12 | 12/12 | n/a (carried) | OK |
| WF-4 pre-run **and** child run bound to that set | OK | OK | OK | OK |
| SQL PL INR lines fed by Manual Entries == value in the set (Inter-company Sales USD, Meiji, Sales Promotion IC) | 3/3 | 3/3 (6666.66 / 888.88 / 44.44) | 3/3 (carried values) | OK |
| SQL PL INR vs workbook `PL INR` column AT, all numeric lines | 54/54, diff 0 | 54/54, diff 0 | 54/54, diff 0 | OK |
| Totals SQL = workbook (lakh): Total Income / Total Sales / EBITDA / PBT / PAT / Total Expenses | 16,857.0225 / 17,440.3266 / 2,934.7234 / 4,003.3146 / 4,003.3146 / 2,837.9450 | 29,324.7723 / 33,026.6548 / 6,476.3829 / 7,747.9336 / 7,747.9336 / 6,442.9829 | 43,577.4879 / 47,505.1813 / 8,462.4054 / 9,900.7067 / 7,409.6517 / 9,724.8978 | OK |
| Workbook `Manual Entries` tab == stored set, with the right Load status | "Loaded (input set 1192)..." | "Loaded (input set 1193)..." | "CARRIED FORWARD from 2034-05 - confirm or overtype" | "Loaded (input set 1195)..." |
| Sales Register by month in the tab (Unit-1 / Unit-2) | Apr 12.5 / 3.25 | Apr 12.5 / 3.25, May 7.5 / 1.75 | Apr, May kept | Apr, May, Jun (4.0) |
| `Plant wise` cells referencing the re-allocation rows | 33 | 33 | 33 | 33 |
| **Total checks / differences** | **36 / 0** | **38 / 0** | **26 / 0** | **38 / 0** |

Real Excel recalculation on a copy of B's workbook: `PL INR` 540 cells, `PL USD` 578, `BS PL Format` 252, with **0 Excel errors, 0 `#####`, 0 recalc != cached**. Not done: a real-Excel pivot-refresh audit; workbook formatting is covered by the existing offline pins and was not re-inspected visually.

### 14.5 Supersession through the real engine
The reason is mandatory (the browser blocks an empty one). The superseded run's page shows the banner and its **download returns HTTP 410**. SQL decision row 78 records the reason, the Windows user running the app, `WINDOWS_USER (local app, no authentication)`, the state, the master, the workbook name and **all 7 SQL runs** (master, WF-4 pre-run, WF-1 to WF-5). Replacement links `STARTED` and `FINISHED` (with the new master) exist. The history for 2034-06 now comes from the replacement's WF-4 run, **not** the superseded one. The old run's `calc` rows, its job record, its inputs, its workbook file (also still in the File Service, HTTP 200) and both Manual Entries versions are all intact.

### 14.6 Browser validation (real Chrome via the DevTools protocol; screenshots reviewed)
Manual Entries field under Budget on both forms; template link at the right of its label; a clear message when no month is chosen; the template for the chosen month downloads; wrong-period and future-month files rejected with the exact messages; the review page lists the Manual Entries file with its SHA-256; missing-file warning with an acknowledgement tick; Recent submissions shows Current report / Earlier run pills and the Delete / supersede expander with a required reason. **One usability defect found and fixed:** "N optional input(s) are blank" was a warning, forcing an acknowledgement on every template-based run; it is now an info line.

### 14.7 Tests
Full suite: **2010 passed / 4 failed / 55 skipped / 1 xfailed** (5 min). One failure was this work's (the test pinning the blank-optional warning) and is fixed; the three affected test files then pass 151/151 (the full suite was not re-run after that one-test edit). The other **3 failures are pre-existing and unrelated**: `test_mis_wf0_v2_evidence::test_v1_workflows_unchanged_since_the_backup` and `test_mis_wf0_workflows_static::test_inactive_and_isolated` x2 fail **identically on a pristine `git archive HEAD` extract** (the committed workflow JSON uses `$env` expressions where the tests pin literals); not fixed, no workflow touched. The 55 skips are missing SQL-derived fixtures; the 1 xfail is a documented Spike 0 gap. Live tests (real DB, rolled back): 51 pass (lifecycle 38 + guard 13).

### 14.8 What the tests left behind (append-only; nothing deleted)
SQL: masters `e819d7`, `8ee248`, `96f169` (superseded) and `725a69`; manual sets 1192-1195; supersession 78 with its links; one frozen USD rate row each for 2034-04/05/06 (89.0); a failed WF-0 run for 2035-04. Input zone: `MIS_{FBL3N,KE5Z,RAWTB}_2034-04.xlsx`, `MIS_{FBL3N,KE5Z,RAWTB}_2035-04.xlsx`, four `MIS_RAWTB_*` and four `MIS_WF4OUTPUT_*` hand-off files. Output zone (local, customer-visible folder; **not distributed**): `MED_INDIA_MIS_April-2034_6fc354a4`, `May-2034_707472b4`, `June-2034_5bfde9db` (superseded), `June-2034_f78faeea`, and the WF-0 release `MIS_WF0_RAWTB_2034-04_...`. An administrator may want to move these out of `Output`; no delete route exists.
