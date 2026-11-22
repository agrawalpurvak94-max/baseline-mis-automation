"""LIVE tests (NOT in the offline suite; need the pilot SQL Server). Run on demand:
    python -m pytest tests/live_services/mis_webhook_guard_sql_live.py -q

A DIRECT call of the WF-6 master (the n8n 'webhook' path: the temporary harness of tests/live_n8n/mis_wf6_live.py -> WF-6 -> the SQL node
'Create Master Run + Open WF-6') and a DIRECT call of WF-4 / WF-2 must not leave partial financial state.

How it is tested (and why): the statement under test is taken VERBATIM from the committed WF-6 workflow JSON (`node_batch`), with only the three n8n
expressions replaced by literals. Every test works in a transaction that is ALWAYS ROLLED BACK, on SYNTHETIC periods in 2031 (2032-01 is the one "next year" period; 2033-2034 are used by real-engine E2E runs), and applies the
repository's R__12 / R__15 / R__19 / R__23 INSIDE that transaction, so it passes whether or not they are applied to the pilot database yet and never
changes the pilot's procedures. A refusal inside a transaction is observed with TRY/CATCH (the transaction becomes uncommittable but stays readable),
which lets us count what the refused call has ALREADY persisted. 'Footprint' = every row, in every table of the run/calc/stg/ctl/out/ref schemas,
that belongs to the period (a `reporting_period` column) or to a run created for it (a `run_id` column).

Nothing is left behind: a fresh connection at the end of the module re-checks the synthetic periods.
"""
from __future__ import annotations

import json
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

RUN_FAMILY = {"run.run", "run.run_version_pin", "run.run_event"}          # what usp_run_create itself writes
WF6_JSON = os.path.join(ROOT, "n8n", "workflows", "MIS-WF-6 - Master Orchestrator.json")


# ----------------------------------------------------------------------------------------------------------------------
def _apply(c, *files):
    for f in files:
        text = open(os.path.join(os.environ.get("MIS_SQL_DIR", os.path.join(ROOT, "sql", "repeatable")), f), encoding="utf-8").read()   # MIS_SQL_DIR: mutation check against other SQL text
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
    """a connection whose transaction is ALWAYS rolled back, with this checkout's R__12/R__15/R__19/R__23 applied inside it"""
    if pipeline.sql_runs_in_progress():
        pytest.skip("a real MIS run is in progress on the pilot: not touching procedure definitions while it runs")
    c = pipeline._sql_conn()
    try:
        _apply(c, "R__12_mis_wf2_procs.sql", "R__15_mis_wf4_procs.sql", "R__19_mis_wf6_procs.sql", "R__23_mis_wf6_pl_inr_history_procs.sql")
        yield c
    finally:
        try:
            c.rollback()
        except Exception:  # noqa: BLE001
            pass
        c.close()


_TABLES: dict = {}


def _tables(c, col):
    if col not in _TABLES:
        _TABLES[col] = [r["t"] for r in q(c, "SELECT s.name + '.' + t.name AS t FROM sys.tables t JOIN sys.schemas s ON s.schema_id = t.schema_id "
                                             "JOIN sys.columns k ON k.object_id = t.object_id AND k.name = ? WHERE s.name IN ('run','calc','stg','ctl','out','ref') "
                                             "ORDER BY 1", col)]
    return _TABLES[col]


def footprint(c, period=None, run_ids=None):
    """{table: rows} for everything that belongs to `period` (column reporting_period / run.period_label) or to the runs created for it"""
    fp = {}
    if period is not None:
        for t in _tables(c, "reporting_period"):
            n = q(c, f"SELECT COUNT_BIG(*) AS n FROM {t} WHERE reporting_period = ?", period)[0]["n"]
            if n:
                fp[t] = fp.get(t, 0) + n
    ids = list(run_ids or [])
    if period is not None:
        ids += [r["run_id"] for r in q(c, "SELECT run_id FROM run.run WHERE period_label = ?", period)]
    ids = sorted(set(ids))
    if ids:
        marks = ",".join("?" * len(ids))
        for t in _tables(c, "run_id"):
            n = q(c, f"SELECT COUNT_BIG(*) AS n FROM {t} WHERE run_id IN ({marks})", *ids)[0]["n"]
            if n:
                fp[t] = fp.get(t, 0) + n
    return fp


