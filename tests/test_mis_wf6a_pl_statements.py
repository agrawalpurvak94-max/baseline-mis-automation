"""Offline tests for the customer-layout PL INR / PL USD (services/mis_workbook_builder/mis_wf6a_pl_statements.py) and
the Manual Entries sheet / style wrapper they depend on. Synthetic numbers, REAL line definitions and crosswalk from
wf4_report_config.json, so the formulas are the production ones. Behavioural proof (Excel recalculation == cached values)
is tools/verify + the report's Sec.15."""
from __future__ import annotations

import io
import json
import os
import sys

import openpyxl
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SB = os.path.join(ROOT, "services", "mis_workbook_builder")
sys.path.insert(0, SB)

import mis_format_profile as fp  # noqa: E402
import mis_sheet_style as sty  # noqa: E402
import mis_wf4_workbook as wf4  # noqa: E402
import mis_wf6a_manual_entries as me  # noqa: E402
import mis_wf6a_pl_statements as st  # noqa: E402

CFG = json.load(open(os.path.join(SB, "wf4_report_config.json"), encoding="utf-8"))


def _defs():
    ss = {k: v for k, v in CFG["section_sign"].items() if k != "$comment"}
    out = []
    for l in CFG["pl_inr"]["lines"]:
        adj = [({"ref_line_key": a["line"], "op": a["op"]} if "line" in a else {"hardcode_key": a["hardcode"], "op": a["op"]})
               for a in (l.get("adjustments") or [])]
        out.append({"line_key": l["key"], "label": l["label"], "row_type": l["row_type"], "section": l.get("section", ""),
                    "subsection": l.get("subsection"), "zero_line": bool(l.get("zero")),
                    "hardcode_key": (l.get("hardcode") if not l.get("components") else None), "formula": l.get("formula"),
                    "components": l.get("components") or [], "adjustments": adj, "sum_keys": l.get("sum_keys") or [],
                    "section_sign": ss.get(l.get("section", ""), 1)})
    return out


def _payload(current="2026-07", hist_missing=(), n_budget_rows=110, manual_hist=None):
    defs = _defs()
    periods = ["2026-04", "2026-05", "2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12", "2027-01", "2027-02", "2027-03"]
    periods = periods[: periods.index(current) + 1]
    ytd = {"2026-04": 100.0, "2026-05": 250.0, "2026-06": 450.0, "2026-07": 700.0}
    ytd.update({p: 700.0 + 100.0 * (i + 1) for i, p in enumerate(periods) if p not in ytd})   # Aug onward: 800, 900, ...
    results = [{"line_key": d["line_key"], "actual_lakh": (ytd[current] if d["row_type"] == "DETAIL" and not d["zero_line"]
                                                            and not (d["hardcode_key"] and not d["components"]) else 0.0),
                "budget_lakh": 0.0} for d in defs]
    hist = {p: {d["line_key"]: {"actual_lakh": ytd[p], "budget_lakh": 0.0, "available": p not in hist_missing} for d in defs}
            for p in periods if p != current}
    budget_rows = [{"row_no": r, "label": f"B{r}", "values": [float(r + i) for i in range(17)]} for r in range(3, n_budget_rows)]
    return {"pl_inr_line_defs": defs, "pl_inr_results": results,
            "crosswalk_by_key": {e["pl_inr_key"]: e for e in CFG["budget_crosswalk"]["entries"]},
            "poc_hardcodes": {k: v for k, v in CFG["poc_hardcodes"].items() if isinstance(v, dict)}, "facts": [],
            "budget_rows": budget_rows, "pl_inr_monthly_history": hist, "pl_inr_fiscal_year_periods": periods,
            "pl_inr_current_period": current, "pl_usd_rate_history": {"2026-04": 87, "2026-05": 89, "2026-06": 93},
            "pl_usd_current_rate": 93, "pl_usd_budget_rate": 85, "unit_order": [],
            "manual_entries_history": manual_hist or {}}


def _build(p):
    buf = io.BytesIO()
    wb = sty.StyledWorkbook(buf, {"in_memory": True})
    fmt = fp.base_formats(wb)
    plan = me.plan(p, ["P1", "P2"])
    out = st.write_statements(wb, p, plan["refs"])
    wf4._write_budget(wb, fmt, p["budget_rows"])
    me.write(wb, plan)
    wb.close()
    data = buf.getvalue()
    return (openpyxl.load_workbook(io.BytesIO(data)), openpyxl.load_workbook(io.BytesIO(data), data_only=True), out, plan)


