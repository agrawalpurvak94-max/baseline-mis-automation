"""Customer feedback round 2 (2026-11-18): RAW TB columns J-M, Current month PL formatting + Short Text, the Budget tab as a
verbatim copy of the upload, PL USD row positions, monthly PL / BS columns, BS PL Format block layout, Mapping layout.

Offline only: these build sheets with the production writers and read them back with openpyxl. Real-Excel proof of the same
behaviour lives in tools/verify (see docs/migration/customer-mis-feedback-reconciliation.md section 16)."""
import io
import os
import sys

import openpyxl
import pytest
import xlsxwriter

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "services", "mis_workbook_builder"))
import mis_format_profile as fmtprofile            # noqa: E402
import mis_sheet_style as sheetstyle               # noqa: E402
import mis_wf4_workbook as wf4                     # noqa: E402
import mis_wf6a_pl_bs as plbs                      # noqa: E402
import mis_wf6a_pl_statements as stm               # noqa: E402


def _wb():
    buf = io.BytesIO()
    wb = sheetstyle.StyledWorkbook(buf, {"in_memory": True, "strings_to_numbers": False, "strings_to_formulas": False})
    return buf, wb, fmtprofile.base_formats(wb)


def _load(buf):
    return openpyxl.load_workbook(io.BytesIO(buf.getvalue()))


RAW = [
    {"row_no": 6, "gl": 1100000, "short_text": "Equity Share Capital", "crcy": "INR", "bal": -100.0, "debit": 10.0, "credit": 5.0, "units": {}},
    {"row_no": 7, "gl": 3101100, "short_text": "Sales Revenue : Dom", "crcy": "INR", "bal": -50.0, "debit": 0.0, "credit": 20.0,
     "units": {"1": -20.0}},
]


class TestRawTbCustomerColumns:
    def test_columns_b_to_m_follow_the_clients_raw_tb(self):
        buf, wb, fmt = _wb()
        wf4._write_raw_tb(wb, fmt, RAW, ["1410"])
        wb.close()
        ws = _load(buf)["RAW TB"]
        assert [ws.cell(5, c).value for c in range(2, 14)] == [
            "Nature", "CoCd", "G/L acct", "Short Text", "Crcy", "Balance Carryforward", "Debit rept.period", "Credit report per.",
            "Accumulated balance", "Total ", "Total from TB Current month", "Differnce "]
        assert ws["N5"].value == 1410
        assert ws["B6"].value == '=IF(D6<2999999,"BS","PL")' and ws["B7"].value == '=IF(D7<2999999,"BS","PL")'
        assert ws["C6"].value == 1000 and ws["D6"].value == 1100000
        assert ws["J6"].value == pytest.approx(-100.0 + 10.0 - 5.0)         # accumulated balance = carry-forward + debit - credit
        assert ws["K6"].value == "=+G6+H6-I6" and ws["L6"].value == "=+G6+H6-I6" and ws["M6"].value == "=J6-K6"

    def test_row3_carries_the_control_totals(self):
        buf, wb, fmt = _wb()
        wf4._write_raw_tb(wb, fmt, RAW, ["1410"])
        wb.close()
        ws = _load(buf)["RAW TB"]
        assert ws["E3"].value.strip() == "TRIAL BALANCE"
        for col in "GHIJKLM":
            assert ws[f"{col}3"].value == f"=SUM({col}6:{col}7)"


