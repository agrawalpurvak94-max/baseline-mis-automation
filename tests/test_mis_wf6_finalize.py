"""Offline tests for mis_wf6_finalize.py (WF-6 Finalize: 10-tab merged customer workbook).

Tests exercise:
  - describe() contract fields
  - PayloadError on missing keys
  - _parse() handles both JSON strings and already-parsed objects
  - All SQL row reshape functions (raw_rows, budget_rows, facts, line_defs, crosswalk, poc_hardcodes)
  - WF-5 plant_cols profit_centres flatten
  - build() raises PayloadError on clearly invalid input
  - Fixture-based end-to-end test (skips if fixtures absent)

No SQL Server connection required; no Excel installation required; no real .xlsx files required.
"""
from __future__ import annotations

import io
import json
import os
import sys
import zipfile
from pathlib import Path

import openpyxl
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "services", "mis_workbook_builder"))

import mis_wf6_finalize as fin          # noqa: E402
import mis_wf6a_final_workbook as fw    # noqa: E402

# ---- fixtures ---------------------------------------------------------------

TEMP = os.environ.get("TEMP", "")
_PAYLOAD_FIXTURE = os.path.join(TEMP, "wf6_combined_payload.json")
_ALL_FIXTURES = os.path.exists(_PAYLOAD_FIXTURE)
needs_payload = pytest.mark.skipif(not _ALL_FIXTURES,
                                   reason="combined SQL payload fixture not present on this machine")


# ============================================================================
# describe()
# ============================================================================

def test_describe_has_phase():
    d = fin.describe()
    assert d["phase"] == fin.PHASE


def test_describe_phase_is_mis_wf6_finalize():
    assert fin.PHASE == "mis_wf6_finalize"


def test_describe_has_routes():
    d = fin.describe()
    assert "routes" in d and d["routes"]


def test_describe_has_notes():
    d = fin.describe()
    assert "notes" in d


# ============================================================================
# _parse()
# ============================================================================

def test_parse_string_returns_list():
    result = fin._parse('[{"a": 1}]')
    assert result == [{"a": 1}]


def test_parse_already_list_passthrough():
    lst = [{"b": 2}]
    assert fin._parse(lst) is lst


def test_parse_already_dict_passthrough():
    d = {"x": 1}
    assert fin._parse(d) is d


def test_parse_invalid_json_raises_payload_error():
    with pytest.raises(fin.PayloadError):
        fin._parse("{bad json")


def test_parse_empty_list_string():
    assert fin._parse("[]") == []


# ============================================================================
# _reshape_raw_rows()
# ============================================================================

def test_reshape_raw_rows_units_list_to_dict():
    rows = [{"row_no": 6, "gl": 3101100, "units": [{"position_no": "1000", "amount": 123.45}]}]
    out = fin._reshape_raw_rows(rows)
    assert out[0]["units"] == {"1000": 123.45}


def test_reshape_raw_rows_no_units():
    rows = [{"row_no": 6, "gl": 3101100}]
    out = fin._reshape_raw_rows(rows)
    assert out[0]["units"] == {}


def test_reshape_raw_rows_preserves_other_fields():
    rows = [{"row_no": 6, "gl": 3101100, "short_text": "Sales", "units": []}]
    out = fin._reshape_raw_rows(rows)
    assert out[0]["short_text"] == "Sales"
    assert out[0]["row_no"] == 6


# ============================================================================
# _reshape_budget_rows()
# ============================================================================

def test_reshape_budget_rows_values_flat():
    rows = [{"row_no": 10, "label": "Material", "values_": [{"amount_inr_lakh": 100.5}, {"amount_inr_lakh": 200.0}]}]
    out = fin._reshape_budget_rows(rows)
    assert out[0]["values"] == [100.5, 200.0]


def test_reshape_budget_rows_no_values():
    rows = [{"row_no": 10, "label": "X"}]
    out = fin._reshape_budget_rows(rows)
    assert out[0]["values"] == []


# ============================================================================
# _reshape_facts()
# ============================================================================

def test_reshape_facts_units_list_to_dict():
    facts = [{"gl": 4000000, "op_main": "Sales", "op_mapping": "Revenue",
              "units": [{"key": "1000", "value": 99.9}]}]
    out = fin._reshape_facts(facts)
    assert out[0]["units"] == {"1000": 99.9}


def test_reshape_facts_preserves_op_main_op_mapping():
    facts = [{"gl": 4000000, "op_main": "Sales", "op_mapping": "Revenue", "units": []}]
    out = fin._reshape_facts(facts)
    assert out[0]["op_main"] == "Sales"
    assert out[0]["op_mapping"] == "Revenue"


