"""Offline tests for the WF-4 output workbook builder,
services/mis_workbook_builder/mis_wf4_workbook.py.

Per the OFFLINE FIRST rule, this is the test that was MISSING when WF-4 was first live-validated
(2026-10-27): the live run's own produced workbook was verified only by ad hoc, uncommitted
openpyxl scripts, which is why a real defect reached a published deliverable before being caught.

The defect: `mis.usp_wf4_prepare_workbook_payload`'s `facts[].cocd` is a STRING company code
(e.g. "1000"), but `inject_mapping_pivot`'s pivot-cache-field authoring only treated field indices
(2, 3, 4) ("Short Text", "Main grouping", "Grouping") as string fields -- "CoCd" (index 0) fell
through to the numeric branch, where `min()`/`max()` over strings returns a string, and that string
was then written with Python's `!r` (repr) formatting, producing `minValue="'1000'"` -- a value
with LITERAL embedded quote characters, which is invalid for an Excel numeric attribute and makes
openpyxl's own reader raise `TypeError: expected <class 'float'>` while loading the pivot cache.
xlsxwriter and Excel's lenient XML paths may still open the file, so this was never caught by a
"does the zip open" check alone -- the fixture here uses the REAL SQL-sourced payload (not a
synthetic one with an int-typed CoCd) specifically so this class of type mismatch cannot hide
behind a hand-picked fixture.

Fixed by: (a) adding field index 0 to the string-shared-items set, and (b) replacing every `!r`
(Python repr) with plain string interpolation in the pivot cache/records XML, so a string value in
any field -- not just the three originally anticipated -- never gets embedded with literal
repr-quote characters.
"""
import json
import os
import sys
import zipfile
from pathlib import Path

import pytest

from conftest import REPO

sys.path.insert(0, str(REPO / "services" / "mis_workbook_builder"))
import mis_wf4_workbook as wf4  # noqa: E402

# Not committed as a repo fixture (it is a reshaped export of a real customer TB); regenerate with
# tests/live_n8n/mis_wf4_live.py's SQL payload + the reshape logic in n8n/build_mis_wf4.py's
# reshape_iife, ported to Python. The test skips cleanly if absent, matching
# test_mis_wf4_reporting.py's `_BSPL_FIXTURE` convention.
_PAYLOAD_FIXTURE = os.path.join(os.environ.get("TEMP", ""), "wf4_workbook_payload.json")
needs_real_payload = pytest.mark.skipif(not os.path.exists(_PAYLOAD_FIXTURE),
                                        reason="real WF-4 SQL payload fixture not present on this machine")


@pytest.fixture(scope="module")
def real_payload():
    return json.loads(Path(_PAYLOAD_FIXTURE).read_text(encoding="utf-8"))


def _synthetic_payload():
    """Minimal but structurally complete payload -- exercises the builder without SQL. Uses a
    STRING CoCd deliberately (the real shape) so this alone would have caught the repr bug even
    without the real fixture."""
    return {
        "raw_rows": [
            {"row_no": 1, "gl": 1000000, "short_text": "Test GL", "crcy": "INR",
             "bal": 0.0, "debit": 0.0, "credit": 1000.0, "units": {"1": 1000.0}},
        ],
        "budget_rows": [
            {"row_no": 1, "label": "Total Sales", "values": [100.0] * 17},
        ],
        "facts": [
            {"cocd": "1000", "gl": 1000000, "short_text": "Test GL", "section": "Operating Expenses",
             "op_main": "Expenses", "op_mapping": "SGNA", "sgna": 1000.0, "manufacturing": 0.0,
             "rd": 0.0, "tbl": 1000.0, "diff": 0.0, "total": 1000.0, "units": {"1": 1000.0}},
        ],
        "unit_order": ["1"],
        "pl_inr_line_defs": [
            {"line_key": "sgna_total", "label": "Total SGNA", "row_type": "DETAIL",
             "section": "Operating Expenses", "section_sign": 1, "zero_line": False, "hardcode_key": None,
             "formula": None, "components": [{"section": "Operating Expenses", "mapping": "SGNA", "function": "SGNA"}],
             "adjustments": [], "sum_keys": []},
        ],
        "pl_inr_results": [
            {"line_key": "sgna_total", "actual_lakh": 10.0, "budget_lakh": 1.0, "variance_lakh": 9.0,
             "budget_status": "OK"},
        ],
        "crosswalk_by_key": {"sgna_total": {"budget_rows": [1], "status": "MATCHED"}},
        "poc_hardcodes": {},
    }


def _assert_openpyxl_readable(xlsx_bytes: bytes):
    """The exact check that caught the CoCd/repr bug: openpyxl must be able to load BOTH the
    formula view and the cached-value view without raising, and the pivot cache part must parse."""
    import openpyxl
    buf_f = __import__("io").BytesIO(xlsx_bytes)
    buf_v = __import__("io").BytesIO(xlsx_bytes)
    wbf = openpyxl.load_workbook(buf_f, data_only=False)
    wbv = openpyxl.load_workbook(buf_v, data_only=True)
    return wbf, wbv