class TestCurrentMonthPlFormatting:
    FACTS = [{"gl": 3101100, "cocd": "1000", "short_text": "", "op_main": "Sales", "op_mapping": "Domestic", "sgna": 0.0,
              "manufacturing": 0.0, "rd": 0.0, "tbl": 1.0, "diff": 0.0, "total": 1.0, "units": {"1410": 1.0}}] * 3

    def test_header_style_is_on_the_header_row_and_data_style_on_the_data_rows(self):
        """Feedback #1: the reference anchors (header row 5) put the HEADER style on the first data row and left rows 3-4
        unstyled. The writer's own header row (2) must carry the header style and every data row the data style."""
        buf, wb, fmt = _wb()
        wf4._write_current_month_pl(wb, fmt, self.FACTS, ["1410"], RAW)
        wb.close()
        ws = _load(buf)["Current month PL"]
        hdr_fill = ws["A2"].fill.fgColor.rgb
        data_fills = {ws[f"A{r}"].fill.fgColor.rgb for r in (3, 4, 5)}
        assert len(data_fills) == 1, data_fills                       # rows 3, 4, 5 all share ONE data style
        assert hdr_fill != next(iter(data_fills))                     # and it differs from the header's
        assert {ws[f"A{r}"].font.sz for r in (3, 4, 5)} == {10.0}     # no 12-pt header font leaking onto a data row
        assert {ws[f"I{r}"].number_format for r in (3, 4, 5)} == {ws["I3"].number_format}

    def test_short_text_comes_from_the_raw_tb(self):
        buf, wb, fmt = _wb()
        wf4._write_current_month_pl(wb, fmt, self.FACTS[:1], ["1410"], RAW)
        wb.close()
        assert _load(buf)["Current month PL"]["C3"].value == "Sales Revenue : Dom"


class TestBudgetIsAVerbatimCopy:
    CELLS = [{"r": 1, "c": 2, "v": "Med Ltd"}, {"r": 2, "c": 2, "v": "Partiulars"}, {"r": 2, "c": 3, "v": "Apr'26"},
             {"r": 3, "c": 2, "v": "Med India - Domestic"}, {"r": 3, "c": 3, "v": "529.125"}, {"r": 3, "c": 6, "v": "1481.55"}]

    def test_labels_and_figures_land_at_the_uploaded_positions(self):
        buf, wb, fmt = _wb()
        wf4._write_budget(wb, fmt, [], self.CELLS)
        wb.close()
        ws = _load(buf)["Budget 26-27"]
        assert ws["B1"].value == "Med Ltd" and ws["B2"].value == "Partiulars" and ws["C2"].value == "Apr'26"
        assert ws["B3"].value == "Med India - Domestic"                 # the label the old payload dropped
        assert ws["C3"].value == 529.125 and ws["F3"].value == 1481.55  # numbers stay numbers, nothing recomputed


class TestPlUsdRowPositions:
    def test_usd_rows_below_the_gap_sit_one_row_above_their_inr_twin(self):
        # reference PL USD has no spacer before R & D: INR 52 -> USD 51 ... INR 82 -> USD 81
        assert [stm.usd_row(r) for r in (6, 50, 51, 52, 56, 61, 82)] == [6, 50, 51, 51, 55, 60, 81]


PL_ROWS = [{"gl": 3101100, "short_text": "Sales", "main_grouping": "Sales", "grouping_name": "Domestic", "mapped": True,
            "expected_balance": -300.0},
           {"gl": 3111100, "short_text": "Exports", "main_grouping": "Sales", "grouping_name": "Exports", "mapped": True,
            "expected_balance": -90.0}]
HIST = {"2026-04": {3101100: -100.0, 3111100: -30.0}, "2026-05": {3101100: -180.0, 3111100: -60.0}}


