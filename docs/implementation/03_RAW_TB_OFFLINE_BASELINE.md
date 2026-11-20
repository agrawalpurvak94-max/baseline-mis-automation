# WF-0.1 / WF-0.2 — the real business workflows, proven offline on the real workbook (2026-10-23)

Written for: the project owner. **No n8n change was made.** The live `OPMIS-WF-0.1/0.2` wrappers (inactive in n8n) are untouched; this document is the offline baseline the rebuilt workflows must reproduce.
Evidence: `test-output/evidence/raw_tb_offline/20261023T151637/` (git-ignored; contains real client data) · pointer `tests/fixtures/raw_tb_offline_evidence.json` · tests `tests/test_raw_tb_offline_real_data.py` (35 tests) · harness `tests/raw_tb_offline/`.

## 1. Result
| Question | Answer (all measured) |
|---|---|
| Does the **original n8n business logic** (the Code-node JavaScript of `WF-0.1` and `WF-0.2`) run correctly on the real SAP dumps? | **Yes.** Executed with node on the real data: WF-0.1 PASS (FBL3N 35,792 → 35,790 lines → 473 aggregates; KE5Z 4,269 → 4,267 → 74; 547 hand-off records), WF-0.2 PASS (362 RAW TB rows, 151 PL reconcile within INR 100, 211 BS not applicable). These match the live figures recorded in the architecture document (35,790 / 473 / 4,267). |
| Is it the same as the Python oracle? | **Yes** (0 differences in 2 runs: no period / declared April-2026 period: summaries, 547 aggregate records, every finding by code/severity/row/field, every enriched RAW TB row). |
| Does it reproduce the **historical manual process** (the working sheets)? | **Yes.** All **547** plant cells of `RAW TBL!N:AB` equal; 4,883 blanks stay blank; K and M: 0 differences; per-profit-centre totals equal (to 1e-6 float noise); both pivot sheets tie cell by cell (FBL3N 473/473, KE5Z 74/74); Σ K = Σ plant total = −400,314,299.72 (PL). |
| Independent check (no workflow code)? | **Yes.** Exact-decimal recomputation: aggregates differ by 0.0; no amount lost or double counted; **SAP's own grand-total row equals the sum of the lines in both dumps** (FBL3N −433,575,797.83; KE5Z 33,261,498.11); every PL row reconciles (worst \|AC\| = 0). |
| Do the generated formulas work in Excel? | **Yes.** Generated workbook: 6,878 live formulas (362 × 19: B, K, M, N:AB, AC), all equal to the project's templates, none hard-coded. **Recalculated in real Excel (build 20430)**: 0 error cells, K/M/AC equal, 547 N:AB cells equal the oracle **and** the historical sheet, 151 PASS / 0 FAIL. |
| Business rules on real data | 16 scenarios (order independence, INR 100 boundary, bad input, junk rows, duplicates, missing GL, 7401000 routing, period window …): original JS == oracle in all 16 and every expectation met. |

## 2. Inventory of what was inspected
| Item | Role | How used |
|---|---|---|
| `RAW TB Creation\Creating RAW TB from Plant wise PL.xls.xlsx` (3.0 MB, sha256 `2692acc5…ff5a`, unchanged after every run) | the **historical working process** = reference + source of the real inputs | read-only. Sheets: `FBL3N- SAP download-Depreciatio` (35,793 rows × 13), `KE5Z-SAP download-Depreciation` (4,270 × 5), `RAW TBL` (header row 5, 362 GL rows, N:AB = 547 pasted constants, AC formula), `PIVOT` (FBL3N pivot), `Pivot- Dep` (KE5Z pivot); 2 external links (not evaluated) |
| `RAW TB Creation\RAW TB Plant Wise PL SOP.docx` | the manual SOP (8 steps: FBL3N for standard P&L GLs, KE5Z for depreciation, pivots, paste into N:AB, refresh) | rules cross-check |
| `docs\n8n\WF-0.1 - SAP Input Processing.json` (10 nodes), `WF-0.2 - RAW TB Build, Reconciliation & Release.json` (14 nodes) | the existing business workflows | every node read; **the Code-node JS executed unchanged** |
| `docs\n8n\00-wf0-raw-tb-architecture.md`, `config\wf0-raw-tb-config.json`, `phase1\wf0_logic.py` (oracle), `phase1\tests\test_wf0_*.py` | rules WF0-BR-1…7, D-091/92/93/94/95, oracle | rule source; oracle run read-only |
| MIS repo `docs\design\*`, SQL objects, `OPMIS-WF-*` | target architecture + current SQL implementation | compared, not trusted |
| Inventory workflows `WF1_YMMAGE2_Cleaning_SQLServer_Pilot`, `WF2_Inventory_Holding_SQL_Engine`, `WF1_YMMAGE2_Cleaning_SQLServer` (definitions read via GET; **nothing executed or changed**) | the only existing users of the File Service and Workbook Builder | to learn the integration interfaces |

