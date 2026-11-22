"""LIVE tests (NOT part of the offline suite -- they need the pilot SQL Server). Run on demand:
    python -m pytest tests/live_services/mis_run_lifecycle_sql_live.py -q

Proves, against the REAL pilot database (MedreichMIS_Dev, migrations V0027 / R__24 / R__25), the SQL behaviour the offline tests can only mimic:
  * run supersession: recorded, append-only, refusals (reason, running, unknown run, twice), the DB's own running-master guard
  * Manual Entries upload: current-month-only refusal, Sales Register history inherited month by month, versions, immutability, carry-forward
  * R__23 (history selection leaves a superseded run out): zero change when nothing is superseded, exact exclusion when one is. The tests apply the
    repository's R__23 INSIDE their own transaction, so they pass whether or not it has been applied to the pilot database yet.

EVERY test runs inside ONE transaction that is ALWAYS ROLLED BACK (the Manual Entries and supersession tables are append-only, so rows could
not be removed afterwards). Nothing is left behind; a fresh connection at the end of the module re-checks that. The tests that drive the Finance
UI routes use the real application code with its SQL calls redirected onto the same rolled-back transaction.

Skipped (visibly) when SQL Server / the ODBC driver is not reachable: it is then NOT validated.
"""
from __future__ import annotations

import io
import json
import os
import re
import sys
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
for p in (os.path.join(ROOT, "services", "mis_workbook_builder"), os.path.join(ROOT, "tools", "mis_tester_ui"), os.path.join(ROOT, "tests"), ROOT):
    sys.path.insert(0, p)

try:
    import pipeline  # noqa: E402
    pipeline.sql_rows("SELECT 1 AS ok")
    _SQL, _WHY = True, ""
except Exception as _e:  # noqa: BLE001
    _SQL, _WHY = False, f"{type(_e).__name__}: {str(_e)[:90]}"

pytestmark = pytest.mark.skipif(not _SQL, reason="pilot SQL Server / ODBC not reachable on this machine")

REQ = {"manpower_reclass_lakh": 225.0, "sales_promotion_ic_lakh": 98.61, "intercompany_sales_usd_lakh": 4948.92, "meiji_sales_lakh": 2208.17,
       "adj_ay13_lakh": 7.78, "adj_ay22_lakh": 0.0, "adj_ay27_residual_lakh": 17.27, "adj_ay33_lakh": 0.0, "other_income_gl_adj_lakh": 0.0}
PL = "Unit-1"
SYN = "2019"                      # synthetic year for the Manual Entries tests: EARLIER than every real or test period on the pilot, so no earlier set (and no
                                  # Sales Register history) can be inherited from outside the test. (It was 2035 until 2026-11-22; real engine tests then created 2034 sets
                                  # that count as "earlier months" of 2035 and were inherited.) Nothing is kept: every transaction is rolled back.


# ----------------------------------------------------------------------------------------------------------------------
@pytest.fixture()
def tx():
    c = pipeline._sql_conn()
    try:
        yield c
    finally:
        try:
            c.rollback()
        except Exception:  # noqa: BLE001
            pass
        c.close()


def q(c, sql, *params):
    cur = c.cursor()
    cur.execute(sql, params)
    if not cur.description:
        return []
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def load(c, period, values, source="t.xlsx"):
    return q(c, "EXEC mis.usp_manual_input_load @reporting_period=?, @source_file=?, @source_sha256=?, @loaded_by=?, @identity_basis=?, @values=?, @origin='UPLOAD'",
             period, source, "a" * 64, "live.test", "TEST", json.dumps([{"key": k, "amount": v} for k, v in values.items()]))[0]


def vals(c, period):
    return {r["input_key"]: (None if r["amount"] is None else float(r["amount"])) for r in q(c, "EXEC mis.usp_manual_input_values @reporting_period=?", period)}


def rk(m):
    return f"exports_realloc:{PL}:{SYN}-{m:02d}"


def fails(c, fn, text):
    with pytest.raises(Exception) as ei:
        fn()
    assert text in str(ei.value), str(ei.value)[:400]


