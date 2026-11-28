"""WF-6A -- customer-layout `PL INR ` and `PL USD` (added 2026-11-18, customer-feedback implementation).

Reproduces the customer's own sheets (reference `Trial - 2.xlsx`, docs/migration/customer-mis-feedback-
reconciliation.md Sec.7) at the SAME rows and columns, so the reference cell styles (mis_sheet_style profiles) apply
1:1 and every spacer row is kept:

  A spacer | B Particulars | C..Z  per month Apr..Mar: Budget-<Mon>, Actuals-<Mon> | AB..AI quarters (Budget, Actual) |
  AS Budget YTD | AT Actuals YTD | AU check (= AT - sum of monthly Actuals) | BE..BP cumulative YTD source block.

What changed in the LOGIC (all documented in the reconciliation report Sec.15):
  * The client's monthly RAW TBs are CUMULATIVE YTD, so each past month's run result is a YTD figure. A month's
    movement is now YTD(month) - YTD(previous month), derived by formula from the visible "cumulative YTD source"
    block (BE..BP, frozen history values, traceable). The current month follows the reference convention -- the
    balancing figure `= AT - sum of earlier months` -- on pivot/GL-driven DETAIL lines only. Quarters and YTD therefore
    no longer add cumulative figures (Q1 was 19,870 vs a correct 9,867 for Direct Sales INR).
  * Budget comes from the ONE authoritative `Budget 26-27` sheet in this workbook, month by month, through the
    deterministic crosswalk -- not from frozen per-run history (whose April-June values were 6x the right YTD figure)
    and not from a hard-coded "Apr..Jul" column list. YTD Budget = sum of the elapsed months, so any month works.
  * Budget cells that are unavailable (ambiguous crosswalk, no Budget line) are numeric 0 (customer request); an
    unavailable ACTUAL stays a visible "N/A" (never 0): missing history -> "N/A", errors surface as "N/A".
  * Manual constants (Inter-company sales, Meiji, Sales Promotion IC, manpower reclass, adjustments) come ONLY from
    the `Manual Entries` sheet. Their lines have no monthly split in the source, so monthly cells stay blank and the
    AU check column shows the unsplit YTD amount (visible, not hidden).
  * The "Budget status" column is gone (0 formulas referenced it).
PL USD keeps the owner's per-month editable FX rate (row 1, now fed from `Manual Entries`).
"""
from __future__ import annotations

import json
import os
import re

import mis_wf4_workbook as wf4
import mis_wf6a_mapping as mapping

PL_INR_SHEET = wf4.PLINR_SHEET            # "PL INR "
PL_USD_SHEET = wf4.USD_SHEET              # "PL USD"
BUDGET_SHEET = wf4.BUDGET_SHEET
MANUAL_SHEET = "Manual Entries"

_ROW_MAP_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pl_inr_row_map.json")
ROW_MAP: dict = json.load(open(_ROW_MAP_FILE, encoding="utf-8"))   # line_key -> reference row (1-indexed)