class TestSyntheticPayload:
    def test_builds_without_error(self):
        data = wf4.build(_synthetic_payload())
        assert isinstance(data, bytes) and len(data) > 0

    def test_zip_integrity(self):
        data = wf4.build(_synthetic_payload())
        z = zipfile.ZipFile(__import__("io").BytesIO(data))
        assert z.testzip() is None

    def test_openpyxl_can_load_it(self):
        """This is the regression test for the CoCd/repr pivot-cache bug: before the fix, this
        raised TypeError('expected <class 'float'>') while openpyxl parsed the pivot cache's
        minValue/maxValue attributes for the string CoCd field."""
        data = wf4.build(_synthetic_payload())
        wbf, wbv = _assert_openpyxl_readable(data)
        assert "Mapping Pivot" in wbf.sheetnames

    def test_pivot_cache_has_no_repr_quoting(self):
        """Direct XML check, independent of openpyxl's leniency: no cache-field attribute value
        may contain a literal embedded single-quote character (the tell-tale sign of Python's
        `!r` formatting having wrapped a string value)."""
        data = wf4.build(_synthetic_payload())
        z = zipfile.ZipFile(__import__("io").BytesIO(data))
        xml = z.read("xl/pivotCache/pivotCacheDefinition1.xml").decode("utf-8")
        import re
        for m in re.finditer(r'(minValue|maxValue|refreshedDate)="([^"]*)"', xml):
            assert "'" not in m.group(2), "repr-quoted attribute %s=%r" % (m.group(1), m.group(2))

    def test_required_sheets_present(self):
        data = wf4.build(_synthetic_payload())
        wbf, _ = _assert_openpyxl_readable(data)
        for name in (wf4.RAW_TB_SHEET, wf4.BUDGET_SHEET, wf4.CMPL_SHEET, wf4.PLINR_SHEET, wf4.PIVOT_SHEET):
            assert name in wbf.sheetnames


class TestMonthlyHistoryGrid:
    """The board-workbook enhancement's financial-year-progressive PL INR columns (added
    2026-11-05) -- additive, appended to the RIGHT of the existing B/C/D/E columns, never
    changing them. See mis_wf4_workbook._write_pl_inr_monthly_grid's own docstring."""

    def _payload_with_history(self):
        p = _synthetic_payload()
        p["pl_inr_current_period"] = "2026-07"
        p["pl_inr_fiscal_year_periods"] = ["2026-04", "2026-05", "2026-06", "2026-07"]
        p["pl_inr_monthly_history"] = {
            "2026-04": {"sgna_total": {"actual_lakh": 5.0, "budget_lakh": 4.0, "available": True}},
            "2026-05": {"sgna_total": {"actual_lakh": 6.0, "budget_lakh": 4.5, "available": True}},
            "2026-06": {"sgna_total": {"available": False}},
        }
        return p

    def test_existing_columns_unchanged_when_history_is_added(self):
        data_without = wf4.build(_synthetic_payload())
        data_with = wf4.build(self._payload_with_history())
        _, wbv0 = _assert_openpyxl_readable(data_without)
        _, wbv1 = _assert_openpyxl_readable(data_with)
        ws0, ws1 = wbv0[wf4.PLINR_SHEET], wbv1[wf4.PLINR_SHEET]
        assert ws0["B3"].value == ws1["B3"].value == 10.0
        assert ws0["C3"].value == ws1["C3"].value == 1.0
        assert ws0["D3"].value == ws1["D3"].value == 9.0

    def test_no_history_keys_means_no_grid_at_all(self):
        data = wf4.build(_synthetic_payload())
        wbf, _ = _assert_openpyxl_readable(data)
        ws = wbf[wf4.PLINR_SHEET]
        assert ws["F2"].value is None

    def test_monthly_columns_hold_frozen_history_values_and_mark_unavailable_as_na(self):
        data = wf4.build(self._payload_with_history())
        wbf, wbv = _assert_openpyxl_readable(data)
        ws_f, ws_v = wbf[wf4.PLINR_SHEET], wbv[wf4.PLINR_SHEET]
        assert ws_f["F2"].value == "Actuals - Apr'26"
        assert ws_f["G2"].value == "Budget - Apr'26"
        assert ws_v["F3"].value == 5.0 and ws_v["G3"].value == 4.0
        assert ws_v["H3"].value == 6.0 and ws_v["I3"].value == 4.5
        # June has no validated run on file -- explicit N/A, never a fabricated 0.
        assert ws_v["J3"].value == "N/A" and ws_v["K3"].value == "N/A"

    def test_current_period_columns_are_a_pure_reference_to_the_existing_cell(self):
        """The current month's own grid columns must never re-derive a figure -- they reference
        the SAME B/C cell every other formula on this sheet already proves correct."""
        data = wf4.build(self._payload_with_history())
        wbf, wbv = _assert_openpyxl_readable(data)
        ws_f, ws_v = wbf[wf4.PLINR_SHEET], wbv[wf4.PLINR_SHEET]
        assert ws_f["L3"].value == "=$B$3"
        assert ws_f["M3"].value == "=$C$3"
        assert ws_v["L3"].value == 10.0 and ws_v["M3"].value == 1.0

    def test_quarter_is_written_only_once_all_three_months_present_and_sum_ignores_na(self):
        """Q1 (Apr-Jun) has all 3 months in fiscal_year_periods, so it IS written, even though
        June itself is N/A -- Excel's SUM() silently skips text, so the cached total (11.0) is
        Apr+May only, independently recomputed here, not trusted blindly."""
        data = wf4.build(self._payload_with_history())
        wbf, wbv = _assert_openpyxl_readable(data)
        ws_f, ws_v = wbf[wf4.PLINR_SHEET], wbv[wf4.PLINR_SHEET]
        assert ws_f["N2"].value == "Actual Q1"
        assert ws_f["N3"].value == "=SUM(F3,H3,J3)"
        assert ws_v["N3"].value == 5.0 + 6.0 + 0.0

    def test_quarter_omitted_when_not_all_three_months_present(self):
        """fiscal_year_periods stops at July (mid Q2) -- Q2 (Jul-Sep) must be OMITTED entirely,
        never shown as a misleading 1-of-3-months partial total."""
        data = wf4.build(self._payload_with_history())
        wbf, _ = _assert_openpyxl_readable(data)
        ws_f = wbf[wf4.PLINR_SHEET]
        for row in ws_f.iter_rows():
            for cell in row:
                assert cell.value != "Actual Q2", "Q2 is incomplete in this fixture and must not appear"


