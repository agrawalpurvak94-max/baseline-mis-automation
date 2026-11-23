"""WF-4 output workbook builder -- EVERY numeric cell is a LIVE FORMULA (or, for the few genuinely
unavoidable POC-configured constants, a clearly labelled, yellow-highlighted value), never a
pasted number with no audit trail. This is a hard, explicit client requirement (not merely a
nice-to-have): "whatever tabs we create inside workbook, everything should be formula tracing,
client doesn't want a number, they want to trace it with calculation, formulas."

Mechanism (same two already proven in this project, never Excel COM -- CLAUDE.md records COM as
UNSUPPORTED in this environment):
  1. xlsxwriter `write_formula(row, col, formula, format, cached_value)` -- the EXACT mechanism
     services/mis_workbook_builder/mis_wf0_raw_tb.py already uses and that this project's own
     `validate()` convention re-verifies (formula text against a template, cached value
     re-evaluated from the OTHER written cells) -- used here for "RAW TB" / "Budget 26-27"
     (embedded source tabs, values only -- they ARE the source, nothing to trace further back to)
     and "Current Month PL" / "PL INR" (every data cell a SUMIFS / cell-reference formula).
  2. Direct OOXML pivot-cache/pivot-table authoring -- the SAME technique already proven in
     spike0/inject_pivots.py ("16 pivotTables and 5 caches survive an openpyxl round-trip with
     formula fidelity 100%", CLAUDE.md Sec.1) -- adapted here for WF-4's single Mapping Pivot
     (Main grouping > Grouping > GL rows; 21 value fields: SGNA/Manufacturing/R&D/TBL/diff/TOTAL +
     15 plant/unit columns), sourcing from "Current Month PL". A genuine, refreshable native Excel
     PivotTable -- never a SUMIFS/static substitute (the directive explicitly forbids that).

Embedded source tabs: "RAW TB" and "Budget 26-27" are written INTO the same output workbook
(values only, same column layout as the real input) so every downstream formula has something
real, in-workbook, to point at -- the client can click any Current Month PL or PL INR cell and
the formula bar shows exactly which RAW TB / Budget cells it sums, with no external file
dependency. This mirrors the project's own `PL`/`BS` tab pattern from WF-3 (D-056: live formulas
into a generated tab in the SAME output spreadsheet), extended to every tab this phase owns.

POC-configured constants (NOT formulas -- there is nothing in the input workbook to formula-trace
them to): the nine `wf4_*` parameters (manpower reclass, Sales Promotion IC, Inter-company Sales
USD, Meiji Sales, the AY13/22/27/33 adjustments). Each such cell is written as a plain value with
a yellow fill and an attached cell note naming the parameter, its source and its "Temporary POC
assumption" status -- the SAME disclosure convention already established for this exact situation
(docs/migration/phase-1-readiness.md OQ-P1-08: "expose them as parameters with provenance, render
their cells yellow with labels"). Writing a FAKE formula around a number that cannot actually be
traced would be dishonest; disclosing it plainly is the correct way to meet "no bare numbers".
"""
from __future__ import annotations

import datetime
import io
import re
import zipfile
from xml.sax.saxutils import quoteattr

import xlsxwriter

import mis_format_profile as fmtprofile

PHASE = "mis_wf4_reporting"


def describe() -> dict:
    return {
        "phase": PHASE,
        "contract_version": "1",
        "routes": ["POST /v1/phases/mis_wf4_reporting/build  body = JSON payload (facts, budget, "
                  "pl_inr results, RAW TB cells) -> .xlsx bytes (+ X-Workbook-Sha256)"],
        "notes": "Every numeric cell in every tab is a live formula (SUMIFS/cell-reference) or, "
                "for the nine disclosed POC-configured constants, a yellow-highlighted value with "
                "a cell note -- never a bare, untraceable number. Mapping Pivot is a genuine "
                "native Excel PivotTable, authored directly as OOXML (no Excel COM; the technique "
                "proven in spike0/inject_pivots.py), not a SUMIFS/static substitute. Stateless: "
                "SQL Server computes every value; this phase only renders them as formulas.",
    }


RAW_TB_SHEET = "RAW TB"
BUDGET_SHEET = "Budget 26-27"
# Fixed 2026-11-02 (WF-6A final-workbook forensics, docs/migration/final-workbook-forensics.md
# Sec.3.2/3.3): these two carried a pre-existing casing/trailing-space defect against the approved
# 11-tab deliverable's own exact names -- never caught before because no WF-4 test asserted the
# literal sheet-name string, only its content/formulas. Purely a string fix: no business value,
# formula, or cached number on either tab changes.
CMPL_SHEET = "Current month PL"
PLINR_SHEET = "PL INR "
PIVOT_SHEET = "Mapping Pivot"

RAW_TB_HEADER_ROW = 5          # matches the real input's own layout (1-indexed)
RAW_TB_FIRST_DATA_ROW = 6
RAW_TB_GL_COL = "D"
RAW_TB_SHORT_COL = "E"
RAW_TB_G_COL, RAW_TB_H_COL, RAW_TB_I_COL = "G", "H", "I"
RAW_TB_UNIT_FIRST_COL_IDX = 13   # N, 0-indexed (col 14 1-indexed)

BUDGET_HEADER_ROW = 2
BUDGET_FIRST_DATA_ROW = 3
BUDGET_IDENT_COL = "B"
BUDGET_PERIOD_COLS = list("CDEFGHIJKLMNOPQRS")   # C..S, 17 columns
YTD_MONTH_COLS = ["C", "D", "E", "G"]              # Apr, May, Jun, Jul (F=Q1 is skipped)

CMPL_HEADER = ["CoCd", "GL", "Short Text", "Main grouping", "Grouping",
              "SGNA", "Manufacturing", "R & D", "TBL", "diff", "TOTAL"]
CMPL_FIRST_DATA_ROW = 3          # title row 1, header row 2, data row 3+ (this project's own convention)

FUNCTION_UNITS = {
    # 2026-11-23 (OQ-P2-02 resolved by the owner: follow the client): the five units the Google config called dormant
    # (1120, 1150, 1460, 1715, 1799) are Manufacturing -- the client's G = SUM(L:S)+SUM(X:Y) covers every unit L..S.
    "MANUFACTURING": ["1410", "1120", "1130", "1150", "1460", "1700", "1715", "1799", "1170", "1180"],
    "SGNA": ["1000", "1010", "1900", "1910"],
    "RD": ["1510"],
}
RD_OVERRIDE_MAPPING = "R & D Expenses"
# Groupings the client puts 100% in SGNA on their Current month PL (F = SUM(L:Z), G = 0, H = 0 -- GL 6100100 and 6101120, read from their
# April-September 2026 workbooks); the engine split part of GL 6100100 into Manufacturing before 2026-11-23.
ALL_SGNA_MAPPINGS = {"Sales Promotlon"}

# GL-level function-split overrides (client feedback 2026-11-20, OBR-10/OBR-11/OBR-11B): the client
# hand-overrides the SGNA/Manufacturing/R&D split for these two specific GLs in their own "Current
# month PL" sheet every month, confirmed identical in their own April/May/June/July/August 2026
# leadership-presentation workbooks. The SQL truth (mis.usp_wf4_build_facts, ref.wf4_gl_function_
# override / V0028) applies the SAME move, so the formula written here and its cached value agree
# on real Excel recalculation. See docs/migration/wf4-wf5-function-reclass-obr10-obr11-fix.md.
GL_SGNA_TO_RD_OVERRIDE = {6101510}    # OBR-10: SGNA moves entirely to R&D; Manufacturing untouched
GL_FULL_TO_SGNA_OVERRIDE = {5501020}  # OBR-11/OBR-11B: Manufacturing AND R&D move entirely to SGNA

# Every amount in Current Month PL / PL INR is INR LAKHS (Google's own convention, wf4_logic.py
# line 21: "Amounts are INR lakhs (TB rupees / config.lakh_divisor)"; calc.wf4_fact's own columns
# are *_lakh). The embedded RAW TB tab holds RAW, un-lakhed rupees (it IS the source, unchanged).
# Every Current Month PL formula that sums RAW TB cells must therefore divide by this to match
# both the lakh-scaled cached value it carries and the business figure -- found live, 2026-10-28:
# the formulas were missing this division, computing 100000x too large on recalculation.
LAKH_DIVISOR = 100000


def _col_letter(idx0: int) -> str:
    """0-indexed column number -> Excel column letter."""
    n = idx0 + 1
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


# ============================================================================================
# 1. Embedded source tabs (values only -- these ARE the source)
# ============================================================================================

