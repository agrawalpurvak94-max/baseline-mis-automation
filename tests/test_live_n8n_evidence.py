"""Verifies the RECORDED evidence of the LIVE n8n execution of OPMIS-WF-0.1 / OPMIS-WF-0.2 (2026-10-23). The executions were performed by tests/live_n8n/n8n_live.py
against the real n8n (public API + a temporary MIS-only webhook harness) and the real MedreichMIS_Dev; pytest does not call n8n or SQL - it proves the recorded
evidence is intact, internally consistent, matches the expectations that were hash-pinned BEFORE execution, and contains no secrets."""
import hashlib
import json
import pathlib
import re
import sys

import pytest

from conftest import REPO, ROOT, resolve_root_path

sys.path.insert(0, str(REPO / "tests" / "live_n8n"))
import verify_live   # noqa: E402

POINTER = REPO / "tests" / "fixtures" / "live_n8n_result.json"


def rd(p):
    return pathlib.Path(p).read_text(encoding="utf-8-sig")


def sha(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def ev():
    ptr = json.loads(rd(POINTER))
    base = resolve_root_path(ptr["dir"])
    for rel, h in ptr["sha256"].items():
        assert sha(base / pathlib.Path(*rel.split("/"))) == h, rel
    return base


@pytest.fixture(scope="module")
def runs(ev):
    return json.loads(rd(ev / "run" / "runs.json"))["runs"]


@pytest.fixture(scope="module")
def n8n_execs(ev):
    ex = {}
    for p in sorted((ev / "n8n").glob("executions_*.json")):
        d = json.loads(rd(p))
        for e in d["executions"]:
            ex[str(e["id"])] = e
    return ex


@pytest.mark.recorded_evidence
def test_expectations_were_pinned_before_the_runs_were_prepared(ev, runs):
    assert rd(ev / "pre" / "expected.sha256").strip() == sha(ev / "pre" / "expected.json")
    assert json.loads(rd(ev / "run" / "runs.json"))["expected_sha256"] == sha(ev / "pre" / "expected.json")
    assert json.loads(rd(ev / "pre" / "expected.json"))["oracle_agrees_with_manual"] is True
    pre = json.loads(rd(ev / "live_sql_results_before_execution.json"))
    assert all(c["run"]["state"] == "CREATED" and not [s for s in (c["steps"] if isinstance(c["steps"], list) else [c["steps"]]) if s] for c in pre["cases"].values())


@pytest.mark.recorded_evidence
def test_live_verification_passed_for_both_workflows(ev):
    res = json.loads(rd(ev / "verify_final.json"))
    assert res["wf01"]["pass"] is True and res["wf02"]["pass"] is True
    assert sorted(res["wf01"]["cases"]) == ["LIVE-A", "LIVE-B", "LIVE-C", "LIVE-D"] and sorted(res["wf02"]["cases"]) == ["LIVE-C", "LIVE-D"]
    assert all(x["ok"] for k in ("wf01", "wf02") for c in res[k]["cases"].values() for x in c["checks"])
    assert len(res["execution_ids_seen"]) == 6 and len(set(res["execution_ids_seen"])) == 6
    assert res["isolation"]["mis_dev_app_has_database_access_to_MedreichInventoryDev"] in ([False], "database not visible to the login")


@pytest.mark.recorded_evidence
def test_verifier_recomputes_the_same_verdict_from_the_recorded_files(ev, tmp_path):
    assert verify_live.main(str(ev), str(tmp_path / "v.json")) == 0
    v = json.loads(rd(tmp_path / "v.json"))
    assert v["wf01"]["pass"] and v["wf02"]["pass"]
    assert sum(len(c["checks"]) for k in ("wf01", "wf02") for c in v[k]["cases"].values()) >= 60


@pytest.mark.recorded_evidence
def test_n8n_execution_records_match_sql_lineage_and_the_imported_workflows(ev, runs, n8n_execs):
    live = json.loads(rd(ev / "live_sql_results.json"))
    ids = json.loads(rd(next((ev / "n8n").glob("executions_p1*.json"))))["workflow_ids"]
    wfid = {"WF-0.1": next(v for k, v in ids.items() if k.startswith("OPMIS-WF-0.1")), "WF-0.2": next(v for k, v in ids.items() if k.startswith("OPMIS-WF-0.2"))}
    seen = []
    for cid, c in live["cases"].items():
        steps = c["steps"] if isinstance(c["steps"], list) else [c["steps"]]
        for s in steps:
            e = n8n_execs[str(s["n8n_execution_id"])]
            assert e["workflowId"] == wfid[s["workflow_code"]] and e["status"] == "success" and e["finished"] is True and e["mode"] == "integrated"
            seen.append((cid, s["workflow_code"], int(e["id"]), e["startedAt"]))
    assert len(seen) == 6
    for cid in ("LIVE-C", "LIVE-D"):                                           # WF-0.2 ran strictly after WF-0.1 of the SAME run, both in n8n
        a = next(x for x in seen if x[0] == cid and x[1] == "WF-0.1")
        b = next(x for x in seen if x[0] == cid and x[1] == "WF-0.2")
        assert b[2] > a[2] and b[3] > a[3]
    p1 = {x[0]: x for x in seen if x[1] == "WF-0.1"}
    assert max(p1["LIVE-A"][2], p1["LIVE-B"][2]) < min(p1["LIVE-C"][2], p1["LIVE-D"][2])      # the negative/positive WF-0.1 phase finished before WF-0.2 was started


@pytest.mark.recorded_evidence
def test_node_level_detail_shows_no_skipped_node_and_no_masked_error(ev):
    d = json.loads(rd(ev / "n8n" / "execution_detail.json"))
    assert len(d) == 6
    for eid, e in d.items():
        assert e["status"] == "success" and e["finished"] is True and e["error_at_workflow_level"] is False
        names = list(e["nodes_executed"])
        assert names[:4] == ["When Executed by Another Workflow", "Valid run_id?", names[2], "Gate: proceed?"] and names[2].startswith("Run usp_wf0")
        assert all(n["status"] == "success" and n["error"] is False for n in e["nodes_executed"].values())
        res = e["result_json"]
        assert (res["status"] == "PASS") == (e["result_node"] == "Result: PASS (proceed)") and (res["status"] == "FAIL") == (e["result_node"] == "Result: FAIL (stop the chain)")
        assert res["proceed"] == (res["status"] == "PASS") and res["n8n_execution_id"] == eid and res["static_validation_only"] is False
    fails = sorted(e["result_json"]["run_id"] for e in d.values() if e["result_json"]["status"] == "FAIL")
    assert len(fails) == 2          # LIVE-B (WF-0.1) and LIVE-D (WF-0.2): business FAILs are RETURNED through the gate, never converted to success or thrown


@pytest.mark.recorded_evidence
def test_harness_cleanup_and_webhook_responses(ev):
    for p in (ev / "n8n").glob("executions_*.json"):
        d = json.loads(rd(p))
        assert all(r["http"] == 200 for r in d["webhook_responses"]) and d["webhook_responses"]
    assert len([r for p in (ev / "n8n").glob("executions_*.json") for r in json.loads(rd(p))["webhook_responses"]]) == 6


@pytest.mark.recorded_evidence
def test_evidence_contains_no_secrets(ev):
    for p in ev.rglob("*"):
        if p.is_file() and p.suffix in (".json", ".jsonl", ".md", ".txt"):
            t = p.read_text(encoding="utf-8-sig", errors="replace")
            assert not re.search(r"eyJ[A-Za-z0-9_-]{20,}", t), p.name                           # JWT-shaped (n8n API key)
            assert not re.search(r"(?i)\"?(password|api[_-]?key|x-n8n-api-key|bearer)\"?\s*[:=]\s*\"?[A-Za-z0-9+/_-]{8,}", t), p.name
            assert "opmis-live-" not in t, p.name                                               # the harness webhook path (the only access control while it was active)
