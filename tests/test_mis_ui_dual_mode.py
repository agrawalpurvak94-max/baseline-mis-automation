"""Offline tests for the MIS Finance UI's two execution modes (tools/mis_tester_ui) and the
WF-0.2 -> WF-1 RAW TB assembly (tools/raw_tb_assembly.py).

No SQL, n8n, Docker, File Service or network: every external call of pipeline.py is replaced by an
in-memory fake, and every file is written under the conftest run directory. The ONE exception is
`test_assembly_real_data_reproduces_client_raw_tb`, which READS (never writes) the real 2026-08 SAP
set and the real client 'April RAW TB.xlsx' from the File Service's served folder, and skips when
they are absent.
"""
import hashlib
import io
import json
import os
import sys
import time
import uuid

import openpyxl
import pytest

from conftest import REPO

sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "tools" / "mis_tester_ui"))
sys.path.insert(0, str(REPO / "services" / "mis_workbook_builder"))

import mis_wf1_inputs  # noqa: E402
import pipeline  # noqa: E402
import raw_tb_assembly as asm  # noqa: E402

UNITS = asm.UNIT_ORDER
HEADER = ["", "Nature", "CoCd", "G/L acct", "Short Text", "Crcy", "Balance Carryforward", "Debit rept.period",
          "Credit report per.", "Accumulated balance", "Total", "Total from TB Current month", "Differnce"]


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def _save(wb):
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _gls(n=320):
    half = n // 2
    return [1100000 + i * 10 for i in range(half)] + [3101100 + i * 10 for i in range(n - half)]


def _tb_rows(n=320):
    rows = []
    for k, gl in enumerate(_gls(n)):
        g, h, i = 1000.0 + k, 50.0 * (k % 7), 20.0 * (k % 5)
        tot = g + h - i
        rows.append([None, "BS" if gl < 2999999 else "PL", 1000, gl, f"Account {gl}", "INR", g, h, i, tot, tot, tot, 0])
    return rows


def _plant(gl, tot):
    """deterministic split of a PL total over three plants; BS rows carry no plant amounts"""
    if gl < 2999999:
        return {}
    return {0: tot * 0.5, 4: tot * 0.3, 8: tot - tot * 0.5 - tot * 0.3}


def _sap_tb_bytes(n=320, title="TRIAL BALANCE  - 31.07.2026"):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "RAW TB"
    ws.cell(row=3, column=5, value=title)
    for c, v in enumerate(HEADER, 1):
        if v:
            ws.cell(row=5, column=c, value=v)
    for r, row in enumerate(_tb_rows(n), 6):
        for c, v in enumerate(row, 1):
            if v is not None:
                ws.cell(row=r, column=c, value=v)
    return _save(wb)


def _raw_tb_bytes(n=320, sheet="RAW TBL", title="TRIAL BALANCE  - 31.07.2026", budget=False):
    """a complete client-style RAW TB (A:M + plant columns N:AB + AC)"""
    wb = openpyxl.load_workbook(io.BytesIO(_sap_tb_bytes(n, title)))
    ws = wb.active
    ws.title = sheet
    for k, u in enumerate(UNITS):
        ws.cell(row=5, column=14 + k, value=int(u))
    ws.cell(row=5, column=29, value="Reconciliation")
    for r, row in enumerate(_tb_rows(n), 6):
        for idx, v in _plant(row[3], row[10]).items():
            ws.cell(row=r, column=14 + idx, value=v)
        ws.cell(row=r, column=29, value=0)
    if budget:
        _add_budget_sheet(wb.create_sheet(pipeline.BUDGET_SHEET))
    return _save(wb)


def _add_budget_sheet(ws):
    ws.cell(row=1, column=2, value="Budget FY 2026-27")
    for c, v in enumerate(["Particulars", "Apr-26", "May-26", "Jun-26", "Q1", "Jul-26", "FY 26-27"], 2):
        ws.cell(row=2, column=c, value=v)
    for r in range(3, 63):
        ws.cell(row=r, column=2, value=f"Budget line {r}")
        for c in range(3, 9):
            ws.cell(row=r, column=c, value=float(r * c))


def _budget_bytes(sheet=pipeline.BUDGET_SHEET):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    _add_budget_sheet(ws)
    return _save(wb)


