"""Offline tests for the WF-6A final MERGED workbook assembly,
services/mis_workbook_builder/mis_wf6a_final_workbook.py.

Real-payload only (the assembly draws on WF-4's real payload fixture + WF-5's own real,
historical-output-derived payload + this phase's own live-SQL TB Current month/PL/BS fixtures) --
skips cleanly if any required fixture is absent, same convention every other WF-6A test module
already uses. A from-scratch synthetic payload covering all five sub-payloads (WF-4, WF-5, TB
Current month, PL/BS, Mapping) would duplicate a large amount of fixture-construction logic for
little extra coverage beyond what the real-payload path already exercises end to end.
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

import mis_wf5_reporting as wf5r          # noqa: E402
import mis_wf6a_final_workbook as finalwb  # noqa: E402
import mis_wf6a_pl_bs as plbs              # noqa: E402
import mis_wf6a_tb_current_month as tbcm   # noqa: E402

TEMP = os.environ.get("TEMP", "")
_WF4_PAYLOAD_FIXTURE = os.path.join(TEMP, "wf4_workbook_payload.json")
_TBCM_FIXTURE = os.path.join(TEMP, "wf6a_tb_current_month_payload.json")
_PL_FIXTURE = os.path.join(TEMP, "wf6a_pl_payload.json")
_BS_FIXTURE = os.path.join(TEMP, "wf6a_bs_payload.json")
WF4_OUTPUT = r"C:\Medreich-Replica\files\MedreichMIS\Output\MIS_WF4_REPORT_849f894fe5a5.xlsx"

_ALL_FIXTURES_PRESENT = all(os.path.exists(p) for p in
                           (_WF4_PAYLOAD_FIXTURE, _TBCM_FIXTURE, _PL_FIXTURE, _BS_FIXTURE, WF4_OUTPUT))
needs_real_payload = pytest.mark.skipif(not _ALL_FIXTURES_PRESENT,
                                        reason="real WF-4/WF-5/WF-6A SQL+fixture set not present on this machine")


@pytest.fixture(scope="module")
def payload():
    wf4p = json.loads(Path(_WF4_PAYLOAD_FIXTURE).read_text(encoding="utf-8-sig"))

    wbk = openpyxl.load_workbook(WF4_OUTPUT, data_only=True)
    ws = wbk["Current Month PL"]
    values = [[c.value for c in row] for row in ws.iter_rows()]
    cfg = wf5r.load_config()
    unit_codes = wf5r.parse_cmpl_unit_headers(values, cfg)
    facts5, _ = wf5r.parse_current_month_pl(values, cfg, unit_codes)
    plant_cols, _ = wf5r.build_plant_columns(cfg, unit_codes)
    os_rows, _ = wf5r.build_operating_statement(facts5, plant_cols, cfg)
    pl_rows, _ = wf5r.build_plant_pl(os_rows, plant_cols, cfg)
    wf5p = {"cfg": cfg, "plant_cols": plant_cols, "unit_order": unit_codes, "os_rows": os_rows, "pl_rows": pl_rows}

    tb_rows = tbcm.reshape_sql_rows(json.loads(Path(_TBCM_FIXTURE).read_text(encoding="utf-8-sig")))
    pl_rows_new = plbs.attach_expected_balance(json.loads(Path(_PL_FIXTURE).read_text(encoding="utf-8-sig")), tb_rows)
    bs_rows_new = plbs.attach_expected_balance(json.loads(Path(_BS_FIXTURE).read_text(encoding="utf-8-sig")), tb_rows)

    mapping_facts = [
        {"gl": f["gl"], "cocd": f["cocd"], "short_text": f.get("short_text"),
         "main_grouping": f["op_main"], "grouping": f["op_mapping"], "sgna": f.get("sgna", 0.0),
         "manufacturing": f.get("manufacturing", 0.0), "rd": f.get("rd", 0.0), "tbl": f.get("tbl", 0.0),
         "diff": f.get("diff", 0.0), "total": f.get("total", 0.0), "units": f.get("units", {})}
        for f in wf4p["facts"]
    ]

    return {
        "wf4": wf4p, "wf5": wf5p, "tb_rows": tb_rows, "pl_rows_new": pl_rows_new,
        "bs_rows_new": bs_rows_new, "mapping_facts": mapping_facts, "mapping_bs_rows": bs_rows_new,
        "b29_value": 1010.0,
    }


@pytest.fixture(scope="module")
def built_xlsx(payload):
    return finalwb.build(payload)


@pytest.fixture(scope="module")
def wb_formulas(built_xlsx, tmp_path_factory):
    path = tmp_path_factory.mktemp("wf6a_final") / "merged.xlsx"
    path.write_bytes(built_xlsx)
    return openpyxl.load_workbook(path, data_only=False)


class TestMergedWorkbook:
    @needs_real_payload
    def test_builds_without_error_and_zip_integrity(self, built_xlsx):
        assert isinstance(built_xlsx, bytes) and len(built_xlsx) > 0
        z = zipfile.ZipFile(io.BytesIO(built_xlsx))
        assert z.testzip() is None

    @needs_real_payload
    def test_payload_error_on_missing_sub_payload(self):
        with pytest.raises(finalwb.PayloadError):
            finalwb.build({"wf4": {}})

    @needs_real_payload
    def test_tab_names_and_order_match_the_approved_contract_minus_the_disclosed_gap(self, wb_formulas):
        """10 of the 11 required tabs, in exact order -- `Plant wise Exp` is the one disclosed
        gap (module docstring: no Google-side live formula exists to trace/port, and inventing
        one was explicitly out of scope for this round)."""
        assert wb_formulas.sheetnames == finalwb.REQUIRED_TAB_ORDER

    @needs_real_payload
    def test_budget_sheet_and_columns_are_present(self, wb_formulas, built_xlsx):
        """REVERSED 2026-11-05 (explicit owner direction, board-workbook enhancement session):
        `Budget 26-27` and PL INR 's own Budget column are back -- the opposite of this test's own
        prior name/assertion. See mis_wf6a_final_workbook.py's own dated docstring correction."""
        assert "Budget 26-27" in wb_formulas.sheetnames
        ws = wb_formulas["PL INR "]
        header = [c.value for c in next(ws.iter_rows(min_row=2, max_row=2))]
        assert "Budget (INR lakh)" in header

    @needs_real_payload
    def test_zero_external_links(self, built_xlsx):
        z = zipfile.ZipFile(io.BytesIO(built_xlsx))
        assert not any(n.startswith("xl/externalLinks/") for n in z.namelist())

    @needs_real_payload
    def test_seven_genuine_pivot_tables_no_id_collisions(self, built_xlsx):
        """6 from Mapping  + 1 from Plant wise income and exp pivot -- each its own independent
        cache (cache IDs 1 for WF-5's plant pivot, 2-7 for Mapping 's six, per
        mis_wf6a_mapping.inject_pivots's own cache_id_start parameter -- regression for a real
        collision found live, 2026-11-03, when both injectors defaulted to cacheId starting at 1)."""
        z = zipfile.ZipFile(io.BytesIO(built_xlsx))
        pts = sorted(n for n in z.namelist() if n.startswith("xl/pivotTables/pivotTable") and n.endswith(".xml")
                    and "_rels" not in n)
        assert len(pts) == 7, pts
        cache_defs = sorted(n for n in z.namelist() if n.startswith("xl/pivotCache/pivotCacheDefinition")
                           and n.endswith(".xml") and "_rels" not in n)
        assert len(cache_defs) == 7, cache_defs
        wbx = z.read("xl/workbook.xml").decode("utf-8")
        assert wbx.count("<pivotCaches>") == 1, "exactly one <pivotCaches> element, never two"

    @needs_real_payload
    def test_b29_manual_input_is_yellow_hardcoded_with_comment(self, wb_formulas):
        cell = wb_formulas["Mapping "]["B29"]
        assert cell.value == 1010
        assert cell.comment is not None and "MANUAL CUSTOMER ENTRY" in cell.comment.text
        assert cell.fill.fgColor.rgb in ("FFFFFF00", "00FFFF00")

    @needs_real_payload
    def test_pl_inr_has_budget_variance_and_status_columns(self, wb_formulas):
        """REVERSED 2026-11-05 (explicit owner direction) -- see test_budget_sheet_and_columns_are_present."""
        ws = wb_formulas["PL INR "]
        header = [c.value for c in next(ws.iter_rows(min_row=2, max_row=2))]
        assert header == ["Line", "Actual (INR lakh)", "Budget (INR lakh)", "Variance (INR lakh)", "Budget status"]

    @needs_real_payload
    def test_pl_and_bs_amount_formulas_reference_tb_current_month(self, wb_formulas):
        ws_pl = wb_formulas["PL "]
        f = ws_pl.cell(row=6, column=6).value
        assert isinstance(f, str) and "'TB Current month '!$D:$J" in f
        ws_bs = wb_formulas["BS "]
        f2 = ws_bs.cell(row=6, column=8).value
        assert isinstance(f2, str) and "'TB Current month '!$D:$J" in f2

    @needs_real_payload
    def test_only_one_current_month_pl_and_raw_tb_sheet_each(self, wb_formulas):
        """WF-5's own read-only embed of a second 'Current Month PL' copy is deliberately NOT
        called by the merge (module docstring) -- confirms no duplicate/renamed collision tab
        (e.g. 'Current month PL1') was silently created by xlsxwriter."""
        names = wb_formulas.sheetnames
        assert names.count("Current month PL") == 1
        assert names.count("RAW TB") == 1

    @needs_real_payload
    def test_manpower_reclass_cross_references_mapping_b29_no_duplicate_literal(self, wb_formulas, payload):
        """Closes the one open item the prior session's Decision 1 left standing: now that
        `Mapping!B29` exists in the same merged workbook, `PL INR `'s own `mfg_manpower`/
        `sga_manpower` adjustments must reference it by formula, never re-embed 1010 as a
        second, duplicate hardcoded constant anywhere on the sheet."""
        line_defs_by_key = {l["line_key"]: l for l in payload["wf4"]["pl_inr_line_defs"]}
        row_of = {l["line_key"]: 3 + i for i, l in enumerate(payload["wf4"]["pl_inr_line_defs"])}
        ws = wb_formulas["PL INR "]
        checked = 0
        for key in ("mfg_manpower", "sga_manpower"):
            if key not in row_of:
                continue
            formula = ws.cell(row=row_of[key], column=2).value
            assert isinstance(formula, str) and "'Mapping '!$B$29" in formula, (key, formula)
            # "1010.0" (not the bare substring "1010", which also occurs legitimately inside GL
            # numbers like 5101000/5101010 in this same formula's own SUMIF array) is how the
            # OLD literal-embed path would have rendered float(1010) -- its absence confirms the
            # value is no longer duplicated as a second hardcoded constant.
            assert "1010.0" not in formula, (key, formula, "literal value must not also appear")
            checked += 1
        assert checked == 2

    @needs_real_payload
    def test_plant_wise_pl_formulas_reference_plant_wise_sheet(self, wb_formulas):
        ws = wb_formulas["Plant wise P&L"]
        saw = False
        for row in ws.iter_rows(min_row=3):
            for cell in row[1:]:
                if isinstance(cell.value, str) and cell.value.startswith("="):
                    saw = True
                    assert "'Plant wise'!" in cell.value, (cell.coordinate, cell.value)
        assert saw
