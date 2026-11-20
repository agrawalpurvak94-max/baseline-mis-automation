"""WF-6A -- `TB Current month ` worksheet builder (one of the five tabs the Stage 1 forensic pass,
docs/migration/final-workbook-forensics.md Sec.3.7/4/5, found had never been rendered by any
phase's workbook builder, under any name). Added 2026-11-02.

Same hard client requirement every prior phase's own tab already meets (CLAUDE.md Sec.5.4):
"whatever tabs we create inside workbook, everything should be formula tracing... they want to
trace it with calculation, formula's." Every amount cell here is a live `VLOOKUP` formula against
an embedded, read-only `RAW TB` tab -- never a pasted number copied from this module's own SQL
payload (the payload's cached values exist only so a correct cached number sits beside each
formula, and so an independent recompute test can verify the formula text is actually right --
the same division of labour WF-4's `SUMIFS`-based tabs and WF-5's own `_range()` helper already
established).

SOURCE OF THE EXACT LAYOUT (not invented): docs/migration/final-workbook-forensics.md Sec.5 cites
the original source workbook's own `PL `/`BS ` tabs pulling their YTD balance via
`=IFERROR(VLOOKUP(B,'TB Current month '!D:J,7,FALSE),0)` -- i.e. `TB Current month `'s own column
layout spans D..J (7 columns) with column J holding the per-GL balance those downstream tabs read.
Combined with Sec.5's own "GL-keyed VLOOKUP from RAW TB for BCF/Debit/Credit, 15-unit-column
VLOOKUP split" description and `RAW TB`'s own already-proven layout (mis_wf4_workbook.py:
D=G/L Account, E=Short Text, F=Crcy, G=Bal.Carryforward, H=Debit, I=Credit, N..=profit-centre
columns), this module's layout is: D=GL (static identity, from the already-validated WF-2 GL
list -- never itself a formula, same precedent as WF-4's own Current month PL GL column),
E=Short Text (static), F=Crcy (static), G/H/I=Bal.Carryforward/Debit/Credit (VLOOKUP into the
embedded RAW TB), J=Balance (`=G+H-I`, a same-row cell-reference formula -- the exact figure
`PL `/`BS ` will VLOOKUP by column offset 7 once they exist), N..=the 15 profit-centre columns
(VLOOKUP into RAW TB, one per unit, mirroring WF-4's own per-unit SUMIFS pattern but via VLOOKUP
since WF-2's own GL-dedup means each GL appears in RAW TB's own unit columns at most once per
occurrence this tab actually needs -- `VLOOKUP`, not `SUMIFS`, is the correct, documented
mechanism here, not an invented substitute).

Row/GL universe and classification (gl_class) are the already-validated WF-2 output
(calc.wf2_line/calc.wf2_unit via mis.usp_wf6a_prepare_tb_current_month_payload, R__20) -- WF-2 is
the ON-PREM workflow whose own domain concept this tab IS (CLAUDE.md Sec.5.2), never re-derived
here.

**Layout revised 2026-11-18** (customer feedback reconciliation, docs/migration/customer-mis-feedback-
reconciliation.md Sec.14) to match the customer's own sheet, which this module's first version had
not been compared against cell by cell: A Responsible, B Nature (LIVE `=IF(D<2999999,"BS","PL")`, was a
static "disclosure only" string in column AC), C CoCd (1000), D..J as before, K spacer, L..Z the 15
profit-centre columns (were N..AB), AA per-row unit-split check, control sums in row 3 / AA2, SAP
column labels, whole-INR accounting display, per-column widths, gridlines off. Amounts are whole INR
(RAW TB is rupees) -- never lakh. Column J is unchanged and is the only column other sheets read.

NOT yet built (open items, see docs/migration/phase-9-wf6a-final-workbook-generation.md): `PL `/
`BS ` (which this tab's own J column is the one piece of future plumbing this module already
anticipates), `Mapping `, `Plant wise Exp`. This module's own scope is `TB Current month ` alone.
"""
from __future__ import annotations

import io

import xlsxwriter

PHASE = "mis_wf6a_tb_current_month"

RAW_TB_SHEET = "RAW TB"
TB_CURRENT_MONTH_SHEET = "TB Current month "   # trailing space is load-bearing -- see module docstring

RAW_TB_HEADER_ROW = 5
RAW_TB_FIRST_DATA_ROW = 6
RAW_TB_GL_COL = "D"
RAW_TB_UNIT_FIRST_COL_IDX = 13   # N, 0-indexed -- same convention as mis_wf4_workbook.py

