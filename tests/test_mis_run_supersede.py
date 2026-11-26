"""Offline tests for Finance-controlled DELETE / SUPERSEDE of a MIS run (2026-11-20): tools/mis_tester_ui/run_lifecycle.py, the pipeline's
one-active-run-per-period rule, replacement linking, and the Run History routes.

NO database, n8n or network: `FakeSql` replaces pipeline.sql_rows / sql_call, and n8n's running-execution count is a stub. The stored procedures
themselves (append-only, refusals, history exclusion) are proven against the real database in tests/live_services/mis_run_lifecycle_sql_live.py,
which this suite does NOT run - nothing here claims it.
"""
from __future__ import annotations

import json
import os
import sys
import uuid

import pytest

from conftest import REPO

sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "tools" / "mis_tester_ui"))
sys.path.insert(0, str(REPO / "services" / "mis_workbook_builder"))

import pipeline  # noqa: E402
import run_lifecycle as lc  # noqa: E402

NOW = "2026-11-20T09:00:00Z"


class FakeSql:
    def __init__(self):
        self.calls, self.masters, self.superseded, self.links = [], {}, {}, []
        self.down = False

    def sql_rows(self, sql, params=()):
        if self.down:
            raise RuntimeError("SQL down")
        if "FROM calc.wf6_result WHERE run_id" in sql:
            m = self.masters.get(params[0])
            return [m] if m else []
        if "usp_run_supersession_list" in sql:
            return [{"supersession_id": 1, "job_id": k, "reporting_period": v["period"], "action": v["action"], "reason": v["reason"],
                     "job_state": v["state"], "master_run_id": None, "output_file": None, "output_sha256": None, "actor": v["actor"],
                     "identity_basis": v["basis"], "action_utc": "2026-11-20 09:00:00", "n8n_check": "x"}
                    for k, v in self.superseded.items() if v["period"] == params[0]]
        if "OBJECT_DEFINITION" in sql:
            return [{"active": 0}]
        raise AssertionError("unexpected SQL in an offline test: " + sql)

    def sql_call(self, sql, params=()):
        if self.down:
            raise RuntimeError("SQL down")
        self.calls.append((sql.split()[1], params))
        if "usp_run_supersede" in sql:
            job_id, period, action, reason, actor, basis, state, mode, master, ofile, osha, n8n, runs, force, force_note = params
            if job_id in self.superseded:
                raise RuntimeError("mis.usp_run_supersede: this submission has already been deleted or superseded. [50985]")
            self.superseded[job_id] = {"period": period, "action": action, "reason": reason, "actor": actor, "basis": basis, "state": state}
            return [{"supersession_id": 1, "run_id": r["run_id"], "role": r["role"], "n8n_execution_id": "7" + str(i)}
                    for i, r in enumerate(json.loads(runs))] or [{"supersession_id": 1, "run_id": "none", "role": "x", "n8n_execution_id": None}]
        if "usp_run_replacement_link" in sql:
            self.links.append(params)
            return []
        raise AssertionError(sql)


@pytest.fixture
def env(run_dir, monkeypatch):
    base = run_dir / ("rs_" + uuid.uuid4().hex[:10])
    (base / "results").mkdir(parents=True)
    monkeypatch.setitem(pipeline.CFG, "results_dir", str(base / "results"))
    fake = FakeSql()
    monkeypatch.setattr(pipeline, "sql_rows", fake.sql_rows)
    monkeypatch.setattr(pipeline, "sql_call", fake.sql_call)
    monkeypatch.setattr(pipeline, "n8n_running_count", lambda: 0)
    monkeypatch.setattr(pipeline, "services_check", lambda: [])
    pipeline._ACTIVE["job_id"] = None
    fake.results = base / "results"
    yield fake
    pipeline._ACTIVE["job_id"] = None