def _wf0_bytes(n=320, run_id="MED-MIS-20261114-120000-abcdef", released=True, drop_gl=None, bump_gl=None):
    import mis_wf0_raw_tb
    wb = openpyxl.Workbook()
    wb.active.title = asm.WF0_SHEETS[0]
    ww = wb.create_sheet(asm.WF0_SHEETS[1])
    for c, v in enumerate(mis_wf0_raw_tb.WORKING_HEADER, 1):
        ww.cell(row=1, column=c, value=int(v) if str(v).isdigit() else v)
    r = 2
    for row in _tb_rows(n):
        gl = row[3]
        if gl == drop_gl:
            continue
        vals = list(row)
        if gl == bump_gl:
            vals[6] += 1.0
        for c in (2, 3, 4, 5):
            ww.cell(row=r, column=c, value=vals[c - 1])
        for c in (7, 8, 9, 10, 11, 13):
            ww.cell(row=r, column=c, value=vals[c - 1])
        for idx, v in _plant(gl, row[10]).items():
            ww.cell(row=r, column=14 + idx, value=v)
        ww.cell(row=r, column=29, value=0)
        r += 1
    wb.create_sheet(asm.WF0_SHEETS[2]).cell(row=1, column=1, value="Workflow")
    run = wb.create_sheet(asm.WF0_SHEETS[3])
    for k, (a, b) in enumerate([("Item", "Value"), ("run_id", run_id), ("period", "2026-07"), ("wf02_status", "PASS"),
                                ("released (proceed)", "TRUE" if released else "FALSE")], 1):
        run.cell(row=k, column=1, value=a)
        run.cell(row=k, column=2, value=b)
    return _save(wb)


def _sheet_matrix(b, sheet, max_col=29):
    wb = openpyxl.load_workbook(io.BytesIO(b), read_only=True, data_only=True)
    try:
        return [list(r) for r in wb[sheet].iter_rows(min_row=1, max_row=400, max_col=max_col, values_only=True)]
    finally:
        wb.close()


# ---------------------------------------------------------------------------------------------
# WF-0.2 -> WF-1 assembly
# ---------------------------------------------------------------------------------------------
def test_assembly_produces_a_raw_tb_that_passes_all_wf1_checks():
    tb = _sap_tb_bytes()
    out, rep = asm.assemble(tb, _wf0_bytes())
    res = mis_wf1_inputs.validate_and_extract(out, raw_tb_source_sheet=asm.OUTPUT_SHEET, require_budget=False)
    assert res["validation_ok"], res["failed"]
    assert rep["rows"] == 320 and rep["wf0_run_id"] == "MED-MIS-20261114-120000-abcdef"
    m_out, m_tb = _sheet_matrix(out, asm.OUTPUT_SHEET), _sheet_matrix(tb, "RAW TB", 13)
    for r in range(len(m_tb)):                       # A:M verbatim from the SAP trial balance
        assert m_out[r][:13] == m_tb[r][:13]
    assert [str(v) for v in m_out[4][13:28]] == UNITS


def test_assembly_copies_plant_columns_verbatim_from_wf0():
    wf0 = _wf0_bytes()
    out, rep = asm.assemble(_sap_tb_bytes(), wf0)
    m = {x[3]: x for x in _sheet_matrix(out, asm.OUTPUT_SHEET)[5:] if isinstance(x[3], int)}
    src = {x[3]: x for x in _sheet_matrix(wf0, "WF0 Working")[1:] if isinstance(x[3], int)}
    assert set(m) == set(src)
    for gl, row in src.items():
        assert m[gl][13:29] == row[13:29], gl                 # exact equality, plant columns + AC
    assert rep["plant_cells"] == sum(len(_plant(r[3], r[10])) for r in _tb_rows())


@pytest.mark.parametrize("v", [351.59999999999997, 0.30000000000000004, 200142580382.09995, -1.988939940927859e-05,
                               -401556140, "   Balance Carryforward", "a & <b>"])
def test_assembly_writer_round_trips_values_exactly(v):
    b = asm._xlsx_bytes("RAW TB", {(1, 1): v})
    assert openpyxl.load_workbook(io.BytesIO(b), read_only=True)["RAW TB"]["A1"].value == v


@pytest.mark.parametrize("kwargs, needle", [
    ({"drop_gl": 3101100}, "cover different GLs"),
    ({"bump_gl": 1100010}, "was not run on this trial balance"),
    ({"released": False}, "NOT released"),
])
def test_assembly_fails_closed(kwargs, needle):
    with pytest.raises(asm.AssemblyError, match=needle):
        asm.assemble(_sap_tb_bytes(), _wf0_bytes(**kwargs))


def test_assembly_locates_a_shifted_header_and_gives_identical_output():
    """was: header must be on row 5 (2026-11-14 layout tolerance: located by name, same output)"""
    wb = openpyxl.load_workbook(io.BytesIO(_sap_tb_bytes()))
    wb.active.insert_rows(1)
    shifted, _ = asm.assemble(_save(wb), _wf0_bytes())
    baseline, _ = asm.assemble(_sap_tb_bytes(), _wf0_bytes())
    assert _sheet_matrix(shifted, asm.OUTPUT_SHEET)[2:] == _sheet_matrix(baseline, asm.OUTPUT_SHEET)[2:]