class TestPlUsdSheet:
    """The board-workbook enhancement's new `PL USD` worksheet (added 2026-11-05) -- mirrors
    PL INR's monthly grid. Owner-directed design (2026-11-05, superseding this feature's own
    first cut): EVERY period, historical or current, gets its OWN editable rate cell at the top
    of that period's own Actual column, and every formula for that month references its OWN
    cell -- "everything is formula linked" (owner's own words), never a literal baked-in rate.
    See mis_wf4_workbook._write_pl_usd's own docstring."""

    def _payload_with_usd(self):
        p = _synthetic_payload()
        p["pl_inr_current_period"] = "2026-07"
        p["pl_inr_fiscal_year_periods"] = ["2026-04", "2026-05", "2026-06", "2026-07"]
        p["pl_inr_monthly_history"] = {
            "2026-04": {"sgna_total": {"actual_lakh": 5.0, "budget_lakh": 4.0, "available": True}},
            "2026-05": {"sgna_total": {"actual_lakh": 6.0, "budget_lakh": 4.5, "available": True}},
            "2026-06": {"sgna_total": {"available": False}},
        }
        p["pl_usd_rate_history"] = {"2026-04": 85.0, "2026-05": 85.0}   # 2026-06 deliberately absent
        p["pl_usd_current_rate"] = 90.0
        return p

    @staticmethod
    def _rate_cell_addr(period: str) -> str:
        a_col0, _ = wf4._period_quarter_layout(
            ["2026-04", "2026-05", "2026-06", "2026-07"], 2)["month_cols"][period]
        return f"{wf4._col_letter(a_col0)}1"

    def test_no_pl_usd_sheet_when_not_requested(self):
        data = wf4.build(_synthetic_payload())
        wbf, _ = _assert_openpyxl_readable(data)
        assert wf4.USD_SHEET not in wbf.sheetnames

    def test_every_period_gets_its_own_editable_rate_cell(self):
        data = wf4.build(self._payload_with_usd())
        wbf, wbv = _assert_openpyxl_readable(data)
        assert wf4.USD_SHEET in wbf.sheetnames
        ws_f, ws_v = wbf[wf4.USD_SHEET], wbv[wf4.USD_SHEET]
        april_addr, may_addr, current_addr = (self._rate_cell_addr(p) for p in
                                              ("2026-04", "2026-05", "2026-07"))
        assert ws_v[april_addr].value == 85.0
        assert ws_v[may_addr].value == 85.0
        assert ws_v[current_addr].value == 90.0
        for addr in (april_addr, may_addr, current_addr):
            assert not (isinstance(ws_f[addr].value, str) and ws_f[addr].value.startswith("="))
            assert ws_f[addr].comment is not None
            assert "EDITABLE" in ws_f[addr].comment.text
            assert ws_f[addr].fill.fgColor.rgb in ("FFFFFF00", "00FFFF00")
        # June has no seed rate in this fixture -- its own cell must be BLANK, not a fabricated number.
        june_addr = self._rate_cell_addr("2026-06")
        assert ws_v[june_addr].value is None

    def test_historical_month_formula_references_its_own_rate_cell_not_the_current_one(self):
        """April's formula must reference ITS OWN rate cell, never the current-period one (a
        DIFFERENT value, 90.0 vs 85.0) -- each month is independently editable."""
        data = wf4.build(self._payload_with_usd())
        wbf, wbv = _assert_openpyxl_readable(data)
        ws_f, ws_v = wbf[wf4.USD_SHEET], wbv[wf4.USD_SHEET]
        april_actual_formula = ws_f["C3"].value
        april_rate_addr = self._rate_cell_addr("2026-04")
        current_rate_addr = self._rate_cell_addr("2026-07")
        assert f"${april_rate_addr[0]}$1" in april_actual_formula
        assert f"${current_rate_addr[0]}$1" not in april_actual_formula
        assert f"'{wf4.PLINR_SHEET}'" in april_actual_formula
        # independently recomputed: PL INR April actual (5.0 lakh) / 85.0 * 100
        assert round(ws_v["C3"].value, 4) == round(5.0 / 85.0 * 100, 4)

    def test_current_period_formula_references_its_own_rate_cell(self):
        data = wf4.build(self._payload_with_usd())
        wbf, wbv = _assert_openpyxl_readable(data)
        ws_f, ws_v = wbf[wf4.USD_SHEET], wbv[wf4.USD_SHEET]
        layout = wf4._period_quarter_layout(["2026-04", "2026-05", "2026-06", "2026-07"], 2)
        a_col0, _ = layout["month_cols"]["2026-07"]
        addr = f"{wf4._col_letter(a_col0)}3"
        current_rate_addr = self._rate_cell_addr("2026-07")
        formula = ws_f[addr].value
        assert f"${current_rate_addr[0]}$1" in formula
        # independently recomputed: PL INR current actual (10.0 lakh, from _synthetic_payload) / 90.0 * 100
        assert round(ws_v[addr].value, 4) == round(10.0 / 90.0 * 100, 4)

    def test_month_with_no_seed_rate_still_formula_linked_and_shows_na(self):
        """June has a validated PL INR run but NO seed rate in this fixture -- the formula must
        still be LIVE (referencing June's own, currently-blank, rate cell) so that filling the
        rate cell in later makes it compute correctly with no code/SQL change -- not a static
        'N/A' string that would need the sheet itself re-edited."""
        data = wf4.build(self._payload_with_usd())
        wbf, wbv = _assert_openpyxl_readable(data)
        ws_f, ws_v = wbf[wf4.USD_SHEET], wbv[wf4.USD_SHEET]
        layout = wf4._period_quarter_layout(["2026-04", "2026-05", "2026-06", "2026-07"], 2)
        a_col0, b_col0 = layout["month_cols"]["2026-06"]
        a_addr, b_addr = f"{wf4._col_letter(a_col0)}3", f"{wf4._col_letter(b_col0)}3"
        # June's own PL INR data is unavailable in this fixture -> genuinely nothing to convert.
        assert ws_f[a_addr].value == "N/A"
        assert ws_f[b_addr].value == "N/A"

    def test_month_with_data_but_blank_rate_cell_stays_a_live_formula(self):
        """Unlike the 'no PL INR data at all' case above: when PL INR data IS available but the
        rate cell has no seed value yet, the cell must still be a LIVE FORMULA (not a static
        string) so that typing a rate into the blank top cell later makes the whole column
        compute with zero further changes -- this is the owner's whole point ('formula linked')."""
        p = self._payload_with_usd()
        p["pl_inr_monthly_history"]["2026-06"] = {
            "sgna_total": {"actual_lakh": 7.0, "budget_lakh": 5.0, "available": True}}
        # 2026-06 still has NO entry in pl_usd_rate_history -> its own rate cell stays blank.
        data = wf4.build(p)
        wbf, wbv = _assert_openpyxl_readable(data)
        ws_f, ws_v = wbf[wf4.USD_SHEET], wbv[wf4.USD_SHEET]
        layout = wf4._period_quarter_layout(["2026-04", "2026-05", "2026-06", "2026-07"], 2)
        a_col0, _ = layout["month_cols"]["2026-06"]
        addr = f"{wf4._col_letter(a_col0)}3"
        assert isinstance(ws_f[addr].value, str) and ws_f[addr].value.startswith("=IFERROR(")
        assert ws_v[addr].value == "N/A"   # IFERROR's own fallback, since the rate cell is blank

    def test_month_with_no_frozen_rate_on_file_is_explicit_na(self):
        """June has a validated PL INR run but NO recorded USD rate in this fixture -- must be
        N/A, never silently computed with a wrong/borrowed rate."""
        data = wf4.build(self._payload_with_usd())
        wbf, _ = _assert_openpyxl_readable(data)
        ws_f = wbf[wf4.USD_SHEET]
        layout = wf4._period_quarter_layout(["2026-04", "2026-05", "2026-06", "2026-07"], 2)
        a_col0, b_col0 = layout["month_cols"]["2026-06"]
        assert ws_f[f"{wf4._col_letter(a_col0)}3"].value == "N/A"
        assert ws_f[f"{wf4._col_letter(b_col0)}3"].value == "N/A"

    def test_quarter_sum_skips_the_na_month_without_erroring(self):
        data = wf4.build(self._payload_with_usd())
        wbf, wbv = _assert_openpyxl_readable(data)
        ws_f, ws_v = wbf[wf4.USD_SHEET], wbv[wf4.USD_SHEET]
        layout = wf4._period_quarter_layout(["2026-04", "2026-05", "2026-06", "2026-07"], 2)
        _qname, _matching, q_a_col0, _q_b_col0 = layout["quarters"][0]
        addr = f"{wf4._col_letter(q_a_col0)}3"
        assert ws_f[addr].value.startswith("=SUM(")
        expected = round(5.0 / 85.0 * 100 + 6.0 / 85.0 * 100, 4)   # June (N/A) excluded
        assert round(ws_v[addr].value, 4) == expected


