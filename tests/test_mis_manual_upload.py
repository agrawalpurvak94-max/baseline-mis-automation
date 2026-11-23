"""Offline tests for the Manual Entries upload tab (2026-11-20): the template, the CURRENT-MONTH-ONLY reader rules, the check -> save path into
SQL, Sales Register month-by-month history, locking, and the Finance UI routes.

NO database, n8n or network: every SQL call of pipeline.py is replaced by `FakeSql`, an in-memory model. IMPORTANT HONESTY NOTE: FakeSql's
`usp_manual_input_load` is a MIMIC of the stored procedure (so the Python <-> SQL contract and the app's flows can be tested offline). The
procedure itself - current-month refusal, history inheritance, immutability - is proven against the real database in
tests/live_services/mis_manual_upload_sql_live.py, which is NOT run by this suite.
"""
from __future__ import annotations

import io
import json
import os
import re
import sys
import uuid

import openpyxl
import pytest

from conftest import REPO

sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "tools" / "mis_tester_ui"))
sys.path.insert(0, str(REPO / "services" / "mis_workbook_builder"))

import manual_input_file as mif  # noqa: E402
import manual_store  # noqa: E402
import manual_template as mt  # noqa: E402
import mis_wf6a_manual_entries as me  # noqa: E402
import mis_wf6a_plant_sheets as plant  # noqa: E402
import pipeline  # noqa: E402

PL = next(p for p in plant.LABELS if p != "CO")
REQ = {"manpower_reclass_lakh": 225.0, "sales_promotion_ic_lakh": 98.61, "intercompany_sales_usd_lakh": 4948.92,
       "meiji_sales_lakh": 2208.17, "adj_ay13_lakh": 7.78, "adj_ay22_lakh": 0.0, "adj_ay27_residual_lakh": 17.27,
       "adj_ay33_lakh": 0.0, "other_income_gl_adj_lakh": 0.0}


# ----------------------------------------------------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------------------------------------------------
def _row_of(ws, key):
    for r in range(1, ws.max_row + 1):
        if ws.cell(r, 9).value == key:
            return r
    return None


def _filled(period="2026-11", values=None, extra=None, rows=None, usd=None) -> bytes:
    """the real template for `period`, with `values` typed into its yellow cells and `extra` {key: amount} appended as new rows"""
    wb = openpyxl.load_workbook(io.BytesIO(mt.build(period, rows or [], usd)))
    ws = wb["Manual Entries"]
    for k, v in (REQ if values is None else values).items():
        r = _row_of(ws, k)
        assert r, f"{k} is not in the template"
        ws.cell(r, 3).value = v
    for k, v in (extra or {}).items():
        r = _row_of(ws, k) or ws.max_row + 1
        ws.cell(r, 9).value = k
        ws.cell(r, 3).value = v
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _realloc(pl, period):
    return f"exports_realloc:{pl}:{period}"


class FakeSql:
    """In-memory stand-in for the Manual Entries SQL objects. `sets` = every stored set, in set_id order."""

    def __init__(self):
        self.sets = []
        self.calls = []

    def add(self, period, values, origin="UPLOAD", carried_from=None, source="old.xlsx", by="finance.user"):
        s = {"set_id": len(self.sets) + 1, "reporting_period": period, "origin": origin, "carried_from": carried_from,
             "source_file": source, "loaded_by": by, "loaded_utc": "2026-11-20T09:00:00", "values": dict(values)}
        self.sets.append(s)
        return s

    def latest(self, period):
        c = [s for s in self.sets if s["reporting_period"] == period]
        return max(c, key=lambda s: s["set_id"]) if c else None

    def sql_rows(self, sql, params=()):
        self.calls.append(("rows", sql.split()[0:6], params))
        if "usp_manual_input_values" in sql:
            s = self.latest(params[0])
            return [] if not s else [{"set_id": s["set_id"], "reporting_period": s["reporting_period"], "input_key": k, "amount": v,
                                      "source_file": s["source_file"], "source_sha256": "a" * 64, "loaded_by": s["loaded_by"],
                                      "loaded_utc": s["loaded_utc"], "origin": s["origin"], "carried_from": s["carried_from"]}
                                     for k, v in sorted(s["values"].items())]
        if "SELECT TOP (1) reporting_period" in sql:
            c = [s["reporting_period"] for s in self.sets if s["reporting_period"] < params[0]]
            return [{"reporting_period": max(c)}] if c else []
        if "SELECT TOP (1) set_id, origin" in sql:
            s = self.latest(params[0])
            return [{k: s[k] for k in ("set_id", "origin", "carried_from", "source_file", "loaded_by", "loaded_utc")}] if s else []
        if "FROM ctl.manual_input_set WHERE reporting_period = ? ORDER BY set_id DESC" in sql:
            return [{**{k: s[k] for k in ("set_id", "reporting_period", "source_file", "loaded_by", "loaded_utc", "origin", "carried_from")},
                     "source_sha256": "a" * 64, "value_count": len(s["values"])}
                    for s in sorted((x for x in self.sets if x["reporting_period"] == params[0]), key=lambda x: -x["set_id"])]
        raise AssertionError("unexpected SQL in an offline test: " + sql)

    def sql_call(self, sql, params=()):
        self.calls.append(("call", sql.split()[1], params))
        assert "usp_manual_input_load" in sql, sql
        period, src, sha, by, basis, payload = params
        vals = {v["key"]: v["amount"] for v in json.loads(payload)}
        bad = [k for k in vals if k.startswith("exports_realloc:") and k[-7:] != period]          # mimic of THROW 50937
        if bad:
            raise RuntimeError("mis.usp_manual_input_load: an upload carries only its own reporting month - refused: " + ", ".join(bad))
        prev = max((s for s in self.sets if s["reporting_period"] < period), key=lambda s: (s["reporting_period"], s["set_id"]), default=None)
        hist = {k: v for k, v in (prev["values"].items() if prev else []) if k.startswith("exports_realloc:") and k[-7:] < period and k not in vals}
        s = self.add(period, {**vals, **hist}, source=src, by=by)
        return [{"set_id": s["set_id"], "reporting_period": period, "value_count": len(s["values"]),
                 "uploaded_count": len(vals), "history_count": len(hist)}]