def test_assembly_rejects_tb_without_a_header_row():
    wb = openpyxl.load_workbook(io.BytesIO(_sap_tb_bytes()))
    wb.active.cell(row=5, column=4, value="Account no")
    with pytest.raises(asm.AssemblyError, match="no header row"):
        asm.assemble(_save(wb), _wf0_bytes())


REAL_IN = r"C:\Medreich-Replica\files\MedreichMIS\Input"
REAL_TB = os.path.join(REAL_IN, "MIS_RAWTB_2026-08.xlsx")
REAL_WF0 = r"C:\Medreich-Replica\files\MedreichMIS\Output\MIS_WF0_RAWTB_2026-08_MED-MIS-20261024-181126-e4fd86_RELEASED.xlsx"
REAL_CLIENT = os.path.join(REAL_IN, "April RAW TB.xlsx")


@pytest.mark.skipif(not all(os.path.exists(p) for p in (REAL_TB, REAL_WF0, REAL_CLIENT)),
                    reason="real 2026-08 WF-0 set / April client RAW TB not present on this machine")
def test_assembly_real_data_reproduces_client_raw_tb():
    """The dev SAP set labelled 2026-08 is the April 2026 trial balance ('TRIAL BALANCE - 30.04.2026');
    TB A:M + WF-0.2 N:AB must reproduce the client's own April RAW TBL exactly."""
    tb, wf0 = open(REAL_TB, "rb").read(), open(REAL_WF0, "rb").read()
    out, rep = asm.assemble(tb, wf0)
    assert rep["wf0_run_id"] == "MED-MIS-20261024-181126-e4fd86"
    res = mis_wf1_inputs.validate_and_extract(out, raw_tb_source_sheet=asm.OUTPUT_SHEET, require_budget=False)
    assert res["validation_ok"], res["failed"]
    mine = {r[3]: r for r in _sheet_matrix(out, asm.OUTPUT_SHEET)[5:] if isinstance(r[3], (int, float))}
    wb = openpyxl.load_workbook(REAL_CLIENT, read_only=True, data_only=True)
    client = {r[3]: r for r in wb["RAW TBL"].iter_rows(min_row=6, max_row=2000, max_col=29, values_only=True)
              if isinstance(r[3], (int, float))}
    wb.close()
    assert set(mine) == set(client) and len(mine) == 362
    # exact (bit-for-bit) against its two sources ...
    tb_m = {r[3]: r for r in _sheet_matrix(tb, "RAW TB", 13)[5:] if isinstance(r[3], (int, float))}
    wf0_m = {r[3]: r for r in _sheet_matrix(wf0, "WF0 Working")[1:] if isinstance(r[3], (int, float))}
    assert all(mine[gl][:13] == tb_m[gl][:13] for gl in mine)
    assert all(mine[gl][13:29] == wf0_m[gl][13:29] for gl in mine)
    # ... and equal to the client's own RAW TBL to the cent
    num = lambda v: v if isinstance(v, (int, float)) else 0.0  # noqa: E731
    mism = [(gl, c) for gl in mine for c in list(range(6, 10)) + list(range(13, 28))
            if abs(num(mine[gl][c]) - num(client[gl][c])) > 0.01]
    assert mism == []


# ---------------------------------------------------------------------------------------------
# pipeline: validation
# ---------------------------------------------------------------------------------------------
@pytest.fixture
def env(run_dir, monkeypatch):
    base = run_dir / ("ui_" + uuid.uuid4().hex[:10])
    (base / "results").mkdir(parents=True)
    (base / "input").mkdir()
    monkeypatch.setitem(pipeline.CFG, "results_dir", str(base / "results"))
    monkeypatch.setitem(pipeline.CFG, "input_dir", str(base / "input"))
    monkeypatch.setitem(pipeline.CFG, "poll_seconds", 0.05)
    monkeypatch.setattr(pipeline, "frozen_usd_rate", lambda period: None)      # validation never touches SQL
    monkeypatch.setattr(pipeline, "current_usd_rate", lambda: None)
    monkeypatch.setattr(pipeline, "sap_header_aliases", lambda: SAP_ALIASES)
    # offline: the run asks SQL to carry this month's Manual Entries forward; its own tests cover the real procedure
    monkeypatch.setattr(pipeline, "ensure_manual_set", lambda job: {"set_id": 999, "origin": "CARRIED_FORWARD", "carried_from": "2026-06"})
    # offline: validation tells Finance which Manual Entries the run will use (a SQL lookup); no upload on file, 2026-06 is the previous month
    monkeypatch.setattr(pipeline, "manual_period_state", lambda period: None)
    monkeypatch.setattr(pipeline, "manual_previous_period", lambda period: "2026-06")
    monkeypatch.setattr(pipeline, "period_block", lambda period: None)          # the one-run-per-period rule has its own tests (test_mis_run_supersede.py)
    pipeline._ACTIVE["job_id"] = None
    yield base
    pipeline._ACTIVE["job_id"] = None


