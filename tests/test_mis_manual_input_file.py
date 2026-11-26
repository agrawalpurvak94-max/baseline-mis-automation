"""WIRED INTO THE FINANCE UI (2026-11-20, revision phase): the Manual Entries upload tab reads a completed file with
`manual_input_file.parse` and stores it through mis.usp_manual_input_load. (Earlier the same day this reader was written but deliberately not
wired; the owner has since asked for the upload.) The current-month-only rules are in tests/test_mis_manual_upload.py.

Offline tests of the upload reader (tools/mis_tester_ui/manual_input_file.py) against the REAL builder output (round trip), plus the
refusal cases. No database. The round trip writes the Manual Entries tab with the builder's own writer and reads it back by key."""
from __future__ import annotations

import io
import os
import sys

import openpyxl
import pytest
import xlsxwriter

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
UI = os.path.join(ROOT, "tools", "mis_tester_ui")
sys.path.insert(0, os.path.join(ROOT, "services", "mis_workbook_builder"))
sys.path.insert(0, UI)
sys.path.insert(0, HERE)

import manual_input_file as mif  # noqa: E402
import mis_wf6a_manual_entries as me  # noqa: E402
import mis_wf6a_plant_sheets as plant  # noqa: E402
from test_mis_manual_entries_builder import APRIL, _rows, _build  # noqa: E402


def _builder_workbook(period="2026-04", values=APRIL) -> bytes:
    plan, _, _, _, _ = _build(_rows(period, values), period=period)
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    me.write(wb, plan)
    wb.close()
    return buf.getvalue()


def _edit(data: bytes, fn) -> bytes:
    wb = openpyxl.load_workbook(io.BytesIO(data))
    fn(wb["Manual Entries"])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _find_row(ws, key):
    for r in range(1, ws.max_row + 1):
        if ws.cell(r, 9).value == key:
            return r
    raise AssertionError(key)


class TestRoundTripWithTheBuildersOwnTab:
    def test_a_fresh_engine_tab_reads_back_every_loaded_value(self):
        res = mif.parse(_builder_workbook(), "2026-04")
        assert res["ok"], res["errors"]
        got = {v["key"]: v["amount"] for v in res["values"]}
        assert {k: round(got[k], 5) for k in APRIL} == {k: round(v, 5) for k, v in APRIL.items()}
        assert res["period"] == "2026-04" and len(res["sha256"]) == 64

    def test_the_reader_finds_the_columns_by_name_so_a_moved_column_still_reads(self):
        data = _edit(_builder_workbook(), lambda ws: ws.insert_cols(1))     # a new column A pushes every other column right
        res = mif.parse(data, "2026-04")
        assert res["ok"], res["errors"]
        assert len(res["values"]) == len(mif.parse(_builder_workbook(), "2026-04")["values"])

    def test_optional_blank_is_routine_info_not_an_error_and_not_a_warning(self):
        """blank optional rows are normal (COGS, Japan, re-allocation); a warning would force an acknowledgement tick on every run"""
        res = mif.parse(_builder_workbook(), "2026-04")
        assert res["ok"] and any("optional" in i for i in res["info"]) and not any("optional" in w for w in res["warnings"])