@pytest.fixture
def env(run_dir, monkeypatch):
    base = run_dir / ("mu_" + uuid.uuid4().hex[:10])
    (base / "results").mkdir(parents=True)
    monkeypatch.setitem(pipeline.CFG, "results_dir", str(base / "results"))
    fake = FakeSql()
    monkeypatch.setattr(pipeline, "sql_rows", fake.sql_rows)
    monkeypatch.setattr(pipeline, "sql_call", fake.sql_call)
    monkeypatch.setattr(pipeline, "frozen_usd_rate", lambda p: None)
    pipeline._ACTIVE["job_id"] = None
    fake.results = base / "results"
    yield fake
    pipeline._ACTIVE["job_id"] = None


def _write_job(results, period, state="review", **extra):
    jid = uuid.uuid4().hex
    job = {"job_id": jid, "mode": "direct", "mode_label": "Direct RAW TB Processing", "period": period, "state": state,
           "created_utc": "2026-11-20T08:00:00Z", "inputs": [], "validation": {"errors": [], "warnings": [], "info": [], "checks": []},
           "stages": {}, "lineage": {}, "result": None, **extra}
    d = results / jid
    d.mkdir()
    (d / "job.json").write_text(json.dumps(job), encoding="utf-8")
    return jid


# ----------------------------------------------------------------------------------------------------------------------
# the reader: current month only
# ----------------------------------------------------------------------------------------------------------------------
class TestReaderCurrentMonthOnly:
    def test_a_filled_template_for_the_month_is_accepted_and_returns_exactly_what_was_typed(self):
        res = mif.parse(_filled("2026-11"), "2026-11")
        assert res["ok"], res["errors"]
        got = {v["key"]: v["amount"] for v in res["values"]}
        assert {k: round(got[k], 6) for k in REQ} == REQ
        assert res["period"] == "2026-11" and len(res["sha256"]) == 64

    def test_a_workbook_for_another_month_is_rejected_with_a_clear_message(self):
        res = mif.parse(_filled("2026-10"), "2026-11")
        assert not res["ok"]
        assert any("is for 2026-10, but you are uploading for 2026-11" in e for e in res["errors"])

    def test_a_missing_period_line_is_rejected(self):
        wb = openpyxl.load_workbook(io.BytesIO(_filled("2026-11")))
        wb["Manual Entries"]["A2"].value = "no period here"
        buf = io.BytesIO()
        wb.save(buf)
        res = mif.parse(buf.getvalue(), "2026-11")
        assert not res["ok"] and any("Reporting period" in e for e in res["errors"])

    def test_this_months_sales_register_reallocation_is_accepted(self):
        res = mif.parse(_filled("2026-11", extra={_realloc(PL, "2026-11"): 12.5}), "2026-11")
        assert res["ok"], res["errors"]
        assert {v["key"]: v["amount"] for v in res["values"]}[_realloc(PL, "2026-11")] == 12.5

    @pytest.mark.parametrize("future", ["2026-12", "2027-03"])
    def test_a_future_month_entry_is_refused(self, future):
        res = mif.parse(_filled("2026-11", extra={_realloc(PL, future): 5.0}), "2026-11")
        assert not res["ok"]
        assert any("current month only" in e and future not in "" and _realloc(PL, future) in e for e in res["errors"])

    def test_an_earlier_month_entry_that_differs_from_sql_is_refused(self):
        k = _realloc(PL, "2026-10")
        res = mif.parse(_filled("2026-11", extra={k: 99.0}), "2026-11", history={k: 40.0})
        assert not res["ok"]
        assert any("Earlier months are already saved" in e and k in e and "40" in e for e in res["errors"])

    def test_an_earlier_month_entry_with_nothing_on_file_is_refused(self):
        k = _realloc(PL, "2026-09")
        res = mif.parse(_filled("2026-11", extra={k: 3.0}), "2026-11", history={})
        assert not res["ok"] and any("SQL holds nothing" in e for e in res["errors"])

    def test_an_earlier_month_entry_that_only_repeats_sql_is_ignored_not_reloaded(self):
        """the full workbook tab lists every month for context: repeating history is harmless, and is NOT stored from this upload"""
        k = _realloc(PL, "2026-10")
        res = mif.parse(_filled("2026-11", extra={k: 40.0}), "2026-11", history={k: 40.0})
        assert res["ok"], res["errors"]
        assert k not in {v["key"] for v in res["values"]} and k in res["ignored_history"]
        assert any("only repeat what SQL already holds" in i for i in res["info"])

    def test_a_blank_earlier_month_row_is_ignored(self):
        k = _realloc(PL, "2026-10")
        res = mif.parse(_filled("2026-11", extra={k: None}), "2026-11", history={k: 40.0})
        assert res["ok"] and k not in {v["key"] for v in res["values"]}