def _write_raw_tb(wb, fmt, raw_rows: list[dict], unit_order: list[str]):
    """raw_rows: [{row_no, gl, short_text, crcy, bal, debit, credit, units:{pos:amount}}].
    unit_order: the same plant/profit-centre code list used by Current Month PL -- found live,
    2026-10-28: row 5's unit columns (N onward) were left blank, while the real source workbook
    carries the plant code (e.g. 1410, 1120, ...) as each unit column's own header -- the embedded
    tab must reproduce that, not just the 6 identification columns."""
    ws = wb.add_worksheet(RAW_TB_SHEET)
    # Customer layout (feedback 2026-11-18 #2: "RAW TB is missing J K L M"): the client's own RAW TB columns, in order --
    # B Nature, C CoCd, D G/L acct, E Short Text, F Crcy, G Balance Carryforward, H Debit, I Credit, J Accumulated balance,
    # K Total, L Total from TB Current month, M Difference -- then one column per profit centre from N. Row 3 carries the
    # control totals the client's sheet has. Formulas are the client's own (K = G+H-I, M = J-K, Nature = BS below 2999999).
    ws.write_row(RAW_TB_HEADER_ROW - 1, 0, ["", "Nature", "CoCd", "G/L acct", "Short Text", "Crcy",
                                           "Balance Carryforward", "Debit rept.period", "Credit report per.",
                                           "Accumulated balance", "Total ", "Total from TB Current month", "Differnce "],
                 fmt["hdr"])
    for ui, code in enumerate(unit_order):
        col0 = RAW_TB_UNIT_FIRST_COL_IDX + ui
        try:
            ws.write_number(RAW_TB_HEADER_ROW - 1, col0, int(code), fmt["hdr"])
        except (TypeError, ValueError):
            ws.write_string(RAW_TB_HEADER_ROW - 1, col0, str(code), fmt["hdr"])
    last_row = max([r["row_no"] for r in raw_rows] or [RAW_TB_FIRST_DATA_ROW])
    tot = {c: 0.0 for c in "GHIJKLM"}
    for r in raw_rows:
        row0 = r["row_no"] - 1
        rn = r["row_no"]
        bal, deb, cre = float(r["bal"]), float(r["debit"]), float(r["credit"])
        acc = bal + deb - cre                       # SAP "Accumulated balance" = carry-forward + debit - credit
        ws.write_formula(row0, 1, f'=IF(D{rn}<2999999,"BS","PL")', None, "BS" if int(r["gl"]) < 2999999 else "PL")
        ws.write_number(row0, 2, int(r.get("cocd") or 1000))
        ws.write_number(row0, 3, r["gl"])
        ws.write_string(row0, 4, r.get("short_text") or "")
        ws.write_string(row0, 5, r.get("crcy") or "INR")
        ws.write_number(row0, 6, bal, fmt["money"])
        ws.write_number(row0, 7, deb, fmt["money"])
        ws.write_number(row0, 8, cre, fmt["money"])
        ws.write_number(row0, 9, acc, fmt["money"])
        ws.write_formula(row0, 10, f"=+G{rn}+H{rn}-I{rn}", fmt["money"], acc)
        ws.write_formula(row0, 11, f"=+G{rn}+H{rn}-I{rn}", fmt["money"], acc)
        ws.write_formula(row0, 12, f"=J{rn}-K{rn}", fmt["money"], 0.0)
        for c, v in zip("GHIJKLM", (bal, deb, cre, acc, acc, acc, 0.0)):
            tot[c] += v
        for pos, amt in (r.get("units") or {}).items():
            ws.write_number(row0, RAW_TB_UNIT_FIRST_COL_IDX + int(pos) - 1, float(amt), fmt["money"])
    ws.write_string(2, 4, "TRIAL BALANCE ")
    for ci, c in enumerate("GHIJKLM"):
        ws.write_formula(2, 6 + ci, f"=SUM({c}{RAW_TB_FIRST_DATA_ROW}:{c}{last_row})", fmt["money"], tot[c])
    ws.freeze_panes(RAW_TB_HEADER_ROW, 0)
    return ws


BUDGET_MONTH_COLS = (3, 4, 5, 7, 8, 9, 11, 12, 13, 15, 16, 17)   # C D E | G H I | K L M | O P Q (1-indexed); F/J/N/R are quarters
# Lines the client leaves visible although they are zero in every month (read from their own Budget file and all six MIS
# workbooks, 2026-11-23): FE Revaluation loss (it feeds PL INR 'FE') and Minority Interest. Matched on label, not row number.
BUDGET_ALWAYS_VISIBLE = {"fe revaluation loss", "minority lnterest", "minority interest"}


def budget_hidden_rows(budget_cells: list[dict], current_k: int | None) -> list[int]:
    """1-indexed Budget rows to hide (client feedback 2026-11-23, item 3: 'engine should hide the rows the input file has hidden').
    The staged copy of the upload carries values only, never its hidden flags, so the flags are re-derived by the rule the client's
    own workbooks follow -- checked against their Budget file and all six MIS workbooks (April-September 2026, every row):

      a row is hidden when it is a number line (it has numeric month cells), EVERY month from April up to the reporting month is zero,
      and it is not one of the two lines the client keeps visible although zero (BUDGET_ALWAYS_VISIBLE).

    Section headers (no numbers) are never hidden. A line that gains a value in a month up to the reporting month is shown from that
    month -- exactly what the client does with 'R & D Income - IC - Med Plc' (row 30), hidden in April-June and visible from July.
    current_k = fiscal month index of the reporting month (April = 0); None = judge on the whole year."""
    last = len(BUDGET_MONTH_COLS) - 1 if current_k is None else max(0, min(int(current_k), len(BUDGET_MONTH_COLS) - 1))
    elapsed = set(BUDGET_MONTH_COLS[: last + 1])
    values, label = {}, {}
    for cell in budget_cells or []:
        r, c, v = int(cell["r"]), int(cell["c"]), cell.get("v")
        if r < 3:
            continue
        if c == 2:
            label[r] = str(v).strip().casefold() if v is not None else ""
        elif c in BUDGET_MONTH_COLS:
            try:
                values.setdefault(r, {})[c] = float(str(v).strip().replace(",", ""))
            except (TypeError, ValueError):
                pass
    hidden = []
    for r, by_col in sorted(values.items()):
        if not label.get(r) or label[r] in BUDGET_ALWAYS_VISIBLE:     # an unlabelled row is spacing, never a hidden line
            continue
        if all(abs(by_col.get(c, 0.0)) < 1e-9 for c in elapsed):
            hidden.append(r)
    return hidden


def apply_budget_format(ws, budget_format: dict, budget_cells: list[dict], current_k: int | None) -> str:
    """Make the Budget tab follow the UPLOADED sheet's own formatting (client, 2026-11-23: "the upload file is the holy grail of truth").
    `budget_format` is what the Finance UI read from the upload when the run started (tools/mis_tester_ui/budget_format.py -> ctl.budget_sheet_format):
      {"hidden_rows": [..], "row_heights": {"1": 15.75}, "cols": [{"min":1,"max":1,"width":9,"hidden":false,"level":0}], "tab_rgb": "RRGGBB"|null}
    Hidden rows are exactly the upload's. Without a captured format (older runs) the zero-row rule `budget_hidden_rows` is the fallback.
    Returns "upload" or "rule" -- which of the two decided the hidden rows."""
    fmtj = budget_format if isinstance(budget_format, dict) else {}
    has_flags = isinstance(fmtj.get("hidden_rows"), list)
    hide = [int(r) - 1 for r in fmtj["hidden_rows"]] if has_flags else [r - 1 for r in budget_hidden_rows(budget_cells, current_k)]
    if hasattr(type(ws), "force_hidden_rows"):
        ws.force_hidden_rows(hide)
    else:                                       # plain worksheet (no customer profile registered)
        for r0 in hide:
            ws.set_row(r0, None, None, {"hidden": True})
    if has_flags:
        for r, h in (fmtj.get("row_heights") or {}).items():
            if hasattr(type(ws), "force_row"):
                ws.force_row(int(r) - 1, height=float(h))
            else:
                ws.set_row(int(r) - 1, float(h))
        for spec in fmtj.get("cols") or []:
            for c in range(int(spec["min"]), min(int(spec["max"]), 40) + 1):      # the sheet uses A..U; the tail 22..16384 is just the default
                if hasattr(type(ws), "force_col"):
                    ws.force_col(c - 1, width=float(spec["width"]) if spec.get("width") is not None else None,
                                 level=int(spec.get("level") or 0), hidden=bool(spec.get("hidden")))
        if fmtj.get("tab_rgb"):
            ws.set_tab_color("#" + str(fmtj["tab_rgb"]).lstrip("#"))
    return "upload" if has_flags else "rule"


_BORDER = {"thin": 1, "medium": 2, "dashed": 3, "dotted": 4, "thick": 5, "double": 6, "hair": 7, "mediumDashed": 8, "dashDot": 9,
           "mediumDashDot": 10, "dashDotDot": 11, "mediumDashDotDot": 12, "slantDashDot": 13}


def _xlsxwriter_format(wb, st: dict):
    """One captured cell style (tools/mis_tester_ui/budget_format.py) -> an xlsxwriter format."""
    f = {}
    font = st.get("font") or {}
    if font.get("name"):
        f["font_name"] = font["name"]
    if font.get("size"):
        f["font_size"] = font["size"]
    for k, key in (("bold", "bold"), ("italic", "italic"), ("underline", "underline")):
        if font.get(k):
            f[key] = 1
    if font.get("color"):
        f["font_color"] = "#" + font["color"]
    if st.get("fill"):
        f["bg_color"] = "#" + st["fill"]
        f["pattern"] = 1
    if st.get("numfmt") and st["numfmt"] != "General":
        f["num_format"] = st["numfmt"]
    for side in ("left", "right", "top", "bottom"):
        b = (st.get("border") or {}).get(side)
        if b in _BORDER:
            f[side] = _BORDER[b]
    al = st.get("align") or {}
    h = {"center": "center", "left": "left", "right": "right", "centerContinuous": "center_across", "fill": "fill", "justify": "justify"}.get(al.get("h"))
    if h:
        f["align"] = h
    v = {"center": "vcenter", "top": "top", "bottom": "bottom", "justify": "vjustify"}.get(al.get("v"))
    if v:
        f["valign"] = v
    if al.get("wrap"):
        f["text_wrap"] = 1
    if al.get("indent"):
        f["indent"] = al["indent"]
    return wb.add_format(f)


