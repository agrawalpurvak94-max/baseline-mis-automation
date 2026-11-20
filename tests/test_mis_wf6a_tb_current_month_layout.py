"""Layout / presentation pins for `TB Current month ` (services/mis_workbook_builder/
mis_wf6a_tb_current_month.py), added 2026-11-18 after the customer-feedback reconciliation.

What went wrong before: the sheet's *values* were always right (every GL once, cached == RAW TB,
J = G+H-I), but it had never been compared to the customer's own sheet. It shipped with no
Responsible/Nature/CoCd columns (Nature was a static string in column AC), SAP-less header labels,
4-decimal accounting formats in 11-character columns (so Excel showed `#####`), Calibri/Arial Narrow
styling, gridlines on, no control totals and no per-row unit-split check. These tests pin the
corrected structure against the reference workbook (`Trial - 2.xlsx`, sheet `TB Current month `).
Offline; the behavioural check (open -> recalc -> save -> reopen in real Excel) is
tools/verify/wf6a_tb_current_month_excel_recalc_audit.py plus the TB-sheet probe recorded in
docs/migration/customer-mis-feedback-reconciliation.md Sec.14.
"""
from __future__ import annotations

import io
import os
import sys

import openpyxl
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "services", "mis_workbook_builder"))

import mis_wf6a_tb_current_month as tbcm  # noqa: E402

UNITS15 = [str(c) for c in (1410, 1120, 1130, 1150, 1460, 1700, 1715, 1799, 1000, 1010, 1900, 1910, 1170, 1180, 1510)]


def _payload(n_units: int = 15):
    units = UNITS15[:n_units]
    unit_vals = {str(i + 1): float(10 * (i + 1)) for i in range(n_units)}
    total = sum(unit_vals.values())
    raw = [
        {"row_no": 6, "gl": 1000000, "short_text": "BS GL", "crcy": "INR", "bal": -401556140.0,
         "debit": 0.0, "credit": 0.0, "units": {}},
        {"row_no": 7, "gl": 3101100, "short_text": "PL GL", "crcy": "INR", "bal": 0.0,
         "debit": 1000.0 + total, "credit": 1000.0, "units": unit_vals},
    ]
    tb = [dict(r, gl_class=("BS" if r["gl"] < 2999999 else "PL")) for r in raw]
    return {"raw_rows": raw, "tb_rows": tb, "unit_order": units}


def _load(payload):
    data = tbcm.build(payload)
    return (openpyxl.load_workbook(io.BytesIO(data))[tbcm.TB_CURRENT_MONTH_SHEET],
            openpyxl.load_workbook(io.BytesIO(data), data_only=True)[tbcm.TB_CURRENT_MONTH_SHEET])


class TestHeadersAndColumns:
    def test_header_labels_follow_the_customers_sheet(self):
        ws, _ = _load(_payload())
        got = [ws.cell(row=5, column=c).value for c in range(1, 11)]
        assert got == ["Responsible", "Nature", "CoCd", "G/L acct", "Short Text", "Crcy",
                       "Balance Carryforward", "Debit rept.period", "Credit report per.", "Accumulated balance"]

    def test_unit_codes_sit_at_L_to_Z_with_K_as_spacer(self):
        ws, _ = _load(_payload())
        assert ws["K5"].value is None
        assert [ws.cell(row=5, column=12 + i).value for i in range(15)] == [int(c) for c in UNITS15]
        assert ws["L5"].value == 1410 and ws["Z5"].value == 1510
        assert ws["AA5"].value is None            # reference leaves the check column unlabelled (a note explains it)
        assert ws["AA5"].comment is not None

    def test_nothing_is_left_in_the_old_far_right_disclosure_column(self):
        ws, _ = _load(_payload())
        assert ws.max_column == 27                # A..AA, no AC "Nature (disclosure only)"
        for row in ws.iter_rows():
            for c in row:
                assert c.value != "Nature (disclosure only)"

    def test_responsible_is_blank_and_explained_not_invented(self):
        ws, _ = _load(_payload())
        assert ws["A6"].value is None and ws["A7"].value is None
        assert "not part of the" in ws["A5"].comment.text

    def test_cocd_is_1000(self):
        ws, _ = _load(_payload())
        assert ws["C6"].value == 1000 and ws["C7"].value == 1000