No other input/output workbooks exist in the folder; the historical workbook plays both roles (inputs: the two SAP dumps + RAW TB columns A:M; reference output: RAW TBL N:AB).

## 3. What the existing workflows really do
### WF-0.1 — SAP Input Processing (10 nodes, one chain)
| # | Node | Class | Behaviour |
|---|---|---|---|
| 1 | Manual Trigger | infrastructure | developer entry |
| 2 | When Executed by Another Workflow | infrastructure | production entry (called by WF-0.2) |
| 3 | Load WF-0.1 Config | **business config** | embeds `wf0-raw-tb-config.json` (14-GL KE5Z master, INR 100, rounding 3 dp), the 15 profit centres, GL bounds 1,000,000–9,999,999, Google sheet id/tabs/ranges (`A1:M50000`, `A1:E20000`); mints `MED-WF0-…` run id; `reporting_period` = null unless set |
| 4 | Validate WF-0.1 Input | setup guard | throws only on placeholder/mismatching config |
| 5 | Read FBL3N | **integration (Google Sheets)** | `values.get`, UNFORMATTED_VALUE |
| 6 | Clean + Validate FBL3N | **business logic** | header located by name; SAP cleanup by content (blank / non-numeric key → INFO exclusion); normalise; validate PC ∈ 15, amount numeric, `DD.MM.YYYY` date (+ window if period declared), company code; limitations disclosed |
| 7 | Read KE5Z | integration | as 5 |
| 8 | Clean + Validate KE5Z | **business logic** | same + routing: GL outside the 14-GL master → INFO `WF0_UNEXPECTED_KE5Z_GL` (kept, not blocking) |
| 9 | Aggregate + Build Clean Source | **business logic** | SUM by (GL, profit centre), round 3 dp at the boundary; D-095 source selection (authoritative source by master membership; other source discarded with INFO; authoritative absent → `EXCEPTION_PENDING`) |
| 10 | WF-0.1 Result | result / audit | run-context validation, status ladder (any BLOCKING ⇒ FAIL), summary; never throws |

### WF-0.2 — RAW TB Build, Reconciliation & Release (14 nodes, one chain)
| # | Node | Class | Behaviour |
|---|---|---|---|
| 1 | Manual Trigger | infrastructure | |
| 2 | Load WF-0.2 Config | **business config** | tolerance 100, formula templates B/K/M/AC (verbatim from project config), output tab names, header-scan rows 10 |
| 3 | Validate WF-0.2 Input | setup guard | |
| 4 | Run WF-0.1 | orchestration | Execute Workflow, `onError: continueRegularOutput` — **fail-closed anyway** (WF-0.2 requires `proceed === true`, else `WF0_UPSTREAM_WF01_NOT_PASSED`); an upstream error loses its message |
| 5 | Read RAW TB | integration | Sheets, `A1:AF20000` |
| 6 | Clean + Validate RAW TB | **business logic** | header located by content in the first 10 rows; cleanup; **Nature always derived** from `IF(GL<2999999,"BS","PL")`, supplied value disagreement = INFO; company code; duplicate GL = BLOCKING |
| 7 | Validate Aggregated Source + Build Lookup | **business logic** | upstream gate; (GL, PC) lookup (pending excluded); aggregate GL absent from RAW TB = BLOCKING |
| 8 | Enrich RAW TB + Reconcile | **business logic** | `K=G+H−I`, `M=J−K`, N:AB join by key (**blank ≠ 0**), pending exception accepted iff \|pending − K\| ≤ 100 else BLOCKING, `AC = Σ − K`, PASS iff \|AC\| ≤ 100 on **unrounded** values; BS = NOT_APPLICABLE |
| 9 | Release Gate + Build Output Payload | business gate + presentation | `proceed` only if no BLOCKING; builds 3 tabs: values / **formula-backed `WF0 Working`** / validation report |
| 10 | Ensure Output Tabs | integration | Sheets `addSheet` (neverError) |
| 11–13 | Write WF0 Aggregated Source / Working / Validation | integration | Sheets PUT (`RAW`, **`USER_ENTERED` so formulas evaluate**, `RAW`) into the **input** spreadsheet |
| 14 | WF-0.2 Result | result / audit | never throws; **does not read back or check the writes** |