def _write_budget_exact(wb, ws, budget_cells: list[dict], budget_format: dict) -> None:
    """The Budget tab as the uploaded sheet: every cell with the upload's own font / fill / number format / borders / alignment, and its own formulas
    (e.g. F3 = SUM(C3:E3)) with the staged value as the cached result; cells outside the staged A..S region (e.g. column U) from the capture."""
    styles = budget_format["styles"]
    cell_styles = budget_format["cell_styles"]
    formulas = budget_format.get("formulas") or {}
    cache: dict[int, object] = {}

    def fmt_of(r1: int, c1: int):
        idx = cell_styles.get(f"{r1},{c1}")
        if idx is None:
            return None
        if idx not in cache:
            cache[idx] = _xlsxwriter_format(wb, styles[idx])
        return cache[idx]

    staged = {}
    for cell in budget_cells:
        raw = cell["v"]
        s = str(raw).strip() if raw is not None else ""
        try:
            val = float(s.replace(",", ""))
        except (TypeError, ValueError):
            val = s
        staged[(int(cell["r"]), int(cell["c"]))] = val
    done = set()
    for (r1, c1), val in staged.items():
        done.add((r1, c1))
        f = formulas.get(f"{r1},{c1}")
        ws.write_exact(r1 - 1, c1 - 1, val, fmt_of(r1, c1), formula=f if (f and isinstance(val, float)) else None)
    for key in cell_styles:                                    # styled cells that carry no value (borders / fills)
        r1, c1 = (int(x) for x in key.split(","))
        if (r1, c1) not in done:
            done.add((r1, c1))
            ws.write_exact(r1 - 1, c1 - 1, None, fmt_of(r1, c1))
    for e in budget_format.get("extra_cells") or []:           # outside the staged region
        r1, c1 = int(e["r"]), int(e["c"])
        ws.write_exact(r1 - 1, c1 - 1, e.get("v"), fmt_of(r1, c1), formula=e.get("f"))
    ws.claim_all_cells()


def _write_budget(wb, fmt, budget_rows: list[dict], budget_cells: list[dict] | None = None, current_k: int | None = None,
                  budget_format: dict | None = None):
    """budget_rows: [{row_no, label, values:[17 floats/None in C..S order]}].

    budget_cells (customer feedback 2026-11-18 #7, "Budget should be a copy paste from the upload sheet"): when given --
    [{r, c, v}] = every cell of the UPLOADED Budget sheet exactly as staged (1-indexed row/column, text as read) -- the tab is
    that sheet pasted back, nothing derived: same positions, same labels, same figures. Numbers are written as numbers, the
    rest as text. budget_rows is then ignored (it carried no labels at all)."""
    ws = wb.add_worksheet(BUDGET_SHEET)
    # Client feedback (2026-11-20): "do same as our budget file -- all amount decimal to be hidden" -- the client's
    # own budget workbook carries whole-number amounts; use the integer accounting format here, not the 4dp one
    # every other sheet's SUMIFS-driven money cells use.
    money_fmt = fmt.get("money_int") or fmt["money"]
    exact = bool(budget_cells and isinstance(budget_format, dict) and budget_format.get("styles") and budget_format.get("cell_styles")
                 and hasattr(type(ws), "write_exact"))
    if budget_cells and exact:
        _write_budget_exact(wb, ws, budget_cells, budget_format)
        ws.budget_format_source = apply_budget_format(ws, budget_format, budget_cells, current_k)
        return ws
    if budget_cells:
        for cell in budget_cells:
            r0, c0, v = int(cell["r"]) - 1, int(cell["c"]) - 1, cell["v"]
            s = str(v).strip() if v is not None else ""
            try:
                # The uploaded cell may carry thousands separators ("1,234.56") -- strip them before the numeric
                # parse so a formatted number does not fall through to write_string as raw, uncleaned text (client
                # feedback: "all line are not coming properly").
                ws.write_number(r0, c0, float(s.replace(",", "")), money_fmt)
            except (TypeError, ValueError):
                ws.write_string(r0, c0, s)
        ws.freeze_panes(BUDGET_HEADER_ROW, 0)
        ws.budget_format_source = apply_budget_format(ws, budget_format or {}, budget_cells, current_k)
        return ws
    fmtprofile.apply_standard_columns(ws, label_col_idx=1, spacer_col_idx=0,
                                      data_col_start=2, data_col_end=18)
    ws.write_row(BUDGET_HEADER_ROW - 1, 1, ["Partiulars"] + [
        "Apr'26", "May'26", "Jun'26", "Q1", "Jul'26", "Aug'26", "Sep'26", "Q2",
        "Oct'26", "Nov'26", "Dec'26", "Q3", "Jan'27", "Feb'27", "Mar'27", "Q4", "FY2026-27",
    ], fmt["hdr"])
    for r in budget_rows:
        row0 = r["row_no"] - 1
        ws.write_string(row0, 1, r.get("label") or "")
        for i, v in enumerate(r.get("values") or []):
            if v is None or v == "":
                continue
            s = str(v).strip()
            try:
                ws.write_number(row0, 2 + i, float(s.replace(",", "")), money_fmt)
            except (TypeError, ValueError):
                ws.write_string(row0, 2 + i, s)
    ws.freeze_panes(BUDGET_HEADER_ROW, 0)
    return ws


# ============================================================================================
# 2. Current Month PL -- every TBL/SGNA/Manufacturing/R&D/unit/TOTAL/diff cell is a SUMIFS
#    formula into the embedded RAW TB tab, keyed on GL. Classification columns (Main grouping/
#    Grouping) are STATIC (D-056 precedent: classification is never a formula, only the amount
#    columns are) -- they come from the already-computed, SQL-verified BS_PL_WORKBOOK mapping.
# ============================================================================================

def _range(col: str) -> str:
    """A full-column range on the embedded RAW TB sheet, ALWAYS sheet-qualified -- found live,
    2026-10-28: an earlier version of this helper omitted the `'RAW TB'!` prefix, so every SUMIFS
    built from it searched the CURRENT sheet (Current Month PL) instead, where column D holds text
    ("Main grouping"), never a GL number -- every amount formula evaluated to 0 the moment Excel
    actually recalculated it, though the cached value (set independently from SQL truth) looked
    correct to every check that never triggered a real recalculation."""
    return f"'{RAW_TB_SHEET}'!${col}${RAW_TB_FIRST_DATA_ROW}:${col}$1048576"


def _write_current_month_pl(wb, fmt, facts: list[dict], unit_order: list[str], raw_rows: list[dict] | None = None):
    """facts: [{gl, cocd, short_text, op_main, op_mapping, sgna, manufacturing, rd, tbl, diff,
    total, units:{code: amount}}] -- values are the SQL-computed truth, used as cached values;
    every cell is written as a formula that independently re-derives the same number from the
    embedded RAW TB tab."""
    ws = wb.add_worksheet(CMPL_SHEET)
    # Short Text is the GL's own name from the RAW TB (customer sheet shows it in column C); facts do not carry it.
    st_by_gl = {int(r["gl"]): (r.get("short_text") or "") for r in (raw_rows or [])}
    ws.write_row(1, 0, CMPL_HEADER + list(unit_order), fmt["hdr"])
    mfg_cols = [_col_letter(RAW_TB_UNIT_FIRST_COL_IDX + unit_order.index(c)) for c in FUNCTION_UNITS["MANUFACTURING"] if c in unit_order]
    sgna_cols = [_col_letter(RAW_TB_UNIT_FIRST_COL_IDX + unit_order.index(c)) for c in FUNCTION_UNITS["SGNA"] if c in unit_order]
    rd_cols = [_col_letter(RAW_TB_UNIT_FIRST_COL_IDX + unit_order.index(c)) for c in FUNCTION_UNITS["RD"] if c in unit_order]
    all_unit_cols = [_col_letter(RAW_TB_UNIT_FIRST_COL_IDX + i) for i in range(len(unit_order))]

    for i, f in enumerate(facts):
        r0 = CMPL_FIRST_DATA_ROW - 1 + i
        rn = r0 + 1
        gl_cell = f"$B${rn}"
        ws.write_number(r0, 0, int(f["cocd"]))
        ws.write_number(r0, 1, int(f["gl"]))
        ws.write_string(r0, 2, f.get("short_text") or st_by_gl.get(int(f["gl"]), ""))
        ws.write_string(r0, 3, f["op_main"])             # STATIC classification (D-056 precedent)
        ws.write_string(r0, 4, f["op_mapping"])          # STATIC classification

        is_opex = f["op_main"] == "Expenses"
        is_rd_override = is_opex and f["op_mapping"] == RD_OVERRIDE_MAPPING
        is_all_sgna = is_opex and f["op_mapping"].strip() in ALL_SGNA_MAPPINGS

        def unit_sum_formula(cols):
            if not cols:
                return "0"
            parts = [f"SUMIFS({_range(c)},{_range(RAW_TB_GL_COL)},{gl_cell})" for c in cols]
            return "+".join(parts)

        is_gl_sgna_to_rd = is_opex and int(f["gl"]) in GL_SGNA_TO_RD_OVERRIDE
        is_gl_full_to_sgna = is_opex and int(f["gl"]) in GL_FULL_TO_SGNA_OVERRIDE

        if not is_opex:
            ws.write_number(r0, 5, 0.0)
            ws.write_number(r0, 6, 0.0)
            ws.write_number(r0, 7, 0.0)
        elif is_rd_override:
            ws.write_number(r0, 5, 0.0)
            ws.write_number(r0, 6, 0.0)
            ws.write_formula(r0, 7, f"=({unit_sum_formula(mfg_cols + sgna_cols + rd_cols)})/{LAKH_DIVISOR}", fmt["money"],
                            round(f["sgna"] + f["manufacturing"] + f["rd"], 6))
        elif is_all_sgna or is_gl_full_to_sgna:
            # Sales Promotion (client rule) / OBR-11: every unit lands in SGNA (client Current month PL!F=SUM(L:Z), G=0, H=0)
            ws.write_formula(r0, 5, f"=({unit_sum_formula(mfg_cols + sgna_cols + rd_cols)})/{LAKH_DIVISOR}", fmt["money"],
                            round(f["sgna"] + f["manufacturing"] + f["rd"], 6))
            ws.write_number(r0, 6, 0.0)
            ws.write_number(r0, 7, 0.0)
        elif is_gl_sgna_to_rd:
            # OBR-10: SGNA moves entirely to R&D; Manufacturing untouched (client Current month PL!F=SUM(T:W)*0, H=Z+SUM(T:W))
            ws.write_number(r0, 5, 0.0)
            ws.write_formula(r0, 6, f"=({unit_sum_formula(mfg_cols)})/{LAKH_DIVISOR}", fmt["money"], round(f["manufacturing"], 6))
            ws.write_formula(r0, 7, f"=({unit_sum_formula(rd_cols + sgna_cols)})/{LAKH_DIVISOR}", fmt["money"], round(f["rd"], 6))
        else:
            ws.write_formula(r0, 5, f"=({unit_sum_formula(sgna_cols)})/{LAKH_DIVISOR}", fmt["money"], round(f["sgna"], 6))
            ws.write_formula(r0, 6, f"=({unit_sum_formula(mfg_cols)})/{LAKH_DIVISOR}", fmt["money"], round(f["manufacturing"], 6))
            ws.write_formula(r0, 7, f"=({unit_sum_formula(rd_cols)})/{LAKH_DIVISOR}", fmt["money"], round(f["rd"], 6))

        tbl_formula = ("=(" + "+".join([f"SUMIFS({_range(RAW_TB_G_COL)},{_range(RAW_TB_GL_COL)},{gl_cell})",
                                        f"SUMIFS({_range(RAW_TB_H_COL)},{_range(RAW_TB_GL_COL)},{gl_cell})",
                                        f"-SUMIFS({_range(RAW_TB_I_COL)},{_range(RAW_TB_GL_COL)},{gl_cell})"])
                       + f")/{LAKH_DIVISOR}")
        ws.write_formula(r0, 8, tbl_formula, fmt["money"], round(f["tbl"], 6))      # I: TBL (lakh)
        ws.write_formula(r0, 10, f"=SUM(${_col_letter(11)}{rn}:${_col_letter(10 + len(unit_order))}{rn})",
                        fmt["money"], round(f["total"], 6))                        # K: TOTAL (already-lakh units; written below)
        ws.write_formula(r0, 9, f"=$I{rn}-$K{rn}", fmt["money"], round(f["diff"], 6))   # J: diff (both sides already lakh)

        for ui, code in enumerate(unit_order):
            col0 = 11 + ui
            raw_col = all_unit_cols[ui]
            amt = (f.get("units") or {}).get(code, 0.0)
            ws.write_formula(r0, col0, f"=SUMIFS({_range(raw_col)},{_range(RAW_TB_GL_COL)},{gl_cell})/{LAKH_DIVISOR}",
                            fmt["money"], round(amt, 6))

    ws.freeze_panes(2, 2)
    ws.set_column(0, 0, 8), ws.set_column(1, 1, 10), ws.set_column(2, 2, 24)
    ws.set_column(3, 4, 22), ws.set_column(5, 10, 13), ws.set_column(11, 10 + len(unit_order), 11)
    return ws, len(facts)