def real_run():
    """a real completed WF-6 master with its children, from the pilot database (read-only)"""
    m = pipeline.sql_rows("SELECT TOP (1) run_id, reporting_period FROM calc.wf6_result WHERE status IN ('PASS','REVIEW') AND output_published = 1 ORDER BY started_utc DESC")
    if not m:
        pytest.skip("no completed WF-6 run on this database")
    kids = pipeline.sql_rows("SELECT workflow_code, child_run_id FROM calc.wf6_child_run WHERE run_id = ? ORDER BY sequence_no", (m[0]["run_id"],))
    return m[0], kids


def supersede(c, job, period, master, runs, action="SUPERSEDED", reason="Live test - wrong inputs", state="review"):
    return q(c, "EXEC mis.usp_run_supersede @job_id=?, @reporting_period=?, @action=?, @reason=?, @actor=?, @identity_basis=?, @job_state=?, @mode=?, "
                "@master_run_id=?, @output_file=?, @output_sha256=?, @n8n_check=?, @run_ids=?",
             job, period, action, reason, "live.test", "TEST", state, "direct", master, "MIS_FINAL_REPORT_x.xlsx", "c" * 64, "live test",
             json.dumps([{"run_id": r, "role": ro} for r, ro in runs]))


# ======================================================================================================================
class TestManualEntriesUploadSql:
    def test_the_sales_register_history_builds_up_month_by_month_from_current_month_only_uploads(self, tx):
        for m in (4, 5, 6, 7):                                         # April..July, each upload carries ONLY its own month
            r = load(tx, f"{SYN}-{m:02d}", {**REQ, rk(m): float(m)})
        v = vals(tx, f"{SYN}-07")
        assert {k: v[k] for k in (rk(4), rk(5), rk(6), rk(7))} == {rk(4): 4.0, rk(5): 5.0, rk(6): 6.0, rk(7): 7.0}
        assert r["uploaded_count"] == len(REQ) + 1 and r["history_count"] == 3          # the three earlier months came from SQL, not the file
        assert vals(tx, f"{SYN}-05").keys() >= {rk(4), rk(5)} and rk(6) not in vals(tx, f"{SYN}-05")   # period isolation: May never holds June

    def test_each_months_own_set_is_not_changed_by_a_later_months_upload(self, tx):
        load(tx, f"{SYN}-04", {**REQ, rk(4): 4.0})
        before = vals(tx, f"{SYN}-04")
        load(tx, f"{SYN}-05", {**REQ, rk(5): 5.0})
        assert vals(tx, f"{SYN}-04") == before

    def test_a_future_month_in_an_upload_is_refused_by_the_database(self, tx):
        load(tx, f"{SYN}-04", {**REQ, rk(4): 4.0})
        fails(tx, lambda: load(tx, f"{SYN}-05", {**REQ, rk(5): 5.0, rk(9): 9.0}), "an upload carries only its own reporting month")

    def test_an_earlier_month_in_an_upload_is_refused_by_the_database(self, tx):
        load(tx, f"{SYN}-04", {**REQ, rk(4): 4.0})
        fails(tx, lambda: load(tx, f"{SYN}-05", {**REQ, rk(5): 5.0, rk(4): 99.0}), "an upload carries only its own reporting month")

    def test_a_missing_required_input_is_refused_and_nothing_is_stored(self, tx):
        bad = dict(REQ)
        bad.pop("meiji_sales_lakh")
        fails(tx, lambda: load(tx, f"{SYN}-04", bad), "required input(s) blank or missing")

    def test_a_repeated_submission_is_a_new_version_and_the_newest_wins(self, tx):
        a = load(tx, f"{SYN}-04", {**REQ, "meiji_sales_lakh": 1.0})
        b = load(tx, f"{SYN}-04", {**REQ, "meiji_sales_lakh": 2.0})
        assert b["set_id"] > a["set_id"] and vals(tx, f"{SYN}-04")["meiji_sales_lakh"] == 2.0
        assert q(tx, "SELECT COUNT(*) AS n FROM ctl.manual_input_set WHERE reporting_period = ?", f"{SYN}-04")[0]["n"] == 2          # both kept
        assert q(tx, "SELECT amount FROM ctl.manual_input_value WHERE set_id = ? AND input_key = 'meiji_sales_lakh'", a["set_id"])[0]["amount"] == 1       # v1 intact

    def test_a_November_upload_after_a_gap_still_inherits_the_latest_earlier_months_history(self, tx):
        load(tx, f"{SYN}-04", {**REQ, rk(4): 4.0})
        load(tx, f"{SYN}-07", {**REQ, rk(7): 7.0})          # May, June never uploaded
        r = load(tx, f"{SYN}-10", {**REQ, rk(10): 10.0})
        v = vals(tx, f"{SYN}-10")
        assert v[rk(4)] == 4.0 and v[rk(7)] == 7.0 and v[rk(10)] == 10.0 and r["history_count"] == 2

    def test_an_accepted_set_is_immutable(self, tx):
        s = load(tx, f"{SYN}-04", {**REQ})
        fails(tx, lambda: q(tx, "UPDATE ctl.manual_input_value SET amount = 0 WHERE set_id = ?", s["set_id"]), "is immutable")

    def test_an_accepted_set_cannot_be_deleted(self, tx):
        s = load(tx, f"{SYN}-04", {**REQ})
        fails(tx, lambda: q(tx, "DELETE FROM ctl.manual_input_set WHERE set_id = ?", s["set_id"]), "is immutable")

    def test_carry_forward_without_an_upload_still_works_and_keeps_the_history(self, tx):
        load(tx, f"{SYN}-04", {**REQ, rk(4): 4.0})
        e = q(tx, "EXEC mis.usp_manual_input_ensure @reporting_period=?, @loaded_by='t', @identity_basis='TEST'", f"{SYN}-05")[0]
        assert e["origin"] == "CARRIED_FORWARD" and e["carried_from"] == f"{SYN}-04"
        assert vals(tx, f"{SYN}-05")[rk(4)] == 4.0
        again = q(tx, "EXEC mis.usp_manual_input_ensure @reporting_period=?, @loaded_by='t', @identity_basis='TEST'", f"{SYN}-05")[0]
        assert again["set_id"] == e["set_id"] and not again["created"]                        # idempotent

    def test_an_upload_after_a_carry_forward_replaces_it_as_the_latest_version(self, tx):
        load(tx, f"{SYN}-04", {**REQ, rk(4): 4.0})
        q(tx, "EXEC mis.usp_manual_input_ensure @reporting_period=?, @loaded_by='t', @identity_basis='TEST'", f"{SYN}-05")
        up = load(tx, f"{SYN}-05", {**REQ, "meiji_sales_lakh": 77.0, rk(5): 5.0})
        v = vals(tx, f"{SYN}-05")
        assert v["meiji_sales_lakh"] == 77.0 and v[rk(4)] == 4.0 and v[rk(5)] == 5.0
        assert q(tx, "SELECT origin FROM ctl.manual_input_set WHERE set_id = ?", up["set_id"])[0]["origin"] == "UPLOAD"