@pytest.fixture(scope="module")
def jul():
    return _build(_payload())


class TestLayout:
    def test_all_58_lines_sit_on_the_reference_rows_with_spacers_kept(self):
        rm = st.ROW_MAP
        assert len(rm) == 58 and min(rm.values()) == 6 and max(rm.values()) == 82
        for spacer in (11, 17, 19, 21, 26, 29, 40, 53, 55, 60, 62, 68, 83):
            assert spacer not in rm.values()
        assert rm["direct_sales_inr"] == 6 and rm["total_sales"] == 20 and rm["net_pat"] == 82

    def test_headers_follow_the_customers_sheet(self, jul):
        f, _, _, _ = jul
        ws = f["PL INR "]
        assert ws["A1"].value == "MED INDIA" and ws["B4"].value == "Particulars"
        assert ws["C3"].value == "Budget-April'26" and ws["D3"].value == "Actuals - April'26"
        assert ws["AS3"].value.startswith("Budget") and ws["AT3"].value.startswith("Actuals")
        assert ws["A22"].value == "Material Consumption" and ws["A27"].value == "Gross Margin" and ws["B6"].value.startswith("Direct Sales INR")

    def test_budget_status_column_is_gone(self, jul):
        f, _, _, _ = jul
        for sh in ("PL INR ", "PL USD"):
            for row in f[sh].iter_rows():
                for c in row:
                    assert "budget status" not in str(c.value).lower() and c.value not in ("OK", "CLIENT_BUDGET_ZERO", "N/A_AMBIGUOUS")

    def test_profile_formatting_is_applied(self, jul):
        f, _, _, _ = jul
        ws = f["PL INR "]
        assert (ws["B6"].font.name, ws["B6"].font.sz) == ("Arial Narrow", 12)
        assert ws["D10"].fill.fgColor.rgb.endswith("D9D9D9") and ws.sheet_view.showGridLines is False
        assert ws.freeze_panes == "C6"


class TestBudgetFromTheOneBudgetSheet:
    def test_monthly_budget_links_to_the_budget_sheet_by_month(self, jul):
        f, v, _, _ = jul
        ws = f["PL INR "]
        assert ws["C6"].value == "='Budget 26-27'!$C$3"        # April
        assert ws["I6"].value == "='Budget 26-27'!$G$3"        # July (F is the Q1 column)
        assert v["PL INR "]["C6"].value == pytest.approx(3.0) and v["PL INR "]["I6"].value == pytest.approx(3.0 + 4)

    def test_ytd_budget_is_the_sum_of_elapsed_months_only(self, jul):
        f, v, _, _ = jul
        assert f["PL INR "]["AS6"].value == "=C6+E6+G6+I6"
        assert v["PL INR "]["AS6"].value == pytest.approx(3 + 4 + 5 + 7)      # C,D,E,G values of row 3: 3,4,5,7

    def test_other_months_work_and_future_budget_is_blank(self):
        f, v, _, _ = _build(_payload("2026-04"))
        ws = f["PL INR "]
        assert ws["AS6"].value == "=C6" and ws["E6"].value is None
        assert ws["D6"].value == "=AT6"                       # first month: balancing against nothing

    def test_ambiguous_budget_is_numeric_zero_with_a_note(self, jul):
        f, v, _, _ = jul
        r = st.ROW_MAP["fin_fe"]                              # still AMBIGUOUS_PENDING_CLIENT in the crosswalk
        assert v["PL INR "][f"C{r}"].value == 0 and f["PL INR "][f"C{r}"].comment is not None

    def test_c12_other_operational_income_rd_links_to_budget_row_28(self, jul):
        """Client feedback 2026-11-23 item 1: April C12 was 0 (crosswalk pending); the client links it to Budget row 28."""
        f, v, _, _ = jul
        r = st.ROW_MAP["ooi_rd"]
        assert r == 12
        ws, wv = f["PL INR "], v["PL INR "]
        assert ws[f"C{r}"].value == "='Budget 26-27'!$C$28" and wv[f"C{r}"].value == pytest.approx(28.0)     # April = Budget C28
        assert ws[f"E{r}"].value == "='Budget 26-27'!$D$28"                                                  # May = D28 (the client's 'D28')
        assert ws[f"G{r}"].value == "='Budget 26-27'!$E$28"                                                  # June = E28, no row 30 yet

    def test_ooi_rd_budget_adds_inter_company_row_30_from_july(self, jul):
        """The client's own July+ formulas are G28+G30, H28+H30, I28+I30 (row 30 = R & D Income - IC - Med Plc)."""
        f, v, _, _ = jul
        r = st.ROW_MAP["ooi_rd"]
        assert f["PL INR "][f"I{r}"].value == "='Budget 26-27'!$G$28+'Budget 26-27'!$G$30"
        assert v["PL INR "][f"I{r}"].value == pytest.approx((28 + 4) + (30 + 4))


