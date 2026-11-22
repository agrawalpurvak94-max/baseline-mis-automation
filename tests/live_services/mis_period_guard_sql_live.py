"""LIVE tests (NOT in the offline suite; need the pilot SQL Server). Run on demand:
    python -m pytest tests/live_services/mis_period_guard_sql_live.py -q

The database-level rule "one active run / one current report per reporting period" (mis.fn_period_run_block + the guard inside
mis.usp_wf6_open, R__19, errors 50611-50613). Every test works in a transaction that is ALWAYS ROLLED BACK, on SYNTHETIC periods in 2035, so
nothing is left behind and no real period is touched. The repository's R__19 is applied INSIDE each transaction, so the tests pass whether or
not it has already been applied to the pilot database.
"""
from __future__ import annotations

import os
import re
import sys
import threading
import time
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
for p in (os.path.join(ROOT, "tools", "mis_tester_ui"), os.path.join(ROOT, "tools"), os.path.join(ROOT, "services", "mis_workbook_builder"), ROOT):
    sys.path.insert(0, p)

try:
    import pipeline  # noqa: E402
    pipeline.sql_rows("SELECT 1 AS ok")
    _SQL, _WHY = True, ""
except Exception as _e:  # noqa: BLE001
    _SQL, _WHY = False, f"{type(_e).__name__}: {str(_e)[:90]}"

pytestmark = pytest.mark.skipif(not _SQL, reason="pilot SQL Server / ODBC not reachable on this machine")


def _apply_r19(c):
    text = open(os.path.join(ROOT, "sql", "repeatable", "R__19_mis_wf6_procs.sql"), encoding="utf-8").read()
    for batch in re.split(r"(?im)^\s*GO\s*$", text):
        if batch.strip():
            c.cursor().execute(batch)


def q(c, sql, *params):
    cur = c.cursor()
    cur.execute(sql, params)
    if not cur.description:
        return []
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


@pytest.fixture()
def tx():
    c = pipeline._sql_conn()
    try:
        _apply_r19(c)
        yield c
    finally:
        try:
            c.rollback()
        except Exception:  # noqa: BLE001
            pass
        c.close()


def new_run(c, period):
    return q(c, "DECLARE @r nvarchar(40); EXEC mis.usp_run_create @company_code=N'1000', @mode='TEST', @trigger_type='MANUAL', @period_label=?, "
                "@run_id_out=@r OUTPUT, @emit=0; SELECT @r AS run_id", period)[0]["run_id"]


def open_run(c, run, period):
    return q(c, "EXEC mis.usp_wf6_open @run_id=?, @reporting_period=?, @company_code=N'1000'", run, period)[0]


def finish_published(c, run, status="REVIEW", minutes_ago=0):
    q(c, "UPDATE calc.wf6_result SET status=?, output_published=1, started_utc=DATEADD(minute, ?, SYSUTCDATETIME()) WHERE run_id=?", status, -minutes_ago, run)


def block(c, period, me=None):
    return q(c, "SELECT mis.fn_period_run_block(?, ?) AS b", period, me)[0]["b"]


def supersede(c, master, period):
    q(c, "EXEC mis.usp_run_supersede @job_id=?, @reporting_period=?, @action='SUPERSEDED', @reason=N'live guard test', @actor='t', @identity_basis='TEST', "
         "@job_state='review', @master_run_id=?, @run_ids=?", uuid.uuid4().hex, period, master, f'[{{"run_id":"{master}","role":"MASTER"}}]')


def refused(c, fn, number):
    with pytest.raises(Exception) as ei:
        fn()
    assert str(number) in str(ei.value) or f"({number})" in str(ei.value), str(ei.value)[:300]


