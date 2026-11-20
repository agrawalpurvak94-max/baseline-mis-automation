"""Offline tests for the WF-6A `PL `/`BS ` worksheet builders,
services/mis_workbook_builder/mis_wf6a_pl_bs.py.

Written from the start, same discipline as test_mis_wf6a_tb_current_month.py: independent
recompute of every cached value, explicit sheet-qualification checks, and a real-SQL-payload
round that skips cleanly if its fixture is absent.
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

import mis_wf6a_pl_bs as plbs          # noqa: E402
import mis_wf6a_tb_current_month as tbcm  # noqa: E402

UNIT_ORDER = [str(i) for i in range(1, 16)]

_REAL_TBCM_FIXTURE = os.path.join(os.environ.get("TEMP", ""), "wf6a_tb_current_month_payload.json")
_REAL_PL_FIXTURE = os.path.join(os.environ.get("TEMP", ""), "wf6a_pl_payload.json")
_REAL_BS_FIXTURE = os.path.join(os.environ.get("TEMP", ""), "wf6a_bs_payload.json")
needs_real_payload = pytest.mark.skipif(
    not (os.path.exists(_REAL_TBCM_FIXTURE) and os.path.exists(_REAL_PL_FIXTURE) and os.path.exists(_REAL_BS_FIXTURE)),
    reason="real WF-6A SQL payload fixtures not present on this machine")


def _synthetic_payload():
    raw_rows = [
        {"row_no": 6, "gl": 3101100, "short_text": "Sales Rev", "crcy": "INR",
         "bal": -1000.0, "debit": 0.0, "credit": 0.0, "units": {"1": -1000.0}},
        {"row_no": 7, "gl": 1100000, "short_text": "Equity", "crcy": "INR",
         "bal": -500.0, "debit": 0.0, "credit": 0.0, "units": {"1": -500.0}},
    ]
    tb_rows = [
        {"row_no": 6, "gl": 3101100, "gl_class": "PL", "short_text": "Sales Rev", "crcy": "INR",
         "bal": -1000.0, "debit": 0.0, "credit": 0.0, "units": {"1": -1000.0}},
        {"row_no": 7, "gl": 1100000, "gl_class": "BS", "short_text": "Equity", "crcy": "INR",
         "bal": -500.0, "debit": 0.0, "credit": 0.0, "units": {"1": -500.0}},
    ]
    pl_rows = plbs.attach_expected_balance(
        [{"gl": 3101100, "short_text": "Sales Rev", "main_grouping": "Sales", "grouping_name": "Domestic", "mapped": True}],
        tb_rows)
    bs_rows = plbs.attach_expected_balance(
        [{"gl": 1100000, "short_text": "Equity", "responsible": "Bharat", "schedule_name": "",
          "mis_format": "Equity Share Capital", "mapping_name": "Equity Share Capital", "mapped": True},
         {"gl": 2799998, "short_text": "Cenvat Clearing 2G", "responsible": None, "schedule_name": None,
          "mis_format": None, "mapping_name": None, "mapped": False}],
        tb_rows + [{"gl": 2799998, "bal": 42.0, "debit": 0.0, "credit": 0.0}])
    return {"raw_rows": raw_rows, "tb_rows": tb_rows, "unit_order": ["1"], "pl_rows": pl_rows, "bs_rows": bs_rows}


def _load(data: bytes):
    return (openpyxl.load_workbook(io.BytesIO(data), data_only=False),
            openpyxl.load_workbook(io.BytesIO(data), data_only=True))


class TestSyntheticPayload:
    def test_builds_without_error_and_zip_integrity(self):
        data = plbs.build(_synthetic_payload())
        assert isinstance(data, bytes) and len(data) > 0
        z = zipfile.ZipFile(io.BytesIO(data))
        assert z.testzip() is None

    def test_payload_error_on_missing_required_key(self):
        with pytest.raises(plbs.PayloadError):
            plbs.build({"raw_rows": []})

    def test_exact_sheet_names(self):
        assert plbs.PL_SHEET == "PL "
        assert plbs.BS_SHEET == "BS "
        wbf, _ = _load(plbs.build(_synthetic_payload()))
        assert {"PL ", "BS ", "RAW TB", "TB Current month "}.issubset(set(wbf.sheetnames))

    def test_classification_columns_are_static_not_formulas(self):
        wbf, _ = _load(plbs.build(_synthetic_payload()))
        ws = wbf[plbs.PL_SHEET]
        assert ws.cell(row=6, column=4).value == "Sales"
        assert ws.cell(row=6, column=5).value == "Domestic"
        ws_bs = wbf[plbs.BS_SHEET]
        assert ws_bs.cell(row=6, column=6).value == "Equity Share Capital"

    def test_amount_column_is_sheet_qualified_vlookup_into_tb_current_month(self):
        wbf, _ = _load(plbs.build(_synthetic_payload()))
        ws = wbf[plbs.PL_SHEET]
        f = ws.cell(row=6, column=6).value
        assert isinstance(f, str) and f.startswith("=IFERROR(VLOOKUP(")
        assert f"'{tbcm.TB_CURRENT_MONTH_SHEET}'!$D:$J" in f
        assert ",7,FALSE)" in f

        ws_bs = wbf[plbs.BS_SHEET]
        f2 = ws_bs.cell(row=6, column=8).value
        assert isinstance(f2, str) and f"'{tbcm.TB_CURRENT_MONTH_SHEET}'!$D:$J" in f2

    def test_cached_values_match_independent_recompute_from_tb_rows(self):
        payload = _synthetic_payload()
        _, wbv = _load(plbs.build(payload))
        ws = wbv[plbs.PL_SHEET]
        src = payload["tb_rows"][0]
        expected = src["bal"] + src["debit"] - src["credit"]
        assert ws.cell(row=6, column=6).value == pytest.approx(expected, abs=1e-4)

        ws_bs = wbv[plbs.BS_SHEET]
        src_bs = payload["tb_rows"][1]
        expected_bs = src_bs["bal"] + src_bs["debit"] - src_bs["credit"]
        assert ws_bs.cell(row=6, column=8).value == pytest.approx(expected_bs, abs=1e-4)

    def test_unmapped_gl_is_disclosed_not_invented(self):
        wbf, _ = _load(plbs.build(_synthetic_payload()))
        ws = wbf[plbs.BS_SHEET]
        row = next(r for r in range(6, ws.max_row + 1) if ws.cell(row=r, column=2).value == 2799998)
        assert ws.cell(row=row, column=6).value == ""   # MIS format blank, never invented
        assert ws.cell(row=row, column=7).value == ""

    def test_zero_external_links(self):
        data = plbs.build(_synthetic_payload())
        z = zipfile.ZipFile(io.BytesIO(data))
        assert not any(n.startswith("xl/externalLinks/") for n in z.namelist())


class TestRealPayload:
    @needs_real_payload
    def test_real_payload_builds_and_reconciles(self):
        tb_rows = tbcm.reshape_sql_rows(json.loads(Path(_REAL_TBCM_FIXTURE).read_text(encoding="utf-8-sig")))
        pl_rows = plbs.attach_expected_balance(json.loads(Path(_REAL_PL_FIXTURE).read_text(encoding="utf-8-sig")), tb_rows)
        bs_rows = plbs.attach_expected_balance(json.loads(Path(_REAL_BS_FIXTURE).read_text(encoding="utf-8-sig")), tb_rows)
        assert len(pl_rows) == 173
        assert len(bs_rows) == 213
        assert sum(1 for r in bs_rows if not r["mapped"]) == 1   # GL 2799998, D-053

        payload = {"raw_rows": tb_rows, "tb_rows": tb_rows, "unit_order": [str(i) for i in range(1, 16)],
                  "pl_rows": pl_rows, "bs_rows": bs_rows}
        data = plbs.build(payload)
        _, wbv = _load(data)
        ws = wbv[plbs.PL_SHEET]
        by_gl = {r["gl"]: r for r in tb_rows}
        checked = 0
        for i, r in enumerate(pl_rows):
            row = 6 + i
            src = by_gl[r["gl"]]
            expected = src["bal"] + src["debit"] - src["credit"]
            assert ws.cell(row=row, column=6).value == pytest.approx(expected, abs=1e-4)
            checked += 1
        assert checked == 173
