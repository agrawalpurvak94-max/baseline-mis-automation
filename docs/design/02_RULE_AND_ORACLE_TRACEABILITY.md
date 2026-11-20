# 02 — Business-Rule and Python-Oracle Traceability

**Revision 2 (2026-10-21):** decisions D1–D6 of the owner's approval are applied (see file 00 §0): tolerance INR 100 (BR-11, F-4, D-3), Nature-mismatch handling (D-1), native pivots, deliverable shape, naming; new discrepancy rows D-8…D-11 come from the client-workbook forensics (file 10). Rules BR-43/44 (WF-4) and BR-52 (WF-5) now use **INR 100 on exact values**, not 0.01 lakh.
**Purpose:** for every rule the target must reproduce: *rule → source of authority → oracle function → tests that pin it → target object (file 03/05).* Also records **precision contract**, **documentation-vs-code discrepancies (D-n)** and **defects not to be carried over (F-n)**.
**Method [F]:** oracle source read for `wf0…wf6_logic.py`; test names retrieved by name for WF-0 (cited); other test files cited at file level with counts (function-level mapping completes in backlog item B-02 before Gate 3). The 866 executed test cases (858 functions) all passed in the one authorised run (E-02); **not re-run here**.
IDs `BR-nn` are blueprint rows; the forensic register (`02_BUSINESS_RULES_AND_DECISION_TRACEABILITY.md`) uses `MR-nn`/`OBR-nn`/`D-nnn` — cross-references are given where unambiguous.

## A. Rule traceability