def delta(after, before):
    return {t: after.get(t, 0) - before.get(t, 0) for t in set(after) | set(before) if after.get(t, 0) != before.get(t, 0)}


def new_run(c, period):
    return q(c, "DECLARE @r nvarchar(40); EXEC mis.usp_run_create @company_code=N'1000', @mode='TEST', @trigger_type='MANUAL', @period_label=?, "
                "@run_id_out=@r OUTPUT, @emit=0; SELECT @r AS run_id", period)[0]["run_id"]


def open_wf6(c, run, period):
    return q(c, "EXEC mis.usp_wf6_open @run_id=?, @reporting_period=?, @company_code=N'1000'", run, period)[0]


def open_wf4(c, run, period):
    return q(c, "EXEC mis.usp_wf4_open @run_id=?, @reporting_period=?, @raw_tb_source_sheet=N'RAW TB', @budget_source_sheet=N'Budget 26-27', @source_kind='FIXTURE'", run, period)[0]


def open_wf2(c, run, period):
    return q(c, "EXEC mis.usp_wf2_open @run_id=?, @reporting_period=?, @raw_tb_source_sheet=N'RAW TB', @source_kind='FIXTURE'", run, period)[0]


def publish_master(c, run):
    q(c, "UPDATE calc.wf6_result SET status='REVIEW', output_published=1 WHERE run_id=?", run)


def finish_wf4(c, run, line_value=100.0):
    q(c, "UPDATE calc.wf4_result SET status='PASS' WHERE run_id=?", run)
    q(c, "INSERT calc.wf4_pl_inr_result (run_id, line_key, actual_lakh, budget_lakh) VALUES (?, 'total_income', ?, 0)", run, line_value)


def history_runs(c, period):
    return sorted({r["run_id"] for r in q(c, "EXEC mis.usp_wf6_get_pl_inr_history @fy_start_period=?, @through_period=?", period, period)})


def node_batch(period, company="1000", mode="TEST"):
    """the EXACT statement of the committed WF-6 node 'Create Master Run + Open WF-6', n8n expressions replaced by literals"""
    w = json.load(open(WF6_JSON, encoding="utf-8"))
    qy = next(n for n in w["nodes"] if n["name"] == "Create Master Run + Open WF-6")["parameters"]["query"].lstrip("=")
    esc = lambda v: "NULL" if v is None else "N'" + str(v).replace("'", "''") + "'"
    qy = re.sub(r"N'\{\{[^}]*?json\.company_code.*?\}\}'", lambda m: esc(company), qy)
    qy = re.sub(r"N'\{\{[^}]*?json\.period.*?\}\}'", lambda m: esc(period), qy)
    qy = re.sub(r"\{\{\s*\$\('Load WF-6 Config'\)\.first\(\)\.json\.mode\s*\}\}", mode, qy)
    assert "{{" not in qy, qy
    return qy


def in_catch(c, batch):
    """run `batch`; return (error_number or None, error_message, run_id created by the batch). The transaction stays readable afterwards."""
    body = batch.replace("DECLARE @rid nvarchar(40);", "")
    cur = c.cursor()
    cur.execute("SET NOCOUNT ON; DECLARE @rid nvarchar(40); BEGIN TRY " + body + "; SELECT CAST(NULL AS int) AS err, CAST(NULL AS nvarchar(400)) AS msg, @rid AS rid; END TRY "
                "BEGIN CATCH SELECT ERROR_NUMBER() AS err, ERROR_MESSAGE() AS msg, @rid AS rid; END CATCH")
    while True:
        if cur.description and [d[0] for d in cur.description][:3] == ["err", "msg", "rid"]:
            r = cur.fetchone()
            return r[0], r[1], r[2]
        if not cur.nextset():
            raise AssertionError("no result from the guarded batch")


def batch_with_rid(period, company="1000"):
    return node_batch(period, company)


def refused_open(c, proc_call, params, expect_err):
    cur = c.cursor()
    cur.execute("SET NOCOUNT ON; BEGIN TRY " + proc_call + "; SELECT CAST(NULL AS int) AS err, CAST(NULL AS nvarchar(400)) AS msg; END TRY "
                "BEGIN CATCH SELECT ERROR_NUMBER() AS err, ERROR_MESSAGE() AS msg; END CATCH", params)
    while True:
        if cur.description and [d[0] for d in cur.description][:2] == ["err", "msg"]:
            r = cur.fetchone()
            assert r[0] == expect_err, f"expected {expect_err}, got {r[0]}: {r[1]}"
            return r[1]
        if not cur.nextset():
            raise AssertionError("no result")


