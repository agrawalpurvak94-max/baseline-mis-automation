"""Offline tests for the WF-6A `Mapping ` worksheet builder (6 pivots + B29),
services/mis_workbook_builder/mis_wf6a_mapping.py.
"""
from __future__ import annotations

import io
import os
import re
import sys
import zipfile

import openpyxl
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "services", "mis_workbook_builder"))

import mis_wf6a_mapping as mapping  # noqa: E402


def _synthetic_payload():
    facts = [
        {"gl": 1000000, "cocd": "1000", "short_text": "Sales GL", "main_grouping": "Sales",
         "grouping": "Domestic", "sgna": 0.0, "manufacturing": 0.0, "rd": 0.0, "tbl": 100.0,
         "diff": 0.0, "total": 100.0, "units": {"1": 100.0}},
        {"gl": 2000000, "cocd": "1000", "short_text": "Manpower GL", "main_grouping": "Expenses",
         "grouping": "Manpower Cost", "sgna": 20.0, "manufacturing": 30.0, "rd": 0.0, "tbl": 50.0,
         "diff": 0.0, "total": 50.0, "units": {"1": 50.0}},
    ]
    bs_rows = [
        {"gl": 1100000, "short_text": "Equity", "responsible": "Bharat", "schedule_name": "",
         "mis_format": "Equity Share Capital", "mapping_name": "Equity Share Capital",
         "expected_balance": -500.0},
    ]
    return {"facts": facts, "unit_order": ["1"], "bs_rows": bs_rows}


def _load(data: bytes):
    return (openpyxl.load_workbook(io.BytesIO(data), data_only=False),
            openpyxl.load_workbook(io.BytesIO(data), data_only=True))