class TestPeriodGuard:
    def test_a_free_period_is_free_and_opens(self, tx):
        assert block(tx, "2035-04") is None
        r = new_run(tx, "2035-04")
        assert open_run(tx, r, "2035-04")["open_action"] == "RUN"

    def test_a_second_run_while_one_is_running_is_refused(self, tx):
        open_run(tx, new_run(tx, "2035-04"), "2035-04")
        assert block(tx, "2035-04").startswith("RUNNING:")
        b = new_run(tx, "2035-04")
        refused(tx, lambda: open_run(tx, b, "2035-04"), 50611)

    def test_the_same_run_reopening_itself_is_not_blocked(self, tx):
        r = new_run(tx, "2035-04")
        open_run(tx, r, "2035-04")
        assert block(tx, "2035-04", r) is None
        assert open_run(tx, r, "2035-04")["open_action"] == "RUN"           # idempotent restart of the same master

    def test_an_abandoned_running_attempt_older_than_30_minutes_does_not_block(self, tx):
        r = new_run(tx, "2035-04")
        open_run(tx, r, "2035-04")
        q(tx, "UPDATE calc.wf6_result SET started_utc = DATEADD(minute, -45, SYSUTCDATETIME()) WHERE run_id = ?", r)
        assert block(tx, "2035-04") is None

    def test_a_published_current_report_blocks_a_second_run(self, tx):
        a = new_run(tx, "2035-05")
        open_run(tx, a, "2035-05")
        finish_published(tx, a)
        assert block(tx, "2035-05").startswith("CURRENT_REPORT:")
        refused(tx, lambda: open_run(tx, new_run(tx, "2035-05"), "2035-05"), 50612)

    def test_a_finished_run_whose_workbook_was_never_published_is_not_a_report(self, tx):
        a = new_run(tx, "2035-05")
        open_run(tx, a, "2035-05")
        q(tx, "UPDATE calc.wf6_result SET status='REVIEW', output_published=0 WHERE run_id=?", a)
        assert block(tx, "2035-05") is None

    def test_a_failed_run_does_not_block(self, tx):
        a = new_run(tx, "2035-05")
        open_run(tx, a, "2035-05")
        q(tx, "UPDATE calc.wf6_result SET status='FAIL' WHERE run_id=?", a)
        assert block(tx, "2035-05") is None

    def test_superseding_the_current_report_allows_the_replacement(self, tx):
        a = new_run(tx, "2035-05")
        open_run(tx, a, "2035-05")
        finish_published(tx, a)
        supersede(tx, a, "2035-05")
        assert block(tx, "2035-05") is None
        assert open_run(tx, new_run(tx, "2035-05"), "2035-05")["open_action"] == "RUN"

    def test_the_newest_published_run_decides_and_older_ones_need_no_superseding(self, tx):
        """the pilot holds many legacy runs per month: superseding the NEWEST one frees the period; the older ones predate it"""
        old, new = new_run(tx, "2035-05"), new_run(tx, "2035-05")
        for rid, ago in ((old, 120), (new, 10)):
            q(tx, "INSERT calc.wf6_result (run_id, reporting_period, company_code, status, output_published, started_utc) "
                  "VALUES (?, '2035-05', N'1000', 'REVIEW', 1, DATEADD(minute, ?, SYSUTCDATETIME()))", rid, -ago)
        assert new in block(tx, "2035-05")                      # the newest is the current report
        supersede(tx, new, "2035-05")
        assert block(tx, "2035-05") is None                     # the older, unsuperseded one does not keep the period locked

    def test_another_period_is_unaffected(self, tx):
        a = new_run(tx, "2035-05")
        open_run(tx, a, "2035-05")
        finish_published(tx, a)
        assert block(tx, "2035-06") is None and block(tx, "2035-04") is None
        assert open_run(tx, new_run(tx, "2035-06"), "2035-06")["open_action"] == "RUN"

    def test_a_refused_open_writes_nothing(self, tx):
        open_run(tx, new_run(tx, "2035-04"), "2035-04")
        b = new_run(tx, "2035-04")
        n = q(tx, "SELECT COUNT(*) AS n FROM calc.wf6_result WHERE reporting_period='2035-04'")[0]["n"]
        with pytest.raises(Exception):
            open_run(tx, b, "2035-04")
        # XACT_ABORT rolled the whole transaction back: on a fresh connection the synthetic period has nothing
        c2 = pipeline._sql_conn()
        try:
            assert q(c2, "SELECT COUNT(*) AS n FROM calc.wf6_result WHERE reporting_period='2035-04'")[0]["n"] == 0
        finally:
            c2.close()
        assert n == 1


