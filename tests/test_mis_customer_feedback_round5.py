"""Offline pins for the customer's round-5 comments (2026-11-19, reference `Trial MIS/MIS/Medreich India - April 26 V2.xlsx`):
  #1/#6  PL INR / PL USD: every Actuals cell is solid grey (the profile had patchy grey from Trial-2's frozen months);
  #2/#6  PL INR column AT takes each component from the `Mapping ` sheet's pivots with GETPIVOTDATA, not GL-wise SUMIFs;
  #3     BS PL Format: the solid vertical lines are continuous (blank cells that carry only a left/right border were dropped
         from the profile);
  found while doing #2: PT_Mapping3's item filter used trailing-space literals and hid Finance / Non Operational Income.
Behavioural proof (real Excel recalculation == cached, pivots refresh) is tools/verify/*, recorded in the report Sec.19."""
from __future__ import annotations

import io
import json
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
import mis_wf4_workbook as wf4  # noqa: E402
import mis_wf6a_manual_entries as me  # noqa: E402
import mis_wf6a_mapping as mp  # noqa: E402
import mis_wf6a_pl_statements as st  # noqa: E402
from test_mis_wf6a_pl_statements import CFG, _payload  # noqa: E402

PROFILES = sty.load_profiles()
INV_MAIN = {v: k for k, v in CFG["section_by_main"].items() if k != "$comment"}


# --------------------------------------------------------------------------------------------- synthetic facts
def _facts():
    """One fact per (component section, mapping) of the REAL line definitions; '*' components get two groupings so the
    whole-Main-grouping and grand-total shortcuts are exercised. Main grouping comes from the real section_by_main."""
    seen, facts, gl = set(), [], 1000000
    for l in CFG["pl_inr"]["lines"]:
        for c in l.get("components") or []:
            main, groups = INV_MAIN[c["section"]], ([c["mapping"]] if c["mapping"] != "*" else [f"{c['section']} A", f"{c['section']} B"])
            for g in groups:
                if (main, g) in seen:
                    continue
                seen.add((main, g))
                gl += 1
                facts.append({"gl": gl, "cocd": "1000", "section": c["section"], "op_main": main, "op_mapping": g,
                              "sgna": 1.0, "manufacturing": 2.0, "rd": 3.0, "tbl": 4.0, "units": {}})
    # the R & D line sums ALL Expenses groupings, so make every Expenses pair visible to it
    return facts


def _build(facts):
    p = _payload()
    p["facts"] = facts
    buf = io.BytesIO()
    wb = sty.StyledWorkbook(buf, {"in_memory": True})
    fp.base_formats(wb)
    plan = me.plan(p, ["P1", "P2"])
    out = st.write_statements(wb, p, plan["refs"])
    wb.close()
    return openpyxl.load_workbook(io.BytesIO(buf.getvalue())), out


@pytest.fixture(scope="module")
def built():
    return _build(_facts())


