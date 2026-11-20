# 07 — Validation and Acceptance Test Matrix (PROVISIONAL)

**Nothing is executed by this document.** Tests are *specified*; they are written and run in Gate 4/5 only after approval. Existing Python tests are **not re-run** (one authorised run exists: 866 cases passed, E-02) and are *reused as the specification and as data sources* for equivalence fixtures.

**Revision 2 (2026-10-21):** tolerance = **INR 100** (no "report both" thresholds); two deliverables (CLIENT 8-tab, AUDIT) each with its own acceptance criteria (file 05 §3A); native-pivot tests (T4-P); naming tests; golden set re-defined from the client-workbook forensics (file 10 §7); parity covers the client reference and the POC export separately.

## 1. Test layers
| Layer | Scope | Mechanism | Gate |
|---|---|---|---|
| T0 | Reference-data load (COA 299 rows byte-equal, Reference PL/BS, KE5Z GL list, 15 profit centres, exclusions, crosswalk, FX/tolerance policy) | load + hash + row-count + key-uniqueness assertions | 4 |
| T1 | **Oracle equivalence** — every procedure vs its oracle function | shared fixtures → run oracle (Python) and procedure (SQL) → compare findings (code, severity, row_ref) and outputs within the precision contract (file 02 §B) | 4 |
| T2 | Procedure contract — state machine, idempotency, completeness assertions, FK lineage, error on illegal call | SQL-level tests | 4 |
| T3 | n8n structure — no business Code, wiring, gates, topological references, credentials, no secrets | static JSON tests (port of `test_wf*.py` approach) | 4 |
| T4 | Builder — V-01…V-13, CT-1…CT-10 | spikes (Gate 3) then regression | 3/4 |
| T5 | **Negative / fail-closed control tests** (§5) | injected faults | 4 |
| T6 | End-to-end on golden cases | full chain on registered fixtures | 4/5 |
| T7 | **Parity** vs the Google reference (§4) | comparison tool | 5 |
| T8 | Non-functional — performance, concurrency, recovery, security, retention | scripted | 4/5 |
| T9 | Parallel run — N periods old vs new with sign-off | operations | 5 |

## 2. Test data (golden cases)
| Case | Content | Status |
|---|---|---|
| G-1 | Real WF-0 data: 35,792 FBL3N rows → 473 FBL3N + 69 KE5Z = **542** aggregated records (D-091 live numbers) | available in repo history [F]; sanitised extract needed |
| G-2 | **Composite candidate golden set (file 10 §7 row 5):** input = Client Trial-4 `RAW TB` + `Budget 26-27` (+ Reference mapping) — proven to be the Google Trial-4 run's input (902/902 non-zero values contained, GL set 386 = 386); expected structure/format = Client Trial-4 report tabs; expected numbers = oracle output on that input (once authorised) cross-checked with the POC export `Medreich MIS POC - 2026-07 - Trial 4.xlsx` and Client Trial-4 values; accepted-differences register | **CANDIDATE, not authoritative:** 0.05–0.06 lakh residual unexplained (OQ-V-1), Client Trial-4 pivot freshness unverified (OQ-V-3), oracle-vs-export skew check (M0-7) not done |
| G-2b | Client Trial (unscaled) — the forensic history baseline (D-064b); **not** the input of the Google Trial-4 run | reference only |
| G-2c | Client Trial-2/3 — ÷2 / ÷5 scalings of the same period | **scale-invariance tests only; they are not independent periods** (file 10 §6.1) |
| G-3 | Other Google trial outputs still retrievable (AD-6) | pending owner export |
| **G-6** | **A second, non-scaled, different-period real data set** | **not available — OQ-V-2.** Without it the INR 100 tolerance and every period-dependent rule are tested on one period only; reports must say so |
| G-4 | Oracle-generated edge cases: tolerance boundary (100.0000 / 100.0004 / 1000), shuffled order, duplicate GL, missing profit-centre pair, pending exception accept/reject, BS rows, N/A rows, empty/short/garbled control data | to be generated from existing test fixtures (`phase1/tests/fixtures/`) |
| G-5 | Deliberately altered Google workbook (one cell changed per sheet) to prove the parity tool detects | to build |
Sensitive data rule: golden data stay in the restricted fixture store; reports show counts/hashes only.

## 3. Equivalence acceptance (T1) — what must match
| Stage | Compare | Criterion |
|---|---|---|
| WF-0.1 | `AggregatedRecord` set; finding codes+severity+row; counts (input/cleaned/excluded/blank/non-data; fbl3n_agg, ke5z_agg; routing exclusions; exceptions) | identical after 3-dp rounding of amounts |
| WF-0.2 | enriched rows (G,H,I,J,K,M, plant values incl. **NULL vs 0**, plant_total, AC, status), reconciliation counts, release gate | identical (amounts after 3-dp rounding; status exact) |
| WF-2 | universe, per-GL variances, unmapped list, status | identical; variances 2 dp |
| WF-3 | index counts, mapping result per GL (operational/COA, disagreement/conflict/unmapped/excluded), USD (2 dp), budget normalisation counts, status | identical; USD exact at 2 dp |
| WF-4 | facts, CMPL rows, PL INR lines (4 dp), budget recon levels (L1…L4 residual), mapping-pivot totals, identities | ≤ 1e-9 unrounded; exact rounded |
| WF-5 | plant partition, OS/P&L lines, R1–R6, review rows, status | as WF-4 |
| WF-6 | final status, review reasons, registry entries | identical for **well-formed complete** inputs; **not required to match** the Google behaviour on malformed/missing inputs (§5 supersedes) |
Pass = 100 % of fixtures, no unexplained diff; an explained diff needs a recorded decision.