TBCM_HEADER_ROW = 5
TBCM_FIRST_DATA_ROW = 6

# ---- Column layout: the customer's own `TB Current month ` (reference workbook `Trial - 2.xlsx`,
# sheet31) -- reconciliation 2026-11-18, docs/migration/customer-mis-feedback-reconciliation.md
# Sec.14. 0-indexed. Previously Nature sat in column AC as a static "disclosure only" string and the
# 15 unit columns started at N; the reference has Nature as a LIVE FORMULA in B and units at L..Z
# with a K spacer and an AA per-row reconciliation. Only column J is read by other sheets
# (`PL `/`BS ` VLOOKUP `$D:$J`, offset 7), so the move does not touch any downstream formula.
TBCM_RESPONSIBLE_COL_IDX = 0   # A
TBCM_NATURE_COL_IDX = 1        # B  =IF(D<2999999,"BS","PL")
TBCM_COCD_COL_IDX = 2          # C
TBCM_GL_COL_IDX = 3            # D
TBCM_SHORT_COL_IDX = 4         # E
TBCM_CRCY_COL_IDX = 5          # F
TBCM_BCF_COL_IDX = 6           # G
TBCM_DEBIT_COL_IDX = 7         # H
TBCM_CREDIT_COL_IDX = 8        # I
TBCM_BAL_COL_IDX = 9           # J  =G+H-I  (the PL /BS VLOOKUP target)
TBCM_UNIT_FIRST_COL_IDX = 11   # L  (K is a spacer)
GL_BS_PL_BOUNDARY = 2999999    # `gl < 2999999` -> BS, else PL (CLAUDE.md Sec.3 settled rule; ref B6 formula)
COCD_VALUE = 1000              # single company: every row of the reference TB sheet AND RAW TB carries 1000

# Header labels: the reference's own SAP column names (its cells carry leading-space padding, which is
# an SAP export alignment artefact; trimmed here -- no formula reads these labels).
TBCM_HEADERS = {0: "Responsible", 1: "Nature", 2: "CoCd", 3: "G/L acct", 4: "Short Text", 5: "Crcy",
                6: "Balance Carryforward", 7: "Debit rept.period", 8: "Credit report per.",
                9: "Accumulated balance"}

# Reference column widths (characters), read from the sheet XML <cols>; the 15 unit columns repeat the
# reference's own per-column widths L..Z. Reference AA = 19.44.
_TBCM_COL_WIDTHS = {0: 15.88671875, 1: 7.5546875, 2: 6.5546875, 3: 11.109375, 4: 22.0, 5: 6.0,
                    6: 23.44140625, 7: 18.5546875, 8: 18.5546875, 9: 19.44140625, 10: 4.44140625}
_TBCM_UNIT_WIDTHS = [17.44140625, 15.5546875, 17.44140625, 17.44140625, 16.109375, 16.109375, 15.5546875,
                     16.109375, 17.44140625, 15.5546875, 16.109375, 15.5546875, 17.44140625, 19.44140625,
                     19.44140625]
_TBCM_CHECK_WIDTH = 19.44140625
_TBCM_HEADER_ROW_HEIGHT = 26.4
_XLSXWRITER_WIDTH_PAD = 5.0 / 7.0   # xlsxwriter: file width = requested + 5px / 7px-per-char (default font)

# Reference number formats: G..J accounting, whole INR (negatives in parentheses); unit columns plain
# 2-dp; AA accounting 2-dp. Whole-number DISPLAY only -- the stored values keep full precision.
_NF_ACCT0 = '_(* #,##0_);_(* \\(#,##0\\);_(* \\-??_);_(@_)'
_NF_ACCT2 = '_(* #,##0.00_);_(* \\(#,##0.00\\);_(* \\-??_);_(@_)'
_NF_UNIT = '#,##0.00'


def describe() -> dict:
    return {
        "phase": PHASE,
        "contract_version": "1",
        "notes": "Renders the already-validated WF-2 GL/unit master list as the client-facing "
                "`TB Current month ` tab. Every Bal.Carryforward/Debit/Credit/profit-centre cell "
                "is a live VLOOKUP formula against an embedded, read-only copy of RAW TB -- never "
                "a pasted number. Column J is the per-GL balance (=G+H-I), the exact figure the "
                "original source's own PL /BS tabs pull by VLOOKUP column offset 7 -- not yet "
                "consumed by anything in this repo, but laid out to match that documented contract "
                "so a future PL /BS build does not have to re-derive this tab's own shape.",
    }


