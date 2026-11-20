# MIS Finance UI — Dual Execution Mode (Full SAP Export / Direct RAW TB)

Date: 2026-11-14. Scope: stabilise the existing local UI and give Finance two independent ways to run
the MIS engine. No WF-1..WF-6 workflow, SQL procedure, business rule or Docker service was changed.
Rollback copies of every pre-existing file touched: `test-output/rollback/ui-dual-mode-20261114T193522/`
(SHA256SUMS.txt; `splice_budget_sheet.py.ORIGINAL_reconstructed` = the pre-edit tool, rebuilt by
reversing the three additive edits, because it was edited before being copied).

## 1. What existed (assessed, not assumed)

| Item | Finding |
|---|---|
| UI | `tools/mis_tester_ui/` — one Flask page (Year, Month, optional FX, ONE RAW TB file) shelling out to `tools/run_five_month_e2e_live.py`. Local only (127.0.0.1:5151). |
| WF-1..WF-6 wiring | Works (5-month test, board run): the e2e driver runs WF-4 standalone, hand-copies its output into Input (WF-5 reads WF-4's artefact from the **Input** zone by name), then runs WF-6, and verifies the final workbook three ways. |
| Defect U1 — no Budget input | Hard-coded `--require-budget 0`. The three UI runs of 2026-11-05 (14:10–14:14 UTC) are now the **latest** WF-4 runs for 2026-06/07/08, all with budget = 0, and `usp_wf6_get_pl_inr_history` uses the latest run per month — so every later month's PL INR grid shows zero budget for Jun–Aug. |
| Defect U2 — hard-coded sheet | `RAW_TB_SHEET = "RAW TBL"`; a RAW TB whose sheet is `RAW TB` (e.g. the POC file) fails T2. |
| Defect U3 — in-memory job state | `JOBS = {}`: a restart loses every status page (404) and a run in flight is silently orphaned. |
| Defect U4 — no concurrency guard | Two submissions run two drivers at once; each driver activates/deactivates the same n8n workflows and the FX path UPDATEs a global `ref.parameter` row. |
| Defect U5 — status semantics | Any exit 0 rendered "✓ Test passed"; REVIEW vs PASS and `business_validated=False` not distinguished; no stage visibility; failure did not say which phase. |
| Defect U6 — no input validation | Only `.xlsx` extension checked before a real run started. |
| WF-0.1 / WF-0.2 | v2 (18/19 nodes) live-validated 2026-10-24 on the 2026-08 dev set; never connected to WF-1. **Three** SAP-side inputs, not two: `FBL3N`, `KE5Z`, and the SAP trial balance (`RAW_TB`, columns A:M). Names fixed per period, `MIS_<KIND>_<YYYY-MM>.xlsx`, enforced by SQL (`usp_run_open_for_period`) and the builder intake regex. FBL3N is correct (no FBL8N anywhere). |
| WF-0.2 output vs WF-1 input | **Incompatible as published.** WF-0.2 publishes `MIS_WF0_RAWTB_<period>_<run>_RELEASED.xlsx` with 4 sheets; its `WF0 Working` sheet has the header on row 1 and a blank column L. WF-1 requires header on row 5, data from row 6, and the column-L label "Total from TB Current month". |
| Real SAP data available | Only the dev set labelled 2026-08 — whose TB title is `TRIAL BALANCE - 30.04.2026`; it is April 2026 data (proved below). |
| Deploy script | `deploy/Start-MisServices.ps1` still pins the builder to `mis-v3` (live: `mis-v8`) and `docker rm -f`s the container first — running it would silently downgrade the builder. Not changed (owner decision); the UI no longer recommends it. |

## 2. Execution contracts

### Direct RAW TB Processing (`direct`)
Inputs: RAW TB `.xlsx` (exactly one non-budget sheet, any name — e.g. `RAW TBL` or `RAW TB`), Budget
`.xlsx` (sheet `Budget 26-27`, or a single sheet). Budget may be omitted only if the RAW TB already
carries its own `Budget 26-27`; supplying both is rejected as ambiguous.
Preparation: the Budget sheet is spliced into a copy (`splice_budget_sheet.splice`, ZIP-level — every
original RAW TB part byte-identical, self-checked). The uploaded RAW TB is never modified, regenerated or replaced.
Validation: WF-1's own 15 checks (`mis_wf1_inputs.validate_and_extract`, `require_budget=1`) on the exact
bytes that will run; period cross-check against the file's `TRIAL BALANCE - DD.MM.YYYY` title (warning,
must be acknowledged).
Hand-off: `MIS_RAWTB_DIRECT_<YYYY-MM>_<job8>.xlsx` into Input (exclusive create), File Service SHA-256 must
equal the validated hash; then `run_five_month_e2e_live.py <tag> <period> <file> <dir> <sheet> 1`.
Sequence: WF-1 → WF-6 (WF-0 never invoked — asserted by test).

