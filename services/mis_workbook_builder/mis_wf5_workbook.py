"""WF-5 (Plant-Level MIS Engine) output workbook builder -- EVERY numeric cell on the three
client-facing tabs is a LIVE FORMULA, never a pasted number with no audit trail. Same hard client
requirement WF-4 already meets (CLAUDE.md Sec.5.4): "whatever tabs we create inside workbook,
everything should be formula tracing, client doesn't want a number, they want to trace it with
calculation, formula's."

Mechanism (the SAME two already proven by mis_wf4_workbook.py -- never Excel COM):
  1. xlsxwriter `write_formula(row, col, formula, format, cached_value)` for the embedded
     "Current Month PL" source tab (values only -- it IS the source, read-only, nothing to trace
     further back to) and the "Plant-wise Operating Statement" / "Plant-wise P&L" tabs (every
     amount cell a SUMIFS / cell-reference / IF-percentage formula).
  2. Direct OOXML pivot-cache/pivot-table authoring for "Plant-wise Income & Expense Pivot" -- a
     genuine, refreshable native Excel PivotTable (Main grouping > Grouping > GL rows; one "Sum of
     <profit-centre>" value field per unit), sourcing from the embedded "Current Month PL" tab.
     Generalizes mis_wf4_workbook.inject_mapping_pivot's proven 2-level (Main grouping > Grouping)
     technique to 3 levels by also indexing GL into the pivot cache's shared items -- WF-5's own
     copy, per this project's established convention (mis_wf2_tbcm.py / mis_wf3_mapping.py /
     mis_wf4_reporting.py each already keep their own copy of shared logic rather than reach into
     another phase's module) so WF-1..WF-4 code is never touched by this phase (CLAUDE.md Sec.8).

Embedded source tab: "Current Month PL" is written INTO the WF-5 output workbook (values only,
copied read-only from the latest validated WF-4 output's own "Current Month PL" tab) so every
WF-5 formula has something real, in-workbook, to point at -- mirroring WF-4's own "embed the
source" pattern for RAW TB / Budget 26-27 (CLAUDE.md Sec.5.4). WF-5 NEVER writes back to, or
otherwise modifies, the WF-4 output file itself (CLAUDE.md Sec.8 / reconciliation check R5).

WF-5 Config / WF-5 Review are CONTROL tabs (not client-facing): disclosure data, written as plain
values (the same "RAW" convention Google's own WF-5 used for its control tabs, test_wf5.py
`test_client_writes_are_user_entered_control_writes_are_raw`), never formulas -- there is nothing
in-workbook for a config/audit disclosure row to formula-trace to.

Found live during this phase's own formula audit (see docs/migration/phase-7-wf5-offline.md):
every SUMIFS range built against the embedded "Current Month PL" sheet is SHEET-QUALIFIED from
the start (`_range()` below) -- the exact WF-4 defect class (phase-6 round three, an unqualified
range silently searching the CURRENT sheet instead) is guarded against by construction and by a
dedicated test (test_mis_wf5_workbook.py::test_every_formula_range_is_sheet_qualified) rather than
discovered later.
"""
from __future__ import annotations

import datetime
import io
import re
import zipfile
from xml.sax.saxutils import quoteattr

import openpyxl
import xlsxwriter

PHASE = "mis_wf5_reporting"


def describe() -> dict:
    return {
        "phase": PHASE,
        "contract_version": "1",
        "routes": ["POST /v1/phases/mis_wf5_reporting/parse  body = the upstream WF-4 output "
                  ".xlsx bytes -> JSON {sha256, cells:[{r,c,v}]} (its 'Current Month PL' tab, "
                  "read-only; keeps xlsx parsing out of n8n Code nodes, same architecture "
                  "doctrine as every other phase)",
                  "POST /v1/phases/mis_wf5_reporting/build  body = JSON payload (cmpl_rows, "
                  "unit_order, plant_cols, os_rows, pl_rows, review_rows, config_disclosure) -> "
                  ".xlsx bytes (+ X-Workbook-Sha256)"],
        "notes": "Every numeric cell on the three client-facing tabs (Plant-wise Operating "
                "Statement, Plant-wise P&L, and the Plant-wise Income & Expense Pivot itself) is "
                "a live formula or a genuine native Excel PivotTable field -- never a bare, "
                "untraceable number. WF-5 Config / WF-5 Review are control tabs, written as plain "
                "disclosure values. Stateless: SQL Server computes every value via "
                "mis_wf5_reporting.py / the SQL procedures; this phase only renders them as "
                "formulas against an embedded, read-only copy of the upstream WF-4 'Current Month "
                "PL' tab. Never modifies any WF-1..WF-4 output file.",
    }


class ParseError(ValueError):
    pass


def parse_current_month_pl_cells(xlsx_bytes: bytes, sheet: str = "Current month PL") -> list[dict]:
    """Read the upstream WF-4 output workbook's own 'Current month PL' tab (READ ONLY -- this
    function never writes anything back) and return it as a flat {r, c, v} cell list, the exact
    shape mis.usp_wf5_stage_cmpl_cells (via OPENJSON) expects. Keeps xlsx parsing inside the
    builder service, never inside an n8n Code node -- the same architecture doctrine every other
    phase in this project already follows (n8n orchestrates, the builder handles file I/O, SQL
    computes).

    Default `sheet` name fixed 2026-11-02 (WF-6A forensics Sec.3.2): must track WF-4's own
    corrected `CMPL_SHEET` constant -- WF-5 reads whatever WF-4 actually calls its tab."""
    try:
        wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes), data_only=True)
    except Exception as e:
        raise ParseError(f"could not open the upstream workbook: {e}") from e
    if sheet not in wb.sheetnames:
        raise ParseError(f"the upstream workbook has no '{sheet}' tab (found: {wb.sheetnames})")
    ws = wb[sheet]
    cells = []
    for ri, row in enumerate(ws.iter_rows(), start=1):
        for ci, cell in enumerate(row, start=1):
            v = cell.value
            if v is None or str(v).strip() == "":
                continue
            cells.append({"r": ri, "c": ci, "v": str(v)[:400]})
    if not cells:
        raise ParseError(f"'{sheet}' tab parsed to zero non-empty cells")
    return cells


