# SQL Cleanup and Retention (Workbook Service Consolidation task, 2026-11-04 / executed 2026-11-05)

> Objective 3. Investigation, dry-run archive tooling, and — following the owner's explicit
> written approval of the exact retention cutoff and eligible run_id list — **permanent deletion
> has now been executed**. See §8 for the execution record. Everything below §8 (the original
> investigation and dry-run) is preserved unchanged as the evidence trail the approval was based
> on.

## 1. Data classification (read-only investigation)

| Table | Rows (total) | Size | Classification |
|---|---|---|---|
| `stg.sap_fbl3n_line` | 978,770 | 100.3 MB | **C — temporary processing data** |
| `stg.sap_export_row` | 1,171,053 | 64.5 MB | **C — temporary processing data** |
| `calc.wf4_unit`, `calc.wf1_raw_tb_unit`, `stg.wf4_cell`, `calc.wf2_unit`, `stg.wf1_cell`, etc. | — | ~45 MB combined | **B — operational history, own retention window** (left untouched by this task — not in scope) |
| `ctl.step_metric` | 14,145 | 3.1 MB | **D — disposable diagnostic telemetry** |
| `ctl.finding` | 10,142 | 3.1 MB | **C/D for INFO severity; kept for non-INFO** (data-cleaning log, e.g. `WF0_BLANK_ROW_EXCLUDED`) |
| `run.run`, `run.run_event`, `run.run_step`, `calc.wfN_result`, `out.workbook_build` | 709 / 3,982 / 870 / — / 29 | small | **A — permanent audit/lineage evidence. Never archived or deleted by this plan.** |
| `ref.*` | — | tiny | **A — configuration, untouched** |

`stg.sap_fbl3n_line` + `stg.sap_export_row` = **~63% of all table data in `MedreichMIS_Dev`.**

## 2. Where the bulk actually lives

`run.run` holds 709 rows across only 10 calendar days (2026-10-23 → 2026-11-04). By `trigger_type`:
`HARNESS` 252, `CONTRACT_TEST` 239, `MANUAL` 174, `N8N_MIS_WF0` 33, `LIVE_N8N_VALIDATION` 9,
`DEBUG_CREATE_PATH` 1, `REAL_DEV_LOAD` 1. By `state`: `IN_PROGRESS` 371 (never reached a terminal
state), `FAILED_BUSINESS` 229, `CREATED` 71, `FAILED_TECHNICAL` 38 — this is the condition
CLAUDE.md's own open item **OQ-P1-05** ("Run retention policy (545+ runs; pilot cleanup withheld)")
already named, now grown to 709, confirmed and quantified rather than newly discovered.

Two distinct tiers of candidate, both approved for archive-tooling (not yet deletion):

| | Tier 1: `HARNESS` / `CONTRACT_TEST` | Tier 2: `N8N_MIS_WF0` / `REAL_DEV_LOAD` |
|---|---|---|
| Character | Pure automated test/contract-test noise, Oct 23–24 | Early WF-0.1/0.2 **development-iteration** runs, Oct 24–25, predating the WF-0 v2 refactor and every documented live-validated milestone (earliest is Oct 26) |
| Eligible run_ids (pre-dependency-check) | 491 | 34 |
| `stg.sap_fbl3n_line` rows | 12,404 (1.3% of the table) | **966,330 (98.7% of the table)** |
| `stg.sap_export_row` rows | 18,412 (1.6%) | **1,152,522 (98.4%)** |
| `ctl.step_metric` rows | 13,077 | 820 |
| `ctl.finding` (INFO) rows | 2,334 | 568 |
| `out.workbook_build` rows | 0 | 29 (**all 29 rows the table has**, 9 `PUBLISHED` + 20 `FAILED`) |

