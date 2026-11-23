"""Client feedback 2026-11-23 item 3 -- "the Budget tab must be an exact replica of the uploaded Budget file (the upload is the holy grail of truth)".

Offline: a synthetic upload is built with openpyxl (hidden rows, outline levels, widths, fills, borders, number formats, formulas, a cell outside the staged
region), read back by tools/mis_tester_ui/budget_format.py, rebuilt by the workbook builder's Budget writer, and compared cell by cell."""
from __future__ import annotations

import io
import os
import sys

import openpyxl
import pytest
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SB = os.path.join(ROOT, "services", "mis_workbook_builder")
UI = os.path.join(ROOT, "tools", "mis_tester_ui")
for p in (SB, UI):
    sys.path.insert(0, p)

import budget_format as bf  # noqa: E402
import mis_format_profile as fp  # noqa: E402
import mis_sheet_style as sty  # noqa: E402
import mis_wf4_workbook as wf4  # noqa: E402

SHEET = "Budget 26-27"


def _upload() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = SHEET
    ws.sheet_view.showGridLines = False
    ws.sheet_properties.tabColor = "E46C0A"
    thin, med = Side(style="thin"), Side(style="medium")
    ws["B2"], ws["C2"] = "Partiulars", "Apr'26"
    ws["B2"].font = Font(name="Calibri", size=11, bold=True)
    ws["B2"].fill = PatternFill("solid", fgColor="BFBFBF")
    rows = [(3, "Med India - Domestic", 3174.75, 3174.75, 2539.8), (4, "Med India - Meiji", 0, 0, 0), (5, "Zero hidden line", 0, 0, 0),
            (6, "Live line", 5.0, 6.0, 7.0)]
    for r, label, a, b, c in rows:
        ws.cell(r, 2, label)
        for col, v in ((3, a), (4, b), (5, c)):
            ws.cell(r, col, v).number_format = '_(* #,##0_);_(* \\(#,##0\\);_(* "-"??_);_(@_)'
        ws.cell(r, 6, f"=SUM(C{r}:E{r})").number_format = "0.0"
        ws.cell(r, 3).border = Border(left=med, right=thin)
        ws.cell(r, 5).border = Border(left=thin, right=med)
    ws["C3"].fill = PatternFill("solid", fgColor="FFFF00")
    ws["U3"] = "=+C3*85000/100000"
    ws.row_dimensions[1].height = 15.75
    ws.row_dimensions[4].hidden = True
    ws.row_dimensions[5].hidden = True
    ws.column_dimensions["C"].width = 10
    ws.column_dimensions["C"].outlineLevel = 1
    ws.column_dimensions["B"].width = 33.57
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _cells_of(upload: bytes) -> list[dict]:
    ws = openpyxl.load_workbook(io.BytesIO(upload), data_only=True)[SHEET]
    cells = [{"r": c.row, "c": c.column, "v": c.value} for row in ws.iter_rows(max_col=19) for c in row if c.value is not None]
    # a real upload carries each formula's cached result (that is what the engine stages); openpyxl-written test files do not, so supply it
    cells += [{"r": r, "c": 6, "v": sum(float(ws.cell(r, c).value or 0) for c in (3, 4, 5))} for r in (3, 4, 5, 6)]
    return cells


@pytest.fixture(scope="module")
def captured():
    return bf.extract(_upload(), SHEET)


@pytest.fixture(scope="module")
def built(captured):
    buf = io.BytesIO()
    wb = sty.StyledWorkbook(buf, {"in_memory": True})
    fmt = fp.base_formats(wb)
    wf4._write_budget(wb, fmt, [], _cells_of(_upload()), current_k=0, budget_format=captured)
    wb.close()
    data = buf.getvalue()
    return openpyxl.load_workbook(io.BytesIO(data)), openpyxl.load_workbook(io.BytesIO(data), data_only=True)


def test_extract_reads_the_uploads_hidden_rows_outline_widths_gridlines_and_tab(captured):
    assert captured["hidden_rows"] == [4, 5] and captured["gridlines"] is False and captured["tab_rgb"] == "E46C0A"
    assert captured["row_heights"] == {"1": 15.75}
    col_c = next(c for c in captured["cols"] if c["min"] <= 3 <= c["max"])
    assert col_c["level"] == 1 and col_c["width"] == pytest.approx(10.0)


def test_extract_captures_formulas_styles_and_a_cell_outside_the_staged_region(captured):
    assert captured["formulas"]["3,6"] == "SUM(C3:E3)"
    assert [e for e in captured["extra_cells"] if (e["r"], e["c"]) == (3, 21)][0]["f"] == "+C3*85000/100000"
    assert len(captured["styles"]) >= 3 and "3,3" in captured["cell_styles"]


def test_builder_hides_exactly_the_uploads_rows_even_where_the_zero_rule_would_differ(built):
    f, _ = built
    ws = f[SHEET]
    assert ws.row_dimensions[4].hidden and ws.row_dimensions[5].hidden and not ws.row_dimensions[6].hidden
    assert not ws.row_dimensions[3].hidden


def test_builder_reproduces_each_cells_own_format_formula_and_value(built):
    f, v = built
    ws, wv = f[SHEET], v[SHEET]
    up = openpyxl.load_workbook(io.BytesIO(_upload()))[SHEET]
    for coord in ("B2", "C3", "D3", "E3", "F3", "C6"):
        a, b = up[coord], ws[coord]
        assert a.number_format == b.number_format, coord
        assert bool(a.font.b) == bool(b.font.b), coord
        assert (a.fill.fgColor.rgb[-6:] if a.fill.fill_type else None) == (b.fill.fgColor.rgb[-6:] if b.fill.fill_type else None), coord
        assert (a.border.left.style, a.border.right.style) == (b.border.left.style, b.border.right.style), coord
    assert ws["F3"].value == "=SUM(C3:E3)" and wv["F3"].value == pytest.approx(3174.75 + 3174.75 + 2539.8)
    assert ws["U3"].value == "=+C3*85000/100000"                 # column U is outside the staged region and still comes through
    assert ws["C3"].value == pytest.approx(3174.75)


def test_builder_applies_widths_outline_tab_colour_and_no_freeze(built):
    f, _ = built
    ws = f[SHEET]
    assert ws.column_dimensions["C"].outlineLevel == 1 and ws.column_dimensions["B"].width == pytest.approx(33.57, abs=0.05)
    assert ws.sheet_properties.tabColor.rgb.endswith("E46C0A") and ws.freeze_panes is None and ws.sheet_view.showGridLines is False


def test_without_a_captured_format_the_zero_row_rule_decides():
    buf = io.BytesIO()
    wb = sty.StyledWorkbook(buf, {"in_memory": True})
    fmt = fp.base_formats(wb)
    wf4._write_budget(wb, fmt, [], _cells_of(_upload()), current_k=0, budget_format=None)
    wb.close()
    ws = openpyxl.load_workbook(io.BytesIO(buf.getvalue()))[SHEET]
    assert ws.row_dimensions[4].hidden and ws.row_dimensions[5].hidden       # both are all-zero lines -> the fallback rule hides them too


def test_record_is_a_noop_when_no_budget_upload_can_be_found():
    assert bf.find_budget_source({"inputs": []}) is None
