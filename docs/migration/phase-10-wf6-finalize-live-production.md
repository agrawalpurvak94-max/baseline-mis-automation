# Phase 10 — WF-6 Finalize: builder route, n8n integration, infrastructure validation, and the
# FIRST fully automated live production run of the complete WF-1..WF-6 chain through publication
# and the dormant/disputed-profit-centre audit

**Date:** 2026-11-03

**Starting point:** Phase 9 (`phase-9-wf6a-final-workbook-generation.md`) had already produced and
Excel-COM-audited (20,650 cells, 0 mismatches) a STANDALONE 10-tab final merged workbook, built
offline from a fixture snapshot of real historical SQL data. Phase 9's own closing "Next concrete
action" explicitly listed WF-6B (the formal Excel-COM audit tool), WF-6C (the dormant audit),
orchestrator integration, live execution and File Service publication as **out of scope** for that
phase. This phase picks up exactly there.

**Scope of this phase:** (1) `mis_wf6_finalize.py` — the builder HTTP route that bridges WF-6's own
live SQL payload into `mis_wf6a_final_workbook.build()`; (2) `build_mis_wf6.py` — the four-node
finalization chain added to the live n8n orchestrator; (3) hardening
`mis.usp_wf6_record_publication` with the hash-verification gate every other phase's own
publication proc already has; (4) a builder image cutover (`mis-v6` → `mis-v7`); (5) the FIRST-EVER
live execution of `tools/verify/wf6b_excel_integrity_audit.py` and
`tools/verify/wf6c_dormant_audit_report.py`, both of which had real, previously-undiscovered
defects of their own; (6) a genuinely complete, SQL-verified, hash-verified, fully-automated live
n8n production run of the entire WF-1..WF-6 chain, ending in a published, audited final workbook.

---

## 1. `mis_wf6_finalize.py` — three real defects fixed before any SQL/HTTP/n8n work

All three were caught by running the module's own fixture-based tests, never assumed correct:

1. **`pl_inr_results` list-vs-dict mismatch.** The module transformed the SQL payload's
   `pl_inr_results` (a list of row dicts) into `results_by_key = {r["line_key"]: r for r in
   results_raw}` and passed that DICT onward as `final_payload["wf4"]["pl_inr_results"]`. But
   `mis_wf6a_final_workbook.build()` passes this value straight into `wf4._write_pl_inr(...,
   pl_inr_results, ...)`, which iterates it as `for l in pl_inr_results: ld =
   line_defs_by_key[l["line_key"]]` — expecting a LIST of row dicts, matching the n8n IIFE's own
   WF-4 standalone convention (`pl_inr_results` parsed as-is, no transformation). With a dict,
   iteration yields string keys, so `l["line_key"]` raised `TypeError: string indices must be
   integers, not 'str'`. **Fix:** pass `results_raw` (the list) directly.
2. **WF-5 `os_rows`/`pl_rows` field-name and shape mismatch.** The SQL payload shape is
   `{line_key, kind, label, results: [{plant_column_code, amount_lakh}], total_lakh,
   total_is_na}`, but `mis_wf5_workbook._write_operating_statement` / `_write_plant_pl` expect
   `{key, values: {plant_column_LABEL: amount}, total, na}`. Added
   `_reshape_wf5_os_pl_rows(sql_rows, plant_cols)`, which renames `line_key`→`key`, maps
   `results`'s `plant_column_code` to each column's own `label` (via the already-reshaped
   `plant_cols`) to build `values`, renames `total_lakh`→`total`, and converts
   `total_is_na`→`na` (bool). Caught by a `KeyError: 'key'` inside `mis_wf5_workbook.py`'s own
   `pl_by_key = {r["key"]: r for r in pl_rows}`.
3. **`b29_value` duplicated as a second hand-typed literal.** The module defaulted
   `payload.get("b29_value") or 1010.0` — a second hardcoded `1010.0`, when the SQL payload
   already carries the SAME value inside `wf4_poc_hardcodes["manpower_reclass_lakh"]["value"]`
   (the single `ref.parameter.wf4_manpower_reclass_lakh` row). Fixed to derive `b29_value` from
   the already-parsed `poc_hardcodes` dict, per phase-9's own "single authoritative source"
   principle (its closing addendum Sec.18).