# ============================================================================================
# 3. PL INR -- component DETAIL lines = SUMIFS/SUMIF into Current Month PL; hardcode-only lines
#    = a disclosed, yellow-highlighted POC value (never a fabricated formula); subtotals/KPIs =
#    cell-reference formulas over sibling PL INR rows; budget = a direct cell reference into the
#    embedded Budget tab per the deterministic crosswalk (or a literal 0 / "N/A" exactly matching
#    the client's own convention for an unlinked / ambiguous line -- never silently computed).
# ============================================================================================

def _cmpl_amount_col_for_function(fn: str) -> str:
    return {"TBL": "I", "SGNA": "F", "MANUFACTURING": "G", "RD": "H"}[fn]


def _component_formula(comp: dict, facts: list[dict]) -> str:
    """Found live, 2026-10-28 (owner review): the prior version of this helper matched component
    rows in Current Month PL by (Main grouping, Grouping) TEXT -- fragile, since this project's own
    source literals carry verbatim typos (`Sales Promotlon`, `Manfacturing `, ...) and a label
    written into Current Month PL diverging by even one character from the component config's
    label would silently return 0 for that component on real recalculation, with the cached value
    (set independently by SQL) still looking correct to every check that never recalculates. GL is
    the one unambiguous, typo-proof key every row already carries, so this joins on GL instead --
    `SUM(SUMIF(gl_range, {gl1,gl2,...}, amount_range))` is a standard Excel pattern that needs no
    array/CSE entry and stays a live, traceable formula (never a pasted number).

    Matches on `f["section"]`, NOT `f["op_main"]`: a PL INR component's `section` is the WF-4
    report section (D-062, e.g. "Operating Expenses", from `ref.section_map`/`calc.wf4_fact.section`)
    -- a different vocabulary from `op_main` (the raw BS_PL "Main grouping", e.g. "Expenses"). The
    two were conflated here before 2026-10-28 (comparing a component's section directly against
    op_main), so this join never matched anything on a real recalculation."""
    col = _cmpl_amount_col_for_function(comp["function"])
    rng = f"'{CMPL_SHEET}'!${col}$3:${col}$1048576"
    gl_rng = f"'{CMPL_SHEET}'!$B$3:$B$1048576"
    gls = sorted({
        int(f["gl"]) for f in facts
        if f["section"] == comp["section"]
        and (comp["mapping"] == "*" or f["op_mapping"] == comp["mapping"])
    })
    if not gls:
        return "0"
    gl_array = "{" + ",".join(str(g) for g in gls) + "}"
    return f"SUM(SUMIF({gl_rng},{gl_array},{rng}))"