class TestReaderKeyAndValueValidation:
    @pytest.mark.parametrize("key,why", [
        ("made_up_input", "unknown input key"),
        ("cogs_rmpm:Unit-99", "not a known plant"),
        ("japan:no_such_line", "not a known Japan line"),
        ("exports_realloc:CO:2026-11", "CO is derived"),
        ("exports_realloc:" + PL + ":Nov-2026", "YYYY-MM"),
    ])
    def test_bad_keys_are_refused(self, key, why):
        res = mif.parse(_filled("2026-11", extra={key: 1.0}), "2026-11")
        assert not res["ok"] and any(why in e for e in res["errors"]), res["errors"]

    def test_text_in_an_amount_cell_is_refused(self):
        res = mif.parse(_filled("2026-11", values={**REQ, "meiji_sales_lakh": "twelve"}), "2026-11")
        assert not res["ok"] and any("is not a number" in e for e in res["errors"])

    def test_an_implausible_magnitude_is_refused(self):
        res = mif.parse(_filled("2026-11", values={**REQ, "meiji_sales_lakh": 5e12}), "2026-11")
        assert not res["ok"] and any("plausible range" in e for e in res["errors"])

    def test_a_blank_required_input_is_refused_and_zero_is_accepted(self):
        res = mif.parse(_filled("2026-11", values={**REQ, "adj_ay33_lakh": None}), "2026-11")
        assert not res["ok"] and any("type 0 if there is none" in e for e in res["errors"])
        assert mif.parse(_filled("2026-11", values={**REQ, "adj_ay33_lakh": 0}), "2026-11")["ok"]

    def test_a_required_input_missing_from_the_tab_is_refused(self):
        wb = openpyxl.load_workbook(io.BytesIO(_filled("2026-11")))
        ws = wb["Manual Entries"]
        ws.cell(_row_of(ws, "meiji_sales_lakh"), 9).value = None
        buf = io.BytesIO()
        wb.save(buf)
        res = mif.parse(buf.getvalue(), "2026-11")
        assert not res["ok"] and any("missing from the tab" in e and "meiji_sales_lakh" in e for e in res["errors"])

    def test_a_duplicated_key_is_refused(self):
        res = mif.parse(_filled("2026-11", extra={"meiji_sales_lakh": 1.0}), "2026-11")          # extra reuses the row: no duplicate
        assert res["ok"]
        wb = openpyxl.load_workbook(io.BytesIO(_filled("2026-11")))
        ws = wb["Manual Entries"]
        n = ws.max_row + 1
        ws.cell(n, 9).value, ws.cell(n, 3).value = "meiji_sales_lakh", 1.0
        buf = io.BytesIO()
        wb.save(buf)
        res = mif.parse(buf.getvalue(), "2026-11")
        assert not res["ok"] and any("appears more than once" in e for e in res["errors"])

    def test_something_that_is_not_a_workbook_is_refused(self):
        res = mif.parse(b"not an excel file", "2026-11")
        assert not res["ok"] and any("could not be opened" in e for e in res["errors"])

    def test_a_workbook_without_the_manual_entries_tab_is_refused(self):
        wb = openpyxl.Workbook()
        buf = io.BytesIO()
        wb.save(buf)
        res = mif.parse(buf.getvalue(), "2026-11")
        assert not res["ok"] and any("no 'Manual Entries' tab" in e for e in res["errors"])

    def test_the_reader_and_the_builder_agree_on_the_required_inputs(self):
        assert mif.REQUIRED_KEYS == set(me.REQUIRED)