# --------------------------------------------------------------------------------------------- #2 AT from the Mapping sheet
class TestATFromMappingPivots:
    def test_customer_formula_shape_for_direct_sales_usd(self, built):
        f, _ = built
        at7 = f["PL INR "]["AT7"].value
        assert at7.startswith("=-(GETPIVOTDATA(\"TBL\",'Mapping '!$H$2,\"Main grouping\",\"Sales\",\"Grouping\",\"Exports\"))")
        # the customer's "-AT8-AT9" adjustments are kept; Manual Entries section E (2026-11-26) may append its own "+<input cell>"
        assert re.search(r"-\$AT\$8-\$AT\$9(\+'Manual Entries'!\$C\$\d+)?$", at7), at7

    def test_no_gl_wise_sumif_is_left_in_column_at(self, built):
        f, out = built
        ws = f["PL INR "]
        bad = [c.coordinate for c in ws["AT"] if isinstance(c.value, str) and "SUMIF(" in c.value and "Current month PL" in c.value]
        assert bad == []
        assert out["at_source"] and all(t in ("mapping", "empty") for tags in out["at_source"].values() for t in tags)

    def test_each_function_reads_its_own_pivot_data_field_and_anchor(self, built):
        f, _ = built
        ws = f["PL INR "]
        assert 'GETPIVOTDATA("Manufacturing",\'Mapping \'!$A$4,"Main grouping","Expenses","Grouping","Energy Cost")' in ws["AT32"].value
        assert 'GETPIVOTDATA("SGNA",\'Mapping \'!$A$4,"Main grouping","Expenses","Grouping","Communication")' in ws["AT43"].value
        assert "'Mapping '!$N$2" in ws["AT58"].value and "\"Depreciation\"" in ws["AT58"].value      # PT_Mapping3
        assert "'Mapping '!$N$2" in ws["AT64"].value and "\"Finance\"" in ws["AT64"].value
        assert "'Mapping '!$N$2" in ws["AT72"].value and "\"Non Operational Income\"" in ws["AT72"].value

    def test_shortcuts_whole_main_grouping_and_grand_total(self, built):
        f, _ = built
        ws = f["PL INR "]
        # Direct = whole Cogs + the typed reclass cell (section F, 2026-11-23; moved to the end of the sheet 2026-11-28 --
        # its own 'Manual Entries' row number is no longer pinned here, same tolerance as AT52/AT7 below).
        assert ws["AT23"].value.startswith("=(GETPIVOTDATA(\"TBL\",'Mapping '!$R$4,\"Main grouping\",\"Cogs\"))+'Manual Entries'!$C$")
        assert ws["AT52"].value.startswith("=(GETPIVOTDATA(\"R & D\",'Mapping '!$A$4))+'Manual Entries'!")   # R & D = pivot grand total + typed reclass

    def test_multi_pair_line_sums_one_term_per_pair(self, built):
        f, _ = built
        v = f["PL INR "]["AT44"].value                           # Utilities = Energy + Facility + Laboratory (SGNA)
        assert v.count("GETPIVOTDATA(") == 3 and all(g in v for g in ("Energy Cost", "Facility Maintenance", "Laboratory expenses"))

    def test_manual_adjustments_still_come_from_manual_entries(self, built):
        f, _ = built
        assert "'Manual Entries'!" in f["PL INR "]["AT31"].value and "'Manual Entries'!" in f["PL INR "]["AT72"].value

    def test_pair_no_pivot_holds_falls_back_visibly_not_silently(self):
        facts = _facts() + [{"gl": 9999999, "cocd": "1000", "section": "Revenue", "op_main": "Weird", "op_mapping": "Domestic",
                             "sgna": 0, "manufacturing": 0, "rd": 0, "tbl": 1.0, "units": {}}]
        # 'Revenue'/'Domestic' now spans two Main groupings -> the GL set is not a whole number of pairs of either
        _, out = _build(facts)
        assert "gl-fallback" in out["at_source"]["direct_sales_inr"]

    def test_function_unavailable_on_the_holding_pivot_returns_none(self):
        pairs = {("Cogs", "Misc")}
        assert mp.getpivotdata_terms("SGNA", pairs, pairs) is None      # the Cogs pivot only has a TBL data field

    def test_double_quotes_in_item_names_are_escaped(self):
        t = mp.getpivotdata_terms("TBL", {("Sales", 'He said "x"')}, {("Sales", 'He said "x"'), ("Sales", "Other"), ("Cogs", "Z")})
        assert len(t) == 1 and '"He said ""x"""' in t[0]


# --------------------------------------------------------------------------------------------- pivot filter fix
class TestMappingPivot3Filter:
    FACTS = [{"cocd": "1000", "gl": g, "short_text": "", "main_grouping": m, "grouping": gr, "sgna": 0.0, "manufacturing": 0.0,
              "rd": 0.0, "tbl": 1.0, "diff": 0.0, "total": 1.0, "units": {}}
             for g, (m, gr) in enumerate([("Finance", "FE"), ("Non Operational Income", "Other Non Operational Income"),
                                          ("Depreciation", "Depreciation"), ("Sales", "Domestic")], start=1)]

    def test_stripped_fact_spellings_pass_the_pivot3_filter(self):
        pv = mp.compute_pivots({"facts": self.FACTS, "unit_order": [], "bs_rows": []})
        p3 = next(p for p in pv if p["name"] == "PT_Mapping3")
        cache = p3["cache"]
        shown = {cache["shared"][mp._MAIN][r[mp._MAIN]] if isinstance(r[mp._MAIN], int) else r[mp._MAIN]
                 for r in cache["recs"] if mp._rec_ok(cache, r, p3["visible"], p3["page_sel"])}
        assert {"Finance", "Non Operational Income", "Depreciation"} <= {s.strip() for s in shown} and "Sales" not in shown

    def test_item_visible_ignores_surrounding_blanks_only(self):
        assert mp._item_visible("Finance", {"Finance "}) and mp._item_visible("Finance ", {"Finance"})
        assert not mp._item_visible("Finance", {"Financing"})


