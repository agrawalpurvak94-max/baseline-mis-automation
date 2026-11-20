# 09 — Phased Implementation Backlog (PROVISIONAL; nothing started)

Refines doc 08's M0–M10. **Hard rule:** no item in Phases 2–9 starts before **Gate 3** (technical proof) is passed, and each slice needs its own approval (Gate 4). Items marked **[AUTH]** involve an action the project restrictions currently forbid (running tests/generators/oracles, git actions, sending requests, modifying anything) and need explicit authorisation first. Estimates are deliberately omitted until environment facts exist.

**Revision 2 (2026-10-21):** Phase 0 gains B-05b/B-05c (read-only follow-ups from the workbook forensics); Phase 1 replaces the Finance tolerance request (decided: INR 100) by recording the named approver; Phase 2 spikes now include pivot creation/cache/refresh, month-specific naming, paired publish and the Excel-native determination; Phase 6 builds **two** deliverables; Phase 7/8 add pivot work. **Gate 3 is not yet authorised** (file 08 §7).

## Phase 0 — Close analysis gaps (read-only unless [AUTH])
| ID | Item | Prerequisites | Deliverable / exit |
|---|---|---|---|
| B-01 | Resolve **H1** for WF-6 run 10110 (admin UI view of `Read Final Controls` output, or authorised read-only diagnostic) | admin access (M1_01) **[AUTH]** | root cause confirmed/refuted → F-1 text updated |
| B-02 | Function-level test↔rule register (all 858 functions → BR rows) | none | completes file 02 §A |
| B-03 | Code-node JS ↔ oracle **diff** per workflow (≈ 706 KB JS), recording any rule that exists only in JS or only in docs | none (read-only) | rule-gap register (M0-5) |
| B-04 | Oracle-vs-Trial-4 **version-skew** check (M0-7) | authorisation to run the oracles on embedded inputs **[AUTH]** | G-2 validated or re-baselined |
| B-05 | Cell-level style/format extraction from Client Trial-4 (M0-4): fonts, fills, borders, widths, heights, merges per report tab | none (read-only OOXML parse) | formatting specification feeding the CLIENT contract (counts and number-format classes already in file 10) |
| B-05b | **Decode pivot cache records of Client Trial-4** (read-only) and compare with its `Current month PL`/`BS ` source rows; resolve OQ-V-3 | none (read-only parse) | pivot-cache freshness verdict |
| B-05c | Line-by-line read-only reconciliation of Client Trial-4 `PL INR ` vs POC export `PL INR` (all lines, rupees) to localise the 0.05–0.06 lakh residual; identify non-formula cells in Client Trial-4 | none (read-only) | explanation or a precise question for Finance (OQ-V-1) |

## Phase 1 — Decisions and environment (Gate 1 inputs / Gate 3 prerequisites)
| ID | Item | Prerequisites | Exit |
|---|---|---|---|
| B-06 | ~~Send M1_02 to Finance~~ **Superseded: tolerance = INR 100 decided.** Record the named Finance approver and effective date for the `ref.tolerance_policy` row; mark M1_02 as superseded (no send needed) | owner | policy spec complete |
| B-06b | Owner/Finance answer OQ-W-1 (8 tabs), OQ-W-2 (naming scope), OQ-W-4 (traceability option), OQ-P-1, OQ-D1-1 | owner/Finance | prerequisites for Gate 3 spike specification |
| B-07 | Send M1_01 to n8n admin/Medreich IT | owner authorises **[AUTH]** | AD-1…AD-8 answers |
| B-08 | Finance answers OQ-D1-1, OQ-S-1/2/3, OQ-X-1/5, DD-3, OQ-T-3/4/5, OQ-O-1…5 | blueprint delivered | decisions recorded (decision log of the new project, not the Google log) |
| B-09 | Owner exports remaining Google assets (AD-6) | owner | read-only archive with hashes |
| B-10 | Obtain production-format SAP exports + Reference mapping format (OQ-F-2, OQ-R-1) | Finance/SAP admin | sample files in restricted fixture store |
| B-11 | Git commit/tag of the baseline workspace | owner authorises **[AUTH]** | immutable reference of oracles/tests/configs |
| B-12 | Fix numeric parity rule (OQ-T-5) | B-04 | file 02 §B finalised |

## Phase 2 — Spikes and foundations (after Gate 2 for design; Gate 3 requires these)
| ID | Item | Prerequisites | Exit |
|---|---|---|---|
| B-13 | Compatibility spikes **CT-1…CT-12** (file 05 §8) on the real builder host, synthetic data only: incl. native-pivot creation (CT-5), cache maintenance/refresh (CT-6), month-specific names (CT-4), paired publish (CT-8), Excel-native determination (CT-11) | B-07 (host, Excel, storage), B-05, B-06b, **Gate 3 authorisation** | engine decision recorded with evidence; Excel-native route required or not, with proof |
| B-14 | n8n thin-pattern spike (call SQL procedure, gate on `proceed`, call builder HTTP, error workflow) | B-07 | working pattern on the target n8n version |
| B-15 | Storage spike under the sync client (CT-7: stability check, placeholder detection, atomic publish, conflict copies) | B-07 | file-handling rules confirmed |
| B-16 | Repository structure for new work: `sql/ workflows/ workbook-builder/ tests/ config/ docs/` (inside `On-Prem MIS/`), contract/templating conventions, no Inventory content | Gate 2 | skeleton committed (if authorised) |
| B-17 | SQL migration framework + `run`, `ctl`, `ref` schemas + state machine + findings + control-dataset tables | Gate 3, B-06 | T2 green; migrations applied by DBA |
| B-18 | Oracle-equivalence harness (fixture → oracle JSON vs SQL result diff) | B-17 | harness runs on a trivial case; shuffle option |

