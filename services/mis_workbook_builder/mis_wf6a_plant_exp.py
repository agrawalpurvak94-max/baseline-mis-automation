"""WF-6A -- the `Plant wise Exp` sheet (customer request 2026-11-18; reference = `Trial MIS\\Medreich India - Trial - 2.xlsx`).

What the reference sheet is (read from the workbook): a title band, then one block per month of the fiscal year, stacked 13 rows
apart -- label row ("(in INR Lakhs)"), header row (month | Description | Unit-1 | Unit-3 | Unit-7 | Unit-8), six manufacturing
expense lines, Total Manufacturing expenses, Depreciation, Total Expenses -- and a final `YTD <month>` block that links to
`Plant wise`. Earlier months are frozen monthly figures; the CURRENT month is the balancing figure `YTD - earlier months`.

How it is built here (nothing pasted by hand):
  * YTD block: links to `Plant wise` (same cells as the reference);
  * earlier months: the stored cumulative figures of each month's own run (SQL `mis.usp_wf6_get_plant_exp_history`, read from the
    latest successful WF-4 run per period -- the client's RAW TBs are cumulative), folded into the same plant columns with the
    SAME rules as `Plant wise`; month = that cumulative less the previous one. A month with no stored run shows N/A (never 0);
  * current month: a live formula, `=IF(COUNT(earlier months)=n, YTD - SUM(earlier months), "N/A")`;
  * formatting: the reference's own cell styles, copied block by block (month blocks from the first reference block, the YTD block
    from the reference YTD block), so colours, fonts, borders and number formats are the customer's.
Only the four manufacturing plants the reference shows are included (Unit-1, Unit-3, Unit-7, Unit-8); Conversion Charges is not on
this sheet in the reference either.
"""
from __future__ import annotations

import copy

import mis_wf5_workbook as wf5
import mis_wf6a_pl_bs as plbs
import mis_wf6a_plant_sheets as plant

SHEET = "Plant wise Exp"
REF_PROFILE = "Plant wise Exp (reference)"
PLANTS = [("Unit-1", ["1410"], 2), ("Unit-3", ["1130"], 4), ("Unit-7", ["1170"], 8), ("Unit-8", ["1180"], 9)]   # label, profit centres, Plant wise col (0-idx)
LINES = [("mfg_manpower", "Man power Cost", 29), ("mfg_energy", "Energy Cost", 30), ("mfg_facility", "Facility Maintenance", 31),
         ("mfg_lab", "Laboratory expenses", 32), ("mfg_consumables", "General Consumables", 33), ("mfg_admin", "Admin Overheads", 34)]
DEP_KEY, DEP_LABEL, DEP_PW_ROW = "depreciation", "Depreciation", 39
UNIT7_CI = 2                                 # PLANTS index of Unit-7 (column E, c0 = 2 + UNIT7_CI = 4)
# Client feedback 2026-11-24: two typed Plant wise Exp adjustments (Manual Entries section C5, mis_wf6a_manual_entries.PLANT_EXP_LINES),
# ADDED to the CURRENT MONTH's own live formula for the given (line key, plant index) -- never replacing it. (line_key, ci) -> manual key.
MANUAL_ADJ_MAP = {(LINES[2][0], UNIT7_CI): "facility_maint_unit7",     # "mfg_facility" / Unit-7 -- client's own E9, e.g. +8
                   (DEP_KEY, UNIT7_CI): "depreciation_unit7"}          # Depreciation / Unit-7 -- client's own AY14/AY34 reclass
BLOCK, FIRST_LABEL_ROW = 13, 5
REF_YTD_FIRST_ROW = 171                      # label row of the reference's YTD block (April 26 V2; was 207 in the superseded Trial-2 layout)
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MONFULL = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


def _remap_profile(base: dict, n_months: int) -> dict:
    """The reference profile is laid out for the reference's own rows; copy its cell styles block by block onto this build's rows."""
    cells = {}
    ref_cells = {}
    for key, sid in base["cells"].items():
        r, c = (int(x) for x in key.split(","))
        ref_cells[(r, c)] = sid
    rowh_ref = {int(k): v for k, v in base["props"].get("rowh", {}).items()}
    rowh = {}

    def copy_rows(ref_first, ref_n, our_first):
        for off in range(ref_n):
            for (r, c), sid in ref_cells.items():
                if r == ref_first + off:
                    cells[f"{our_first + off},{c}"] = sid
            if ref_first + off in rowh_ref:
                rowh[our_first + off] = rowh_ref[ref_first + off]

    copy_rows(1, 4, 1)                                                     # title band
    for k in range(n_months):
        copy_rows(FIRST_LABEL_ROW, BLOCK, FIRST_LABEL_ROW + BLOCK * k)      # month blocks <- the reference's first block
    copy_rows(REF_YTD_FIRST_ROW, BLOCK, FIRST_LABEL_ROW + BLOCK * n_months)  # YTD block <- the reference YTD block
    prof = copy.deepcopy(base)
    prof["sheet"] = SHEET
    prof["cells"] = cells
    prof["props"] = dict(prof["props"], rowh={str(k): v for k, v in rowh.items()})
    return prof


