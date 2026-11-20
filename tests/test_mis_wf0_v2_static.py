"""Static + offline tests of the COMPACT MIS workflows (DL-034): n8n/build_mis_wf0_v2.py -> n8n/workflows/MIS-WF-0.* v2 *.json.
Node budget (15-20), determinism, structure, isolation, no secrets, no business logic in n8n (no Code node), every SQL call is an existing mis.usp_* procedure,
failure paths never reach a success node, publication only through the verified chain, the SQL stage order equals the proven wrappers, and the R__08 contracts."""
import json
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "n8n"))
import build_mis_wf0_v2 as gen   # noqa: E402

WFDIR = os.path.join(ROOT, "n8n", "workflows")
REPEATABLE = os.path.join(ROOT, "sql", "repeatable")
SQL_TEXT = "\n".join(open(os.path.join(REPEATABLE, f), encoding="utf-8").read() for f in sorted(os.listdir(REPEATABLE)))
FILES = {gen.WF01: gen.WF01 + ".json", gen.WF02: gen.WF02 + ".json"}
SUCCESS = ("WF-0.1 Result", "WF-0.2 Result")


def load(name):
    return json.load(open(os.path.join(WFDIR, FILES[name]), encoding="utf-8"))


def nodes(w):
    return {n["name"]: n for n in w["nodes"]}


def succ(w, name, out=None):
    m = w["connections"].get(name, {}).get("main", [])
    return [t["node"] for o in (range(len(m)) if out is None else [out]) if o < len(m) for t in m[o]]


def reachable(w, start):
    seen, todo = set(), [start]
    while todo:
        n = todo.pop()
        if n not in seen:
            seen.add(n)
            todo += succ(w, n)
    return seen


@pytest.fixture(params=[gen.WF01, gen.WF02])
def wf(request):
    return load(request.param)


def test_node_budget_15_to_20():
    assert len(load(gen.WF01)["nodes"]) == 18 and len(load(gen.WF02)["nodes"]) == 19
    for n in (gen.WF01, gen.WF02):
        assert 15 <= len(load(n)["nodes"]) <= 20


def test_generator_deterministic_and_files_current():
    built = gen.build_all()
    assert set(built) == set(FILES.values()) and gen.build_all() == built
    for fn, text in built.items():
        assert open(os.path.join(WFDIR, fn), encoding="utf-8").read() == text, fn


def test_structure(wf):
    nm = nodes(wf)
    assert len(nm) == len(wf["nodes"])
    for a, c in wf["connections"].items():
        assert a in nm
        for o in c["main"]:
            for t in o:
                assert t["node"] in nm
    targets = {t["node"] for c in wf["connections"].values() for o in c["main"] for t in o}
    assert sorted(n for n in nm if n not in targets) == ["Manual Trigger (non-production)", "When Executed by Another Workflow"]
    assert sorted(n for n in nm if n not in wf["connections"]) == sorted(["Stop: %s failed" % wf["name"][4:10], [s for s in SUCCESS if s in nm][0]])
    assert reachable(wf, "When Executed by Another Workflow") | reachable(wf, "Manual Trigger (non-production)") == set(nm)


def test_inactive_isolated_no_secrets(wf):
    assert wf["active"] is False and " v2 - " in wf["name"]
    text = json.dumps(wf)
    for bad in ("file-service-v3", "medreich-workbook-builder-ih", "Medreich File Service API Key\"", "Medreich Workbook Builder API Key\"", "Inventory", "MedreichInventoryDev", "/ih/", "OPMIS-"):
        assert bad not in text, bad
    for bad in ("pass" + "word", "pw" + "d=", "api" + "_key=", "secrets\\\\", "secrets/", "bearer ", "user id=sa", "uid=sa"):
        assert bad not in text.lower(), bad
    assert not re.search(r"[0-9a-f]{40,}", text.lower())
    for n in wf["nodes"]:
        for ref in (n.get("credentials") or {}).values():
            assert ref["id"] == "REPLACE_AT_IMPORT" and ref["name"] in ("Medreich MIS — Dev", "Medreich MIS File Service API Key", "Medreich MIS Workbook Builder API Key")
        if n["type"] == "n8n-nodes-base.httpRequest":
            assert "file_service_base_url" in n["parameters"]["url"] or "builder_base_url" in n["parameters"]["url"]


def test_no_code_node_and_no_arithmetic(wf):
    assert not [n for n in wf["nodes"] if n["type"] == "n8n-nodes-base.code"]
    for n in wf["nodes"]:
        s = json.dumps(n["parameters"])
        for fld in ("amount", r"\.k\b", r"\.ac\b", r"\.g\b", r"\.h\b"):
            assert not re.search(r"\$json%s\s*[-+*/]" % fld, s), (n["name"], fld)