FY_MONTHS = [4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2, 3]
BUDGET_COL_OF_K = "CDEGHIKLMOPQ"                 # Budget sheet column of FY month k (F/J/N/R are quarters)
BUDGET_IDX_OF_K = [0, 1, 2, 4, 5, 6, 8, 9, 10, 12, 13, 14]   # index into budget_rows[].values
MON = {4: "April", 5: "May", 6: "June", 7: "July", 8: "Aug", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Dec", 1: "Jan", 2: "Feb", 3: "March"}
SHORT = {4: "Apr", 5: "May", 6: "Jun", 7: "Jul", 8: "Aug", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Dec", 1: "Jan", 2: "Feb", 3: "Mar"}
A_LABEL_KEYS = {"gross_margin", "ebitda", "ebit", "pbt", "pat", "net_pat"}      # label sits in column A in the reference

# Budget rows the client ADDS to a line's own crosswalk row from a given fiscal month onward (client workbooks, read
# 2026-11-23, May-Sep 2026 MIS): "Other Operational Income R & D" is `=Budget!C28` for April, `D28` for May, `E28` for June, then
# `G28+G30`, `H28+H30`, `I28+I30` ... from July -- row 30 (R & D Income - IC - Med Plc) holds nothing before July. key -> (first
# fiscal month index k, [extra budget rows]). k = 3 is July. Kept in the builder (not SQL) because the SQL crosswalk is one row
# per line; a month before `k` is unaffected, so April-June keep the client's exact single-row formula.
BUDGET_EXTRA_ROWS = {"ooi_rd": (3, [30])}

# PL INR checkpoint (client feedback 2026-11-23, item 2): the client's own sheet carries `AT101 = 'PL '!F3/100000+AT82` -- the P&L
# per the trial balance (credits negative) plus Net PAT. It must be 0. Same cell address as the client's.
TB_CHECK_ROW = 101

B_COL = 1
AS_COL, AT_COL, AU_COL = 44, 45, 46
SUP_FIRST = 56                                   # BE
V_ROWS_TOTAL = 82


def m_bud(k): return 2 + 2 * k
def m_act(k): return 3 + 2 * k
def q_bud(q): return 27 + 2 * q
def q_act(q): return 28 + 2 * q
def sup(k): return SUP_FIRST + k
def L(i): return wf4._col_letter(i)


def usd_row(r: int) -> int:
    """PL USD in the customer's reference has NO spacer row before 'R & D Expenses', so every line from R & D down
    sits one row ABOVE its PL INR twin (reference PL USD rows 51..81 vs PL INR 52..82)."""
    return r - 1 if r >= 52 else r


def month_k(period: str) -> int:
    return FY_MONTHS.index(int(period.split("-")[1]))


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _kpi_eval(expr: str, get) -> float | str:
    """Python twin of a KPI expression for the cached value. get(key) -> number|'N/A'."""
    m = re.fullmatch(r"pct\(\s*([a-z_]+)\s*,\s*([a-z_]+)\s*\)", expr.strip())
    if m:
        a, b = get(m.group(1)), get(m.group(2))
        if not (_is_num(a) and _is_num(b)):
            return "N/A"
        return 0.0 if b == 0 else a / b * 100
    tot = 0.0
    for sign, key in re.findall(r"([+-]?)\s*([a-z_]+)", expr):
        v = get(key)
        if not _is_num(v):
            return "N/A"
        tot += -v if sign == "-" else v
    return tot



def kpi_actual_formula(ld: dict, row_of: dict, c: str) -> str:
    """Actual-side KPI formula that surfaces "N/A" (never a silent 0) when an input is missing/text."""
    expr = ld["formula"].strip()
    m = re.fullmatch(r"pct\(\s*([a-z_]+)\s*,\s*([a-z_]+)\s*\)", expr)
    if m:
        a, b = m.group(1), m.group(2)
        return (f'=IF(AND(ISNUMBER({c}{row_of[a]}),ISNUMBER({c}{row_of[b]})),IF({c}{row_of[b]}=0,0,'
                f'{c}{row_of[a]}/{c}{row_of[b]}*100),"N/A")')
    return "=IFERROR(" + wf4._kpi_formula(expr, row_of, c)[1:] + ',"N/A")'


def component_from_mapping(comp: dict, facts: list, all_pairs: set):
    """YTD Actual of one PL INR component, taken from the `Mapping ` sheet's pivots with GETPIVOTDATA like the customer's
    own PL INR (feedback 2026-11-19 #2/#6: "Col AT takes GL-wise lookups, it should take from the Mapping sheet").
    Returns (formula text without '=', source tag): tag "mapping" or -- only when the pivots cannot supply the component
    exactly (a pair no pivot holds, or a GL set that is not a whole number of (Main grouping, Grouping) pairs) --
    "gl-fallback" with the previous GL-wise SUMIF, so a number is never silently dropped or invented."""
    sel = [f for f in facts if f["section"] == comp["section"] and (comp["mapping"] == "*" or f["op_mapping"] == comp["mapping"])]
    if not sel:
        if comp["section"] == "Tax" and comp["mapping"] == "Tax":
            # Client feedback 2026-11-24 item 6: PL INR AT76 (Tax) was a pasted "=(0)" whenever this period has no
            # fact classified Main grouping/Grouping = Tax/Tax (e.g. no Tax GL posted yet, same as every real April
            # run) -- the client's own reference AT76 is still a live SUMIF against the 'Mapping ' sheet's PT_Mapping3
            # pivot, which safely evaluates to 0 with no match (never a dead pasted number). See
            # mis_wf6a_mapping.other_main_sumif_term's own docstring for why GETPIVOTDATA cannot be used here instead.
            return mapping.other_main_sumif_term(comp["mapping"]), "mapping-other"
        return "0", "empty"
    pairs = {(f["op_main"], f["op_mapping"]) for f in sel}
    gls = {int(f["gl"]) for f in sel}
    if {int(f["gl"]) for f in facts if (f["op_main"], f["op_mapping"]) in pairs} != gls:
        return wf4._component_formula(comp, facts), "gl-fallback"
    terms = mapping.getpivotdata_terms(comp["function"], pairs, all_pairs)
    if terms is None or not terms:
        return wf4._component_formula(comp, facts), "gl-fallback"
    return "+".join(terms), "mapping"


# ---- forward-looking columns (customer feedback 2026-11-19) -------------------------------------------------------------
# "After the April run, May to March should be hidden; after August, Sep to March hidden but April..August (Budget and Actuals)
# shown. Also hide AF..AR depending on quarter and month."  Hidden only -- nothing is deleted, so a later month's run (a new
# workbook) simply shows one more pair of columns, and every formula that points at a hidden column still works.
AJ_COL, AR_COL = 35, 43                          # AJ..AR: the empty spacer block between the quarters and YTD -- no writer fills it


def forward_hidden_columns(kc: int, with_source_block: bool) -> list[int]:
    """0-indexed columns to hide for a run in fiscal month index `kc` (0 = April):
      * Budget + Actual of every month after the run month;
      * Budget + Actual of every quarter that has not started (a quarter is shown once any of its months has run);
      * AJ..AR, always (empty);
      * PL INR only: the 'cumulative YTD source' column of every later month."""
    cols = []
    for k in range(kc + 1, 12):
        cols += [m_bud(k), m_act(k)] + ([sup(k)] if with_source_block else [])
    for q in range(4):
        if 3 * q > kc:
            cols += [q_bud(q), q_act(q)]
    cols += list(range(AJ_COL, AR_COL + 1))
    cols.append(AU_COL)        # client feedback (2026-11-20): AU is an internal reconciliation check, not required on screen
    return sorted(set(cols))


def hide_forward_columns(ws, kc: int, with_source_block: bool):
    cols = forward_hidden_columns(kc, with_source_block)
    if hasattr(type(ws), "force_hidden"):
        ws.force_hidden(cols)
    else:                                         # plain worksheet (no customer profile registered)
        for c in cols:
            ws.set_column(c, c, None, None, {"hidden": True})


def _ay_int_fmt(wb):
    # Client feedback (2026-11-20), PL USD item 14: hide decimals in column AY ("Variance YTD") for presentation.
    return wb.add_format({"num_format": "#,##0"})


def _hdr_fmt(ws, wb, r0, c):
    f = ws._format(r0, c, None) if hasattr(ws, "_format") else None
    return f if f is not None else wb.add_format({"bold": True, "bg_color": "#339966", "font_color": "#FFFFFF",
                                                  "align": "center", "text_wrap": True, "border": 1})


def _merge_hdr(ws, wb, c, text, with_row4=True):
    f = _hdr_fmt(ws, wb, 2, c)
    ws.merge_range(2, c, 3, c, text, f) if with_row4 else ws.write_string(2, c, text, f)


def write_statements(wb, wf4p: dict, manual_refs: dict, usd_rate_cells: dict | None = None):
    """Writes `PL INR ` then (when a current USD rate is supplied) `PL USD`. Returns
    {"row_of": {line_key: row}, "inr_value": {(row, col0): value}, "rate_cell": callable(period)->address|None,
     "act_col": callable(period)->col letter}. `manual_refs`: {"hardcode:<key>": ("'Manual Entries'!$C$7", value),
     "rate:<period>": ("'Manual Entries'!$C$40", value)} -- the ONLY source of manual values."""
    defs = {l["line_key"]: l for l in wf4p["pl_inr_line_defs"]}
    order = [l["line_key"] for l in wf4p["pl_inr_line_defs"]]
    res = {l["line_key"]: l for l in wf4p["pl_inr_results"]}
    xwalk = wf4p["crosswalk_by_key"]
    facts = wf4p["facts"]
    hist = wf4p.get("pl_inr_monthly_history") or {}
    manual_hist = wf4p.get("manual_entries_history") or {}   # {period: {input_key: amount}} -- client feedback 2026-11-24 item 1
    cur = wf4p.get("pl_inr_current_period")
    periods = list(wf4p.get("pl_inr_fiscal_year_periods") or ([cur] if cur else []))
    if cur and cur not in periods:
        periods.append(cur)
    kc = month_k(cur)
    elapsed = list(range(0, kc + 1))
    brows = {r["row_no"]: r.get("values") or [] for r in wf4p["budget_rows"]}
    row_of = {k: ROW_MAP[k] for k in order}
    manual_keys = {k for k in order if defs[k].get('hardcode_key') and not defs[k].get('components') and not defs[k].get('zero_line')}
    V: dict = {}                                   # (row, col0) -> python twin of the cell value
    all_pairs = {(f["op_main"], f["op_mapping"]) for f in facts}
    at_source: dict = {}                           # line_key -> ["mapping" | "gl-fallback" | "empty", ...] per component

    ws = wb.add_worksheet(PL_INR_SHEET)

    def put(r, c, formula, value, fmt=None):
        V[(r, c)] = value
        ws.write_formula(r - 1, c, formula, fmt, value if _is_num(value) else (value if isinstance(value, str) else 0))

    # ---------------- titles / headers (rows 1-4) ----------------
    ws.write_string(0, 0, "MED INDIA")
    ws.write_string(0, AT_COL, "IN INR ")
    ws.write_string(3, B_COL, "Particulars")
    for k in range(12):
        m = FY_MONTHS[k]
        yy = 26 if m >= 4 else 27
        _merge_hdr(ws, wb, m_bud(k), f"Budget-{MON[m]}'{yy}")
        _merge_hdr(ws, wb, m_act(k), f"Actuals - {MON[m]}'{yy}")
        _merge_hdr(ws, wb, sup(k), f"Cumulative YTD Actuals (source) - {SHORT[m]}'{yy}")
    for q, nm in enumerate(("Q1 Jun 26", "Q2 Sep 26", "Q3 Dec 26", "Q4 Mar 27")):
        _merge_hdr(ws, wb, q_bud(q), f"Budget {nm}")
        _merge_hdr(ws, wb, q_act(q), f"Actual {nm}")
    _merge_hdr(ws, wb, AS_COL, "Budget - YTD 2026-27")
    _merge_hdr(ws, wb, AT_COL, "Actuals - YTD 2026-27")
    _merge_hdr(ws, wb, AU_COL, "Check: YTD less months")

    # ---------------- rows ----------------
    for key in order:
        ld, r = defs[key], row_of[key]
        rt, label = ld["row_type"], ld["label"]
        ws.write_string(r - 1, 0 if (rt == "SECTION_HEADER" or key in A_LABEL_KEYS) else B_COL, label)
        if key in A_LABEL_KEYS or rt == "SECTION_HEADER":
            # Client feedback (2026-11-20): column A is ~0-width in the reference, so these totals' labels were
            # invisible (rows 74/78/82 reported as "text missing"). Duplicate the label into column B, which is the
            # one visible label column every other line already uses. Client feedback (2026-11-28): the same defect
            # hits the SECTION_HEADER rows (30 "Manufacturing Expenses:", 41 "Selling & Administrative:", 63
            # "Finance:") -- they were never included in the original fix because that fix only covered A_LABEL_KEYS.
            ws.write_string(r - 1, B_COL, label)
        if rt == "SECTION_HEADER":
            continue
        cur_res = res.get(key) or {}
        manual_only = bool(ld.get("hardcode_key")) and not ld.get("components") and not ld.get("zero_line")
        pivot_driven = rt == "DETAIL" and not manual_only and not ld.get("zero_line")
        xe = xwalk.get(key)

        # ---- Budget per elapsed month ----
        for k in elapsed:
            bc = m_bud(k)
            if rt == "DETAIL":
                if xe and xe["status"] != "AMBIGUOUS_PENDING_CLIENT" and xe.get("budget_rows"):
                    rows_k = list(xe["budget_rows"])
                    extra_from, extra_rows = BUDGET_EXTRA_ROWS.get(key, (99, []))
                    if k >= extra_from:
                        rows_k += [x for x in extra_rows if x not in rows_k]
                    terms = [f"'{BUDGET_SHEET}'!${BUDGET_COL_OF_K[k]}${br}" for br in rows_k]
                    val = sum(float((brows.get(br) or [0] * 17)[BUDGET_IDX_OF_K[k]] or 0) for br in rows_k)
                    put(r, bc, "=" + "+".join(terms), val)
                else:
                    V[(r, bc)] = 0.0
                    ws.write_number(r - 1, bc, 0.0)
                    if xe and xe["status"] == "AMBIGUOUS_PENDING_CLIENT" and k == 0:
                        ws.write_comment(r - 1, bc, "Budget crosswalk for this line is pending client confirmation "
                                         f"({ld.get('ambiguity_id') or 'ambiguity'}); shown as 0 per the customer's Budget rule.",
                                         {"width": 280, "height": 80})
            elif rt == "SUBTOTAL":
                refs = [f"{L(bc)}{row_of[m]}" for m in ld["sum_keys"]]
                put(r, bc, "=" + "+".join(refs), sum(V.get((row_of[m], bc), 0.0) for m in ld["sum_keys"]))
            else:  # KPI
                put(r, bc, wf4._kpi_formula(ld["formula"], row_of, L(bc), wrap_iferror=True),
                    (lambda v: 0.0 if v == "N/A" else v)(_kpi_eval(ld["formula"], lambda kk, bc=bc: V.get((row_of[kk], bc), 0.0))))

        # ---- YTD actual (AT) ----
        if rt == "DETAIL":
            if ld.get("zero_line"):
                V[(r, AT_COL)] = 0.0
                ws.write_number(r - 1, AT_COL, 0.0)
            elif manual_only:
                ref, val = manual_refs[f"hardcode:{ld['hardcode_key']}"]
                put(r, AT_COL, f"={ref}", float(val))
            else:
                sign = "-" if ld["section_sign"] == -1 else ""
                parts = [component_from_mapping(c, facts, all_pairs) for c in ld["components"]]
                at_source[key] = [t for _, t in parts]
                comp = "+".join(f for f, _ in parts) or "0"
                adj = []
                for a in ld.get("adjustments", []):
                    op = "+" if a["op"] == "add" else "-"
                    hk = a.get("hardcode_key")
                    if hk:
                        adj.append(op + manual_refs["hardcode:" + hk][0])
                    else:
                        adj.append(f"{op}${L(AT_COL)}${row_of[a['ref_line_key']]}")
                put(r, AT_COL, f"={sign}({comp})" + "".join(adj), round(float(cur_res.get("actual_lakh") or 0), 4))
        elif rt == "SUBTOTAL":
            refs = [f"{L(AT_COL)}{row_of[m]}" for m in ld["sum_keys"]]
            put(r, AT_COL, "=" + "+".join(refs), sum(V.get((row_of[m], AT_COL), 0.0) for m in ld["sum_keys"]))
        else:
            put(r, AT_COL, wf4._kpi_formula(ld["formula"], row_of, L(AT_COL)),
                (lambda v: 0.0 if v == "N/A" else v)(_kpi_eval(ld["formula"], lambda kk: V.get((row_of[kk], AT_COL), 0.0))))

        # ---- cumulative source block + monthly Actuals (pivot-driven DETAIL) ----
        if pivot_driven:
            for k in elapsed:
                p = periods[k] if k < len(periods) else None
                if k == kc:
                    put(r, sup(k), f"={L(AT_COL)}{r}", V[(r, AT_COL)])
                else:
                    h = ((hist.get(p) or {}).get(key) or {}) if p else {}
                    v = h.get("actual_lakh") if h.get("available") else None
                    if v is None:
                        V[(r, sup(k))] = "N/A"
                        ws.write_string(r - 1, sup(k), "N/A")
                    else:
                        V[(r, sup(k))] = round(float(v), 4)
                        ws.write_number(r - 1, sup(k), round(float(v), 4))
            for k in elapsed:
                ac, sc = m_act(k), sup(k)
                if k < kc:
                    if k == 0:
                        f_, val = f"=IF(ISNUMBER({L(sc)}{r}),{L(sc)}{r},\"N/A\")", V[(r, sc)]
                    else:
                        a, b = V[(r, sc)], V[(r, sup(k - 1))]
                        f_ = f"=IF(AND(ISNUMBER({L(sc)}{r}),ISNUMBER({L(sup(k-1))}{r})),{L(sc)}{r}-{L(sup(k-1))}{r},\"N/A\")"
                        val = a - b if _is_num(a) and _is_num(b) else "N/A"
                    put(r, ac, f_, val)
                else:
                    prior = [f"{L(m_act(j))}{r}" for j in range(kc)]
                    if kc == 0:
                        put(r, ac, f"={L(AT_COL)}{r}", V[(r, AT_COL)])
                    else:
                        pv = [V[(r, m_act(j))] for j in range(kc)]
                        ok = all(_is_num(x) for x in pv)
                        put(r, ac, f"=IF(COUNT({','.join(prior)})={kc},{L(AT_COL)}{r}-SUM({','.join(prior)}),\"N/A\")",
                            V[(r, AT_COL)] - sum(pv) if ok else "N/A")
        elif rt == "DETAIL" and ld.get("zero_line"):
            for k in elapsed:
                V[(r, m_act(k))] = 0.0
                ws.write_number(r - 1, m_act(k), 0.0)
        elif manual_only:
            # Client feedback 2026-11-24 item 1 (regression found checking May's engine output): the OLD code only ever
            # filled the current month's own cell when kc==0 (April), because the YTD figure IS the April actual there --
            # not a split, an identity -- and left EVERY month blank for any later run, reasoning that no monthly split
            # exists for these hardcode-driven lines (no GL facts to pivot). That reasoning missed that one DOES exist:
            # each EARLIER month's own accepted Manual Entries set already recorded ITS OWN "Cumulative YTD" figure for
            # this key (mis.usp_wf6_get_manual_input_history, R__24) -- the exact value that belongs in that earlier
            # month's column, by the same identity the kc==0 case already relied on. Confirmed against the real client
            # May workbook: its own D8 (April's figure, read back unchanged) and F8 (May's own balancing figure, YTD
            # minus April) both carry real numbers, not blanks. Generalizes the April-only fix to every run month.
            # Bug found 2026-11-25 (On-Prem MIS CLAUDE.md PL INR J8 report): `manual_hist[period][hk]`
            # is the Cumulative-YTD figure Finance typed for THAT period (same convention as the
            # pivot-driven cumulative-source block above), not that month's own movement. Writing it
            # unchanged into every earlier month's Actual cell (as the comment above once claimed was
            # correct) made April right by identity but left May/June/etc. holding running totals --
            # D+F+H then massively over-summed, and the July balancing formula (AT - SUM(D,F,H))
            # went strongly negative. Fix: difference consecutive months' cumulative figures, exactly
            # like the pivot-driven branch already does via sup(k)-sup(k-1).
            hk = ld["hardcode_key"]
            prev_cum = None
            for k in elapsed:
                if k == kc:
                    continue
                p = periods[k] if k < len(periods) else None
                v = (manual_hist.get(p) or {}).get(hk) if p else None
                if v is None:
                    V[(r, m_act(k))] = "N/A"
                    ws.write_string(r - 1, m_act(k), "N/A")
                elif k == 0 or prev_cum is None:
                    fv = round(float(v), 4)
                    V[(r, m_act(k))] = fv
                    ws.write_number(r - 1, m_act(k), fv)
                else:
                    fv = round(float(v) - prev_cum, 4)
                    V[(r, m_act(k))] = fv
                    ws.write_number(r - 1, m_act(k), fv)
                if v is not None:
                    prev_cum = float(v)
            if kc == 0:
                # April has no earlier month, so the YTD figure IS the April actual -- not a split, an identity.
                put(r, m_act(0), f"={L(AT_COL)}{r}", V[(r, AT_COL)])
            else:
                prior = [f"{L(m_act(j))}{r}" for j in range(kc)]
                pv = [V.get((r, m_act(j))) for j in range(kc)]
                ok = all(_is_num(x) for x in pv)
                put(r, m_act(kc), f"=IF(COUNT({','.join(prior)})={kc},{L(AT_COL)}{r}-SUM({','.join(prior)}),\"N/A\")",
                    V[(r, AT_COL)] - sum(pv) if ok else "N/A")
            ws.write_comment(r - 1, B_COL, "Manual YTD entry from 'Manual Entries'. Each earlier month's own saved value "
                             "(ctl.manual_input_set) fills that month's cell; the current month is the balancing figure "
                             "(this period's YTD minus the sum of earlier months). A month with no saved value shows N/A, "
                             "never an invented number -- the AU check column exposes any remaining gap.",
                             {"width": 320, "height": 100})
        elif rt == "SUBTOTAL":
            # Members that are manual YTD-only lines have no monthly cell: they are left out of the monthly sum (the AU
            # check column exposes the unsplit YTD). "N/A" only when a member that SHOULD have a monthly value does not.
            for k in elapsed:
                members = [m for m in ld["sum_keys"]]
                req = [m for m in members if m not in manual_keys]
                in_sum = [m for m in members if m not in manual_keys or (row_of[m], m_act(k)) in V]
                refs = [f"{L(m_act(k))}{row_of[m]}" for m in in_sum]
                rreq = [f"{L(m_act(k))}{row_of[m]}" for m in req]
                vals = [V.get((row_of[m], m_act(k))) for m in req]
                bad = any(not _is_num(x) for x in vals)
                put(r, m_act(k), f"=IF(COUNT({','.join(rreq)})<{len(rreq)},\"N/A\",SUM({','.join(refs)}))",
                    # the cached twin sums EXACTLY the members the formula sums (found 2026-11-23: April's manual lines 8/9 have a monthly value
                    # and are in the formula, but the twin left them out, so the cached D10/D20/D27/D28/D54 were 7157 lakh short until Excel recalculated)
                    "N/A" if bad else sum(x for x in (V.get((row_of[m], m_act(k))) for m in in_sum) if _is_num(x)))
        elif rt == "KPI":
            for k in elapsed:
                c = L(m_act(k))
                val = _kpi_eval(ld["formula"], lambda kk, k=k: V.get((row_of[kk], m_act(k)), 0.0))
                f_ = kpi_actual_formula(ld, row_of, c)
                put(r, m_act(k), f_, val)
        # subtotal/KPI rows of the pivot_driven branch above never run (rt != DETAIL), handled in elif chain

        # ---- quarters, YTD budget, check ----
        for q in range(4):
            ks = [k for k in range(3 * q, 3 * q + 3) if k in elapsed]
            if not ks:
                continue
            if rt in ("DETAIL", "SUBTOTAL"):
                if V.get((r, m_bud(ks[0]))) is not None:
                    put(r, q_bud(q), "=" + "+".join(f"{L(m_bud(k))}{r}" for k in ks), sum(V.get((r, m_bud(k)), 0.0) for k in ks))
                acts = [V.get((r, m_act(k))) for k in ks]
                if all(a is not None for a in acts):
                    refs = ",".join(f"{L(m_act(k))}{r}" for k in ks)
                    put(r, q_act(q), f"=IF(COUNT({refs})<{len(ks)},\"N/A\",SUM({refs}))",
                        "N/A" if any(isinstance(a, str) for a in acts) else sum(acts))
            else:
                for cfun in (q_bud, q_act):
                    c = cfun(q)
                    expr = ld["formula"]
                    v = _kpi_eval(expr, lambda kk, c=c: V.get((row_of[kk], c), 0.0))
                    if cfun is q_bud:
                        put(r, c, wf4._kpi_formula(expr, row_of, L(c), wrap_iferror=True), 0.0 if v == "N/A" else v)
                    else:
                        put(r, c, kpi_actual_formula(ld, row_of, L(c)), v)
        if rt in ("DETAIL", "SUBTOTAL"):
            put(r, AS_COL, "=" + "+".join(f"{L(m_bud(k))}{r}" for k in elapsed), sum(V.get((r, m_bud(k)), 0.0) for k in elapsed))
        else:
            put(r, AS_COL, wf4._kpi_formula(ld["formula"], row_of, L(AS_COL), wrap_iferror=True),
                (lambda v: 0.0 if v == "N/A" else v)(_kpi_eval(ld["formula"], lambda kk: V.get((row_of[kk], AS_COL), 0.0))))
        if not re.fullmatch(r"pct\(.*\)", (ld.get("formula") or "").strip()):
            ms = [f"{L(m_act(k))}{r}" for k in elapsed]
            at = V.get((r, AT_COL), 0.0)
            put(r, AU_COL, f"={L(AT_COL)}{r}-SUM({','.join(ms)})",
                at - sum(x for x in (V.get((r, m_act(k))) for k in elapsed) if _is_num(x)))

    ws.write_comment(2, AU_COL, "Zero when the monthly Actuals add up to the YTD. A non-zero value is YTD that has no "
                     "monthly split (manual lines) or a month marked N/A -- left visible on purpose.", {"width": 300, "height": 90})

    hide_forward_columns(ws, kc, with_source_block=True)
    # Client feedback (2026-11-20): "delete" rows 77/79/81 (blank spacers around PBT/PAT/Net PAT). A physical row
    # delete would renumber every row below and every cross-sheet reference keyed off ROW_MAP (PL USD's usd_row()
    # offset, BS PL Format, the Mapping pivot) -- that is a layout change needing its own sign-off, not a quick patch.
    # Hiding gives the client the same visual result (no blank line) without moving a single formula reference.
    # Client feedback 2026-11-24 item 5: row 51 (the blank spacer between Forwarding/Distribution and R & D
    # Expenses, never in ROW_MAP -- see TestLayout's own list of spacer rows) is hidden in the client's own
    # reference workbook (confirmed directly: its row_dimensions report hidden=True) -- same hide-not-delete
    # convention as rows 77/79/81 below, so it joins that same set rather than getting its own code path.
    if hasattr(type(ws), "force_hidden_rows"):
        ws.force_hidden_rows((50, 76, 78, 80))    # rows 51, 77, 79, 81 (0-indexed)
    else:                                      # plain worksheet (no customer profile registered)
        for r0 in (50, 76, 78, 80):
            ws.set_row(r0, None, None, {"hidden": True})
    out = {"row_of": row_of, "inr_value": V, "at_source": at_source, "act_col": lambda p: L(m_act(month_k(p))),
           "rate_cell": lambda p: None, "ws": ws}
    # ---------------- PL USD ----------------
    cur_rate = wf4p.get("pl_usd_current_rate")
    if cur_rate:
        out["rate_cell"] = _write_usd(wb, wf4p, defs, order, row_of, V, elapsed, kc, periods, manual_refs)
    return out


def write_tb_check(stm: dict, pl_total_inr: float, pl_sheet: str = "PL ") -> float:
    """Writes the client's reconciliation checkpoint on `PL INR ` (AT101 = 'PL '!F3/100000 + Net PAT, expected 0) and returns its
    cached value. `pl_total_inr` = the `PL ` sheet's F3 (sum of every PL GL's YTD amount in whole INR, credits negative), i.e. the P&L per the
    trial balance. Called after `PL ` is written because the cached value needs that sheet's total. Never reads a number from
    anywhere else: the live formula is `'PL '!F3/100000 + AT<net PAT row>`."""
    ws = stm["ws"]
    if "net_pat" not in stm["row_of"]:                     # a trimmed line set (tests / partial builds) has no Net PAT line
        return None
    net_row = stm["row_of"]["net_pat"]
    pat = stm["inr_value"].get((net_row, AT_COL), 0.0)
    pat = pat if _is_num(pat) else 0.0
    value = pl_total_inr / 100000 + pat
    r0 = TB_CHECK_ROW - 1
    ws.write_string(r0, B_COL, "Check: P&L as per TB + Net PAT (must be 0)")
    ws.write_formula(r0, AT_COL, f"='{pl_sheet}'!F3/100000+{L(AT_COL)}{net_row}", None, value)
    ws.write_comment(r0, AT_COL, "Client checkpoint (their AT101): the profit per the trial balance (sheet 'PL ', total of all P&L GLs, "
                     "credits negative, in lakh) plus Net PAT. It is 0 when this MIS agrees with the TB. Anything else means part of the "
                     "TB has not reached a PL INR line, or has reached one twice.", {"width": 320, "height": 110})
    stm["inr_value"][(TB_CHECK_ROW, AT_COL)] = value
    return value


def _write_usd(wb, wf4p, defs, order, row_of, VI, elapsed, kc, periods, manual_refs):
    ws = wb.add_worksheet(PL_USD_SHEET)
    P = f"'{PL_INR_SHEET}'!"
    V: dict = {}
    rates = {}                                   # k -> numeric rate (python twin)
    ws.write_string(0, 0, "MED INDIA")
    ws.write_string(0, AS_COL + 6, "USD'000")          # reference: AY1 (AT1 is the reference's YTD-rate input cell)
    ws.write_string(3, B_COL, "Particulars")
    for k in range(12):
        m = FY_MONTHS[k]
        yy = 26 if m >= 4 else 27
        _merge_hdr(ws, wb, m_bud(k), f"Budget-{MON[m]}'{yy}")
        _merge_hdr(ws, wb, m_act(k), f"Actuals - {MON[m]}'{yy}")
    for q, nm in enumerate(("Q1 Jun 26", "Q2 Sep 26", "Q3 Dec 26", "Q4 Mar 27")):
        _merge_hdr(ws, wb, q_bud(q), f"Budget {nm}")
        _merge_hdr(ws, wb, q_act(q), f"Actual {nm}")
    _merge_hdr(ws, wb, AS_COL, "Budget - YTD'26-27")
    _merge_hdr(ws, wb, AT_COL, "Actuals - YTD '26-27")
    _merge_hdr(ws, wb, AS_COL + 3, "MTD Gap")
    _merge_hdr(ws, wb, AS_COL + 5, "QT Gap")
    _merge_hdr(ws, wb, AS_COL + 6, "Variance YTD")
    for k in elapsed:                            # row 1: one editable rate per month, fed from Manual Entries
        ref = manual_refs.get(f"rate:{periods[k]}") if k < len(periods) else None
        if ref:
            V[(1, m_act(k))] = float(ref[1] or 0)
            rates[k] = float(ref[1] or 0) or None
            ws.write_formula(0, m_act(k), f"={ref[0]}", wb.add_format({"num_format": "0.00"}), float(ref[1] or 0))
    # Client feedback PL USD item 1 (2026-11-20): "the foreign current rate [column C] will be separate, please
    # don't link with the same actual exchange rate". ONE fixed rate for the whole fiscal year, written at C1
    # (directly above the April Budget column, unused at row 1 until now) -- confirmed fixed (not monthly) across
    # all 6 real client workbooks April-September 2026 (=PL INR/85*100 in every month's own Budget column).
    budget_rate_ref = manual_refs.get("budget_rate")
    budget_rate = None
    if budget_rate_ref:
        budget_rate = float(budget_rate_ref[1] or 0) or None
        ws.write_formula(0, m_bud(0), f"={budget_rate_ref[0]}", wb.add_format({"num_format": "0.00"}),
                         float(budget_rate_ref[1] or 0))
        ws.write_comment(0, m_bud(0), "Budget-side USD rate, FIXED for the whole fiscal year -- separate from the "
                         "monthly Actual rate on this row. Client feedback PL USD item 1.", {"width": 260, "height": 70})
    qcur = kc // 3

    def conv(c_inr, r, k, kind):
        rate = f"${L(m_act(k))}$1"
        rv = rates.get(k)
        iv = VI.get((r, c_inr))
        val = (iv / rv * 100) if (_is_num(iv) and rv) else "N/A"
        return f"=IFERROR({P}{L(c_inr)}{r}/{rate}*100,\"N/A\")", val

    def conv_budget(c_inr, r):
        """Budget-column conversion at the ONE fixed Budget rate (C1), never that month's own Actual rate -- client
        feedback PL USD item 1."""
        rate = f"${L(m_bud(0))}$1"
        iv = VI.get((r, c_inr))
        val = (iv / budget_rate * 100) if (_is_num(iv) and budget_rate) else "N/A"
        return f"=IFERROR({P}{L(c_inr)}{r}/{rate}*100,\"N/A\")", val

    for key in order:
        ld, r = defs[key], row_of[key]
        u = usd_row(r)
        rt = ld["row_type"]
        # Customer layout (feedback #10, "various headers from ROW B are missing"): the reference PL USD keeps EVERY label --
        # section headers and totals included -- in column B (PL INR puts those in column A). EBIT / Profit after Tax / Net PAT
        # appear in both columns in the reference.
        ws.write_string(u - 1, B_COL, ld["label"])
        if ld["label"].strip() in ("EBIT", "Proflt after Tax", "Net PAT"):
            ws.write_string(u - 1, 0, ld["label"])
        if rt == "SECTION_HEADER":
            continue
        pct = re.fullmatch(r"pct\(.*\)", (ld.get("formula") or "").strip()) is not None
        # Budget stays an independent per-month conversion at that month's own rate (unchanged; client feedback only
        # asked to change the Actual side). Actual: prior months are frozen history (independent conversion); the
        # CURRENT month and the YTD (AT) are now computed together (client feedback #2, 2026-11-20): AT = that
        # month's INR YTD divided by the forex rate, and the current month's Actual is the balancing figure
        # (AT - sum of the already-converted earlier months) -- the SAME balancing convention PL INR already uses,
        # just applied one column over, instead of independently re-converting each month and summing them.
        for k in elapsed:
            c = m_bud(k)
            if pct:
                V[(r, c)] = VI.get((r, c))
                ws.write_formula(u - 1, c, f"={P}{L(c)}{r}", None, VI.get((r, c)) if _is_num(VI.get((r, c))) else 0)
            elif (r, c) in VI:
                f_, val = conv_budget(c, r)
                V[(r, c)] = val
                ws.write_formula(u - 1, c, f_, None, val if _is_num(val) else "N/A")
        for k in elapsed:
            if k == kc:
                continue
            c = m_act(k)
            if pct:
                V[(r, c)] = VI.get((r, c))
                ws.write_formula(u - 1, c, f"={P}{L(c)}{r}", None, VI.get((r, c)) if _is_num(VI.get((r, c))) else 0)
            elif (r, c) in VI:
                f_, val = conv(c, r, k, "m")
                V[(r, c)] = val
                ws.write_formula(u - 1, c, f_, None, val if _is_num(val) else "N/A")
        if not pct and (r, AT_COL) in VI:
            rv = rates.get(kc)
            iv = VI.get((r, AT_COL))
            at_val = iv / rv * 100 if (_is_num(iv) and rv) else "N/A"
            ws.write_formula(u - 1, AT_COL, f"=IFERROR({P}{L(AT_COL)}{r}/${L(m_act(kc))}$1*100,\"N/A\")", None,
                              at_val if _is_num(at_val) else "N/A")
            V[(r, AT_COL)] = at_val
            prior = [f"{L(m_act(j))}{u}" for j in range(kc)]
            if kc == 0:
                ac_val = at_val
                ws.write_formula(u - 1, m_act(0), f"={L(AT_COL)}{u}", None, ac_val if _is_num(ac_val) else "N/A")
            else:
                pv = [V.get((r, m_act(j))) for j in range(kc)]
                ok_ = _is_num(at_val) and all(_is_num(x) for x in pv)
                ac_val = at_val - sum(pv) if ok_ else "N/A"
                ws.write_formula(u - 1, m_act(kc), f"=IF(COUNT({','.join(prior)})={kc},{L(AT_COL)}{u}-SUM({','.join(prior)}),\"N/A\")",
                                  None, ac_val if _is_num(ac_val) else "N/A")
            V[(r, m_act(kc))] = ac_val
        elif pct and (r, m_act(kc)) not in V:
            c = m_act(kc)
            V[(r, c)] = VI.get((r, c))
            ws.write_formula(u - 1, c, f"={P}{L(c)}{r}", None, VI.get((r, c)) if _is_num(VI.get((r, c))) else 0)
        for q in range(4):
            for src_f, cfun in ((q_bud, q_bud), (q_act, q_act)):
                c = cfun(q)
                ks = [k for k in range(3 * q, 3 * q + 3) if k in elapsed]
                if not ks or (r, c) not in VI:
                    continue
                if pct:
                    ws.write_formula(u - 1, c, f"={P}{L(c)}{r}", None, VI[(r, c)] if _is_num(VI[(r, c)]) else 0)
                    continue
                mc = m_bud if cfun is q_bud else m_act
                refs = ",".join(f"{L(mc(k))}{u}" for k in ks)
                vals = [V.get((r, mc(k))) for k in ks]
                val = "N/A" if any(not _is_num(x) for x in vals) else sum(vals)
                V[(r, c)] = val
                ws.write_formula(u - 1, c, f"=IF(COUNT({refs})<{len(ks)},\"N/A\",SUM({refs}))", None, val if _is_num(val) else "N/A")
        # AT_COL (YTD Actual) is now written above, together with the current month's balancing figure, for every
        # non-pct row (client feedback #2) -- only AS_COL (Budget YTD, unchanged: sum of the elapsed months) and the
        # pct-row AT_COL passthrough are still handled here.
        if (r, AT_COL) in VI and pct:
            ws.write_formula(u - 1, AT_COL, f"={P}{L(AT_COL)}{r}", None, VI[(r, AT_COL)] if _is_num(VI[(r, AT_COL)]) else 0)
            V[(r, AT_COL)] = VI[(r, AT_COL)]
        if (r, AS_COL) in VI:
            c, mc = AS_COL, m_bud
            if pct:
                ws.write_formula(u - 1, c, f"={P}{L(c)}{r}", None, VI[(r, c)] if _is_num(VI[(r, c)]) else 0)
                V[(r, c)] = VI[(r, c)]
            else:
                refs = ",".join(f"{L(mc(k))}{u}" for k in elapsed)
                vals = [V.get((r, mc(k))) for k in elapsed]
                val = "N/A" if any(not _is_num(x) for x in vals) else sum(vals)
                ws.write_formula(u - 1, c, f"=IF(COUNT({refs})<{len(elapsed)},\"N/A\",SUM({refs}))", None, val if _is_num(val) else "N/A")
                V[(r, c)] = val
        if not pct:
            a_s, a_t = V.get((r, AS_COL)), V.get((r, AT_COL))
            ok = _is_num(a_s) and _is_num(a_t)
            # Client feedback #12 (2026-11-20), resolving the standing open question this comment used to raise:
            # "AV" (MTD Gap) is the CURRENT month's Budget less Actual (columns C/D for an April run), not YTD less YTD.
            cb, ca = V.get((r, m_bud(kc))), V.get((r, m_act(kc)))
            mtd_ok = _is_num(cb) and _is_num(ca)
            ws.write_formula(u - 1, AS_COL + 3, f"=IFERROR({L(m_bud(kc))}{u}-{L(m_act(kc))}{u},\"N/A\")", None,
                              cb - ca if mtd_ok else "N/A")
            qb, qa = V.get((r, q_bud(qcur))), V.get((r, q_act(qcur)))
            if (r, q_bud(qcur)) in V and (r, q_act(qcur)) in V:
                ws.write_formula(u - 1, AS_COL + 5, f"=IFERROR({L(q_bud(qcur))}{u}-{L(q_act(qcur))}{u},\"N/A\")", None,
                                 qb - qa if (_is_num(qb) and _is_num(qa)) else "N/A")
            else:
                ws.write_string(u - 1, AS_COL + 5, "N/A")
            ws.write_formula(u - 1, AS_COL + 6, f"=IFERROR({L(AT_COL)}{u}-{L(AS_COL)}{u},\"N/A\")", _ay_int_fmt(wb),
                             a_t - a_s if ok else "N/A")
    hide_forward_columns(ws, kc, with_source_block=False)
    ws.write_comment(2, AS_COL + 3, "Client feedback (2026-11-20): MTD Gap is the CURRENT month's Budget less Actual "
                     "(for an April run, columns C and D), not YTD less YTD.", {"width": 300, "height": 90})
    return lambda p: f"'{PL_USD_SHEET}'!${L(m_act(month_k(p)))}$1"
