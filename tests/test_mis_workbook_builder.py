"""Unit tests of the MIS phase `mis_wf0_raw_tb` of the shared Workbook Builder (services/mis_workbook_builder/mis_wf0_raw_tb.py): intake (valid / wrong kind /
bad name / multi-sheet / empty / not an xlsx), build + self-validation, rejected payloads, and validation that FAILS on a tampered workbook. The real-data
case (marker real_data) builds the workbook from the SQL output payload of the real 2026-08 run and checks every cached cell against the SQL results."""
import copy
import io
import json
import os
import sys

import openpyxl
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "services", "mis_workbook_builder"))
import mis_wf0_raw_tb as mis   # noqa: E402

RUN_ID = "MED-MIS-20261024-000000-abcdef"


def xlsx(rows, sheets=1):
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    for n in range(1, sheets):
        wb.create_sheet("Extra%d" % n)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def synthetic_payload(proceed=True):
    agg = [{"gl": 3101100, "profit_centre": "1410", "source": "FBL3N", "amount": -1000.0},
           {"gl": 3101100, "profit_centre": "1130", "source": "FBL3N", "amount": -500.0},
           {"gl": 5100100, "profit_centre": "1510", "source": "KE5Z", "amount": 250.5}]
    raw = [{"source_row": 6, "gl": 1100000, "nature": "BS", "company_code": "1000", "short_text": "Equity", "g": -10.0, "h": 0.0, "i": 0.0, "j": -10.0},
           {"source_row": 7, "gl": 3101100, "nature": "PL", "company_code": "1000", "short_text": "Sales", "g": 0.0, "h": 0.0, "i": 1500.0, "j": -1500.0},
           {"source_row": 8, "gl": 5100100, "nature": "PL", "company_code": "1000", "short_text": "R&D", "g": 0.0, "h": 250.5, "i": 0.0, "j": 250.5}]
    return {"run": {"run_id": RUN_ID, "period_label": "2026-08", "proceed": proceed, "status": "PASS" if proceed else "FAIL", "tolerance_inr": 100.0},
            "unit_order": list(mis.UNIT_ORDER), "aggregated_source": agg, "raw_tb": raw,
            "findings": [{"workflow": "WF-0.1", "step": "LOAD_FBL3N", "seq": 1, "code": "WF0_BLANK_ROW_EXCLUDED", "severity": "INFO", "message": "x"}]}


def expected_of(summary, tol=100.0):
    return dict(summary, tolerance_inr=tol)


# ---- intake ------------------------------------------------------------------------------------------------------------------------------------------
def test_intake_valid_fbl3n_keeps_blank_rows_and_batches():
    data = xlsx([["G/L Acct", "Profit Center", "Amount"], [3101100, "1410", -1000.25], [], [3101100, "1130", 5.0]])
    r = mis.intake("fbl3n", data, "MIS_FBL3N_2026-08.xlsx", batch_size=2)
    assert r["rows_in_file"] == 4 and r["batch_count"] == 2 and len(r["sha256"]) == 64
    rows = [x for b in r["batches"] for x in json.loads(b["rows_json"])]
    assert [x["row"] for x in rows] == [1, 2, 3, 4]
    assert rows[1]["cells"] == ["3101100", "1410", "-1000.25"] and rows[2]["cells"] == []


@pytest.mark.parametrize("kind,rows", [("fbl3n", [["Account", "x"], [1, 2]]), ("ke5z", [["G/L Acct", "x"], [1, 2]])])
def test_intake_wrong_kind_refused(kind, rows):
    with pytest.raises(mis.IntakeError, match="WRONG_FILE_KIND"):
        mis.intake(kind, xlsx(rows))


@pytest.mark.parametrize("name", ["MIS_KE5Z_2026-08.xlsx", "FBL3N_2026-08.xlsx", "MIS_FBL3N_2026-8.xlsx", "MIS_FBL3N_2026-08.xls"])
def test_intake_bad_or_mismatched_file_name_refused(name):
    with pytest.raises(mis.IntakeError, match="does not follow"):
        mis.intake("fbl3n", xlsx([["G/L Acct"]]), name)


def test_intake_multi_sheet_empty_and_garbage_refused():
    with pytest.raises(mis.IntakeError, match="exactly one worksheet"):
        mis.intake("fbl3n", xlsx([["G/L Acct"]], sheets=2))
    with pytest.raises(mis.IntakeError, match="empty request body"):
        mis.intake("fbl3n", b"")
    with pytest.raises(mis.IntakeError, match="not a readable"):
        mis.intake("fbl3n", b"not an xlsx at all")
    with pytest.raises(mis.IntakeError, match="worksheet is empty"):
        mis.intake("fbl3n", xlsx([]))
    with pytest.raises(mis.IntakeError, match="unknown intake kind"):
        mis.intake("budget", xlsx([["x"]]))