### A1. WF-0.1 / WF-0.2
| ID | Rule | Authority | Oracle | Tests (examples) | Target |
|---|---|---|---|---|---|
| BR-01 | Source per GL = KE5Z if GL ∈ `ke5z_gl_list` else FBL3N; no routing by description/number range | WF0-BR-1a/1c (client 2026-09-18, 09-27 final), D-093/94 | `route_source`, `ke5z_gl_set` | `test_wf0_1_7401000_is_reported_as_unexpected_ke5z_gl_and_pending`, `test_source_selection_7401000_only_in_ke5z_becomes_pending_exception`, `test_wf0_2_no_gl_specific_branch_in_source_exception_resolution` | `ref.ke5z_gl_route` (versioned) + `ctl`/`calc.sap_source_selection` |
| BR-02 | D-095 selection: authoritative used; other source discarded + INFO; authoritative absent ⇒ `EXCEPTION_PENDING` | D-095 | `resolve_source_selection` | `test_source_selection_is_order_independent`, `test_resolve_source_selection_shape_…` | `usp_wf01_select_source` |
| BR-03 | Pending exception accepted iff `|pending_total − K| ≤ ₹100` (full precision) else BLOCKING | D-095 | `enrich_raw_tb` | `test_wf02_source_exception_accepted_exact_raw_tb_match`, `…_rejected_amount_mismatch_over_tolerance`, `…_tolerance_boundary_exactly_100` | `usp_wf02_enrich` |
| BR-04 | Cleanup: blank/non-data rows excluded (INFO), key = plausible GL; line items with the same (GL,PC) are all summed, never de-duplicated | WF-0 forensic | `clean_sap_rows`, `aggregate_*` | `test_fbl3n_blank_rows_are_removed`, `test_aggregate_fbl3n_sums_by_gl_and_profit_centre_duplicates_included`, `test_wf0_1_duplicate_source_rows_not_deduplicated_before_aggregation` | `usp_wf01_clean`, `usp_wf01_aggregate` |
| BR-05 | Required columns by header alias; missing ⇒ BLOCKING and stop parsing that source | WF-0 | `_locate_columns`, `validate_*_input` | `test_wf0_logic.py` header/alias tests | stg load contract (file 03 §3) |
| BR-06 | Profit centre ∈ approved 15-code list; amount numeric non-blank; posting date `DD.MM.YYYY` and, if period declared, within `fy_start..period_end`; company code = 1000 (column or declared + recorded limitation) | WF0-BR-2/3 | `validate_fbl3n_input`, `validate_ke5z_input`, `validate_run_context` | `test_fbl3n_invalid_amount_blank_blocks`, `test_approved_profit_centres_matches_project_config_unit_order` | `usp_wf01_validate` |
| BR-07 | RAW TB: Nature **always** derived from GL (`<2,999,999 ⇒ BS`); no per-GL special case (3111300 included) | CLAUDE.md §5; WF0-BR-5 | `classify_bs_pl` (single definition in `wf2_logic`, imported by `wf0_logic`) | `test_wf0_1_nature_rule_has_no_3111300_special_case_anywhere`, `test_run_wf0_2_gl_3111300_historical_bs_hardcode_does_not_block_release` | `fn_classify_bs_pl` (one scalar function, used everywhere) |
| BR-08 | Duplicate GL in RAW TB ⇒ BLOCKING; aggregate GL absent from RAW TB ⇒ BLOCKING; duplicate (GL,PC) aggregate key ⇒ BLOCKING | WF-0 | `validate_raw_tb_source`, `check_aggregate_gl_universe`, `build_gl_pc_lookup` | `test_wf02_raw_tb_source_duplicate_gl_blocks`, `test_wf02_duplicate_aggregate_key_blocks` | unique constraints + `usp_wf02_validate_join` |
| BR-09 | Missing (GL,PC) pair = **blank** (NULL), not zero; contributes 0 to plant total | WF-0 (EMPIRICAL) | `enrich_raw_tb` | `test_wf02_join_missing_pair_is_blank_not_zero`, `test_wf02_plant_total_sums_non_blank_values_only`, `test_wf0_2_n_ab_formula_is_blank_when_no_match_via_countifs` | `calc.raw_tb_enriched` long form with row **absent** (not 0); builder renders blank |
| BR-10 | `K = G+H−I`, `M = J−K`, `AC = PlantTotal−K` (PL), BS ⇒ `AC=0`, `NOT_APPLICABLE` | WF0-BR-7 | `enrich_raw_tb`, `evaluate_recon` | `test_wf02_recon_*` | `usp_wf02_enrich` |
| BR-11 | Reconciliation tolerance **₹100**, comparison at full precision, `≤` passes, rounding only after the decision | WF0-BR-7 (client-confirmed 2026-09-18) | `evaluate_recon` | `test_wf02_recon_tolerance_exactly_100_passes`, `…_over_100_fails`, `test_wf02_recon_rounding_never_flips_the_tolerance_boundary`, `test_wf0_2_recon_compares_full_precision_before_rounding`, `test_wf0_2_tolerance_matches_config` | tolerance read from `ref.tolerance_policy` (file 03) |
| BR-12 | Monetary output rounded to 3 dp **at the output boundary only** | D-091 | `round_money`, `MONETARY_ROUND_DECIMALS` | `test_wf01_aggregation_rounds_to_3dp`, `test_wf0_2_monetary_round_decimals_is_3` | stored full-precision; rounded in the presentation view/builder |
| BR-13 | Release gate derived purely from blocking-finding count; WF-0.1 not passed ⇒ WF-0.2 BLOCKING | WF-0 | `run_wf0_2`, `run_wf0_1` | `test_wf0_2_release_gate_derived_purely_from_blocking_count`, `test_run_wf0_2_release_gate_fails_on_recon_failure_and_does_not_release` | `usp_wf02_release` returns `status/proceed` |
| BR-14 | Result is **order-independent** (shuffled rows/sources give identical result) | WF-0 | all | `test_run_wf0_2_shuffled_raw_tb_rows_produce_identical_result`, `…shuffled_aggregated_source…`, `test_aggregation_is_independent_of_row_order` | SQL is set-based; add shuffle test to harness (file 07) |

