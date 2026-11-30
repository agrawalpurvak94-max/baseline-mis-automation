"""Offline pins for tools/sap_tb_normalise.py -- the raw SAP 'G/L Account Balances' download -> RAW TB A:M
conversion added 2026-11-30 for Full MIS Processing.

No SQL, no Docker, no subprocess: every fixture is built in memory from the layout the customer's own
April-October 2026 downloads actually have (header row 5, data from row 7, G/L Acct in column C, the extra
BusA and 'Balance of Prior Periods' columns, SAP's own Debit/Credit spellings).
"""
import io
import os
import sys

import openpyxl
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (os.path.join(ROOT, "tools"), os.path.join(ROOT, "services", "mis_workbook_builder")):
    if p not in sys.path:
        sys.path.insert(0, p)

import sap_tb_normalise as nz          # noqa: E402
import input_layout as il              # noqa: E402
import mis_wf1_inputs as wf1           # noqa: E402

RAW_HEADER = [None, "CoCd", "G/L Acct", "Short Text", "Crcy", "BusA",
              "           Balance Carryforward", "       Balance of Prior Periods",
              " Debit Blnce of Reportng Period", "  Credit Balance Reporting Per.",
              "            Accumulated Balance"]
# (gl, text, carryforward, debit, credit)  -- accumulated is derived so the fixture stays self-consistent
ROWS = [(1100000, "Equity Share Capital", -401556140.0, 0.0, 0.0),
        (2799000, "Some BS Account", -1000.0, 500.0, 250.0),
        (3101100, "Sales : Domestic", 0.0, 125000.0, 25000.0),
        (6101510, "Clinical Trial Expns", 0.0, 7000.0, 1000.0)]
STAT = [(9101000, "MACHINE HR", 82728535.24), (9102000, "LABOUR HR", 24517990.69),
        (9103000, "SET UP HR", 494010.48), (9104000, "CLEAN HR", 285033.91),
        (9105000, "QC HR", 209221.32), (9106000, "PLANT OH HR", 16319964.65)]


def _raw_workbook(rows=None, stat=True, prior=0.0, banner=True, header=RAW_HEADER, sheet="April"):
    rows = ROWS if rows is None else rows
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    if banner:
        ws.cell(row=1, column=1, value="Medreich Limited          G/L Account Balances      Time 19:28:38  Date 26.11.2026")
        ws.cell(row=3, column=1, value="Carryforward Periods 00-00 2026 Reporting Periods 01-01 2026")
    for c, v in enumerate(header, 1):
        ws.cell(row=5, column=c, value=v)
    r = 7
    for gl, text, g, d, cr in rows:
        ws.cell(row=r, column=2, value=1000)
        ws.cell(row=r, column=3, value=gl)
        ws.cell(row=r, column=4, value=text)
        ws.cell(row=r, column=5, value="INR")
        ws.cell(row=r, column=7, value=g)
        ws.cell(row=r, column=8, value=prior)
        ws.cell(row=r, column=9, value=d)
        ws.cell(row=r, column=10, value=cr)
        ws.cell(row=r, column=11, value=g + d - cr + prior)
        r += 1
    if stat:
        for gl, text, amt in STAT:
            ws.cell(row=r, column=2, value=1000)
            ws.cell(row=r, column=3, value=gl)
            ws.cell(row=r, column=4, value=text)
            ws.cell(row=r, column=5, value="INR")
            ws.cell(row=r, column=7, value=0.0)
            ws.cell(row=r, column=8, value=0.0)
            ws.cell(row=r, column=9, value=amt)
            ws.cell(row=r, column=10, value=amt)
            ws.cell(row=r, column=11, value=0.0)
            r += 1
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def _prepared_workbook():
    """a TB ALREADY in the A:M contract -- the kind Finance prepare by hand"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "RAW TBL"
    for col, text in nz.CANON_HEADERS.items():
        ws.cell(row=5, column=col, value=text)
    for k, (gl, text, g, d, cr) in enumerate(ROWS):
        r = 6 + k
        ws.cell(row=r, column=2, value="BS" if gl < 2999999 else "PL")
        ws.cell(row=r, column=3, value=1000)
        ws.cell(row=r, column=4, value=gl)
        ws.cell(row=r, column=5, value=text)
        ws.cell(row=r, column=6, value="INR")
        ws.cell(row=r, column=7, value=g)
        ws.cell(row=r, column=8, value=d)
        ws.cell(row=r, column=9, value=cr)
        ws.cell(row=r, column=10, value=g + d - cr)
        ws.cell(row=r, column=11, value=g + d - cr)
        ws.cell(row=r, column=13, value=0.0)
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def _cells(b, sheet):
    wb = openpyxl.load_workbook(io.BytesIO(b), read_only=True, data_only=True)
    ws = wb[sheet]
    out = {}
    for r in ws.iter_rows(min_row=6, max_row=100, max_col=13, values_only=True):
        if isinstance(r[3], (int, float)):
            out[int(r[3])] = r
    wb.close()
    return out


# ---- recognition ------------------------------------------------------------------------------
def test_raw_download_is_recognised():
    assert nz.plan(_raw_workbook()) is not None


def test_already_prepared_file_is_left_completely_alone():
    """the regression that matters most: today's working files must not be touched"""
    assert nz.plan(_prepared_workbook()) is None
    assert nz.normalise(_prepared_workbook()) is None