# Fixed 2026-11-02 (WF-6A final-workbook forensics, docs/migration/final-workbook-forensics.md
# Sec.3.2/3.5): CMPL_SHEET carried the same casing defect as WF-4's own tab (must match it exactly
# -- this IS a read-only copy of that exact tab); PL_SHEET/OS_SHEET carried a hyphen-vs-space
# defect against the approved 11-tab deliverable's own exact names. OS_SHEET is additionally
# RENAMED (not just corrected) per the owner's WF-6A Decision 3: the original source workbook's
# `Plant wise` tab and this module's own `Plant-wise Operating Statement` are approved as the SAME
# required tab, content reused as-is, title changed. Pure string fixes: no formula, cached number,
# or calculation on any of the three tabs changes.
CMPL_SHEET = "Current month PL"
# 31 chars exactly -- Excel's hard worksheet-name limit (OOXML/ECMA-376). This is ALSO the exact
# name carried in the approved 8-tab customer deliverable contract (CLAUDE.md Sec.3), not an
# invented shortening of Google's longer ('Plant-wise Income & Expense Pivot', 33 chars) internal
# label, which this build never uses as an actual Excel sheet name.
PIVOT_SHEET = "Plant wise income and exp pivot"
OS_SHEET = "Plant wise"
PL_SHEET = "Plant wise P&L"
CONFIG_SHEET = "WF-5 Config"
REVIEW_SHEET = "WF-5 Review"

CMPL_HEADER = ["CoCd", "GL", "Short Text", "Main grouping", "Grouping",
              "SGNA", "Manufacturing", "R & D", "TBL", "diff", "TOTAL"]
CMPL_HEADER_ROW = 2            # matches the WF-4 output's own layout (1-indexed)
CMPL_FIRST_DATA_ROW = 3
CMPL_MAIN_COL, CMPL_GROUPING_COL, CMPL_UNIT_FIRST_COL_IDX = "D", "E", 11   # 0-indexed unit start

OS_TITLE_ROW, OS_HEADER_ROW, OS_FIRST_DATA_ROW = 1, 2, 3   # 0-indexed row numbers for xlsxwriter


def _col_letter(idx0: int) -> str:
    n = idx0 + 1
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _idx_to_col_letter(idx0: int) -> str:
    return _col_letter(idx0)


# ============================================================================================
# 1. Embedded source tab (values only -- read-only copy of the upstream WF-4 "Current Month PL")
# ============================================================================================

def _write_current_month_pl(wb, fmt, cmpl_rows: list[dict], unit_order: list[str]):
    """cmpl_rows: [{row_no, cocd, gl, short_text, main_grouping, grouping, sgna, manufacturing,
    rd, tbl, diff, total, units:{code: amount}}] -- the VERBATIM upstream WF-4 Current Month PL
    data, written here as plain values (it is a READ-ONLY embedded copy, never a WF-5 formula
    target, never a WF-5 write-back target -- CLAUDE.md Sec.8 / reconciliation R5)."""
    ws = wb.add_worksheet(CMPL_SHEET)
    ws.write_row(CMPL_HEADER_ROW - 1, 0, CMPL_HEADER + list(unit_order), fmt["hdr"])
    for r in cmpl_rows:
        row0 = r["row_no"] - 1
        ws.write_number(row0, 0, int(r["cocd"]))
        ws.write_number(row0, 1, int(r["gl"]))
        ws.write_string(row0, 2, r.get("short_text") or "")
        ws.write_string(row0, 3, r["main_grouping"])
        ws.write_string(row0, 4, r["grouping"])
        for ci, key in ((5, "sgna"), (6, "manufacturing"), (7, "rd"), (8, "tbl"), (9, "diff"), (10, "total")):
            ws.write_number(row0, ci, float(r.get(key) or 0.0), fmt["money"])
        for ui, code in enumerate(unit_order):
            ws.write_number(row0, CMPL_UNIT_FIRST_COL_IDX + ui, float((r.get("units") or {}).get(code, 0.0)), fmt["money"])
    ws.freeze_panes(CMPL_HEADER_ROW, 2)
    ws.set_column(0, 0, 8), ws.set_column(1, 1, 10), ws.set_column(2, 2, 24)
    ws.set_column(3, 4, 22), ws.set_column(5, 10, 13)
    return ws


def _range(col: str) -> str:
    """A full-column range on the embedded Current Month PL sheet, ALWAYS sheet-qualified --
    WF-4's own hard lesson (phase-6, round three: an unqualified range silently searches the
    CURRENT sheet instead, evaluating to 0 on real recalculation while the independently-set
    cached value still looks correct to every check that never recalculates)."""
    return f"'{CMPL_SHEET}'!${col}${CMPL_FIRST_DATA_ROW}:${col}$1048576"


