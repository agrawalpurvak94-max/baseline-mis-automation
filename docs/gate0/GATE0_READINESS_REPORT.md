# Gate 0 — Repository and Baseline Verification: Readiness Report

**Date:** 2026-10-22 (inspection 19:40–19:55 IST) · **Scope:** Gate 0 only. Read-only inspection; no Docker, SQL Server, n8n, workbook, credential or protected resource was changed. Evidence: `test-output\evidence\gate0\20261022T194911\` (new directory).

## 1. What was inspected
Isolated repository tree and Git state · existing design set (`docs/design/00–10`, copies of the approved parent design) · Spike 0 evidence and scripts · Spike 1 readiness assessment, fixtures and image-extraction evidence · parent repository status (read-only) · Docker state of the shared SQL container (config, stats, log lines) · host memory · Excel processes.
Confirmed: **no existing MIS implementation exists** to overwrite — no SQL objects, workflows, services or tests directory; the repository contains design documents, Spike 0/1 prototypes and synthetic fixtures only.

## 2. Verified environment (read-only)
| Item | Observed | Method |
|---|---|---|
| Standalone repo | branch `main`, **0 commits**, no remote, 4 untracked paths (`.gitignore`, `docs/`, `spike0/`, `spike1_prep/`) | `git status`, `rev-list` |
| Parent repo | HEAD `473f99b`, branch `master`, **132** status entries — identical to every earlier baseline | `git --no-optional-locks` |
| `medreich-sqlserver` | running since 13:15:48 UTC, **0 restarts, OOMKilled=false**, image `mssql/server:2022-latest`, `127.0.0.1:14331→1433`, volume `medreich-sql-data`, **memory cap 4 GiB** (swap 4 GiB), live use **1.252 GiB (31 %)** | `docker inspect`, `docker stats` |
| SQL memory setting | log: `max server memory (MB)` changed `2147483647 → 2560` at 14:12:23 UTC. **Run value unverified** (the log shows the "changed … run RECONFIGURE" notice only) | SQL error log |
| Databases | only `MedreichInventoryDev` + system DBs have ever started; **no `MedreichMIS*` database exists** | error log |
| SQL login observations | `sa` failed from the shared n8n container (172.17.0.2) at 14:13:27 UTC; `wf1_app` failed earlier — **not MIS actions**; recorded as an informational security observation (Q-017) | error log |
| Host memory | Available MB (6 samples/50 s): 2861, 2894, 2910, 2922, 2926, 2893 → **min 2,861**; commit 63 %; `vmmemWSL` 1.67 GB; `.wslconfig` 10 GB | counters |
| Docker engine | 9 containers, 4 running (Inventory SQL, builder, file service; shared n8n); engine memory 9.71 GiB | `docker info` |
| Excel | one process (PID 17588, user's, started 19:01:17) — untouched | `Get-Process` |
| Baseline | 14 of 15 sections identical to the last baseline; `parent_repo_tree` differs only by two Inventory-forensics files changed at 13:56 UTC by other work | `baseline_GATE0.json` vs `baseline_POST_spike1_prep.json` |
| Workspace hash manifest | 86 files, manifest SHA-256 prefix `CCF1016F7FBAEB29` | `workspace_hashes.csv` |
**Disclosure:** one read-only `docker exec medreich-sqlserver date -u` was issued against the Inventory-owned container to read its clock. It changed nothing, but it was a protected resource and will not be repeated without approval.
**What could NOT be verified read-only:** the live database list, SQL configuration run values and database states (they require an authenticated login; the only credentials in existence are Inventory-owned and were not read or used).

## 3. Memory preflight (Spike 1 assessment §1) — **NOT MET**
Gate (written for a *new* 2 GiB container): min(Available) ≥ 3,000 MB. Measured min **2,861 MB → fails by 139 MB**. Because the plan has since changed to reuse the already-running instance (no new container), the incremental worst case is smaller; a recomputed threshold of ≈ **2,300 MB** would pass. I did **not** relax the gate unilaterally: **Q-012** asks the owner which threshold governs. Until decided, **do not start SQL writes**.

## 4. Reconciliation of files against the decisions in the master prompt
| # | Conflict / staleness | Resolution needed |
|---|---|---|
| S-1 | `docs/spike1/SPIKE1_READINESS_ASSESSMENT.md` §7 plans a **new** container (`--network none`, new volume, wrapper entrypoint). The master prompt reuses the **existing shared** instance. The wrapper-entrypoint credential design cannot apply to a container we do not control | supersede §7 with a shared-instance plan (Gate 1); keep §1–§5 (still valid) |
| S-2 | Design 03 says SQL version/edition/auth "unknown" | now known: 2022 Developer 16.0.4305.5, 4 GiB cap, `max server memory` 2560 MB, shared |
| S-3 | **No MIS-owned SQL client or admin path**: no host `sqlcmd`/ODBC/pymssql; `sa` is Inventory's | Q-011 (blocks Gate 1 writes) |
| S-4 | Parent design files **11, 12, 13** (sheet-name proposal, filename-convention finding, audit-tab proposal, Nature policy `NATURE-1`, residual analysis, spike plan) are **not in this repo** (approved-copy rule) but several requirements depend on them | Q-015 |
| S-5 | Design 05 §3.2 treats `MIS Report For "Month-Year"` as a worksheet pattern; evidence shows a literal `"` is illegal in Windows file names; filename-vs-tab undecided | Q-002 |
| S-6 | Design 04 uses OPMIS-WF-0.1…6/R/99; the master prompt lists WF-0…WF-5 + WF-Error | Q-014 |
| S-7 | Design 05 allows the builder as an HTTP service; the master prompt requires desktop Excel ⇒ **Windows host process**, not a Linux container | Q-016 |
| S-8 | Design 08 still lists Gate 3/Spike items as "not authorised"/"M1 requests unsent" | superseded by later approvals; refresh at Gate 2 |
| S-9 | Parent `On-Prem MIS/10_EVIDENCE_AND_VALIDATION_REGISTER.md` is the Google-era register; this repo has none | `docs/decision-log.md` + `docs/requirements-register.md` now started |
Missing living documents (11 of 12; created when their content exists, not as empty stubs): business-rules, source-to-target-mapping, workbook-formula-inventory, reconciliation-matrix, architecture, test-strategy, deployment-runbook, rollback-runbook, acceptance-report. Their content already exists in design 02/01+03/10+05/07/04+06/09/— and will be consolidated at Gate 2/3 without duplicating competing versions. Created now: `requirements-register.md`, `open-questions.md`, `decision-log.md`.