def test_unrecognisable_file_is_not_converted():
    wb = openpyxl.Workbook()
    wb.active.cell(row=1, column=1, value="not a trial balance")
    buf = io.BytesIO()
    wb.save(buf)
    assert nz.plan(buf.getvalue()) is None


# ---- the conversion itself --------------------------------------------------------------------
def test_converted_file_passes_the_two_gates_that_rejected_the_download():
    """analyse_raw_tb (the A:M contract) refuses the download and must accept the conversion"""
    raw = _raw_workbook()
    with pytest.raises(il.LayoutError):
        il.analyse_raw_tb(raw, "April", plants=False, what="SAP trial balance")
    out, rep = nz.normalise(raw)
    il.analyse_raw_tb(out, rep["sheet"], plants=False, what="SAP trial balance")   # must not raise


def test_every_wf1_header_label_is_present_and_exact():
    out, rep = nz.normalise(_raw_workbook())
    wb = openpyxl.load_workbook(io.BytesIO(out), read_only=True, data_only=True)
    ws = wb[rep["sheet"]]
    for col, spec in wf1.HEADER_LABELS.items():
        labels = (spec,) if isinstance(spec, str) else tuple(spec)
        assert nz.norm(ws.cell(row=5, column=col).value) in labels, f"column {col}"
    wb.close()


def test_header_and_first_data_row_match_the_wf1_contract():
    out, rep = nz.normalise(_raw_workbook())
    assert nz.HEADER_ROW == wf1.HEADER_ROW and nz.FIRST_DATA_ROW == wf1.FIRST_DATA_ROW
    got = _cells(out, rep["sheet"])
    assert set(got) == {gl for gl, *_ in ROWS}


def test_amounts_are_copied_verbatim_not_recomputed():
    out, rep = nz.normalise(_raw_workbook())
    got = _cells(out, rep["sheet"])
    for gl, _text, g, d, cr in ROWS:
        row = got[gl]
        assert row[6] == g and row[7] == d and row[8] == cr
        assert row[9] == pytest.approx(g + d - cr)


def test_derived_columns_use_wf0_formulas():
    out, rep = nz.normalise(_raw_workbook())
    got = _cells(out, rep["sheet"])
    for gl, _text, g, d, cr in ROWS:
        row = got[gl]
        assert row[1] == ("BS" if gl < 2999999 else "PL")      # Nature
        assert row[10] == pytest.approx(g + d - cr)            # Total K  = g + h - i
        assert row[12] == pytest.approx(0.0)                   # Differnce = j - (g + h - i)
        assert row[11] is None                                 # Total from TB Current month: never read


def test_nature_is_derived_not_copied_even_when_the_source_disagrees():
    """GL 3104000/3111300: Finance typed 'BS' on a PL account in their own prepared file. WF-0 and WF-1
    both derive the class from the GL number, so the derived value is what the engine uses."""
    hdr = list(RAW_HEADER) + ["Nature"]
    wb = openpyxl.load_workbook(io.BytesIO(_raw_workbook(stat=False)), data_only=True)
    ws = wb["April"]
    ws.cell(row=5, column=12, value="Nature")
    for r in range(7, 7 + len(ROWS)):
        ws.cell(row=r, column=12, value="BS")                  # wrong for the PL rows
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    out, rep = nz.normalise(buf.getvalue())
    got = _cells(out, rep["sheet"])
    assert got[3101100][1] == "PL" and got[6101510][1] == "PL"
    assert got[1100000][1] == "BS"
    assert hdr  # fixture header kept for readability


# ---- the statistical accounts -------------------------------------------------------------------
def test_statistical_accounts_are_left_out_and_reported():
    out, rep = nz.normalise(_raw_workbook())
    assert set(_cells(out, rep["sheet"])).isdisjoint(nz.EXCLUDED_GLS)
    assert {e["gl"] for e in rep["excluded"]} == set(nz.EXCLUDED_GLS)
    text = " ".join(nz.messages(rep))
    for gl in nz.EXCLUDED_GLS:
        assert str(gl) in text, "every excluded account must be named to the user"


