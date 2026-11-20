# Spike 0 — Closure Findings Report

**Date:** 2026-10-22 · **Status:** Spike 0 ACCEPTED by the owner as a successful *synthetic-data feasibility test*, subject to the limitations below.
**Scope of this report:** documentation only. No Spike 0 file, result, hash or baseline was modified; this report only adds a new file. Evidence index: §9.
**Environment actually tested:** Windows 11 Home (10.0.26200), Microsoft Excel 16.0.20430 x64 Click-to-Run *retail* (`HomeStudent2021Retail`), Python 3.12.10, openpyxl 3.1.5, lxml 6.1.3; an **interactive logged-on user session** (the user's own Excel was open during some jobs). Synthetic data only (299 GL rows, 15 profit centres, 8 sheets, 3 pivots).

---
## 1. Verified capabilities (evidence-backed)
| ID | Capability | Evidence (Spike 0) |
|---|---|---|
| V-1 | Create an 8-sheet workbook with the client's exact sheet names **including trailing spaces**, 1,551 formula cells, merges and N/A/blank/zero cells | R1: 32/32 checks (`R1_workbook_fidelity.json`) |
| V-2 | Formula text, merged ranges, the 3 pivot tables and the 26 pivot-cache field names (with trailing spaces) survive Excel open → refresh → save | R1 (after expanding Excel's shared formulas) |
| V-3 | **Native pivot tables can be authored directly as OOXML** (cache definition + records + 3 table definitions) and are accepted by Excel as PivotTables with the exact source `'Current month PL'!R5C1:R304C26`, 299 records, exact data-field names | R2 (j11), `verify_j11_V0r_full.json` |
| V-4 | Excel (`PivotCache.Refresh()`) produces pivot output equal to independently computed aggregates (all leaf rows, 4 function totals, 15 profit-centre totals) within INR 100 | R3/R7 |
| V-5 | Full recalculation of 1,495 formula cells plus VLOOKUP/IFERROR/SUMIF/SUBTOTAL/guarded percentages matches independent calculation; error cells are identifiable **by type** | R5 |
| V-6 | `GETPIVOTDATA` returns correct values including for an item whose name has a trailing space; `SUMIF` over pivot output *by cell address* works | R6 |
| V-7 | A second refresh is idempotent (range digests identical after pass 1 and 2, and identical to a separate earlier run) | R8-excel |
| V-8 | Refresh, recalc, `SaveCopyAs`, close complete **with Excel alerts enabled** without a blocking dialog (9 s) | j30 |
| V-9 | Stale state is observable: after mutating source cells in Excel without refresh, pivot-driven read-outs still show the old values (5/5 variants) | R4-excel |
| V-10 | An OOXML-only freshness detector correctly judged 7/7 fixtures, flagged 5/5 Excel-saved stale copies, and did not flag a healthy Excel-saved copy | R4-ooxml / R4-excel |
| V-11 | A separate Excel process can be started, identified by PID, supervised with a timeout, and force-stopped **by verified PID only** while the user's own Excel stays untouched | j30, j31 |
| V-12 | Existing Python oracles can be imported **in place, read-only** (bytecode disabled, caches redirected) without altering the parent repository | WF-6 oracle contrast; parent `__pycache__` unchanged |

## 2. Known failure modes (observed)
| ID | Failure mode | Consequence | Required defence |
|---|---|---|---|
| K-1 | **Excel refresh succeeds silently when the source range is not extended** (row 305 appended outside `A5:Z304`): values unchanged, no error | silent data loss | source-row-count check against the cache range (C-1, C-3) |
| K-2 | **Excel refresh succeeds silently when a source header is renamed**: all three pivots lose the `Grouping ` row field and shrink (`A4:F26`→`A4:E10`); `GETPIVOTDATA` becomes `#REF!` | structurally broken report; cache looks fresh | header check, pivot-field check, footprint check, error scan (C-2, C-4, C-5, C-7) |
| K-3 | The OOXML freshness detector judged the K-2 refreshed copy **fresh** (cache fields had been rewritten to match the renamed header) | **freshness alone ≠ correctness** | never accept on freshness alone (§6) |
| K-4 | An authored pivot with no rendered output cells makes `GETPIVOTDATA` return **0** silently (not `#REF!`) until refreshed | zero looks like a value | zero-valued GETPIVOTDATA check (C-8) |
| K-5 | `IFERROR(GETPIVOTDATA(..),"MISSING")` masks a missing item | masked failure | forbid `IFERROR` around read-outs; scan for text sentinels |
| K-6 | `Quit()` leaves Excel running if COM wrappers are not released (3 early jobs needed a verified-PID kill) | orphan process | release references + GC before `Quit()`; PID verification |
| K-7 | `Workbooks.Open` with the 15-argument `[Type]::Missing` form fails in this Excel build (16.0.20430) | job failure | use the simple form; pin Excel build in the environment record |
| K-8 | Passing `System.Decimal` (from JSON) into `Range.Value2` fails ("Specified cast is not valid") | job failure | convert to `double` |
| K-9 | openpyxl here writes inline strings; Excel re-saves with shared strings and shared formulas | parsers that assume one form fail | parser must handle both (shared-formula expansion) |
| K-10 | Machine restart removed the user's Excel process between sessions | process baselines must be re-captured per session | capture Excel PIDs at the start of every job (already done) |

## 3. Prototype-only validation (design evidence, NOT production proof)
| ID | Item | Why it is prototype-only |
|---|---|---|
| P-1 | Fail-closed control evaluator (`failclosed_harness.py`): 17 control-data fault cases + positive control, tri-state completeness | written by us to encode the intended policy; it proves the policy is expressible, not that production code behaves so |
| P-2 | Audit-registry write failures (read-only file, missing location → `FAILED_REGISTRY`, nothing published) | a local JSONL file, not the SQL `ctl.run_registry` |
| P-3 | `result_guard.py`: 22 malformed/stale/inconsistent Excel-job-result cases rejected | guards our own Spike 0 result format |
| P-4 | OOXML freshness detector | validated on synthetic files produced by our generator and by Excel from them |
| P-5 | Oracle contrast: the existing WF-6 functions are fail-open on empty/partial inputs (§8) | observed on synthetic dicts |

## 4. Untested scenarios (explicitly NOT claimed)
Builder-computed pivot output cells (non-Excel route) · any recalculation engine other than desktop Excel (LibreOffice not installed) · `GETPIVOTDATA` outside Excel · a **genuine** (unsimulated) Excel/COM hang · repair prompts for corrupted pivot XML · Protected View · files in OneDrive-synced folders · atomic publish of the client+audit pair · production-size workbooks and performance · more than one concurrent Excel job · SQL-vs-oracle parity (Spike 1) · the client's real pivot set (6+6 pivots, page-field variants) · `GETPIVOTDATA` against compact/outline pivot layouts.

## 5. Implications for the Workbook Builder contract
1. **A successful refresh is not an acceptance signal.** Acceptance = refresh succeeded **and** all checks of §6 pass (K-1, K-2, K-3).
2. The contract must carry, per pivot, a **declarative expectation**: source sheet+range (computed from SQL row/column counts), cache field list (exact, with spacing), row/column/page/data fields, **footprint** (range1/range2), and expected rendered labels.
3. Pivot output must be **verified against SQL aggregates**, not against the workbook's own cells.
4. Read-outs must not be wrapped in `IFERROR`; any text sentinel in a numeric read-out cell is an error.
5. The builder must treat **zero** as a value that needs proof: an expected-non-zero read-out returning 0 is a failure (K-4).
6. The Excel step is a **bounded, supervised job**: new process, PID capture, timeout, PID-verified termination, no reuse of job names, input/output paths restricted to the job area, results validated by a guard before use.
7. Two parsers (inline strings / shared strings; explicit / shared formulas) are required wherever OOXML is inspected.
8. The environment record must pin Excel build and edition; behaviour differences between builds (K-7) are expected.
9. **Desktop Excel COM is validated only for the tested interactive Windows environment** (an interactive logged-on user session on Windows 11 Home, retail Excel 16.0.20430). **No claim is made for unattended, service, scheduled-without-logon, or server operation.** Whether such use is supported or licensed is *not established here* and must be confirmed with Microsoft documentation and customer IT before any such design is accepted.
10. Whether an Excel-free route can meet the contract remains **open** (non-Excel pivot rendering, alternative engines untested).

## 6. Mandatory fail-closed checks (builder acceptance gate)
Every check returns PASS/FAIL; a missing input to a check is a FAIL (`NOT_EVALUATED` = FAIL). Evidence column shows where Spike 0 supports the check.
| ID | Check | Rule | Spike 0 support |
|---|---|---|---|
| C-1 | **Source row count** | rows in the source sheet within the data area (header+1 … last used row) == cache `recordCount` == cache range rows == SQL expected row count; **no used row outside the cached range** | K-1 reproduced; detector rule `ROWS_OUTSIDE_CACHED_RANGE` |
| C-2 | **Header names** | source header cells equal the cache field names exactly (case and trailing spaces) *and* equal the contract field list | K-2; detector `HEADER_NE_CACHE_FIELDS` |
| C-3 | **Cache content vs source** | constant source columns equal cache records; derived columns equal recomputation | detector `CACHE_VALUES_NE_SOURCE` |
| C-4 | **Pivot fields** | each pivot's row/column/page/data fields (names and order) equal the contract; no field silently dropped | K-2 (`row_fields` lost after refresh) |
| C-5 | **Pivot footprint** | `TableRange1/2` equal the contract footprint for the shape (see §7) | K-2 (`A4:E10`); §7 |
| C-6 | **Cache freshness** | cache refresh time ≥ data-write time (builder-supplied, not file metadata); `refreshOnLoad` is not relied upon | V-10; **necessary, never sufficient** |
| C-7 | **Formula errors** | zero error-typed cells (all `#REF! #DIV/0! #VALUE! #N/A #NAME? #NUM! #ERROR!`) on **every** client sheet and every audit sheet that must be clean; literal tokens in text also fail; the scan list is compared to the contract | V-5; harness F07–F09 |
| C-8 | **Zero-valued read-outs** | a `GETPIVOTDATA`/pivot read-out equal to 0 passes only if SQL's expected value is 0 **and** the pivot item exists in the rendered output; unrefreshed or unrendered pivot ⇒ FAIL | K-4 |
| C-9 | **Reconciliation** | pivot grand totals (per function, per profit centre) and every report line equal SQL values at **INR 100**, exact values, `<=` passes | V-4 |
| C-10 | **Sentinels / masking** | no `IFERROR(...,"text")` around read-outs; no text sentinel in numeric cells | K-5 |
| C-11 | **Excel job integrity** | status OK; new PID ≠ pre-existing; pre-existing Excel still alive; new process exited without force; refresh dates advanced; output copy inside job area and a valid zip with the pivot parts | `result_guard` (22 cases) |
| C-12 | **Audit-write failure** | failure to append the run-registry/ledger row ⇒ run FAILED, nothing published, visible error | P-2 |
| C-13 | **Pair integrity** | client and audit workbooks both validated, same run/pair ids, published together or not at all | not tested (U) |
| C-14 | **Control-data completeness** | every control dataset COMPLETE (expected set) before any comparison; run-ids compared only afterwards | P-1 |

## 7. `PT_Mapping_TBL` footprint discrepancy (to resolve BEFORE implementation)
| Pivot (shape) | Predicted | Actual after Excel refresh | Status |
|---|---|---|---|
| `PT_Mapping_Func` — 2 row fields, 4 data fields on columns (tabular) | `A4:F26` | `A4:F26` | verified |
| `PT_Plant_Units` — 1 row field, 1 page field, 15 data fields on columns | `A3:P25` (range1) | range1 `A3:P25`, range2 `A1:P25` (page area rows 1–2) | verified |
| **`PT_Mapping_TBL` — 2 row fields, 1 data field, no column field** | **`H2:J23`** | **`H2:J24`** (before refresh Excel reported `H2:J23` from the authored definition; **after refresh `H2:J24`**) | **DISCREPANCY: one row** |
**Analysis:** with a single data field and no column field Excel renders a caption row (`H2` = "Sum of TBL ") **plus** a header row (`H3`) above the data (rows 4–23 for 20 leaves) and a grand-total row (24). My prediction model omitted the caption row for this shape. **Resolution required before implementation:** (a) derive each shape's footprint rule from an Excel-rendered reference, record it in the contract with the shape key; (b) the authored `location ref` and `firstHeaderRow/firstDataRow` attributes must match the rendered layout (otherwise the authored file and the refreshed file disagree on footprint); (c) address-based read-outs (`SUMIF` over pivot ranges) must be generated from the *contract footprint*, never from the guess. Note that the spike's `SUMIF` read-outs used `PT_Mapping_Func` (verified shape), so no spike result depended on the wrong prediction.

## 8. WF-6 oracle behaviour when controls are absent — migration defect
Observed on synthetic inputs (`R8_failclosed_results.json`):
- `scan_error_tokens(cfg, {})` → no hits (nothing scanned, reported as clean); non-client tabs are ignored entirely.
- `tolerance_consistency(cfg, {})`, `run_id_consistency(minted, {})`, `output_spreadsheet_consistency(id, {})` → `ok: true` on empty input.
- `decide_final_status(...)` with `expected_tabs`, `title_resolved` and `client_output_error_tokens` **absent** returns **`REVIEW`** (no failures) — three controls never ran, yet the run is not FAIL.
**This is a migration defect, not behaviour to reproduce.** Required explicit fail-closed policy (to be recorded as a decision):
1. Every control returns `PASS | FAIL | NOT_EVALUATED`; **`NOT_EVALUATED` ⇒ FAIL.**
2. Every control iterates over the **expected set** (5 children, the contract sheets, the contract pivots); a member with no data is a failure, never a skipped comparison.
3. `REVIEW` is permitted **only** when all controls are evaluated and PASS and the sole open items are disclosed, registered business exceptions (BR-63).
4. Empty/None/partial control data ⇒ `OPMIS_CONTROL_DATA_{MISSING|INCOMPLETE|MALFORMED}` and no comparison is executed.
5. Tests NC-01…NC-06, NC-13, NC-14, NC-32 of the acceptance matrix are mandatory regression tests.

## 9. Evidence index (all under `C:\Medreich-MIS-Dev\`, unmodified by this report)
`test-output\evidence\spike0\` — `spike0_results.json` (sha256 prefix `21E2FF40F972A660`), `spike0_results.md` (`7816A7E1CD571FBE`), `R1_workbook_fidelity.json` (`594999E8AC5D3F2E`), `R4_freshness_detector_ooxml.json` (`EE67255000649F81`), `R4_excel_variants.json` (`B76351EBC47CF4B5`), `R8_failclosed_results.json` (`A42A48497AB80F73`), `verify_j11_V0r_full.json` (`89A020CC99F5EDA6`); baselines in `test-output\evidence\baseline\` (post-Spike-0 `0EEF0434C1E0A4AF`); Excel job results in `jobs\out\`; scripts in `bin\` and `repo\spike0\`.
**Baseline note:** the post-Spike-0 baseline differed in 5 sections; all were attributed to the machine restart (container start times, bridge network id, Excel processes) and to the user's/OneDrive's own activity (Inventory files), none to Spike 0 operations (no parent-tree file changed during the session apart from two Meetings Notes files created at 18:56 by other means).
