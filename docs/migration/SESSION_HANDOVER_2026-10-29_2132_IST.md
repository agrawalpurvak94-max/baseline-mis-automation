# Session Handover — 2026-10-29, ~21:34 IST

**Scope of this session:** implement WF-6 (Master Orchestrator) following the project's own
offline-first → live sequence: Google source analysis, SQL coordination/reconciliation/audit
layer, an offline decision-logic oracle, a deterministic n8n master workflow, and controlled live
validation. Previous handover: `docs/migration/SESSION_HANDOVER_2026-10-29_2016_IST.md` (File
Service Output-read fix).

**Headline: the SQL layer is live-validated both ways (PASS/REVIEW and FAIL). The n8n
orchestration mechanism is proven working live — a real WF-1 child genuinely completed
end-to-end as an orchestrated sub-workflow for the first time in this project's history. A full
green live run is blocked by one disclosed, pre-existing defect in WF-1's/WF-2's OWN
failure-recorder node wiring — not a defect in WF-6 itself.** Full account:
`docs/migration/phase-8-wf6-offline.md`.

## 1. Google source and dependency-graph analysis

Read, not re-derived: `M0-Baseline/WF6_EXECUTION_FORENSICS.md` / `WF6_WORKFLOW_PROVENANCE.md` /
`WF6_NEXT_STEPS.md` (2026-10-21 read-only n8n API investigation of the EXECUTED Google WF-6,
execution 10110) + `MIS Google/phase1/wf6_logic.py` + `config/wf6-config.json` +
`docs/n8n/06-wf6-architecture.md`. Key finding carried into this phase's design: Google's own
`run_id_consistency` control was a **control-data-collection failure** (a 14-range sheet read
collapsed to 1 range, RC-1/RC-2), not a real inconsistency — and the project's own prior
recommendation (`WF6_NEXT_STEPS.md` decision C1(a)) was to build the on-prem control from SQL, not
sheet scraping, and target the parity outcome a WORKING control would give. Full writeup:
`phase-8-wf6-offline.md` §1.

## 2. What was built (real, tested, partially live-verified)

### 2.1 SQL coordination layer — LIVE-VALIDATED both ways
- `sql/migrations/V0021__mis_wf6_tables.sql`, `sql/repeatable/R__18_mis_wf6_reference_data.sql`,
  `sql/repeatable/R__19_mis_wf6_procs.sql`.