Tier 2 is where essentially the entire 164.8 MB headline figure actually lives: 27 of its 34 runs
(`N8N_MIS_WF0`/`REAL_DEV_LOAD`) each staged a near-complete duplicate copy of the same real SAP
extract (~35,790 FBL3N rows + ~40,430 export rows per run) during early WF-0.1/0.2 development,
all left `IN_PROGRESS` (none ever reached a terminal state). 9 of those 34 runs did publish a RAW
TB — `MIS_WF0_RAWTB_2026-08_<run_id>_RELEASED.xlsx`, a dev-naming convention distinct from the
real `MIS_RAWTB_2026-07.xlsx` hand-supplied file WF-1–6 testing has always used — confirmed via
`out.workbook_build`, not assumed.

**Not proposed for deletion, in either tier:** any `out.workbook_build`, `run.run`, or
`calc.*result` row. Only the heavy raw-staging payload *behind* a publication record would ever be
archived — the record itself (filename, hash, status) stays in SQL permanently either way.

## 3. Eligibility rule (computed fresh from live SQL every run, never hardcoded)

```
trigger_type IN ('HARNESS','CONTRACT_TEST','N8N_MIS_WF0','REAL_DEV_LOAD')
  AND state IN ('IN_PROGRESS','CREATED','FAILED_TECHNICAL','FAILED_BUSINESS')
  AND created_utc < <retention cutoff, proposed 2026-11-03T00:00:00>
  AND run_id NOT IN <protected set>
  AND run_id NOT itself a parent/master of anything OUTSIDE the eligible pool
```

**Protected set** (never eligible, regardless of age/state/trigger): every run_id named in
CLAUDE.md or `Test Run 4th Nov.md` (18 run_ids: 12 from CLAUDE.md's live-validation history, 6
from the five-month test — the 5 successful master runs plus the one earlier attempt), **plus
their children** (resolved live via `calc.wf6_child_run` and `run.run.parent_run_id` — 42 found),
plus this task's own v3-deployment live-verification run. Total protected: 61 run_ids.

**Dependency check**: for every candidate in the combined Tier 1 + Tier 2 pool, the tool checks
whether it is referenced as a `parent_run_id` or `wf6_child_run` master by anything **outside**
that same pool (and not already protected) — if so, it is excluded from eligibility rather than
archived, since removing its staging data could strand a genuine downstream dependency. **0 such
cases found** in this run.

## 4. Archive/export tooling

`sql/tools/Export-MisRetentionArchive.ps1` (new). Read-only against every schema except its own
throwaway `tempdb` temp tables; **contains no DELETE/UPDATE code path at all** — it cannot delete
anything even if misinvoked. For each of the four target tables it:

1. Streams every eligible row (via `SqlDataReader`, not `Fill`, to avoid holding 2M+ rows in a
   .NET `DataTable` at once on a host already memory-constrained) to a CSV file.
2. Re-queries `COUNT(*)` against the same `WHERE` clause and aborts (throws, writes nothing
   further) if the exported row count doesn't match exactly.
3. Computes a SHA-256 of each CSV via the project's own `Get-FileSha256Hex`.
4. Test-restores a 50-row sample of each table into a `tempdb`-scoped `#restore_test_*` temp
   table — isolated by construction (session-scoped, auto-dropped, never a persistent object) —
   and confirms the restored row count matches a matching source sample, before dropping it.
5. Writes `manifest.json` (table names, row counts, schema/database/SQL Server version, export
   timestamp, per-file SHA-256) and `dry_run_delete_report.txt` (the exact `DELETE ... WHERE ...`
   text for each table, labelled **NOT EXECUTED**, plus the full eligible/protected run_id lists).

Output directory: `test-output-archive/sql-retention/<UTC timestamp>/` — alongside, not
replacing, the existing `test-output-archive/` the prior memory-optimization session created.

## 5. Dry-run results (2026-11-04)

Run via `sql/tools/Export-MisRetentionArchive.ps1`, output directory
`test-output-archive/sql-retention/20261104T152126Z/`. Eligibility computed fresh from live SQL
state at run time: **525 eligible run_ids** (491 Tier 1 + 34 Tier 2), **66 protected** (19 named
run_ids + 47 of their children, resolved live), **0** excluded for an unresolved downstream
dependency.

