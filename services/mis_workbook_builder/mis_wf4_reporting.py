"""WF-4 (Consolidated MIS Reporting Engine) business logic for the On-Prem MIS -- OFFLINE ORACLE
ONLY, mirroring mis_wf2_tbcm.py / mis_wf3_mapping.py's role: never registered in mis_app.py, no
HTTP route.

AUTHORITY
    Top-precedence per CLAUDE.md Sec.3: the EXECUTED Google WF-4 ("WF-4 - Consolidated MIS
    Reporting Engine", workflow id 883K93gKSxLiyOLe) AND its execution payload --
    M0-Baseline/snapshots/20261021T152346Z/raw_execution_payloads/execution_10114__WF-4.json, n8n
    execution 10114, status=success, finished=true, run_id MED-MIS-20261021-145350-b47a8c, WF-4
    Result status=PASS_WITH_WARNINGS, proceed_to_wf5=true. A REAL, dynamically executed n8n run
    (mode=integrated, triggered by WF-6 execution 10110 -- M0-Baseline/WF6_EXECUTION_FORENSICS.md).

    This module is a DIRECT PORT of the Google oracle MIS Google/phase1/wf4_logic.py (902 lines),
    which the executed workflow's Code nodes are built from (same pattern as wf3_logic.py). Per
    the WF-4 directive's own instruction to "reuse its actual test cases or logic where
    applicable", the aggregation algorithm (build_reporting_facts / aggregate_pl_inr /
    build_mapping_pivot / mapping_pivot_reconciliation / budget_reconciliation /
    pl_reconciliation / evaluate_wf4_status) is transcribed near-verbatim. Business-rule data
    (PL INR line hierarchy, the Budget<->PL INR crosswalk, section/function-split maps, POC
    hardcodes) is transcribed from MIS Google/config/wf4-report-config.json into
    services/mis_workbook_builder/wf4_report_config.json (same file, trimmed to the keys WF-4
    needs, with TWO entries corrected to the EXECUTED values -- see WF4_CONFIG docstring note).

    ONE DELIBERATE, DOCUMENTED DEPARTURE FROM THE EXECUTED GOOGLE WF-4: it reads "WF-3 Normalized"
    (a WF-3 output tab) for the PL universe + op_main/op_mapping, and the LOCKED WF-2 "TB Current
    month" for the unit split. Neither tab exists on-prem (WF-1's output-workbook writing is not
    implemented -- OQ-P1-02; WF-3/WF-4 must stay independent of each other per the directive).
    WF-4 therefore re-derives the PL universe and unit split DIRECTLY from RAW TB -- the same
    cells WF-1/WF-2/WF-3 already validate -- using the SAME BS_PL_WORKBOOK operational
    classification authority already confirmed (by this project, this session) to be the one the
    executed Google pipeline actually works on (docs/migration/phase-5-wf3-offline.md Sec.1.3,
    Sec.6; docs/migration/pl-classification-working-authority.md). This reproduces op_main /
    op_mapping VERBATIM from the same source WF-3's "operational (PRIMARY)" authority already
    uses -- it does not invent a new classification path.

    OQ-P2-02 (the five "dormant" units 1120/1150/1460/1715/1799) is NOT resolved here. The
    executed Google WF-4 used the GOOGLE_CONFIG function-split variant (drops the five dormant
    units from the SGNA/Manufacturing/R&D split entirely); this module reproduces that -- it is
    what the one confirmed-working pipeline actually ran. The CLIENT_WORKBOOK variant (keeps them
    in Manufacturing) is NOT silently applied; `facts_diag.function_split_dropped_lakh` already
    quantifies the OQ-P2-02 impact exactly (the amount that would move INTO Manufacturing if the
    CLIENT_WORKBOOK variant were chosen instead) -- so the disagreement stays fully visible without
    a second, parallel aggregation pass.

WHAT WF-4 DOES (matching the executed Google WF-4's own stated scope)
    1. builds one REPORTING FACT per PL GL (from RAW TB + the BS_PL_WORKBOOK operational
       classification), with the SGNA/Manufacturing/R&D function split and the per-plant/unit
       split, RAW TB sign (no sign flip here -- the report sign is applied ONLY in the PL INR fold)
    2. Current Month PL: the GL x Plant/Unit grain fact/reporting table (WF-5's own future input)
    3. PL INR: the 58-line client MIS hierarchy (Actual + Budget + Variance), using the transcribed
       line hierarchy + the deterministic Budget<->PL INR crosswalk + the disclosed POC hardcodes
    4. Mapping Pivot: the reconciliation structure for a genuine Excel PivotTable over Current
       Month PL (grand totals must tie to the WF-3-equivalent included PL population and to the
       RAW-TB-derived per-unit column totals)
    5. Budget reconciliation: the 4-level waterfall (source total -> crosswalk-consumed ->
       intentionally-unconsumed -> residual), proving nothing is silently dropped or invented
    6. PL reconciliation: ties the independently-derived PL population, through Current Month PL,
       through to every PL INR section total -- with every documented POC adjustment (AY13/22/27/33)
       named, not hidden
    7. the same FAIL > PASS_WITH_WARNINGS > PASS status ladder the executed workflow uses

WHAT WF-4 DOES NOT DO (unchanged from the executed Google WF-4's own stated scope)
    Re-map GLs (reuses the already-confirmed-working BS_PL_WORKBOOK authority, does not re-derive
    a new one), re-run currency conversion (that is WF-3's concern; WF-4 does not consume FX here),
    re-apply approved exclusions beyond what RAW-TB-level exclusion already does, any fuzzy /
    semantic / LLM reclassification, plant-wise anything (WF-5).
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

_HERE = os.path.dirname(os.path.abspath(__file__))
WF4_CONFIG_PATH = os.path.join(_HERE, "wf4_report_config.json")

# The centralized project tolerance (ref.tolerance_policy scope='ALL', INR 100) expressed in
# lakhs, for use wherever this module compares lakh-denominated figures. Google's own
# wf4-report-config.json `recon_tolerance_lakh: 0.01` (= INR 1,000) is NOT used here -- the WF-4
# directive explicitly requires the centralized INR 100 tolerance, never a workflow-specific one.
CENTRAL_TOLERANCE_LAKH = 100 / 100_000

BS_BELOW = 2_999_999
GL_COL = 4            # D
SHORT_TEXT_COL = 5     # E
CRCY_COL = 6           # F
BAL_CARRYFORWARD_COL = 7   # G
DEBIT_COL = 8          # H
CREDIT_COL = 9         # I
UNIT_FIRST_COL = 14    # N
UNIT_LAST_COL = 28     # AB
FIRST_DATA_ROW = 6     # RAW TB (header row 5, same contract as WF-1/WF-2/WF-3)


def load_config(path: str | None = None) -> dict:
    with open(path or WF4_CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def _num(v: Any) -> float | None:
    if v is None:
        return None
    s = str(v).replace(",", "").strip()
    if s == "" or s.lower() == "none":
        return None
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def _to_decimal(v: Any) -> Decimal | None:
    if v is None or v == "":
        return None
    try:
        return Decimal(str(v).strip().replace(",", ""))
    except (InvalidOperation, ValueError):
        return None


def gl_class(gl: int) -> str:
    return "BS" if gl < BS_BELOW else "PL"


# ============================================================================================
# 1. RAW TB -> one row per distinct GL, with the 15-unit split preserved (own copy, per the
#    directive's instruction that WF-4 stays independent of WF-1/WF-2/WF-3's tables -- same
#    pattern mis_wf2_tbcm.py / mis_wf3_mapping.py already each keep their own copy of this).
# ============================================================================================

@dataclass
class RawRow:
    row_no: int
    gl_raw: str
    short_text: str | None
    crcy: str | None
    bal_carryforward: Decimal
    debit: Decimal
    credit: Decimal
    units: dict[int, Decimal]       # 1-based position (1..15) -> amount


@dataclass
class Line:
    row_no: int
    gl: int
    gl_class: str
    short_text: str | None
    crcy: str | None
    company_total: Decimal
    units: dict[int, Decimal]


def parse_raw_rows(matrix: list[list[Any]], first_data_row: int = FIRST_DATA_ROW) -> list[RawRow]:
    rows: list[RawRow] = []
    for row_no in range(first_data_row, len(matrix) + 1):
        raw = matrix[row_no - 1] if row_no - 1 < len(matrix) else []

        def cell(col: int) -> Any:
            return raw[col - 1] if col - 1 < len(raw) else None

        gl_cell = cell(GL_COL)
        if gl_cell is None or str(gl_cell).strip() == "":
            continue
        units: dict[int, Decimal] = {}
        for i in range(UNIT_FIRST_COL, UNIT_LAST_COL + 1):
            v = _to_decimal(cell(i))
            if v is not None:
                units[i - UNIT_FIRST_COL + 1] = v
        rows.append(RawRow(
            row_no=row_no,
            gl_raw=str(gl_cell).strip(),
            short_text=(str(cell(SHORT_TEXT_COL)).strip() if cell(SHORT_TEXT_COL) is not None else None),
            crcy=(str(cell(CRCY_COL)).strip() if cell(CRCY_COL) is not None else None),
            bal_carryforward=_to_decimal(cell(BAL_CARRYFORWARD_COL)) or Decimal(0),
            debit=_to_decimal(cell(DEBIT_COL)) or Decimal(0),
            credit=_to_decimal(cell(CREDIT_COL)) or Decimal(0),
            units=units,
        ))
    return rows


def build_lines(raw_rows: list[RawRow]) -> tuple[list[Line], list[int], list[int]]:
    """First-occurrence-wins dedup by GL. Returns (lines, duplicate_gls, fractional_row_nos)."""
    seen: set[int] = set()
    lines: list[Line] = []
    duplicates: list[int] = []
    fractional: list[int] = []
    for r in raw_rows:
        dec = _to_decimal(r.gl_raw)
        if dec is None:
            continue
        if dec != dec.to_integral_value():
            fractional.append(r.row_no)
            continue
        gl = int(dec)
        if gl in seen:
            duplicates.append(gl)
            continue
        seen.add(gl)
        lines.append(Line(
            row_no=r.row_no, gl=gl, gl_class=gl_class(gl), short_text=r.short_text, crcy=r.crcy,
            company_total=r.bal_carryforward + r.debit - r.credit, units=dict(r.units),
        ))
    return lines, duplicates, fractional


# ============================================================================================
# 2. Classification -- reuses the CONFIRMED-WORKING BS_PL_WORKBOOK operational authority
#    (docs/migration/pl-classification-working-authority.md). op_main/op_mapping are VERBATIM
#    from that authority -- the same values WF-3's own "operational (PRIMARY)" layer produces.
# ============================================================================================

@dataclass
class MappingEntry:
    main_grouping: str | None
    grouping_name: str | None


@dataclass
class ClassifiedPlLine:
    line: Line
    op_main: str
    op_mapping: str
    mapped: bool


def classify_pl_lines(
    lines: list[Line],
    operational_lookup: dict[tuple[str, int], MappingEntry],
    company_code: str = "1000",
) -> tuple[list[ClassifiedPlLine], list[int]]:
    """Only PL lines are classified (WF-4's own scope, matching the executed Google WF-4, which
    never touches BS GLs). Returns (classified_pl_lines, unmapped_pl_gls)."""
    out: list[ClassifiedPlLine] = []
    unmapped: list[int] = []
    for l in lines:
        if l.gl_class != "PL":
            continue
        entry = operational_lookup.get((company_code, l.gl))
        if entry is None:
            unmapped.append(l.gl)
            out.append(ClassifiedPlLine(l, "", "", False))
            continue
        out.append(ClassifiedPlLine(l, entry.main_grouping or "", entry.grouping_name or "", True))
    return out, unmapped


def section_of(op_main: str, cfg: dict) -> str:
    sbm = cfg.get("section_by_main", {})
    return sbm.get(str(op_main).strip(), "UNMAPPED")


# ============================================================================================
# 3. REPORTING FACTS -- direct port of wf4_logic.build_reporting_facts, adapted to read
#    ClassifiedPlLine (RAW-TB-derived) instead of a WF-3 Normalized tab row.
# ============================================================================================

@dataclass
class Fact:
    gl: int
    company_code: str
    short_text: str
    section: str
    op_main: str
    op_mapping: str
    sign: int
    sgna: float
    manufacturing: float
    rd: float
    tbl: float
    split_sum: float
    units: dict[str, float]
    total: float
    diff: float


def build_reporting_facts(
    classified: list[ClassifiedPlLine], cfg: dict, unit_codes: list[str] | None = None,
    company_code: str = "1000",
) -> tuple[list[Fact], dict]:
    unit_codes = unit_codes if unit_codes is not None else list(cfg["unit_order"])
    div = cfg["lakh_divisor"]
    sign_by_section = cfg["section_sign"]
    fu = cfg["function_units"]
    mfg_u, sgna_u, rd_u = set(fu["MANUFACTURING"]), set(fu["SGNA"]), set(fu["RD"])
    rd_override = fu["rd_expenses_override_mapping"]
    # unit position (1..15) -> profit-centre code, from ref.approved_profit_centre order
    # (the same UNIT_ORDER WF-1/WF-2/WF-3 already use); passed in via unit_codes at position i.
    pos_to_code = {i + 1: c for i, c in enumerate(cfg["unit_order"])}

    facts: list[Fact] = []
    for c in classified:
        if not c.mapped:
            continue
        op_main, mapping = c.op_main, c.op_mapping
        section = section_of(op_main, cfg)
        sign = sign_by_section.get(section, 1)
        tbl = float(c.line.company_total) / div

        units_by_code: dict[str, float] = {}
        for pos, amt in c.line.units.items():
            code = pos_to_code.get(pos)
            if code:
                units_by_code[code] = float(amt)

        mfg = sum(units_by_code.get(code, 0.0) for code in mfg_u) / div
        sgna = sum(units_by_code.get(code, 0.0) for code in sgna_u) / div
        rd = sum(units_by_code.get(code, 0.0) for code in rd_u) / div

        is_opex = section == "Operating Expenses"
        if is_opex and mapping == rd_override:
            rd = mfg + sgna + rd
            mfg = 0.0
            sgna = 0.0
        if is_opex and mapping.strip() in {m.strip() for m in fu.get("all_sgna_mappings", [])}:
            # client rule (their Current month PL, GL 6100100 and 6101120: F = SUM(L:Z), G = 0, H = 0): the whole grouping is SGNA
            sgna = mfg + sgna + rd
            mfg = 0.0
            rd = 0.0
        if not is_opex:
            mfg = sgna = rd = 0.0

        units = {code: round(units_by_code.get(code, 0.0) / div, 6) for code in unit_codes}
        total = round(sum(units.values()), 6)

        facts.append(Fact(
            gl=c.line.gl, company_code=company_code, short_text=c.line.short_text or "",
            section=section, op_main=op_main, op_mapping=mapping, sign=sign,
            sgna=round(sgna, 6), manufacturing=round(mfg, 6), rd=round(rd, 6), tbl=round(tbl, 6),
            split_sum=round(mfg + sgna + rd, 6), units=units, total=total, diff=round(tbl - total, 6),
        ))

    dropped = sum(f.tbl - f.split_sum for f in facts if f.section == "Operating Expenses")
    diag = {
        "pl_fact_count": len(facts),
        "function_split_dropped_lakh": round(dropped, 6),
        "sections": sorted({f.section for f in facts}),
        "unit_codes": list(unit_codes),
        "per_row_diff_max_lakh": round(max((abs(f.diff) for f in facts), default=0.0), 6),
    }
    return facts, diag


CMPL_FIXED_HEADER = ["CoCd", "GL", "Short Text", "Main grouping", "Grouping",
                     "SGNA", "Manufacturing", "R & D", "TBL", "diff", "TOTAL"]


def current_month_pl_header(unit_codes: list[str]) -> list[str]:
    return list(CMPL_FIXED_HEADER) + [str(c) for c in unit_codes]


def build_current_month_pl(facts: list[Fact], unit_codes: list[str]) -> list[list]:
    rows = []
    for f in sorted(facts, key=lambda x: (x.op_main, x.op_mapping, x.gl)):
        base = [
            f.company_code, f.gl, f.short_text, f.op_main, f.op_mapping,
            round(f.sgna, 2), round(f.manufacturing, 2), round(f.rd, 2),
            round(f.tbl, 2), round(f.diff, 2), round(f.total, 2),
        ]
        rows.append(base + [round(f.units.get(c, 0.0), 2) for c in unit_codes])
    return rows


# ============================================================================================
# 4. BUDGET -- WF-4's own copy of the budget ingestion rule (mirrors
#    mis_wf3_mapping.normalize_budget exactly; duplicated, not imported, per the directive's
#    "do not wire WF-4 to WF-3" instruction).
# ============================================================================================

BUDGET_FIRST_PERIOD_COL = 3     # C
BUDGET_QUARTER_FY_COLS = {6, 10, 14, 18, 19}
PERIOD_HEADERS = (
    "Apr'26", "May'26", "Jun'26", "Q1", "Jul'26", "Aug'26", "Sep'26", "Q2",
    "Oct'26", "Nov'26", "Dec'26", "Q3", "Jan'27", "Feb'27", "Mar'27", "Q4", "FY2026-27",
)
DEFAULT_SUBTOTAL_LABELS: frozenset[str] = frozenset({
    "Total Direct Sale", "Total IC Sale", "Other operational income", "Material Consumption",
    "Sub-Total",
})
# WF-4's YTD scope: the 4 "MONTH" period headers covering 2026-04 .. 2026-07 (the POC period).
YTD_PERIOD_HEADERS = ("Apr'26", "May'26", "Jun'26", "Jul'26")


@dataclass
class BudgetSourceRow:
    row_no: int
    label: str
    period_values: list[Any]


@dataclass
class BudgetCell:
    row_no: int
    source_row: int           # == row_no; named to match the crosswalk's "Budget row" terminology
    period: str
    label: str
    value: float | None
    is_subtotal: bool
    join_eligible: bool


def normalize_budget(rows: list[BudgetSourceRow],
                     subtotal_labels: frozenset[str] = DEFAULT_SUBTOTAL_LABELS) -> list[BudgetCell]:
    cells: list[BudgetCell] = []
    for r in rows:
        label = (r.label or "").strip()
        row_is_sum = label in subtotal_labels
        for idx in range(17):
            colnum = BUDGET_FIRST_PERIOD_COL + idx
            v = r.period_values[idx] if idx < len(r.period_values) else None
            is_sub = row_is_sum or colnum in BUDGET_QUARTER_FY_COLS
            je = (not is_sub) and label != ""
            amount = _num(v)
            cells.append(BudgetCell(
                row_no=r.row_no, source_row=r.row_no, period=PERIOD_HEADERS[idx], label=label,
                value=amount, is_subtotal=is_sub, join_eligible=je,
            ))
    return cells


# ============================================================================================
# 5. PL INR AGGREGATION -- direct port of wf4_logic.aggregate_pl_inr.
# ============================================================================================

def _component_value(facts: list[Fact], comp: dict) -> float:
    sec, mp, fn = comp["section"], comp["mapping"], comp["function"]
    total = 0.0
    for f in facts:
        if f.section != sec:
            continue
        if mp != "*" and f.op_mapping != mp:
            continue
        if fn == "TBL":
            total += f.tbl
        elif fn == "SGNA":
            total += f.sgna
        elif fn == "MANUFACTURING":
            total += f.manufacturing
        elif fn == "RD":
            total += f.rd
    return total


def _hardcode_val(cfg: dict, key: str) -> float:
    return float(cfg["poc_hardcodes"][key]["value"])


def _eval_formula(formula: str, resolved: dict) -> float:
    formula = formula.strip()
    m = re.fullmatch(r"pct\(\s*([a-z_]+)\s*,\s*([a-z_]+)\s*\)", formula)
    if m:
        a = resolved.get(m.group(1), 0.0) or 0.0
        b = resolved.get(m.group(2), 0.0) or 0.0
        return (a / b * 100.0) if b else 0.0
    terms = re.findall(r"([+-]?)\s*([a-z_]+)", formula)
    val = 0.0
    for sign, key in terms:
        s = -1.0 if sign == "-" else 1.0
        val += s * (resolved.get(key, 0.0) or 0.0)
    return val


def _detail_base(lc: dict, facts: list[Fact], cfg: dict) -> float:
    if lc.get("zero"):
        return 0.0
    if lc.get("hardcode") and not lc.get("components"):
        return _hardcode_val(cfg, lc["hardcode"])
    sec_sign = cfg["section_sign"].get(lc.get("section", ""), 1)
    val = sec_sign * sum(_component_value(facts, c) for c in lc.get("components", []))
    for adj in lc.get("adjustments", []):
        if "hardcode" in adj:
            v = _hardcode_val(cfg, adj["hardcode"])
            val += v if adj["op"] == "add" else -v
    return val


def aggregate_pl_inr(facts: list[Fact], budget_cells: list[BudgetCell], cfg: dict):
    lines_cfg = cfg["pl_inr"]["lines"]
    ytd_periods = set(YTD_PERIOD_HEADERS)
    xwalk = {e["pl_inr_key"]: e for e in cfg["budget_crosswalk"]["entries"]}

    # NOTE: deliberately NOT filtered by b.join_eligible. join_eligible (WF-3's own duplicate-key
    # detection scope) is irrelevant here -- the crosswalk explicitly targets some SUBTOTAL rows by
    # row number (row 25 "Total IC Sale" -> intercompany_sales_usd), and a subtotal row's MONTH
    # cells have join_eligible=False even though they are exactly what the crosswalk needs. The
    # only filter that matters here is "is this cell a MONTH-period cell in the YTD window" --
    # which period in ytd_periods already expresses (QUARTER/FY headers are never in that set).
    budget_by_row: dict[int, float] = {}
    for b in budget_cells:
        if b.period not in ytd_periods or b.value is None:
            continue
        budget_by_row[b.source_row] = budget_by_row.get(b.source_row, 0.0) + b.value

    resolved_actual: dict[str, float] = {}
    for lc in lines_cfg:
        if lc["row_type"] == "DETAIL":
            resolved_actual[lc["key"]] = _detail_base(lc, facts, cfg)
    for lc in lines_cfg:
        if lc["row_type"] != "DETAIL":
            continue
        for adj in lc.get("adjustments", []):
            if "line" in adj:
                v = resolved_actual.get(adj["line"], 0.0)
                resolved_actual[lc["key"]] += v if adj["op"] == "add" else -v

    consumed_rows: dict[int, int] = {}
    resolved_budget: dict[str, float | None] = {}
    out = []
    for lc in lines_cfg:
        key, rt = lc["key"], lc["row_type"]
        note = lc.get("note", "")
        actual = budget = None
        bstatus = "OK"

        if rt in ("SECTION_HEADER", "SPACER"):
            out.append({"key": key, "label": lc["label"], "row_type": rt, "section": lc.get("section", ""),
                        "actual": None, "budget": None, "variance": None, "variance_pct": None,
                        "budget_status": "", "note": note})
            continue

        if rt == "DETAIL":
            actual = resolved_actual[key]
            xe = xwalk.get(key)
            if xe:
                acc = 0.0
                for br in xe["budget_rows"]:
                    acc += budget_by_row.get(br, 0.0)
                    consumed_rows[br] = consumed_rows.get(br, 0) + 1
                if xe["status"] == "AMBIGUOUS_PENDING_CLIENT":
                    budget, bstatus = None, "N/A_AMBIGUOUS"
                else:
                    budget, bstatus = acc, "OK"
            else:
                budget, bstatus = 0.0, "CLIENT_BUDGET_ZERO"

        elif rt == "SUBTOTAL":
            actual = sum(resolved_actual.get(k, 0.0) for k in lc["sum_keys"])
            bs = [resolved_budget.get(k) for k in lc["sum_keys"]]
            budget = sum((x or 0.0) for x in bs)
            bstatus = "OK" if all(x is not None for x in bs) else "OK_SOME_NA_MEMBERS"

        elif rt == "KPI":
            actual = _eval_formula(lc["formula"], resolved_actual)
            rb = {k: (resolved_budget.get(k) if resolved_budget.get(k) is not None else 0.0)
                  for k in resolved_budget}
            budget = _eval_formula(lc["formula"], rb)
            bstatus = "OK"

        resolved_actual[key] = actual if actual is not None else 0.0
        resolved_budget[key] = budget
        variance = (actual - budget) if (actual is not None and budget is not None) else None
        vpct = None
        if variance is not None and budget not in (None, 0.0):
            vpct = variance / abs(budget) * 100.0
        elif variance is not None and budget == 0.0:
            vpct = 0.0

        def _z(v):
            if v is None:
                return None
            v = round(v, 4)
            return 0.0 if v == 0 else v

        out.append({
            "key": key, "label": lc["label"], "row_type": rt, "section": lc.get("section", ""),
            "actual": _z(actual), "budget": _z(budget), "variance": _z(variance), "variance_pct": _z(vpct),
            "budget_status": bstatus, "note": note,
        })

    diag = {
        "line_count": len(out),
        "detail_line_count": sum(1 for x in out if x["row_type"] == "DETAIL"),
        "subtotal_line_count": sum(1 for x in out if x["row_type"] == "SUBTOTAL"),
        "kpi_line_count": sum(1 for x in out if x["row_type"] == "KPI"),
        "ambiguous_budget_lines": [x["key"] for x in out if x["budget_status"] == "N/A_AMBIGUOUS"],
        "budget_rows_consumed": sorted(consumed_rows),
        "duplicate_budget_consumption": {k: v for k, v in consumed_rows.items() if v > 1},
        "resolved_actual": {k: (round(v, 4) + 0.0) for k, v in resolved_actual.items()},
        "resolved_budget": {k: (None if v is None else round(v, 4) + 0.0) for k, v in resolved_budget.items()},
    }
    return out, diag


# ============================================================================================
# 6. MAPPING PIVOT -- structural spec + reconciliation (direct port).
# ============================================================================================

def build_mapping_pivot(facts: list[Fact], unit_codes: list[str]):
    gt = {
        "grand_total_sgna": round(sum(f.sgna for f in facts), 4),
        "grand_total_manufacturing": round(sum(f.manufacturing for f in facts), 4),
        "grand_total_rd": round(sum(f.rd for f in facts), 4),
        "grand_total_tbl": round(sum(f.tbl for f in facts), 4),
        "grand_total_total": round(sum(f.total for f in facts), 4),
        "grand_total_diff": round(sum(f.diff for f in facts), 4),
        "by_unit": {c: round(sum(f.units.get(c, 0.0) for f in facts), 4) for c in unit_codes},
        "source_row_count": len(facts),
    }
    return gt


def mapping_pivot_reconciliation(pivot_diag: dict, facts: list[Fact], cfg: dict,
                                 raw_tb_unit_totals: dict | None = None):
    tol = CENTRAL_TOLERANCE_LAKH
    pop = round(sum(f.tbl for f in facts), 6)
    checks = []

    def add(name, a, b):
        d = a - b
        ok = abs(d) <= tol
        checks.append({"check": name, "lhs": round(a, 4), "rhs": round(b, 4), "diff": round(d, 4), "ok": ok})

    add("Sum of TBL grand total == included PL population", pivot_diag["grand_total_tbl"], pop)
    add("Sum of TOTAL grand total == sum of the per-unit grand totals",
        pivot_diag["grand_total_total"], sum(pivot_diag["by_unit"].values()))
    add("Sum of diff grand total ~= 0 (TBL == TOTAL per row)", pivot_diag["grand_total_diff"], 0.0)
    if raw_tb_unit_totals is not None:
        for c, v in pivot_diag["by_unit"].items():
            add(f"Sum of {c} grand total == RAW TB unit column total",
                v, round(raw_tb_unit_totals.get(c, 0.0), 6))

    failed = [c for c in checks if not c["ok"]]
    return {
        "mapping_pivot_grand_total_tbl_lakh": round(pivot_diag["grand_total_tbl"], 4),
        "included_pl_population_lakh": round(pop, 4),
        "grand_total_total_lakh": round(pivot_diag["grand_total_total"], 4),
        "grand_total_diff_lakh": round(pivot_diag["grand_total_diff"], 4),
        "per_unit_grand_totals_lakh": pivot_diag["by_unit"],
        "checks": checks,
        "failed_checks": failed,
        "diff": round(pivot_diag["grand_total_tbl"] - pop, 4),
        "reconciled": len(failed) == 0,
    }


# ============================================================================================
# 7. BUDGET RECONCILIATION -- direct port.
# ============================================================================================

def budget_reconciliation(budget_cells: list[BudgetCell], cfg: dict, consumed_rows: list[int]):
    ytd_periods = set(YTD_PERIOD_HEADERS)
    nc = cfg["budget_crosswalk"]["not_consumed"]
    excl_from_detail = set(nc["subtotal_rows"]) | set(nc["kpi_rows"]) | set(nc["section_header_rows"])

    # Same note as aggregate_pl_inr's budget_by_row: NOT filtered by join_eligible, only by
    # period-is-a-YTD-month-header -- row 25's own month cells must be included here so the
    # level1/level2 identity (detail rows 17-22 raw == row 25's SUM) actually cancels to zero.
    per_row: dict[int, float] = {}
    for b in budget_cells:
        if b.period not in ytd_periods or b.value is None:
            continue
        per_row[b.source_row] = per_row.get(b.source_row, 0.0) + b.value

    detail_rows = {r: v for r, v in per_row.items() if r not in excl_from_detail}
    level1 = sum(detail_rows.values())

    consumed_set = set(consumed_rows)
    level2 = sum(per_row.get(r, 0.0) for r in consumed_set)

    unconsumed_rows = set(nc["n_c_dead"]) | set(nc["n_c_zero"]) | set(nc["n_c_nohome"])
    level3_detail = [
        {"source_row": r,
         "reason": ("n/c-dead" if r in set(nc["n_c_dead"])
                    else "n/c-zero" if r in set(nc["n_c_zero"]) else "n/c-nohome"),
         "amount_lakh": round(per_row.get(r, 0.0), 4)}
        for r in sorted(unconsumed_rows)
    ]
    level3 = sum(x["amount_lakh"] for x in level3_detail)

    residual = level1 - level2 - level3
    tol = CENTRAL_TOLERANCE_LAKH
    return {
        "level1_budget_source_total_lakh": round(level1, 4),
        "level2_consumed_mapped_lakh": round(level2, 4),
        "level3_intentionally_unconsumed_lakh": round(level3, 4),
        "level3_detail": level3_detail,
        "level4_residual_lakh": round(residual, 4),
        "residual_within_tolerance": abs(residual) <= tol,
        "consumed_rows": sorted(consumed_set),
        "detail_row_count": len(detail_rows),
        "unconsumed_row_count": len(unconsumed_rows),
        "no_silent_budget_loss": abs(residual) <= tol,
    }


# ============================================================================================
# 8. PL RECONCILIATION -- direct port (independently-derived population instead of a WF-3 tab).
# ============================================================================================

def pl_reconciliation(classified: list[ClassifiedPlLine], facts: list[Fact], pl_inr_diag: dict, cfg: dict):
    div = cfg["lakh_divisor"]
    sign_by_section = cfg["section_sign"]

    source_by_section: dict[str, float] = {}
    for c in classified:
        if not c.mapped:
            continue
        sec = section_of(c.op_main, cfg)
        source_by_section[sec] = source_by_section.get(sec, 0.0) + float(c.line.company_total) / div

    cmpl_by_section: dict[str, float] = {}
    for f in facts:
        cmpl_by_section[f.section] = cmpl_by_section.get(f.section, 0.0) + f.tbl

    ra = pl_inr_diag["resolved_actual"]
    hc = cfg["poc_hardcodes"]
    sg = sign_by_section

    opex_folded = 0.0
    for line in cfg["pl_inr"]["lines"]:
        if line.get("section") != "Operating Expenses" or line.get("row_type") != "DETAIL":
            continue
        for comp in line.get("components", []):
            opex_folded += _component_value(facts, comp)
    opex_split = sum(f.split_sum for f in facts if f.section == "Operating Expenses")
    opex_function_not_folded = opex_split - opex_folded
    opex_tbl = cmpl_by_section.get("Operating Expenses", 0.0)
    ay27 = hc["adj_ay27_residual_lakh"]["value"]

    items = {
        "operating_expenses_ay27_reclassed_to_extraordinary": -ay27,
        "operating_expenses_function_amount_not_folded_by_any_pl_inr_line": round(-opex_function_not_folded, 4),
        "operating_expenses_function_split_dropped_dormant_units": round(opex_tbl - opex_split, 4),
        "depreciation_ay_adjustments": -(hc["adj_ay13_lakh"]["value"] + hc["adj_ay33_lakh"]["value"]),
        "other_income_gl_adj": -hc["other_income_gl_adj_lakh"]["value"],
        "extraordinary_expenses_ay27_residual": ay27,
        "other_operational_income_ay13_and_ay22_reclassed": -(hc["adj_ay13_lakh"]["value"] + hc["adj_ay22_lakh"]["value"]),
        "other_non_op_income_ay22_addback": hc["adj_ay22_lakh"]["value"],
        "extraordinary_expenses_ay33_component": hc["adj_ay33_lakh"]["value"],
    }

    checks = []

    def add(name, a, b, extra=None):
        d = a - b
        ok = abs(d) <= CENTRAL_TOLERANCE_LAKH
        rec = {"check": name, "lhs": round(a, 4), "rhs": round(b, 4), "diff": round(d, 4), "ok": ok}
        if extra:
            rec.update(extra)
        checks.append(rec)
        return ok

    for sec in sorted(set(source_by_section) | set(cmpl_by_section)):
        add(f"source population == Current Month PL [{sec}]",
            source_by_section.get(sec, 0.0), cmpl_by_section.get(sec, 0.0))

    add("PL INR total_sales == section_sign x Current Month PL Revenue (raw)",
        ra.get("total_sales", 0.0),
        sg.get("Revenue", -1) * cmpl_by_section.get("Revenue", 0.0)
        - hc["adj_ay13_lakh"]["value"] - hc["adj_ay22_lakh"]["value"])

    add("PL INR COGS == Current Month PL COGS",
        ra.get("cogs_subtotal", 0.0), sg.get("COGS", 1) * cmpl_by_section.get("COGS", 0.0))

    opex_plinr = ra.get("mfg_subtotal", 0.0) + ra.get("sga_subtotal", 0.0)
    add("PL INR Operating Expenses == folded OpEx component base - AY27", opex_plinr, opex_folded - ay27)
    add("Operating Expenses function-split-dropped (dormant units) is documented",
        opex_tbl - opex_split, items["operating_expenses_function_split_dropped_dormant_units"])

    add("PL INR Dep+Amort == Current Month PL Dep&Amort - AY13 - AY33",
        ra.get("depreciation", 0.0) + ra.get("amortisation", 0.0),
        sg.get("Depreciation & Amortisation", 1) * cmpl_by_section.get("Depreciation & Amortisation", 0.0)
        - hc["adj_ay13_lakh"]["value"] - hc["adj_ay33_lakh"]["value"])

    add("PL INR Finance == Current Month PL Finance",
        ra.get("fin_subtotal", 0.0), sg.get("Finance", 1) * cmpl_by_section.get("Finance", 0.0))

    add("PL INR Tax == Current Month PL Tax",
        ra.get("tax", 0.0), sg.get("Tax", 1) * cmpl_by_section.get("Tax", 0.0))

    add("PL INR other_non_op_income == section_sign x Current Month PL Other Income - other_income_gl_adj + AY22",
        ra.get("other_non_op_income", 0.0),
        sg.get("Other Income", -1) * cmpl_by_section.get("Other Income", 0.0)
        - hc["other_income_gl_adj_lakh"]["value"] + hc["adj_ay22_lakh"]["value"])

    unexplained = [c for c in checks if not c["ok"]]
    return {
        "source_population_by_section_lakh": {k: round(v, 4) for k, v in source_by_section.items()},
        "current_month_pl_by_section_lakh": {k: round(v, 4) for k, v in cmpl_by_section.items()},
        "documented_reconciling_items_lakh": {k: (None if v is None else round(v, 4)) for k, v in items.items()},
        "checks": checks,
        "unexplained_differences": unexplained,
        "all_reconciled": len(unexplained) == 0,
    }


# ============================================================================================
# 9. STATUS LADDER -- direct port.
# ============================================================================================

def evaluate_wf4_status(*, unmapped_pl_gls: list[int], facts_diag: dict, pl_inr_diag: dict,
                        budget_recon: dict, pl_recon: dict, pivot_recon: dict) -> tuple[str, list, list]:
    blocking = []
    warnings = []

    if unmapped_pl_gls:
        blocking.append(f"UNMAPPED PL GL(s): {sorted(set(unmapped_pl_gls))}")
    if pl_inr_diag["duplicate_budget_consumption"]:
        blocking.append(f"duplicate Budget row consumption: {pl_inr_diag['duplicate_budget_consumption']}")
    if not budget_recon["residual_within_tolerance"]:
        blocking.append(f"Budget Level-4 residual not zero: {budget_recon['level4_residual_lakh']} lakh")
    if not pl_recon["all_reconciled"]:
        blocking.append(f"unexplained PL reconciliation difference(s): {[c['check'] for c in pl_recon['unexplained_differences']]}")
    if not pivot_recon["reconciled"]:
        blocking.append(f"Mapping Pivot does not reconcile to the included PL population (diff {pivot_recon['diff']} lakh)")

    if pl_inr_diag["ambiguous_budget_lines"]:
        warnings.append(f"{len(pl_inr_diag['ambiguous_budget_lines'])} ambiguous Budget line(s) rendered N/A pending client confirmation: {pl_inr_diag['ambiguous_budget_lines']}")
    if facts_diag["function_split_dropped_lakh"]:
        warnings.append(f"function split dropped {facts_diag['function_split_dropped_lakh']} lakh on dormant units (OQ-P2-02; GOOGLE_CONFIG variant, not CLIENT_WORKBOOK)")
    warnings.append("POC hard-coded values in use (manpower reclass, Sales Promotion IC, Inter-company Sales USD, "
                    "AY13/AY27/AY33, Meiji Sales) - disclosed in WF-4 Config + WF-4 Review")

    if blocking:
        return "FAIL", blocking, warnings
    if warnings:
        return "PASS_WITH_WARNINGS", blocking, warnings
    return "PASS", blocking, warnings