**→ Gate 3 review.**

## Phase 3 — WF-0 slice (M4)
| ID | Item | Prerequisites | Exit |
|---|---|---|---|
| B-19 | `ref` loaders: 15 profit centres, KE5Z GL list, tolerance policy, round policy | B-17 | T0 |
| B-20 | File loader + `stg` for FBL3N/KE5Z | B-10, B-15 | NC-21/22 green |
| B-21 | `usp_wf01_*` | B-18, B-20 | T1 vs `run_wf0_1` incl. G-1 (542 aggregates), 7401000 cases |
| B-22 | `usp_wf02_*` | B-21 | T1 vs `run_wf0_2` (tolerance boundaries, accept/reject, blank vs 0) |
| B-23 | OPMIS-WF-0.1/0.2 (thin) | B-14, B-21/22 | T3 |
| B-24 | **Slice approval (Gate 4)** | B-19…23 | owner sign-off |

## Phase 4 — WF-1 / WF-2 (M5)
B-25 `usp_wf1_validate_inputs`, input registration/immutability · B-26 `usp_wf2_*` (universe, TBCM, recon, review) · B-27 decision AA:AC applied (OQ-T-3) · B-28 OPMIS-WF-1/2 · B-29 **Gate-4 slice approval**. Prerequisites: Phase 3 approved; B-08; B-02/B-03 complete for these workflows. Exit: T1 vs `validate.py`/`wf2_logic`; hash-before/after.

## Phase 5 — WF-3 (M6)
B-30 `ref` loaders for COA (299, byte-equal), Reference PL/BS, approved exclusions, FX policy · B-31 `usp_wf3_*` · B-32 OPMIS-WF-3 and OPMIS-WF-R (reference load/approval) · B-33 measure divergence count (OQ-T-4) · B-34 **Gate-4 slice approval**. Exit: T1 vs `wf3_*` (385 included / 1 excluded / unmapped 0); FX `USD = INR / rate` at 2 dp.

## Phase 6 — Builder core (can overlap Phase 4–5 for sheet groups, after B-13)
B-35 **AUDIT** contract v1 + template v1 for input/control sheets (`RAW TB`, `Budget 26-27`, `Config`, `Control`, `COA`, `TB Current month`, `TB Review`, `WF-3 *`, …) and **CLIENT** contract v1 skeleton (tab set per OQ-W-1, naming per OQ-W-2) · B-36 builder service (`build/refresh_pivots/validate/finalise/publish/status`), V-01…V-14, contract evaluator · B-37 atomic **pair** publish + manifests + trace test · B-38 **Gate-4 slice approval** (T4 on these sheets).

## Phase 7 — WF-4 (M7)
B-39 `ref` definitions (PL INR lines/fold rules, crosswalk, POC parameters, section_by_main) · B-40 `usp_wf4_*` · B-41 contract/template for `Current Month PL`, `PL INR`, `Mapping Pivot` — **native pivots reproducing the confirmed client pivot definitions** (file 10 §5) with computed cache ranges and the pivot manifest · B-42 OPMIS-WF-4 · B-43 **Gate-4 slice approval**. Prerequisites: B-06 (tolerance), Phase 5, B-36. Exit: T1 vs `wf4_logic` (≤ 1e-9), 4-level budget recon residual 0, identities, pivot totals.

## Phase 8 — WF-5 (M8)
B-44 plant definitions/layout (D-066 two structures) · B-45 `usp_wf5_*` · B-46 contract/template for plant sheets (names per OQ-W-2; native plant pivots per OQ-W-1, incl. page-field variants) · B-47 OPMIS-WF-5 · B-48 **Gate-4 slice approval**. Prerequisites: Phase 7 approved; B-08 (plant sign-offs).

## Phase 9 — WF-6 orchestration and controls (M10 part)
B-49 `usp_run_collect_controls`, `usp_run_decide`, ledger/registry with F-1…F-9 eliminated · B-50 OPMIS-WF-6 (gates, two-phase ledger DD-6) · B-51 OPMIS-WF-99 (error/notify) · B-52 negative-control suite NC-01…NC-22 · B-53 end-to-end T6 on G-1/G-2 · B-54 **Gate-4 final approval**. Prerequisites: all slices approved; notification channel (OQ-O-3).

## Phase 10 — Parallel validation (Gate 5)
B-55 parity tool (L1–L6) proven on G-5 (detects) and Google-vs-Google (identical) · B-56 run ≥ 5 periods old vs new with both tolerances reported · B-57 non-functional tests (performance, security, recovery, backup/restore) · B-58 Finance sign-off pack (open business rules shown as disclosed; explained-difference register) · B-59 cut-over decision (separate, not part of this blueprint).

## Dependency summary
`B-06/07/08 → Gate 1/3`; `B-13/14/15 → Gate 3`; `Phase 2 foundation → every slice`; `builder core (Phase 6) → WF-4/5 sheets`; `all slices → Phase 9`; `Phase 9 → Phase 10`.
**Out of scope for this blueprint:** Google workflow changes; SAP automation (OData); Sales Register integration; CFO manpower-allocation module; any Inventory component.