class TestMonthlyPlAndBs:
    def test_fiscal_year_months_and_bs_header(self):
        m = plbs.fiscal_year_months("2026-07")
        assert m[0] == "2026-04" and m[3] == "2026-07" and m[-1] == "2027-03" and len(m) == 12
        assert plbs.fiscal_year_months("2027-02")[0] == "2026-04"
        assert plbs.bs_month_header("2026-07") == "Jul-26"

    def test_pl_mtd_columns_derive_months_by_difference(self):
        buf, wb, fmt = _wb()
        plbs._write_pl(wb, fmt, PL_ROWS, monthly={"current": "2026-07", "gl_history": HIST})
        wb.close()
        ws = _load(buf)["PL "]
        assert ws["F5"].value == "YTD July 26"
        assert [ws.cell(5, c).value for c in range(7, 19)][:4] == ["MTD Apr 26", "MTD May 26", "MTD June 26", "MTD July 26"]
        assert ws["G6"].value == pytest.approx(-100.0)                 # April = its own cumulative
        assert ws["H6"].value == pytest.approx(-80.0)                  # May = May cumulative less April
        assert ws["I6"].value == "N/A"                                 # June never ran: N/A, never 0
        assert ws["J6"].value == '=IF(COUNT(G6:I6)=3,F6-SUM(G6:I6),"N/A")'   # current month = balancing figure, guarded
        assert ws["K6"].value is None                                  # future months stay empty
        assert ws["F2"].value.startswith("=SUMIF(") and ws["F3"].value == "=SUM(F6:F7)" and ws["F4"].value == "=F2-F3"

    def test_pl_without_history_keeps_the_single_ytd_column(self):
        buf, wb, fmt = _wb()
        plbs._write_pl(wb, fmt, PL_ROWS)
        wb.close()
        ws = _load(buf)["PL "]
        assert ws["F5"].value.startswith("Actual YTD") and ws["G5"].value is None

    def test_bs_columns_follow_the_customer_order_with_one_column_per_month(self):
        buf, wb, fmt = _wb()
        rows = [{"gl": 1100000, "short_text": "Equity", "responsible": "Bharat", "schedule_name": "", "mis_format": "Equity Share Capital",
                 "mapping_name": "Equity Share Capital", "mapped": True, "expected_balance": -400.0}]
        plbs._write_bs(wb, fmt, rows, monthly={"current": "2026-07", "gl_history": {"2026-04": {1100000: -401.0}, "2026-05": {}}})
        wb.close()
        ws = _load(buf)["BS "]
        assert [ws.cell(5, c).value for c in range(1, 12)] == ["CoCd", "G/L acct", "Responsible", "Schedule", "Short Text", "MIS format",
                                                              "Mapping name", "Apr-26", "May-26", "Jun-26", "Jul-26"]
        assert ws["C6"].value == "Bharat" and ws["E6"].value == "Equity"
        assert ws["H6"].value == pytest.approx(-401.0)                 # April's stored balance
        assert ws["I6"].value == pytest.approx(0.0)                    # May ran, this GL had no balance
        assert ws["J6"].value == "N/A"                                 # June has no stored run
        assert ws["K6"].value.startswith("=IFERROR(VLOOKUP($B6,")      # the current month is live


class TestBsPlFormatBlocks:
    def test_month_blocks_start_at_column_d_usd_then_inr_with_a_spacer(self):
        import mis_wf5_bs_pl_format as bspl
        buf, wb, fmt = _wb()
        defs = {"direct_sales_inr": {"row_type": "DETAIL", "line_key": "direct_sales_inr"}}
        bspl._write_bs_pl_format(wb, fmt, defs, {}, [], [], "A62:B81", monthly_history={}, fiscal_year_periods=["2026-04", "2026-05"],
                                 current_period="2026-05", bs_monthly_history={}, rate_by_period={})
        wb.close()
        ws = _load(buf)["BS PL Format"]
        assert (ws["D2"].value, ws["D3"].value, ws["E3"].value) == ("April '26", "USD'K", "INR'lakh")
        assert (ws["G2"].value, ws["G3"].value, ws["H3"].value) == ("May '26", "USD'K", "INR'lakh")


# ---------------------------------------------------------------------------------------------------------
# Round 3 (2026-11-18): Plant wise / Plant wise P&L / Plant wise income and exp pivot in the customer's layout
# ---------------------------------------------------------------------------------------------------------
import json                                        # noqa: E402
import mis_wf6a_manual_entries as manual           # noqa: E402
import mis_wf6a_plant_sheets as plant              # noqa: E402

CFG = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "services", "mis_workbook_builder",
                                  "wf5_report_config.json"), encoding="utf-8"))
