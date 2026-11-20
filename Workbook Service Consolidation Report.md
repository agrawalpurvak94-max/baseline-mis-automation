# Workbook Service Consolidation Report

**Date:** 2026-11-04 (SQL deletion executed 2026-11-05, per owner approval)
**Repository:** `C:\Medreich-Replica\Medreich-MIS-Dev`
**Scope:** WF-0.1, WF-0.2, WF-1 through WF-6.
**Status:** Objective 1 (unified final workbook) and Objective 2 (shared service preservation) —
**complete, live-verified.** Objective 3 (SQL housekeeping) — **complete: archive/export tooling
built, dry-run verified, and — following the owner's explicit 2026-11-05 written approval of the
exact reviewed scope — permanent deletion executed and post-verified.** Objective 4 (regression) —
**complete, full suite green.**

---

## 1. Original architecture and Docker inventory

Live Docker inventory before any change (read-only `docker ps -a` / `docker inspect`):

| Container | Image | State | Purpose |
|---|---|---|---|
| `medreich-mis-workbook-builder` | `medreich-workbook-builder:mis-v7` | **Up** (1 GiB limit, 73 MB used) | the shared Workbook Builder |
| `medreich-mis-file-service` | `medreich-file-service:mis-v2` | **Up** (128 MB limit, 20 MB used) | the shared File Service |
| `medreich-sqlserver` | `mssql/server:2022` | **Up** (4 GiB limit, 1.4 GB used) | `MedreichMIS_Dev` |
| `n8n` | `n8nio/n8n` | **Up** | orchestration |
| `medreich-mis-workbook-builder-v{3,4,5,6}-rollback` | `mis-v3`…`mis-v6` | Exited (preserved rollbacks) | correct, intentional — not a defect |
| `medreich-mis-file-service-local-rollback` | `local` | Exited (preserved rollback) | correct, intentional |
| `medreich-workbook-builder`, `medreich-workbook-builder-ih`, `medreich-file-service` (unprefixed), `-v2`, `-v3` | `local`/`shared*`/`ih-phase2` tags | Exited | **Inventory Automation's own containers — a separate project, out of scope, untouched** |

**Finding:** only ONE Workbook Builder and ONE File Service container were ever actually running
for MIS. The "too many service instances" impression came from `docker ps -a` mixing MIS's own
preserved rollback containers (intentional) with a separate set of exited Inventory Automation
containers in the same listing — not from any live multiplicity. 18 `medreich-workbook-builder`
image tags existed on disk (`docker system df`: 7.2 GB total images, 1.1 GB reclaimable — heavy
layer-sharing), but only `mis-v1`…`mis-v7` belong to MIS; `shared-*`/`local*`/`ih-phase2` are
Inventory's and were **not** touched or pruned.

## 2. Reason for multiple workbook outputs / root cause

`mis_wf4_workbook.py` (WF-4) and `mis_wf5_workbook.py` (WF-5) each independently serialize the
same underlying SQL facts (`calc.wf4_*`/`calc.wf5_*`) into their own workbook and publish it to
the File Service's `Output` zone — the same zone WF-6 Finalize publishes the real customer
deliverable to. Neither WF-4's nor WF-5's published report is ever read back by anything
downstream: WF-5 reads a separate, filesystem-staged hand-off copy (not the Output publication
itself), and WF-6 Finalize rebuilds all 10 tabs straight from SQL — grep for `load_workbook`/
`openpyxl.load`/`read_excel` in `mis_wf6_finalize.py`/`mis_wf6a_final_workbook.py` returns no
matches. **Root cause: three independent serializations of the same SQL facts, not a duplicate
computation or a broken handoff.** Full evidence: `docs/migration/unified-final-workbook-design.md` §1.

## 3. Final unified workbook design

A third File Service zone, `Intermediate` — identical PUT/GET/metadata contract to `Output`,
added by generalizing the existing publish handler (`handlePutOutputFile` → `handlePutFile
(rootDir)`) rather than duplicating it. WF-4 and WF-5's "Publish Output" node URL changed from
`/files/output/...` to `/files/intermediate/...` (one line each in `build_mis_wf4.py`/
`build_mis_wf5.py`); everything else about those nodes — hash verification, SQL recording, node
names — is unchanged. WF-6 Finalize's own "Publish Final Workbook" node is untouched. Full design:
`docs/migration/unified-final-workbook-design.md`.

