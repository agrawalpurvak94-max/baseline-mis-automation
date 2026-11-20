"""WF-6A -- the `Manual Entries` worksheet (added 2026-11-18, customer-feedback implementation).

The single authoritative home for every Finance-controlled manual value in the final workbook. Yellow cells are the
only ones Finance edits; PL INR, PL USD, BS PL Format and Mapping!B29 READ them (no second input location anywhere).

Contents (nothing invented -- every row comes from an existing, documented source):
  A. YTD amounts: every entry of `poc_hardcodes` (wf4_report_config.json): Inter-company Sales USD, Meiji sales,
     Sales Promotion IC, the HO->plant manpower reclass (formerly typed into Mapping!B29), and the year-end adjustment
     reclasses (EPCG depreciation, asset-sale profit/loss ...). Values migrate unchanged.
  B. Monthly FX rates (INR per USD), one per elapsed month, values as supplied by the owner/UI (blank = not entered).
  C. Items awaiting a customer decision (RMPM costs, sales register): listed as text only -- there is no input cell, so
     nothing can read an undefined value.

`plan()` is pure (it fixes every cell address so other writers can reference them before this sheet is created);
`write()` renders it. Display only -- no business calculation lives here.
"""
from __future__ import annotations

import json
import os

import mis_wf6a_pl_statements as st

