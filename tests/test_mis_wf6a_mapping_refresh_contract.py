"""Regression pins for the four `Mapping ` PivotTable *refresh* defects found 2026-11-18 (customer
feedback reconciliation, docs/migration/customer-mis-feedback-reconciliation.md, M-1..M-4).

Why this module exists: every earlier test of the Mapping pivots inspected the OOXML or the
pre-seeded cached grid, and the previous session's "clean refresh" probe counted a refresh as
passing if `RefreshTable()` raised no exception. Real Excel showed otherwise -- the pivots only
looked populated until the customer pressed Refresh, after which one collapsed to a single empty
cell and five crashed Excel outright (RPC failure). These tests are OFFLINE (no Excel needed) and
pin the structural causes. The behavioural proof is `tools/verify/mapping_pivot_refresh_audit.py`
(real Excel COM: RefreshAll -> recalc -> save -> reopen -> compare to live source), whose result is
recorded in the reconciliation document -- an offline test cannot prove a pivot refreshes.

  M-1  default subtotals ON  -> refresh grows the pivot past the 2-row stacking gap, it overlaps
       the next pivot and Excel collapses it to one cell.  Pin: row fields carry
       defaultSubtotal="0" and no trailing <item t="default"/>.
  M-2  one-data-field pivots authored with the multi-data-field "Values" column field
       (colFields x="-2", firstDataRow="2") -> RefreshTable() crashes Excel.  Pin: single-data-field
       pivots use firstDataRow == firstHeaderRow, no colFields, one empty colItem.
  M-3  cacheSource range wrong: Current month PL ran 3 rows past its last data row, `BS ` started
       3 rows above its header row.  Pin: exact `A<header>:<lastcol><header + n_records>`.
  M-4  `BS ` balance header text differed from the pivot cache field name, so refresh dropped the
       Sum-of-Balance data field.  Pin: header text == cache field name.
"""
from __future__ import annotations

import io
import os
import re
import sys
import zipfile

import openpyxl
import xlsxwriter

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "services", "mis_workbook_builder"))

import mis_wf6a_mapping as mapping  # noqa: E402
import mis_wf6a_pl_bs as plbs  # noqa: E402
import mis_format_profile as fmtprofile  # noqa: E402


def _payload(n_facts: int = 6, n_bs: int = 4):
    groups = [("Sales", "Domestic"), ("Sales", "Exports"), ("Expenses", "Manpower Cost"),
              ("Expenses", "Energy Cost"), ("Cogs", "Contra"), ("Tax", "Tax")]
    facts = []
    for i in range(n_facts):
        main, grp = groups[i % len(groups)]
        facts.append({"gl": 3000000 + i, "cocd": "1000", "short_text": f"GL{i}", "main_grouping": main,
                      "grouping": grp, "sgna": float(i), "manufacturing": float(2 * i), "rd": 0.0,
                      "tbl": float(10 * i + 1), "diff": 0.0, "total": float(10 * i + 1), "units": {"1": 1.0}})
    bs_rows = [{"gl": 1100000 + i, "short_text": f"BS{i}", "responsible": "R", "schedule_name": "",
                "mis_format": f"Fmt{i % 2}", "mapping_name": "M", "expected_balance": float(-100 * i)}
               for i in range(n_bs)]
    return {"facts": facts, "unit_order": ["1"], "bs_rows": bs_rows}


def _parts(data: bytes):
    z = zipfile.ZipFile(io.BytesIO(data))
    defs = {n: z.read(n).decode("utf8") for n in z.namelist()
            if re.fullmatch(r"xl/pivotCache/pivotCacheDefinition\d+\.xml", n)}
    tables = {n: z.read(n).decode("utf8") for n in z.namelist()
              if re.fullmatch(r"xl/pivotTables/pivotTable\d+\.xml", n)}
    return defs, tables


def _injected(payload):
    """`build()` embeds only Current month PL; inject_pivots writes all 6 pivots (5 CMPL + 1 BS)."""
    import mis_wf4_workbook  # noqa: F401  (imported by mapping.build)
    return mapping.build(payload)