UNITS = ["1410", "1120", "1130", "1150", "1460", "1700", "1715", "1799", "1000", "1010", "1900", "1910", "1170", "1180", "1510"]


def _facts():
    def f(gl, main, grp, **u):
        return {"gl": gl, "cocd": "1000", "short_text": f"GL{gl}", "op_main": main, "op_mapping": grp, "sgna": 0.0, "manufacturing": 0.0,
                "rd": 0.0, "tbl": 0.0, "diff": 0.0, "total": 0.0, "units": {c: float(u.get("u" + c, 0.0)) for c in UNITS}}
    return [f(3111100, "Sales", "Exports", u1410=-914.0, u1170=-10592.0, u1000=-5.0, u1010=-3.0),
            f(3101100, "Sales", "Domestic", u1410=-3905.0),
            f(5000001, "Expenses", "Manpower Cost", u1410=956.0, u1120=1.5, u1000=100.0, u1900=20.0),
            f(6000001, "Depreciation", "Depreciation", u1410=82.0, u1170=700.0),
            f(7000001, "Cogs", "Contra", u1410=11.0)]


def _plan():
    return manual.plan({"poc_hardcodes": {}, "pl_inr_line_defs": [], "pl_inr_current_period": "2026-07",
                        "pl_inr_fiscal_year_periods": ["2026-07"], "pl_usd_rate_history": {}, "pl_usd_current_rate": None},
                       plant.LABELS)


def _plant_wb(me_plan=None):
    buf, wb, fmt = _wb()
    refs = {k: v for k, v in (me_plan or {"refs": {}})["refs"].items() if isinstance(k, tuple)} or None
    ws_pl = wb.add_worksheet(plant.PL_SHEET)
    ws_pw = wb.add_worksheet(plant.PW_SHEET)
    plant.write_pivot_base(wb)
    pw = plant.write_plant_wise(wb, fmt, CFG, UNITS, _facts(), "2026-07", refs, ws=ws_pw)
    plant.write_plant_wise_pl(wb, fmt, "2026-07", pw, refs, ws=ws_pl)
    wb.close()
    return _load(buf), openpyxl.load_workbook(io.BytesIO(buf.getvalue()), data_only=True), pw


