"""WF-6A -- `PL ` and `BS ` worksheet builders. Added 2026-11-02 (continuing the same session as
`mis_wf6a_tb_current_month.py`).

SOURCE (traced, not invented): `MIS Google/docs/workbook/02-formula-audit.md` Layer 3 -- the
ORIGINAL `PL `/`BS ` tabs are TEMPLATE-INTRINSIC (pre-existing live formulas in the client's own
workbook, confirmed by reading Google's own `wf4_logic.py`/`wf6_logic.py` directly: neither
contains any Mapping/PL/BS generation logic -- these tabs were never produced by Google
automation code, only by the template's own formulas recalculating against fresh data).

`PL ` (role: "flat P&L detail / audit trail. Not on the report critical path"): D/E = Main
grouping / Grouping, VERBATIM, pre-filled per GL; F (YTD) =
`=IFERROR(VLOOKUP(B<row>,'TB Current month '!D:J,7,FALSE),0)`. `BS ` (role: "BS GL -> report-line
mapping + audit"): F/G = MIS format / Mapping name, VERBATIM, pre-filled per GL; H (balance) =
the SAME VLOOKUP pattern, column offset 7 into `TB Current month `'s own column J (the per-GL
Balance this phase's `mis_wf6a_tb_current_month.py` already built for exactly this purpose).

CONFIDENCE DISCLOSURE: the formula audit document explicitly describes columns B (GL, the VLOOKUP
key) and D/E (`PL `) / F/G (`BS `) and the VLOOKUP formula itself -- these are directly evidenced.
Columns A (CoCd) and C (Short Text) are NOT individually confirmed by that document for these two
tabs specifically; they are included here by strong analogy to every OTHER tab in this same
workbook family (`RAW TB`, `Current month PL`, `TB Current month `) which all carry exactly this
A=CoCd/B=GL/C=Short Text convention, and because the underlying data is already available from
the same SQL payload -- but this analogy, not direct per-tab confirmation, is disclosed here and
in `docs/migration/phase-9-wf6a-final-workbook-generation.md` rather than silently presented as
equally evidenced as B/D/E/F (or F/G/H).

GL 2799998 ("Cenvat Clearing 2G") is UNMAPPED on the BS side in the real WF-2 data this module was
verified against -- this is NOT a new defect, it is the SAME GL WF-3 already discloses excluding
(D-053, `ref.wf3_approved_exclusion`). Rendered here with blank MIS format/Mapping name columns
and a disclosure note, never silently dropped from the tab or given an invented classification.
"""
from __future__ import annotations

import io

import xlsxwriter

import mis_wf6a_tb_current_month as tbcm   # same WF-6A phase family, same session -- not a
# reach into a validated WF-1..WF-5 module; reuses this phase's OWN RAW TB/TB Current month
# writers so PL /BS 's VLOOKUP formulas have something real, in-workbook, to point at.

PHASE = "mis_wf6a_pl_bs"

TB_CURRENT_MONTH_SHEET = "TB Current month "   # must match mis_wf6a_tb_current_month.py exactly
PL_SHEET = "PL "
BS_SHEET = "BS "

HEADER_ROW = 5
FIRST_DATA_ROW = 6
# Must equal mis_wf6a_mapping._BS_FIELDS[7] -- the BS pivot's cache field name (see _write_bs).
BS_BALANCE_HEADER = "Balance"

GL_2799998_NOTE = "GL 2799998 excluded from BS_PL_WORKBOOK classification (D-053, same exclusion WF-3 already discloses) -- rendered unmapped, not silently given an invented classification."


def describe() -> dict:
    return {
        "phase": PHASE,
        "contract_version": "1",
        "notes": "Renders `PL ` and `BS ` as GL-level audit/detail tabs. Classification columns "
                "(Main grouping/Grouping for PL , MIS format/Mapping name for BS ) are the "
                "already-resolved BS_PL_WORKBOOK authority (OQ-P2-01), static values. The one "
                "amount column on each tab (`PL `'s F, `BS `'s H) is a live VLOOKUP formula "
                "against `TB Current month `'s own column J -- never a pasted number.",
    }