class TestRefusals:
    def test_another_months_workbook_is_refused(self):
        res = mif.parse(_builder_workbook("2026-04"), "2026-07")
        assert not res["ok"] and any("is for 2026-04, but you are uploading for 2026-07" in e for e in res["errors"])

    def test_a_text_amount_is_refused_with_its_cell(self):
        def put_text(ws):
            ws.cell(_find_row(ws, "meiji_sales_lakh"), 3).value = "2,208 lakh"
        res = mif.parse(_edit(_builder_workbook(), put_text), "2026-04")
        assert not res["ok"] and any("meiji_sales_lakh" in e and "not a number" in e for e in res["errors"])

    def test_a_required_input_blanked_is_refused(self):
        def blank(ws):
            ws.cell(_find_row(ws, "adj_ay27_residual_lakh"), 3).value = None
        res = mif.parse(_edit(_builder_workbook(), blank), "2026-04")
        assert not res["ok"] and any("adj_ay27_residual_lakh" in e and "blank" in e for e in res["errors"])

    def test_a_missing_required_input_is_refused(self):
        def drop(ws):
            ws.cell(_find_row(ws, "other_income_gl_adj_lakh"), 9).value = "something_else"
        res = mif.parse(_edit(_builder_workbook(), drop), "2026-04")
        assert not res["ok"]

    def test_an_unknown_key_is_refused(self):
        def typo(ws):
            ws.cell(_find_row(ws, "meiji_sales_lakh"), 9).value = "meiji_sales_lakhh"
        res = mif.parse(_edit(_builder_workbook(), typo), "2026-04")
        assert not res["ok"] and any("unknown input key" in e for e in res["errors"])

    def test_a_duplicate_key_is_refused(self):
        def dup(ws):
            ws.cell(_find_row(ws, "meiji_sales_lakh") + 1, 9).value = "meiji_sales_lakh"
        res = mif.parse(_edit(_builder_workbook(), dup), "2026-04")
        assert not res["ok"] and any("more than once" in e for e in res["errors"])

    def test_a_workbook_without_the_tab_is_refused(self):
        buf = io.BytesIO()
        wb = xlsxwriter.Workbook(buf, {"in_memory": True})
        wb.add_worksheet("RAW TB")
        wb.close()
        res = mif.parse(buf.getvalue(), "2026-04")
        assert not res["ok"] and any("no 'Manual Entries' tab" in e for e in res["errors"])

    def test_a_file_that_is_not_excel_is_refused_cleanly(self):
        res = mif.parse(b"not an xlsx", "2026-04")
        assert not res["ok"] and any("could not be opened" in e for e in res["errors"])


class TestTheTwoRequiredListsAgree:
    def test_upload_reader_and_builder_name_the_same_required_inputs(self):
        assert mif.REQUIRED_KEYS == set(me.LABELS)

    def test_optional_prefixes_match_the_sql_loader(self):
        # 2026-11-24: the SQL side moved this allow-list off a hardcoded LIKE chain onto ref.manual_entry_key_prefix
        # (V0033/R__24), seeded with exactly these same prefixes (plus qty: / plant_exp: for the new key families).
        assert mif.OPTIONAL_PREFIXES == ("cogs_rmpm:", "cogs_other:", "japan:", "exports_realloc:", "reclass_", "qty:", "plant_exp:", "adj_pl_")

    def test_typed_reclass_keys_match_the_builder_and_are_optional(self):
        import mis_wf6a_manual_entries as me
        assert mif.RECLASS_KEYS == frozenset(me.RECLASS_LABELS)
        assert not (mif.RECLASS_KEYS & mif.REQUIRED_KEYS) and not (set(me.RECLASS_LABELS) & me.REQUIRED)
        assert all(mif.key_problem(k) is None for k in mif.RECLASS_KEYS)
        assert mif.key_problem("reclass_other_lakh") == "unknown typed-reclass key"

    def test_plant_exp_adjustment_keys_match_the_builder_and_are_optional(self):
        import mis_wf6a_manual_entries as me
        want = {f"plant_exp:{k}" for k, _, _ in me.PLANT_EXP_LINES}
        assert mif.PLANT_EXP_KEYS == want
        assert not (mif.PLANT_EXP_KEYS & mif.REQUIRED_KEYS)
        assert all(mif.key_problem(k) is None for k in mif.PLANT_EXP_KEYS)
        assert mif.key_problem("plant_exp:something_else") == "unknown Plant wise Exp adjustment key"

    def test_qty_keys_are_checked_against_the_builders_known_lines(self):
        import mis_wf6a_manual_entries as me
        qty = [k for k, _ in me.QTY_LINES]
        assert mif.key_problem("qty:Unit-1", qty=qty) is None
        assert mif.key_problem("qty:Not-A-Real-Unit", qty=qty) == "'Not-A-Real-Unit' is not a known quantity line"
        assert mif.key_problem("qty:Unit-1") is None          # qty=None: prefix-only check, same degrade-gracefully behaviour as plants/japan