class TestPlantSheetsCustomerLayout:
    def test_plant_wise_has_the_eleven_reference_columns_and_rows(self):
        wbf, wbv, _ = _plant_wb()
        ws = wbf["Plant wise"]
        assert [ws.cell(4, c).value for c in range(3, 15)] == ["Unit-1", "Unit-2", "Unit-3", "Unit-5", "Unit-6", "R & D", "Unit-7",
                                                              "Unit-8", "Unit-4", "SC", "CO", "Total"]
        assert ws["B3"].value == "OPERATING STATEMENT FOR April 2026 to July 2026" and ws["N3"].value == "INR Lakhs"
        labels = {r: ws.cell(r, 2).value for r in (6, 7, 10, 12, 15, 16, 17, 23, 24, 25, 26, 28, 29, 35, 36, 39, 41, 43, 44)}
        assert labels[16] == "Exports" and labels[24] == "RM PM" and labels[26] == "Material Consumption" and labels[36] == "Sub-total"
        assert labels[44].strip() == "Cash profit" and labels[15] == "Sales" and labels[28] == "Manufacturing Expenses:"

    def test_values_are_live_sumifs_with_the_right_sign_and_membership(self):
        wbf, wbv, _ = _plant_wb()
        f, v = wbf["Plant wise"], wbv["Plant wise"]
        assert f["C16"].value.startswith("=-(") and "SUMIFS(" in f["C16"].value and "'Current month PL'!" in f["C16"].value
        assert v["C16"].value == pytest.approx(914.0)                           # Unit-1 exports, sign flipped to income
        assert v["I16"].value == pytest.approx(10592.0)                         # Unit-7 = 1170
        assert v["M16"].value == pytest.approx(8.0)                             # CO = 1000 + 1010 + 1900 + 1910
        assert v["D29"].value == pytest.approx(1.5)                             # Unit-2 = 1120 (a dormant unit, its own column now)
        # OBR-14 / PWA-5 (client feedback 2026-11-24, item 3): the client's own reference workbook hard-zeroes the CO
        # column on every Manufacturing-expense row ("=(...)*0", confirmed from its own formula bar) -- CO's real GL
        # spend here (100.0 + 20.0 = 120.0) is deliberately NOT shown, matching the client, not the raw GL fold.
        assert f["M29"].value == "=0"
        assert v["M29"].value == pytest.approx(0.0)
        assert f["N16"].value == "=SUM(C16:M16)"
        assert v["C23"].value == pytest.approx(914.0 + 3905.0)

    def test_unsourced_rows_are_na_never_zero(self):
        _, wbv, _ = _plant_wb()
        v = wbv["Plant wise"]
        for r in (8, 9, 18, 24, 25, 26):
            assert v[f"C{r}"].value == "N/A" and v[f"N{r}"].value == "N/A", r
        assert v["C10"].value == "N/A" and v["C12"].value == "N/A"              # consumption / margin need COGS

    def test_total_expenses_follow_the_reference_definition_once_cogs_is_entered(self):
        wbf, wbv, _ = _plant_wb()
        assert wbf["Plant wise"]["C41"].value == "=C36+C39+IF(ISNUMBER(C26),C26,0)"
        assert wbv["Plant wise"]["C41"].value == pytest.approx(956.0 + 82.0)    # COGS N/A -> excluded, as before
        assert wbf["Plant wise"]["C43"].value == "=C23-C41" and wbf["Plant wise"]["C44"].value == "=C43+C39"

    def test_plant_wise_pl_columns_and_japan_carve_out(self):
        plan = _plan()
        assert ("japan", "exports") in plan["refs"] and ("japan", "cogs_rmpm") in plan["refs"]       # blank yellow inputs
        wbf, wbv, _ = _plant_wb(plan)
        f, v = wbf["Plant wise P&L"], wbv["Plant wise P&L"]
        assert [f.cell(5, c).value for c in (3, 4, 5, 7, 8, 9, 10, 11, 12)] == ["Unit-1", "Unit-3", "Unit-7", "Unit-8", "Unit-4", "SC",
                                                                              "Warehouse", "R & D", "Total"]
        assert (f["E14"].value, f["F14"].value) == ("Non-Japan", "Japan")
        assert f["C18"].value == "='Plant wise'!C16" and f["D18"].value == "='Plant wise'!E16"      # Unit-3 <- Plant wise E
        assert f["J18"].value == "='Plant wise'!M16" and f["K18"].value == "='Plant wise'!H16"      # Warehouse <- CO, R & D <- H
        assert f["F18"].value.startswith("=N('Manual Entries'!")                                     # Japan carve-out is an input
        assert "-F18" in f["E18"].value                                                              # Non-Japan = Unit-7 less Japan
        assert v["E18"].value == pytest.approx(10592.0) and v["F18"].value == 0
        assert f["L18"].value == "=SUM(C18:K18)"
        assert v["C53"].value == "N/A" and v["C55"].value == "N/A"                                   # Qty / CCPC: no source

    def test_six_pivots_in_the_reference_order_with_their_page_filters(self):
        facts = [{"gl": f["gl"], "cocd": "1000", "short_text": f["short_text"], "main_grouping": f["op_main"], "grouping": f["op_mapping"],
                  "sgna": 0.0, "manufacturing": 0.0, "rd": 0.0, "tbl": 0.0, "diff": 0.0, "total": 0.0, "units": f["units"]}
                 for f in _facts()]
        pv = plant.compute_plant_pivots(facts, UNITS, 8)
        assert [p["name"] for p in pv] == ["PT_Plant1", "PT_Plant2", "PT_Plant3", "PT_Plant4", "PT_Plant5", "PT_Plant6"]
        assert [len(p["data"]) for p in pv] == [15, 15, 1, 15, 15, 16]       # 15 profit centres (+ Manufacturing on the last)
        assert [p["page"] for p in pv] == [[3], [3], [3, 4], [3], [3], [5, 7, 3]]
        assert pv[0]["visible"][3] == {"Non Operational Income ", "Sales"} and pv[1]["visible"][3] == {"Cogs"}
        assert pv[3]["visible"][3] == {"Expenses"} and pv[4]["visible"][3] == {"Depreciation"}
        top = [p["anchor"][0] for p in pv]
        assert top == sorted(top) and top[0] == 2                              # stacked top-down from row 3, never overlapping
        for a, b in zip(pv, pv[1:]):
            assert b["anchor"][0] - len(b["page"]) - 1 > a["anchor"][0] + a["height"] + 1      # a refreshed row of growth still clears
        assert len({p["cache"]["cache_id"] for p in pv}) == 6                  # one independent cache per pivot



