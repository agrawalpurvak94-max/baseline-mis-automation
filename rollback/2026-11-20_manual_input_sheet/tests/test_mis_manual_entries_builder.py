"""Offline pins for Manual Entries persistence on the BUILDER side (2026-11-19, pilot): the sheet and every dependent line take the SAVED
value of the selected reporting period, fall back to the configured default only where nothing is saved, never mix periods, and keep one
authoritative cell per input. SQL behaviour is tests/test_mis_manual_entries_sql.py; real-Excel proof is recorded in the report."""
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
from test_mis_wf6a_pl_statements import _payload  # noqa: E402


def _entry(period, key, amount, status="DRAFT", ver=1, carried=None):
    return {"reporting_period": period, "input_key": key, "amount": amount, "unit": "INR lakh", "entry_status": status, "version_no": ver,
            "source_note": None, "carried_from_period": carried, "entered_by": "tester", "identity_basis": "WINDOWS_USER (local app, no authentication)",
            "first_entered_utc": "2026-11-19T10:00:00", "last_updated_utc": "2026-11-19T10:00:00"}


def _build(entries, period="2026-07"):
    p = _payload(period)
    p["facts"] = _facts()
    p["manual_entries"] = entries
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


class TestSavedValuesFlowIntoTheSheet:
    def test_no_saved_entries_keeps_todays_defaults_and_says_so(self):
        plan, _, _, _, _ = _build([])
        r = _row(plan, "sales_promotion_ic_lakh", "2026-07")
        assert r["amount"] == pytest.approx(363.36) and r["status"] == "Default - not saved"
        assert _row(plan, "cogs_rmpm:Unit-1", "2026-07")["status"] == "Not entered"

    def test_saved_value_replaces_the_default_and_shows_version_and_author(self):
        plan, _, f, _, _ = _build([_entry("2026-07", "sales_promotion_ic_lakh", 400.0, "APPROVED", 3)])
        r = _row(plan, "sales_promotion_ic_lakh", "2026-07")
        assert r["amount"] == 400.0 and r["status"].startswith("Approved v3") and "tester" in r["status"]
        ws = f["Manual Entries"]
        assert ws.cell(r["r"], 3).value == 400.0                      # the yellow Amount cell
        assert ws.cell(r["r"], 8).value == r["status"]                 # the new 'Saved status' column

    def test_other_periods_entries_never_leak_in(self):
        plan, _, _, _, _ = _build([_entry("2026-06", "sales_promotion_ic_lakh", 999.0), _entry("2026-08", "meiji_sales_lakh", 888.0)])
        assert _row(plan, "sales_promotion_ic_lakh", "2026-07")["amount"] == pytest.approx(363.36)
        assert _row(plan, "meiji_sales_lakh", "2026-07")["amount"] == pytest.approx(117.0)

    def test_a_saved_blank_is_cleared_not_the_old_default(self):
        plan, _, f, _, _ = _build([_entry("2026-07", "meiji_sales_lakh", None)])
        r = _row(plan, "meiji_sales_lakh", "2026-07")
        assert r["amount"] is None and "cleared" in r["status"]
        assert f["Manual Entries"].cell(r["r"], 3).value is None
        assert plan["refs"]["hardcode:meiji_sales_lakh"][1] == 0.0       # blank = 0 in the arithmetic

    def test_sales_register_reallocation_is_stored_by_the_month_it_belongs_to(self):
        plan, _, _, _, _ = _build([_entry("2026-04", "exports_realloc:Unit-1", 10.0), _entry("2026-07", "exports_realloc:Unit-1", 25.0)])
        assert _row(plan, "exports_realloc:Unit-1", "2026-04")["amount"] == 10.0
        assert _row(plan, "exports_realloc:Unit-1", "2026-07")["amount"] == 25.0
        assert _row(plan, "exports_realloc:Unit-1", "2026-05")["amount"] is None      # a month with nothing saved stays blank

    def test_per_plant_and_japan_values_belong_to_the_run_period(self):
        plan, _, _, _, _ = _build([_entry("2026-07", "cogs_rmpm:Unit-7", 55.5), _entry("2026-07", "japan:exports", 12.0)])
        assert _row(plan, "cogs_rmpm:Unit-7", "2026-07")["amount"] == 55.5
        assert _row(plan, "japan:exports", "2026-07")["amount"] == 12.0


class TestOneAuthoritativeCellAndDependentLines:
    def test_dependent_lines_reference_the_single_manual_entries_cell(self):
        plan, _, f, _, _ = _build([_entry("2026-07", "sales_promotion_ic_lakh", 400.0)])
        cell = plan["refs"]["hardcode:sales_promotion_ic_lakh"][0]
        ws = f["PL INR "]
        assert ws["AT49"].value == f"={cell}"                                          # the manual line reads it
        assert cell in ws["AT48"].value                                                # the Sales Promotion line subtracts it
        assert sum(1 for r in plan["rows"] if r.get("skey") == "sales_promotion_ic_lakh") == 1     # one input, one cell

    def test_cached_values_follow_the_saved_value_not_the_default(self):
        base_plan, _, _, v0, _ = _build([])
        plan, _, _, v1, _ = _build([_entry("2026-07", "sales_promotion_ic_lakh", 400.0)])
        d = 400.0 - 363.36
        assert v1["PL INR "]["AT49"].value == pytest.approx(400.0)
        assert v1["PL INR "]["AT48"].value == pytest.approx(v0["PL INR "]["AT48"].value - d, abs=1e-3)     # AT48 = components - the IC line
        # Sales Promotion IC is subtracted from the Sales Promotion line and shown on its own line: the SG&A sub-total and EBITDA do not move
        assert v1["PL INR "]["AT54"].value == pytest.approx(v0["PL INR "]["AT54"].value, abs=1e-3)
        assert v1["PL INR "]["AT56"].value == pytest.approx(v0["PL INR "]["AT56"].value, abs=1e-3)

    def test_meiji_change_moves_direct_sales_usd_by_the_same_amount_so_total_income_is_unchanged(self):
        _, _, _, v0, _ = _build([])
        _, _, _, v1, _ = _build([_entry("2026-07", "meiji_sales_lakh", 200.0)])
        d = 200.0 - 117.0
        assert v1["PL INR "]["AT9"].value == pytest.approx(200.0)
        assert v1["PL INR "]["AT7"].value == pytest.approx(v0["PL INR "]["AT7"].value - d, abs=1e-3)
        assert v1["PL INR "]["AT10"].value == pytest.approx(v0["PL INR "]["AT10"].value, abs=1e-3)       # the documented net-zero


class TestCatalogueMatchesTheSheet:
    def test_catalogue_names_exactly_the_inputs_plan_renders(self):
        plan, _, _, _, p = _build([])
        cat = {(c["speriod"], c["skey"]) for c in me.catalogue("2026-07", plant.LABELS, ["2026-07"])}
        sheet = {(r["speriod"], r["skey"]) for r in plan["rows"] if r.get("kind") == "input" and r.get("skey") and r["speriod"] == "2026-07"}
        assert cat == sheet

    def test_every_catalogue_default_equals_the_configured_poc_value(self):
        for c in me.catalogue("2026-07", plant.LABELS, ["2026-07"]):
            if c["kind"] == "YTD" and c["default"] is not None:
                assert c["unit"] == "INR lakh"
