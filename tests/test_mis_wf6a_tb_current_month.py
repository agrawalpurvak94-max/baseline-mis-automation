"""Offline tests for the WF-6A `TB Current month ` worksheet builder,
services/mis_workbook_builder/mis_wf6a_tb_current_month.py.

Written from the START of this module's own first run (not retrofitted after a live defect),
per the standing lesson from WF-4 (docs/migration/phase-6-wf4-offline.md Sec.5 / Sec.9.5): a
builder phase that writes a NEW tab for the first time needs its own content-level test module
from the start, including an INDEPENDENT recompute of every formula's cached value (never trusting
the workbook to grade itself) and an explicit check that every cross-sheet range is sheet-qualified
(the exact defect class that reached a published WF-4 deliverable before being caught).

Real-payload fixture: tests/real_dev/Invoke-Wf6aSqlSmoke.ps1 (run manually against the live dev
database, 2026-11-02) confirmed mis.usp_wf6a_prepare_tb_current_month_payload returns 386 rows /
213 BS / 173 PL / 15 units each -- byte-identical to WF-1 through WF-4's own documented baseline
-- against real historical run MED-MIS-20261102-143204-70d139. The real-payload tests below use a
JSON dump of that exact call (not committed -- regenerate with the PowerShell snippet in
_REAL_FIXTURE's own comment) and skip cleanly if absent, the same convention test_mis_wf4_workbook.py
already establishes for its own real-SQL-payload fixture.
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

import mis_wf6a_tb_current_month as tbcm  # noqa: E402

UNIT_ORDER = [str(i) for i in range(1, 16)]   # positions 1..15, same convention as ref.function_unit

# Regenerate with (PowerShell, against the live dev DB):
#   Import-Module .\sql\tools\MisSqlClient.psm1 -Force
#   $conn = New-MisConnection -SecretsFile .\secrets\mis_dev_app.connection.txt
#   $rows = @(Invoke-MisQuery -Connection $conn -Sql "EXEC mis.usp_wf6a_prepare_tb_current_month_payload @wf2_run_id = '<a PASS/WARN wf2 run_id>'")
#   [System.IO.File]::WriteAllText((Join-Path $env:TEMP 'wf6a_tb_current_month_payload.json'), $rows[0].tb_rows, [System.Text.Encoding]::UTF8)
_REAL_FIXTURE = os.path.join(os.environ.get("TEMP", ""), "wf6a_tb_current_month_payload.json")
needs_real_payload = pytest.mark.skipif(not os.path.exists(_REAL_FIXTURE),
                                        reason="real WF-6A SQL payload fixture not present on this machine")


@pytest.fixture(scope="module")
def real_tb_rows():
    # utf-8-sig: PowerShell's [System.Text.Encoding]::UTF8 writes a BOM; tolerate it rather than
    # require a BOM-less regeneration step every time this fixture is refreshed.
    sql_rows = json.loads(Path(_REAL_FIXTURE).read_text(encoding="utf-8-sig"))
    return tbcm.reshape_sql_rows(sql_rows)


def _synthetic_payload():
    # row_no=6/7 (not 1/2): matches RAW_TB_FIRST_DATA_ROW/TBCM_FIRST_DATA_ROW's own real-world
    # convention (row_no IS the actual 1-indexed Excel row, header occupies rows 1-5).
    raw_rows = [
        {"row_no": 6, "gl": 1000000, "short_text": "Test GL One", "crcy": "INR",
         "bal": 500.0, "debit": 100.0, "credit": 25.0, "units": {"1": 400.0, "2": 175.0}},
        {"row_no": 7, "gl": 2000000, "short_text": "Test GL Two", "crcy": "INR",
         "bal": -50.0, "debit": 0.0, "credit": 10.0, "units": {"1": -60.0}},
    ]
    tb_rows = [
        {"row_no": 6, "gl": 1000000, "gl_class": "PL", "short_text": "Test GL One", "crcy": "INR",
         "bal": 500.0, "debit": 100.0, "credit": 25.0, "units": {"1": 400.0, "2": 175.0}},
        {"row_no": 7, "gl": 2000000, "gl_class": "BS", "short_text": "Test GL Two", "crcy": "INR",
         "bal": -50.0, "debit": 0.0, "credit": 10.0, "units": {"1": -60.0}},
    ]
    return {"raw_rows": raw_rows, "tb_rows": tb_rows, "unit_order": ["1", "2"]}


def _load(xlsx_bytes: bytes):
    buf_f, buf_v = io.BytesIO(xlsx_bytes), io.BytesIO(xlsx_bytes)
    return openpyxl.load_workbook(buf_f, data_only=False), openpyxl.load_workbook(buf_v, data_only=True)


class TestSyntheticPayload:
    def test_builds_without_error_and_zip_integrity(self):
        data = tbcm.build(_synthetic_payload())
        assert isinstance(data, bytes) and len(data) > 0
        z = zipfile.ZipFile(io.BytesIO(data))
        assert z.testzip() is None

    def test_payload_error_on_missing_required_key(self):
        with pytest.raises(tbcm.PayloadError):
            tbcm.build({"raw_rows": []})

    def test_exact_sheet_names_including_trailing_space(self):
        """The exact naming contract docs/migration/final-workbook-forensics.md Sec.3.7 found
        genuinely unresolved in the task's own spec but the EXECUTION AUTHORIZATION prompt settled
        (Decision 2): `TB Current month ` -- WITH the trailing space."""
        assert tbcm.TB_CURRENT_MONTH_SHEET == "TB Current month "
        data = tbcm.build(_synthetic_payload())
        wbf, _ = _load(data)
        assert "TB Current month " in wbf.sheetnames
        assert "TB Current month" not in wbf.sheetnames   # the un-trailing-spaced string must not ALSO exist
        assert "RAW TB" in wbf.sheetnames

    def test_gl_column_is_a_static_value_not_a_formula(self):
        data = tbcm.build(_synthetic_payload())
        wbf, _ = _load(data)
        ws = wbf[tbcm.TB_CURRENT_MONTH_SHEET]
        v = ws.cell(row=6, column=4).value   # D6, first data row
        assert v == 1000000 and not (isinstance(v, str) and v.startswith("="))

    def test_bcf_debit_credit_and_units_are_sheet_qualified_vlookup_formulas(self):
        data = tbcm.build(_synthetic_payload())
        wbf, _ = _load(data)
        ws = wbf[tbcm.TB_CURRENT_MONTH_SHEET]
        for col in (7, 8, 9, 12, 13):   # G, H, I, L, M (first two unit columns -- reference layout L..Z)
            v = ws.cell(row=6, column=col).value
            assert isinstance(v, str) and v.startswith("=IFERROR(VLOOKUP("), (col, v)
            assert "'RAW TB'!$D$" in v, (col, v)

    def test_balance_column_is_a_same_row_cell_reference_not_a_vlookup(self):
        """Column J (=G+H-I): the exact figure a future `PL `/`BS ` build will VLOOKUP by column
        offset 7 (docs/migration/final-workbook-forensics.md Sec.5) -- must be a plain same-row
        arithmetic formula, never itself another VLOOKUP."""
        data = tbcm.build(_synthetic_payload())
        wbf, _ = _load(data)
        ws = wbf[tbcm.TB_CURRENT_MONTH_SHEET]
        assert ws.cell(row=6, column=10).value == "=$G6+$H6-$I6"
        assert ws.cell(row=7, column=10).value == "=$G7+$H7-$I7"

    def test_generated_workbook_has_zero_external_links(self):
        data = tbcm.build(_synthetic_payload())
        z = zipfile.ZipFile(io.BytesIO(data))
        assert not any(n.startswith("xl/externalLinks/") for n in z.namelist())

    def test_cached_values_match_an_independent_python_vlookup_simulation(self):
        """Never trust the workbook to grade itself: re-derive every cached BCF/Debit/Credit/
        Balance/unit value directly from `raw_rows` in plain Python (a dict keyed by GL, exactly
        what Excel's own VLOOKUP does) and assert the CACHED value the builder wrote matches --
        independent of whatever the formula TEXT says."""
        payload = _synthetic_payload()
        data = tbcm.build(payload)
        _, wbv = _load(data)
        ws = wbv[tbcm.TB_CURRENT_MONTH_SHEET]
        by_gl = {r["gl"]: r for r in payload["raw_rows"]}
        for r in payload["tb_rows"]:
            row = r["row_no"]   # row_no IS the real sheet row number already
            src = by_gl[r["gl"]]
            assert ws.cell(row=row, column=7).value == pytest.approx(src["bal"], abs=1e-4)
            assert ws.cell(row=row, column=8).value == pytest.approx(src["debit"], abs=1e-4)
            assert ws.cell(row=row, column=9).value == pytest.approx(src["credit"], abs=1e-4)
            assert ws.cell(row=row, column=10).value == pytest.approx(src["bal"] + src["debit"] - src["credit"], abs=1e-4)
            for ui, code in enumerate(payload["unit_order"]):
                expected = (src.get("units") or {}).get(code, 0.0)
                assert ws.cell(row=row, column=12 + ui).value == pytest.approx(expected, abs=1e-4)


class TestRealPayload:
    @needs_real_payload
    def test_row_counts_match_the_documented_wf1_wf4_baseline(self, real_tb_rows):
        assert len(real_tb_rows) == 386
        assert sum(1 for r in real_tb_rows if r["gl_class"] == "BS") == 213
        assert sum(1 for r in real_tb_rows if r["gl_class"] == "PL") == 173
        for r in real_tb_rows:
            assert len(r["units"]) == 15

    @needs_real_payload
    def test_real_payload_builds_and_recomputes_cleanly(self, real_tb_rows):
        payload = {"raw_rows": real_tb_rows, "tb_rows": real_tb_rows, "unit_order": UNIT_ORDER}
        data = tbcm.build(payload)
        wbf, wbv = _load(data)
        ws_v = wbv[tbcm.TB_CURRENT_MONTH_SHEET]
        by_gl = {r["gl"]: r for r in real_tb_rows}
        checked = 0
        for r in real_tb_rows:
            row = r["row_no"]   # row_no IS the real sheet row number already (6..391)
            src = by_gl[r["gl"]]
            assert ws_v.cell(row=row, column=10).value == pytest.approx(
                src["bal"] + src["debit"] - src["credit"], abs=1e-4)
            checked += 1
        assert checked == 386

    @needs_real_payload
    def test_real_payload_has_no_error_tokens_in_cached_values(self, real_tb_rows):
        payload = {"raw_rows": real_tb_rows, "tb_rows": real_tb_rows, "unit_order": UNIT_ORDER}
        data = tbcm.build(payload)
        _, wbv = _load(data)
        toks = ("#REF!", "#DIV/0!", "#VALUE!", "#N/A", "#NAME?", "#NUM!")
        for sheet in (tbcm.RAW_TB_SHEET, tbcm.TB_CURRENT_MONTH_SHEET):
            ws = wbv[sheet]
            for row in ws.iter_rows():
                for cell in row:
                    s = "" if cell.value is None else str(cell.value)
                    for t in toks:
                        assert t not in s, (sheet, cell.coordinate, s)
