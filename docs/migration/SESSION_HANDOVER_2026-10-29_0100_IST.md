# Session Handover — 2026-10-29 01:00 IST — WF-5 (Plant-Level MIS Engine) Full Implementation

**Trigger:** owner directive to implement WF-5 end to end — source analysis, offline oracle,
SQL, n8n, genuine native pivot, workbook formulas, File Service publication, and controlled live
execution — following the project's offline-first sequence. Full detailed trail:
`docs/migration/phase-7-wf5-offline.md`. This file is a short pointer; it does not duplicate that
detail.

## What was built

| Layer | What |
|---|---|
| Offline oracle | `services/mis_workbook_builder/mis_wf5_reporting.py` — direct port of the executed Google WF-5's own `phase1/wf5_logic.py` |
| Config | `services/mis_workbook_builder/wf5_report_config.json` — verbatim from Google's `wf5-config.json`, except the centralized INR 100 tolerance and an Excel-31-char-safe pivot tab name |
| SQL | `sql/migrations/V0020__mis_wf5_tables.sql`, `sql/repeatable/R__16_mis_wf5_reference_data.sql` (generated), `sql/repeatable/R__17_mis_wf5_procs.sql` (12 procedures) |
| Workbook builder | `services/mis_workbook_builder/mis_wf5_workbook.py` — 2 new routes (`/parse`, `/build`), 6-tab output with a genuine 3-level native pivot |
| n8n | `n8n/build_mis_wf5.py` → `MIS-WF-5 - Plant-Level Reporting.json`, 12 nodes |
| Tests | `tests/test_mis_wf5_reporting.py` (57), `tests/test_mis_wf5_workbook.py` (18), `tests/test_mis_wf5_workflow_static.py` (35) — **110 new tests, all passing** |
| SQL smoke / live drivers | `tests/real_dev/Invoke-Wf5SqlSmoke.ps1`, `tests/live_n8n/mis_wf5_live.py` |
| Excel audit tool | `tools/verify/wf5_excel_recalc_audit.py` |

**Full offline regression: 1,326 passed, 7 skipped, 1 xfailed, 0 failed** (up from the prior
1,210/1,205 baseline — 110 new WF-5 tests plus a small amount of generic auto-coverage). No
historical evidence pin was weakened.

## Three real things found and fixed before any live success

1. **A formula-correctness defect, caught by this phase's OWN content-level test module before
   any live run** (written from the start, not retrofitted — the explicit WF-4 lesson): the
   `material_consumption` subtotal (both its members are N/A text cells, per-plant COGS being
   out of scope) was written as a live `SUM` formula over them. `#VALUE!` on real Excel
   recalculation despite a clean-looking cached `0.0`. Fixed: render `"N/A"` whenever the SQL-
   computed `total_is_na` flag (or the row's own `kind`) says so.
2. **A real File Service constraint, found by direct probing AND by a failed live attempt**: the
   `Output` zone is publish-only — `GET /files/output/<name>` (content) returns 404
   `NO_SUCH_ROUTE`; only `/metadata` works. WF-5 cannot read its own upstream WF-4 artifact back
   from where WF-4 published it. Resolved by copying the validated WF-4 output into the `Input`
   zone at the filesystem level (`MIS_WF4OUTPUT_2026-07.xlsx`, SHA-256 verified byte-identical) —
   the same mechanism that already populates every other `Input`-zone file — and reading from
   there instead. **This is an open question for WF-6's future orchestration**, not resolved here.
3. **An n8n expression-parser truncation**: the embedded `wf5_report_config.json` literal
   contains many adjacent `}}` sequences (ordinary nested-JSON closing braces), which n8n's
   `{{ ... }}` expression parser mistook for the expression's own end — `"invalid syntax"` on the
   first live attempt. Fixed by inserting a space between every adjacent brace pair (valid JS,
   invisible to the parser's `}}` scan).

## Live execution evidence (final, successful attempt)

- Workflow id `Z9D4vogubOz4ltkw`, run `MED-MIS-20261028-192015-afb605`, HTTP 200, ~5s.
- SQL-confirmed independently: `pl_fact_count=173`, `partition_ok=True`, `reconciled=True`,
  `hard_fail_count=0`, `status=PASS_WITH_WARNINGS`, `output_published=True`.
- File Service publication verified on disk: `MIS_WF5_REPORT_ebbe03318c67.xlsx`, 51,781 bytes,
  SHA-256 `ebbe03318c676c64efd2b255603e9b40c71aad074e2d9429f7363d1807fba17e`, byte-for-byte equal
  to the builder's own hash.
- Real Excel COM recalculation on that exact published file: **0 mismatches across 374 cells**;
  the pivot's materialized grand-total row matches the independent oracle's per-profit-centre
  totals on all 15 profit centres.
- Content audit recorded; `mis.usp_wf5_finish` re-run (it is deliberately re-callable, same as
  WF-4's own finish proc) to flip `business_validated` to `True`.
- Workflow restored to `active=false`.

## What did NOT change

WF-1, WF-2, WF-3, and WF-4's tables, procedures, business logic, and live-validated outputs —
untouched. Inventory Automation and Google-MIS — untouched (read-only reference only). The
centralized INR 100 tolerance — reused, never a workflow-specific literal. No git commit or push.

## Open items for the next session

1. **The File Service Output-zone read gap** (above) — needs either a File Service capability
   change or a WF-6-level automated hand-off.
2. OQ-P2-01 / OQ-P2-02 — unchanged, still owner/Finance decisions, still non-blocking for every
   technical gate through WF-5.
3. No second, owner-directed independent audit has yet been requested for WF-5 (the pattern that
   caught WF-4's 4th round of defects) — worth doing before this is treated as fully closed.
4. WF-6 (Master Orchestrator) is the next natural phase; no inter-workflow wiring exists yet.

See `docs/migration/phase-7-wf5-offline.md` for the complete account (source analysis, input-
contract decision and evidence, full SQL/n8n/test inventories, and the full live-run detail).