class TestFormulas:
    def test_nature_is_a_live_formula_with_the_cached_class(self):
        ws, wv = _load(_payload())
        assert ws["B6"].value == '=IF($D6<2999999,"BS","PL")'
        assert ws["B7"].value == '=IF($D7<2999999,"BS","PL")'
        assert (wv["B6"].value, wv["B7"].value) == ("BS", "PL")

    def test_gl_2999999_boundary_matches_the_settled_rule(self):
        # CLAUDE.md Sec.3: gl < 2999999 -> BS, else PL (so 2999999 itself is PL)
        assert tbcm.GL_BS_PL_BOUNDARY == 2999999

    def test_balance_still_g_plus_h_minus_i_and_is_column_J(self):
        ws, wv = _load(_payload())
        assert ws["J6"].value == "=$G6+$H6-$I6"
        assert wv["J6"].value == pytest.approx(-401556140.0)
        assert tbcm.TBCM_BAL_COL_IDX == 9         # PL /BS VLOOKUP '$D:$J', offset 7, depends on this

    def test_unit_vlookups_still_read_raw_tb_columns_N_onward(self):
        ws, _ = _load(_payload())
        assert "'RAW TB'!$D$6:$N$1048576,11,FALSE" in ws["L7"].value
        assert "'RAW TB'!$D$6:$AB$1048576,25,FALSE" in ws["Z7"].value

    def test_unit_split_check_formula_and_cached_value(self):
        ws, wv = _load(_payload())
        assert ws["AA7"].value == '=IF($B7="BS",0,(SUM(L7:Z7)-$J7))'
        assert wv["AA6"].value == 0 and wv["AA7"].value == pytest.approx(0.0)

    def test_control_totals_in_rows_2_and_3(self):
        ws, wv = _load(_payload())
        assert ws["G3"].value == "=SUM(G6:G7)" and ws["H3"].value == "=SUM(H6:H7)" and ws["I3"].value == "=SUM(I6:I7)"
        assert ws["J3"].value == "=SUBTOTAL(9,J6:J7)"
        assert ws["AA2"].value == "=SUM(AA6:AA7)"
        assert wv["H3"].value == pytest.approx(2200.0)            # 1000 + 1200 (sum of the 15 unit amounts)
        assert wv["J3"].value == pytest.approx(-401556140.0 + 1200.0)


def _width(ws, letter: str) -> float:
    """openpyxl groups equal-width neighbours into one <col min max>; look the letter up by range."""
    from openpyxl.utils import column_index_from_string as ci
    n = ci(letter)
    for d in ws.column_dimensions.values():
        if d.min is not None and d.min <= n <= d.max:
            return d.width
    return ws.sheet_format.defaultColWidth or 8.43