# ============================================================================================
# 2. Plant-wise Operating Statement -- every DETAIL/SUBTOTAL/ROLLUP/PCT amount cell is a formula
# ============================================================================================

def _line_terms(line_spec: dict, cfg_line_main: str | None = None) -> list[tuple[str, list[str] | None]]:
    """(main_grouping, groupings-or-None) pairs for a computation line, including any
    cross_section_groupings. groupings=None (or containing '*') means "match main only, no
    Grouping filter" (used by `other_income`'s Non Operational Income cross-section fold)."""
    main = cfg_line_main if cfg_line_main is not None else line_spec["main_grouping"]
    terms = [(main, line_spec["groupings"])]
    for cs in line_spec.get("cross_section_groupings", []):
        g = None if cs["groupings"] == ["*"] else cs["groupings"]
        terms.append((cs["main_grouping"], g))
    return terms


def _sumifs_sum_formula(terms: list[tuple[str, list[str] | None]], col: str) -> str:
    """Build '=SUMIFS(unitcol,D,"Main1",E,"G1")+SUMIFS(unitcol,D,"Main1",E,"G2")+SUMIFS(unitcol,D,"Main2")+...'
    -- one SUMIFS per (main, single grouping) pair since Excel SUMIFS has no native IN-list match;
    a None/'*' grouping list means no Grouping criterion at all (whole-main fold)."""
    rng = _range(col)
    main_rng = _range(CMPL_MAIN_COL)
    grp_rng = _range(CMPL_GROUPING_COL)
    parts = []
    for main, groupings in terms:
        if not groupings:
            parts.append(f'SUMIFS({rng},{main_rng},"{main}")')
        else:
            for g in groupings:
                parts.append(f'SUMIFS({rng},{main_rng},"{main}",{grp_rng},"{g}")')
    return "+".join(parts) if parts else "0"


def _iter_detail_line_specs(cfg: dict):
    """Yield (key, terms, sign) for every COMPUTATION line key the Operating Statement can place a
    DETAIL formula for: income lines (+ their cross-sections), the 7 client mfg lines, the
    mfg_support line (folded for R3 completeness, never client-facing), and depreciation."""
    il = cfg["income_lines"]
    for ln in il["lines"]:
        yield ln["key"], _line_terms(ln), il["sign"]
    me = cfg["mfg_expense_lines"]
    for ln in me["lines"]:
        yield ln["key"], _line_terms(ln, me["main_grouping"]), me["sign"]
    sl = me.get("support_line")
    if sl:
        yield sl["key"], _line_terms(sl, me["main_grouping"]), me["sign"]
    dl = cfg["depreciation_line"]
    yield dl["key"], _line_terms(dl, dl["main_grouping"]), dl["sign"]


def _agg_line(cfg: dict, key: str) -> dict:
    for ln in cfg["rollup_lines"]["lines"]:
        if ln["key"] == key:
            return ln
    mc = cfg["cogs_lines"].get("material_consumption", {})
    if mc.get("key") == key:
        return mc
    return {}


def _pct_of(cfg: dict, key: str) -> tuple[str, str]:
    for ln in cfg["kpi_lines"]["lines"]:
        if ln["key"] == key:
            return ln.get("num", ""), ln.get("den", "")
    return "", ""


def _subtotal_members(cfg: dict, key: str) -> list[str]:
    return list(_agg_line(cfg, key).get("members", []))


def _unit_sum_formula_for_column(terms, plant_col: dict, unit_order: list[str], sign_prefix: str) -> str:
    """Every plant column sums over EVERY profit centre it owns -- CO (4 profit centres) and
    OTHER (5) aggregate, the rest are single-profit-centre columns."""
    parts = []
    for pc in plant_col["profit_centres"]:
        col = _idx_to_col_letter(CMPL_UNIT_FIRST_COL_IDX + unit_order.index(pc))
        parts.append(_sumifs_sum_formula(terms, col))
    inner = "+".join(f"({p})" for p in parts) if parts else "0"
    return f"={sign_prefix}({inner})"


# ============================================================================================
# 3. Plant-wise P&L -- a pure, row-aligned re-presentation of the Operating Statement
# ============================================================================================

# Plant P&L rows that restate a COGS-dependent Operating Statement row (only used when cogs_refs is supplied).
_PL_NA_TO_OS = {"cogs_rmpm": "cogs_rmpm", "cogs_other": "cogs_other", "material_consumption": "material_consumption",
                "summary_gross_margin": "gross_margin", "summary_gross_margin_pct": "gross_margin_pct"}


