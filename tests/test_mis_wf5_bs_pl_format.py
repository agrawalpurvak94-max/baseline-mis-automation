"""Offline tests for the new WF-5 `BS PL Format` worksheet builder,
services/mis_workbook_builder/mis_wf5_bs_pl_format.py (added 2026-11-05, board-workbook
enhancement). Every row's own source was traced directly against the real reference workbook
(`Medreich India - June 26.xlsx`) -- see the module's own docstring table. These tests use a
small synthetic payload, not the real customer file, and independently recompute every
subtotal/KPI from the SAME inputs the module itself uses, rather than trusting its own cached
values.
"""
import io
import sys

import openpyxl
import pytest

from conftest import REPO

sys.path.insert(0, str(REPO / "services" / "mis_workbook_builder"))
import mis_wf5_bs_pl_format as bspl  # noqa: E402

# Every PL INR line_key this module's ROWS table references -- the synthetic fixture must supply
# all of them (a real WF-4 payload always has the full 58-line set).
_NEEDED_PL_INR_KEYS = [
    "total_income", "cogs_subtotal", "mfg_manpower", "mfg_energy", "mfg_facility", "mfg_lab",
    "mfg_consumables", "mfg_admin", "mfg_conversion", "mfg_conversion_ic", "sga_manpower",
    "sga_communication", "sga_utilities", "sga_legal", "sga_admin", "sga_travelling",
    "sga_sales_promo", "sga_forwarding", "sga_sales_promo_ic", "sga_rd_expenses", "fin_subtotal",
    "depreciation", "amortisation", "extraordinary_expenses", "other_non_op_income",
    "dividend_income", "total_operational_income", "tax", "interim_dividend",
]


def _synthetic_payload():
    # Distinct, recognisable values per line so a wrong cross-reference is easy to catch.
    values = {k: float(10 + i) for i, k in enumerate(_NEEDED_PL_INR_KEYS)}
    pl_inr_line_defs = [{"line_key": k, "label": k, "row_type": "DETAIL"} for k in _NEEDED_PL_INR_KEYS]
    pl_inr_results = [{"line_key": k, "actual_lakh": v, "budget_lakh": 0.0} for k, v in values.items()]
    bs_rows = [
        {"gl": 1100000, "mis_format": "Equity Share Capital", "expected_balance": -50_000_000.0},
        {"gl": 1200000, "mis_format": "Cash and Bank Balances", "expected_balance": 30_000_000.0},
        {"gl": 1300000, "mis_format": "Trade Creditors", "expected_balance": -5_000_000.0},
        {"gl": 1400000, "mis_format": "Gross Block", "expected_balance": 80_000_000.0},
    ]
    return {"pl_inr_line_defs": pl_inr_line_defs, "pl_inr_results": pl_inr_results,
           "bs_rows": bs_rows, "mapping_range": "A57:B60"}, values


def _load(data: bytes):
    return (openpyxl.load_workbook(io.BytesIO(data), data_only=False),
           openpyxl.load_workbook(io.BytesIO(data), data_only=True))