class TestAprilMonthlyCachedSubtotalsMatchTheFormula:
    """Found 2026-11-23 by a real Excel recalculation: in an APRIL run the manual YTD lines (Inter-company Sales, Meiji) carry a monthly value and ARE in the
    subtotal formula, but the cached twin left them out, so D10/D20/D27/D28/D54 were stored ~7157 lakh short until Excel recalculated."""

    def test_april_monthly_total_income_cache_equals_ytd_total_income(self):
        f, v, out, _ = _build(_payload("2026-04"))
        wv = v["PL INR "]
        r10 = st.ROW_MAP["total_income"]
        assert wv[f"D{r10}"].value == pytest.approx(wv[f"AT{r10}"].value)
        for key in ("total_sales", "gross_margin", "sga_subtotal"):
            r = st.ROW_MAP[key]
            if isinstance(wv[f"AT{r}"].value, (int, float)):
                assert wv[f"D{r}"].value == pytest.approx(wv[f"AT{r}"].value), key


class TestPlInrTbCheckpoint:
    """Client feedback 2026-11-23 item 2: PL INR AT101 = 'PL '!F3/100000 + Net PAT, which must be 0."""

    def _wb(self, pl_total_inr):
        buf = io.BytesIO()
        wb = sty.StyledWorkbook(buf, {"in_memory": True})
        p = _payload("2026-04")
        plan = me.plan(p, ["P1", "P2"])
        out = st.write_statements(wb, p, plan["refs"])
        value = st.write_tb_check(out, pl_total_inr)
        wb.close()
        data = buf.getvalue()
        return openpyxl.load_workbook(io.BytesIO(data)), openpyxl.load_workbook(io.BytesIO(data), data_only=True), out, value

    def test_check_cell_is_at101_with_the_clients_formula(self):
        f, _, out, _ = self._wb(0.0)
        net = out["row_of"]["net_pat"]
        assert f["PL INR "]["AT101"].value == f"='PL '!F3/100000+AT{net}"
        assert "must be 0" in f["PL INR "]["B101"].value

    def test_cached_value_is_zero_when_the_tb_agrees_and_shows_the_gap_otherwise(self):
        _, _, out, _ = self._wb(0.0)
        pat = out["inr_value"][(out["row_of"]["net_pat"], st.AT_COL)]
        _, v, _, value = self._wb(-pat * 100000)               # TB profit exactly equals Net PAT
        assert value == pytest.approx(0.0, abs=1e-9) and v["PL INR "]["AT101"].value == pytest.approx(0.0, abs=1e-9)
        _, v2, _, value2 = self._wb(-pat * 100000 - 17157.0)   # the TB is 17,157 INR more profitable than the MIS -> the check shows it
        assert value2 == pytest.approx(-0.17157, abs=1e-6) and v2["PL INR "]["AT101"].value == pytest.approx(-0.17157, abs=1e-6)

    def test_trimmed_line_set_without_net_pat_skips_the_check(self):
        buf = io.BytesIO()
        wb = sty.StyledWorkbook(buf, {"in_memory": True})
        assert st.write_tb_check({"ws": wb.add_worksheet("x"), "row_of": {}, "inr_value": {}}, 1.0) is None
        wb.close()


_FY = ["2026-04", "2026-05", "2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12", "2027-01", "2027-02", "2027-03"]


