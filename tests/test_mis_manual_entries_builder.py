"""Offline pins for the Manual Entries tab and the builder side of the input-set model (2026-11-20).

The payload mirrors what mis.usp_wf6_prepare_workbook_payload returns: `manual_entries` = the latest accepted set of the period, and the WF-4
PL INR results carry the SAME values, as SQL computes them (a hard-coded line's actual IS its loaded value). No POC default is used anywhere.
SQL behaviour is tests/live_services/mis_manual_entries_sql_live.py; the upload reader is tests/test_mis_manual_input_file.py.
"""
from __future__ import annotations

import io
import os
import sys

import openpyxl
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SB = os.path.join(ROOT, "services", "mis_workbook_builder")
sys.path.insert(0, SB)
sys.path.insert(0, HERE)

import mis_format_profile as fp  # noqa: E402
import mis_sheet_style as sty  # noqa: E402
import mis_wf6a_manual_entries as me  # noqa: E402
import mis_wf6a_plant_sheets as plant  # noqa: E402
import mis_wf6a_pl_statements as st  # noqa: E402
from test_mis_customer_feedback_round5 import _facts  # noqa: E402
from test_mis_wf6a_pl_statements import CFG, _defs, _payload  # noqa: E402

# the client's April 26 V2 values (the engine's first real input set)
APRIL = {"manpower_reclass_lakh": 225.0, "sales_promotion_ic_lakh": 98.610187, "intercompany_sales_usd_lakh": 4948.91997,
         "meiji_sales_lakh": 2208.173182, "adj_ay13_lakh": 7.77683, "adj_ay22_lakh": 0.0, "adj_ay27_residual_lakh": 17.267973,
         "adj_ay33_lakh": 0.0, "other_income_gl_adj_lakh": 0.0}
HARD_LINES = {d["hardcode_key"]: d["line_key"] for d in _defs() if d.get("hardcode_key") and not d.get("components") and not d.get("zero_line")}


def _rows(period, values, set_id=7, source="client April 26 V2 (from the Manual Entries tab)"):
    return [{"set_id": set_id, "reporting_period": period, "input_key": k, "amount": v, "source_file": source,
             "source_sha256": "a" * 64, "loaded_by": "finance.user", "loaded_utc": "2026-11-20T09:00:00"} for k, v in values.items()]


def _build(rows, period="2026-04", sql_value_override=None):
    p = _payload(period)
    p["facts"] = _facts()
    p["manual_entries"] = rows
    # the calculated lines, as SQL computes them from the bound set: hard-coded lines = the loaded value; adjustments follow
    vals = {r["input_key"]: r["amount"] for r in rows if r["reporting_period"] == period}
    vals.update(sql_value_override or {})
    for res in p["pl_inr_results"]:
        for hk, lk in HARD_LINES.items():
            if res["line_key"] == lk and hk in vals and vals[hk] is not None:
                res["actual_lakh"] = vals[hk]
        if res["line_key"] == "extraordinary_expenses":          # adjustments only: AY28 (loss reclass) + AY34 (row 33), as SQL sums them
            res["actual_lakh"] = (vals.get("adj_ay27_residual_lakh") or 0.0) + (vals.get("adj_ay33_lakh") or 0.0)
    buf = io.BytesIO()
    wb = sty.StyledWorkbook(buf, {"in_memory": True})
    fp.base_formats(wb)
    plan = me.plan(p, plant.LABELS)
    out = st.write_statements(wb, p, plan["refs"])
    me.write(wb, plan)
    wb.close()
    data = buf.getvalue()
    return plan, out, openpyxl.load_workbook(io.BytesIO(data)), openpyxl.load_workbook(io.BytesIO(data), data_only=True), p


def _row(plan, skey, speriod):
    return next(r for r in plan["rows"] if r.get("kind") == "input" and r.get("skey") == skey and r.get("speriod") == speriod)


class TestNothingIsInventedWhenNothingIsLoaded:
    def test_required_inputs_show_not_loaded_and_no_default_appears(self):
        plan, _, _, _, _ = _build([])
        r = _row(plan, "sales_promotion_ic_lakh", "2026-04")
        assert r["amount"] is None and r["status"] == "NOT LOADED - required"
        assert plan["refs"]["hardcode:sales_promotion_ic_lakh"][1] == 0.0          # arithmetic only; the run is refused before this point
        assert not any(isinstance(r.get("amount"), float) and abs(r["amount"] - 363.36) < 1e-6 for r in plan["rows"])   # the old POC default is gone

    def test_optional_blank_is_not_entered_not_zero(self):
        plan, _, f, _, _ = _build(_rows("2026-04", APRIL))
        r = _row(plan, "cogs_rmpm:Unit-1", "2026-04")
        assert r["amount"] is None and r["status"] == "Not entered"
        assert f["Manual Entries"].cell(r["r"], 3).value is None