# --------------------------------------------------------------------------------------------- #1/#6 solid grey
ACT = [4 + 2 * k for k in range(12)] + [29, 31, 33, 35, 46]       # D..Z, AC/AE/AG/AI, AT


def _bg(prof, r, c):
    sid = prof["cells"].get(f"{r},{c}")
    return prof["styles"][sid].get("bg_color") if sid is not None else None


class TestSolidActualsGrey:
    @pytest.mark.parametrize("sheet,last", [("PL INR ", 82), ("PL USD", 81)])
    def test_every_actuals_cell_is_grey_in_the_profile(self, sheet, last):
        prof = PROFILES[sheet]
        bad = [(r, c, _bg(prof, r, c)) for r in range(6, last + 1) for c in ACT if (_bg(prof, r, c) or "").upper() not in ("#D9D9D9", "#BFBFBF")]
        assert bad == []

    def test_budget_columns_are_not_grey(self):
        prof = PROFILES["PL INR "]
        assert all((_bg(prof, r, c) or "#FFFFFF").upper() in ("#FFFFFF", "#BFBFBF") for r in range(6, 20) for c in (3, 5, 45))

    def test_generated_actuals_columns_are_solid_grey(self, built):
        f, _ = built
        ws = f["PL INR "]
        miss = [f"{col}{r}" for col in ("D", "F", "H", "L", "Z", "AC", "AT") for r in range(6, 83)
                if not ws[f"{col}{r}"].fill.fgColor.rgb.upper().endswith(("D9D9D9", "BFBFBF"))]
        assert miss == []


# --------------------------------------------------------------------------------------------- #3 solid lines
class TestBsPlFormatSolidLines:
    def test_vertical_lines_have_no_gaps_in_the_profile(self):
        prof = PROFILES["BS PL Format"]

        def side(r, c, name):
            sid = prof["cells"].get(f"{r},{c}")
            return prof["styles"][sid].get(name, 0) if sid is not None else 0
        # month block 1 = D (left border) | E (right border); the reference keeps both lines from row 2 to row 142
        assert [r for r in range(2, 143) if not side(r, 4, "left")] == []
        assert [r for r in range(2, 143) if not side(r, 5, "right")] == []

    def test_blank_border_only_cells_are_part_of_the_profile(self):
        prof = PROFILES["BS PL Format"]
        assert prof["cells"].get("6,4") is not None and prof["cells"].get("6,5") is not None     # D6/E6: blank rows on the line

    def test_extractors_keep_left_right_border_only_cells(self):
        for fn in ("workbook_format_profile.py", "workbook_format_profile_fast.py"):
            src = open(os.path.join(ROOT, "tools", "verify", fn), encoding="utf8").read()
            assert "left" in src and "right" in src
        assert "any(bd)" in open(os.path.join(ROOT, "tools", "verify", "workbook_format_profile_fast.py"), encoding="utf8").read()


# --------------------------------------------------------------------------------------------- forward-looking columns hidden
import re  # noqa: E402
import zipfile  # noqa: E402