def _write_plant_pl(wb, fmt, cfg: dict, plant_cols: list[dict], os_row_of: dict, pl_rows: list[dict],
                    cogs_refs: dict | None = None):
    """`pl_rows` is the mis_wf5_reporting.build_plant_pl() output -- stamped as each cross-sheet
    re-pointing formula's cached value, same discipline as `_write_operating_statement`."""
    ws = wb.add_worksheet(PL_SHEET)
    labels = [c["label"] for c in plant_cols]
    n_data = len(labels)
    total_col = _idx_to_col_letter(n_data + 1)
    pl_by_key = {r["key"]: r for r in pl_rows}

    ws.write(OS_TITLE_ROW - 1, 0,
            "Plant-wise P&L (client presentation: SUMMARY block, SALES incl. Hedging, COGS "
            "labelled RM PM / Other COGS, Gross Profit). Every deterministic cell re-points into "
            "'Plant-wise Operating Statement'; N/A rows are disclosed (see WF-5 Review).")
    ws.write_row(OS_HEADER_ROW - 1, 0, ["Particulars"] + labels + ["Total"], fmt["hdr"])

    i = 0
    for spec in cfg["plant_pl"]["rows"]:
        r0 = OS_FIRST_DATA_ROW - 1 + i
        kind = spec["kind"]
        if kind == "header":
            ws.write(r0, 0, spec["label"])
            i += 1
            continue
        key = spec["key"]
        ws.write(r0, 0, spec["label"])
        oracle_row = pl_by_key.get(key) or {}
        oracle_values = oracle_row.get("values") or {}
        oracle_total = oracle_row.get("total")
        if kind == "na" and cogs_refs is not None and key in _PL_NA_TO_OS and os_row_of.get(_PL_NA_TO_OS[key]) is not None:
            # 2026-11-18: COGS-dependent rows read the Operating Statement's live (input-driven) rows: "N/A" until Finance
            # enters the per-plant COGS inputs on 'Manual Entries', then the numbers flow through automatically.
            src_row = os_row_of[_PL_NA_TO_OS[key]]
            pct_row = _PL_NA_TO_OS[key] == "gross_margin_pct"
            for ci in range(n_data + 1):
                L = _idx_to_col_letter(1 + ci)
                ws.write_formula(r0, 1 + ci, f"='{OS_SHEET}'!{L}{src_row}", fmt["pct"] if pct_row else fmt["money"], "N/A")
        elif kind == "na" and cogs_refs is not None and key == "summary_consumption" and os_row_of.get("material_consumption") and os_row_of.get("total_income"):
            mc, ti = os_row_of["material_consumption"], os_row_of["total_income"]
            for ci in range(n_data + 1):
                L = _idx_to_col_letter(1 + ci)
                ws.write_formula(r0, 1 + ci, f"=IF(AND(ISNUMBER('{OS_SHEET}'!{L}{mc}),ISNUMBER('{OS_SHEET}'!{L}{ti})),"
                                 f"IF('{OS_SHEET}'!{L}{ti}=0,\"\",'{OS_SHEET}'!{L}{mc}/'{OS_SHEET}'!{L}{ti}),\"N/A\")", fmt["pct"], "N/A")
        elif kind == "na":
            for ci in range(n_data + 1):
                ws.write_string(r0, 1 + ci, "N/A")
        else:
            os_key = key if kind == "ref_os" else spec["os_key"]
            src_row = os_row_of.get(os_key)
            if src_row is None:
                for ci in range(n_data + 1):
                    ws.write_string(r0, 1 + ci, "N/A")
            else:
                for ci in range(n_data):
                    L = _idx_to_col_letter(1 + ci)
                    ws.write_formula(r0, 1 + ci, f"='{OS_SHEET}'!{L}{src_row}", fmt["money"],
                                    round(oracle_values.get(labels[ci]) or 0.0, 6))
                ws.write_formula(r0, 1 + n_data, f"='{OS_SHEET}'!{total_col}{src_row}", fmt["money"],
                                round(oracle_total or 0.0, 6))
        i += 1

    ws.freeze_panes(2, 1)
    ws.set_column(0, 0, 40), ws.set_column(1, n_data + 1, 16)
    return ws


# ============================================================================================
# 4. WF-5 Config / WF-5 Review -- control tabs, plain disclosure values (never formulas)
# ============================================================================================

def _write_config(wb, fmt, config_disclosure: list[list]):
    ws = wb.add_worksheet(CONFIG_SHEET)
    ws.write_row(0, 0, ["Key", "Value"], fmt["hdr"])
    for ri, row in enumerate(config_disclosure):
        for ci, v in enumerate(row):
            if isinstance(v, (int, float)):
                ws.write_number(ri + 1, ci, v)
            else:
                ws.write_string(ri + 1, ci, "" if v is None else str(v))
    ws.set_column(0, 0, 28), ws.set_column(1, 1, 90)
    return ws


def _write_review(wb, fmt, review_header: list[str], review_rows: list[list]):
    ws = wb.add_worksheet(REVIEW_SHEET)
    ws.write_row(0, 0, review_header, fmt["hdr"])
    for ri, row in enumerate(review_rows):
        for ci, v in enumerate(row):
            if isinstance(v, (int, float)):
                ws.write_number(ri + 1, ci, v)
            else:
                ws.write_string(ri + 1, ci, "" if v is None else str(v))
    ws.set_column(0, 0, 10), ws.set_column(1, 1, 18), ws.set_column(2, 2, 28)
    ws.set_column(3, 3, 14), ws.set_column(4, 4, 46), ws.set_column(5, 5, 10)
    ws.set_column(6, 8, 16), ws.set_column(9, 9, 20), ws.set_column(10, 10, 60)
    ws.set_column(11, 12, 40)
    return ws


# ============================================================================================
# 5. Build -- xlsxwriter pass, then inject the genuine native Plant-wise Pivot
# ============================================================================================

class PayloadError(ValueError):
    pass


_REQUIRED_KEYS = ("cmpl_rows", "unit_order", "plant_cols", "cfg", "review_header", "review_rows",
                  "config_disclosure", "os_rows", "pl_rows")


def build(payload: dict) -> bytes:
    if not isinstance(payload, dict):
        raise PayloadError("payload must be a JSON object")
    missing = [k for k in _REQUIRED_KEYS if k not in payload]
    if missing:
        raise PayloadError(f"payload missing required key(s): {missing}")
    base = build_workbook(payload)
    return inject_plant_pivot(base, payload["cmpl_rows"], payload["unit_order"])


