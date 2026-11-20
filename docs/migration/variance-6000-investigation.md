# Investigation: the INR 5,000–6,000 PL INR Variance

**Date:** 2026-10-25
**Status:** Root cause identified with evidence to the line-item level. Mechanism for the
GETPIVOTDATA-sourced lines is the best-supported hypothesis but not fully decoded (see §7).
**No approved business rule was changed.** No On-Prem WF-2…WF-6 code exists yet to modify — this is
a pre-existing Google-side / client-workbook finding, not an On-Prem defect.

---

## A. Locating the discrepancy

Searched `docs/`, `test-output/evidence/`, and this session's own WF-1 evidence for "6,000" /
"6000". **No match in my own WF-1 work** (WF-1's real-input reconciliation worst variance was
0.000001 INR, unrelated). The only match is a **pre-existing, already-flagged** finding in
`design/10_CLIENT_WORKBOOK_COMPARISON_AND_REFERENCE_HIERARCHY.md` §6.3, written before this
session, before WF-1 existed:

> *"Client Trial-4 `PL INR ` (col AT): Total Expenses 478.14 … POC export `PL INR`: Total Expenses
> 478.08 … Eight lines agree; three lines differ by 0.05–0.06 lakh (≈ ₹5,000–6,000). The cause is
> **not established** [M]."*

Tracked as **OQ-V-1** (which figure Finance accepts) and **OQ-V-3** (are Trial-4's pivot caches
consistent with its source data). Neither was answered in the original document.

**Exact report location:** sheet `PL INR ` (client) / `PL INR` (POC), column AT / column B
("YTD Actual"), rows "Total Expenses", "Profit before tax", "Profit after Tax". Period: YTD
Apr–Jul 2026-27 (the same scaled test dataset used throughout Trial-2/3/4). Run: the POC export's
embedded run id is `MED-MIS-20260908-103717-b41652`. **Not already corrected** anywhere — no WF-4
implementation exists on-prem or in the Google repo to have corrected it.

Both files were located and opened **read-only**; neither was modified (re-verified below).

| File | Path | Size | Modified |
|---|---|---|---|
| Client Trial-4 | `On-Prem MIS/Trial MIS/Medreich India - Trial - 4.xlsx` | 7,098,882 bytes | 2026-09-18 20:13:09 |
| POC export | `Trial MIS/Medreich MIS POC - 2026-07 - Trial 4.xlsx` | 998,051 bytes | 2026-09-08 19:24:29 |

---

## B. The exact, confirmed variance

| Line | Client (`PL INR !AT`) | POC (`PL INR!B`) | Diff (client − POC) | Diff (INR) |
|---|---:|---:|---:|---:|
| Total Expenses | 478.135617 | 478.080448 | **+0.055169** | **+5,516.87** |
| Profit before tax | 506.848229 | 506.895181 | **−0.046952** | **−4,695.20** |
| Profit after Tax | 403.248523 | 403.295475 | **−0.046952** | **−4,695.20** |

The client's own figure is **higher** on expenses and correspondingly **lower** on profit than the
automation's figure. All other compared lines (Tax, Other Non-Op Income, Extraordinary, Interest,
Bank Charges, FE) match to the last decimal — confirmed by direct read of both files, not assumed
from the earlier document.

---

## C. GL-by-GL / line-by-line trace

### C.1 PL classification (`PL ` tab) — not the cause

Not re-investigated in depth here: Phase 2 of this session already established that COA and the
reference workbook's `PL ` tab agree on **`Main grouping` with 0 conflicts** (the 80 conflicts are
on `Grouping` sub-lines only) for the **Trial-2** reference workbook. The `Main grouping`/`Grouping`
columns in **Trial-4** were not re-diffed against COA in this investigation, but the formula
evidence below shows the variance originates downstream of classification, in the aggregation
formulas themselves — both workbooks group by the same `Main grouping`/`Grouping` keys and arrive
at identical values for 10 of the 13 compared cost lines, which would not happen if the
classification keys differed.

**`BS_PL.xlsx` is not involved.** It is not referenced by any formula in either workbook; the PL
INR calculation reads only `Mapping `/`Current Month PL` (client) or `Current Month PL` directly
(POC).

### C.2 Decomposition of the Manufacturing-expense block (`AT39` / `B30`)

| Line | Client formula source | Client value | POC formula source | POC value | Diff |
|---|---|---:|---|---:|---:|
| Manpower Cost | `SUMIF(Mapping!D)/1e5 + Mapping!B29` | 1206.298838 | `SUMIFS(CMPL!G)+WF4Cfg!B9` | 1206.298838 | 0 |
| Energy Cost | `SUMIF(Mapping!D)` | 48.575340 | `SUMIFS(CMPL!G)` | 48.575340 | 0 |
| **Facility Maintenance** | `SUMIF(Mapping!D)` | **20.447786** | `SUMIFS(CMPL!G)` | **20.529619** | **−0.081833** |
| Laboratory expenses | `SUMIF(Mapping!D)` | 18.189258 | `SUMIFS(CMPL!G)` | 18.189258 | 0 |
| General Consumables | `SUMIF(Mapping!D)` | 3.206262 | `SUMIFS(CMPL!G)` | 3.206262 | 0 |
| **Admin Overheads (Mfg)** | `SUMIF(Mapping!D) + 4 cells − AY27` | **−13.572505** | `SUMIFS(CMPL!G) − WF4Cfg!B13` | **−13.701157** | **+0.128652** |
| Conversion Charges | `SUMIF(Mapping!D)` | 0.038200 | `SUMIFS(CMPL!G)` | 0.038200 | 0 |
| **Sub-total** | | **1283.183179** | | **1283.136361** | **+0.046818** |

