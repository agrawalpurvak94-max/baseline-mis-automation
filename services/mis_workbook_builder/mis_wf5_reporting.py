"""WF-5 (Plant-Level MIS Engine) business logic for the On-Prem MIS -- OFFLINE ORACLE ONLY,
mirroring mis_wf4_reporting.py's role: never registered in mis_app.py, no HTTP route. The
companion `mis_wf5_workbook.py` is the HTTP-facing output-workbook builder phase.

AUTHORITY
    Top-precedence per CLAUDE.md Sec.3: the EXECUTED Google WF-5 ("WF-5 - Plant-Level MIS Engine
    (Medreich MIS Phase 5)", workflow id ygBkKMIQE7ioyLUj) AND its real execution payload --
    M0-Baseline/snapshots/20261021T152346Z/raw_execution_payloads/execution_10115__WF-5.json,
    n8n execution 10115, status=success, finished=true (2026-10-21).

    This module is a DIRECT, near-verbatim PORT of the Google oracle
    MIS Google/phase1/wf5_logic.py (926 lines), which the executed workflow's Code nodes are built
    from (`docs/n8n/build_wf5.py` in the Google repo) -- the SAME pattern mis_wf4_reporting.py /
    mis_wf3_mapping.py already use for their own upstream phase. The business-rule data (plant
    column model, income/mfg-expense/depreciation line folds, roll-ups, KPI bases, the two
    client-facing report row structures, the manual-adjustment register, the OBR-10/OBR-11
    function-reclass carry-forward) is transcribed from MIS Google/config/wf5-config.json into
    `wf5_report_config.json` alongside this file, with ONE deliberate, documented departure: the
    reconciliation tolerance. Per the On-Prem MIS CLAUDE.md Sec.3 binding rule, every tolerance
    check anywhere in this project uses the centralized INR 100 figure
    (ref.tolerance_policy / mis.fn_within_tolerance) -- never a workflow-specific one. Google's own
    wf5-config.json carries `recon_tolerance_lakh: 0.01` (= INR 1,000, 10x looser); the On-Prem copy
    of the config instead carries `0.001` (= INR 100 in lakhs), matching WF-4's own
    CENTRAL_TOLERANCE_LAKH precedent. No other business rule is changed.

    ONE DELIBERATE, DOCUMENTED DEPARTURE FROM THE EXECUTED GOOGLE WF-5 (output location): Google
    WF-5 writes its 5 tabs into the SAME spreadsheet WF-1..WF-4 already wrote (a single shared
    Google Sheet across every phase). On-Prem WF-4 already produces its OWN standalone output
    workbook per CLAUDE.md's per-phase independence convention (own run_id, own calc.wfN_* tables,
    no FK to another phase's tables) -- so On-Prem WF-5 produces its OWN standalone output workbook
    too, reading the LATEST VALIDATED WF-4 output workbook's "Current Month PL" tab as its one
    upstream input (never modifying it -- CLAUDE.md Sec.8) and embedding a read-only VALUES copy of
    that tab into its own output so every WF-5 formula stays self-contained and traceable, the same
    "embed the source" pattern WF-4 itself already established for RAW TB / Budget 26-27.

WHAT WF-5 DOES (matching the executed Google WF-5's own stated scope)
    1. parses the upstream Current Month PL grain (GL x Main grouping x Grouping x 15
       profit-centre/unit columns), independently re-validating the profit-centre header guard
       (BUG-1: a header is accepted ONLY if it is a 3-5 digit numeric code)
    2. resolves the profit-centre -> plant-column partition (MFG / RD / CO / OTHER), asserting
       every Current Month PL profit centre is covered by EXACTLY ONE column
    3. builds the Plant-wise Income & Expense Pivot spec (native Excel PivotTable: Main grouping >
       Grouping > GL rows, one "Sum of <profit-centre>" value field per unit)
    4. builds the Plant-wise Operating Statement (per-plant Income / Mfg-Expense / Depreciation /
       roll-ups / KPI percentages, D-066 client-presentation remediation row structure)
    5. builds the Plant-wise P&L (a pure, row-aligned re-presentation of report 1, D-066 report 2
       row structure: SUMMARY block, Hedging SALES row, client COGS labels, "Sub-total" / "Gross
       Profit" labels)
    6. reconciliation R1..R6 (classify every difference, force nothing)
    7. the WF-5 Review audit trail -- every forensic manual/external/unresolved item from the
       client workbook, and every reconciliation outcome, disclosed with a classification and an
       action-required note (never hidden, never silently applied)
    8. the same FAIL > PASS_WITH_WARNINGS > PASS status ladder the executed workflow uses

WHAT WF-5 DOES NOT DO (unchanged from the executed Google WF-5's own stated scope)
    Re-do TB normalization / PL mapping / currency / budget / Current Month PL / Mapping Pivot /
    PL INR (WF-1..WF-4, LOCKED, read-only). Apply any client manual Plant-wise adjustment (export /
    YFSGM reallocation, per-plant RM-PM, the Japan carve-out, any of the manual_adjustment_register
    magic constants) -- every one is DISCLOSED in WF-5 Review, never hardcoded into a calculation.
"""
from __future__ import annotations

import json
import os
import re as _re

_HERE = os.path.dirname(os.path.abspath(__file__))
WF5_CONFIG_PATH = os.path.join(_HERE, "wf5_report_config.json")