## 4. Parity against Google (T7, Gate 5) — method
Levels (as in forensic doc 04 §11, reproduced as intent): L1 inventory (sheets/order/names) · L2 structure (rows/cols/headers/anchors) · L3 formulas (text + function set + reference graph) · L4 values (recalculated) · L5 formats/styles · L6 pivots/totals.
- Compare **the same period** produced by (a) the client reference workbook (Client Trial-4: layout, formats, pivots, headline values), (b) the Google POC export (calculation behaviour) and (c) the oracles, against the new system. **Gating tolerance = INR 100 on exact rupee values.** Where the Google system passed a check that fails at ₹100 (difference between ₹100 and ₹1,000), the parity report lists it as an **expected, approved deviation** (file 02 §B), not as a defect — and the claim "INR 100 works across periods" is **not** made from this data (one period; G-6 missing).
- Known, *explained* differences are registered up front (not tolerated silently): month-specific tab names (`MIS Report For "Month-Year"`) vs Google names; Google's 31-char truncation; `_xludf.IFNA` / cached `#NAME?` removed; AA:AC decision (OQ-T-3); title resolved; labels removed (F-5); Budget YTD single-month vs 4-month (OBR-17 KD-B1); tolerance units (F-4); client files' own error blocks (`#REF!`/`#DIV/0!`, file 10 §6.1) **not reproduced**; client number formats (accounting, whole units) vs Google single format; client `GETPIVOTDATA` vs SUMIFS (OQ-P-1); client 299-GL pivot source vs Google 173 rows.
- Parity is **not** a statement that the Google result was right: the Trial-4 `Direct Sales USD = −2,159.58` (OQ-T-6) and the accepted PAT (OQ-B-22) need Finance judgement; the parity report lists them as "reproduced, awaiting business confirmation".
- Minimum scope before cut-over proposal: ≥ 5 periods (the programme's own trial plan), including a period with at least one reconciliation difference between ₹100 and ₹1,000 if one can be found (otherwise the decision rests on synthetic cases only — reported as such).

## 5. Negative / fail-closed control tests (T5) — mandatory, derived from the WF-6 defect
Each test **injects a fault and requires the specific result**; a "PASS" run on any of these is a test failure.
| ID | Fault | Required result |
|---|---|---|
| NC-01 | a child result row absent (only 4 of 5) | `OPMIS_CONTROL_DATA_INCOMPLETE`, run FAIL; run-id comparison **not executed** |
| NC-02 | child result present, `run_id` NULL/empty | MALFORMED ⇒ FAIL (not "mismatch", not "ok") |
| NC-03 | control dataset returns **one sheet instead of the expected set** (the H1 pattern) | INCOMPLETE ⇒ FAIL |
| NC-04 | child `run_id` differs (all data complete) | `RUN_ID_MISMATCH` FAIL, naming the child |
| NC-05 | sheet manifest has 24 of 25 sheets | missing-sheet FAIL (never default ok) |
| NC-06 | sheet manifest row exists but `scanned = FALSE` | FAIL |
| NC-07 | error token in a client sheet cell (type error) | FAIL, sheet+cell coordinates, no value |
| NC-08 | literal text `#REF!` in a client-sheet label | FAIL |
| NC-09 | title contains unresolved expression | FAIL |
| NC-10 | tolerance policy absent for a reconciling workflow | step refuses to run; `NOT_EVALUATED` ⇒ FAIL |
| NC-11 | child used a tolerance value ≠ 100 INR, a different unit (e.g. lakh), or a different policy version | FAIL |
| NC-23 | difference of exactly 100.00 INR | PASS (`<=`); 100.0004 ⇒ FAIL; 100 INR expressed as 0.001 lakh equals the same decision |
| NC-24 | difference between 100 and 1,000 INR in a WF-4/5 check | FAIL (documented deviation vs Google, which passed it) |
| NC-25 | native pivot absent / static range / values-only replacement | FAIL (V-09) |
| NC-26 | pivot `cache_records ≠ source_rows` or cache older than data write | FAIL |
| NC-27 | pivot grand total ≠ SQL total by > 100 INR | FAIL |
| NC-28 | client tab name > 31 chars, contains a forbidden character, duplicates case-insensitively, or is not the contract's `fn_report_tab_name` result | FAIL (V-02) |
| NC-29 | only one of CLIENT/AUDIT validated or published | pair refused (`FAILED_PUBLISH`/no publish) |
| NC-30 | client workbook line without a traceable audit row | V-14 FAIL |
| NC-31 | `nature_mismatch_severity` parameter unset in PRODUCTION | run refuses to start |
| NC-32 | expected error scan scope reduced (a client tab omitted from the scan list) | FAIL — the scan list is compared to the contract, not trusted |
| NC-12 | registry insert fails (constraint/lock) | run `FAILED_REGISTRY`, not published, visible error |
| NC-13 | control query times out / SQL error | `FAILED_TECHNICAL`, not "no findings" |
| NC-14 | builder returns validation report without `error_token_count` for some sheet | FAIL |
| NC-15 | formula cell cached value ≠ SQL value beyond tolerance | V-07 FAIL |
| NC-16 | input file modified after registration | `OPMIS_INPUT_CHANGED_DURING_RUN` |
| NC-17 | REVIEW reason without registry entry / registry entry without reason | FAIL (no orphans) |
| NC-18 | active POC override out of range / no `source` / no `approved_by` | parameter validation FAIL before execution |
| NC-19 | disclosed item present but nothing else wrong | REVIEW, **not** FAIL; defect + disclosure ⇒ FAIL |
| NC-20 | duplicate trigger for the same period/mode | refused |
| NC-21 | zero-row staging for a required source | BLOCKING `SHEET_MISSING`-equivalent, not "0 aggregates" |
| NC-22 | row count in staging ≠ file's row count | `OPMIS_STG_COUNT_MISMATCH` |

## 6. Acceptance matrix (requirement → evidence)
| ID | Requirement | Evidence | Gate |
|---|---|---|---|
| A-01 | Business rules BR-01…BR-64 reproduced | T1 100 % + rule register sign-off | 4 |
| A-02 | Every disclosed hard-code is a parameter with source/approver/scope and produces a REVIEW entry | T2/T5 NC-18/19 | 4 |
| A-03 | Order independence | T1 shuffle suite | 4 |
| A-04 | Decisions at full precision; rounding only at boundaries | T1 boundary fixtures (100.0004) | 4 |
| A-05 | Workbook = contract (sheets, order, formulas, formats, pivots) | T4 V-01…V-13 | 4 |
| A-06 | Independent recalculation matches SQL | V-05, V-07 + contract evaluator | 4 |
| A-07 | No error tokens in any contract sheet | V-06, NC-07/08 | 4 |
| A-08 | Run lineage complete and verifiable | T2 FK + NC-01…04 | 4 |
| A-09 | Fail-closed controls | T5 all | 4 |
| A-10 | Registry/ledger durable, append-only, failure visible | NC-12, T2 | 4 |
| A-11 | Idempotent re-run / resume | T2/T6 recovery scenarios | 4 |
| A-12 | Input immutability and sync hazards handled | T8 file scenarios (incl. placeholder, conflict copy, locked file) | 4 |
| A-13 | No secrets / personal data / row-level values in workflows, logs, evidence | T3 + log sampling | 4 |
| A-14 | n8n thinness | T3 | 4 |
| A-15 | Performance within agreed envelope (run time target OQ-O-…; baseline from Google: minutes) | T8 | 4/5 |
| A-16 | Parity report accepted by Finance incl. both tolerances | T7 | 5 |
| A-17 | Parallel run N periods without unexplained difference | T9 | 5 |
| A-18 | Security model (EXEC-only n8n, read-only builder) verified | T8 permission tests | 4 |
| A-19 | Backup/restore of SQL, REGISTERED, PUBLISHED proven | T8 | 5 |
| A-20 | Documentation set (runbook, rule register, contract versions) complete | review | 5 |
| **A-21** | **CLIENT workbook** meets the 9 acceptance criteria of file 05 §3A (8 tabs, layout/format parity within the accepted-differences register, zero errors, pivots, formula parity, N/A semantics, lineage, opens in client Excel) | T4 V-01…V-14, T7 | 4/5 |
| **A-22** | **AUDIT workbook** meets the 8 criteria of file 05 §3A (traceability, all reconciliations at INR 100, findings/disclosures, control results complete, lineage equal) | T4, T6 trace test | 4/5 |
| **A-23** | **Native pivots**: present, genuine PivotTables, cache = source, refreshed after data, totals = SQL at INR 100; client pivot definitions reproduced as per file 10 §5 (scope per OQ-W-1) | CT-5/6, V-09, NC-25…27 | 3/4 |
| **A-24** | **Tolerance**: every reconciliation at INR 100 on exact values; same policy version in all children | NC-10/11/23/24 | 4 |
| **A-25** | **Month-specific naming** correct for all 12 months incl. September (31 chars) | NC-28, CT-4 | 3/4 |
| **A-26** | **Golden set G-2** promoted from candidate to authoritative only after OQ-V-1/OQ-V-3 resolved and G-6 (second period) added | file 10 §7 | 5 |
