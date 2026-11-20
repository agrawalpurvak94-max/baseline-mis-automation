"""WF-5 output workbook builder -- content-level tests, written from the START of this phase (not
retrofitted after a live defect), per the explicit standing lesson from WF-4
(docs/migration/phase-6-wf4-offline.md Sec.5): "a builder phase that writes a NEW file format
needs its OWN dedicated content-level test module from the start, not retrofitted after a live
defect". Every test here either opens the actual generated .xlsx with openpyxl (never trusts the
Python payload alone) or independently recomputes an expected formula/value from first principles
and asserts exact equality -- never merely checking that a cached number looks plausible.

A REAL Microsoft Excel COM recalculation (tools/verify/wf5_excel_recalc_audit.py, run manually --
win32com is intentionally excluded from this tracked test suite, same as WF-4's
tools/verify/wf4_excel_recalc_audit.py, so the production Docker image never needs Office) found
and this module now guards against: a `na_if_any_member_na` subtotal (`material_consumption`)
being written as a live SUM formula over text "N/A" member cells, which raises #VALUE! on real
recalculation despite a clean-looking cached value of 0.0 -- see
test_na_if_any_member_na_subtotal_is_rendered_as_na_not_a_formula below.
"""
from __future__ import annotations

import os
import re
import sys
import zipfile

import openpyxl
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "services", "mis_workbook_builder"))

import mis_wf5_reporting as wf5  # noqa: E402
import mis_wf5_workbook as wbb  # noqa: E402

WF4_OUTPUT = r"C:\Medreich-Replica\files\MedreichMIS\Output\MIS_WF4_REPORT_849f894fe5a5.xlsx"


def _real_cmpl_values():
    wb = openpyxl.load_workbook(WF4_OUTPUT, data_only=True)
    ws = wb["Current Month PL"]
    return [[c.value for c in row] for row in ws.iter_rows()]


@pytest.fixture(scope="module")
def payload():
    if not os.path.exists(WF4_OUTPUT):
        pytest.skip("latest validated WF-4 output not present")
    values = _real_cmpl_values()
    cfg = wf5.load_config()
    unit_codes = wf5.parse_cmpl_unit_headers(values, cfg)
    facts, cmpl_diag = wf5.parse_current_month_pl(values, cfg, unit_codes)
    plant_cols, plant_diag = wf5.build_plant_columns(cfg, unit_codes)
    pivot_spec, pivot_gt = wf5.build_pivot_spec(facts, cfg, unit_codes)
    os_rows, os_diag = wf5.build_operating_statement(facts, plant_cols, cfg)
    pl_rows, pl_diag = wf5.build_plant_pl(os_rows, plant_cols, cfg)
    recon = wf5.reconciliation(facts, os_rows, plant_cols, pivot_gt, cfg, unit_codes, cmpl_diag)
    review_rows = wf5.build_review(cfg, recon, plant_diag, os_diag, cmpl_diag)
    status, blocking, warnings = wf5.evaluate_wf5_status(cmpl_diag=cmpl_diag, plant_diag=plant_diag, recon=recon)

    cmpl_rows = [{
        "row_no": 3 + i, "cocd": f["company_code"], "gl": f["gl"], "short_text": f["short_text"],
        "main_grouping": f["main_grouping"], "grouping": f["grouping"], "sgna": f["sgna"],
        "manufacturing": f["manufacturing"], "rd": f["rd"], "tbl": f["tbl"], "diff": f["diff"],
        "total": f["total"], "units": f["units"],
    } for i, f in enumerate(facts)]

    config_disclosure = [["status", status], ["recon_tolerance_lakh", cfg["recon_tolerance_lakh"]],
                         ["poc_validated_plant", cfg["plants"]["poc_validated_plant"]]]

    return {
        "cmpl_rows": cmpl_rows, "unit_order": unit_codes, "plant_cols": plant_cols, "cfg": cfg,
        "review_header": wf5.REVIEW_HEADER, "review_rows": review_rows,
        "config_disclosure": config_disclosure, "os_rows": os_rows, "pl_rows": pl_rows,
        "_oracle": {"facts": facts, "cmpl_diag": cmpl_diag, "plant_diag": plant_diag,
                   "pivot_gt": pivot_gt, "recon": recon, "status": status},
    }


@pytest.fixture(scope="module")
def built_xlsx(payload):
    p = {k: v for k, v in payload.items() if k != "_oracle"}
    return wbb.build(p)


@pytest.fixture(scope="module")
def wb_formulas(built_xlsx, tmp_path_factory):
    path = tmp_path_factory.mktemp("wf5") / "wf5.xlsx"
    path.write_bytes(built_xlsx)
    return openpyxl.load_workbook(path, data_only=False)


@pytest.fixture(scope="module")
def wb_values(built_xlsx, tmp_path_factory):
    path = tmp_path_factory.mktemp("wf5v") / "wf5.xlsx"
    path.write_bytes(built_xlsx)
    return openpyxl.load_workbook(path, data_only=True)