### Full MIS Processing (`fullsap`)
Inputs: FBL3N, KE5Z, SAP trial balance (A:M, header row 5), Budget.
Validation: WF-0's own intake (`mis_wf0_raw_tb.intake`: one worksheet, key header of its kind) on each
SAP file; canonical-slot check (an identical file already registered for the period → reused; a
different one → refused, never overwritten); Budget via WF-1's five budget checks.
Execution: files → `MIS_<KIND>_<YYYY-MM>.xlsx` (exclusive create) → `mis_wf0_live.py --gen v2 run`
(WF-0.2 v2, which runs WF-0.1 v2) → WF-0.2 result must be `proceed=1` with a published file → read back,
SHA-256 = recorded → **assembly** (below) → Budget spliced → all 15 WF-1 checks must pass → same hand-off
as Direct mode (`MIS_RAWTB_FULLSAP_...`).

### WF-0.2 → WF-1 assembly (`tools/raw_tb_assembly.py`)
RAW TB = SAP TB columns A:M + WF-0.2 `WF0 Working` N:AB and AC — the composition
`docs/implementation/03_RAW_TB_OFFLINE_BASELINE.md` already documents. Values are copied, never computed.
Fail-closed on: WF-0.2 not released; wrong sheet set; TB header not on row 5; duplicate GL; GL sets differ;
any G..J amount differs between the TB and WF-0.2's copy (proves WF-0.2 ran on this TB). Written as raw
OOXML with `repr()` numbers — openpyxl's writer uses `%.16g` (measured: 351.59999999999997 → 351.6), which
would have broken the bit-exact claim.

### Common tracking (`tools/mis_tester_ui/results/<job_id>/job.json`, never deleted)
mode, period, every uploaded file (original name, SHA-256, bytes), validation (errors / warnings / info /
checks), prepared RAW TB (name in Input, SHA-256), WF-0 run id / action / output + hash (fullsap), WF-4
pre-run id, WF-6 master run id, children (run id, status, verdict) from `calc.wf6_child_run`, WF-6 result
row (status, chain_completed, failure_count, review_count, output file + SHA-256, published,
business_validated), stage states with timestamps, error phase + message + technical detail.

## 3. UI

Two tabs sharing one period selector, file-upload, validation-review, progress and download design:
**Full MIS Processing** and **Direct RAW TB Processing**. Flow: Upload → *Check files* → review page
(per-file SHA-256, the 15 checks, errors in plain language, warnings needing a tick) → *Run MIS* → status
page (stages from real state; WF-1..WF-5 progress polled from `calc.wf6_child_run` of the master opened
after the job started) → download (re-hashed against SQL before every download).

Status semantics: PASS → "Completed"; REVIEW with 0 failures → "Completed – with N review items" (never
"failed"); FAIL / driver error → "Failed at: <stage>" and no workbook offered. Every completed run also says:
"This is a technical result, not a financial approval. Business validation recorded: Yes/No."

Review page also states that a completed run becomes that month's PL INR history for later months
(`usp_wf6_get_pl_inr_history` takes the latest successful WF-4 run per month).

USD rate (found live in Test B, fixed in the UI only): WF-6 Finalize freezes the global
`ref.parameter.wf6_pl_usd_current_rate` as the run month's rate and THROWs if that month is already locked
at a different rate — so any re-run of a closed month failed at the very end with an opaque HTTP 500 (WF-6's
own `Record WF-6 Failure` then crashed with `Unknown run_id`, masking the real message). The UI now decides
the rate at validation: a locked month uses its locked rate (a different typed rate is refused up front);
an unlocked month warns which rate will be locked. The parameter is set for the run only and always restored.

Guards: one run at a time (in-process lock + refuse if a WF-6 master started < 30 min ago is still
RUNNING); identical submission (same mode, period, file hashes) already completed → refused, not re-run;
services readiness check (File Service, Builder, n8n, SQL) before anything starts; a run found RUNNING at
app start-up is marked INTERRUPTED and never re-run; second click on Run lands on the status page.

## 4. Files