def reshape_sql_rows(sql_rows: list[dict]) -> list[dict]:
    """`mis.usp_wf6a_prepare_tb_current_month_payload`'s own `FOR JSON PATH` output carries each
    row's `units` as a LIST of `{position_no, amount}` objects (SQL Server's `FOR JSON PATH` has
    no native map/dict shape) -- `_write_raw_tb`/`_write_tb_current_month` both expect a DICT
    keyed by `str(position_no)` instead (matching WF-4's own `_write_raw_tb` convention). This is
    a pure data-shape reshape, no business logic -- the same kind of step WF-4's own
    `n8n/build_mis_wf4.py:reshape_iife` already performs for its own raw_rows/facts, kept here as
    its own, testable Python function rather than inlined into a future n8n Code node (so the
    reshape itself stays unit-tested and n8n stays a thin orchestrator)."""
    out = []
    for r in sql_rows:
        r2 = dict(r)
        r2["units"] = {str(u["position_no"]): u["amount"] for u in (r.get("units") or [])}
        out.append(r2)
    return out


def _col_letter(idx0: int) -> str:
    n = idx0 + 1
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _write_raw_tb(wb, fmt, raw_rows: list[dict], unit_order: list[str]):
    """Own copy of the embedded-RAW-TB writer, deliberately NOT imported from mis_wf4_workbook.py
    -- this project's own established convention (mis_wf2_tbcm.py / mis_wf3_mapping.py /
    mis_wf5_workbook.py each already keep their own copy of shared logic rather than reach into
    another phase's module, CLAUDE.md Sec.8) so WF-4's code is never touched by this module.
    raw_rows: [{row_no, gl, short_text, crcy, bal, debit, credit, units:{pos: amount}}] -- same
    shape WF-4's own `_write_raw_tb` consumes."""
    ws = wb.add_worksheet(RAW_TB_SHEET)
    ws.write_row(RAW_TB_HEADER_ROW - 1, 0, ["", "", "", "G/L Account", "Short Text", "Crcy",
                                           "Bal. Carryforward", "Debit", "Credit"], fmt["hdr"])
    for ui, code in enumerate(unit_order):
        col0 = RAW_TB_UNIT_FIRST_COL_IDX + ui
        try:
            ws.write_number(RAW_TB_HEADER_ROW - 1, col0, int(code), fmt["hdr"])
        except (TypeError, ValueError):
            ws.write_string(RAW_TB_HEADER_ROW - 1, col0, str(code), fmt["hdr"])
    for r in raw_rows:
        row0 = r["row_no"] - 1
        ws.write_number(row0, 3, r["gl"])
        ws.write_string(row0, 4, r.get("short_text") or "")
        ws.write_string(row0, 5, r.get("crcy") or "INR")
        ws.write_number(row0, 6, float(r["bal"]), fmt["money"])
        ws.write_number(row0, 7, float(r["debit"]), fmt["money"])
        ws.write_number(row0, 8, float(r["credit"]), fmt["money"])
        for pos, amt in (r.get("units") or {}).items():
            ws.write_number(row0, RAW_TB_UNIT_FIRST_COL_IDX + int(pos) - 1, float(amt), fmt["money"])
    ws.freeze_panes(RAW_TB_HEADER_ROW, 0)
    return ws


def _text_len(value: float, kind: str) -> int:
    """Characters Excel needs to RENDER `value` under this sheet's number formats (digits, thousands
    commas, minus/parentheses and the accounting padding). Used to widen a column beyond the
    reference width when the real figures need it -- the reference's own widths come from its
    smaller dataset, and a too-narrow column renders `#####` (seen on `V268`/`V269` of the July file,
    +/-16.4 bn). Display only; the stored value is untouched."""
    if kind == "acct0":
        return len(f"{abs(round(value)):,}") + 3
    if kind == "acct2":
        return len(f"{abs(value):,.2f}") + 3
    return len(f"{value:,.2f}") + 2          # unit columns: plain '#,##0.00', minus sign inline