# ---------------------------------------------------------------------------------------------------------
# Plant wise Exp + the Sales Register export re-allocation (2026-11-18)
# ---------------------------------------------------------------------------------------------------------
import mis_wf6a_plant_exp as plant_exp             # noqa: E402


def _hist(skip=()):
    rows = []
    for per, mult in (("2026-04", 100.0), ("2026-05", 250.0), ("2026-06", 450.0)):
        if per in skip:
            continue
        rows.append({"reporting_period": per, "profit_centre": "1410", "op_main": "Expenses", "op_mapping": "Manpower Cost", "amount_lakh": mult})
        rows.append({"reporting_period": per, "profit_centre": "1410", "op_main": "Depreciation", "op_mapping": "Depreciation", "amount_lakh": mult / 10})
    return rows


def _pexp_wb(history):
    buf, wb, fmt = _wb()
    ws_pe = plant_exp.add_sheet(wb, "2026-07")
    ws_pw = wb.add_worksheet(plant.PW_SHEET)
    pw = plant.write_plant_wise(wb, fmt, CFG, UNITS, _facts(), "2026-07", None, ws=ws_pw)
    plant_exp.write(ws_pe, fmt, CFG, "2026-07", pw, history)
    wb.close()
    return _load(buf), openpyxl.load_workbook(io.BytesIO(buf.getvalue()), data_only=True)