# ----------------------------------------------------------------------------------------------------------------------
# the template
# ----------------------------------------------------------------------------------------------------------------------
class TestTemplate:
    def test_it_is_the_builders_own_tab_same_headers_and_widths(self):
        """not a new format: header row and column widths equal what the engine writes into every generated workbook"""
        import xlsxwriter
        buf = io.BytesIO()
        wb = xlsxwriter.Workbook(buf, {"in_memory": True})
        me.write(wb, me.plan({"poc_hardcodes": {k: {"label": k} for k in me.LABELS}, "pl_inr_line_defs": [], "pl_inr_current_period": "2026-11",
                              "pl_inr_fiscal_year_periods": ["2026-11"], "manual_entries": []}, plant.LABELS))
        wb.close()
        ref = openpyxl.load_workbook(io.BytesIO(buf.getvalue()))["Manual Entries"]
        got = openpyxl.load_workbook(io.BytesIO(mt.build("2026-11", [])))["Manual Entries"]
        assert [c.value for c in got[4]] == [c.value for c in ref[4]]
        assert {k: v.width for k, v in got.column_dimensions.items()} == {k: v.width for k, v in ref.column_dimensions.items()}
        assert got.freeze_panes == ref.freeze_panes
        assert got["C6"].fill.fgColor.rgb == ref["C6"].fill.fgColor.rgb            # the yellow input cell

    def test_it_identifies_the_period_and_says_current_month_only(self):
        ws = openpyxl.load_workbook(io.BytesIO(mt.build("2026-11", [])))["Manual Entries"]
        assert mif.PERIOD_RE.search(ws["A2"].value).group(1) == "2026-11"
        assert "CURRENT MONTH ONLY" in ws["A2"].value and "November 2026" in ws["A2"].value

    def test_it_asks_for_no_future_or_earlier_month(self):
        ws = openpyxl.load_workbook(io.BytesIO(mt.build("2026-11", [])))["Manual Entries"]
        keys = [ws.cell(r, 9).value for r in range(5, ws.max_row + 1) if ws.cell(r, 9).value]
        months = {k[-7:] for k in keys if k.startswith("exports_realloc:")}
        assert months == {"2026-11"}, months
        text = " ".join(str(c.value) for row in ws.iter_rows() for c in row if c.value)
        for other in ("Dec 2026", "Jan 2027", "Oct 2026", "Apr 2026"):
            assert other not in text, other

    def test_every_realloc_row_is_for_a_plant_other_than_co(self):
        ws = openpyxl.load_workbook(io.BytesIO(mt.build("2026-11", [])))["Manual Entries"]
        plants = {k.split(":")[1] for k in (ws.cell(r, 9).value or "" for r in range(5, ws.max_row + 1)) if k.startswith("exports_realloc:")}
        assert plants == {p for p in plant.LABELS if p != "CO"}

    def test_it_lists_all_nine_required_inputs_with_the_clients_wording(self):
        ws = openpyxl.load_workbook(io.BytesIO(mt.build("2026-11", [])))["Manual Entries"]
        for k in REQ:
            r = _row_of(ws, k)
            assert r and ws.cell(r, 1).value == me.LABELS[k][0] and ws.cell(r, 5).value == "Yes"

    def test_carried_forward_values_are_shown_and_labelled(self):
        rows = [{"input_key": k, "amount": v, "set_id": None, "origin": "CARRIED_FORWARD", "carried_from": "2026-10",
                 "source_file": "x", "loaded_by": "u", "loaded_utc": "t"} for k, v in REQ.items()]
        ws = openpyxl.load_workbook(io.BytesIO(mt.build("2026-11", rows)))["Manual Entries"]
        r = _row_of(ws, "meiji_sales_lakh")
        assert ws.cell(r, 3).value == REQ["meiji_sales_lakh"]
        assert "CARRIED FORWARD from 2026-10" in ws.cell(r, 8).value

    def test_a_template_filled_from_blank_reads_back_ok_only_when_every_required_value_is_typed(self):
        assert not mif.parse(mt.build("2026-11", []), "2026-11")["ok"]            # the blank template is not a valid upload
        assert mif.parse(_filled("2026-11"), "2026-11")["ok"]

    def test_a_bad_period_is_refused(self):
        with pytest.raises(ValueError):
            mt.build("2026-13", [])

    def test_the_generated_workbooks_own_tab_is_still_readable_by_the_reader(self):
        """the full tab (every month of the year listed) must keep working: history rows repeating SQL are ignored"""
        import xlsxwriter
        periods = ["2026-09", "2026-10", "2026-11"]
        buf = io.BytesIO()
        wb = xlsxwriter.Workbook(buf, {"in_memory": True})
        p = me.plan({"poc_hardcodes": {k: {"label": k} for k in me.LABELS}, "pl_inr_line_defs": [], "pl_inr_current_period": "2026-11",
                     "pl_inr_fiscal_year_periods": periods,
                     "manual_entries": [{"reporting_period": "2026-11", "input_key": k, "amount": v, "set_id": 1, "origin": "UPLOAD"} for k, v in REQ.items()]
                     + [{"reporting_period": "2026-11", "input_key": _realloc(PL, "2026-10"), "amount": 40.0, "set_id": 1, "origin": "UPLOAD"}]},
                    plant.LABELS)
        me.write(wb, p)
        wb.close()
        res = mif.parse(buf.getvalue(), "2026-11", history={_realloc(PL, "2026-10"): 40.0})
        assert res["ok"], res["errors"]
        assert _realloc(PL, "2026-10") in res["ignored_history"]