def _direct(raw=None, budget=None, period=(2026, 7), fx="90"):
    job = pipeline.new_job("direct", *period, fx)
    return pipeline.validate_direct(job, raw if raw is not None else ("July RAW TB.xlsx", _raw_tb_bytes()),
                                    budget if budget is not None else ("Budget.xlsx", _budget_bytes()))


def test_direct_valid_upload_is_ready_and_never_alters_the_raw_tb(env):
    raw = _raw_tb_bytes()
    job = _direct(raw=("July RAW TB.xlsx", raw))
    assert job["state"] == "ready", job["validation"]["errors"]
    assert job["stages"]["phase0"]["state"] == "skipped"
    stored = next(i for i in job["inputs"] if i["role"] == "raw_tb")
    assert stored["sha256"] == _sha(raw) and _sha(open(stored["stored_path"], "rb").read()) == _sha(raw)
    prepared = open(job["prepared_input"]["path"], "rb").read()
    assert job["prepared_input"]["sheet"] == "RAW TBL" and job["prepared_input"]["require_budget"] == "1"
    assert openpyxl.load_workbook(io.BytesIO(prepared), read_only=True).sheetnames == ["RAW TBL", pipeline.BUDGET_SHEET]
    assert all(c["ok"] for c in job["validation"]["checks"]) and len(job["validation"]["checks"]) == 15


def test_direct_accepts_raw_tb_with_its_own_budget_sheet(env):
    job = _direct(raw=("POC.xlsx", _raw_tb_bytes(sheet="RAW TB", budget=True)), budget=("", None))
    assert job["state"] == "ready", job["validation"]["errors"]


@pytest.mark.parametrize("raw, budget, needle", [
    (("x.xlsx", None), ("b.xlsx", b"x"), "RAW TB: no file was uploaded"),
    (("raw.xls", b"PK\x03\x04junk"), ("b.xlsx", b"x"), "not an Excel .xlsx file"),
    (("raw.xlsx", b"not a zip at all"), ("b.xlsx", b"x"), "not a valid Excel workbook"),
    (("raw.xlsx", "SAME"), ("b.xlsx", "SAME"), "are the same file"),
    (("raw.xlsx", "RAW"), ("", None), "no Budget file was uploaded"),
    (("raw.xlsx", "RAW+BUD"), ("b.xlsx", "BUD"), "Upload only one Budget"),
])
def test_direct_rejects_bad_uploads(env, raw, budget, needle):
    fills = {"SAME": _raw_tb_bytes(), "RAW": _raw_tb_bytes(), "RAW+BUD": _raw_tb_bytes(budget=True), "BUD": _budget_bytes()}
    raw = (raw[0], fills.get(raw[1], raw[1]))
    budget = (budget[0], fills.get(budget[1], budget[1]))
    job = _direct(raw=raw, budget=budget)
    assert job["state"] == "invalid"
    assert any(needle in e for e in job["validation"]["errors"]), job["validation"]["errors"]
    assert pipeline.can_start(job, True) is not None


def test_direct_structural_failure_is_reported_in_plain_language(env):
    wb = openpyxl.load_workbook(io.BytesIO(_raw_tb_bytes()))
    wb.active.cell(row=5, column=14, value="9999")
    job = _direct(raw=("bad.xlsx", _save(wb)))
    assert job["state"] == "invalid"
    assert any("plant columns" in e for e in job["validation"]["errors"])


def test_period_mismatch_is_a_warning_that_must_be_acknowledged(env):
    job = _direct(period=(2026, 8))                     # file title says 31.07.2026
    assert job["state"] == "ready" and any("dated 2026-07" in w for w in job["validation"]["warnings"])
    assert "confirm" in pipeline.can_start(job, acknowledged=False)
    assert pipeline.can_start(job, acknowledged=True) is None


def _sap_file(header, rows=None, title_rows=0):
    wb = openpyxl.Workbook()
    ws = wb.active
    if title_rows:
        ws.cell(row=1, column=1, value="SAP line item report")
    for c, v in enumerate(header, 1):
        ws.cell(row=1 + title_rows, column=c, value=v)
    for r, row in enumerate(rows if rows is not None else [["x"]], 2 + title_rows):
        for c, v in enumerate(row, 1):
            ws.cell(row=r, column=c, value=v)
    return _save(wb)


# ref.sap_header_alias as it stands in MedreichMIS_Dev (read 2026-11-14); the UI reads it live from SQL
def _a(required, *aliases):
    return {"required": required, "aliases": set(aliases)}


