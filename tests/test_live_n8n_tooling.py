"""Offline tests of the LIVE n8n validation tooling (tests/live_n8n). They prove the tooling is correct and fail-closed BEFORE it is used on a real n8n:
  * the n8n API driver builds import bodies / the temporary harness correctly and never handles the API key unsafely,
  * the expectations were fixed before execution (hash-pinned) and the oracle agrees with the hand-written numbers,
  * the verifier reports NOT PASS when nothing ran, and PASS only when SQL + the (simulated) execution records are all correct.
NONE of this is evidence that a workflow ran in n8n: the dry run is a SQL-direct SIMULATION with fake execution ids (see test_simulated_dry_run_is_labelled...)."""
import hashlib
import json
import pathlib
import re
import sys

import pytest

from conftest import REPO, ROOT, resolve_root_path

LIVE = REPO / "tests" / "live_n8n"
sys.path.insert(0, str(LIVE))
sys.path.insert(0, str(REPO / "n8n"))
import n8n_live        # noqa: E402
import build_opmis     # noqa: E402
import verify_live     # noqa: E402

POINTER = REPO / "tests" / "fixtures" / "live_n8n_prep.json"


def rd(p):
    return pathlib.Path(p).read_text(encoding="utf-8-sig")


def sha(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def prep():
    ptr = json.loads(rd(POINTER))
    base = resolve_root_path(ptr["dir"])
    for rel, h in ptr["sha256"].items():
        assert sha(base / pathlib.Path(*rel.split("/"))) == h, rel
    return ptr, base


@pytest.mark.static
def test_import_body_binds_the_mis_credential_and_sends_only_api_accepted_fields():
    wf = json.loads(build_opmis.build_all()["OPMIS-WF-0.1 - SAP Input Processing.json"])
    body = n8n_live.import_body(wf, "CRED123")
    assert set(body) == {"name", "nodes", "connections", "settings"}
    sql = next(n for n in body["nodes"] if n["type"] == "n8n-nodes-base.microsoftSql")
    assert sql["credentials"]["microsoftSql"] == {"id": "CRED123", "name": "Medreich MIS — Dev"}
    assert "errorWorkflow" not in body["settings"] and body["settings"]["saveDataSuccessExecution"] == "all"
    assert wf["nodes"][0] is not body["nodes"][0] and json.dumps(wf).count("REPLACE_AT_IMPORT") >= 1          # the repository version keeps the placeholder
    assert not any(k in body for k in ("active", "pinData", "meta", "tags"))


@pytest.mark.static
def test_harness_is_mis_only_temporary_and_routes_to_the_two_opmis_workflows():
    h = n8n_live.harness_workflow("ID01", "ID02", "opmis-live-xyz")
    assert h["name"].startswith("OPMIS-")                                           # the tool may only touch OPMIS-* workflows
    types = sorted(n["type"] for n in h["nodes"])
    assert types == sorted(["n8n-nodes-base.webhook", "n8n-nodes-base.set", "n8n-nodes-base.if", "n8n-nodes-base.executeWorkflow", "n8n-nodes-base.executeWorkflow"])
    ex = {n["name"]: n["parameters"]["workflowId"]["value"] for n in h["nodes"] if n["type"].endswith("executeWorkflow")}
    assert ex == {"Run OPMIS-WF-0.1": "ID01", "Run OPMIS-WF-0.2": "ID02"}
    hook = next(n for n in h["nodes"] if n["type"].endswith("webhook"))
    assert hook["parameters"]["path"] == "opmis-live-xyz" and hook["parameters"]["httpMethod"] == "POST" and hook["parameters"]["responseMode"] == "lastNode"
    assert "credentials" not in json.dumps(h)


@pytest.mark.static
def test_run_order_executes_wf01_for_every_case_before_wf02_and_wf02_only_where_needed():
    runs = {"A": {"run_id": "r1", "workflow": "WF-0.1"}, "B": {"run_id": "r2", "workflow": "WF-0.1"}, "C": {"run_id": "r3", "workflow": "WF-0.2"}, "D": {"run_id": "r4", "workflow": "WF-0.2"}}
    seq = n8n_live.run_order(runs)
    assert [s[0] for s in seq] == ["WF-0.1"] * 4 + ["WF-0.2"] * 2 and [s[1] for s in seq[4:]] == ["C", "D"]


@pytest.mark.static
def test_driver_never_prints_logs_or_writes_the_api_key():
    src = (LIVE / "n8n_live.py").read_text(encoding="utf-8")
    assert "X-N8N-API-KEY" in src and src.count("self.key") == 2
    for line in src.splitlines():
        if "print(" in line:
            assert not re.search(r"\bkey\b|self\.key|load_key\(\)", line), line
    assert "N8N_API_KEY" in src and "secrets" in src
    assert re.search(r"(?m)^secrets/\s*$", (REPO / ".gitignore").read_text(encoding="utf-8"))
    assert 'startswith("OPMIS-")' in src and "HARNESS_PREFIX" in src            # only OPMIS-* workflows are ever created / activated / deleted


@pytest.mark.static
def test_expectations_were_fixed_before_execution_and_the_oracle_agrees(prep):
    ptr, base = prep
    exp = json.loads(rd(base / "pre" / "expected.json"))
    assert exp["oracle_agrees_with_manual"] is True and len(exp["checks"]) >= 14 and all(c["ok"] for c in exp["checks"])
    assert rd(base / "pre" / "expected.sha256").strip() == sha(base / "pre" / "expected.json")
    runs = json.loads(rd(base / "run" / "runs.json"))
    assert runs["expected_sha256"] == sha(base / "pre" / "expected.json") and len(runs["runs"]) == 4
    assert len({r["run_id"] for r in runs["runs"].values()}) == 4 and all(re.fullmatch(r"MED-MIS-\d{8}-\d{6}-[0-9a-f]{6}", r["run_id"]) for r in runs["runs"].values())


@pytest.mark.static
def test_verifier_reports_not_pass_when_nothing_has_executed(prep, tmp_path):
    ptr, base = prep
    d = base / "_precheck"
    out = tmp_path / "v.json"
    assert verify_live.main(str(d), str(out)) == 1
    res = json.loads(out.read_text(encoding="utf-8"))
    assert res["wf01"]["pass"] is False and res["wf02"]["pass"] is False
    assert all(not c["pass"] for k in ("wf01", "wf02") for c in res[k]["cases"].values())


@pytest.mark.static
def test_simulated_dry_run_is_labelled_not_n8n_and_the_verifier_logic_passes_on_it(prep, tmp_path):
    ptr, base = prep
    d = base / "_dryrun_SIMULATED_not_n8n"
    assert "SIMULATED" in rd(d / "executions.json") and "SIM-1" in rd(d / "live_sql_results.json")
    out = tmp_path / "v.json"
    assert verify_live.main(str(d), str(out)) == 0
    res = json.loads(out.read_text(encoding="utf-8"))
    assert len(res["wf01"]["cases"]) == 4 and len(res["wf02"]["cases"]) == 2
    n = sum(len(c["checks"]) for k in ("wf01", "wf02") for c in res[k]["cases"].values())
    assert n >= 50, n


@pytest.mark.static
def test_verifier_detects_corrupted_sql_results_and_missing_n8n_records(prep, tmp_path):
    ptr, base = prep
    src = base / "_dryrun_SIMULATED_not_n8n"
    for name, mutate in (("wrong_ac", lambda L, E: L["cases"]["LIVE-D"]["enriched"][2].__setitem__("ac", "0.000")),
                         ("wrong_status", lambda L, E: next(s for s in L["cases"]["LIVE-A"]["steps"] if s["workflow_code"] == "WF-0.1").__setitem__("status", "FAIL")),
                         ("missing_execution_id", lambda L, E: next(s for s in L["cases"]["LIVE-C"]["steps"] if s["workflow_code"] == "WF-0.2").__setitem__("n8n_execution_id", None)),
                         ("n8n_record_failed", lambda L, E: E["executions"][0].__setitem__("status", "error")),
                         ("n8n_record_absent", lambda L, E: E["executions"].pop())):
        d = tmp_path / name
        (d / "run").mkdir(parents=True)
        (d / "pre").mkdir()
        for f in ("expected.json", "oracle_wf01.json", "oracle_wf02.json"):
            (d / "pre" / f).write_bytes((src / "pre" / f).read_bytes())
        (d / "run" / "runs.json").write_bytes((src / "run" / "runs.json").read_bytes())
        L = json.loads(rd(src / "live_sql_results.json"))
        for case in L["cases"].values():                   # normalise single-row results so the mutations index lists
            for k in ("steps", "enriched"):
                if isinstance(case.get(k), dict):
                    case[k] = [case[k]]
        E = json.loads(rd(src / "executions.json"))
        mutate(L, E)
        (d / "live_sql_results.json").write_text(json.dumps(L), encoding="utf-8")
        (d / "executions.json").write_text(json.dumps(E), encoding="utf-8")
        assert verify_live.main(str(d), str(d / "v.json")) == 1, name
