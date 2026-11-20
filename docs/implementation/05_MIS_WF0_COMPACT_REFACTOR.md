# 05 — Compact MIS WF-0.1 / WF-0.2 (orchestration refactor, DL-034)

Status: **IMPLEMENTED and VALIDATED** — offline (SQL on the real 2026-08 data, full pytest suite) and live in n8n on the real data. Prepared as **separate, inactive** workflows;
the validated 43 / 47-node workflows and the OPMIS wrappers are untouched. Not committed, not pushed. Nothing in Inventory was changed.
Date: 2026-10-24. Evidence: `test-output/evidence/mis_wf0_refactor/20261024T174412/` (pinned by `tests/test_mis_wf0_v2_evidence.py`).

This is an orchestration refactor. No business rule, calculation, classification, tolerance or file contract changed.

## 1. Why the workflows had 43 / 47 nodes (inventory, `inventory_before_wf0*.md`)

| Cause | v1 nodes it cost |
|---|---|
| The same intake pipeline written out per file (FBL3N, KE5Z, RAW TB): Read / Intake / Verify identity / Register / Batches / Split / Stage / Verify staged | 8 × 3 = 24 |
| One IF per input check that SQL already decides (period, mode, files present, run released, needs processing, already published, workbook built / valid / name free / uploaded / published) | 14 |
| Pass-through result nodes (one Set per outcome) + the stop node of each branch | 10 |
| Separate nodes for steps that are one cohesive SQL unit (plan → begin → stage; release → payload; check output → upload → read back → record) | 9 |
| A Code node whose only job was to carry the workbook bytes across a validation call | 1 |

(The categories overlap; the point is that almost none of these nodes made a business decision n8n owns.) 52 of the 63 SQL round trips of one real run were per-batch staging calls and per-file bookkeeping.

## 2. Architecture (unchanged rule: n8n orchestrates, SQL processes, File Service stores, Builder builds)

* **n8n** — triggers, the run request, file discovery/reading, the visible business stages, one genuine routing decision (`Route WF-0.2`), workbook build/upload calls, the single result, one central failure handler. **No Code node.**
* **SQL Server** — everything else, in stage-level procedures (`sql/repeatable/R__08_mis_compact_workflow.sql`) that **call the proven procedures** (R__03–R__07), never re-implement them:

| Procedure | Replaces (v1) | Contract |
|---|---|---|
| `mis.usp_wf01_open_submission` | Validate Input IF, Stop, 3 presence checks + IF, Open Run, Plan, Needs Processing IF, 2 result Sets | validates period / mode / classification; requires 3 files present; opens or **reuses** the run; records the submitted files; plans WF-0.1. Returns one row per SAP file to load (`RUN`), or ONE result row: `REQUEST_INVALID` / `INPUT_MISSING` (no run opened) / `ALREADY_COMPLETED` (recorded result) |
| `mis.usp_stage_input_file` | per file: Verify Identity, Register, Batches, Split, Stage (1 call per batch), Verify Staged | the bytes the builder read must be the file the run was opened with (name + sha-256); register; stage every batch; staged rows = file rows. Raises 50101–50106 |
| `mis.usp_wf01_assert_inputs_staged` | — (new guard) | raises 50107 before WF-0.1 starts unless FBL3N and KE5Z are both completely staged (see §5) |
| `mis.usp_wf01_finish_result` | Finish + gate IF + 3 result Sets | closes WF-0.1 and returns the common result row |
| `mis.usp_wf02_open` | Plan, Needs Processing IF, Released IF, Already Published IF, 2 result Sets | WF-0.1 must have released the run (else `BLOCKED`); plans WF-0.2; route `RUN` / `PUBLISH` / `DONE` |
| `mis.usp_wf02_release_and_payload` | Release Gate, Get Latest Publication, Build Output Payload | release (if still running) + builder payload + the counts the workbook must reproduce (`expected_json`) |
| `mis.usp_wf02_record_publication` | Check Existing Output IF, Get Output Metadata, Record Publication, Published? IF, Record Failed Publication, Stop | `PUBLISHED` only if builder validation passed, SQL's deterministic name was used and the File Service's stored sha-256 + size equal the built file; otherwise records `FAILED` and **raises** 50110 |