## 5. Traceability
The requirements-to-evidence matrix is `docs/requirements-register.md` (R-001…R-037, R-S0-1…8, R-E01…07). Summary (counted from the register): **0 PRODUCTION_APPROVED · 4 VERIFIED (R-009, R-034, R-035, R-036: boundary/evidence rules) + 2 VERIFIED limitations (R-037, R-S0-8) · 3 PROTOTYPED (R-004, R-006, R-007) + R-019 designed-and-prototyped · 7 DESIGNED (R-001/002/003/005/008/013/014) + 1 PARTIAL (R-018) · 8 BLOCKED_PENDING_APPROVAL (R-010/011/012/015/016/017/020/030) · 2 NOT_STARTED (R-031, R-033) · memory preflight R-032 NOT MET · Spike 0 regression tests R-S0-1…7 NOT_STARTED · engineering-standard rules R-E01…07 NOT_STARTED.**

## 6. Ordered execution backlog (from Gate 0)
**Can proceed without approval (offline, synthetic, no environment change):**
1. B-1 Build `tests/` regression suite for R-S0-1…8 using the Spike 0 fixtures/detectors (pure Python; Excel-dependent cases marked `NOT_RUN` unless Excel is allowed) — *smallest useful offline step*.
2. B-2 Footprint rule table per pivot shape from Spike 0 data (resolves R-S0-6 in documentation).
3. B-3 Draft SQL DDL/procedures as **files only** for `MedreichMIS_Dev` (staging, run/control tables, FX-A…D prototypes) — not executed.
4. B-4 Write the shared-instance Spike 1 plan (supersede S-1) and a read-only-then-write SQL access protocol.
5. B-5 Consolidate business-rule, mapping, formula-inventory and reconciliation documents from design 01/02/10 (no new decisions).
**Needs a decision before it can start:** Q-011 (SQL admin path) and Q-012 (memory threshold) → Gate 1; Q-001…Q-010 → Gate 2; Q-014/Q-016 → Gate 3.
**Order:** B-1 → B-4 → (decisions Q-011/Q-012) → Gate 1 execution → Gate 2 decisions → B-3/B-5 in parallel → Gate 3 build → Gate 4 → Gate 5.