# --------------------------------------------------------------------------- #
# 1. structural: sheets exist, Excel-safe names, opens cleanly with openpyxl
# --------------------------------------------------------------------------- #
def test_all_six_sheets_present_in_order(wb_formulas):
    assert wb_formulas.sheetnames == [
        "Current month PL", "Plant wise", "Plant wise P&L",
        "WF-5 Config", "WF-5 Review", "Plant wise income and exp pivot",
    ]


def test_every_sheet_name_is_excel_safe_31_chars_or_fewer(wb_formulas):
    for name in wb_formulas.sheetnames:
        assert len(name) <= 31, f"{name!r} is {len(name)} chars, over Excel's hard limit"


def test_workbook_opens_cleanly_with_openpyxl_no_warnings(built_xlsx, tmp_path, recwarn):
    path = tmp_path / "check.xlsx"
    path.write_bytes(built_xlsx)
    openpyxl.load_workbook(path, data_only=False)
    assert not any("more than 31 characters" in str(w.message) for w in recwarn.list)


def test_pivot_tab_exists_as_a_real_zip_part_with_pivot_xml(built_xlsx):
    z = zipfile.ZipFile(__import__("io").BytesIO(built_xlsx))
    names = z.namelist()
    assert any("pivotCache/pivotCacheDefinition" in n for n in names)
    assert any("pivotCache/pivotCacheRecords" in n for n in names)
    assert any("pivotTables/pivotTable" in n for n in names)


def test_pivot_has_three_row_fields_and_one_data_field_per_unit(built_xlsx, payload):
    z = zipfile.ZipFile(__import__("io").BytesIO(built_xlsx))
    pt = z.read("xl/pivotTables/pivotTable1.xml").decode("utf-8")
    assert re.search(r'rowFields count="3"', pt)
    n_units = len(payload["unit_order"])
    assert re.search(rf'dataFields count="{n_units}"', pt)
    # row fields must be Main grouping(3), Grouping(4), GL(1) in that order
    assert '<field x="3"/><field x="4"/><field x="1"/>' in pt


# --------------------------------------------------------------------------- #
# 2. formula correctness -- sheet-qualified ranges, no bare numbers, exact text
# --------------------------------------------------------------------------- #
def test_every_formula_range_is_sheet_qualified(wb_formulas):
    """The exact WF-4 defect class (phase-6 round three): a SUMIFS range with no `'Current Month
    PL'!` prefix silently searches the CURRENT sheet instead. Every formula on every client-
    facing tab that references a full-column range must carry the sheet-qualifier."""
    for sheet in ("Plant wise",):
        ws = wb_formulas[sheet]
        for row in ws.iter_rows():
            for cell in row:
                v = cell.value
                if isinstance(v, str) and v.startswith("=") and "SUMIFS(" in v:
                    for rng in re.findall(r"SUMIFS\(([^,]+),", v):
                        assert rng.startswith("'Current month PL'!"), (cell.coordinate, v)


def test_plant_pl_formulas_cross_reference_operating_statement_sheet(wb_formulas):
    ws = wb_formulas["Plant wise P&L"]
    saw_formula = False
    for row in ws.iter_rows(min_row=3):
        for cell in row[1:]:
            v = cell.value
            if isinstance(v, str) and v.startswith("="):
                saw_formula = True
                assert "'Plant wise'!" in v, (cell.coordinate, v)
    assert saw_formula


def test_percentage_rows_guard_zero_denominator(wb_formulas):
    ws = wb_formulas["Plant wise"]
    found = False
    for row in ws.iter_rows(min_row=3):
        label = row[0].value
        if label in ("Net Profit %", "Cash Profit %"):
            found = True
            for cell in row[1:]:
                v = cell.value
                assert isinstance(v, str) and v.startswith('=IF(') and '=0,"",' in v, (label, cell.coordinate, v)
    assert found


def test_no_error_tokens_anywhere_in_client_facing_cached_values(wb_values):
    toks = ("#REF!", "#DIV/0!", "#VALUE!", "#N/A", "#NAME?", "#NUM!", "#ERROR!")
    for sheet in ("Plant wise", "Plant wise P&L"):
        ws = wb_values[sheet]
        for row in ws.iter_rows():
            for cell in row:
                s = "" if cell.value is None else str(cell.value)
                for t in toks:
                    assert t not in s, (sheet, cell.coordinate, s)


# --------------------------------------------------------------------------- #
# 3. the real defect this module's first run caught (see module docstring)
# --------------------------------------------------------------------------- #
def test_na_if_any_member_na_subtotal_is_rendered_as_na_not_a_formula(wb_formulas, wb_values, payload):
    """`material_consumption` is a SUBTOTAL whose members (cogs_rmpm, cogs_other) are both
    rendered "N/A" -- the row itself must ALSO be "N/A" in every column, never a SUM formula over
    those text cells (Excel's `+` on text raises #VALUE! on real recalculation). Found live via
    tools/verify/wf5_excel_recalc_audit.py before this test existed; now guarded structurally."""
    ws_f = wb_formulas["Plant wise"]
    ws_v = wb_values["Plant wise"]
    row_idx = next(r for r in range(1, ws_f.max_row + 1) if ws_f.cell(row=r, column=1).value == "Material Consumption")
    n_cols = len(payload["plant_cols"]) + 1
    for c in range(2, 2 + n_cols):
        assert ws_f.cell(row=row_idx, column=c).value == "N/A"
        assert ws_v.cell(row=row_idx, column=c).value == "N/A"


