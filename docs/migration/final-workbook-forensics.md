# Final Workbook Forensics — Stage 1 (Trial 2/3/4 inspection, authority decisions, proposed design)

**Date:** 2026-11-02
**Scope:** Stage 1 ONLY of the "MEDREICH ON-PREM MIS — FINAL WORKBOOK COMPLETION" task
(WF-6A/B/C + final integration). Per that task's own §4.4/§14 instruction, this document stops
after forensics and a proposed design — **no WF-6A implementation, no builder/SQL/n8n change, no
live execution** happened in producing it.

**Reading order observed before writing anything here:** `CLAUDE.md` (root + `On-Prem MIS`),
`docs/migration/SESSION_HANDOVER_2026-11-02_2009_IST.md`, `phase-8-wf6-offline.md` (all, esp.
§12/§14), `mis-workbook-builder-inventory.md`, `wf6-dormant-profit-centre-audit-requirement.md`,
`phase-3-wf1-offline.md` through `phase-7-wf5-offline.md` (the WF-2/WF-3 pair read from the
authoritative repo — see §0.1), `open-questions.md`, `source-to-target-mapping.md`,
`phase-1-file-inventory.md`, `docs/decision-log.md`, and, as read-only reference per `CLAUDE.md`
§3's own precedence rule, the Google-side `docs/workbook/01-visible-sheet-inventory.md`,
`02-formula-audit.md`, `03-hardcode-audit.md`, and `docs/business-rules/wf-5-plant-wise-obr.md`.
The actual builder source (`mis_wf4_workbook.py`, `mis_wf5_workbook.py`, `mis_wf2_tbcm.py`,
`mis_wf3_mapping.py`) was read directly, not just its documentation, specifically to verify exact
worksheet names byte-for-byte — this caught real discrepancies the documentation alone does not
show (§3).

---

## 0. Corrections to the task's own framing, found before any workbook was opened

### 0.1 `phase-4-wf2-offline.md` / `phase-5-wf3-offline.md` are not missing — they are not mirrored

Both are cited repeatedly by `On-Prem MIS/CLAUDE.md` but do **not** exist under the OneDrive
mirror's `docs/migration/` (only `phase-3`, `phase-6`, `phase-7`, `phase-8` are mirrored there).
Both exist, complete, at the authoritative repo:
`C:\Medreich-Replica\Medreich-MIS-Dev\repo\docs\migration\phase-4-wf2-offline.md` /
`phase-5-wf3-offline.md`. This is a **mirror gap**, not a lost deliverable — read from the
authoritative location; not corrected here (copying docs between the two locations is a
documentation-sync action, not a Stage 1 forensics action, and is flagged for the owner/next
session rather than done unilaterally).

### 0.2 Trial 2's file modification time is the newest of the three, and is not informative on its own

| Workbook | Path | Size (bytes) | File mtime |
|---|---|---:|---|
| Trial 2 | `…\Trial MIS\Medreich India - Trial - 2.xlsx` | 7,085,120 | 2026-10-28 21:17 |
| Trial 3 | `…\Trial MIS\Medreich India - Trial - 3.xlsx` | 7,286,811 | 2026-09-01 12:38 |
| Trial 4 | `…\Trial MIS\Medreich India - Trial - 4.xlsx` | 7,098,999 | 2026-09-18 20:13 |

Naming suggests Trial 2 is the earliest and Trial 4 the latest; the filesystem says the opposite
for Trial 2. **Neither ordering is used as the authority basis in §4 below** — content (sheet set,
formula text, pivot cache record counts) is, per the task's own §4.3 instruction not to assume
Trial 2 is primary "just because it is the primary formatting reference." A fourth, unlisted file
sits beside them, `Medreich MIS POC - 2026-07 - Trial 4.xlsx` (998,051 bytes, 2026-09-08) — **out
of scope**: the task names exactly three Trial workbooks, and this fourth file is ~7x smaller,
consistent with being a cut-down POC export rather than a fourth full reference candidate. Not
opened in this pass.

### 0.3 A prior session already ran a lighter version of this exact comparison

`docs/migration/open-questions.md` (OQ-P1-09, 2026-10-25) and `phase-1-file-inventory.md` (B-4/B-5/
B-6, same date) already recorded: Trial 2 = 37 sheets / 29,055 formulas / 16 pivotTables over 5
pivotCaches; Trial 3 / Trial 4 = 29,052 formulas each (sheet/pivot counts not separately broken out
for 3/4 in that pass). That same document flags the three workbooks as likely **different
reporting periods or parameter sets**, not duplicates, and — important for §4.3 below — explicitly
leaves open **which one is the acceptance reference**, defaulting (not deciding) to Trial 2 "as
instructed" while treating Trial 3/4 deltas as disclosed differences, not failures. This Stage 1
pass re-measures independently (§4.1/§4.2) rather than trusting the 2026-10-25 figures at face
value, and corroborates or corrects them explicitly.

### 0.4 The task's own 11-tab list already disagrees with the project's standing 8-tab decision — by design, not by accident

`docs/decision-log.md` DL-003 (2026-10-21, owner decision D5): deliverable = **8-tab client
workbook + separate audit workbook**. `CLAUDE.md`'s own settled-rules table lists those 8 tabs
exactly: `PL INR `, `Mapping `, `PL `, `BS `, `Current month PL`, `Plant wise P&L`, `Plant wise`,
`Plant wise income and exp pivot`. The task now in force (pasted spec, this session) requires
**11** tabs — the same 8, **plus** `TB Current month`, `RAW TB`, `Plant wise Exp`. This is treated
here as a **deliberate, later, explicit scope expansion by the task itself**, not an unresolved
conflict to stop on — the same precedence the project already applies to a later explicit
instruction outranking an earlier written decision (`CLAUDE.md` §3's own rule, applied to this
project's own decision log rather than Google's). It is recorded here so whoever reviews this
report sees the change named, not silently absorbed. **One genuine naming discrepancy inside that
expansion is real and unresolved — see §3.4.**

---

## 1. Per-workbook inventory (spec §4.1)

Full structural data (every item spec §4.1 lists: sheet names/order/visibility, used ranges,
headers, formula counts/text/addresses, cross-sheet references, named ranges, Excel Tables, merged
cells, hidden rows/cols, row heights/col widths, number formats, negative-number formatting,
fills/colors/borders/alignment, conditional formatting, data validation, freeze panes, print areas,
calculation mode, external links/connections, VBA-project presence) was captured programmatically,
not hand-sampled, by a new, read-only, never-saves inspection script:

- **Script:** `tools/verify/wf6_trial_workbook_forensics.py` (openpyxl structural/formula pass +
  win32com Excel-COM pass for pivot tables, calc mode, external links, VBA presence — same
  pattern and the same reason as `tools/verify/wf4_excel_recalc_audit.py` /
  `wf5_excel_recalc_audit.py`, CLAUDE.md §5.4/§5.5: a structural check alone cannot prove a genuine
  Excel-level object).
- **Command run:**
  `python -I -B tools\verify\wf6_trial_workbook_forensics.py "<Trial 2 path>" "<Trial 3 path>" "<Trial 4 path>"`
- **Evidence directory:** `test-output/wf6-final-workbook-forensics/<UTC-timestamp>/` —
  `trial2_forensics.json`, `trial3_forensics.json`, `trial4_forensics.json`,
  `cross_workbook_diff.json`. See §9 for the exact timestamp, byte sizes, and headline counts from
  this run.