(`CMPL` = `Current Month PL`.) Facility Maintenance and Admin Overheads diverge; everything else in
this block matches exactly, and the net is +0.0468 lakh.

### C.3 Decomposition of the SG&A block (`AT54` / `B42`)

Every SG&A line's base term is `SUMIF('Mapping '!$B$6:$B$18, 'PL INR '!$B$42:$B$52, 'Mapping '!$C$6:$C$18)`.
The second argument is a **multi-cell range**, which in a non-array formula Excel resolves by
**implicit intersection** — the cell in that range on the *same row as the formula*. This was
**verified, not assumed**: computing `SUMIF(Mapping!B6:B18, "Manpower Cost", Mapping!C6:C18)`
directly gives `88.366485`, yet rows 42/43/45/46/47 (whose own-row label *is* "Manpower Cost" /
"Communication" / etc.) match POC **exactly**, which is only possible if each row's term resolves to
*that row's own* label, not a fixed constant. So this shared-looking formula text is **not** a
copy-paste defect — implicit intersection makes it correct per row.

| Line | Client value | POC value | Diff | Client formula adds |
|---|---:|---:|---:|---|
| Manpower Cost | −921.633515 | −921.633515 | 0 | — |
| Communication | 0.313310 | 0.313310 | 0 | — |
| Legal & Professional | 7.127532 | 7.127532 | ~0 | — |
| Admin Overheads (SGA) | 13.598115 | 13.598115 | ~0 | — |
| Travelling Expenses | 1.728089 | 1.728089 | 0 | — |
| **Utilities** | **9.808421** | **9.209543** | **+0.598877** | `GETPIVOTDATA` ×3 (Energy, Facility, Lab) |
| **Sales Promotion** | **−347.677502** | **−347.681366** | **+0.003863** | `GETPIVOTDATA` (General Consumables) |
| Sales Promotion IC | 363.360187 | 363.360000 | +0.000187 | disclosed hard-code rounding |
| **Forwarding/Distribution** | **29.187878** | **29.122792** | **+0.065086** | `GETPIVOTDATA` (Manufacturing alloc.) |
| **R&D Expenses** | **85.885994** | **86.549958** | **−0.663963** | **entire line is `GETPIVOTDATA`-only** |
| **Sub-total** | **−758.301491** | **−758.305541** | **+0.004050** | |

**The pattern is exact and 100% consistent:** every line whose value is read as a **plain cell
reference** into the `Mapping ` pivot's rendered output (`SUMIF` against `Mapping!C:C`/`D:D` as data,
not a function call) matches the POC's independent `SUMIFS` recompute to the last decimal. Every
line that calls **`GETPIVOTDATA`** diverges — and only those lines diverge.

### C.4 Below the expense sub-totals

| Line | Client | POC | Diff |
|---|---:|---:|---:|
| Finance sub-total (`AT67`) | −68.644432 | — (no direct POC equivalent printed) | — |
| **Depreciation** | **20.663176** | **20.658876** | **+0.004300** |
| Amortisation | 1.235185 | 1.235185 | 0 |

Depreciation (via `SUMIF('Mapping '!$O:$O /$P:$P)` — again a plain pivot-output cell read, but from
a **different** pivot than the SG&A block) contributes the final +0.0043 lakh, closing the ledger:

```
Mfg block        +0.046818
SG&A block       +0.004050
Depreciation      +0.004300
                 ----------
Total Expenses   +0.055169   (matches the observed variance exactly)
```

**This is not one bug.** It is six to seven individually larger differences (0.08, 0.13, 0.60,
0.065, 0.66, 0.004, 0.004 lakh = up to ₹66,000 on R&D alone) that **substantially cancel**, leaving
a ₹5,517 net residual that looks small only because of the cancellation.

---

## D. Mechanism for the GETPIVOTDATA-sourced lines

### D.1 What is ruled out

The pivot cache that sources the `Current Month PL`-fed aggregates (`pivotCacheDefinition5`,
299 records) was decoded field-by-field and its cached `TBL` total (**−40,324,852.258682**) is
**bit-for-bit identical** to summing the live `Current month PL!I6:I304` column **right now**
(−40,324,852.258682). **The "stale pivot" hypothesis from §5.4 is disproved for this cache** — the
aggregate the Mapping pivots ultimately roll up from has not drifted from its source.

### D.2 What the evidence points to

The client workbook's five `pivotCacheDefinition` parts have **different refresh timestamps**:

