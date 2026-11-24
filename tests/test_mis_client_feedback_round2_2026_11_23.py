"""Client feedback follow-up 2026-11-23 (owner decisions): typed reclass rows on Manual Entries, Plant wise / Plant wise P&L Finance Cost + PAT rows hidden,
the USD rate mandatory in the UI."""
from __future__ import annotations

import io
import json
import os
import sys

import openpyxl
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "services", "mis_workbook_builder"))
sys.path.insert(0, HERE)

import mis_wf6a_manual_entries as me            # noqa: E402
import mis_wf6a_pl_statements as st             # noqa: E402
import mis_wf6a_plant_sheets as plant           # noqa: E402
import test_mis_customer_feedback_round2 as r2  # noqa: E402
import test_mis_wf6a_pl_statements as t6        # noqa: E402

RECLASS = {"reclass_cogs_direct_lakh": "cogs_direct", "reclass_lab_lakh": "mfg_lab",
           "reclass_forwarding_lakh": "sga_forwarding", "reclass_rd_expenses_lakh": "sga_rd_expenses"}


class TestTypedReclassRows:
    def test_each_reclass_is_an_add_adjustment_on_exactly_its_line(self):
        for hk, lk in RECLASS.items():
            ld = next(d for d in t6._defs() if d["line_key"] == lk)
            assert {"hardcode_key": hk, "op": "add"} in ld["adjustments"]
            assert t6.CFG["poc_hardcodes"][hk]["value"] == 0.0

    def test_the_tab_has_a_row_per_reclass_and_they_are_optional(self):
        plan = me.plan(t6._payload("2026-09"), ["P1"])
        rows = {r["skey"]: r for r in plan["rows"] if r["kind"] == "input" and r.get("skey") in RECLASS}
        assert set(rows) == set(RECLASS)
        assert all(r["mand"] == "No" for r in rows.values())
        assert not set(RECLASS) & me.REQUIRED
        assert {c["skey"] for c in me.catalogue("2026-09", ["P1"]) if c["skey"] in RECLASS} == set(RECLASS)

    def test_a_saved_value_lands_in_the_line_formula_and_the_tab_cell(self):
        p = t6._payload("2026-09")
        p["manual_entries"] = [{"reporting_period": "2026-09", "input_key": "reclass_lab_lakh", "amount": -50.0, "set_id": 7}]
        f, v, out, plan = t6._build(p)
        addr = plan["refs"]["hardcode:reclass_lab_lakh"][0]
        r = st.ROW_MAP["mfg_lab"]
        assert addr in f["PL INR "][f"AT{r}"].value
        sheet, cell = addr.split("!")
        assert v["Manual Entries"][cell.replace("$", "")].value == -50.0


class TestPlantSheetsHideFinanceCostAndPat:
    def test_rows_are_hidden_and_nothing_else(self):
        wbf, _, _ = r2._plant_wb()
        hid = lambda ws: sorted(r for r, d in ws.row_dimensions.items() if d.hidden)
        # 2026-11-24 feedback round added row 18 (Plant wise) and rows 6-13/15-16/20 (Plant wise P&L) to the
        # hidden set (items 1/4/5/6) -- this test's own pin is extended, not relaxed; 8/9 and 9/10 are unchanged.
        assert hid(wbf["Plant wise"]) == [8, 9, 18]
        assert hid(wbf["Plant wise P&L"]) == [6, 7, 8, 9, 10, 11, 12, 13, 15, 16, 20]
        assert wbf["Plant wise"]["B8"].value == "Finance Cost" and wbf["Plant wise P&L"]["B10"].value == "PAT"   # hidden, not deleted

    def test_no_formula_reads_a_hidden_row(self):
        wbf, _, _ = r2._plant_wb()
        for ws in (wbf["Plant wise"], wbf["Plant wise P&L"]):
            for row in ws.iter_rows():
                for c in row:
                    if isinstance(c.value, str) and c.value.startswith("="):
                        assert "!C8" not in c.value and "!C9" not in c.value


class TestUsdRateIsMandatory:
    def test_no_locked_rate_and_none_entered_is_an_error(self, monkeypatch):
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        from mis_tester_ui import pipeline
        monkeypatch.setattr(pipeline, "frozen_usd_rate", lambda p: None)
        monkeypatch.setattr(pipeline, "current_usd_rate", lambda: "93")
        job = {"period": "2026-10", "fx_rate": "", "validation": {"errors": [], "warnings": [], "info": []}}
        pipeline._usd_rate_plan(job)
        assert any("Enter the USD rate" in e for e in job["validation"]["errors"])

    def test_an_entered_rate_is_accepted_and_a_locked_month_needs_none(self, monkeypatch):
        from mis_tester_ui import pipeline
        monkeypatch.setattr(pipeline, "current_usd_rate", lambda: None)
        monkeypatch.setattr(pipeline, "frozen_usd_rate", lambda p: None)
        job = {"period": "2026-10", "fx_rate": "93.5", "validation": {"errors": [], "warnings": [], "info": []}}
        pipeline._usd_rate_plan(job)
        assert not job["validation"]["errors"]
        monkeypatch.setattr(pipeline, "frozen_usd_rate", lambda p: ("93.4", "2026-10-31"))
        job = {"period": "2026-10", "fx_rate": "", "validation": {"errors": [], "warnings": [], "info": []}}
        pipeline._usd_rate_plan(job)
        assert not job["validation"]["errors"]