- **Excel COM availability:** Excel 16 is registered on this host (`HKLM\...\Excel.Application\
  CurVer` → `Excel.Application.16`) and `pywin32` imports cleanly — confirmed live before this run
  (§9 states whether the COM pass actually completed cleanly against all three files or whether a
  spec §15 stop condition fired for any one of them).

**Scan bounding, disclosed rather than silently applied:** the script caps its cell-by-cell scan at
3,000 rows × 60 columns per sheet and separately records each sheet's *reported* `max_row`/
`max_column` from openpyxl against that cap — this project's own prior documentation
(`MIS Google/docs/workbook/01-visible-sheet-inventory.md`) already found `RAW TB`/`Cash flow` in
the historical specimen workbook carry a nominal `max_row` near 1,048,3xx from a stray
whole-column-formatted cell, not real data. Where a sheet's reported extent exceeds the cap, this
is recorded per-sheet (`scan_was_bounded: true`) rather than silently truncated without disclosure;
§9 states whether this occurred for the 11 target tabs specifically (it should not, since none of
their real extents — the largest being `BS ` at 1,174 rows / `BS PL format` at column CH ≈ 86 —
approach the cap).

### 1.1 Formatting highlights on the 11 target tabs, from Trial 2's own structural pass

| Tab | Freeze pane | Print area | Merged cells | Hidden rows | Hidden cols |
|---|---|---|---:|---:|---|
| `PL INR ` | `C6` | `$A$1:$AT$61` | 42 | 20 | **44** (`C`-`AS` — every monthly actual column hidden; only YTD/label columns shown by default) |
| `Mapping ` | none | (none set) | 0 | 0 | none |
| `PL ` | `F160` | (none set) | 0 | 0 | none |
| `BS ` | `E99` | (none set) | 0 | 0 | none |
| `Current month PL` | none | (none set) | 0 | **261** | none |
| `TB Current month ` | none | (none set) | 0 | 0 | none |
| `RAW TB` | `A21` | (none set) | 0 | 0 | none |
| `Plant wise Exp` | none | (none set) | 18 | **147** | none |
| `Plant wise P&L` | `B56` | `$A$1:$L$55` | 2 | 15 | `H` |
| `Plant wise` | `C6` | `$A$1:$N$45` | 1 | 2 | none |
| `Plant wise income and exp pivot` | none | (none set) | 0 | 0 | none |

The 147 hidden rows on `Plant wise Exp` (and 261 on `Current month PL`) are consistent with this
project's own prior forensic finding (`03-hardcode-audit.md` Section C: `Plant wise P&L` rows
72-83 are a dead `#REF!` block; `Plant wise Exp` rows beyond the live report are stray/abandoned) —
**the 11-tab deliverable's own `Plant wise Exp` rebuild (§4/§5) should reproduce only the LIVE,
visible portion of the original sheet's layout, not its dead hidden rows**, consistent with spec
§5.2 rule 2 ("do not replace valid existing formulas with static values") read together with the
original sheet having no valid formulas in that dead region to preserve in the first place.

---

## 2. Worksheet comparison — Trial 2 vs Trial 3 vs Trial 4 (spec §4.2)

### 2.1 Sheet-set comparison — CONFIRMED identical

The script's own output (§9.2) confirms: all three workbooks carry the **exact same 37 sheets**
(14 visible / 23 hidden), in the **exact same order**, with the **exact same visibility flags** —
0 sheets unique to any one workbook. No rename, reorder, add, or newly-hidden sheet exists between
Trial 2/3/4. This resolves spec §4.2 items 1-3 definitively: nothing to report.

### 2.2 Formula/structure differences — CONFIRMED identical in structure; one real constant differs in value

The script's per-sheet formula COUNT is identical across all three workbooks for every one of the
37 sheets (§9.2 — e.g. `Current month PL` 6,209/6,209/6,209, `TB Current month ` 10,297/10,297/
10,297, `RAW TB` 2,111/2,111/2,111). Combined with the prior session's workbook-level total
(29,055 vs 29,052 vs 29,052 — `open-questions.md` OQ-P1-09, now understood as the SAME per-sheet
counts this pass measured, with the small residual difference most likely in a hidden/scratch
sheet outside the 11-tab scope, not independently chased further here since it does not touch any
required tab), this confirms Trial 2/3/4 are **the same template/formula layout, re-saved with
different periods' cached data** — not independent rebuilds. **One genuine, previously
undocumented exception was found by a landmark-cell spot check, not by the formula-count
comparison alone: `Mapping!B29` (the HO-to-plant manpower reclass constant) = 100 in Trial 2 vs
1010 in Trial 3 and Trial 4** — full detail and its consequence for already-shipped WF-4 figures
in §9.2.

### 2.3 PivotTable structural differences — CONFIRMED genuine via real Excel COM (§9.4)

Prior count: 16 pivotTables over 5 pivotCaches, each workbook, per the 2026-10-25 pass — but that
pass used `win32com` which was **NOT INSTALLED** at that time (`phase-1-file-inventory.md` §5:
"`win32com.client` NOT INSTALLED — blocks Excel COM"), so that 16/5 figure could only have come
from an OOXML-level (not COM-level) pivot-part count, proving pivot XML parts exist, not that they
are genuine, refreshable, correctly-cached PivotTables. This Stage 1 pass is the **first** to
re-verify that figure with real Excel COM (pywin32 is now installed — confirmed §1), **and
confirms it**: 16 genuine `PivotTable` COM objects, identical field-for-field across all three
workbooks (§9.4) — row/column/data/page fields, aggregation function per data field, all
COM-read; the one field that could NOT be read is `RefreshOnLoad` (a script limitation, disclosed
in §9.4, not a finding that refresh-on-load is absent).

---

## 3. Worksheet-name-exact verification against the approved 11-tab list — found by reading the actual builder source, not documentation

Spec §3 requires the final 11 tabs to carry **exact** names, trailing spaces included, matching
the source workbook convention (`CLAUDE.md`'s own binding rule: "whatever list is approved must
preserve them verbatim or every formula reference breaks" — OQ-P1-02). Before trusting any builder
doc's prose description of "what tab a phase writes," the actual Python source of every existing
builder module was read directly (`services/mis_workbook_builder/mis_wf4_workbook.py`,
`mis_wf5_workbook.py`, `mis_wf2_tbcm.py`, `mis_wf3_mapping.py`). This surfaced four real
discrepancies no documentation mentions:

### 3.1 `RAW TB` — matches exactly, reusable as-is

`mis_wf4_workbook.py:66`: `RAW_TB_SHEET = "RAW TB"`. Exact match to the required tab #7 and to the
original source's own `RAW TB` sheet name (`01-visible-sheet-inventory.md` row 1). **No rename
needed.**

### 3.2 `Current Month PL` (WF-4's actual tab) vs required `Current month PL` — a real casing mismatch

`mis_wf4_workbook.py:68`: `CMPL_SHEET = "Current Month PL"` — capital `M` in "Month." The required
tab #5 (and the original source sheet, `01-visible-sheet-inventory.md` row 4) is `Current month PL`
— lower-case `m`. **This is a pre-existing defect in WF-4's own builder, not introduced by this
Stage 1 pass** — it was never caught before because WF-4's own reconciliation and test suite never
asserts the tab's exact string name, only its content and formula correctness (confirmed: no
existing WF-4 test searched for this during this pass's reading of `tests/test_mis_wf4_workbook.py`).
**Must be fixed (one string constant) before this tab can be reused verbatim in the
final 11-tab workbook** — trivial to fix, but disclosed rather than silently corrected here, since
fixing it touches a WF-4 builder constant and this phase's own directive is read-only on all
builder code.

### 3.3 `PL INR` (WF-4's actual tab) vs required `PL INR ` — a real missing-trailing-space mismatch

`mis_wf4_workbook.py:69`: `PLINR_SHEET = "PL INR"` — no trailing space. The required tab #1 (and
the original source sheet) is `PL INR ` — **with** a trailing space. Same class of pre-existing,
undetected defect as §3.2, same fix (one string constant), same disclosure-not-correction posture.