class TestBsPlFormatVisibleMonths:
    """Client feedback 2026-11-23 item 4: BS PL Format shows only the months the engine has processed."""

    def test_april_run_shows_only_april(self):
        import mis_wf5_bs_pl_format as bsf
        hidden, visible = bsf.bs_pl_format_columns(_FY, "2026-04")
        assert visible == [3, 4, 5]                            # D, E and the spacer
        assert hidden[0] == 6 and hidden[-1] == bsf.LAST_HIDDEN_COL0 - 1 and 20 in hidden and not set(hidden) & set(visible)

    def test_august_run_shows_april_to_august(self):
        import mis_wf5_bs_pl_format as bsf
        hidden, visible = bsf.bs_pl_format_columns(_FY, "2026-08")
        assert visible == list(range(3, 18)) and hidden[0] == 18

    def test_force_visible_beats_the_profile_hidden_flag(self):
        """The profile (from the client's multi-year sheet) hides D:BT; D/E must still come out visible after force_visible."""
        buf = io.BytesIO()
        wb = sty.StyledWorkbook(buf, {"in_memory": True})
        ws = wb.add_worksheet("BS PL Format")
        ws.write_string(1, 3, "April")
        ws.force_visible([3, 4, 5])
        ws.force_hidden([6, 7, 8])
        wb.close()
        out = openpyxl.load_workbook(io.BytesIO(buf.getvalue()))["BS PL Format"]
        assert not out.column_dimensions["D"].hidden and not out.column_dimensions["E"].hidden
        assert out.column_dimensions["G"].hidden and out.column_dimensions["H"].hidden


class TestBudgetHiddenRows:
    """Client feedback 2026-11-23 item 3: rows the client's Budget file hides stay hidden in the Budget tab."""

    @staticmethod
    def _cells(rows):
        cells = []
        for r, (label, vals) in rows.items():
            cells.append({"r": r, "c": 2, "v": label})
            for c, v in vals.items():
                cells.append({"r": r, "c": c, "v": v})
        return cells

    def test_zero_line_is_hidden_header_and_live_line_are_not(self):
        cells = self._cells({3: ("Sales", {3: 5.0, 4: 0}), 4: ("Med India - Meiji", {3: 0, 4: 0}), 5: ("COGS", {}),
                             6: ("FE Revaluation loss", {3: 0}), 7: ("Minority lnterest", {3: 0}), 8: (None, {3: 0})})
        assert wf4.budget_hidden_rows(cells, 0) == [4]          # header, always-visible lines and an unlabelled row stay

    def test_a_line_appears_in_the_month_it_first_has_a_value(self):
        """'R & D Income - IC - Med Plc' is hidden April-June and visible from July in the client's own workbooks."""
        cells = self._cells({30: ("R & D Income - IC - Med Plc", {3: 0, 4: 0, 5: 0, 7: 40.2})})
        assert wf4.budget_hidden_rows(cells, 2) == [30] and wf4.budget_hidden_rows(cells, 3) == []
        assert wf4.budget_hidden_rows(cells, None) == []

    def test_the_rule_reproduces_the_clients_hidden_rows_on_their_own_budget_file(self):
        path = r"C:\Users\suruc\OneDrive\Documents\Medreich AI\Trial MIS\Budget 26 -27.xlsx"
        if not os.path.exists(path):
            pytest.skip("the client's Budget 26 -27.xlsx is not present on this machine")
        ws = openpyxl.load_workbook(path, data_only=True)["Budget 26-27"]
        cells = [{"r": c.row, "c": c.column, "v": c.value} for row in ws.iter_rows() for c in row if c.value is not None]
        april = {5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 19, 20, 21, 22, 23, 24, 29, 30, 31, 32, 33, 34, 36, 42, 57, 58, 70, 91, 92, 94}
        assert set(wf4.budget_hidden_rows(cells, 0)) == april and set(wf4.budget_hidden_rows(cells, 2)) == april
        assert set(wf4.budget_hidden_rows(cells, 3)) == april - {30}          # the client un-hid row 30 from July