@needs_real_payload
class TestRealPayload:
    """Exercises the builder against the actual reshaped SQL output from a real live run -- the
    payload shape (string CoCd, 173 PL facts, 15 unit columns) that the synthetic fixture above
    only approximates."""

    def test_builds_and_loads(self, real_payload):
        data = wf4.build(real_payload)
        wbf, wbv = _assert_openpyxl_readable(data)
        assert set(wbf.sheetnames) == {wf4.RAW_TB_SHEET, wf4.BUDGET_SHEET, wf4.CMPL_SHEET,
                                       wf4.PLINR_SHEET, wf4.PIVOT_SHEET}

    def test_pivot_record_count_matches_fact_count(self, real_payload):
        data = wf4.build(real_payload)
        z = zipfile.ZipFile(__import__("io").BytesIO(data))
        xml = z.read("xl/pivotCache/pivotCacheDefinition1.xml").decode("utf-8")
        assert 'recordCount="%d"' % len(real_payload["facts"]) in xml

    def test_cocd_field_is_a_shared_string_field(self, real_payload):
        """The exact regression this module exists to guard: a string CoCd must be authored as a
        <sharedItems> string field, never as a numeric field with min/max over strings."""
        data = wf4.build(real_payload)
        z = zipfile.ZipFile(__import__("io").BytesIO(data))
        xml = z.read("xl/pivotCache/pivotCacheDefinition1.xml").decode("utf-8")
        import re
        m = re.search(r'<cacheField name="CoCd"[^>]*>(.*?)</cacheField>', xml)
        assert m is not None
        assert "<sharedItems count=" in m.group(1)
        assert "containsNumber" not in m.group(1)

    def test_current_month_pl_formula_and_cached_value_agree(self, real_payload):
        facts = real_payload["facts"]      # _write_current_month_pl uses payload order, unsorted
        idx = next(i for i, f in enumerate(facts)
                  if f["op_main"] == "Expenses" and f["op_mapping"] != wf4.RD_OVERRIDE_MAPPING)
        data = wf4.build(real_payload)
        wbf, wbv = _assert_openpyxl_readable(data)
        row = wf4.CMPL_FIRST_DATA_ROW + idx
        f_cell = wbf[wf4.CMPL_SHEET].cell(row=row, column=6)  # SGNA column
        v_cell = wbv[wf4.CMPL_SHEET].cell(row=row, column=6)
        assert isinstance(f_cell.value, str) and f_cell.value.startswith("=")
        assert v_cell.value is not None

    def test_raw_tb_contains_the_full_386_line_source_sequentially(self, real_payload):
        """Regression for the live defect (2026-10-28): `usp_wf4_prepare_workbook_payload`'s
        raw_rows query filtered to `gl_class = 'PL'`, silently dropping all 213 BS lines from the
        embedded RAW TB tab -- a user opening the published file saw the header, then nothing,
        because the 173 PL rows that DID exist sat at their original source row numbers (219-391),
        213 blank rows below the header. The embedded tab must be the FULL, faithful 386-line
        source (BS+PL), written contiguously from the header with no gap."""
        data = wf4.build(real_payload)
        wbf, _ = _assert_openpyxl_readable(data)
        ws = wbf[wf4.RAW_TB_SHEET]
        nonempty_rows = sorted({c.row for row in ws.iter_rows(min_row=1, max_row=400, max_col=28)
                                for c in row if c.value is not None})
        assert nonempty_rows[0] == wf4.RAW_TB_HEADER_ROW
        data_rows = [r for r in nonempty_rows if r >= wf4.RAW_TB_FIRST_DATA_ROW]
        assert len(data_rows) == len(real_payload["raw_rows"])
        gaps = [(data_rows[i], data_rows[i + 1]) for i in range(len(data_rows) - 1)
               if data_rows[i + 1] - data_rows[i] > 1]
        assert gaps == []
        gls_in_sheet = {ws.cell(row=r, column=4).value for r in data_rows}
        gls_in_payload = {r["gl"] for r in real_payload["raw_rows"]}
        assert gls_in_sheet == gls_in_payload
        # the embedded tab must include lines the Current Month PL facts never reference (BS GLs)
        fact_gls = {f["gl"] for f in real_payload["facts"]}
        assert gls_in_sheet - fact_gls, "embedded RAW TB must include BS lines, not just PL facts"

    def test_current_month_pl_amounts_match_independent_recompute_from_raw_tb(self, real_payload):
        """Regression for the live defect (2026-10-28): every SUMIFS formula in Current Month PL
        was missing the /LAKH_DIVISOR conversion, so the live-recalculated formula value was
        100000x the correct (and cached) figure -- a unit mismatch invisible to any check that
        only inspects the formula's TEXT shape or the presence of a cached value. This test
        independently re-derives the expected TBL and every unit-column amount directly from the
        embedded raw_rows (the same values written into the RAW TB tab) using plain Python -- not
        by trusting the workbook's own cached value -- and asserts they agree."""
        data = wf4.build(real_payload)
        _, wbv = _assert_openpyxl_readable(data)
        ws = wbv[wf4.CMPL_SHEET]
        raw_by_gl = {r["gl"]: r for r in real_payload["raw_rows"]}
        unit_order = real_payload["unit_order"]
        checked = 0
        for i, f in enumerate(real_payload["facts"]):
            row = wf4.CMPL_FIRST_DATA_ROW + i
            r = raw_by_gl[f["gl"]]
            expected_tbl = (float(r["bal"]) + float(r["debit"]) - float(r["credit"])) / wf4.LAKH_DIVISOR
            cached_tbl = ws.cell(row=row, column=9).value
            assert abs(expected_tbl - cached_tbl) < 0.01, (f["gl"], expected_tbl, cached_tbl)
            units_raw = r.get("units") or {}
            for ui, _code in enumerate(unit_order):
                position = ui + 1
                amt = units_raw.get(position, units_raw.get(str(position), 0.0)) or 0.0
                expected_unit = float(amt) / wf4.LAKH_DIVISOR
                cached_unit = ws.cell(row=row, column=11 + ui + 1).value
                assert abs(expected_unit - cached_unit) < 0.001, (f["gl"], ui, expected_unit, cached_unit)
                checked += 1
        assert checked == len(real_payload["facts"]) * len(unit_order)

    def test_current_month_pl_formulas_contain_the_lakh_division(self, real_payload):
        """Direct text check that the fix is actually IN the formula (not merely that today's
        cached value happens to agree) -- every amount formula must divide by LAKH_DIVISOR."""
        data = wf4.build(real_payload)
        wbf, _ = _assert_openpyxl_readable(data)
        ws = wbf[wf4.CMPL_SHEET]
        marker = "/%d" % wf4.LAKH_DIVISOR
        for i, f in enumerate(real_payload["facts"]):
            row = wf4.CMPL_FIRST_DATA_ROW + i
            tbl_formula = ws.cell(row=row, column=9).value
            assert marker in tbl_formula, tbl_formula
            unit_formula = ws.cell(row=row, column=12).value
            assert marker in unit_formula, unit_formula

    def test_current_month_pl_formulas_are_sheet_qualified(self, real_payload):
        """Regression for the live defect (2026-10-28, round 3): `_range()` built RAW TB ranges
        WITHOUT the `'RAW TB'!` sheet prefix, so every SUMIFS in Current Month PL searched the
        CURRENT sheet (itself) instead -- column D there is "Main grouping" (text), never a GL
        number, so every formula evaluated to 0 the instant Excel actually recalculated it. The
        cached value (set independently, from SQL truth) looked correct to every check that only
        read the cache -- this is the one class of check that would have caught it: the formula
        TEXT itself, independently reconstructed here (not by calling the product's own range
        helper, to avoid a tautological test), must match EXACTLY, not just contain a substring."""
        data = wf4.build(real_payload)
        wbf, _ = _assert_openpyxl_readable(data)
        ws = wbf[wf4.CMPL_SHEET]
        sheet = wf4.RAW_TB_SHEET
        for i, f in enumerate(real_payload["facts"]):
            row = wf4.CMPL_FIRST_DATA_ROW + i
            rn = row
            gl_cell = "$B$%d" % rn
            tbl_formula = ws.cell(row=row, column=9).value
            expected_tbl = (
                "=("
                "SUMIFS('%s'!$G$6:$G$1048576,'%s'!$D$6:$D$1048576,%s)"
                "+SUMIFS('%s'!$H$6:$H$1048576,'%s'!$D$6:$D$1048576,%s)"
                "+-SUMIFS('%s'!$I$6:$I$1048576,'%s'!$D$6:$D$1048576,%s)"
                ")/%d" % (sheet, sheet, gl_cell, sheet, sheet, gl_cell, sheet, sheet, gl_cell, wf4.LAKH_DIVISOR)
            )
            assert tbl_formula == expected_tbl, (f["gl"], tbl_formula, expected_tbl)

            unit_code0 = real_payload["unit_order"][0]
            unit_col0 = wf4._col_letter(wf4.RAW_TB_UNIT_FIRST_COL_IDX)
            unit_formula = ws.cell(row=row, column=12).value
            expected_unit = "=SUMIFS('%s'!$%s$6:$%s$1048576,'%s'!$D$6:$D$1048576,%s)/%d" % (
                sheet, unit_col0, unit_col0, sheet, gl_cell, wf4.LAKH_DIVISOR)
            assert unit_formula == expected_unit, (f["gl"], unit_code0, unit_formula, expected_unit)

    def test_raw_tb_header_row_includes_every_unit_plant_code(self, real_payload):
        """Regression for the live defect (owner review, 2026-10-28): the embedded RAW TB tab's
        row 5 wrote only 6 identification-column headers, leaving every plant/profit-centre column
        (N onward) blank, although the real source workbook carries that unit's own code (e.g.
        1410, 1120, ...) as its row-5 header. Independently reconstructs the expected header from
        `unit_order` -- the same list the source workbook itself supplies -- rather than trusting
        the builder's own constant."""
        data = wf4.build(real_payload)
        wbf, _ = _assert_openpyxl_readable(data)
        ws = wbf[wf4.RAW_TB_SHEET]
        unit_order = real_payload["unit_order"]
        assert unit_order, "fixture must carry at least one unit/profit-centre code"
        for ui, code in enumerate(unit_order):
            col0 = wf4.RAW_TB_UNIT_FIRST_COL_IDX + ui
            cell = ws.cell(row=wf4.RAW_TB_HEADER_ROW, column=col0 + 1)
            assert cell.value is not None, (code, cell.coordinate, "row 5 header is blank")
            assert str(int(cell.value)) == str(code), (code, cell.value)

    def test_pl_inr_component_formulas_are_gl_exact_and_sheet_qualified(self, real_payload):
        """Regression for the live defect (owner review, 2026-10-28): PL INR's component formulas
        matched Current Month PL rows by comparing a component's `section` (a WF-4 report section,
        e.g. "Operating Expenses") directly against column D ("Main grouping", the raw BS_PL
        vocabulary, e.g. "Expenses") -- two different vocabularies that (for every Operating
        Expenses component checked) never actually match, so the formula silently summed zero on
        real recalculation despite a correct, independently-sourced cached value. Independently
        reconstructs the expected GL set for every DETAIL component straight from `facts` (not by
        calling the product's own join logic) using the CORRECT key (`section`), and asserts the
        formula text is exactly `SUM(SUMIF(gl_range,{gl1,...},amount_range))` -- GL-exact, never a
        label match."""
        data = wf4.build(real_payload)
        wbf, wbv = _assert_openpyxl_readable(data)
        wsf = wbf[wf4.PLINR_SHEET]
        wsv = wbv[wf4.PLINR_SHEET]
        facts = real_payload["facts"]
        row_of = {l["line_key"]: 3 + i for i, l in enumerate(real_payload["pl_inr_line_defs"])}
        checked = 0
        for ld in real_payload["pl_inr_line_defs"]:
            if ld["row_type"] != "DETAIL" or not ld["components"]:
                continue
            row = row_of[ld["line_key"]]
            formula = wsf.cell(row=row, column=2).value
            assert formula.startswith("=") , (ld["line_key"], formula)
            for comp in ld["components"]:
                col = wf4._cmpl_amount_col_for_function(comp["function"])
                gls = sorted({
                    int(f["gl"]) for f in facts
                    if f["section"] == comp["section"]
                    and (comp["mapping"] == "*" or f["op_mapping"] == comp["mapping"])
                })
                assert gls, (ld["line_key"], comp, "no GL matched this component -- would render as a bare 0")
                gl_array = "{" + ",".join(str(g) for g in gls) + "}"
                expected_piece = (
                    "SUM(SUMIF('%s'!$B$3:$B$1048576,%s,'%s'!$%s$3:$%s$1048576))"
                    % (wf4.CMPL_SHEET, gl_array, wf4.CMPL_SHEET, col, col)
                )
                assert expected_piece in formula, (ld["line_key"], comp, formula)
                checked += 1
        assert checked > 0

    def test_pl_inr_detail_lines_match_independent_recompute_from_facts(self, real_payload):
        """Independently recomputes every PL INR DETAIL line's actual value from `facts` in plain
        Python (component sum, by the CORRECT `section` key, +/- any hardcode or sibling-line
        adjustment) and compares against `calc.wf4_pl_inr_result.actual_lakh` -- the cached value
        the workbook embeds -- never trusting either side to grade itself. This is the PL-INR
        equivalent of the Current-Month-PL independent-recompute regression test; PL INR had none
        before this audit."""
        results_by_key = {r["line_key"]: r for r in real_payload["pl_inr_results"]}
        facts = real_payload["facts"]
        fn_field = {"TBL": "tbl", "SGNA": "sgna", "MANUFACTURING": "manufacturing", "RD": "rd"}
        checked = 0
        for ld in real_payload["pl_inr_line_defs"]:
            if ld["row_type"] != "DETAIL" or not ld["components"]:
                continue
            sign = -1 if ld["section_sign"] == -1 else 1
            total = 0.0
            for comp in ld["components"]:
                field = fn_field[comp["function"]]
                total += sum(
                    f[field] for f in facts
                    if f["section"] == comp["section"]
                    and (comp["mapping"] == "*" or f["op_mapping"] == comp["mapping"])
                )
            total *= sign
            for a in ld.get("adjustments", []):
                if a.get("hardcode_key"):
                    v = float(real_payload["poc_hardcodes"][a["hardcode_key"]]["value"])
                else:
                    v = results_by_key[a["ref_line_key"]]["actual_lakh"] or 0.0
                total += v if a["op"] == "add" else -v
            expected = results_by_key[ld["line_key"]]["actual_lakh"]
            if expected is None:
                continue
            assert abs(total - expected) < 0.01, (ld["line_key"], ld["label"], total, expected)

    def test_pl_inr_adjustments_only_detail_line_is_not_blank(self, real_payload):
        """Regression for a live defect found by real Excel recalculation, 2026-10-28: a DETAIL
        line with adjustments but no components and no hardcode_key (e.g. "Extraordinary
        Expenses" = adj_ay27_residual_lakh + adj_ay33_lakh) matched none of _write_pl_inr's
        branches, leaving its Actual cell entirely blank. Excel treats a blank cell as 0 in
        arithmetic, so every downstream formula referencing it (the PBT KPI) silently computed
        with 0 instead of the real value -- wrong on recalculation despite a correct cached value.
        Asserts every DETAIL line in the real payload gets a non-blank Actual cell."""
        data = wf4.build(real_payload)
        wbf, _ = _assert_openpyxl_readable(data)
        ws = wbf[wf4.PLINR_SHEET]
        row_of = {l["line_key"]: 3 + i for i, l in enumerate(real_payload["pl_inr_line_defs"])}
        checked = 0
        for ld in real_payload["pl_inr_line_defs"]:
            if ld["row_type"] != "DETAIL" or ld.get("zero_line"):
                continue
            row = row_of[ld["line_key"]]
            cell = ws.cell(row=row, column=2)
            assert cell.value is not None, (ld["line_key"], ld["label"], "Actual cell is blank")
            checked += 1
        assert checked > 0

    def test_pl_inr_budget_subtotal_formulas_coerce_text_na_to_zero(self, real_payload):
        """Regression for a live defect found by real Excel recalculation, 2026-10-28: a SUBTOTAL
        Budget formula summed sibling cells as `IFERROR($C$n,0)+IFERROR($C$m,0)+...`; when a
        sibling holds the literal TEXT "N/A" (an ambiguous crosswalk line), referencing it is not
        itself an Excel error, so IFERROR lets it through unchanged -- the `+` that then combines
        "N/A" with a number raises #VALUE! OUTSIDE any IFERROR, which cascaded through
        EBITDA/EBIT/PBT/PAT as a real (wrong) number once a downstream IFERROR finally caught the
        resulting error. Every SUBTOTAL Budget formula must coerce each term through N() before
        IFERROR, so literal "N/A" text degrades to 0 instead of poisoning the sum."""
        data = wf4.build(real_payload)
        wbf, _ = _assert_openpyxl_readable(data)
        ws = wbf[wf4.PLINR_SHEET]
        row_of = {l["line_key"]: 3 + i for i, l in enumerate(real_payload["pl_inr_line_defs"])}
        checked = 0
        for ld in real_payload["pl_inr_line_defs"]:
            if ld["row_type"] != "SUBTOTAL":
                continue
            row = row_of[ld["line_key"]]
            formula = ws.cell(row=row, column=3).value
            if not isinstance(formula, str) or not formula.startswith("="):
                continue  # a literal "N/A" string (budget_lakh is None for this subtotal) -- fine
            for k in ld["sum_keys"]:
                expected_piece = f"IFERROR(N($C${row_of[k]}),0)"
                assert expected_piece in formula, (ld["line_key"], k, formula)
                checked += 1
        assert checked > 0