def mk(env, period="2026-11", state="review", created="2026-11-20T08:00:00Z", master="MED-MIS-1", finished=None, mode="direct", **extra):
    jid = uuid.uuid4().hex
    out_file = f"MIS_FINAL_REPORT_{jid[:6]}.xlsx"
    job = {"job_id": jid, "mode": mode, "mode_label": "Direct RAW TB Processing", "period": period, "state": state, "created_utc": created,
           "fingerprint": "fp-" + jid, "inputs": [{"role": "raw_tb", "label": "RAW TB", "original_name": "RAW.xlsx", "stored_path": "p", "sha256": "ab" * 32, "bytes": 2048}],
           "validation": {"errors": [], "warnings": [], "info": [], "checks": []}, "stages": {}, "log": [],
           "lineage": {"master_run_id": master, "wf4_prestage_run_id": "WF4-PRE", "wf0_run_id": None,
                       "children": [{"workflow": "WF-1", "run_id": "C1", "status": "PASS", "verdict": "PASS"},
                                    {"workflow": "WF-4", "run_id": "C4", "status": "PASS", "verdict": "PASS"}]},
           "result": ({"run_id": master, "status": "REVIEW", "output_file": out_file, "output_sha256": "cd" * 32} if state in ("completed", "review") else None),
           "error": None, "started_utc": "2026-11-20T08:00:00Z", "finished_utc": finished or "2026-11-20T08:20:00Z", **extra}
    d = env.results / jid
    d.mkdir()
    (d / "job.json").write_text(json.dumps(job), encoding="utf-8")
    (d / out_file).write_bytes(b"xlsx-bytes")
    return jid


def do(job_id, action="SUPERSEDED", reason="Wrong Manual Entries were used", confirmed=True):
    return lc.supersede(job_id, action, reason, confirmed)


# ----------------------------------------------------------------------------------------------------------------------
class TestWhoCanBeSuperseded:
    @pytest.mark.parametrize("state", ["completed", "review", "failed", "interrupted"])
    def test_finished_runs_are_eligible(self, env, state):
        assert lc.eligibility(pipeline.load_job(mk(env, state=state)))[0]

    def test_a_run_that_is_actively_processing_cannot_be_deleted(self, env):
        j = pipeline.load_job(mk(env, state="running"))
        ok, why = lc.eligibility(j)
        assert not ok and "actively processing" in why
        with pytest.raises(lc.LifecycleError, match="actively processing"):
            do(j["job_id"])
        assert not env.calls and not env.superseded                                    # nothing recorded anywhere

    def test_the_run_the_application_is_executing_right_now_is_refused_even_if_its_file_says_otherwise(self, env):
        jid = mk(env, state="review")
        pipeline._ACTIVE["job_id"] = jid
        with pytest.raises(lc.LifecycleError, match="actively processing"):
            do(jid)

    @pytest.mark.parametrize("state", ["ready", "invalid", "validating"])
    def test_a_submission_that_never_ran_is_not_a_run_to_delete(self, env, state):
        ok, why = lc.eligibility(pipeline.load_job(mk(env, state=state)))
        assert not ok and "Only a finished run" in why

    def test_a_run_cannot_be_superseded_twice(self, env):
        jid = mk(env)
        do(jid)
        with pytest.raises(lc.LifecycleError, match="already been deleted or superseded"):
            do(jid)
        assert len(env.superseded) == 1

    def test_an_unknown_submission_is_refused(self, env):
        with pytest.raises(lc.LifecycleError, match="Unknown"):
            do("0" * 32)