def add_sheet(wb, current_period: str):
    """Registers this build's remapped style profile, then adds the (still empty) worksheet so the tab sits where the caller wants it."""
    kc = plbs.fiscal_year_months(current_period).index(current_period)
    base = getattr(wb, "_profiles", {}).get(REF_PROFILE)
    if base is not None:
        wb._profiles[SHEET] = _remap_profile(base, kc + 1)
    return wb.add_worksheet(SHEET)


def _hist_facts(rows: list) -> dict:
    """flat history rows -> {period: [fact-like dicts]} usable by plant._fold."""
    out: dict = {}
    for r in rows:
        key = (r["op_main"], r["op_mapping"])
        per = out.setdefault(r["reporting_period"], {})
        f = per.setdefault(key, {"op_main": r["op_main"], "op_mapping": r["op_mapping"], "units": {}})
        f["units"][str(r["profit_centre"])] = f["units"].get(str(r["profit_centre"]), 0.0) + float(r["amount_lakh"])
    return {p: list(d.values()) for p, d in out.items()}


def write(ws, fmt, cfg: dict, current_period: str, pw: dict, history_rows: list | None, manual_refs: dict | None = None):
    periods = plbs.fiscal_year_months(current_period)
    kc = periods.index(current_period)
    specs = {k: (terms, sign) for k, terms, sign in wf5._iter_detail_line_specs(cfg)}
    hist = _hist_facts(history_rows or [])
    PV = pw["V"]
    MV: dict = {}                                  # (month index, line key, plant index) -> that month's value
    keys = [(k, lab, pwr) for k, lab, pwr in LINES] + [(DEP_KEY, DEP_LABEL, DEP_PW_ROW)]

    def ytd_hist(period, key, pcs):
        facts = hist.get(period)
        if facts is None:
            return None
        terms, sign = specs[key]
        return plant._fold(facts, terms, pcs, sign)

    ws.merge_range(1, 0, 1, 5, "Medreich Limited")
    ws.merge_range(2, 0, 2, 5, "Plant wise Expenses")
    L = wf5._idx_to_col_letter
    pwq = f"'{plant.PW_SHEET}'!"

    def block(k, label):
        r0 = FIRST_LABEL_ROW + BLOCK * k          # label row (1-indexed)
        h = r0 + 1
        ws.write_string(r0 - 1, 5, "(in INR Lakhs)")
        ws.merge_range(h - 1, 0, h + 8, 0, label)
        # xlsxwriter styles a merged range with its top-left format, so the reference's bottom edge on the last row of the
        # month label (A15 / A181 in the client's workbook) would be lost; the last cell is re-written with its own style.
        ws.write_blank(h + 8, 0, None)
        ws.write_string(h - 1, 1, "Description")
        for ci, (pl_label, _, _) in enumerate(PLANTS):
            ws.write_string(h - 1, 2 + ci, pl_label)
        for i, (key, lab, _) in enumerate(keys[:6]):
            ws.write_string(h + i, 1, lab)
        ws.write_string(h + 6, 1, "Total Manufacturing expenses ")
        ws.write_string(h + 7, 1, DEP_LABEL)
        ws.write_string(h + 8, 1, "Total Expenses")
        return h                                    # header row; data rows h+1 .. h+9

    def totals(h, V):
        for ci in range(len(PLANTS)):
            c0 = 2 + ci
            c = L(c0)
            vals = [V.get((h + 1 + i, c0)) for i in range(6)]
            mf = round(sum(vals), 6) if all(plant._num(x) for x in vals) else "N/A"
            ws.write_formula(h + 6, c0, f'=IF(COUNT({c}{h + 1}:{c}{h + 6})<6,"N/A",SUM({c}{h + 1}:{c}{h + 6}))', fmt["money"], mf)
            V[(h + 7, c0)] = mf
            dep = V.get((h + 8, c0))
            te = round(mf + dep, 6) if plant._num(mf) and plant._num(dep) else "N/A"
            ws.write_formula(h + 8, c0, f'=IF(AND(ISNUMBER({c}{h + 7}),ISNUMBER({c}{h + 8})),{c}{h + 7}+{c}{h + 8},"N/A")', fmt["money"], te)
            V[(h + 9, c0)] = te

    # ---- YTD block first in the cell model (months at / after the current one read it) --------------------------------
    yh_label = f"YTD {MONFULL[int(current_period[5:7]) - 1]} -{current_period[2:4]}"
    n_blocks = kc + 1
    VY: dict = {}
    yh = block(n_blocks, yh_label)
    for ci, (pl_label, pcs, pwc) in enumerate(PLANTS):
        c0 = 2 + ci
        for i, (key, lab, pwr) in enumerate(keys):
            r = yh + 1 + i if i < 6 else yh + 8
            v = PV.get((pwr, pwc))
            ws.write_formula(r - 1, c0, f"={pwq}{L(pwc)}{pwr}", fmt["money"], v if v is not None else "N/A")
            VY[(r, c0)] = v
    totals(yh, VY)

    # ---- month blocks ---------------------------------------------------------------------------------------------------
    month_rows: dict = {}                          # (k, key, ci) -> (row, col) of that month's cell
    for k in range(kc + 1):
        p = periods[k]
        label = f"{MON[int(p[5:7]) - 1]}-{p[2:4]}"
        h = block(k, label)
        V: dict = {}
        for ci, (pl_label, pcs, pwc) in enumerate(PLANTS):
            c0 = 2 + ci
            c = L(c0)
            for i, (key, lab, pwr) in enumerate(keys):
                r = h + 1 + i if i < 6 else h + 8
                month_rows[(k, key, ci)] = (r, c0)
                if k < kc:
                    cur = ytd_hist(p, key, pcs)
                    prev = ytd_hist(periods[k - 1], key, pcs) if k > 0 else 0.0
                    if cur is None or prev is None:
                        ws.write_string(r - 1, c0, "N/A")
                        V[(r, c0)] = "N/A"
                    else:
                        v = round(cur - prev, 6) + 0.0
                        ws.write_number(r - 1, c0, v, fmt["money"])
                        V[(r, c0)] = v
                else:
                    yrow = yh + 1 + i if i < 6 else yh + 8
                    earlier = [f"{c}{month_rows[(j, key, ci)][0]}" for j in range(kc)]
                    yv = VY.get((yrow, c0))
                    # Client feedback 2026-11-24: the client's own hand-typed Plant wise Exp adjustment (Manual Entries C5),
                    # ADDED on top of this cell's own live formula -- never replacing it -- for the current month only.
                    adj_ref = (manual_refs or {}).get(("plant_exp", MANUAL_ADJ_MAP[(key, ci)])) if (key, ci) in MANUAL_ADJ_MAP else None
                    adj_addr, adj_val = (adj_ref[0], adj_ref[1]) if adj_ref else (None, None)
                    adj_term = f"+N({adj_addr})" if adj_addr else ""
                    adj_amt = float(adj_val) if adj_val not in (None, "") else 0.0
                    if not earlier:
                        if adj_addr:
                            v = round(yv + adj_amt, 6) if plant._num(yv) else "N/A"
                            ws.write_formula(r - 1, c0, f'=IF(ISNUMBER({c}{yrow}),{c}{yrow}{adj_term},"N/A")', fmt["money"], v)
                        else:
                            ws.write_formula(r - 1, c0, f"=+{c}{yrow}", fmt["money"], yv if yv is not None else "N/A")
                            v = yv
                        V[(r, c0)] = v
                    else:
                        prior = [MV[(j, key, ci)] for j in range(kc)]
                        ok = plant._num(yv) and all(plant._num(x) for x in prior)
                        v = round(yv - sum(prior) + adj_amt, 6) + 0.0 if ok else "N/A"
                        ws.write_formula(r - 1, c0, f'=IF(COUNT({",".join(earlier)})={kc},+{c}{yrow}-SUM({",".join(earlier)}){adj_term},"N/A")',
                                         fmt["money"], v)
                        V[(r, c0)] = v
        totals(h, V)
        for ci in range(len(PLANTS)):
            for i, (key, lab, pwr) in enumerate(keys):
                r, c0 = month_rows[(k, key, ci)]
                MV[(k, key, ci)] = V.get((r, c0))
    return {"ytd": VY}

