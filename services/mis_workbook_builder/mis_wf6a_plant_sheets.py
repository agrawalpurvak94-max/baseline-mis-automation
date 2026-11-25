"""WF-6A -- `Plant wise`, `Plant wise P&L` and `Plant wise income and exp pivot` in the customer's own layout
(customer feedback round 3, 2026-11-18: "no format matched -- there should be multiple pivots, not one big pivot, follow the
colour palette"; reference = `Trial MIS\\Medreich India - Trial - 2.xlsx`).

What the reference sheets are (read from the workbook, not assumed):
  * `Plant wise`: 11 unit columns C..M -- Unit-1 (1410), Unit-2 (1120), Unit-3 (1130), Unit-5 (1150), Unit-6 (1460), R & D (1510),
    Unit-7 (1170), Unit-8 (1180), Unit-4 (1700), SC (1715), CO (1000+1010+1900+1910) -- and Total in N; rows 6..44.
  * `Plant wise P&L`: a presentation of `Plant wise`: Unit-1, Unit-3, Unit-7 (Non-Japan | Japan), Unit-8, Unit-4, SC, Warehouse (=CO),
    R & D, Total; rows 7..55.
  * `Plant wise income and exp pivot`: SIX pivots on Current month PL, units across, each with its own page filter.
Profit centre 1799 has no column in the customer's layout (their Total omits it too); it is disclosed in a note, never dropped silently.

How the cells are made (simpler than the old engine, same business rules): every `Plant wise` amount is a live SUMIFS over
`Current month PL` using the SAME fold definitions as WF-5's approved config (`wf5_report_config.json`: which Groupings make
Exports, Man power Cost, ...); no pivot cell addresses are referenced, so a refreshed pivot can never shift a figure. Cached values
are computed by the same fold in Python (python twin), so Excel's recalculation reproduces them.
Nothing is invented: per-plant RM PM / Other COGS and the Unit-7 Japan carve-out are blank yellow inputs on `Manual Entries`
(N/A / zero until entered); Hedging, Finance Cost, PAT, Qty and CCPC have no source and show N/A.
"""
from __future__ import annotations

import mis_wf4_workbook as wf4
import mis_wf5_workbook as wf5
import mis_wf6a_mapping as mapping

PW_SHEET, PL_SHEET, PIVOT_SHEET = "Plant wise", "Plant wise P&L", "Plant wise income and exp pivot"
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]

# (label, profit centres)  -- the reference's own column order and membership
COLS = [("Unit-1", ["1410"]), ("Unit-2", ["1120"]), ("Unit-3", ["1130"]), ("Unit-5", ["1150"]), ("Unit-6", ["1460"]),
        ("R & D", ["1510"]), ("Unit-7", ["1170"]), ("Unit-8", ["1180"]), ("Unit-4", ["1700"]), ("SC", ["1715"]),
        ("CO", ["1000", "1010", "1900", "1910"])]
LABELS = [c[0] for c in COLS]
C0 = 2                                  # column C
TOT0 = C0 + len(COLS)                   # column N (0-indexed 13)
L = wf5._idx_to_col_letter