def build_workbook(payload: dict) -> bytes:
    cfg = payload["cfg"]
    plant_cols = payload["plant_cols"]
    unit_order = payload["unit_order"]

    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True, "strings_to_numbers": False, "strings_to_formulas": False})
    fmt = {
        "hdr": wb.add_format({"bold": True, "bg_color": "#D9E1F2", "border": 1}),
        "money": wb.add_format({"num_format": "#,##0.0000"}),
        "pct": wb.add_format({"num_format": "0.00%"}),
    }

    _write_current_month_pl(wb, fmt, payload["cmpl_rows"], unit_order)
    os_ws, os_row_of = _write_operating_statement(wb, fmt, cfg, plant_cols, unit_order, payload["os_rows"])
    _write_plant_pl(wb, fmt, cfg, plant_cols, os_row_of, payload["pl_rows"])
    _write_config(wb, fmt, payload["config_disclosure"])
    _write_review(wb, fmt, payload["review_header"], payload["review_rows"])

    wb.close()
    return buf.getvalue()


def _write_operating_statement(wb, fmt, cfg: dict, plant_cols: list[dict], unit_order: list[str],
                               os_rows: list[dict], cogs_refs: dict | None = None):
    """Writes every row of cfg["operating_statement"]["rows"] as a LIVE formula (SUMIFS into the
    embedded Current Month PL for DETAIL rows, one per plant column summed over every profit
    centre that column owns; =SUM(members) for SUBTOTAL; a same-sheet +/- combination for ROLLUP;
    =IF(den=0,"",num/den) for PCT; "N/A" for na; label-only for header). `os_rows` is the
    mis_wf5_reporting.build_operating_statement() output -- its SQL/oracle-truth `values`/`total`
    are stamped as each formula's CACHED value (xlsxwriter `write_formula`'s `value` arg), always
    independently of the formula text itself, the same discipline mis_wf4_workbook.py uses -- a
    formula written with no cached value defaults to 0, which would make every genuinely-correct
    cell look like a mismatch to tools/verify/wf5_excel_recalc_audit.py, and would mask a real
    defect behind an all-cells-flagged false positive instead of a clean diff. Returns
    (ws, row_of) where row_of maps every row key -> its 1-indexed sheet row, for `_write_plant_pl`
    to re-point into."""
    ws = wb.add_worksheet(OS_SHEET)
    labels = [c["label"] for c in plant_cols]
    n_data = len(labels)
    first_col, last_col = "B", _idx_to_col_letter(n_data)
    total_col = _idx_to_col_letter(n_data + 1)
    os_by_key = {r["key"]: r for r in os_rows}

    ws.write(OS_TITLE_ROW - 1, 0,
            "Plant-wise Operating Statement (per plant, INR lakhs). Deterministic cells are live "
            "SUMIFS into 'Current Month PL'; subtotals/roll-ups = live cell formulas over member "
            "rows; N/A rows are disclosed external dependencies / scope exclusions (see WF-5 Review).")
    ws.write_row(OS_HEADER_ROW - 1, 0, ["Particulars"] + labels + ["Total"], fmt["hdr"])

    detail_terms = {k: (terms, sign) for k, terms, sign in _iter_detail_line_specs(cfg)}
    row_of: dict[str, int] = {}
    i = 0
    for spec in cfg["operating_statement"]["rows"]:
        r0 = OS_FIRST_DATA_ROW - 1 + i
        rn = r0 + 1
        kind = spec["kind"]
        if kind == "header":
            ws.write(r0, 0, spec["label"])
            i += 1
            continue
        key = spec["key"]
        row_of[key] = rn
        ws.write(r0, 0, spec["label"])
        oracle_row = os_by_key.get(key) or {}
        oracle_values = oracle_row.get("values") or {}
        oracle_total = oracle_row.get("total")
        if kind == "na" and cogs_refs is not None and key in ("cogs_rmpm", "cogs_other"):
            # Per-plant COGS is an EXTERNAL input (D-066 / OBR-12: the client types RM PM and spreads a company plug). Each
            # plant cell reads its yellow cell on 'Manual Entries'; blank input -> visible "N/A", never 0.
            for ci in range(n_data):
                ref, val = cogs_refs.get((key, labels[ci]), (None, None))
                if ref is None:
                    ws.write_string(r0, 1 + ci, "N/A")
                else:
                    ws.write_formula(r0, 1 + ci, f'=IF(ISNUMBER({ref}),{ref},"N/A")', fmt["money"], val if val is not None else "N/A")
            rng = f"{first_col}{rn}:{last_col}{rn}"
            vals = [cogs_refs.get((key, labels[ci]), (None, None))[1] for ci in range(n_data)]
            ws.write_formula(r0, 1 + n_data, f'=IF(COUNT({rng})={n_data},SUM({rng}),"N/A")', fmt["money"],
                             round(sum(vals), 6) if all(v is not None for v in vals) else "N/A")
        elif kind == "na" and cogs_refs is not None and key in ("gross_margin", "gross_margin_pct") and "material_consumption" in row_of and "total_income" in row_of:
            mc, ti = row_of["material_consumption"], row_of["total_income"]
            for ci in range(n_data + 1):
                L = _idx_to_col_letter(1 + ci)
                if key == "gross_margin":
                    ws.write_formula(r0, 1 + ci, f'=IF(ISNUMBER({L}{mc}),{L}{ti}-{L}{mc},"N/A")', fmt["money"], "N/A")
                else:
                    gm = row_of["gross_margin"]
                    ws.write_formula(r0, 1 + ci, f'=IF(AND(ISNUMBER({L}{gm}),ISNUMBER({L}{ti})),IF({L}{ti}=0,"",{L}{gm}/{L}{ti}),"N/A")', fmt["pct"], "N/A")
        elif kind == "na":
            for ci in range(n_data + 1):
                ws.write_string(r0, 1 + ci, "N/A")
        elif kind == "detail":
            terms, sign = detail_terms[key]
            sign_prefix = "-" if sign == -1 else ""
            for ci, c in enumerate(plant_cols):
                formula = _unit_sum_formula_for_column(terms, c, unit_order, sign_prefix)
                ws.write_formula(r0, 1 + ci, formula, fmt["money"], round(oracle_values.get(c["label"]) or 0.0, 6))
            ws.write_formula(r0, 1 + n_data, f"=SUM({first_col}{rn}:{last_col}{rn})", fmt["money"],
                            round(oracle_total or 0.0, 6))
        elif kind == "subtotal":
            # Found via the real Excel recalculation audit (tools/verify/wf5_excel_recalc_audit.py):
            # a `na_if_any_member_na` subtotal (material_consumption, whose members cogs_rmpm /
            # cogs_other are themselves literal "N/A" text cells) MUST be rendered as "N/A" itself,
            # never as a SUM formula -- Excel's `+` operator on a text cell raises #VALUE! on real
            # recalculation, which this oracle `na` flag (set by na_if_any_member_na) already knows
            # about; the cached value alone (0.0, written by an earlier version of this branch that
            # ignored the flag) looked fine to every check that never recalculates.
            if cogs_refs is not None and key == "material_consumption" and "cogs_rmpm" in row_of and "cogs_other" in row_of:
                for ci in range(n_data + 1):
                    L = _idx_to_col_letter(1 + ci)
                    a, b = row_of["cogs_rmpm"], row_of["cogs_other"]
                    ws.write_formula(r0, 1 + ci, f'=IF(AND(ISNUMBER({L}{a}),ISNUMBER({L}{b})),{L}{a}+{L}{b},"N/A")', fmt["money"], "N/A")
            elif oracle_row.get("na"):
                for ci in range(n_data + 1):
                    ws.write_string(r0, 1 + ci, "N/A")
            else:
                members = _subtotal_members(cfg, key)
                member_rows = [row_of[m] for m in members if m in row_of]
                for ci in range(n_data):
                    L = _idx_to_col_letter(1 + ci)
                    formula = "=" + "+".join(f"{L}{mr}" for mr in member_rows) if member_rows else "=0"
                    lab = labels[ci]
                    ws.write_formula(r0, 1 + ci, formula, fmt["money"], round(oracle_values.get(lab) or 0.0, 6))
                ws.write_formula(r0, 1 + n_data, f"=SUM({first_col}{rn}:{last_col}{rn})", fmt["money"],
                                round(oracle_total or 0.0, 6))
        elif kind == "rollup":
            formula_expr = _agg_line(cfg, key).get("formula", "")
            toks = [t for t in formula_expr.replace("-", " - ").replace("+", " + ").split() if t]
            for ci in range(n_data):
                L = _idx_to_col_letter(1 + ci)
                expr, op = "", "+"
                for t in toks:
                    if t in ("+", "-"):
                        op = t
                        continue
                    if t not in row_of:
                        continue
                    expr += (op if expr else ("-" if op == "-" else "")) + f"{L}{row_of[t]}"
                ws.write_formula(r0, 1 + ci, "=" + (expr or "0"), fmt["money"], round(oracle_values.get(labels[ci]) or 0.0, 6))
            ws.write_formula(r0, 1 + n_data, f"=SUM({first_col}{rn}:{last_col}{rn})", fmt["money"],
                            round(oracle_total or 0.0, 6))
        elif kind == "pct":
            num_k, den_k = _pct_of(cfg, key)
            nr, dr = row_of.get(num_k), row_of.get(den_k)
            for ci in range(n_data):
                L = _idx_to_col_letter(1 + ci)
                lab = labels[ci]
                cv = oracle_values.get(lab)
                if cv is None:
                    ws.write_formula(r0, 1 + ci, f'=IF({L}{dr}=0,"",{L}{nr}/{L}{dr})', fmt["pct"], "")
                else:
                    ws.write_formula(r0, 1 + ci, f'=IF({L}{dr}=0,"",{L}{nr}/{L}{dr})', fmt["pct"], round(cv, 6))
            tot_formula = f'=IF({total_col}{dr}=0,"",{total_col}{nr}/{total_col}{dr})'
            if oracle_total is None:
                ws.write_formula(r0, 1 + n_data, tot_formula, fmt["pct"], "")
            else:
                ws.write_formula(r0, 1 + n_data, tot_formula, fmt["pct"], round(oracle_total, 6))
        i += 1

    ws.freeze_panes(2, 1)
    ws.set_column(0, 0, 40), ws.set_column(1, n_data + 1, 16)
    return ws, row_of


