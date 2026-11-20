# Phase 1 — Open Questions and Required Decisions

**Date:** 2026-10-25
**Convention:** `BLOCKING` must be answered before the named phase · `NON-BLOCKING` can proceed with a documented default · `RESOLVED` closed during Phase 1 with evidence.
Nothing here is resolved by assumption. Where a default is proposed it is labelled as a proposal, not a decision.

---

## Resolved during Phase 1

### OQ-P1-R1 — Is WF-3 blocked on the Google PL/BS mapping sheet? → **RESOLVED: No**
Prior position (`WF1-WF6_RISK_REGISTER_AND_OPEN_DECISIONS.md` OD-001 / R-001) was that WF-3 could not start until Google sheet `1r-krMI02stux76cIP05MmXmvql30YIYFHcdKHO_IgYY` was exported.
**Finding:** the approved mapping is already local as `On-Prem MIS\Medreich India - BS_PL.xlsx`, and it reconciles against `Chart of Accounts.xlsx` with 299 = 299 rows, 0 duplicates, 0 missing keys, **0 value conflicts**. The sheet is unreachable and **not required**.
**Effect:** OD-001 / R-001 is closed. WF-3 is not blocked on a data dependency.

### OQ-P1-R2 — Is the documented 815-test baseline real? → **RESOLVED: Yes, after repair**
It was unreproducible when Phase 1 began (652 passed / 9 failed / 120 errors) because the reorganisation broke `ROOT`-relative resolution. After restoring the layout and extending the resolver, **815 passed / 7 skipped / 1 xfailed** reproduces by execution.

### OQ-P1-R3 — Did the real working workbook's data change? → **RESOLVED: No**
Container hash drifted (`2692acc5…` → `3541b151…`, no copy of the original surviving), but all four extracted matrices (`fbl3n`, `ke5z`, `raw_tb_input`, `reference`) are **byte-identical** to the pinned evidence. Container-only rewrite; downstream evidence remains valid. Owner authorised a narrow re-pin; original evidence directory preserved.

### OQ-P1-R4 — Were V0009/V0010 applied? → **RESOLVED: Yes**
An interim reading of truncated output suggested they were not. Re-verification against `ctl.schema_migration` shows **V0001 … V0010 all journalled**, and compression is genuinely in effect (ROW on `sap_fbl3n_line`/`sap_ke5z_line`, PAGE on `sap_export_row`, `calc.*`, `stg.raw_tb_line`).

---

## BLOCKING

### OQ-P1-01 — Reconciliation tolerance: which of three conflicting thresholds governs?
**Blocks:** WF-1 reconciliation gate acceptance; WF-4 / WF-5 acceptance claims.

Three authorities disagree:

| Source | Threshold | In INR |
|---|---|---|
| `SOP for MIS.docx` step 5 | variance in column AC **"must be resolved to zero"** | **0** |
| Design decision **D1** (owner-approved 2026-10-21) | **INR 100** | 100 |
| Google WF-4 / WF-5 code | `0.01` compared **in lakhs** | **1,000** |

The pre-existing forensic record (doc 02, C-02) already flagged the third as a unit error: the decision log repeatedly states "0.01 L = ₹100", but 0.01 lakh is ₹1,000 — **10× looser than approved**.

**Why it matters:** this single number decides PASS vs FAIL on every run. A reconciliation that passes at ₹1,000 may fail at ₹100 and must fail at 0.

**Needed:** Finance to confirm the governing threshold and whether it applies per-GL, per-plant, in aggregate, or all three.

**Proposed engineering default pending the answer (not a decision):** implement as a policy row in the existing `ref.tolerance_policy` table, defaulting to **INR 100** (the only owner-approved figure), and run the test matrix at **0 / 100 / 1,000** so the impact is measured rather than assumed. Do **not** embed a literal in any procedure.

### OQ-P1-02 — Which tabs does the MIS template carry?
**Blocks:** template construction, therefore WF-4 and WF-5.