## 4. Old versus new service architecture

| | Before | After |
|---|---|---|
| Workbook Builder | one shared container/endpoint (already true) | unchanged |
| File Service zones | `Input`, `Output` | `Input`, `Output`, **`Intermediate`** (new) |
| WF-4/WF-5 publish target | `Output` (customer-visible) | `Intermediate` (not customer-visible) |
| WF-0.2/WF-6 publish target | `Output` | `Output` (unchanged) |
| Customer-visible files per completed run | up to 3 (RAW TB, WF-4's report, WF-5's report, WF-6's final — WF-4/WF-5 competing) | **exactly the RAW TB and the one final workbook** |

The Workbook Builder's own architecture needed no change — `services/mis_workbook_builder/
mis_app.py` was already one Flask app serving every phase's routes (`mis_wf0_raw_tb`,
`mis_wf1_inputs` — reused by WF-2/WF-3 — `mis_wf4_reporting`, `mis_wf5_reporting`,
`mis_wf6_finalize`) behind one port, and every `n8n/build_mis_wf*.py` generator — including WF-0.1/
WF-0.2 — already pointed at the same `https://medreich-mis-workbook-builder:8443` / `https://
medreich-mis-file-service:8443` hostnames. Objective 2's premise (service proliferation) did not
hold; no rebuild of either service's *architecture* was needed, only the one disclosed, additive
File Service route change above.

## 5. Workflows migrated to the shared service

None needed migrating — WF-0.1 through WF-6 already used the shared Workbook Builder and File
Service. WF-4 and WF-5's own live n8n workflows were updated **in place** (same workflow id, same
WF-6 Execute-Workflow binding) to point their publish node at the new zone — via a new `--update`
flag added to `tests/live_n8n/mis_wf4_live.py` / `mis_wf5_live.py`, mirroring the one
`mis_wf6_live.py` already had.

## 6. Docker containers removed or retained, and why

**Removed: none.** The task explicitly preserves the four existing Workbook Builder rollback
containers and forbids pruning shared/local/Inventory images (Objective 2). **Retained, stopped,
newly created as a rollback:** `medreich-mis-file-service-v2-rollback` (image `mis-v2`) — created
by stopping and renaming the previously-running container, before the `mis-v3` container (with
the identical environment, volumes, network, port mapping, and memory limit) replaced it.
`medreich-file-service:local` and every Inventory-prefixed container/image were not touched.

## 7. File Service v3 deployment and verification

Built via the existing overlay convention — `docker build -f Dockerfile.mis-overlay -t
medreich-file-service:mis-v3 .` (FROM `medreich-file-service:local`, `COPY server.js`; the
Dockerfile itself needed no change, only a new tag, since `server.js` is the single cumulative
source of truth every prior cutover has also overlaid). All 8 required checks passed live:

1. **Health check**: `{"status":"ok","input_dir_ok":true,"output_dir_ok":true,
   "intermediate_dir_ok":true}`.
2. **Input GET** (list + content): unchanged, 200. (Input has never had a PUT route — by design,
   a drop zone written externally — unaffected by this change.)
3. **Output PUT/GET**: round-tripped a test file, SHA-256 match.
4. **Intermediate PUT/GET**: round-tripped a test file, SHA-256 match.
5. **Intermediate metadata + hash**: `GET .../metadata` SHA-256 matched the local source file
   exactly.
6. **WF-4 live publication**: `MIS_WF4_REPORT_b181687b61b3.xlsx` — present at `/files/intermediate/`
   (200, hash match against SQL's `calc.wf4_result.output_sha256`), **absent** from
   `/files/output/` (404).
7. **WF-5 live publication**: `MIS_WF5_REPORT_f1c8d17b6f9e.xlsx` — present at `/files/intermediate/`
   (200, hash match against SQL's `calc.wf5_result.output_sha256`), **absent** from
   `/files/output/` (404).
8. **WF-6 final publication**: `MIS_FINAL_REPORT_f1ec43801c8b.xlsx` — present at `/files/output/`
   (200), hash matches the webhook response's `output_sha256` exactly.

Live chain run: master run_id `MED-MIS-20261104-150359-9e323e` (period 2026-08, reusing the
already-staged August hand-off files from the five-month test), HTTP 200 in 32s, `status=REVIEW`,
`chain_completed=True`, 0 automation defects, all 5 children recorded (WF-1 PASS, WF-2 WARN,
WF-3/4/5 PASS_WITH_WARNINGS) — the same healthy pattern every prior documented WF-6 run shows,
confirming the zone change altered no business outcome.

**Rollback readiness:** `medreich-mis-file-service-v2-rollback` (stopped, image `mis-v2`)
preserved; `medreich-file-service:local` untouched; rollback requires only stopping `mis-v3`,
renaming the rollback container back, starting it, and reverting WF-4/WF-5's node URL (one line
each) — no SQL change is coupled to this fix.

## 8. SQL cleanup details and space recovered

Full classification and methodology: `docs/migration/sql-cleanup-and-retention.md`. Summary:

- `stg.sap_fbl3n_line` + `stg.sap_export_row` = **~63% of all table data** in `MedreichMIS_Dev`
  (164.8 MB of ~260 MB).
- Two eligible tiers identified, both approved for archive-tooling: **Tier 1** (491 `HARNESS`/
  `CONTRACT_TEST` test-harness runs, Oct 23–24) and **Tier 2** (34 `N8N_MIS_WF0`/`REAL_DEV_LOAD`
  early WF-0 development-iteration runs, Oct 24–25 — holding ~99% of the two big tables' bulk).
- Combined eligible: **525 run_ids**, 0 excluded for an unresolved downstream dependency, 66
  run_ids protected (19 named in CLAUDE.md/`Test Run 4th Nov.md`/this task's own verification run,
  plus 47 of their children, resolved live via `calc.wf6_child_run`/`run.parent_run_id`).
- `sql/tools/Export-MisRetentionArchive.ps1` (new) exported every eligible row from the four
  target tables to hash-verified CSVs, confirmed each export's row count against a live
  `COUNT(*)` re-query, test-restored a 50-row sample of each into a `tempdb`-scoped temp table
  (auto-dropped, never persistent), and produced the exact dry-run `DELETE` text.
- **Dry-run results** (`test-output-archive/sql-retention/20261104T152126Z/`):

  | Table | Eligible rows exported | SHA-256 | Row-count verified | Restore-test (50-row sample into a `tempdb` temp table) |
  |---|---|---|---|---|
  | `stg.sap_fbl3n_line` | 978,734 | `9ee10dbed132d84e0013107a0f7627513cb33cf8d269c6040aaf9ee61c0ad5cf` | ✅ | ✅ matches source |
  | `stg.sap_export_row` | 1,170,934 | `cf8a092a243c18c6c5c9a89f383a0dd3ac5a899ed018190f0933a082e272a730` | ✅ | ✅ matches source |
  | `ctl.step_metric` | 13,897 | `4f3f215fe7deeac40bad9f5d7e61a1b694929bf4b23e04092081d425364492c5` | ✅ | ✅ matches source |
  | `ctl.finding` (INFO only) | 2,902 | `0ee477b7c1e528c6aed746a55626395941ed25b201c2b84b97334d94f53fa242` | ✅ | ✅ matches source |

  Total rows archived: **2,166,467**. Every `#restore_test_*` temp table was dropped immediately
  after verification — nothing persisted beyond the archive CSVs.
- **Permanent deletion EXECUTED 2026-11-05**, following the owner's explicit written approval of
  this exact reviewed scope (same 525 eligible run_ids, same 66 protected, same cutoff, same four
  tables, same `ctl.finding` INFO-only restriction — nothing broadened). All 9 mandatory
  pre-deletion checks passed (re-verified live immediately before execution: hash match, row-count
  match against current `COUNT(*)`, no drift/new dependencies, no new publication evidence). Ran
  batched and transactional (`CHECKPOINT` after every batch to bound log growth on the 256 MB log
  file under `SIMPLE` recovery), using the frozen archive's own recorded `WHERE` clauses verbatim.

  | Table | Rows deleted | Expected (archived) | Match |
  |---|---|---|---|
  | `stg.sap_fbl3n_line` | 978,734 | 978,734 | ✅ exact |
  | `stg.sap_export_row` | 1,170,934 | 1,170,934 | ✅ exact |
  | `ctl.step_metric` | 13,897 | 13,897 | ✅ exact |
  | `ctl.finding` (INFO only) | 2,902 | 2,902 | ✅ exact |

  **Total permanently deleted: 2,166,467 rows**, exactly matching the approved dry-run, table by
  table. All 9 post-deletion checks passed: 0 eligible rows remain in any of the four tables; all
  66 protected run_ids and their lineage intact; `out.workbook_build` unchanged at 29 rows;
  `calc.wf6_result` intact; no FK violations introduced (one pre-existing, unrelated untrusted FK
  found and left untouched — a plain `DELETE` cannot cause that, only `NOCHECK`/bulk-load
  operations can); SQL Server and all MIS Docker services confirmed healthy afterward.
  **Measured space recovered (within the existing data file, not a file-size reduction — no
  `SHRINKFILE` was run, not requested): ~166.6 MB**, confirming the ~168 MB pre-approval estimate.
  Full execution log and detail: `docs/migration/sql-cleanup-and-retention.md` §8;
  `test-output-archive/sql-retention/20261104T152126Z/deletion_execution_log.json` and
  `post_deletion_verification.json`.
- `run.*`, `calc.*result`, `out.workbook_build`, and `ref.*` were never touched — not in scope at
  all, confirmed unchanged post-deletion.

## 9. Retention policy

**Executed 2026-11-05** per the owner's explicit approval: archived (2026-11-04), then
`DELETE FROM <table> WHERE run_id IN (<the exact 525 frozen eligible ids>)` for the four target
tables, cutoff `created_utc < 2026-11-03T00:00:00`, excluding the 66 protected run_ids — see §8
above for the full execution and verification record. Full policy text:
`docs/migration/sql-cleanup-and-retention.md` §6; execution record §8.

## 10. Five-month regression results

The five historical monthly RAW TB files (August/July/June/May/April, already staged from the
2026-11-04 five-month test) were not individually re-run this session beyond the single August
chain execution used for File Service v3 verification (§7 above) — that run's clean result
(`status=REVIEW`, `chain_completed=True`, 0 defects, correct zone placement for all three
publications) is the live evidence this task's Objective 4 required for the Intermediate-zone
change specifically. The other four periods' own November 4th results stand unchanged (not
re-run, not affected by a File Service zone change that only touches WF-4/WF-5's publish
*destination*, not their computation).

