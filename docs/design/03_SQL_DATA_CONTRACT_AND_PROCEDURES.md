# 03 — SQL Data Contract and Procedure Inventory (PROVISIONAL)

**Status:** design-level inventory. **No DDL, no executable SQL** is included or created (Gate 2 approval, then Gate 4 slices). SQL Server version/edition/collation/authentication are **unknown [M]** (M1_01 request, AD-1); everything here is portable to any supported version unless noted. Names are provisional (OQ-D-1: layer-based vs workflow-based schemas — this blueprint proposes layer-based).

**Revision 2 (2026-10-21) — changes applied:** (a) `ref.tolerance_policy` is seeded by the approved **INR 100** rule (§1a); (b) the output is **two workbooks** per run, so `out.workbook_build` and `ctl.sheet_manifest` carry `deliverable ∈ {CLIENT, AUDIT}` (§2, §6); (c) native pivots add `ref.pivot_definition` and `out.pivot_manifest` (§1a, §6); (d) the nature-mismatch severity is a parameter, not a constant (§1a); (e) reporting-period-derived names are produced from SQL (`mis.fn_report_tab_name`). Still **no DDL or procedure code**.

## 1a. New/changed reference objects (design level)
| Object | Content | Notes |
|---|---|---|
| `ref.tolerance_policy` | `policy_id`, `scope` (WF-0 / WF-2 / WF-4 / WF-5 / ALL), `value`, `unit` (**INR**), `comparison` (`ABS(diff) <= value` passes — equality passes, BR-11), `basis` (`EXACT_UNROUNDED`), `effective_from`, `approved_by`, `approved_on`, `source` (owner approval message 2026-10-21), `is_active` | Seed: **ALL = 100 INR**. `approved_by` must name the Finance approver (to be recorded; owner approval cited as source). Report-only secondary thresholds are **not** used for gating |
| `ref.parameter` | `nature_mismatch_severity` (`INFO`/`BLOCKING`; active value **unset until OQ-D1-1 is answered**; procedures refuse PRODUCTION mode while unset), plus other controlled parameters (rounding policy, scale) | file 02 D-1 |
| `ref.pivot_definition` | per native pivot: `pivot_code`, `deliverable`, `sheet_ref`, `location_anchor`, `source_dataset` (a SQL view name), `row_fields[]`, `column_fields[]`, `page_fields[]`, `data_fields[]` (field, function, caption, number format), `layout` (tabular/compact/outline), `grand_totals`, `field_name_exactness` (preserve trailing spaces?), `refresh_policy` | content is **derived from the client pivot definitions (file 10 §5)**; which set is reproduced = OQ-W-1/OQ-P-1 |
| `ref.workbook_contract` | `deliverable`, `contract_version`, sheet list/order/audience, tab-name pattern (`MIS Report For "{Month}-{Year}"` where it applies), template hash | the approved naming pattern is data, not code |
| `ref.reporting_period` | `period_code` (YYYY-MM), `month_name`, `year`, `fy_start`, `period_end` | feeds `fn_report_tab_name` and the date-range validations (BR-06); no `GETDATE()` in naming |

## 1. Schemas and responsibilities
| Schema | Content | Mutability |
|---|---|---|
| `ref` | versioned reference data: COA, Reference PL/BS mapping, KE5Z GL route, approved profit centres, approved GL exclusions, FX policy, tolerance policy, POC parameters, PL INR definitions/fold rules, budget crosswalk, plant column and line definitions, workbook contract metadata | insert-only versions; `is_active` per version; approver + date + source hash |
| `run` | run header, steps, parameters, overrides, version pins, input files, lineage events | one writer procedure each; events append-only |
| `stg` | rows as ingested from files (one table per source), with `run_id`, `source_file_id`, `source_row`, raw values as text + typed parse result | append-only per run; never updated after load |
| `calc` | per-run calculation outputs (aggregates, enriched RAW TB, TB Current month, mapping, FX, budget, facts, CMPL, PL INR, plant) | written by one procedure per table; re-run of a step deletes+rewrites **only that step's rows for that run** inside a transaction |
| `ctl` | findings, reconciliation results, control results, review registry, ledger, registry, acceptance | findings/ledger/registry append-only |
| `out` | workbook build records, per-sheet manifests, builder validation results, publication | append-only |
Cross-schema rule: `calc.*` reads only `stg.*`, `ref.*` and earlier `calc.*` of the **same `run_id`**. No object reads another run's `calc` except the explicit prior-period procedure (OBR-7; undecided).