The pivot template must be derived from the client reference workbook so the 16 pivot definitions are the client's own. But:
- `Medreich India - Trial - 2.xlsx` is a **37-tab working file**, including ~13 scratch tabs (`Sheet2`, `Sheet4`–`Sheet10`, `Sheet12`–`Sheet16`).
- Design decision **D5** specifies an **8-tab client workbook + separate audit workbook**.
- The SOP references tabs not in the 8: `Currency Impact`, `EBIT reco`, `admin oh`, `Cash flow`, `Financial Ratio `, `DP file `, `Budget USD `, `PL USD Meiji `.

**Needed:** the definitive tab list for (a) the client deliverable and (b) the audit workbook, and which of the 16 pivots belong to each.

**Note:** exact tab names carry trailing spaces in the source (`PL INR `, `BS `, `Mapping `, `TB Current month `, `Plant wise P&L`). Whatever list is approved must preserve them verbatim or every formula reference breaks.

### OQ-P1-03 — Does `Company wise plant mapping.doc` agree with SOP step 7?
**Blocks:** WF-5 plant model.

The SOP gives a **function** split (SG&A 1000/1010/1900/1910 · Manufacturing 1410/1130/1700/1170/1180 · R&D 1510 = 11 units). The earlier forensic record describes an **8-column plant** model (Unit-1 1410, Unit-3 1130, Unit-4 1700, Unit-7 1170, Unit-8 1180, R&D 1510, CO = 1000+1010+1900+1910, OTHER = 1120+1150+1460+1715+1799). The `extract_inputs.py` `UNIT_ORDER` lists **15** profit centres.

Three different groupings of the same units. The recovered plant-mapping document is the likely authority but has not yet been parsed (OLE2, 139,264 bytes).

**Needed:** confirmation that the 8-column model is the approved plant reporting structure, and that `OTHER` legitimately aggregates 1120/1150/1460/1715/1799.

---

## NON-BLOCKING