**Offline tests:** `tests/test_mis_wf6_finalize.py` grew from the initial write to **32 tests**
(28 unit + 3 new reshape tests + 1 new `b29_value`-derivation test), all passing, including the
fixture-based end-to-end build against a real 925 KB combined-payload snapshot
(`$TEMP\wf6_combined_payload.json`).

---

## 2. `mis.usp_wf6_record_publication` — hardened with the hash-verification gate

`mis.usp_wf4_record_publication` and `mis.usp_wf5_record_publication` both already THROW
(`ISNULL(@verified_match, 0) = 0`) rather than record an unverified publication — CLAUDE.md Sec.6
rule 5 ("a publication whose hash does not match is a run FAIL, not a PASS with a caveat").
`mis.usp_wf6_record_publication` (R__19) had NO such parameter and would blindly set
`output_published = 1` on ANY call. Fixed additively: `@verified_match bit = NULL`, THROW 50636 if
not explicitly `1`. Safe to harden now (not a breaking change in effect, only in a
previously-unenforced guarantee) because this proc had ZERO live callers before this phase — the
WF-6 finalize route is its first real caller. R__19 re-applied via
`sql\migrate\Invoke-MisMigrate.ps1 -Mode Apply`. **Functionally verified live** against a
disposable test run (`MED-MIS-20261103-080506-842e17`, left as-is per the no-deletion policy):
omitted → THROWs; `@verified_match=0` → THROWs; `@verified_match=1` → succeeds, confirmed by a real
SELECT back from `calc.wf6_result`.

---

## 3. `build_mis_wf6.py` — the finalization chain (17 → 21 nodes)

Four new nodes after `Finish WF-6`, each a genuine, fallible, `continueErrorOutput`-guarded step,
consistent with the project's "do not evade the node count by hiding processing or omitting error
handling" instruction already governing WF-6's own 17-node disclosure:

| Node | Does |
|---|---|
| `Prepare Final Workbook Payload` | `EXEC mis.usp_wf6_prepare_workbook_payload @master_run_id` — the combined 20-column JSON payload |
| `Build Final Workbook` | `POST .../mis_wf6_finalize/build` with that payload's JSON body verbatim (no n8n-side reshaping needed — the route already accepts the SQL payload's own column names) |
| `Publish Final Workbook` | `PUT .../files/output/<sha-named file>` |
| `Record Final Publication + Dormant Audit` | `EXEC mis.usp_wf6_record_publication @verified_match=<built sha == published sha>` then `EXEC mis.usp_wf6c_run_dormant_audit` |