# ======================================================================================================================
class TestTheNodeStatementIsTheRealOne:
    def test_the_extracted_batch_is_create_then_open_in_one_statement(self):
        b = node_batch("2031-04")
        assert b.index("usp_run_create") < b.index("usp_wf6_open") and "N'2031-04'" in b and "N'1000'" in b and "@mode = 'TEST'" in b

    def test_it_really_creates_and_opens_a_master_for_a_free_period(self, tx):
        err, msg, rid = in_catch(tx, batch_with_rid("2031-04"))
        assert err is None and rid
        assert q(tx, "SELECT status FROM calc.wf6_result WHERE run_id=?", rid)[0]["status"] == "RUNNING"


class TestA_DuplicatePeriod:
    """a direct WF-6 call (and a direct WF-4 / WF-2 call) for a period that already has a CURRENT report"""

    def _period_with_report(self, tx, period="2031-04"):
        assert footprint(tx, period) == {}, "synthetic period is not empty on this database - choose another"
        m = new_run(tx, period)
        open_wf6(tx, m, period)
        publish_master(tx, m)
        return m

    def test_the_exact_node_statement_is_refused_for_a_period_with_a_current_report(self, tx):
        self._period_with_report(tx)
        err, msg, rid = in_catch(tx, batch_with_rid("2031-04"))
        assert err == 50612 and "already exists" in msg and "supersede" in msg

    def test_what_the_create_step_persists_before_the_open_can_refuse_is_only_the_run_record_family(self, tx):
        """n8n runs usp_run_create and usp_wf6_open in ONE batch; create autocommits first. This is everything that therefore survives a refusal
        (usp_wf6_open itself refuses inside its own transaction, before any DML, and rolls back: see test_the_refusal_is_the_first_thing_open_does)"""
        self._period_with_report(tx)
        before = footprint(tx, "2031-04")
        rid = new_run(tx, "2031-04")
        d = delta(footprint(tx, "2031-04", [rid]), before)
        assert set(d) <= RUN_FAMILY and d.get("run.run") == 1, d          # no calc / stg / ctl / out / ref row of any kind
        assert q(tx, "SELECT COUNT(*) n FROM calc.wf4_result WHERE reporting_period='2031-04'")[0]["n"] == 0          # no WF-4 state at all
        assert q(tx, "SELECT COUNT(*) n FROM calc.wf2_result WHERE reporting_period='2031-04'")[0]["n"] == 0

    def test_the_refusal_is_the_first_thing_open_does(self):
        """structural: in usp_wf6_open the unknown-run check, the request validation and the period rule all precede the first DELETE / INSERT"""
        sql = open(os.path.join(os.environ.get("MIS_SQL_DIR", os.path.join(ROOT, "sql", "repeatable")), "R__19_mis_wf6_procs.sql"), encoding="utf-8").read()
        body = sql[sql.index("CREATE OR ALTER PROCEDURE mis.usp_wf6_open"):sql.index("CREATE OR ALTER PROCEDURE mis.usp_wf6_record_child")]
        first_dml = min(body.index("DELETE calc.wf6_review"), body.index("INSERT calc.wf6_result"))
        assert body.index("50610") < body.index("50615") < body.index("BEGIN TRAN") < body.index("fn_period_run_block(@reporting_period, @run_id)") < first_dml

    @pytest.mark.parametrize("opener,proc,table", [(open_wf4, "usp_wf4_open", "calc.wf4_result"), (open_wf2, "usp_wf2_open", "calc.wf2_result")])
    def test_a_direct_wf4_or_wf2_call_is_rejected_before_it_writes_anything(self, tx, opener, proc, table):
        self._period_with_report(tx)
        r = new_run(tx, "2031-04")                                   # the standalone workflow creates its own run first, as n8n does
        before = footprint(tx, "2031-04")
        if proc == "usp_wf4_open":
            msg = refused_open(tx, "EXEC mis.usp_wf4_open @run_id=?, @reporting_period=?, @raw_tb_source_sheet=N'RAW TB', @budget_source_sheet=N'Budget 26-27', @source_kind='FIXTURE'", (r, "2031-04"), 50614)
        else:
            msg = refused_open(tx, "EXEC mis.usp_wf2_open @run_id=?, @reporting_period=?, @raw_tb_source_sheet=N'RAW TB', @source_kind='FIXTURE'", (r, "2031-04"), 50614)
        assert "CURRENT_REPORT" in msg
        assert footprint(tx, "2031-04") == before                     # the refused open added NOTHING (not even a RUNNING result row)
        assert q(tx, f"SELECT COUNT(*) n FROM {table} WHERE run_id=?", r)[0]["n"] == 0