class TestFinanceMustConfirmAndGiveAReason:
    @pytest.mark.parametrize("reason", ["", "   ", "no", "abcd"])
    def test_a_missing_or_trivial_reason_is_refused_and_nothing_changes(self, env, reason):
        jid = mk(env)
        with pytest.raises(lc.LifecycleError, match="reason is required"):
            do(jid, reason=reason)
        assert not env.calls and "supersession" not in pipeline.load_job(jid)

    def test_a_reason_that_is_too_long_is_refused(self, env):
        with pytest.raises(lc.LifecycleError, match="too long"):
            do(mk(env), reason="x" * 1001)

    def test_confirmation_is_required(self, env):
        jid = mk(env)
        with pytest.raises(lc.LifecycleError, match="confirmation"):
            do(jid, confirmed=False)
        assert not env.calls

    def test_the_action_must_be_one_of_the_two(self, env):
        with pytest.raises(lc.LifecycleError, match="Superseded"):
            do(mk(env), action="ERASE")

    def test_whitespace_in_a_reason_is_normalised_not_stored_raw(self, env):
        jid = mk(env)
        do(jid, reason="  Wrong   Manual\n Entries   ")
        assert pipeline.load_job(jid)["supersession"]["reason"] == "Wrong Manual Entries"


class TestAuditHistoryIsPreserved:
    def test_every_original_field_of_the_submission_is_unchanged(self, env):
        jid = mk(env)
        before = pipeline.load_job(jid)
        do(jid)
        after = pipeline.load_job(jid)
        for k, v in before.items():
            if k != "log":
                assert after[k] == v, k                              # state, period, inputs, lineage, result, timestamps: all untouched
        assert after["state"] == "review" and after["created_utc"] == before["created_utc"]
        assert after["log"][:len(before["log"])] == before["log"]    # the log is only ever appended to

    def test_the_decision_records_who_when_why_and_that_nothing_was_deleted(self, env):
        jid = mk(env)
        rec = do(jid, "DELETED", "Duplicate of a later run")
        s = pipeline.load_job(jid)["supersession"]
        who, basis = pipeline.actor()
        assert (s["action"], s["reason"], s["actor"], s["identity_basis"]) == ("DELETED", "Duplicate of a later run", who, basis)
        assert s["action_utc"].endswith("Z") and s["files_retained"] is True and rec["supersession_id"] == 1

    def test_the_input_file_references_and_the_published_workbook_are_kept(self, env):
        jid = mk(env)
        res = pipeline.load_job(jid)["result"]
        do(jid)
        d = env.results / jid
        assert (d / res["output_file"]).read_bytes() == b"xlsx-bytes"               # the workbook file is NOT removed
        assert pipeline.load_job(jid)["inputs"][0]["sha256"] == "ab" * 32          # and the input file reference is intact
        assert json.loads((d / "supersession.json").read_text(encoding="utf-8"))["reason"] == "Wrong Manual Entries were used"

    def test_nothing_is_ever_deleted_from_the_run_folder(self, env):
        jid = mk(env)
        before = sorted(p.name for p in (env.results / jid).iterdir())
        do(jid)
        after = sorted(p.name for p in (env.results / jid).iterdir())
        assert set(before) <= set(after) and set(after) - set(before) == {"supersession.json"}

    def test_the_sql_decision_names_every_run_the_submission_produced(self, env):
        jid = mk(env)
        do(jid)
        params = next(p for n, p in env.calls if n == "mis.usp_run_supersede")
        runs = {r["run_id"]: r["role"] for r in json.loads(params[12])}
        assert runs == {"MED-MIS-1": "MASTER", "WF4-PRE": "WF4_PRESTAGE", "C1": "WF-1", "C4": "WF-4"}
        assert params[0] == jid and params[1] == "2026-11" and params[2] == "SUPERSEDED"
        assert params[10] == "cd" * 32                                              # the workbook's SHA-256 is on the decision row

    def test_the_n8n_execution_ids_sql_holds_are_returned_for_the_audit_trail(self, env):
        rec = do(mk(env))
        assert {r["run_id"]: r["n8n_execution_id"] for r in rec["sql_runs"]}["MED-MIS-1"] is not None

    def test_manual_entries_sets_are_never_touched(self, env):
        do(mk(env))
        assert all("manual_input" not in n and "manual" not in n for n, _ in env.calls)        # no Manual Entries procedure is called at all

    def test_sql_is_written_first_so_a_sql_failure_leaves_the_submission_untouched(self, env):
        jid = mk(env)
        env.down = True
        with pytest.raises(lc.LifecycleError, match="Nothing was changed"):
            do(jid)
        assert "supersession" not in pipeline.load_job(jid) and not (env.results / jid / "supersession.json").exists()

    def test_if_sql_already_holds_the_decision_the_submission_record_is_brought_in_line(self, env):
        jid = mk(env)
        env.superseded[jid] = {"period": "2026-11", "action": "SUPERSEDED", "reason": "Recorded earlier", "actor": "someone", "basis": "b", "state": "review"}
        with pytest.raises(lc.LifecycleError, match="brought in line"):
            do(jid)
        assert pipeline.load_job(jid)["supersession"]["reconciled_from_sql"] is True