class TestM1DefaultSubtotalsOff:
    def test_every_row_axis_field_disables_default_subtotal(self):
        _, tables = _parts(_injected(_payload()))
        assert len(tables) == 6
        for name, xml in tables.items():
            row_fields = re.findall(r'<pivotField [^>]*axis="axisRow"[^>]*>', xml)
            assert row_fields, name
            for tag in row_fields:
                assert 'defaultSubtotal="0"' in tag, (name, tag)

    def test_no_default_subtotal_item_is_listed(self):
        _, tables = _parts(_injected(_payload()))
        for name, xml in tables.items():
            assert '<item t="default"/>' not in xml, name

    def test_items_count_matches_listed_items(self):
        _, tables = _parts(_injected(_payload()))
        for name, xml in tables.items():
            for m in re.finditer(r'<items count="(\d+)">(.*?)</items>', xml, re.S):
                assert int(m.group(1)) == len(re.findall(r"<item ", m.group(2))), name

    def test_pivots_sit_at_the_customers_positions_and_never_overlap(self):
        """Customer layout (2026-11-18): the six pivots start where the customer's own Mapping sheet puts them (A4, H2, N2,
        R4, A37, A62) and, even after Excel's refreshed layout adds a row (and the page rows above a pivot), no pivot may
        overlap another or the Reclass cell (A29:B29)."""
        pivots = mapping.compute_pivots(_payload())
        starts = {p["name"]: (p["anchor"][0] + 1, p["anchor"][1]) for p in pivots}
        assert starts == {"PT_Mapping1": (4, 0), "PT_Mapping2": (2, 7), "PT_Mapping3": (2, 13),
                          "PT_Mapping4": (4, 17), "PT_Mapping5": (37, 0), "PT_Mapping6": (62, 0)}
        rects = []
        for p in pivots:
            r0, c0 = p["anchor"]
            rects.append((p["name"], r0 - len(p["page"]) - (1 if p["page"] else 0), r0 + p["height"] + 1,
                          c0, c0 + len(p["row"]) + len(p["data"]) - 1))
        rects.append(("Reclass", 28, 28, 0, 1))
        for i, a in enumerate(rects):
            for b in rects[i + 1:]:
                overlap = not (a[2] < b[1] or b[2] < a[1] or a[4] < b[3] or b[4] < a[3])
                assert not overlap, (a[0], b[0])


class TestM2SingleDataFieldLayout:
    def test_single_data_field_pivots_use_standard_layout(self):
        _, tables = _parts(_injected(_payload()))
        single = {n: x for n, x in tables.items() if '<dataFields count="1">' in x}
        assert len(single) == 5      # PT_Mapping2..PT_Mapping6
        for name, xml in single.items():
            assert "<colFields" not in xml, name
            assert 'firstHeaderRow="1" firstDataRow="1"' in xml, name
            assert '<colItems count="1"><i/></colItems>' in xml, name

    def test_multi_data_field_pivot_keeps_values_column_field(self):
        _, tables = _parts(_injected(_payload()))
        multi = [x for x in tables.values() if '<dataFields count="4">' in x]
        assert len(multi) == 1       # PT_Mapping1: SGNA / Manufacturing / R&D / TBL
        xml = multi[0]
        assert '<colFields count="1"><field x="-2"/></colFields>' in xml
        assert 'firstHeaderRow="1" firstDataRow="2"' in xml
        assert '<colItems count="4">' in xml


class TestM3CacheSourceRange:
    def test_cmpl_caches_use_exact_header_and_last_row(self):
        p = _payload(n_facts=6)
        defs, _ = _parts(_injected(p))
        n_cols = 11 + len(p["unit_order"])
        last_col = mapping._col_letter(n_cols - 1)
        cmpl = [d for d in defs.values() if 'sheet="Current month PL"' in d]
        assert len(cmpl) == 5
        for d in cmpl:
            assert f'ref="A2:{last_col}{2 + len(p["facts"])}"' in d

    def test_bs_cache_starts_at_the_real_header_row(self):
        p = _payload(n_bs=4)
        defs, _ = _parts(_injected(p))
        bs = [d for d in defs.values() if 'sheet="BS "' in d]
        assert len(bs) == 1
        assert f'ref="A5:H{5 + len(p["bs_rows"])}"' in bs[0]

    def test_header_row_constants_match_the_sheets_that_own_them(self):
        import mis_wf4_workbook as wf4
        assert mapping.BS_HEADER_ROW == plbs.HEADER_ROW == 5
        assert mapping.CMPL_HEADER_ROW == wf4.CMPL_FIRST_DATA_ROW - 1 == 2


class TestM4BsHeaderMatchesPivotField:
    def test_bs_balance_header_equals_cache_field_name(self):
        assert plbs.BS_BALANCE_HEADER == mapping._BS_FIELDS[mapping._BS_BALANCE] == "Balance"

    def test_written_bs_sheet_carries_the_exact_header_and_a_note(self):
        buf = io.BytesIO()
        wb = xlsxwriter.Workbook(buf, {"in_memory": True})
        fmt = fmtprofile.base_formats(wb)
        plbs._write_bs(wb, fmt, [{"gl": 1100000, "short_text": "x", "responsible": "r", "schedule_name": "",
                                  "mis_format": "F", "mapping_name": "M", "mapped": True,
                                  "expected_balance": 1.0}])
        wb.close()
        ws = openpyxl.load_workbook(io.BytesIO(buf.getvalue()))["BS "]
        assert ws["H5"].value == "Balance"
        assert ws["H5"].comment is not None and "VLOOKUP" in ws["H5"].comment.text
        for col, want in zip("ABCDEFG", ["CoCd", "G/L acct", "Responsible", "Schedule", "Short Text",
                                         "MIS format", "Mapping name"]):
            assert ws[f"{col}5"].value == want
            assert want == mapping._BS_FIELDS["ABCDEFG".index(col)]