_CC = ("co code", "cocd", "comp.code", "company code", "compcode")
SAP_ALIASES = {
    "FBL3N": {"gl": _a(True, "g/l acct"), "profit_centre": _a(True, "profit ctr"),
              "amount_local": _a(True, "amount in local crcy"), "posting_date": _a(True, "pstng date"),
              "company_code": _a(False, *_CC)},
    "KE5Z": {"gl": _a(True, "account"), "profit_centre": _a(True, "profit ctr"), "amount_pclc": _a(True, "in pclc"),
             "company_code": _a(False, *_CC), "posting_period": _a(False, "fiscal period", "per.", "period", "posting period")},
    "RAW_TB": {"gl": _a(True, "g/l acct"), "bal_carryforward": _a(True, "balance carryforward"),
               "debit": _a(True, "debit rept. period", "debit rept.period"), "credit": _a(True, "credit report per", "credit report per."),
               "accumulated_balance": _a(True, "accumulated balance"), "nature": _a(False, "nature"),
               "company_code": _a(False, *_CC), "short_text": _a(False, "short text")},
}
FBL3N_HDR = ["Company Code", "Pstng Date", "G/L Acct", "Amount in local crcy", "Profit Ctr"]
FBL3N_ROWS = [[1000, "01.07.2026", 3101100 + 10 * k, 100.25 * (k + 1), "1410"] for k in range(5)]
FBL3N = _sap_file(FBL3N_HDR, FBL3N_ROWS)
KE5Z = _sap_file(["Profit Ctr", "Account", "In PClC"], [["1410", 3101100 + 10 * k, 50.5 * (k + 1)] for k in range(5)])


def _fullsap(fbl3n=None, ke5z=None, tb=None, budget=None, period=(2026, 7)):
    job = pipeline.new_job("fullsap", *period, "90")
    return pipeline.validate_fullsap(job, fbl3n or ("fbl3n.xlsx", FBL3N), ke5z or ("ke5z.xlsx", KE5Z),
                                     tb or ("tb.xlsx", _sap_tb_bytes()), budget or ("budget.xlsx", _budget_bytes()))


def test_fullsap_valid_set_is_ready(env):
    job = _fullsap()
    assert job["state"] == "ready", job["validation"]["errors"]
    assert {c["name"] for c in job["validation"]["checks"]} == pipeline.BUDGET_CHECKS


def test_fullsap_rejects_a_file_in_the_wrong_slot(env):
    job = _fullsap(fbl3n=("fbl3n.xlsx", _sap_file(["Account", "Profit Ctr", "Qty"])))   # a KE5Z-shaped file
    assert job["state"] == "invalid"
    assert any("does not look like an FBL3N export" in e for e in job["validation"]["errors"])


def test_fullsap_never_overwrites_a_different_period_input(env):
    (env / "input" / "MIS_KE5Z_2026-07.xlsx").write_bytes(_sap_file(["Profit Ctr", "Account", "In PClC"], [["1120", 4101100, 1.0]]))
    job = _fullsap()
    assert job["state"] == "invalid"
    assert any("DIFFERENT KE5Z file was already submitted" in e for e in job["validation"]["errors"])


def test_fullsap_identical_resubmission_is_accepted(env):
    (env / "input" / "MIS_FBL3N_2026-07.xlsx").write_bytes(FBL3N)
    job = _fullsap()
    assert job["state"] == "ready" and any("identical file" in i for i in job["validation"]["info"])


# ---------------------------------------------------------------------------------------------
# pipeline: execution (all external services faked)
# ---------------------------------------------------------------------------------------------
FINAL_NAME = "MIS_FINAL_REPORT_0123456789ab.xlsx"
FINAL = b"PK\x03\x04final-workbook-bytes"
WF0_NAME = "MIS_WF0_RAWTB_2026-07_MED-MIS-20261114-120000-abcdef_RELEASED.xlsx"