def _tbcm_formats(wb) -> dict:
    """Sheet-local formats reproducing the customer's own `TB Current month ` styling (reference
    `Trial - 2.xlsx`, sheet31): Arial 10; header fill = theme accent6 at +80% tint, data fill = the
    same accent at +60% tint (both resolved from the workbook's real theme palette via
    mis_format_profile, never hard-coded guesses); control cells red `FF0000`. Header boldness
    follows the reference cell by cell (its G..J header cells are not bold)."""
    import mis_format_profile as fp
    head_fill = "#" + fp._lighten(fp.THEME["accent6"], 0.8)
    data_fill = "#" + fp._lighten(fp.THEME["accent6"], 0.6)
    base = {"font_name": "Arial", "font_size": 10}

    def f(**kw):
        d = dict(base)
        d.update(kw)
        return wb.add_format(d)

    hdr = dict(bg_color=head_fill, align="center", valign="vcenter", text_wrap=True)
    return {
        "hdr_bold": f(bold=True, **hdr),
        "hdr_plain": f(**hdr),
        "text": f(bg_color=data_fill),
        "acct0": f(bg_color=data_fill, num_format=_NF_ACCT0),
        "unit": f(bg_color=data_fill, num_format=_NF_UNIT),
        "acct2": f(bg_color=data_fill, num_format=_NF_ACCT2),
        "ctl0": f(bg_color="#FF0000", num_format=_NF_ACCT0),
        "ctl2": f(bg_color="#FF0000", num_format=_NF_ACCT2),
    }