class TestMfgAdminFoldsInTheGroupingsWithoutAManufacturingLine:
    """The client's AT36 adds the Manufacturing share of Legal & Professional, Sales Promotion, Travelling and Communication."""

    def test_config_components(self):
        line = next(l for l in CFG["pl_inr"]["lines"] if l["key"] == "mfg_admin")
        got = {(c["mapping"], c["function"]) for c in line["components"]}
        assert got == {("Admin Overheads", "MANUFACTURING"), ("Legal & Professional", "MANUFACTURING"),
                       ("Sales Promotlon", "MANUFACTURING"), ("Travelling Expenses", "MANUFACTURING"),
                       ("Communication", "MANUFACTURING")}


class TestCumulativeActualsBecomeMonthlyMovements:
    def test_monthly_movement_balancing_and_quarter(self, jul):
        f, v, _, _ = jul
        ws, wv = f["PL INR "], v["PL INR "]
        r = st.ROW_MAP["cogs_direct"]                         # a pivot-driven DETAIL line: YTD 100/250/450/700
        assert [wv[f"{c}{r}"].value for c in "DFH"] == [100.0, 150.0, 200.0]
        assert wv[f"J{r}"].value == pytest.approx(250.0)      # July = YTD 700 - (100+150+200)
        assert ws[f"J{r}"].value == f'=IF(COUNT(D{r},F{r},H{r})=3,AT{r}-SUM(D{r},F{r},H{r}),"N/A")'
        assert wv[f"AC{r}"].value == pytest.approx(450.0)     # Q1 actual = June YTD, NOT 100+250+450
        assert wv[f"AU{r}"].value == pytest.approx(0.0)

    def test_cumulative_source_block_is_visible_and_traceable(self, jul):
        f, v, _, _ = jul
        r = st.ROW_MAP["cogs_direct"]
        assert [v["PL INR "].cell(row=r, column=57 + k).value for k in range(4)] == [100.0, 250.0, 450.0, 700.0]
        assert f["PL INR "].cell(row=r, column=60).value == f"=AT{r}"        # current month = the live YTD formula

    def test_missing_history_is_na_never_zero(self):
        f, v, _, _ = _build(_payload(hist_missing=("2026-05",)))
        r = st.ROW_MAP["cogs_direct"]
        wv = v["PL INR "]
        assert wv[f"F{r}"].value == "N/A" and wv[f"H{r}"].value == "N/A" and wv[f"J{r}"].value == "N/A"
        assert wv[f"D{r}"].value == 100.0


class TestManualLinesAndSubtotals:
    def test_manual_lines_read_manual_entries_and_have_no_invented_monthly_split(self, jul):
        # Client feedback 2026-11-24 item 1 (the May-run regression): a manual-only line's earlier-month cells are no
        # longer left BLANK -- they show "N/A" (a disclosed gap, same convention as a pivot-driven line's missing
        # history) when this test's fixture carries no manual_entries_history for those periods. A real run with that
        # history populated instead shows real split figures (test_manual_lines_split_by_month_when_history_available
        # below) -- never an invented number either way.
        f, v, _, plan = jul
        r = st.ROW_MAP["intercompany_sales_usd"]
        assert f["PL INR "][f"AT{r}"].value == plan["refs"]["hardcode:intercompany_sales_usd_lakh"][0].join(["=", ""])
        assert f["PL INR "][f"D{r}"].value == "N/A" and v["PL INR "][f"J{r}"].value == "N/A"

    def test_manual_lines_split_by_month_when_history_available(self):
        # Client feedback 2026-11-24 item 1 fix: when manual_entries_history DOES carry each earlier month's own
        # accepted value for the hardcode key, the earlier-month cells show that real figure (not "N/A"), and the
        # current month is the balancing figure (this period's own YTD minus the sum of the earlier months) -- the
        # same pattern as the real May engine run vs. the real client May workbook that exposed the regression.
        key = "intercompany_sales_usd_lakh"
        hist = {"2026-04": {key: 100.0}, "2026-05": {key: 250.0}, "2026-06": {key: 450.0}}
        f, v, _, plan = _build(_payload(manual_hist=hist))
        r = st.ROW_MAP["intercompany_sales_usd"]
        at = plan["refs"][f"hardcode:{key}"][1]
        assert [v["PL INR "][f"{c}{r}"].value for c in "DFH"] == [100.0, 250.0, 450.0]
        assert v["PL INR "][f"J{r}"].value == pytest.approx(at - 800.0)
        assert f["PL INR "][f"J{r}"].value == f'=IF(COUNT(D{r},F{r},H{r})=3,AT{r}-SUM(D{r},F{r},H{r}),"N/A")'

    def test_subtotals_ignore_manual_members_and_the_check_column_shows_the_gap(self, jul):
        f, v, _, plan = jul
        r = st.ROW_MAP["total_income"]
        manual_ytd = sum(plan["refs"][f"hardcode:{k}"][1] for k in ("intercompany_sales_usd_lakh", "meiji_sales_lakh"))
        assert v["PL INR "][f"AU{r}"].value == pytest.approx(manual_ytd)


