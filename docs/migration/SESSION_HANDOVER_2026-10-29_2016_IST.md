# Session Handover — 2026-10-29, ~20:20 IST

**Scope of this session:** fix the File Service `Output`-zone read-back gap WF-5's own live run
disclosed (`phase-7-wf5-offline.md` §2), document it, and record (but not implement) a future WF-6
post-run dormant/disputed-profit-centre audit requirement. No SQL, no n8n workflow JSON, no
Python builder code was touched. Previous handover: `SESSION_HANDOVER_2026-10-29_0100_IST.md`
(WF-5 live validation).

## 1. What was done

### 1.1 File Service Output-read fix — DONE, live-verified

- **Root cause found:** the File Service's router (`services/mis_file_service/server.js`,
  recovered from inside the already-running `medreich-mis-file-service` container via `docker cp`
  — its source had never been committed to any repo) had a `GET` content route for `Input` but
  never for `Output`; only `PUT` (publish) and `GET .../metadata` existed for `Output`. Full
  account: `docs/migration/file-service-output-read.md` §1.
- **Fix:** one new router branch, `GET /files/output/:name`, calling the same
  `resolveSafeTarget`/streaming logic the `Input` route already used, scoped to the fixed
  `OUTPUT_DIR` constant exactly as `Input`'s route is scoped to `INPUT_DIR`. Same auth
  (`X-API-Key`, required), same error codes, same response shape as every other route — no new
  conventions invented. Detail: §2 of the same doc.
- **Isolation finding, acted on:** `medreich-file-service:local` is a SHARED image tag — also
  referenced by Inventory Automation's own (non-`mis`-prefixed) file-service containers
  (`medreich-file-service`, `-v2`, `-v3`). The fix therefore built a **new, MIS-only tag**
  (`medreich-file-service:mis-v2`, via an overlay Dockerfile FROM the existing `:local` image) and
  never rebuilt, retagged, or otherwise touched `:local` or any Inventory container. The prior
  `medreich-mis-file-service` container was renamed to
  `medreich-mis-file-service-local-rollback` (stopped, preserved) rather than deleted. Detail: §3.
- **Verification:**
  - Offline, no Docker: `services/mis_file_service/test/server.test.js` (new) —
    **26 passed, 0 failed** (`node --test test/*.test.js`).
  - Live, real container + real filesystem: the pre-existing contract test
    `tests/live_services/mis_file_service_live.py` (unmodified) — **28 passed, 0 failed**
    (confirms nothing regressed, including cross-project isolation checks). The new
    `tests/live_services/mis_file_service_output_read_live.py` — **14 passed, 0 failed**,
    SHA-256-confirmed round trip (upload → download → metadata → host-filesystem copy, all four
    agreeing: `9f05ea94...30c7f82`).
  - Full offline suite: `pytest -q --tb=short` — **1,326 passed, 7 skipped, 1 xfailed** — unchanged
    from the pre-fix baseline (expected: this change is additive-only, touches no SQL/n8n/builder
    code).
  - `medreich-mis-workbook-builder` was found stopped at session start (same recurring
    Docker-Desktop-restart pattern already documented for WF-4/WF-5) and was restarted; its
    `/healthz` reports normally. No builder code changed.
- **Documentation:** new `docs/migration/file-service-output-read.md` (primary account — root
  cause, route contract, auth/containment, full evidence, remaining WF-6 prerequisites); amended
  `docs/migration/phase-7-wf5-offline.md` §2/§8 (gap marked RESOLVED, pointer added, WF-5's own
  historical run left unchanged as valid evidence of how it actually ran); amended
  `docs/migration/mis-workbook-builder-inventory.md` (capability now available to any phase);
  `CLAUDE.md` (this repo + its OneDrive mirror, now byte-identical) updated at the header, §5.5,
  §6, §8, §9, §10, §11.