class TestB_SupersededReplacement:
    def test_the_replacement_is_accepted_and_only_it_feeds_the_history(self, tx):
        p = "2031-05"
        assert footprint(tx, p) == {}
        old4, oldm = new_run(tx, p), new_run(tx, p)
        open_wf4(tx, old4, p)                                          # allowed: no published report yet (this is also the child-of-a-running-master / pre-run path)
        finish_wf4(tx, old4, 100.0)
        open_wf6(tx, oldm, p)
        publish_master(tx, oldm)
        assert history_runs(tx, p) == [old4]
        # Finance supersedes the report (the real procedure, covering the master and its WF-4 run)
        q(tx, "EXEC mis.usp_run_supersede @job_id=?, @reporting_period=?, @action='SUPERSEDED', @reason=N'webhook guard test', @actor='t', @identity_basis='TEST', "
              "@job_state='review', @master_run_id=?, @run_ids=?", uuid.uuid4().hex, p, oldm, json.dumps([{"run_id": oldm, "role": "MASTER"}, {"run_id": old4, "role": "WF-4"}]))
        assert q(tx, "SELECT mis.fn_period_run_block(?, NULL) AS b", p)[0]["b"] is None
        # the replacement: WF-4 first (as the pre-run does), then the master - both ACCEPTED
        new4, newm = new_run(tx, p), new_run(tx, p)
        assert open_wf4(tx, new4, p)["open_action"] == "RUN"
        finish_wf4(tx, new4, 250.0)
        assert open_wf6(tx, newm, p)["open_action"] == "RUN"
        publish_master(tx, newm)
        assert history_runs(tx, p) == [new4]                           # ONLY the replacement contributes; the superseded run's figures are out
        assert q(tx, "SELECT COUNT(*) n FROM calc.wf4_result WHERE run_id=?", old4)[0]["n"] == 1      # ... and nothing of it was erased
        assert q(tx, "SELECT mis.fn_period_run_block(?, NULL) AS b", p)[0]["b"].startswith("CURRENT_REPORT")


def _lock_logic_applied():
    r = pipeline.sql_rows("SELECT CASE WHEN OBJECT_DEFINITION(OBJECT_ID(N'mis.usp_wf6_open')) LIKE N'%sp_getapplock%' THEN 1 ELSE 0 END AS a") if _SQL else [{"a": 0}]
    return bool(r and r[0]["a"])


@pytest.mark.skipif(_SQL and not _lock_logic_applied(), reason="the per-period lock (R__19) is not applied to the pilot database; a true two-connection test cannot use in-transaction DDL")
class TestC_Concurrency:
    def test_two_connections_for_the_same_period_only_one_can_open_and_nothing_partial_survives(self):
        """uses the pilot's APPLIED lock logic with NO in-transaction DDL (uncommitted DDL on usp_wf6_open would block the second connection on a schema lock)"""
        if pipeline.sql_runs_in_progress():
            pytest.skip("a real run is in progress")
        p = "2031-06"
        c1, c2 = pipeline._sql_conn(), pipeline._sql_conn()
        res, th = {}, None
        try:
            r1 = new_run(c1, p)
            r2 = new_run(c2, p)                                         # NOT committed: it only exists inside c2's transaction
            open_wf6(c1, r1, p)                                         # c1 holds the period lock + a RUNNING master, uncommitted

            def second():
                t = time.time()
                try:
                    open_wf6(c2, r2, p)
                    res["ok"] = True
                except Exception as e:  # noqa: BLE001
                    res["err"] = str(e)
                res["waited"] = time.time() - t
            th = threading.Thread(target=second)
            th.start()
            th.join(timeout=60)
            assert not th.is_alive(), "the second open hung"
            assert "ok" not in res and ("50613" in res["err"] or "50611" in res["err"]), res
            assert res["waited"] >= 5, res
            assert q(c1, "SELECT COUNT(*) n FROM calc.wf6_result WHERE reporting_period=? AND status='RUNNING'", p)[0]["n"] == 1     # exactly one active master
        finally:
            if th is not None and th.is_alive():
                th.join(timeout=120)                                     # never close a connection under a running query
            for c in (c1, c2):
                try:
                    c.rollback()
                except Exception:  # noqa: BLE001
                    pass
                c.close()
        fresh = pipeline._sql_conn()
        try:
            assert footprint(fresh, p) == {}                            # nothing partial or duplicate survives (everything was rolled back)
        finally:
            fresh.close()