class TestPlantWiseExp:
    def test_blocks_follow_the_reference_layout(self):
        wbf, _ = _pexp_wb(_hist())
        ws = wbf["Plant wise Exp"]
        assert ws["A2"].value == "Medreich Limited" and ws["A3"].value == "Plant wise Expenses"
        for k, month in enumerate(("Apr-26", "May-26", "Jun-26", "Jul-26")):
            h = 6 + 13 * k                                                # header row of block k (reference: 6, 19, 32, 45)
            assert ws[f"F{h - 1}"].value == "(in INR Lakhs)"
            assert ws[f"A{h}"].value == month and ws[f"B{h}"].value == "Description"
            assert [ws.cell(h, c).value for c in (3, 4, 5, 6)] == ["Unit-1", "Unit-3", "Unit-7", "Unit-8"]
            assert [ws.cell(h + i, 2).value for i in range(1, 10)] == [
                "Man power Cost", "Energy Cost", "Facility Maintenance", "Laboratory expenses", "General Consumables",
                "Admin Overheads", "Total Manufacturing expenses ", "Depreciation", "Total Expenses"]
        assert ws["A58"].value == "YTD July -26"                          # the YTD block follows the last month block

    def test_earlier_months_are_monthly_movements_and_the_current_month_is_the_balancing_figure(self):
        wbf, wbv = _pexp_wb(_hist())
        f, v = wbf["Plant wise Exp"], wbv["Plant wise Exp"]
        assert v["C7"].value == pytest.approx(100.0)                      # April = its own cumulative
        assert v["C20"].value == pytest.approx(150.0)                     # May = 250 - 100
        assert v["C33"].value == pytest.approx(200.0)                     # June = 450 - 250
        assert f["C46"].value == '=IF(COUNT(C7,C20,C33)=3,+C59-SUM(C7,C20,C33),"N/A")'   # July = YTD - Apr - May - Jun
        assert v["C46"].value == pytest.approx(956.0 - 450.0)
        assert f["C59"].value == "='Plant wise'!C29" and f["D59"].value == "='Plant wise'!E29"   # Unit-3 <- Plant wise E
        assert f["E59"].value == "='Plant wise'!I29" and f["F59"].value == "='Plant wise'!J29"   # Unit-7 <- I, Unit-8 <- J
        assert v["C59"].value == pytest.approx(956.0)

    def test_totals_depreciation_and_ytd_block(self):
        wbf, wbv = _pexp_wb(_hist())
        v = wbv["Plant wise Exp"]
        assert v["C13"].value == pytest.approx(100.0)                     # April total manufacturing = the one line that has data...
        # ...but the other five lines are 0 (a run exists, nothing booked), so the total is a real number, not N/A
        assert v["C14"].value == pytest.approx(10.0)                      # April depreciation 100/10
        assert v["C15"].value == pytest.approx(110.0)
        assert v["C65"].value == pytest.approx(956.0)                     # YTD Total Manufacturing expenses
        assert v["C66"].value == pytest.approx(82.0)                      # YTD depreciation (Plant wise row 39)
        assert v["C67"].value == pytest.approx(956.0 + 82.0)

    def test_a_month_without_a_stored_run_is_na_never_zero(self):
        wbf, wbv = _pexp_wb(_hist(skip=("2026-05",)))
        v = wbv["Plant wise Exp"]
        assert v["C7"].value == pytest.approx(100.0)
        assert v["C20"].value == "N/A" and v["C33"].value == "N/A"        # May missing -> May and June (needs May) are N/A
        assert v["C46"].value == "N/A"                                    # so the balancing July is N/A too
        assert v["C26"].value == "N/A" and v["C28"].value == "N/A"        # block totals say N/A rather than a partial sum


class TestExportsReallocationFromTheSalesRegister:
    def _plan(self):
        return manual.plan({"poc_hardcodes": {}, "pl_inr_line_defs": [], "pl_inr_current_period": "2026-07",
                            "pl_inr_fiscal_year_periods": ["2026-04", "2026-05", "2026-06", "2026-07"],
                            "pl_usd_rate_history": {}, "pl_usd_current_rate": None}, plant.LABELS)

    def test_manual_entries_has_a_monthly_input_per_receiving_plant_and_none_for_co(self):
        refs = self._plan()["refs"]
        assert ("exports_realloc", "Unit-1", "2026-04") in refs and ("exports_realloc", "Unit-8", "2026-07") in refs
        assert not [k for k in refs if k[0] == "exports_realloc" and k[1] == "CO"]    # CO is derived, never typed
        assert ("exports_realloc_rng", "Unit-1") in refs and ("exports_realloc_all",) in refs

    def test_plant_wise_exports_add_the_plants_entries_and_co_gives_up_the_total(self):
        plan = self._plan()
        refs = {k: v for k, v in plan["refs"].items() if isinstance(k, tuple)}
        buf, wb, fmt = _wb()
        ws_pw = wb.add_worksheet(plant.PW_SHEET)
        plant.write_plant_wise(wb, fmt, CFG, UNITS, _facts(), "2026-07", refs, ws=ws_pw)
        wb.close()
        f = _load(buf)["Plant wise"]
        rng_u1 = refs[("exports_realloc_rng", "Unit-1")][0]
        assert f["C16"].value.endswith(f"+SUM({rng_u1})")                              # Unit-1 gains its entries
        assert f["M16"].value.endswith(f"-SUM({refs[('exports_realloc_all',)][0]})")  # CO gives up the total of all plants
        assert "SUM(" in f["N16"].value and f["N16"].value == "=SUM(C16:M16)"          # company total unchanged by construction