### 1.2 WF-6 dormant/disputed-profit-centre audit — requirement recorded, NOT implemented

Per the task's explicit instruction, no SQL/builder/n8n code was written for this. New doc:
`docs/migration/wf6-dormant-profit-centre-audit-requirement.md` — specifies the trigger (after a
future WF-6 run reaches a terminal state and publishes its final output), the authority (whatever
mapping authority that WF-6 run actually used — currently BS_PL_WORKBOOK per the resolved
OQ-P2-01), the required fields (profit centre, GL, source/output values, net + individual
variances, source workbook/run IDs, disposition, evidence/business-disposition-required flags),
and the already-measured ₹6,448.87 / profit-centres-1150-and-1799 finding (OQ-P2-02) as a
verification target for that future report's own test suite — explicitly NOT a hardcoded
assumption about what any future discrepancy will look like.

## 2. What changed on disk / in Docker (full list)

| Item | Change |
|---|---|
| `services/mis_file_service/server.js` | new (recovered + patched) |
| `services/mis_file_service/package.json` | new (recovered) |
| `services/mis_file_service/Dockerfile.mis-overlay` | new |
| `services/mis_file_service/test/server.test.js` | new, 26 tests |
| `tests/live_services/mis_file_service_output_read_live.py` | new, 14 live checks |
| `deploy/Start-MisServices.ps1` | file-service tag `local` → `mis-v2`; cutover documented in header |
| `docs/migration/file-service-output-read.md` | new |
| `docs/migration/wf6-dormant-profit-centre-audit-requirement.md` | new |
| `docs/migration/phase-7-wf5-offline.md` | amended (§2, §8) |
| `docs/migration/mis-workbook-builder-inventory.md` | amended |
| `CLAUDE.md` (repo + OneDrive mirror) | amended, now byte-identical |
| Docker image `medreich-file-service:mis-v2` | new, built from overlay Dockerfile |
| Docker container `medreich-mis-file-service` | recreated from `mis-v2` |
| Docker container `medreich-mis-file-service-local-rollback` | new name for the prior container (stopped, preserved) |
| Docker container `medreich-mis-workbook-builder` | restarted (found stopped, unrelated to this fix) |

**Not touched, verified:** `medreich-file-service:local`; `medreich-file-service` /
`medreich-file-service-v2` / `medreich-file-service-v3` (Inventory's own containers);
`medreich-workbook-builder-ih` and any other Inventory-labeled container; any SQL migration; any
n8n workflow JSON; any `services/mis_workbook_builder/*.py`. No commit, no push.

## 3. Genuinely remaining (not done this session, not claimed done)

1. **No n8n node has exercised the new `GET /files/output/:name` route live.** This was a
   service-layer fix only. A future WF-6 build still needs its own HTTP Request node wired to it
   and its own controlled live n8n test, per the project's offline-first → live gate.
2. **OQ-P2-02** (the five "dormant" units) is still an open owner/Finance decision — unaffected by
   this session, still blocks only WF-6's final report CONTENT (not any technical gate).
3. **The WF-6 dormant-profit-centre audit report itself does not exist** — §1.2 above is a
   specification only, written explicitly not to be built until after a real WF-6 run.
4. **No inter-workflow wiring exists yet** between WF-1…WF-6 — unaffected by this session beyond
   removing the one infrastructure blocker the WF-4→WF-5 (and future WF-6) edge previously had.
5. **OQ-P1-02, OQ-P1-05, OQ-P3-05, OQ-V-1** — unaffected, unchanged, see `CLAUDE.md` §7.

## 4. Next concrete action

Unchanged from `CLAUDE.md` §11: WF-6 (Master Orchestrator) or a further report-assembly phase is
the next natural phase, using the same offline-first sequence. This session removed one genuine
infrastructure blocker for that phase (item 1 above still needs a live n8n test once that phase
exists) and recorded one new requirement for it to fulfil after it runs (§1.2).