* **Workbook Builder** (`mis-v2` image = `mis-v1` + one backward-compatible feature): `POST …/build` accepts the optional header `X-Expected` (the SQL counts) and validates the built bytes against it **in the same call**; a mismatch is `422 EXPECTATION_MISMATCH` and no workbook is returned. This replaced the separate Validate call and its bytes round trip. `…/validate` still exists unchanged.
* **File Service** — unchanged. Its `PUT` answer (201 + sha-256 and size of the *stored* file; 409 if the name exists) replaces the separate pre-check and read-back calls.

Small, additive SQL support (V0008): `run.run_submission_file` (the three files a run was opened with) and `run.run.submission_label` (optional, part of the submission key; empty = identical files reuse the run, as before; non-empty = a deliberate, recorded re-processing). Re-run of the SQL function work in this session (DL-032) is preserved.

## 3. Final node-by-node sequence

**MIS-WF-0.1 v2 — SAP Input Processing — 18 nodes** (id `Lq18gKs2PcinTx7t`, inactive)

| # | Node | Purpose |
|---|---|---|
| 1 | When Executed by Another Workflow | trigger (WF-0.2 / orchestrator) with `{period, mode, data_classification[, submission_label]}`, nothing defaulted |
| 2 | Manual Trigger (non-production) | manual run with the defaults written in the config node (2026-08, TEST, REAL_DEV) |
| 3 | Load WF-0.1 Config | request + endpoints + the three file names `MIS_<KIND>_<period>.xlsx` |
| 4 | Split Input Files | one item per input file |
| 5 | Get Input File Metadata | File Service metadata (status, size, sha-256) per file; 404 = missing, judged by SQL |
| 6 | Open Submission | SQL: validate, open/reuse run, plan |
| 7 | Submission Accepted? | genuine branch: load the SAP files, or return SQL's result row |
| 8 | Read SAP Input | download FBL3N and KE5Z |
| 9 | Intake SAP Input | Builder intake (one sheet, key header of its kind, file name for the period) |
| 10 | Stage SAP Input | SQL: identity, register, stage, count check |
| 11 | Clean + Validate FBL3N | guard + begin WF-0.1 (n8n execution id) + original stage |
| 12 | Clean + Validate KE5Z | original stage |
| 13 | Validate Rows + Run Context | original stage |
| 14 | Aggregate + Build Clean Source | original aggregate + D-095 source selection |
| 15 | Finish WF-0.1 | close WF-0.1, common result row (business FAIL is returned, not thrown) |
| 16 | WF-0.1 Result | the single result (every path) |
| 17 | Record WF-0.1 Failure | central failure handler (§5) |
| 18 | Stop: WF-0.1 failed | the execution ends in error — never a success |

**MIS-WF-0.2 v2 — RAW TB Build, Reconciliation & Release — 19 nodes** (id `k2J4ivO1Cp1VU26x`, inactive)

| # | Node | Purpose |
|---|---|---|
| 1–2 | When Executed by Another Workflow / Manual Trigger | triggers |
| 3 | Load WF-0.2 Config | request + endpoints |
| 4 | Run WF-0.1 | runs MIS-WF-0.1 v2 for the same request |
| 5 | Open WF-0.2 | SQL: WF-0.1 released? plan WF-0.2; route |
| 6 | Route WF-0.2 | RUN / PUBLISH / DONE (+ fallback to the failure handler) |
| 7–9 | Read RAW TB, Intake RAW TB, Stage RAW TB | RAW TB in, same contract as the SAP files |
| 10 | Clean + Validate RAW TB | begin WF-0.2 (n8n execution id) + original stage (Nature correction, e.g. GL 3111300) |
| 11 | Validate Aggregated Source + Build Lookup | original stage (source-location exceptions, e.g. GL 7401000) |
| 12 | Enrich RAW TB + Reconcile | original stage: K, M, N:AB, AC within INR 100 |
| 13 | Release Gate + Build Output Payload | release decision + builder payload + expected counts |
| 14 | Build + Validate Workbook | Builder: build, self-validate, validate against the SQL counts |
| 15 | Upload Workbook | File Service PUT, never overwrites |
| 16 | Record Publication | SQL: verified `PUBLISHED`, or `FAILED` + raise |
| 17 | WF-0.2 Result | the single result |
| 18–19 | Record WF-0.2 Failure / Stop | central failure handler |