| File | Change |
|---|---|
| `tools/mis_tester_ui/app.py` | rewritten (HTTP only) |
| `tools/mis_tester_ui/pipeline.py` | new — validation, execution, tracking |
| `tools/mis_tester_ui/templates/base.html`, `index.html`, `review.html`, `_state_pill.html` | new; `status.html` rewritten; `form.html` left in place, unused |
| `tools/raw_tb_assembly.py` | new — WF-0.2 → WF-1 hand-off (its TB reader is name-based since §7) |
| `tools/input_layout.py` | new (§7) — header detection, column mapping by name, cell validation, canonical copy |
| `tests/test_input_layout.py` | new (§7), 63 offline tests |
| `tools/splice_budget_sheet.py` | additive `source_sheet` parameter (default unchanged) |
| `tools/run_five_month_e2e_live.py` | additive optional argv 5/6 (`raw_tb_sheet`, `require_budget`); omitted = exact prior behaviour |
| `tests/test_mis_ui_dual_mode.py` | new, 44 offline tests |
| `tests/live_ui/mis_ui_live.py` | new live driver (real HTTP against the real UI + services) |

## 5. Results (2026-11-14)

Offline: baseline 1,597 passed / 55 skipped / 1 xfailed / 0 failed → final **1,643 passed / 55 skipped /
1 xfailed / 0 failed** (one intermediate failure: my parser test used `subprocess`, which the suite's
isolation rule forbids — rewritten to run the driver's argparse in-process with `runpy`). New module 44/44,
including `test_assembly_real_data_reproduces_client_raw_tb`: the 2026-08 dev SAP set + its WF-0.2 v2 output
assemble bit-exactly against both sources and equal the client's `April RAW TB.xlsx` (362 GLs, G..J and all
5,430 plant cells, 0 differences at 0.01).

Live (evidence `test-output/evidence/ui_dual_mode/20261114T200014/`, real HTTP, real services):

| Test | Result |
|---|---|
| A Direct, 2026-07, `July Raw TB.xlsx` + real FY26-27 Budget | REVIEW, 0 failures, 48 s. Master `MED-MIS-20261114-143055-99c4f8`, 5 children parent-linked; WF-1 386 rows; WF-1 `source_sha256` = prepared RAW TB; download = SQL = File Service hash; 13 tabs. July PL INR actuals identical to prior runs (376,377.6145); budget restored (0 → 336,916.35). |
| B Full SAP, 2026-04, dev SAP set (April data) + Budget — attempt 1 | **Failed at Phase 0** (my defect: `--gen v2` placed before the sub-command). Fixed; pinned by a test against the real driver's parser. |
| B attempt 2 | WF-0.1→0.2 processed fresh (`MED-MIS-20261114-144246-d55082`, PASS, released, 90 s); assembly + 15 WF-1 checks passed; WF-1..5 completed; **finalize failed** — April's USD rate locked at 87 vs parameter 93 (see §3). No workbook offered (correct). |
| B attempt 3 | REVIEW, 0 failures, 116 s. WF-0 `ALREADY_PUBLISHED` (reused, not reprocessed); USD 87 used then 93 restored; master `MED-MIS-20261114-145013-5dd43a`, 5 children parent-linked; WF-1 362 rows = assembled RAW TB hash; three-way hash match. **All 58 PL INR lines (actual and budget) identical** to the 5 Nov April run built from the client's own April RAW TB. |
| C negatives (missing Budget, wrong file kind, same file twice, different SAP file for a registered period) | all rejected at validation with plain-language reasons; every Run attempt HTTP 409; nothing started. |
| History restore (owner-approved), Direct, 2026-06 and 2026-08 + Budget | both REVIEW, 0 failures, hashes verified. Latest-run history for Apr–Aug now all carry the budget (336,916.35); every month's actuals unchanged. |

Not done / open: Excel-COM recalculation of the new live artefacts; `business_validated` is False on every run
(no content audit run) — technical result, not financial acceptance.

## 7. Input layout tolerance (2026-11-14, same day)

`tools/input_layout.py`, called from `pipeline.py` for both modes and from `raw_tb_assembly._read_tb`.
No WF-1..WF-6 workflow, SQL procedure or service changed: WF-1..WF-5 read the RAW TB by position (header
row 5, data from row 6, G/L in D, plants by offset), so the layer produces that layout **before** WF-1 instead.

Audit of the engine as it was (real files reshaped, values unchanged, run through the real validators):

| Variation | RAW TB → WF-1 (also WF-2..5) | SAP TB → WF-0.2 | FBL3N/KE5Z → WF-0.1 | assembly |
|---|---|---|---|---|
| formatting only | OK | OK | OK | OK |
| header row 6 / rows above | FAIL (4 checks) | OK (rows 1-10, by content) | FAIL (row 1 only) | FAIL (row 5 fixed) |
| blank leading column | FAIL | OK (by name) | OK (by name) | FAIL |
| reordered columns | FAIL (positional) | OK | OK | wrong columns copied |
| duplicated header | FAIL | **silently first** | **silently first** | — |
| blank row in data | FAIL | OK (INFO) | OK (INFO) | — |
| text in plant column N..AB | **passes → 0** (`ISNULL(fn_parse_decimal(),0)`, R__11) | — | — | — |
| bracket negative / `1.234,56` in K..M | **passes → NULL / wrong value** | — | — | — |