def _write_pl_inr(wb, fmt, lines: list[dict], line_defs_by_key: dict, row_of: dict,
                  crosswalk_by_key: dict, poc_hardcodes: dict, facts: list[dict],
                  include_budget: bool = True, external_primary_cells: dict[str, str] | None = None,
                  monthly_history: dict | None = None, fiscal_year_periods: list[str] | None = None,
                  current_period: str | None = None):
    """lines: the 58 calc.wf4_pl_inr_result rows (line_key, actual_lakh, budget_lakh,
    variance_lakh, budget_status). line_defs_by_key: ref.wf4_pl_inr_line rows (label, row_type,
    section, subsection, zero_line, hardcode_key, formula, components, adjustments, sum_keys).
    row_of: {line_key: 1-indexed data row in this sheet}, pre-assigned so subtotal/KPI/variance
    formulas can reference siblings by row number.

    include_budget=False (added 2026-11-02 for WF-6A, docs/migration/final-workbook-forensics.md
    Sec.7): drops the Budget/Variance/Budget-status columns entirely -- the final 11-tab customer
    deliverable excludes `Budget 26-27` as a worksheet AND as a concept (spec: "must not appear...
    as a formula dependency"), and the forensic report's own cell-by-cell inspection of all 125
    Budget-referencing formulas confirmed every one is this tab's own Budget-comparison column,
    with no OTHER required calculation depending on it -- so the correct fix here is "this column
    goes away", never "re-source it from somewhere else". Default stays True so WF-4's own existing
    standalone route/tests are completely unaffected -- this is an additive, opt-in parameter.

    external_primary_cells (added 2026-11-03, WF-6A continuation): {hardcode_key: full cell
    reference string, e.g. "'Mapping '!$B$29"} -- for a hardcode_key whose ONE authoritative cell
    lives on a DIFFERENT sheet in the same merged workbook (not a sibling PL INR line, which
    `primary_cell_of_hardcode` below already covers). Closes the one open item the prior WF-6A
    session's own `Mapping!B29` determination left standing: `manpower_reclass_lakh` had no
    primary cell anywhere until `Mapping ` was built; now that it exists in the same final
    workbook, the `mfg_manpower`/`sga_manpower` adjustments reference `'Mapping '!$B$29` by
    formula instead of re-embedding the literal 1010 a second time -- the SAME "do not duplicate
    a hardcoded input" rule `sales_promotion_ic_lakh`'s own fix already applied, extended to a
    cross-SHEET primary cell rather than only a same-sheet one. Default None (and the standalone
    WF-4 route never passes it) leaves the literal-embed behaviour completely unchanged when
    `Mapping ` does not exist in the workbook being built.

    monthly_history / fiscal_year_periods / current_period (added 2026-11-05, board-workbook
    enhancement): when all three are supplied, appends the financial-year-progressive monthly
    Actual/Budget grid + quarterly summaries via `_write_pl_inr_monthly_grid` (see its own
    docstring) -- written to the RIGHT of this function's own B/C/D/E columns, after every row
    here is already in place, so it cannot change any existing cell. Default None on all three
    (every pre-existing caller) leaves this sheet completely unchanged."""
    external_primary_cells = external_primary_cells or {}
    ws = wb.add_worksheet(PLINR_SHEET)
    header = ["Line", "Actual (INR lakh)"]
    if include_budget:
        header += ["Budget (INR lakh)", "Variance (INR lakh)", "Budget status"]
    ws.write_row(1, 0, header, fmt["hdr"])

    # Reverse lookup: which OTHER line already renders a given hardcode_key as its own primary,
    # yellow-highlighted POC cell (ld["hardcode_key"] set, no components) -- found 2026-11-02 while
    # resolving the user's WF-6A Decision 1 (Mapping!B29 vs manpower_reclass_lakh): an adjustment
    # whose hardcode_key ALREADY has such a primary cell elsewhere must reference that cell by
    # formula, never re-embed the same literal as a second, duplicate hardcoded constant (spec
    # Sec.4.5 rule: "Do not duplicate input values as hardcoded constants elsewhere in the
    # workbook"). `sales_promotion_ic_lakh` already had exactly this duplication (its own primary
    # cell on line `sga_sales_promo_ic`, AND a second literal embed in the `sga_sales_promo`
    # adjustment) -- fixed generically here, not by special-casing the key name. `manpower_reclass_
    # lakh` has NO primary cell yet (that is the new `Mapping!B29` cell, not built in this pass --
    # see the WF-6A phase report's open items) so it is deliberately left as a literal embed below,
    # not silently worked around.
    primary_cell_of_hardcode = {
        ld["hardcode_key"]: lk for lk, ld in line_defs_by_key.items()
        if ld.get("hardcode_key") and not ld.get("components")
    }

    for l in lines:
        ld = line_defs_by_key[l["line_key"]]
        r0 = row_of[l["line_key"]] - 1
        rn = r0 + 1
        ws.write_string(r0, 0, ld["label"])

        # ---- ACTUAL ----
        if ld["row_type"] in ("SECTION_HEADER", "SPACER"):
            pass
        elif ld["zero_line"]:
            ws.write_number(r0, 1, 0.0)
        elif ld["hardcode_key"] and not ld["components"]:
            p = poc_hardcodes[ld["hardcode_key"]]
            ws.write_number(r0, 1, float(p["value"]), fmt["poc"])
            ws.write_comment(r0, 1, f"POC-configured value (not derived from any sheet): {p['label']}. "
                                    f"Source: {p['source']}. {p['status']}", {"width": 320, "height": 140})
        elif ld["row_type"] == "DETAIL" and (ld["components"] or ld.get("adjustments")):
            # `or ld.get("adjustments")` -- found live via real Excel recalculation, 2026-10-28: a
            # DETAIL line defined ONLY by adjustments (no components, no hardcode_key -- e.g.
            # "Extraordinary Expenses" = adj_ay27_residual_lakh + adj_ay33_lakh) matched NONE of
            # this function's branches, so its Actual cell was left entirely BLANK. Excel treats a
            # blank cell as 0 in arithmetic, so every downstream formula referencing it (here, the
            # PBT KPI) silently computed with 0 instead of the line's real ~18.59 lakh value -- a
            # real, wrong PBT/PAT/Net PAT on recalculation, invisible to any check that only reads
            # the (correctly SQL-sourced) cached value of the blank cell itself.
            sign = "-" if ld["section_sign"] == -1 else ""
            comp_sum = "+".join(_component_formula(c, facts) for c in ld["components"]) or "0"
            adj_terms = []
            for a in ld.get("adjustments", []):
                op = "+" if a["op"] == "add" else "-"
                if a.get("hardcode_key"):
                    hk = a["hardcode_key"]
                    external_ref = external_primary_cells.get(hk)
                    primary_key = primary_cell_of_hardcode.get(hk)
                    if external_ref is not None:
                        adj_terms.append(f"{op}{external_ref}")
                    elif primary_key is not None and primary_key != l["line_key"]:
                        adj_terms.append(f"{op}$B${row_of[primary_key]}")
                    else:
                        adj_terms.append(f"{op}{float(poc_hardcodes[hk]['value'])}")
                else:
                    adj_terms.append(f"{op}$B${row_of[a['ref_line_key']]}")
            formula = f"={sign}({comp_sum})" + "".join(adj_terms)
            ws.write_formula(r0, 1, formula, fmt["money_actual"], round(l["actual_lakh"] or 0, 4))
        elif ld["row_type"] == "SUBTOTAL":
            parts = [f"$B${row_of[k]}" for k in ld["sum_keys"]]
            ws.write_formula(r0, 1, "=" + "+".join(parts), fmt["subtotal_actual"], round(l["actual_lakh"] or 0, 4))
        elif ld["row_type"] == "KPI":
            formula = _kpi_formula(ld["formula"], row_of, col="B")
            ws.write_formula(r0, 1, formula, fmt["subtotal_actual"], round(l["actual_lakh"] or 0, 4))

        # ---- BUDGET / VARIANCE / STATUS (dropped entirely when include_budget=False) ----
        if not include_budget:
            continue
        xe = crosswalk_by_key.get(l["line_key"])
        if ld["row_type"] in ("SECTION_HEADER", "SPACER"):
            pass
        elif ld["row_type"] == "DETAIL" and xe:
            if xe["status"] == "AMBIGUOUS_PENDING_CLIENT":
                ws.write_string(r0, 2, "N/A")
            else:
                terms = []
                for br in xe["budget_rows"]:
                    for mc in YTD_MONTH_COLS:
                        terms.append(f"'{BUDGET_SHEET}'!${mc}${br}")
                ws.write_formula(r0, 2, "=" + "+".join(terms), fmt["money"], round(l["budget_lakh"] or 0, 4))
        elif ld["row_type"] == "DETAIL":
            ws.write_number(r0, 2, 0.0)
        elif ld["row_type"] == "SUBTOTAL":
            parts = [f"$C${row_of[k]}" for k in ld["sum_keys"]]
            if l["budget_lakh"] is None:
                ws.write_string(r0, 2, "N/A")
            else:
                # N(...) before IFERROR -- found live via real Excel recalculation, 2026-10-28: a
                # sibling budget cell can hold the literal TEXT "N/A" (an ambiguous crosswalk
                # line), and merely referencing that cell is not itself an Excel error, so a bare
                # `IFERROR($C$n,0)` passes "N/A" straight through; the `+` that then adds it to the
                # next term raises #VALUE! OUTSIDE any IFERROR, which this formula shape never
                # caught -- and that error then cascaded through EBITDA/EBIT/PBT/PAT as a real
                # (wrong) number once a downstream IFERROR swallowed it. N() coerces non-numeric
                # text straight to 0 (no error to catch), and still lets a genuine propagated error
                # reach the IFERROR, so both cases degrade to 0 correctly.
                ws.write_formula(r0, 2, "=" + "+".join(f"IFERROR(N({p}),0)" for p in parts), fmt["subtotal"], round(l["budget_lakh"] or 0, 4))
        elif ld["row_type"] == "KPI":
            if l["budget_lakh"] is None:
                ws.write_string(r0, 2, "N/A")
            else:
                formula = _kpi_formula(ld["formula"], row_of, col="C", wrap_iferror=True)
                ws.write_formula(r0, 2, formula, fmt["subtotal"], round(l["budget_lakh"] or 0, 4))

        # ---- VARIANCE ----
        if ld["row_type"] not in ("SECTION_HEADER", "SPACER") and l.get("variance_lakh") is not None:
            ws.write_formula(r0, 3, f"=IFERROR($B${rn}-$C${rn},\"N/A\")", fmt["money"], round(l["variance_lakh"], 4))
        elif ld["row_type"] not in ("SECTION_HEADER", "SPACER"):
            ws.write_string(r0, 3, "N/A")

        if l.get("budget_status"):
            ws.write_string(r0, 4, l["budget_status"])

    if monthly_history is not None and fiscal_year_periods and current_period:
        _write_pl_inr_monthly_grid(ws, fmt, row_of, line_defs_by_key, lines,
                                   monthly_history, fiscal_year_periods, current_period)

    ws.freeze_panes(2, 1)
    ws.set_column(0, 0, 40), ws.set_column(1, 4, 18)
    return ws


def _month_short_label(period: str) -> str:
    """'2026-04' -> \"Apr'26\" -- the reference workbook's own header convention ('PL INR '!C3/D3,
    e.g. \"Budget-April'26\"/\"Actuals -    April'26\"), shortened for a plain column header."""
    y, m = period.split("-")
    return f"{_MONTH_ABBR[int(m)]}'{y[-2:]}"


