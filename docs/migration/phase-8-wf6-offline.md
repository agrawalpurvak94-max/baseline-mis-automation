# Phase 8 — WF-6 (Master Orchestrator)

> **AMENDMENT (2026-11-02): the §9 blocker is RESOLVED. A full green live run is now achieved and
> independently SQL-verified.** See new §9.x below for the root cause, fix, and evidence. The
> original §1-§8 text below (2026-10-29) is left unchanged as the historical record of the
> investigation that led to the fix. **Sections 3-6 of the follow-on task (final merged workbook,
> its Excel-COM audit, the dormant-PC audit, publication) remain NOT done** — see §14 (new) for
> why, honestly, rather than rushed.

**Status (2026-10-29): SQL coordination layer LIVE-VALIDATED (both the PASS/REVIEW and FAIL
terminal paths, against real historical data and a genuine synthetic failure). The n8n master
workflow is built, statically validated, and has been exercised live three times with real
progress each time — the orchestration MECHANISM itself (Execute Workflow calling real children,
FK-verified SQL adjudication, chain-order enforcement, fail-closed halting) is proven correct and
working. A full green end-to-end run is BLOCKED by one disclosed, pre-existing defect in WF-1's
and WF-2's OWN shipped failure-recording node wiring (§9) — not a defect in WF-6 itself, and not
fixed here per the explicit instruction not to unnecessarily alter validated WF-1/WF-2 beyond the
one disclosed additive change already made (§4.x). The final merged customer workbook, genuine
pivot/formula audit of that merged file, and the dormant-profit-centre audit implementation are
NOT part of this phase — see §12 "What remains."**

---

## 1. Google WF-6 source and behaviour analysis

Authoritative source: `M0-Baseline/WF6_EXECUTION_FORENSICS.md`, `WF6_WORKFLOW_PROVENANCE.md`,
`WF6_NEXT_STEPS.md` (2026-10-21, read-only n8n API investigation of the EXECUTED Google WF-6,
workflow id `uFfe6CNEK7r39KNS`, execution 10110) plus `MIS Google/phase1/wf6_logic.py`,
`config/wf6-config.json`, `docs/n8n/06-wf6-architecture.md`. Full detail already captured in those
files; summary of what shaped this phase's design:

- **The dependency graph** (§2 below) is exactly Google's: WF-6 mints one run identity, calls
  WF-1→WF-2→WF-3→WF-4→WF-5 in strict order via Execute Workflow, aggregates each child's own
  terminal Result, runs independent cross-workflow controls, builds a Review Registry, and decides
  one PASS/REVIEW/FAIL verdict. WF-6 never recomputes a financial figure.