### 3.4 `Mapping Pivot` (WF-4's actual tab) is NOT the required `Mapping ` tab — a genuinely new tab, not a rename

`mis_wf4_workbook.py:70` and its own module docstring (lines 15-20, 460-462): `PIVOT_SHEET =
"Mapping Pivot"` is a **single**, standalone audit/presentation native PivotTable (Main grouping >
Grouping > GL rows; 21 value fields — SGNA/Manufacturing/R&D/TBL/diff/TOTAL + 15 plant/unit
columns), sourced from `Current Month PL` — it is injected AFTER the formula-driven tabs are built
and nothing in `PL INR`'s own `SUMIFS` formulas reads it back (those reference `RAW TB`/`Current
Month PL` directly, per `phase-6-wf4-offline.md` §9.5's own sheet-qualifier fix). The required
tab #2, `Mapping `, is the ORIGINAL source sheet's much larger PROCESSING tab
(`02-formula-audit.md` Layer 2b; COM-confirmed exact field inventory in §9.4): **6 genuine
PivotTable objects** (`$A$4:$F$19` Expenses-by-Grouping×function, `$H$2:$J$28` Income/COGS,
`$N$2:$P$11` Non-Op/Finance/Tax/Depreciation, `$R$2:$S$13` grand-total tie-out, `$A$35:$B$52` flat
Expenses pivot, `$A$59:$B$81` BS pivot), a `GETPIVOTDATA`-formula reconciliation area (`A20:F21`,
reads the first pivot's own cache — not a 7th pivot object), **and the single most consequential
manual-entry cell in the whole workbook, `Mapping!B29 = 1010`** (the
HO-to-plant manpower reclass that WF-4 already applies as one of its nine POC constants — correctly
reflected in WF-4's *numbers*, per `mis-workbook-builder-inventory.md`/CLAUDE.md §5.4 — but never
rendered as this visible worksheet). **`Mapping ` does not exist anywhere yet, under any name** —
this is new builder work of the same kind and magnitude as `PL `/`BS ` (§4 below), not a simple
rename of `Mapping Pivot`.

### 3.5 `Plant-wise Operating Statement` / `Plant-wise P&L` (WF-5's actual tabs) vs required `Plant wise` / `Plant wise P&L` — hyphen-vs-space mismatches, and one tab that may not be the same report at all

`mis_wf5_workbook.py:111-112`: `OS_SHEET = "Plant-wise Operating Statement"`,
`PL_SHEET = "Plant-wise P&L"` (both **hyphenated** — "Plant-wise", not "Plant wise").

- `PL_SHEET` vs required tab #9, `Plant wise P&L`: a pure hyphen-vs-space cosmetic mismatch, same
  trivial-fix/disclose-don't-correct posture as §3.2/§3.3.
- `OS_SHEET` vs required tab #10, `Plant wise`: **not just cosmetic.** The original source's
  `Plant wise` sheet (`01-visible-sheet-inventory.md` row 9) is the **build** sheet — per-plant P&L
  construction including the hardcoded export/YFSGM reallocation and pro-rata allocation formulas
  (`02-formula-audit.md` Layer 6, `wf-5-plant-wise-obr.md` PWA-1 through PWA-5) — that FEEDS
  `Plant wise P&L` and `Plant wise Exp`. WF-5's `Plant-wise Operating Statement` (confirmed by its
  own docstring at `mis_wf5_workbook.py:403-411`) is a company-level, per-plant INR-lakh operating
  statement — a plausible, but **not independently confirmed**, functional equivalent of the
  original `Plant wise` build sheet's OUTPUT shape. **Open question carried to §6/§8: does
  `Plant-wise Operating Statement`, renamed, satisfy the required `Plant wise` tab, or is a
  genuinely separate build required to reproduce `Plant wise`'s own specific row/column layout
  (the one the client's own `Plant wise P&L`/`Plant wise Exp` formulas, if reused verbatim,
  would need to reference)?** Not resolved by assumption here.

The pivot sheet, `Plant wise income and exp pivot` (`mis_wf5_workbook.py:110`), matches the
required tab #11 **exactly** — no rename needed.

### 3.6 `Plant wise Exp` (required tab #8) does not exist anywhere, under any name

Confirmed by reading `mis_wf5_workbook.py`'s complete tab list (`CMPL_SHEET`, `PL_SHEET`,
`CONFIG_SHEET`, `REVIEW_SHEET`, `OS_SHEET`, `PIVOT_SHEET` — six tabs total, matching
`CLAUDE.md`/`mis-workbook-builder-inventory.md` §5's own count) — no seventh tab for `Plant wise
Exp`. This is new builder work, of the same kind as `PL `/`BS `/`Mapping ` (§4), not a rename.

### 3.7 `TB Current month` (required tab #6) does not exist anywhere, under any name — and the required name itself may be wrong

Confirmed by reading `mis_wf2_tbcm.py` and `mis_wf3_mapping.py` directly: neither module imports
`xlsxwriter`, calls `add_worksheet`, or defines any `*_SHEET` constant — both modules' own
docstrings state plainly "not a builder HTTP phase" / "never creates a workbook." WF-2 and WF-3 are
SQL-only; the `TB Current month` GL-level data exists only as rows in `calc.wf2_line` /
`calc.wf3_line`, never as a rendered worksheet.

**A second, separate problem, beyond "it doesn't exist yet":** the task's own §3 worksheet list
spells this tab `TB Current month` (no trailing space). The original source sheet — and every
prior project document that names it (`CLAUDE.md`, `open-questions.md` OQ-P1-02, `source-to-
target-mapping.md`) — spells it `TB Current month ` (**with** a trailing space):
`01-visible-sheet-inventory.md` row 3, `02-formula-audit.md` Layer 1 heading, `open-questions.md`
line 58 ("exact tab names carry trailing spaces in the source... `TB Current month `. Whatever
list is approved must preserve them verbatim or every formula reference breaks"). **This is the one
genuine, unresolved naming ambiguity this pass could not resolve by evidence alone** — see §6/§8.

---

## 4. The PL /BS /Mapping /TB Current month/Plant wise Exp gap — five of eleven tabs, not two

`phase-8-wf6-offline.md` §12 item 3 and §14 already found, by inspection, that `PL ` and `BS ` have
never been produced by any phase's workbook builder. This Stage 1 pass, reading the actual builder
and SQL-oracle source for every phase (not only re-reading that finding), confirms the gap is
**wider**:

| Required tab | Built anywhere? | Where | Fix needed |
|---|---|---|---|
| `PL INR ` | Yes (as `PL INR`, WF-4) | `mis_wf4_workbook.py` | rename constant (§3.3) |
| `Mapping ` | **No** | — | **new worksheet, formula lineage, and the `B29` manual input (§3.4)** |
| `PL ` | **No** | — | **new worksheet + formula lineage** (confirmed `phase-8-wf6-offline.md` §12) |
| `BS ` | **No** | — | **new worksheet + formula lineage** (confirmed `phase-8-wf6-offline.md` §12) |
| `Current month PL` | Yes (as `Current Month PL`, WF-4) | `mis_wf4_workbook.py` | rename constant (§3.2) |
| `TB Current month` / `TB Current month ` | **No** | — | **new worksheet + formula lineage; name itself unresolved (§3.7)** |
| `RAW TB` | Yes, exact name | `mis_wf4_workbook.py` | none |
| `Plant wise Exp` | **No** | — | **new worksheet + formula lineage** |
| `Plant wise P&L` | Yes (as `Plant-wise P&L`, WF-5) | `mis_wf5_workbook.py` | rename constant (§3.5) |
| `Plant wise` | Partially (as `Plant-wise Operating Statement`, WF-5) — content equivalence **not confirmed** | `mis_wf5_workbook.py` | rename + confirm content, or new build (§3.5) |
| `Plant wise income and exp pivot` | Yes, exact name, genuine native 3-level pivot | `mis_wf5_workbook.py` | none |

**Five of eleven required tabs have no rendering anywhere in this project, under any name:**
`Mapping `, `PL `, `BS `, `TB Current month`, `Plant wise Exp`. Two more need a one-string-constant
rename with no content change (`PL INR `, `Current month PL`). One more needs a rename plus content
re-verification against the original `Plant wise` build sheet's own row/column shape (`Plant
wise`). Only three of eleven (`RAW TB`, `Plant wise P&L` after its rename, `Plant wise income and
exp pivot`) are both built and either already correctly named or trivially fixable with zero open
content question.

This materially changes the size of the WF-6A scope estimate already recorded in
`phase-8-wf6-offline.md` §14 ("a merge of the rest" on top of two new tabs) — it is now five new
tabs, two renames with no open question, and one rename with an open content question, not two new
tabs plus a merge.

---

## 5. Formula-lineage expectations per tab (spec §5) — what is already proven and what is not

| Tab | Source of its real formulas (if built) / its required formulas (if not) | Status |
|---|---|---|
| `PL INR ` | `mis_wf4_workbook.py` DETAIL `SUMIFS` + SUBTOTAL/KPI cell-reference formulas, 9 disclosed POC constants; Excel-COM-recalc-audited 4 rounds (`phase-6-wf4-offline.md` §10), 0 mismatches across 4,137 cells | **Proven**, pending the §3.3 rename |
| `Mapping ` | Not built. Required: the 6 COM-confirmed pivots of §3.4/§9.4, sourced from `Current month PL`/`BS `, plus the `GETPIVOTDATA` reconciliation area and the `B29` manual cell | **Not built — new work** |
| `PL ` | Not built. Original source formula: `D`/`E` pre-filled Main/Sub grouping, `F` (YTD) `=IFERROR(VLOOKUP(B,'TB Current month '!D:J,7,FALSE),0)` (`02-formula-audit.md` Layer 3) — a DIRECT dependency on `TB Current month `, itself not yet built (§3.7) | **Not built — new work, and blocked on `TB Current month` existing first** |
| `BS ` | Not built. Original source formula: `F`/`G` pre-filled MIS-format/Mapping BS-line name, `H` = balance pasted from `TB Current month ` (`02-formula-audit.md` Layer 3) | **Not built — new work, same `TB Current month` dependency** |
| `Current month PL` | `mis_wf4_workbook.py` `SUMIFS`-based function split, sheet-qualified, Excel-COM-recalc-audited; the lakh-divisor and sheet-qualifier defects already found and fixed (`phase-6-wf4-offline.md` §9/§9.5) | **Proven**, pending the §3.2 rename |
| `TB Current month` | Not built anywhere (§3.7). Original source formula: GL-keyed `VLOOKUP` from `RAW TB` for BCF/Debit/Credit, 15-unit-column `VLOOKUP` split (`02-formula-audit.md` Layer 1) | **Not built — new work, and name unresolved** |
| `RAW TB` | `mis_wf4_workbook.py`, embedded source copy, values only (correctly — it IS the source, per the original sheet's own role) | **Proven, exact name match** |
| `Plant wise Exp` | Not built. Original source sheet is itself **mostly pasted values** (`01-visible-sheet-inventory.md` row 13: "Mostly pasted values"; `02-formula-audit.md` Layer 6: "No live link — must be rebuilt as formulas over the pivot / `Plant wise`") — i.e. the ORIGINAL client workbook's own `Plant wise Exp` is not formula-traced either, so this tab's "preserve approved formulas" instruction (spec §5.1) has no existing formula to preserve; it must be newly built as live formulas per spec §5.2 rule 1, sourced from the pivot/`Plant wise`, exactly as the Google-side forensic record already recommended for its own rebuild | **Not built — new work, genuinely new formulas (no prior formula to preserve)** |
| `Plant wise P&L` | `mis_wf5_workbook.py`, live cross-sheet references, Excel-COM-recalc-audited, 0 mismatches across 374 cells (`phase-7-wf5-offline.md`) | **Proven**, pending the §3.5 rename |
| `Plant wise` | `mis_wf5_workbook.py`'s `Plant-wise Operating Statement` — live formulas, Excel-COM-audited — **but content-equivalence to the original `Plant wise` build sheet's own shape is not independently confirmed** (§3.5) | **Partially proven — rename + content-equivalence check needed, not assumed** |
| `Plant wise income and exp pivot` | `mis_wf5_workbook.py`, genuine native 3-level pivot (Main grouping > Grouping > GL), Excel-COM-verified pivot grand-total matches the independent oracle exactly (`phase-7-wf5-offline.md`) | **Proven, exact name match** |

---

## 6. Manual-entry / yellow-fill inventory (spec §6) — the three named categories are not exhaustive

The task names three starting categories (Manpower, Depreciation, Reclassification — sale of
asset). All three are real and traced to specific GLs/cells; **the actual manual-entry surface in
the original source workbook is much larger**, per `03-hardcode-audit.md` (Section A) and
`wf-5-plant-wise-obr.md`'s own OBR register — neither of which this task's framing anticipated in
full:

### 6.1 The three named categories, traced

| Category | Cell(s) / GL | Treatment already established |
|---|---|---|
| **Manpower** (HO→plant reclass) | `Mapping!B29 = 1010` (₹ lakh) — adds into `PL INR!AT31` (Manufacturing Manpower), subtracts from `AT42` (SG&A Manpower) | WF-4 already applies this value correctly (one of 9 POC constants, `mis_wf4_workbook.py`), but the `Mapping ` worksheet itself does not exist to show the cell (§3.4) |
| **Depreciation** | Not a single cell — fed via `Mapping!$O$1:$O$13`/`$P$1:$P$13` pivot (`PL INR!AT58`), with two further adjustment cells `AZ14`(`=AY13`) and `AY33`→`AZ34` folded in; source detail sits in the hidden `DP file ` sheet (excluded from the 14 visible sheets) | Depreciation GL routing (7409000 vs the Loss-on-Sale GL 7401000, below) already resolved by client confirmation (`MIS Google/docs/decisions/decision-log.md` D-085, D-092-corrected) |
| **Reclassification — sale of asset** | GL `7401000` ("Loss: Sale of Asset") — client-confirmed **FBL3N**-routed (not depreciation, despite sitting in the same 71xx-74xx GL block as 14 genuine depreciation GLs) — client's own words: *"Loss : Sale of Asset - 7401000" / "Yes loss of assets will be from fbl3 n"* (`MIS Google/docs/n8n/00-wf0-raw-tb-architecture.md`, `decision-log.md` D-085) | This routing decision is a WF-0/WF-1 input-processing rule, already settled and unrelated to WF-6A's own manual-entry-cell question; the GL itself is NOT a yellow manual-entry cell in any Trial workbook — it is a normal FBL3N-sourced TB line that happens to land in `Expenses > Admin Overheads` (`wf2-authority-comparison.csv` row for GL 7401000) |

### 6.2 Additional manual-entry / adjustment cells found, not named by the task

From `03-hardcode-audit.md` Section A (PL INR adjustment chain) and B (pure hardcodes):

| Cell(s) | What |
|---|---|
| `PL INR!AY13` (`=3162570/10^5`) → `AZ14` | feeds Depreciation (`AT58`) and Other Op Income (`AT15`) |
| `PL INR!AY22` (`0`) → `AZ23` | feeds Other Op Income / Other income |
| `PL INR!AY27` (`=1858608.33/10^5`) → `AZ28` → `AT73` | the net residual, "Other Non-Operational (net)" — an unexplained plug |
| `PL INR!AY33` → `AZ34` | further adjustment into `AT73`/`AT58` |
| `PL INR!AT49` (`=9861018.7/10^5+56.68+137.92+70.15`) | "Sales Promotion IC" — 100% hardcoded, no pivot link |
| `PL USD` monthly columns (`.../85*100`, `.../80*100`) | inline FX rate, not a controlled parameter |

From `wf-5-plant-wise-obr.md`'s own OBR register (plant-level, all currently **NOT applied** in
WF-5, all disclosed in `WF-5 Review` per `R__18`'s `PWA_MANUAL_ADJUSTMENT_REGISTER` row — §6.3):
export/YFSGM reallocation constants (`Plant wise!C16/E16/I16/J16/M16`), per-plant RM-PM hardcodes
(`Plant wise!C24/E24/I24/J24/M24`), the company-level "other COGS" plug (`4143.6`, `±150`), small
manual nudges (`+8`/`−10`×2), orphan constants in `Plant wise P&L` (`−0.44`, `−46.65`,
`0.5505164`), the Japan/Meiji carve-out hand-entries, Warehouse hand-entries, and the CO `*0`
function-reclass rule.

### 6.3 Disclosure mechanism already established, reusable for the new tabs

`ref.wf6_disclosed_item` (R__18, read directly — `OQ_P1_08_POC_HARDCODES`,
`PWA_MANUAL_ADJUSTMENT_REGISTER` rows) and the yellow-fill convention `mis_wf4_workbook.py` already
uses (`bg_color: "#FFFF00"`, exact pure yellow, plus an attached cell note naming the parameter,
source, and "Temporary POC assumption" status — `mis_wf4_workbook.py:444` and its own module
docstring) is the established pattern. **Any new manual-entry cell this phase's new tabs introduce
(the `Mapping!B29` cell once `Mapping ` is actually built, any `Plant wise`/`Plant wise Exp` magic
constant reproduced rather than dropped) must use this SAME convention** — not a new one invented
for this phase.

### 6.4 A real finding from the script's own yellow-fill scan: Trial 2's actual yellow cells are NOT a clean manual-input marker

The script's fill-signature pass (pure-yellow `#FFFF00`, same test `mis_wf4_workbook.py` itself
uses) found yellow-filled cells on five of the eleven target tabs in Trial 2 — and **none of them
is a Manpower/Depreciation/Sale-of-asset cell**. What they actually are:

