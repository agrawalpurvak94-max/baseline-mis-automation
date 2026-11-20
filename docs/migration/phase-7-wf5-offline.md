# WF-5 (Plant-Level MIS Engine) — Full Implementation, SQL, n8n, Native Pivot, and Live Evidence

**Date:** 2026-10-29

## 1. Source analysis — the EXECUTED Google WF-5

**Authority (CLAUDE.md Sec.3):** the EXECUTED Google WF-5 ("WF-5 - Plant-Level MIS Engine
(Medreich MIS Phase 5)", workflow id `ygBkKMIQE7ioyLUj`) and its real execution payload —
`M0-Baseline/snapshots/20261021T152346Z/raw_execution_payloads/execution_10115__WF-5.json`, n8n
execution 10115, `status=success`, `finished=true` (2026-10-21). (M0-Baseline lives under this
On-Prem MIS project root, not under `MIS Google/` — found during this phase's own recon; a
corrected path, not a prior documentation error elsewhere.)

Google's own offline oracle, `MIS Google/phase1/wf5_logic.py` (926 lines, zero Google-API-specific
code — pure matrix transforms), and its business-rule config, `MIS Google/config/wf5-config.json`,
are the secondary, corroborating sources (CLAUDE.md Sec.3's precedence). Google's own pytest
coverage (`test_wf5_logic.py`, `test_wf5_d066.py`, `test_wf5_config.py`,
`test_wf5_result_readback_and_metadata.py`, 1,822 lines total) was read in full and used as the
template for this phase's own offline test suite (§3 below).

**What WF-5 actually does (per the executed source):** it is DOWNSTREAM of WF-4. It consumes
WF-4's `Current Month PL` tab (READ ONLY) and produces a plant-wise reporting chain: a native
pivot (Main grouping > Grouping > GL rows, one value field per profit-centre), two client-facing
reports (`Plant-wise Operating Statement`, `Plant-wise P&L` — D-066's "client presentation
remediation" row structures, which are STRUCTURALLY DISTINCT from each other), and a `WF-5 Review`
audit trail that discloses — never applies — every manual/external/unresolved item found in the
client's own `Plant wise` / `Plant wise P&L` / `Plant wise income and exp pivot` workbook tabs.

**Google's own n8n graph** (`docs/n8n/WF-5.json` in the Google repo, 31 nodes, verified via its own
`test_wf5.py`) is far too large for this project's 8-12 node budget — matching the same
consolidation WF-3/WF-4 already performed relative to their own Google counterparts. This phase
reproduces the BUSINESS BEHAVIOUR, not the node-by-node graph.

## 2. Input contract — the decision, and a real infrastructure constraint found live

**Decision:** WF-5 consumes the **latest validated On-Prem WF-4 output workbook's own
`Current Month PL` tab**, not the original RAW TB / Budget workbook. This matches the executed
Google WF-5's own documented scope ("WF-5 is DOWNSTREAM of the tested WF-4... does NOT re-do TB
normalisation / PL mapping / currency / budget") and is independently correct for the On-Prem
build: `Current Month PL` is ALREADY the GL × Main-grouping × Grouping × 15-profit-centre fact
grain WF-5 needs, pre-classified by WF-4 — nothing about WF-5's own logic needs to re-derive it
from RAW TB.

**Identity verified, not assumed:** `MIS_WF4_REPORT_849f894fe5a5.xlsx` (112,290 bytes, SHA-256
`849f894fe5a50196e35e529f3107a210c8c9f7b3f6af3afa4c304b7172fc3a1f`), the exact file CLAUDE.md §5.4
names as WF-4's final, live-validated, content-audited deliverable. Verified directly against the
file on disk at `C:\Medreich-Replica\files\MedreichMIS\Output\` before any other work began. Its
`Current Month PL` layout (header row 2, first data row 3, columns A–K fixed, L.. one column per
profit-centre, same 15-code order as `ref.approved_profit_centre`) matches
`services/mis_workbook_builder/mis_wf4_workbook.py`'s own `_write_current_month_pl` exactly — no
guessing involved.

**On-Prem departure from Google (disclosed, deliberate):** Google's own WF-5 writes its 5 tabs
into the SAME spreadsheet WF-1..WF-4 already wrote. On-Prem WF-4 already produces its OWN
standalone output file per this project's per-phase-independence convention, so On-Prem WF-5
produces its OWN standalone output workbook too — it embeds a read-only VALUES copy of
`Current Month PL` into its own file (mirroring WF-4's own "embed the source" pattern for RAW TB /
Budget 26-27) rather than writing alongside WF-4's tabs. WF-5 never opens, reads back, or modifies
the WF-4 output file itself after its own `Current Month PL` tab has been staged.

**A real infrastructure constraint found live (2026-10-29), not assumed in advance:** the File
Service's `Output` zone turned out to be **publish-only**. `GET /files/output/<name>/metadata`
returns 200; `GET /files/output/<name>` (the actual content route) returns
`404 {"error":"NO_SUCH_ROUTE"}` — confirmed by direct `curl` probing before touching any workflow
code, and independently reproduced through the live n8n execution itself on the first real attempt
(`NodeApiError: "The resource you are requesting could not be found" / NO_SUCH_ROUTE`). `PUT
/files/input/<name>` and `GET/PUT /files/reference/<name>` were also probed and are NOT exposed via
the API either (`FILENAME_NOT_ALLOWED` / `NO_SUCH_ROUTE`); only `GET /files/input/<name>` works
reliably for an already-present, validly-named file. This means **no n8n node can programmatically
move a WF-4 output into a place WF-5 can read it** — the File Service's zones are asymmetric by
design (`Output` = customer drop zone, write-only; `Input` = read by workflows, populated by an
external/manual process, same as the project's own `Raw TB 2.xlsx` customer upload).

**Resolution (disclosed, not a workaround):** the validated WF-4 output is copied, at the
filesystem level — the SAME mechanism that already populates every other file visible under
`Input` (`MIS_RAWTB_*.xlsx`, `MIS_FBL3N_*.xlsx`, `MIS_KE5Z_*.xlsx`) — into
`C:\Medreich-Replica\files\MedreichMIS\Input\MIS_WF4OUTPUT_2026-07.xlsx` (byte-identical, SHA-256
verified equal to the Output-zone original) before WF-5 runs. WF-5's `Get WF-4 Output Metadata` /
`Read WF-4 Output Workbook` nodes read from `/files/input/`, not `/files/output/`. **This is an
explicit, open question for WF-6's future orchestration** (task point 12): the production chain
will need either (a) a File Service capability change to allow a controlled read-back from Output,
or (b) a formal hand-off step (WF-6 itself, or an intermediate phase) that performs this exact copy
automatically after WF-4 publishes and before WF-5 runs. Neither is implemented here — this phase
only discloses the gap and works around it manually for its own controlled live test, exactly as
the task's own instructions require ("do not require WF-0.1/WF-0.2 to run first... document any
upstream data contract required for future WF-6 orchestration").

**AMENDMENT (2026-10-29, later the same day): option (a) above is now DONE.** The File Service
gained a `GET /files/output/:name` content route (option (a) in the paragraph above), closing this
gap at the service layer rather than requiring WF-6 to perform the Output→Input filesystem hand-off
itself. Full root cause, the new route's contract, auth/path-containment controls, and live
verification evidence (offline Node suite + two live round-trip scripts, SHA-256-confirmed):
`docs/migration/file-service-output-read.md`. This WF-5 run's own `MIS_WF4OUTPUT_2026-07.xlsx`
Input-zone copy is left in place (no-deletion policy) and remains valid evidence of the
already-completed live run above — it is a record of how WF-5 actually ran, not something this
amendment retroactively invalidates. **A future WF-6 build should read a published WF-4 Output
artifact directly via the new `GET /files/output/:name` route and no longer needs the filesystem
hand-off this phase performed.**

## 3. Offline oracle and pytest

`services/mis_workbook_builder/mis_wf5_reporting.py` — a direct, near-verbatim port of
`MIS Google/phase1/wf5_logic.py` (same relationship WF-4's own oracle has to `wf4_logic.py`).
Business-rule config transcribed into `services/mis_workbook_builder/wf5_report_config.json`, with
ONE deliberate numeric departure: `recon_tolerance_lakh` is `0.001` (= INR 100, the project's one
centralized tolerance), not Google's own `0.01` (= INR 1,000) — the same departure WF-4 already
made (`CENTRAL_TOLERANCE_LAKH`). The pivot tab name is ALSO changed: Google's internal label
`Plant-wise Income & Expense Pivot` is 33 characters, over Excel's hard 31-character worksheet-name
limit; `Plant wise income and exp pivot` (31 chars, exactly at the limit) is used instead — not an
invented shortening, but the EXACT name already carried in the approved 8-tab customer deliverable
contract (CLAUDE.md Sec.3).

**Tests:** `tests/test_mis_wf5_reporting.py` — **57 passed**. Ported from Google's
`test_wf5_logic.py` + `test_wf5_d066.py` (config validation, CMPL parse, plant-column partition,
Japan exclusion, POC Unit-7, aggregation/sign/no-double-count, reconciliation R1-R6, Review
classification, status ladder/determinism/no-throw, the BUG-1 profit-centre-header-guard
regression, the GAP-1 error-token regression, and the full D-066 client-presentation structure —
hierarchy, Hedging row, RM-PM/Other-COGS rows, Gross-Profit/Cash-Profit formula tracing, the
excluded support groupings). NOT ported: Google's n8n-JSON-shape tests (not applicable on-prem)
and the A1-matrix-renderer tests (`render_operating_statement_a1` / `render_plant_pl_a1` do not
exist here — the on-prem workbook builder writes real `xlsxwriter` formulas directly and is tested
at the content level instead, per the WF-4 lesson). One new, real-data integration test
(`test_real_wf4_output_current_month_pl_reconciles`) hashes and parses the actual
`MIS_WF4_REPORT_849f894fe5a5.xlsx`, confirming `173` PL facts, `partition_ok=True`,
`reconciled=True`, `status=PASS_WITH_WARNINGS` — against real data, not only a synthetic fixture.

## 4. Workbook builder — formula-tracing output, genuine 3-level native pivot

`services/mis_workbook_builder/mis_wf5_workbook.py` — the SAME two proven mechanisms WF-4 already
uses (never Excel COM): `xlsxwriter.write_formula(..., cached_value)` for every client-facing
amount cell, and direct OOXML pivot-cache/pivot-table authoring for the native pivot. Six tabs:
`Current Month PL` (embedded, read-only values), `Plant-wise Operating Statement`,
`Plant-wise P&L`, `WF-5 Config`, `WF-5 Review` (plain disclosure values, never formulas — nothing
in-workbook for a control row to trace to), `Plant wise income and exp pivot`.

**The pivot** generalizes `mis_wf4_workbook.inject_mapping_pivot`'s proven 2-level (Main grouping >
Grouping) technique to a 3RD row level (GL) by also indexing GL into the pivot cache's shared
items (numeric `<n>` tags, still position-indexed via `<x v="i"/>`, same mechanism as the string
fields) — WF-5's own copy of the logic, per this project's established convention that each phase
keeps its own copy rather than reaching into another phase's module (CLAUDE.md Sec.8).

**A real defect found by this phase's own formula audit, before any live run** (not retrofitted
after a failure — `tests/test_mis_wf5_workbook.py` was written from the start, per the explicit
WF-4 lesson): `material_consumption` is a SUBTOTAL whose two members (`cogs_rmpm`, `cogs_other`)
are both rendered as the literal text `"N/A"` (per-plant COGS being outside this build's
deterministic scope, D-066/OBR-12). The first version of the subtotal-writing code did not check
for this and wrote a live `=B{n}+B{n}` formula referencing those text cells regardless — Excel's
`+` operator on text raises `#VALUE!` on real recalculation, while the independently-set cached
value (`0.0`) looked entirely correct to every check that never recalculates. Caught by
`tools/verify/wf5_excel_recalc_audit.py` (a REAL Microsoft Excel COM recalculation, the same tool
class WF-4's own 4th-round defect used) on the very first standalone build attempt. **Fix:** the
subtotal writer now checks the oracle's own `na` / `total_is_na` flag and writes `"N/A"` across
every column (and the Total column) instead of a formula whenever any member is itself N/A. Guarded
structurally now by `test_na_if_any_member_na_subtotal_is_rendered_as_na_not_a_formula`. After the
fix: **0 mismatches across 374 formula cells**, confirmed on both the standalone build and
(separately, below) the final live-run artifact.

**Independent pivot verification, not merely self-consistency:** the real Excel COM recalculation
materializes the pivot's own grand-total row (this phase's authored OOXML carries only the
cache + definition, never a pre-rendered grid — Excel builds the visible grid itself on open,
`refreshOnLoad="1"`). That materialized row was read back and compared cell-for-cell against the
oracle's own independently-computed `pivot_gt.by_profit_centre` figures — **exact match on all 15
profit centres** (e.g. `1900: -1658.021431` both sides), proving reconciliation check R4 against a
genuine, Excel-refreshed pivot, not merely the SQL/Python self-consistency a non-recalculated check
would only ever prove.

## 5. SQL state added

- **`sql/migrations/V0020__mis_wf5_tables.sql`** — `ref.wf5_plant_column[_member]`,
  `ref.wf5_line_fold[_term][_grouping]`, `ref.wf5_os_row`, `ref.wf5_pl_row`,
  `ref.wf5_subtotal_member`, `ref.wf5_rollup_formula`, `ref.wf5_kpi`,
  `ref.wf5_manual_adjustment_register`, `ref.wf5_function_reclass`; `stg.wf5_cmpl_cell`;
  `calc.wf5_line`, `calc.wf5_unit`, `calc.wf5_partition_check`, `calc.wf5_os_result[_total]`,
  `calc.wf5_pl_result[_total]`, `calc.wf5_pivot_check`, `calc.wf5_reconciliation`,
  `calc.wf5_review`, `calc.wf5_result`.
- **`sql/repeatable/R__16_mis_wf5_reference_data.sql`** — GENERATED by
  `sql/tools/gen_mis_wf5_reference.py` from `wf5_report_config.json` (same posture as R__09/R__14):
  8 plant columns + 15 profit-centre memberships, every income/mfg-expense/support/depreciation
  line fold (including `other_income`'s cross-section fold into `Non Operational Income`), 33
  Operating-Statement rows + 34 Plant-wise-P&L rows (D-066's exact structure), subtotal members,
  3 rollup formulas, 2 KPI definitions, 11 manual-adjustment-register entries, 2 OBR-10/OBR-11
  function-reclass carry-forward rows.
- **`sql/repeatable/R__17_mis_wf5_procs.sql`** — `mis.usp_wf5_open / _stage_cmpl_cells /
  _build_lines / _build_partition / _build_os_pl / _check_pivot / _reconcile / _build_review /
  _prepare_workbook_payload / _record_publication / _record_content_audit / _finish`. The
  `_build_os_pl` engine is reference-driven (joins `ref.wf5_line_fold*` against `calc.wf5_line` /
  `calc.wf5_unit`) for DETAIL/SUBTOTAL/PCT; the 3 ROLLUP formulas (`total_expenses`, `net_profit`,
  `cash_profit`) are hardcoded exactly as their own `ref.wf5_rollup_formula` text records them for
  disclosure — the same coupling WF-4's SQL already has to its own fixed function-split rule.
  `_prepare_workbook_payload` returns ONE row of `FOR JSON PATH` text columns (mirrors
  `mis.usp_wf4_prepare_workbook_payload`'s exact shape, required because n8n's `microsoftSql` node
  only surfaces a multi-statement batch's FINAL result set).
- **Publication gating (CLAUDE.md Sec.6), found and fixed before any live run:**
  `mis.usp_wf5_record_publication` now requires `@verified_match=1` (refuses to record an
  unverified publication); `mis.usp_wf5_finish` is gated on `output_published` (a
  generated-but-unpublished file is `FAIL`, never a caveat) and is deliberately RE-CALLABLE with no
  `RUNNING` guard (mirrors `mis.usp_wf4_finish` exactly) — `mis.usp_wf5_record_content_audit` can
  only run AFTER the published file exists, i.e. after `_finish`'s first call already reached a
  terminal status, so `_finish` must be callable a SECOND time to recompute `business_validated`
  once the content audit lands.

**SQL smoke test** (`tests/real_dev/Invoke-Wf5SqlSmoke.ps1`, real SQL Server, three separate runs
during this phase): line/unit grain, partition, Operating-Statement/P&L fold, pivot check,
reconciliation, Review, and a full build→publish→record→finish→content-audit→re-finish cycle all
independently re-run end to end with NO Python oracle involved at all (pure SQL → builder →
File Service → Excel COM) — `pl_fact_count=173`, `partition_ok=True`, `reconciled=True`,
`status=PASS_WITH_WARNINGS`, `business_validated=True` after the content audit lands.

## 6. n8n workflow

`n8n/build_mis_wf5.py` → `n8n/workflows/MIS-WF-5 - Plant-Level Reporting.json`, **12 nodes** (limit
12, target 10 — the same floor WF-4's own directive first established for a workflow that must
both aggregate/reconcile AND generate+publish a deliverable): `When Executed by WF-6` (single
trigger, same finding WF-4 already made — n8n refuses to activate a workflow whose only trigger is
a bare Manual Trigger) → `Load WF-5 Config` → `Get WF-4 Output Metadata` → `Create Run + Open WF-5`
→ `Read WF-4 Output Workbook` → `Parse Current Month PL (shared builder)` →
`Stage + Build + Partition + OS/PL + Reconcile + Review` → `Build Output Workbook` →
`Publish Output` → `Record Publication + Finish`, with `Record WF-5 Failure` /
`Stop: WF-5 failed` as the uniform error branch every fallible node routes to.

**One deliberate structural difference from WF-4's own config node, disclosed, not an
inconsistency:** `Load WF-5 Config` is a `set` node (CLAUDE.md Sec.6 restricts every node type to
one already proven by WF-0.1 v2, which `set` is and `code` is not) carrying an `object`-typed
assignment that embeds the FULL `wf5_report_config.json` verbatim — the SAME behaviour the
EXECUTED Google WF-5's own "Load WF-5 Config" node has (there, a Code node, since Google's project
has no such node-type restriction). WF-4's own config node carries only scalars, because WF-4's row
structure is already fully SQL-ref-table-driven and never needed the raw config object at the
builder boundary; WF-5's row LABELS/`kind`/`obr` fields are likewise SQL-sourced (`ref.wf5_os_row`
/ `ref.wf5_pl_row`), but the ACTUAL EXCEL FORMULA construction in `mis_wf5_workbook.py`
(`_iter_detail_line_specs`, `_agg_line`, `_pct_of`) still reads the full `cfg` object directly, so
it is passed through the payload rather than re-derived a second time from the same SQL ref tables
in a reshape expression.

**A real bug found and fixed before the first successful live run, not shipped and discovered
later:** n8n's `{{ ... }}` expression parser finds the end of an expression by scanning for the
first literal `}}`. Compact JSON is full of adjacent closing braces from nested objects (common in
`wf5_report_config.json`'s own structure), so the UNMODIFIED config literal truncated the
expression mid-JSON — `"invalid syntax"` on the very first live execution. **Fix:** every pair of
adjacent `}` characters in the embedded literal has a space inserted between them
(`re.sub(r"(?<=\})(?=\})", " ", literal)`) — valid JS object-literal syntax tolerates the extra
whitespace, and no literal `}}` token remains for n8n's parser to trip on. Independently verified
with Node (`node --version` v24.18.0, available in this environment) by extracting the exact
expression text and evaluating it as real JS before the second live attempt.

**Tests:** `tests/test_mis_wf5_workflow_static.py` — **35 passed**: envelope/inactive/node-count,
unique names/ids, every connection resolves, every node type proven by WF-0.1 v2, every node
reachable from the single trigger, no inbound wiring to the trigger, no Manual Trigger, no gate-IF
nodes, credentials by name only, no secret/connection material embedded, no Inventory/other-
workflow object referenced, SQL nodes call only WF-5/shared procedures, the config node is `set`
(not `code`) and embeds the config byte-for-byte equal to the source file, no business arithmetic
duplicated in any node, the reshape node only reshapes, the output builder call targets the
reporting phase with `raw` body mode, publication is verified (hash compared, not just HTTP
status) before `_finish` in the SAME SQL node, every fallible node routes to the failure recorder,
the failure path terminates in `stopAndError`, the success path never reaches it, the structural
gate is enforced in SQL (not an n8n IF node), the failure recorder guards every reference with
`isExecuted`, the generator is deterministic by construction (`uuid5`, no `uuid4`/`random`/
wall-clock), no shared UUID namespace with WF-1..WF-4, and the upstream WF-4 artifact is GET-only
(never a write target).

## 7. Live n8n execution evidence

Imported via `tests/live_n8n/mis_wf5_live.py import` (credential IDs reused from WF-4's own live
import — `Medreich MIS — Dev`, `Medreich MIS File Service API Key`, `Medreich MIS Workbook Builder
API Key`). Two earlier live attempts failed and were fixed in place (§2's File Service finding,
§6's brace-escaping finding) before the THIRD attempt succeeded:

- **Workflow id:** `Z9D4vogubOz4ltkw` (final, after two re-imports to pick up the two fixes).
- **Execution:** HTTP 200, ~5s, `run_id=MED-MIS-20261028-192015-afb605`.
- **Response body:** `{"run_id": "MED-MIS-20261028-192015-afb605", "output_published": 1,
  "output_file_name": "MIS_WF5_REPORT_ebbe03318c67.xlsx", "output_sha256":
  "ebbe03318c676c64efd2b255603e9b40c71aad074e2d9429f7363d1807fba17e"}`.
- **SQL-confirmed independently** (`calc.wf5_result`, a SEPARATE query, not the n8n response
  alone): `wf4_output_file=MIS_WF4OUTPUT_2026-07.xlsx`,
  `wf4_output_sha256=849f894fe5a50196e35e529f3107a210c8c9f7b3f6af3afa4c304b7172fc3a1f` (matches the
  real upstream file exactly), `pl_fact_count=173`, `partition_ok=True`, `reconciled=True`,
  `hard_fail_count=0`, `warning_count=1` (R2, the dormant-profit-centre WARNING, same pattern every
  prior run showed), `status=PASS_WITH_WARNINGS`, `output_published=True`.
- **File Service publication verified on disk** (NOT just the n8n response):
  `C:\Medreich-Replica\files\MedreichMIS\Output\MIS_WF5_REPORT_ebbe03318c67.xlsx`, 51,781 bytes,
  SHA-256 `ebbe03318c676c64efd2b255603e9b40c71aad074e2d9429f7363d1807fba17e` — byte-for-byte equal
  to the builder's own hash.
- **Real Excel recalculation on the EXACT live-published file**
  (`tools/verify/wf5_excel_recalc_audit.py`): **0 mismatches across 374 cells**,
  `pivot_present_after_recalc=True`.
- **Content audit recorded and `_finish` re-run**: `content_audit_passed=True`,
  `business_validated=True` (both `False` immediately after the first `_finish` call, as designed
  — the content audit is a necessarily later-arriving fact; `_finish`'s re-callability let
  `business_validated` flip to `True` once it landed, without re-running anything upstream).
- **Workflow restored to inactive** after the controlled run (`"active after": false`, confirmed
  by the driver and independently by a follow-up `status` call).
- **Controlled failure path**: exercised directly against SQL (not live n8n, to avoid risking a
  corrupted live run) — `mis.usp_wf5_stage_cmpl_cells` with `@validation_ok=0` THROWs error 50502
  and leaves the run's status unchanged, the same proven pattern WF-3/WF-4's own failure-path tests
  use.

## 8. Known limitations, open questions, and the exact next step

- **OQ-P2-01 / OQ-P2-02** (PL classification authority; the five "dormant" units) are inherited,
  unresolved, exactly as WF-4 left them — WF-5's own classification is carried VERBATIM from
  `Current Month PL` (never re-derived), so neither question affects WF-5's technical gate; both
  still block only the eventual report CONTENT a future WF-6/report phase must print.
- **OBR-3 through OBR-18** (the Google forensic's full manual-adjustment register): every one is
  disclosed in `WF-5 Review`, never applied — the export reallocation (~19,740.75 L still in CO),
  per-plant COGS (N/A), the Hedging row (N/A, GL 3909500 excluded from any fold), the Japan
  carve-out (excluded), CCPC/quantity (N/A), MTD/prior-period columns (blank), and the CO
  manual-adjustment difference (CO shows real spend, not the client's `*0`) are all UNRESOLVED
  client/business decisions this phase does not and should not silently decide.
- ~~**The File Service Output-zone read gap (§2)**~~ **RESOLVED 2026-10-29** (same day, later
  session): the File Service now exposes `GET /files/output/:name` content read-back, scoped to
  `OUTPUT_DIR` with the same auth/path-safety controls every other route already uses. A future
  WF-6 build reads a published WF-4 artifact directly from `Output` and no longer needs the
  Output→Input filesystem hand-off this phase performed. Full detail, evidence, and the exact
  remaining WF-6 integration prerequisites: `docs/migration/file-service-output-read.md`.
- **No live validation exists yet for a profit centre other than the `poc_validated_plant`
  (Unit-7/1170)** at the individual-plant-column precision the Google POC asserts — R3's own
  completeness check covers this already (fully reconciled, `diff=0.0`), but a second owner-
  directed audit (the pattern that caught WF-4's 4th-round defects) has not yet been requested for
  WF-5.
- **Next concrete action:** wire WF-5 into the eventual WF-6 orchestrator once the Output-zone
  hand-off question is resolved; until then, WF-1 through WF-5 each have their own proven
  live-cutover + live-driver pattern (`tests/live_n8n/mis_wf{1,2,3,4,5}_live.py`) ready for that
  wiring, with WF-5 contributing the additional "two File Service zones, not one" lesson any future
  phase reading from a PUBLISHED artifact (rather than a customer-supplied one) will need to repeat.
