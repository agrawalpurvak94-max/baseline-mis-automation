# Phase 1 — Readiness Report and Exit-Gate Assessment

**Date:** 2026-10-25
**Companion documents:** `phase-1-file-inventory.md` (what exists) · `phase-1-validation-evidence.md` (what was executed) · `source-to-target-mapping.md` (what gets built) · `open-questions.md` (what is unresolved)

---

## 1. Executive summary

Phase 1 is **substantially complete**. Four things materially changed during it:

1. **The project's stated baseline was wrong and is now right.** The documented *815 passed* was unreproducible — the actual state was *652 passed / 9 failed / 120 errors*, caused by the 2026-10-25 reorganisation breaking `ROOT`-relative path resolution. After restoring the proven layout and repairing the resolver, the suite reproduces **815 passed, 7 skipped, 1 xfailed** by execution.

2. **The single pre-identified blocker dissolved.** OD-001 / R-001 held that WF-3 was blocked on exporting an unreachable Google mapping sheet. That sheet is **not required**: `Medreich India - BS_PL.xlsx` is local, and it reconciles against `Chart of Accounts.xlsx` with **299 = 299 rows and zero conflicts**.

3. **The hardest technical gate is proven, with its cost measured.** Genuine refreshable Excel pivots are achievable via the **template mechanism** — 16 pivotTables and 5 pivotCaches survive an openpyxl round-trip with formula fidelity 100% and formatting 100%. Excel COM is ruled out (not installed *and* unsupported in containers).

4. **Two mandatory rule documents were missing and were recovered.** `SOP for MIS.docx` and `Company wise plant mapping.doc` were absent from the working tree; both were restored from commit `70be3a5` and byte-validated. The SOP turns out to be the authority that mandates **four** pivot tables.

**What is not yet true:** no WF-1…WF-6 code, SQL object, workflow or test exists yet; no Excel recalculation has been run; no real SAP export is staged. Those are Phase 2+ and are not claimed.

---

## 2. Exit-gate scorecard

Gate criteria are from the mandate §6 "Phase 1 exit gate".

| # | Criterion | Status | Basis |
|---|---|---|---|
| 1 | Required source files verified **or** explicitly blocked | **PASS** | 8 VERIFIED, 4 PRESENT, 2 RECOVERED, 1 immaterial-missing — inventory §8 |
| 2 | MIS database, migrations, schemas, permissions verified | **PASS** | `MedreichMIS_Dev` / `mis_dev_app`; V0001–V0010 journalled; compression confirmed — evidence E-5.3 |
| 3 | File Service + Workbook Builder interfaces/health verified | **PARTIAL** | both containers up, HTTPS-only, auth enforced (401/404). Key-authenticated functional probe **NOT RUN** |
| 4 | Dedicated MIS n8n credential verified without modifying shared config | **NOT RUN** | n8n container up; credential not inspected. Deferred to Phase 2 — nothing was modified |
| 5 | Shared run contract established | **DESIGNED, NOT BUILT** | contract specified in `source-to-target-mapping.md` §2; no SQL object created yet |
| 6 | Mapping loader for `mis.pl_bs_mapping` implemented and validated | **DATA VALIDATED, LOADER NOT BUILT** | reconciliation PASS (E-3); `mis.pl_bs_mapping` does not exist yet |
| 7 | **Genuine PivotTable capability proven** | **PASS (mechanism)** | 5/5 checks pass — E-4.2. In-Excel refresh correctness **UNVERIFIED** — E-4.5 |
| 8 | Representative labelled fixtures + reconciliation/smoke harness | **PARTIAL** | existing Spike 0 + `raw_tb_offline` harness verified working; no WF-1…WF-6 fixtures yet |
| 9 | Relevant tests run; actual baseline and timings reported | **PASS** | 815/7/1 in 21.47 s — E-1.6 |
| 10 | Approved obsolete pilot log/audit rows cleaned | **NOT PERFORMED — blocker documented** | ≈6 MB of 205 MB; "obsolete" undeterminable without a retention policy — E-6 |
| 11 | Phase 1 completion report with evidence and unresolved blockers | **PASS** | this document set |

**Gate verdict: CONDITIONAL PASS.** Nothing discovered blocks Phase 2. Criteria 5 and 6 are build work that Phase 2 performs first; criteria 3, 4, 8 are deferred probes that require no decision; criterion 10 is correctly withheld pending an owner decision.

---

## 3. The pivot decision — recommended architecture