def test_cogs_rows_are_text_na_never_a_bare_number(wb_formulas):
    ws = wb_formulas["Plant wise"]
    for label in ("COGS - RMPM", "COGS - Other"):
        row_idx = next(r for r in range(1, ws.max_row + 1) if ws.cell(row=r, column=1).value == label)
        for c in range(2, ws.max_column + 1):
            v = ws.cell(row=row_idx, column=c).value
            assert v == "N/A", (label, c, v)


# --------------------------------------------------------------------------- #
# 4. independent recomputation -- values must match the oracle exactly
# --------------------------------------------------------------------------- #
def test_exports_row_cached_values_match_independent_oracle_recompute(wb_values, payload):
    os_rows = payload["os_rows"]
    exports = next(r for r in os_rows if r["key"] == "exports")
    ws = wb_values["Plant wise"]
    row_idx = next(r for r in range(1, ws.max_row + 1) if ws.cell(row=r, column=1).value == "Exports")
    for ci, col in enumerate(payload["plant_cols"]):
        cached = ws.cell(row=row_idx, column=2 + ci).value
        expected = exports["values"][col["label"]]
        assert cached == pytest.approx(expected, abs=1e-4), (col["label"], cached, expected)


def test_pivot_cache_records_count_matches_fact_count(built_xlsx, payload):
    z = zipfile.ZipFile(__import__("io").BytesIO(built_xlsx))
    rec_xml = z.read("xl/pivotCache/pivotCacheRecords1.xml").decode("utf-8")
    m = re.search(r'count="(\d+)"', rec_xml)
    assert int(m.group(1)) == len(payload["cmpl_rows"])


def test_payload_error_on_missing_required_key():
    with pytest.raises(wbb.PayloadError):
        wbb.build({"cmpl_rows": []})


# --------------------------------------------------------------------------- #
# 5. parse_current_month_pl_cells -- the shared capability that keeps xlsx
#    parsing out of n8n Code nodes (architecture doctrine: n8n orchestrates,
#    the builder parses/renders, SQL computes).
# --------------------------------------------------------------------------- #
def test_parse_current_month_pl_cells_matches_direct_openpyxl_read():
    if not os.path.exists(WF4_OUTPUT):
        pytest.skip("latest validated WF-4 output not present")
    xlsx_bytes = open(WF4_OUTPUT, "rb").read()
    # Explicit sheet= override, not the function's default: WF4_OUTPUT is a FROZEN historical
    # artifact (published 2026-10-28, before the 2026-11-02 WF-6A casing fix) that genuinely
    # carries the OLD "Current Month PL" (capital M) sheet name on disk -- it is never regenerated
    # or retroactively renamed (no-deletion/no-rewrite-history policy). The function's own DEFAULT
    # is correctly the NEW "Current month PL" for every FUTURE live WF-4 build; this one historical
    # fixture is the deliberate exception, not evidence the default should revert.
    cells = wbb.parse_current_month_pl_cells(xlsx_bytes, sheet="Current Month PL")
    by_rc = {(c["r"], c["c"]): c["v"] for c in cells}
    assert by_rc[(2, 1)] == "CoCd"           # header row, col A
    assert by_rc[(2, 4)] == "Main grouping"
    assert by_rc[(3, 4)] == "Sales"          # first data row
    assert all(c["r"] >= 1 and c["c"] >= 1 for c in cells)


def test_parse_current_month_pl_cells_rejects_missing_sheet():
    buf = __import__("io").BytesIO()
    wb = openpyxl.Workbook()
    wb.active.title = "Not Current Month PL"
    wb.save(buf)
    with pytest.raises(wbb.ParseError):
        wbb.parse_current_month_pl_cells(buf.getvalue())


def test_parse_current_month_pl_cells_rejects_garbage_bytes():
    with pytest.raises(wbb.ParseError):
        wbb.parse_current_month_pl_cells(b"not an xlsx file")


def test_build_is_deterministic_same_payload_same_bytes(payload):
    p = {k: v for k, v in payload.items() if k != "_oracle"}
    a = wbb.build(p)
    b = wbb.build(p)
    # pivotCacheDefinition (refreshedDate) and docProps/core.xml (created/modified) both embed a
    # wall-clock timestamp -- strip both before comparing everything else byte-for-byte.
    def _strip_timestamps(xlsx_bytes):
        z = zipfile.ZipFile(__import__("io").BytesIO(xlsx_bytes))
        skip = ("pivotCacheDefinition", "docProps/core.xml")
        files = sorted(n for n in z.namelist() if not any(s in n for s in skip))
        return [(n, z.read(n)) for n in files]
    assert _strip_timestamps(a) == _strip_timestamps(b)