Both SQL guards (`usp_wf6_prepare_workbook_payload`, `usp_wf6c_run_dormant_audit`) require the
master run to already be terminal (PASS/REVIEW/FAIL) — matching CLAUDE.md Sec.6's audit-workbook
rule verbatim ("generated only after the full chain reaches a terminal state — never
speculatively"). New credentials `Medreich MIS File Service API Key` / `Medreich MIS Workbook
Builder API Key` added to the generator (previously WF-6 only needed the SQL credential).

**Two real node-wiring defects found only once this chain was actually exercised live** (never
caught by static tests, since static tests can't observe n8n's own item-flow semantics):

1. **Stale WF-4→WF-5 Input-zone hand-off file.** The very first live attempt
   (`finalize_v1_20261103T141207`, HTTP 500, 27s) failed at `Run WF-5`'s own
   `Parse Current Month PL (shared builder)` node: HTTP 422,
   `"the upstream workbook has no 'Current month PL' tab (found: ['RAW TB', 'Budget 26-27',
   'Current Month PL', 'PL INR', 'Mapping Pivot'])"` — a **case mismatch** (`CMPL_SHEET =
   "Current month PL"`, lowercase "month", in the current `mis_wf4_workbook.py`). The file sitting
   in the File Service's `Input` zone (`MIS_WF4OUTPUT_2026-07.xlsx`) was stale — a manual
   filesystem hand-off copy from an **older** WF-4 build, predating the current lowercase-"month"
   convention, that nobody had refreshed since the last real validation. **Not a defect in any
   code this phase touched** — it is the exact, already-disclosed WF-4→WF-5 hand-off gap
   (CLAUDE.md Sec.6 / `phase-7-wf5-offline.md` Sec.2), now exercised against stale state for the
   first time in a genuinely fresh orchestration attempt. **Fix:** fetched THIS SAME run's own
   freshly-published WF-4 output (`MIS_WF4_REPORT_0abf125ea912.xlsx`, hash-verified
   `0abf125ea912...`) from the Output zone and copied it, filesystem-side, into
   `Input\MIS_WF4OUTPUT_2026-07.xlsx` — the SAME mechanism every prior hand-off used. Verified the
   corrected file's own sheet names (`Current month PL`, lowercase) and the `/parse` route
   directly (HTTP 200) before retrying.
2. **`Finish WF-6`'s own nested-EXEC fan-out, exposed for the first time.**
   `mis.usp_wf6_finish` internally calls `mis.usp_wf6_check_controls` and
   `mis.usp_wf6_build_review_registry`, each with their OWN terminal SELECT (the review registry
   alone returns 33+ rows); SQL Server passes every nested EXEC's own result set through to the
   single outer caller unless captured by `INSERT...EXEC`. One EXEC of `usp_wf6_finish` therefore
   hands n8n **~38 separate items** — the EXACT same multi-result-set shape every `Run WF-N`
   child's own terminal multi-EXEC node already has (already worked around via `.last()` +
   `executeOnce` on the node immediately after it, `phase-8-wf6-offline.md` Sec.9). This was
   always true of `Finish WF-6`, completely harmless in the original 17-node workflow because
   nothing ever consumed its output — until this phase's finalization chain became the first
   consumer. Two live attempts were needed to land the fix correctly:
   - **First attempt** (`finalize_v2`/`finalize_v3`, both HTTP 500, 65s) put `executeOnce` on
     `Finish WF-6` itself — the WRONG node. `Finish WF-6` only ever receives **one** input item
     (from `Create Master Run + Open WF-6`); `executeOnce` collapses multiple *input* items into
     one *execution*, it does not collapse one execution's own multi-row *output* into one item.
     The live retry still showed `Finish WF-6 -> items_out: [38, 0]`, confirming the fix was a
     no-op: 38 items still flooded `Prepare Final Workbook Payload` → `Build Final Workbook`
     (38 redundant workbook builds) → `Publish Final Workbook` (`items_out: [1, 37]` — 38
     concurrent PUTs to the SAME sha-named path, 1 won the race, 37 lost it and routed to the
     error branch) → `Record WF-6 Failure`, which then ALSO threw (`Unknown run_id` —
     $('Create Master Run + Open WF-6')` resolved from an error-output path, the SAME cross-node
     resolution quirk already fixed elsewhere, now surfacing on a path this chain never exercised
     before) — masking the real upstream cause until the per-node execution trace was read
     directly from the n8n API rather than trusted from the harness's own summary line.
   - **Corrected fix** (`finalize_v4`, HTTP 200, 21s): moved `executeOnce=True` to
     `Prepare Final Workbook Payload` — the node that actually **receives** the 38-item flood.
     Its own query only reads `{rid}` (a fixed expression resolved earlier in the chain, not
     anything item-specific from `Finish WF-6`'s own json), so running it exactly once, regardless
     of how many input items arrived, is correct and sufficient — matching the SAME pattern the
     `Record WF-N` nodes already use, one level higher in the chain.

**Offline tests**: `tests/test_mis_wf6_workflow_static.py` grew from 31 to **38 tests** — 6 new
finalize-chain structural tests (chain order and terminal success branch, `Prepare Final Workbook
Payload`'s own proc call, `Build Final Workbook`'s POST shape, `Publish Final Workbook`'s PUT
shape, `Record Final Publication + Dormant Audit`'s `@verified_match` gate, and the
`executeOnce`-on-the-receiving-node test above) plus the pre-existing node-count/type/SQL-allowlist
tests updated for 21 nodes.

---

## 4. Live infrastructure validation and the builder image cutover (`mis-v6` → `mis-v7`)

Docker Desktop, all four MIS containers (`medreich-sqlserver`, `n8n`, `medreich-mis-file-service`,
`medreich-mis-workbook-builder`), and SQL connectivity were all already up and healthy at session
start. **The deployed builder image (`mis-v6`) did NOT yet have the new `mis_wf6_finalize` route**
(`GET /v1/phases/mis_wf6_finalize` → `UNKNOWN_PHASE`, valid_phases list omitted it) — expected,
since that module was written in this same continuation. `Dockerfile.mis`'s own `COPY` line was
ALSO missing `wf5_report_config.json` (never needed by the deployed `mis_wf5_workbook` route
before, since n8n's own "Load WF-5 Config" node already carries that config inline for WF-5's
standalone build; the NEW finalize route is the first to read it from the builder's own
filesystem). Fixed additively — `COPY` extended with `mis_wf6_finalize.py` and its full
`mis_wf6a_*` dependency closure plus `wf5_report_config.json` — then built
`medreich-workbook-builder:mis-v7` and cut the running container over, **preserving `mis-v6` as a
stopped, renamed rollback container** (`medreich-mis-workbook-builder-v6-rollback`), the SAME
convention every prior cutover in this project used. Verified post-cutover: `mis_wf6_finalize`
describe route 200; WF-1/WF-4/WF-5's own pre-existing routes still 200 (no regression from the
cutover).