# Plant wise rows: (row, kind, key, label)
PW_ROWS = [
    (6, "top_income", None, "Income"), (7, "top_expenses", None, "Expenses"), (8, "na", None, "Finance Cost"), (9, "na", None, "PAT"),
    (10, "top_consumption", None, "Consumption"), (12, "top_gm", None, "Gross Margin"),
    (15, "header", None, "Sales"),
    (16, "detail", "exports", "Exports"), (17, "detail", "domestic", "Domestic"),
    (18, "na", "hedging", "Hedging / Realised Gain/ (loss)"),
    (19, "detail", "toll_manufacturing", "Toll Manufacturing"), (20, "detail", "product_development", "Product Development"),
    (21, "detail", "export_incentives", "Export Incentives"), (22, "detail", "other_income", "Other Income"),
    (23, "sum", "total_income", "Total Income"),
    (24, "cogs", "cogs_rmpm", "RM PM"), (25, "cogs", "cogs_other", "Other cogs"), (26, "material", "material_consumption", "Material Consumption"),
    (28, "header", None, "Manufacturing Expenses:"),
    (29, "detail", "mfg_manpower", "Man power Cost"), (30, "detail", "mfg_energy", "Energy Cost"),
    (31, "detail", "mfg_facility", "Facility Maintenance"), (32, "detail", "mfg_lab", "Laboratory expenses"),
    (33, "detail", "mfg_consumables", "General Consumables"), (34, "detail", "mfg_admin", "Admin Overheads"),
    (35, "detail", "mfg_conversion", "Conversion Charges"),
    (36, "sum", "mfg_subtotal", "Sub-total"), (39, "detail", "depreciation", "Depreciation"),
    (41, "total_expenses", None, "Total Expenses"), (43, "gross_profit", None, "Gross Profit"), (44, "cash_profit", None, "Cash profit "),
]
# Finance Cost / PAT rows: no source and no figures in the client's own sheets -> hidden (client 2026-11-23)
# 2026-11-24 (client feedback round, item 1/4/5/6): row 18 (Hedging, Plant wise) and the Plant wise P&L summary block
# (rows 6-13) plus the two blank gap rows before the "Sales" header (15-16) and the Hedging row (20) also have no
# source and no figures in the client's own sheets -- hidden, not deleted, same convention and same reason as rows
# 8/9/9/10 before them. Row 20 ("remove row 20") IS present, labelled, in the client's own reference workbook too
# (checked directly: `Plant wise P&L`!B20 = "Hedging / Realized Gain/ (loss)") -- it is not structurally absent there,
# so "remove" is read the same way every other "remove"/"hide" item in this project is: hide it.
PW_HIDDEN_ROWS = (8, 9, 18)          # Plant wise
PL_HIDDEN_ROWS = (6, 7, 8, 9, 10, 11, 12, 13, 15, 16, 20)         # Plant wise P&L
INCOME_KEYS = {"exports", "domestic", "toll_manufacturing", "product_development", "export_incentives", "other_income"}
MFG_EXPENSE_KEYS = {"mfg_manpower", "mfg_energy", "mfg_facility", "mfg_lab", "mfg_consumables", "mfg_admin", "mfg_conversion"}
# OBR-14 / PWA-5 (client feedback item 3/9, 2026-11-24): the client's own CO column is hard-zeroed on every
# Manufacturing-expense detail row ("=(...)/100000*0", read directly from the reference workbook's own formula bar --
# every one of rows 29-35 column M carries this exact *0 suffix). This is the SAME OBR-14 override the shared WF-5
# config (`exclude_profitcentres_from_mfg_expense`) already discloses and deliberately leaves `apply: false` for the
# STANDALONE WF-5 tabs ("WF-5 shows CO's real spend so Total reconciles" -- a different presentation's own choice,
# untouched here). The final workbook's `Plant wise`/`Plant wise P&L` are a SEPARATE presentation this module owns
# end to end, and the client has now explicitly confirmed (this feedback round) that THIS presentation should match
# their own sheet -- so it is applied here, unconditionally, for these profit centres only.
OBR14_ZERO_PCS = ("1000", "1010", "1900", "1910")


def _title(period: str) -> str:
    y, m = int(period[:4]), int(period[5:7])
    y0 = y if m >= 4 else y - 1
    return f"OPERATING STATEMENT FOR April {y0} to {MONTHS[m - 1]} {y}"


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _fold(facts, terms, pcs, sign):
    """Python twin of the SUMIFS fold: sum of the profit-centre columns `pcs` over facts whose Main grouping (and Grouping,
    when the term lists any) match."""
    tot = 0.0
    for f in facts:
        for main, groupings in terms:
            if f["op_main"] != main:
                continue
            if groupings and f["op_mapping"] not in groupings:
                continue
            tot += sum(float((f.get("units") or {}).get(pc, 0.0)) for pc in pcs)
    return sign * tot


def _ratio(num, den):
    if not (_num(num) and _num(den)):
        return "N/A"
    return "" if den == 0 else num / den


def _hide_rows(ws, rows1):
    """Hide these 1-indexed rows (client 2026-11-23: Finance Cost and PAT have no figures in the client's own sheets either). Hidden, not deleted, so no
    row below moves and no formula or ROW_MAP reference changes. A styled sheet applies it in `finalize`; a plain xlsxwriter sheet is hidden directly."""
    if hasattr(type(ws), "force_hidden_rows"):
        ws.force_hidden_rows(r - 1 for r in rows1)
    else:
        for r in rows1:
            ws.set_row(r - 1, None, None, {"hidden": True})