def test_a_statistical_account_with_a_real_balance_stops_the_run():
    """fail closed: the wash-account assumption breaking must never silently drop money"""
    rows = list(ROWS) + [(9101000, "MACHINE HR", 0.0, 500.0, 100.0)]    # accumulated 400, not 0
    with pytest.raises(nz.NormaliseError) as e:
        nz.normalise(_raw_workbook(rows=rows, stat=False))
    assert "9101000" in str(e.value) and "accumulated balance" in str(e.value)


# ---- fail-closed guards ---------------------------------------------------------------------------
def test_non_zero_prior_periods_is_refused():
    with pytest.raises(nz.NormaliseError) as e:
        nz.normalise(_raw_workbook(prior=1234.0, stat=False))
    assert "Balance of Prior Periods" in str(e.value)
    assert "01-NN" in str(e.value), "the message must say how to re-pull the download"


def test_internally_inconsistent_accumulated_balance_is_refused():
    raw = _raw_workbook(stat=False)
    wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=True)
    wb["April"].cell(row=7, column=11, value=999.0)
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    with pytest.raises(nz.NormaliseError) as e:
        nz.normalise(buf.getvalue())
    assert "carryforward + debit - credit" in str(e.value)


def test_duplicate_gl_is_refused():
    rows = list(ROWS) + [ROWS[0]]
    with pytest.raises(nz.NormaliseError) as e:
        nz.normalise(_raw_workbook(rows=rows, stat=False))
    assert "appears on rows" in str(e.value)


def test_non_numeric_amount_is_refused_never_zeroed():
    raw = _raw_workbook(stat=False)
    wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=True)
    wb["April"].cell(row=7, column=9, value="n/a")
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    with pytest.raises(nz.NormaliseError) as e:
        nz.normalise(buf.getvalue())
    assert "not a number" in str(e.value)


def test_a_duplicated_source_header_is_refused_not_guessed():
    hdr = list(RAW_HEADER)
    hdr.append(" Debit Blnce of Reportng Period")
    problems = []
    nz._map_columns(hdr, problems)
    assert problems and "not clear which one" in problems[0]


def test_report_titles_and_totals_below_the_data_are_dropped_as_non_data_rows():
    raw = _raw_workbook(stat=False)
    wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=True)
    ws = wb["April"]
    ws.cell(row=20, column=4, value="** Total")
    ws.cell(row=20, column=7, value=123.0)
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    out, rep = nz.normalise(buf.getvalue())
    assert 20 in rep["non_data_rows"]
    assert len(_cells(out, rep["sheet"])) == len(ROWS)


def test_all_problems_are_reported_together_not_just_the_first():
    rows = list(ROWS) + [ROWS[0]]
    with pytest.raises(nz.NormaliseError) as e:
        nz.normalise(_raw_workbook(rows=rows, stat=False, prior=5.0))
    assert len(e.value.problems) > 1


# ---- the period banner (replaces the 'TRIAL BALANCE - DD.MM.YYYY' cross-check) -----------------
@pytest.mark.parametrize("last,expected", [(1, "2026-04"), (2, "2026-05"), (7, "2026-10"),
                                           (9, "2026-12"), (10, "2027-01"), (12, "2027-03")])
def test_fiscal_period_maps_to_the_right_calendar_month(last, expected):
    """Medreich's fiscal year starts in April: period 01 is April, and 10..12 roll into the next year."""
    m = [[f"Carryforward Periods 00-00 2026 Reporting Periods 01-{last:02d} 2026"], [], [], []]
    assert reporting_period_of(m)["period"] == expected


def reporting_period_of(m):
    return nz.reporting_period(m, header_row=5)


def test_the_real_download_banner_is_parsed():
    out, rep = nz.normalise(_raw_workbook())
    assert rep["reporting_period"]["period"] == "2026-04"
    assert rep["reporting_period"]["first_period"] == 1


def test_the_banner_is_carried_into_the_converted_file():
    """provenance must survive the conversion -- otherwise the period cross-check is silently lost"""
    out, rep = nz.normalise(_raw_workbook())
    wb = openpyxl.load_workbook(io.BytesIO(out), read_only=True, data_only=True)
    ws = wb[rep["sheet"]]
    above = " ".join(str(ws.cell(row=r, column=1).value or "") for r in range(1, 5))
    wb.close()
    assert "Reporting Periods 01-01 2026" in above
    assert "G/L Account Balances" in above


def test_a_download_with_no_banner_reports_no_period_rather_than_guessing():
    out, rep = nz.normalise(_raw_workbook(banner=False))
    assert rep["reporting_period"] is None


# ---- provenance -------------------------------------------------------------------------------
def test_the_exclusion_list_carries_its_evidence():
    assert len(nz.EXCLUDED_GLS) == 6
    assert "accumulated balance == 0" in nz.EXCLUSION_SOURCE
    assert all(1000000 <= gl <= 9999999 for gl in nz.EXCLUDED_GLS)