class TestPresentation:
    def test_no_amount_is_left_in_general_format_so_no_scientific_notation(self):
        ws, _ = _load(_payload())
        for col in list(range(7, 11)) + list(range(12, 28)):
            for row in (6, 7):
                assert ws.cell(row=row, column=col).number_format != "General", (row, col)

    def test_amounts_display_whole_inr_not_four_decimals(self):
        ws, _ = _load(_payload())
        for ref in ("G6", "H6", "I6", "J6"):
            nf = ws[ref].number_format
            assert "0.0000" not in nf and "#,##0_" in nf and "\\(" in nf, (ref, nf)
        assert ws["L7"].number_format == "#,##0.00"
        assert ws["AA7"].number_format.startswith("_(* #,##0.00_")

    def test_widest_balance_fits_its_column_at_the_displayed_format(self):
        """The old sheet showed `#####`: 4-dp figures up to 19 characters in an 11-wide column."""
        ws, _ = _load(_payload())
        widest = len(f"{16945189045.35:,.0f}") + 3        # real July max |J|, plus accounting padding/parentheses
        for letter in "GHIJ":
            assert _width(ws, letter) >= widest, letter

    def test_reference_widths_gridlines_and_header_height(self):
        ws, _ = _load(_payload())
        assert ws.sheet_view.showGridLines is False
        assert _width(ws, "G") == pytest.approx(23.44140625, abs=0.02)
        assert _width(ws, "H") == pytest.approx(18.5546875, abs=0.02) and _width(ws, "I") == pytest.approx(18.5546875, abs=0.02)
        assert _width(ws, "J") == pytest.approx(19.44140625, abs=0.02)
        assert _width(ws, "L") == pytest.approx(17.44140625, abs=0.02) and _width(ws, "AA") == pytest.approx(19.44140625, abs=0.02)
        assert ws.row_dimensions[5].height == pytest.approx(26.4, abs=0.1)

    def test_fonts_and_fills_follow_the_reference(self):
        ws, _ = _load(_payload())
        assert (ws["D6"].font.name, ws["D6"].font.sz) == ("Arial", 10)
        assert ws["D5"].font.b is True and ws["G5"].font.b is not True       # reference header boldness, cell by cell
        assert ws["D6"].fill.fill_type == "solid"
        assert ws["G3"].fill.fgColor.rgb in ("FFFF0000", "00FF0000")         # control totals are red in the reference
        assert ws["D5"].fill.fgColor.rgb != ws["D6"].fill.fgColor.rgb        # header tint differs from body tint

    def test_works_with_fewer_units_check_column_moves_with_them(self):
        ws, _ = _load(_payload(n_units=3))
        assert ws["O5"].value is None and ws["O5"].comment is not None        # L,M,N units; check column O
        assert ws["O7"].value == '=IF($B7="BS",0,(SUM(L7:N7)-$J7))'


class TestUnitLabelsElsewhere:
    def test_pl_and_bs_amount_headers_do_not_claim_lakh(self):
        """PL/BS amounts are whole INR (Equity Share Capital -401,556,140), not lakh."""
        import xlsxwriter
        import mis_format_profile as fp
        import mis_wf6a_pl_bs as plbs
        buf = io.BytesIO()
        wb = xlsxwriter.Workbook(buf, {"in_memory": True})
        fmt = fp.base_formats(wb)
        plbs._write_pl(wb, fmt, [{"gl": 3101100, "short_text": "x", "main_grouping": "Sales",
                                  "grouping_name": "Domestic", "mapped": True, "expected_balance": 1.0}])
        plbs._write_bs(wb, fmt, [{"gl": 1100000, "short_text": "x", "responsible": "r", "schedule_name": "",
                                  "mis_format": "F", "mapping_name": "M", "mapped": True, "expected_balance": 1.0}])
        wb.close()
        w = openpyxl.load_workbook(io.BytesIO(buf.getvalue()))
        assert "lakh" not in str(w["PL "]["F5"].value).lower() and "INR" in w["PL "]["F5"].value
        assert "lakh" not in w["BS "]["H5"].comment.text.lower().replace("not lakh", "")


class TestWidthFollowsTheData:
    def test_a_unit_amount_larger_than_the_reference_width_widens_its_column(self):
        """Regression for `V268`/`V269` of the July file: +/-16,417,486,598.63 rendered `#####` in a
        15.43-wide unit column (reference width, sized for a smaller dataset). Reference widths are
        a minimum; the column must grow to fit the real figure."""
        p = _payload()
        p["raw_rows"][1]["units"]["9"] = 16417486598.63        # unit 9 = code 1000 -> column T
        p["tb_rows"][1]["units"]["9"] = 16417486598.63
        ws, _ = _load(p)
        needed = len(f"{16417486598.63:,.2f}") + 2
        assert _width(ws, "T") >= needed
        assert _width(ws, "T") > 17.44141            # the reference width for T would have been too narrow

    def test_reference_width_is_kept_when_the_data_is_small(self):
        ws, _ = _load(_payload())
        assert _width(ws, "T") == pytest.approx(17.44140625, abs=0.02)

    def test_control_row_sums_get_room_too(self):
        p = _payload()
        p["raw_rows"][0]["bal"] = 9.9e10
        p["tb_rows"][0]["bal"] = 9.9e10
        ws, wv = _load(p)
        assert wv["G3"].value == pytest.approx(9.9e10)
        assert _width(ws, "G") >= len(f"{9.9e10:,.0f}") + 3