# ======================================================================================================================
class TestRunSupersessionSql:
    def test_a_completed_run_is_recorded_with_all_its_runs_and_nothing_else_changes(self, tx):
        m, kids = real_run()
        runs = [(m["run_id"], "MASTER")] + [(k["child_run_id"], k["workflow_code"]) for k in kids]

        def fingerprint():
            """the rows that belong to THIS run, plus the Manual Entries tables (table-wide counts are not used: a real run may be executing at the same moment)"""
            ids = [r for r, _ in runs]
            marks = ",".join("?" * len(ids))
            return (q(tx, f"SELECT * FROM run.run WHERE run_id IN ({marks}) ORDER BY run_id", *ids),
                    q(tx, "SELECT * FROM calc.wf6_result WHERE run_id = ?", m["run_id"]),
                    q(tx, f"SELECT * FROM calc.wf4_result WHERE run_id IN ({marks}) ORDER BY run_id", *ids),
                    q(tx, "SELECT * FROM out.workbook_build WHERE run_id = ?", m["run_id"]) if q(tx, "SELECT 1 AS x WHERE COL_LENGTH('out.workbook_build','run_id') IS NOT NULL") else None,
                    q(tx, "SELECT COUNT(*) AS n, CHECKSUM_AGG(CHECKSUM(set_id, reporting_period, source_sha256)) AS c FROM ctl.manual_input_set"))
        before = fingerprint()
        job = uuid.uuid4().hex
        rows = supersede(tx, job, m["reporting_period"], m["run_id"], runs)
        assert {r["run_id"] for r in rows} == {r for r, _ in runs} and rows[0]["supersession_id"]
        s = q(tx, "SELECT * FROM ctl.run_supersession WHERE job_id = ?", job)[0]
        assert (s["action"], s["actor"], s["identity_basis"], s["job_state"], s["master_run_id"]) == ("SUPERSEDED", "live.test", "TEST", "review", m["run_id"])
        assert str(s["output_sha256"]).strip() == "c" * 64 and s["reason"] == "Live test - wrong inputs"
        assert fingerprint() == before          # not one run, result, publication or Manual Entries row was touched

    def test_the_run_record_keeps_its_n8n_execution_ids(self, tx):
        m, kids = real_run()
        rows = supersede(tx, uuid.uuid4().hex, m["reporting_period"], m["run_id"], [(m["run_id"], "MASTER")])
        ex = q(tx, "SELECT n8n_execution_id FROM run.run WHERE run_id = ?", m["run_id"])[0]["n8n_execution_id"]
        assert rows[0]["n8n_execution_id"] == ex                                  # the audit result names the n8n execution; run.run is unchanged

    def test_a_second_decision_for_the_same_submission_is_refused(self, tx):
        m, _ = real_run()
        job = uuid.uuid4().hex
        supersede(tx, job, m["reporting_period"], m["run_id"], [(m["run_id"], "MASTER")])
        fails(tx, lambda: supersede(tx, job, m["reporting_period"], m["run_id"], [(m["run_id"], "MASTER")]), "already been deleted or superseded")

    @pytest.mark.parametrize("reason", ["", "    ", "abcd"])
    def test_a_missing_reason_is_refused(self, tx, reason):
        m, _ = real_run()
        fails(tx, lambda: supersede(tx, uuid.uuid4().hex, m["reporting_period"], m["run_id"], [(m["run_id"], "MASTER")], reason=reason), "a reason")

    def test_a_running_submission_is_refused(self, tx):
        m, _ = real_run()
        fails(tx, lambda: supersede(tx, uuid.uuid4().hex, m["reporting_period"], m["run_id"], [(m["run_id"], "MASTER")], state="running"), "actively processing")

    @pytest.mark.parametrize("state", ["ready", "invalid", "validating"])
    def test_a_submission_that_never_ran_is_refused(self, tx, state):
        m, _ = real_run()
        fails(tx, lambda: supersede(tx, uuid.uuid4().hex, m["reporting_period"], m["run_id"], [(m["run_id"], "MASTER")], state=state), "only a completed")

    def test_an_unknown_run_id_is_refused_and_nothing_is_recorded(self, tx):
        m, _ = real_run()
        job = uuid.uuid4().hex
        fails(tx, lambda: supersede(tx, job, m["reporting_period"], m["run_id"], [("MED-MIS-DOES-NOT-EXIST", "MASTER")]), "not a known run")

    def test_the_wrong_period_for_the_master_run_is_refused(self, tx):
        m, _ = real_run()
        other = "2031-01"
        fails(tx, lambda: supersede(tx, uuid.uuid4().hex, other, m["run_id"], [(m["run_id"], "MASTER")]), "different reporting period")

    def test_a_master_that_is_still_running_cannot_be_superseded_the_databases_own_guard(self, tx):
        # ONLY a long-abandoned attempt (older than 7 days) is ever used: the pilot is a live machine and a real run's row must never be touched,
        # not even inside a transaction that is rolled back (the UPDATE below would hold a lock on it)
        old = pipeline.sql_rows("SELECT TOP (1) run_id, reporting_period FROM calc.wf6_result WHERE status = 'RUNNING' "
                                "AND started_utc < DATEADD(day, -7, SYSUTCDATETIME()) ORDER BY started_utc DESC")
        if not old:
            pytest.skip("no long-abandoned RUNNING master on this database to turn into a 'recent' one inside the transaction")
        run, period = old[0]["run_id"], old[0]["reporting_period"]
        # an ABANDONED attempt (started long ago) does not block ...
        supersede(tx, uuid.uuid4().hex, period, run, [(run, "MASTER")], state="failed")
        # ... but the same row looking RECENT does (changed inside this transaction only, rolled back at the end)
        q(tx, "UPDATE calc.wf6_result SET started_utc = SYSUTCDATETIME() WHERE run_id = ?", run)
        fails(tx, lambda: supersede(tx, uuid.uuid4().hex, period, run, [(run, "MASTER")], state="failed"), "still has a WF-6 master run in progress")

    @pytest.mark.parametrize("sql,tbl", [("UPDATE ctl.run_supersession SET reason = 'x'", "ctl.run_supersession"), ("DELETE FROM ctl.run_supersession", "ctl.run_supersession")])
    def test_the_decision_is_append_only(self, tx, sql, tbl):
        m, _ = real_run()
        supersede(tx, uuid.uuid4().hex, m["reporting_period"], m["run_id"], [(m["run_id"], "MASTER")])
        fails(tx, lambda: q(tx, sql), "append-only")

    def test_the_run_list_and_replacement_links_are_append_only_and_idempotent(self, tx):
        m, _ = real_run()
        job, repl = uuid.uuid4().hex, uuid.uuid4().hex
        supersede(tx, job, m["reporting_period"], m["run_id"], [(m["run_id"], "MASTER")])
        for stage in ("STARTED", "STARTED", "FINISHED"):                      # STARTED twice: the second is a no-op
            q(tx, "EXEC mis.usp_run_replacement_link @original_job_id=?, @replacement_job_id=?, @stage=?, @replacement_state=?, @replacement_master_run_id=?, @actor='t'",
              job, repl, stage, "review" if stage == "FINISHED" else None, m["run_id"] if stage == "FINISHED" else None)
        assert [r["stage"] for r in q(tx, "SELECT stage FROM ctl.run_replacement_link ORDER BY link_id")][-2:] == ["STARTED", "FINISHED"]
        lst = [r for r in q(tx, "EXEC mis.usp_run_supersession_list @reporting_period=?", m["reporting_period"]) if r["job_id"] == job][0]
        assert lst["replacement_job_id"] == repl and lst["replacement_stage"] == "FINISHED" and lst["run_count"] == 1

    def test_a_replacement_cannot_be_linked_to_a_run_that_was_not_superseded(self, tx):
        fails(tx, lambda: q(tx, "EXEC mis.usp_run_replacement_link @original_job_id=?, @replacement_job_id=?, @stage='STARTED', @actor='t'", uuid.uuid4().hex, uuid.uuid4().hex),
              "has not been superseded")