## 2. Run lineage model (requirement: preserve lineage across parent, children, SQL, workbook)
- `run.run` — `run_id` (minted **by SQL**, format `MED-MIS-YYYYMMDD-HHMMSS-<rand6>` to stay compatible with BR-60), `company_code`, `reporting_period`, `trigger_type`, `state`, `created_utc`, `parent_run_id` (NULL for orchestrator runs), `n8n_execution_id` (parent), `mode` (`PRODUCTION`/`PARALLEL_VALIDATION`/`TEST`), `code_version_pin_id`, `ref_version_pin_id`.
- `run.run_step` — one row per (run, workflow, step): `workflow_code` (OPMIS-WF-n), `n8n_workflow_id`, `n8n_execution_id`, `procedure_name`, `started/ended`, `status`, `proceed`, `blocking_count`, `info_count`, `rows_in/rows_out` (expected counts asserted).
- `run.run_input_file` — `file_id`, `logical_name` (FBL3N/KE5Z/RAW_TB/BUDGET/REFERENCE_MAPPING/TEMPLATE), `sha256`, `bytes`, `modified_utc`, `storage_zone`, `registered_utc`, `registered_by`, `hash_verified_after_run` (immutability).
- `run.run_parameter`, `run.run_override` — effective parameters and each POC override with `value`, `source`, `approved_by`, `scope`, `default_value`, `within_range` (BR-61).
- `run.run_version_pin` — every `ref.*` version and builder/contract/template/procedure version used (closes F-9).
- `run.run_event` — append-only lineage events (step start/finish, child call, file moved, builder request/response, publication, registry write) with `correlation_id`.
- **Workbook lineage:** the builder receives `run_id` + `build_id` **per deliverable**; writes both into the audit workbook's `WF-6 Run Ledger` sheet and into document properties of **both** workbooks, and returns a manifest hash. `out.workbook_build` links `build_id ↔ run_id ↔ deliverable (CLIENT/AUDIT) ↔ file sha256`; the pair (CLIENT, AUDIT) of one run is bound by `run_id` and a shared `pair_id`, and **publication of one without the other is refused** (§4 `usp_out_publish`). `out.pivot_manifest` records per pivot: `pivot_code`, location, source range, cache record count, refresh state and the SQL-vs-pivot grand-total comparison result.
- **Rule:** any row in `stg/calc/ctl/out` without a valid `run_id` is rejected by FK. Parent/child consistency is a **FK + control query**, not a text comparison of IDs read from tabs.

## 3. Staging contract (per source)
| Table | Key | Columns (design level) | Notes |
|---|---|---|---|
| `stg.sap_fbl3n_line` | (`run_id`, `source_row`) | source columns as text; typed: `gl`, `profit_centre`, `amount_local`, `posting_date`, `company_code`; `parse_status`; `row_class` (DATA/BLANK/NON_DATA) | cleanup is classification (not deletion): excluded rows stay with a class and an INFO finding |
| `stg.sap_ke5z_line` | same | `account`→`gl`, `profit_centre`, `amount_pclc`; `is_ke5z_gl_master_member` | |
| `stg.raw_tb_line` | (`run_id`, `source_row`) | `gl`, `nature_supplied`, `company_code`, `g/h/i/j`, `short_text`, supplied unit columns N:AB, col L (carried as-is, OQ-B-6) | header detection scans first 10 rows (oracle), parameterised |
| `stg.budget_line` | (`run_id`, `source_row`) | identifier, MIS line, period cells, `is_subtotal` | |
| `stg.reference_pl`, `stg.reference_bs` | (`run_id`, `source_row`) | snapshot of the Reference mapping used by the run (also versioned in `ref`) | the run uses `ref` version; staging keeps evidence |
Each `stg` load procedure returns: `rows_read`, `rows_class_data/blank/nondata`, `header_row`, and **asserts `rows_read == rows_in_file`** supplied by the loader (completeness), else `STG_COUNT_MISMATCH` BLOCKING.

## 4. Procedure inventory
Naming: `mis.usp_<wf>_<action>`; every procedure takes `@run_id`, returns a **result set with fixed columns** `status, proceed, blocking_count, info_count, rows_in, rows_out, message`, writes findings to `ctl.finding`, and raises an error (not a silent return) on contract violations (wrong state, unknown run). **None is executable yet.**