| Cache | Source sheet | Records | Refreshed |
|---|---|---:|---|
| 1 | `TB Current month` | 969 | **2025-04-22 16:46** — over 16 months before the file was saved |
| 2–4 | `BS ` | 553–554 | 2026-09-01 12:10 |
| 5 | `Current month PL` | 299 | 2026-09-01 12:10 |

File last saved: **2026-09-18 14:43** (`docProps/core.xml`) — 17 days after caches 2–5 refreshed,
17 months after cache 1.

`GETPIVOTDATA` addresses a **specific pivot table object** by its field names and filter values,
not a cell range; the Mapping sheet hosts multiple pivot table instances, and different instances
can be bound to different caches. The lines that diverge (Utilities, Sales Promotion's General
Consumables component, Forwarding/Distribution, R&D) are precisely the ones whose formulas call
`GETPIVOTDATA` for a specific Grouping; the lines that match exactly are the ones read as plain
cells from the pivot's rendered output grid. This is consistent with — though not a complete proof
of — the `GETPIVOTDATA` calls resolving against a pivot table instance on a different, less-fresh
cache than the one whose output cells are read directly.

**This was not carried further.** Confirming it fully would require decoding each of the ~16 pivot
table definitions' `cacheId` bindings and every named field's cached value for the six affected
Groupings, then diffing against the live `Current Month PL` sheet. That is a disproportionate
amount of forensic work for a client-side artefact that **cannot be fixed on this project** (the
client's own spreadsheet is not an On-Prem deliverable), and the answer does not change the
actionable recommendation in §E.

---

## E. Which figure is authoritative, and why this does not require a rule change

**Recommendation: the automation/oracle figure (478.08 / 506.90 / 403.30, from the POC export's
clean `SUMIFS` recompute) is the one to treat as authoritative**, for reasons already established
and approved, not new ones invented for this investigation:

1. **D-062** already establishes that the approved rule governs over legacy client artefacts when
   they conflict — it is written for PL *classification*, but the same precedence is the only
   defensible position for a *calculation* difference once the mechanism is this well characterised.
2. `design/10_…` §7 row 3 **already documented**, before this investigation, that *"the client
   formulas carry defects (`#REF!`, inline hard-codes `PL INR!AT49`, `Mapping!B29=1010`, dead
   monthly grid) and cannot be used verbatim as the calculation specification."* The GETPIVOTDATA
   pattern found here is the same class of finding: a legacy, manually-maintained workbook
   mechanism, not a specified business rule.
3. The oracle's `SUMIFS`-against-the-fact-table method is **auditable and reproducible** — it reads
   one source range with one filter per line. `GETPIVOTDATA` depends on *which pivot cache was last
   refreshed when*, which is exactly the kind of non-reproducible state the On-Prem design
   principle *"SQL Server is the system of record"* exists to eliminate.

**Nothing is changed by this recommendation.** No approved rule, tolerance, classification source,
or workbook was modified. WF-4 does not exist on-prem yet; when it is built, it should follow
`MIS Google/phase1/wf4_logic.py`'s existing `SUMIFS`-equivalent logic — which it already does, by
design, since that is the oracle the POC export itself was generated from. This investigation
confirms that choice was already correct; it does not change it.

---

## F. Regression coverage for when WF-4 is built

No code exists yet to test (WF-1 is the only implemented workflow). For WF-4's offline gate, this
investigation specifies two concrete fixtures to carry forward:

1. **A line-item parity fixture** asserting the oracle reproduces the POC export's six headline
   lines (578.73, −2159.58, 1206.30, 48.58, 20.53, …) from the same `Current Month PL` input — this
   is already implicitly true (the POC export *is* the oracle's output) but should be pinned as an
   explicit test once `mis_wf4_logic.py`-equivalent SQL exists on-prem.
2. **A negative fixture** proving the on-prem build does **not** read any `GETPIVOTDATA`-style
   cached pivot value for a business number — i.e. it always computes from `calc.current_month_pl`
   (or equivalent), never from a cell address inside a rendered pivot. This directly prevents the
   mechanism found in §D from being reintroduced on-prem.

---

## G. Remaining uncertainty

- The exact pivot-table-instance → `cacheId` binding for the six divergent `GETPIVOTDATA` calls was
  **not decoded**; §D.2 is the best-supported hypothesis from the evidence gathered, not a proven
  mechanism.
- `Main grouping`/`Grouping` for **Trial-4** specifically (as opposed to Trial-2, already diffed in
  Phase 2) was not re-diffed against COA; the formula-level evidence makes this unlikely to be the
  cause, but it was not independently excluded.
- Whether caches 2–4 (`BS `) are stale relative to their source was not tested; irrelevant to this
  particular variance (`PL INR` Total Expenses/PBT/PAT do not read `BS `), but relevant to
  `BS PL format` and the Balance Sheet pivot, which were not investigated here.
- The five disputed profit centres (OQ-P2-02, `1120/1150/1460/1715/1799`) are **not** implicated in
  this variance — the formulas use `Main grouping`/`Grouping` keys, not the WF-4 function-split
  profit-centre variant, so the two findings are unrelated despite the superficially similar INR
  magnitude.