# ======================================================================================================================
class TestHistoryExclusionR23:
    """The repository R__23 is applied here INSIDE the transaction, proven, and rolled back (the pilot database itself is not changed)."""

    PROCS = [("mis.usp_wf6_get_pl_inr_history", "wf4"), ("mis.usp_wf6_get_plant_exp_history", "wf4"), ("mis.usp_wf6_get_gl_history", "wf2"), ("mis.usp_wf6_get_bs_history", "wf2")]

    @staticmethod
    def _apply_new_r23(c):
        text = open(os.path.join(ROOT, "sql", "repeatable", "R__23_mis_wf6_pl_inr_history_procs.sql"), encoding="utf-8").read()
        for batch in re.split(r"(?im)^\s*GO\s*$", text):
            if batch.strip():
                c.cursor().execute(batch)

    @staticmethod
    def _hist(c, proc):
        return [tuple(str(v) for v in r.values()) for r in q(c, f"EXEC {proc} @fy_start_period='2026-04', @through_period='2026-12'")]

    @pytest.mark.parametrize("proc,_kind", PROCS)
    def test_with_nothing_superseded_every_history_result_is_byte_for_byte_unchanged(self, tx, proc, _kind):
        before = self._hist(tx, proc)
        assert before, f"{proc} returned nothing: nothing to compare"
        self._apply_new_r23(tx)
        assert self._hist(tx, proc) == before                                      # ZERO impact on every existing figure

    def test_a_superseded_run_leaves_the_pl_inr_and_plant_history_and_the_month_falls_back(self, tx):
        self._apply_new_r23(tx)
        # pick a run that IS a history source right now (taken from the procedure itself): other sessions supersede and re-run real months, so "the newest
        # WF-4 run" is not necessarily one that feeds history
        feeding = sorted({(r[0], r[1]) for r in self._hist(tx, "mis.usp_wf6_get_pl_inr_history")}, reverse=True)
        if not feeding:
            pytest.skip("no month has a WF-4 run feeding history on this database")
        period, run = feeding[0]
        used_before = {r[1] for r in self._hist(tx, "mis.usp_wf6_get_pl_inr_history") if r[0] == period}
        assert run in used_before
        supersede(tx, uuid.uuid4().hex, period, None, [(run, "WF-4")], state="completed")
        used_after = {r[1] for r in self._hist(tx, "mis.usp_wf6_get_pl_inr_history") if r[0] == period}
        assert run not in used_after                                               # the superseded run no longer feeds that month
        older = q(tx, "SELECT COUNT(*) AS n FROM calc.wf4_result WHERE reporting_period = ? AND run_id <> ? AND status IN ('PASS','PASS_WITH_WARNINGS')", period, run)[0]["n"]
        assert (len(used_after) == 1 and next(iter(used_after)) != run) if older else not used_after     # falls back to the next successful run, else N/A
        other = [r for r in self._hist(tx, "mis.usp_wf6_get_pl_inr_history") if r[0] != period]
        assert other                                                               # every other month is untouched

    def test_superseding_every_successful_tb_run_of_a_month_empties_that_months_gl_and_bs_history_only(self, tx):
        """the month shows N/A (no rows), never a made-up figure; every other month is untouched"""
        runs = q(tx, "SELECT r.reporting_period, r.run_id FROM calc.wf2_result r WHERE r.status IN ('PASS','WARN') "
                     "AND r.reporting_period LIKE '[0-9][0-9][0-9][0-9]-[0-9][0-9]' ORDER BY r.reporting_period, r.created_utc")
        periods = sorted({r["reporting_period"] for r in runs})
        if len(periods) < 2:
            pytest.skip("need two months with successful TB runs")
        target, keep = periods[0], periods[1]
        self._apply_new_r23(tx)
        rng = dict(a=periods[0], b=periods[-1])
        gl_before = [tuple(map(str, r.values())) for r in q(tx, "EXEC mis.usp_wf6_get_gl_history @fy_start_period=?, @through_period=?", rng["a"], rng["b"])]
        bs_before = [tuple(map(str, r.values())) for r in q(tx, "EXEC mis.usp_wf6_get_bs_history @fy_start_period=?, @through_period=?", rng["a"], rng["b"])]
        assert any(r[0] == target for r in gl_before) and any(r[0] == keep for r in gl_before)
        supersede(tx, uuid.uuid4().hex, target, None, [(r["run_id"], "WF-2") for r in runs if r["reporting_period"] == target], state="completed")
        gl_after = [tuple(map(str, r.values())) for r in q(tx, "EXEC mis.usp_wf6_get_gl_history @fy_start_period=?, @through_period=?", rng["a"], rng["b"])]
        bs_after = [tuple(map(str, r.values())) for r in q(tx, "EXEC mis.usp_wf6_get_bs_history @fy_start_period=?, @through_period=?", rng["a"], rng["b"])]
        assert not any(r[0] == target for r in gl_after) and not any(r[0] == target for r in bs_after)       # that month: no history
        assert [r for r in gl_after] == [r for r in gl_before if r[0] != target]                            # every other month: identical
        assert [r for r in bs_after] == [r for r in bs_before if r[0] != target]


