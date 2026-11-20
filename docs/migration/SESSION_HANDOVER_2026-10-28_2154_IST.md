# Session Handover — 2026-10-28 21:54 IST — WF-4 Independent Re-Audit (Round 4)

**Trigger:** the owner was not satisfied that the prior round's claims ("3,067 SUMIFS audited, 0
missing qualifiers, 1,205 tests pass") were sufficient evidence, and flagged a specific `PL INR`
formula pattern from a screenshot as suspicious. Full detailed trail:
`docs/migration/phase-6-wf4-offline.md` §10. This file is a short pointer; it does not duplicate
that detail.

## What was found

Tracing the owner's screenshot down (it turned out to be from the client's own
`Trial MIS\Medreich India - Trial - 2.xlsx`, not the On-Prem output — resolved by direct
inspection) surfaced **five real defects**, none caught by any of the project's prior checks
because every prior check only ever re-read a cached value SQL/Python had stamped in
independently, never a value an actual spreadsheet engine computed:

1. PL INR's component join compared a component's WF-4 report `section` against `op_main` (a
   different, raw BS_PL vocabulary) — never matched, so every DETAIL component's formula
   evaluated to 0 on real recalculation.
2. RAW TB row 5 was missing every plant/profit-centre code header.
3. A Budget SUBTOTAL formula's `IFERROR($C$n,0)` didn't catch a literal `"N/A"` text sibling,
   producing a cascading `#VALUE!` through EBITDA/EBIT/PBT/PAT on recalculation.
4. A DETAIL line defined only by adjustments (no components, no hardcode) fell through every
   branch and left its Actual cell blank — Excel treats blank as 0, so PBT/PAT were wrong on
   recalculation.
5. A vestigial dead branch in the old join helper, removed during the rewrite.

**Key enabling discovery:** Excel Desktop (Office16) was installed and signed in on this machine
the whole time — only `pywin32` was missing. `tools/verify/wf4_excel_recalc_audit.py` (new,
standalone, outside `services/`, never imported by pytest or the Docker image) now drives it via
COM to force a real recalculation and diff cached vs. recalculated values. This is the first time
anything in this project's history has actually *evaluated* a WF-4 formula rather than
pattern-matching its text or independently recomputing its expected value in parallel.

## What changed

| File | Change |
|---|---|
| `services/mis_workbook_builder/mis_wf4_workbook.py` | GL-exact PL INR component join (keyed on `section`, not `op_main`); RAW TB row-5 unit/plant headers; `IFERROR(N(...),0)` in Budget SUBTOTAL formulas; adjustments-only DETAIL lines no longer fall through blank |
| `sql/repeatable/R__15_mis_wf4_procs.sql` | `facts` JSON now selects `f.section`; new `mis.usp_wf4_record_content_audit`; `mis.usp_wf4_finish`'s `business_validated` now also requires a passed content audit (`status` itself is unchanged — see phase-6 doc §10 for why) |
| `sql/migrations/V0019__mis_wf4_content_audit.sql` | new — `calc.wf4_result.content_audit_passed` / `content_audit_evidence_path` |
| `tests/test_mis_wf4_workbook.py` | +5 regression tests (13 → 18) — PL INR previously had none |
| `tools/verify/wf4_excel_recalc_audit.py` | new — standalone real-Excel-recalculation verification script |
| `CLAUDE.md` (repo + OneDrive mirror, kept in sync) | §5.4, §6, §8, §9 updated |
| `docs/migration/phase-6-wf4-offline.md` | new §10 (this round), §11 (next action, updated) |
| `docs/migration/mis-workbook-builder-inventory.md` | header note updated |

## Verified evidence

- Full offline suite: **1,210 passed, 7 skipped, 1 xfailed, 0 failed** (`pytest -q --tb=short`).
- Real-Excel recalculation (`tools/verify/wf4_excel_recalc_audit.py`) against the actual
  live-published file: **4,137 formula cells checked, 0 mismatches** beyond the INR 100 tolerance.
- SQL smoke test (`Invoke-Wf4SqlSmoke.ps1`): all reconciliation checks clean; PL INR key figures
  unchanged from before this round (`total_sales=8869.6458`, `ebitda=1484.4726`, `pbt=1774.1332`,
  `pat=net_pat=1411.5342`) — confirming the fix corrected the WORKBOOK FORMULAS, not SQL's own
  already-correct numbers.
- Live n8n execution: run_id `MED-MIS-20261028-162105-a4b38e`, HTTP 200 (7s), workflow restored
  `active=false`.
- Published file: `MIS_WF4_REPORT_849f894fe5a5.xlsx`, SHA-256
  `849f894fe5a50196e35e529f3107a210c8c9f7b3f6af3afa4c304b7172fc3a1f` — independently recomputed
  from the on-disk file and matched exactly.
- Final SQL state for this run: `status=PASS_WITH_WARNINGS`, `output_published=True`,
  `content_audit_passed=True`, `business_validated=True`.

## Known limitations / disclosed, not fixed

- The real-Excel recalculation is a **manual** verification step by design — the Docker builder
  container has no Office and never will, so it cannot be part of the automated n8n pipeline. The
  new `content_audit_passed` flag records whether it (or the equivalent offline recompute/text
  checks) ran and where the evidence lives; it does not pretend to automate the recalculation
  itself.
- `content_audit_passed` is NOT folded into `status` (only into `business_validated`) — a content
  audit can only run after the published file exists, which is after `usp_wf4_finish` has already
  run once; `mis.usp_wf4_finish` is safe to call a second time (confirmed live this session) to
  pick up a freshly-recorded content audit.
- OQ-P2-01, OQ-P2-02, OQ-P1-02 remain open and unaffected by this round (§7 of `CLAUDE.md`).
- `MIS_WF4_REPORT_8f56f40ac2aa.xlsx`, `MIS_WF4_REPORT_727c8c343e87.xlsx`, and
  `MIS_WF4_REPORT_3ace20320bf2.xlsx` all remain on disk (no-deletion policy) but are now KNOWN
  defective or superseded by `MIS_WF4_REPORT_849f894fe5a5.xlsx`.

## Next concrete action

Same as before this round (`CLAUDE.md` §11 / phase-6 doc §11): WF-5 (Plant-wise P&L / OBR) is next,
offline-first, now additionally budgeting for a real-engine recalculation pass
(`tools/verify/wf4_excel_recalc_audit.py` generalizes directly) as part of that phase's own
dedicated content-level test module from day one — not retrofitted after a live defect, which has
now happened four times across WF-4 alone.