class TestFailedAndPartiallyCompletedRunsAreHandledSafely:
    def test_a_failed_run_with_no_sql_rows_can_be_superseded(self, env):
        jid = mk(env, state="failed", master=None)
        env.masters = {}
        rec = do(jid, reason="Failed on the wrong RAW TB")
        assert "no SQL master" in rec["checked"] and rec["sql_runs"]

    def test_a_failed_run_whose_sql_master_is_still_running_is_refused(self, env):
        jid = mk(env, state="failed", master="M-RUN")
        env.masters["M-RUN"] = {"status": "RUNNING", "age_min": 4}
        with pytest.raises(lc.LifecycleError, match="still shows this run's WF-6 master"):
            do(jid)
        assert not env.superseded

    def test_a_stuck_master_can_be_forced_through_by_finance(self, env):
        jid = mk(env, state="failed", master="M-RUN")
        env.masters["M-RUN"] = {"status": "RUNNING", "age_min": 4}
        rec = lc.supersede(jid, "SUPERSEDED", "Wrong RAW TB", True, force=True, force_note="Checked n8n executions list, nothing running.")
        assert rec["action"] == "SUPERSEDED" and rec["force_override"] is True
        assert "FORCE OVERRIDE" in rec["checked"]

    def test_forcing_without_a_note_is_refused_and_nothing_changes(self, env):
        jid = mk(env, state="failed", master="M-RUN")
        env.masters["M-RUN"] = {"status": "RUNNING", "age_min": 4}
        with pytest.raises(lc.LifecycleError, match="its own note"):
            lc.supersede(jid, "SUPERSEDED", "Wrong RAW TB", True, force=True, force_note="")
        assert not env.superseded

    def test_force_is_recorded_in_sql_as_a_distinct_flag_not_silently_merged_into_the_reason(self, env):
        jid = mk(env, state="failed", master="M-RUN")
        env.masters["M-RUN"] = {"status": "RUNNING", "age_min": 4}
        lc.supersede(jid, "SUPERSEDED", "Wrong RAW TB", True, force=True, force_note="Checked n8n, idle.")
        params = next(p for n, p in env.calls if n == "mis.usp_run_supersede")
        assert params[13] == 1 and params[14] == "Checked n8n, idle."

    def test_an_old_running_master_is_an_abandoned_attempt_and_does_not_block(self, env):
        jid = mk(env, state="failed", master="M-OLD", finished="2026-11-19T08:00:00Z")
        env.masters["M-OLD"] = {"status": "RUNNING", "age_min": 5000}
        assert do(jid)["action"] == "SUPERSEDED"

    def test_a_just_ended_run_is_refused_while_n8n_still_has_executions_running(self, env, monkeypatch):
        import datetime
        recent = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
        jid = mk(env, state="interrupted", master=None, finished=recent)
        monkeypatch.setattr(pipeline, "n8n_running_count", lambda: 2)
        with pytest.raises(lc.LifecycleError, match="n8n reports 2 execution"):
            do(jid)

    def test_n8n_idle_is_recorded_as_evidence(self, env, monkeypatch):
        import datetime
        recent = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
        jid = mk(env, state="interrupted", master=None, finished=recent)
        assert "n8n running executions: none" in do(jid)["checked"]

    def test_sql_unreachable_means_it_cannot_be_confirmed_the_run_stopped(self, env):
        jid = mk(env, state="failed", master="M-1")
        env.down = True
        with pytest.raises(lc.LifecycleError, match="could not be reached"):
            do(jid)

    def test_the_module_has_no_way_to_delete_a_file_touch_n8n_or_run_destructive_sql(self):
        """structural guarantee (AST, not text): no network/process/file-removal imports or calls, and no SQL verb that removes or changes data"""
        import ast
        tree = ast.parse(open(os.path.join(str(REPO), "tools", "mis_tester_ui", "run_lifecycle.py"), encoding="utf-8").read())
        imported = {n.name.split(".")[0] for x in ast.walk(tree) if isinstance(x, ast.Import) for n in x.names}
        imported |= {x.module.split(".")[0] for x in ast.walk(tree) if isinstance(x, ast.ImportFrom) and x.module}
        assert imported <= {"__future__", "datetime", "json", "os", "re", "pipeline"}, imported         # no urllib / requests / shutil / subprocess
        calls = {x.func.attr for x in ast.walk(tree) if isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute)}
        assert not calls & {"remove", "unlink", "rmtree", "rmdir", "removedirs", "rename", "move", "truncate"}, calls
        import re
        strings = [c.value for c in ast.walk(tree) if isinstance(c, ast.Constant) and isinstance(c.value, str) and re.match(r"(EXEC\s+mis\.|SELECT\s)", c.value)]
        assert strings and not any(v in s.upper() for s in strings for v in ("DELETE", "UPDATE ", "DROP ", "TRUNCATE", "INSERT"))
        assert {s.split()[1] for s in strings if s.startswith("EXEC")} == {"mis.usp_run_supersede", "mis.usp_run_supersession_list"}