def write_plant_wise(wb, fmt, cfg: dict, unit_order: list, facts: list, period: str, cogs_refs: dict | None, ws=None):
    """-> {"row_of": {key: row}, "V": {(row, col0): value}} (python-twin values, "N/A" where the sheet shows N/A)."""
    ws = ws or wb.add_worksheet(PW_SHEET)
    specs = {k: (terms, sign) for k, terms, sign in wf5._iter_detail_line_specs(cfg)}
    V: dict = {}
    row_of = {}
    ws.write_string(0, 0, "MEDREICH LIMITED")
    ws.write_string(2, 1, _title(period))
    ws.write_string(2, TOT0, "INR Lakhs")
    for ci, lab in enumerate(LABELS):
        ws.write_string(3, C0 + ci, lab)
    ws.write_string(3, TOT0, "Total")

    def put(r, c0, formula, val):
        V[(r, c0)] = val
        ws.write_formula(r - 1, c0, formula, fmt["money"], val if val != "" else "")

    # the summary block (rows 6-12) reads rows further down, so it is computed after them
    for r, kind, key, label in sorted(PW_ROWS, key=lambda x: x[1].startswith("top_")):
        ws.write_string(r - 1, 1, label)
        if key:
            row_of[key] = r
        if kind == "header":
            continue
        cols = list(range(len(COLS)))
        if kind == "na":
            for c0 in [C0 + ci for ci in cols] + [TOT0]:
                V[(r, c0)] = "N/A"
                ws.write_string(r - 1, c0, "N/A")
            continue
        if kind == "detail":
            terms, sign = specs[key]
            sp = "-" if key in INCOME_KEYS else ""
            for ci, (lab, pcs) in enumerate(COLS):
                if key in MFG_EXPENSE_KEYS and set(pcs) == set(OBR14_ZERO_PCS):
                    # OBR-14 / PWA-5 (client feedback item 3/9): the client's own CO column is hard-zeroed on every
                    # Manufacturing-expense detail row -- reproduce that exactly, not the real GL spend.
                    put(r, C0 + ci, "=0", 0.0)
                    continue
                f = wf5._unit_sum_formula_for_column(terms, {"profit_centres": [pc for pc in pcs if pc in unit_order]}, unit_order, sp)
                v = _fold(facts, terms, pcs, sign)
                if key == "other_income":
                    # Client feedback item 2 (M22) established that the client's own CO "Other Income"
                    # (PWA-4/PWA-11, OBR-4/OBR-13) does NOT include the cross-section "Non Operational
                    # Income" fold term -- that fix was applied CO-only. Real July client-workbook
                    # comparison (2026-11-25) shows the same cross-section term also inflates every OTHER
                    # plant column (Unit-1/3/7/8, R&D) vs the client's real figures by exactly that fold's
                    # value, while columns with no Non-Operational-Income activity were already unaffected.
                    # Drop the cross-section term for every column; CO additionally nets out the two WF-4
                    # POC reclass hardcodes (adj_ay13 = EPCG, adj_ay22 = asset-sale profit) plus the
                    # disclosed flat -10 lakh nudge (PWA-4), same as before.
                    oi_terms = terms[:1]
                    f = wf5._unit_sum_formula_for_column(oi_terms, {"profit_centres": [pc for pc in pcs if pc in unit_order]}, unit_order, sp)
                    v = _fold(facts, oi_terms, pcs, sign)
                    if lab == "CO" and cogs_refs:
                        extra_addrs = []
                        for hk in ("adj_ay13_lakh", "adj_ay22_lakh"):
                            ref = cogs_refs.get(("hc", hk))
                            if ref:
                                extra_addrs.append(ref[0])
                                v -= (ref[1] or 0.0)
                        v -= 10.0
                        if extra_addrs:
                            f += f"-SUM({','.join(extra_addrs)})"
                        f += "-10"
                if key == "exports" and cogs_refs:
                    # Sales Register export re-allocation (Manual Entries C3): plants gain what they are entered, CO gives up the total
                    if lab == "CO":
                        allr = cogs_refs.get(("exports_realloc_all",))
                        if allr:
                            f += f"-SUM({allr[0]})"
                            v -= sum(x[1] or 0.0 for k, x in cogs_refs.items() if k[0] == "exports_realloc")
                    else:
                        rng = cogs_refs.get(("exports_realloc_rng", lab))
                        if rng:
                            f += f"+SUM({rng[0]})"
                            v += sum(x[1] or 0.0 for k, x in cogs_refs.items() if k[0] == "exports_realloc" and k[1] == lab)
                put(r, C0 + ci, f, round(v, 6) + 0.0)
            put(r, TOT0, f"=SUM({L(C0)}{r}:{L(TOT0 - 1)}{r})", round(sum(V[(r, C0 + ci)] for ci in cols), 6))
        elif kind == "sum":
            first, last = (16, 22) if key == "total_income" else (29, 35)
            for c0 in [C0 + ci for ci in cols] + [TOT0]:
                put(r, c0, f"=SUM({L(c0)}{first}:{L(c0)}{last})", round(sum(V[(rr, c0)] for rr in range(first, last + 1)
                                                                              if _num(V.get((rr, c0)))), 6))
        elif kind == "cogs":
            for ci, lab in enumerate(LABELS):
                ref = (cogs_refs or {}).get((key, lab))
                if ref:
                    put(r, C0 + ci, f'=IF(ISNUMBER({ref[0]}),{ref[0]},"N/A")', ref[1] if ref[1] is not None else "N/A")
                else:
                    V[(r, C0 + ci)] = "N/A"
                    ws.write_string(r - 1, C0 + ci, "N/A")
            a, b = L(C0), L(TOT0 - 1)
            nums = [V[(r, C0 + ci)] for ci in cols]
            tv = round(sum(nums), 6) if all(_num(x) for x in nums) else "N/A"
            put(r, TOT0, f'=IF(COUNT({a}{r}:{b}{r})<{len(COLS)},"N/A",SUM({a}{r}:{b}{r}))', tv)
        elif kind == "material":
            for c0 in [C0 + ci for ci in cols] + [TOT0]:
                a, b = V.get((24, c0)), V.get((25, c0))
                put(r, c0, f'=IF(COUNT({L(c0)}24:{L(c0)}25)=2,{L(c0)}24+{L(c0)}25,"N/A")',
                    round(a + b, 6) if _num(a) and _num(b) else "N/A")
        elif kind in ("total_expenses", "gross_profit", "cash_profit", "top_income", "top_expenses", "top_consumption", "top_gm"):
            for c0 in [C0 + ci for ci in cols] + [TOT0]:
                c = L(c0)
                g = lambda rr: V.get((rr, c0))
                mc = g(26)
                if kind == "total_expenses":       # = Sub-total + Depreciation (+ Material Consumption once it is entered)
                    put(r, c0, f"={c}36+{c}39+IF(ISNUMBER({c}26),{c}26,0)", round(g(36) + g(39) + (mc if _num(mc) else 0.0), 6))
                elif kind == "gross_profit":
                    put(r, c0, f"={c}23-{c}41", round(g(23) - g(41), 6))
                elif kind == "cash_profit":
                    put(r, c0, f"={c}43+{c}39", round(g(43) + g(39), 6))
                elif kind == "top_income":
                    put(r, c0, f"={c}23", g(23))
                elif kind == "top_expenses":
                    put(r, c0, f"={c}36+{c}39", round(g(36) + g(39), 6))
                elif kind == "top_consumption":
                    put(r, c0, f'=IF(ISNUMBER({c}26),IF(({c}16+{c}17)=0,"",{c}26/({c}16+{c}17)),"N/A")', _ratio(mc, g(16) + g(17)))
                else:
                    put(r, c0, f'=IF(ISNUMBER({c}26),IF(({c}16+{c}17)=0,"",({c}16+{c}17-{c}26)/({c}16+{c}17)),"N/A")',
                        _ratio((g(16) + g(17) - mc) if _num(mc) else None, g(16) + g(17)))
    ws.write_string(45, 1, "Profit centre 1799 has no column in this layout (the customer's own sheet leaves it out of Total too) - its "
                           "figures are on 'Current month PL'. RM PM / Other cogs and the Japan carve-out are inputs on 'Manual Entries'.")
    _hide_rows(ws, PW_HIDDEN_ROWS)
    return {"row_of": row_of, "V": V}


