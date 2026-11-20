# Pilot environment stabilisation, resource management and Manual Entries persistence (2026-11-19)

Operating principle (owner): this is a **personal-laptop pilot**, not a server. MIS runs only when needed, is stopped when finished, and all
data survives between sessions. Nothing here adds an always-on service, an automatic restart or a Windows start-up entry.

Companion: `builder-image-rollback-record-2026-11-19.md` (image protection, §A). Rollback copies + hashes of every pre-existing file changed:
`rollback/2026-11-19_pilot_manual_entries/` (`MANIFEST_sha256.txt`).

---

## A. Docker image protection — summary (detail in the rollback record)

| | |
|---|---|
| Running image | `sha256:7a1822823c79d506dc40e263b7433c4eb7bfd231e66eca160d8d1421874c71ee` (container `medreich-mis-workbook-builder`) |
| Protected rollback tag | `medreich-workbook-builder:mis-v9-rollback-20261119-1822` — verified to point at the identical image ID |
| Contains the latest workbook code | yes (round-5 formulas/formatting + hidden forward columns), verified inside the running container |
| Previous image (before today's rebuilds) | **NOT recoverable.** `84bed52ac9b3` and the round-4 `mis-v9` no longer exist (no tag, no dangling image, build cache holds layers only). Still available: `mis-v9-pre-round2` (predates rounds 2–5) and older `mis-v*` tags |
| Rollback executed? | **No** (procedure documented, with the exact commands) |

---

## B. Resource consumption (measured, not estimated, unless marked)

Method: `docker stats --no-stream`, `docker inspect`, `docker system df`, Windows process/CIM data, on 2026-11-19 on the pilot laptop
(15.3 GB RAM; WSL2 capped at 10 GB by `.wslconfig`). No extra MIS runs were made to collect these.

**Idle (running, not processing)**

| Service | RAM | CPU | Notes |
|---|---|---|---|
| Workbook Builder | 50.7 MiB fresh · 104.5 MiB after hours of use | 0.03–0.05 % | limit 1 GiB |
| File Service | 16.3 MiB fresh · 22.4 MiB after hours | 0 % | limit 128 MiB |
| n8n (shared with Inventory) | 369.6 MiB fresh · 481 MiB after ~1 h | 0.2–0.3 % | limit = host |
| SQL Server (shared with Inventory) | **2.05–2.09 GiB** | 2.8–3.1 % | container cap 4 GiB; the single biggest item |
| MIS UI (`python app.py`) | 58 MB working set | ~0 % | |
| Docker Desktop / WSL2 VM (`vmmemWSL`) | 2.2–2.7 GB | — | exists while Docker runs |

Host free RAM was 1.9–2.1 GB of 15.3 GB with everything up.

**What stopping releases:** Builder + File Service + n8n + UI ≈ **0.5–0.7 GB**. SQL Server's ~2 GB is *not* released because it is shared with Inventory
(§C). That is the main laptop-resource bottleneck, and it is not an MIS decision.

**Peak RAM / CPU — NOT measured in this task.** I did not run a full MIS pipeline for measurement (a headless run publishes to the customer-visible
Output zone, which was out of scope). The only recorded peak is historical: builder idle 47 MiB / peak 86 MiB (170 MiB on the 3× year-end intake) and
File Service 21–32 MiB, from a real 2026-08 workload, recorded in the header of `deploy/Start-MisServices.ps1`. n8n, SQL and UI peaks have never
been recorded anywhere — unknown. A reusable measuring tool already exists: `tests/live_services/Measure-ContainerPeak.ps1`.

**Execution time (measured today, headless Direct mode, full WF-1…WF-6 + publish):** April 52–73 s, July 43–54 s, August 40–51 s (six runs).
**Start-MIS-Pilot.ps1 cold (containers stopped, SQL up):** ≈ 53 s to all five READY. **Stop-MIS-Pilot.ps1:** ≈ 10–20 s.

**Disk:** Docker images 7.22 GB (41 images, 1.1 GB reclaimable) · containers 1.85 GB (SQL RW layer 752 MB, n8n 1.1 GB) · **volumes 19.79 GB, of which
`medreich-sql-data` 19.42 GB** · build cache 1.94 GB (157 MB reclaimable). MIS image sizes: builder 270 MB, file service 242 MB, n8n 2.47 GB, SQL 2.35 GB.
MIS files root `C:\Medreich-Replica\files\MedreichMIS` 58 MB; UI results folder 109 MB.

### Services required per mode (from `tools/mis_tester_ui/pipeline.py`, which has no other endpoint)

| | Direct RAW TB | Full SAP |
|---|---|---|
| MIS UI/backend (127.0.0.1:5151) | yes | yes |
| n8n (:5678) | yes | yes |
| SQL Server | yes | yes |
| Workbook Builder (:18444) | yes | yes |
| File Service (:18443) | yes | yes |
| Anything else | no | **no** — WF-0.1/0.2 run through n8n + SQL + Builder + File Service |

Dependency order: **Docker → SQL Server → File Service → Workbook Builder → n8n → UI**. There is nothing mode-specific to start, so the script does not split by mode.

---

## C. Pilot start / stop

**Scripts** (new; `deploy\Start-MisServices.ps1` was inspected and deliberately **not** reused or changed — it *recreates* containers and still pins builder `mis-v3`; running it would destroy today's setup):

* `deploy\Start-MIS-Pilot.ps1 [-NoBrowser]`
* `deploy\Stop-MIS-Pilot.ps1 [-KeepN8n] [-Force]`

```powershell
cd C:\Medreich-Replica\Medreich-MIS-Dev\repo
powershell -ExecutionPolicy Bypass -File deploy\Start-MIS-Pilot.ps1     # start, wait for real readiness, open http://127.0.0.1:5151/
powershell -ExecutionPolicy Bypass -File deploy\Stop-MIS-Pilot.ps1      # release RAM/CPU; data untouched
```

**Start** only ever `docker start`s existing containers (never creates, never changes restart policy), in the order above, and reports READY only when the
*application* answers: SQL runs `SELECT 1`; File Service and Builder `/healthz`; n8n `/healthz`; the UI returns HTTP 200. The UI is launched through WMI so it is
fully detached (a first version inherited the caller's pipe, so a piped/captured run never returned — found and fixed in testing). It prints a READY / UNAVAILABLE table and exits 1 if anything is not ready.

**Stop** uses `docker stop` only. Safety checks, all reported:
* an MIS run in progress (`results\*\job.json` state `running`) **blocks** shutdown unless `-Force`;
* it kills only the `python` process listening on 5151 whose command line is `app.py`;
* **n8n is shared** (83 workflows, 71 not MIS, 14 active — but every active one has only manual / webhook / sub-workflow triggers, so nothing scheduled is missed). It is stopped only if the API shows 0 running executions;
* **SQL Server is shared**: it also hosts `MedreichInventoryDev`, so it is **left running** (the script checks for other databases at run time; if the check cannot run it assumes shared);
* Builder and File Service exit with code 137 after their grace period because their PID 1 is a shell wrapper that ignores SIGTERM — harmless (stateless, idle; a run in progress blocks the stop). Fixing it needs an image rebuild; out of scope. n8n exits 0.

**Executed and verified (real services, 2026-11-19):** cold Start → all five READY; Stop → UI/Builder/File Service/n8n stopped, SQL left running "shared (other databases: MedreichInventoryDev)"; Start again → READY. After Stop: all 22 containers still exist, all images and both volumes present, restart policies unchanged (`no`/`no`/`no`/`unless-stopped`), no Inventory container touched. Windows was **not** rebooted.

---

## D. Manual Entries persistence

### D1. The problem found
The `Manual Entries` sheet was built from **hard-coded POC defaults** in `wf4_report_config.json` (e.g. Sales Promotion IC 363.36, Manpower reclass 1010, Meiji 117, Inter-company 3,829) — the *same numbers for every month* — and anything Finance typed into the workbook was lost on the next build. Nothing was stored anywhere. (FX rates were the exception: they already persist in SQL through the UI's FX field / `ref.wf4_usd_rate_history`, and stay on that mechanism.)

### D2. Which inputs (nothing invented — all 48 already existed on the sheet)

| You named | Stored as (`input_key`) | Belongs to |
|---|---|---|
| Sales Promotion IC | `sales_promotion_ic_lakh` | run period (YTD) |
| Manpower costs | `manpower_reclass_lakh` (HO→plant reallocation; also `Mapping!B29`) | run period (YTD) |
| Meiji Sales | `meiji_sales_lakh` | run period (YTD) |
| RMPM costs | `cogs_rmpm:<plant>` (11 plants) — and `cogs_other:<plant>` | run period (YTD) |
| Sales-register-related | `exports_realloc:<plant>` (10 plants; approved structure, section C3) | **the month it re-allocates** |
| EPCG depreciation reclass / asset-sale profit reclass | the year-end adjustment reclasses `adj_ay13_lakh`, `adj_ay22_lakh`, `adj_ay27_residual_lakh`, `adj_ay33_lakh`, `other_income_gl_adj_lakh` | run period (YTD) |
| (also on the sheet) | `intercompany_sales_usd_lakh`, `japan:<line>` (7) | run period (YTD) |

**Not confirmed:** the configuration does not say *which* `adj_*` key is the EPCG reclass and which is the asset-sale reclass, so I did not guess; they are persisted under their existing labels. Finance should confirm the mapping.

### D3. Storage design
* **Existing SQL Server database only** (`MedreichMIS_Dev`): no new database, container, cloud or file store.
* `ctl.manual_entry` (migration `V0024`) — **append-only**: a change inserts the next `version_no` for (period, key); rows are never updated or deleted. Current value = highest version. Columns: `reporting_period`, `input_key`, `version_no`, `amount` (NULL = blank/cleared), `unit`, `entry_status` (`DRAFT`/`APPROVED`), `action` (`ENTERED`/`APPROVED`/`SUPERSEDE`/`CARRIED_FORWARD`/`CLEARED`), `source_note`, `change_reason`, `carried_from_period/version`, `entered_by`, `identity_basis`, `created_utc` (first/last timestamps derived across versions).
* Procedures (`R__24`): `usp_manual_entry_save / _approve / _get / _history / _carry_forward` (error numbers 50920–50939).
* `R__22` (`usp_wf6_prepare_workbook_payload`): **one additive output column** `wf4_manual_entries` (the saved rows of the fiscal year through the run period). No n8n change is needed — WF-6 already hands the whole payload row to the builder.
* **Identity:** the app has no login, so every write records the **Windows user running it**, with `identity_basis = 'WINDOWS_USER (local app, no authentication)'`. No identity is invented.

### D4. Behaviour
* **Period isolation:** (period, key) is the identity; July and August are separate rows. Opening a period never inherits another; changing one never touches another.
* **Audit history:** every change is a new version with who/when/why; the UI shows it per input (`history`).
* **Approval:** `DRAFT` is editable. *Approve* locks the period's drafts. Changing an `APPROVED` value is refused by the **database itself** unless the caller passes the supersede flag **and** a reason; the new version returns to `DRAFT` and the approved original stays in the history. (The application has no approval workflow of its own, so "approve" is simply a Finance action recorded under the Windows user.)
* **Carry-forward (implemented, explicit):** Finance picks the source period → the page *proposes* its saved values with the target's current state → Finance ticks the values → confirm. Nothing is copied automatically; carried values arrive as `DRAFT`, marked with their source period/version; an `APPROVED` target is never touched.
* **Defaults:** where nothing is saved the sheet still shows today's configured default, labelled "Default - not saved" (so existing behaviour is unchanged); a saved **blank** means *cleared* (blank, treated as 0 — never silently the old default).
* **UI:** `http://127.0.0.1:5151/manual` (link in the header) → `manual_store.py`, templates `manual*.html`. All logic is in SQL/`manual_store.py`; the routes only render.

### D5. Workbook integration
`mis_wf6a_manual_entries.plan()` takes the saved value of the **selected period** (for the Sales Register re-allocation, each month's own period), adds a "Saved status" column (e.g. `Approved v3 2026-11-19 by <user>`), and keeps **one authoritative yellow cell per input**; PL INR/PL USD/BS PL Format/Mapping!B29/Plant sheets still read that single cell. Colour convention unchanged (yellow inputs; red FX rates and `Mapping!B29`). No calculation rule was changed. The cached values of PL INR `AT` follow the saved value (`saved − default`), so a viewer that does not recalculate shows the same numbers as Excel.

### D6. Database safety
Additive only (one table + procedures + one extra payload column); no drop/truncate/delete; existing data untouched. Applied to the **pilot** database `MedreichMIS_Dev` only — **not** to any customer production infrastructure. First apply attempt failed on a T-SQL syntax slip of mine (boolean `=` in a CHECK); the runner rolled the file back, nothing was applied; corrected and re-applied (V0024, R__22, R__24; evidence under `test-output\evidence\migrations\`). Rollback: `sql\rollback\V0024_rollback.sql` (refuses while the table holds rows unless you export first) + restore `R__22` from `rollback/2026-11-19_pilot_manual_entries/`.

### D7. Executed verification
**Real services, with a full stop/restart in between** (test periods `2199-07` "July", `2199-08` "August", via the real UI):
1. July Sales Promotion IC saved → `412.5 Draft (v1)`.
2. Stop-MIS-Pilot → UI `http 000`, only SQL running. Start-MIS-Pilot → all READY.
3. Reopen July → `412.5 Draft (v1)` ✔ (survived). Open August → `363.36 Default - not saved` ✔ (did **not** inherit July).
4. Save August `250` → reopen both: July `412.5`, August `250` ✔. Change July draft to `413` → July `Draft (v2)`, August still `250 (v1)` ✔ isolation.
5. July history: `v1 412.5 ENTERED`, `v2 413 ENTERED` ✔ audit. Approve July → `Approved (v3)`.
6. Try to overwrite the approved July value → refused: *"this value is APPROVED and is not silently overwritten"*; value stays `413` ✔.

**Saved values → financial lines, real Excel.** Real April payload from SQL (`usp_wf6_prepare_workbook_payload` for run `MED-MIS-20261119-122717-7ac93f`) with five saved entries injected inside a transaction that was **rolled back** (rate parameter, rate history and `ctl.manual_entry` verified restored), built with the builder's own `mis_wf6_finalize.build`, recalculated in real Excel and compared with a no-entries build:

| Saved | Effect confirmed in Excel |
|---|---|
| Sales Promotion IC 363.36 → 400 | `AT49` +36.64; `AT48` −36.64; SG&A sub-total, EBITDA unchanged |
| Meiji 117 → 200 | `AT9` +83; `AT7` −83; Total Income and Total Sales unchanged (documented net-zero) |
| Manpower reclass 1010 → 900 | `AT31` −110; `AT42` +110; `Mapping!B29` shows 900; EBITDA unchanged |
| RM PM Unit-1 = 55, Japan Exports = 12 | present on `Manual Entries` with status "Saved (draft) v1 …" |

Recalculation == cached with the saved values: `PL INR ` 403 cells, `PL USD` 475, `BS PL Format` 126, `Plant wise` 253 — **0 mismatches, 0 errors**.

---

## E. Regression

**Offline suite (`pytest tests`, final run after all changes): 1,848 passed · 0 failed · 55 skipped · 1 xfailed** (4 min 26 s). Start of this task: 1,823 passed. The +25 are new
offline tests: `test_mis_manual_entries_builder.py` (11) and `test_mis_pilot_scripts.py` (14, static checks of the scripts). No test was removed or weakened, and no skip was
turned off. (Two parametrised hygiene cases disappeared with the file I moved out of the offline suite, below.)

**One failure was found on the way and fixed properly, not silenced.** The project guard `test_tests_do_not_import_excel_sql_docker_or_network_clients` rejected my first pilot test
(it imported `subprocess` for a `docker inspect`). The project's convention is that `tests/test_*.py` is offline and anything touching Docker or SQL lives in
`tests/live_services/`, so I moved those tests there instead of touching the guard. A plain `pytest` therefore never writes to the database. I also removed one
tautology I had written (`… or True`) and replaced it with a real net-zero assertion.

**Live tests (run on demand, not in the offline suite):**
* `python -m pytest tests/live_services/mis_manual_entries_sql_live.py` — **15 passed** against the real pilot SQL (save / reopen, isolation, audit versions, approved-value protection incl. a direct database attempt, clearing, carry-forward incl. approved target, SQL payload → builder).
* `python -m pytest tests/live_services/mis_pilot_live.py` — **4 passed** (no automatic restart on the three MIS containers; SQL keeps `unless-stopped`).

**Not pytest, executed and recorded in §D7:** the real stop/start persistence scenario; the real-Excel comparison of saved values; the recalculation == cached audit.

**The 55 skipped tests remain skipped and visible** (none can run in this environment — their fixtures are not on disk):

| Count | File | Reason |
|---|---|---|
| 15 | `test_mis_wf5_workbook.py` | latest validated WF-4 output not present (16 with one in another file) |
| 13 | `test_mis_wf4_workbook.py` | real WF-4 SQL payload fixture not present |
| 12 | `test_mis_wf6a_final_workbook.py` | real WF-4/WF-5/WF-6A SQL + fixture set not present |
| 7 | `test_excel_integration_not_run.py` | NOT_RUN by design: needs a supervised interactive desktop Excel run |
| 3 | `test_mis_wf6a_tb_current_month.py` | real WF-6A SQL payload fixture not present |
| 2 | `test_mis_wf6_finalize.py` | combined SQL payload fixture not present |
| 1 each | `test_mis_wf4_reporting.py`, `test_mis_wf5_reporting.py`, `test_mis_wf6a_pl_bs.py` | BS_PL_WORKBOOK mapping export / WF-4 output / WF-6A payload fixtures not present |

SQL Server *is* reachable now, but these tests need exported fixture files, not a live connection, so nothing was un-skipped. **Therefore full content-level validation of the
final workbook is not claimed**; what is claimed is limited to the formula/format/column checks in the offline suite plus the real-Excel evidence in §D7.

**Expected failures:** 1 xfail (`test_s0_5_process_lifecycle.py::test_diag_open_has_full_verification`, a disclosed Spike-0 diagnostic gap, unchanged).

---

## F. Files changed

**Pre-existing files modified** (dated copy + SHA-256 *before* the change in `rollback/2026-11-19_pilot_manual_entries/MANIFEST_sha256.txt`):

| File | Why | SHA-256 after (first 16) |
|---|---|---|
| `services/mis_workbook_builder/mis_wf6a_manual_entries.py` | `catalogue()`, saved-value resolution, "Saved status" column | `b850852fad593be0` |
| `services/mis_workbook_builder/mis_wf6a_pl_statements.py` | cached-value twin follows a saved value (`_poc_default`, `_line_now`) | `65e0f714e30b9e4a` |
| `services/mis_workbook_builder/mis_wf6_finalize.py` | read optional payload column `wf4_manual_entries` | `9711750fe09b479b` |
| `sql/repeatable/R__22_mis_wf6c_procs.sql` | additive payload column | `9a92a3126328d616` |
| `tools/mis_tester_ui/app.py` | Manual Entries routes; `MIS_UI_NO_BROWSER` hook | `eda6b4b5f5a765d2` |
| `tools/mis_tester_ui/templates/base.html` | header link | `536d239713a1d4b6` |
| `CLAUDE.md` (OneDrive), `docs/migration/customer-mis-feedback-reconciliation.md` | documentation | — |

*Note:* `mis_wf6a_pl_statements.py` also carries the earlier (round 5) edits made before this task began; those are recorded in report §19–§20, and a pre-round-5 copy of it does not exist (see the rollback record §2).

**New files:** `sql/migrations/V0024__mis_manual_entries.sql`, `sql/repeatable/R__24_mis_manual_entry_procs.sql`, `sql/rollback/V0024_rollback.sql`, `deploy/Start-MIS-Pilot.ps1`, `deploy/Stop-MIS-Pilot.ps1`, `tools/mis_tester_ui/manual_store.py`, `templates/manual.html`, `manual_history.html`, `manual_carry.html`, `tests/test_mis_manual_entries_builder.py`, `tests/test_mis_pilot_scripts.py`, `tests/live_services/mis_manual_entries_sql_live.py`, `tests/live_services/mis_pilot_live.py`, this document and the rollback record.

---

## G. Remaining risks (what still prevents production readiness)

1. **The live builder does not use saved values yet.** The running container is the protected image, which predates this work; no image was built or deployed. Until the builder is rebuilt and cut over (an owner decision, with a fresh rollback tag first), the UI saves and SQL stores values, but workbooks produced by the live pipeline still show the defaults. The new code is proven in-process (same `build()` the container runs), not in the container.
2. **Stored SQL results use the defaults.** `calc.wf4_pl_inr_result` and the monthly history are computed in SQL with the configured defaults; the workbook's live formulas use saved values. Earlier months' history therefore reflects defaults, and the "balancing figure" for the current month absorbs any difference. A reviewer comparing the workbook with the stored SQL figures for a line that carries a manual value must expect a difference equal to (saved − default).
3. **The defaults themselves are POC placeholders** that currently appear in every month. Finance should save (and approve) real values per month; a month where nothing is saved still prints the POC default.
4. **No authentication** — identity is the Windows user running the app; "approve" is not a segregation-of-duties control. The UI binds to 127.0.0.1 only and has no CSRF protection (local single-user use).
5. **EPCG / asset-sale mapping** to the `adj_*` keys is unconfirmed (D2).
6. **Test rows remain in the pilot database.** `ctl.manual_entry` is append-only and deletion was not authorised, so the live tests left rows in far-future periods (≥ 2100, plus `2199-07/08` from the scenario); they cannot be confused with a real period. Real-period rows: 0.
7. **Resource bottleneck:** SQL Server holds ~2 GB and is shared with Inventory, so MIS alone cannot release it. Peak resource use for n8n/SQL/UI was never measured.
8. **Builder/File Service image PID 1** ignores SIGTERM (exit 137 on stop) — harmless but untidy; fix needs a rebuild.
9. **Test coverage:** 55 tests remain skipped (SQL-derived fixtures absent — see §E), so content-level payload validation of the final workbook is **not** claimed beyond the real-Excel checks above.
10. Unchanged open items: OQ-P2-02 (dormant profit centres), customer acceptance of round-5/6 workbook changes, no source-control commit.

---

## H. Deployment status

| Question | Answer |
|---|---|
| Current `mis-v9` image protected | **Yes** — `…mis-v9-rollback-20261119-1822` (same ID as running) |
| Previous image recovery | **No** — documented limitation |
| Restart policies unchanged | **Yes** (`no` / `no` / `no` / `unless-stopped`; verified live and by test) |
| Manual startup/shutdown tested | **Yes** — real cold start, stop, restart; piped and unpiped behaviour fixed |
| Manual Entries persistence implemented and tested | **Source, SQL, UI and tests: yes.** **Live builder: not yet** (G1) |
| SQL changes | Yes — `V0024`, `R__24`, additive column in `R__22`; applied to the **pilot dev DB only**; rollback script provided |
| New Docker image built | **No** |
| Production cutover | **No** |
| Customer workbook published | **No** (test workbooks were built in a scratch folder only) |
| Commit / push / delete | **None** |

This does **not** make the MIS production-ready: outstanding financial decisions, content-level validation and customer acceptance remain separate requirements.