class TestOneActiveRunPerPeriod:
    def _ready(self, env, period="2026-11", fp="new-files"):
        jid = mk(env, period=period, state="ready", master=None, fingerprint=fp)
        j = pipeline.load_job(jid)
        j["validation"]["warnings"] = []
        return j

    def test_a_period_with_a_current_report_refuses_a_second_run(self, env):
        mk(env, state="review")
        msg = pipeline.can_start(self._ready(env), True)
        assert msg and "already exists" in msg and "delete or supersede" in msg

    def test_superseding_the_current_report_allows_a_replacement(self, env):
        jid = mk(env, state="review")
        assert pipeline.can_start(self._ready(env), True)
        do(jid)
        assert pipeline.can_start(self._ready(env), True) is None

    def test_a_failed_run_does_not_block_the_period(self, env):
        mk(env, state="failed")
        assert pipeline.can_start(self._ready(env), True) is None

    def test_another_period_is_unaffected(self, env):
        mk(env, period="2026-10", state="review")
        assert pipeline.can_start(self._ready(env, "2026-11"), True) is None

    def test_a_run_in_progress_for_the_same_period_blocks_a_second(self, env):
        mk(env, state="running", master=None)
        assert "already in progress" in pipeline.can_start(self._ready(env), True)

    def test_the_exact_same_files_can_be_rerun_once_the_earlier_run_is_superseded(self, env):
        """the old 'this exact submission already completed' rule must not trap a corrected rerun of the same files"""
        jid = mk(env, state="review", fingerprint="same")
        new = self._ready(env, fp="same")
        assert "already completed" in pipeline.can_start(new, True)
        do(jid)
        assert pipeline.can_start(new, True) is None

    def test_older_legacy_runs_of_a_period_do_not_each_need_superseding(self, env):
        """the newest finished run decides; older ones predate it (the pilot holds many historical runs per month)"""
        mk(env, state="review", created="2026-11-18T08:00:00Z")
        newest = mk(env, state="review", created="2026-11-19T08:00:00Z")
        do(newest)
        assert pipeline.can_start(self._ready(env), True) is None

    def test_only_the_newest_finished_run_is_the_current_report(self, env):
        old = mk(env, state="review", created="2026-11-18T08:00:00Z")
        new = mk(env, state="completed", created="2026-11-19T08:00:00Z")
        info = lc.annotate([pipeline.load_job(old), pipeline.load_job(new)])
        assert info[new]["label"] == "Current report" and info[old]["label"] == "Earlier run"