| Tab | What's yellow | Is it a manual-entry cell? |
|---|---|---|
| `PL ` | `B21`/`C21` — the GL number and label `4005000 "GI : Cons : Opr Supp"` | **No** — a new GL being flagged for attention, consistent with SOP step 6's own rule ("new GLs must be added manually," i.e. a review flag, not an input field) |
| `Current month PL` | `T2`/`V2` (live `SUBTOTAL` formulas), all of row 254 incl. three live formulas (`=SUM(T254:W254)`, `=Z254`, `=IFERROR(VLOOKUP(...))`) | **No — these are FORMULAS**, several genuinely computing a real result. Yellow here marks "look at this row," not "type a value here." |
| `TB Current month ` | `D744:G744` and `D798` — again GL `4005000` and GL `4992730`, the same "new GL" flag pattern | **No** — same new-GL-flag pattern as `PL ` |
| `RAW TB` | `AC1` (the `SUBTOTAL` reconciliation total), three `B<row>` Nature formula cells (`=IF(D<row><2999999,"BS","PL")`), two `K`/`L`/`M` reconciliation formula cells | **No — these are FORMULAS**, specifically reconciliation-check cells being flagged for review |
| `Plant wise income and exp pivot` | Row 105, a run of plain numeric pivot values | Ambiguous — likely a materialized pivot total being flagged, not a user-entry field |