# ----------------------------------------------------------------------------------------------------------------------
# the store: check -> save, versions, history, locking
# ----------------------------------------------------------------------------------------------------------------------
def _submission(env, period="2026-11", name="Nov.xlsx", data=None, mode="direct"):
    """a submission as the form creates it: new job + the optional Manual Entries file attached (CHECKED, not yet saved)"""
    y, m = int(period[:4]), int(period[5:])
    job = pipeline.new_job(mode, y, m, "90")
    pipeline.attach_manual(job, name, _filled(period) if data is None else data)
    pipeline.save_job(job)
    return job


def _start(job):
    """what the run does first: save the checked file as a new version of the period's set"""
    return manual_store.commit_job_upload(job)


class TestCheckAndSave:
    def test_checking_writes_nothing_to_sql(self, env):
        res = manual_store.check_upload("2026-11", "Nov.xlsx", _filled("2026-11"))
        assert res["ok"], res["errors"]
        assert not [c for c in env.calls if c[0] == "call"]

    def test_attaching_the_file_to_a_submission_only_checks_it_and_keeps_it_with_the_inputs(self, env):
        job = _submission(env)
        assert not job["validation"]["errors"]
        assert [i["role"] for i in job["inputs"]] == ["manual"] and len(job["inputs"][0]["sha256"]) == 64
        assert job["manual_upload"]["filename"] == "Nov.xlsx" and job["manual_upload"]["values"] == len(REQ)
        assert not [c for c in env.calls if c[0] == "call"]                                    # nothing saved until the run starts

    def test_no_file_attached_means_no_manual_input_and_no_error(self, env):
        job = pipeline.new_job("direct", 2026, 11)
        pipeline.attach_manual(job, "", None)
        assert not job["validation"]["errors"] and "manual_upload" not in job and not job["inputs"]

    def test_wrong_period_file_becomes_a_validation_error_and_is_not_kept(self, env):
        job = _submission(env, "2026-11", "Oct.xlsx", _filled("2026-10"))
        assert any("2026-10" in e and "2026-11" in e for e in job["validation"]["errors"])
        assert "manual_upload" not in job and not job["inputs"]

    def test_a_non_xlsx_attachment_is_rejected(self, env):
        job = _submission(env, "2026-11", "notes.txt", b"hello")
        assert any("not an Excel .xlsx file" in e for e in job["validation"]["errors"])

    def test_identical_values_to_last_month_raise_a_warning_but_are_allowed(self, env):
        env.add("2026-10", REQ)
        job = _submission(env)
        assert not job["validation"]["errors"] and any("identical to 2026-10" in w for w in job["validation"]["warnings"])

    def test_starting_the_run_stores_a_new_version_with_user_hash_and_origin_upload(self, env):
        job = _submission(env)
        mu = _start(job)
        call = next(c for c in env.calls if c[0] == "call")
        period, src, sha, by, basis, payload = call[2]
        assert (period, src, sha) == ("2026-11", "Nov.xlsx", job["inputs"][0]["sha256"])
        assert by and basis == pipeline.IDENTITY_BASIS
        sent = {v["key"]: v["amount"] for v in json.loads(payload)}
        assert {k: sent[k] for k in REQ} == REQ
        assert all(v is None for k, v in sent.items() if k not in REQ)
        assert mu["set_id"] == env.latest("2026-11")["set_id"] and mu["reused"] is False

    def test_the_same_file_submitted_again_is_reused_not_stored_twice(self, env):
        data = _filled("2026-11")
        _start(_submission(env, data=data))
        # the reuse check reads the stored set's hash; the fake reports what the load recorded
        env.sets[-1]["sha"] = None
        again = _submission(env, data=data)
        orig = env.sql_rows

        def with_sha(sql, params=()):
            if "SELECT TOP (1) set_id, source_sha256, origin" in sql:
                s = env.latest(params[0])
                return [{"set_id": s["set_id"], "source_sha256": again["inputs"][0]["sha256"], "origin": s["origin"]}]
            return orig(sql, params)
        pipeline.sql_rows = with_sha
        try:
            mu = _start(again)
        finally:
            pipeline.sql_rows = orig
        assert mu["reused"] is True and len([s for s in env.sets if s["reporting_period"] == "2026-11"]) == 1

    def test_a_different_file_for_the_same_month_is_a_new_version_and_the_older_one_is_kept(self, env):
        for amount in (10.0, 20.0):
            _start(_submission(env, data=_filled("2026-11", values={**REQ, "meiji_sales_lakh": amount})))
        versions = [s for s in env.sets if s["reporting_period"] == "2026-11"]
        assert [s["values"]["meiji_sales_lakh"] for s in versions] == [10.0, 20.0]          # nothing overwritten
        assert env.latest("2026-11")["values"]["meiji_sales_lakh"] == 20.0                   # the newest is the one a run uses

    def test_period_isolation_an_upload_for_one_month_never_touches_another(self, env):
        env.add("2026-10", REQ)
        before = json.dumps(env.latest("2026-10"), sort_keys=True)
        _start(_submission(env, data=_filled("2026-11", values={**REQ, "meiji_sales_lakh": 1.0})))
        assert json.dumps(env.latest("2026-10"), sort_keys=True) == before and len([s for s in env.sets if s["reporting_period"] == "2026-10"]) == 1

    def test_the_sales_register_history_is_kept_month_by_month_and_never_reuploaded(self, env):
        """April..October are in SQL; a NOVEMBER-only upload keeps them all and adds November (Dec etc. are not asked for)"""
        hist = {_realloc(PL, p): float(i + 1) for i, p in enumerate(["2026-04", "2026-05", "2026-06", "2026-07", "2026-08", "2026-09", "2026-10"])}
        env.add("2026-10", {**REQ, **hist})
        job = _submission(env, data=_filled("2026-11", extra={_realloc(PL, "2026-11"): 8.0}))
        assert not job["validation"]["errors"], job["validation"]["errors"]
        mu = _start(job)
        nov = env.latest("2026-11")["values"]
        assert {k: nov[k] for k in hist} == hist and nov[_realloc(PL, "2026-11")] == 8.0
        assert mu["history_count"] == 7 and mu["uploaded_count"] >= len(REQ) + 1
        assert env.latest("2026-10")["values"] == {**REQ, **hist}                         # October's own set is unchanged

    def test_an_upload_naming_another_month_is_refused_by_the_database_too(self, env):
        """defence in depth: even if the file reader were bypassed, mis.usp_manual_input_load refuses (mimic here; real in the live test)"""
        with pytest.raises(RuntimeError, match="only its own reporting month"):
            env.sql_call("EXEC mis.usp_manual_input_load", ("2026-11", "x", "0" * 64, "u", "b", json.dumps([{"key": _realloc(PL, "2026-12"), "amount": 1}])))

    def test_a_sql_failure_when_the_run_starts_stops_it_and_says_nothing_was_run(self, env, monkeypatch):
        job = _submission(env)

        def boom(sql, params=()):
            raise RuntimeError("mis.usp_manual_input_load: required input(s) blank or missing - enter 0 where there is none: x")
        monkeypatch.setattr(pipeline, "sql_call", boom)
        with pytest.raises(pipeline.PhaseError, match="Nothing was run"):
            _start(job)

    def test_a_tampered_file_is_not_used(self, env):
        job = _submission(env)
        with open(job["inputs"][0]["stored_path"], "ab") as f:
            f.write(b"x")
        with pytest.raises(pipeline.PhaseError, match="changed after it was checked"):
            _start(job)
        assert not [c for c in env.calls if c[0] == "call"]

    def test_a_submission_without_a_file_commits_nothing(self, env):
        job = pipeline.new_job("direct", 2026, 11)
        assert manual_store.commit_job_upload(job) is None and not env.calls