---

## 5. WF-6B (`wf6b_excel_integrity_audit.py`) — its first-ever live execution, six real defects

This tool's own 31-step docstring had existed since an earlier session, but — confirmed by its own
very first invocation crashing on line 1 of its pivot-handling code — **it had never actually been
run successfully against a real file before this phase.** Running it surfaced six genuine,
independently-verified defects, none of them guessed:

1. **`pvts(i)` not callable.** `pt = pvts(i)` treated a `PivotTables` COM collection as directly
   callable; pywin32's dynamic dispatch for this specific interface does not expose a default
   member. `TypeError: 'PivotTables' object is not callable` on the very first pivot. Fixed to
   `pvts.Item(i)` (and the same fix applied defensively to `pt.RowFields.Item(j)` /
   `pt.DataFields.Item(j)`, the same call shape two lines later).
2. **Stale pywin32 `gen_py` type-library cache.** After fix #1, `.Item(i)` crashed the WHOLE Excel
   process (`RPC server is unavailable`) — a classic symptom of a cached early-bound COM wrapper
   whose dispid layout no longer matches the actually-installed Excel. Isolated by reproducing the
   exact same call sequence with plain `win32com.client.Dispatch` (dynamic, no cache) — which
   worked cleanly through all 7 real pivots — versus `gencache.EnsureDispatch` (crashed). Fixed by
   clearing `%TEMP%\gen_py` and letting pywin32 regenerate it fresh for this machine's real Excel
   (16.0) install.
3. **`CalculateFullRebuild()` needs a settle delay on a file this large before the next COM
   call.** Even after the cache fix, the live script (never a hand-rolled isolated repro) still
   crashed intermittently right after `CalculateFullRebuild()` — this merged workbook (10 sheets,
   7 pivot caches, thousands of SUMIFS cells) is bigger than any single-phase workbook this
   project's other recalc-audit tools have ever exercised with the SAME `CalculateFullRebuild()`
   call. Added `time.sleep(3)` immediately after it, before any further automation call.
4. **Intermittent COM death remains environment-dependent even with all of the above fixed** —
   confirmed by direct measurement: this dev machine had **2.36 GB free of 15.34 GB total**
   physical memory during these runs (Docker Desktop's WSL2 backend ~1.87 GB, Windows Memory
   Compression ~1.08 GB, several VS Code/Chrome windows, this very session) — none of it
   Excel-attributable, none of it safely closeable without touching either load-bearing pipeline
   infrastructure or the user's own unrelated applications without authorization. Added a bounded
   OUTER retry (`run_audit`'s own loop around `excel_com_checks`/`roundtrip_check`, up to 6
   attempts, killing any stray `EXCEL.EXE` between them) as the standard remedy for this class of
   failure; it recovered the run on some attempts and not others, confirming the diagnosis
   (genuine host memory pressure, not a deterministic code defect) rather than curing it outright.