_MONTH_ABBR = {1: "Jan", 2: "Feb", 3: "Mar", 4: "Apr", 5: "May", 6: "Jun",
              7: "Jul", 8: "Aug", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Dec"}

# Indian financial year quarters -- CLAUDE.md's own settled business rule (Q1 Apr-Jun ... Q4 Jan-Mar).
_FY_QUARTERS = [("Q1", (4, 5, 6)), ("Q2", (7, 8, 9)), ("Q3", (10, 11, 12)), ("Q4", (1, 2, 3))]


def _period_quarter_layout(fiscal_year_periods: list[str], start_col_idx0: int) -> dict:
    """Column-layout assignment SHARED between `_write_pl_inr_monthly_grid` and `_write_pl_usd` --
    extracted so PL USD's own formulas can reference `'PL INR '!<col><row>` at the EXACT columns
    the PL INR sheet actually used for the same periods, rather than two independently
    maintained copies of the same "2 columns per period, then 2 per complete quarter" arithmetic
    silently drifting apart. Returns {"month_cols": {period: (actual_col0, budget_col0)},
    "quarters": [(qname, matching_periods, actual_col0, budget_col0), ...], "end_col": int}
    (all columns 0-indexed; a quarter is included only when its 3 months are ALL present)."""
    col = start_col_idx0
    month_cols: dict[str, tuple[int, int]] = {}
    for period in fiscal_year_periods:
        month_cols[period] = (col, col + 1)
        col += 2
    period_month = {p: int(p.split("-")[1]) for p in fiscal_year_periods}
    quarters = []
    for qname, months in _FY_QUARTERS:
        matching = [p for p in fiscal_year_periods if period_month[p] in months]
        if len(matching) != 3:
            continue
        quarters.append((qname, matching, col, col + 1))
        col += 2
    return {"month_cols": month_cols, "quarters": quarters, "end_col": col}


def _write_pl_inr_monthly_grid(ws, fmt, row_of: dict, line_defs_by_key: dict, lines: list[dict],
                               monthly_history: dict, fiscal_year_periods: list[str],
                               current_period: str, start_col_idx0: int = 5) -> None:
    """Appends the financial-year-progressive monthly Actual/Budget columns + quarterly summaries
    to an ALREADY-WRITTEN `PL INR ` sheet (called from `_write_pl_inr`, after its own B/C/D/E
    columns and every row's formula are in place). Written to the RIGHT of the existing columns
    (starting at column F by default) so NOTHING about the existing, already-validated B/C/D/E
    formula logic shifts or changes -- this is a strictly additive extension.

    monthly_history: {period ('YYYY-MM'): {line_key: {"actual_lakh": float|None,
    "budget_lakh": float|None, "available": bool}}} for every period in `fiscal_year_periods`
    OTHER than `current_period` -- each one a FROZEN, already-closed month's own validated SQL
    result (CLAUDE.md's own convention, confirmed against the reference workbook's own PL INR
    sheet: a closed month's figure is never retroactively recomputed). A period with no validated
    run on file is rendered as an explicit "N/A", never a fabricated 0 or a copy of another month.

    fiscal_year_periods: ordered 'YYYY-MM' strings, April of the fiscal year through
    `current_period` inclusive. `current_period`'s own two columns are a pure cell REFERENCE to
    the sheet's existing B/C columns (`=$B$n`/`=$C$n`) -- never re-derived -- so the current
    month's figure is always traceable to the one cell every other formula on this sheet already
    proves correct.

    Quarterly columns (Q1 Apr-Jun .. Q4 Jan-Mar) are plain `=SUM(...)` formulas over that
    quarter's own 3 monthly columns, and are only written once a quarter's 3 months are ALL
    present in `fiscal_year_periods` -- a partial (not-yet-complete) quarter is omitted entirely
    rather than shown as a misleadingly small partial total. Excel's own SUM() silently ignores
    any "N/A" text cell among its arguments (never a #VALUE! error), so a quarter with one
    unavailable month still sums cleanly -- disclosed here, not hidden, since the resulting total
    is then an undercount for that one quarter, not a sign of a wrong figure elsewhere."""
    by_key = {l["line_key"]: l for l in lines}
    data_rows = [(lk, r1 - 1) for lk, r1 in row_of.items()
                if line_defs_by_key[lk]["row_type"] not in ("SECTION_HEADER", "SPACER")]

    layout = _period_quarter_layout(fiscal_year_periods, start_col_idx0)
    month_cols = layout["month_cols"]
    header_row0 = 1
    for period in fiscal_year_periods:
        a_col, b_col = month_cols[period]
        label = _month_short_label(period)
        ws.write_string(header_row0, a_col, f"Actuals - {label}", fmt["hdr"])
        ws.write_string(header_row0, b_col, f"Budget - {label}", fmt["hdr"])

    for lk, r0 in data_rows:
        rn = r0 + 1
        for period in fiscal_year_periods:
            a_col, b_col = month_cols[period]
            if period == current_period:
                cur = by_key.get(lk) or {}
                ws.write_formula(r0, a_col, f"=$B${rn}", fmt["money_actual"], round(float(cur.get("actual_lakh") or 0), 4))
                ws.write_formula(r0, b_col, f"=$C${rn}", fmt["money"], round(float(cur.get("budget_lakh") or 0), 4))
                continue
            hist = (monthly_history.get(period) or {}).get(lk) or {}
            if not hist.get("available"):
                ws.write_string(r0, a_col, "N/A")
                ws.write_string(r0, b_col, "N/A")
                continue
            a, b = hist.get("actual_lakh"), hist.get("budget_lakh")
            (ws.write_number(r0, a_col, round(float(a), 4), fmt["money_actual"]) if a is not None
             else ws.write_string(r0, a_col, "N/A"))
            (ws.write_number(r0, b_col, round(float(b), 4), fmt["money"]) if b is not None
             else ws.write_string(r0, b_col, "N/A"))

    for qname, matching, q_a_col, q_b_col in layout["quarters"]:
        ws.write_string(header_row0, q_a_col, f"Actual {qname}", fmt["hdr"])
        ws.write_string(header_row0, q_b_col, f"Budget {qname}", fmt["hdr"])
        for lk, r0 in data_rows:
            rn = r0 + 1

            def _cached(which: str) -> float:
                total = 0.0
                for p in matching:
                    if p == current_period:
                        total += float((by_key.get(lk) or {}).get(which) or 0)
                    else:
                        v = (monthly_history.get(p) or {}).get(lk) or {}
                        total += float(v.get(which) or 0)
                return round(total, 4)

            a_refs = ",".join(f"{_col_letter(month_cols[p][0])}{rn}" for p in matching)
            b_refs = ",".join(f"{_col_letter(month_cols[p][1])}{rn}" for p in matching)
            ws.write_formula(r0, q_a_col, f"=SUM({a_refs})", fmt["money_actual"], _cached("actual_lakh"))
            ws.write_formula(r0, q_b_col, f"=SUM({b_refs})", fmt["money"], _cached("budget_lakh"))

    ws.set_column(start_col_idx0, max(layout["end_col"] - 1, start_col_idx0), 14)


USD_SHEET = "PL USD"
USD_RATE_ROW0 = 0   # Excel row 1 -- one editable rate cell PER MONTH, at that month's own Actual column


def _write_pl_usd(wb, fmt, lines: list[dict], line_defs_by_key: dict, row_of: dict,
                 monthly_history: dict, fiscal_year_periods: list[str], current_period: str,
                 rate_by_period: dict) -> None:
    """New worksheet (added 2026-11-05, board-workbook enhancement): mirrors `PL INR `'s own
    financial-year-progressive grid, converted to USD -- NO new SQL facts; every figure is reused
    straight from `PL INR `'s own already-correct cells.

    Owner-directed design (2026-11-05, superseding this feature's own first cut): EVERY period
    (historical AND current) gets its OWN editable rate cell at the TOP of that period's own
    Actual column (row 1) -- not a single current-period-only cell, and not a literal rate baked
    into a historical formula. Every Actual AND Budget formula for a given month references THAT
    SAME month's own top cell, so "the client can change [the rate] according to the rate they
    want for historic months, and current month" and "everything is formula linked" (owner's own
    words) -- changing one month's rate cell recalculates every dependent figure for that month
    only, live, with no code or SQL change needed.

    rate_by_period: {period: rate | None} -- the STARTING value written into each period's own
    rate cell (owner-supplied for April/May/current as of 2026-11-05: 87 / 89 / 93; any period
    not in this dict, or mapped to None, gets a BLANK (not a fabricated) rate cell -- every
    formula referencing it still works once the client fills it in, rendering "N/A" until then via
    IFERROR, never a #DIV/0 error and never an invented number)."""
    ws = wb.add_worksheet(USD_SHEET)
    header_row0 = 1
    ws.write_string(header_row0, 0, "Line", fmt["hdr"])
    layout = _period_quarter_layout(fiscal_year_periods, start_col_idx0=2)
    month_cols = layout["month_cols"]

    rate_cell_ref: dict[str, str] = {}
    for period in fiscal_year_periods:
        a_col, b_col = month_cols[period]
        label = _month_short_label(period)
        ws.write_string(header_row0, a_col, f"Actuals - {label}", fmt["hdr"])
        ws.write_string(header_row0, b_col, f"Budget - {label}", fmt["hdr"])
        col_letter = _col_letter(a_col)
        rate_cell_ref[period] = f"${col_letter}${USD_RATE_ROW0 + 1}"
        rate = rate_by_period.get(period)
        if rate is not None:
            ws.write_number(USD_RATE_ROW0, a_col, float(rate), fmt["poc"])
        else:
            ws.write_blank(USD_RATE_ROW0, a_col, None, fmt["poc"])
        ws.write_comment(USD_RATE_ROW0, a_col,
                         f"EDITABLE exchange rate (INR per 1 USD) for {label}. Every Actual and "
                         f"Budget cell in THIS month's own columns references this one cell -- "
                         f"change it here and every dependent figure for {label} recalculates "
                         f"automatically. Other months are never affected.",
                         {"width": 320, "height": 120})
    for qname, _matching, q_a_col, q_b_col in layout["quarters"]:
        ws.write_string(header_row0, q_a_col, f"Actual {qname}", fmt["hdr"])
        ws.write_string(header_row0, q_b_col, f"Budget {qname}", fmt["hdr"])

    by_key = {l["line_key"]: l for l in lines}
    data_rows = [(lk, r1 - 1) for lk, r1 in row_of.items()
                if line_defs_by_key[lk]["row_type"] not in ("SECTION_HEADER", "SPACER")]
    inr_month_cols = _period_quarter_layout(fiscal_year_periods, 5)["month_cols"]

    def usd_value(inr_lakh, rate) -> float | None:
        if rate is None or float(rate) == 0:
            return None
        return round(float(inr_lakh or 0) / float(rate) * 100.0, 4)

    for lk, r0 in data_rows:
        rn = r0 + 1
        ws.write_string(r0, 0, line_defs_by_key[lk]["label"])
        for period in fiscal_year_periods:
            a_col, b_col = month_cols[period]
            inr_a_col, inr_b_col = inr_month_cols[period]
            inr_a_ref = f"'{PLINR_SHEET}'!{_col_letter(inr_a_col)}{rn}"
            inr_b_ref = f"'{PLINR_SHEET}'!{_col_letter(inr_b_col)}{rn}"
            rate_ref = rate_cell_ref[period]
            rate = rate_by_period.get(period)
            if period == current_period:
                cur = by_key.get(lk) or {}
                a_val, b_val = cur.get("actual_lakh"), cur.get("budget_lakh")
            else:
                hist = (monthly_history.get(period) or {}).get(lk) or {}
                if not hist.get("available"):
                    ws.write_string(r0, a_col, "N/A")
                    ws.write_string(r0, b_col, "N/A")
                    continue
                a_val, b_val = hist.get("actual_lakh"), hist.get("budget_lakh")
            # The cached value must match what IFERROR would actually produce: "N/A" (a string)
            # when the rate cell is blank/zero (the formula's own fallback fires), never a
            # Python None left dangling in the cell's cached <v> -- same discipline as every
            # other formula this project writes.
            if a_val is None:
                ws.write_string(r0, a_col, "N/A")
            else:
                cached = usd_value(a_val, rate)
                ws.write_formula(r0, a_col, f'=IFERROR({inr_a_ref}/{rate_ref}*100,"N/A")',
                                fmt["money_actual"], cached if cached is not None else "N/A")
            if b_val is None:
                ws.write_string(r0, b_col, "N/A")
            else:
                cached = usd_value(b_val, rate)
                ws.write_formula(r0, b_col, f'=IFERROR({inr_b_ref}/{rate_ref}*100,"N/A")',
                                fmt["money"], cached if cached is not None else "N/A")

    for qname, matching, q_a_col, q_b_col in layout["quarters"]:
        for lk, r0 in data_rows:
            rn = r0 + 1
            a_refs = ",".join(f"{_col_letter(month_cols[p][0])}{rn}" for p in matching)
            b_refs = ",".join(f"{_col_letter(month_cols[p][1])}{rn}" for p in matching)

            def _cached(which: str) -> float:
                total = 0.0
                for p in matching:
                    rate = rate_by_period.get(p)
                    src = (by_key.get(lk) or {}) if p == current_period else ((monthly_history.get(p) or {}).get(lk) or {})
                    v = usd_value(src.get(which), rate)
                    if v is not None:
                        total += v
                return round(total, 4)

            ws.write_formula(r0, q_a_col, f"=SUM({a_refs})", fmt["money_actual"], _cached("actual_lakh"))
            ws.write_formula(r0, q_b_col, f"=SUM({b_refs})", fmt["money"], _cached("budget_lakh"))

    ws.set_column(0, 0, 40)
    ws.set_column(1, max(layout["end_col"] - 1, 2), 14)


def _kpi_formula(expr: str, row_of: dict, col: str, wrap_iferror: bool = False) -> str:
    """'total_income + total_operational_income' -> '=$B$5+$B$12' (or pct(a,b) -> division)."""
    m = re.fullmatch(r"pct\(\s*([a-z_]+)\s*,\s*([a-z_]+)\s*\)", expr.strip())
    if m:
        a, b = m.group(1), m.group(2)
        inner = f"${col}${row_of[a]}/${col}${row_of[b]}*100"
        return f"=IFERROR({inner},0)"
    out = []
    for sign, key in re.findall(r"([+-]?)\s*([a-z_]+)", expr):
        out.append((sign or "+") + f"${col}${row_of[key]}")
    body = "".join(out)
    return f"=IFERROR({body},0)" if wrap_iferror else f"={body}"


# ============================================================================================
# 4. Build -- xlsxwriter pass, returns raw bytes (pivot is injected as a SEPARATE post-process
#    step by inject_mapping_pivot(), mirroring spike0/inject_pivots.py's base-then-inject split).
# ============================================================================================

class PayloadError(ValueError):
    pass


_REQUIRED_KEYS = ("raw_rows", "budget_rows", "facts", "unit_order", "pl_inr_line_defs",
                 "pl_inr_results", "crosswalk_by_key", "poc_hardcodes")


def build(payload: dict, include_budget: bool = True,
         external_primary_cells: dict[str, str] | None = None) -> bytes:
    """The single public entry point the HTTP route calls: validates the payload shape, builds
    the formula-driven workbook, then injects the genuine native Mapping Pivot. -> xlsx bytes.

    include_budget=False (added 2026-11-02 for WF-6A -- an additive, opt-in parameter; the HTTP
    route and every pre-existing caller keep calling this with the default True, so WF-4's own
    standalone, already-validated behaviour is completely unchanged): omits the `Budget 26-27`
    sheet and the Budget/Variance/Budget-status columns on `PL INR ` -- used when this module is
    reused by WF-6A's final-assembly layer to build the Budget-free 11-tab customer deliverable.

    external_primary_cells: passed straight through to `_write_pl_inr` -- see its own docstring.
    Default None leaves every pre-existing caller's behaviour unchanged.

    payload["pl_inr_monthly_history"] / ["pl_inr_fiscal_year_periods"] / ["pl_inr_current_period"]
    (added 2026-11-05): optional; when all three are present, `PL INR ` gains the financial-year-
    progressive monthly grid -- see `_write_pl_inr`'s own docstring. Absent from every pre-existing
    caller's payload, so this is a no-op unless explicitly supplied."""
    if not isinstance(payload, dict):
        raise PayloadError("payload must be a JSON object")
    missing = [k for k in _REQUIRED_KEYS if k not in payload]
    if missing:
        raise PayloadError(f"payload missing required key(s): {missing}")
    base = build_workbook(payload, include_budget=include_budget, external_primary_cells=external_primary_cells)
    return inject_mapping_pivot(base, payload["facts"], payload["unit_order"])


def build_workbook(payload: dict, include_budget: bool = True,
                   external_primary_cells: dict[str, str] | None = None) -> bytes:
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True, "strings_to_numbers": False, "strings_to_formulas": False})
    fmt = fmtprofile.base_formats(wb)
    _write_raw_tb(wb, fmt, payload["raw_rows"], payload["unit_order"])
    if include_budget:
        _write_budget(wb, fmt, payload["budget_rows"])
    _, fact_count = _write_current_month_pl(wb, fmt, payload["facts"], payload["unit_order"], payload.get("raw_rows"))

    line_defs_by_key = {l["line_key"]: l for l in payload["pl_inr_line_defs"]}
    row_of = {l["line_key"]: 3 + i for i, l in enumerate(payload["pl_inr_line_defs"])}
    crosswalk_by_key = payload["crosswalk_by_key"]
    monthly_history = payload.get("pl_inr_monthly_history")
    fiscal_year_periods = payload.get("pl_inr_fiscal_year_periods")
    current_period = payload.get("pl_inr_current_period")
    _write_pl_inr(wb, fmt, payload["pl_inr_results"], line_defs_by_key, row_of, crosswalk_by_key,
                 payload["poc_hardcodes"], payload["facts"], include_budget=include_budget,
                 external_primary_cells=external_primary_cells,
                 monthly_history=monthly_history,
                 fiscal_year_periods=fiscal_year_periods,
                 current_period=current_period)

    # PL USD (added 2026-11-05): only once the SAME three PL INR history inputs are present
    # (its own grid is meaningless without them) AND the two USD-specific inputs are supplied --
    # absent from every pre-existing caller's payload, so this is a no-op unless requested.
    # rate_by_period merges the historical seed rates with the current period's own rate into
    # ONE dict -- _write_pl_usd gives every period (historical AND current) the identical
    # editable-top-cell treatment (owner-directed design, 2026-11-05), not a special case for
    # "current" any more.
    usd_rate_history = payload.get("pl_usd_rate_history")
    current_usd_rate = payload.get("pl_usd_current_rate")
    if monthly_history is not None and fiscal_year_periods and current_period and current_usd_rate:
        rate_by_period = dict(usd_rate_history or {})
        rate_by_period[current_period] = current_usd_rate
        _write_pl_usd(wb, fmt, payload["pl_inr_results"], line_defs_by_key, row_of,
                     monthly_history, fiscal_year_periods, current_period, rate_by_period)

    wb.close()
    return buf.getvalue()