class Fakes:
    def __init__(self, env, status="REVIEW", e2e_rc=0, wf0_proceed=True):
        self.env, self.status, self.e2e_rc, self.wf0_proceed = env, status, e2e_rc, wf0_proceed
        self.cmds, self.wf0 = [], _wf0_bytes()

    def run_process(self, cmd, on_line=None):
        self.cmds.append(cmd)
        if cmd[3] == pipeline.CFG["wf0_driver"]:
            out, tag = cmd[cmd.index("--out") + 1], cmd[cmd.index("--tag") + 1]
            body = {"workflow": "WF-0.2", "action": "PROCESSED", "run_id": "MED-MIS-20261114-120000-abcdef",
                    "status": "PASS" if self.wf0_proceed else "FAIL", "proceed": self.wf0_proceed,
                    "output_file_name": WF0_NAME if self.wf0_proceed else None, "output_sha256": _sha(self.wf0),
                    "message": "RAW TB NOT released" if not self.wf0_proceed else ""}
            json.dump({"responses": [{"http": 200, "body": body}]}, open(os.path.join(out, f"live_{tag}.json"), "w"))
            return 0, "wf0 ok"
        tag, period, input_name, e2e_dir, sheet, rb = cmd[4:10]
        self.e2e = {"input_name": input_name, "sheet": sheet, "require_budget": rb}
        if on_line:
            on_line("WF-4 run_id=MED-MIS-20261114-120100-444444 output=x sha256=y")
        if self.e2e_rc:
            return self.e2e_rc, "AssertionError: chain did not complete cleanly"
        os.makedirs(e2e_dir, exist_ok=True)
        json.dump({"wf4_run_id": "MED-MIS-20261114-120100-444444", "wf6_run_id": "MED-MIS-20261114-120200-666666",
                   "final_output_file": FINAL_NAME}, open(os.path.join(e2e_dir, f"e2e_{tag.lower()}_summary.json"), "w"))
        return 0, "e2e ok"

    def fas_get(self, zone, name, metadata=False):
        if zone == "input" and metadata:
            p = os.path.join(pipeline.CFG["input_dir"], name)
            return (200, json.dumps({"sha256": _sha(open(p, "rb").read())}).encode()) if os.path.exists(p) else (404, b"")
        if zone == "output" and name == WF0_NAME:
            return 200, self.wf0
        if zone == "output" and name == FINAL_NAME:
            return 200, FINAL
        return 404, b""

    def sql_rows(self, sql, params=()):
        if "FROM calc.wf6_result WHERE run_id" in sql:
            return [{"run_id": params[0], "reporting_period": "2026-07", "status": self.status,
                     "chain_completed": self.status != "FAIL", "chain_halted_at": "WF-3" if self.status == "FAIL" else None,
                     "failure_count": 1 if self.status == "FAIL" else 0, "failure_reason": "WF-3 FAIL" if self.status == "FAIL" else None,
                     "review_count": 33, "output_file": FINAL_NAME, "output_sha256": _sha(FINAL), "output_published": True,
                     "business_validated": False}]
        if "FROM calc.wf6_child_run WHERE run_id" in sql and "child_run_id" in sql:
            return [{"workflow_code": f"WF-{n}", "child_run_id": f"MED-MIS-20261114-12020{n}-00000{n}",
                     "raw_status": "PASS", "verdict": "PASS", "business_validated": True} for n in range(1, 6)]
        return []

    def install(self, monkeypatch):
        monkeypatch.setattr(pipeline, "run_process", self.run_process)
        monkeypatch.setattr(pipeline, "fas_get", self.fas_get)
        monkeypatch.setattr(pipeline, "sql_rows", self.sql_rows)
        monkeypatch.setattr(pipeline, "services_check", lambda: [])
        monkeypatch.setattr(pipeline, "set_usd_rate", lambda r: None)
        return self