class TestLocking:
    def test_a_period_with_a_current_report_refuses_the_attached_file_with_instructions(self, env):
        _write_job(env.results, "2026-11", "review")
        job = _submission(env)
        assert "supersede that run" in job["validation"]["errors"][0] and "manual_upload" not in job

    def test_the_lock_is_re_checked_when_the_run_starts(self, env):
        job = _submission(env)
        _write_job(env.results, "2026-11", "completed")                     # a report appears between check and run
        with pytest.raises(pipeline.PhaseError, match="already been produced"):
            _start(job)
        assert not [c for c in env.calls if c[0] == "call"]

    def test_the_run_being_started_does_not_lock_its_own_upload(self, env):
        job = _submission(env)
        pipeline._ACTIVE["job_id"] = job["job_id"]                          # the submission itself is the active run
        assert _start(job)["set_id"]

    def test_a_failed_run_does_not_lock_the_month(self, env):
        _write_job(env.results, "2026-11", "failed")
        assert not _submission(env)["validation"]["errors"]

    def test_another_months_report_does_not_lock_this_month(self, env):
        _write_job(env.results, "2026-10", "review")
        assert not _submission(env)["validation"]["errors"]

    def test_a_different_run_in_progress_for_the_month_blocks_the_file(self, env):
        jid = _write_job(env.results, "2026-11", "running")
        pipeline._ACTIVE["job_id"] = jid
        job = _submission(env)
        assert any("in progress" in e for e in job["validation"]["errors"])