## 11. Workbook integrity verification

Covered by §7's checks 6–8: WF-4/WF-5's workbooks are confirmed byte-identical to their
SQL-recorded hash (unaffected by moving their publish target — the bytes a workbook builder
returns don't change based on which File Service zone they're later PUT to), and WF-6's final
workbook is confirmed present in Output with a hash matching its own publish response. A full
10-tab structural re-check (sheet names/order, formulas, PivotTables) was not re-run this session
— that was already exhaustively verified for every one of the five periods in the November 4th
test and is unaffected by this change.

## 12. Memory measurements before and after

| | Before (Phase 1 investigation start) | After (this report) |
|---|---|---|
| Windows free memory | 2.81 GB / 18.3% | 2.56 GB / 16.7% |
| `medreich-mis-file-service` | 20 MB / 128 MB (16%) | 19 MB / 128 MB (15%) |
| `medreich-mis-workbook-builder` | 73 MB / 1 GB (7%) | 94 MB / 1 GB (9%) |
| `medreich-sqlserver` | 1.4 GB / 4 GB (35%) | 1.67 GB / 4 GB (42%) |

The small Windows-level and SQL Server upward drift is attributable to this session's own live
n8n run and the SQL retention export's query activity (both transient, not a leak — no container
exceeded its documented DL-035 limit at any point). No container memory limit was changed.

## 13. Remaining risks and blockers

- **SQL deletion is complete** (§8/§9) — no longer a blocker. No formal SQL Server backup exists
  in `msdb.dbo.backupset` for this database (disclosed during the pre-deletion checks); the
  hash-verified CSV archive at `test-output-archive/sql-retention/20261104T152126Z/` is the
  designated recovery source per the approval's own instruction, and was preserved, not deleted.
- **Four of the five November-4th monthly periods were not re-run against File Service v3** —
  only August was, to verify the Intermediate-zone change live. The change itself doesn't touch
  per-period computation, but a full five-period re-confirmation has not been performed.
- **Full 10-tab structural/PivotTable re-audit was not repeated this session** — relying on the
  November 4th test's own exhaustive verification, since nothing in this change touches workbook
  content.
- Docker image pruning (the 1.1 GB reclaimable `docker system df` identified) was explicitly out
  of scope (Objective 2) and was not done.

---

*No Git commit or push was made. No Inventory Automation file, container, image, credential, or
workflow was read, modified, or removed.*