Obsolete / unsafe in the baseline: placeholder Google credentials and spreadsheet id; outputs written into the *input* spreadsheet; no read-back of writes (a failed write still returns `PASS`); fixed Sheets ranges (`A1:M50000`, `A1:E20000`, `A1:AF20000`) that would silently truncate a year-to-date dump — the reconciliation would then fail, but as `WF0_RECON_FAIL`, not as "truncated input"; `Run WF-0.1` swallows the upstream error text.

## 4. Mapping to the target integration layer (proposal — nothing built yet)
| Original node(s) | Disposition | Target |
|---|---|---|
| 1, 2 triggers | retain | Execute-Workflow trigger (+ manual for non-production) |
| WF-0.1 #3 / WF-0.2 #2 config | **redesign** | business constants live in SQL `ref.*` (already seeded from the same config); run context (period, company) from the SQL run row — no copy of the business config inside n8n |
| #4 / #3 setup guards | **replace** | register + verify inputs: File Service metadata + sha-256 (`usp_run_register_file`), run state checks |
| #5, #7 Read FBL3N / KE5Z; WF-0.2 #5 Read RAW TB | **replace** | **File Service** `GET /files/input/{name}` → parse → stage (the Inventory pilot's pattern: n8n *Extract from File* + batched staging), with a row-count assertion |
| #6, #8, #9; WF-0.2 #6, #7, #8 business nodes | **retain as visible stages** | one n8n node per stage, each calling its own SQL procedure (`usp_wf01_load_fbl3n`, `…_load_ke5z`, `…_validate`, `…_aggregate`, `…_select_source`, `…_finish`; `usp_wf02_load_raw_tb`, `…_validate_join`, `…_enrich`, `…_release`) — not one wrapper call. The SQL procedures are proven equal to the oracle on 28 synthetic cases; **parity on the real data has not been run** (§8, decision 1) |
| WF-0.2 #4 Run WF-0.1 | retain, **fix** | Execute Workflow that fails the chain on error (keep the message) |
| WF-0.2 #9 payload, #10–13 Google writes | **replace** | **Workbook Builder** builds the 3-tab workbook (formulas live, Excel recalculation, validation) → **File Service** `PUT /files/output/{name}` → `GET …/metadata` verification |
| #10 / WF-0.2 #14 results | retain + **extend** | same contract, plus builder/upload verification so a failed publication can never read `PASS` |

Interfaces learned (read-only): File Service `GET /files/input`, `GET /files/input/{name}`, `PUT /files/output/{name}`, `GET /files/output/{name}/metadata`, credential `Medreich File Service API Key` (header auth), base URL by Docker DNS (`https://medreich-file-service-v3:8443`). Workbook Builder: `GET /healthz`, `POST /build…`, `/ih/…` with credential `Medreich Workbook Builder API Key`.

## 5. Business rules used by the harness
WF0-BR-1/1c routing (`GL ∈ 14-GL master → KE5Z, else FBL3N`; 7401000 → FBL3N) · BR-2/3 selection windows (period optional per run) · BR-4 profit centres = the 15 approved, order fixed · BR-5 Nature = `IF(GL<2999999,"BS","PL")`, 3111300 = PL · BR-6 no manual adjustment layer · BR-7 tolerance INR 100 on the unrounded difference, PL rows only · D-091 round to 3 dp at the output boundary only · D-095 source selection / pending exception · cleanup by content (key = integer 1,000,000…9,999,999) · join strictly by (GL, profit centre), blank ≠ 0 · formula-backed working sheet with the project's `regenerate_formulas` templates verbatim.