## 7. Gate decisions
| Gate | Status |
|---|---|
| **Gate 0** | **COMPLETE** — readiness established; no silent overwrites; baseline and hashes recorded |
| **Gate 1 (SQL Spike 1)** | **NO-GO now.** Blockers: memory preflight not met (Q-012) and no approved MIS SQL admin/client path (Q-011). Offline preparation (B-1, B-4) can proceed |
| Gate 2 | open — ten business decisions outstanding (none invented) |
| Gates 3–5 | not started; production readiness **not** claimed |

## 8. Smallest next safe action
**Do now (no approval needed): B-1 — the offline Spike 0 regression suite (`repo/tests`, synthetic data, pure Python, Excel-dependent cases `NOT_RUN`), then B-4.** 
**Needs your answer to unblock Gate 1:** (1) Q-012 — which memory threshold governs for the shared instance (3,000 MB, or ≈ 2,300 MB with the recomputed derivation), and (2) Q-011 — how a one-time sysadmin action to create `MedreichMIS_Dev` and a least-privilege MIS login is to be performed (owner-run reviewed script vs one-time credential via an approved channel vs a separate MIS instance), and which SQL client path may be used (a new MIS-owned client vs `docker exec` into the Inventory container).

---
## Addendum A (2026-10-22) — offline regression suite (backlog B-1) executed; B-3 partially advanced
*(Sections 1–8 above are the Gate 0 record and are intentionally left unedited; where they differ, this addendum is newer.)*
- **B-1 DONE (offline):** `repo/tests` + `repo/mis_checks` — **230 passed · 7 NOT_RUN (live Excel) · 1 strict xfail (`bin/diag_open.ps1` known gap) · 0 failed** (run `test-output/regression/runs/20261022T204154_20216`, console `console_20261022T204153.txt`). R-S0-1…8 are now *COVERED (offline)*; the traceability sentence in §5 ("R-S0-1…7 NOT_STARTED") is superseded. Details, per-finding coverage and gaps G-1…G-10: `docs/regression/SPIKE0_REGRESSION_SUITE.md`.
- **What this does NOT show:** no Excel-dependent test was run; model/recorded-evidence tests are not Excel validation. Nothing was executed against SQL, Docker or the network.
- **B-3 (SQL as files only):** a review-only bootstrap + teardown draft exists in `repo/sql/draft/` (never executed; text lint passes). No DDL for tables/procedures was written.
- **Gate decisions unchanged:** Gate 0 COMPLETE · **Gate 1 NO-GO** · **Q-012 NO-GO** (memory min 2,861 MB < 3,000 MB; no new measurement, no evidence-based decision to change it) · **Q-011 BLOCKED** (SQL access method not approved) · Gate 2 open · Gates 3–5 not started.
- **Isolation re-check:** parent repository HEAD `473f99b` and 132 status entries unchanged; parent `phase1\__pycache__` unchanged (asserted in the suite); the MIS repo still has 0 commits and no remote.
- **Next safe action:** B-4 (shared-instance Spike 1 plan / read-only SQL access protocol) and owner review of `repo/sql/draft/` + answers to Q-011/Q-012.