def test_every_sql_call_is_an_existing_procedure_and_dml_free(wf):
    for n in wf["nodes"]:
        if n["type"] != "n8n-nodes-base.microsoftSql":
            continue
        q = n["parameters"]["query"]
        procs = re.findall(r"EXEC\s+([\w.]+)", q)
        assert procs, n["name"]
        for p in procs:
            assert p.startswith("mis.usp_") and re.search(r"CREATE OR ALTER PROCEDURE %s\b" % re.escape(p), SQL_TEXT), (n["name"], p)
        assert not re.search(r"\b(INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|TRUNCATE)\b", re.sub(r"EXEC\s+[\w.]+", "", q).upper()), n["name"]


def test_sql_literals_escaped(wf):
    ok = re.compile(r"\{\{ (String\(.*?\?\? ''\)\.replace\(/'/g, \"''\"\)|\$execution\.id|Number\(.*?\)( \|\| 'NULL')?|.*\? 1 : 0) \}\}", re.S)
    for n in wf["nodes"]:
        if n["type"] == "n8n-nodes-base.microsoftSql":
            for m in re.findall(r"\{\{.*?\}\}", n["parameters"]["query"], re.S):
                assert ok.fullmatch(m), (n["name"], m)


def test_expressions_balanced(wf):
    def strings(o):
        if isinstance(o, str):
            yield o
        elif isinstance(o, dict):
            for v in o.values():
                yield from strings(v)
        elif isinstance(o, list):
            for v in o:
                yield from strings(v)
    for n in wf["nodes"]:
        for m in strings(n["parameters"]):
            assert m.count("{{") == m.count("}}"), (n["name"], m[:120])


def test_failure_routing_never_reaches_success(wf):
    nm = nodes(wf)
    code = wf["name"][4:10]
    handler = "Record %s Failure" % code
    assert succ(wf, handler) == ["Stop: %s failed" % code]
    success = [s for s in SUCCESS if s in nm][0]
    for n in wf["nodes"]:
        outs = wf["connections"].get(n["name"], {}).get("main", [])
        if n.get("onError") == "continueErrorOutput":
            assert len(outs) >= 2 and outs[1], n["name"]
            assert {t["node"] for t in outs[1]} == {handler}, n["name"]
    assert success not in reachable(wf, handler)
    # a SQL / HTTP stage that can fail technically has its error output wired
    for n in wf["nodes"]:
        if n["type"] in ("n8n-nodes-base.microsoftSql", "n8n-nodes-base.httpRequest") and n["name"] not in (handler, "Open Submission", "Open WF-0.2", "Get Input File Metadata", "Upload Workbook") \
                and not n["name"].startswith("Get "):
            assert n.get("onError") == "continueErrorOutput", n["name"]


def test_wf01_chain_and_contract():
    w = load(gen.WF01)
    assert succ(w, "Submission Accepted?", 0) == ["Read SAP Input"] and succ(w, "Submission Accepted?", 1) == ["WF-0.1 Result"]
    assert succ(w, "Finish WF-0.1", 0) == ["WF-0.1 Result"]
    order, cur = [], "Read SAP Input"
    while cur and cur != "WF-0.1 Result":
        order.append(cur)
        cur = (succ(w, cur, 0) or [None])[0]
    assert order == ["Read SAP Input", "Intake SAP Input", "Stage SAP Input", "Clean + Validate FBL3N", "Clean + Validate KE5Z", "Validate Rows + Run Context",
                     "Aggregate + Build Clean Source", "Finish WF-0.1"]
    cfg = {a["name"]: a["value"] for a in nodes(w)["Load WF-0.1 Config"]["parameters"]["assignments"]["assignments"]}
    assert "MIS_' + x[1] + '_' + " in cfg["inputs"] and set(cfg) >= {"period", "mode", "data_classification", "submission_label", "inputs"}
    # the missing-file / period / mode decisions are SQL's (no n8n IF on the request any more)
    assert not [n for n in w["nodes"] if n["type"] == "n8n-nodes-base.if" and n["name"] != "Submission Accepted?"]
    assert len(nodes(w)["Get Input File Metadata"]["parameters"]["url"]) and nodes(w)["Get Input File Metadata"]["parameters"]["options"]["response"]["response"]["neverError"] is True


def test_wf02_chain_and_publication_gate():
    w = load(gen.WF02)
    rt = nodes(w)["Route WF-0.2"]
    assert [r["outputKey"] for r in rt["parameters"]["rules"]["values"]] == ["RUN", "PUBLISH", "DONE"] and rt["parameters"]["options"]["fallbackOutput"] == "extra"
    assert succ(w, "Route WF-0.2", 0) == ["Read RAW TB"] and succ(w, "Route WF-0.2", 1) == ["Release Gate + Build Output Payload"]
    assert succ(w, "Route WF-0.2", 2) == ["WF-0.2 Result"] and succ(w, "Route WF-0.2", 3) == ["Record WF-0.2 Failure"]
    order, cur = [], "Release Gate + Build Output Payload"
    while cur and cur != "WF-0.2 Result":
        order.append(cur)
        cur = (succ(w, cur, 0) or [None])[0]
    assert order == ["Release Gate + Build Output Payload", "Build + Validate Workbook", "Upload Workbook", "Record Publication"]
    b = nodes(w)["Build + Validate Workbook"]["parameters"]
    assert any(h["name"] == "X-Expected" and "expected_json" in h["value"] for h in b["headerParameters"]["parameters"])
    assert b["options"]["response"]["response"]["neverError"] is False                      # a builder HTTP error is a failure, never a pass-through
    assert "Upload Workbook" not in reachable(w, "Record WF-0.2 Failure") and reachable(w, "Upload Workbook") >= {"Record Publication"}
    # nothing reaches Upload except through Build + Validate Workbook
    for n in w["nodes"]:
        if "Upload Workbook" in succ(w, n["name"]):
            assert n["name"] == "Build + Validate Workbook"
    q = nodes(w)["Record Publication"]["parameters"]["query"]
    for tok in ("@builder_validation_passed", "x-validation", "@upload_http_status", "@upload_sha256", "@upload_bytes", "@builder_file_name"):
        assert tok in q
    assert nodes(w)["Run WF-0.1"]["parameters"]["workflowId"]["value"] == gen.WF01_ID_PLACEHOLDER