def _write_tb_current_month(wb, fmt, tb_rows: list[dict], unit_order: list[str]):
    """tb_rows: [{row_no, gl, gl_class, short_text, crcy, bal, debit, credit, units:{pos: amount}}]
    -- the shape mis.usp_wf6a_prepare_tb_current_month_payload returns (position_no/amount pairs
    folded into a dict keyed by position, same convention WF-4's own payload uses). Cached values
    are this module's own SQL-sourced truth; every formula independently re-derives the identical
    number from the embedded RAW TB tab via VLOOKUP, never the other way around.

    Layout and styling follow the customer's own sheet (see the column constants above). `fmt` (the
    workbook-wide shared formats) is intentionally not used: this sheet has its own reference
    styling. Amounts are whole INR (RAW TB is in rupees) -- NOT lakh; whole-number display only,
    stored precision untouched.

    Not invented: `Responsible` (per-GL owner master data, absent from the SQL payload) is written as
    a header with blank cells and a note; the reference's `K5` "." spacer label is omitted. The
    reference lists 974 master GLs; this sheet lists the GLs present in the validated WF-2 run
    (386) -- a scope question for Finance, not changed here."""
    tf = _tbcm_formats(wb)
    ws = wb.add_worksheet(TB_CURRENT_MONTH_SHEET)
    ws.hide_gridlines(2)                      # reference: showGridLines="0"
    ws.set_row(TBCM_HEADER_ROW - 1, _TBCM_HEADER_ROW_HEIGHT)

    n_units = len(unit_order)
    check_col = TBCM_UNIT_FIRST_COL_IDX + n_units          # AA when 15 units
    first = TBCM_FIRST_DATA_ROW
    last = max((r["row_no"] for r in tb_rows), default=TBCM_FIRST_DATA_ROW)
    plain_hdr = (TBCM_BCF_COL_IDX, TBCM_DEBIT_COL_IDX, TBCM_CREDIT_COL_IDX, TBCM_BAL_COL_IDX)

    # ---- header row 5 ----
    for ci, label in TBCM_HEADERS.items():
        ws.write_string(TBCM_HEADER_ROW - 1, ci, label, tf["hdr_plain"] if ci in plain_hdr else tf["hdr_bold"])
    ws.write_comment(TBCM_HEADER_ROW - 1, TBCM_RESPONSIBLE_COL_IDX,
                     "Responsible person per GL -- customer-maintained master data. It is not part of the "
                     "SQL payload, so it is left blank here rather than invented.", {"width": 300, "height": 80})
    ws.write_comment(TBCM_HEADER_ROW - 1, TBCM_COCD_COL_IDX,
                     "Company code 1000: the only value in the customer's own sheet and RAW TB.",
                     {"width": 260, "height": 60})
    ws.write_comment(TBCM_HEADER_ROW - 1, TBCM_BAL_COL_IDX,
                     "= Balance Carryforward + Debit - Credit, whole INR. 'PL ' and 'BS ' read this column "
                     "(VLOOKUP offset 7).", {"width": 300, "height": 70})
    for ui, code in enumerate(unit_order):
        col0 = TBCM_UNIT_FIRST_COL_IDX + ui
        try:
            ws.write_number(TBCM_HEADER_ROW - 1, col0, int(code), tf["hdr_bold"])
        except (TypeError, ValueError):
            ws.write_string(TBCM_HEADER_ROW - 1, col0, str(code), tf["hdr_bold"])
    ws.write_blank(TBCM_HEADER_ROW - 1, check_col, None, tf["hdr_bold"])
    ws.write_comment(TBCM_HEADER_ROW - 1, check_col,
                     "Per-row check: for PL rows, the sum of the profit-centre columns minus the Accumulated "
                     "balance (should be 0); BS rows show 0. Row 2 totals it.", {"width": 300, "height": 80})

    # ---- data rows ----
    sums = {"G": 0.0, "H": 0.0, "I": 0.0, "J": 0.0, "AA": 0.0}
    need: dict[int, int] = {}                # column index -> characters needed for its widest rendered value

    def _need(ci: int, value: float, kind: str) -> None:
        need[ci] = max(need.get(ci, 0), _text_len(value, kind))

    vrange = f"'{RAW_TB_SHEET}'!$D${RAW_TB_FIRST_DATA_ROW}:$I$1048576"
    first_u = _col_letter(TBCM_UNIT_FIRST_COL_IDX)
    last_u = _col_letter(TBCM_UNIT_FIRST_COL_IDX + n_units - 1)
    for r in tb_rows:
        row0 = r["row_no"] - 1
        rn = row0 + 1
        gl_cell = f"$D${rn}"
        bal = round(float(r["bal"]), 4)
        debit = round(float(r["debit"]), 4)
        credit = round(float(r["credit"]), 4)
        balance = round(float(r["bal"]) + float(r["debit"]) - float(r["credit"]), 4)

        ws.write_blank(row0, TBCM_RESPONSIBLE_COL_IDX, None, tf["text"])
        ws.write_formula(row0, TBCM_NATURE_COL_IDX, f'=IF($D{rn}<{GL_BS_PL_BOUNDARY},"BS","PL")', tf["text"], r["gl_class"])
        ws.write_number(row0, TBCM_COCD_COL_IDX, COCD_VALUE, tf["text"])
        ws.write_number(row0, TBCM_GL_COL_IDX, int(r["gl"]), tf["text"])            # D: GL -- static identity
        ws.write_string(row0, TBCM_SHORT_COL_IDX, r.get("short_text") or "", tf["text"])
        ws.write_string(row0, TBCM_CRCY_COL_IDX, r.get("crcy") or "INR", tf["text"])
        # A VLOOKUP needs ONE contiguous range (not two concatenated full-column refs), so this is
        # built directly here rather than reusing `_raw_tb_range`, which only returns a single column.
        ws.write_formula(row0, TBCM_BCF_COL_IDX, f"=IFERROR(VLOOKUP({gl_cell},{vrange},4,FALSE),0)", tf["acct0"], bal)
        ws.write_formula(row0, TBCM_DEBIT_COL_IDX, f"=IFERROR(VLOOKUP({gl_cell},{vrange},5,FALSE),0)", tf["acct0"], debit)
        ws.write_formula(row0, TBCM_CREDIT_COL_IDX, f"=IFERROR(VLOOKUP({gl_cell},{vrange},6,FALSE),0)", tf["acct0"], credit)
        ws.write_formula(row0, TBCM_BAL_COL_IDX, f"=$G{rn}+$H{rn}-$I{rn}", tf["acct0"], balance)   # J: PL /BS VLOOKUP target
        ws.write_blank(row0, TBCM_BAL_COL_IDX + 1, None, tf["text"])               # K spacer
        for ci, v in ((TBCM_BCF_COL_IDX, bal), (TBCM_DEBIT_COL_IDX, debit), (TBCM_CREDIT_COL_IDX, credit), (TBCM_BAL_COL_IDX, balance)):
            _need(ci, v, "acct0")

        unit_total = 0.0
        for ui, code in enumerate(unit_order):
            col0 = TBCM_UNIT_FIRST_COL_IDX + ui
            raw_col0 = RAW_TB_UNIT_FIRST_COL_IDX + ui        # where this unit lives in RAW TB (N..)
            raw_letter = _col_letter(raw_col0)
            unit_vrange = f"'{RAW_TB_SHEET}'!$D${RAW_TB_FIRST_DATA_ROW}:${raw_letter}$1048576"
            col_index = raw_col0 - 3 + 1   # D is column-index 1 within a D:<raw_letter> VLOOKUP range
            amt = round(float((r.get("units") or {}).get(str(ui + 1), 0.0)), 4)
            unit_total += amt
            _need(col0, amt, "unit")
            ws.write_formula(row0, col0, f"=IFERROR(VLOOKUP({gl_cell},{unit_vrange},{col_index},FALSE),0)", tf["unit"], amt)

        check_cached = 0.0 if r["gl_class"] == "BS" else round(unit_total - balance, 4)
        ws.write_formula(row0, check_col, f'=IF($B{rn}="BS",0,(SUM({first_u}{rn}:{last_u}{rn})-$J{rn}))', tf["acct2"], check_cached)
        _need(check_col, check_cached, "acct2")
        sums["G"] += bal
        sums["H"] += debit
        sums["I"] += credit
        sums["J"] += balance
        sums["AA"] += check_cached

    # ---- control totals (reference rows 2-3): G3:I3 SUM, J3 SUBTOTAL, AA2 SUM of the check column ----
    ws.write_formula(2, TBCM_BCF_COL_IDX, f"=SUM(G{first}:G{last})", tf["ctl0"], round(sums["G"], 4))
    ws.write_formula(2, TBCM_DEBIT_COL_IDX, f"=SUM(H{first}:H{last})", tf["ctl0"], round(sums["H"], 4))
    ws.write_formula(2, TBCM_CREDIT_COL_IDX, f"=SUM(I{first}:I{last})", tf["ctl0"], round(sums["I"], 4))
    ws.write_formula(2, TBCM_BAL_COL_IDX, f"=SUBTOTAL(9,J{first}:J{last})", tf["ctl0"], round(sums["J"], 4))
    for ci, key in ((TBCM_BCF_COL_IDX, "G"), (TBCM_DEBIT_COL_IDX, "H"), (TBCM_CREDIT_COL_IDX, "I"), (TBCM_BAL_COL_IDX, "J")):
        _need(ci, sums[key], "acct0")
    _need(check_col, sums["AA"], "acct2")
    check_letter = _col_letter(check_col)
    ws.write_formula(1, check_col, f"=SUM({check_letter}{first}:{check_letter}{last})", tf["ctl2"], round(sums["AA"], 4))

    # The reference widths are FILE widths (the <col width=..> value). xlsxwriter adds its own
    # ~0.71 character padding when it writes a width, so subtract it to reproduce them exactly.
    def _w(file_width: float) -> float:
        return round(file_width - _XLSXWRITER_WIDTH_PAD, 4)

    # Reference width is the minimum; widen when the real figures need more (see _text_len).
    def _fit(ci: int, ref_width: float) -> float:
        return _w(max(ref_width, float(need.get(ci, 0))))

    for ci, w in _TBCM_COL_WIDTHS.items():
        ws.set_column(ci, ci, _fit(ci, w))
    for ui in range(n_units):
        w = _TBCM_UNIT_WIDTHS[ui] if ui < len(_TBCM_UNIT_WIDTHS) else 15.55
        ws.set_column(TBCM_UNIT_FIRST_COL_IDX + ui, TBCM_UNIT_FIRST_COL_IDX + ui, _fit(TBCM_UNIT_FIRST_COL_IDX + ui, w))
    ws.set_column(check_col, check_col, _fit(check_col, _TBCM_CHECK_WIDTH))
    return ws


class PayloadError(ValueError):
    pass


_REQUIRED_KEYS = ("raw_rows", "tb_rows", "unit_order")


def build(payload: dict) -> bytes:
    """Standalone entry point: embeds RAW TB (read-only source) + renders `TB Current month `
    against it. Produces a 2-sheet workbook on its own, matching this module's own current scope
    (the final 11-tab MERGE with WF-4's/WF-5's own outputs is explicitly NOT done by this module
    -- see docs/migration/phase-9-wf6a-final-workbook-generation.md's own open items)."""
    if not isinstance(payload, dict):
        raise PayloadError("payload must be a JSON object")
    missing = [k for k in _REQUIRED_KEYS if k not in payload]
    if missing:
        raise PayloadError(f"payload missing required key(s): {missing}")
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True, "strings_to_numbers": False, "strings_to_formulas": False})
    fmt = {
        "hdr": wb.add_format({"bold": True, "bg_color": "#D9E1F2", "border": 1}),
        "money": wb.add_format({"num_format": "#,##0.0000"}),
    }
    _write_raw_tb(wb, fmt, payload["raw_rows"], payload["unit_order"])
    _write_tb_current_month(wb, fmt, payload["tb_rows"], payload["unit_order"])
    wb.close()
    return buf.getvalue()
