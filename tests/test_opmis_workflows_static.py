"""T3 - n8n workflow STRUCTURE tests for the thin OPMIS workflows (static JSON only).
This proves the generated JSON is importable-shaped, deterministic, thin and secret-free. It is NOT evidence that the workflows ran in n8n:
LIVE N8N EXECUTION IS NOT PERFORMED (no isolated MIS n8n yet - DL-022 / Q-028); the SQL procedures they call were executed live (see test_wf0_sql_evidence.py)."""
import json
import re
import sys

import pytest

from conftest import REPO

sys.path.insert(0, str(REPO / "n8n"))
import build_opmis   # noqa: E402

WF_DIR = REPO / "n8n" / "workflows"
FILES = sorted(WF_DIR.glob("OPMIS-*.json"))


def load(p):
    return json.loads(p.read_text(encoding="utf-8"))


@pytest.mark.static
def test_generator_is_deterministic_and_matches_the_committed_files():
    built = build_opmis.build_all()
    assert set(built) == {p.name for p in FILES} and len(FILES) >= 2
    for p in FILES:
        assert p.read_text(encoding="utf-8") == built[p.name], p.name
    assert build_opmis.build_all() == built


@pytest.mark.static
@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_shape_triggers_wiring_and_gate(path):
    wf = load(path)
    names = [n["name"] for n in wf["nodes"]]
    assert len(names) == len(set(names)) and len({n["id"] for n in wf["nodes"]}) == len(names)
    types = [n["type"] for n in wf["nodes"]]
    assert types.count("n8n-nodes-base.executeWorkflowTrigger") == 1 and types.count("n8n-nodes-base.manualTrigger") == 1
    assert "n8n-nodes-base.code" not in types and "n8n-nodes-base.function" not in types and "n8n-nodes-base.executeCommand" not in types      # no business Code nodes, no host commands
    assert types.count("n8n-nodes-base.microsoftSql") == 1
    conns = wf["connections"]
    targets = {t["node"] for v in conns.values() for arr in v["main"] for t in arr}
    assert set(conns) <= set(names) and targets <= set(names)
    assert set(names) - targets == {"When Executed by Another Workflow", "Manual Trigger (non-production)"}        # nothing else is an entry point
    reach, todo = set(), ["When Executed by Another Workflow", "Manual Trigger (non-production)"]
    while todo:
        n = todo.pop()
        if n in reach:
            continue
        reach.add(n)
        todo += [t["node"] for arr in conns.get(n, {"main": []})["main"] for t in arr]
    assert reach == set(names), "orphan nodes: %s" % sorted(set(names) - reach)
    gate = next(n for n in wf["nodes"] if n["name"] == "Gate: proceed?")
    assert gate["parameters"]["conditions"]["conditions"][0]["leftValue"] == "={{ $json.proceed }}"
    g = conns["Gate: proceed?"]["main"]
    assert len(g) == 2 and g[0][0]["node"].startswith("Result: PASS") and g[1][0]["node"].startswith("Result: FAIL")     # the FALSE branch is a terminal FAIL result, never a silent end
    assert wf["settings"]["errorWorkflow"].startswith("REPLACE_WITH_OPMIS-WF-99")
    assert wf["active"] is False


@pytest.mark.static
@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_thin_orchestration_only_one_procedure_call_and_run_id_is_validated(path):
    wf = load(path)
    sql = next(n for n in wf["nodes"] if n["type"] == "n8n-nodes-base.microsoftSql")
    q = sql["parameters"]["query"]
    assert re.fullmatch(r"=EXEC mis\.usp_wf0[0-9]+_run @run_id = '\{\{ \$json\.run_id \}\}', @n8n_execution_id = '\{\{ \$execution\.id \?\? '' \}\}'", q), q
    assert not re.search(r"(?i)\b(SELECT|INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|CREATE)\b", q)
    chk = next(n for n in wf["nodes"] if n["name"] == "Valid run_id?")
    c = chk["parameters"]["conditions"]["conditions"][0]
    assert c["operator"]["operation"] == "regex" and c["rightValue"] == build_opmis.RUN_ID_REGEX
    assert wf["connections"]["Valid run_id?"]["main"][0][0]["node"] == sql["name"]         # only a validated run_id can reach the SQL node (no injection through the id)
    assert sql["retryOnFail"] is True and sql["maxTries"] == 3


@pytest.mark.static
@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_credentials_by_name_only_no_secrets_no_personal_data_no_arithmetic(path):
    raw = path.read_text(encoding="utf-8")
    wf = json.loads(raw)
    for n in wf["nodes"]:
        for ctype, ref in (n.get("credentials") or {}).items():
            assert ctype == "microsoftSql" and ref["id"] == "REPLACE_AT_IMPORT" and ref["name"] == build_opmis.CRED_NAME == "Medreich MIS — Dev"
    assert not re.search(r"(?i)(password|secret|token|apikey|api_key|bearer|connectionstring|server=|pwd)", raw.replace("microsoftSql", ""))
    assert not re.search(r"[\w.]+@[\w.]+\.\w{2,}", raw), "personal e-mail address in workflow JSON (M0 finding)"
    assert "127.0.0.1" not in raw and "14331" not in raw and "MedreichInventory" not in raw and "mis_dev_app" not in raw
    expr = re.findall(r"\{\{(.*?)\}\}", raw)
    assert not [e for e in expr if re.search(r"[*/+\-]\s*\$json|\$json\.[a-z_]+\s*[*/+\-]\s|Math\.", e)], "arithmetic in an expression"


@pytest.mark.static
def test_result_contract_fields_and_static_flag():
    for p in FILES:
        wf = load(p)
        res = next(n for n in wf["nodes"] if n["name"].startswith("Result: PASS"))
        names = [a["name"] for a in res["parameters"]["assignments"]["assignments"]]
        assert names == ["workflow", "run_id", "status", "proceed", "blocking_count", "info_count", "rows_in", "rows_out", "message", "n8n_execution_id", "static_validation_only"]
