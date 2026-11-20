"""Historical regression on the real 2026-08 data (marker real_data): the two known historical cases of the reference workbook must come out exactly as the
client-confirmed rules require, in the SQL engine results AND in every RAW TB workbook built from them (the builder's own build and the workbook the live n8n
workflow published to the MIS File Service).
  GL 3111300 - the historical RAW TB row 220 hardcodes Nature 'BS'; the deterministic rule IF(GL<2999999,"BS","PL") makes it PL (INFO WF0_NATURE_MISMATCH,
               never blocking); FBL3N 1410 -25,872.00 + 1900 -186,001.20 = K -211,873.20, AC 0, PASS.
  GL 7401000 - booked only in KE5Z although FBL3N is its expected source: WF0_SOURCE_LOCATION_EXCEPTION, PENDING in WF-0.1, accepted in WF-0.2 because the KE5Z
               total 1,726,797.33 over 5 profit centres reconciles to RAW TB K; INFO only; recon PASS."""
import io
import json
import os

import openpyxl
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tests", "fixtures")
UNIT = ["1410", "1120", "1130", "1150", "1460", "1700", "1715", "1799", "1000", "1010", "1900", "1910", "1170", "1180", "1510"]
GL_7401000_PCS = {"1000": 4347.42, "1130": 48587.0, "1170": 1510278.05, "1410": 40600.0, "1510": 122984.86}
GL_3111300_PCS = {"1410": -25872.0, "1900": -186001.2}

pytestmark = pytest.mark.real_data


def _ptr(name):
    p = os.path.join(FIX, name)
    if not os.path.exists(p):
        pytest.skip("no evidence pointer " + name)
    return json.load(open(p, encoding="utf-8-sig"))


@pytest.fixture(scope="module")
def payload():
    p = _ptr("mis_builder_real_evidence.json")["payload_path"]
    if not os.path.exists(p):
        pytest.skip("real-data payload not on this machine")
    return json.load(open(p, encoding="utf-8-sig"))


def workbooks():
    out = []
    for name, key in (("mis_builder_real_evidence.json", "built_workbook"), ("mis_wf0_live_evidence.json", "published_workbook")):
        p = os.path.join(FIX, name)
        if os.path.exists(p):
            v = json.load(open(p, encoding="utf-8-sig")).get(key)
            if v and os.path.exists(v):
                out.append(v)
    return out


def test_gl_3111300_nature_corrected_in_sql(payload):
    r = [x for x in payload["raw_tb"] if x["gl"] == 3111300]
    assert len(r) == 1 and r[0]["source_row"] == 220
    r = r[0]
    assert (r["supplied_nature"], r["nature"], r["recon_status"]) == ("BS", "PL", "PASS")
    assert abs(r["k"] - (-211873.2)) < 0.005 and abs(r["ac"]) < 0.005
    agg = {a["profit_centre"]: a["amount"] for a in payload["aggregated_source"] if a["gl"] == 3111300}
    assert agg == pytest.approx(GL_3111300_PCS)
    f = [x for x in payload["findings"] if x["code"] == "WF0_NATURE_MISMATCH"]
    assert len(f) == 1 and f[0]["severity"] == "INFO" and f[0]["row"] == 220 and (f[0]["actual"], f[0]["expected"]) == ("BS", "PL")


def test_gl_7401000_source_location_exception_accepted_in_sql(payload):
    r = [x for x in payload["raw_tb"] if x["gl"] == 7401000]
    assert len(r) == 1 and r[0]["recon_status"] == "PASS" and abs(r[0]["k"] - 1726797.33) < 0.005 and abs(r[0]["ac"]) < 0.005
    agg = [a for a in payload["aggregated_source"] if a["gl"] == 7401000]
    assert {a["profit_centre"]: a["amount"] for a in agg} == pytest.approx(GL_7401000_PCS)
    assert {(a["source"], a["expected_source"], a["source_decision"], a["validation_status"], a["exception_code"]) for a in agg} == {
        ("KE5Z", "FBL3N", "EXCEPTION_ACCEPTED", "PASS", "WF0_SOURCE_LOCATION_EXCEPTION")}
    assert abs(sum(GL_7401000_PCS.values()) - 1726797.33) < 0.005
    exc = [f for f in payload["findings"] if f["code"] == "WF0_SOURCE_LOCATION_EXCEPTION"]
    assert [(f["workflow"], f["severity"]) for f in exc] == [("WF-0.1", "INFO"), ("WF-0.2", "INFO")]
    assert "PENDING" in exc[0]["message"] and "reconciles" in exc[1]["message"]


def test_neither_case_blocks_the_release(payload):
    assert payload["run"]["status"] == "PASS" and payload["run"]["proceed"] is True and payload["run"]["wf01_status"] == "PASS"
    assert all(f["severity"] == "INFO" for f in payload["findings"])
    pl = [x for x in payload["raw_tb"] if x["nature"] == "PL"]
    assert len(pl) == 151 and all(x["recon_status"] == "PASS" for x in pl)


@pytest.mark.parametrize("path", workbooks() or [pytest.param(None, marks=pytest.mark.skip(reason="no workbook evidence"))])
def test_both_cases_in_every_built_or_published_workbook(path, payload):
    wb = openpyxl.load_workbook(io.BytesIO(open(path, "rb").read()), data_only=True)
    ws = wb["WF0 Working"]
    rows = {ws.cell(r, 4).value: r for r in range(2, ws.max_row + 1)}
    r = rows[3111300]
    assert ws.cell(r, 2).value == "PL"                                         # Nature formula result, not the historical 'BS'
    assert abs(ws.cell(r, 11).value - (-211873.2)) < 0.005 and abs(ws.cell(r, 29).value) < 0.005
    for pc, amt in GL_3111300_PCS.items():
        assert abs(ws.cell(r, 14 + UNIT.index(pc)).value - amt) < 0.005
    r = rows[7401000]
    assert abs(ws.cell(r, 11).value - 1726797.33) < 0.005 and abs(ws.cell(r, 29).value) < 0.005
    for pc, amt in GL_7401000_PCS.items():
        assert abs(ws.cell(r, 14 + UNIT.index(pc)).value - amt) < 0.005
    codes = [row[3] for row in wb["WF0 Validation"].iter_rows(min_row=2, values_only=True)]
    assert codes.count("WF0_NATURE_MISMATCH") == 1 and codes.count("WF0_SOURCE_LOCATION_EXCEPTION") == 2
    run = {a: b for a, b in wb["WF0 Run"].iter_rows(min_row=2, values_only=True)}
    assert run["wf02_status"] == "PASS" and run["released (proceed)"] == "TRUE" and run["reconciliation_fail"] == 0