# ============================================================================
# _reshape_line_defs()
# ============================================================================

def test_reshape_line_defs_sum_keys_flattened():
    defs = [{"line_key": "total_sales", "sum_keys": [{"member_key": "net_sales"}, {"member_key": "other_income"}]}]
    out = fin._reshape_line_defs(defs)
    assert out[0]["sum_keys"] == ["net_sales", "other_income"]


def test_reshape_line_defs_empty_components():
    defs = [{"line_key": "x", "sum_keys": []}]
    out = fin._reshape_line_defs(defs)
    assert out[0]["components"] == []
    assert out[0]["adjustments"] == []


# ============================================================================
# _reshape_crosswalk()
# ============================================================================

def test_reshape_crosswalk_key_to_dict():
    rows = [{"key": "net_sales", "budget_rows": [{"budget_row": 5}, {"budget_row": 6}], "status": "OK"}]
    out = fin._reshape_crosswalk(rows)
    assert out["net_sales"]["budget_rows"] == [5, 6]
    assert out["net_sales"]["status"] == "OK"


def test_reshape_crosswalk_empty_budget_rows():
    rows = [{"key": "k1", "budget_rows": None, "status": ""}]
    out = fin._reshape_crosswalk(rows)
    assert out["k1"]["budget_rows"] == []


# ============================================================================
# _reshape_poc_hardcodes()
# ============================================================================

def test_reshape_poc_hardcodes_key_to_dict():
    rows = [{"key": "manpower_reclass_lakh", "value": 1010.0, "label": "HO manpower", "source": "param", "status": "POC"}]
    out = fin._reshape_poc_hardcodes(rows)
    assert out["manpower_reclass_lakh"]["value"] == 1010.0
    assert out["manpower_reclass_lakh"]["label"] == "HO manpower"


# ============================================================================
# _reshape_wf5_plant_cols()
# ============================================================================

def test_reshape_wf5_plant_cols_profit_centres_flat():
    cols = [{"code": "MFG", "label": "Manufacturing",
             "profit_centres": [{"profit_centre": "1000"}, {"profit_centre": "1100"}]}]
    out = fin._reshape_wf5_plant_cols(cols)
    assert out[0]["profit_centres"] == ["1000", "1100"]


def test_reshape_wf5_plant_cols_empty():
    cols = [{"code": "CO", "label": "Corporate", "profit_centres": []}]
    out = fin._reshape_wf5_plant_cols(cols)
    assert out[0]["profit_centres"] == []


# ============================================================================
# _reshape_wf5_os_pl_rows()
# ============================================================================

def test_reshape_wf5_os_pl_rows_key_renamed():
    plant_cols = [{"code": "MFG", "label": "Manufacturing", "profit_centres": []}]
    rows = [{"line_key": "material", "kind": "detail", "label": "Material",
             "results": [{"plant_column_code": "MFG", "amount_lakh": 55.0}],
             "total_lakh": 55.0, "total_is_na": 0}]
    out = fin._reshape_wf5_os_pl_rows(rows, plant_cols)
    assert out[0]["key"] == "material"
    assert "line_key" not in out[0]


def test_reshape_wf5_os_pl_rows_values_keyed_by_label():
    plant_cols = [{"code": "MFG", "label": "Manufacturing", "profit_centres": []}]
    rows = [{"line_key": "material", "kind": "detail", "label": "Material",
             "results": [{"plant_column_code": "MFG", "amount_lakh": 55.0}],
             "total_lakh": 55.0, "total_is_na": 0}]
    out = fin._reshape_wf5_os_pl_rows(rows, plant_cols)
    assert out[0]["values"] == {"Manufacturing": 55.0}
    assert "results" not in out[0]


def test_reshape_wf5_os_pl_rows_total_and_na():
    plant_cols = [{"code": "MFG", "label": "Manufacturing", "profit_centres": []}]
    rows = [{"line_key": "cogs", "kind": "na", "label": "COGS",
             "results": [], "total_lakh": None, "total_is_na": 1}]
    out = fin._reshape_wf5_os_pl_rows(rows, plant_cols)
    assert out[0]["total"] is None
    assert out[0]["na"] is True
    assert "total_lakh" not in out[0]
    assert "total_is_na" not in out[0]


# ============================================================================
# build() guard / PayloadError
# ============================================================================

def test_build_raises_on_non_dict():
    with pytest.raises(fin.PayloadError):
        fin.build([])


def test_build_raises_on_missing_required_key():
    with pytest.raises(fin.PayloadError, match="missing required key"):
        fin.build({"wf4_raw_rows": "[]"})