def _wait(job_id, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = pipeline.load_job(job_id)
        if j["state"] in pipeline.TERMINAL and pipeline.active_job_id() is None:
            return j
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_direct_mode_runs_wf1_to_wf6_only_and_review_is_not_failure(env, monkeypatch):
    f = Fakes(env).install(monkeypatch)
    job = _direct()
    assert pipeline.start(job["job_id"], acknowledged=True) is None
    j = _wait(job["job_id"])
    assert [c[3] for c in f.cmds] == [pipeline.CFG["e2e_script"]]          # WF-0 never invoked
    assert f.e2e["input_name"].startswith("MIS_RAWTB_DIRECT_2026-07_") and f.e2e["require_budget"] == "1"
    placed = open(os.path.join(pipeline.CFG["input_dir"], f.e2e["input_name"]), "rb").read()
    assert _sha(placed) == job["prepared_input"]["sha256"]                 # WF-1 got exactly the validated bytes
    assert j["state"] == "review" and j["result"]["failure_count"] == 0
    assert j["stages"]["phase0"]["state"] == "skipped" and j["stages"]["publication"]["state"] == "done"
    assert j["lineage"]["master_run_id"] == "MED-MIS-20261114-120200-666666" and len(j["lineage"]["children"]) == 5
    assert open(j["result"]["final_path"], "rb").read() == FINAL


def test_fullsap_mode_runs_wf0_then_hands_its_exact_output_to_wf1(env, monkeypatch):
    f = Fakes(env, status="PASS").install(monkeypatch)
    job = _fullsap()
    assert pipeline.start(job["job_id"], acknowledged=True) is None
    j = _wait(job["job_id"])
    assert [c[3] for c in f.cmds] == [pipeline.CFG["wf0_driver"], pipeline.CFG["e2e_script"]]
    for kind in ("FBL3N", "KE5Z", "RAWTB"):
        assert os.path.exists(os.path.join(pipeline.CFG["input_dir"], f"MIS_{kind}_2026-07.xlsx"))
    assert f.e2e["input_name"].startswith("MIS_RAWTB_FULLSAP_2026-07_") and f.e2e["sheet"] == asm.OUTPUT_SHEET
    assert j["state"] == "completed", j.get("error")
    assert j["lineage"]["wf0_run_id"] == j["lineage"]["assembly"]["wf0_run_id"]
    assert j["lineage"]["assembly"]["wf0_output_sha256"] == _sha(f.wf0)
    assert all(c["ok"] for c in j["lineage"]["assembled_wf1_checks"])


def test_fullsap_stops_before_wf1_when_wf02_does_not_release(env, monkeypatch):
    f = Fakes(env, wf0_proceed=False).install(monkeypatch)
    job = _fullsap()
    pipeline.start(job["job_id"], acknowledged=True)
    j = _wait(job["job_id"])
    assert j["state"] == "failed" and j["error"]["phase"] == "phase0"
    assert [c[3] for c in f.cmds] == [pipeline.CFG["wf0_driver"]]          # MIS engine never started
    assert j["result"] is None


class RateStore:
    """ref.parameter + ref.wf4_usd_rate_history, in memory"""
    def __init__(self, monkeypatch, param, frozen):
        self.param, self.frozen, self.writes = param, frozen, []
        monkeypatch.setattr(pipeline, "current_usd_rate", lambda: self.param)
        monkeypatch.setattr(pipeline, "frozen_usd_rate", lambda p: (self.frozen, "2026-11-05") if self.frozen else None)
        monkeypatch.setattr(pipeline, "set_usd_rate", self.set)

    def set(self, r):
        self.writes.append(r)
        self.param = r


def test_rerun_of_a_locked_month_uses_its_locked_rate_and_restores_the_parameter(env, monkeypatch):
    Fakes(env).install(monkeypatch)
    rates = RateStore(monkeypatch, param="93", frozen="87.000000")
    job = _direct(fx="")
    assert job["state"] == "ready" and any("locked since" in i for i in job["validation"]["info"])
    assert pipeline.start(job["job_id"], acknowledged=True) is None
    j = _wait(job["job_id"])
    assert j["state"] == "review"
    assert rates.writes == ["87.000000", "93"] and rates.param == "93"      # used for the run, then restored


def test_a_different_rate_for_a_locked_month_is_refused_before_anything_runs(env, monkeypatch):
    RateStore(monkeypatch, param="93", frozen="87.000000")
    job = pipeline.new_job("direct", 2026, 7, "90")
    job = pipeline.validate_direct(job, ("July RAW TB.xlsx", _raw_tb_bytes()), ("Budget.xlsx", _budget_bytes()))
    assert job["state"] == "invalid" and any("already locked at 87" in e for e in job["validation"]["errors"])


def test_an_unlocked_month_without_an_entered_rate_is_refused(env, monkeypatch):
    """client decision 2026-11-23: the USD rate is mandatory; a rate left on file is never used"""
    RateStore(monkeypatch, param="93", frozen=None)
    job = _direct(fx="")
    assert job["state"] == "invalid" and any("Enter the USD rate" in e for e in job["validation"]["errors"])


def _argparse_exit_code(script, argv, monkeypatch, capsys):
    """Runs the REAL driver's __main__ in-process (no subprocess, per the suite's isolation rule) with
    `argv`; argparse exits before any command (or network call) runs when '--help' is given."""
    import runpy
    monkeypatch.setattr(sys, "argv", [script] + argv)
    with pytest.raises(SystemExit) as e:
        runpy.run_path(script, run_name="__main__")
    return e.value.code, capsys.readouterr()


def test_driver_command_lines_are_accepted_by_the_real_drivers(run_dir, monkeypatch, capsys):
    """The fakes above never parse a command line; this runs the REAL driver's own argument parsing on
    exactly the command pipeline.py builds (found live 2026-11-14: '--gen v2 run' was rejected)."""
    cmd = pipeline.wf0_command(str(run_dir / "req.json"), str(run_dir), "argcheck")
    assert cmd[3] == pipeline.CFG["wf0_driver"]
    code, out = _argparse_exit_code(cmd[3], cmd[4:] + ["--help"], monkeypatch, capsys)
    assert code == 0 and "--requests" in out.out, out.err[-800:]
    code, _ = _argparse_exit_code(cmd[3], ["--gen", "v2", "run", "--requests", "r", "--out", "o", "--tag", "t"],
                                  monkeypatch, capsys)
    assert code == 2                                                       # the order that failed live is rejected
    src = open(pipeline.CFG["e2e_script"], encoding="utf-8").read()       # positional contract of the e2e driver
    assert "raw_tb_sheet = sys.argv[5] if len(sys.argv) > 5" in src and "require_budget = sys.argv[6]" in src
    assert pipeline.e2e_command("T", "2026-07", "f.xlsx", "d", "RAW TB", "1")[4:] == ["T", "2026-07", "f.xlsx", "d", "RAW TB", "1"]


def test_downstream_failure_offers_no_workbook(env, monkeypatch):
    Fakes(env, e2e_rc=1).install(monkeypatch)
    job = _direct()
    pipeline.start(job["job_id"], acknowledged=True)
    j = _wait(job["job_id"])
    assert j["state"] == "failed" and j["error"]["phase"] == "calculation"
    assert not (j.get("result") or {}).get("final_path")


def test_only_one_run_at_a_time_and_no_automatic_rerun(env, monkeypatch):
    Fakes(env).install(monkeypatch)
    raw, bud = ("July RAW TB.xlsx", _raw_tb_bytes()), ("Budget.xlsx", _budget_bytes())
    job1, job2 = _direct(raw=raw, budget=bud), _direct(raw=raw, budget=bud)   # byte-identical submission
    pipeline._ACTIVE["job_id"] = "f" * 32
    assert "Another MIS run is in progress" in pipeline.start(job1["job_id"], acknowledged=True)
    pipeline._ACTIVE["job_id"] = None
    assert pipeline.start(job1["job_id"], acknowledged=True) is None
    _wait(job1["job_id"])
    assert "already completed" in pipeline.start(job2["job_id"], acknowledged=True)   # identical submission
    assert pipeline.start(job1["job_id"], acknowledged=True) is not None              # never restarted


def test_services_down_blocks_the_start(env, monkeypatch):
    Fakes(env).install(monkeypatch)
    monkeypatch.setattr(pipeline, "services_check", lambda: ["n8n is not reachable."])
    job = _direct()
    assert "n8n is not reachable" in pipeline.start(job["job_id"], acknowledged=True)
    assert pipeline.load_job(job["job_id"])["state"] == "ready"


def test_restart_marks_running_job_interrupted_and_does_not_rerun(env):
    job = _direct()
    job["state"] = "running"
    job["stages"]["calculation"]["state"] = "running"
    pipeline.save_job(job)
    assert pipeline.recover_interrupted() == 1
    j = pipeline.load_job(job["job_id"])
    assert j["state"] == "interrupted" and j["error"]["phase"] == "calculation"


# ---------------------------------------------------------------------------------------------
# Flask pages
# ---------------------------------------------------------------------------------------------
@pytest.fixture
def client(env):
    import app as ui_app
    ui_app.app.config["TESTING"] = True
    return ui_app.app.test_client()


def test_home_shows_both_modes(client):
    html = client.get("/").get_data(as_text=True)
    assert "Full MIS Processing" in html and "Direct RAW TB Processing" in html
    assert 'name="raw_tb_file"' in html and 'name="fbl3n_file"' not in html
    html = client.get("/?tab=fullsap").get_data(as_text=True)
    for f in ("fbl3n_file", "ke5z_file", "sap_tb_file", "budget_file"):
        assert f'name="{f}"' in html


def test_validate_then_review_shows_errors_and_no_run_button(client):
    # the USD rate is supplied so the BUDGET error is the one under test: since 2026-11-26 a missing or locked
    # USD rate is answered by pipeline.preflight() BEFORE the files are read, and would be the only error here
    # (tests/test_mis_preflight_order.py covers that path).
    r = client.post("/validate/direct", data={"year": "2026", "month": "7", "fx_rate": "90",
                                              "raw_tb_file": (io.BytesIO(_raw_tb_bytes()), "July RAW TB.xlsx")},
                    content_type="multipart/form-data")
    assert r.status_code == 302
    html = client.get(r.headers["Location"]).get_data(as_text=True)
    assert "cannot be processed yet" in html and "no Budget file was uploaded" in html and "Run MIS" not in html


def test_validate_requires_a_period(client):
    r = client.post("/validate/direct", data={"year": "2026"}, content_type="multipart/form-data")
    assert r.status_code == 400 and "reporting month" in r.get_data(as_text=True)


def test_status_page_never_shows_review_as_failed(env, client, monkeypatch):
    Fakes(env).install(monkeypatch)
    job = _direct()
    pipeline.start(job["job_id"], acknowledged=True)
    _wait(job["job_id"])
    html = client.get(f"/status/{job['job_id']}").get_data(as_text=True)
    assert "Completed &ndash; with 33 review item(s)" in html and "Failed at" not in html
    assert "not a financial approval" in html and "Download final MIS workbook" in html
    r = client.get(f"/download/{job['job_id']}")
    assert r.status_code == 200 and r.data == FINAL


def test_failed_run_has_no_download(env, client, monkeypatch):
    Fakes(env, e2e_rc=1).install(monkeypatch)
    job = _direct()
    pipeline.start(job["job_id"], acknowledged=True)
    _wait(job["job_id"])
    html = client.get(f"/status/{job['job_id']}").get_data(as_text=True)
    assert "Failed at: MIS calculation" in html and "Download final MIS workbook" not in html
    assert client.get(f"/download/{job['job_id']}").status_code == 404