class TestPlUsd:
    def test_budget_column_converts_at_the_fixed_budget_rate_not_the_monthly_actual_rate(self, jul):
        """Client feedback PL USD item 1 (2026-11-20): "the foreign current rate [column C] will be separate, please
        don't link with the same actual exchange rate" -- confirmed by reading the client's own real Budget-column
        formulas (=PL INR/85*100, identical April through September 2026): the Budget side uses ONE fixed rate for
        the whole fiscal year, never that month's own Actual rate."""
        f, v, _, plan = jul
        ws, wv = f["PL USD"], v["PL USD"]
        assert ws["C1"].value == f"={plan['refs']['budget_rate'][0]}" and wv["C1"].value == 85
        r = st.ROW_MAP["cogs_direct"]
        assert ws[f"C{r}"].value == f"=IFERROR('PL INR '!C{r}/$C$1*100,\"N/A\")"
        # the Budget conversion must NOT reference that month's own Actual-rate cell (D1 for April/kc=0)
        assert "$D$1" not in ws[f"C{r}"].value
        inr_budget = v["PL INR "][f"C{r}"].value
        assert wv[f"C{r}"].value == pytest.approx(inr_budget / 85 * 100)

    def test_usd_converts_with_the_per_month_rate_fed_from_manual_entries(self, jul):
        f, v, _, plan = jul
        ws, wv = f["PL USD"], v["PL USD"]
        assert ws["D1"].value == f"={plan['refs']['rate:2026-04'][0]}" and wv["D1"].value == 87
        r = st.ROW_MAP["cogs_direct"]
        assert ws[f"D{r}"].value == f"=IFERROR('PL INR '!D{r}/$D$1*100,\"N/A\")"
        assert wv[f"D{r}"].value == pytest.approx(100.0 / 87 * 100)

    def test_usd_labels_sit_in_column_b_at_the_reference_usd_rows(self, jul):
        """Customer feedback #10 ("various headers from ROW B are missing"): the reference PL USD has no spacer before
        R & D, so everything from there down sits one row above its PL INR twin, and EVERY label (section headers and totals
        included) is in column B -- EBIT / Profit after Tax / Net PAT also in column A."""
        f, _, _, _ = jul
        ws = f["PL USD"]
        expect = {22: "Material Consumption", 27: "Gross Margin", 30: "Manufacturing Expenses:", 41: "Selling & Administrative:",
                  51: "R & D Expenses", 53: "Sub-total", 55: "EBITDA", 57: "Depreciation", 58: "Amortisation", 60: "EBIT",
                  62: "Finance:", 63: "lnterest", 64: "Bank Charges", 65: "FE", 68: "Total Expenses", 72: "Extraordinary Expenses", 73: "Proflt before tax",
                  77: "Proflt after Tax", 79: "Interim Dividend & Tax thereon", 81: "Net PAT"}
        for r, text in expect.items():
            assert (ws[f"B{r}"].value or "").strip() == text.strip(), (r, ws[f"B{r}"].value)
        assert ws["A60"].value == "EBIT" and ws["A77"].value == "Proflt after Tax" and ws["A81"].value == "Net PAT"

    def test_usd_formulas_below_the_gap_read_the_inr_twin_row(self, jul):
        f, _, _, _ = jul
        r_inr = st.ROW_MAP["net_pat"]
        assert r_inr == 82
        assert f["PL USD"][f"D{r_inr - 1}"].value == f"=IFERROR('PL INR '!D{r_inr}/$D$1*100,\"N/A\")"

    def test_gap_columns_follow_the_reference_sign(self, jul):
        _, v, _, _ = jul
        r = st.ROW_MAP["cogs_direct"]
        wv = v["PL USD"]
        # Client feedback (2026-11-20, PL USD item 12): AV ("MTD Gap") is the CURRENT month's Budget less Actual, not
        # YTD less YTD (what it computed before).
        kc = st.month_k(_payload()["pl_inr_current_period"])
        cb = st.L(st.m_bud(kc))
        ca = st.L(st.m_act(kc))
        assert wv[f"AV{r}"].value == pytest.approx(wv[f"{cb}{r}"].value - wv[f"{ca}{r}"].value)
        assert wv[f"AY{r}"].value == pytest.approx(wv[f"AT{r}"].value - wv[f"AS{r}"].value)