### A2. WF-1 / WF-2
| ID | Rule | Oracle | Tests | Target |
|---|---|---|---|---|
| BR-20 | RAW TB header labels B..M (tolerant prefix), unit headers N..AB in exact order of the 15 codes, row-count bounds, GL integer-like | `validate_raw_tb` | `test_phase1.py` (43) | `usp_wf1_validate_inputs` |
| BR-21 | Budget structure (identifier column/row bounds) | `validate_budget`, `budget_identifier_column`, `budget_last_data_row` | `test_phase1.py` | same |
| BR-22 | Input never modified; output id ≠ input id; validation before create | `adapters.assert_not_input`, WF-1 JSON guards | `test_phase1.py` write-guard tests, `test_wf1_trial_source_d074.py` (11) | input file hashed before/after; immutable input zone |
| BR-23 | TB Current month universe = RAW TB GLs (BS asc then PL asc), completeness checked | `scan_raw_tb`, `universe_complete` | `test_wf2_logic.py` (25) | `calc.tb_current_month` + universe assertion |
| BR-24 | Per-PL-GL recon `|(G+H−I) − Σunits| ≤ ₹100`, equality passes | `reconcile_pl` | `test_wf2_logic.py` | `usp_wf2_reconcile` |
| BR-25 | Unmapped PL GL vs COA ⇒ FAIL; COA-only PL GL ⇒ informational; 3104000 ⇒ Sales / Other Operational Income Toll | `unmapped_pl_gls`, `coa_only_pl_gls`, `gl_3104000_ok` | `test_wf2_logic.py`, `test_wf2.py` (24) | `usp_wf2_review` |
| BR-26 | Status ladder FAIL / PASS_WITH_WARNINGS / PASS | `evaluate_status` | same | status function (one per workflow) |
| BR-27 | WF-2 layout facts (header row 4, first data row 5, lastRow = 5+n−1) | JS Code nodes | `test_wf2.py` | **builder contract tests** (file 05), not SQL |

### A3. WF-3
| ID | Rule | Oracle | Tests | Target |
|---|---|---|---|---|
| BR-30 | Approved GL exclusion (2799998) removed *before* mapping, recorded INFO, does not fail; only malformed exclusion config blocks | `load_approved_gl_exclusions`, `validate_gl_exclusions`, `is_excluded` | `test_wf3_logic.py` (50) | `ref.approved_gl_exclusion` + `usp_wf3_exclude` |
| BR-31 | Operational mapping: PL GL → PL index only, BS GL → BS index only; wrong sheet ⇒ BLOCKING | `build_operational_index`, `resolve_gl_mapping` | `test_wf3_mapping_logic.py` (16) | `usp_wf3_map` |
| BR-32 | `AUTHORITY_DISAGREEMENT` non-blocking (operational wins); within-source `CONFLICT` blocking; `UNMAPPED` ⇒ FAIL | same | same | same |
| BR-33 | FX: `USD = INR / rate`, rate 93.68 POC_STATIC TT_SELL single controlled point; ACTUAL ≠ BUDGET FX (85/80 recorded, never applied) | `convert_inr_to_usd` | `test_wf3_fx_logic.py` (17), `test_wf3_logic.py` | `ref.fx_rate` (source/type/effective) + `fn_inr_to_usd` |
| BR-34 | Budget normalisation: `join_eligible = NOT subtotal AND MIS line not blank`; duplicate-key check over join-eligible rows only; subtotal rows retained | `normalize_budget`, `budget_business_key` | `test_wf3_logic.py` | `calc.budget_normalized` |
| BR-35 | `PL`/`BS` amount columns are live formulas into `TB Current month` keyed by CoCd+GL, IFERROR 0 | JS node + `amountFormulaAudit` | `test_wf3.py` (47) | **builder** (formula template), SQL provides parity values |

