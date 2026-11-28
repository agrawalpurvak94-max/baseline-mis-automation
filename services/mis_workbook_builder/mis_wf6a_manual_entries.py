"""WF-6A -- the `Manual Entries` worksheet (added 2026-11-18, customer-feedback implementation).

The single authoritative home for every Finance-controlled manual value in the final workbook. Yellow cells are the
only ones Finance edits; PL INR, PL USD, BS PL Format and Mapping!B29 READ them (no second input location anywhere).

Contents (nothing invented -- every row comes from an existing, documented source):
  A. YTD amounts: every entry of `poc_hardcodes` (wf4_report_config.json): Inter-company Sales USD, Meiji sales,
     Sales Promotion IC, the HO->plant manpower reclass (formerly typed into Mapping!B29), and the year-end adjustment
     reclasses (EPCG depreciation, asset-sale profit/loss ...). Values migrate unchanged.
  F (added 2026-11-23, moved to the END of the sheet on client feedback 2026-11-28; was "A2", right after section A):
     Typed reclasses -- amounts the client types into four lines' own AT formula (Direct COGS, Laboratory expenses,
     Forwarding / Distribution, R & D Expenses). Same four inputs/keys, only the position in the sheet changed.
  B. Monthly FX rates (INR per USD), one per elapsed month, values as supplied by the owner/UI (blank = not entered).
  C. Items awaiting a customer decision (RMPM costs, sales register): listed as text only -- there is no input cell, so
     nothing can read an undefined value.
  C4 (added 2026-11-24, client feedback round): per-plant Quantity (lakh units) for Plant wise P&L row 53 ("Qty. in
     lakhs") and, through it, row 55 ("CCPC $ / 1000") -- no source system holds quantity at all, not even GL, so
     every value is typed here, same class as the Japan carve-out. `qty:*` is now a fully supported upload key
     (ref.manual_entry_key_prefix, V0033/R__24; tools/mis_tester_ui/manual_input_file.py OPTIONAL_PREFIXES) -- round-trips
     through SQL and carries forward like every other optional key.
  C5 (added 2026-11-24, client feedback round): two typed Plant wise Exp adjustments (Unit-7 Facility Maintenance,
     Unit-7 Depreciation) -- the client's own hand-typed tweaks on that sheet (a +8 lakh Facility Maintenance figure
     and a Depreciation reclass referencing the client's own AY14/AY34 cells) have no GL-level source, so they are
     typed here and ADDED to the live formula on `Plant wise Exp` (mis_wf6a_plant_exp.py), never replacing it -- the
     same "ADD, don't replace" convention as the section F typed reclasses on PL INR.

  E  (added 2026-11-26, owner request): PL INR adjustments (optional) -- one yellow cell per PL INR DETAIL line that had no manual input,
     key `adj_pl_<line_key>_lakh` (PL_ADJ_PREFIX), cumulative YTD INR lakh, signed, ADDED to that line's engine value (SQL: ref.wf4_pl_inr_adjustment
     via R__14; workbook: the line's PL INR AT formula gets `+ cell`). Blank = 0. Subtotals, KPI and zero lines get none. It is the LAST section.

`plan()` is pure (it fixes every cell address so other writers can reference them before this sheet is created);
`write()` renders it. Display only -- no business calculation lives here.

PERSISTENCE (2026-11-19, pilot): every input below is saved per REPORTING PERIOD in SQL (ctl.manual_entry, append-only, V0024/R__24) and
arrives in `wf4p["manual_entries"]` (payload column wf4_manual_entries). `plan()` shows the SAVED value where one exists and falls back to
the configured default only where nothing is saved (today's behaviour, labelled "Default - not saved"); a saved blank means "cleared"
(shown blank, 0 in the formulas -- never the old default). The storage identity of an input is (period, key) -- see `catalogue()`:
year-to-date and per-plant values belong to the run period, the Sales Register re-allocation belongs to the month it reallocates.
FX rates are NOT in this scheme: they already persist (ref.wf4_usd_rate_history and the UI's fx field).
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

# Quantity inputs for Plant wise P&L row 53 ("Qty. in lakhs"), client feedback 2026-11-24 item 12 (PWA-9, "NOT IN SCOPE"
# until now): no source system holds quantity at all (not even in Current month PL), so every value here is a typed
# input, same class as the Japan carve-out above. "Unit-7-total"/"Unit-7-japan" mirror the reference's own split (its
# E53 = a hardcoded TOTAL minus a hardcoded Japan figure; row 55's CCPC formula needs the Unit-7 TOTAL, not the
# Non-Japan remainder, so both are kept as separate inputs rather than only storing the already-net figure).
QTY_LINES = (("Unit-1", "Unit-1"), ("Unit-3", "Unit-3"), ("Unit-7-total", "Unit-7 (total, before the Japan carve-out)"),
             ("Unit-7-japan", "Unit-7 - Japan portion"), ("Unit-8", "Unit-8"))

# Plant wise Exp typed adjustments, client feedback 2026-11-24: the client's own hand-typed tweaks on that sheet have no
# GL-level source (a +8 lakh Facility Maintenance figure on Unit-7; a Depreciation reclass referencing the client's own
# AY14/AY34 cells, also Unit-7). Cumulative YTD INR lakh, ADDED to the line's own live formula (mis_wf6a_plant_exp.py) --
# never replacing it, same convention as the A2 typed reclasses above. Optional: blank = 0.
PLANT_EXP_LINES = (("facility_maint_unit7", "Facility Maintenance - Unit-7 adjustment",
                     "Cumulative YTD, INR lakh, ADDED to 'Plant wise Exp' Facility Maintenance / Unit-7. Client's own hand-typed figure (reference: +8)."),
                    ("depreciation_unit7", "Depreciation - Unit-7 adjustment",
                     "Cumulative YTD, INR lakh, ADDED to 'Plant wise Exp' Depreciation / Unit-7. Client's own hand-typed reclass (reference: client cells AY14/AY34)."))


PL_ADJ_PREFIX = "adj_pl_"
PL_ADJ_GROUP = "E. PL INR adjustments (optional) - year to date"


def pl_adj_key(line_key: str) -> str:
    return f"{PL_ADJ_PREFIX}{line_key}_lakh"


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


def catalogue(current_period: str, plants: list | None = None, periods: list | None = None, poc: dict | None = None) -> list[dict]:
    """The persisted inputs, WITHOUT any payload: [{skey, speriod, label, unit, kind, default, group, purpose}]. `skey` is the storage
    key, `speriod` the reporting period the value belongs to. Used by the Finance UI to render the entry form; a test pins that it
    names exactly the inputs `plan()` renders, so the two can never drift apart."""
    if poc is None:
        cfg = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "wf4_report_config.json"), encoding="utf-8"))
        poc = {k: v for k, v in cfg["poc_hardcodes"].items() if isinstance(v, dict)}
    out = []
    for key, p in poc.items():
        out.append({"skey": key, "speriod": current_period, "label": p.get("label") or key, "unit": "INR lakh", "kind": "YTD",
                    "default": float(p.get("value") or 0.0),
                    "group": (PL_ADJ_GROUP if key.startswith(PL_ADJ_PREFIX) else
                  "F. Typed reclasses - year to date (optional)" if key in RECLASS_LABELS else "A. Amounts entered by Finance - year to date"),
                    "purpose": f"{p.get('reason') or ''} Source: {p.get('source') or ''}".strip()})
    if plants:
        for key, nm in (("cogs_rmpm", "RM PM"), ("cogs_other", "Other COGS")):
            for pl in plants:
                out.append({"skey": f"{key}:{pl}", "speriod": current_period, "label": f"{nm} - {pl}", "unit": "INR lakh", "kind": "YTD",
                            "default": None, "group": "C. Per-plant COGS inputs", "purpose": "Per-plant COGS input (blank until Finance enters it)."})
        for key, nm in JAPAN_LINES:
            out.append({"skey": f"japan:{key}", "speriod": current_period, "label": f"Japan - {nm}", "unit": "INR lakh", "kind": "YTD",
                        "default": None, "group": "C2. Unit-7 Japan carve-out", "purpose": "Part of Unit-7's figure that belongs to Japan (blank = 0)."})
        for key, nm in QTY_LINES:
            out.append({"skey": f"qty:{key}", "speriod": current_period, "label": f"Qty - {nm}", "unit": "Lakh units", "kind": "YTD",
                        "default": None, "group": "C4. Quantity (lakh units) - Plant wise P&L row 53",
                        "purpose": "No source system holds quantity; typed input, blank shows N/A on row 53/55 (CCPC)."})
        for key, lbl, why in PLANT_EXP_LINES:
            out.append({"skey": f"plant_exp:{key}", "speriod": current_period, "label": lbl, "unit": "INR lakh", "kind": "YTD",
                        "default": None, "group": "C5. Plant wise Exp adjustments (optional)", "purpose": why})
        for pl in plants:
            if pl == "CO":
                continue
            for p in periods or [current_period]:
                out.append({"skey": f"exports_realloc:{pl}:{p}", "speriod": current_period, "label": f"Exports re-allocation - {pl} ({_period_label(p)})",
                            "unit": "INR lakh", "kind": "MONTHLY", "default": None, "group": "C3. Sales Register - Exports re-allocation (per month)",
                            "purpose": "Export sales booked in CO that belong to this plant for that month."})
    return out


# The client's wording for each input (April 26 V2 sheet). The config notes carry old, July-reference cell addresses; not shown.
LABELS = {
    "manpower_reclass_lakh": ("HO to plant manpower reclass (Mapping!B29)", "Cumulative YTD. Finance enters it once the engine has run; Mapping!B29 links here."),
    "sales_promotion_ic_lakh": ("Sales Promotion IC", "Cumulative YTD. Client sheet: PL INR Sales Promotion IC."),
    "intercompany_sales_usd_lakh": ("Inter-company Sales USD", "Cumulative YTD. Client sheet: PL INR Inter-company Sales USD."),
    "meiji_sales_lakh": ("Meiji sales", "Cumulative YTD. Client sheet: PL INR Meiji sales."),
    "adj_ay13_lakh": ("Reclass of EPCG depreciation - Dr Other Income (Cr Depreciation)", "Cumulative YTD. Client sheet AX13 (the Cr to Depreciation mirrors it)."),
    "adj_ay22_lakh": ("Reclass of asset-sale profit - Dr Other Income (Cr Non-Operational Income)", "Cumulative YTD. Client sheet AX22 (0 when there is no profit)."),
    "adj_ay27_residual_lakh": ("Reclass of asset-sale loss/disposal - Dr Non-Operational Income (Cr Loss on sale of asset)", "Cumulative YTD. Client sheet AX27. Lands on Extraordinary Expenses."),
    "adj_ay33_lakh": ("Reclass row 33 (unlabelled in the client sheet)", "Cumulative YTD. Client sheet AX33 (blank in April-August: enter 0)."),
    "other_income_gl_adj_lakh": ("Other income GL adjustment (PL INR AT71)", "Cumulative YTD. Client sheet AT71 (0 in April-August)."),
}
# Typed reclasses (client 2026-11-23): amounts the client types into the AT formula of four lines (Aug/Sep 2026). OPTIONAL: blank = 0, so every earlier
# month's input set stays valid. Cumulative YTD, ADDED to the line (a negative number reduces it).
RECLASS_LABELS = {
    "reclass_cogs_direct_lakh": ("Reclass on Direct COGS", "Cumulative YTD, INR lakh, ADDED to PL INR 'Direct' (COGS). Negative reduces it. Client sheet AT23 (Aug/Sep 2026: -37.55)."),
    "reclass_lab_lakh": ("Reclass on Laboratory expenses", "Cumulative YTD, INR lakh, ADDED to PL INR 'Laboratory expenses'. Client sheet AT34 (Sep 2026: -50)."),
    "reclass_forwarding_lakh": ("Reclass on Forwarding / Distribution", "Cumulative YTD, INR lakh, ADDED to PL INR 'Forwarding / Distribution'. Client sheet AT50 (Aug/Sep 2026: +75.1)."),
    "reclass_rd_expenses_lakh": ("Reclass on R & D Expenses", "Cumulative YTD, INR lakh, ADDED to PL INR 'R & D Expenses'. Client sheet AT52 (Aug 2026: -37.55; Sep 2026: +12.45)."),
}
REQUIRED = set(LABELS)                 # every one of these must be entered (0 when there is none); cogs/japan/re-allocation may be blank


def _saved_index(wf4p: dict) -> dict:
    return {(e["reporting_period"], e["input_key"]): e for e in (wf4p.get("manual_entries") or [])}


def _resolve(saved: dict, speriod: str, skey: str, default=None):
    """-> (value, status text) from the period's ACCEPTED input set (SQL, V0025). No default is ever used: a required input that is not
    in the set shows NOT LOADED (the run is refused before this point, so it never reaches a customer workbook); an optional blank shows
    'Not entered'. `default` is accepted for call-site compatibility and ignored."""
    e = saved.get((speriod, skey))
    if e is None:
        return None, ("NOT LOADED - required" if skey in REQUIRED else "Not entered")
    amt = None if e.get("amount") is None else float(e["amount"])
    origin = (e.get("origin") or "").upper()
    if origin == "CARRIED_FORWARD":
        st_ = f"CARRIED FORWARD from {e.get('carried_from')} - confirm or overtype for this month"
    elif origin == "EMPTY":
        st_ = "NOT ENTERED - no earlier month on file; type this month's value here"
    elif origin == "SEEDED":
        st_ = f"Seeded from the client's own {e.get('carried_from') or 'monthly'} workbook (input set {e.get('set_id')})"
    else:
        when = str(e.get("loaded_utc") or "")[:16]
        st_ = f"Loaded (input set {e.get('set_id')}) from '{e.get('source_file')}' by {e.get('loaded_by')} {when}"
    return amt, st_ + ("; blank" if amt is None else "")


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
    saved = _saved_index(wf4p)
    r = HEADER_ROW + 1
    rows.append({"r": r, "kind": "section", "text": f"A. Amounts entered by Finance - year to date ({_period_label(cur) if cur else ''})"})
    r += 1
    for key in [k for k in LABELS if k in poc]:
        addr = f"'{SHEET}'!$C${r}"
        val, stat = _resolve(saved, cur, key)
        refs[f"hardcode:{key}"] = (addr, float(val or 0.0))
        lbl, why = LABELS[key]
        rows.append({"r": r, "kind": "input", "item": lbl, "period": f"YTD to {_period_label(cur) if cur else ''}",
                     "amount": val, "status": stat, "skey": key, "speriod": cur, "unit": "INR lakh", "mand": "Yes",
                     "purpose": why, "feeds": _feeds(key, defs), "key": key})
        r += 1
    r += 1
    rows.append({"r": r, "kind": "section", "text": "B. Monthly exchange rates (INR per USD) - used by PL USD and BS PL Format"})
    r += 1
    # PL USD Budget-side rate (V0030, 2026-11-21): ONE value for the whole fiscal year, SEPARATE from the monthly
    # Actual rates below -- client feedback PL USD item 1, "don't link with the same actual exchange rate". Confirmed
    # fixed (not monthly) across all 6 real client workbooks April-September 2026: =PL INR/85*100 in every month's
    # Budget column. Stored centrally (ref.parameter 'pl_usd_budget_rate'), same convention as every other POC constant.
    budget_rate_addr = f"'{SHEET}'!$C${r}"
    budget_rate_val = wf4p.get("pl_usd_budget_rate")
    refs["budget_rate"] = (budget_rate_addr, float(budget_rate_val) if budget_rate_val not in (None, "") else None)
    rows.append({"r": r, "kind": "input", "item": "Budget USD rate (fixed for the fiscal year)", "period": "FY 2026-27",
                 "amount": float(budget_rate_val) if budget_rate_val not in (None, "") else None,
                 "status": "Fixed for the fiscal year (ref.parameter) - separate from the monthly Actual rate below", "unit": "INR per USD", "mand": "Yes",
                 "purpose": "Converts every month's Budget INR amount to USD ('000) at ONE fixed rate for the whole year, never that month's own Actual rate. A blank rate shows N/A on PL USD, never a guess.",
                 "feeds": "PL USD row 1, column C - every Budget column", "key": "budget_rate"})
    r += 1
    for p in periods:
        addr = f"'{SHEET}'!$C${r}"
        v = rates.get(p)
        refs[f"rate:{p}"] = (addr, float(v) if v not in (None, "") else None)
        rows.append({"r": r, "kind": "input", "item": f"USD rate - {_period_label(p)}", "period": _period_label(p),
                     "amount": float(v) if v not in (None, "") else None, "status": "From the run FX field (stored in SQL)", "unit": "INR per USD", "mand": "Yes",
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
                val, stat = _resolve(saved, cur, f"{key}:{pl}", None)
                refs[(key, pl)] = (addr, val)
                rows.append({"r": r, "kind": "input", "item": f"{nm} - {pl}", "period": f"YTD to {_period_label(cur) if cur else ''}",
                             "amount": val, "status": stat, "skey": f"{key}:{pl}", "speriod": cur, "unit": "INR lakh", "mand": "No (until COGS is reported)", "purpose": why,
                             "feeds": "Plant wise / Plant wise P&L: COGS rows, Material Consumption, Gross Margin, GM %, Consumption", "key": f"{key}:{pl}"})
                r += 1
        r += 1
        rows.append({"r": r, "kind": "section", "text": "C2. Unit-7 Japan carve-out (INR lakh) - the customer's own sheet carves a Japan column out of Unit-7; "
                                                        "no source system holds it, so enter it here (blank = 0)"})
        r += 1
        for key, nm in JAPAN_LINES:
            addr = f"'{SHEET}'!$C${r}"
            val, stat = _resolve(saved, cur, f"japan:{key}", None)
            refs[("japan", key)] = (addr, val)
            rows.append({"r": r, "kind": "input", "item": f"Japan - {nm}", "period": f"YTD to {_period_label(cur) if cur else ''}",
                         "amount": val, "status": stat, "skey": f"japan:{key}", "speriod": cur, "unit": "INR lakh", "mand": "No", "key": f"japan:{key}",
                         "purpose": "Part of Unit-7's figure that belongs to Japan. 'Plant wise P&L' shows it in the Japan column and "
                                    "shows Unit-7 Non-Japan = Unit-7 less this value. Blank = no carve-out entered.",
                         "feeds": "Plant wise P&L: Unit-7 Non-Japan and Japan columns"})
            r += 1
        r += 1
        rows.append({"r": r, "kind": "section", "text": "C4. Quantity (lakh units) - Plant wise P&L row 53 ('Qty. in lakhs'); no source system holds this at "
                                                        "all (not even GL), so it is typed here. Blank = N/A on row 53 and row 55 (CCPC)."})
        r += 1
        for key, nm in QTY_LINES:
            addr = f"'{SHEET}'!$C${r}"
            val, stat = _resolve(saved, cur, f"qty:{key}", None)
            refs[("qty", key)] = (addr, val)
            rows.append({"r": r, "kind": "input", "item": f"Qty - {nm}", "period": f"YTD to {_period_label(cur) if cur else ''}",
                         "amount": val, "status": stat, "skey": f"qty:{key}", "speriod": cur, "unit": "Lakh units", "mand": "No", "key": f"qty:{key}",
                         "purpose": "Quantity produced/sold, lakh units. No source system (not even GL) holds this; blank = N/A.",
                         "feeds": "Plant wise P&L row 53 (Qty. in lakhs) and row 55 (CCPC $ / 1000)"})
            r += 1
        r += 1
        rows.append({"r": r, "kind": "section", "text": "C5. Plant wise Exp adjustments (INR lakh) - the client's own hand-typed tweaks on 'Plant wise Exp'; "
                                                        "ADDED to that sheet's own live formula (blank = 0), never replacing it"})
        r += 1
        for key, lbl, why in PLANT_EXP_LINES:
            addr = f"'{SHEET}'!$C${r}"
            val, stat = _resolve(saved, cur, f"plant_exp:{key}", None)
            refs[("plant_exp", key)] = (addr, val)
            rows.append({"r": r, "kind": "input", "item": lbl, "period": f"YTD to {_period_label(cur) if cur else ''}",
                         "amount": val, "status": stat, "skey": f"plant_exp:{key}", "speriod": cur, "unit": "INR lakh", "mand": "No", "key": f"plant_exp:{key}",
                         "purpose": why, "feeds": "Plant wise Exp (ADDED to the current month's own cell)"})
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
                val, stat = _resolve(saved, cur, f"exports_realloc:{pl}:{p}")
                refs[("exports_realloc", pl, p)] = (addr, val)
                rows.append({"r": r, "kind": "input", "item": f"Exports re-allocation - {pl}", "period": _period_label(p),
                             "amount": val, "status": stat, "skey": f"exports_realloc:{pl}:{p}", "speriod": cur, "unit": "INR lakh", "mand": "No", "key": f"exports_realloc:{pl}:{p}",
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
    adj_defs = sorted((ld for ld in defs if pl_adj_key(ld["line_key"]) in poc and ld["line_key"] in st.ROW_MAP),
                      key=lambda ld: st.ROW_MAP[ld["line_key"]])
    if adj_defs:
        r += 1
        rows.append({"r": r, "kind": "section", "text": f"E. PL INR adjustments (INR lakh, year to date to {_period_label(cur) if cur else ''}) - optional; one cell per PL INR detail line "
                                                        "that has no other input. The amount is ADDED to the engine value (negative reduces it); blank = 0. Subtotals recalculate."})
        r += 1
        labels = [ld["label"].strip() for ld in defs]
        for ld in adj_defs:
            key, lk = pl_adj_key(ld["line_key"]), ld["line_key"]
            addr = f"'{SHEET}'!$C${r}"
            val, stat = _resolve(saved, cur, key)
            refs[f"hardcode:{key}"] = (addr, float(val or 0.0))
            nm = ld["label"].strip()
            item = nm if labels.count(nm) == 1 else f"{nm} (PL INR row {st.ROW_MAP[lk]})"
            rows.append({"r": r, "kind": "input", "item": item, "period": f"YTD to {_period_label(cur) if cur else ''}",
                         "amount": val, "status": stat, "skey": key, "speriod": cur, "unit": "INR lakh", "mand": "No", "key": key,
                         "purpose": f"Cumulative YTD, INR lakh, ADDED to PL INR '{nm}' (row {st.ROW_MAP[lk]}). Negative reduces it. Blank = 0.",
                         "feeds": _feeds(key, defs)})
            r += 1
    if any(k in poc for k in RECLASS_LABELS):
        # Client feedback (2026-11-28): moved to the LAST section of the sheet (was "A2", right after "A") --
        # same four inputs, same keys, nothing else about them changed.
        r += 1
        rows.append({"r": r, "kind": "section", "text": f"F. Typed reclasses - year to date ({_period_label(cur) if cur else ''}) - optional; amounts the client types into a line's own formula (blank = 0)"})
        r += 1
        for key in [k for k in RECLASS_LABELS if k in poc]:
            addr = f"'{SHEET}'!$C${r}"
            val, stat = _resolve(saved, cur, key)
            refs[f"hardcode:{key}"] = (addr, float(val or 0.0))
            lbl, why = RECLASS_LABELS[key]
            rows.append({"r": r, "kind": "input", "item": lbl, "period": f"YTD to {_period_label(cur) if cur else ''}",
                         "amount": val, "status": stat, "skey": key, "speriod": cur, "unit": "INR lakh", "mand": "No",
                         "purpose": why, "feeds": _feeds(key, defs), "key": key})
            r += 1
    return {"rows": rows, "refs": refs, "period": cur}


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
    # `period_suffix` is only set by the Finance UI's downloadable template ("current month only"); the generated workbook leaves it empty.
    ws.write_string(1, 0, f"Reporting period: {plan_.get('period') or ''}{plan_.get('period_suffix') or ''}", note)
    ws.write_string(2, 0, "Yellow cells are the ONLY cells to edit. Type this month's values here and every other sheet updates by formula. "
                          "Where the Load status says CARRIED FORWARD, the figure is last month's and needs confirming or overtyping.", note)
    for c, h in enumerate(("Input", "Reporting period", "Amount", "Unit", "Mandatory", "Explanation / business purpose", "Feeds (sheet / line)", "Load status", "Input key")):
        ws.write_string(HEADER_ROW - 1, c, h, hdr)
    ws.set_row(HEADER_ROW - 1, 26.4)
    for row in plan_["rows"]:
        r0 = row["r"] - 1
        if row["kind"] == "section":
            for c in range(9):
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
            ws.write_string(r0, 7, row.get("status") or "", wrap)
            # only real, upload-supported input keys: the revision-phase reader refuses anything else (`no_reupload`
            # rows, e.g. the Qty section, have no SQL column yet -- blank here so they are silently skipped, not refused)
            ws.write_string(r0, 8, "" if row.get("no_reupload") else (row.get("skey") or ""), txt)
        else:
            ws.write_string(r0, COL_ITEM, row["item"], wrap)
            for c in (COL_PERIOD, COL_AMOUNT, COL_UNIT, COL_MAND):
                ws.write_blank(r0, c, None, txt)
            ws.write_string(r0, COL_PURPOSE, row["purpose"], wrap)
            ws.write_string(r0, COL_FEEDS, "Not connected", wrap)
    for c, w in zip(range(9), (42, 18, 16, 14, 11, 70, 52, 44, 30)):
        ws.set_column(c, c, w)
    ws.freeze_panes(HEADER_ROW, 1)
    return ws