This is the most consequential Phase 1 outcome, so it is stated explicitly.

**Ruled out:**
- *openpyxl authoring a pivot* — no builder API exists; `openpyxl.pivot.*` only round-trips definitions that are already present.
- *xlsxwriter* — no pivot support at all.
- *Excel COM in the builder* — `win32com` is not installed, and `config/validated_excel_environment.json` marks `linux_or_container` as **UNSUPPORTED** ("desktop Excel is not available there"). The builder is a container. This is not a packaging problem that can be fixed by installing a module.
- *`SUMIFS` imitation* — forbidden by mandate §6 and by design decision **D3**, and independently contradicted by SOP steps 8 and 12b which require real pivots.

**Recommended:**

```
 MIS template .xlsx  (ships WITH pivotTable + pivotCache parts pre-built)
         │
         │  Workbook Builder (container, openpyxl 3.1.5)
         │    1. write ONLY source-data sheets  (TB Current month, Current month PL, BS)
         │    2. set refreshOnLoad="1" on every pivotCacheDefinition
         │    3. publish via File Service
         ▼
 generated .xlsx  — formulas intact, pivots intact, cached values absent
         │
         │  recalculation step on SPIKE0-WIN11-RETAIL-16.0.20430-INTERACTIVE
         │    (the only validated Excel host; same pattern as check_excel_recalc.py)
         ▼
 reconcilable workbook — values computed, pivot caches rebuilt
```

Why this is sound: the pivot *definitions* are the stable, business-approved part (row/column/value fields, aggregation, filters) and belong in a version-controlled template. Only the *data* changes per run. `refreshOnLoad` makes Excel rebuild each cache from the freshly written source range on open, so totals follow the data without the builder needing Excel.

**Measured cost, carried openly:** the builder discards cached values, `calcChain.xml`, `sharedStrings.xml` and 46 `printerSettings` parts. Formulas and formatting are unaffected (100% / 100%). The consequence is that **a generated workbook is not reconcilable until Excel has recalculated it** — so the recalculation step is a required part of the pipeline, not an optional check.

**Template provenance to settle (OQ-P1-02):** the template should be derived from the client reference workbook so the 16 pivot definitions are the client's own, but the reference is a 37-tab working file while decision **D5** specifies an **8-tab client deliverable + separate audit workbook**. Which tabs the template carries is an owner decision, not an engineering one.

---

## 4. What Phase 1 changed in the repository