## 4. Before / after (measured)

| | v1 | v2 |
|---|---|---|
| Nodes WF-0.1 / WF-0.2 | 43 / 47 | **18 / 19** |
| Code nodes | 1 | **0** |
| SQL round trips, one real fresh run WF-0.1 / WF-0.2 | 52 / 11 (63) | **8 / 7 (15)** |
| Of which per-batch staging calls | 41 | 0 (batches looped inside one SQL call) |
| Real-data result | 547 aggregates, 362 rows, 151/151 PASS | identical (parity: 0 differences) |
| Wall-clock, fresh run (TEST label) | 46 s | 51–59 s (3 measurements) |

**Wall-clock is NOT improved** and I do not claim it is: it is dominated by FBL3N cleaning in SQL (7–20 s for the same call on this shared SQL instance depending on load — measured 6.9 s on a quiet moment, 20.4 s under load), Builder intake (~5 s) and staging (~13–16 s), none of which changed; the v2 build adds ~2 s for validating against the SQL counts. The gains are deterministic: node count, round trips, readability, one result contract, and stricter failure semantics. Stage SAP Input is the largest n8n step (≈15 s for 35,793 + 4,270 rows in 41 batches, now inside SQL).

## 5. Failure behaviour (what changed and why)

* Every stage has an **error output wired to one central handler** (`Record WF-0.x Failure` → `Stop`). A technical failure while a step is RUNNING closes it as FAIL and marks the run `FAILED_TECHNICAL` (the next submission opens a fresh run); a failure before a step started (read, intake, staging) is only an event and **the same submission can be retried**. A timeout, a service error or an invalid workbook is an error output → failure handler → the execution ends in error; there is no path to `WF-0.x Result`.
* The failure record carries the error output of **every stage that ran** (not only the item that reached the handler).
* **Defect found and fixed during this refactor (parallel items):** FBL3N and KE5Z are two items of one chain, so when one fails the other continues. In the first live test a wrong-kind FBL3N made KE5Z stage, WF-0.1 start with FBL3N missing and the run end as `FAILED_BUSINESS` — still never a success, but a transient failure would have left an unretryable run. `mis.usp_wf01_assert_inputs_staged` (same SQL batch as the first stage) now raises before WF-0.1 starts unless both files are completely staged. Proven offline (`guard raised before any step was started`, `same submission is retryable`) and live (D7/D8: run stays `CREATED`, 0 steps, error recorded with `HTTP 422 | … INTAKE_FAILED` plus the guard text, retry reproduces it).
* Outcomes that are not exceptions are **results with `status FAIL / proceed false`**: `REQUEST_INVALID`, `INPUT_MISSING`, `BLOCKED`, and a WF-0.2 business FAIL (`RAW TB NOT released`). Behaviour change vs v1: v1 stopped with an n8n error on an invalid request; v2 returns a FAIL result (HTTP 200 from the harness) and opens no run. Both are "not a success"; a caller must read `status` / `proceed`.

## 6. Validation evidence