| WF | Procedure | Responsibility | Oracle equivalent |
|---|---|---|---|
| run | `usp_run_create` | mint run, set pins, state `CREATED` | `mint_run_id`, `create_run_context` |
| run | `usp_run_register_file` | record hash/size/zone | — |
| run | `usp_run_validate_parameters` | company code, period, overrides (range/source/approver) | `validate_run_config`, `validate_overrides`, `validate_run_context` |
| run | `usp_run_set_state` | state machine guard (file 06 §4) | — |
| 0.1 | `usp_wf01_load_fbl3n`, `usp_wf01_load_ke5z` | stg load + class + count assertion | `clean_sap_rows` |
| 0.1 | `usp_wf01_validate` | columns, PC, amount, date, company code | `validate_fbl3n_input`, `validate_ke5z_input` |
| 0.1 | `usp_wf01_aggregate` | keyed SUM by (GL,PC) | `aggregate_fbl3n`, `aggregate_ke5z` |
| 0.1 | `usp_wf01_select_source` | D-095 rules 1–3 | `resolve_source_selection` |
| 0.1 | `usp_wf01_finish` | status ladder, proceed | `run_wf0_1` |
| 0.2 | `usp_wf02_load_raw_tb` | stg + header detection + cleanup | `validate_raw_tb_source` |
| 0.2 | `usp_wf02_validate_join` | universe, duplicates, malformed aggregate | `check_aggregate_gl_universe`, `build_gl_pc_lookup` |
| 0.2 | `usp_wf02_enrich` | join, K/M/AC, pending resolution, recon | `enrich_raw_tb`, `evaluate_recon` |
| 0.2 | `usp_wf02_release` | gate | `run_wf0_2` |
| 1 | `usp_wf1_validate_inputs` | RAW TB/Budget structure | `validate_raw_tb`, `validate_budget` |
| 2 | `usp_wf2_build_tbcm` | universe, unit split, COA join | `scan_raw_tb` + WF-2 JS |
| 2 | `usp_wf2_reconcile`, `usp_wf2_review`, `usp_wf2_finish` | per-GL recon, unmapped, 3104000, status | `reconcile_pl`, `unmapped_pl_gls`, `evaluate_status` |
| 3 | `usp_wf3_exclude`, `usp_wf3_map`, `usp_wf3_fx`, `usp_wf3_budget`, `usp_wf3_finish` | as BR-30…34 | `wf3_*_logic` |
| 4 | `usp_wf4_facts`, `usp_wf4_current_month_pl`, `usp_wf4_pl_inr`, `usp_wf4_budget_recon`, `usp_wf4_pl_recon`, `usp_wf4_review`, `usp_wf4_finish` | as BR-40…46 | `wf4_logic` |
| 5 | `usp_wf5_plant_facts`, `usp_wf5_operating_statement`, `usp_wf5_plant_pl`, `usp_wf5_recon`, `usp_wf5_review`, `usp_wf5_finish` | as BR-50…53 | `wf5_logic` |
| 6 | `usp_run_collect_controls` | **assemble complete control datasets** (see §6), compute `completeness` per dataset | new |
| 6 | `usp_run_decide` | final PASS/REVIEW/FAIL from controls + children + registry | `decide_final_status` (re-specified fail-closed) |
| 6 | `usp_run_ledger`, `usp_run_registry_append` | write ledger / append registry (inside completion transaction) | `build_run_ledger_row`, `build_run_registry_row` |
| out | `usp_out_register_build`, `usp_out_record_pivot_manifest`, `usp_out_record_validation`, `usp_out_publish` | builder lineage per deliverable, pivot manifest, validation outcome, **paired** publish record (CLIENT+AUDIT together or neither) | — |
| ref | `fn_report_tab_name(period_code, pattern)` | builds `MIS Report For "Month-Year"` from the reporting period; refuses a result > 31 characters or containing any of `[ ] : * ? / \` or a leading/trailing apostrophe | Excel rules verified (file 05 §3.2) |

## 5. Findings model (`ctl.finding`)
`finding_id`, `run_id`, `step_id`, `code` (e.g. `WF0_RECON_FAIL`), `severity` (`BLOCKING`/`WARNING`/`INFO`), `source` (FBL3N/KE5Z/RAW_TB/AGGREGATED_SOURCE/RUN_CONTEXT/…), `sheet_or_table`, `row_ref`, `field`, `actual_value`, `expected_value`, `message`, `created_utc`. This is the oracle `ValidationError` shape (`wf0_logic.py` lines ~157–175) **plus** `run_id/step_id`. The oracle's finding codes are preserved verbatim so tests can compare code+severity+row. Status is derived **only** from counts by severity (`BR-13`).
Additional codes introduced by the target (not in the oracles) are marked `OPMIS_*` and listed in the acceptance matrix: `OPMIS_CONTROL_DATA_MISSING`, `OPMIS_CONTROL_DATA_INCOMPLETE`, `OPMIS_CONTROL_DATA_MALFORMED`, `OPMIS_STG_COUNT_MISMATCH`, `OPMIS_REGISTRY_WRITE_FAILED`, `OPMIS_BUILD_VALIDATION_FAILED`, `OPMIS_INPUT_CHANGED_DURING_RUN`.

## 6. Control datasets (the fail-closed foundation, requirement C)
`usp_run_collect_controls` produces, per run, **one row per expected control subject** and a `completeness` record:
| Dataset | Expected rows | Completeness assertion |
|---|---|---|
| `ctl.child_result` | exactly 5 (WF-1…WF-5) + parent | count = 5 ∧ each has `status`, `proceed`, `run_id` NOT NULL ∧ `run_id` FK = parent run |
| `ctl.child_tolerance` | 5 | each child reports `tolerance_inr` value from the **same policy version** |
| `ctl.child_output_target` | 5 | each references the same `build_id`/`output_id` |
| `ctl.sheet_manifest` | **8 (CLIENT)** + the audit-workbook sheet list (count fixed by OQ-W-3) — per `ref.workbook_contract` | exactly the expected sheet names per deliverable, each with `row_count`, `col_count`, `error_token_count` (error-typed **and** literal-token cells), `scanned = TRUE`; **every client sheet is mandatory in the scan** |
| `ctl.pivot_manifest` | one row per contract pivot (`ref.pivot_definition`) | `exists`, `source_range_ok`, `cache_records = source rows`, `refreshed_after_data = TRUE`, `grand_totals_equal_sql` (INR 100) — any FALSE ⇒ FAIL |
| `ctl.review_registry` | ≥ 0 | each entry has `reason_code`, `source`, `approved_by` where the policy requires |
| `ctl.run_title` | 1 | resolved title pattern matches |
`completeness.status` ∈ {`COMPLETE`, `MISSING`, `INCOMPLETE`, `MALFORMED`}. **Only `COMPLETE` datasets are compared.** Any other status ⇒ finding `OPMIS_CONTROL_DATA_*` BLOCKING and final status FAIL; the comparison procedures are not executed against incomplete data (no "0 mismatches by absence").

## 7. Security and operations (provisional)
- Principals: `mis_n8n` (EXEC only on `mis.usp_*`; no table DML), `mis_builder` (read on `out`-view + `calc`/`ref` views for its run; write only `out` via procedures), `mis_admin` (migrations), `mis_reader` (finance read-only views). **No principal receives broad table rights.**
- Secrets: connection strings/credentials are never stored in SQL, n8n workflow JSON or reports (credential store only).
- Migrations: numbered, idempotent, applied by the DBA; every run records the schema version.
- Backups/retention: DBA-owned (OQ-O-5); `ctl.run_registry` and `ctl.finding` must be inside the backup set.
- Data volume [F]: 35,792 FBL3N rows, 386 GLs, 15 profit centres, ~542 aggregates per run — small; no partitioning needed (design for 10× headroom only).

## 8. Open points affecting this contract
(Closed in revision 2: tolerance = INR 100; deliverables = CLIENT + AUDIT.) OQ-D1-1 nature-mismatch severity; OQ-W-1/-3 sheet sets; OQ-P-1 pivot read-out; OQ-D-1 schema layout; OQ-T-5 precision parity; OQ-O-4 duplicate-run policy (affects uniqueness of `(company_code, reporting_period, mode)`); OQ-B-7 prior-period persistence for MTD; OQ-S-1 scope of `PL USD`/`BS PL format`; AD-1 SQL environment facts; OQ-D1-1 Nature severity parameter. See file 08.