class TestReplacementRun:
    def test_a_replacement_must_be_for_the_same_period_and_a_superseded_run(self, env):
        jid = mk(env)
        assert "not been deleted or superseded" in lc.replacement_problem(jid, "2026-11")
        do(jid)
        assert lc.replacement_problem(jid, "2026-11") is None
        assert "same reporting period" in lc.replacement_problem(jid, "2026-12")
        assert "could not be found" in lc.replacement_problem("f" * 32, "2026-11")
        assert lc.replacement_problem(None, "2026-11") is None

    def test_starting_a_replacement_links_it_to_the_original_in_sql(self, env, monkeypatch):
        orig = mk(env)
        do(orig)
        rid = mk(env, state="ready", master=None, fingerprint="r", replaces=orig)
        monkeypatch.setattr(pipeline.threading, "Thread", lambda **k: type("T", (), {"start": lambda self: None})())
        assert pipeline.start(rid, True) is None
        assert env.links and env.links[0][0] == orig and env.links[0][1] == rid and env.links[0][2] == "STARTED"
        assert pipeline.load_job(rid)["replaces"] == orig                           # and the replacement's own record names it

    def test_a_sql_failure_recording_the_link_never_stops_the_run(self, env, monkeypatch):
        orig = mk(env)
        do(orig)
        rid = mk(env, state="ready", master=None, fingerprint="r2", replaces=orig)
        monkeypatch.setattr(pipeline.threading, "Thread", lambda **k: type("T", (), {"start": lambda self: None})())
        env.down = True
        assert pipeline.start(rid, True) is None                                    # started regardless
        assert any("could not be recorded in SQL" in l for l in pipeline.load_job(rid)["log"])


