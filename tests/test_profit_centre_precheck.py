"""Offline pins for the Profit Centre pre-check added 2026-11-30.

WF-0.1 has always blocked a transaction row whose Profit Centre is blank or not one of the approved
15 (WF0_INVALID_PROFIT_CENTRE). It did so only after parsing the whole export, minutes into a run.
These pins cover the pre-check that applies the SAME rule at upload time, and above all that it
tells Finance, in plain English, what to do about it.

The fixtures reproduce the real shape of the customer's own September FBL3N, which is what found
this: three leading blank columns, two Head-Office insurance postings with no Profit Centre
(GL 5501720, 162,713.83 between them), and month-end FX revaluation pairs on GL 6508100 that cancel
out to exactly zero.
"""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (os.path.join(ROOT, "tools"), os.path.join(ROOT, "services", "mis_workbook_builder")):
    if p not in sys.path:
        sys.path.insert(0, p)

import input_layout as il          # noqa: E402
import mis_wf1_inputs as wf1       # noqa: E402

# the shape analyse_sap hands on: column LETTERS per mapped field, plus the header row
REP = {"header_row": 1, "sheet": "YTD Sep 2026",
       "columns": {"gl": "E", "profit_centre": "L", "amount_local": "H", "posting_date": "D"}}
HEADER = ["DocumentNo", "Type", "Doc. Date", "Pstng Date", "G/L Acct", "Amount in Doc. Curr.", "Crcy",
          "Amount in Local Crcy", "LCurr", "OffsetAcct", "Reference Key 3", "Profit Ctr", "Text"]


def row(doc, gl, amount, pc, date="03.04.2026"):
    return [doc, "SA", date, date, gl, amount, "INR", amount, "INR", "12309", "ref", pc, "text"]


def matrix(rows):
    return [list(HEADER)] + [list(r) for r in rows]


GOOD = row("900000001", 3101100, -337862.25, "1130")


def test_a_clean_export_says_nothing():
    assert il.profit_centre_check(matrix([GOOD, row("900000002", 5501720, 100.0, "1410")]),
                                  REP, "FBL3N", "FBL3N export") is None


def test_the_approved_list_is_the_projects_own_fifteen():
    assert set(il.APPROVED_PROFIT_CENTRES) == set(wf1.UNIT_ORDER)
    assert len(il.APPROVED_PROFIT_CENTRES) == 15


def test_a_blank_profit_centre_is_caught():
    r = il.profit_centre_check(matrix([GOOD, row("800800026", 5501720, 1910.0, None)]),
                               REP, "FBL3N", "FBL3N export")
    assert r is not None and r["blank"] == 1 and r["unapproved"] == 0
    assert r["rows"][0]["gl"] == 5501720 and r["rows"][0]["amount"] == 1910.0
    assert r["rows"][0]["document"] == "800800026"


def test_an_unapproved_profit_centre_is_caught_and_reported_separately():
    r = il.profit_centre_check(matrix([GOOD, row("900000009", 5501720, 50.0, "9999")]),
                               REP, "FBL3N", "FBL3N export")
    assert r["unapproved"] == 1 and r["blank"] == 0
    assert r["rows"][0]["value"] == "9999"


def test_non_transaction_rows_are_ignored_exactly_as_wf0_ignores_them():
    """a footer/total row has no plausible 7-digit G/L; WF-0 drops it, so it must not be reported here"""
    assert il.profit_centre_check(matrix([GOOD, row("", "** Total", 123.0, None)]),
                                  REP, "FBL3N", "FBL3N export") is None


def test_cancelling_pairs_are_identified_as_netting_to_zero():
    rows = [GOOD,
            row("700000001", 6508100, -147431224.0, None, "30.04.2026"),
            row("700000002", 6508100, 147431224.0, None, "30.04.2026")]
    r = il.profit_centre_check(matrix(rows), REP, "FBL3N", "FBL3N export")
    g = [x for x in r["groups"] if x["gl"] == 6508100][0]
    assert g["nets_to_zero"] is True and abs(g["net"]) < 0.005


def test_real_value_is_not_reported_as_harmless():
    rows = [GOOD,
            row("800800026", 5501720, 1910.0, None),
            row("800800027", 5501720, 160803.83, None, "10.04.2026")]
    r = il.profit_centre_check(matrix(rows), REP, "FBL3N", "FBL3N export")
    g = [x for x in r["groups"] if x["gl"] == 5501720][0]
    assert g["nets_to_zero"] is False
    assert g["net"] == pytest.approx(162713.83)


def test_the_september_shape_end_to_end():
    """both groups together, as the customer's own file has them"""
    rows = [GOOD,
            row("800800026", 5501720, 1910.0, None),
            row("800800027", 5501720, 160803.83, None, "10.04.2026"),
            row("700000001", 6508100, -147431224.0, None, "30.04.2026"),
            row("700000002", 6508100, 147431224.0, None, "30.04.2026")]
    r = il.profit_centre_check(matrix(rows), REP, "FBL3N", "FBL3N export")
    assert len(r["rows"]) == 4 and r["blank"] == 4
    assert [g["gl"] for g in r["groups"]] == [5501720, 6508100]
    msgs = il.profit_centre_messages(r)
    text = " ".join(msgs)
    # the headline states the problem in business terms, not in finding codes
    assert "cannot be assigned to a plant" in text
    assert "WF0_INVALID_PROFIT_CENTRE" not in text and "BLOCKING" not in text
    # each group is characterised correctly
    assert "cancel each other out" in text
    assert "162,713.83" in text
    # the documents Finance needs are named
    assert "800800026" in text and "800800027" in text
    # and it says what to do, including that nothing will be guessed
    assert "what to do" in text and "download the export again" in text
    assert "not be guessed" in text


def test_messages_name_every_approved_plant_so_finance_can_pick_one():
    r = il.profit_centre_check(matrix([GOOD, row("800800026", 5501720, 1910.0, None)]),
                               REP, "FBL3N", "FBL3N export")
    text = " ".join(il.profit_centre_messages(r))
    for code in wf1.UNIT_ORDER:
        assert code in text


def test_long_lists_are_summarised_not_dumped():
    rows = [GOOD] + [row(f"80080{i:04d}", 5501720, 10.0, None) for i in range(20)]
    r = il.profit_centre_check(matrix(rows), REP, "FBL3N", "FBL3N export")
    text = " ".join(il.profit_centre_messages(r))
    assert "and 14 more" in text


def test_a_source_without_a_profit_centre_column_is_not_second_guessed():
    rep = {"header_row": 1, "sheet": "x", "columns": {"gl": "E"}}
    assert il.profit_centre_check(matrix([GOOD]), rep, "RAW_TB", "SAP trial balance") is None


def test_ke5z_is_checked_too():
    rep = {"header_row": 1, "sheet": "k", "columns": {"gl": "E", "profit_centre": "L", "amount_pclc": "H"}}
    r = il.profit_centre_check(matrix([GOOD, row("1", 7105100, 362.0, None)]), rep, "KE5Z", "KE5Z export")
    assert r is not None and r["blank"] == 1