### A4. WF-4 / WF-5
| ID | Rule | Oracle | Tests | Target |
|---|---|---|---|---|
| BR-40 | PL classification authority = `PL` tab via WF-3 (`op_main`, `op_mapping` verbatim); section from `op_main` via `section_by_main`; **no COA/fuzzy/LLM/per-GL patch** | `section_of`, `build_reporting_facts` | `test_wf4_pl_authority.py` (14), `test_wf4_section_by_main_metadata.py` (6) | `ref.section_by_main` + `usp_wf4_facts` |
| BR-41 | Profit-centre column accepted only if header `^\d{3,5}$` (BUG-1) | `parse_tbcm_unit_headers`, `parse_cmpl_unit_headers`, `_is_profit_centre_code` | `test_pipeline_compat_d064d.py` (6) | SQL has typed keys; builder asserts headers |
| BR-42 | `PL INR` lines = fold of mapping/groupings per client formulas; Revenue/Other income sign −1; COGS incl. Contra; function split; R&D = whole column | `aggregate_pl_inr`, `_component_value`, `_detail_base` | `test_wf4_logic.py` (48) | `ref.pl_inr_line_def/fold_rule` + `usp_wf4_pl_inr` |
| BR-43 | Budget crosswalk (29 1:1 + 1 subtotal consumed once + 2 ambiguous ⇒ N/A); 4-level recon, residual 0 else hard FAIL | `budget_reconciliation` | `test_wf4_logic.py`, `test_wf4.py` (46) | `ref.budget_crosswalk` + `calc.budget_recon_level` |
| BR-44 | PL recon identities (incl. BUG-3 `opex_plinr == opex_folded − AY27`) and Mapping Pivot grand total | `pl_reconciliation`, `mapping_pivot_reconciliation` | same | `ctl.reconciliation_result` |
| BR-45 | POC hard-codes (manpower ±1010 L Actual-side; IC Sales USD 7603.76; Meiji 817; Sales Promotion IC 363.36; AY13/22/27/33) are **disclosed parameters**, never derived | `_hardcode_val` + config | `test_wf4_meiji_override_d081.py` (12), `test_wf4_ay13_ay22_ay27_ay33_d082.py` (18) | `ref.poc_parameter` with source/approver/scope |
| BR-46 | OBR-10/11 function reclass disclosed only | config `function_reclass_obr` | `test_wf4.py` | review rows |
| BR-50 | Plant columns config-driven; every profit centre in exactly one column; Japan excluded | `build_plant_columns` | `test_wf5_logic.py` (50), `test_wf5_config.py` (14) | `ref.plant_column_def` |
| BR-51 | Two distinct client layouts (Operating Statement vs Plant P&L); N/A rows disclosed; percentages guard divide-by-zero | `build_operating_statement`, `build_plant_pl`, `render_*_a1` | `test_wf5_d066.py` (16) | `ref.plant_line_def` + builder layout |
| BR-52 | R1–R6 classify, never force; Row-16 export reallocation not applied, disclosed (OBR-3) | `reconciliation`, `build_review` | `test_wf5_logic.py` | `ctl.reconciliation_result` |
| BR-53 | Client-output error-token scan over **every** client tab read-back; `client_output_valid` overrides in-memory reconciled | `scan_error_tokens` | `test_wf5_result_readback_and_metadata.py` (9) | builder validation + `ctl` (file 04 §6) |