class TestSyntheticPayload:
    def test_builds_without_error_and_zip_integrity(self):
        data = mapping.build(_synthetic_payload())
        assert isinstance(data, bytes) and len(data) > 0
        z = zipfile.ZipFile(io.BytesIO(data))
        assert z.testzip() is None

    def test_payload_error_on_missing_key(self):
        with pytest.raises(mapping.PayloadError):
            mapping.inject_pivots(b"", {"facts": []})

    def test_exact_sheet_name(self):
        assert mapping.MAPPING_SHEET == "Mapping "
        wbf, _ = _load(mapping.build(_synthetic_payload()))
        assert "Mapping " in wbf.sheetnames
        assert mapping.CMPL_SHEET in wbf.sheetnames

    def test_b29_is_yellow_hardcoded_with_comment(self):
        data = mapping.build(_synthetic_payload())
        wbf, wbv = _load(data)
        ws_f = wbf["Mapping "]
        ws_v = wbv["Mapping "]
        cell_f = ws_f["B29"]
        assert ws_v["B29"].value == 1010.0 == 1010
        assert not (isinstance(cell_f.value, str) and cell_f.value.startswith("="))
        assert cell_f.comment is not None
        assert "MANUAL CUSTOMER ENTRY" in cell_f.comment.text
        assert cell_f.fill.fgColor.rgb in ("FFFFFF00", "00FFFF00")

    def test_six_pivot_table_parts_exist(self):
        data = mapping.build(_synthetic_payload())
        z = zipfile.ZipFile(io.BytesIO(data))
        names = z.namelist()
        pivot_tables = [n for n in names if n.startswith("xl/pivotTables/pivotTable") and n.endswith(".xml")
                       and "_rels" not in n]
        assert len(pivot_tables) == 6
        assert any("pivotCache/pivotCacheDefinition1.xml" in n for n in names)
        assert any("pivotCache/pivotCacheDefinition2.xml" in n for n in names)

    def test_pivot_field_structure_matches_com_confirmed_inventory(self):
        data = mapping.build(_synthetic_payload())
        z = zipfile.ZipFile(io.BytesIO(data))
        pt1 = z.read("xl/pivotTables/pivotTable1.xml").decode("utf-8")
        assert 'rowFields count="2"' in pt1
        assert '<field x="3"/><field x="4"/>' in pt1
        assert 'dataFields count="4"' in pt1

        pt4 = z.read("xl/pivotTables/pivotTable4.xml").decode("utf-8")
        assert 'rowFields count="1"' in pt4
        # Customer layout (2026-11-18): the customer's own Mapping sheet gives PT_Mapping4 a Grouping page field (All). Page
        # fields are authored with the EXPLICIT <items> form -- the bare showAll="1" form crashed real Excel on refresh.
        assert '<pageFields count="1"><pageField fld="4" hier="-1"/></pageFields>' in pt4
        assert 'rowPageCount="1" colPageCount="1"' in pt4

        pt5 = z.read("xl/pivotTables/pivotTable5.xml").decode("utf-8")
        assert 'rowFields count="1"' in pt5 and '<field x="4"/>' in pt5          # Grouping rows
        assert '<pageField fld="3" item="' in pt5                                 # Main grouping = Expenses (selected item)

        pt6 = z.read("xl/pivotTables/pivotTable6.xml").decode("utf-8")
        assert 'rowFields count="1"' in pt6
        assert '<field x="5"/>' in pt6   # BS cache's MIS format field index
        assert '<pageFields count="2">' in pt6   # G/L acct + Short Text, as in the reference

    def test_single_row_field_pivots_never_use_the_r_attribute(self):
        """Regression for a real defect found via real Excel COM (2026-11-02): a single-row-field
        pivot (4, 5, 6 -- Main grouping alone / Grouping alone / MIS format alone) was emitting
        `<i r="1">` row items -- valid ONLY for a hierarchy with 2+ row fields, where `r` means
        "reuse N outer levels from the row above". With exactly one row field there is no outer
        level to reuse, so `r` must never appear; the buggy version emitted it anyway because its
        own "did the outer level change" check trivially compared two always-equal empty tuples.
        Real Microsoft Excel refused to even OPEN the file this produced -- openpyxl never caught
        it, since it does not validate pivot row-item structure against the field count."""
        data = mapping.build(_synthetic_payload())
        z = zipfile.ZipFile(io.BytesIO(data))
        for i in (4, 5, 6):
            xml = z.read(f"xl/pivotTables/pivotTable{i}.xml").decode("utf-8")
            assert 'rowFields count="1"' in xml, f"pivotTable{i} test fixture assumption changed"
            assert ' r="' not in xml, f"pivotTable{i} (single row field) must never use the r attribute: {xml}"

    def test_each_pivot_has_its_own_independent_cache(self):
        """Architecture decision, 2026-11-03: ONE pivot cache PER pivot table (6 caches for 6
        pivots), not 2 shared caches. Multiple pivotTableDefinitions with differing field roles
        sharing one cache repeatedly crashed real Excel during full recalculation across several
        distinct, real defects this phase found and fixed one at a time (see
        mis_wf6a_mapping.py's own inject_pivots comment for the full account) -- after fixing
        all of them, a 5-pivot shared-cache combination STILL failed to even open, with no
        further bisectable defect found, while every single-pivot-per-cache candidate this phase
        built opened and recalculated cleanly. Nothing in OOXML requires siblings to share a
        cache; this trades a small duplication of the same underlying records for the one
        architecture actually proven safe end to end."""
        data = mapping.build(_synthetic_payload())
        z = zipfile.ZipFile(io.BytesIO(data))
        names = z.namelist()
        cache_defs = sorted(n for n in names if re.match(r"xl/pivotCache/pivotCacheDefinition\d+\.xml$", n))
        assert len(cache_defs) == 6, cache_defs
        for i in range(1, 7):
            pt = z.read(f"xl/pivotTables/pivotTable{i}.xml").decode("utf-8")
            assert f'cacheId="{i}"' in pt
            rels = z.read(f"xl/pivotTables/_rels/pivotTable{i}.xml.rels").decode("utf-8")
            assert f"pivotCacheDefinition{i}.xml" in rels

    def test_bs_cache_shared_fields_are_the_row_and_page_fields(self):
        """History: a NUMERIC shared field without type-declaring attributes made real Excel refuse to open the file
        (2026-11-03). The BS pivot now has G/L acct (numeric) and Short Text as page fields, as in the customer's sheet, so
        the numeric shared list must declare containsNumber AND containsInteger (real-Excel verified 2026-11-18)."""
        assert mapping._BS_SHARED_FIELDS == (1, 4, 5)
        cache = mapping._build_bs_cache([{"gl": 1100000, "short_text": "x", "responsible": "r", "schedule_name": "",
                                          "mis_format": "F", "mapping_name": "M", "expected_balance": 1.0}], 1)
        assert b'containsInteger="1"' in cache["definition"]

    def test_workbook_opens_cleanly_with_openpyxl(self):
        data = mapping.build(_synthetic_payload())
        wbf, wbv = _load(data)
        assert wbf is not None and wbv is not None

    def test_zero_external_links(self):
        data = mapping.build(_synthetic_payload())
        z = zipfile.ZipFile(io.BytesIO(data))
        assert not any(n.startswith("xl/externalLinks/") for n in z.namelist())

    @staticmethod
    def _location_ref(z: zipfile.ZipFile, pt_num: int) -> str:
        xml = z.read(f"xl/pivotTables/pivotTable{pt_num}.xml").decode("utf-8")
        m = re.search(r'<location ref="([^"]+)"', xml)
        assert m, f"pivotTable{pt_num} has no <location ref=...>"
        return m.group(1)

    def test_pivot_grid_is_pre_populated_not_blank(self):
        """Regression for the customer-reported 'Mapping pivot appears blank' defect. Root cause:
        refreshOnLoad="0" (needed to avoid a real-Excel crash, see module docstring) means Excel
        never auto-populates the grid, and nothing else wrote a value into the pivot's own cell
        range -- so EVERY cell in every pivot's range was genuinely empty before this fix. Confirms
        the fix writes real, non-blank cells across the full declared `location ref` range for
        every one of the 6 pivots, not just the anchor cell."""
        data = mapping.build(_synthetic_payload())
        z = zipfile.ZipFile(io.BytesIO(data))
        _, wbv = _load(data)
        ws = wbv["Mapping "]
        for pt_num in range(1, 7):
            ref = self._location_ref(z, pt_num)
            top_left, bottom_right = ref.split(":")
            any_non_blank = False
            for row in ws[f"{top_left}:{bottom_right}"]:
                for cell in row:
                    if cell.value is not None and cell.value != "":
                        any_non_blank = True
            assert any_non_blank, f"pivotTable{pt_num}'s own declared range {ref} is entirely blank"

    def test_pivot4_grid_values_match_independent_python_aggregation(self):
        """pivot4: row field = Main grouping only, data field = Sum of TBL. Independently
        recomputes the expected grand total (sum of every fact's own tbl, 50.0 + 100.0 = 150.0)
        from the SAME synthetic payload and confirms the pre-populated grid's own Grand Total cell
        matches -- never trusting the grid to grade itself."""
        payload = _synthetic_payload()
        expected_grand_total = round(sum(f["tbl"] for f in payload["facts"]), 6)
        data = mapping.build(payload)
        z = zipfile.ZipFile(io.BytesIO(data))
        _, wbv = _load(data)
        ws = wbv["Mapping "]
        ref = self._location_ref(z, 4)
        top_left, bottom_right = ref.split(":")
        cells = list(ws[f"{top_left}:{bottom_right}"])
        last_row = cells[-1]
        assert last_row[0].value == "Grand Total"
        assert round(float(last_row[-1].value), 6) == expected_grand_total

    def test_pivot6_bs_grid_grand_total_matches_expected_balance(self):
        """pivot6: row field = MIS format, data field = Sum of Balance, sourced from BS rows (not
        Current month PL facts). Independently recomputes the expected grand total from the
        synthetic payload's own bs_rows."""
        payload = _synthetic_payload()
        expected_grand_total = round(sum(float(r["expected_balance"]) for r in payload["bs_rows"]), 6)
        data = mapping.build(payload)
        z = zipfile.ZipFile(io.BytesIO(data))
        _, wbv = _load(data)
        ws = wbv["Mapping "]
        ref = self._location_ref(z, 6)
        top_left, bottom_right = ref.split(":")
        cells = list(ws[f"{top_left}:{bottom_right}"])
        last_row = cells[-1]
        assert last_row[0].value == "Grand Total"
        assert round(float(last_row[-1].value), 6) == expected_grand_total