| Check | Result |
|---|---|
| Backup of v1 (hashes) | `backup/SHA256SUMS.txt`; repo v1 files unchanged since (test) |
| Static structure of v2 (links, roots/leaves, budget 15–20, determinism, no Code node, every call is an existing `mis.usp_*`, DML-free, literals escaped, expressions balanced, failure never reaches a result, publication only via Build → Upload → Record, stage order = `usp_wf01_run` / `usp_wf02_run`, begin_step carries the n8n execution id, guard before begin_step) | 23 tests pass |
| Credentials / endpoints | only `Medreich MIS — Dev`, `Medreich MIS File Service API Key`, `Medreich MIS Workbook Builder API Key`; endpoints `medreich-mis-file-service` / `medreich-mis-workbook-builder` on `mis-net`; the SQL credential's 600,000 ms Request Timeout is as set by the owner — no credential was touched |
| Builder live contract (mis-v2) | 31/31 incl. `X-Expected` accepted / mismatch 422 / malformed 400 |
| SQL suite after the final SQL objects | parity 15 + 13 cases 0 differences; contract tests 38 + 18; `wf0_sql/20261024T181609` OVERALL PASS |
| Offline SQL proof of the compact calls, real 2026-08 (`offline_sql_final`) | payload identical to the validated one except the run id; parity vs oracle and original JS: 0 differences; duplicates, publish route, 10 negative paths (bad label, wrong file, non-JSON intake, missing guard file, unverified upload, 409, name mismatch, builder not validated, BLOCKED, failed publications never count) all pass |
| **Full suite** | **800 passed, 7 skipped (Excel integration NOT_RUN — pre-existing), 1 xfailed (pre-existing known gap)** |
| Live n8n, definitive run `live_v2_def.json` | D1 fresh 2026-08: PROCESSED, PASS, 362 / 151 of 151, published + verified, run `MED-MIS-20261024-181126-e4fd86` (n8n executions 10538/10539 on the step rows); D2 duplicate → `ALREADY_PUBLISHED` same sha; D3 WF-0.1 duplicate → `ALREADY_COMPLETED`; D4 a v1-validated run → `ALREADY_PUBLISHED`; D5 invalid period → `BLOCKED` FAIL, no run; D6 missing inputs → `INPUT_MISSING` FAIL naming 3 files, no run; D7/D8 wrong file kind → execution error, retryable; D9 invalid mode → `REQUEST_INVALID` |
| Parity of the live run | SQL vs oracle vs original JavaScript: 0 differences (547 aggregates, 547 plant cells, 362 rows, K/M/AC, recon status) |
| Excel (build 20430) recalculation of the v2-published workbook | 362 rows, 5,430 plant cells, every formula = template, every value = SQL, 0 error cells |
| Historical regression on the v2 workbook | GL 3111300 Nature BS → PL (INFO), K −211,873.20, PASS; GL 7401000 source-location exception accepted, K 1,726,797.33 over 5 profit centres, PASS |
| Idempotency / lineage | duplicate submissions reuse the run (`submission_key`, optional `submission_label`); staging idempotent; every step row carries the n8n execution id; `out.workbook_build` CHECK enforces verified publication |
| Not exercised live | a genuine SQL / HTTP **timeout** (statically: every stage has the error output → handler; live evidence of the first v1 timeout in DL-032) and a Builder container outage |

## 7. Names and IDs

| Object | Name | n8n id | State |
|---|---|---|---|
| new | `MIS-WF-0.1 v2 - SAP Input Processing` | `Lq18gKs2PcinTx7t` | inactive |
| new | `MIS-WF-0.2 v2 - RAW TB Build, Reconciliation & Release` | `k2J4ivO1Cp1VU26x` | inactive |
| kept (validated) | `MIS-WF-0.1 - SAP Input Processing` / `MIS-WF-0.2 - …` (43 / 47 nodes) | `hAIHbqt4cjduuBja` / `NBnYBpCp4oU1cWX6` | inactive, untouched |
| kept | `OPMIS-WF-0.1` / `OPMIS-WF-0.2` | — | inactive, untouched |
| Docker | image `medreich-workbook-builder:mis-v2` (container `medreich-mis-workbook-builder` recreated from it); `mis-v1` image kept | | running |

Generator: `n8n/build_mis_wf0_v2.py` (deterministic). Live driver: `tests/live_n8n/mis_wf0_live.py --gen v2 {import|update|run}`.

## 8. Remaining limitations

1. **Cutover is not done.** v1 and v2 coexist, both inactive. Switching the "official" workflow to v2 (and retiring v1) is a decision for the owner; nothing is scheduled.
2. A `PRODUCTION`-mode run is still refused while `nature_mismatch_severity` is unset (DL-028); not changed.
3. `Intake`'s `WRONG_FILE_KIND` text is not surfaced by n8n (it shows `HTTP 422 … INTAKE_FAILED`); the builder log has the reason.
4. The two SAP files being parallel items is what the guard protects; adding a third parallel input later needs the guard extended (a test pins FBL3N + KE5Z).
5. Wall-clock is unchanged (see §4); further speed-up would have to come from SQL (FBL3N clean) or the intake, not from orchestration.