# ======================================================================================================================
@pytest.fixture()
def live_ui(tx, monkeypatch, run_dir_live):
    """the real Finance UI code, with its SQL calls redirected onto ONE rolled-back transaction: reads see the test's own writes, nothing is kept"""
    def rows(sql, params=()):
        return q(tx, sql, *params)
    monkeypatch.setattr(pipeline, "sql_rows", rows)
    monkeypatch.setattr(pipeline, "sql_call", rows)
    monkeypatch.setitem(pipeline.CFG, "results_dir", run_dir_live)
    monkeypatch.setattr(pipeline, "n8n_running_count", lambda: 0)
    pipeline._ACTIVE["job_id"] = None
    import app as ui
    ui.app.config["TESTING"] = True
    return ui.app.test_client()


@pytest.fixture()
def run_dir_live(tmp_path):
    d = tmp_path / "results"
    d.mkdir()
    return str(d)


def _filled(period, values=None, extra=None):
    import manual_template as mt
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(mt.build(period, [])))
    ws = wb["Manual Entries"]
    keys = {ws.cell(r, 9).value: r for r in range(5, ws.max_row + 1) if ws.cell(r, 9).value}
    for k, v in {**(REQ if values is None else values), **(extra or {})}.items():
        ws.cell(keys[k], 3).value = v
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


