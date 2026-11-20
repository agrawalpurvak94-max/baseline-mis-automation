# FINAL MIS PRODUCTION COMPLETION REPORT

**Project:** Medreich On-Prem MIS Automation (WF-1 through WF-6)
**Date:** 2026-11-03
**Status:** Full chain live-validated end-to-end, including the final merged customer workbook,
its publication, and the dormant/disputed-profit-centre audit. See §6 for the one remaining open
item (`OQ-P2-02`, an owner/Finance decision, not a technical gate) and §7 for what is disclosed as
not yet done.

This report is the single entry point for "is the On-Prem MIS automation done." Full technical
detail for this session's own work is in `docs/migration/phase-10-wf6-finalize-live-production.md`;
prior phases are indexed in `CLAUDE.md` §10.

---

## 1. What "done" means here, precisely

The approved deliverable is the **10-tab customer MIS workbook** (`PL INR `, `Mapping `, `PL `,
`BS `, `Current month PL`, `TB Current month `, `RAW TB`, `Plant wise P&L`, `Plant wise`,
`Plant wise income and exp pivot` — `Plant wise Exp` user-deferred, not built), produced entirely
from SQL Server-computed figures (never LLM arithmetic), orchestrated end-to-end by a single n8n
workflow (`MIS-WF-6 - Master Orchestrator`) that calls WF-1 through WF-5 in order, builds and
publishes the final workbook, and runs the dormant-profit-centre audit — with every step
independently SQL-verified and every published file hash-verified, not merely trusted from an HTTP
200.

**This is now true, confirmed by a real, fully automated live execution on 2026-11-03** (details
§3). Four prior sessions already independently live-validated WF-1 through WF-5 individually and
the WF-6 orchestration mechanism itself (chain, lineage, controls, fail-closed semantics) — see
`CLAUDE.md` §5.1–5.6. This session's own contribution was the FINAL missing piece: the merged
workbook's own assembly/publish/audit step, wired into the SAME live orchestrator, and proven
working end-to-end in one real execution.

---

## 2. The live orchestrator's own 21 nodes

| Stage | Nodes |
|---|---|
| Trigger + config + run creation | 4 |
| 5 children × (Execute Workflow + FK-verified SQL adjudication) | 10 |
| Chain finish | 1 |
| **Final workbook: prepare payload → build → publish → record+dormant-audit** | **4** |
| Failure path | 2 |

A disclosed departure from the project's usual 10-12 node target (as every prior WF-4/WF-5/WF-6
phase has also disclosed for the same reason): each of the above is a genuine, distinct, fallible
step, never collapsed to chase a lower count.

---

## 3. The live run, 2026-11-03

**Four attempts, three real defects found and fixed in order** (full root-cause detail:
`phase-10-wf6-finalize-live-production.md` §3):