# ----------------------------------------------------------------------------------------------------------------------
# a run is told which Manual Entries it will use (integration with run submission)
# ----------------------------------------------------------------------------------------------------------------------
class TestRunSubmissionSeesTheManualEntries:
    def _job(self):
        return {"period": "2026-11", "validation": {"errors": [], "warnings": [], "info": [], "checks": []}}

    def test_an_uploaded_set_is_an_info_line_and_not_a_warning(self, env):
        env.add("2026-11", REQ, source="Nov.xlsx", by="finance.user")
        job = self._job()
        pipeline._manual_entries_notes(job)
        assert not job["validation"]["warnings"] and any("input set 1" in i and "Nov.xlsx" in i for i in job["validation"]["info"])
        assert job["manual"]["origin"] == "UPLOAD"

    def test_an_attached_file_is_an_info_line_and_replaces_the_no_upload_warning(self, env):
        env.add("2026-10", REQ)
        job = _submission(env)
        pipeline._manual_entries_notes(job)
        assert not [w for w in job["validation"]["warnings"] if "No Manual Entries" in w]
        assert any("uploaded file 'Nov.xlsx'" in i and "will be saved as a new version" in i for i in job["validation"]["info"])

    def test_no_upload_is_a_warning_naming_the_month_that_will_be_carried_forward(self, env):
        env.add("2026-10", REQ)
        job = self._job()
        pipeline._manual_entries_notes(job)
        assert any("No Manual Entries have been uploaded for 2026-11" in w and "carry forward 2026-10" in w for w in job["validation"]["warnings"])

    def test_a_carried_forward_set_from_an_earlier_run_is_still_a_warning(self, env):
        env.add("2026-10", REQ)
        env.add("2026-11", REQ, origin="CARRIED_FORWARD", carried_from="2026-10")
        job = self._job()
        pipeline._manual_entries_notes(job)
        assert any("carries forward 2026-10" in w for w in job["validation"]["warnings"])

    def test_first_month_with_nothing_says_every_input_starts_at_zero(self, env):
        job = self._job()
        pipeline._manual_entries_notes(job)
        assert any("starts at 0" in w for w in job["validation"]["warnings"])

    def test_an_unreachable_database_degrades_to_a_warning(self, env, monkeypatch):
        def down(sql, params=()):
            raise RuntimeError("no connection")
        monkeypatch.setattr(pipeline, "sql_rows", down)
        job = self._job()
        pipeline._manual_entries_notes(job)
        assert any("could not be checked" in w for w in job["validation"]["warnings"])


# ----------------------------------------------------------------------------------------------------------------------
# the Finance UI routes
# ----------------------------------------------------------------------------------------------------------------------
@pytest.fixture
def client(env):
    import app as ui
    ui.app.config["TESTING"] = True
    return ui.app.test_client()


