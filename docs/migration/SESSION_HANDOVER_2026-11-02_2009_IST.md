# Session Handover — 2026-11-02, ~20:09 IST

**Scope:** resume WF-6 from the 2026-10-29 handover's one reported blocker (WF-1/WF-2
failure-recorder crash), fix it, re-run the full master orchestration, and verify independently.
Previous handover: `docs/migration/SESSION_HANDOVER_2026-10-29_2132_IST.md`.

## Result: full green live run achieved and independently SQL-verified

**Root cause #1 (not guessed — empirically isolated):** `$('Create Run + Open WF-N')`, a
cross-node reference, throws when resolved from a node reached via another node's ERROR output —
an n8n platform behaviour. Proven by a standalone, single-item WF-1 failure probe (no WF-6
involved) reproducing the identical `"Unknown run_id"` crash, and a debug probe replacing the real
SQL call with a trivial `SELECT` showing the expression resolves to the literal string
`"undefined"` in that context. **Fix:** read `$json.run_id` first (already carried forward by
every node up to the failure point); fall back to the try/catch-guarded cross-node reference only
if empty. Applied to **all five** phases' failure recorders (`n8n/build_mis_wf1.py` through
`build_mis_wf5.py`) — inspection showed WF-3/WF-4/WF-5 carried the identical one-line defect,
unexercised until now; fixing only WF-1/WF-2 as originally scoped would have reproduced the same
crash the moment any other phase's error branch fired during this very orchestration.

**Root cause #2 (found in the same investigation):** a child's own terminal multi-`EXEC` SQL node
returns multiple result-set items; without `executeOnce`, WF-6's `Record WF-N` node re-ran once
per item and fanned that multiplicity into the NEXT child's Execute Workflow call — live-confirmed
as **3 concurrent WF-2 executions** from one orchestrated call, 2 of 3 losing a race against the
shared Workbook Builder. **Fix:** `"executeOnce": true` on every `Record WF-N` node in
`n8n/build_mis_wf6.py`.

**Live verification, independent of the n8n HTTP response:**
- Isolated (no WF-6): genuine standalone failures in WF-1 and WF-2 now correctly record via
  `run.run_event` and stop cleanly; genuine standalone successes still complete exactly as before
  (unaffected).
- Full orchestration: master run **`MED-MIS-20261102-143150-e3f2d4`** — `status=REVIEW`,
  `chain_completed=True`, `failure_count=0`, `review_count=33`. All 5 children recorded exactly
  once (6 `run.run` rows total — 1 master + 5 children, zero fan-out): WF-1 PASS, WF-2 WARN,
  WF-3/4/5 PASS_WITH_WARNINGS — every figure matching that phase's own documented baseline. All 5
  lineage-linked (`parent_run_id`, 5 of 5). n8n execution `10881`, `lastNodeExecuted=Finish WF-6`.
  All 6 workflows confirmed `active=false` afterward.

**Regression:** +12 new targeted static tests (one phase-specific pair per WF-1..WF-5 asserting
the `$json.run_id`-first pattern + try/catch guard; two WF-6 tests asserting `executeOnce` and
run_id threading). Full suite: **1,405 passed, 7 skipped, 1 xfailed** (was 1,393) — zero
regression.

**Infrastructure note:** Docker Desktop was found fully stopped at session start (all 4 MIS
containers down); restarted manually, same recurring pattern this project already documents.

## What is NOT done (honestly, not rushed)

Sections 3-6 of the follow-on task (final 8-tab workbook, its Excel-COM audit, the dormant-PC
audit, publication) were **not attempted**. Reason, found by inspection before writing any code:
the approved deliverable's `PL `/`BS ` tabs have **never been produced by any phase's workbook
builder** — WF-4 writes `RAW TB`/`Budget 26-27`/`Current Month PL`/`PL INR`/`Mapping Pivot`; WF-5
writes `Current Month PL`/`Plant-wise Operating Statement`/`Plant-wise P&L`/`WF-5 Config`/
`WF-5 Review`/the 3-level pivot. This is new worksheet-generation work, not a merge of complete
artifacts, and every prior phase that generated a new tab for the first time needed multiple
real-Excel-COM-recalculation rounds to catch genuine defects (CLAUDE.md §5.4: four rounds).
Attempting it now without that discipline would mean either skipping the audit (explicitly
prohibited by the task's own instruction) or rushing it and likely reproducing exactly the class
of defect those rounds exist to catch. Full reasoning: `docs/migration/phase-8-wf6-offline.md` §14.

## Documentation updated

`docs/migration/phase-8-wf6-offline.md` (§9.x new, §12/§14 amended), `CLAUDE.md` (repo + OneDrive
mirror, now byte-identical) at the header, §5.6, §11, the pytest count, this handover row.

## Next concrete action

Build the `PL `/`BS ` tabs (new builder work) as its own offline-first phase before attempting the
8-tab merge and its Excel-COM audit — see `phase-8-wf6-offline.md` §12/§14 for the exact scope.