class TestD_InvalidRequests:
    @pytest.mark.parametrize("period", [None, "", "abc", "2031-13", "2031-00", "203304", "2031-4", "2031-04 ", "x033-04", "2033/04", "2031-04-01"])
    def test_an_invalid_period_is_refused_before_any_master_exists(self, tx, period):
        err, msg, rid = in_catch(tx, batch_with_rid(period))
        assert err == 50615, (period, err, msg)
        assert "YYYY-MM" in msg

    @pytest.mark.parametrize("period", [None, "", "abc", "2031-13", "2031-00", "2031-04 "])
    def test_an_invalid_request_creates_no_financial_state(self, tx, period):
        """the create step is the only thing that runs before the refusal; measure exactly that, then confirm the open refuses it"""
        rid = new_run(tx, period)
        d = footprint(tx, None, [rid])
        assert set(d) <= RUN_FAMILY, d
        assert q(tx, "SELECT COUNT(*) n FROM calc.wf6_result WHERE run_id=?", rid)[0]["n"] == 0
        refused_open(tx, "EXEC mis.usp_wf6_open @run_id=?, @reporting_period=?, @company_code=N'1000'", (rid, period), 50615)

    @pytest.mark.parametrize("company", [None, "", "   "])
    def test_a_missing_company_is_refused_and_no_master_is_opened(self, tx, company):
        err, msg, rid = in_catch(tx, batch_with_rid("2031-04", company))
        assert err is not None, "a request without a company must not open a master"
        assert q(tx, "SELECT COUNT(*) n FROM calc.wf6_result WHERE reporting_period='2031-04'")[0]["n"] == 0
        assert {t: n for t, n in footprint(tx, "2031-04").items() if t not in RUN_FAMILY} == {}

    def test_a_valid_period_is_still_accepted(self, tx):
        for p in ("2031-04", "2031-12", "2032-01"):
            err, _, rid = in_catch(tx, batch_with_rid(p))
            assert err is None and q(tx, "SELECT status FROM calc.wf6_result WHERE run_id=?", rid)[0]["status"] == "RUNNING"


class TestE_FailureAndRetry:
    def test_a_failed_master_does_not_block_and_the_retry_is_clean(self, tx):
        p = "2031-07"
        m1 = new_run(tx, p)
        open_wf6(tx, m1, p)
        q(tx, "UPDATE calc.wf6_result SET status='FAIL' WHERE run_id=?", m1)         # what usp_wf6_finish records for a failed run
        assert q(tx, "SELECT mis.fn_period_run_block(?, NULL) AS b", p)[0]["b"] is None
        m2 = new_run(tx, p)                                                          # the retry, through the same mechanism
        assert open_wf6(tx, m2, p)["open_action"] == "RUN"
        assert open_wf6(tx, m2, p)["open_action"] == "RUN"                           # re-opening the SAME retry run is idempotent
        rows = q(tx, "SELECT run_id, status FROM calc.wf6_result WHERE reporting_period=? ORDER BY started_utc", p)
        assert [(r["status"]) for r in rows] == ["FAIL", "RUNNING"] and len(rows) == 2          # no duplicate, no third row
        assert q(tx, "SELECT COUNT(*) n FROM calc.wf6_result WHERE reporting_period=? AND status='RUNNING'", p)[0]["n"] == 1

    def test_a_failed_standalone_wf4_run_can_be_retried(self, tx):
        p = "2031-07"
        a = new_run(tx, p)
        open_wf4(tx, a, p)
        q(tx, "UPDATE calc.wf4_result SET status='FAIL' WHERE run_id=?", a)
        b = new_run(tx, p)
        assert open_wf4(tx, b, p)["open_action"] == "RUN"
        assert open_wf4(tx, a, p)["open_action"] == "ALREADY_COMPLETED"             # the finished (failed) run is returned, never reopened
        assert q(tx, "SELECT COUNT(*) n FROM calc.wf4_result WHERE reporting_period=?", p)[0]["n"] == 2


