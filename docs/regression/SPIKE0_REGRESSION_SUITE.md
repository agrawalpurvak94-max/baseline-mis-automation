# Spike 0 Offline Regression Suite — coverage, results, gaps

**Date:** 2026-10-22 · **Scope:** pure-Python regression tests for the eight Spike 0 findings (R-S0-1…8) + a review-only SQL bootstrap draft lint.
**Not in scope / not done:** any Excel, SQL, Docker, network or credential use; any change to the parent repository, Inventory, Google MIS, shared n8n, containers, databases, volumes or workbooks; any commit/push.

## 1. How to run (exact command)
```
cd C:\Medreich-MIS-Dev\repo
set PYTHONDONTWRITEBYTECODE=1 & set PYTHONPYCACHEPREFIX=C:\Medreich-MIS-Dev\pycache
python -B -m pytest -rA
```
Python 3.12.10, pytest 9.1.1, no third-party plugins. Per-run output (new timestamped directory, never overwritten): `test-output\regression\runs\<ts>_<pid>\results.json` (per-test outcome, marker kind, skip reason) and the generated synthetic fixtures; console transcript `test-output\regression\console_<ts>.txt`.

## 2. Result of the final run (run dir `20261022T204154_20216`, console `console_20261022T204153.txt`)
`230 passed, 7 skipped (NOT_RUN), 1 xfailed (strict, disclosed gap), 0 failed` in ≈ 6 s · exit status 0 · `parent_phase1_pycache_unchanged = true`.

| Test kind (marker) | Meaning | Passed | Not run / xfail |
|---|---|---|---|
| `model` | contract/model of a rule (NOT real Excel/SQL behaviour) | 121 | — |
| `recorded_evidence` | assertions over **hash-verified recorded Spike 0 Excel outputs** (jobs j02/j10/j11/j12/j21–j25/j30, `R4_excel_variants.json`); the hashes are pinned in `tests/fixtures/provenance.json` and re-checked every run | 20 | — |
| `fixture_generated` | fresh synthetic OOXML workbooks built in the run directory (no Excel) and analysed with the Spike 0 detector | 15 | — |
| `static` | script/document/config analysis (PowerShell supervisor scripts, the SQL draft text, imports, secrets, environment envelope) | 73 | 1 xfail |
| `legacy_characterization` | read-only characterisation of the parent WF-6 oracle (documents the fail-open defect; does not endorse it) | 1 | — |
| `excel_integration` | live desktop Excel | 0 | **7 NOT_RUN** |

Earlier iterations of this same session produced two failures that were **test defects, not library defects**: (1) a decimal tolerance boundary (`100.001` vs tol `0.001`) is not exactly representable in binary float → boundary assertions now use exactly representable values and the limit is recorded as a precision finding (see §5, G-7); (2) the fixture holds four (not five) real read-outs → the assertion now pins the exact four cell addresses (also guarding against a vacuous pass).

## 3. Coverage per finding
| ID | What is asserted | Kind(s) | Test module |
|---|---|---|---|
| R-S0-1 appended rows | healthy fixture is fresh (positive control); a row appended at 305 with cache `A5:Z304` is flagged `ROWS_OUTSIDE_CACHED_RANGE` **even though the cache timestamp is fresh**; `expected_cache_ref` is computed from the row count; all findings of `check_source_range` incl. missing input ⇒ `NOT_EVALUATED`; recorded j25 shows Excel refresh succeeded, values unchanged, cache still 299 records, detector still not fresh | model, fixture_generated, recorded_evidence | `test_s0_1_appended_rows.py` |
| R-S0-2 header rename / misleading freshness | header rename detected with exact trailing-space semantics; value/removed/new-item/time-only stale variants flagged; `refreshOnLoad=1` is not accepted as freshness; `decide()` never accepts on freshness alone (None/unknown ⇒ REJECT); recorded j23: Excel reported OK yet `Grouping ` row field vanished from all pivots, footprints shrank, `GETPIVOTDATA` ⇒ `#REF!`; recorded R4 V4: detector said **fresh** after the rename ⇒ acceptance still REJECT via pivot-contract findings | model, fixture_generated, recorded_evidence | `test_s0_2_header_rename_and_freshness.py` |
| R-S0-3 unrendered pivot ⇒ 0 | authored-but-unrendered fixture pivots have zero output cells; Excel-refreshed copy has output; recorded j12 pre-refresh: read-outs `C6/C12/C13 = 0` **with no error** and Mapping host sheet empty; `classify_readout_value` table (12 cases): unrendered/absent-item/zero-unproven/mismatch/error/sentinel/`None` all fail; a proven zero passes only with rendered pivot + item present | model, fixture_generated, recorded_evidence | `test_s0_3_unrendered_pivot.py` |
| R-S0-4 IFERROR masking | lint flags `IFERROR/IFNA` around pivot reads (4 forms); 8 bad-reference diagnoses (data field/field/item spacing, unknown, non-literal); the four real fixture read-outs are lint-clean; the deliberate probes are flagged; recorded j11: bare `GETPIVOTDATA` ⇒ visible `#REF!` ×3, the same failing call in `IFERROR(…,"MISSING")` ⇒ plausible text `MISSING`; sentinel text never accepted as a number | model, fixture_generated, recorded_evidence | `test_s0_4_iferror_masking.py` |
| R-S0-5 process lifecycle | `verify_kill_target` refuses invalid/pre-existing/unknown/non-Excel/older processes, 3 s slack boundary; scanner flags every by-name termination pattern and ignores comments; production scripts `Invoke-ExcelJob.ps1` and `excel_job.ps1` are PID-scoped and contain the verification tokens; no script kills by name; recorded j10/j21/j02 forced kills hit only the new PID and left every pre-existing Excel alive; recorded j30 left the user's Excel untouched | model, static, recorded_evidence | `test_s0_5_process_lifecycle.py` |
| R-S0-6 footprint | rule reproduces all six observed Excel footprints (n_leaves 20 and 21 × 3 shapes); the Spike 0 authoring model is proven wrong (`H2:J23` vs `H2:J24`); only observed combinations are marked `verified`; compact/outline/column-field layouts are **refused**, not guessed; recorded j11/j22/j24 match the rule | model, recorded_evidence | `test_s0_6_footprint.py` |
| R-S0-7 fail-closed controls | absent / non-PASS / unrecognised state of each of the 10 required controls ⇒ FAIL (parametrised per control); empty/None/malformed data ⇒ FAIL; REVIEW only with all PASS + disclosed items; failure is never downgraded by disclosures; legacy oracle characterised as fail-open (REVIEW with three controls never run) | model, legacy_characterization | `test_s0_7_failclosed_controls.py` |
| R-S0-8 environment classification | exact tested environment = validated; any other session/build/edition/OS = unvalidated; no Windows desktop = unsupported; missing facts = unknown; an override can never create Excel in unsupported/unknown; envelope file claims nothing beyond the interactive desktop; recorded j11 build equals the envelope | model, static, recorded_evidence | `test_s0_8_environment_classification.py` |
| hygiene | no process/network/SQL/Excel imports in library or tests; no credential patterns; suite confined to `C:\Medreich-MIS-Dev`; 18 recorded artefacts hash-pinned and re-verified; parent `phase1\__pycache__` unchanged; deterministic fixture generation | static, fixture_generated | `test_isolation_and_determinism.py` |
| SQL draft lint | the review-only bootstrap/teardown text: `:on error exit`, sysadmin-only preflight, existence checks, marker-based ownership, no credential material, password only via `$(MIS_LOGIN_PASSWORD)` (single occurrence, non-dynamic `CREATE LOGIN`), exactly one grant (`EXECUTE ON SCHEMA::[mis]`), no DROP/ALTER of existing objects (bootstrap), no tables/procedures, teardown guarded by token + marker | static | `test_sql_bootstrap_draft_static.py` |