- **The one real Google defect found (RC-1, forensics §6):** the EXECUTED WF-6's own
  `run_id_consistency` control is a **control-data-collection failure, not a run-ID inconsistency**
  — its `Read Final Controls` HTTP node sent 14 repeated `ranges` query parameters and only the
  LAST one survived (n8n's repeated-keypair-parameter collapse), so the control found data for 0
  of 5 children and reported a false `MISMATCH`, even though every child had written and returned
  the identical, correct run_id. **This is the single most important lesson carried into this
  phase's SQL design** (§3): on-prem, every child's run_id is a real SQL column in its own
  `calc.wfN_result` row, re-queried directly by `mis.usp_wf6_record_child` — there is no sheet to
  scrape, so this exact defect class cannot recur by construction.
- **The project's own recommendation (`WF6_NEXT_STEPS.md` Priority C, decision C1(a)):** define
  the target's WF-6 control to compare run ids from SQL (no sheet scraping) and set the expected
  parity outcome for `final_status` to what a WORKING control would give (PASS/REVIEW), rather than
  reproducing Google's false-negative FAIL. This phase follows that recommendation exactly.
- **Node-by-node child contract** (`docs/n8n/06-wf6-architecture.md` §1.1, §1.6): WF-1/WF-2 THROW
  on FAIL; WF-3/WF-4/WF-5 return a structured object and never throw; status vocabularies differ
  (`FAILED`/`WARN` vs `FAIL`/`PASS_WITH_WARNINGS`); three different "proceed" key names. On-prem's
  OWN settled vocabulary (CLAUDE.md §5.1-5.5) is already far more uniform — PASS/WARN or
  PASS_WITH_WARNINGS/FAIL across every phase — so `mis.usp_wf6_record_child`'s status-normalisation
  CASE expression is a single, simple map (§3), not the ad-hoc per-child adjudication Google needed.

---

## 2. Production dependency graph

```
                 ┌───────────────────────────── WF-6 (this phase) ─────────────────────────────┐
Trigger          │  Manual Trigger (non-production)  +  When Executed by Scheduler              │
                 │           │                                                                   │
Config           │  Load WF-6 Config  (period, mode, company_code)                               │
                 │           │                                                                   │
Mint master run  │  mis.usp_run_create (NO parent)  +  mis.usp_wf6_open                           │
                 │           │                                                                   │
  WF-1  Inputs            Run WF-1 (Execute Workflow, real sub-workflow) → Record WF-1            │
                 │           │  [fail-closed: mis.usp_wf6_record_child re-queries calc.wf1_result │
                 │           │   by the run_id WF-1 itself returned; THROWS immediately if that   │
                 │           │   row doesn't exist, disagrees, or is itself a FAIL verdict]       │
  WF-2  TB Current Month  Run WF-2 → Record WF-2        (same gate)                                │
  WF-3  Mapping+FX+Budget Run WF-3 → Record WF-3        (same gate)                                │
  WF-4  Aggregation+Report Run WF-4 → Record WF-4       (same gate)                                │
  WF-5  Plant-Level        Run WF-5 → Record WF-5       (same gate)                                │
                 │           │                                                                   │
Finish           │  mis.usp_wf6_finish  (controls + review registry + PASS/REVIEW/FAIL ladder)   │
                 │           │                                                                   │
Failure path     │  Record WF-6 Failure (mis.usp_wf_record_failure) → Stop: WF-6 failed            │
                 └───────────────────────────────────────────────────────────────────────────────┘
```

Per-phase contract this graph derives from (CLAUDE.md §5.1-5.5, confirmed, not invented):

| Phase | Required terminal status set | Own run_id | Own output artifact | Retry/failure policy |
|---|---|---|---|---|
| WF-1 | PENDING/RUNNING/PASS/REVIEW/FAIL | self-minted via `usp_run_create` | none (no customer deliverable) | `usp_wf1_open` refuses re-run of a completed run; idempotent |
| WF-2 | PENDING/RUNNING/PASS/WARN/FAIL | self-minted | none | same idempotent-open pattern |
| WF-3 | PENDING/RUNNING/PASS/PASS_WITH_WARNINGS/FAIL | self-minted | none | same |
| WF-4 | PENDING/RUNNING/PASS/PASS_WITH_WARNINGS/FAIL | self-minted | `calc.wf4_result.output_file_name`/`output_sha256`, gated on `output_published`+`content_audit_passed` | same |
| WF-5 | PENDING/RUNNING/PASS/PASS_WITH_WARNINGS/FAIL | self-minted; reads WF-4's output file (filesystem hand-off, §5.5) | `calc.wf5_result.output_file_name`/`output_sha256` | same |
| WF-6 (this phase) | RUNNING/PASS/REVIEW/FAIL | self-minted, **no parent** | none yet (§12) | `usp_wf6_open` same idempotent-open pattern; `usp_wf6_record_child` refuses a downstream slot once an earlier one FAILed or is unrecorded |

**A downstream phase cannot run after an upstream failure**, enforced at TWO independent layers:
(a) the n8n graph itself only wires a child's SUCCESS branch to the next child — its ERROR branch
goes straight to the shared failure recorder; (b) `mis.usp_wf6_record_child` (R__19) THROWs if an
earlier slot for this master run is missing or already FAIL, and THROWs on recording the current
child's own FAIL verdict (immediately, right after recording it for audit) — so even a
hypothetical n8n wiring mistake could never let a later child run after an earlier FAIL, because
SQL itself refuses to record it. Both layers were live-exercised (§8).

**Retries cannot duplicate data or let one run consume another's outputs:** every child mints its
OWN fresh run_id per execution (unchanged — §4.x explains why this could not be altered), so a
retried child is always a genuinely new, separate row; `mis.usp_wf6_record_child` additionally
refuses to link the SAME child `run_id` to two different master runs (`UQ_wf6_child_run_child_run_id`),
so a stale/duplicate child cannot be silently re-attached to a new master run.

---

## 3. SQL Server coordination, reconciliation, and audit layer

**Migration:** `sql/migrations/V0021__mis_wf6_tables.sql` — `ref.wf6_disclosed_item`,
`calc.wf6_result`, `calc.wf6_child_run`, `calc.wf6_control`, `calc.wf6_review`.
**Reference data:** `sql/repeatable/R__18_mis_wf6_reference_data.sql` — the disclosed-item
catalog (OQ-P2-02 dormant units, the inherited WF-5 OQ-P2-02 disclosure, OQ-V-1, the 9 OQ-P1-08 POC
constants, WF-5's own manual-adjustment-register items), the SQL equivalent of Google's
`disclosed_poc_items` config list.
**Procedures:** `sql/repeatable/R__19_mis_wf6_procs.sql` — `mis.usp_run_set_parent` (new, generic,
lives alongside `usp_run_create`), `mis.usp_wf6_open`, `mis.usp_wf6_record_child`,
`mis.usp_wf6_check_controls`, `mis.usp_wf6_build_review_registry`, `mis.usp_wf6_finish`,
`mis.usp_wf6_record_publication`, `mis.usp_wf6_record_content_audit`,
`mis.usp_wf6_record_audit_report`.

**Master run identity:** `mis.usp_run_create` with **no `@parent_run_id`** (WF-6 sits at the top of
the lineage). Every child keeps minting its own independent run_id exactly as before (§4.x); WF-6
links each one's `run.run.parent_run_id` to the master run_id via the new `mis.usp_run_set_parent`
— a column that has existed, unused, on `run.run` since **V0002** (this project's very first
migration already anticipated exactly this master/child lineage; `ref.workflow_step` already had a
seeded `WF-6` row at `step_order=8` since **V0004** — WF-6 was designed for from day one, not
retrofitted).

**Fail-closed child adjudication** (`mis.usp_wf6_record_child`): re-queries the child's OWN
`calc.wfN_result` row by the run_id it itself returned — refuses (THROW 50626) if that row doesn't
exist, refuses (THROW 50627) if a caller-claimed status disagrees with the row's own status,
refuses (THROW 50623/50624) if an earlier slot already FAILed or is missing. **This is the
structural fix for the Google RC-1 defect (§1):** nothing is scraped from a document; everything
is verified against the child's own durable SQL fact.

**Status normalisation** (mirrors Google's `_STATUS_MAP`, simplified for on-prem's more uniform
vocabulary): `PASS→PASS`; `PASS_WITH_WARNINGS`/`WARN`/`REVIEW→REVIEW`; anything else (`FAIL`,
`PENDING`, `RUNNING`, `NULL`, a typo) `→FAIL`, fail-closed.

**Centralized INR 100 tolerance, fail closed if resolution fails:** `mis.usp_wf6_check_controls`
calls `mis.usp_resolve_tolerance @scope='ALL'` — the SAME procedure every other phase already
uses — and records `tolerance_consistency.ok = (resolved == 100)`; `usp_resolve_tolerance` itself
THROWs (50210) if no active policy row resolves at all, so a policy-resolution failure can never
silently pass as `ok=true`.

**BS_PL_WORKBOOK / source precedence preserved, never re-decided here:** WF-6 reads each child's
own already-decided classification outcome; it does not re-classify, re-map, or override OQ-P2-01
(resolved) or OQ-P2-02 (still open) — both remain exactly the disclosed items CLAUDE.md §3/§7
already describes, now also surfaced as `ref.wf6_disclosed_item` rows so every WF-6 run's own
Review Registry carries them without a human having to remember to check CLAUDE.md separately.

**Idempotent, re-callable, cannot report success on HTTP 200 alone:** `mis.usp_wf6_finish` can be
called repeatedly (it rebuilds the control ledger and review registry each time) and the FINAL
status is computed from the recorded SQL facts (`chain_completed`, `failure_count`,
`review_count`, control `ok` flags, and — once a final workbook exists — `output_published` +
`content_audit_passed`), never from whether n8n itself reported HTTP 200. `usp_wf6_open`'s own
idempotency guard additionally prevents a completed run from being silently re-opened and
re-decided differently.

**The `mis_n8n_app` EXECUTE-only boundary is unchanged** — every new object is a `CREATE OR ALTER
PROCEDURE`/`FUNCTION` in the `mis` schema, callable the same way every existing phase's procedures
already are; no new grant, login or schema was introduced.

**Live SQL verification** (`tests/real_dev/Invoke-Wf6SqlSmoke.ps1`, run against the REAL,
already-completed historical WF-1..WF-5 run_ids CLAUDE.md §5.1-5.5 documents — not fixtures):

| Check | Result |
|---|---|
| `usp_wf6_open` | `RUN` then `ALREADY_COMPLETED` on re-call (idempotent) |
| 5 real children recorded (WF-1 PASS, WF-2 WARN→REVIEW, WF-3/4/5 PASS_WITH_WARNINGS→REVIEW) | all 5 FK-verified and recorded correctly |
| lineage | all 5 children's `run.run.parent_run_id` now equal the master run_id |
| controls | `chain_completed=True`, `run_id_consistency=True`, `output_workbook_consistency=True`, `tolerance_consistency=True (resolved=100)` |
| review registry | 33 rows (5 disclosed-catalog items + 28 real WF-5 review rows folded in) |
| final status | **REVIEW** — chain complete, 0 failures, 33 active reviews — **not Google's false FAIL** |
| out-of-order guard | recording WF-3 before WF-1/WF-2 on a fresh run correctly THROWs 50624 |
| re-open idempotency | `ALREADY_COMPLETED` on re-call |

**Live SQL verification of the FAIL path** (synthetic, since no real historical run ever failed):
a genuine `calc.wf1_result` row inserted with `status='FAIL'` under a real `run.run` row, then
recorded via `mis.usp_wf6_record_child` — **confirmed live:** the row IS inserted (audit trail
preserved) AND the proc THROWs immediately (`chain_halted_at='WF-1'`), and `mis.usp_wf6_finish`
correctly reports `status=FAIL, chain_completed=False, failure_count=1,
failure_reason='WF-1 FAILED (FAIL) | chain_completed failed: ...'`.

### 3.x Offline oracle (decision logic, not financial recomputation)

`services/mis_workbook_builder/mis_wf6_orchestrator.py` — ported from `wf6_logic.py`'s decision
functions (`adjudicate_child`, `decide_final_status`), adapted to on-prem's SQL-backed,
FK-verified model. WF-6 never recomputes a GL figure, so there is nothing to independently
recompute the way WF-1..WF-5's own oracles do — what this module specifies and tests is the
**decision table**: status normalisation, ordering rules, the control ledger shape, and the final
PASS/REVIEW/FAIL ladder, so that table can be unit-tested fast and offline, with the SQL
implementation (R__19) as the binding, live-verified version of the SAME logic.

**Tests:** `tests/test_mis_wf6_orchestrator.py` — **34 passed**, including
`test_real_historical_five_runs_reproduce_the_live_sql_smoke_outcome`, which reproduces the exact
PASS/REVIEW/FAIL/REVIEW/REVIEW verdict sequence and the final REVIEW status the live SQL smoke
test independently produced — the Python oracle and the SQL implementation agree on the one real
scenario both were run against.

---

## 4. n8n master workflow

**Generator:** `n8n/build_mis_wf6.py` (deterministic, uuid5-derived ids, own namespace).
**Export:** `n8n/workflows/MIS-WF-6 - Master Orchestrator.json` — **17 nodes**.

**Node budget — disclosed departure from the 10-12 target**, same posture as every prior phase's
own disclosed departure (WF-3's 10/WF-4's 12/WF-5's 12): 5 genuine children × (one real Execute
Workflow call + one FK-verified SQL adjudication, never collapsed or hidden in a child workflow) =
10 nodes, before the 2 triggers, config, run-open, finish, and the 2-node failure path. The task's
own explicit instruction — "do not evade node limits by hiding processing in a child workflow, and
do not omit essential error handling just to meet a count" — is why this is 17, not artificially
trimmed.

**Triggers:** `When Executed by Scheduler` (`executeWorkflowTrigger`, future WF-7/scheduler
callability) + `Manual Trigger (non-production)` — the SAME two-trigger convention WF-1/WF-2/WF-3
already use, needed because n8n refuses to activate a workflow whose only trigger is a bare Manual
Trigger (the WF-4 finding this project already carries forward).

**Failure propagation without a separate IF-gate node per child:** `mis.usp_wf6_record_child`
THROWs immediately when the CURRENT child's own verdict is FAIL (§3) — not only when a LATER
child would be recorded after an earlier failure — so the exact same `onError:
continueErrorOutput → failure recorder → stopAndError` convention every other node in this project
already uses is sufficient; no IF node was needed to gate the chain (confirmed by
`test_no_gate_if_nodes_exist`).

**Static tests:** `tests/test_mis_wf6_workflow_static.py` — **29 passed**: envelope, inactive on
export, the disclosed 17-node count, unique names/ids, every connection resolves, no Code nodes
anywhere (every decision lives in SQL, tested against the oracle above), restricted node-type set,
both triggers wired, every node reachable, children called in the exact right order, each child a
genuine resource-locator Execute Workflow call (never a hidden/invented id), each record step calls
`mis.usp_wf6_record_child` with a claimed-status cross-check, `usp_run_create` has **no**
`@parent_run_id` (confirming WF-6's own top-of-lineage status), every fallible node routes to the
shared failure recorder, the failure path terminates in `stopAndError`, the success path can never
reach `stopAndError`, SQL calls are restricted to only WF-6's own + the shared run procedures, no
secret or Inventory reference anywhere, generator determinism, no embedded credential id.

---

## 4.x A real, disclosed, additive exception: `run_id` added to WF-1..WF-4's own `usp_wfN_finish`

**Finding (not assumed):** inspecting the ACTUAL deployed `usp_wf1_finish`/`usp_wf2_finish`/
`usp_wf3_finish`/`usp_wf4_finish` procedures (`R__11`/`R__12`/`R__13`/`R__15`), their own terminal
`SELECT` — the one item each n8n workflow's LAST node returns, and therefore the ONLY thing a
future parent orchestrator could ever see via Execute Workflow — **never included `run_id`**. Only
WF-5's own `usp_wf5_finish` happened to include it. Without it, WF-6 has no way to identify which
`calc.wfN_result` row a given Execute-Workflow call produced, short of guessing by timestamp — the
EXACT class of fragility this phase's whole design (§1, §3) exists to avoid.

**The fix, made once, identically, to all four:** add `run_id = @run_id` as one new column at the
START of each proc's existing final `SELECT` — **purely additive**: no existing column, computed
value, or business rule changed. This is disclosed here as the one deliberate, minimal exception to
"do not unnecessarily alter validated WF-1 through WF-5 procedures" — judged necessary (WF-6
cannot function as an orchestrator without it) and judged safe (verified both offline and live,
below).

**Verification, before trusting it:**
- Full offline suite re-run after the change: **1,362 → still 1,362 passed** (zero regression;
  this specific number predates the later WF-6 test additions in this same phase).
- Live, against the REAL historical runs CLAUDE.md §5.1-5.5 already documents:
  `usp_wf1_finish`/`usp_wf2_finish`/`usp_wf3_finish`/`usp_wf4_finish` re-called on their own
  already-completed run_ids now each return that same `run_id` alongside the UNCHANGED `status`
  (`PASS`/`WARN`/`PASS_WITH_WARNINGS`/`PASS_WITH_WARNINGS` respectively — byte-identical to what
  CLAUDE.md already recorded).
- Live SQL smoke re-run: `tests/real_dev/Invoke-Wf4SqlSmoke.ps1` and `Invoke-Wf3SqlSmoke.ps1`
  re-executed end to end on fresh real-data runs — both reproduce their own already-documented
  figures exactly (WF-4: `pl_fact_count=173`, `direct_sales_inr=2025.5484`, etc.; WF-3:
  `386/213/173`, `40` OQ-P2-01 disagreements, `business_validated=True`) — **plus** the new
  `run_id` column, with no other behaviour change.

No n8n node, workflow JSON, business rule, threshold, or classification in WF-1/WF-2/WF-3/WF-4 was
touched. CLAUDE.md §8's constraint list is updated to disclose this exception explicitly.

---

## 5. Shared Workbook Builder and File Service integration

**Not yet exercised by WF-6 directly in this phase** — WF-6 does not yet build or publish a final
workbook (§12), so it makes no Builder or File-Service calls of its own. The File Service's
`GET /files/output/:name` read-back route (`docs/migration/file-service-output-read.md`, fixed the
same day earlier in this session) is the route a future final-workbook-assembly increment should
use to read WF-4's and WF-5's own already-published outputs, instead of WF-5's own disclosed
filesystem hand-off (`phase-7-wf5-offline.md` §2) — confirmed still live and healthy
(`medreich-mis-file-service` container, image `medreich-file-service:mis-v2`, `/healthz` OK) but
not invoked by any WF-6 node yet, since there is no final workbook to publish or read back.

---

## 6-8. Final workbook, formula correctness, genuine pivots

**Not implemented in this phase.** The task's own section 6 explicitly directs: *"Inspect the
latest validated WF-4 and WF-5 artifacts and determine which sheets and calculations each owns.
Avoid rebuilding the same report independently if a verified artifact can be safely reused."*
Inspection confirms WF-4's own output already carries `PL INR`, `Mapping Pivot`→`Mapping `, `PL `,
`BS ` (via its embedded RAW TB/Current Month PL mechanism) and WF-5's own output already carries
`Plant-wise Operating Statement`→`Plant wise`, `Plant-wise P&L`, and the genuine 3-level
`Plant wise income and exp pivot` — both already formula-traced and Excel-COM-recalculation-audited
(CLAUDE.md §5.4/§5.5). **What remains, genuinely not done:** a merge/assembly step that combines
these two ALREADY-VALIDATED artifacts' sheets into ONE physical workbook matching the approved
8-tab contract and the Trial-2 reference workbook's exact formatting, followed by a FULL
Excel-COM recalculation and pivot-refresh audit of that MERGED file specifically (merging two
xlsx files' worksheets while preserving two independent native PivotCache/PivotTable XML parts
intact is itself a non-trivial, error-prone operation that deserves its own dedicated,
offline-first round — exactly the discipline every prior phase's own real defect was caught by,
never skipped). Building this without that discipline, in the time remaining in this same session,
would mean claiming a formula/pivot audit that was not actually performed — explicitly prohibited
by the task's own instructions ("Do not claim complete formula validation if Excel recalculation
... was not actually performed").

---

## 9. A real, disclosed, NOT-yet-resolved live-integration finding: WF-1/WF-2's own failure-node wiring

**What was attempted:** three live n8n runs of the full orchestrated chain
(`tests/live_n8n/mis_wf6_live.py`), each fixing a real defect found in the previous attempt:

1. **Attempt 1** (`workflowInputs` typeVersion 1.2, partial field set): n8n refused to even
   ACTIVATE WF-6 — *"Cannot publish workflow: Node 'Run WF-1' references workflow ... which is not
   published"*. **Root cause, fixed:** every child must be activated BEFORE the parent that calls
   it via Execute Workflow, the REVERSE of the order every prior phase's own standalone driver
   needed (they had no Execute-Workflow children of their own). Fixed in `mis_wf6_live.py`.
2. **Attempt 2** (switched to typeVersion 1.1, no input mapping at all): WF-1 failed inside its own
   `Validate + Stage Input` node with `INPUT_REJECTED` / `FILENAME_NOT_ALLOWED`. **Root cause,
   found by inspecting WF-1's own `Load WF-1 Config` output live:** `period: "", file_name: ""` —
   WF-1's own `executeWorkflowTrigger` declares an input schema with EMPTY-STRING defaults for
   every field; a caller that supplies nothing gets `""` substituted by n8n ITSELF, before WF-1's
   own config node ever gets to apply its literal fallback. **Fix:** supply every field each
   child's OWN standalone live driver (`tests/live_n8n/mis_wfN_live.py`) already proves correct,
   via `workflowInputs` (typeVersion 1.2) — not invented values, the exact ones already validated
   per-phase.
3. **Attempt 3** (full field set restored): **WF-1 genuinely completed, end to end, as a real
   orchestrated child** — `status=PASS, validation_ok=true, recon_breach_count=0,
   business_validated=true` (run_id `MED-MIS-20261029-155059-bf86ea` and others on repeat) — the
   FIRST genuine inter-workflow execution edge in this project's history. The record step then
   failed with `"no such child_run_id"`. **Root cause, found live:** `waitForSubWorkflow: true`
   surfaces EVERY result set a child's own terminal multi-`EXEC` SQL node produced as a SEPARATE
   item (WF-1's own build/reconcile/finish calls each return one) — `.first()` grabbed the FIRST
   one (`{lines, units}`, no `run_id`), not the LAST (the real `run_id`/`status` pair). **Fixed:**
   `.last()` in `mis.usp_wf6_record_child`'s two expressions, confirmed by a 4th attempt: **WF-1
   recorded correctly, verdict PASS, lineage linked.**

**What is still open, after that 4th attempt:** the chain then reached **WF-2**, which also
**genuinely completed its own real business pipeline correctly as an orchestrated child**
(`status=WARN, business_validated=true, authority_disagreement_count=40` — exactly WF-2's own
already-documented historical figure, CLAUDE.md §5.2) — but WF-2's own `Parse RAW TB (shared
builder)` node, reproducibly (confirmed on a second, independent attempt with a fresh master run
and fresh child run_ids), ALSO fires its error branch in parallel with its success branch, routing
one item into WF-2's own `Record WF-2 Failure` node — which THEN throws `"Unknown run_id"` from
`mis.usp_wf_record_failure`'s own guard, an unhandled exception (this node has no `onError` of its
own) that makes the WHOLE child execution report as `error` to Execute Workflow, even though the
real pipeline had already reached a correct, valid, business-validated terminal state moments
earlier via the parallel success branch.

**This is a genuine, pre-existing defect inside WF-2's (and, in attempts 1-2, WF-1's) OWN shipped
failure-recording node wiring — never exercised before, because no prior standalone run of either
workflow had ever taken its error branch.** It is **not** a defect in WF-6's own design or SQL
layer (both of which correctly recorded WF-1 and would have correctly recorded WF-2's own genuine
PASS/WARN verdict, had the child's execution not separately errored out on an unrelated,
already-latent bug). Fixing it would mean editing WF-1's/WF-2's OWN n8n node wiring or Code/SQL
logic beyond the one disclosed, additive `run_id` SELECT change (§4.x) — explicitly out of scope
for this phase without further owner authorisation, per the task's own constraint ("do not
unnecessarily alter validated WF-1 through WF-5 procedures"). **Recorded here as the precise,
disclosed blocker to a full green live run — not glossed over, not silently worked around.**

Both master runs from attempts 3-4 were left in SQL exactly as the live run produced them (no
cleanup, no-deletion policy): `MED-MIS-20261029-155218-05eca7` and `MED-MIS-20261029-155403-92e199`,
each `status=RUNNING`, each with exactly one correctly-recorded child (`WF-1, verdict=PASS`).

**n8n and SQL state after every attempt:** `MIS-WF-6 - Master Orchestrator` (n8n id
`zUbVurU4ScOb9WpO`) and all five children confirmed `active=false` after every run (the harness's
own `finally` block deactivates everything it activated, verified via `status` command after each
attempt).

## 9.x RESOLVED (2026-11-02): the §9 blocker fixed; full green live run achieved

**Root cause, found precisely (not guessed):** `$('Create Run + Open WF-N')` -- a reference to an
EARLIER node by name -- throws when resolved from a node reached via another node's ERROR output.
This is an n8n platform behaviour, confirmed by direct empirical isolation: a standalone,
single-item WF-1 run (no WF-6, no fan-out) made to fail deliberately (an invalid input filename)
reproduced the identical `"Unknown run_id"` crash every time, and a debug probe that replaced the
real SQL call with a trivial `SELECT` proved the expression itself resolves to the literal string
`"undefined"` in that exact context -- not merely `null`/`undefined` that `??` could catch, but a
swallowed internal throw that n8n renders as the string `"undefined"` instead of propagating.

**The fix (`n8n/build_mis_wf1.py` through `build_mis_wf5.py`, one line each, identical pattern):**
the failure recorder's `@run_id` parameter now reads `$json.run_id` FIRST -- the CURRENT item
already carries it forward from `Create Run + Open WF-N` through every node up to the failure
point, since nothing in between replaces `$json` wholesale -- falling back to the (try/catch
-guarded) cross-node reference only if that is empty:
```js
(() => { try { return $json.run_id || $('Create Run + Open WF-N').first().json.run_id || ''; }
         catch (e) { return $json.run_id || ''; } })()
```
Applied identically to **all five** phases (WF-1 through WF-5), not only WF-1/WF-2 as originally
reported: inspection showed every phase's failure recorder shared the exact same single-line
pattern, so leaving WF-3/WF-4/WF-5 unfixed would have reproduced the identical crash the first
time any of them took their own error branch during this same orchestration run -- an outcome this
amendment is specifically trying to prevent, not something scoped out by the original "WF-1 and
WF-2" framing of the report.

**A second, independent defect found and fixed in the SAME investigation:** `waitForSubWorkflow`
surfaces EVERY result-set item a child's own terminal multi-`EXEC` SQL node produces (confirmed:
WF-1's own combined node returns 3 items -- `{lines,units}`, `{tolerance_inr,...}`, the real
`{run_id,status,...}`). Without `executeOnce`, WF-6's own `Record WF-N` node re-ran once per
incoming item and passed that SAME multiplicity to the NEXT child's Execute Workflow call, which
then ran 2-3x CONCURRENTLY against the real downstream services -- live-confirmed by finding
**three** separate `run.run` rows minted for WF-2 within the same second from ONE orchestrated
call, with 2 of 3 losing a race against the shared Workbook Builder and failing. Fixed by setting
`"executeOnce": true` on every `Record WF-N` node in `n8n/build_mis_wf6.py` (all five query
expressions already used `.last()`, independent of which "current item" triggered execution, so
running exactly once is correct).

**Verification, before trusting either fix:**
- Offline: full regression suite, **1,405 passed, 7 skipped, 1 xfailed** -- zero regression, +12
  new targeted static tests (one per phase asserting the `$json.run_id`-first pattern and the
  try/catch guard, plus two WF-6 tests asserting `executeOnce` on every `Record WF-N` node and
  that the master run_id is threaded from one place, never re-derived).
- Live, isolated (no WF-6): a genuine standalone WF-1 failure (bad filename) now correctly records
  via `run.run_event` (`WORKFLOW_INPUT_FAILURE`, the exact failure message) and cleanly stops --
  confirmed for **both WF-1 and WF-2** independently. A genuine standalone WF-1/WF-2 SUCCESS
  (`mis_wf1_live.py run` / `mis_wf2_live.py run`, unmodified) still completes exactly as before
  (386/5790 lines; `status=WARN, business_validated=true, authority_disagreement_count=40`) --
  success is never misrouted to the failure recorder.
- Live, full orchestration, independently SQL-verified (not just the n8n HTTP response): master
  run **`MED-MIS-20261102-143150-e3f2d4`** -- `status=REVIEW`, `chain_completed=True`,
  `failure_count=0`, `review_count=33`. All five children recorded, each exactly ONCE (confirmed:
  exactly 6 `run.run` rows created for the whole orchestration -- 1 master + 5 children, no
  fan-out): WF-1 **PASS**, WF-2 **WARN**, WF-3/WF-4/WF-5 **PASS_WITH_WARNINGS** -- every figure
  matching that phase's own already-documented historical baseline exactly. All five children's
  `run.run.parent_run_id` confirmed linked to the master run_id (5 of 5). n8n execution `10881`,
  `lastNodeExecuted = Finish WF-6`, overall status `success`. All six workflows (WF-6 + 5 children)
  confirmed `active=false` after the run.

**This closes task items 1 and 2 of the 2026-11-02 follow-on request in full**, with independent
SQL verification as explicitly required (the n8n HTTP response was treated as a claim to verify,
not as proof by itself).

---

## 10. Post-WF-6 dormant/disputed profit-centre audit

Requirement already recorded (prior session): `docs/migration/wf6-dormant-profit-centre-audit-requirement.md`.
`mis.usp_wf6_record_audit_report` (R__19) exists as the recording hook — it THROWs (50634) if
called before the run reaches a terminal `PASS`/`REVIEW`/`FAIL` status, enforcing the task's own
rule ("generate this audit only after the final report and its required calculations have passed
their gates"). **The audit's own content logic is not implemented** — correctly, since no WF-6 run
has yet reached a terminal state with a real final workbook to audit against (§9).

---

## 11. Final publication and terminal state

`mis.usp_wf6_finish`'s ladder (§3, live-verified both ways): **FAIL** if any child FAILed, the
chain didn't complete, any control breached, or an asserted output file isn't both published AND
content-audited; **REVIEW** if the chain completed with zero failures but ≥1 active review item
(always true once WF-5 runs, since its own disclosure rows always fold in — matches Google's own
rule exactly); **PASS** only if the chain completed with zero failures and zero active reviews.
Warnings are never collapsed into PASS; an unresolved business issue (OQ-P2-02, still open) can
never be silently marked approved — it is a permanent `ref.wf6_disclosed_item` row, present on
every run that touches WF-4/WF-5, forever, until an owner/Finance ruling retires it.

**No run in this phase reached a terminal PASS/REVIEW** (§9) — so no claim of full success, no
audit workbook, and no dormant-PC audit report is made. The two live-run master rows remain
`RUNNING`, honestly reflecting that their chains were genuinely halted, not quietly abandoned.

---

## 12. What remains (the exact next actions, not glossed over)

1. ~~Fix WF-1's/WF-2's own failure-recorder defect~~ **DONE 2026-11-02** — see §9.x. Extended to
   all five phases (the identical defect existed in all five, not only WF-1/WF-2).
2. ~~Re-run the full live chain~~ **DONE 2026-11-02** — full green, independently SQL-verified,
   see §9.x. WF-3/WF-4/WF-5 have now genuinely been reached via orchestration for the first time.
3. **Final workbook assembly (§6-8) — a materially bigger scope than "merge two files", found by
   inspection (§14).** The approved 8-tab contract includes `PL ` and `BS ` tabs that **no phase's
   workbook builder has ever produced** — WF-4's builder writes `RAW TB`, `Budget 26-27`,
   `Current Month PL`, `PL INR`, `Mapping Pivot`; WF-5's writes `Current Month PL` (embedded),
   `Plant-wise Operating Statement`, `Plant-wise P&L`, `WF-5 Config`, `WF-5 Review`,
   `Plant wise income and exp pivot`. Neither ever calls `add_worksheet` for `PL `/`BS `. On-prem
   WF-2/WF-3 are SQL-only oracles (`services/mis_workbook_builder/mis_wf2_tbcm.py` /
   `mis_wf3_mapping.py`, explicitly "not a builder HTTP phase") — the GL-level PL/BS split exists
   only as `calc.wf3_line.gl_class` rows, never as rendered worksheet. Building these two tabs
   (with live formulas, matching the Trial-2 reference's exact formatting) is new builder work,
   not a merge of existing artifacts — see §14.
4. **Dormant-profit-centre audit implementation** (§10) — only after (3) produces a real terminal
   PASS/REVIEW run against a real final workbook to audit.
5. **OQ-P2-02** — still the one open owner/Finance decision blocking final report CONTENT, not any
   technical gate (unchanged from every prior phase).

---

## 14. Why sections 3-6 of the 2026-11-02 follow-on task are NOT done (honestly, not rushed)

The follow-on task asked for the final 8-tab merged workbook, its real-Excel-COM formula/pivot
audit, the dormant-PC audit's content logic, and File Service publication + read-back of both
artifacts — explicitly: *"Do not declare WF-6 complete until the final workbook, formula/PivotTable
checks, audit report, and publication read-back are all independently verified."*

Before touching any workbook code, inspection (per the task's own §3 instruction to use the
validated phase outputs) found the PL/BS gap above (§12 item 3) — this is NOT a merge of two
already-complete artifacts, it is new worksheet-generation work (two new tabs, live formulas,
matching the Trial-2 reference's exact fonts/colours/number-formats/merged-cells) layered on top
of a merge of the rest. Every prior phase that generated a NEW workbook tab for the first time
(WF-4's `PL INR`/`Mapping Pivot`, WF-5's three-level pivot) needed **multiple real-Excel-COM
verification rounds** to catch genuine defects invisible to cached-value or structural checks
alone (CLAUDE.md §5.4: four rounds; §5.5: one round, still real). Attempting the same class of
work in the remaining scope of this session, without that same discipline, would mean either (a)
skipping the Excel-COM audit and reporting an unverified workbook as done — directly prohibited by
the task's own instruction above — or (b) rushing it and likely reproducing exactly the class of
defect those prior rounds exist to catch (a formula that looks right on cached values alone, a
pivot cache that silently breaks on real recalculation).

**What IS done, fully, and independently verified:** the orchestration layer (§9.x) — the actual
blocker reported in the prior handover — is fixed, live-proven, and SQL-verified end to end. This
was the scope item with a precise, bounded root cause; the remaining items are a new, substantial
engineering phase in their own right, not a continuation of the same bounded fix.

## 13. Files touched

| File | Change |
|---|---|
| `sql/migrations/V0021__mis_wf6_tables.sql` | new |
| `sql/repeatable/R__18_mis_wf6_reference_data.sql` | new |
| `sql/repeatable/R__19_mis_wf6_procs.sql` | new |
| `sql/repeatable/R__11_mis_wf1_procs.sql` | amended (additive `run_id`, §4.x) |
| `sql/repeatable/R__12_mis_wf2_procs.sql` | amended (additive `run_id`, §4.x) |
| `sql/repeatable/R__13_mis_wf3_procs.sql` | amended (additive `run_id`, §4.x) |
| `sql/repeatable/R__15_mis_wf4_procs.sql` | amended (additive `run_id`, §4.x) |
| `services/mis_workbook_builder/mis_wf6_orchestrator.py` | new (offline decision-logic oracle) |
| `tests/test_mis_wf6_orchestrator.py` | new, 34 tests |
| `n8n/build_mis_wf6.py` | new (deterministic generator) |
| `n8n/workflows/MIS-WF-6 - Master Orchestrator.json` | new, 17 nodes |
| `tests/test_mis_wf6_workflow_static.py` | new, 29 tests |
| `tests/real_dev/Invoke-Wf6SqlSmoke.ps1` | new (live SQL smoke, real historical data) |
| `tests/live_n8n/mis_wf6_live.py` | new (live n8n driver) |
| `docs/migration/phase-8-wf6-offline.md` | this file |
| `CLAUDE.md` (repo + OneDrive mirror) | updated — see handover |

No Inventory resource touched. No File Service mount changed. No commit, no push.