- Master run lineage reuses infrastructure that has existed, unused, since **V0002**
  (`run.run.parent_run_id`) and **V0004** (`ref.workflow_step`'s seeded `WF-6` row) — not new
  scaffolding.
- `mis.usp_wf6_record_child` re-queries each child's OWN `calc.wfN_result` row by the run_id it
  itself returned, fail-closed — the structural fix for Google's RC-1 defect.
- **Live SQL smoke test** (`tests/real_dev/Invoke-Wf6SqlSmoke.ps1`), against the REAL historical
  WF-1..WF-5 run_ids CLAUDE.md §5.1-5.5 documents: all 5 recorded, lineage-linked, controls all
  `ok`, Review Registry 33 rows, **final status = REVIEW** (not Google's false FAIL).
- **Live FAIL-path verification** (synthetic, since no real historical run ever failed): a
  genuine `calc.wf1_result` row inserted with `status='FAIL'`; `usp_wf6_record_child` recorded it
  THEN threw immediately (halting the chain, `chain_halted_at='WF-1'`); `usp_wf6_finish` correctly
  reported `FAIL`.

### 2.2 Offline oracle (decision logic only — WF-6 never recomputes a GL figure)
- `services/mis_workbook_builder/mis_wf6_orchestrator.py` — status normalisation, ordering rules,
  the control ledger, the PASS/REVIEW/FAIL ladder.
- `tests/test_mis_wf6_orchestrator.py` — **34 passed**, including a test that reproduces the exact
  verdict sequence the live SQL smoke test independently produced.

### 2.3 n8n master workflow
- `n8n/build_mis_wf6.py` (generator) → `n8n/workflows/MIS-WF-6 - Master Orchestrator.json`,
  **17 nodes** (disclosed departure from the 10-12 target, per the task's own instruction not to
  evade the count by hiding processing or omitting error handling).
- `tests/test_mis_wf6_workflow_static.py` — **29 passed**.
- Failure propagation needs NO separate IF-gate node per child: `usp_wf6_record_child` throws
  immediately on the CURRENT child's own FAIL verdict, so the existing
  `onError → failure recorder → stopAndError` convention is sufficient.

### 2.4 One disclosed, additive SQL exception
`usp_wf1_finish`/`usp_wf2_finish`/`usp_wf3_finish`/`usp_wf4_finish` never returned their own
`run_id` in their terminal SELECT (only WF-5's did) — without it WF-6 cannot identify which result
row an Execute-Workflow call produced. Fixed by adding `run_id = @run_id` as one new column to
each — purely additive, verified offline (zero regression) and live (identical statuses/figures
on real historical runs; `Invoke-Wf3SqlSmoke.ps1`/`Invoke-Wf4SqlSmoke.ps1` re-run end to end).

## 3. Live n8n validation — real progress across three attempts, not yet a full green run

| Attempt | What happened | Root cause found live | Fixed |
|---|---|---|---|
| 1 | n8n refused to even ACTIVATE WF-6 | children must be activated BEFORE the parent that Execute-Workflow-calls them (reverse of every prior phase's own requirement) | `mis_wf6_live.py` activation order |
| 2 | WF-1 failed with `INPUT_REJECTED`/`FILENAME_NOT_ALLOWED` | WF-1's own trigger declares an input schema with empty-string defaults; omitted fields become `""`, not WF-1's own literal fallback | supply every field WF-1's own standalone live driver already proves correct, via `workflowInputs` |
| 3 | WF-1 genuinely completed (`PASS`, `business_validated=true`) but "no such child_run_id" | `waitForSubWorkflow` surfaces every result set a child's terminal multi-EXEC node produces as a separate item; the real run_id/status is the LAST one | `.last()`, not `.first()`, in `usp_wf6_record_child`'s two expressions |
| 4 (after all 3 fixes) | **WF-1 recorded correctly** (verdict PASS, lineage linked). Chain reached WF-2, which ALSO genuinely completed its own real pipeline (`status=WARN, business_validated=true`, exactly its documented baseline) — but WF-2's OWN `Record WF-2 Failure` node threw `"Unknown run_id"` in parallel, making the whole child report as failed | **a pre-existing, never-before-exercised defect in WF-1's/WF-2's OWN failure-recorder node wiring** — reproduced identically on a second independent attempt (fresh master run, fresh child run_ids) | **not fixed — needs owner authorisation, out of scope for this session** |

Evidence files: `test-output/live_n8n/live_wf6_*.json` (4 attempts, including the reproducibility
check). n8n workflow id `zUbVurU4ScOb9WpO`; all 5 children + WF-6 confirmed `active=false` after
every attempt (the harness's own cleanup, verified via `status`).

**Both left-over master runs** (no cleanup, no-deletion policy): `MED-MIS-20261029-155218-05eca7`
and `MED-MIS-20261029-155403-92e199`, each `status=RUNNING`, each with exactly one correctly
recorded child (WF-1, PASS).

## 4. Regression

`pytest -q --tb=short`: **1,393 passed, 7 skipped, 1 xfailed** (was 1,326 at the start of this
session's work before the File Service fix; 1,362 after that fix; 1,393 now — net +31 from this
session's own new tests, zero regression at every checkpoint along the way).

## 5. Documentation

New: `docs/migration/phase-8-wf6-offline.md` (primary account, all 13 task sections addressed,
including the explicit "what remains" §12). Amended: `docs/migration/mis-workbook-builder-inventory.md`,
`docs/migration/wf6-dormant-profit-centre-audit-requirement.md` (recording hook now live, content
logic still correctly not built). `CLAUDE.md` updated at the header, new §5.6, §4 (SQL state
table), §6 (node-budget rules), §8 (constraints — disclosed exception), §9 (key commands), §10
(reading table), §11 (next concrete action) — repo and OneDrive mirror now byte-identical.

## 6. What is explicitly NOT done (disclosed, not glossed over)

1. WF-1's/WF-2's own failure-recorder defect — not fixed (needs owner authorisation).
2. A full green live run of the complete WF-1→WF-5 chain through WF-6 — not achieved.
3. WF-3/WF-4/WF-5 have never been reached via orchestration — unknown whether they share any
   equivalent latent risk.
4. The final merged customer workbook (WF-4 + WF-5's own sheets into the approved 8-tab, Trial-2-
   matching deliverable) — not built.
5. A real-Excel-COM formula/pivot-refresh audit of that merged file — not performed (there is no
   merged file yet).
6. The dormant/disputed-profit-centre audit's own content logic — not implemented (its SQL
   recording hook exists and correctly refuses to run before a terminal status).
7. OQ-P2-02 — still an open owner/Finance decision, unaffected by this session.

## 7. Next concrete action

Per `CLAUDE.md` §11: get owner authorisation for item 6.1 above (the WF-1/WF-2 failure-recorder
fix), since it is the single blocker between the current state and a full green live WF-6 run; the
orchestration mechanism itself, and both real child pipelines it has so far reached, are already
proven correct.