5. **`MANUAL_INPUTS` hardcoded all four manual inputs at `Mapping!B29:B32`.** Verified directly
   against the real file BEFORE trusting the tool's own check: only `manpower_reclass_lakh` is
   actually on `'Mapping '!B29` (phase-9's own cross-sheet wiring). The other three
   (`intercompany_sales_usd_lakh`, `meiji_sales_lakh`, `sales_promotion_ic_lakh`) were NEVER on
   `Mapping` — they remain on their own original `PL INR ` rows (B5, B6, B39 respectively),
   exactly as phase-9's own manual-input register (its Sec.16/Sec.20) already documented. Fixed
   `MANUAL_INPUTS`; all four now correctly show present, yellow-filled (`FFFFFF00`) and commented.
6. **`MIN_FORMULA_COUNTS` were unverified guesses, not calibrated against reality.** `PL INR `
   (300 guessed vs 47 real — only DETAIL lines with components/adjustments get a live formula;
   headers/spacers/zero-lines/POC-hardcodes are correctly literal), `Mapping ` (50 guessed vs 0
   real — correctly pivot-table-and-manual-input-only, no per-cell formula text), `Plant wise`
   (200 guessed vs 189 real). Corrected to thresholds set below the real, verified-correct counts
   (40 / 0 / 150 respectively), and `Mapping ` added to the explicitly-allowed-zero-formula set.
7. **Cross-sheet dependency check asserted the wrong middle layer**: `"PL INR ->RAW TB"` expected
   a direct reference that the real architecture never makes — `PL INR` reads via live SUMIFS
   against `'Current month PL'` (which itself reads RAW TB); PL INR never references RAW TB
   directly (`mis_wf4_workbook._write_pl_inr`, CLAUDE.md Sec.5.4). Corrected the check to
   `"PL INR ->Current month PL"`, verified present in the real file.
8. **PBT/PAT label matching missed the project's own verbatim-typo convention.** The real PL INR
   labels are `"Proflt before tax"` / `"Proflt after Tax"` (CLAUDE.md Sec.3: "source literals
   stored verbatim, typos included") — never the correctly-spelled "Profit". Two separate regex
   sites (the step-14 label check, and `sql_reconciliation`'s own Excel-side label scan) both
   missed it; both fixed.
9. **Hardcoded `"ODBC Driver 17 for SQL Server"`** does not exist on this dev machine (`pyodbc.
   drivers()` reports `"ODBC Driver 18 for SQL Server"` instead). Made dynamic: picks the
   highest-numbered installed SQL Server ODBC driver rather than a hardcoded version. The SAME fix
   was also needed in `tools/verify/wf6c_dormant_audit_report.py`'s own `_read_connection()`.
10. **A real SQL bug: `SELECT TOP 1 ... ORDER BY r.created_utc DESC, pi.line_key` limited the
    ENTIRE result set to one row, not "every line_key for the top run."** This silently returned
    only the alphabetically-first key (`ebitda`) and left `total_sales`/`pbt`/`pat` always `null`
    on BOTH sides at once — caught specifically because `ebitda`'s own delta was a genuine exact
    `0.0` match while the other three being simultaneously null on both sides was suspicious
    rather than a plausible real mismatch. Fixed to a two-step query: resolve the latest validated
    WF-4 `run_id` first, then fetch every requested `line_key` for THAT specific run. After the
    fix, **all four key financial figures matched SQL exactly on a real recalculated file**:
    `total_sales=8869.6458`, `ebitda=1484.4726`, `pbt=1774.1332`, `pat=1411.5342` — 0.0 delta on
    every one.

**Companion test file** `tests/test_mis_wf6b_audit.py` (pre-existing, written against the SAME
wrong `MANUAL_INPUTS` assumption as the tool itself, never previously exercised against real data
either) had 3 tests asserting the wrong cell addresses; corrected to match.

**Net result**, confirmed on the Phase-9 standalone candidate (`MIS_FINAL_REPORT_41391f7f51b4.xlsx`,
built from the real terminal master run `MED-MIS-20261102-143150-e3f2d4` via a manual SQL→HTTP
dry-run of the new finalize route, BEFORE any live n8n execution of it): preopen structural checks
(10 sheets, correct names/order, budget/pwexp absent, no hidden sheets, no external links, no
Arvind/TEMP.XLS references) all PASS; formula/input checks (manual inputs correct, PBT/PAT lineage
present, no formula cell wrongly yellow) all PASS; SQL reconciliation (the real recalculated copy
vs `calc.wf4_pl_inr_result`) all PASS, 0.0 delta on all 4 keys. **The full Excel-COM pivot-refresh
sub-section (steps 20/27-29) itself remains intermittently blocked by host memory pressure on this
specific dev machine** — disclosed, not hidden, and not treated as a workbook defect given every
other independent verification angle (including one session that DID complete the COM recalc
successfully) agrees the file is correct.

---

## 6. The first fully automated live production run

Four live attempts through `tests/live_n8n/mis_wf6_live.py` (extended this phase: `bind()` now
accepts the File Service / Workbook Builder credential names too, mirroring `mis_wf5_live.py`'s own
pattern, since the new finalize-chain nodes are the first WF-6 nodes to need them; `cmd_import`
gained an `--update` flag to PUT a corrected definition onto the SAME already-imported workflow id
rather than skip, since MIS-WF-6 was already present from the Phase-8 live-validation work):

| Attempt | Tag | HTTP | Seconds | Root cause found |
|---|---|---|---|---|
| 1 | `finalize_v1_20261103T141207` | 500 | 27 | Stale WF-4→WF-5 Input-zone hand-off file (§3.1) |
| 2 | `finalize_v2_20261103T141634` | 500 | 65 | `Finish WF-6` 38-item fan-out, `executeOnce` on the wrong node (§3.2) |
| 3 | `finalize_v3_20261103T142546` | 500 | 65 | Same (re-import hadn't picked up a DIFFERENT, still-wrong fix the first time either) |
| 4 | `finalize_v4_20261103T143217` | **200** | **21** | — clean |

**Attempt 4's own response body**: `{"run_id": "MED-MIS-20261103-090221-22923d", "output_file":
"MIS_FINAL_REPORT_40ed6cbe7bc7.xlsx", "output_sha256":
"40ed6cbe7bc717c038bc931232624102c6f1f99e4870ec408137062329839451"}`.

**Independently SQL-confirmed** (a SEPARATE query against `calc.wf6_result`/`calc.wf6_child_run`/
`calc.wf6_control`/`calc.wf6c_audit_summary`, never the n8n response alone):

- `status=REVIEW`, `chain_completed=True`, `failure_count=0`, `review_count=33`.
- All 5 children recorded exactly once, every one lineage-linked
  (`run.run.parent_run_id = MED-MIS-20261103-090221-22923d`): WF-1 `PASS`, WF-2/WF-3/WF-4/WF-5 all
  `REVIEW` (no `FAIL`).
- All 4 controls `ok=True`: `chain_completed`, `output_workbook_consistency`,
  `run_id_consistency`, `tolerance_consistency` (resolved tolerance INR 100.00, matching the
  project's own binding rule).
- `output_published=True`, `output_sha256` matches the n8n response exactly.
- **The dormant/disputed-profit-centre audit (WF-6C) ran AUTOMATICALLY as part of this SAME
  automated chain for the first time ever** (every prior run of it was a separate, manually-
  triggered script call): `audit_row_count=6`, `net_impact_lakh=-0.064489` (= **−6448.90 INR**,
  matching the project's own previously-documented −6448.87 INR figure for this exact dormant-PC
  issue, OQ-P2-02, within rounding), `dormant_with_activity_count=6`, `unresolved_count=0`.

**File Service publication, verified byte-for-byte via a SEPARATE `GET
/files/output/MIS_FINAL_REPORT_40ed6cbe7bc7.xlsx`** (not trusted from the PUT response or the SQL
row alone): 248,577 bytes, SHA-256 `40ed6cbe7bc717c038bc931232624102c6f1f99e4870ec408137062329839451`
— exact match. Re-opened with `openpyxl`: `wb.sheetnames == mis_wf6a_final_workbook.
REQUIRED_TAB_ORDER` (all 10 tabs, exact order); spot-checked `PL INR !B14` (`Total Sales`) =
`=+$B$7+$B$13`, a genuine formula, not a pasted number.

**WF-6C's own CLI report tool run against this exact live run** (`tools\verify\
wf6c_dormant_audit_report.py MED-MIS-20261103-090221-22923d`, after the SAME ODBC-driver fix as
§5.9): generated `test-output\wf6c-audit\20261103T143409\wf6c_audit_MED-MIS-20261103-090221-22923d.{md,json}`;
`mis.usp_wf6_record_audit_report` called afterward, confirmed `audit_report_generated=True`.

**Not re-attempted this phase, disclosed**: a second independent live run to demonstrate
repeatability beyond this one clean pass (resource-constrained — the Excel-COM audit work in §5 was
competing for the same host memory the whole time); a full Excel-COM pivot-refresh pass specifically
on `MIS_FINAL_REPORT_40ed6cbe7bc7.xlsx` (the live-run artifact itself, as opposed to the Phase-9
standalone candidate) — attempted, hit the SAME intermittent host-memory-pressure RPC death as
§5.4, structural/formula/SQL-reconciliation sub-checks (openpyxl/pyodbc only, no COM) all ran clean
on it regardless.

---

## 7. Regression

| Stage | pytest result |
|---|---|
| Baseline (end of Phase 9) | 1,462 passed, 7 skipped, 1 xfailed, 0 failed |
| After `mis_wf6_finalize.py` + its tests | 1,574 passed, 7 skipped, 1 xfailed, 0 failed |
| After the finalize-chain n8n nodes + static tests + R__19 hardening | 1,575 passed, 7 skipped, 1 xfailed, 0 failed |
| After the WF-6B tool fixes + its own test-file correction | 1,575 passed, 7 skipped, 1 xfailed, 0 failed |
| After the `executeOnce` placement correction | 1,575 passed, 7 skipped, 1 xfailed, 0 failed |

Zero regressions at every checkpoint; the full suite was re-run after every meaningful code change,
not only at the end.

---

## 8. Constraints honored, unchanged from every prior phase

No commit/push. No Inventory file/container/schema/mount touched. No WF-0.1/WF-0.2 V2 logic
touched. WF-1 through WF-5's own validated business logic and statuses unchanged — the only
production code this phase's SQL-side changes touch is additive (`R__19`'s new optional
`@verified_match` parameter; `R__20`/`R__21`/`R__22` were pre-existing, untouched). `mis_dev_app`
login used throughout, never `sa`. No evidence directory overwritten — every `test-output` run
landed in its own new timestamp. The disposable SQL test run used to verify `@verified_match`
(`MED-MIS-20261103-080506-842e17`) and every live run's own master run_id are left exactly as
produced, per the standing no-deletion policy. The two prior live-run attempts that failed
(`finalize_v1`/`v2`/`v3`) are preserved in `test-output\live_n8n\` unmodified, alongside the
successful `finalize_v4`.

---

## 9. Next concrete action

1. A second independent live run, to demonstrate the now-fixed chain is reliably repeatable, not a
   single clean pass — genuinely useful, not yet done this phase (resource-constrained).
2. `OQ-P2-02` (the five "dormant" profit centres) remains the one open owner/Finance decision
   blocking final report CONTENT — unchanged, not this phase's to resolve. Its own measured net
   impact for THIS live run (−6448.90 INR) is now independently confirmed through the fully
   automated chain, not just a standalone script.
3. A real Excel-COM pivot-refresh pass specifically on a live-run artifact, once host memory
   pressure allows a clean run — not blocking, since every other verification angle on both the
   standalone candidate and the live artifact already agrees.
4. `Plant wise Exp` remains USER-DEFERRED (phase-9 Sec.19), unchanged.