| Change | Rationale | Reversible |
|---|---|---|
| Code restored to `C:\Medreich-MIS-Dev\repo\` | only layout where the suite passes; `MisSqlClient` already defaults to `repo\secrets\` | yes — copy, nothing deleted |
| Evidence merged up to `C:\Medreich-MIS-Dev\test-output\` | makes all 18 provenance pins resolve | yes — additive only (`/XC /XN /XO`) |
| `tests/parent_layout.py` — added `raw_tb_root()` / `RAW_TB_ROOT` | repair path resolution broken by relocation, without moving business files | yes |
| `tests/conftest.py` — exposed `RAW_TB` | consume the resolver | yes |
| `tests/test_raw_tb_offline_real_data.py` — `WORKBOOK` via `RAW_TB` | consume the resolver | yes |
| New evidence dir `…\raw_tb_offline\20261025T164233\` | owner-authorised container-hash re-pin; original preserved | yes |
| `tests/fixtures/raw_tb_offline_evidence.json` — repointed | point at the re-pinned directory | yes |
| `docs/migration/phase-1-*.md`, `source-to-target-mapping.md`, `open-questions.md` | Phase 1 deliverables | n/a |

**Not changed:** any WF-0.1/WF-0.2 workflow JSON, SQL migration, SQL procedure, builder code, File Service code, Docker image, container, network, n8n configuration, shared credential, or any Inventory artefact. No commit, no push.

---

## 5. Timings actually measured

| Activity | Elapsed |
|---|---|
| Full pytest suite (815 tests) | **21.47 s** |
| Suite before repair (652 passed + 120 errors) | 13.16 s |
| Code restore robocopy (2.08 MB) | < 1 s |
| Evidence merge robocopy (249.42 MB) | ≈ 5 s |
| Pivot round-trip proof (7 MB, 37 sheets, 29 k formulas) | ≈ 40 s |
| Full DB probe (25 tables, 32 procs, 23 FKs) | ≈ 3 s |

The mandate's "<1 hour per workflow" target is therefore plausible on this hardware: the dominant cost is the 7 MB workbook round-trip (~40 s), not SQL or test execution.

---

## 6. Risks carried into Phase 2

| ID | Risk | Severity | Mitigation |
|---|---|---|---|
| R-P1-1 | **Reconciliation tolerance is specified three different ways** — SOP step 5 says variance **= 0**; decision D1 says **INR 100**; Google WF-4/WF-5 compare `0.01` in lakhs (**= INR 1,000**) | **High** — silently flips PASS/FAIL | **OQ-P1-01**; implement as a configurable policy row (`ref.tolerance_policy` already exists) and test at all three thresholds. Do not hard-code. |
| R-P1-2 | In-Excel pivot refresh and totals never verified | **High** | schedule a supervised run on the validated host before any WF-4/WF-5 acceptance claim |
| R-P1-3 | Template tab scope unsettled (37-tab reference vs 8-tab deliverable) | Medium-High | **OQ-P1-02** before building the template |
| R-P1-4 | No real SAP export staged in `C:\Medreich-MIS-Dev\Input\` | Medium | fixture-based development proceeds; business validation gated |
| R-P1-5 | `Company wise plant mapping.doc` recovered but not yet parsed (OLE2) | Medium | parse before WF-5; plant model cross-checks against SOP step 7 |
| R-P1-6 | Stale third code copy at `…\Project Files\` may be edited by mistake | Medium | **OQ-P1-07** — owner to retire it |
| R-P1-7 | Source strings contain typos that must be preserved (`Sales Promotlon`, `lnterest`, `Manfacturing `) | Medium | encode as exact literals in reference tables; add a test asserting the literals |
| R-P1-8 | 545 runs accumulating with no retention policy | Low-Medium | **OQ-P1-05** |

---

## 7. Answers to the mandate's §12 reporting questions

1. **Files found and verified** — COA (299 rows), BS_PL (PL 299 / BS 553), Trial-2/3/4 (37 tabs, 16 pivots), RAW TB source workbook, the 8 Google oracles, the 6 Google workflow exports, the 6 live M0 n8n captures with execution payloads, 5 config files, the validated-Excel config.
2. **Missing/invalid and where expected** — `SOP for MIS.docx` and `Company wise plant mapping.doc` were absent from the repo root (**recovered** from `70be3a5`); `MIS & Inventory Emails.pdf` absent and immaterial; no SAP export in `C:\Medreich-MIS-Dev\Input\`; `win32com` not installed.
3. **Shared services and contracts tested** — SQL Server reached as `mis_dev_app` on `MedreichMIS_Dev` (SELECT-only); builder and file service confirmed up, HTTPS-only, auth-enforced; run contract **designed** but not built.
4. **Mapping and PivotTable evidence** — mapping reconciliation 299=299, 0 duplicates, 0 missing keys, **0 conflicts**; pivot template mechanism **5/5 checks PASS** with formula fidelity 100% and formatting 100%.
5. **Cleanup performed** — **none.** Exact candidates and counts: `ctl.step_metric` 14,145 · `ctl.finding` 7,666 · `run.run_event` 3,669 · `run.run_step` 750 = **26,230 rows ≈ 6 MB of 205 MB used**. Not deleted: "obsolete" cannot be proven without an approved retention window, and the benefit is under 3%.
6. **Test results and elapsed time** — **815 passed, 7 skipped, 1 xfailed in 21.47 s**, from `C:\Medreich-MIS-Dev\repo`.
7. **Exit-gate status** — **CONDITIONAL PASS** (scorecard §2).
8. **Next concrete implementation action** — see §8.

---

## 8. Next concrete action

**Build the Phase 2 SQL foundation**, in this order:

1. `V0011__mis_reference_tables.sql` — `mis.coa` (299 rows), `mis.pl_bs_mapping` (PL 299 + BS 553), `mis.section_map` (7 main groupings), `mis.function_units` (SG&A 1000/1010/1900/1910; Mfg 1410/1130/1700/1170/1180; R&D 1510 — SOP step 7), `mis.approved_gl_exclusions`.
2. `R__09_mis_mapping_loader.sql` — idempotent, hash-journalled loader + row-count assertions (299 / 299 / 553 / 7 / 15).
3. A test asserting the exact source literals, typos included.
4. Only then WF-1.

Preconditions: none outstanding. **OQ-P1-01 (tolerance)** must be answered before any WF-4/WF-5 *acceptance* claim, but does not block steps 1–4 because the threshold is a configurable policy row rather than embedded logic.