class TestRealRowsAreNotDisturbed:
    def test_the_guard_function_agrees_with_the_database_for_every_real_period(self, tx):
        """read-only: for each real period the rule says exactly what the data says (no exceptions, no surprises)"""
        for r in q(tx, "SELECT DISTINCT reporting_period AS p FROM calc.wf6_result WHERE reporting_period LIKE '[0-9][0-9][0-9][0-9]-[0-9][0-9]' AND reporting_period < '2035'"):
            b = block(tx, r["p"])
            newest = q(tx, "SELECT TOP (1) run_id FROM calc.wf6_result WHERE reporting_period=? AND status IN ('PASS','REVIEW') AND output_published=1 ORDER BY started_utc DESC", r["p"])
            running = q(tx, "SELECT 1 AS x FROM calc.wf6_result WHERE reporting_period=? AND status='RUNNING' AND started_utc >= DATEADD(minute,-30,SYSUTCDATETIME())", r["p"])
            if running:
                assert b and b.startswith("RUNNING")
            elif newest and not q(tx, "SELECT 1 AS x FROM ctl.run_supersession_run WHERE run_id=?", newest[0]["run_id"]):
                assert b and b.startswith("CURRENT_REPORT")
            else:
                assert b is None


def _guard_applied():
    r = pipeline.sql_rows("SELECT CASE WHEN OBJECT_DEFINITION(OBJECT_ID(N'mis.usp_wf6_open')) LIKE N'%fn_period_run_block%' THEN 1 ELSE 0 END AS a")
    return bool(r and r[0]["a"])


@pytest.mark.skipif(_SQL and not _guard_applied(), reason="R__19's guard is not applied to the pilot database yet (a true two-connection test cannot use in-transaction DDL)")
class TestConcurrency:
    def test_two_connections_opening_the_same_period_are_serialised_and_the_second_cannot_pass(self):
        """connection 1 holds the period lock inside its open (uncommitted) transaction; connection 2's open for the SAME period cannot succeed.
        It waits on the application lock (up to 10 s) and is then refused (50613); if connection 1 had committed it would be refused 50611."""
        c1, c2 = pipeline._sql_conn(), pipeline._sql_conn()
        res = {}
        try:
            r1 = new_run(c1, "2035-07")
            r2 = new_run(c2, "2035-07")
            # NOTE (2026-11-22): there used to be a `c2.commit()` here. It COMMITTED c2's run record (one orphan run.run row, period 2035-07) into the pilot DB.
            # c2's transaction must stay open and be rolled back in `finally`.
            open_run(c1, r1, "2035-07")                         # takes the applock + inserts RUNNING; NOT committed

            def second():
                t = time.time()
                try:
                    open_run(c2, r2, "2035-07")
                    res["ok"] = True
                except Exception as e:  # noqa: BLE001
                    res["err"] = str(e)
                res["waited"] = time.time() - t
            th = threading.Thread(target=second)
            th.start()
            th.join(timeout=60)
            assert not th.is_alive(), "the second open hung"
            assert "ok" not in res, "the second open must not succeed while the first holds the period"
            assert ("50613" in res["err"]) or ("50611" in res["err"]), res["err"][:300]
            assert res["waited"] >= 5, f"it should have WAITED on the lock first, waited {res['waited']:.1f}s"
        finally:
            for c in (c1, c2):
                try:
                    c.rollback()
                except Exception:  # noqa: BLE001
                    pass
                c.close()