# ---- Plant wise P&L ---------------------------------------------------------------------------
# P&L column (0-indexed) -> Plant wise column (0-indexed)
PLC = {2: 2, 3: 4, 4: 8, 6: 9, 7: 10, 8: 11, 9: 12, 10: 7}           # C<-C, D<-E, E<-I, G<-J, H<-K, I<-L, J<-M, K<-H
PL_HEAD = {2: "Unit-1", 3: "Unit-3", 4: "Unit-7", 6: "Unit-8", 7: "Unit-4", 8: "SC", 9: "Warehouse", 10: "R & D"}
JAPAN_COL = 5                                                          # F
PL_TOT = 11                                                            # L
# P&L row -> (kind, Plant wise row, label, japan key)
PLR = [
    (7, "link", 6, "Income", None), (8, "link", 7, "Expenses", None), (9, "text", None, "Finance Cost", None), (10, "text", None, "PAT", None),
    (11, "link", 10, "Consumption", None), (13, "link", 12, "Gross Margin", None),
    (17, "header", None, "Sales", None),
    (18, "link", 16, "Exports", "exports"), (19, "link", 17, "Domestic", "domestic"), (20, "link", 18, "Hedging / Realized Gain/ (loss)", None),
    (21, "link", 19, "Toll Manufacturing", "toll_manufacturing"), (22, "link", 20, "Product Development", "product_development"),
    (23, "link", 21, "Export Incentives", "export_incentives"), (24, "link", 22, "Other Income", "other_income"),
    (25, "sum", (18, 24), "Total Income", None),
    (26, "link", 24, "COGS - RMPM", "cogs_rmpm"), (27, "link", 25, "COGS - Other", None), (28, "mc", None, "Material Consumption", None),
    (30, "gm", None, "Gross Margin ", None), (31, "gmp", None, "Gross Margin %", None),
    (33, "header", None, "Manufacturing Expenses:", None),
    (34, "link", 29, "Man power Cost", None), (35, "link", 30, "Energy Cost", None), (36, "link", 31, "Facility Maintenance", None),
    (37, "link", 32, "Laboratory expenses", None), (38, "link", 33, "General Consumables", None), (39, "link", 34, "Admin Overheads", None),
    (40, "link", 35, "Conversion Charges", None), (41, "sum", (34, 40), "Total", None),
    (44, "link", 39, "Depreciation", None),
    (46, "totexp", None, "Total Expenses", None), (48, "np", None, "Net Profit", None), (49, "npp", None, "Net Profit %", None),
    (50, "cp", None, "Cash profit ", None), (51, "cpp", None, "Cash profit  %", None),
    (53, "qty", None, "Qty. in lakhs", None), (55, "ccpc", None, "CCPC $ / 1000", None),
]
# Client feedback 2026-11-24 item 7/8: the client's own Warehouse (CO) column at these two rows is a LITERAL 0, not a
# link to 'Plant wise' (checked directly: `Plant wise P&L`!J23 and !J24 are bare numeric 0 cells, not formulas,
# while every other row in that column IS a "='Plant wise'!M.." formula) -- reproduced exactly, not guessed.
PL_WAREHOUSE_ZERO_ROWS = {23, 24}
PL_WAREHOUSE_COL = 9           # J
# Client feedback item 12: quantity input keys for row 53, keyed by data-column index (0-indexed Plant wise P&L col).
QTY_COL_KEYS = {2: "Unit-1", 3: "Unit-3", 6: "Unit-8"}         # C, D, G -- plain per-plant inputs
QTY_TOTAL_COLS = (2, 3, 4, 6)                                   # Total (row 53/55 col L) = C+D+E+G, matching the reference's own formula verbatim (never includes F/Japan, which is already netted into E)


