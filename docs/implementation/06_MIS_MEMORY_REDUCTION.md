# 06 — MIS memory reduction (DL-035)

Request: "reduce memory usage by 50%". Scope I interpreted: the memory the **MIS project itself owns** — the MIS Workbook Builder container, the MIS File Service container and the MIS
tables inside the shared SQL Server. Out of scope (not mine, not touched): the shared SQL Server instance configuration (DL-008: no server-wide change), the shared `n8n` container
(~0.6–1.0 GiB, shared with Inventory), and every Inventory container. Business logic, results and contracts are unchanged. Not committed, not pushed.
Evidence: `test-output/evidence/mis_wf0_refactor/20261024T174412/memory/` (pinned by `tests/test_memory_reduction_evidence.py`).

## 1. Result (measured)

| Component | Before | After | Change |
|---|---|---|---|
| Builder, idle resident set | 112.4 MiB | **47.3 MiB** | **−58 %** |
| Builder, peak under the real-data live suite (intake of the three real files, build, validate) | 152.9 MiB | **86.4 MiB** | −43 % |
| Builder, peak on a **year-end-sized** intake (3× the real FBL3N, 107,374 rows) | not measured | 170.2 MiB | ≥ 6× headroom under the 1 GiB cap |
| Builder, container limit | 3 GiB | **1 GiB**, no swap | −67 % |
| File Service, peak | 22.3 MiB (no limit) | 24.2 MiB, limit **128 MiB**, V8 old-space 48 MiB | not reduced (already minimal); now bounded |
| Staging dump `stg.sap_export_row` (PAGE) | 0.281 KB / row | 0.055 KB / row | **−80 %** |
| Typed lines `stg.sap_fbl3n_line` / `sap_ke5z_line` (ROW) | 0.186 / 0.165 KB / row | 0.104 / 0.088 KB / row | −44 % / −47 % |
| All MIS tables for the same data (264.6 MB at baseline) | 264.6 MB | **102.2 MB** | **−61 %** |
| **Combined MIS-owned memory** (builder peak + file service peak + table pages) | **439.8 MiB** | **212.8 MiB** | **−52 %** |

Notes on honesty of the numbers: (a) table sizes are **normalised per row** because the database kept growing with test runs while I measured (556k → 1.1M staged export rows, 32 real-data runs);
(b) the table figure is the pages' size — it is an upper bound for what SQL Server holds in its buffer pool when the tables are read; I cannot read the buffer pool directly (`VIEW SERVER STATE` is
not granted to `mis_dev_app`, correctly); (c) `docker stats` samples at ~1 s resolution, so peaks are lower bounds.

## 2. What changed

1. **Builder: one gunicorn worker** (`Dockerfile.mis`, image `medreich-workbook-builder:mis-v3`). Heavy intakes/builds are serialised per process by the existing `_HEAVY` semaphore, so the second worker
   only duplicated the resident set. `MALLOC_ARENA_MAX=2` bounds glibc's per-thread arenas. Container limit 1 GiB (no swap) — the year-end test shows ≥ 6× headroom.
2. **File Service**: limit 128 MiB (no swap), `NODE_OPTIONS=--max-old-space-size=48`. It streams files and never holds one in memory.
3. **SQL storage compression** (migrations V0009 + V0010 — storage only, no logic/key/column change): `stg.sap_export_row` PAGE; `stg.sap_fbl3n_line`, `stg.sap_ke5z_line` ROW; the small `stg`/`calc` tables PAGE.
4. **Reproducible deployment**: `deploy/Start-MisServices.ps1` recreates only the two MIS containers with these limits (secrets mounted from key files, never printed). I ran it; both services then passed their live suites.

## 3. The trade-off I measured (and the choice)

Same SQL calls on the same real run, same moment (host busy, so absolute numbers are inflated for every setting; ms, samples separated by `/`):