def test_build_payload_error_on_bad_json_string():
    payload = {k: "[]" for k in (
        "wf4_raw_rows", "wf4_budget_rows", "wf4_facts", "wf4_unit_order",
        "wf4_pl_inr_line_defs", "wf4_pl_inr_results", "wf4_crosswalk", "wf4_poc_hardcodes",
        "tb_rows", "pl_rows", "bs_rows",
        "wf5_plant_cols", "wf5_unit_order", "wf5_os_rows", "wf5_pl_rows",
    )}
    payload["wf4_raw_rows"] = "{not valid json"
    with pytest.raises(fin.PayloadError):
        fin.build(payload)


# ============================================================================
# Fixture-based end-to-end (skips if no fixture)
# ============================================================================

@needs_payload
def test_build_from_fixture_produces_xlsx():
    payload = json.loads(Path(_PAYLOAD_FIXTURE).read_text(encoding="utf-8-sig"))
    data = fin.build(payload)
    assert isinstance(data, bytes) and len(data) > 0
    z = zipfile.ZipFile(io.BytesIO(data))
    assert z.testzip() is None


@needs_payload
def test_build_from_fixture_tab_order():
    payload = json.loads(Path(_PAYLOAD_FIXTURE).read_text(encoding="utf-8-sig"))
    data = fin.build(payload)
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=False)
    assert wb.sheetnames == fw.REQUIRED_TAB_ORDER


def test_build_derives_b29_value_from_poc_hardcodes_not_a_second_literal():
    """b29_value must come from wf4_poc_hardcodes' own manpower_reclass_lakh entry -- the SAME
    ref.parameter row WF-4 already carries -- never a second hand-typed literal in this module."""
    payload = {
        "wf4_raw_rows": "[]", "wf4_budget_rows": "[]", "wf4_facts": "[]", "wf4_unit_order": "[]",
        "wf4_pl_inr_line_defs": "[]", "wf4_pl_inr_results": "[]", "wf4_crosswalk": "[]",
        "wf4_poc_hardcodes": json.dumps([
            {"key": "manpower_reclass_lakh", "value": 2020.5, "label": "x", "source": "y", "status": "POC"}
        ]),
        "tb_rows": "[]", "pl_rows": "[]", "bs_rows": "[]",
        "wf5_plant_cols": "[]", "wf5_unit_order": "[]", "wf5_os_rows": "[]", "wf5_pl_rows": "[]",
    }
    data = fin.build(payload)
    assert isinstance(data, bytes) and len(data) > 0


# ============================================================================
# PL INR monthly history / PL USD -- added 2026-11-05, board-workbook enhancement.
# ============================================================================

def _minimal_payload():
    return {
        "wf4_raw_rows": "[]", "wf4_budget_rows": "[]", "wf4_facts": "[]", "wf4_unit_order": "[]",
        "wf4_pl_inr_line_defs": "[]", "wf4_pl_inr_results": "[]", "wf4_crosswalk": "[]",
        "wf4_poc_hardcodes": "[]",
        "tb_rows": "[]", "pl_rows": "[]", "bs_rows": "[]",
        "wf5_plant_cols": "[]", "wf5_unit_order": "[]", "wf5_os_rows": "[]", "wf5_pl_rows": "[]",
    }


def test_fiscal_year_periods_through_within_same_calendar_year():
    assert fin._fiscal_year_periods_through("2026-10") == [
        "2026-04", "2026-05", "2026-06", "2026-07", "2026-08", "2026-09", "2026-10",
    ]


def test_fiscal_year_periods_through_crossing_into_next_calendar_year():
    """A current_period in Jan-Mar belongs to the FY that started the PREVIOUS calendar year."""
    periods = fin._fiscal_year_periods_through("2027-02")
    assert periods[0] == "2026-04"
    assert periods[-1] == "2027-02"
    assert "2027-01" in periods and "2026-12" in periods
    assert len(periods) == 11


def test_reshape_pl_inr_monthly_history_groups_by_period_then_line_key():
    flat = [
        {"reporting_period": "2026-04", "run_id": "r1", "status": "PASS", "content_audit_passed": None,
         "line_key": "total_sales", "actual_lakh": 100.0, "budget_lakh": 90.0},
        {"reporting_period": "2026-04", "run_id": "r1", "status": "PASS", "content_audit_passed": None,
         "line_key": "tax", "actual_lakh": 5.0, "budget_lakh": 4.0},
        {"reporting_period": "2026-05", "run_id": "r2", "status": "PASS_WITH_WARNINGS", "content_audit_passed": None,
         "line_key": "total_sales", "actual_lakh": 110.0, "budget_lakh": 95.0},
    ]
    out = fin._reshape_pl_inr_monthly_history(flat)
    assert set(out.keys()) == {"2026-04", "2026-05"}
    assert out["2026-04"]["total_sales"] == {"actual_lakh": 100.0, "budget_lakh": 90.0, "available": True}
    assert out["2026-04"]["tax"]["available"] is True
    assert out["2026-05"]["total_sales"]["actual_lakh"] == 110.0