# Current Month PL fixed columns (WF-4 build_current_month_pl / D-062 FINAL), 0-based
CMPL = {
    "cocd": 0, "gl": 1, "short_text": 2, "main_grouping": 3, "grouping": 4,
    "sgna": 5, "manufacturing": 6, "rd": 7, "tbl": 8, "diff": 9, "total": 10,
    "unit_first": 11,
}

# Main groupings the plant Operating Statement covers. COGS (per-plant N/A - OBR-12), Finance and
# Tax are intentionally NOT in the plant view (the client plant view itself stops at Cash Profit).
PLANT_VIEW_MAINS = {"Sales", "Expenses", "Depreciation", "Non Operational Income"}

_PROFIT_CENTRE_CODE = _re.compile(r"^\d{3,5}$")


def load_config(path: str | None = None) -> dict:
    with open(path or WF5_CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #
def _num(v):
    if v is None:
        return None
    s = str(v).replace(",", "").strip()
    if s == "" or s.lower() == "none":
        return None
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def _int(v):
    n = _num(v)
    return int(n) if n is not None and float(n).is_integer() else None


def _col_letter_to_idx(letter: str) -> int:
    n = 0
    for ch in str(letter).strip().upper():
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _idx_to_col_letter(idx: int) -> str:
    idx += 1
    s = ""
    while idx:
        idx, r = divmod(idx - 1, 26)
        s = chr(65 + r) + s
    return s


def _z(v):
    """normalise -0.0 -> 0.0 and round to 4dp; None passes through."""
    if v is None:
        return None
    v = round(v, 4)
    return 0.0 if v == 0 else v


def _is_profit_centre_code(s) -> bool:
    return bool(_PROFIT_CENTRE_CODE.match(str(s).strip()))


# --------------------------------------------------------------------------- #
# 1. PARSE  Current Month PL  (WF-4 output, READ ONLY)
# --------------------------------------------------------------------------- #
def parse_cmpl_unit_headers(values: list[list], cfg: dict) -> list[str]:
    """The profit-centre column CODES actually present in the WF-4 Current Month PL header row
    (cols L.., DYNAMIC). A header is accepted ONLY if it is a numeric profit-centre code (3-5
    digits); the first non-code header ends the block (BUG-1 guard, defended independently of WF-4
    even though WF-4's own parser applies the same rule)."""
    up = cfg["upstream"]
    hr = up["cmpl_header_row"]
    first = _col_letter_to_idx(up["cmpl_unit_first_col_letter"])
    header = values[hr - 1] if len(values) >= hr else []
    codes = []
    for ci in range(first, first + 60):
        raw = header[ci] if ci < len(header) else None
        s = "" if raw is None else str(raw).strip()
        if not _is_profit_centre_code(s):
            break
        codes.append(s)
    return codes


def parse_current_month_pl(values: list[list], cfg: dict,
                           unit_codes: list[str] | None = None) -> tuple[list[dict], dict]:
    """Returns (facts, diag). One fact per Current Month PL data row:
    {gl, company_code, short_text, main_grouping, grouping, sgna, manufacturing, rd, tbl, diff,
    total, units:{pc_code -> lakh}}. Amounts are INR lakhs, RAW sign (as WF-4 wrote them)."""
    up = cfg["upstream"]
    fdr = up["cmpl_first_data_row"]
    unit_first = _col_letter_to_idx(up["cmpl_unit_first_col_letter"])
    codes = unit_codes if unit_codes is not None else parse_cmpl_unit_headers(values, cfg)

    facts: list[dict] = []
    for r in values[fdr - 1:]:
        if not r or all((c is None or str(c).strip() == "") for c in r):
            continue
        gl = _int(r[CMPL["gl"]] if CMPL["gl"] < len(r) else None)
        if gl is None:
            continue
        units = {}
        for k, code in enumerate(codes):
            ci = unit_first + k
            units[code] = (_num(r[ci]) if ci < len(r) else None) or 0.0
        facts.append({
            "gl": gl,
            "company_code": _int(r[CMPL["cocd"]]) or 1000,
            "short_text": str(r[CMPL["short_text"]]).strip() if CMPL["short_text"] < len(r) and r[CMPL["short_text"]] is not None else "",
            "main_grouping": str(r[CMPL["main_grouping"]]).strip() if CMPL["main_grouping"] < len(r) and r[CMPL["main_grouping"]] is not None else "",
            "grouping": str(r[CMPL["grouping"]]).strip() if CMPL["grouping"] < len(r) and r[CMPL["grouping"]] is not None else "",
            "sgna": _num(r[CMPL["sgna"]]) or 0.0,
            "manufacturing": _num(r[CMPL["manufacturing"]]) or 0.0,
            "rd": _num(r[CMPL["rd"]]) or 0.0,
            "tbl": _num(r[CMPL["tbl"]]) or 0.0,
            "diff": _num(r[CMPL["diff"]]) or 0.0,
            "total": _num(r[CMPL["total"]]) or 0.0,
            "units": units,
        })
    diag = {
        "fact_count": len(facts),
        "unit_codes": list(codes),
        "unit_count": len(codes),
        "main_groupings": sorted({f["main_grouping"] for f in facts}),
        "per_row_diff_max_lakh": round(max((abs(f["diff"]) for f in facts), default=0.0), 6),
        "per_row_total_vs_units_max_lakh": round(
            max((abs(f["total"] - sum(f["units"].values())) for f in facts), default=0.0), 6),
    }
    return facts, diag


# --------------------------------------------------------------------------- #
# 2. PLANT COLUMN MODEL  (profit-centre -> plant column; exact partition)
# --------------------------------------------------------------------------- #
def build_plant_columns(cfg: dict, cmpl_unit_codes: list[str]) -> tuple[list[dict], dict]:
    """Resolve config.plants.columns against the profit-centre codes actually in Current Month PL.
    Every CMPL profit centre must be covered by EXACTLY ONE column (so the Total column ties to
    the company). Returns (columns, diag). Plant-agnostic: adding a code to config makes another
    column, no code change."""
    cols = []
    covered: dict[str, int] = {}
    for c in cfg["plants"]["columns"]:
        if not c.get("active", True):
            continue
        pcs = [str(p) for p in c["cmpl_profit_centres"] if str(p) in cmpl_unit_codes]
        for p in pcs:
            covered[p] = covered.get(p, 0) + 1
        cols.append({
            "code": c["code"], "label": c["label"], "group": c["column_group"],
            "profit_centres": pcs,
            "poc_validated": bool(c.get("poc_validated", False)),
        })
    missing = [p for p in cmpl_unit_codes if p not in covered]
    double = {p: n for p, n in covered.items() if n > 1}
    diag = {
        "column_count": len(cols),
        "column_labels": [c["label"] for c in cols],
        "profit_centres_in_cmpl": list(cmpl_unit_codes),
        "profit_centres_not_covered": missing,
        "profit_centres_double_covered": double,
        "partition_ok": not missing and not double,
        "poc_validated_plant": cfg["plants"]["poc_validated_plant"],
        "japan_excluded": bool(cfg["plants"].get("japan_excluded_from_poc")),
    }
    return cols, diag


# --------------------------------------------------------------------------- #
# 3. PLANT-WISE INCOME & EXPENSE PIVOT  (native Excel PivotTable spec)
# --------------------------------------------------------------------------- #
def build_pivot_spec(facts: list[dict], cfg: dict, cmpl_unit_codes: list[str]) -> tuple[dict, dict]:
    """STRUCTURAL spec for a REAL native pivot on Current Month PL (same mechanism as WF-4 Mapping
    Pivot). Row groups Main grouping -> Grouping -> GL; value fields = Sum of EACH profit-centre
    column. RAW sign. The diag carries the expected per-profit-centre grand totals for
    reconciliation R4."""
    off = CMPL
    value_fields = [{"name": f"Sum of {c}", "offset": off["unit_first"] + i}
                    for i, c in enumerate(cmpl_unit_codes)]
    spec = {
        "source_sheet": cfg["output"]["tabs"]["pivot"],
        "pivot_source_sheet": cfg["upstream"]["current_month_pl_tab"],
        "source_start_col": 0,
        "row_groups": [off["main_grouping"], off["grouping"], off["gl"]],
        "row_group_names": ["Main grouping", "Grouping", "GL"],
        "value_fields": value_fields,
        "value_layout": "HORIZONTAL",
        "sign_convention": "RAW (Sales/Income negative - matches Current Month PL)",
        "native_pivot": True,
        "fallback_when_native_unavailable": cfg["pivot"]["fallback_when_native_unavailable"],
    }
    gt = {
        "by_profit_centre": {c: round(sum(f["units"].get(c, 0.0) for f in facts), 6)
                             for c in cmpl_unit_codes},
        "grand_total_tbl": round(sum(f["tbl"] for f in facts), 6),
        "source_row_count": len(facts),
        "row_groups": ["Main grouping", "Grouping", "GL"],
        "value_field_names": [v["name"] for v in value_fields],
    }
    return spec, gt


# --------------------------------------------------------------------------- #
# 4. PLANT-WISE OPERATING STATEMENT
# --------------------------------------------------------------------------- #
def _fact_matches(f: dict, main: str, groupings: list[str]) -> bool:
    if f["main_grouping"] != main:
        return False
    if "*" in groupings:
        return True
    return f["grouping"] in groupings


def _line_value_for_pcs(facts: list[dict], main: str, groupings: list[str],
                        pcs: list[str], sign: int) -> float:
    v = 0.0
    for f in facts:
        if not _fact_matches(f, main, groupings):
            continue
        v += sum(f["units"].get(p, 0.0) for p in pcs)
    return sign * v


def _iter_line_specs(cfg: dict):
    """Yield (section, line_dict, sign, main_grouping) for every COMPUTATION line in income_lines +
    mfg_expense_lines (7 client lines + the support line) + depreciation_line. The support line
    (`mfg_support`, client_facing:false) is yielded so R3 completeness folds the Forwarding / R & D
    Expenses / Sales Promotion groupings, and so its per-plant amount can be computed for the WF-5
    Review disclosure - it is NEVER emitted as a client-facing row."""
    il = cfg["income_lines"]
    for ln in il["lines"]:
        if ln.get("row_type") == "SUBTOTAL":
            continue
        yield ("INCOME", ln, il["sign"], ln["main_grouping"])
        for cs in ln.get("cross_section_groupings", []):
            yield ("INCOME_XS", {**ln, "groupings": cs["groupings"]}, il["sign"], cs["main_grouping"])
    me = cfg["mfg_expense_lines"]
    for ln in me["lines"]:
        if ln.get("row_type") == "SUBTOTAL":
            continue
        yield ("MFG_EXP", ln, me["sign"], me["main_grouping"])
    sl = me.get("support_line")
    if sl:
        yield ("MFG_SUPPORT", sl, me["sign"], me["main_grouping"])
    dl = cfg["depreciation_line"]
    yield ("DEPR", dl, dl["sign"], dl["main_grouping"])


def _slug(label: str) -> str:
    return "".join(ch.lower() if ch.isalnum() else "_" for ch in str(label)).strip("_")


def _agg_line(cfg: dict, key: str) -> dict:
    """The rollup_lines / cogs_lines entry that defines a subtotal / rollup key."""
    for ln in cfg["rollup_lines"]["lines"]:
        if ln["key"] == key:
            return ln
    mc = cfg["cogs_lines"].get("material_consumption", {})
    if mc.get("key") == key:
        return mc
    return {}


def _members_of(cfg: dict, key: str) -> list[str]:
    return list(_agg_line(cfg, key).get("members", []))


def _formula_of(cfg: dict, key: str) -> str:
    return _agg_line(cfg, key).get("formula", "")


def _pct_of(cfg: dict, key: str) -> tuple[str, str]:
    for ln in cfg["kpi_lines"]["lines"]:
        if ln["key"] == key:
            return ln.get("num", ""), ln.get("den", "")
    return "", ""


def _detail_values(facts: list[dict], plant_cols: list[dict], cfg: dict) -> dict:
    """key -> {col_label -> lakh}, one entry per COMPUTATION line key (income lines, the 7 client
    mfg lines, mfg_support, depreciation). Cross-section groupings for a key are summed into the
    same key."""
    col_pcs = {c["label"]: c["profit_centres"] for c in plant_cols}
    labels = [c["label"] for c in plant_cols]
    out: dict[str, dict[str, float]] = {}
    for _sec, ln, sign, main in _iter_line_specs(cfg):
        d = out.setdefault(ln["key"], {lab: 0.0 for lab in labels})
        for lab in labels:
            d[lab] += _line_value_for_pcs(facts, main, ln["groupings"], col_pcs[lab], sign)
    return out


def build_operating_statement(facts: list[dict], plant_cols: list[dict], cfg: dict) -> tuple[list[dict], dict]:
    """Client-facing report 1 - the plant-wise OPERATING STATEMENT. Row order, labels, section
    headers, subtotal membership and roll-up formulas come from cfg["operating_statement"]["rows"]
    (D-066). Each row: {key, label, row_type, values:{col_label -> lakh|None}, total, na, note}.
    External-dependency / out-of-scope rows are `na` (values all None) and are disclosed in WF-5
    Review - a value is NEVER fabricated for them."""
    labels = [c["label"] for c in plant_cols]
    dv = _detail_values(facts, plant_cols, cfg)

    rows: list[dict] = []
    by_key: dict[str, dict] = {}

    def _push(row):
        rows.append(row)
        by_key[row["key"]] = row

    def _combine(formula: str) -> dict:
        acc = {lab: 0.0 for lab in labels}
        op = "+"
        for t in formula.replace("-", " - ").replace("+", " + ").split():
            if t in ("+", "-"):
                op = t
                continue
            s = 1.0 if op == "+" else -1.0
            src = (by_key.get(t) or {}).get("values") or {}
            for lab in labels:
                acc[lab] += s * (src.get(lab) or 0.0)
        return acc

    for spec in cfg["operating_statement"]["rows"]:
        kind = spec["kind"]
        if kind == "header":
            _push({"key": "hdr_" + _slug(spec["label"]), "label": spec["label"],
                   "row_type": "SECTION_HEADER", "values": {}, "total": None, "na": False, "note": ""})
        elif kind == "detail":
            k = spec["key"]
            d = dv.get(k, {lab: 0.0 for lab in labels})
            vv = {lab: _z(d.get(lab, 0.0)) for lab in labels}
            _push({"key": k, "label": spec["label"], "row_type": "DETAIL", "values": vv,
                   "total": _z(sum(d.get(lab, 0.0) for lab in labels)), "na": False,
                   "note": spec.get("explain", "")})
        elif kind == "na":
            _push({"key": spec["key"], "label": spec["label"], "row_type": "DETAIL",
                   "values": {lab: None for lab in labels}, "total": None, "na": True,
                   "note": spec.get("explain", ""), "obr": spec.get("obr"),
                   "is_pct": bool(spec.get("is_pct"))})
        elif kind == "subtotal":
            k = spec["key"]
            members = _members_of(cfg, k)
            mrows = [by_key.get(m) for m in members]
            if spec.get("na_if_any_member_na") and any((mr is None or mr["na"]) for mr in mrows):
                _push({"key": k, "label": spec["label"], "row_type": "SUBTOTAL",
                       "values": {lab: None for lab in labels}, "total": None, "na": True,
                       "note": spec.get("explain", ""), "members": members})
            else:
                vv = {lab: _z(sum(((by_key.get(m) or {}).get("values") or {}).get(lab) or 0.0
                                  for m in members)) for lab in labels}
                _push({"key": k, "label": spec["label"], "row_type": "SUBTOTAL", "values": vv,
                       "total": _z(sum(vv.values())), "na": False, "note": spec.get("explain", ""),
                       "members": members})
        elif kind == "rollup":
            k = spec["key"]
            formula = _formula_of(cfg, k)
            vv = {lab: _z(v) for lab, v in _combine(formula).items()}
            _push({"key": k, "label": spec["label"], "row_type": "ROLLUP", "values": vv,
                   "total": _z(sum(v or 0.0 for v in vv.values())), "na": False,
                   "note": spec.get("explain", ""), "formula": formula})
        elif kind == "pct":
            k = spec["key"]
            num_k, den_k = _pct_of(cfg, k)
            numr, denr = by_key.get(num_k), by_key.get(den_k)
            vv = {}
            for lab in labels:
                nn = (numr or {}).get("values", {}).get(lab)
                dd = (denr or {}).get("values", {}).get(lab)
                vv[lab] = _z(nn / dd) if (dd not in (None, 0) and nn is not None) else None
            nt, dt = (numr or {}).get("total"), (denr or {}).get("total")
            tot = _z(nt / dt) if (dt not in (None, 0) and nt is not None) else None
            _push({"key": k, "label": spec["label"], "row_type": "PCT", "values": vv, "total": tot,
                   "na": False, "note": spec.get("note", ""), "num": num_k, "den": den_k, "is_pct": True})

    inc_keys = [s["key"] for s in cfg["operating_statement"]["rows"]
                if s["kind"] == "detail" and s["key"] in [l["key"] for l in cfg["income_lines"]["lines"]]]
    mfg_keys = [s["key"] for s in cfg["operating_statement"]["rows"]
                if s["kind"] == "detail" and s["key"] in [l["key"] for l in cfg["mfg_expense_lines"]["lines"]]]
    diag = {
        "row_count": len(rows),
        "detail_rows": sum(1 for r in rows if r["row_type"] == "DETAIL" and not r["na"]),
        "na_rows": [r["key"] for r in rows if r["na"]],
        "column_labels": labels,
        "income_line_keys": inc_keys,
        "mfg_line_keys": mfg_keys,
        "support_line_values": {lab: _z(dv.get("mfg_support", {}).get(lab, 0.0)) for lab in labels},
        "support_line_total": _z(sum(dv.get("mfg_support", {}).values())),
        "row_keys": [r["key"] for r in rows],
    }
    return rows, diag


# --------------------------------------------------------------------------- #
# 5. PLANT-WISE P&L  (client-facing report 2 - STRUCTURALLY DISTINCT)
# --------------------------------------------------------------------------- #
def build_plant_pl(operating_statement: list[dict], plant_cols: list[dict], cfg: dict) -> tuple[list[dict], dict]:
    """Client-facing report 2 - the plant-wise P&L. Row order/labels from cfg["plant_pl"]["rows"]
    (D-066): a top SUMMARY block, the client Hedging SALES row, the client COGS labels (RM PM /
    Other COGS), "Sub-total" for the Mfg roll-up and "Gross Profit" for the final profitability
    line. Every deterministic P&L cell RE-POINTS into the Operating Statement (row-aligned) - the
    P&L is a pure presentation over report 1. Japan carve-out dropped (OBR-5)."""
    labels = [c["label"] for c in plant_cols]
    os_by_key = {r["key"]: r for r in operating_statement}
    out: list[dict] = []
    for spec in cfg["plant_pl"]["rows"]:
        kind = spec["kind"]
        if kind == "header":
            out.append({"key": "hdr_" + _slug(spec["label"]), "label": spec["label"],
                        "row_type": "SECTION_HEADER", "values": {}, "total": None, "na": False,
                        "ref_key": None})
            continue
        if kind == "na":
            out.append({"key": spec["key"], "label": spec["label"], "row_type": "DETAIL",
                        "values": {lab: None for lab in labels}, "total": None, "na": True,
                        "note": spec.get("explain", ""), "obr": spec.get("obr"), "ref_key": None,
                        "is_pct": bool(spec.get("is_pct"))})
            continue
        os_key = spec["key"] if kind == "ref_os" else spec["os_key"]
        src = os_by_key.get(os_key)
        if src is None or src.get("na"):
            out.append({"key": spec["key"], "label": spec["label"],
                        "row_type": (src["row_type"] if src else "DETAIL"),
                        "values": {lab: None for lab in labels}, "total": None, "na": True,
                        "note": spec.get("explain", ""), "ref_key": os_key})
        else:
            out.append({"key": spec["key"], "label": spec["label"], "row_type": src["row_type"],
                        "values": {lab: src["values"].get(lab) for lab in labels},
                        "total": src["total"], "na": False, "note": spec.get("explain", ""),
                        "ref_key": os_key})
    diag = {
        "row_count": len(out),
        "column_labels": labels,
        "japan_column_present": any("japan" in lab.lower() for lab in labels),  # must be False
        "poc_validated_plant_label": next((c["label"] for c in plant_cols if c["poc_validated"]), None),
        "na_rows": [r["key"] for r in out if r["na"]],
        "row_keys": [r["key"] for r in out],
        "has_summary_block": any(r["key"].startswith("summary_") for r in out),
        "hedging_row_present": any(r["key"] == "hedging" for r in out),
    }
    return out, diag


def scan_error_tokens(values: list[list]) -> list[dict]:
    """Scan a read-back matrix for spreadsheet error tokens. Any hit means the WRITTEN client-
    facing output is invalid, regardless of the in-memory reconciliation verdict."""
    toks = ("#REF!", "#DIV/0!", "#VALUE!", "#N/A", "#NAME?", "#NUM!", "#ERROR!")
    hits = []
    for ri, row in enumerate(values or []):
        for ci, cell in enumerate(row or []):
            s = "" if cell is None else str(cell)
            for t in toks:
                if t in s:
                    hits.append({"row": ri + 1, "col": ci + 1, "token": t, "cell": s[:60]})
    return hits


# --------------------------------------------------------------------------- #
# 6. RECONCILIATION  (R1..R6 - classify, never force)
# --------------------------------------------------------------------------- #
def reconciliation(facts: list[dict], operating_statement: list[dict], plant_cols: list[dict],
                   pivot_gt: dict, cfg: dict, cmpl_unit_codes: list[str],
                   cmpl_diag: dict) -> dict:
    tol = cfg["recon_tolerance_lakh"]
    checks = []

    def add(cid, name, a, b, hard, extra=None):
        d = (a or 0.0) - (b or 0.0)
        ok = abs(d) <= tol
        rec = {"id": cid, "check": name, "lhs": round(a or 0.0, 4), "rhs": round(b or 0.0, 4),
               "diff": round(d, 4), "ok": ok, "hard_fail": hard}
        if extra:
            rec.update(extra)
        checks.append(rec)
        return ok

    labels = [c["label"] for c in plant_cols]

    # ---- R1: for every reported DETAIL line, Total == Sum plant columns ----
    r1_bad = []
    for r in operating_statement:
        if r["row_type"] not in ("DETAIL",) or r["na"]:
            continue
        s = sum((r["values"].get(lab) or 0.0) for lab in labels)
        if abs(s - (r["total"] or 0.0)) > tol:
            r1_bad.append({"line": r["key"], "sum_cols": round(s, 4), "total": round(r["total"] or 0.0, 4)})
    checks.append({"id": "R1", "check": "every reported line: Total == Sum of plant/CO/OTHER columns",
                   "ok": not r1_bad, "hard_fail": True, "offenders": r1_bad})

    # ---- R2: OTHER (dormant/unused) column ~= 0 across reported lines ----
    other_labels = [c["label"] for c in plant_cols if c["group"] == "OTHER"]
    other_sum = 0.0
    for r in operating_statement:
        if r["row_type"] != "DETAIL" or r["na"]:
            continue
        for lab in other_labels:
            other_sum += abs(r["values"].get(lab) or 0.0)
    checks.append({"id": "R2", "check": "OTHER (dormant/unused profit centres) column ~= 0",
                   "value_lakh": round(other_sum, 4), "tolerance_lakh": tol,
                   "ok": round(other_sum, 10) <= tol, "hard_fail": False})

    # ---- R3: poc_validated_plant - folded groupings cover the whole column ----
    poc_pc = cfg["plants"]["poc_validated_plant"]
    support_groupings = set((cfg["mfg_expense_lines"].get("support_line") or {}).get("groupings", []))
    folded_pairs = set()
    for _sec, ln, _sign, main in _iter_line_specs(cfg):
        for f in facts:
            if _fact_matches(f, main, ln["groupings"]):
                folded_pairs.add((f["main_grouping"], f["grouping"]))
    folded_col = sum(f["units"].get(poc_pc, 0.0) for f in facts
                     if (f["main_grouping"], f["grouping"]) in folded_pairs
                     and f["main_grouping"] in PLANT_VIEW_MAINS)
    whole_col = sum(f["units"].get(poc_pc, 0.0) for f in facts
                    if f["main_grouping"] in PLANT_VIEW_MAINS)
    support_col = sum(f["units"].get(poc_pc, 0.0) for f in facts
                      if f["main_grouping"] == cfg["mfg_expense_lines"]["main_grouping"]
                      and f["grouping"] in support_groupings)
    add("R3", f"poc plant {poc_pc}: folded groupings cover the whole column (Sales/Expenses/Depreciation/Non-Op-Income)",
        folded_col, whole_col, True,
        {"support_groupings_lakh": round(support_col, 4), "support_groupings": sorted(support_groupings)})

    # ---- R4: pivot per-profit-centre grand totals == Current Month PL column totals ----
    r4_bad = []
    col_tot_from_facts = {c: round(sum(f["units"].get(c, 0.0) for f in facts), 6) for c in cmpl_unit_codes}
    for c in cmpl_unit_codes:
        a = pivot_gt["by_profit_centre"].get(c, 0.0)
        b = col_tot_from_facts.get(c, 0.0)
        if abs(a - b) > tol:
            r4_bad.append({"profit_centre": c, "pivot": round(a, 4), "cmpl": round(b, 4)})
    checks.append({"id": "R4", "check": "pivot 'Sum of <pc>' grand totals == Current Month PL profit-centre column totals",
                   "ok": not r4_bad, "hard_fail": True, "offenders": r4_bad})

    # ---- R6: export reallocation residual (disclose, NOT force) ----
    reg = {e["id"]: e for e in cfg["manual_adjustment_register"]["entries"]}
    exports_row = next((r for r in operating_statement if r["key"] == "exports"), None)
    co_labels = [c["label"] for c in plant_cols if c["group"] == "CO"]
    co_exports = sum((exports_row["values"].get(lab) or 0.0) for lab in co_labels) if exports_row else 0.0
    checks.append({
        "id": "R6", "check": "export reallocation residual quantified (Sales Register / YFSGM - OBR-3)",
        "co_column_exports_lakh": round(co_exports, 4),
        "reallocation_amount_lakh": reg.get("PWA-1", {}).get("amount_lakh"),
        "ok": True, "hard_fail": False, "review_category": "EXTERNAL SOURCE",
    })

    hard_failed = [c for c in checks if c.get("hard_fail") and not c["ok"]]
    soft_failed = [c for c in checks if not c.get("hard_fail") and not c["ok"]]
    return {
        "checks": checks,
        "hard_failed": hard_failed,
        "soft_failed": soft_failed,
        "reconciled": len(hard_failed) == 0,
        "column_totals_from_cmpl_lakh": col_tot_from_facts,
    }


# --------------------------------------------------------------------------- #
# 7. WF-5 REVIEW  (the audit trail - classify every difference; hide nothing)
# --------------------------------------------------------------------------- #
REVIEW_HEADER = ["Control ID", "Category", "Report", "Plant", "Line", "GL",
                 "Automation amount (INR L)", "Client amount (INR L)", "Variance",
                 "Source classification", "Explanation", "Action required", "POC status"]


def build_review(cfg: dict, recon: dict, plant_diag: dict, os_diag: dict, cmpl_diag: dict) -> list[list]:
    rows: list[list] = []
    n = [0]

    def row(cat, report, plant, line, gl, autov, clientv, src, expl, action, status):
        n[0] += 1
        var = None
        if isinstance(autov, (int, float)) and isinstance(clientv, (int, float)):
            var = round(autov - clientv, 4)
        rows.append([f"WF5-{n[0]:03d}", cat, report, plant, line,
                     gl if gl is not None else "",
                     "" if autov is None else autov,
                     "" if clientv is None else clientv,
                     "" if var is None else var,
                     src, expl, action, status])

    for e in cfg["manual_adjustment_register"]["entries"]:
        row(e["review_category"], "Plant-wise (client workbook)", "", e["cells"], None,
            None, e.get("amount_lakh"), f"class {e['class']}",
            f"{e['id']}: {e['what']}. WF-5 treatment: {e['wf5_treatment']}.",
            f"Client confirmation - {e.get('obr', 'see forensic')}", e["review_category"])

    for c in recon["checks"]:
        cat = "PASS" if c["ok"] else ("UNRESOLVED" if c.get("hard_fail") else "WARNING")
        if c["id"] == "R6":
            cat = "EXTERNAL SOURCE"
        row(cat, "Plant-wise reconciliation", "", c.get("check", c["id"]), None,
            c.get("lhs"), c.get("rhs"), "reconciliation",
            json.dumps({k: c[k] for k in ("offenders", "value_lakh", "co_column_exports_lakh") if k in c}),
            "none" if c["ok"] else "investigate before publishing plant reports",
            "PASS" if c["ok"] else ("FAIL" if c.get("hard_fail") else "WARNING"))

    if not plant_diag["partition_ok"]:
        row("UNRESOLVED", "Plant-wise columns", "", "profit-centre partition", None, None, None,
            "config", f"not covered={plant_diag['profit_centres_not_covered']} "
                      f"double={plant_diag['profit_centres_double_covered']}",
            "fix config.plants.columns so every Current Month PL profit centre is in exactly one column",
            "FAIL")
    row("NOT IN POC", "Plant-wise P&L", "Unit-7", "Japan / Non-Japan carve-out", None, None, None,
        "class 5 (Sales Register)", "Client hand-keyed Japan Exports + RM-PM. EXCLUDED. Unit-7 reported as one column.",
        "Client confirmation - OBR-5", "NOT IN POC")
    row("EXTERNAL SOURCE", "Plant-wise Operating Statement / P&L", "all plants",
        "COGS - RMPM / RM PM (per plant + Total)", None, None, None, "class 7 (inventory / Sales Register)",
        "D-066: row present but N/A. RM PM per-plant values require an external Sales Register / inventory source.",
        "Client confirmation - OBR-12", "NOT IN POC")
    row("UNRESOLVED", "Plant-wise Operating Statement / P&L", "all plants",
        "COGS - Other / Other COGS (per plant + Total)", None, None, None, "class 8 (report-derived) + 4 (manual)",
        "D-066: row present but N/A. Client 'other COGS' is a company plug spread to plants; not reproduced.",
        "Client confirmation - OBR-12 / OBR-13", "NOT IN POC")
    row("EXTERNAL SOURCE", "Plant-wise Operating Statement / P&L", "all plants",
        "Material Consumption (per plant)", None, None, None, "class 7 (inventory / Sales Register)",
        "D-066: N/A while both COGS members are N/A. Company COGS stays a WF-4 PL INR figure.",
        "Client confirmation - OBR-12", "NOT IN POC")
    _hedge = cfg.get("hedging_line", {})
    row(_hedge.get("review_category", "UNRESOLVED"), "Plant-wise P&L", "all plants",
        "Hedging / Realised Gain/(loss)", (_hedge.get("candidate_gls") or [None])[0], None, None,
        "class 8 / 10 (ambiguous)",
        "D-066: client SALES row present but N/A. GL 3909500 is Finance/FE (not Sales) with no balance this "
        "period; GL 6508100 (Forex Difference - Unrealised) is explicitly excluded as a candidate.",
        "Client confirmation - OBR-18", "PASS_WITH_WARNINGS")
    _sl = (cfg["mfg_expense_lines"].get("support_line") or {})
    _sv = (os_diag or {}).get("support_line_total")
    row(_sl.get("review_category", "WARNING"), "Plant-wise Operating Statement / P&L", "all plants",
        "Expenses groupings excluded from the client plant Mfg block", None, _sv, None, "class 2 (WF-4-derived)",
        "D-066: " + ", ".join(_sl.get("groupings", [])) + " are folded into R3 completeness but are NOT "
        "client-facing plant Mfg rows. Poc-plant amount: " + str((os_diag or {}).get("support_line_values", {}).get(
            plant_diag.get("poc_validated_plant", ""), "")) + " L ; company Total: " + str(_sv) + " L.",
        "none (reconciliation completeness only)", "PASS_WITH_WARNINGS")
    row("NOT IN POC", "Plant-wise P&L", "all plants", "CCPC $/1000 + production quantity (Qty. in lakhs)", None,
        None, None, "class 7 (production system) / 4 (inline FX)",
        "D-066: row present but N/A. Would need the production-quantity source + WF-3 controlled FX.",
        "Client confirmation - OBR-15", "NOT IN POC")
    row("WARNING", "Plant-wise Operating Statement", "all plants", "MTD / prior-period columns", None,
        None, None, "class 9 (prior MIS)",
        "No prior-MIS source in this build. Current-period YTD populated; MTD left blank (never fabricated).",
        "Resolve OBR-7 (previous MIS output as prior-YTD source)", "PASS_WITH_WARNINGS")
    row("MANUAL ADJUSTMENT", "Plant-wise Operating Statement", "CO", "Mfg-expense rows", None,
        None, None, "class 3 (client presentation)",
        "Client zeroes the CO column on Mfg-expense rows. WF-5 shows CO's real spend so Total ties to the company.",
        "Client confirmation - OBR-14", "PASS_WITH_WARNINGS")

    for e in cfg["function_reclass"]["entries"]:
        row("MANUAL ADJUSTMENT", "Function split (inherited from WF-4)", "", e["short_text"], e["gl"],
            None, e["observed_poc"]["amount_lakh"], f"OBR {e['obr']}",
            f"{e['rule']['description']} Direction {e['rule']['from_function']}->{e['rule']['to_function']}. "
            f"Observed {e['observed_poc']['period']} {e['observed_poc']['effect']}. "
            "WF-5 inherits WF-4's function split UNCHANGED and applies nothing.",
            "Client confirmation - recurring rule or month-specific?", "PASS_WITH_WARNINGS")

    return rows


# --------------------------------------------------------------------------- #
# 8. STATUS LADDER
# --------------------------------------------------------------------------- #
def evaluate_wf5_status(*, cmpl_diag: dict, plant_diag: dict, recon: dict,
                        upstream_blocking_rows: int = 0,
                        output_id_ok: bool = True,
                        wf4_tabs_unmodified: bool = True,
                        readback_errors: list | None = None,
                        client_output_error_tokens: list | None = None) -> tuple[str, list, list]:
    readback_errors = readback_errors or []
    client_output_error_tokens = client_output_error_tokens or []
    blocking, warnings = [], []

    if upstream_blocking_rows:
        blocking.append(f"WF-4 upstream carries {upstream_blocking_rows} BLOCKING condition(s) - upstream not clean")
    if cmpl_diag["fact_count"] == 0:
        blocking.append("Current Month PL is empty / unreadable")
    if not cmpl_diag["unit_codes"]:
        blocking.append("Current Month PL profit-centre header row unreadable")
    if not output_id_ok:
        blocking.append("output identity unset or == the WF-4 input identity")
    if not wf4_tabs_unmodified:
        blocking.append("a WF-1..WF-4 output was modified by WF-5")
    if not plant_diag["partition_ok"]:
        blocking.append(f"profit-centre partition broken: not covered={plant_diag['profit_centres_not_covered']}, "
                        f"double covered={plant_diag['profit_centres_double_covered']}")
    for c in recon["hard_failed"]:
        blocking.append(f"reconciliation {c['id']} failed: {c.get('check')} (diff {c.get('diff')})")
    for e in readback_errors:
        blocking.append(f"read-back error: {e}")
    if client_output_error_tokens:
        n = len(client_output_error_tokens)
        first = client_output_error_tokens[0]
        blocking.append(f"GAP-1: client-facing output contains {n} formula error token(s) "
                        f"(e.g. {first.get('token')} at {first.get('tab', '?')} "
                        f"r{first.get('row')}c{first.get('col')}) - the written report is invalid")

    for c in recon["soft_failed"]:
        warnings.append(f"reconciliation {c['id']} warning: {c.get('check')} (value {c.get('value_lakh', c.get('diff'))})")
    warnings.append("per-plant COGS rendered N/A (OBR-12); Japan carve-out excluded (OBR-5); "
                    "CCPC/quantity block omitted (OBR-15); MTD/prior-period plant columns blank (OBR-7)")
    warnings.append("export / YFSGM plant reallocation NOT applied - CO column retains the export revenue "
                    "(Sales Register source, OBR-3); every client manual Plant-wise adjustment is disclosed in WF-5 Review")

    if blocking:
        return "FAIL", blocking, warnings
    return "PASS_WITH_WARNINGS", blocking, warnings