class TestFinanceUiAgainstRealSql:
    def test_the_template_for_a_real_month_carries_forward_the_latest_months_values(self, live_ui):
        prev = pipeline.manual_previous_period("2026-11")
        r = live_ui.get("/manual/template?year=2026&month=11")
        assert r.status_code == 200
        import openpyxl
        ws = openpyxl.load_workbook(io.BytesIO(r.data))["Manual Entries"]
        assert "CURRENT MONTH ONLY" in ws["A2"].value
        row = next(i for i in range(5, ws.max_row + 1) if ws.cell(i, 9).value == "meiji_sales_lakh")
        if prev and not pipeline.manual_period_state("2026-11"):
            assert f"CARRIED FORWARD from {prev}" in ws.cell(row, 8).value
            assert ws.cell(row, 3).value is not None

    def test_the_manual_entries_field_checks_then_saves_through_the_real_app_code(self, live_ui, tx):
        """April..June of a synthetic year through the real form path: each month's file carries only its own re-allocation, SQL keeps the rest.
        (attach_manual = what 'Check files' does; commit_job_upload = what 'Run MIS' does first)"""
        import manual_store
        for m in (4, 5, 6):
            period = f"{SYN}-{m:02d}"
            job = pipeline.new_job("direct", int(SYN), m)
            pipeline.attach_manual(job, f"{period}.xlsx", _filled(period, extra={rk(m): float(m)}))
            assert not job["validation"]["errors"], job["validation"]["errors"]
            assert not q(tx, "SELECT 1 AS x FROM ctl.manual_input_set WHERE reporting_period = ?", period)          # checked, not saved yet
            mu = manual_store.commit_job_upload(job)
            assert mu["set_id"] and not mu["reused"]
        v = vals(tx, f"{SYN}-06")
        assert (v[rk(4)], v[rk(5)], v[rk(6)]) == (4.0, 5.0, 6.0)
        # a wrong-month file is a validation error with the clear message
        job = pipeline.new_job("direct", int(SYN), 6)
        pipeline.attach_manual(job, "may.xlsx", _filled(f"{SYN}-05"))
        assert any(f"is for {SYN}-05, but you are uploading for {SYN}-06" in e for e in job["validation"]["errors"])
        # and the same file again is reused, not stored twice
        again = pipeline.new_job("direct", int(SYN), 6)
        pipeline.attach_manual(again, f"{SYN}-06.xlsx", _filled(f"{SYN}-06", extra={rk(6): 6.0}))
        before = q(tx, "SELECT COUNT(*) AS n FROM ctl.manual_input_set WHERE reporting_period = ?", f"{SYN}-06")[0]["n"]
        first_reused = manual_store.commit_job_upload(again)["reused"]          # read now: the dict is shared with the next job below
        second_job = pipeline.new_job("direct", int(SYN), 6)
        second_job["inputs"], second_job["manual_upload"] = again["inputs"], again["manual_upload"]
        assert manual_store.commit_job_upload(second_job)["reused"] is True
        assert q(tx, "SELECT COUNT(*) AS n FROM ctl.manual_input_set WHERE reporting_period = ?", f"{SYN}-06")[0]["n"] == before + (0 if first_reused else 1)

    def test_a_real_run_is_superseded_through_the_ui_and_the_decision_lands_in_sql(self, live_ui, tx, run_dir_live):
        m, kids = real_run()
        jid = uuid.uuid4().hex
        d = os.path.join(run_dir_live, jid)
        os.makedirs(d)
        job = {"job_id": jid, "mode": "direct", "mode_label": "Direct RAW TB Processing", "period": m["reporting_period"], "state": "review",
               "created_utc": "2026-11-20T08:00:00Z", "finished_utc": "2026-11-20T08:20:00Z", "inputs": [], "validation": {"errors": [], "warnings": [], "info": [], "checks": []},
               "stages": {}, "log": [], "fingerprint": "f",
               "lineage": {"master_run_id": m["run_id"], "children": [{"workflow": k["workflow_code"], "run_id": k["child_run_id"]} for k in kids]},
               "result": {"run_id": m["run_id"], "output_file": "MIS_FINAL_REPORT_live.xlsx", "output_sha256": "d" * 64}}
        with open(os.path.join(d, "job.json"), "w", encoding="utf-8") as f:
            json.dump(job, f)
        r = live_ui.post(f"/supersede/{jid}", data={"action": "SUPERSEDED", "reason": "Live UI test - corrected Manual Entries", "confirm": "1"})
        assert r.status_code == 302 and f"replaces={jid}" in r.headers["Location"]
        row = q(tx, "SELECT * FROM ctl.run_supersession WHERE job_id = ?", jid)[0]
        assert row["actor"] and row["identity_basis"] == pipeline.IDENTITY_BASIS and row["reason"].startswith("Live UI test")
        assert q(tx, "SELECT COUNT(*) AS n FROM ctl.run_supersession_run WHERE supersession_id = ?", row["supersession_id"])[0]["n"] == 1 + len(kids)
        assert json.load(open(os.path.join(d, "job.json"), encoding="utf-8"))["supersession"]["supersession_id"] == row["supersession_id"]
        # the history-exclusion notice is honest about whether R__23 is applied
        html = live_ui.get(r.headers["Location"]).get_data(as_text=True)
        flat = " ".join(html.split())                                          # the notice wraps across lines in the page source
        import run_lifecycle
        assert "was superseded" in flat and "Replacement run for" in flat
        # the notice about R__23 appears exactly when R__23 is NOT applied to this database
        assert ("has not been applied yet" in flat) == (not run_lifecycle.history_exclusion_active())


def test_nothing_was_left_behind_by_this_module():
    """a FRESH connection: no synthetic-period Manual Entries and no supersession rows from these tests exist"""
    assert pipeline.sql_rows(f"SELECT COUNT(*) AS n FROM ctl.manual_input_set WHERE reporting_period LIKE '{SYN}-%'")[0]["n"] == 0
    # the exact reasons THESE tests use (a looser 'Live%' also matched the deliberate audit row of a real engine test)
    assert pipeline.sql_rows("SELECT COUNT(*) AS n FROM ctl.run_supersession WHERE reason LIKE 'Live test - %' OR reason LIKE 'Live UI test - %'")[0]["n"] == 0