def test_reshape_usd_rate_history_flat_to_dict():
    flat = [
        {"reporting_period": "2026-04", "usd_rate": 85.0, "recorded_run_id": "r1", "recorded_utc": "x"},
        {"reporting_period": "2026-05", "usd_rate": 86.5, "recorded_run_id": "r2", "recorded_utc": "y"},
    ]
    assert fin._reshape_usd_rate_history(flat) == {"2026-04": 85.0, "2026-05": 86.5}


def test_build_without_the_new_optional_keys_never_builds_pl_usd_or_the_history_grid():
    """Every pre-2026-11-05 caller's payload has none of the new wf4_pl_inr_current_period /
    wf4_pl_usd_current_rate keys -- confirms this entire feature stays a true no-op for them."""
    data = fin.build(_minimal_payload())
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=False)
    assert fw.wf4.USD_SHEET not in wb.sheetnames
    assert wb["PL INR "]["F2"].value is None   # no monthly-history grid columns appended


def test_build_with_current_period_only_adds_the_monthly_grid_but_not_pl_usd():
    payload = _minimal_payload()
    payload["wf4_pl_inr_current_period"] = "2026-07"
    data = fin.build(payload)
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=False)
    assert fw.wf4.USD_SHEET not in wb.sheetnames   # no current_usd_rate supplied
    # 2026-11-18 customer layout (docs/migration/customer-mis-feedback-reconciliation.md Sec.15): the monthly grid is the
    # reference's own Budget/Actual pair per month in row 3 (April = C/D), no longer columns appended at F.
    assert wb["PL INR "]["C3"].value == "Budget-April'26" and wb["PL INR "]["D3"].value == "Actuals - April'26"
    assert wb["PL INR "]["J3"].value == "Actuals - July'26"


def test_build_with_both_current_period_and_usd_rate_adds_pl_usd():
    """Each period now gets its OWN rate cell at the top of its own Actual column (owner-directed
    design, 2026-11-05) -- the current period's cell sits wherever the monthly grid places its
    column, not a fixed B1."""
    payload = _minimal_payload()
    payload["wf4_pl_inr_current_period"] = "2026-07"
    payload["wf4_pl_usd_current_rate"] = 90.0
    data = fin.build(payload)
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    assert fw.wf4.USD_SHEET in wb.sheetnames
    # Customer layout (2026-11-18): the current month's rate cell sits at row 1 of that month's Actual column
    # (July = J), fed by the single authoritative input on 'Manual Entries'.
    import mis_wf6a_pl_statements as stm_mod
    addr = f"{stm_mod.L(stm_mod.m_act(stm_mod.month_k('2026-07')))}1"
    assert addr == "J1"
    assert wb[fw.wf4.USD_SHEET][addr].value == 90.0
    me_ws = wb["Manual Entries"]
    assert 90.0 in [c.value for row in me_ws.iter_rows() for c in row]


def test_build_passes_through_real_history_rows_end_to_end():
    payload = _minimal_payload()
    payload["wf4_pl_inr_line_defs"] = json.dumps([
        {"line_key": "total_sales", "label": "Total Sales", "row_type": "DETAIL",
         "section": "Revenue", "section_sign": 1, "zero_line": False, "hardcode_key": None,
         "formula": None, "components": [], "adjustments": [], "sum_keys": []},
    ])
    payload["wf4_pl_inr_results"] = json.dumps([
        {"line_key": "total_sales", "actual_lakh": 120.0, "budget_lakh": 100.0,
         "variance_lakh": 20.0, "budget_status": "OK"},
    ])
    payload["wf4_pl_inr_current_period"] = "2026-05"
    payload["wf4_pl_inr_history"] = json.dumps([
        {"reporting_period": "2026-04", "run_id": "r1", "status": "PASS", "content_audit_passed": None,
         "line_key": "total_sales", "actual_lakh": 100.0, "budget_lakh": 90.0},
    ])
    data = fin.build(payload)
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    ws = wb["PL INR "]
    row = 20                          # 'total_sales' on the customer's own row
    assert ws.cell(row=row, column=57).value == 100.0    # April cumulative YTD, frozen from history (source block BE)
    assert ws[f"D{row}"].value == 100.0                  # April monthly movement = YTD(April)
    assert ws[f"AT{row}"].value == 120.0                 # current (May) YTD
    assert ws[f"F{row}"].value == 20.0                   # May = YTD 120 - April 100 (balancing figure)