# ============================================================================================
# 5. Mapping Pivot -- genuine native pivot, authored directly as OOXML (no Excel COM; the
#    technique already proven in spike0/inject_pivots.py), sourcing from Current Month PL.
# ============================================================================================

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = {"def": "application/vnd.openxmlformats-officedocument.spreadsheetml.pivotCacheDefinition+xml",
      "rec": "application/vnd.openxmlformats-officedocument.spreadsheetml.pivotCacheRecords+xml",
      "tbl": "application/vnd.openxmlformats-officedocument.spreadsheetml.pivotTable+xml"}


def _q_attr(s: str) -> str:
    return quoteattr(s)


def inject_mapping_pivot(xlsx_bytes: bytes, facts: list[dict], unit_order: list[str]) -> bytes:
    """facts: the SAME list passed to _write_current_month_pl (gl, op_main, op_mapping, sgna,
    manufacturing, rd, tbl, diff, total, units). Authors a pivotCacheDefinition + pivotCacheRecords
    + ONE pivotTable (Main grouping > Grouping > GL rows; 21 value fields) and a new worksheet
    "Mapping Pivot" to host it, wired into [Content_Types].xml and the workbook's relationships --
    the exact mechanism spike0/inject_pivots.py already proved survives an openpyxl round-trip."""
    field_names = ["CoCd", "GL", "Short Text", "Main grouping", "Grouping",
                  "SGNA", "Manufacturing", "R & D", "TBL", "diff", "TOTAL"] + list(unit_order)
    recs = []
    for f in sorted(facts, key=lambda x: (x["op_main"], x["op_mapping"], x["gl"])):
        row = [f["cocd"], f["gl"], f.get("short_text") or "", f["op_main"], f["op_mapping"],
              round(f["sgna"], 4), round(f["manufacturing"], 4), round(f["rd"], 4), round(f["tbl"], 4),
              round(f["diff"], 4), round(f["total"], 4)] + [round((f.get("units") or {}).get(c, 0.0), 4) for c in unit_order]
        recs.append(row)

    shared = {}
    for fi in (0, 2, 3, 4):   # CoCd, Short Text, Main grouping, Grouping -- string fields, never numeric
        seen = []
        for rec in recs:
            if rec[fi] not in seen:
                seen.append(rec[fi])
        shared[fi] = seen

    cache_fields = []
    for fi, name in enumerate(field_names):
        if fi in shared:
            items = "".join(f"<s v={_q_attr(str(v))}/>" for v in shared[fi])
            cache_fields.append(f'<cacheField name={_q_attr(name)} numFmtId="0"><sharedItems count="{len(shared[fi])}">{items}</sharedItems></cacheField>')
        else:
            vals = [rec[fi] for rec in recs] or [0]
            mn, mx = min(vals), max(vals)
            cache_fields.append(f'<cacheField name={_q_attr(name)} numFmtId="0"><sharedItems containsSemiMixedTypes="0" containsString="0" containsNumber="1" minValue="{mn}" maxValue="{mx}"/></cacheField>')

    refreshed = (datetime.datetime.now() - datetime.datetime(1899, 12, 30)).total_seconds() / 86400.0 + 0.001
    last_row = 5 + len(recs)
    definition = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<pivotCacheDefinition xmlns="{NS}" xmlns:r="{RNS}" r:id="rId1" refreshedBy="mis-wf4" '
        f'refreshedDate="{refreshed}" createdVersion="6" refreshedVersion="6" minRefreshableVersion="3" '
        f'recordCount="{len(recs)}" refreshOnLoad="1">'
        f'<cacheSource type="worksheet"><worksheetSource ref="A2:{_col_letter(len(field_names) - 1)}{last_row}" sheet={_q_attr(CMPL_SHEET)}/></cacheSource>'
        f'<cacheFields count="{len(field_names)}">{"".join(cache_fields)}</cacheFields></pivotCacheDefinition>'
    ).encode("utf-8")

    body = []
    for rec in recs:
        cells = []
        for fi, v in enumerate(rec):
            if fi in shared:
                cells.append(f'<x v="{shared[fi].index(v)}"/>')
            else:
                cells.append(f'<n v="{v}"/>')
        body.append("<r>" + "".join(cells) + "</r>")
    records = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<pivotCacheRecords xmlns="{NS}" xmlns:r="{RNS}" count="{len(recs)}">' + "".join(body) + "</pivotCacheRecords>"
    ).encode("utf-8")

    def sorted_positions(vals):
        order = sorted(range(len(vals)), key=lambda i: str(vals[i]).lower())
        return order, {sidx: p for p, sidx in enumerate(order)}

    main_order, _ = sorted_positions(shared[3])
    grp_order, grp_pos = sorted_positions(shared[4])
    seen_leaves = set()
    for rec in recs:
        mi = shared[3].index(rec[3])
        gi = shared[4].index(rec[4])
        seen_leaves.add((main_order.index(mi) if False else mi, gi))
    # row hierarchy: Main grouping (outer) > Grouping (inner), display order
    _, mpos = sorted_positions(shared[3])
    leaves = sorted({(mpos[shared[3].index(r[3])], grp_pos[shared[4].index(r[4])]) for r in recs})

    row_items = []
    prev_main = None
    for m, g in leaves:
        if m != prev_main:
            row_items.append(f'<i><x v="{m}"/><x v="{g}"/></i>')
        else:
            row_items.append(f'<i r="1"><x v="{g}"/></i>')
        prev_main = m
    row_items.append('<i t="grand"><x/></i>')

    def pivot_field_xml(fi):
        if fi == 3:
            order, _ = sorted_positions(shared[3])
            items = "".join(f'<item x="{i}"/>' for i in order) + '<item t="default"/>'
            return f'<pivotField axis="axisRow" compact="0" outline="0" showAll="0"><items count="{len(order) + 1}">{items}</items></pivotField>'
        if fi == 4:
            order, _ = sorted_positions(shared[4])
            items = "".join(f'<item x="{i}"/>' for i in order) + '<item t="default"/>'
            return f'<pivotField axis="axisRow" compact="0" outline="0" showAll="0"><items count="{len(order) + 1}">{items}</items></pivotField>'
        if fi >= 5 and fi != 1 and fi != 2:
            return '<pivotField dataField="1" compact="0" outline="0" showAll="0"/>'
        return '<pivotField compact="0" outline="0" showAll="0"/>'

    data_field_defs = "".join(
        f'<dataField name={_q_attr("Sum of " + field_names[fi])} fld="{fi}" baseField="0" baseItem="0"/>'
        for fi in range(5, len(field_names))
    )
    n_leaves = len(leaves)
    last_pivot_row = 4 + 1 + n_leaves
    style = '<pivotTableStyleInfo name="PivotStyleLight16" showRowHeaders="1" showColHeaders="1" showRowStripes="0" showColStripes="0" showLastColumn="1"/>'
    pivot_xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<pivotTableDefinition xmlns="{NS}" name="PT_Mapping" cacheId="1" applyNumberFormats="0" '
        f'applyBorderFormats="0" applyFontFormats="0" applyPatternFormats="0" applyAlignmentFormats="0" '
        f'applyWidthHeightFormats="1" dataCaption="Values" updatedVersion="6" minRefreshableVersion="3" '
        f'useAutoFormatting="1" itemPrintTitles="1" createdVersion="6" indent="0" compact="0" '
        f'compactData="0" gridDropZones="1" multipleFieldFilters="0">'
        f'<location ref="A4:F{last_pivot_row}" firstHeaderRow="1" firstDataRow="2" firstDataCol="2"/>'
        f'<pivotFields count="{len(field_names)}">' + "".join(pivot_field_xml(i) for i in range(len(field_names))) + '</pivotFields>'
        f'<rowFields count="2"><field x="3"/><field x="4"/></rowFields>'
        f'<rowItems count="{len(row_items)}">' + "".join(row_items) + '</rowItems>'
        f'<colFields count="1"><field x="-2"/></colFields>'
        f'<colItems count="{len(field_names) - 5}">' + "".join(
            (f'<i><x/></i>' if k == 0 else f'<i i="{k}"><x v="{k}"/></i>') for k in range(len(field_names) - 5)) + '</colItems>'
        f'<dataFields count="{len(field_names) - 5}">{data_field_defs}</dataFields>' + style +
        '</pivotTableDefinition>'
    ).encode("utf-8")

    zin = zipfile.ZipFile(io.BytesIO(xlsx_bytes), "r")
    files = {n: zin.read(n) for n in zin.namelist()}
    zin.close()

    wbx = files["xl/workbook.xml"].decode("utf-8")
    rels = files["xl/_rels/workbook.xml.rels"].decode("utf-8")
    sheets = re.findall(r'<sheet [^>]*?name="([^"]*)"[^>]*?r:id="([^"]+)"', wbx)
    relmap = dict(re.findall(r'Id="([^"]+)"[^>]*?Target="([^"]+)"', rels))
    part_of = {}
    for name, rid in sheets:
        tgt = relmap[rid]
        part_of[name] = "xl/" + tgt.lstrip("/").replace("xl/", "")

    # a new, mostly-empty worksheet to host the pivot (xlsxwriter already numbers sheetN.xml;
    # append the next free index)
    existing = [int(m.group(1)) for n in files if (m := re.match(r"xl/worksheets/sheet(\d+)\.xml$", n))]
    next_idx = max(existing, default=0) + 1
    new_sheet_part = f"xl/worksheets/sheet{next_idx}.xml"
    files[new_sheet_part] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<worksheet xmlns="{NS}" xmlns:r="{RNS}"><dimension ref="A1"/><sheetData/></worksheet>'
    ).encode("utf-8")
    new_rid = "rIdMappingPivotSheet"
    rels = rels.replace("</Relationships>",
                        f'<Relationship Id="{new_rid}" Type="{RNS}/worksheet" Target="worksheets/sheet{next_idx}.xml"/></Relationships>')
    max_sheet_id = max([int(m.group(1)) for m in re.finditer(r'sheetId="(\d+)"', wbx)], default=0)
    wbx = wbx.replace("</sheets>", f'<sheet name={_q_attr(PIVOT_SHEET)} sheetId="{max_sheet_id + 1}" r:id="{new_rid}"/></sheets>')
    part_of[PIVOT_SHEET] = new_sheet_part

    files["xl/pivotCache/pivotCacheDefinition1.xml"] = definition
    files["xl/pivotCache/pivotCacheRecords1.xml"] = records
    files["xl/pivotCache/_rels/pivotCacheDefinition1.xml.rels"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{REL}">'
        f'<Relationship Id="rId1" Type="{RNS}/pivotCacheRecords" Target="pivotCacheRecords1.xml"/></Relationships>'
    ).encode("utf-8")
    files["xl/pivotTables/pivotTable1.xml"] = pivot_xml
    files["xl/pivotTables/_rels/pivotTable1.xml.rels"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{REL}">'
        f'<Relationship Id="rId1" Type="{RNS}/pivotCacheDefinition" Target="../pivotCache/pivotCacheDefinition1.xml"/></Relationships>'
    ).encode("utf-8")

    ct = files["[Content_Types].xml"].decode("utf-8")
    add = (f'<Override PartName="/xl/pivotCache/pivotCacheDefinition1.xml" ContentType="{CT["def"]}"/>'
           f'<Override PartName="/xl/pivotCache/pivotCacheRecords1.xml" ContentType="{CT["rec"]}"/>'
           f'<Override PartName="/xl/pivotTables/pivotTable1.xml" ContentType="{CT["tbl"]}"/>'
           f'<Override PartName="/{new_sheet_part[3:]}" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>')
    files["[Content_Types].xml"] = (ct.replace("</Types>", add + "</Types>")).encode("utf-8")

    sheet_rel_path = new_sheet_part.replace("worksheets/", "worksheets/_rels/") + ".rels"
    files[sheet_rel_path] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{REL}">'
        f'<Relationship Id="rIdPT1" Type="{RNS}/pivotTable" Target="../pivotTables/pivotTable1.xml"/></Relationships>'
    ).encode("utf-8")

    rels = rels.replace("</Relationships>",
                        f'<Relationship Id="rIdPC1" Type="{RNS}/pivotCacheDefinition" Target="pivotCache/pivotCacheDefinition1.xml"/></Relationships>')
    files["xl/_rels/workbook.xml.rels"] = rels.encode("utf-8")

    pc = f'<pivotCaches><pivotCache cacheId="1" xmlns:r="{RNS}" r:id="rIdPC1"/></pivotCaches>'
    if "<calcPr" in wbx:
        wbx = re.sub(r"(<calcPr[^>]*/>)", r"\1" + pc, wbx, count=1)
    else:
        wbx = wbx.replace("</workbook>", pc + "</workbook>")
    files["xl/workbook.xml"] = wbx.encode("utf-8")

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        zout.writestr("[Content_Types].xml", files.pop("[Content_Types].xml"))
        for n, b in files.items():
            zout.writestr(n, b)
    return out.getvalue()
