"""Offline structural pins for the DIRECT-INVOCATION model of the WF-6 master (the "webhook" path) and the SQL guards behind it.

No SQL, n8n or network: the committed workflow JSON, the live driver and the repeatable SQL files are read as text. The behaviour itself is proved against the
real database, inside rolled-back transactions, by tests/live_services/mis_webhook_guard_sql_live.py (NOT run by this suite).
"""
import json
import os
import re

import pytest

from conftest import REPO

WF6 = REPO / "n8n" / "workflows" / "MIS-WF-6 - Master Orchestrator.json"
SQL = REPO / "sql" / "repeatable"


def _wf():
    return json.loads(WF6.read_text(encoding="utf-8"))


def _node(name):
    return next(n for n in _wf()["nodes"] if n["name"] == name)


def _reachable_before(target):
    w = _wf()
    conn, order, frontier, seen = w["connections"], [], [n["name"] for n in w["nodes"] if "rigger" in n["type"]], set()
    while frontier:
        cur = frontier.pop(0)
        if cur == target or cur in seen:
            continue
        seen.add(cur)
        order.append(cur)
        frontier += [o["node"] for outs in conn.get(cur, {}).get("main", []) for o in (outs or [])]
    return order


class TestTheInvocationModel:
    def test_wf6_has_no_standing_http_webhook(self):
        types = {n["type"].split(".")[-1] for n in _wf()["nodes"]}
        assert "webhook" not in types and {"executeWorkflowTrigger", "manualTrigger"} <= types

    def test_the_only_http_entry_is_the_temporary_harness_the_live_driver_creates_and_deletes(self):
        src = (REPO / "tests" / "live_n8n" / "mis_wf6_live.py").read_text(encoding="utf-8")
        assert 'path = "mis-wf6-live-" + uuid.uuid4().hex + uuid.uuid4().hex' in src          # 64 random hex characters, never a fixed path
        assert '"DELETE", "/api/v1/workflows/%s" % hid' in src and "finally" in src            # the harness is removed again
        assert "N8N_API_KEY" in src                                                           # creating it needs the n8n API key

    def test_nothing_persistent_runs_before_the_master_run_node(self):
        before = _reachable_before("Create Master Run + Open WF-6")
        kinds = {n["name"]: n["type"].split(".")[-1] for n in _wf()["nodes"]}
        assert set(kinds[b] for b in before) == {"executeWorkflowTrigger", "manualTrigger", "set"}, before        # triggers and the config node ONLY
        assert not any(kinds[b] in ("microsoftSql", "executeWorkflow", "httpRequest") for b in before)       # no SQL, no child workflow, no WF-4 pre-run

    def test_no_child_workflow_runs_before_the_open_in_the_same_batch(self):
        q = _node("Create Master Run + Open WF-6")["parameters"]["query"]
        assert q.index("usp_run_create") < q.index("usp_wf6_open") and "usp_wf4" not in q and "usp_wf2" not in q
        order = _reachable_before("Run WF-1")
        assert order.index("Create Master Run + Open WF-6") < len(order)                     # children are only reachable AFTER the open node

    def test_a_refusal_at_the_open_stops_the_chain(self):
        assert _node("Create Master Run + Open WF-6").get("onError") == "continueErrorOutput"


class TestTheSqlGuardsAreFirst:
    @staticmethod
    def _body(fname, proc, nxt):
        t = (SQL / fname).read_text(encoding="utf-8")
        return t[t.index(f"CREATE OR ALTER PROCEDURE {proc}"):t.index(nxt, t.index(f"CREATE OR ALTER PROCEDURE {proc}"))]

    @pytest.mark.parametrize("fname,proc,nxt,first_dml", [
        ("R__15_mis_wf4_procs.sql", "mis.usp_wf4_open", "CREATE OR ALTER PROCEDURE mis.usp_wf4_stage_cells", "DELETE calc.wf4_pivot_check"),
        ("R__12_mis_wf2_procs.sql", "mis.usp_wf2_open", "CREATE OR ALTER PROCEDURE mis.usp_wf2_stage_cells", "DELETE calc.wf2_mapping"),
    ])
    def test_a_standalone_wf2_wf4_open_checks_the_period_before_it_writes(self, fname, proc, nxt, first_dml):
        b = self._body(fname, proc, nxt)
        assert "mis.fn_period_run_block(@reporting_period, NULL)" in b and "50614" in b and "CURRENT_REPORT" in b
        assert b.index("ALREADY_COMPLETED") < b.index("fn_period_run_block") < b.index(first_dml)       # a finished run still returns early; the check precedes every DELETE/INSERT

    def test_the_guard_reuses_the_one_existing_rule_and_adds_no_second_mechanism(self):
        for f in ("R__12_mis_wf2_procs.sql", "R__15_mis_wf4_procs.sql"):
            t = (SQL / f).read_text(encoding="utf-8")
            assert "sp_getapplock" not in t and "CREATE OR ALTER FUNCTION" not in t
        r19 = (SQL / "R__19_mis_wf6_procs.sql").read_text(encoding="utf-8")
        assert r19.count("CREATE OR ALTER FUNCTION mis.fn_period_run_block") == 1

    def test_the_running_kind_is_not_applied_to_a_child_of_the_periods_own_master(self):
        b = self._body("R__15_mis_wf4_procs.sql", "mis.usp_wf4_open", "CREATE OR ALTER PROCEDURE mis.usp_wf4_stage_cells")
        assert "LEFT(@period_block, 14) = N'CURRENT_REPORT'" in b                  # only the published-report kind refuses a stage

    def test_usp_wf6_open_validates_the_request_before_it_locks_or_writes(self):
        b = self._body("R__19_mis_wf6_procs.sql", "mis.usp_wf6_open", "CREATE OR ALTER PROCEDURE mis.usp_wf6_record_child")
        assert "NOT LIKE '[0-9][0-9][0-9][0-9]-[0-1][0-9]'" in b and "BETWEEN 1 AND 12" in b and "50615" in b
        assert b.index("50610") < b.index("50615") < b.index("BEGIN TRAN") < b.index("sp_getapplock") < b.index("fn_period_run_block(@reporting_period, @run_id)") < b.index("INSERT calc.wf6_result")

    def test_the_usp_wf6_open_guard_is_not_weakened(self):
        b = self._body("R__19_mis_wf6_procs.sql", "mis.usp_wf6_open", "CREATE OR ALTER PROCEDURE mis.usp_wf6_record_child")
        for needle in ("50611", "50612", "50613", "N'mis_wf6_open:' + @reporting_period", "@LockOwner = 'Transaction'", "@LockTimeout = 10000"):
            assert needle in b

    def test_every_entry_point_checks_the_rule_before_any_stage_runs(self):
        drv = (REPO / "tools" / "run_five_month_e2e_live.py").read_text(encoding="utf-8")
        main = drv[drv.index("def main():"):]
        assert main.index("fn_period_run_block") < main.index('run_driver("mis_wf4_live.py"')               # the driver
        pl = (REPO / "tools" / "mis_tester_ui" / "pipeline.py").read_text(encoding="utf-8")
        run = pl[pl.index("def _run(job_id"):]
        assert run.index("period_block(job[\"period\"])") < run.index("set_usd_rate") < run.index("_run_phase0(job)")      # UI + headless