### A5. WF-6
| ID | Rule | Oracle | Tests | Target |
|---|---|---|---|---|
| BR-60 | One `run_id` format `MED-MIS-YYYYMMDD-HHMMSS-<rand6>` | `mint_run_id` (also in wf0) | `test_wf6_logic.py` (50) | `usp_run_create` (SQL mints) |
| BR-61 | POC overrides whitelist, numeric/finite/±50 % of POC default, non-empty source + approved_by; active override ⇒ REVIEW entry | `validate_overrides`, `build_review_registry` | `test_wf6_trial_overrides_d079.py` (15), `test_wf6_override_range_removed_d080.py` (10) | `ref.poc_parameter` + `usp_run_validate_parameters` |
| BR-62 | Chain stops on blocking child failure; aggregate existing Results (no recalculation) | `adjudicate_child`, `decide_final_status` | `test_wf6.py` (21) | n8n gates + `usp_run_adjudicate` |
| BR-63 | Final status PASS / REVIEW / FAIL; automation defect never only REVIEW; disclosed item never FAIL; every REVIEW reason has a registry entry | `decide_final_status`, `_review_reasons` | `test_wf6_logic.py` | `usp_run_decide` |
| BR-64 | Ledger row (workbook) + registry row (append-only, never overwrite) | `build_run_ledger_row`, `build_run_registry_row` | `test_wf6_ledger_registry_d073.py` (15) | `ctl.run_ledger`, `ctl.run_registry` |