SHEET = "Manual Entries"
HEADER_ROW = 4                       # 1-indexed
COL_ITEM, COL_PERIOD, COL_AMOUNT, COL_UNIT, COL_MAND, COL_PURPOSE, COL_FEEDS = range(7)
MONTH_NAME = {1: "Jan", 2: "Feb", 3: "Mar", 4: "Apr", 5: "May", 6: "Jun", 7: "Jul", 8: "Aug", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Dec"}


JAPAN_LINES = (("exports", "Exports"), ("domestic", "Domestic"), ("toll_manufacturing", "Toll Manufacturing"),
               ("product_development", "Product Development"), ("export_incentives", "Export Incentives"),
               ("other_income", "Other Income"), ("cogs_rmpm", "COGS - RMPM"))


def _period_label(p: str) -> str:
    y, m = p.split("-")
    return f"{MONTH_NAME[int(m)]} {y}"


def _feeds(key: str, defs: list[dict]) -> str:
    out = []
    for ld in defs:
        r = st.ROW_MAP.get(ld["line_key"])
        if r is None:
            continue
        if ld.get("hardcode_key") == key and not ld.get("components"):
            out.append(f"PL INR / PL USD row {r} ({ld['label'].strip()}) - YTD")
        elif any(a.get("hardcode_key") == key for a in ld.get("adjustments", [])):
            out.append(f"PL INR / PL USD row {r} ({ld['label'].strip()}) - adjustment")
    if key == "manpower_reclass_lakh":
        out.append("Mapping!B29 (display link)")
    return "; ".join(out) or "-"


def plan(wf4p: dict, plants: list | None = None) -> dict:
    """-> {"rows": [...render rows...], "refs": {"hardcode:<key>": (address, value), "rate:<period>": (address, value)}}"""
    poc = {k: v for k, v in wf4p["poc_hardcodes"].items() if isinstance(v, dict)}
    defs = wf4p["pl_inr_line_defs"]
    cur = wf4p.get("pl_inr_current_period")
    periods = list(wf4p.get("pl_inr_fiscal_year_periods") or ([cur] if cur else []))
    if cur and cur not in periods:
        periods.append(cur)
    rates = dict(wf4p.get("pl_usd_rate_history") or {})
    if wf4p.get("pl_usd_current_rate") and cur:
        rates[cur] = wf4p["pl_usd_current_rate"]
    rows, refs = [], {}
    r = HEADER_ROW + 1
    rows.append({"r": r, "kind": "section", "text": f"A. Amounts entered by Finance - year to date ({_period_label(cur) if cur else ''})"})
    r += 1
    for key, p in poc.items():
        addr = f"'{SHEET}'!$C${r}"
        refs[f"hardcode:{key}"] = (addr, float(p.get("value") or 0.0))
        rows.append({"r": r, "kind": "input", "item": p.get("label") or key, "period": f"YTD to {_period_label(cur) if cur else ''}",
                     "amount": float(p.get("value") or 0.0), "unit": "INR lakh", "mand": "Yes",
                     "purpose": f"{p.get('reason') or ''} Source: {p.get('source') or ''}".strip(),
                     "feeds": _feeds(key, defs), "key": key})
        r += 1
    r += 1
    rows.append({"r": r, "kind": "section", "text": "B. Monthly exchange rates (INR per USD) - used by PL USD and BS PL Format"})
    r += 1
    for p in periods:
        addr = f"'{SHEET}'!$C${r}"
        v = rates.get(p)
        refs[f"rate:{p}"] = (addr, float(v) if v not in (None, "") else None)
        rows.append({"r": r, "kind": "input", "item": f"USD rate - {_period_label(p)}", "period": _period_label(p),
                     "amount": float(v) if v not in (None, "") else None, "unit": "INR per USD", "mand": "Yes",
                     "purpose": "Converts that month's INR amounts to USD ('000). A blank rate shows N/A on PL USD, never a guess.",
                     "feeds": "PL USD row 1 (that month's Actual column) -> PL USD, BS PL Format", "key": p})
        r += 1
    if plants:
        r += 1
        rows.append({"r": r, "kind": "section", "text": "C. Per-plant COGS inputs (INR lakh) - RMPM costs; blank until Finance enters them (Plant wise / Plant wise P&L)"})
        r += 1
        for key, nm, why in (("cogs_rmpm", "RM PM", "Raw/packing material cost per plant -- an external input in the customer's own sheet (typed value; "
                                                       "OBR-12, Sales Register / inventory). Blank shows N/A on the plant-wise sheets."),
                             ("cogs_other", "Other COGS", "Other cost of goods sold per plant -- the customer spreads a company-level figure by revenue "
                                                          "share (OBR-12/13). Enter the per-plant amount; blank shows N/A.")):
            for pl in plants:
                addr = f"'{SHEET}'!$C${r}"
                refs[(key, pl)] = (addr, None)
                rows.append({"r": r, "kind": "input", "item": f"{nm} - {pl}", "period": f"YTD to {_period_label(cur) if cur else ''}",
                             "amount": None, "unit": "INR lakh", "mand": "No (until COGS is reported)", "purpose": why,
                             "feeds": "Plant wise / Plant wise P&L: COGS rows, Material Consumption, Gross Margin, GM %, Consumption", "key": f"{key}:{pl}"})
                r += 1
        r += 1
        rows.append({"r": r, "kind": "section", "text": "C2. Unit-7 Japan carve-out (INR lakh) - the customer's own sheet carves a Japan column out of Unit-7; "
                                                        "no source system holds it, so enter it here (blank = 0)"})
        r += 1
        for key, nm in JAPAN_LINES:
            addr = f"'{SHEET}'!$C${r}"
            refs[("japan", key)] = (addr, None)
            rows.append({"r": r, "kind": "input", "item": f"Japan - {nm}", "period": f"YTD to {_period_label(cur) if cur else ''}",
                         "amount": None, "unit": "INR lakh", "mand": "No", "key": f"japan:{key}",
                         "purpose": "Part of Unit-7's figure that belongs to Japan. 'Plant wise P&L' shows it in the Japan column and "
                                    "shows Unit-7 Non-Japan = Unit-7 less this value. Blank = no carve-out entered.",
                         "feeds": "Plant wise P&L: Unit-7 Non-Japan and Japan columns"})
            r += 1
        r += 1
        rows.append({"r": r, "kind": "section", "text": "C3. Sales Register - Exports re-allocation per plant, by month (INR lakh) - the customer's own sheet adds these to "
                                                        "each plant's Exports and takes the total off CO; blank = none entered"})
        r += 1
        first_r = r
        for pl in plants:
            if pl == "CO":
                continue                                            # CO is derived: it gives up exactly what the plants receive
            pr0 = r
            for p in periods:
                addr = f"'{SHEET}'!$C${r}"
                refs[("exports_realloc", pl, p)] = (addr, None)
                rows.append({"r": r, "kind": "input", "item": f"Exports re-allocation - {pl}", "period": _period_label(p),
                             "amount": None, "unit": "INR lakh", "mand": "No", "key": f"exports_realloc:{pl}:{p}",
                             "purpose": "Export sales booked in CO (Warehouse) by the Sales Register that belong to this plant, for that month. "
                                        "Added to the plant's Exports on 'Plant wise'; CO's Exports is reduced by the same total, so the company "
                                        "total does not change.",
                             "feeds": "Plant wise row 16 (Exports) -> Plant wise P&L, Plant wise Exp is unaffected"})
                r += 1
            refs[("exports_realloc_rng", pl)] = (f"'{SHEET}'!$C${pr0}:$C${r - 1}", None)
        refs[("exports_realloc_all",)] = (f"'{SHEET}'!$C${first_r}:$C${r - 1}", None)
    r += 1
    rows.append({"r": r, "kind": "section", "text": "D. Awaiting a customer decision (no input cell - nothing reads these yet)"})
    r += 1
    for item, why in [("Sales register - lines other than Exports", "Only the Exports re-allocation (section C3) is connected. The reference workbook has "
                       "no other sales-register-fed line; Finance to say if there are more.")]:
        rows.append({"r": r, "kind": "pending", "item": item, "purpose": why})
        r += 1
    return {"rows": rows, "refs": refs}


def write(wb, plan_: dict):
    ws = wb.add_worksheet(SHEET)
    base = {"font_name": "Arial", "font_size": 10}
    f = lambda **k: wb.add_format({**base, **k})
    title, note = f(bold=True, font_size=14), f(italic=True, font_color="#595959")
    hdr = f(bold=True, bg_color="#339966", font_color="#FFFFFF", align="center", valign="vcenter", text_wrap=True, border=1)
    sec = f(bold=True, bg_color="#D9D9D9")
    txt, wrap = f(border=1, valign="top"), f(border=1, valign="top", text_wrap=True)
    inp = f(bg_color="#FFFF00", border=1, valign="top", num_format="#,##0.00")
    ws.hide_gridlines(2)
    ws.write_string(0, 0, "Manual Entries - Finance-controlled inputs", title)
    ws.write_string(1, 0, "Yellow cells are the ONLY cells to edit. Every other sheet reads them; there is no other place to type these values.", note)
    for c, h in enumerate(("Input", "Reporting period", "Amount", "Unit", "Mandatory", "Explanation / business purpose", "Feeds (sheet / line)")):
        ws.write_string(HEADER_ROW - 1, c, h, hdr)
    ws.set_row(HEADER_ROW - 1, 26.4)
    for row in plan_["rows"]:
        r0 = row["r"] - 1
        if row["kind"] == "section":
            for c in range(7):
                ws.write_blank(r0, c, None, sec)
            ws.write_string(r0, 0, row["text"], sec)
        elif row["kind"] == "input":
            ws.write_string(r0, COL_ITEM, row["item"], wrap)
            ws.write_string(r0, COL_PERIOD, row["period"], txt)
            if row["amount"] is None:
                ws.write_blank(r0, COL_AMOUNT, None, inp)
            else:
                ws.write_number(r0, COL_AMOUNT, row["amount"], inp)
            ws.write_comment(r0, COL_AMOUNT, "Finance-entered / Finance-verified value. Change it here and every dependent "
                             "calculation updates; do not overwrite the formulas on other sheets.", {"width": 300, "height": 80})
            ws.write_string(r0, COL_UNIT, row["unit"], txt)
            ws.write_string(r0, COL_MAND, row["mand"], txt)
            ws.write_string(r0, COL_PURPOSE, row["purpose"], wrap)
            ws.write_string(r0, COL_FEEDS, row["feeds"], wrap)
        else:
            ws.write_string(r0, COL_ITEM, row["item"], wrap)
            for c in (COL_PERIOD, COL_AMOUNT, COL_UNIT, COL_MAND):
                ws.write_blank(r0, c, None, txt)
            ws.write_string(r0, COL_PURPOSE, row["purpose"], wrap)
            ws.write_string(r0, COL_FEEDS, "Not connected", wrap)
    for c, w in zip(range(7), (42, 18, 16, 14, 11, 70, 52)):
        ws.set_column(c, c, w)
    ws.freeze_panes(HEADER_ROW, 1)
    return ws