### OQ-P1-04 — Restore the recovered rule documents to their authoritative location?
`SOP for MIS.docx` and `Company wise plant mapping.doc` are tracked but absent from the working tree; both were recovered to the session scratchpad and byte-validated (`d0cf11e0` OLE2, `504b0304` OOXML).
Mandate §3.3 forbids relocating shared business files to satisfy a test, so they were **not** written back on my own initiative.
**Needed:** confirm they should be restored to `…\Medreich AI\` (their original path, per the `source_workbook.txt` provenance line) and whether that restoration may be committed.
**Default if unanswered:** continue reading them from the recovered copies; do not write to the parent repository.

### OQ-P1-05 — Run retention policy (gates the pilot cleanup)
`run.run` holds **545 runs** (2026-10-23 → 2026-10-25). Log/audit candidates total **26,230 rows ≈ 6 MB** of 205 MB used (`ctl.step_metric` 14,145 · `ctl.finding` 7,666 · `run.run_event` 3,669 · `run.run_step` 750).
Cleanup was **not** performed: "obsolete" cannot be determined without a retention window, and the benefit is under 3%. The real growth driver is `stg.*` (≈ 176 MB).
**Needed:** a retention window (e.g. keep last N runs, or keep all runs referenced by validated evidence).
**Default if unanswered:** delete nothing. Already the standing position (`SESSION_HANDOVER_2026-10-25.md` §3.2).

### OQ-P1-06 — WF-0.1/WF-0.2 v2 cutover vs WF-1 integration
WF-1 on-prem is the natural extension of WF-0.1's intake pattern, and decision **D6** states WF-0.2 produces the RAW TB that WF-1 consumes. But the v2 cutover is still an open owner decision and the mandate requires WF-0.x to stay untouched.
**Needed:** confirmation that WF-1 should consume WF-0.2's output **through the new shared contract** rather than by modifying WF-0.2.
**Default if unanswered:** build WF-1 against a contract-shaped input and document the adapter seam; change nothing in WF-0.x.

### OQ-P1-07 — Retire the stale third code copy
`C:\Medreich-MIS-Dev\Project Files\` is a full copy created by the reorganisation. It is now **stale** (the Phase 1 repairs exist only in `repo\` and the OneDrive mirror) and risks being edited by mistake.
**Needed:** permission to delete it, or an instruction to keep it as an archive.
**Default if unanswered:** leave intact, untouched, and flagged. Deleting it is destructive and was not authorised.

### OQ-P1-08 — Confirm the four POC parameter values and their units
The mandate supplies test values: `manpower_reclass_lakh` 1010 · `sales_promotion_ic` 363.36 · `intercompany_sales_usd` 7603.76 · `meiji_sales` 817. The forensic record notes Trial-4 actually ran with **Meiji 117** and **IC USD 3,829**, i.e. the defaults are not what produced the reference output.
**Needed:** for the period being reproduced, the correct values and each one's unit/currency/sign convention.
**Default if unanswered:** treat the mandate's four values as **test configuration**, expose them as parameters with provenance, render their cells **yellow** with labels, and emit a Review entry per active override.

### OQ-P1-09 — Which Trial workbook is the acceptance reference?
The mandate names `Medreich India - Trial - 2.xlsx`. Trial-3 and Trial-4 are also present and near-identical in shape (37 tabs; 29,055 / 29,052 / 29,052 formulas; 16 pivots each) but differ in pivot cache record counts — so they represent different periods or parameter sets.
**Needed:** confirmation that Trial-2 is the acceptance target, and which reporting period it represents.
**Default if unanswered:** reconcile against **Trial-2** as instructed, and report Trial-3/Trial-4 deltas separately rather than treating them as failures.

### OQ-P1-10 — In-Excel pivot refresh proof
Pivot preservation and refresh-flagging are proven at OOXML level, but no Excel recalculation was run. Pivot refresh correctness, recalculated values and totals reconciliation inside Excel are **UNVERIFIED**.
**Needed:** a supervised session on `SPIKE0-WIN11-RETAIL-16.0.20430-INTERACTIVE`.
**Default if unanswered:** continue building; mark every WF-4/WF-5 numeric claim **UNVERIFIED** until that run happens. Do not claim pivot correctness from the OOXML proof alone.

---

## Carried forward from the prior forensic record

| ID | Item | Status |
|---|---|---|
| OD-002 | Native pivot replacement | **Superseded** — template mechanism proven; no `SUMIFS` substitute needed |
| OD-003 | 4 injectable POC hardcodes | now **OQ-P1-08** |
| OD-004 | v2 cutover before WF-1 | now **OQ-P1-06** |
| OBR-1 … OBR-20 | Google open business rules | unchanged; none may be resolved by assumption |
| OBR-12 / OBR-13 | Per-plant COGS not derivable from the TB pipeline | unchanged — target must also render **N/A** |
| DX-08 | Only full-chain artifact ended FAIL (`run_id` mismatch, unexplained) | unchanged and still unexplained |
| C-02 | Tolerance unit error | escalated to **OQ-P1-01** |

---

## Summary

| Severity | Count | IDs |
|---|---:|---|
| **RESOLVED in Phase 1** | 4 | OQ-P1-R1 … R4 |
| **BLOCKING** | 3 | OQ-P1-01, OQ-P1-02, OQ-P1-03 |
| **NON-BLOCKING** | 7 | OQ-P1-04 … OQ-P1-10 |

None of the three blocking items blocks the **next** action (the SQL reference-table foundation), because:
- OQ-P1-01 is satisfied by a configurable policy row rather than embedded logic;
- OQ-P1-02 affects the template, which is built after the reference tables;
- OQ-P1-03 affects the WF-5 plant model, which is Phase 5.

They **do** block *acceptance* claims for WF-1 (tolerance), WF-4/WF-5 (template, pivots) and WF-5 (plant model).