def write_plant_wise_pl(wb, fmt, period: str, pw: dict, manual_refs: dict | None, ws=None):
    ws = ws or wb.add_worksheet(PL_SHEET)
    PV = pw["V"]
    V: dict = {}
    ws.write_string(0, 0, "MEDREICH LIMITED")
    ws.write_string(2, 1, _title(period))
    ws.write_string(3, PL_TOT, "INR Lakhs")
    ws.write_string(4, 1, "Particulars")
    for c0, lab in PL_HEAD.items():
        if c0 == 4:
            ws.merge_range(4, 4, 4, 5, "Unit-7", fmt["hdr"])
        else:
            ws.write_string(4, c0, lab)
    ws.write_string(4, PL_TOT, "Total")
    ws.write_string(13, 4, "Non-Japan")
    ws.write_string(13, 5, "Japan")
    pwq = f"'{PW_SHEET}'!"
    data_cols = [2, 3, 4, 5, 6, 7, 8, 9, 10]

    def put(r, c0, formula, val):
        V[(r, c0)] = val
        ws.write_formula(r - 1, c0, formula, fmt["money"], val if val != "" else "")

    for r, kind, src, label, japan in PLR:
        ws.write_string(r - 1, 1, label)
        if kind == "header":
            continue
        if kind == "text":
            for c0 in data_cols + [PL_TOT]:
                V[(r, c0)] = "N/A"
                ws.write_string(r - 1, c0, "N/A")
            continue
        if kind == "qty":
            # Client feedback item 12: typed Manual Entries input (no source system holds quantity at all). C/D/G are
            # plain per-plant inputs; E (Unit-7 Non-Japan) = the Unit-7 TOTAL input less the Japan input (same split
            # convention as every other Unit-7 Non-Japan/Japan pair on this sheet); Total = C+D+E+G only, verbatim
            # from the reference's own `=+C53+D53+E53+G53` (Japan is already netted into E, so it is never added again).
            total_ref = (manual_refs or {}).get(("qty", "Unit-7-total"))
            japan_ref = (manual_refs or {}).get(("qty", "Unit-7-japan"))
            for c0 in data_cols:
                if c0 in QTY_COL_KEYS:
                    ref = (manual_refs or {}).get(("qty", QTY_COL_KEYS[c0]))
                    if ref and ref[1] is not None:
                        put(r, c0, f"=N({ref[0]})", round(ref[1], 6))
                    else:
                        V[(r, c0)] = "N/A"
                        ws.write_string(r - 1, c0, "N/A")
                elif c0 == JAPAN_COL:
                    if japan_ref and japan_ref[1] is not None:
                        put(r, c0, f"=N({japan_ref[0]})", round(japan_ref[1], 6))
                    else:
                        V[(r, c0)] = "N/A"
                        ws.write_string(r - 1, c0, "N/A")
                elif c0 == 4:
                    if total_ref and total_ref[1] is not None:
                        jv = japan_ref[1] if (japan_ref and japan_ref[1] is not None) else 0.0
                        jref = japan_ref[0] if (japan_ref and japan_ref[1] is not None) else "0"
                        put(r, c0, f"={total_ref[0]}-{jref}", round(total_ref[1] - jv, 6))
                    else:
                        V[(r, c0)] = "N/A"
                        ws.write_string(r - 1, c0, "N/A")
                else:
                    V[(r, c0)] = "N/A"
                    ws.write_string(r - 1, c0, "N/A")
            tot_vals = [V.get((r, cc)) for cc in QTY_TOTAL_COLS]
            put(r, PL_TOT, f"=+{'+'.join(L(cc) + str(r) for cc in QTY_TOTAL_COLS)}",
                round(sum(tot_vals), 6) if all(_num(x) for x in tot_vals) else "N/A")
            continue
        if kind == "ccpc":
            # Client feedback item 12: CCPC $/1000 = (Total mfg expense excl. Depreciation... per the reference's own
            # formula, (row41 Total + row44 Depreciation)) / Qty(row53) * 1000, converted to USD at the run's own
            # stored FX rate cell -- NOT the client's own hardcoded per-column literal (their own sheet uses 92.4 on
            # most columns but 84 on SC, and SC's row 53 is blank there, so that column's own formula is a live
            # #DIV/0! in the reference itself; neither inconsistency is reproduced here, by design -- see report).
            rate_ref = (manual_refs or {}).get(("rate", period))
            for c0 in data_cols + [PL_TOT]:
                if c0 == JAPAN_COL:
                    # the reference's own F55 is a literal 0 (CCPC is not meaningful for the Japan sub-split alone)
                    V[(r, c0)] = 0.0
                    ws.write_number(r - 1, c0, 0, fmt["money"])
                    continue
                if c0 not in (QTY_TOTAL_COLS + (PL_TOT,)):
                    V[(r, c0)] = "N/A"
                    ws.write_string(r - 1, c0, "N/A")
                    continue
                c = L(c0)
                num, den = V.get((41, c0)), V.get((44, c0))
                qty = V.get((53, c0))
                if rate_ref and rate_ref[1] not in (None, 0) and _num(num) and _num(den) and _num(qty) and qty != 0:
                    put(r, c0, f"=IFERROR(({c}41+{c}44)/{c}53*1000/{rate_ref[0]},\"N/A\")",
                        round((num + den) / qty * 1000 / rate_ref[1], 6))
                else:
                    V[(r, c0)] = "N/A"
                    ws.write_string(r - 1, c0, "N/A")
            continue
        for c0 in (2, 3, 5, 4, 6, 7, 8, 9, 10, PL_TOT):
            c = L(c0)
            g = lambda rr, cc=c0: V.get((rr, cc))
            g0 = lambda rr, cc=c0: (V.get((rr, cc)) if _num(V.get((rr, cc))) else 0.0)
            if kind == "link":
                if c0 == PL_TOT:
                    if r in (7, 8, 11, 13) or PV.get((src, TOT0)) == "N/A" and r not in (26, 27):   # summary block / N/A line: the Plant wise Total
                        put(r, c0, f"={pwq}{L(TOT0)}{src}", PV.get((src, TOT0)))
                    else:
                        vals = [V.get((r, cc)) for cc in data_cols]
                        if r in (26, 27):
                            put(r, c0, f'=IF(COUNT({L(2)}{r}:{L(10)}{r})<{len(data_cols)},"N/A",SUM({L(2)}{r}:{L(10)}{r}))',
                                round(sum(vals), 6) if all(_num(x) for x in vals) else "N/A")
                        else:
                            put(r, c0, f"=SUM({L(2)}{r}:{L(10)}{r})", round(sum(x for x in vals if _num(x)), 6))
                    continue
                if c0 == JAPAN_COL:
                    ref = (manual_refs or {}).get(("japan", japan)) if japan else None
                    if r in (7, 8, 11, 13):
                        continue                                    # the carve-out applies to the detail lines only
                    if japan is None:                               # structural zero, as in the customer's sheet
                        V[(r, c0)] = 0.0
                        ws.write_number(r - 1, c0, 0, fmt["money"])
                        continue
                    put(r, c0, f"=N({ref[0]})" if ref else "=0", (ref[1] or 0.0) if ref else 0.0)
                    continue
                if c0 == PL_WAREHOUSE_COL and r in PL_WAREHOUSE_ZERO_ROWS:
                    # Client feedback item 7/8: the client's own Warehouse column is a literal 0 here, not a link.
                    put(r, c0, "=0", 0.0)
                    continue
                pw_v = PV.get((src, PLC[c0]))
                pf = f"{pwq}{L(PLC[c0])}{src}"
                if c0 == 4 and japan and r not in (7, 8, 11, 13):  # Unit-7 Non-Japan = Unit-7 less the Japan carve-out
                    jv = V.get((r, JAPAN_COL), 0.0)
                    put(r, c0, f"=IF(ISNUMBER({pf}),{pf}-{L(JAPAN_COL)}{r},{pf})", round(pw_v - jv, 6) if _num(pw_v) else pw_v)
                else:
                    put(r, c0, f"={pf}", pw_v)
            elif kind == "sum":
                a, b = src
                put(r, c0, f"=SUM({c}{a}:{c}{b})", round(sum(V[(rr, c0)] for rr in range(a, b + 1) if _num(V.get((rr, c0)))), 6))
            elif kind == "mc":
                a, b = g(26), g(27)
                put(r, c0, f'=IF(COUNT({c}26:{c}27)=2,{c}26+{c}27,"N/A")', round(a + b, 6) if _num(a) and _num(b) else "N/A")
            elif kind == "gm":
                mc = g(28)
                put(r, c0, f'=IF(ISNUMBER({c}28),{c}25-{c}28,"N/A")', round(g0(25) - mc, 6) if _num(mc) else "N/A")
            elif kind == "gmp":
                gm = g(30)
                den = g0(18) + g0(19)
                put(r, c0, f'=IF(ISNUMBER({c}30),IF(({c}18+{c}19)=0,"",{c}30/({c}18+{c}19)),"N/A")', _ratio(gm, den))
            elif kind == "totexp":
                mc = g(28)
                put(r, c0, f"={c}41+{c}44+IF(ISNUMBER({c}28),{c}28,0)", round(g0(41) + g0(44) + (mc if _num(mc) else 0.0), 6))
            elif kind == "np":
                put(r, c0, f"={c}25-{c}46", round(g0(25) - g0(46), 6))
            elif kind in ("npp", "cpp"):
                base = 48 if kind == "npp" else 50
                den = g0(18) + g0(19)
                put(r, c0, f'=IFERROR({c}{base}/({c}18+{c}19),"")', _ratio(g(base) if _num(g(base)) else None, den))
            elif kind == "cp":
                put(r, c0, f"={c}48+{c}44", round(g0(48) + g0(44), 6))
    ws.write_string(56, 1, "Japan column = Unit-7's carve-out entered on 'Manual Entries' (blank = none); Qty and CCPC have no source system and "
                           "show N/A. Hedging, Finance Cost and PAT are N/A by design (see report).")
    _hide_rows(ws, PL_HIDDEN_ROWS)
    return {"V": V}


