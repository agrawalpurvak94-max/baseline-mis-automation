"""The period-scoped checks must run BEFORE the uploaded files are parsed (2026-11-26).

The run this pins down: Full MIS submission c106382e, 2026-11-25, period 2026-09. It uploaded a 13.4 MB /
220,495-row FBL3N, a KE5Z and an SAP trial balance, spent 12 minutes 49 seconds checking them, and was then
refused with one line -- "The USD rate for 2026-09 is already locked at 89 (since 2026-11-21) and cannot be
changed" -- which depended on nothing in any of those files.

Each test below asserts BOTH halves of the fix: the submission is refused for the right reason, AND the file
readers were never called. That second assertion is the one that matters: a test that only checked the message
would still pass if the thirteen minutes came back.

OFFLINE: no SQL Server, no n8n, no Docker, no network, nothing outside the conftest run directory.
"""
import io
import os
import sys

import openpyxl
import pytest

from conftest import REPO

sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "tools" / "mis_tester_ui"))
sys.path.insert(0, str(REPO / "services" / "mis_workbook_builder"))

import input_layout  # noqa: E402
import mis_wf0_raw_tb  # noqa: E402
import pipeline  # noqa: E402

SAP_ALIASES = {
    "FBL3N": {"gl": {"required": True, "aliases": {"g/l acct"}},
              "amount_local": {"required": True, "aliases": {"amount in local crcy"}},
              "profit_centre": {"required": True, "aliases": {"profit ctr"}},
              "posting_date": {"required": True, "aliases": {"pstng date"}}},
    "KE5Z": {"gl": {"required": True, "aliases": {"account"}},
             "amount_pclc": {"required": True, "aliases": {"val.in pc.loc.cur."}},
             "profit_centre": {"required": True, "aliases": {"profit ctr"}}},
    "RAW_TB": {"gl": {"required": True, "aliases": {"g/l acct"}},
               "bal_carryforward": {"required": True, "aliases": {"balance carryforward"}},
               "debit": {"required": True, "aliases": {"debit rept.period"}},
               "credit": {"required": True, "aliases": {"credit report per."}},
               "accumulated_balance": {"required": True, "aliases": {"accumulated balance"}}},
}


def _book(rows, sheet="Sheet1"):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _fbl3n():
    rows = [["Pstng Date", "G/L acct", "Amount in local crcy", "Profit Ctr"]]
    rows += [["01.09.2026", 5100000 + i, 10.5 * i, 1410] for i in range(1, 30)]
    return _book(rows, "FBL3N")


def _ke5z():
    rows = [["Account", "Val.in PC.loc.cur.", "Profit Ctr"]]
    rows += [[5100000 + i, 3.5 * i, 1410] for i in range(1, 20)]
    return _book(rows, "KE5Z")


def _sap_tb():
    hdr = ["", "Nature", "CoCd", "G/L acct", "Short Text", "Crcy", "Balance Carryforward", "Debit rept.period",
           "Credit report per.", "Accumulated balance", "Total", "Total from TB Current month", "Differnce"]
    rows = [["TRIAL BALANCE - 30.09.2026"], [], [], [], hdr]
    for i in range(60):
        gl = 1100000 + i * 10 if i < 30 else 3101100 + i * 10
        rows.append([None, "BS" if gl < 2999999 else "PL", 1000, gl, f"Account {gl}", "INR",
                     100.0 + i, 5.0, 2.0, 103.0 + i, 103.0 + i, 103.0 + i, 0])
    return _book(rows, "RAW TB")


