# Session Handover — 2026-10-25 (updated 2026-10-26, 2026-10-27, 2026-10-28)

> **Newer handover (2026-10-29 01:00 IST):** WF-5 (Plant-Level MIS Engine) full implementation —
> offline oracle, SQL, n8n, a genuine 3-level native pivot, and a LIVE n8n execution that reached
> `business_validated=True` — is recorded as its own, separate, timestamped file:
> `docs/migration/SESSION_HANDOVER_2026-10-29_0100_IST.md`. This file is left as-is below
> (preserved history through WF-4's fourth defect round); see that file for the latest state.
>
> **Previous newer handover (2026-10-28 21:54 IST):** a FOURTH round of real WF-4 defects — found
> and fixed using a REAL Excel recalculation for the first time — is recorded as its own, separate,
> timestamped file: `docs/migration/SESSION_HANDOVER_2026-10-28_2154_IST.md`.
>
> This file is updated in place. **Part A** is the current state. **Part B** preserves the earlier
> DL-035 handover from the same date, unchanged, as history. **A.16** (2026-10-28) was the
> then-latest event: a THIRD round of real WF-4 defects — every `Current Month PL` formula missing
> its RAW TB sheet qualifier, found only when the owner opened the file in real Excel — found,
> fixed, and re-verified on the republished deliverable.

---

# PART A — Current state (WF-4: third defect round fixed and re-verified, 2026-10-28)

## A.1 Where things stand

| Phase | Status |
|---|---|
| **Phase 1** — readiness and inventory | **CONDITIONAL PASS** |
| **Phase 2** — reference-table foundation | **COMPLETE** (2 business conflicts escalated) |
| **WF-1** — offline + n8n + live | **LIVE RUN PASSED end-to-end, 2026-10-26** (A.11) |
| **WF-2** — offline + n8n + live | **LIVE RUN PASSED on its FIRST attempt, 2026-10-26** (A.12) |
| **WF-3** — offline + n8n + live | **LIVE RUN PASSED on its FIRST attempt, 2026-10-27** (A.13) |
| **WF-4** — offline + n8n + live | **LIVE-VALIDATED; FOUR real defects across three rounds found and fixed** (A.14, A.15, A.16) |
| WF-5 … WF-6 | not started |

**Test baseline: 1,205 passed, 7 skipped, 1 xfailed, 0 failed**, reproduced this session from
`C:\Medreich-Replica\Medreich-MIS-Dev\repo`.
Progression: 952 (WF-1 live baseline) → 1,024 (+72, WF-2) → 1,116 (+89 + 3 generic auto-coverage,
WF-3) → 1,201 (+85, WF-4 round one: 31 oracle + 9 workbook-builder + 39 n8n-static + 6 generic
auto-coverage) → 1,204 (+3, WF-4 round two: independent-recompute regression tests for the RAW
TB/lakh-division defects, A.15) → **1,205 (+1, WF-4 round three: an exact-formula-text regression
test for the missing sheet qualifier, A.16)**. No historical evidence pin was weakened to achieve
any of it.

Reference links: `docs/migration/phase-1-readiness.md` · `…/phase-1-file-inventory.md` ·
`…/phase-1-validation-evidence.md` · `…/phase-2-reference-foundation.md` ·
`…/phase-3-wf1-offline.md` · `…/phase-4-wf2-offline.md` · `…/phase-5-wf3-offline.md` ·
`…/phase-6-wf4-offline.md` · `…/mis-workbook-builder-inventory.md` ·
`…/pl-classification-working-authority.md` · `…/open-questions.md` ·
`…/medreich-mis-dev-migration.md` · `…/variance-6000-investigation.md`

## A.2 Phase 1 — conditional pass

The documented *815 PASS* baseline was **not reproducible** when the session began: the 2026-10-25
reorganisation moved the code out of `C:\Medreich-MIS-Dev\repo` and broke `ROOT`-relative
resolution, giving *652 passed / 9 failed / 120 errors*. Restoring the proven layout, merging the
evidence up and repairing the `RAW TB Creation` resolver reproduced **815 PASS** by execution.

Also recovered: `SOP for MIS.docx` and `Company wise plant mapping.doc`, both absent from the
working tree, restored from commit `70be3a5` and byte-validated. The SOP is the authority that
mandates **four** pivot tables.

Genuine PivotTable capability was **proven** (template + `refreshOnLoad`): 16 pivotTables and 5
caches survive an openpyxl round-trip with formula fidelity 100% and formatting 100%. Excel COM is
ruled out — `win32com` absent **and** `validated_excel_environment.json` marks
`linux_or_container` UNSUPPORTED.

## A.3 Phase 2 — reference foundation complete

Applied: **V0011** (reference tables), **R__09** (generated loader, 1,515 lines), **R__10** (tolerance).

| Table | Rows |
|---|---|
| `ref.coa` | 299 |
| `ref.pl_bs_mapping` | 1,152 (299 + 553 + 300) |
| `ref.section_map` | 7 |
| `ref.function_unit` | 30 |

Tolerance **INR 100** implemented centrally with boundary proof: ±100 passes, ±100.000001 fails,
NULL → NULL (fail closed), and Google's `0.01` lakh (= INR 1,000) correctly **fails** the approved rule.

Resolved: the 8-tab deliverable (from workbook behaviour, not names) and the plant model
(**11 columns covering all 15 profit centres**, with `SC = 1715+1799` and `CO = 1000+1010+1900+1910`
— which **disproves** the prior forensic's 8-column `OTHER` claim).

Corrected a Phase 1 claim: COA ≡ BS_PL only **after** whitespace normalisation; byte-exactly there
are **56 differences, all whitespace**, because `BS_PL.xlsx` has had every trailing space stripped.
COA and the reference workbook agree byte-exactly, so `ref.section_map` seeds the authentic
`N'Finance '` (8 chars) and `N'Non Operational Income '` (23 chars).

## A.4 WF-1 — offline gate passed

Authority: the live deployed definition `WF-1__1ztywnj2bwbRLtUb.json` (24 nodes) and its 833 KB
execution payload. `WF-1 Result1` confirmed **dead code**.

**15 structural checks** reproduced with executed names; `validation_ok = every check passed`.
Six JS-vs-oracle discrepancies documented (D1–D6), resolved toward the executed workflow — most
consequentially **D1**: `gl < 2999999 → BS else PL`, so **GL 2999999 is PL**, matching the workbook
formula, whereas `phase1/validate.py` would drop it from both buckets.

**OQ-P3-01 RESOLVED — strict header validation is the DEFAULT.** The Google defect (a blank header
passing because `expected.startsWith("")` is always true) is **not** carried into production, and
remains reproducible behind a flag with tests for both behaviours.

### Real-input evidence

| Property | Value |
|---|---|
| File | `C:\Medreich-Replica\Medreich-MIS-Dev\Input\Raw TB 2.xlsx` |
| **SHA-256** | **`77c089b1673b0af6281acfd7f03d08281d424dc222aba028131c8af418bda674`** |
| Size / tabs | 284,554 bytes · `RAW TB`, `Budget 26-27` |
| All 15 checks | **PASS** under strict validation |
| RAW TB | **386 data rows** (last row 391) · **213 BS / 173 PL** |
| GL range | 1,100,000 … 7,401,000 |
| Budget | 103 rows · 88 labelled · 1,414 numeric cells — structural only, **no arithmetic** |
| Reconciliation | **386 judged · 0 breaches · worst 0.000001 INR** at INR 100, unrounded |

**Provenance (V0014):** `CLIENT_WORKBOOK` added. `business_validated = 1` requires a real-input kind
**and** PASS **and** `validation_ok` **and** zero breaches; a real input without its hash is rejected.
A FIXTURE can reach PASS yet never be business-validated.

Defects found and fixed: rounding before a tolerance comparison (**V0013**, `decimal(19,4)` →
`decimal(38,10)`; SQL worst variance 0.0002 → 0.0000), an invalid `ctl.finding` severity in `R__11`,
and a migration-numbering gap.

**SQL parity: 36/36** against the real input — SQL matched the oracle on every derived value,
`business_validated = 1`, hash preserved, and all negative controls hold.

## A.5 WF-1 — n8n workflow

| Item | Value |
|---|---|
| Name | **`MIS-WF-1 - Inputs`** |
| Export | `n8n/workflows/MIS-WF-1 - Inputs.json` |
| Generator | `n8n/build_mis_wf1.py` (deterministic, uuid5 ids) |
| **Nodes** | **13** (limit 14) |
| Code nodes | **0** |
| Active | **false** |
| JSON gate | **29/29 passed** (`tests/test_mis_wf1_workflow_static.py`) |

Flow: `When Executed by WF-6` / `Manual Trigger` → `Load WF-1 Config` → `Get Input Metadata`
→ `Create Run + Open WF-1` → `Submission Accepted?` → `Read Input Workbook`
→ `Validate + Stage Input` → `Stage Cells + Record Checks` → `Validation Passed?`
→ `Build + Reconcile + Finish`; every error path → `Record WF-1 Failure` → `Stop: WF-1 failed`.

13 rather than 12: the 13th node is the File Service read, so the builder never gets filesystem
access — the same two-step transfer the deployed WF-0.1 v2 uses.

The gate proves: ≤14 nodes, all connections resolve, only node types already proven by WF-0.1 v2,
every node reachable, no Code nodes, no business arithmetic in any expression, no secrets, no
Inventory/WF-0 references, every SQL literal quote-escaped, provenance hash captured before the
run opens, strict=1 pinned, both gates fail closed, the success path cannot reach
`stopAndError`, and terminal-state protection honoured.

## A.6 Controlled integration test — partial (superseded by A.11's live run)

File Service / Builder `/healthz` and route checks all PASSED; n8n import/live run was **NOT
performed** at this point in the session (INT-03, later resolved — see A.11).

## A.7 Files changed, Phase 1–2 session

**Created:** `sql/migrations/V0011…V0014` · `sql/repeatable/R__09…R__11` ·
`sql/tools/gen_mis_reference.py` · `services/mis_workbook_builder/mis_wf1_inputs.py` ·
`n8n/build_mis_wf1.py` · `n8n/workflows/MIS-WF-1 - Inputs.json` ·
`tests/test_mis_reference_foundation.py` · `tests/test_mis_wf1_inputs.py` ·
`tests/test_mis_wf1_workflow_static.py` · `tests/real_dev/Invoke-Wf1SqlParity.ps1` ·
`docs/migration/phase-1-*.md`, `…/phase-2-reference-foundation.md`, `…/phase-3-wf1-offline.md`,
`…/source-to-target-mapping.md`, `…/open-questions.md`

**Untouched:** every Inventory artefact · WF-0.1/WF-0.2 V2 workflows, SQL and outputs · all
authoritative workbooks · the owner-supplied input. **Nothing committed or pushed.**

## A.8 PL INR variance investigation (OQ-V-1) — root cause identified

A pre-existing, already-flagged finding in `design/10_CLIENT_WORKBOOK_COMPARISON_AND_REFERENCE_HIERARCHY.md`
§6.3 — "three PL INR lines differ by ≈₹5,000–6,000 between Client Trial-4 and the Google POC
export, cause not established" — was traced to the line-item level using both source workbooks:

- **Exact variance:** Total Expenses +₹5,516.87 (client high), PBT/PAT −₹4,695.20 (client low).
- **Clean pattern:** every line read as a plain cell from the `Mapping ` pivot's rendered output
  matches the POC's independent recompute exactly; every line that calls `GETPIVOTDATA` diverges.
- **Recommendation:** treat the automation/oracle figure as authoritative — confirms existing
  precedence (D-062 + the already-documented client-formula defects), does not change any rule.

Full trace: `docs/migration/variance-6000-investigation.md`.

## A.9 Workspace migration: `C:\Medreich-MIS-Dev` → `C:\Medreich-Replica\Medreich-MIS-Dev`

Copied and verified byte-for-byte: 858 dirs / 3,951 files / 692,547,547 bytes. **Source left fully
intact.** File Service mount confirmed NOT to follow the move (owner decision). Both locations
pass the full suite green at the time of migration. Full report:
`docs/migration/medreich-mis-dev-migration.md`.

## A.11 WF-1 — LIVE RUN PASSED end-to-end (2026-10-26)

Full detail and all source-level fixes: `CLAUDE.md` §5.1. Summary:

**Builder cutover.** `medreich-workbook-builder:mis-v3` was cut over to `mis-v4`, built from the
unchanged `Dockerfile.mis`. Verified side-by-side on a throwaway container before touching the live
container. Cutover: stopped `mis-v3`, renamed to `medreich-mis-workbook-builder-v3-rollback` (kept,
not deleted), started the same container identity on `mis-v4`. **INT-03 is resolved.**

**Three real defects found live, fixed in source, re-verified offline, then confirmed fixed by the
eventual PASS:**
1. Host-mapped loopback ports instead of Docker-network hostnames in `build_mis_wf1.py`.
2. A raw `SELECT` against `calc.wf1_result`, denied by the `mis_n8n_app` EXECUTE-only boundary —
   fixed by having `mis.usp_wf1_open` return `run_id` itself.
3. A SQL `bit` surfaces in n8n as a native JS boolean — `String($json.validation_ok) === '1'` never
   matched; fixed to compare against `'true'`.

**Also found, unrelated to any code change:** the container `medreich-mis-file-service` was
stopped; restarted cleanly.

**Live PASS evidence** — run `MED-MIS-20261026-144941-a076e4`, n8n execution `10796`,
SQL-confirmed: `status=PASS`, `validation_ok=true` (15/15), 213 BS / 173 PL / 386 rows, 0
reconciliation breaches, worst variance 0.0000009683 INR. Evidence:
`test-output/evidence/mis_wf1_live/live_wf1_20261026T{1..6}.json`.

## A.12 WF-2 (TB Current Month) — LIVE RUN PASSED on its first attempt (2026-10-26)

Full detail, including the required OQ-P2-01 decision writeup: `docs/migration/phase-4-wf2-offline.md`.

**Built independently of WF-1**: own `run_id`, own `calc.wf2_*` tables, no FK to `calc.wf1_*`, no
n8n Execute-Workflow edge to WF-1. Reuses the EXISTING, stateless `mis_wf1_inputs` builder phase
purely to parse RAW TB.

**OQ-P2-01 resolved into a precise, documented decision writeup** (not resolved by assumption):
which of the reference workbook's `PL ` tab vs the BS_PL/COA family governs PL classification.
**Finding: this does NOT block WF-2's technical gate** — WF-2's PASS/WARN/FAIL status never
depends on which authority's text is "correct", only on whether at least one authority maps a GL
at all, and on the per-GL reconciliation. Both authorities are carried side by side per GL, never
merged, never silently picked.

**Offline gate**: `services/mis_workbook_builder/mis_wf2_tbcm.py` + `sql/migrations/
V0015__mis_wf2_tables.sql` + `sql/repeatable/R__12_mis_wf2_procs.sql` + `n8n/build_mis_wf2.py` (13
nodes). Tests: `tests/test_mis_wf2_tbcm.py` (35) + `tests/test_mis_wf2_workflow_static.py` (33).
Full suite: **1,024 passed, 7 skipped, 1 xfailed, 0 failed** (baseline 952 + 72; no regression).

**SQL smoke test** (direct, before n8n), run `MED-MIS-20261026-160112-ca5d1e`: `status=WARN`,
`unmapped_pl_gl_count=0`, `recon_breach_count=0`, `authority_disagreement_count=40`,
`gl_3104000_ok=1`, 386/213/173 lines/BS/PL, `business_validated=1`.

**LIVE n8n execution — PASSED on the FIRST attempt**: workflow id `FEqOXBkCFOgbdfHu`, execution id
`10798`, run_id `MED-MIS-20261026-160807-667f4b`, HTTP 200 in 3.7s. Independently re-verified from
SQL — identical to the smoke-test figures. WF-2 restored to `active=false` after the run. Evidence:
`test-output/evidence/mis_wf2_live/live_wf2_20261026T1.json`.

**Why first-try clean**: every lesson WF-1's five live attempts surfaced (A.11) was built into
WF-2 from the start.

## A.13 WF-3 (Mapping + Currency + Budget Ingestion) — LIVE RUN PASSED on its first attempt (2026-10-27)

Full detail, including the OQ-P2-01 further-evidence writeup and the budget cell-level
verification: `docs/migration/phase-5-wf3-offline.md`.

**Authority located and traced.** The Google WF-3 workflow (`Q8RyFZgmpwcUPJHe`), its design doc
(`MIS Google/docs/n8n/03-wf3-design.md`), and — critically — its **REAL execution payload**
(`M0-Baseline/snapshots/20261021T152346Z/raw_execution_payloads/execution_10113__WF-3.json`, n8n
execution `10113`, `status=success`, `finished=true`) were all located. The design doc's own
"DYNAMIC N8N EXECUTION IS PENDING MANUAL RETEST" note is **stale** — it predates this 2026-10-21
execution and is superseded by it, per the project's own precedence rule (execution payload
outranks hand-written docs). No evidence gap was found; nothing was invented.

**Central finding, evidence-based:** the executed WF-3's own `mapping.pl_operational_index_size` /
`bs_operational_index_size` (299 / 553) match the **BS_PL-workbook family** exactly, not the
300-row reference-workbook `PL ` tab D-062 names in text. Its `authority_disagreement_count=2` is
whitespace-only (the known COA-vs-BS_PL pattern) — consistent with the operational source being
BS_PL, not the reference tab (which would show up to 80 genuine conflicts against COA). This
independently corroborates Phase 4's identical finding for WF-2, now one phase downstream, on a
LATER execution (after D-062 was written) — so "D-062 postdates the test" cannot explain WF-3's
case the way it was hypothesised for WF-2. **OQ-P2-01 stays unresolved**; this is further evidence
for the eventual ruling, not a resolution.

**Built independently of WF-1 and WF-2**: own `run_id`, own `calc.wf3_*` tables, no FK to either,
no Execute-Workflow edge to either, no Wire to WF-6. Re-derives the GL universe directly from
RAW TB (no "TB Current month" tab exists on-prem yet — `wf2_contract_ok` reported as
`NOT_APPLICABLE_ON_PREM_INDEPENDENT_BUILD`, never fabricated as true).

**Triple-carry classification** (not a dual carry, because WF-3 adds a THIRD, non-blocking
comparison the executed Google run itself never computed): operational
(`BS_PL_WORKBOOK`, PRIMARY) decides MAPPED/UNMAPPED; COA (`ref.coa`, PL-only
enrichment) and `REFERENCE_WORKBOOK_PL_TAB` (PL-only, OQ-P2-01 carry) are both compared and logged,
never overriding.

**A genuine builder-capability gap was found and engineered around, not papered over:** the shared
`mis_wf1_inputs` builder route parses the workbook with openpyxl `data_only=True` — values only,
never formula text — but Google's own WF-3 needs formula inspection to detect which Budget rows are
`=SUM(...)` aggregates. Rather than rebuild the shared builder image (avoided per the directive:
"do not rebuild unless a genuine missing capability is demonstrated" — this is one, but the
lower-risk fix is reference data), `ref.wf3_budget_subtotal_label` records the 5 row labels that
are SUM aggregates in the Budget 26-27 template, evidenced this session against the real
workbook's actual formulas. This reproduces the executed Google figures almost exactly, with ONE
disclosed 3-cell divergence (948/553 vs the executed 951/550 for `join_eligible`/`subtotal`),
root-caused to a `=(SUM(O42:O44))/1` formula quirk on one Budget row that a cell-level SUM regex —
Google's own apparent method — misses. No status or monetary impact; fully disclosed in the phase
doc §4.1, following the same precedent as OQ-P3-01 (the corrected behaviour is the default, the
source quirk is disclosed rather than silently reproduced or silently hidden).

**Offline gate**: `services/mis_workbook_builder/mis_wf3_mapping.py` + `sql/migrations/
V0016__mis_wf3_tables.sql` + `sql/repeatable/R__13_mis_wf3_procs.sql` + `n8n/build_mis_wf3.py` (10
nodes — the strict 8–10 node budget the WF-3 directive set, tighter than WF-1/WF-2's 13). Tests:
`tests/test_mis_wf3_mapping.py` (53, including a real-workbook section that independently
re-derives EVERY one of the executed Google WF-3's budget figures) + `tests/
test_mis_wf3_workflow_static.py` (36). Full suite: **1,116 passed, 7 skipped, 1 xfailed, 0 failed**
(baseline 1,024 + 89 + 3 generic auto-coverage; no regression).

**The strict node budget forced a genuine architectural simplification, not a corner cut:** WF-3
has NO n8n IF gate node at all. WF-1/WF-2's "Submission Accepted?" and "Validation Passed?" gates
are replaced by SQL THROWs (`mis.usp_wf3_stage_cells(@validation_ok)` fails closed on the shared
builder's own structural-validation flag; every one of the eight `mis.usp_wf3_*` procedures THROWs
if the run is not `RUNNING`). This is reuse of the project's own stated architecture (SQL Server as
the business-processing engine) applied one layer further than WF-1/WF-2 happened to need, proven
directly in SQL (see below) before ever touching n8n.

**SQL smoke test** (direct, before n8n, cells extracted via the same `mis_wf1_inputs.
read_source_matrices` reader WF-1/WF-2 use — no HTTP round trip needed), run
`MED-MIS-20261027-150037-0f7db5`: `status=PASS_WITH_WARNINGS`, 386/213/173 lines/BS/PL (matches
WF-1/WF-2 exactly), 1 exclusion (GL 2799998, D-053), 0 unmapped PL GLs, 2 authority disagreements
(GL 4015000, 4055000 — exact match to the executed Google figures), 40 OQ-P2-01 disagreements
(exact match to WF-2's independently measured figure for the same roster), GL 3104000 OK, FX rate
OK (93.68, `POC_STATIC`/`TT_SELL`), budget 89 source rows / 1513 normalized / 948 join-eligible /
553 subtotal, 0 duplicate/conflicting budget keys, `business_validated=1`. Idempotency confirmed:
re-opening the same, now-terminal `run_id` returns `ALREADY_COMPLETED`.

**Controlled failure path tested directly in SQL** (a fresh disposable run, left `RUNNING`, not
cleaned up per the standing no-deletion policy): `mis.usp_wf3_stage_cells(@validation_ok=0)` THROWs
the expected fail-closed message and leaves `calc.wf3_result.status` unchanged — proving the exact
gate the n8n node's single consolidated SQL call depends on, with no corruption on a rejected call.

**Also found, pre-existing, unrelated to any code change this session (same recurring pattern as
A.11):** the container `medreich-mis-file-service` was again stopped (`Exited (255)`) at session
start. Restarted with `docker start medreich-mis-file-service`; came up clean, `/healthz` OK, no
repeat crash.

**LIVE n8n execution — PASSED on the FIRST attempt** (contrast WF-1's five attempts; matching
WF-2's first-try success, now carrying forward a NEW lesson of its own — the SQL-embedded gate):
workflow id `FY19NJQCef6fMlh1`, HTTP 200 in 9s, every node `success`. run_id
`MED-MIS-20261027-150921-d471ce`. **Independently re-verified from SQL** (not inferred from n8n's
own success signal) — identical, field for field, to the SQL smoke-test figures above. WF-3
restored to `active=false` after the run, the same terminal-state discipline WF-1/WF-2 use.
Evidence: `test-output/evidence/mis_wf3_live/live_wf3_20261027T1.json`.

**Not done in this session, explicitly out of scope per the directive:** no inter-workflow wiring
between WF-3 and WF-0/WF-1/WF-2/WF-6; nothing committed or pushed; the future SBI FX provider
stays unwired (not even scaffolded on-prem, matching the executed Google workflow's own
disabled/unwired nodes); OQ-P2-01 and OQ-P2-02 remain owner/Finance decisions, not resolved here.

## A.14 WF-4 (Consolidated MIS Reporting Engine) — LIVE-VALIDATED, one real defect found and fixed (2026-10-27)

Full detail: `docs/migration/phase-6-wf4-offline.md`. Shared builder inventory across every phase:
`docs/migration/mis-workbook-builder-inventory.md`.

**The hard, explicit client requirement that shaped this phase:** *"whatever tabs we create inside
workbook, everything should be formula tracing, client doesn't want a number, they want to trace it
with calculation, formula's."* Every numeric cell in every WF-4 tab is a live Excel formula or a
genuine native PivotTable — never a pasted, untraceable number — except the nine disclosed,
yellow-highlighted POC-configured constants (OQ-P1-08 convention).

**Built independently of WF-1/WF-2/WF-3**: own `run_id`, own `calc.wf4_*` tables, no FK to any
other WF's calc tables, no Execute-Workflow edge. Derives the PL universe directly from RAW TB
(matching WF-3's precedent), reuses the existing, stateless `mis_wf1_inputs` builder phase purely
for intake, and uses BS_PL_WORKBOOK for its own classification (same confirmed-working authority as
WF-3 — see `docs/migration/pl-classification-working-authority.md`).

**New builder phase**: `mis_wf4_reporting` (`services/mis_workbook_builder/mis_wf4_workbook.py`),
the first MIS phase since WF-1 to add a genuinely new builder HTTP route. Generates a 5-sheet
workbook: `RAW TB`/`Budget 26-27` (embedded source, values only), `Current Month PL` (live
`SUMIFS` formulas keyed on GL), `PL INR` (58-line hierarchy — detail `SUMIFS`, subtotal/KPI
cell-references, 9 disclosed POC constants, budget crosswalk cell-references), `Mapping Pivot` (a
genuine, refreshable native Excel PivotTable, authored directly as OOXML — the same technique
`spike0/inject_pivots.py` already proved, no Excel COM).

**A real defect was found during final, independent verification — not caught by SQL, File
Service, or hash checks:** the `Mapping Pivot`'s `CoCd` field (a STRING company code, e.g. `"1000"`)
was wrongly treated as numeric in `inject_mapping_pivot`, and Python's `!r` (repr) formatting
wrapped its computed min/max in literal embedded quote characters (`minValue="'1000'"`) — invalid
XML that `openpyxl`'s strict reader rejected with `TypeError: expected <class 'float'>`, though
xlsxwriter's own write path and Excel's lenient reader both tolerated it. **This reached a
published, hash-verified, SQL-confirmed "successful" live deliverable** (the first live run,
`MED-MIS-20261027-172056-a2920d`) before a genuinely final `openpyxl` content inspection caught it
— proving that hash/SQL-status verification confirms transport integrity, not internal
well-formedness; both are required going forward.

**Fix**: `CoCd` added to the string-shared-items field set; every `!r` replaced with plain string
interpolation across the pivot cache/records XML, so no string value in any field can again be
embedded with literal repr-quote characters. **New test coverage added** (this builder phase had
ZERO dedicated pytest coverage before this defect was found): `tests/test_mis_wf4_workbook.py` (9
tests — a synthetic-payload suite plus a real-SQL-payload suite that specifically pins the CoCd/
pivot regression).

**Full remediation sequence, each step independently re-verified:** fix applied → full offline
suite re-run (**1,201 passed, 0 failed**) → builder image rebuilt (`medreich-workbook-builder:
mis-v5`, in place) → container recreated → live workflow re-run (`MED-MIS-20261027-173236-de871b`)
→ independently re-confirmed from SQL (`calc.wf4_result`), File Service metadata, on-disk SHA-256,
AND this time a clean `openpyxl` load (zip integrity, all 5 sheets, `recordCount="173"`, zero
repr-quote artifacts, a sample formula+cached-value pair). A second rebuild removed temporary debug
`print()` logging left in `mis_app.py`'s `_wf4_routes()` from live troubleshooting; re-verified
clean once more (`MED-MIS-20261027-173545-99153e`) — **this is the final, currently-deployed
state**. The `mis-v4` rollback container remains the preserved fallback; no new `mis-v5`-specific
rollback snapshot was made for these two in-place rebuilds (disclosed, acceptable risk).

**Controlled failure path tested directly in SQL** (disposable run
`MED-MIS-20261027-173457-b9f744`, left `RUNNING`, not cleaned up per the standing no-deletion
policy): `mis.usp_wf4_stage_cells(@validation_ok=0)` THROWs error 50442 and leaves the run's status
unchanged — the same proven pattern as WF-3's own failure-path test (A.13).

**Node budget:** 12 (limit 12, target 10 — not reached, and disclosed: WF-4 is the first workflow
to both aggregate/reconcile AND generate+publish a deliverable in the same graph, which forced
dropping the usual second trigger — n8n refuses to activate a workflow whose only trigger is a bare
Manual Trigger, found live 2026-10-27 — in favor of a single `executeWorkflowTrigger`, activatable
and carrying no inbound production edge).

**Final live PASS evidence**: run `MED-MIS-20261027-173545-99153e`, output
`MIS_WF4_REPORT_8f56f40ac2aa.xlsx`. SQL-confirmed: `status=PASS_WITH_WARNINGS`,
`output_published=True`, `pivot_reconciled=True`, `budget_residual_within_tolerance=True`,
`pl_reconciliation_ok=True`, `unmapped_pl_gl_count=0`. WF-4 restored to `active=false` after the
run.

**Not done in this session, explicitly out of scope per the directive:** no inter-workflow wiring
between WF-4 and WF-1/WF-2/WF-3/WF-6; nothing committed or pushed; the 8-tab final deliverable
assembly (OQ-P1-02) is not implemented here — WF-4 produces its own standalone workbook with the
content it owns, not the full 8-tab customer deliverable; OQ-P2-01 and OQ-P2-02 remain
owner/Finance decisions, not resolved here.

## A.15 WF-4 — SECOND round of real defects found, fixed, and re-verified (2026-10-28)

Full detail: `docs/migration/phase-6-wf4-offline.md` §9.

**The owner opened the exact file A.14 had declared the final, clean deliverable**
(`MIS_WF4_REPORT_8f56f40ac2aa.xlsx`, run `MED-MIS-20261027-173545-99153e`) and reported the
embedded `RAW TB` sheet looked empty (header, then nothing) and `Current Month PL` looked
all-zero. The file was preserved as evidence
(`test-output/evidence/mis_wf4_defect_20261028/MIS_WF4_REPORT_8f56f40ac2aa.xlsx`, SHA-256 confirmed
to match the SQL record exactly) before any further action, per the directive's own instruction.

**Both symptoms were real, traced to two independent defects, confirmed directly against the real
input and SQL — not an artefact of WF-0.1/WF-0.2 not yet being wired up:**

1. **The embedded RAW TB tab silently dropped all 213 BS lines.**
   `mis.usp_wf4_prepare_workbook_payload`'s `raw_rows` query filtered `calc.wf4_line` to
   `gl_class = 'PL'` — correct for `facts`/Current Month PL (genuinely PL-only, matching Google's
   own `build_reporting_facts`), wrong for the embedded tab, whose job (per its own docstring) is
   to be a faithful copy of the real 386-line source. The 173 PL rows that remained sat at their
   ORIGINAL source row numbers (219–391, where PL lines happen to fall in the real file) — 213
   genuinely blank rows below the header, exactly matching "headers but no data."
2. **Every Current Month PL amount formula was missing the lakh conversion.** Google's own
   `wf4_logic.py` states its global convention in its own first lines — "Amounts are INR lakhs" —
   which the CACHED value correctly followed (computed by SQL in lakh units), but the `SUMIFS`
   formulas summed RAW TB's un-lakhed rupee columns with no division, computing 100,000× too large
   on any real Excel recalculation — confirmed by direct arithmetic on RAW TB row 219 (GL
   3101100): `(0 + 3,196,107.51 − 205,155,764.53) / 100000 = −2,019.5966`, exactly the cached value
   the broken formula could never itself produce.

**Fixed:** `sql/repeatable/R__15_mis_wf4_procs.sql`'s `raw_rows` query now includes all 386
BS+PL lines unfiltered, using `l.row_no` unchanged (already contiguous 6…391 for the full set, no
renumbering needed); `services/mis_workbook_builder/mis_wf4_workbook.py`'s
`_write_current_month_pl` now divides every amount formula (SGNA, Manufacturing, R&D, TBL, all 15
unit columns) by a new `LAKH_DIVISOR = 100000` constant. **A first attempt at fix 1** — re-sequencing
`row_no` from 1 via `ROW_NUMBER()` instead of using the source's own already-contiguous numbering —
was itself WRONG (collided with the header row 5) and was caught by a full-sheet `openpyxl` scan
before it ever reached a live run.

**The compounding lesson:** A.14's own new test module (`tests/test_mis_wf4_workbook.py`) checked
that formulas EXIST and have the right SHAPE — neither defect was that kind of bug, so neither was
caught. Three new tests close the real gap by independently recomputing expected values from the
raw input in plain Python and comparing against the workbook's own cached value, never trusting the
workbook to grade itself: `test_raw_tb_contains_the_full_386_line_source_sequentially`,
`test_current_month_pl_amounts_match_independent_recompute_from_raw_tb` (2,595 individual
values — 173 facts × 15 units + TBL — all independently recomputed and matched), and
`test_current_month_pl_formulas_contain_the_lakh_division`. Module total: 9 → **12 tests, all
passing.** Full offline suite re-run clean: **1,204 passed, 7 skipped, 1 xfailed, 0 failed**
(baseline 1,201 + 3; no regression).

**Live re-verification on the actual republished deliverable**, not an isolated test build: builder
image rebuilt in place (`medreich-workbook-builder:mis-v5`, same tag — a forward-fix, not a new
cutover), live workflow re-run — `run_id MED-MIS-20261027-190526-adbc65`, output
`MIS_WF4_REPORT_727c8c343e87.xlsx`, `output_bytes=111529` (up from the defective file's 90823,
consistent with 213 more BS rows now present). Independently confirmed from SQL
(`calc.wf4_result`: `status=PASS_WITH_WARNINGS`, `output_published=True`, `pivot_reconciled=True`,
`budget_residual_within_tolerance=True`, `pl_reconciliation_ok=True`, `unmapped_pl_gl_count=0`),
File Service metadata (size + SHA-256 match exactly), the on-disk file's own SHA-256 (matches), and
a full `openpyxl` content inspection of THIS exact published file: 387 nonempty RAW TB rows (header
at row 5, data contiguous rows 6–391, zero gaps, first data row is the previously-missing BS line
GL 1100000 "Equity Share Capital"), and the Current Month PL TBL formula for GL 3101100 carrying
`)/100000` with cached value `-2019.59657`. WF-4 restored to `active=false` after the run
(confirmed via `tests/live_n8n/mis_wf4_live.py status`).

**§9.4/A.15's own claim that `MIS_WF4_REPORT_727c8c343e87.xlsx` was "correct" was itself
premature** — correct on every check actually run, but a fourth defect, invisible to all of them,
remained. See A.16.

## A.16 WF-4 — a THIRD defect, found only by opening the file in real Excel: every SUMIFS missing its sheet qualifier (2026-10-28)

Full detail: `docs/migration/phase-6-wf4-offline.md` §9.5.

**The owner opened `MIS_WF4_REPORT_727c8c343e87.xlsx`** — the file A.15 had just declared correct —
**in real Microsoft Excel** and reported `Current Month PL`, `PL INR`, and `Mapping Pivot` all
genuinely showing zero (screenshots confirmed it, not a formatting artifact).

**Root cause:** `mis_wf4_workbook.py`'s `_range(col)` helper built RAW TB range references
(`$D$6:$D$1048576`) with NO sheet-name prefix. Every `SUMIFS` built from it therefore searched the
CURRENT sheet (`Current Month PL` itself) instead of `RAW TB` — and on `Current Month PL`, column D
holds `Main grouping` (text), never a GL number, so every criteria match failed and every formula
evaluated to exactly 0 the instant Excel opened and recalculated it. A second, unused helper,
`_sumifs()`, sat right beside `_range()` with the CORRECT sheet-qualified logic — nothing ever
called it; every real call site had reimplemented the logic, incompletely, via `_range()` instead.

**Why neither A.14's nor A.15's verification caught this, despite being genuinely thorough by their
own standard:** every check performed so far — `openpyxl` cached-value reads, independent
recomputation against `raw_rows`, substring checks for the lakh-division marker — operates on the
CACHED value, which is set directly from SQL truth in Python and is correct REGARDLESS of whether
the formula text could ever reproduce it. `openpyxl` never evaluates a formula. No Excel COM, no
LibreOffice, no Python formula-evaluation library is available in this environment (CLAUDE.md
records Excel COM as unsupported here) — the owner's own Excel was the only thing in this entire
chain capable of catching it.

**Fix:** `_range()` now returns a sheet-qualified range (`'RAW TB'!$D$6:$D$1048576`); the dead,
unused `_sumifs()` sibling was deleted rather than left beside the bug as a landmine for a future
copy-paste. **New test** (`test_current_month_pl_formulas_are_sheet_qualified`) independently
reconstructs the EXACT expected formula string from first principles (not by calling the product's
own range-building code) and asserts exact string equality — the first check in this module of
what a formula's range references actually point at, not merely whether a cached number agrees
with one. Module total: 12 → **13 tests, all passing.** Full offline suite re-run clean: **1,205
passed, 7 skipped, 1 xfailed, 0 failed** (baseline 1,204 + 1; no regression).

**Infrastructure note, unrelated to the defect:** Docker Desktop itself was found stopped at the
start of this remediation (not merely a single stopped container, the pattern A.11/A.13 already
document) — restarted via `Start-Process`, then `medreich-mis-workbook-builder`,
`medreich-mis-file-service`, and `n8n` (none configured to restart automatically) were brought back
up manually before rebuilding and re-testing.

**Live re-verification on the actual republished file, this time auditing EVERY `SUMIFS` in the
sheet, not a sample:** builder image rebuilt in place (`medreich-workbook-builder:mis-v5`, same tag
— a forward-fix). Live run: `run_id MED-MIS-20261028-130829-886bd7`, output
`MIS_WF4_REPORT_3ace20320bf2.xlsx`. SQL-confirmed: `status=PASS_WITH_WARNINGS`,
`output_published=True`, `pivot_reconciled=True`, `budget_residual_within_tolerance=True`,
`pl_reconciliation_ok=True`, `unmapped_pl_gl_count=0`. File Service metadata and on-disk SHA-256
both match. Formula audit of the published file: **3,067 `SUMIFS` formulas found in `Current Month
PL`, 0 missing the `'RAW TB'!` sheet qualifier.** `PL INR` cached values now genuinely non-zero and
internally consistent — `Direct Sales INR = 2025.5484`, `Total Sales = 8869.6458`, the exact figure
the pre-live SQL smoke test independently computed for this same input. WF-4 restored to
`active=false` after the run.

Both `MIS_WF4_REPORT_8f56f40ac2aa.xlsx` and `MIS_WF4_REPORT_727c8c343e87.xlsx` remain on disk
(no-deletion policy) but are both now KNOWN defective and superseded by
`MIS_WF4_REPORT_3ace20320bf2.xlsx`.

**Not done in this session, explicitly out of scope:** no inter-workflow wiring; nothing committed
or pushed; OQ-P2-01/OQ-P2-02 remain owner/Finance decisions, unaffected by any of these three
defects (all were structural/rendering bugs in the output builder, not classification-authority
questions).

## A.10 Next concrete action

**WF-1, WF-2, WF-3, and WF-4 are all done and live-validated**, WF-4 now surviving THREE rounds of
real-defect discovery and fix (A.11/A.12/A.13/A.14/A.15/A.16). WF-5 (Plant-wise P&L / OBR) is next, with
the same offline-first sequence — WF-4's dual-authority-carry pattern (A.14) is the template for
keeping WF-5's own classification provisional until OQ-P2-01 is ruled on, AND WF-4's own hard
lesson, reinforced THREE times now (A.14, A.15, A.16, `phase-6-wf4-offline.md` §5/§9/§9.5), must
shape WF-5's test plan from day one: a formula existing, having the right shape, or carrying SOME
cached value are each weaker claims than the number being independently right. A.15's defects
needed independent recomputation from the raw input to catch; A.16's defect needed something
stronger still — reconstructing and exact-matching the formula TEXT itself, including every sheet
qualifier, since the cached value is set independently of whether the formula could ever reproduce
it, and no formula-evaluation engine (Excel COM, LibreOffice, a Python library) is available in
this environment to actually recalculate and check. WF-5 should budget for acquiring one.

Order of play:
1. **OQ-P2-01** — owner/Finance ruling on the PL classification authority. Does **not** block
   WF-5's technical build; it decides the final report text WF-5/WF-6 must print. Further
   evidenced 2026-10-27 (A.13/A.14): the EXECUTED Google WF-3, like WF-2, and the on-prem WF-4,
   all behave as though BS_PL_WORKBOOK — not the reference tab D-062 names — is the real
   operational authority.
2. **OQ-P2-02** — ruling on the five "dormant" units (net −6,448.87 INR, 64× tolerance) → WF-5.
3. **OQ-P1-02** — template tab scope, needed before WF-1's output workbook and before WF-5's
   8-tab final assembly.

~~INT-03~~ resolved 2026-10-26 (see A.11): builder cut over to `mis-v4`, WF-1 live run PASSED.

---
---

# PART B — Earlier handover from 2026-10-25 (DL-035), preserved as history

> Historical record of the Phase 2 memory-reduction session. Its *815 PASS* claim was later found
> unreproducible from the reorganised layout and was repaired in Part A §A.2; its memory and parity
> results stand.

## B.1 Executive summary

- Compact workflows: WF-0.1 v2 (18 nodes, −58 %), WF-0.2 v2 (19 nodes, −60 %).
- SQL efficiency: 63 → 15 round trips per fresh run (−76 %).
- Memory reduction: −52 % combined (439.8 → 212.8 MiB); builder −58 %, tables −61 %.
- Test suite at the time: 815 passed, 7 skipped, 1 xfailed.
- Parity: 0 differences vs oracle; live n8n validation PASS.

Achieved by: one gunicorn worker, `MALLOC_ARENA_MAX=2`, a 1 GiB builder cap and a 128 MiB
file-service cap, plus PAGE compression on the staging dump and ROW on typed lines.
Evidence: `test-output/evidence/mis_wf0_refactor/20261024T174412/memory/`.
Trade-off: ~+3–4 s per run (~5 % wall clock).

## B.2 Owner decisions open at that time

1. **v2 cutover** — activate the compact workflows in n8n (no code change; one-shot import/replace).
2. **Run retention** — 411 runs staged then; no data deleted. Still open as OQ-P1-05.
3. **PRODUCTION-mode refusal** — define a `nature_mismatch_severity` threshold. Low priority.

## B.3 Known issues recorded then

1. Wall clock slower (51–59 s → 82–88 s): ~3–4 s compression, remainder host memory pressure.
2. Database growth — compression alone insufficient; retention is the next lever.
3. Parent repo reorganised to `MIS Google/`; handled by `tests/parent_layout.py`.
4. Excel tests never run offline — they need a supervised interactive desktop (Spike 0).