class TestManualEntries:
    def test_every_loaded_value_lands_in_one_yellow_cell(self):
        # 2026-11-20: the values come from the accepted input set of the period (no POC default). A set holding the configured values
        # (the July-reference numbers) must place each one in its single yellow cell, unchanged.
        p = _payload("2026-07")
        p["manual_entries"] = [{"set_id": 1, "reporting_period": "2026-07", "input_key": k, "amount": float(d["value"]),
                                "source_file": "test", "source_sha256": "b" * 64, "loaded_by": "test", "loaded_utc": "2026-11-20T00:00:00"}
                               for k, d in CFG["poc_hardcodes"].items() if isinstance(d, dict)]
        buf = io.BytesIO()
        wb = sty.StyledWorkbook(buf, {"in_memory": True})
        fp.base_formats(wb)
        plan = me.plan(p, ["P1", "P2"])
        st.write_statements(wb, p, plan["refs"])
        me.write(wb, plan)
        wb.close()
        ws = openpyxl.load_workbook(io.BytesIO(buf.getvalue()))["Manual Entries"]
        for key, d in CFG["poc_hardcodes"].items():
            if not isinstance(d, dict):
                continue
            addr, val = plan["refs"][f"hardcode:{key}"]
            cell = ws[addr.split("!")[1].replace("$", "")]
            assert cell.value == pytest.approx(float(d["value"])) and cell.fill.fgColor.rgb.endswith("FFFF00")
            assert cell.comment is not None

    def test_plant_cogs_inputs_exist_and_are_blank_yellow(self, jul):
        f, _, _, plan = jul
        addr, val = plan["refs"][("cogs_rmpm", "P1")]
        cell = f["Manual Entries"][addr.split("!")[1].replace("$", "")]
        assert val is None and cell.value is None and cell.fill.fgColor.rgb.endswith("FFFF00")

    def test_undecided_items_have_no_input_cell(self, jul):
        f, _, _, _ = jul
        text = " ".join(str(c.value) for row in f["Manual Entries"].iter_rows() for c in row if c.value)
        # 2026-11-18: the Sales Register EXPORTS re-allocation is now a real input (section C3, needs plants -- not in this fixture's
        # plan); what stays undecided, with no input cell, is every OTHER sales-register-fed line.
        assert "Sales register - lines other than Exports" in text and "Not connected" in text
        assert "RMPM costs" not in [p for p in text.split("|")]    # RMPM is a real per-plant input now, not a pending item

    def test_no_second_input_location(self, jul):
        f, _, _, _ = jul
        for sh in ("PL INR ", "PL USD"):
            for row in f[sh].iter_rows():
                for c in row:
                    assert not (c.fill.fgColor.rgb or "").endswith("FFFF00") or c.value is None or str(c.value).startswith("=")


class TestStyleWrapper:
    def test_widths_widen_to_fit_large_values_and_never_narrow(self):
        p = _payload()
        p["pl_inr_results"][[d["line_key"] for d in p["pl_inr_line_defs"]].index("cogs_direct")]["actual_lakh"] = 123456789012.0
        f, _, _, _ = _build(p)
        from openpyxl.utils import column_index_from_string as ci
        ws = f["PL INR "]
        w = [d.width for d in ws.column_dimensions.values() if d.min <= ci("AT") <= d.max][0]
        assert w >= len(f"{123456789012:,}") + 2

    def test_unprofiled_sheet_is_untouched(self):
        buf = io.BytesIO()
        wb = sty.StyledWorkbook(buf, {"in_memory": True})
        ws = wb.add_worksheet("Some Other Sheet")
        assert not isinstance(ws, sty.StyledSheet)
        wb.close()