def _budget():
    """The same shape test_mis_ui_dual_mode._add_budget_sheet uses, so WF-1's own Budget checks pass."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = pipeline.BUDGET_SHEET
    ws.cell(row=1, column=2, value="Budget FY 2026-27")
    for c, v in enumerate(["Particulars", "Apr-26", "May-26", "Jun-26", "Q1", "Jul-26", "FY 26-27"], 2):
        ws.cell(row=2, column=c, value=v)
    for r in range(3, 63):
        ws.cell(row=r, column=2, value=f"Budget line {r}")
        for c in range(3, 9):
            ws.cell(row=r, column=c, value=float(r * c))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class Spy:
    """Counts every call that would read or copy an uploaded workbook."""

    def __init__(self, monkeypatch):
        self.calls = []
        for mod, name in ((input_layout, "read_matrix"), (input_layout, "analyse_sap"),
                          (input_layout, "analyse_raw_tb"), (input_layout, "sap_copy"),
                          (input_layout, "canonical_raw_tb"), (mis_wf0_raw_tb, "intake")):
            self._wrap(monkeypatch, mod, name)
        self._wrap(monkeypatch, pipeline, "_wf1_check")

    def _wrap(self, monkeypatch, mod, name):
        orig, calls = getattr(mod, name), self.calls

        def spy(*a, _o=orig, _n=f"{mod.__name__}.{name}", **k):
            calls.append(_n)
            return _o(*a, **k)

        monkeypatch.setattr(mod, name, spy)


@pytest.fixture
def env(run_dir, monkeypatch):
    base = run_dir / "preflight"
    (base / "results").mkdir(parents=True, exist_ok=True)
    (base / "input").mkdir(parents=True, exist_ok=True)
    monkeypatch.setitem(pipeline.CFG, "results_dir", str(base / "results"))
    monkeypatch.setitem(pipeline.CFG, "input_dir", str(base / "input"))
    monkeypatch.setattr(pipeline, "sap_header_aliases", lambda: SAP_ALIASES)
    monkeypatch.setattr(pipeline, "frozen_usd_rate", lambda period: None)
    monkeypatch.setattr(pipeline, "current_usd_rate", lambda: None)
    monkeypatch.setattr(pipeline, "period_block", lambda period: None)
    monkeypatch.setattr(pipeline, "manual_period_state", lambda period: None)
    monkeypatch.setattr(pipeline, "manual_previous_period", lambda period: None)
    return base


def _submit_fullsap(fx="93.1"):
    job = pipeline.new_job("fullsap", 2026, 9, fx)
    return pipeline.validate_fullsap(job, ("fbl3n.xlsx", _fbl3n()), ("ke5z.xlsx", _ke5z()),
                                     ("tb.xlsx", _sap_tb()), ("budget.xlsx", _budget()))


# ---------------------------------------------------------------------------------------------------------------
# the reported defect
# ---------------------------------------------------------------------------------------------------------------
def test_locked_usd_rate_is_reported_without_reading_any_sap_file(env, monkeypatch):
    monkeypatch.setattr(pipeline, "frozen_usd_rate", lambda period: ("89.000000", "2026-11-21"))
    spy = Spy(monkeypatch)
    job = _submit_fullsap(fx="93.1")
    assert job["state"] == "invalid"
    assert any("already locked at 89" in e for e in job["validation"]["errors"])
    assert spy.calls == [], f"the uploaded files were parsed anyway: {spy.calls}"


def test_a_missing_usd_rate_is_reported_without_reading_any_sap_file(env, monkeypatch):
    """The rate is mandatory for a month with no locked rate (client decision 2026-11-23)."""
    spy = Spy(monkeypatch)
    job = _submit_fullsap(fx="")
    assert job["state"] == "invalid"
    assert any("Enter the USD rate" in e for e in job["validation"]["errors"])
    assert spy.calls == []


def test_a_blocked_reporting_period_is_reported_without_reading_any_sap_file(env, monkeypatch):
    monkeypatch.setattr(pipeline, "period_block", lambda period: "2026-09 already has a current report.")
    spy = Spy(monkeypatch)
    job = _submit_fullsap()
    assert job["state"] == "invalid"
    assert "2026-09 already has a current report." in job["validation"]["errors"]
    assert spy.calls == []


def test_the_refusal_says_the_files_were_not_checked(env, monkeypatch):
    monkeypatch.setattr(pipeline, "frozen_usd_rate", lambda period: ("89.000000", "2026-11-21"))
    job = _submit_fullsap(fx="93.1")
    assert "were not checked" in job["error"]["message"]
    assert job["stages"]["validation"]["detail"].endswith("before the files are checked.")
    assert job["validation"]["checks"] == []


def test_direct_mode_is_gated_the_same_way(env, monkeypatch):
    monkeypatch.setattr(pipeline, "frozen_usd_rate", lambda period: ("89.000000", "2026-11-21"))
    spy = Spy(monkeypatch)
    job = pipeline.new_job("direct", 2026, 9, "93.1")
    job = pipeline.validate_direct(job, ("raw.xlsx", _sap_tb()), ("budget.xlsx", _budget()))
    assert job["state"] == "invalid"
    assert any("already locked at 89" in e for e in job["validation"]["errors"])
    assert spy.calls == []


# ---------------------------------------------------------------------------------------------------------------
# the happy path must be unchanged
# ---------------------------------------------------------------------------------------------------------------
def test_a_good_submission_still_runs_every_file_check(env, monkeypatch):
    spy = Spy(monkeypatch)
    job = _submit_fullsap(fx="93.1")
    assert job["validation"]["errors"] == [], job["validation"]["errors"]
    assert job["state"] == "ready"
    assert "input_layout.analyse_sap" in spy.calls
    assert "pipeline._wf1_check" in spy.calls                  # the Budget checks still run
    assert job["usd_rate_plan"]["use"] == "93.1"


def test_the_usd_rate_plan_is_decided_once(env, monkeypatch):
    """preflight decides it; _finish_validation must not decide it again and double the message."""
    calls = []
    real = pipeline.frozen_usd_rate
    monkeypatch.setattr(pipeline, "frozen_usd_rate", lambda p: (calls.append(p), real(p))[1])
    job = _submit_fullsap(fx="93.1")
    assert len(calls) == 1
    assert sum(1 for i in job["validation"]["info"] if "USD rate for 2026-09" in i) == 1


def test_file_level_problems_are_still_reported_when_preflight_passes(env, monkeypatch):
    job = pipeline.new_job("fullsap", 2026, 9, "93.1")
    job = pipeline.validate_fullsap(job, ("fbl3n.xlsx", _ke5z()), ("ke5z.xlsx", _ke5z()),
                                    ("tb.xlsx", _sap_tb()), ("budget.xlsx", _budget()))
    assert job["state"] == "invalid"
    assert any("FBL3N" in e for e in job["validation"]["errors"])
    assert "were not checked" not in job["error"]["message"]


# ---------------------------------------------------------------------------------------------------------------
# the SAP pre-check no longer builds a staging payload it throws away
# ---------------------------------------------------------------------------------------------------------------
def test_validation_does_not_call_the_wf0_intake_at_all(env, monkeypatch):
    """84.3 s of the 2026-09 submission was mis_wf0_raw_tb.intake re-reading the FBL3N with openpyxl and
    serialising 36.0 MB of JSON batches that the UI discarded. WF-0.1 still calls it; validation must not."""
    spy = Spy(monkeypatch)
    job = _submit_fullsap(fx="93.1")
    assert job["state"] == "ready"
    assert "mis_wf0_raw_tb.intake" not in spy.calls


def test_the_pre_check_still_refuses_a_file_of_the_wrong_kind(env, monkeypatch):
    """What the discarded intake call was actually there for -- its WRONG_FILE_KIND refusal -- must survive."""
    job = pipeline.new_job("fullsap", 2026, 9, "93.1")
    job = pipeline.validate_fullsap(job, ("fbl3n.xlsx", _fbl3n()), ("ke5z.xlsx", _fbl3n()),
                                    ("tb.xlsx", _sap_tb()), ("budget.xlsx", _budget()))
    assert job["state"] == "invalid"
    assert any("does not look like a KE5Z export" in e or "KE5Z" in e for e in job["validation"]["errors"])


def test_the_pre_check_still_reports_the_row_count_and_worksheet(env, monkeypatch):
    job = _submit_fullsap(fx="93.1")
    assert any("30 rows on worksheet 'FBL3N'" in i for i in job["validation"]["info"]), job["validation"]["info"]


def test_a_refused_submission_still_lists_the_files_it_received(env, monkeypatch):
    """The files WERE received and hashed, so the submission's own record has to show them -- 'the files were not
    checked' must not read as 'nothing was uploaded'."""
    monkeypatch.setattr(pipeline, "frozen_usd_rate", lambda period: ("89.000000", "2026-11-21"))
    job = _submit_fullsap(fx="93.1")
    assert sorted(i["role"] for i in job["inputs"]) == ["budget", "fbl3n", "ke5z", "raw-tb"]
    assert all(len(i["sha256"]) == 64 and i["bytes"] > 0 for i in job["inputs"])
    assert job["stages"]["received"]["detail"].startswith("4 file(s) received")


def test_direct_refusal_also_lists_its_files(env, monkeypatch):
    monkeypatch.setattr(pipeline, "frozen_usd_rate", lambda period: ("89.000000", "2026-11-21"))
    job = pipeline.new_job("direct", 2026, 9, "93.1")
    job = pipeline.validate_direct(job, ("raw.xlsx", _sap_tb()), ("budget.xlsx", _budget()))
    assert sorted(i["role"] for i in job["inputs"]) == ["budget", "raw_tb"]