class TestRoutes:
    def test_there_is_no_separate_manual_entries_tab_any_more(self, client):
        html = client.get("/?tab=direct").get_data(as_text=True)
        assert "tab=manual" not in html and html.count('class="tabs"') == 1
        assert "Full MIS Processing" in html and "Direct RAW TB Processing" in html
        assert client.get("/?tab=manual").status_code == 200                                    # an old link just lands on a run tab
        assert "tab=manual" not in client.get("/?tab=manual").get_data(as_text=True)

    @pytest.mark.parametrize("tab,action", [("direct", "/validate/direct"), ("fullsap", "/validate/fullsap")])
    def test_both_run_forms_carry_the_optional_manual_entries_field_and_template_link(self, client, tab, action):
        html = client.get(f"/?tab={tab}").get_data(as_text=True)
        form = html[html.index(f'action="{action}"'):]
        form = form[:form.index("</form>")]
        assert 'name="manual_file"' in form and 'accept=".xlsx"' in form and "required" not in form[form.index('name="manual_file"'):form.index('name="manual_file"') + 80]
        assert "Download Manual Entries template" in form and "current reporting month only" in form

    def test_the_existing_run_fields_are_unchanged(self, client):
        d = client.get("/?tab=direct").get_data(as_text=True)
        f = client.get("/?tab=fullsap").get_data(as_text=True)
        assert 'name="raw_tb_file"' in d and 'name="budget_file"' in d and 'name="fx_rate"' in d
        assert all(n in f for n in ('name="fbl3n_file"', 'name="ke5z_file"', 'name="sap_tb_file"', 'name="budget_file"', 'name="fx_rate"'))

    def test_the_header_link_shows_the_saved_values_page(self, client):
        assert 'href="/manual"' in client.get("/").get_data(as_text=True)

    def test_template_download_returns_the_workbook_for_the_month(self, client):
        r = client.get("/manual/template?year=2026&month=11")
        assert r.status_code == 200
        assert "Manual_Entries_Template_2026-11.xlsx" in r.headers["Content-Disposition"]
        ws = openpyxl.load_workbook(io.BytesIO(r.data))["Manual Entries"]
        assert "Reporting period: 2026-11" in ws["A2"].value

    def test_template_download_needs_a_month_and_says_so(self, client):
        r = client.get("/manual/template?year=2026&month=13")
        assert r.status_code == 400 and "choose the reporting month" in r.get_data(as_text=True)
        assert client.get("/manual/template").status_code == 400

    def test_template_download_does_not_write_to_sql(self, client, env):
        client.get("/manual/template?year=2026&month=11")
        assert not [c for c in env.calls if c[0] == "call"]

    def test_the_old_tab_routes_are_gone(self, client):
        assert client.post("/manual/check", data={}).status_code in (404, 405)
        assert client.post("/manual/save/" + "0" * 32, data={}).status_code in (404, 405)

    def test_the_existing_read_only_view_still_works(self, client, env):
        env.add("2026-11", REQ)
        r = client.get("/manual/2026-11")
        assert r.status_code == 200 and "Manual Entries" in r.get_data(as_text=True)
        assert client.get("/manual/not-a-month").status_code == 400


class TestFormSubmissionEndToEnd:
    """the Direct form with a Manual Entries file, through the real route; only the RAW TB/Budget checks are stubbed (they have their own tests)"""

    @pytest.fixture
    def post(self, env, monkeypatch):
        import app as ui
        ui.app.config["TESTING"] = True
        monkeypatch.setattr(pipeline, "validate_direct", lambda job, raw, bud: pipeline._finish_validation(job))
        monkeypatch.setattr(pipeline, "manual_previous_period", lambda p: None)
        c = ui.app.test_client()

        def go(period_month=11, manual=None, name="Nov.xlsx"):
            d = {"year": 2026, "month": period_month}
            if manual is not None:
                d["manual_file"] = (io.BytesIO(manual), name)
            return c.post("/validate/direct", data=d, content_type="multipart/form-data", follow_redirects=False)
        return go

    def test_a_good_file_lands_on_the_review_page_listed_with_the_other_inputs(self, post, env, client_for_review=None):
        r = post(manual=_filled("2026-11"))
        assert r.status_code == 302
        import app as ui
        html = ui.app.test_client().get(r.headers["Location"]).get_data(as_text=True)
        assert "Manual Entries" in html and "Nov.xlsx" in html and "will be saved as a new version" in html
        assert not [c for c in env.calls if c[0] == "call"]                                    # still nothing in SQL

    def test_a_wrong_month_file_makes_the_submission_invalid_with_the_clear_message(self, post, env):
        r = post(manual=_filled("2026-10"))
        import app as ui
        html = ui.app.test_client().get(r.headers["Location"]).get_data(as_text=True)
        assert "cannot be processed yet" in html and "is for 2026-10, but you are uploading for 2026-11" in html

    def test_no_file_is_fine(self, post):
        import app as ui
        html = ui.app.test_client().get(post().headers["Location"]).get_data(as_text=True)
        assert "cannot be processed yet" not in html and "No Manual Entries have been uploaded" in html