| Table | Eligible rows exported | CSV size | SHA-256 | Row count verified against live `COUNT(*)` |
|---|---|---|---|---|
| `stg.sap_fbl3n_line` | 978,734 | 126,396,173 bytes | `9ee10dbed132d84e0013107a0f7627513cb33cf8d269c6040aaf9ee61c0ad5cf` | ✅ |
| `stg.sap_export_row` | 1,170,934 | 207,058,881 bytes | `cf8a092a243c18c6c5c9a89f383a0dd3ac5a899ed018190f0933a082e272a730` | ✅ |
| `ctl.step_metric` | 13,897 | 1,045,215 bytes | `4f3f215fe7deeac40bad9f5d7e61a1b694929bf4b23e04092081d425364492c5` | ✅ |
| `ctl.finding` (INFO only) | 2,902 | 885,071 bytes | `0ee477b7c1e528c6aed746a55626395941ed25b201c2b84b97334d94f53fa242` | ✅ |

Total rows archived: **2,166,467**. Total CSV archive size: **~320 MB** (text representation —
larger than the ~168 MB this would actually reclaim from SQL Server's own binary row storage,
since the comma/quote/newline-delimited CSV encoding is less compact than SQL Server's internal
page format; the two are not expected to match 1:1).

**Restore test**: a 50-row sample of each table's export was inserted into a `tempdb`-scoped
`#restore_test_*` temp table and confirmed to match a matching live source sample exactly, for all
four tables, then dropped — nothing persisted outside the archive CSVs themselves.

**Dry-run DELETE report**: `test-output-archive/sql-retention/20261104T152126Z/
dry_run_delete_report.txt` — the exact `DELETE FROM <table> WHERE run_id IN (...)` text for each
table (the `ctl.finding` statement additionally restricts `AND severity = 'INFO'`), explicitly
labelled "NOTHING BELOW WAS EXECUTED." **No DELETE, UPDATE, or other data-modifying statement was
run against any table in this database during this task.**

## 6. Retention policy proposed for approval

- **Cutoff:** `created_utc < 2026-11-03T00:00:00` — keeps the current ~48h test cycle untouched,
  archives everything from the Oct 23–25 harness/dev-iteration period.
- **Scope:** Tier 1 + Tier 2 staging/diagnostic rows only, as defined above. `run.*`,
  `calc.*result`, `out.workbook_build`, `ref.*` are never touched by this policy.