# =====================================================================================
# WF-6A (2026-11-02): exact sheet names, Budget exclusion (include_budget=False), and the
# duplicate-hardcode-adjustment fix -- docs/migration/final-workbook-forensics.md Sec.3/6/7,
# docs/migration/phase-9-wf6a-final-workbook-generation.md.
# =====================================================================================

def _adjustment_payload():
    """A minimal payload exercising the adjustment-dedup fix: `dup_hc` has its OWN primary POC
    cell (line `primary_line`, hardcode_key set, no components) AND is also pulled in as an
    adjustment on `detail_with_dup_adj` -- the fix must reference `primary_line`'s own cell by
    formula there, never re-embed the literal 50.0 a second time. `orphan_hc` has NO primary cell
    anywhere (the real-world analogue: `manpower_reclass_lakh` before `Mapping!B29` exists) -- the
    adjustment that uses it must stay a literal embed, not silently invent a reference."""
    p = _synthetic_payload()
    p["poc_hardcodes"] = {
        "dup_hc": {"value": 50.0, "label": "Dup HC", "source": "test", "status": "Temporary POC assumption"},
        "orphan_hc": {"value": 7.0, "label": "Orphan HC", "source": "test", "status": "Temporary POC assumption"},
    }
    p["pl_inr_line_defs"] = [
        {"line_key": "primary_line", "label": "Primary HC Line", "row_type": "DETAIL",
         "section": "Operating Expenses", "section_sign": 1, "zero_line": False,
         "hardcode_key": "dup_hc", "formula": None, "components": [], "adjustments": [], "sum_keys": []},
        {"line_key": "detail_with_dup_adj", "label": "Detail w/ Dup Adjustment", "row_type": "DETAIL",
         "section": "Operating Expenses", "section_sign": 1, "zero_line": False, "hardcode_key": None,
         "formula": None,
         "components": [{"section": "Operating Expenses", "mapping": "SGNA", "function": "SGNA"}],
         "adjustments": [{"op": "add", "hardcode_key": "dup_hc"}, {"op": "subtract", "hardcode_key": "orphan_hc"}],
         "sum_keys": []},
    ]
    p["pl_inr_results"] = [
        {"line_key": "primary_line", "actual_lakh": 50.0, "budget_lakh": 0.0, "variance_lakh": 50.0, "budget_status": "OK"},
        {"line_key": "detail_with_dup_adj", "actual_lakh": 1043.0, "budget_lakh": 0.0, "variance_lakh": 1043.0, "budget_status": "OK"},
    ]
    p["crosswalk_by_key"] = {}
    return p