class TestEveryExecutionPathEnforcesThePeriodRule:
    """the headless runner (tools/run_ui_job_headless.py) calls pipeline._run DIRECTLY and bypasses start()/can_start: the rule must hold there too"""

    @pytest.fixture
    def spies(self, env, monkeypatch):
        seen = {"process": [], "rate": []}
        monkeypatch.setattr(pipeline, "run_process", lambda *a, **k: seen["process"].append(a) or (0, ""))
        monkeypatch.setattr(pipeline, "set_usd_rate", lambda r: seen["rate"].append(r))
        monkeypatch.setattr(pipeline, "current_usd_rate", lambda: "93")
        monkeypatch.setattr(pipeline, "frozen_usd_rate", lambda p: None)
        return seen

    def test_a_direct_call_of_run_is_refused_before_anything_is_created_changed_or_run(self, env, spies, monkeypatch):
        monkeypatch.setattr(pipeline, "period_block", lambda p: "a report for 2026-11 already exists (MED-MIS-1). Delete or supersede it first.")
        jid = mk(env, state="running", master=None)
        pipeline._ACTIVE["job_id"] = jid
        pipeline._run(jid)                                                         # exactly what the headless runner does
        j = pipeline.load_job(jid)
        assert j["state"] == "failed" and j["error"]["phase"] == "prepare" and "already exists" in j["error"]["message"]
        assert spies["process"] == [] and spies["rate"] == []                       # no WF-0 / WF-4 / WF-6 driver, no USD rate written
        assert pipeline.active_job_id() is None                                    # and the application is free again

    def test_the_period_check_is_the_first_thing_run_does(self, env, spies, monkeypatch):
        order = []
        monkeypatch.setattr(pipeline, "period_block", lambda p: order.append("block") or "blocked")
        monkeypatch.setattr(pipeline, "current_usd_rate", lambda: order.append("rate") or "93")
        jid = mk(env, state="running", master=None)
        pipeline._run(jid)
        assert order == ["block"]

    def test_it_fails_closed_when_sql_cannot_be_asked(self, env, spies):
        env.down = True
        msg = pipeline.period_block("2026-11")
        assert msg and "could not be asked" in msg
        jid = mk(env, state="running", master=None)
        pipeline._run(jid)
        assert pipeline.load_job(jid)["state"] == "failed" and spies["process"] == []

    def test_the_message_is_for_finance_without_the_internal_kind_prefix(self, env, monkeypatch):
        monkeypatch.setattr(pipeline, "sql_rows", lambda sql, params=(): [{"b": "CURRENT_REPORT: a report for 2026-11 already exists (X)."}])
        assert pipeline.period_block("2026-11") == "a report for 2026-11 already exists (X)."
        monkeypatch.setattr(pipeline, "sql_rows", lambda sql, params=(): [{"b": None}])
        assert pipeline.period_block("2026-11") is None

    def test_the_e2e_driver_checks_the_rule_before_it_runs_the_wf4_pre_run(self):
        """structural: the driver's main() asks SQL first, so a refused period leaves no stray WF-4 run behind (a passing WF-4 run feeds history)"""
        src = open(os.path.join(str(REPO), "tools", "run_five_month_e2e_live.py"), encoding="utf-8").read()
        main = src[src.index("def main():"):]
        assert main.index("fn_period_run_block") < main.index('run_driver("mis_wf4_live.py"')

    def test_sql_enforces_the_same_rule_as_the_hard_stop(self):
        """structural: usp_wf6_open takes a per-period lock and refuses with 50611/50612 using the same function (proved live in mis_period_guard_sql_live.py)"""
        sql = open(os.path.join(str(REPO), "sql", "repeatable", "R__19_mis_wf6_procs.sql"), encoding="utf-8").read()
        body = sql[sql.index("CREATE OR ALTER PROCEDURE mis.usp_wf6_open"):sql.index("CREATE OR ALTER PROCEDURE mis.usp_wf6_record_child")]
        assert "sp_getapplock" in body and "mis.fn_period_run_block(@reporting_period, @run_id)" in body and "50611" in body and "50612" in body
        assert body.index("sp_getapplock") < body.index("fn_period_run_block") < body.index("INSERT calc.wf6_result")

    def test_a_replacement_after_supersession_passes_the_shared_check(self, env, monkeypatch):
        """the rule is released by supersession: with the database saying the period is free, _run proceeds past the check"""
        monkeypatch.setattr(pipeline, "sql_rows", lambda sql, params=(): [{"b": None}] if "fn_period_run_block" in sql else env.sql_rows(sql, params))
        assert pipeline.period_block("2026-11") is None