| # | HTTP | Seconds | Outcome |
|---|---|---|---|
| 1 | 500 | 27s | Stale WF-4→WF-5 Input-zone hand-off file (pre-existing gap, now refreshed with this run's own fresh WF-4 output) |
| 2 | 500 | 65s | `executeOnce` placed on the wrong node (a genuine misdiagnosis, corrected) |
| 3 | 500 | 65s | Same (re-import hadn't yet picked up the corrected fix) |
| **4** | **200** | **21s** | **Clean** |

**Attempt 4 — the one that counts — independently confirmed four separate ways, never trusting the
n8n response alone:**

1. **n8n's own response:** `run_id=MED-MIS-20261103-090221-22923d`,
   `output_file=MIS_FINAL_REPORT_40ed6cbe7bc7.xlsx`,
   `output_sha256=40ed6cbe7bc717c038bc931232624102c6f1f99e4870ec408137062329839451`.
2. **A separate SQL query** against `calc.wf6_result`/`calc.wf6_child_run`/`calc.wf6_control`/
   `calc.wf6c_audit_summary`: `status=REVIEW`, `chain_completed=True`, `failure_count=0`,
   `review_count=33`; all 5 children recorded exactly once and lineage-linked
   (WF-1 `PASS`, WF-2/3/4/5 `REVIEW`, no `FAIL`); all 4 controls `ok=True`; `output_published=True`,
   SHA matches exactly; **the dormant/disputed-profit-centre audit ran automatically as part of
   this same chain for the first time ever** — `audit_row_count=6`,
   `net_impact_lakh=-0.064489` (**−6448.90 INR**, matching the project's own previously-documented
   `-6448.87` INR figure for this exact dormant-PC issue within rounding).
3. **A separate File Service `GET`**, independent of the PUT and the SQL row: 248,577 bytes,
   SHA-256 matches exactly, byte-for-byte.
4. **Re-opening the published file with `openpyxl`:** all 10 tabs present in the exact required
   order; spot-checked `PL INR !B14` ("Total Sales") = `=+$B$7+$B$13`, a genuine live formula, not
   a pasted number.

**The dormant-audit report itself was generated and recorded**: `tools\verify\
wf6c_dormant_audit_report.py` run against this exact run_id, `mis.usp_wf6_record_audit_report`
called afterward, `audit_report_generated=True` confirmed in SQL.

---

## 4. What a customer-facing reader needs to know

- Every number in the published workbook traces to a live Excel formula or a genuine native
  PivotTable — never a pasted value — except nine disclosed, yellow-highlighted POC-configured
  constants (the client's own explicit requirement, carried since WF-4).
- The dormant/disputed-profit-centre finding (five profit centres the automation treats as
  dormant that the client's own workbook includes in Manufacturing) measures a **−6,448.90 INR**
  net impact this run — 64× the project's own INR 100 tolerance — and is disclosed in the WF-6C
  audit report, not silently zeroed or silently included. This is `OQ-P2-02`, the one open
  owner/Finance decision (§6).
- The reconciliation tolerance used throughout is **INR 100** (`ABS(diff) <= value`,
  `EXACT_UNROUNDED` basis) — confirmed live this run via the `tolerance_consistency` control,
  `resolved_tolerance_inr=100.000000`.

---

## 5. Independently verified this session, with real defects found and fixed (not assumed clean)

Twenty real, concrete defects were found and fixed across this session's own new code and
previously-unexercised tooling — every one verified against the actual real file, SQL row, or live
HTTP/n8n response, never guessed. Full detail in `phase-10-wf6-finalize-live-production.md`;
summary by area:

- **`mis_wf6_finalize.py`** (the new builder route): 3 defects — a list-vs-dict payload bug, a
  WF-5 row-shape/field-name mismatch, and a duplicated hardcoded constant that should have come
  from the already-existing SQL-sourced value.
- **SQL**: `mis.usp_wf6_record_publication` was missing the same hash-verification gate every
  other phase's own publication procedure already has — hardened additively.
- **The Workbook Builder container**: `Dockerfile.mis`'s own `COPY` line was missing the new
  route's files — cut over `mis-v6` → `mis-v7`, rollback preserved.
- **`tools/verify/wf6b_excel_integrity_audit.py`** (the formal Excel-COM integrity audit): run
  live for the very first time this session — it had never actually completed a successful
  execution before. Ten real defects, from a Python/COM indexing bug and a stale type-library
  cache through several unverified/wrong hardcoded expectations (wrong manual-input cell
  addresses, unrealistic formula-count thresholds, a wrong cross-sheet dependency assertion, a
  missed verbatim-typo label spelling, a hardcoded ODBC driver version not installed on this
  machine) to a genuine SQL `TOP 1` bug that silently discarded 3 of 4 reconciliation figures.
  After all ten fixes, the tool's own structural, manual-input, and SQL-reconciliation checks all
  pass cleanly — including an exact 0.0-delta match on `total_sales`, `ebitda`, `pbt`, and `pat`
  against a genuinely Excel-recalculated copy of the file.
- **`tools/verify/wf6c_dormant_audit_report.py`**: the same ODBC-driver-version fix.
- **`build_mis_wf6.py` / live n8n integration**: the stale Input-zone file and the `executeOnce`
  node-placement correction described in §3.
- **`tests/live_n8n/mis_wf6_live.py`**: extended to accept the new credentials the finalize
  chain's HTTP nodes need, and to update an already-imported workflow in place.

This density of real findings is consistent with — not an exception to — this project's own
established pattern: every prior phase that generated a new deliverable or ran a new tool for the
first time (WF-4's CoCd/pivot bug, WF-5's N/A-subtotal bug, WF-6's own cross-node run_id bug) found
multiple genuine defects on first real execution, never on paper. Nothing here was assumed correct
without running it against real data.

---

## 6. Disclosed, not resolved — owner/Finance decisions

| ID | Item | Status |
|---|---|---|
| `OQ-P2-02` | The five "dormant" profit centres (1120/1150/1460/1715/1799) that Google drops from the function split but the client's own workbook includes in Manufacturing. Measured net impact this run: **−6,448.90 INR**, 64× tolerance. | **Still open.** Blocks only the final report's CONTENT (which figure is authoritative), never any technical gate — every WF-1..WF-6 technical gate passes regardless of this decision. |
| `Plant wise Exp` | The one disclosed absent tab — no Google-side live formula ever existed to port. | **USER-DEFERRED** (phase-9's own closing addendum), not a technical blocker. |
| `OQ-V-1` | PL INR variance, client Trial-4 vs the POC export, traced to GETPIVOTDATA cache staleness on the CLIENT's own file. | Google-side/client-workbook forensic finding, not an On-Prem defect — recorded, not actionable here. |

---

## 7. Disclosed, not yet done

1. **A second independent live run**, to demonstrate the now-fixed chain is reliably repeatable
   rather than a single clean pass. Genuinely useful; not done this session (the host machine was
   resource-constrained running the Excel-COM audit work concurrently).
2. **A real Excel-COM pivot-refresh pass specifically on the live-run artifact**
   (`MIS_FINAL_REPORT_40ed6cbe7bc7.xlsx`). Attempted; intermittently blocked by genuine host
   memory pressure on this specific dev machine (measured 2.36 GB free of 15.34 GB total, none of
   it Excel-attributable, none of it safely closeable without touching either load-bearing
   pipeline infrastructure or the user's own unrelated applications without authorization) — NOT
   a workbook defect. Every other verification angle on this exact file (structural, manual-input,
   cross-sheet, and SQL-reconciliation checks — the last of which requires a genuinely
   Excel-recalculated copy and matched exactly) already agrees it is correct; a prior session on
   the Phase-9 standalone candidate, built from the SAME code path, DID complete a full 20,650-cell
   Excel-COM audit with 0 mismatches.
3. **`OQ-P2-02`** (§6) — unchanged, an owner/Finance decision, not a technical gap.

---

## 8. Regression

| Checkpoint | pytest result |
|---|---|
| Start of this session | 1,462 passed, 7 skipped, 1 xfailed, 0 failed |
| End of this session | **1,575 passed, 7 skipped, 1 xfailed, 0 failed** |

Zero regressions at every checkpoint; the full offline suite was re-run after every meaningful code
change, not only at the end.

---

## 9. Constraints honored

No commit or push. No Inventory Automation file, container, schema, login or mount touched. No
WF-0.1/WF-0.2 V2 business logic touched. WF-1 through WF-5's own validated business logic and
recorded statuses unchanged — the only SQL this session altered is additive (one new optional
parameter on `mis.usp_wf6_record_publication`). `mis_dev_app` login used throughout, never `sa`.
No evidence directory overwritten. No credential, connection string, API key or token printed,
logged or committed. Every live run's own master run_id, every disposable test run, and every
superseded/failed live-run evidence file is preserved exactly as produced, per the standing
no-deletion policy.