class TestChildOfARunningMasterIsNotRefused:
    def test_wf2_and_wf4_children_open_while_their_own_master_runs_and_are_refused_once_it_is_published(self, tx):
        p = "2031-08"
        m = new_run(tx, p)
        open_wf6(tx, m, p)                                                            # master RUNNING, no published report yet
        c4, c2_ = new_run(tx, p), new_run(tx, p)
        assert open_wf4(tx, c4, p)["open_action"] == "RUN"                            # the child path of a normal run
        assert open_wf2(tx, c2_, p)["open_action"] == "RUN"
        publish_master(tx, m)
        late = new_run(tx, p)
        refused_open(tx, "EXEC mis.usp_wf4_open @run_id=?, @reporting_period=?, @raw_tb_source_sheet=N'RAW TB', @budget_source_sheet=N'Budget 26-27', @source_kind='FIXTURE'", (late, p), 50614)


class TestSimultaneousPreRuns:
    """The engine runs WF-4 once on its own (the 'pre-run', to stage its output for WF-5) BEFORE the master opens, so two submissions of the
    same period that start together can both pass the pre-flight check and both pre-run. What that can and cannot do to the report is pinned
    here: the history proc orders by run.created_utc, and the master's OWN WF-4 child is created after the master opens - i.e. after every
    pre-run that passed the check - so it is always the newest run and the only history source. (Measured, not assumed.)"""

    def test_two_pre_runs_started_together_are_both_accepted_but_only_the_masters_own_wf4_feeds_the_history(self, tx):
        p = "2031-11"
        x = new_run(tx, p); time.sleep(0.02)
        y = new_run(tx, p); time.sleep(0.02)                                          # the 'same second' pre-run of the second submission
        assert open_wf4(tx, x, p)["open_action"] == "RUN"                             # no master and no report yet: nothing to refuse (by design)
        assert open_wf4(tx, y, p)["open_action"] == "RUN"
        finish_wf4(tx, x, 100.0)
        finish_wf4(tx, y, 999.0)
        m = new_run(tx, p); time.sleep(0.02)
        open_wf6(tx, m, p)                                                            # the first master opens; the second one will be refused (TestC)
        c = new_run(tx, p)                                                            # the master's own WF-4 child, created after the master opened
        assert open_wf4(tx, c, p)["open_action"] == "RUN"                             # a child of a RUNNING master is never refused
        finish_wf4(tx, c, 150.0)
        publish_master(tx, m)
        assert history_runs(tx, p) == [c]                                             # neither stray pre-run displaces the report's own WF-4 run
        assert q(tx, "SELECT COUNT(*) n FROM calc.wf4_result WHERE run_id IN (?, ?)", x, y)[0]["n"] == 2   # the pre-runs are ordinary completed runs: nothing erased


class TestProcedureCreationOrder:
    def test_the_open_procedures_can_be_created_before_the_guard_function_exists(self):
        """a FRESH database applies R__12/R__15 BEFORE R__19 (name order): creating them must not depend on the function already existing"""
        c = pipeline._sql_conn()
        try:
            c.cursor().execute("DROP FUNCTION mis.fn_period_run_block")           # inside the transaction only; rolled back below
            _apply(c, "R__12_mis_wf2_procs.sql", "R__15_mis_wf4_procs.sql")        # must not raise
            _apply(c, "R__19_mis_wf6_procs.sql")
            assert q(c, "SELECT OBJECT_ID('mis.fn_period_run_block') AS o")[0]["o"] is not None
        finally:
            c.rollback()
            c.close()
        c = pipeline._sql_conn()
        try:
            assert q(c, "SELECT OBJECT_ID('mis.fn_period_run_block') AS o")[0]["o"] is not None      # the pilot's function is still there
        finally:
            c.close()


def test_nothing_was_left_behind_by_this_module():
    c = pipeline._sql_conn()
    try:
        for p in ("2031-04", "2031-05", "2031-06", "2031-07", "2031-08", "2031-12", "2032-01"):
            assert footprint(c, p) == {}, p
    finally:
        c.close()