# ----------------------------------------------------------------------------------------------------------------------
class TestRunHistoryUi:
    @pytest.fixture
    def client(self, env):
        import app as ui
        ui.app.config["TESTING"] = True
        return ui.app.test_client()

    def test_an_eligible_run_shows_the_action_inside_the_existing_table(self, client, env):
        jid = mk(env)
        html = client.get("/").get_data(as_text=True)
        assert "Recent submissions" in html and f'/supersede/{jid}' in html and "Delete / supersede" in html
        assert 'name="reason"' in html and "required" in html                       # a reason is mandatory in the form itself

    def test_a_running_run_shows_no_action(self, client, env):
        jid = mk(env, state="running", master=None)
        assert f'/supersede/{jid}' not in client.get("/").get_data(as_text=True)

    def test_a_validated_but_never_started_submission_shows_no_action(self, client, env):
        jid = mk(env, state="ready", master=None)
        assert f'/supersede/{jid}' not in client.get("/").get_data(as_text=True)

    def test_superseding_through_the_ui_marks_the_run_and_hides_the_action(self, client, env):
        jid = mk(env)
        r = client.post(f"/supersede/{jid}", data={"action": "DELETED", "reason": "Duplicate run", "confirm": "1"}, follow_redirects=True)
        html = r.get_data(as_text=True)
        assert r.status_code == 200 and "was deleted" in html and "Nothing was erased" in html
        assert 'pill muted">Deleted' in html and f'/supersede/{jid}' not in html

    def test_superseding_goes_on_to_a_replacement_for_the_same_month(self, client, env):
        jid = mk(env, period="2026-11")
        r = client.post(f"/supersede/{jid}", data={"action": "SUPERSEDED", "reason": "Manual entries corrected", "confirm": "1"})
        assert r.status_code == 302 and "replaces=" + jid in r.headers["Location"]
        html = client.get(r.headers["Location"]).get_data(as_text=True)
        assert "Replacement run for 2026-11" in html and 'name="replaces"' in html and "Use the same file(s)" in html

    def test_a_missing_reason_shows_the_error_and_changes_nothing(self, client, env):
        jid = mk(env)
        r = client.post(f"/supersede/{jid}", data={"action": "SUPERSEDED", "reason": "", "confirm": "1"})
        assert r.status_code == 409 and "reason is required" in r.get_data(as_text=True)
        assert "supersession" not in pipeline.load_job(jid)

    def test_a_superseded_workbook_is_not_offered_for_download(self, client, env):
        jid = mk(env)
        pipeline.load_job(jid)
        res = pipeline.load_job(jid)["result"]
        (env.results / jid / res["output_file"]).write_bytes(b"x")
        do(jid)
        r = client.get(f"/download/{jid}")
        assert r.status_code == 410 and "no longer offered" in r.get_data(as_text=True)

    def test_the_status_page_of_a_superseded_run_says_so_prominently(self, client, env):
        jid = mk(env)
        do(jid, reason="Wrong files")
        html = client.get(f"/status/{jid}").get_data(as_text=True)
        assert "This run was superseded" in html and "Wrong files" in html and "not</strong> the current report" in html
        assert "Download final MIS workbook" not in html

    def test_starting_a_second_run_for_a_month_with_a_report_is_refused_on_the_review_page(self, client, env):
        mk(env, period="2026-11", state="review")
        rid = mk(env, period="2026-11", state="ready", master=None, fingerprint="brand-new-files")
        r = client.post(f"/run/{rid}", data={"ack": "1"})
        html = r.get_data(as_text=True)
        assert r.status_code == 409 and "The run was not started" in html and "already exists" in html and "delete or supersede" in html
        assert pipeline.load_job(rid)["state"] == "ready" and pipeline.active_job_id() is None        # nothing started

    def test_after_superseding_the_same_submission_can_be_started(self, client, env, monkeypatch):
        old = mk(env, period="2026-11", state="review")
        rid = mk(env, period="2026-11", state="ready", master=None, fingerprint="brand-new-files")
        monkeypatch.setattr(pipeline.threading, "Thread", lambda **k: type("T", (), {"start": lambda self: None})())
        assert client.post(f"/run/{rid}", data={"ack": "1"}).status_code == 409
        do(old)
        r = client.post(f"/run/{rid}", data={"ack": "1"})
        assert r.status_code == 302 and pipeline.load_job(rid)["state"] == "running"

    def test_unknown_submission_is_a_404(self, client):
        assert client.post("/supersede/" + "0" * 32, data={"action": "DELETED", "reason": "xxxxx", "confirm": "1"}).status_code == 404
        assert client.post("/supersede/short", data={}).status_code == 404

    def test_a_replacement_that_does_not_match_the_replaced_period_is_refused(self, client, env):
        jid = mk(env, period="2026-11")
        do(jid)
        r = client.post("/validate/direct", data={"year": 2026, "month": 10, "replaces": jid})
        assert r.status_code == 400 and "same reporting period" in r.get_data(as_text=True)

    def test_a_replacement_of_a_run_that_was_not_superseded_is_refused(self, client, env):
        jid = mk(env, period="2026-11")
        r = client.post("/validate/direct", data={"year": 2026, "month": 11, "replaces": jid})
        assert r.status_code == 400 and "not been deleted or superseded" in r.get_data(as_text=True)