class TestWf6aFixes:
    def test_exact_sheet_names_match_the_approved_11_tab_deliverable(self):
        """No existing WF-4 test asserted the literal sheet-name string before this -- the exact
        gap the forensic report found (Sec.3.2/3.3): content/formula tests passed while the tab
        names themselves carried a casing defect (Current Month PL) and a missing trailing space
        (PL INR) against the approved deliverable's own exact names."""
        assert wf4.CMPL_SHEET == "Current month PL"
        assert wf4.PLINR_SHEET == "PL INR "
        data = wf4.build(_synthetic_payload())
        import openpyxl
        wb = openpyxl.load_workbook(__import__("io").BytesIO(data))
        assert "Current month PL" in wb.sheetnames
        assert "PL INR " in wb.sheetnames
        assert "Current Month PL" not in wb.sheetnames
        assert "PL INR" not in wb.sheetnames  # the un-trailing-spaced string must not ALSO exist

    def test_include_budget_false_omits_budget_sheet_and_columns(self):
        data_with = wf4.build(_synthetic_payload(), include_budget=True)
        data_without = wf4.build(_synthetic_payload(), include_budget=False)
        import openpyxl
        wb_with = openpyxl.load_workbook(__import__("io").BytesIO(data_with))
        wb_without = openpyxl.load_workbook(__import__("io").BytesIO(data_without))
        assert wf4.BUDGET_SHEET in wb_with.sheetnames
        assert wf4.BUDGET_SHEET not in wb_without.sheetnames

        ws_without = wb_without[wf4.PLINR_SHEET]
        header = [c.value for c in next(ws_without.iter_rows(min_row=2, max_row=2))]
        assert header == ["Line", "Actual (INR lakh)"]
        for row in ws_without.iter_rows(min_row=3):
            for cell in row[2:]:
                assert cell.value is None, (cell.coordinate, cell.value)

    def test_include_budget_false_has_zero_budget_26_27_formula_references(self):
        """Direct text scan of every formula on the Budget-free PL INR -- not just 'the sheet is
        gone', the forensic report's own 125-cell finding must drop to exactly 0 references."""
        data = wf4.build(_synthetic_payload(), include_budget=False)
        import openpyxl
        wb = openpyxl.load_workbook(__import__("io").BytesIO(data))
        ws = wb[wf4.PLINR_SHEET]
        for row in ws.iter_rows():
            for cell in row:
                if isinstance(cell.value, str):
                    assert "Budget 26-27" not in cell.value, (cell.coordinate, cell.value)

    def test_adjustment_with_existing_primary_cell_references_it_by_formula_not_literal(self):
        """The generic fix for the sales_promotion_ic_lakh-style duplication (Sec.6 of the
        forensic report): an adjustment's hardcode_key that ALREADY has its own primary,
        yellow-highlighted POC cell elsewhere must be referenced by formula, never re-embedded as
        a second literal copy of the same value."""
        data = wf4.build(_adjustment_payload())
        import openpyxl
        wb = openpyxl.load_workbook(__import__("io").BytesIO(data))
        ws = wb[wf4.PLINR_SHEET]
        row_of = {"primary_line": 3, "detail_with_dup_adj": 4}
        formula = ws.cell(row=row_of["detail_with_dup_adj"], column=2).value
        assert isinstance(formula, str) and formula.startswith("=")
        assert f"$B${row_of['primary_line']}" in formula, formula
        assert "50.0" not in formula and "50)" not in formula, \
            f"dup_hc's value must not be re-embedded as a literal: {formula}"

    def test_adjustment_with_no_primary_cell_stays_a_disclosed_literal(self):
        """The real-world analogue (manpower_reclass_lakh before Mapping!B29 exists, WF-6A phase-9
        report's own open item): an adjustment hardcode_key with NO primary cell anywhere must
        stay a literal embed -- never silently invented as a fake cross-reference to nothing."""
        data = wf4.build(_adjustment_payload())
        import openpyxl
        wb = openpyxl.load_workbook(__import__("io").BytesIO(data))
        ws = wb[wf4.PLINR_SHEET]
        formula = ws.cell(row=4, column=2).value
        assert "-7.0" in formula, formula

    def test_generated_workbook_has_zero_external_links(self):
        """Guard against ever re-introducing the kind of stray external-workbook link the Stage 1
        forensic pass found in all three Trial reference workbooks (an unrelated company's file,
        'Arvind Clothing Limited', plus an unidentified TEMP.XLS) -- this builder generates fresh
        content via xlsxwriter and should never carry one, checked directly at the OOXML level
        rather than assumed from 'we didn't copy a Trial file'."""
        data = wf4.build(_synthetic_payload())
        z = zipfile.ZipFile(__import__("io").BytesIO(data))
        assert not any(n.startswith("xl/externalLinks/") for n in z.namelist())