## 4. NOT_RUN (honestly not executed)
The 7 tests in `tests/test_excel_integration_not_run.py` (one per finding R-S0-1…6 and the unattended-session claim of R-S0-8) are placeholders auto-skipped with the reason string `NOT_RUN: needs a supervised interactive desktop Excel run…`; they contain no Excel code. **No Excel-dependent test was executed in this task.** The real Excel behaviour is covered only by the *recorded* Spike 0 outputs (labelled `recorded_evidence`), which prove what Excel did in the Spike 0 run on Excel 16.0 build 20430, not that today's code would pass against a live Excel. SQL: the draft scripts were **not executed** and no SQL connection of any kind was made; the lint proves the text satisfies the written safety rules, not that it runs correctly (`NOT_RUN`).

## 5. Remaining gaps (explicit)
| # | Gap | Consequence | Closing action |
|---|---|---|---|
| G-1 | No live Excel regression run (7 NOT_RUN) | model/recorded tests cannot detect an Excel/Office build change or a new behaviour | supervised interactive run in the validated envelope, owner approval |
| G-2 | Footprint rule verified only for 6 combinations (20/21 leaves; 3 shapes); compact/outline/column-field layouts unmodelled | other shapes/leaf counts are extrapolation (`verified=False`) | extend Excel evidence before the builder relies on them |
| G-3 | `bin/diag_open.ps1` kills by PID without the full verification tokens (strict xfail) | diagnostic only; not in the production path | fix in the Gate 3 builder scripts, not by editing Spike 0 evidence |
| G-4 | Read-out lint requires literal GETPIVOTDATA arguments; cell-reference arguments are reported as `*_NOT_LITERAL`, not resolved | dynamic formulas must be linted after evaluation or avoided | decide formula style at Gate 3 |
| G-5 | `decide()` / `decide_status()` are policy models; the production orchestrator (n8n + SQL) does not exist yet | the policy is tested, its implementation is not | Gate 4 slice tests must re-use these cases as acceptance tests |
| G-6 | The legacy-oracle characterisation reads the parent `wf6_logic.py` in place (bytecode disabled); it is skipped if the parent file moves | one test depends on the parent tree | acceptable; documented |
| G-7 | Money comparisons in these helpers use binary float with an explicit tolerance; decimal boundaries are not exact | production reconciliation must use exact decimals/integer paise (R-E01; rounding contract Q-001/Q-003 unresolved) | decide rounding contract; add Decimal parity tests at Gate 1/4 |
| G-8 | No test of the Workbook Builder, File Service, SQL procedures or n8n behaviour | outside this task by design | Gates 1–4 |
| G-9 | Hash pins prove the recorded artefacts are unchanged, not that Spike 0 itself was correct | provenance, not validity | Spike 0 acceptance already recorded (DL-007) |
| G-10 | Mutation testing was not performed; negative controls are built into each rule's parametrised cases | residual risk that a test is weaker than intended | optional later hardening |