## 6. Discrepancy register (specific examples)
| # | Observed | Resolution |
|---|---|---|
| D-1 | Historical `RAW TBL!B220` (GL 3111300) is hard-coded `BS`; generated = `PL` | WF0-BR-5: client-confirmed P&L; disclosed as INFO `WF0_NATURE_MISMATCH` row 220. The two other hard-coded Nature cells (rows 9, 253) agree with the rule. **Only** Nature difference. |
| D-2 | GL 7401000: historical route KE5Z (12 lines, 1,726,797.33, 5 profit centres); client's final rule = FBL3N | With the historical dump it is a `WF0_SOURCE_LOCATION_EXCEPTION`, accepted (K reconciles); plant values identical to the historical sheet. Scenarios: supplied via FBL3N → identical, no exception (S14); absent from both → FAIL (S13); K off by 500 → REJECTED (S15). Not a defect. |
| D-3 | Architecture doc says KE5Z = 69 aggregates; now 74 | doc predates D-095 (74 = 69 + the 5 pending 7401000 records); 542 matched. |
| D-4 | JS finding `sheet` = Google tab name, oracle = logical name | transport label only; normalised in the comparison. |
| D-5 | Historical AC cached values are float noise (≤ 1e-7) | generated AC is exact to 3 dp. |
| D-6 | RAW TB balance cell non-numeric → read as 0 (oracle `_num0` and JS `num0`) | hazard kept, **not triggered** on real data (all 362 rows numeric); a WARNING finding needs a Finance decision. |
| D-7 | Baseline writes outputs into the input spreadsheet and never verifies the writes | design/robustness defects of the Google integration layer; addressed by §4 (separate output, builder + upload verification). |
| D-8 | Fixed Sheets ranges would truncate a YTD dump | the file-based read must assert row counts. |

## 7. Formula preservation and recalculation findings
- The historical workbook's N:AB are **pasted constants** (547), K/L/M and AC are formulas, 3 Nature cells are hard-coded. The generated `WF0 Working` replaces the constants by traceable `COUNTIFS/SUMIFS` formulas into `WF0 Aggregated Source`; no required formula was replaced by a value.
- A workbook written by a library (openpyxl) holds **formulas but no cached values** (`K2` reads `None`): nothing may consume it as data until Excel recalculates. Real Excel recalculation was run through the project's supervised job runner (new Excel process, pre-existing Excel left unchanged; recalculation 99 ms); the recalculated copy keeps the formulas and carries the values.
- Formulas use whole-column references; recalculation of 6,878 formulas over 547 aggregate rows is immediate.

## 8. Executed vs inspected
**Executed:** original n8n Code-node JS (node) ×2 periods + 16 scenarios; Python oracle (×2 + 16 + 2 in-process in pytest); independent Decimal checks; workbook build + static formula audit; **real Excel recalculation**; 35 new pytest tests (suite 701 passed, 7 skipped, 1 xfail).
**Inspected only:** workflow JSON structure, the SOP, the architecture document, SQL objects, Inventory workflow definitions (GET), docker container list.
**Not executed:** Google Sheets reads/writes (replaced by the real data / payload capture); any n8n execution or change; any File Service or Workbook Builder call; the SQL procedures on real data.

## 9. Open decisions and blockers (narrow)
1. **Real data into `MedreichMIS_Dev`** (needed to run the SQL stages on the real dumps): the database is synthetic-only by decision Q-030. May the real FBL3N/KE5Z/RAW TB be loaded for parity? Until then SQL parity on real data is NOT_RUN (expected equal: exact-decimal recomputation differs from the oracle by 0.0).
2. **Workbook Builder has no MIS endpoint** (only Inventory `/build*`, `/ih/*`). Someone with ownership of the builder must add an MIS endpoint (e.g. RAW TB workbook from a run id), or approve building one.
3. **File Service namespace:** `files/Input` and `files/Output` also hold Inventory files. MIS needs its own sub-folder/prefix convention so MIS never reads or overwrites Inventory files.
4. **Inputs per run:** the SAP dumps and RAW TB currently exist as sheets inside the historical workbook; production needs them as separate files (names/format) plus a declared reporting period.