# ============================================================================================
# 6. Plant-wise Income & Expense Pivot -- genuine native pivot, 3-level rows (Main grouping >
#    Grouping > GL), one "Sum of <profit-centre>" value field per unit -- generalizes
#    mis_wf4_workbook.inject_mapping_pivot's proven 2-level technique to a 3rd (GL) row level.
# ============================================================================================

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = {"def": "application/vnd.openxmlformats-officedocument.spreadsheetml.pivotCacheDefinition+xml",
      "rec": "application/vnd.openxmlformats-officedocument.spreadsheetml.pivotCacheRecords+xml",
      "tbl": "application/vnd.openxmlformats-officedocument.spreadsheetml.pivotTable+xml"}


def _q_attr(s: str) -> str:
    return quoteattr(s)


def inject_plant_pivot(xlsx_bytes: bytes, cmpl_rows: list[dict], unit_order: list[str]) -> bytes:
    """cmpl_rows: the SAME rows passed to `_write_current_month_pl`. Authors a
    pivotCacheDefinition + pivotCacheRecords + ONE pivotTable (Main grouping > Grouping > GL rows;
    one "Sum of <pc>" value field per unit) and a new worksheet to host it, wired into
    [Content_Types].xml and the workbook's relationships -- the same mechanism
    mis_wf4_workbook.inject_mapping_pivot already proved survives an openpyxl round-trip, extended
    to a 3rd (GL) row-grouping level by indexing GL into the cache's shared items too (numeric
    shared items, <n> tags, rather than the <s> string tags used for CoCd/Short Text/Main
    grouping/Grouping)."""
    field_names = CMPL_HEADER + list(unit_order)
    recs = []
    for r in sorted(cmpl_rows, key=lambda x: (x["main_grouping"], x["grouping"], int(x["gl"]))):
        row = [int(r["cocd"]), int(r["gl"]), r.get("short_text") or "", r["main_grouping"], r["grouping"],
              round(r.get("sgna") or 0.0, 4), round(r.get("manufacturing") or 0.0, 4), round(r.get("rd") or 0.0, 4),
              round(r.get("tbl") or 0.0, 4), round(r.get("diff") or 0.0, 4), round(r.get("total") or 0.0, 4)
              ] + [round((r.get("units") or {}).get(c, 0.0), 4) for c in unit_order]
        recs.append(row)

    STRING_SHARED = (0, 2, 3, 4)     # CoCd(numeric but low-cardinality, kept as shared string-like), Short Text, Main grouping, Grouping
    NUMERIC_SHARED = (1,)            # GL -- the 3rd row-grouping level, numeric, still INDEXED

    shared: dict[int, list] = {}
    for fi in STRING_SHARED:
        seen = []
        for rec in recs:
            if rec[fi] not in seen:
                seen.append(rec[fi])
        shared[fi] = seen
    for fi in NUMERIC_SHARED:
        seen = []
        for rec in recs:
            if rec[fi] not in seen:
                seen.append(rec[fi])
        shared[fi] = seen

    cache_fields = []
    for fi, name in enumerate(field_names):
        if fi in STRING_SHARED:
            items = "".join(f"<s v={_q_attr(str(v))}/>" for v in shared[fi])
            cache_fields.append(f'<cacheField name={_q_attr(name)} numFmtId="0"><sharedItems count="{len(shared[fi])}">{items}</sharedItems></cacheField>')
        elif fi in NUMERIC_SHARED:
            items = "".join(f'<n v="{v}"/>' for v in shared[fi])
            cache_fields.append(
                f'<cacheField name={_q_attr(name)} numFmtId="0"><sharedItems containsSemiMixedTypes="0" '
                f'containsString="0" containsNumber="1" containsInteger="1" '
                f'minValue="{min(shared[fi]) if shared[fi] else 0}" maxValue="{max(shared[fi]) if shared[fi] else 0}" '
                f'count="{len(shared[fi])}">{items}</sharedItems></cacheField>')
        else:
            vals = [rec[fi] for rec in recs] or [0]
            mn, mx = min(vals), max(vals)
            cache_fields.append(f'<cacheField name={_q_attr(name)} numFmtId="0"><sharedItems containsSemiMixedTypes="0" containsString="0" containsNumber="1" minValue="{mn}" maxValue="{mx}"/></cacheField>')

    refreshed = (datetime.datetime.now() - datetime.datetime(1899, 12, 30)).total_seconds() / 86400.0 + 0.001
    last_row = CMPL_HEADER_ROW + len(recs)
    definition = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<pivotCacheDefinition xmlns="{NS}" xmlns:r="{RNS}" r:id="rId1" refreshedBy="mis-wf5" '
        f'refreshedDate="{refreshed}" createdVersion="6" refreshedVersion="6" minRefreshableVersion="3" '
        f'recordCount="{len(recs)}" refreshOnLoad="1">'
        f'<cacheSource type="worksheet"><worksheetSource ref="A{CMPL_HEADER_ROW}:{_col_letter(len(field_names) - 1)}{last_row}" sheet={_q_attr(CMPL_SHEET)}/></cacheSource>'
        f'<cacheFields count="{len(field_names)}">{"".join(cache_fields)}</cacheFields></pivotCacheDefinition>'
    ).encode("utf-8")

    def _xcell(fi, v):
        if fi in STRING_SHARED or fi in NUMERIC_SHARED:
            return f'<x v="{shared[fi].index(v)}"/>'
        return f'<n v="{v}"/>'

    body = []
    for rec in recs:
        cells = [_xcell(fi, v) for fi, v in enumerate(rec)]
        body.append("<r>" + "".join(cells) + "</r>")
    records = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<pivotCacheRecords xmlns="{NS}" xmlns:r="{RNS}" count="{len(recs)}">' + "".join(body) + "</pivotCacheRecords>"
    ).encode("utf-8")

    def sorted_positions(vals):
        order = sorted(range(len(vals)), key=lambda i: (str(vals[i]).lower() if isinstance(vals[i], str) else vals[i]))
        return order, {sidx: p for p, sidx in enumerate(order)}

    _, mpos = sorted_positions(shared[3])
    _, gpos = sorted_positions(shared[4])
    _, glpos = sorted_positions(shared[1])

    leaves = sorted({
        (mpos[shared[3].index(r[3])], gpos[shared[4].index(r[4])], glpos[shared[1].index(r[1])])
        for r in recs
    })

    row_items = []
    prev = (None, None)
    for m, g, gl in leaves:
        if (m, g) != prev:
            if m != prev[0]:
                row_items.append(f'<i><x v="{m}"/><x v="{g}"/><x v="{gl}"/></i>')
            else:
                row_items.append(f'<i r="1"><x v="{g}"/><x v="{gl}"/></i>')
        else:
            row_items.append(f'<i r="2"><x v="{gl}"/></i>')
        prev = (m, g)
    row_items.append('<i t="grand"><x/></i>')

    value_field_first = CMPL_UNIT_FIRST_COL_IDX   # 11: unit columns are the ONLY data fields

    def pivot_field_xml(fi):
        if fi == 3:
            order, _ = sorted_positions(shared[3])
            items = "".join(f'<item x="{i}"/>' for i in order) + '<item t="default"/>'
            return f'<pivotField axis="axisRow" compact="0" outline="0" showAll="0"><items count="{len(order) + 1}">{items}</items></pivotField>'
        if fi == 4:
            order, _ = sorted_positions(shared[4])
            items = "".join(f'<item x="{i}"/>' for i in order) + '<item t="default"/>'
            return f'<pivotField axis="axisRow" compact="0" outline="0" showAll="0"><items count="{len(order) + 1}">{items}</items></pivotField>'
        if fi == 1:
            order, _ = sorted_positions(shared[1])
            items = "".join(f'<item x="{i}"/>' for i in order) + '<item t="default"/>'
            return f'<pivotField axis="axisRow" compact="0" outline="0" showAll="0"><items count="{len(order) + 1}">{items}</items></pivotField>'
        if fi >= value_field_first:
            return '<pivotField dataField="1" compact="0" outline="0" showAll="0"/>'
        return '<pivotField compact="0" outline="0" showAll="0"/>'

    data_field_defs = "".join(
        f'<dataField name={_q_attr("Sum of " + field_names[fi])} fld="{fi}" baseField="0" baseItem="0"/>'
        for fi in range(value_field_first, len(field_names))
    )
    n_leaves = len(leaves)
    last_pivot_row = 4 + 1 + n_leaves
    style = '<pivotTableStyleInfo name="PivotStyleLight16" showRowHeaders="1" showColHeaders="1" showRowStripes="0" showColStripes="0" showLastColumn="1"/>'
    n_value_fields = len(field_names) - value_field_first
    pivot_xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<pivotTableDefinition xmlns="{NS}" name="PT_PlantWise" cacheId="1" applyNumberFormats="0" '
        f'applyBorderFormats="0" applyFontFormats="0" applyPatternFormats="0" applyAlignmentFormats="0" '
        f'applyWidthHeightFormats="1" dataCaption="Values" updatedVersion="6" minRefreshableVersion="3" '
        f'useAutoFormatting="1" itemPrintTitles="1" createdVersion="6" indent="0" compact="0" '
        f'compactData="0" gridDropZones="1" multipleFieldFilters="0">'
        f'<location ref="A4:F{last_pivot_row}" firstHeaderRow="1" firstDataRow="2" firstDataCol="3"/>'
        f'<pivotFields count="{len(field_names)}">' + "".join(pivot_field_xml(i) for i in range(len(field_names))) + '</pivotFields>'
        f'<rowFields count="3"><field x="3"/><field x="4"/><field x="1"/></rowFields>'
        f'<rowItems count="{len(row_items)}">' + "".join(row_items) + '</rowItems>'
        f'<colFields count="1"><field x="-2"/></colFields>'
        f'<colItems count="{n_value_fields}">' + "".join(
            (f'<i><x/></i>' if k == 0 else f'<i i="{k}"><x v="{k}"/></i>') for k in range(n_value_fields)) + '</colItems>'
        f'<dataFields count="{n_value_fields}">{data_field_defs}</dataFields>' + style +
        '</pivotTableDefinition>'
    ).encode("utf-8")

    zin = zipfile.ZipFile(io.BytesIO(xlsx_bytes), "r")
    files = {n: zin.read(n) for n in zin.namelist()}
    zin.close()

    wbx = files["xl/workbook.xml"].decode("utf-8")
    rels = files["xl/_rels/workbook.xml.rels"].decode("utf-8")

    existing = [int(m.group(1)) for n in files if (m := re.match(r"xl/worksheets/sheet(\d+)\.xml$", n))]
    next_idx = max(existing, default=0) + 1
    new_sheet_part = f"xl/worksheets/sheet{next_idx}.xml"
    files[new_sheet_part] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<worksheet xmlns="{NS}" xmlns:r="{RNS}"><dimension ref="A1"/><sheetData/></worksheet>'
    ).encode("utf-8")
    new_rid = "rIdPlantPivotSheet"
    rels = rels.replace("</Relationships>",
                        f'<Relationship Id="{new_rid}" Type="{RNS}/worksheet" Target="worksheets/sheet{next_idx}.xml"/></Relationships>')
    max_sheet_id = max([int(m.group(1)) for m in re.finditer(r'sheetId="(\d+)"', wbx)], default=0)
    wbx = wbx.replace("</sheets>", f'<sheet name={_q_attr(PIVOT_SHEET)} sheetId="{max_sheet_id + 1}" r:id="{new_rid}"/></sheets>')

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