def _hidden_cols(period: str, sheet: str) -> set:
    p = _payload(period)
    p["facts"] = _facts()
    buf = io.BytesIO()
    wb = sty.StyledWorkbook(buf, {"in_memory": True})
    fp.base_formats(wb)
    plan = me.plan(p, ["P1", "P2"])
    st.write_statements(wb, p, plan["refs"])
    wb.close()
    z = zipfile.ZipFile(io.BytesIO(buf.getvalue()))
    wbx = z.read("xl/workbook.xml").decode()
    rid = re.search(r'<sheet name="%s" sheetId="\d+" r:id="(rId\d+)"' % re.escape(sheet), wbx).group(1)
    tgt = re.search(r'Id="%s"[^>]*Target="([^"]+)"|Target="([^"]+)"[^>]*Id="%s"' % (rid, rid), z.read("xl/_rels/workbook.xml.rels").decode())
    part = "xl/" + (tgt.group(1) or tgt.group(2)).lstrip("/").replace("xl/", "")
    out = set()
    for m in re.finditer(r"<col [^>]*>", z.read(part).decode()):
        a = m.group(0)
        if 'hidden="1"' in a:
            lo, hi = int(re.search(r'min="(\d+)"', a).group(1)), int(re.search(r'max="(\d+)"', a).group(1))
            out |= set(range(lo - 1, hi))
    return out


def _letters(cols):
    return sorted(cols)


AJ_AR = set(range(35, 44))
MONTH_PAIRS = {k: {2 + 2 * k, 3 + 2 * k} for k in range(12)}      # Budget, Actual of fiscal month k (0 = April)
QUARTER_PAIRS = {q: {27 + 2 * q, 28 + 2 * q} for q in range(4)}    # AB:AC, AD:AE, AF:AG, AH:AI


class TestFutureColumnsHidden:
    @pytest.mark.parametrize("sheet", ["PL INR ", "PL USD"])
    def test_after_april_may_to_march_are_hidden_and_april_is_shown(self, sheet):
        h = _hidden_cols("2026-04", sheet)
        assert MONTH_PAIRS[0].isdisjoint(h)                                              # Budget + Actuals April shown
        assert all(MONTH_PAIRS[k] <= h for k in range(1, 12))                            # May..March hidden
        assert QUARTER_PAIRS[0].isdisjoint(h) and all(QUARTER_PAIRS[q] <= h for q in (1, 2, 3))   # only Q1 reached
        assert AJ_AR <= h

    @pytest.mark.parametrize("sheet", ["PL INR ", "PL USD"])
    def test_after_july_april_to_july_shown_aug_to_march_hidden(self, sheet):
        h = _hidden_cols("2026-07", sheet)
        assert all(MONTH_PAIRS[k].isdisjoint(h) for k in range(0, 4))
        assert all(MONTH_PAIRS[k] <= h for k in range(4, 12))
        assert QUARTER_PAIRS[0].isdisjoint(h) and QUARTER_PAIRS[1].isdisjoint(h)         # Q2 has July in it
        assert QUARTER_PAIRS[2] <= h and QUARTER_PAIRS[3] <= h                           # AF:AI hidden
        assert AJ_AR <= h

    @pytest.mark.parametrize("sheet", ["PL INR ", "PL USD"])
    def test_ytd_columns_and_particulars_are_never_hidden(self, sheet):
        # AU (the internal "YTD less months" check column) is deliberately hidden now -- client feedback (2026-11-20,
        # PL INR item 2: "AU column not required"). A has never been visible (near-zero width in the reference); B,
        # AS, AT stay visible.
        for period in ("2026-04", "2026-07"):
            h = _hidden_cols(period, sheet)
            assert not ({0, 1, 44, 45} & h)              # A spacer, B Particulars, AS Budget YTD, AT Actuals YTD
            assert 46 in h                                # AU check -- now hidden on purpose

    def test_pl_inr_hides_the_source_block_of_later_months_only(self):
        h = _hidden_cols("2026-07", "PL INR ")
        assert {56 + k for k in range(4)}.isdisjoint(h) and all(56 + k in h for k in range(4, 12))

    def test_plain_function_matches_the_rule(self):
        assert st.forward_hidden_columns(0, False)[0] == 4 or 4 in st.forward_hidden_columns(0, False)
        assert 2 not in st.forward_hidden_columns(0, True) and 3 not in st.forward_hidden_columns(0, True)
        assert set(range(35, 44)) <= set(st.forward_hidden_columns(11, True))      # AJ..AR hidden even in March
        assert not (set(st.forward_hidden_columns(11, True)) & {2 + 2 * k for k in range(12)})   # March run shows everything