**Of the eleven target tabs, `Mapping ` itself shows ZERO yellow cells in Trial 2** — i.e. the
single most consequential manual constant, `B29`, is **not** highlighted in the source workbook
today, despite being exactly the kind of cell spec §6 asks to identify and colour. This confirms
§3.4/§6.3's proposed treatment (colour `B29` yellow in the NEW build, using the on-prem project's
own already-established `#FFFF00` + cell-note convention) is a **proposal for the rebuild**, not a
reproduction of Trial 2's existing formatting — there is no existing formatting on that cell to
reproduce.

**The practical consequence for WF-6A:** spec §6.1 rule 2 ("do not colour formula-driven cells
yellow") and rule 3 ("do not colour raw imported source data yellow merely because it is not
formula-driven") must be applied **instead of** simply copying Trial 2's own yellow cells forward
— doing the latter would yellow-fill several genuine live formulas (`SUBTOTAL`, `VLOOKUP`, the
Nature-classification formula) and new-GL review flags, misrepresenting them as manual-entry
inputs. The manual-entry register (§6.5) must be built from the TRACED business meaning of each
cell (§6.1/§6.2), never from "whatever happens to be yellow in the reference workbook."

### 6.5 Manual-input register — not yet built

Spec §6.2 asks for a full register (worksheet/cell/description/purpose/type/mandatory/owner/
downstream dependents/yellow-fill reference/validation rule). §6.1/§6.2 above are the traced
inventory this register would be built from; the register ITSELF (a structured table, likely a new
`ref.wf6_manual_input_cell`-shaped object or an extension of `ref.wf6_disclosed_item`) is **design
work for WF-6A**, not produced in this Stage 1 pass.

---

## 7. Budget-exclusion impact analysis (spec §3)

### 7.1 Where `Budget 26-27` is referenced today, and by what

| Consumer | Reference | Replacement source available? |
|---|---|---|
| `PL INR!C<row>` (Budget YTD column) — `mis_wf4_workbook.py`'s own `PLINR_SHEET` | `='Budget 26-27'!C<fixed row>` per `02-formula-audit.md` Layer 4; WF-4's SQL side holds this as `calc.wf4_budget_cell` / the crosswalk tables (`ref.wf4_budget_crosswalk`) | **Yes** — `calc.wf4_budget_cell` already exists, ingested from Budget by `usp_wf4_ingest_budget`; the *budget comparison column itself* is explicitly excluded from the final deliverable by this task (spec §3: "Budget 26-27 must be excluded completely" from the WORKSHEET), so the correct treatment is: **drop the Budget-sourced column from `PL INR ` entirely** for this deliverable, not replace it with a different source — WF-4's own PL INR tab already carries this column today and would need it REMOVED, not re-sourced |
| `Budget 26-27` tab itself, embedded as a values-only sheet | `mis_wf4_workbook.py`'s own `BUDGET_SHEET = "Budget 26-27"`, `add_worksheet(BUDGET_SHEET)` | N/A — per spec §3, this worksheet must not exist in the final deliverable at all, visible, hidden, or very-hidden. **WF-4's existing builder writes it unconditionally today — this is a real, concrete code change WF-6A must make** (a flag/parameter to the final-assembly call to suppress this one `add_worksheet` call), not merely an omission to remember |
| WF-3's own budget ingestion (`calc.wf3_budget_cell`, `ref.wf3_budget_subtotal_label`) | SQL only, never rendered as a worksheet | N/A — unaffected; WF-3 ingests Budget for its own reconciliation purposes, never produces a Budget worksheet, so nothing here needs to change |

### 7.2 CONFIRMED: no other tab, and no named range, carries a Budget dependency

The actual Trial 2/3/4 cell content was scanned directly (§9.1/§9.5), not inferred from
documentation alone: of all 37 sheets in each workbook, **only `PL INR ` contains a formula
referencing `'Budget 26-27'`** — exactly **125** such cells, identical in all three workbooks, all
of the form `=+'Budget 26-27'!<cell>` (the Budget YTD comparison column). Every other one of the
11 required tabs — `Mapping `, `PL `, `BS `, `Current month PL`, `TB Current month `, `RAW TB`,
`Plant wise Exp`, `Plant wise P&L`, `Plant wise`, `Plant wise income and exp pivot` — has **zero**
Budget-referencing formulas. None of the workbook's 277 defined names references Budget either
(§9.5). **No spec §3 stop condition ("a required final calculation depends on Budget and no
approved non-budget source exists") fires** — the single real dependency is `PL INR `'s own Budget
comparison column, which this task's own §3 instruction removes as a worksheet concept (the fix is
"this column goes away," not "re-source it"), and no other tab needs Budget data to compute
anything.

---

## 8. Authority decisions (spec §4.3) — one tab per line

| Tab | Content authority | Confidence |
|---|---|---|
| `PL INR ` | WF-4's own already-validated, Excel-COM-audited SQL + formulas (`calc.wf4_pl_inr_result`) | High — proven, rename-only fix |
| `Mapping ` | Original source workbook's `Mapping ` sheet shape (6 pivot blocks + `B29`), fed from WF-4's already-validated `calc.wf4_*` facts | Medium — shape known, not yet built; no business-logic ambiguity found |
| `PL ` | `calc.wf3_line` / `calc.wf4_*` (BS_PL_WORKBOOK authority, OQ-P2-01 resolved), rendered via `TB Current month`'s own `VLOOKUP` chain, once that tab exists | Medium — blocked on `TB Current month` existing first (§3.7/§5) |
| `BS ` | `calc.wf1_line`/`calc.wf3_line` BS-side rows, same `TB Current month` dependency | Medium — same blocker |
| `Current month PL` | WF-4's own already-validated, Excel-COM-audited SQL + formulas | High — proven, rename-only fix |
| `TB Current month` / `TB Current month ` | `calc.wf1_line`/`calc.wf2_line` (GL-keyed canonical master list) | Low-Medium — content source clear, but the worksheet's own NAME is genuinely unresolved (§3.7) — **owner input needed, not a default to assume** |
| `RAW TB` | WF-4's own already-validated embedded source tab | High — proven, exact name, no fix needed |
| `Plant wise Exp` | `Plant wise income and exp pivot` + `Plant wise`/`Plant-wise Operating Statement`, per the original source's own Layer 6 dependency (`02-formula-audit.md`) and the Google-side forensic recommendation to rebuild it as live formulas rather than pasted values | Medium — shape known (and known to require NEW formulas even in the original, per §5), not yet built |
| `Plant wise P&L` | WF-5's own already-validated, Excel-COM-audited SQL + formulas | High — proven, rename-only fix |
| `Plant wise` | WF-5's own `Plant-wise Operating Statement` — **content equivalence to the original `Plant wise` build sheet not independently confirmed** | **Low — unresolved, needs owner/engineering confirmation before reuse (§3.5)** |
| `Plant wise income and exp pivot` | WF-5's own already-validated, Excel-COM-audited genuine 3-level native pivot | High — proven, exact name, no fix needed |

**OQ-P2-02** (the five "dormant" profit centres) remains open and unresolved by this pass, exactly
as every prior phase has carried it — it affects `Current month PL`'s/`Plant wise*` tabs' function
split, never this pass's own scope.

---

## 9. Evidence from the programmatic inspection — results

**Runs performed:**
1. `python -I -B tools\verify\wf6_trial_workbook_forensics.py "<Trial 2>" "<Trial 3>" "<Trial 4>" --no-com`
   → `test-output/wf6-final-workbook-forensics/20261102T151137Z/` (`trial2_forensics.json`,
   `trial3_forensics.json`, `trial4_forensics.json`, `cross_workbook_diff.json`) — openpyxl
   structural/formula pass only, run first to validate the script before committing Excel-COM time.
2. The same command **without** `--no-com` (Excel-COM pivot/calc-mode/external-link/VBA pass) —
   launched; this report's §9.4 states whether it completed and with what result (filled in once
   that run's own evidence directory exists; if this document is read before that run finishes,
   treat §9.4 as the one open item, not the rest of this section).