def stage_calls(w, first, until):
    nm, seq, cur = nodes(w), [], first
    while cur and cur != until:
        if nm[cur]["type"] == "n8n-nodes-base.microsoftSql":
            seq += re.findall(r"EXEC\s+(mis\.usp_wf0[12]_\w+)", nm[cur]["parameters"]["query"])
        cur = (succ(w, cur, 0) or [None])[0]
    return seq


def wrapper_order(proc):
    body = re.search(r"CREATE OR ALTER PROCEDURE %s\b.*?\nEND;" % re.escape(proc), SQL_TEXT, re.S).group(0)
    return re.findall(r"EXEC\s+(mis\.usp_wf0[12]_\w+)", body)


def test_stage_order_equals_the_proven_sql_wrappers():
    w1 = load(gen.WF01)
    got = [p.replace("_finish_result", "_finish") for p in stage_calls(w1, "Clean + Validate FBL3N", "WF-0.1 Result") if p != "mis.usp_wf01_assert_inputs_staged"]
    assert got == wrapper_order("mis.usp_wf01_run")
    w2 = load(gen.WF02)
    got2 = [p for p in stage_calls(w2, "Clean + Validate RAW TB", "WF-0.2 Result") if p not in ("mis.usp_wf02_release_and_payload", "mis.usp_wf02_record_publication")]
    assert got2 == wrapper_order("mis.usp_wf02_run")[:3]
    assert wrapper_order("mis.usp_wf02_run")[3] == "mis.usp_wf02_release" and "usp_wf02_release @run_id = @run_id, @emit = 0" in SQL_TEXT


def test_begin_step_carries_the_n8n_execution_id():
    for name, first in ((gen.WF01, "Clean + Validate FBL3N"), (gen.WF02, "Clean + Validate RAW TB")):
        q = nodes(load(name))[first]["parameters"]["query"]
        assert "EXEC mis.usp_run_begin_step" in q and "@n8n_execution_id = N'{{ $execution.id }}'" in q


def test_r08_contracts():
    r = open(os.path.join(REPEATABLE, "R__08_mis_compact_workflow.sql"), encoding="utf-8").read()
    for p in ("usp_wf01_open_submission", "usp_stage_input_file", "usp_wf01_finish_result", "usp_wf02_open", "usp_wf02_release_and_payload", "usp_wf02_record_publication"):
        assert "CREATE OR ALTER PROCEDURE mis.%s" % p in r
    assert "THROW 50110" in r and "@upload_http_status = 201" in r.replace("@upload_http_status = 201", "@upload_http_status = 201")
    assert "THROW 50103" in r and "THROW 50106" in r                                     # identity + completeness raise
    assert "INSERT run.run_event" in r and "STEP_PLANNED" in r
    v = open(os.path.join(ROOT, "sql", "migrations", "V0008__mis_submission_files_and_label.sql"), encoding="utf-8").read()
    assert "run_submission_file" in v and "submission_label" in v


def test_builder_x_expected_is_part_of_the_service_contract():
    app = open(os.path.join(ROOT, "services", "mis_workbook_builder", "mis_app.py"), encoding="utf-8").read()
    assert "EXPECTATION_MISMATCH" in app and "X-Validation" in app and "422" in app


def test_partial_input_failure_cannot_start_wf01():
    """the two SAP files are parallel items: a failed one must stop WF-0.1 before it starts (guard in the SAME batch, before begin_step), so a transient failure leaves a retryable run"""
    q = nodes(load(gen.WF01))["Clean + Validate FBL3N"]["parameters"]["query"]
    assert q.index("usp_wf01_assert_inputs_staged") < q.index("usp_run_begin_step") < q.index("usp_wf01_load_fbl3n")
    r = open(os.path.join(REPEATABLE, "R__08_mis_compact_workflow.sql"), encoding="utf-8").read()
    g = re.search(r"CREATE OR ALTER PROCEDURE mis\.usp_wf01_assert_inputs_staged.*?\nEND;", r, re.S).group(0)
    assert "THROW 50107" in g and "THROW 50001" in g and "'FBL3N'" in g and "'KE5Z'" in g and "rows_in_file <> st.n" in g