class TestBsPlFormat:
    def test_builds_without_error_and_sheet_present(self):
        payload, _ = _synthetic_payload()
        data = bspl.build(payload)
        wbf, _ = _load(data)
        assert bspl.SHEET_NAME in wbf.sheetnames

    def test_payload_error_on_missing_key(self):
        with pytest.raises(bspl.PayloadError):
            bspl.build({"pl_inr_line_defs": []})

    def test_section_labels_present_for_both_pl_and_bs(self):
        payload, _ = _synthetic_payload()
        wbf, _ = _load(bspl.build(payload))
        ws = wbf[bspl.SHEET_NAME]
        assert ws["A5"].value == "OPERATING STATEMENT"
        assert ws["A98"].value == "BALANCE SHEET"

    def test_in_market_sales_references_total_income(self):
        """Traced directly against the reference workbook: 'In-market Sales' (row 8) is a live
        formula into PL INR's own `total_income` line, not an independent figure. Regression for
        a real defect (2026-11-05): the formula must reference PL INR's column B (Actual), never
        column C (Budget) -- an earlier version pointed at C, which still showed the correct
        CACHED value (independently computed from the same source), masking that a real Excel
        recalculation would have silently replaced every BS PL Format P&L figure with PL INR's
        Budget number instead of its Actual one."""
        payload, values = _synthetic_payload()
        row_of = {l["line_key"]: 3 + i for i, l in enumerate(payload["pl_inr_line_defs"])}
        wbf, wbv = _load(bspl.build(payload))
        ws_f, ws_v = wbf[bspl.SHEET_NAME], wbv[bspl.SHEET_NAME]
        assert ws_f["C8"].value == f"='PL INR '!$B${row_of['total_income']}"
        assert ws_v["C8"].value == values["total_income"]

    def test_non_india_entity_rows_are_explicit_zero_not_blank(self):
        """Every other Medreich legal entity (Torlan Spain, Medreich PLC, etc.) is a real,
        confirmed-zero business fact for this single-entity automation -- never blank/omitted."""
        payload, _ = _synthetic_payload()
        _, wbv = _load(bspl.build(payload))
        ws = wbv[bspl.SHEET_NAME]
        for row in (11, 12, 13, 20, 34, 41, 43):
            assert ws[f"C{row}"].value == 0.0, f"row {row} must be an explicit 0"

    def test_sales_sum_matches_independent_recompute(self):
        """Row 26 = SUM(C8:C25); every entity row 9-25 is 0, so this must equal row 8 alone."""
        payload, values = _synthetic_payload()
        _, wbv = _load(bspl.build(payload))
        ws = wbv[bspl.SHEET_NAME]
        assert ws["C26"].value == pytest.approx(values["total_income"])

    def test_gross_margin_matches_independent_recompute(self):
        payload, values = _synthetic_payload()
        _, wbv = _load(bspl.build(payload))
        ws = wbv[bspl.SHEET_NAME]
        expected_sales = values["total_income"]
        expected_cogs = values["cogs_subtotal"]
        assert ws["C51"].value == pytest.approx(expected_sales - expected_cogs)

    def test_total_expenses_and_pbt_pat_net_pat_chain_matches_independent_recompute(self):
        payload, values = _synthetic_payload()
        _, wbv = _load(bspl.build(payload))
        ws = wbv[bspl.SHEET_NAME]

        mfg_subtotal = sum(values[k] for k in ("mfg_manpower", "mfg_energy", "mfg_facility",
                                              "mfg_lab", "mfg_consumables", "mfg_admin",
                                              "mfg_conversion", "mfg_conversion_ic"))
        sga_subtotal = sum(values[k] for k in ("sga_manpower", "sga_communication", "sga_utilities",
                                              "sga_legal", "sga_admin", "sga_travelling",
                                              "sga_sales_promo", "sga_forwarding",
                                              "sga_sales_promo_ic", "sga_rd_expenses"))
        finance = values["fin_subtotal"]
        depr_amort = values["depreciation"] + values["amortisation"]
        gross_margin = values["total_income"] - values["cogs_subtotal"]
        total_expenses = depr_amort + finance + sga_subtotal + mfg_subtotal
        pbt = gross_margin - total_expenses
        other_income = values["other_non_op_income"] + values["dividend_income"] + values["total_operational_income"]
        pat = pbt - values["tax"] + other_income - values["extraordinary_expenses"]
        net_pat = pat - values["interim_dividend"]

        assert ws["C62"].value == pytest.approx(mfg_subtotal)
        assert ws["C76"].value == pytest.approx(sga_subtotal)
        assert ws["C83"].value == pytest.approx(total_expenses)
        assert ws["C85"].value == pytest.approx(pbt)
        assert ws["C90"].value == pytest.approx(pat)
        assert ws["C94"].value == pytest.approx(net_pat)

    def test_bs_liability_rows_are_negated_asset_rows_are_not(self):
        """Equity Share Capital (a liability-side balance, stored negative in bs_rows) must come
        out POSITIVE after the sheet's own sign flip; Gross Block (an asset) must NOT be flipped."""
        payload, _ = _synthetic_payload()
        _, wbv = _load(bspl.build(payload))
        ws = wbv[bspl.SHEET_NAME]
        assert ws["C102"].value == pytest.approx(500.0)     # -(-50,000,000)/100000
        assert ws["C118"].value == pytest.approx(800.0)      # +80,000,000/100000

    def test_reserves_and_surplus_adds_net_pat(self):
        """Row 105's own reference formula is `-VLOOKUP(...)+ this sheet's own Net PAT (C94) --
        standard accounting treatment (current-period profit rolls into reserves), reproduced
        verbatim from the reference workbook's own formula shape."""
        payload, values = _synthetic_payload()
        _, wbv = _load(bspl.build(payload))
        ws = wbv[bspl.SHEET_NAME]
        net_pat = ws["C94"].value
        assert ws["C105"].value == pytest.approx(0.0 + net_pat)   # no "Reserves & Surplus" row in the fixture's bs_rows -> base 0

    def test_missing_bs_mis_format_resolves_to_zero_not_an_error(self):
        """'Preference Share Capital'/'Minority Interest'/'Goodwill on consolidation' have no
        match in Medreich India's own BS mis_format vocabulary -- must resolve to 0 via IFERROR,
        exactly as the real reference file's own single-entity data does, never raise or blank."""
        payload, _ = _synthetic_payload()
        _, wbv = _load(bspl.build(payload))
        ws = wbv[bspl.SHEET_NAME]
        assert ws["C103"].value == 0.0
        assert ws["C111"].value == 0.0
        assert ws["C124"].value == 0.0

    def test_current_assets_and_liabilities_subtotals_and_net_current_assets(self):
        payload, _ = _synthetic_payload()
        _, wbv = _load(bspl.build(payload))
        ws = wbv[bspl.SHEET_NAME]
        # bs_rows fixture: Cash 300.0 (lakh) is the only populated current-asset row; Trade
        # Creditors -50.0 (lakh, after negation) is the only populated current-liability row.
        assert ws["C132"].value == pytest.approx(300.0)
        assert ws["C137"].value == pytest.approx(50.0)
        assert ws["C139"].value == pytest.approx(300.0 - 50.0)

    def test_missing_pl_inr_line_key_is_na_not_a_crash(self):
        """Regression: a caller with an INCOMPLETE pl_inr_line_defs set (e.g.
        tests/test_mis_wf6_finalize.py's own `[]` fixture, unrelated to this feature) must not
        crash with KeyError -- every referenced line_key that is genuinely absent from `row_of`
        must disclose as N/A, the same discipline the monthly-history grid already uses."""
        payload = {"pl_inr_line_defs": [], "pl_inr_results": [], "bs_rows": [],
                  "mapping_range": "A1:B2"}
        data = bspl.build(payload)
        wbf, wbv = _load(data)
        ws_f = wbf[bspl.SHEET_NAME]
        assert ws_f["C8"].value == "N/A"
        assert ws_f["C61"].value == "N/A"   # pl_inr_sum case (mfg_conversion + mfg_conversion_ic)

    def test_balance_sheet_vlookup_points_at_the_dynamic_mapping_range_given(self):
        """The formula must reference whatever `mapping_range` was passed in -- never the
        reference workbook's own fixed 'A63:B81' address, since this project's own Mapping
        pivots are laid out dynamically (mis_wf6a_mapping.pt_mapping6_range)."""
        payload, _ = _synthetic_payload()
        payload["mapping_range"] = "A200:B210"
        wbf, _ = _load(bspl.build(payload))
        ws = wbf[bspl.SHEET_NAME]
        assert "$A$200:$B$210" in ws["C102"].value
        assert "A63" not in ws["C102"].value