| Setting | tables | stage FBL3N | clean FBL3N | validate | aggregate |
|---|---|---|---|---|---|
| none | reference | 18.4 / 22.3 s | 16.1 / 19.4 s | 2.5 / 2.0 s | 0.47 / 0.38 s |
| ROW everywhere | −37 % | 21.0 / 19.7 | 17.3 / 17.4 | 2.3 / 2.8 | 0.41 / 0.48 |
| PAGE everywhere | −80 % | 21.4 / 22.6 | 23.8 / 21.9 | **6.8 / 6.5** | 1.05 / 0.83 |
| **PAGE dump + ROW lines (chosen)** | −68 % | 20.3 / 24.0 / 20.3 | 20.1 / 21.4 / 23.6 | 2.2 / 3.3 / 2.5 | 0.43 / 0.68 / 0.41 |

PAGE everywhere would have been the smallest but makes `Validate Rows` ~3× slower (the typed-lines tables are scanned repeatedly). The hybrid keeps the dominant table at −80 % and costs about
**+3–4 s per run (~5 %)** on the clean stage. A cached re-read of the heaviest call is unchanged (median 7.95 s → 7.98 s).

## 4. Wall-clock — not a memory win, and slower today

Fresh real run in n8n: 51–59 s yesterday evening → **82–88 s today** (three runs). My A/B isolates compression's share to the ~3–4 s above; the rest is host load — the machine has only ~600 MB free RAM
(`vmmemWSL` 3.8 GB, the SQL container at 3.3 of 4 GiB, browsers/IDE), and every stage got slower including ones I did not touch (Intake 5 → 7 s). I could not remove that load (it is not MIS's).

## 5. Verification

* Builder live suite 31/31 and File Service 26/26 on the script-built containers; key isolation 6/6; SQL suite parity 15 + 13 cases, contract 38 + 18 (`wf0_sql/20261025T052310`).
* Final live n8n run on the lean configuration (`live_lean_final.json`): fresh real 2026-08 PASS 362 / 151 of 151, published + verified; duplicate → `ALREADY_PUBLISHED`; WF-0.1 duplicate → `ALREADY_COMPLETED`; invalid period → `BLOCKED` FAIL; missing files → `INPUT_MISSING`; invalid mode → `REQUEST_INVALID`; wrong file kind + retry → error, run stays retryable; both workflows restored inactive.
* Parity of that run vs the oracle and the original JavaScript: 0 differences. Excel (build 20430) recalculation of its workbook: 5,430 plant cells, 0 errors.
* Full pytest: see the DL-035 entry.

## 6. Things you should know / decide

1. **The database keeps growing.** 411 runs are staged (32 real-data, many from my A/B and live tests, each ~36k FBL3N rows). That — not the compression setting — is now the main driver of MIS table memory. A retention step for the staged dumps of completed runs (the audit rows and findings would be kept) would be the next big lever; I have **not** deleted any run data. Say the word and I will propose a bounded, auditable retention procedure.
2. The shared SQL container (3.3 GiB of its 4 GiB cap) is the largest memory consumer on the host; its `max server memory` is a shared-instance setting (DL-008) I did not change.
3. The data file grew (320 → 384 MB on disk) during the rebuilds; freed space stays inside the file, so disk is unchanged and memory is what shrank. I did not shrink the file.
4. Builder idle memory rises to ~110–130 MiB after a large intake until gunicorn recycles the worker (`--max-requests 20`); it never exceeded 171 MiB in any test.

## 7. Side finding: the parent repository was reorganised (not by me)

During the final regression run on 2026-10-25 the offline real-data tests started failing because the parent's Google-Sheets MIS project (`phase1/`, `config/`, `docs/n8n/` incl. the original
WF-0.1 / WF-0.2 exports) had moved into `MIS Google/` (a new `On-Prem MIS/` folder also appeared; git shows staged renames). I did not touch the parent. I added `tests/parent_layout.py` (read-only
resolver that accepts either layout; the working workbook `RAW TB Creation/` stays at the root) and pointed the oracle scripts, `conftest.py` and the spike harnesses at it. After that: SQL suite re-run
from the new location (parity 15 + 13, contract 38 + 18, `wf0_sql/20261025T053118`) and the **full suite 815 passed, 7 skipped (Excel integration NOT_RUN, pre-existing), 1 xfailed (pre-existing)**.
If that reorganisation is unintended, nothing in this repository needs to change when it is reverted.