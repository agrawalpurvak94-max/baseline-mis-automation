"""WF-1 (Inputs) business logic for the On-Prem MIS, reproducing the EXECUTED Google behaviour.

AUTHORITY
    The source of truth is the Google WF-1 workflow as actually deployed and executed:
    On-Prem MIS/M0-Baseline/snapshots/20261021T152346Z/definitions/WF-1__1ztywnj2bwbRLtUb.json
    -> the `validate` Code node (9,926 chars) and the `Load Config` Code node (2,910 chars).
    Structural constants are mirrored in MIS Google/config/project-config.json
    (raw_tb_structure / budget_structure), which agrees with the Code nodes.

    This module reproduces the JS semantics exactly, including the places where the Python oracle
    MIS Google/phase1/validate.py differs from what actually ran. Those differences are listed in
    DIFFERENCES below and are resolved in favour of the executed workflow, per the directive's
    authority hierarchy.

WHAT WF-1 DOES
    1. read the RAW TB and Budget source matrices (Google Sheets originally; an .xlsx on the file
       share on-prem - the matrix shape is the contract, not the transport)
    2. run 15 structural checks
    3. validation_ok = every check passed (fail closed); on failure the run STOPS and no output
       workbook is created (the JS routes to a stopAndError node)
    4. emit the row/column geometry and provenance the downstream steps need

    WF-1 performs NO accounting classification and NO value correction. It is structure + integrity
    only. Classification is WF-2/WF-3 work and has its own authority (D-062).

DIFFERENCES between the executed JS and phase1/validate.py (JS wins here)
    D1  BS/PL boundary. JS: `gl < 2999999 -> BS else PL`, so GL 2999999 is PL - matching the
        workbook formula IF($D<2999999,"BS","PL"). The Python oracle counts bs = g < 2999999 and
        pl = g >= 3000000, leaving GL 2999999 in NEITHER bucket. Implemented: the JS rule.
    D2  Last-data-row scan. JS takes the last row with a non-blank column D over the whole matrix,
        with no blank tolerance. The Python oracle stops after 5 consecutive blanks. Implemented:
        the JS rule (no early break), so a gap in the middle cannot truncate the region.
    D3  Blank numeric cells. JS skips blank/undefined before the numeric test. The Python oracle's
        _is_number returns True for blank ("blank treated as 0"). Same outcome, different route;
        implemented as the JS skip.
    D4  Budget identifier column. JS uses the fixed cfg.budget.identifier_col = 2 (column B). The
        Python oracle auto-detects between candidate columns. Implemented: the fixed column, because
        that is what ran.
    D5  Checks only in the Python oracle and NOT executed: sheet_not_empty (JS covers the same
        ground with both_source_ranges_returned), column_span_reaches_recon_col, and the
        accumulated_balance_sum statistic. They are not reproduced as checks; see note on AC below.
    D6  *** DEFECT IN THE EXECUTED WORKFLOW - a BLANK header label PASSES raw_header_labels. ***
        The JS test is
            actual !== expected && !actual.startsWith(expected) && !expected.startsWith(actual)
        For a blank cell actual == "", and expected.startsWith("") is ALWAYS true, so the condition
        is false and labelsOk stays true. The executed check therefore cannot detect a MISSING
        label - only a wrong one. phase1/validate.py avoids this with a trailing `if a else False`,
        which fails a blank label.
        RESOLVED 2026-10-25 (OQ-P3-01): strict header validation is REQUIRED and is now the
        DEFAULT (strict_header_labels=True). A missing, blank or invalid required header FAILS.
        The Google defect is NOT carried into production. strict_header_labels=False still
        reproduces the executed behaviour so the defect stays demonstrable, and both the defect and
        the correction are covered by tests.

RECONCILIATION
    WF-1 validates structure. The per-GL reconciliation that the SOP step 5 describes
    (SUM(N:AB) - K, surfaced in column AC) is computed here as a STATISTIC and judged against the
    approved INR 100 tolerance, because column AC is in RUPEES - so the approved tolerance applies
    directly with no lakh conversion. The executed JS did not gate on it inside WF-1; it is reported,
    not used to fail the run, so this module does not invent a stop condition the source lacks.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

# ---- structural contract (Load Config + project-config.json raw_tb_structure/budget_structure) ----
HEADER_ROW = 5
FIRST_DATA_ROW = 6
UNIT_FIRST_COL = 14          # N
UNIT_LAST_COL = 28           # AB
RECON_COL = 29               # AC
DATA_ROWS_MIN = 300
DATA_ROWS_MAX = 1200
GL_MIN = 1_000_000
GL_MAX = 9_999_999
BS_BELOW = 2_999_999         # strict: gl < BS_BELOW -> BS, else PL  (D1)

UNIT_ORDER = ["1410", "1120", "1130", "1150", "1460", "1700", "1715", "1799",
              "1000", "1010", "1900", "1910", "1170", "1180", "1510"]

# 1-based column -> expected label, exactly the JS `expectedLabels` map (cols B..M)
HEADER_LABELS = {
    2: "nature",
    3: "cocd",
    4: "g/l acct",
    5: "short text",
    6: "crcy",
    7: "balance carryforward",
    8: "debit rept.period",
    9: "credit report per.",
    10: "accumulated balance",
    11: "total",
    12: "total from tb current month",
    # col13: the real monthly exports consistently spell this "Differnce" (verbatim source typo,
    # same preserve-as-is posture as every other disclosed client literal in this project, e.g.
    # "Sales Promotlon"/"lnterest") -- added as an alias 2026-11-04, additive, does not remove the
    # original "difference" match. Column 13 is label-only: never GL_COL, NUMERIC_COLS or
    # TOTAL_K_COL, so this has zero calculation impact.
    13: ("difference", "differnce"),
}
GL_COL = 4                   # D - the data-presence anchor
NUMERIC_COLS = (7, 8, 9, 10)  # G, H, I, J
TOTAL_K_COL = 11             # K

BUDGET_HEADER_ROW = 2
BUDGET_FIRST_DATA_ROW = 3
BUDGET_IDENTIFIER_COL = 2    # B  (D4)
BUDGET_NUM_FIRST_COL = 3     # C
BUDGET_NUM_LAST_COL = 19     # S
BUDGET_ROWS_MIN = 40
BUDGET_ROWS_MAX = 400
BUDGET_MIN_NUMERIC_CELLS = 20
BUDGET_PERIOD_TOKENS = re.compile(r"Apr|May|Jun|Jul|Q1|26|27|FY", re.IGNORECASE)

# regeneration templates (project-config.json raw_tb_structure.regenerate_formulas); WF-1 writes
# these back as FORMULAS, it does not compute their values.
REGENERATE_FORMULAS = {
    "B": '=IF($D{r}<2999999,"BS","PL")',
    "K": "=+G{r}+H{r}-I{r}",
    "M": "=J{r}-K{r}",
    "AC": '=IF($B{r}="BS",0,(SUM($N{r}:$AB{r})-$K{r}))',
}
CARRY_AS_IS_COLUMNS = ["L"]


#: How far down a sheet to read. The executed JS received a BOUNDED Google Sheets range, never an
#: unbounded sheet, so bounding is faithful to the source rather than a deviation. The bound must sit
#: comfortably above FIRST_DATA_ROW + DATA_ROWS_MAX so that an over-long input still FAILS
#: raw_data_region instead of being silently truncated into the allowed band.
MAX_SCAN_ROWS = 5000
BUDGET_MAX_SCAN_ROWS = 2000


#: Builder phase name. Registered additively in mis_app.py; the WF-0 phase is untouched.
PHASE = "mis_wf1_inputs"


def describe() -> dict:
    """Phase contract, surfaced by GET /v1/phases/mis_wf1_inputs."""
    return {
        "phase": PHASE,
        "workflow": "WF-1",
        "title": "Inputs - RAW TB + Budget structural validation and cell extraction",
        "authority": "the EXECUTED Google WF-1 validate node (M0-Baseline 20261021T152346Z)",
        "routes": {
            "GET /v1/phases/%s" % PHASE: "this contract",
            "POST /v1/phases/%s/validate" % PHASE:
                "body = the .xlsx bytes; query = run_id, file_name, raw_tb_sheet, budget_sheet, "
                "strict (default 1) -> {validation_ok, checks[15], geometry, stats, cells[]}",
        },
        "checks": [
            "T2_raw_tb_sheet_exists", "T3_budget_sheet_exists",
            "source_sheet_names_distinct_and_nonblank", "both_source_ranges_returned",
            "raw_header_labels", "raw_unit_columns_order", "raw_data_region",
            "raw_gl_column_populated", "raw_gl_range", "raw_bs_and_pl_present",
            "raw_numeric_columns", "budget_period_header", "budget_data_region",
            "budget_identifier_column", "budget_amounts_present",
        ],
        "stateless": True,
        "notes": [
            "strict header validation is the DEFAULT (OQ-P3-01): a missing, blank or "
            "whitespace-only required header FAILS",
            "this phase writes nothing to SQL - it returns cells and n8n passes them to "
            "mis.usp_wf1_stage_cells, the same split WF-0.1 v2 uses",
            "no budget arithmetic is performed; the Budget sheet is validated structurally only",
        ],
    }


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""


@dataclass
class Wf1Result:
    validation_ok: bool = False
    checks: list[Check] = field(default_factory=list)
    raw_last_row: int = 0
    raw_data_rows: int = 0
    budget_last_row: int = 0
    budget_data_rows: int = 0
    stats: dict[str, Any] = field(default_factory=dict)

    @property
    def failed(self) -> list[Check]:
        return [c for c in self.checks if not c.ok]

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["failed"] = [c.name for c in self.failed]
        return d


def read_source_matrices(
    path: str,
    raw_tb_source_sheet: str = "RAW TB",
    budget_source_sheet: str = "Budget 26-27",
    max_scan_rows: int = MAX_SCAN_ROWS,
    budget_max_scan_rows: int = BUDGET_MAX_SCAN_ROWS,
) -> tuple[list[list[Any]], list[list[Any]], list[str]]:
    """Read the two source matrices from an .xlsx, read-only. The original is never modified.

    Replaces the Google `Get RAW TB values` / `Get Budget values` HTTP nodes; the MATRIX is the
    contract, not the transport.

    A real client workbook can declare a hugely inflated <dimension> - the supplied
    'Raw TB 2.xlsx' declares A1:AU1048334 while holding only 782 row elements and 386 data rows -
    so ws.max_row is not trustworthy and the read is bounded by max_scan_rows instead.
    """
    import openpyxl  # imported lazily so the module stays importable without openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        tabs = list(wb.sheetnames)

        def grab(tab: str, bound: int, max_col: int) -> list[list[Any]]:
            if tab not in tabs:
                return []
            ws = wb[tab]
            out: list[list[Any]] = []
            blank_run = 0
            for row in ws.iter_rows(min_row=1, max_row=bound, max_col=max_col, values_only=True):
                out.append(list(row))
                if all(v is None or str(v).strip() == "" for v in row):
                    blank_run += 1
                    # stop only once we are far past the largest allowed region, so an over-long
                    # input is still seen in full and fails raw_data_region honestly
                    if len(out) > FIRST_DATA_ROW + DATA_ROWS_MAX and blank_run >= 200:
                        break
                else:
                    blank_run = 0
            while out and all(v is None or str(v).strip() == "" for v in out[-1]):
                out.pop()
            return out

        raw = grab(raw_tb_source_sheet, max_scan_rows, RECON_COL)
        bud = grab(budget_source_sheet, budget_max_scan_rows, BUDGET_NUM_LAST_COL)
        return raw, bud, tabs
    finally:
        wb.close()


def _cell(matrix: list[list[Any]], row_1: int, col_1: int) -> Any:
    """Row-major matrix access by 1-based row/column, tolerating short rows (as JS does)."""
    if row_1 - 1 < 0 or row_1 - 1 >= len(matrix):
        return None
    row = matrix[row_1 - 1] or []
    if col_1 - 1 < 0 or col_1 - 1 >= len(row):
        return None
    return row[col_1 - 1]


def _norm(v: Any) -> str:
    """JS: String(value ?? '').trim().toLowerCase()"""
    return "" if v is None else str(v).strip().lower()


def _unit_str(v: Any) -> str:
    """JS unitStr: trim, parseFloat; NaN -> the trimmed string, else String(Math.trunc(num))."""
    s = "" if v is None else str(v).strip()
    try:
        return str(int(float(s)))
    except (TypeError, ValueError):
        return s


def _to_float(v: Any) -> float | None:
    """JS parseFloat(String(v).replace(/,/g,'')) - None when not numeric."""
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _raw_last_row(raw: list[list[Any]]) -> int:
    """JS: last row (over the WHOLE matrix) whose column D is non-blank. No blank tolerance (D2)."""
    last = FIRST_DATA_ROW - 1
    for row in range(FIRST_DATA_ROW, len(raw) + 1):
        v = _cell(raw, row, GL_COL)
        if v is not None and str(v).strip() != "":
            last = row
    return last


def _budget_last_row(bud: list[list[Any]]) -> int:
    """JS: last row where the identifier cell is non-empty OR any amount column is non-empty."""
    last = BUDGET_FIRST_DATA_ROW - 1
    for row in range(BUDGET_FIRST_DATA_ROW, len(bud) + 1):
        ident = _cell(bud, row, BUDGET_IDENTIFIER_COL)
        has_ident = ident is not None and ident != ""
        has_amount = any(
            _cell(bud, row, c) is not None and _cell(bud, row, c) != ""
            for c in range(BUDGET_NUM_FIRST_COL, BUDGET_NUM_LAST_COL + 1)
        )
        if has_ident or has_amount:
            last = row
    return last


def validate_inputs(
    raw: list[list[Any]],
    bud: list[list[Any]],
    tabs: list[str],
    raw_tb_source_sheet: str = "RAW TB",
    budget_source_sheet: str = "Budget 26-27",
    strict_header_labels: bool = True,
    require_budget: bool = True,
) -> Wf1Result:
    """Run the 15 executed WF-1 checks over the two source matrices.

    `tabs` is the list of worksheet names in the source workbook, standing in for the Google
    spreadsheet metadata the JS read from `Get input spreadsheet`.

    strict_header_labels=True (DEFAULT, owner decision OQ-P3-01) fails a missing/blank required
    header. False reproduces the executed Google behaviour, under which a blank header passes
    (defect D6) - retained only so the defect stays demonstrable in tests.

    require_budget=True (DEFAULT) runs every budget-related check as before. False (additive,
    disclosed 2026-11-04 five-month live test) skips T3_budget_sheet_exists and every other
    budget-only check, and drops the budget half of both_source_ranges_returned/
    source_sheet_names_distinct_and_nonblank -- for real monthly RAW TB exports supplied with no
    separate Budget tab at all. validation_ok then reflects RAW TB structure only; any
    budget-dependent downstream figure (crosswalk, budget residual reconciliation) is left
    disclosed/blank, never fabricated, by the caller.
    """
    res = Wf1Result()
    checks = res.checks

    def add(name: str, ok: Any, detail: str = "") -> None:
        checks.append(Check(name, bool(ok), detail))

    # ---- required sheets -------------------------------------------------------------------------
    # Every one of the 15 executed WF-1 checks is always RECORDED (mis.usp_wf1_record_checks
    # enforces exactly 15 rows) -- require_budget=False marks the budget-only ones vacuously OK
    # with a disclosing detail, it never removes a row from the set.
    add("T2_raw_tb_sheet_exists", raw_tb_source_sheet in tabs, ", ".join(tabs))
    if require_budget:
        add("T3_budget_sheet_exists", budget_source_sheet in tabs, ", ".join(tabs))
        add(
            "source_sheet_names_distinct_and_nonblank",
            bool(raw_tb_source_sheet) and bool(budget_source_sheet)
            and str(raw_tb_source_sheet).strip() != "" and str(budget_source_sheet).strip() != ""
            and raw_tb_source_sheet != budget_source_sheet,
            f'raw_tb_source_sheet="{raw_tb_source_sheet}" budget_source_sheet="{budget_source_sheet}"',
        )
        add("both_source_ranges_returned", len(raw) > 0 and len(bud) > 0,
            f"raw rows={len(raw)} budget rows={len(bud)}")
    else:
        add("T3_budget_sheet_exists", True, "budget not required for this run")
        add("source_sheet_names_distinct_and_nonblank", bool(raw_tb_source_sheet)
            and str(raw_tb_source_sheet).strip() != "", f'raw_tb_source_sheet="{raw_tb_source_sheet}" (budget not required)')
        add("both_source_ranges_returned", len(raw) > 0, f"raw rows={len(raw)} (budget not required)")

    # ---- RAW TB header ---------------------------------------------------------------------------
    labels_ok = True
    label_detail = []
    for col, expected_spec in HEADER_LABELS.items():
        expected_variants = (expected_spec,) if isinstance(expected_spec, str) else tuple(expected_spec)
        actual = _norm(_cell(raw, HEADER_ROW, col))
        # D6: expected.startswith("") is always True, so a blank label passes as executed.
        hit = any(
            actual == expected or actual.startswith(expected) or expected.startswith(actual)
            for expected in expected_variants
        )
        if strict_header_labels and not actual:
            hit = False
        if not hit:
            labels_ok = False
            label_detail.append(f"col{col}: expected~'{expected_variants[0]}' got '{actual}'")
    add("raw_header_labels", labels_ok, "; ".join(label_detail))

    actual_units = [_unit_str(_cell(raw, HEADER_ROW, UNIT_FIRST_COL + i))
                    for i in range(len(UNIT_ORDER))]
    add("raw_unit_columns_order", actual_units == UNIT_ORDER, f"got {actual_units}")

    # ---- RAW TB data region ----------------------------------------------------------------------
    raw_last = _raw_last_row(raw)
    raw_rows = raw_last - FIRST_DATA_ROW + 1
    res.raw_last_row = raw_last
    res.raw_data_rows = raw_rows
    add("raw_data_region", DATA_ROWS_MIN <= raw_rows <= DATA_ROWS_MAX, f"{raw_rows} rows")

    # ---- GL column -------------------------------------------------------------------------------
    gls: list[int] = []
    bad_gl = 0
    bs_count = pl_count = 0
    for row in range(FIRST_DATA_ROW, raw_last + 1):
        f = _to_float(_cell(raw, row, GL_COL))
        if f is None:
            bad_gl += 1
            continue
        gl = int(f)
        gls.append(gl)
        if gl < BS_BELOW:          # D1: strict <, so 2999999 falls to PL
            bs_count += 1
        else:
            pl_count += 1

    add("raw_gl_column_populated", bad_gl == 0 and len(gls) == raw_rows,
        f"{len(gls)} GLs, {bad_gl} bad")
    add("raw_gl_range", bool(gls) and min(gls) >= GL_MIN and max(gls) <= GL_MAX,
        f"min={min(gls) if gls else None} max={max(gls) if gls else None}")
    add("raw_bs_and_pl_present", bs_count > 0 and pl_count > 0,
        f"BS={bs_count} PL={pl_count}")

    # ---- numeric columns G:J ---------------------------------------------------------------------
    numeric_bad = 0
    for row in range(FIRST_DATA_ROW, raw_last + 1):
        for col in NUMERIC_COLS:
            v = _cell(raw, row, col)
            if v is None or v == "":          # D3: blanks skipped
                continue
            if _to_float(v) is None:
                numeric_bad += 1
    add("raw_numeric_columns", numeric_bad == 0, f"{numeric_bad} non-numeric in G/H/I/J")

    # ---- Budget (skipped entirely when require_budget=False; see module note above) --------------
    numeric_cells = 0
    ident_count = 0
    if require_budget:
        budget_header = [v for v in (bud[BUDGET_HEADER_ROW - 1] if len(bud) >= BUDGET_HEADER_ROW else [])]
        joined = " ".join("" if v is None else str(v) for v in budget_header)
        add("budget_period_header", bool(BUDGET_PERIOD_TOKENS.search(joined)), joined[:80])

        bud_last = _budget_last_row(bud)
        bud_rows = bud_last - BUDGET_FIRST_DATA_ROW + 1
        res.budget_last_row = bud_last
        res.budget_data_rows = bud_rows
        add("budget_data_region", BUDGET_ROWS_MIN <= bud_rows <= BUDGET_ROWS_MAX, f"{bud_rows} rows")

        ident_count = sum(
            1 for row in range(BUDGET_FIRST_DATA_ROW, bud_last + 1)
            if (_cell(bud, row, BUDGET_IDENTIFIER_COL) or "") != ""
        )
        add("budget_identifier_column", ident_count >= max(1, bud_rows // 2),
            f"{ident_count}/{bud_rows}")

        for row in range(BUDGET_FIRST_DATA_ROW, bud_last + 1):
            for col in range(BUDGET_NUM_FIRST_COL, BUDGET_NUM_LAST_COL + 1):
                v = _cell(bud, row, col)
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    numeric_cells += 1
                    continue
                if v is not None and v != "" and str(v)[0] != "=" and _to_float(v) is not None:
                    numeric_cells += 1
        add("budget_amounts_present", numeric_cells >= BUDGET_MIN_NUMERIC_CELLS,
            f"{numeric_cells} numeric cells")
    else:
        res.budget_last_row = 0
        res.budget_data_rows = 0
        add("budget_period_header", True, "budget not required for this run")
        add("budget_data_region", True, "budget not required for this run")
        add("budget_identifier_column", True, "budget not required for this run")
        add("budget_amounts_present", True, "budget not required for this run")

    # ---- result ----------------------------------------------------------------------------------
    res.validation_ok = all(c.ok for c in checks)
    res.stats = {
        "gl_count": len(gls),
        "bs_count": bs_count,
        "pl_count": pl_count,
        "gl_min": min(gls) if gls else None,
        "gl_max": max(gls) if gls else None,
        "budget_numeric_cells": numeric_cells,
        "budget_identifier_rows": ident_count,
        "check_count": len(checks),
    }
    return res


def reconciliation_variances(
    raw: list[list[Any]], raw_last_row: int, tolerance_inr: float = 100.0
) -> dict[str, Any]:
    """SOP step 5 / column AC, as a STATISTIC (see module docstring).

    Per PL row: variance = SUM(N:AB) - K, in RUPEES, so the approved INR 100 tolerance applies with
    no lakh conversion. BS rows are 0 by the workbook formula. Reported, never used to fail WF-1.
    """
    rows = []
    worst = 0.0
    breaches = 0
    for row in range(FIRST_DATA_ROW, raw_last_row + 1):
        f = _to_float(_cell(raw, row, GL_COL))
        if f is None:
            continue
        gl = int(f)
        if gl < BS_BELOW:
            variance = 0.0
        else:
            unit_sum = sum(
                _to_float(_cell(raw, row, c)) or 0.0
                for c in range(UNIT_FIRST_COL, UNIT_LAST_COL + 1)
            )
            k = _to_float(_cell(raw, row, TOTAL_K_COL)) or 0.0
            variance = unit_sum - k
        within = abs(variance) <= tolerance_inr
        if not within:
            breaches += 1
        worst = max(worst, abs(variance))
        rows.append({"row_no": row, "gl": gl, "variance_inr": variance, "within_tolerance": within})
    return {
        "tolerance_inr": tolerance_inr,
        "rows": rows,
        "breach_count": breaches,
        "worst_abs_variance_inr": worst,
        "total_variance_inr": sum(r["variance_inr"] for r in rows),
    }


class Wf1InputError(Exception):
    """The supplied bytes could not be used as a WF-1 source workbook."""


def validate_and_extract(
    xlsx_bytes: bytes,
    raw_tb_source_sheet: str = "RAW TB",
    budget_source_sheet: str = "Budget 26-27",
    strict: bool = True,
    require_budget: bool = True,
) -> dict:
    """Service entry point for POST /v1/phases/mis_wf1_inputs/validate.

    Parses the workbook bytes, runs the 15 structural checks and returns the checks, the geometry
    and the non-blank cells. STATELESS: nothing is written to SQL or to disk here - n8n passes the
    returned cells to mis.usp_wf1_stage_cells.
    """
    import os
    import tempfile

    if not xlsx_bytes:
        raise Wf1InputError("empty request body: the .xlsx bytes are required")
    if xlsx_bytes[:4] != b"PK\x03\x04":
        raise Wf1InputError("the body is not an .xlsx (OOXML) file")

    fd, tmp = tempfile.mkstemp(suffix=".xlsx")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(xlsx_bytes)
        try:
            raw, bud, tabs = read_source_matrices(
                tmp, raw_tb_source_sheet, budget_source_sheet)
        except KeyError as e:
            raise Wf1InputError("expected worksheet not found: %s" % e) from e
        except Exception as e:                                   # a corrupt/unsupported workbook
            raise Wf1InputError("the workbook could not be read: %s: %s"
                                % (type(e).__name__, e)) from e
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass

    res = validate_inputs(raw, bud, tabs, raw_tb_source_sheet, budget_source_sheet,
                          strict_header_labels=strict, require_budget=require_budget)

    cells = []
    for source_code, matrix, max_col in (("RAW_TB", raw, RECON_COL),
                                         ("BUDGET", bud, BUDGET_NUM_LAST_COL)):
        for row_no, row in enumerate(matrix, start=1):
            for col_no, v in enumerate(row[:max_col], start=1):
                if v is None or str(v).strip() == "":
                    continue                                     # absence means blank
                cells.append({"s": source_code, "r": row_no, "c": col_no, "v": str(v)[:400]})

    return {
        "phase": PHASE,
        "validation_ok": res.validation_ok,
        "strict_header_labels": strict,
        "require_budget": require_budget,
        "checks": [
            {"check_order": i, "check_name": c.name, "ok": 1 if c.ok else 0,
             "detail": (c.detail or "")[:400]}
            for i, c in enumerate(res.checks, start=1)
        ],
        "failed": [c.name for c in res.failed],
        "geometry": {
            "raw_last_row": res.raw_last_row,
            "raw_data_rows": res.raw_data_rows,
            "budget_last_row": res.budget_last_row,
            "budget_data_rows": res.budget_data_rows,
        },
        "stats": res.stats,
        "tabs": tabs,
        "cells": cells,
        "cell_count": len(cells),
    }