class TestBsPlFormatMonthlyGrid:
    """The 2026-11-05 extension (owner direction: "values for each month & Quarterly ... we
    should be able to replicate that") -- one (INR'lakh, USD'K) column pair per period, the USD
    column cross-referencing `PL USD `'s own per-period rate cell directly."""

    def _multi_period_payload(self):
        payload, values = _synthetic_payload()
        periods = ["2026-06", "2026-07", "2026-08"]
        payload["fiscal_year_periods"] = periods
        payload["current_period"] = "2026-08"
        payload["monthly_history"] = {
            "2026-06": {k: {"actual_lakh": values[k] + 100.0, "available": True} for k in values},
            "2026-07": {k: {"actual_lakh": values[k] + 200.0, "available": True} for k in values},
        }
        payload["bs_monthly_history"] = {
            "2026-06": {"Equity Share Capital": -40_000_000.0},
            "2026-07": {"Equity Share Capital": -45_000_000.0},
        }
        payload["rate_by_period"] = {"2026-06": 86.0, "2026-07": None, "2026-08": 93.0}
        return payload, values, periods

    def test_header_row_has_one_column_pair_per_period(self):
        payload, _, periods = self._multi_period_payload()
        wbf, _ = _load(bspl.build(payload))
        ws = wbf[bspl.SHEET_NAME]
        # customer layout (2026-11-18): [USD'K, INR'lakh] blocks from column D, one spacer column between blocks
        assert (ws["D2"].value, ws["D3"].value, ws["E3"].value) == ("June '26", "USD'K", "INR'lakh")
        assert (ws["G2"].value, ws["G3"].value, ws["H3"].value) == ("July '26", "USD'K", "INR'lakh")
        assert ws["J2"].value == "Aug '26"

    def test_historical_period_is_a_frozen_value_current_period_is_a_live_formula(self):
        payload, values, _ = self._multi_period_payload()
        wbf, wbv = _load(bspl.build(payload))
        ws_f, ws_v = wbf[bspl.SHEET_NAME], wbv[bspl.SHEET_NAME]
        # June (historical): row 8 ("In-market Sales" <- total_income) must be a plain number,
        # never a formula -- a closed month is frozen, matching PL INR 's own convention.
        assert not (isinstance(ws_f["E8"].value, str) and ws_f["E8"].value.startswith("="))
        assert ws_v["E8"].value == values["total_income"] + 100.0
        # August (current): must be a live formula into PL INR 's own column B.
        assert isinstance(ws_f["G8"].value, str) and ws_f["K8"].value.startswith("='PL INR '!$B$")

    def test_usd_column_references_pl_usds_own_rate_cell_for_that_period(self):
        payload, values, periods = self._multi_period_payload()
        wbf, wbv = _load(bspl.build(payload))
        ws_f, ws_v = wbf[bspl.SHEET_NAME], wbv[bspl.SHEET_NAME]
        import mis_wf4_workbook as wf4mod
        rate_ref = bspl._pl_usd_rate_cell_ref(periods, "2026-06")
        assert rate_ref in ws_f["D8"].value
        assert f"'{wf4mod.USD_SHEET}'" in rate_ref
        expected = round((values["total_income"] + 100.0) / 86.0 * 100.0, 4)
        assert ws_v["D8"].value == expected

    def test_usd_column_is_na_when_that_periods_rate_is_none(self):
        """July's own rate_by_period entry is explicitly None -- its USD column must show N/A,
        never a #DIV/0 or a borrowed rate from a different month."""
        payload, _, _ = self._multi_period_payload()
        wbf, wbv = _load(bspl.build(payload))
        ws_v = wbv[bspl.SHEET_NAME]
        assert ws_v["G8"].value == "N/A"      # July's USD cell (block G/H)

    def test_bs_row_uses_that_periods_own_point_in_time_balance(self):
        payload, _, _ = self._multi_period_payload()
        wbf, wbv = _load(bspl.build(payload))
        ws_v = wbv[bspl.SHEET_NAME]
        assert ws_v["E102"].value == pytest.approx(400.0)    # June INR: -(-40,000,000)/100000
        assert ws_v["H102"].value == pytest.approx(450.0)    # July INR: -(-45,000,000)/100000

    def test_no_monthly_inputs_falls_back_to_the_original_single_column_behaviour(self):
        payload, _ = _synthetic_payload()
        wbf, _ = _load(bspl.build(payload))
        ws = wbf[bspl.SHEET_NAME]
        assert ws["D2"].value is None   # no second (USD) column ever written