def write_pivot_base(wb):
    """The (empty) pivot sheet; the six pivots are injected after the workbook closes."""
    return wb.add_worksheet(PIVOT_SHEET)


# ---- the six pivots -------------------------------------------------------------------------
_MAIN, _GRP, _SGNA, _MFG, _RD, _TBL_IDX = 3, 4, 5, 6, 7, 8
_TOTAL, _SHORT = 10, 2
_UNIT0 = 11


def compute_plant_pivots(facts: list, unit_order: list, cache_id_start: int) -> list:
    """The customer's six pivots, stacked top-down in the reference order with a clear gap that survives Excel's refreshed height:
    1 page Main grouping = Non Operational Income + Sales; 2 = Cogs; 3 = Sales/Other Operational Income by Short Text (TOTAL);
    4 = Expenses; 5 = Depreciation; 6 = SGNA/R & D (All) + Expenses with a Manufacturing column. Rows = Grouping, data = one
    column per profit centre."""
    units = list(range(_UNIT0, _UNIT0 + len(unit_order)))
    specs = [
        ("PT_Plant1", [_GRP], [_MAIN], units, {_MAIN: {"Non Operational Income ", "Sales"}}, {}),
        ("PT_Plant2", [_GRP], [_MAIN], units, {_MAIN: {"Cogs"}}, {}),
        ("PT_Plant3", [_SHORT], [_MAIN, _GRP], [_TOTAL], {}, {_MAIN: "Sales", _GRP: "Other Operational Income"}),
        ("PT_Plant4", [_GRP], [_MAIN], units, {_MAIN: {"Expenses"}}, {}),
        ("PT_Plant5", [_GRP], [_MAIN], units, {_MAIN: {"Depreciation"}}, {}),
        ("PT_Plant6", [_GRP], [_SGNA, _RD, _MAIN], units + [_MFG], {_MAIN: {"Expenses"}}, {}),
    ]
    out = []
    next_page_top = 1
    for k, (name, rows, pages, data, visible, page_sel) in enumerate(specs):
        cache = mapping._build_cmpl_cache(facts, unit_order, cache_id_start + k, extra_shared=(_SGNA, _RD))
        shared = cache["shared"]
        visible = {fi: set(v) for fi, v in visible.items()}
        page_sel = {fi: v for fi, v in page_sel.items() if v in shared.get(fi, [])}
        recs = [r for r in cache["recs"] if mapping._rec_ok(cache, r, visible, page_sel)]
        n_leaves = len({tuple(shared[fi].index(rec[fi]) for fi in rows) for rec in recs})
        multi = len(data) > 1
        height = (2 if multi else 1) + n_leaves + 1
        first_row1 = next_page_top + len(pages) + 1            # pages, one blank row, then the table
        out.append({"cache": cache, "name": name, "row": rows, "page": pages, "data": data, "anchor": (first_row1 - 1, 0),
                    "height": height, "visible": visible, "page_sel": page_sel})
        next_page_top = first_row1 + height + 1 + 2           # +1 Excel's refreshed growth, +2 clear rows
    return out