Now: header located by name in rows 1..20 (`CFG["header_scan_rows"]`); every contract column mapped by name
(RAW TB: `mis_wf1_inputs.HEADER_LABELS` + `UNIT_ORDER`; SAP files: `ref.sap_header_alias`, read live);
missing / duplicated / misspelled (closest-match hint) / ambiguous header rows / unknown plant code inside the
plant block → stop; every G/L must be a 7-digit integer; every amount and plant cell must parse exactly as
WF-1's SQL would (thousands commas only — `1.234,56`, `(1,234.00)`, `12x`, `-`, `#N/A` stop); a row with
values but no G/L inside the data stops (nothing dropped); completely blank rows are removed (recorded).
Columns right of AC and cells below the last G/L row stay unused **as before** (every real file has them) and
are reported as information; an unknown column *inside* the table is a warning needing acknowledgement.
Canonical copy only when needed, written with exact `repr()` numbers and re-read cell by cell; already
canonical files pass through byte-identical (all six real RAW TBs and the real FBL3N/KE5Z/SAP TB do). SAP files
whose header sits lower than WF-0 accepts get a copy with only the leading title rows left out. Every upload
keeps its own SHA-256; the job records header row, column map, actions, copy SHA-256 and results
(`job.json` → `layout`), shown on the review and status pages.

Tests: `tests/test_input_layout.py` (63): every requested variation, valid ones proved by WF-1-extracted cells
identical to baseline (synthetic, and five variants of the real July file), invalid ones by specific
messages; SAP title rows / duplicates / missing / invalid amount; assembly identical across SAP TB variants.
Full suite **1,709 passed / 55 skipped / 1 xfailed / 0 failed**.

Live proof (evidence `test-output/evidence/ui_layout_tolerance/20261114T212046/`): the real July RAW TB with
header on row 7, a blank leading column, CoCd↔Short Text and plant 1410↔1120 swapped and 3 blank rows in
the data → Direct mode → master `MED-MIS-20261114-160106-d6c67f`, REVIEW, 0 failures; versus Test A (original
file): **386/386 WF-1 lines, 5,790/5,790 plant amounts, 58/58 PL INR lines identical.**

## 6. Open items for the owner

1. **Exactly-once is NOT met for WF-4** in either mode (inherited): the e2e driver runs WF-4 standalone to
   stage WF-5's input, then WF-6 runs WF-4 again; WF-5 reads the standalone run's artefact, so its input
   lineage points outside the master run. Fix = WF-5 reads the in-chain WF-4 output from the Intermediate zone
   (changes validated WF-5/WF-6 node wiring → owner decision + live re-validation).
2. WF-6 `Record WF-6 Failure` crashes with `Unknown run_id` when reached from `Prepare Final Workbook Payload`'s
   error output (n8n execution 11248) — Defect-001 class, a path the 2026-11-04 fix did not cover. Masks the
   real error.
3. `deploy/Start-MisServices.ps1` pins builder `mis-v3` (live `mis-v8`) — would downgrade on use.
4. `MIS_RAWTB_2026-07.xlsx` (the POC RAW TB, WF-1/WF-6 default) occupies WF-0's canonical SAP-TB slot for
   2026-07, so Full SAP mode can never run July 2026 as-is.
5. WF-0's one-SAP-set-per-period contract: a corrected SAP export for an already-submitted month is refused
   (by design, never overwritten); a supported resubmission path (`submission_label`) is not exposed in the UI.
6. The 2026-04 WF-0 slot now holds the dev SAP set (owner-approved for Test B) — a later, byte-different April
   SAP export would be refused.
7. June and July were locked at USD 93 by re-runs on 2026-11-05 11:19/11:20 UTC (the board report says they had
   no rate). Confirm 93 is right for those months; a locked rate cannot be changed through the UI.
8. Stray `reporting_period = '2026-07B'` WF-4 run (2026-11-04) sits inside every FY26-27 history window.
9. Client `June Raw TB.xlsx` carries a stale title `TRIAL BALANCE - 30.04.2026` (flagged by the UI as a warning).
10. Budget sheet name `Budget 26-27` is fixed throughout (WF-1, splice, WF-4): FY 2027-28 needs a decision.
11. PRODUCTION mode for WF-0 is still refused (DL-028); the UI runs WF-0 as `TEST` / `REAL_DEV`, like every prior live run.