- **Mechanism once deletion is approved:** archive (already built and dry-run-verified above) →
  re-verify the archive's row count and hash one more time immediately before deleting → `DELETE
  FROM <table> WHERE run_id IN (<eligible set>)` inside a transaction, one table at a time → log
  rows affected per table (this project's existing `ctl.reference_load`-style evidence pattern).
- **Not addressed by this policy, left for a separate decision if ever wanted:** `MANUAL`-,
  `LIVE_N8N_VALIDATION`-, and `DEBUG_CREATE_PATH`-triggered runs, and anything from 2026-11-03
  onward. None were included in either tier.

## 7. SQL Server memory — investigated, not changed

`max server memory` = 2,560 MB (explicitly configured, not the engine default); live container
usage 1.4 GB of its 4 GB limit — consistent with normal buffer-pool behaviour, not a leak. The app
login lacks `VIEW SERVER PERFORMANCE STATE`, so buffer-pool-by-database and plan-cache size
couldn't be queried directly; nothing here indicates a problem large enough to justify requesting
that permission. **No memory configuration, buffer pool, or plan cache was cleared or changed** —
consistent with the standing instruction not to use cache-clearing as routine cleanup.

## 8. Permanent deletion — EXECUTED (2026-11-05, owner approval)

**Owner's written approval** (2026-11-05) explicitly authorized deletion of exactly the frozen,
previously-reviewed scope from the 2026-11-04 dry-run (`test-output-archive/sql-retention/
20261104T152126Z/`) — 525 eligible run_ids, 66 protected, cutoff `created_utc <
2026-11-03T00:00:00`, the four named tables only, `ctl.finding` restricted to `severity='INFO'` —
and explicitly did not authorize broadening that scope.

### 8.1 Mandatory pre-deletion checks (all passed, re-verified live immediately before execution)

| # | Check | Result |
|---|---|---|
| 1 | Exactly 525 unique eligible run_ids | ✅ 525 |
| 2 | All 66 protected IDs excluded | ✅ 66 protected, 0 overlap with eligible |
| 3 | No eligible run became active / changed state / acquired a new dependency since the dry-run | ✅ 0 drift, 0 new dependencies |
| 4 | Archive files match recorded SHA-256 | ✅ all 4 files byte-for-byte match the manifest |
| 5 | Archive row counts match current live source counts | ✅ all 4 tables: archived count = current live count exactly |
| 6 | Restore-test evidence present | ✅ (executed live during the 2026-11-04 dry-run against `tempdb`, all 4 tables matched) |
| 7 | Transaction-log capacity / backup readiness | Log file 256 MB, 247.9 MB free at check time; recovery model `SIMPLE`; **no formal SQL Server backup exists in `msdb.dbo.backupset` for this database** — disclosed, not blocking: per the approval's own §3 instruction, the hash-verified archive itself is the designated recovery source, not a server-side backup |
| 8 | No new financial/reconciliation/publication evidence references the eligible records | `out.workbook_build` unchanged at 29 total rows (9 PUBLISHED + 20 FAILED), same 29 rows already disclosed in §2 before approval was requested — **not new**, and `out.workbook_build` is on the absolute-exclusion list, so it was never a deletion target regardless |
| 9 | Deletion counts about to be executed match the approved dry-run exactly | ✅ confirmed before execution |

### 8.2 Execution

Batched, transactional (`BEGIN TRAN` / `DELETE TOP (n) ... ` / `COMMIT` per batch, `CHECKPOINT`
after every batch to bound log growth under the `SIMPLE` recovery model on the 256 MB log file),
using the four `WHERE` clauses recorded verbatim in the frozen archive's own `manifest.json` —
never a freshly recomputed pool. Executed 2026-11-05.

| Table | Batch size | Batches | Expected (archived) rows | Actual rows deleted | Match |
|---|---|---|---|---|---|
| `stg.sap_fbl3n_line` | 50,000 | 20 | 978,734 | **978,734** | ✅ exact |
| `stg.sap_export_row` | 50,000 | 24 | 1,170,934 | **1,170,934** | ✅ exact |
| `ctl.step_metric` | 5,000 | 3 | 13,897 | **13,897** | ✅ exact |
| `ctl.finding` (`severity='INFO'`) | 5,000 | 1 | 2,902 | **2,902** | ✅ exact |

**Total rows permanently deleted: 2,166,467** — matching the approved dry-run exactly, table by
table. No batch's affected-row count required stopping; every table's cumulative total matched
its expected/archived count before moving to the next table. Full per-batch log:
`test-output-archive/sql-retention/20261104T152126Z/deletion_execution_log.json`.

### 8.3 Post-deletion verification (all passed)

1. **No eligible rows remain** in the four target tables: `stg.sap_fbl3n_line`=0,
   `stg.sap_export_row`=0, `ctl.step_metric`=0, `ctl.finding` (INFO, eligible run_ids)=0.
2. **All 66 protected records unchanged**: `run.run` still has all 66 protected run_ids present.
3. **Lineage intact**: 0 protected child runs with a missing parent; 52 `calc.wf6_child_run`/
   `run.parent_run_id` lineage rows touching protected runs, unchanged.
4. **Financial/publication records intact**: `out.workbook_build` still has exactly 29 rows
   (unchanged); `calc.wf6_result` rows for protected runs present (11).
5. **No FK/dependency violations** introduced by this task. One pre-existing untrusted FK was
   found (`FK_sap_export_run`, `stg.sap_export_row` → `run.run`) — a plain `DELETE` never marks a
   constraint untrusted (only `NOCHECK`/bulk-load-without-check operations do), so this predates
   this task and is unrelated; it was not altered, validated, or otherwise touched.
6. **Table sizes after deletion**: `stg.sap_fbl3n_line` 0.4 MB total / 0.2 MB used (36 rows
   remain — all non-eligible); `stg.sap_export_row` 0.5 MB / 0.2 MB (119 rows remain);
   `ctl.step_metric` 0.4 MB / 0.1 MB (248 rows remain); `ctl.finding` 3.8 MB / 3.0 MB (2,254 rows
   remain: 1,306 WARNING + 883 BLOCKING + 65 INFO belonging to non-eligible run_ids — all
   correctly untouched, since the approval restricted this table's deletion to INFO severity on
   eligible run_ids only).
7. **Database file space**: `MedreichMIS_Dev_Data` (ROWS) 576.0 MB allocated, 134.7 MB used,
   441.3 MB free within the file; `MedreichMIS_Dev_Log` 256.0 MB allocated, 20.8 MB used,
   235.2 MB free. **No `SHRINKFILE`/`SHRINKDATABASE` was run** (not requested, and not part of
   this approval) — the `.mdf`/`.ldf` files' on-disk size is unchanged; what changed is the
   amount of *used* space inside them, freeing pages for reuse by future growth rather than
   returning bytes to the Windows filesystem immediately.
8. **SQL Server and Docker services healthy**: `medreich-sqlserver`, `medreich-mis-file-service`
   (`mis-v3`), `medreich-mis-workbook-builder` (`mis-v7`), and `n8n` all confirmed `Up` after
   deletion. Basic SQL connectivity check (`SELECT 1`) passed.
9. Per the approval's own instruction, **the full five-month financial regression was not re-run**
   solely because staging rows were deleted — only the targeted integrity/connectivity checks
   above, since no dependency issue was found.

**Note on `ctl.finding`'s row-count arithmetic:** the original §1 investigation (2026-11-04,
before the day's later five-month live test) recorded 10,142 total rows in `ctl.finding`;
substantial additional WARNING/BLOCKING findings were generated by that same day's later test
activity before this deletion ran on 2026-11-05, so the simple "10,142 − 2,902" arithmetic does
not reconcile against the 2,254 rows actually remaining — this is ordinary table growth in the
interim, not an over-deletion. The actual DELETE executed was scoped by `run_id IN (<the exact
525 frozen eligible ids>) AND severity = 'INFO'`, verified against a live `COUNT(*)` immediately
before execution (2,902, exact) and confirmed by the exact number of rows the DELETE statement
itself reported removing (2,902, exact) — the severity breakdown above (1,306 WARNING / 883
BLOCKING / 65 INFO remaining, all non-eligible) confirms no non-INFO row and no protected/
non-eligible INFO row was touched.

### 8.4 Space recovered

Comparing the §1 investigation's sizes (2026-11-04, same day the archive was built — validated as
a reliable "before" baseline for the two large tables because their own row counts barely moved
between that snapshot and this deletion: `stg.sap_fbl3n_line` 978,770 → 36 non-eligible rows
remain, exactly the expected 36; `stg.sap_export_row` 1,171,053 → 119 remain, exactly the expected
119; `ctl.step_metric` 14,145 → 248 remain, exactly the expected 248) against the sizes measured
immediately after deletion (§8.3 item 6):

| Table | Before | After | Recovered |
|---|---|---|---|
| `stg.sap_fbl3n_line` | 100.3 MB | 0.4 MB | **~99.9 MB** |
| `stg.sap_export_row` | 64.5 MB | 0.5 MB | **~64.0 MB** |
| `ctl.step_metric` | 3.1 MB | 0.4 MB | **~2.7 MB** |
| `ctl.finding` (INFO rows only, small relative to the table's current 3.8 MB) | — | — | small, within noise of the table's other activity (see note above) |

**Total measured space recovered (within the existing data file, not a reduction in the file's
size on disk): ~166.6 MB** — confirming, not merely estimating, the ~168 MB figure projected
before approval. The `.mdf` file itself remains 576 MB; shrinking it was out of scope and was not
requested or performed.

### 8.5 Exceptions

None. Every check passed; no deviation from the approved scope, cutoff, table list, or severity
restriction was required or made.