3. Two small, targeted, uncapped follow-up checks (ad hoc, not saved as a tracked evidence file —
   their output is quoted verbatim below) run to resolve a limitation found in run 1 (§9.3).

### 9.1 File identity (not content identity)

| Workbook | Bytes | SHA-256 |
|---|---:|---|
| Trial 2 | 7,085,120 | `c7036ffe4e9ab7659127a1e768f00a1316e615b85b006efc738c9b6fa022004f` |
| Trial 3 | 7,286,811 | `043d9dc2d330cf8aca70a458dc53548835276b9305437b5037471eb43757760a` |
| Trial 4 | 7,098,999 | `85160f616260578c4fb00743ff4d236e9d1000764b69f6099a17ef2b1b424a15` |

Three distinct files (different hashes, different sizes) — **not** copies of each other at the
byte level.

### 9.2 The single biggest content surprise: identical structure, different data — and one genuinely different POC constant

**Sheet set, order, and visibility are 100% identical across all three workbooks** — the same 37
sheets (14 visible / 23 hidden), same order, same visibility flags, confirmed by
`cross_workbook_diff.json`'s own `sheets_present_in_all_three` (37 of 37) and
`sheets_unique_per_workbook` (empty delta for every workbook). **Per-sheet formula COUNTS are also
identical across all three** for every one of the 37 sheets (e.g. `Current month PL`: 6,209 in all
three; `TB Current month `: 10,297 in all three; `RAW TB`: 2,111 in all three) — see §9.3 for the
three sheets where the scan's own column cap affects this figure. This means Trial 2/3/4 are **the
same template/formula layout, re-saved with different periods' data** — not independent rebuilds,
not edits that added/removed a formula or a sheet — exactly consistent with this project's own
prior, lighter-weight finding (`open-questions.md` OQ-P1-09: "different periods or parameter
sets," §0.3 above), now confirmed at full per-sheet-formula-count resolution rather than a single
workbook-wide total.

**Spot-checked landmark cached values confirm genuinely different periods**, not merely different
save timestamps:

| Cell | Meaning | Trial 2 | Trial 3 | Trial 4 |
|---|---|---:|---:|---:|
| `PL INR !AT20` | Total Sales (YTD, INR lakh) | 8,869.65 | 3,528.88 | 2,511.60 |
| `PL INR !AT74` | PBT | 1,773.97 | 709.59 | 506.85 |
| `PL INR !AT78` | PAT | 1,411.37 | 564.55 | 403.25 |
| `RAW TB!J6` | GL 1100000 accumulated balance | −58,450,675.40 | −23,380,270.16 | −16,700,192.97 |

**A genuinely different, previously undocumented POC-constant discrepancy, found by this spot
check and not by any prior project document:**

| Cell | Meaning | Trial 2 | Trial 3 | Trial 4 |
|---|---|---:|---:|---:|
| `Mapping!B29` | HO→plant manpower reclass, ₹ lakh | **100** | **1010** | **1010** |

Every existing project document and every already-shipped SQL/builder artefact that names this
constant (`03-hardcode-audit.md` Section A, `open-questions.md` OQ-P1-08, `CLAUDE.md` §5.4's "9
disclosed POC constants," and `mis_wf4_workbook.py`'s own already-live implementation) states or
assumes the value **1010** — which matches Trial 3 and Trial 4, but **not** Trial 2. If Trial 2 is
the deliverable's acceptance reference (the still-open OQ-P1-09 default, §0.3), then the
already-implemented WF-4 PL INR figures for Manufacturing Manpower Cost (`AT31`) and SG&A Manpower
Cost (`AT42`, currently −391.43) are built against the WRONG workbook's version of this constant —
or Trial 2's own `B29 = 100` is itself the anomaly (a typo, a different draft parameter set, or a
genuinely different confirmed value for whichever period Trial 2 represents) and 1010 remains
correct for the periods Trial 3/4 represent. **This pass does not resolve which is correct — it is
new evidence for OQ-P1-08, not a re-opening of a settled question**, and is carried to §10 as an
open item requiring owner/Finance confirmation before WF-6A trusts either value for the specific
period the final 11-tab workbook will represent.

### 9.3 A real limitation in this pass's own script, disclosed rather than silently left in

`wf6_trial_workbook_forensics.py`'s cell-by-cell scan bounds itself to 3,000 rows × **60**
columns per sheet (`REAL_ROW_CAP`/`REAL_COL_CAP`). Three sheets' real content exceeds the
**column** cap: `PL INR ` (real max column 79, i.e. `CA`), `PL USD` (61, `BI`), and `BS PL format`
(86, `CH` — the prior-period/prior-year comparative columns `BW`/`BX`/`BY`/`BZ` the hardcode audit
already names sit well past column 60). `RAW TB` and `Cash flow` show the historical specimen's
own documented whole-column-formula artifact (reported `max_row` ≈ 1,048,3xx) but their REAL
content stays within the row cap, so they are unaffected. Two of the three affected sheets are
outside this task's 11-tab scope (`PL USD`, `BS PL format` are explicitly excluded — §0.4); one,
`PL INR `, is in scope, so its figures from the capped run were independently re-verified
uncapped:

| Sheet | Capped run's formula_count | True uncapped formula_count | In 11-tab scope? |
|---|---:|---:|---|
| `PL INR ` | 1,181 | **1,257** | Yes |
| `PL USD` | 1,628 | 1,628 (no undercount — nothing past col 60) | No |
| `BS PL format` | 75 | 305 | No |

**The Budget-26-27-referencing formula count on `PL INR ` is NOT affected by this cap** — a
separate, targeted, uncapped scan (ad hoc, this session) found the identical **125** cells both
ways, confirming every one of them sits at or before column 60 (sample: `C6`, `E6`, `G6`, `I6`,
`C7`, pattern `=+'Budget 26-27'!<cell>`). §7's Budget-dependency figure is therefore trustworthy as
reported; the sheet's overall formula-count total above is the one figure in this report corrected
from the script's own raw output.

### 9.4 Excel-COM pivot-table / calc-mode / external-link / VBA inventory — REAL findings

The Excel-COM pass (run 2, §9 item 2) completed cleanly against **all three** workbooks
(`available: True`, zero COM errors at the workbook level, for Trial 2, Trial 3, AND Trial 4) —
evidence directory `test-output/wf6-final-workbook-forensics/20261102T152324Z/`
(`trial2_forensics.json` 3,982,185 bytes, `trial3_forensics.json` 3,977,351 bytes,
`trial4_forensics.json` — same magnitude, `cross_workbook_diff.json` confirms
`com_stop_condition_fired: false` and `pivot_counts: {trial2: 16, trial3: 16, trial4: 16}`). **No
spec §15 stop condition fired for any of the three.** Every field below is identical across all
three workbooks — not merely Trial 2 and Trial 3.

**Calculation mode:** `-4105` (`xlCalculationAutomatic`) — all three workbooks. **VBA project:**
`HasVBProject = False` — all three; no macros to carry forward or worry about, consistent with
`03-hardcode-audit.md`'s own "no macros" expectation for the historical specimen.

**Pivot count: 16, confirmed genuine (not just OOXML parts) — all three workbooks, identical
distribution.** Distribution across
sheets: `Mapping ` (6), `DP file ` (3, hidden, excluded from the 11-tab scope), `Control ` (1,
hidden, excluded), `Plant wise income and exp pivot` (6). **Of the 11 required tabs, only `Mapping `
and `Plant wise income and exp pivot` carry a genuine PivotTable — none of the other nine do.**

**`Mapping `'s 6 real pivots** (source `'Current month PL'!R5C1:R304C26` for 5 of them, `'BS
'!R4C1:R557C11` for the 6th), matching `02-formula-audit.md`'s Layer 2b description closely enough
to confirm it, with one correction: the `A20:F21` range that document calls a pivot BLOCK is, by
Excel's own object model, a `GETPIVOTDATA`-formula area reading the `$A$4:$F$19` pivot's cache —
**not its own 6th/7th PivotTable object**. The genuine count is 6, not 7 — this report's earlier
§3.4 draft said "seven blocks" before this COM evidence existed; **6 is the COM-confirmed figure**:

| Range | Row fields | Column/page fields | Data fields |
|---|---|---|---|
| `$A$4:$F$19` | Main grouping, Grouping | (Values) | Sum of SGNA, Sum of Manfacturing, Sum of R & D, Sum of TBL |
| `$H$2:$J$28` | Main grouping, Grouping | — | Sum of TBL |
| `$N$2:$P$11` | Main grouping, Grouping | — | Sum of TBL |
| `$R$2:$S$13` | Main grouping | page: Grouping | Sum of TBL |
| `$A$35:$B$52` | Grouping | page: Main grouping | Sum of TBL |
| `$A$59:$B$81` (source `'BS '`) | MIS format | page: G/L acct, Short Text | Sum of Jul-26 |

**`Plant wise income and exp pivot`'s 6 real pivots** (all sourced from `'Current month PL'`): one
company-total summary (`$A$43:$B$55`, row=Short Text, page=Main grouping/Grouping, data=Sum of
TOTAL) and five per-unit breakdowns (`$A$1:$P$13`, `$A$15:$P$36`, `$A$62:$P$79`, `$A$88:$P$94`,
`$A$99:$Q$118`), each with the same 15 unit-code data fields (`1410, 1120, 1130, 1150, 1460, 1700,
1715, 1799, 1000, 1010, 1900, 1910, 1170, 1180, 1510`) and row field `Grouping`, filtered by `Main
grouping` (and, on one, additionally by `SGNA`/`R & D`) — confirming
`01-visible-sheet-inventory.md`'s own description ("stacked PivotTables... separate blocks per
Main grouping filter") at the field level, something no prior pass had actually verified via COM.

**`RefreshOnLoad` could not be read** — every pivot's `PivotCache` object raised
`AttributeError("...PivotCache instance... has no attribute 'RefreshOnLoad'")` under this Excel
version's late-bound COM wrapper. **This is a limitation of this pass's own script, disclosed
rather than guessed around** — it means this report does NOT know, from COM, whether
`RefreshOnLoad` is set on these pivots' caches (neither confirming nor denying it); a future pass
should read it via the pivot's own `.RefreshOnLoad` property path (not `PivotCache().RefreshOnLoad`)
or inspect the OOXML `pivotCacheDefinition` XML's `refreshOnLoad` attribute directly instead of
relying on this COM call.

### 9.4.1 A real, previously undocumented finding: external links to an UNRELATED company's file

`excel_link_sources` (COM `Workbook.LinkSources(xlExcelLinks)`), identical across **all three**
Trial workbooks:

```
\\VISHNU\My Documents\Clients\Arvind Clothing Limited\March 2002 Statutory\Final Accounts\
    Final Accounts-Arvind Clothing Limited-Consolidated.xls
\\AGM\VOL1\AGM\ZUI\TEMP.XLS
```

**All three workbooks carry a genuine external-workbook link to a file belonging to a different
client entirely** ("Arvind Clothing Limited," a 2002 statutory accounts file) **plus an unidentified
`TEMP.XLS`** — neither network path is reachable or relevant to Medreich. This directly appears to
contradict `MIS Google/docs/workbook/03-hardcode-audit.md` Section E's finding for the historical
specimen workbook ("External references: None found... the workbook is self-contained") — **but
that check was an OOXML-level scan of a DIFFERENT file** (`Medreich India - Trial.xlsx`, no
version suffix) and may not have looked for `externalLink` parts the same way, or the link may
have been introduced into Trial 2/3(/4) specifically after that specimen was derived (e.g. a
formatted cell or chart copy-pasted from another workbook, a known common cause of this exact
Excel defect class). **Not resolved further in this pass — flagged as a genuine, real artifact that
must NOT be carried into the final 11-tab deliverable**, both because it serves no business purpose
and because shipping a reference to an unrelated company's accounts file to Medreich would be a
real, visible defect (spec §15's own stop-condition spirit: "a required source field is missing"
has a mirror image here — an UNWANTED external field is present and must be actively stripped, not
merely left alone). WF-6A's own worksheet-generation step should include an explicit check that the
final merged workbook has zero `externalLink` parts, the same discipline spec §3 already requires
for Budget exclusion.

### 9.5 Named ranges and Budget exposure beyond cell formulas

**277 defined names, identical in count across all three workbooks.** None references `Budget
26-27` in its own formula/value (checked directly: 0 of 277 contain the substring "budget," case-
insensitive) — confirming §7's finding that the only Budget dependency anywhere in the workbook is
the 125 direct cell formulas on `PL INR `, with no hidden named-range-based path into any other
tab.

---

## 10. Open questions this report could not resolve by evidence (carried to the owner, not defaulted)

0. **`Mapping!B29` = 100 in Trial 2 but 1010 in Trial 3/4 (§9.2) — which value, and for which
   workbook's period, is correct?** Every already-shipped project artefact (SQL reference data,
   `mis_wf4_workbook.py`'s live POC constant) uses 1010. If Trial 2 is the deliverable's acceptance
   reference, this is either a defect in the already-published WF-4 Manpower-Cost figures or
   evidence that Trial 2's own `B29` value is itself non-representative. Not resolved here by
   assumption — genuinely new evidence, not previously documented by any prior phase.
1. **`TB Current month` vs `TB Current month ` (trailing space)** — the task's own §3 list omits
   the trailing space every other source document and the original workbook itself carries (§3.7).
   Needs an explicit confirmation of which spelling the final deliverable uses, before any formula
   referencing this tab by name is written (a wrong guess breaks every cross-sheet reference to it,
   per `CLAUDE.md`'s own standing warning on this exact class of mistake).
2. **Does `Plant-wise Operating Statement`, renamed, satisfy the required `Plant wise` tab**, or
   does `Plant wise` need its own build reproducing the original source sheet's specific row/column
   shape (§3.5)? Not resolved by assumption.
3. **OQ-P2-02** (dormant profit centres) — unchanged, still open, affects report content for
   `Current month PL`/`Plant wise*`, not this pass's own findings.
4. **Whether any Trial 2/3/4 cell on the 11 target tabs genuinely references `Budget 26-27`**
   beyond the one known `PL INR ` Budget-comparison column (§7) — answered directly by §9's
   evidence from the actual workbooks, not by inference from Google-side documentation alone.
5. **Manual-input register** (spec §6.2) is traced (§6) but not yet formally built as the
   structured table spec §6.2 describes — a WF-6A design task, not resolved here.
6. **The two external-workbook links to an unrelated company's file (§9.4.1)** — not business
   logic, but a genuine artifact that must be actively stripped from the final deliverable; no
   owner decision needed to strip it, only confirmation that doing so is in scope for WF-6A (it is
   not currently named in the task's own §3 Budget-exclusion instruction, which is the only
   existing "must not carry forward" rule the task states explicitly).

---

## 11. Proposed final 11-tab workbook design (summary — not an implementation)

1. Reuse, with a one-string-constant rename each: `RAW TB` (no change), `PL INR ` (fix trailing
   space), `Current month PL` (fix casing), `Plant wise P&L` (fix hyphen→space).
2. Confirm, then reuse-or-rebuild: `Plant wise` (§3.5/§8 — pending owner confirmation of content
   equivalence to `Plant-wise Operating Statement`).
3. Build new, offline-first, with its own dedicated content-level test module from the start (the
   standing lesson of every prior first-time-tab phase — `mis-workbook-builder-inventory.md` §2.3's
   own written lesson, WF-5's own `tests/test_mis_wf5_workbook.py` as the template):
   `Mapping ` (incl. the `B29` manual cell, yellow-filled per the established convention), `PL `,
   `BS ` (both depend on `TB Current month` existing first), `TB Current month`/`TB Current
   month ` (name pending §10 item 1), `Plant wise Exp`.
4. Exclude `Budget 26-27` as a worksheet entirely from the merged output — a real code change to
   WF-4's existing unconditional `add_worksheet(BUDGET_SHEET)` call (§7.1), not merely an omission.
   Also strip the two external-workbook links found in every Trial workbook (§9.4.1) — confirm
   neither the merge step nor any copy-paste from a Trial workbook into the new build
   re-introduces them.
5. Only after all eleven tabs exist, named exactly, in one physical workbook: run the full
   WF-6B real-Excel-COM recalculation + pivot-refresh audit the task's own §8 requires — never
   before, and never claimed from a cached-value or structural check alone (the standing lesson of
   every WF-4/WF-5 real defect this project has already found: `phase-6-wf4-offline.md` §3/§9/§9.5/
   §10, `phase-7-wf5-offline.md`).

**This is Stage 1 only.** No implementation step above has been started.