def _tbcm_range() -> str:
    return f"'{TB_CURRENT_MONTH_SHEET}'!$D:$J"


def attach_expected_balance(rows: list[dict], tb_rows: list[dict]) -> list[dict]:
    """Joins `pl_rows`/`bs_rows` (from `mis.usp_wf6a_prepare_pl_payload`/`_bs_payload`) to the SAME
    GL's balance in `tb_rows` (from `mis.usp_wf6a_prepare_tb_current_month_payload`) so the caller
    can set a correct CACHED value next to each VLOOKUP formula. Pure data-shape join, no business
    logic -- the balance itself (bal + debit - credit) is already computed by
    `mis_wf6a_tb_current_month.py`'s own tab, this just looks it up by GL for the cache."""
    balance_by_gl = {r["gl"]: float(r["bal"]) + float(r["debit"]) - float(r["credit"]) for r in tb_rows}
    out = []
    for r in rows:
        r2 = dict(r)
        r2["expected_balance"] = balance_by_gl.get(r["gl"], 0.0)
        out.append(r2)
    return out


_MON = {1: "Jan", 2: "Feb", 3: "Mar", 4: "Apr", 5: "May", 6: "June", 7: "July", 8: "Aug", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Dec"}


def fiscal_year_months(current_period: str) -> list:
    """The 12 YYYY-MM periods (April..March) of the fiscal year that contains current_period."""
    y, m = int(current_period[:4]), int(current_period[5:7])
    y0 = y if m >= 4 else y - 1
    return [f"{y0 + (1 if k + 4 > 12 else 0):04d}-{((k + 3) % 12) + 1:02d}" for k in range(12)]


def bs_month_header(period: str) -> str:
    """Column header of a BS month, e.g. 'Jul-26' -- ALSO the Mapping BS pivot's data-field name for the current month."""
    return f"{_MON[int(period[5:7])][:3]}-{period[2:4]}"


def bs_balance_header(monthly) -> str:
    return bs_month_header(monthly["current"]) if monthly else BS_BALANCE_HEADER


def _write_pl(wb, fmt, pl_rows: list[dict], monthly: dict | None = None):
    """pl_rows: [{gl, short_text, main_grouping, grouping_name, mapped}].

    monthly (customer feedback 2026-11-18 #8): {"current": "2026-07", "gl_history": {period: {gl: cumulative balance}}}.
    Adds the client's own columns: F = YTD <month> (live VLOOKUP into TB Current month), G.. = MTD for each month of the
    fiscal year. The client's RAW TBs are cumulative year to date, so an EARLIER month's MTD is that month's stored
    cumulative less the previous month's; the CURRENT month's MTD is the balancing figure (YTD less the earlier months).
    A month with no stored run shows N/A -- never 0. Months after the current one stay empty. Rows 2-4 carry the client's
    control (TB total of PL accounts, sum of this sheet, difference)."""
    ws = wb.add_worksheet(PL_SHEET)
    periods = fiscal_year_months(monthly["current"]) if monthly else []
    kc = periods.index(monthly["current"]) if monthly else -1
    hist = (monthly or {}).get("gl_history") or {}
    last_row = FIRST_DATA_ROW - 1 + len(pl_rows)
    if monthly:
        ytd_hdr = f"YTD {_MON[int(periods[kc][5:7])]} {periods[kc][2:4]}"
        heads = [f"MTD {_MON[int(p[5:7])]} {p[2:4]}" for p in periods]
    else:
        ytd_hdr, heads = "Actual YTD (INR, VLOOKUP into TB Current month )", []
    ws.write_row(HEADER_ROW - 1, 0, ["CoCd", "GL", "Short Text", "Main grouping", "Grouping", ytd_hdr] + heads, fmt["hdr"])
    tot = 0.0
    for i, r in enumerate(pl_rows):
        row0 = FIRST_DATA_ROW - 1 + i
        rn = row0 + 1
        ws.write_number(row0, 0, 1000)                              # A: CoCd -- see module docstring confidence note
        ws.write_number(row0, 1, int(r["gl"]))                       # B: GL -- the VLOOKUP key
        ws.write_string(row0, 2, r.get("short_text") or "")          # C: Short Text -- see module docstring confidence note
        ws.write_string(row0, 3, r.get("main_grouping") or "")       # D: Main grouping -- static, VERBATIM
        ws.write_string(row0, 4, r.get("grouping_name") or "")       # E: Grouping -- static, VERBATIM
        formula = f"=IFERROR(VLOOKUP($B{rn},{_tbcm_range()},7,FALSE),0)"
        cached = round(float(r["expected_balance"]), 4) if r.get("expected_balance") is not None else 0.0
        tot += cached
        ws.write_formula(row0, 5, formula, fmt["money"], cached)     # F: Actual YTD
        gl = int(r["gl"])
        past_vals = []
        for k in range(kc + 1):
            col0 = 6 + k
            if k < kc:
                cur = hist.get(periods[k])
                prev = hist.get(periods[k - 1]) if k > 0 else {}
                if cur is None or prev is None:
                    ws.write_string(row0, col0, "N/A")
                    past_vals.append(None)
                else:
                    v = round(cur.get(gl, 0.0) - (prev.get(gl, 0.0) if k > 0 else 0.0), 4)
                    ws.write_number(row0, col0, v, fmt["money"])
                    past_vals.append(v)
            else:
                first, last = "G", chr(ord("G") + kc - 1)
                if kc == 0:
                    ws.write_formula(row0, col0, f"=+F{rn}", fmt["money"], cached)
                else:
                    ok = all(v is not None for v in past_vals)
                    val = round(cached - sum(past_vals), 4) if ok else "N/A"
                    ws.write_formula(row0, col0, f'=IF(COUNT({first}{rn}:{last}{rn})={kc},F{rn}-SUM({first}{rn}:{last}{rn}),"N/A")',
                                     fmt["money"], val)
        if not r.get("mapped", True):
            ws.write_comment(row0, 4, GL_2799998_NOTE if r["gl"] == 2799998 else
                            f"GL {r['gl']} has no BS_PL_WORKBOOK classification -- disclosed, not invented.",
                            {"width": 320, "height": 100})
    if monthly:
        tb = f"'{TB_CURRENT_MONTH_SHEET}'!"
        ws.write_formula(1, 5, f'=SUMIF({tb}$B:$B,"PL",{tb}$J:$J)', fmt["money"], round(tot, 4))
        ws.write_formula(2, 5, f"=SUM(F{FIRST_DATA_ROW}:F{last_row})", fmt["money"], round(tot, 4))
        ws.write_formula(3, 5, "=F2-F3", fmt["money"], 0.0)
        ws.write_comment(HEADER_ROW - 1, 6,
                         "Whole INR. Earlier months = that month's stored cumulative TB less the previous month's (the client's "
                         "RAW TBs are cumulative year to date). The current month is the balancing figure YTD less the earlier "
                         "months. N/A = that month has no stored run -- run it and it fills in.", {"width": 340, "height": 110})
        ws.pl_total_inr = round(tot, 4)       # F3, read by PL INR's reconciliation checkpoint (AT101)
    ws.freeze_panes(HEADER_ROW, 2)
    ws.set_column(0, 0, 8), ws.set_column(1, 1, 10), ws.set_column(2, 2, 24)
    ws.set_column(3, 4, 22), ws.set_column(5, 5, 32)
    return ws


def _write_bs(wb, fmt, bs_rows: list[dict], monthly: dict | None = None):
    """bs_rows: [{gl, short_text, responsible, schedule_name, mis_format, mapping_name, mapped}].

    Customer layout (feedback 2026-11-18 #8): A CoCd, B G/L acct, C Responsible, D Schedule, E Short Text, F MIS format,
    G Mapping name, then one balance column per month of the fiscal year up to the current month. A BS balance is a point
    in time, so an EARLIER month is that month's own stored balance (N/A when it has no stored run) and the CURRENT month
    is the live VLOOKUP into TB Current month. The current month's header text (e.g. 'Jul-26') is the Mapping BS
    PivotTable's data-field name -- Excel matches pivot fields to columns by header text, so it must not be edited."""
    ws = wb.add_worksheet(BS_SHEET)
    periods = fiscal_year_months(monthly["current"]) if monthly else []
    kc = periods.index(monthly["current"]) if monthly else 0
    hist = (monthly or {}).get("gl_history") or {}
    months = [bs_month_header(p) for p in periods[:kc + 1]] if monthly else [BS_BALANCE_HEADER]
    ws.write_row(HEADER_ROW - 1, 0, ["CoCd", "G/L acct", "Responsible", "Schedule", "Short Text", "MIS format", "Mapping name"]
                 + months, fmt["hdr"])
    # The header must be EXACTLY the Mapping BS pivot's cache field name: Excel matches pivot fields to source columns by
    # header text on every Refresh (defect M-4). The explanation lives in a cell note, where it cannot break the pivot.
    ws.write_comment(HEADER_ROW - 1, 6 + len(months),
                     "Whole INR (not lakh) -- a live VLOOKUP into 'TB Current month ' column J. Earlier months are the stored "
                     "balance of that month's own run (N/A = no stored run). Header text must stay exactly as written: the "
                     "Mapping sheet's BS PivotTable finds its Sum field by this name.", {"width": 340, "height": 100})
    for i, r in enumerate(bs_rows):
        row0 = FIRST_DATA_ROW - 1 + i
        rn = row0 + 1
        gl = int(r["gl"])
        ws.write_number(row0, 0, 1000)
        ws.write_number(row0, 1, gl)
        ws.write_string(row0, 2, r.get("responsible") or "")
        ws.write_string(row0, 3, r.get("schedule_name") or "")
        ws.write_string(row0, 4, r.get("short_text") or "")
        ws.write_string(row0, 5, r.get("mis_format") or "")
        ws.write_string(row0, 6, r.get("mapping_name") or "")
        for k in range(len(months)):
            col0 = 7 + k
            if monthly and k < kc:
                h = hist.get(periods[k])
                if h is None:
                    ws.write_string(row0, col0, "N/A")
                else:
                    ws.write_number(row0, col0, round(h.get(gl, 0.0), 4), fmt["money"])
            else:
                formula = f"=IFERROR(VLOOKUP($B{rn},{_tbcm_range()},7,FALSE),0)"
                cached = round(float(r["expected_balance"]), 4) if r.get("expected_balance") is not None else 0.0
                ws.write_formula(row0, col0, formula, fmt["money"], cached)
        if not r.get("mapped", True):
            ws.write_comment(row0, 5, GL_2799998_NOTE if r["gl"] == 2799998 else
                            f"GL {r['gl']} has no BS_PL_WORKBOOK classification -- disclosed, not invented.",
                            {"width": 320, "height": 100})
    ws.freeze_panes(HEADER_ROW, 2)
    ws.set_column(0, 0, 8), ws.set_column(1, 1, 10), ws.set_column(2, 2, 24)
    ws.set_column(3, 6, 20), ws.set_column(7, 7 + len(months), 18)
    return ws


class PayloadError(ValueError):
    pass


def build(payload: dict) -> bytes:
    """Standalone entry point. payload: {raw_rows, tb_rows, unit_order, pl_rows, bs_rows} --
    embeds RAW TB + TB Current month  (same mechanism as mis_wf6a_tb_current_month.py, duplicated
    here per this project's own established convention of each phase keeping its own copy rather
    than reaching into another module) so PL /BS 's own VLOOKUP formulas have something real,
    in-workbook, to point at."""
    for k in ("raw_rows", "tb_rows", "unit_order", "pl_rows", "bs_rows"):
        if k not in payload:
            raise PayloadError(f"payload missing required key: {k}")

    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True, "strings_to_numbers": False, "strings_to_formulas": False})
    fmt = {
        "hdr": wb.add_format({"bold": True, "bg_color": "#D9E1F2", "border": 1}),
        "money": wb.add_format({"num_format": "#,##0.0000"}),
    }
    tbcm._write_raw_tb(wb, fmt, payload["raw_rows"], payload["unit_order"])
    tbcm._write_tb_current_month(wb, fmt, payload["tb_rows"], payload["unit_order"])
    _write_pl(wb, fmt, payload["pl_rows"])
    _write_bs(wb, fmt, payload["bs_rows"])
    wb.close()
    return buf.getvalue()