class TestLoadedValuesFlowIntoTheTab:
    def test_loaded_value_shows_with_its_load_status(self):
        plan, _, f, _, _ = _build(_rows("2026-04", APRIL))
        r = _row(plan, "sales_promotion_ic_lakh", "2026-04")
        assert r["amount"] == pytest.approx(98.610187)
        assert r["status"].startswith("Loaded (input set 7) from 'client April 26 V2") and "finance.user" in r["status"]
        assert f["Manual Entries"].cell(r["r"], 3).value == pytest.approx(98.610187)     # the yellow Amount cell
        assert f["Manual Entries"].cell(r["r"], 8).value == r["status"]                    # 'Load status' column

    def test_each_row_carries_its_input_key_in_column_I(self):
        plan, _, f, _, _ = _build(_rows("2026-04", APRIL))
        ws = f["Manual Entries"]
        assert ws["I4"].value == "Input key"
        keys = {ws.cell(r, 9).value for r in range(5, ws.max_row + 1) if ws.cell(r, 9).value}
        assert set(APRIL) <= keys

    def test_period_note_is_written_for_the_upload_reader(self):
        _, _, f, _, _ = _build(_rows("2026-04", APRIL))
        assert f["Manual Entries"]["A2"].value == "Reporting period: 2026-04"

    def test_other_periods_never_leak_in(self):
        plan, _, _, _, _ = _build(_rows("2026-03", APRIL))
        assert _row(plan, "sales_promotion_ic_lakh", "2026-04")["status"] == "NOT LOADED - required"

    def test_monthly_reallocation_is_keyed_by_month_and_read_for_its_own_month(self):
        rows = _rows("2026-07", {"exports_realloc:Unit-1:2026-04": 10.0, "exports_realloc:Unit-1:2026-07": 25.0, **APRIL})
        plan, _, _, _, _ = _build(rows, period="2026-07")
        assert _row(plan, "exports_realloc:Unit-1:2026-04", "2026-07")["amount"] == 10.0
        assert _row(plan, "exports_realloc:Unit-1:2026-07", "2026-07")["amount"] == 25.0
        assert _row(plan, "exports_realloc:Unit-1:2026-05", "2026-07")["amount"] is None


class TestCachedValuesEqualTheSqlValues:
    def test_a_hard_coded_line_cached_value_is_the_loaded_value(self):
        _, out, f, v, _ = _build(_rows("2026-04", APRIL))
        assert v["PL INR "]["AT49"].value == pytest.approx(APRIL["sales_promotion_ic_lakh"], abs=1e-4)
        assert "'Manual Entries'!" in f["PL INR "]["AT49"].value

    def test_the_adjustments_follow_the_loaded_values_in_the_cache(self):
        _, _, _, v, _ = _build(_rows("2026-04", APRIL))
        # Extraordinary Expenses = the loss reclass (AY28) + row 33 (AY34), as the client's AT73 = AY28+AY34
        want = APRIL["adj_ay27_residual_lakh"] + APRIL["adj_ay33_lakh"]
        assert v["PL INR "]["AT73"].value == pytest.approx(want, abs=1e-4)

    def test_no_delta_bridge_is_left_in_the_cache_path(self):
        import mis_wf6a_pl_statements as stm
        assert not hasattr(stm, "_poc_default")
        src = open(os.path.join(SB, "mis_wf6a_pl_statements.py"), encoding="utf-8").read()
        assert "delta" not in src and "_line_now" not in src


class TestTheTabIsOneAuthoritativeSourceAndMatchesTheUploadReader:
    def test_catalogue_names_exactly_the_inputs_the_tab_renders(self):
        plan, _, _, _, _ = _build(_rows("2026-07", {**APRIL, "exports_realloc:Unit-1:2026-07": 1.0}), period="2026-07")
        cat = {(c["speriod"], c["skey"]) for c in me.catalogue("2026-07", plant.LABELS, ["2026-04", "2026-05", "2026-06", "2026-07"])}
        sheet = {(r["speriod"], r["skey"]) for r in plan["rows"] if r.get("kind") == "input" and r.get("skey") and r["speriod"] == "2026-07"}
        assert cat == sheet

    def test_the_required_list_is_the_labels_list(self):
        assert me.REQUIRED == set(me.LABELS) and len(me.REQUIRED) == 9

    def test_the_client_wording_is_used_not_the_old_config_notes(self):
        plan, _, _, _, _ = _build(_rows("2026-04", APRIL))
        assert _row(plan, "adj_ay27_residual_lakh", "2026-04")["item"].startswith("Reclass of asset-sale loss/disposal")
        assert "AY13=" not in _row(plan, "adj_ay13_lakh", "2026-04")["item"]

    def test_mapping_b29_is_linked_to_the_manpower_cell(self):
        plan, _, _, _, _ = _build(_rows("2026-04", APRIL))
        assert plan["refs"]["hardcode:manpower_reclass_lakh"][0].startswith("'Manual Entries'!$C$")