def test_intake_raw_tb_header_found_below_title_rows():
    r = mis.intake("raw-tb", xlsx([["Trial balance"], [], ["", "", "CoCd", "G/L acct"], ["", "", "1000", 1100000]]), "MIS_RAWTB_2026-08.xlsx")
    assert r["rows_in_file"] == 4


# ---- build / validate --------------------------------------------------------------------------------------------------------------------------------
def test_build_valid_payload_self_validates():
    data, s = mis.build(synthetic_payload())
    assert s["output_file_name"] == "MIS_WF0_RAWTB_2026-08_%s_RELEASED.xlsx" % RUN_ID
    assert (s["data_rows"], s["aggregated_rows"], s["finding_rows"], s["pl_rows"], s["recon_pass"], s["recon_fail"]) == (3, 3, 1, 2, 2, 0)
    rep = mis.validate(data, expected_of(s))
    assert rep["passed"], rep["failed"]
    ws = openpyxl.load_workbook(io.BytesIO(data))["WF0 Working"]
    assert ws["B2"].value == '=IF($D2<2999999,"BS","PL")' and ws["AC3"].value == '=IF($B3="BS",0,(SUM($N3:$AB3)-$K3))'


def test_build_not_released_name():
    _, s = mis.build(synthetic_payload(proceed=False))
    assert s["output_file_name"].endswith("_NOT_RELEASED.xlsx") and s["proceed"] is False


@pytest.mark.parametrize("mutate,msg", [
    (lambda p: p.pop("raw_tb"), "missing 'raw_tb'"),
    (lambda p: p["run"].pop("tolerance_inr"), "missing 'tolerance_inr'"),
    (lambda p: p["run"].update(run_id="RUN-1"), "malformed"),
    (lambda p: p.update(unit_order=list(reversed(mis.UNIT_ORDER))), "unit_order"),
    (lambda p: p.update(raw_tb=[]), "nothing to build"),
    (lambda p: p["raw_tb"][0].update(g="abc"), "not numeric"),
    (lambda p: p["aggregated_source"][0].pop("amount"), "missing 'amount'"),
])
def test_build_rejects_malformed_payload(mutate, msg):
    p = synthetic_payload()
    mutate(p)
    with pytest.raises(mis.PayloadError, match=msg):
        mis.build(p)


def _tamper(data, sheet, cell, value):
    wb = openpyxl.load_workbook(io.BytesIO(data))
    wb[sheet][cell] = value
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


@pytest.mark.parametrize("sheet,cell,value,check", [
    ("WF0 Working", "K3", "=G3+H3", "every formula equals its template"),
    ("WF0 Aggregated Source", "D2", -999.0, "every cached value"),
    ("WF0 Run", "B2", "MED-MIS-20991231-000000-000000", "run sheet"),
])
def test_validate_fails_on_tampered_workbook(sheet, cell, value, check):
    data, s = mis.build(synthetic_payload())
    rep = mis.validate(_tamper(data, sheet, cell, value), expected_of(s))
    assert not rep["passed"] and any(f["check"].startswith(check) for f in rep["failed"]), rep["failed"]


def test_validate_fails_on_wrong_expectation_and_garbage():
    data, s = mis.build(synthetic_payload())
    assert not mis.validate(data, dict(expected_of(s), recon_fail=1))["passed"]
    assert not mis.validate(data, dict(expected_of(s), data_rows=4))["passed"]
    assert not mis.validate(b"garbage", expected_of(s))["passed"]


# ---- real data (the SQL output payload of the real 2026-08 run) --------------------------------------------------------------------------------------
def _real_payload():
    ptr = os.path.join(ROOT, "tests", "fixtures", "mis_builder_real_evidence.json")
    if not os.path.exists(ptr):
        pytest.skip("no real-data builder evidence pointer")
    p = json.load(open(ptr, encoding="utf-8-sig"))["payload_path"]
    if not os.path.exists(p):
        pytest.skip("real-data payload not present on this machine")
    return json.load(open(p, encoding="utf-8-sig"))


@pytest.mark.real_data
def test_real_payload_builds_validates_and_matches_sql_cell_for_cell():
    p = _real_payload()
    data, s = mis.build(copy.deepcopy(p))
    assert (s["data_rows"], s["aggregated_rows"], s["pl_rows"], s["recon_pass"], s["recon_fail"]) == (362, 547, 151, 151, 0)
    rep = mis.validate(data, expected_of(s, p["run"]["tolerance_inr"]))
    assert rep["passed"], rep["failed"]
    ws = openpyxl.load_workbook(io.BytesIO(data), data_only=True)["WF0 Working"]
    for n, r in enumerate(p["raw_tb"], 2):                           # builder cached values == SQL engine results (K, M, AC, Nature)
        assert ws["D%d" % n].value == r["gl"]
        assert abs(ws["K%d" % n].value - r["k"]) < 0.0005 and abs(ws["M%d" % n].value - r["m"]) < 0.0005
        assert abs(ws["AC%d" % n].value - r["ac"]) < 0.0005 and ws["B%d" % n].value == ("BS" if r["gl"] < 2999999 else "PL")