## B. Precision contract (PROVISIONAL — OQ-T-5)
| Domain | Oracle behaviour [F] | Target storage / parity rule |
|---|---|---|
| WF-0 amounts (INR) | float sums; `round_money` 3 dp at aggregation/output; decisions on full precision | `DECIMAL(19,6)` exact sums; decision on exact; presentation rounded 3 dp. **Parity: |diff| ≤ 0.0005 INR** after rounding (INR sums of 2-dp SAP data are exact in DECIMAL; JS shows float artefacts like −8465472.040000001 — the oracle's *rounded* value is the comparison target) |
| WF-2 amounts | `round(x,2)` in findings | stored exact; findings 2 dp |
| WF-3 USD | 2 dp | `fn_inr_to_usd` = `ROUND(inr / rate, 2)` on `DECIMAL(19,6)`/`DECIMAL(19,10)`; **rounding mode must match JS `Math.round` / Python `round` behaviour for half cases — to be pinned by fixture** (Python `round` is banker's; JS `Math.round` half-up; the oracle used by tests defines the target) |
| WF-4 facts / CMPL / PL INR | 6 dp / 2 dp / 4 dp (lakh) | derived columns `DECIMAL(28,10)`; rounded where the oracle rounds and nowhere else; **parity ≤ 1e-9** on unrounded values, exact on rounded |
| WF-5 | 4 dp | as WF-4 |
| Sheets formulas | unrounded doubles | builder writes formulas; independent recalculation compared with SQL values at **≤ 1e-6 relative** (formula engine double vs SQL decimal) — **to be set at Gate 3** |
**INR 100 implication (new):** the WF-4/WF-5 oracles compare identities on values already rounded to 4 dp (WF-4 PL INR, ₹10 resolution) or 2 dp (CMPL rows, ₹1,000 resolution) in lakh. A ₹100 threshold is only meaningful on **exact rupee values**; the SQL reconciliations therefore compare unrounded `DECIMAL` amounts converted to rupees, and equivalence tests (T1) must show that the oracle's *outcomes* (PASS/FAIL per check) are unchanged on the fixtures while the *measured differences* are reported in rupees. Where an oracle outcome would flip at ₹100 (a difference between ₹100 and ₹1,000), that is a **recorded, expected deviation** from the Google behaviour (file 07 §4), not a defect of the target.
Rule: **no rounding to make a reconciliation pass.** The oracle's "decide on full precision, round afterwards" (`evaluate_recon`) is a contract for every SQL reconciliation.

## C. Documentation-vs-code discrepancies (resolve at Gate 1; none resolved by assumption)
| ID | Discrepancy | Evidence [F] | Blueprint treatment |
|---|---|---|---|
| **D-1** | **Nature mismatch severity.** Architecture doc WF0-BR-5 says "detect and block"; decision-log line 158 says INFO; line 611 says "not auto-corrected". Code has **two paths**: legacy `validate_raw_tb_input` raises it **BLOCKING** and a test pins it (`test_raw_tb_nature_mismatch_blocks_and_is_not_auto_corrected`); the path actually used by `run_wf0_2` (`validate_raw_tb_source`) is **INFO + auto-corrected** (tests `test_wf02_raw_tb_source_nature_mismatch_is_info_not_blocking_and_auto_corrects`, `test_wf0_2_nature_mismatch_is_info_not_blocking_in_generated_js`) | **Owner decision (2026-10-21): preserve the expected client report format and values; introduce no unapproved classification, presentation or value change.** Applied as: (1) Nature is **always derived** by the single rule `fn_classify_bs_pl` (as in the used path), so report content cannot be altered by a supplied label; (2) the supplied value and the mismatch are **always recorded** as a finding (never silent); (3) severity is a **controlled parameter** `nature_mismatch_severity` whose active value is **not set by this blueprint** — the observed production behaviour (INFO) is used only in parallel-run mode. **Remaining approval (OQ-D1-1, narrowed):** Finance/owner must state whether a supplied-vs-derived Nature mismatch should *block* a production run (legacy/architecture reading) or be recorded and continue (observed code reading). No report content differs between the two options; only run gating does |
| D-2 | **Two "section" derivations.** WF-3 `Section` from COA; WF-4 `section_of` from `op_main` via `section_by_main` (authoritative per D-062). | `wf3_logic`/WF-3 JS vs `wf4_logic.section_of` | Only the WF-4 derivation drives reporting; WF-3 `Section` kept as an informational column and labelled as such |
| D-3 | **Tolerance units** — see F-4 | config `recon_tolerance_lakh=0.01`, `recon_tolerance_inr=100` | **Resolved by owner 2026-10-21: INR 100** for all reconciliations (M1_02 Finance request is superseded; a named Finance approver is still to be recorded in `ref.tolerance_policy`) |
| D-4 | **OBR-9 (40 label divergences) vs D-064c ("0 real conflicts")** | decision log; OQ-T-4 | carry count as a measured value of the *live* Reference sheet at load time; do not assert 0 or 40 |
| D-5 | `Load WF-2 Config` states 5/6 layout vs actual 4/5 | CLAUDE.md §7 | builder contract uses 4/5 and asserts on read-back |
| D-6 | Stale labels `static_validation_only`/`dynamic_n8n_execution:"PENDING MANUAL TEST"` in WF-6 outputs | WF-6 JSON/oracle | not carried (F-5) |
| D-7 | Decision-log numbering gaps D-021, D-077 | OQ-T-8 | none |
| **D-8** | **Client formulas read report numbers from pivots (`GETPIVOTDATA`); the automation uses SUMIFS** | client `PL INR ` (8 calls), `Mapping ` (6), `Plant wise` (1) vs `wf4_logic`/Google `PL INR` (no `GETPIVOTDATA`) — file 10 §4 | **OQ-P-1**: either family may be built; whichever is chosen, native pivots exist and their totals are reconciled independently to SQL at INR 100 |
| **D-9** | **Sheet-name facts:** the Google export truncated `Plant-wise Income & Expense Pivot` (33) to `Plant-wise Income & Expense Piv` (31); client sheet `Plant wise income and exp pivot` is exactly 31; the approved naming convention is `MIS Report For "Month-Year"` | file 10 §5.2, §8 | OQ-W-2 (scope of the convention) |
| **D-10** | **Two different "Trial 4"s** (client workbook vs automation export) and Trial-2/3/4 are ÷2/÷5/÷7 scalings of one period | file 10 §2, §6.1 | golden-set rules in file 10 §7 / file 07 §2; "Trial-4" in earlier documents = the POC export |
| **D-11** | Client Trial-4 vs POC export differ by 0.05–0.06 lakh on PBT/PAT/Total Expenses (8 of 11 compared lines agree) | file 10 §6.3 | OQ-V-1 — no rule changed; parity report must carry it as an unexplained difference until resolved |

## D. Behaviours to port deliberately (easy to lose)
- **Order independence** (BR-14) — tests must shuffle every input set.
- **Blank ≠ zero** (BR-09) and "blank contributes zero to totals".
- **Full-precision decisions** (BR-11).
- **No deduplication of SAP lines** (BR-04) vs **duplicate GL in RAW TB is blocking** (BR-08): two opposite duplicate rules for two different objects.
- **Informational vs blocking severity table** is part of the contract — SQL findings carry `severity`; status is derived *only* from blocking count (`test_wf0_2_release_gate_derived_purely_from_blocking_count`).
- **Run-level company code declared** when the FBL3N export has no company-code column (recorded limitation).

## E. Google-era defects NOT to be reproduced (F-n)
| ID | Defect | Where [F] | Target control |
|---|---|---|---|
| F-1 | **Control data collected through a multi-`ranges` request returned one sheet** (WF-6 run 10110 "run_id MISMATCH" with agreeing tabs; hypothesis H1 — unverified in the UI) | WF-6 `Read Final Controls` pattern; `M0-Baseline/WF6_EXECUTION_FORENSICS.md` | Controls read from SQL tables with **expected-count assertions**; one query per control dataset; a missing dataset = `CONTROL_DATA_MISSING` finding |
| F-2 | **Fail-open defaults**: in `decide_final_status`, `expected_tabs` and `title_resolved` default `ok=True` when absent while `_controls_pass` defaults them `False` (inconsistent) | `wf6_logic.py` lines ~482–487 vs 685–695 | every control returns a tri-state `PASS / FAIL / NOT_EVALUATED`; **`NOT_EVALUATED` ⇒ FAIL** |
| F-3 | **Vacuous checks**: `tolerance_consistency` with empty input ⇒ ok; `output_spreadsheet_consistency` ignores children absent from the dict; `run_id_consistency` does not detect a child key that is missing from the dict; `scan_error_tokens` scans only tabs *supplied* | `wf6_logic.py` 350–400 | every control iterates over the **expected set** (5 children, 25 sheets) and fails on any member without data |
| F-4 | **Tolerance unit conflict**: ₹100 confirmed; WF-4/WF-5/WF-6 use 0.01 lakh = ₹1,000; decision log states "0.01 L = ₹100" (arithmetically wrong: 0.01 × 100,000 = 1,000) | configs, code | **Approved: INR 100.** Every reconciliation (WF-0, WF-2, WF-4 identities/budget recon/pivot ties, WF-5 R1–R6) is computed in **rupees from exact (unrounded) values**; the Google comparisons made on lakh values rounded to 2 dp (= ₹1,000 resolution) cannot support a ₹100 test and are not reproduced. `ref.tolerance_policy` holds value, unit, effective date, approver; WF-6 `tolerance_consistency` is replaced by a SQL check that every child used the **same policy version** and that the value equals the approved 100 INR. **Not claimed:** that INR 100 has been exercised across multiple periods — the retained evidence is one period (and the three scaled variants of it, file 10 §6.1) |
| F-5 | Stale/misleading status labels | WF-6 output | removed |
| F-6 | Output spreadsheet title unresolved expression (`={{ }}`) (BUG-5) | WF-1 | title built by SQL, asserted resolved (`title_resolved` over expected pattern) |
| F-7 | Registry write failure not treated as run failure | WF-6 registry append | registry append is a SQL insert inside the run-completion transaction; failure ⇒ run `FAIL`/`INCOMPLETE` and visible error (never swallowed) |
| F-8 | Row-offset formula bugs (H390→$D391; Plant-wise 45 `#REF!`) | WF-2, WF-5 | formulas generated from the contract with a **single row-resolution function**, then recalculated and error-scanned (file 05 §6) |
| F-9 | Mixed-vintage runs (deployed JSON ≠ repo) | M0 forensics | `ref`/code versions pinned per run (file 03 `run_version_pin`) |
