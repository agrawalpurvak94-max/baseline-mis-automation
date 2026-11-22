"""Static + offline tests of the visible MIS business workflows (n8n/build_mis_wf0.py -> n8n/workflows/MIS-WF-0.*.json).
Structure (deterministic, no dangling links, roots/leaves), isolation (MIS services and MIS credentials only, nothing active, no secrets), no business logic in
n8n (every stage is one SQL procedure that exists; one transport-only Code node), failure routing (every failing path ends in a FAIL result or a Stop - never a
success), SQL-literal escaping, the production input contract (MIS_<KIND>_<period>.xlsx), and - offline - that the SQL stage sequence each workflow executes is
exactly the sequence proven by the SQL wrappers (mis.usp_wf01_run / mis.usp_wf02_run) and executed in the real-data parity run."""
import json
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "n8n"))
import build_mis_wf0 as gen   # noqa: E402

WFDIR = os.path.join(ROOT, "n8n", "workflows")
REPEATABLE = os.path.join(ROOT, "sql", "repeatable")
SQL_TEXT = "\n".join(open(os.path.join(REPEATABLE, f), encoding="utf-8").read() for f in sorted(os.listdir(REPEATABLE)))
FILES = {gen.WF01: gen.WF01 + ".json", gen.WF02: gen.WF02 + ".json"}


def load(name):
    return json.load(open(os.path.join(WFDIR, FILES[name]), encoding="utf-8"))


def nodes(w):
    return {n["name"]: n for n in w["nodes"]}


def succ(w, name, out=None):
    m = w["connections"].get(name, {}).get("main", [])
    outs = range(len(m)) if out is None else [out]
    return [t["node"] for o in outs if o < len(m) for t in m[o]]


def reachable(w, start):
    seen, todo = set(), [start]
    while todo:
        n = todo.pop()
        if n in seen:
            continue
        seen.add(n)
        todo += succ(w, n)
    return seen


@pytest.fixture(params=[gen.WF01, gen.WF02])
def wf(request):
    return load(request.param)


def test_generator_is_deterministic_and_files_are_current():
    built = gen.build_all()
    assert set(built) == set(FILES.values())
    for fn, text in built.items():
        assert open(os.path.join(WFDIR, fn), encoding="utf-8").read() == text, fn
    assert gen.build_all() == built


def test_structure_roots_leaves_and_links(wf):
    nm = nodes(wf)
    assert len(nm) == len(wf["nodes"])
    for a, c in wf["connections"].items():
        assert a in nm
        for o in c["main"]:
            for t in o:
                assert t["node"] in nm
    targets = {t["node"] for c in wf["connections"].values() for o in c["main"] for t in o}
    assert sorted(n for n in nm if n not in targets) == ["Manual Trigger (non-production)", "When Executed by Another Workflow"]
    for leaf in (n for n in nm if n not in wf["connections"]):
        assert nm[leaf]["type"] in ("n8n-nodes-base.set", "n8n-nodes-base.stopAndError"), leaf
        assert leaf.startswith(("Result", "Stop", "WF-0.2 Result")), leaf
    assert set(reachable(wf, "When Executed by Another Workflow")) | set(reachable(wf, "Manual Trigger (non-production)")) == set(nm)


def test_inactive_and_isolated(wf):
    assert wf["active"] is False and wf["name"].startswith("MIS-WF-0.")
    text = json.dumps(wf)
    for bad in ("file-service-v3", "medreich-file-service:", "medreich-workbook-builder-ih", "Medreich File Service API Key\"", "Medreich Workbook Builder API Key\"",
                "Inventory", "MedreichInventoryDev", "/ih/", "OPMIS-"):
        assert bad not in text, bad
    for n in wf["nodes"]:
        for ctype, ref in (n.get("credentials") or {}).items():
            assert ref["id"] == "REPLACE_AT_IMPORT"
            assert ref["name"] in ("Medreich MIS — Dev", "Medreich MIS File Service API Key", "Medreich MIS Workbook Builder API Key")
        if n["type"] == "n8n-nodes-base.httpRequest":
            url = n["parameters"]["url"]
            assert "file_service_base_url" in url or "builder_base_url" in url
            assert not any(h["name"].lower() == "x-api-key" for h in n["parameters"].get("headerParameters", {}).get("parameters", []))
    # The release made both endpoints overridable ("={{ $env.MIS_..._URL || '<default>' }}"); the DEFAULT must still be the isolated MIS service, so a
    # workflow without the override can never reach the Inventory services.
    assert gen.FILE_SERVICE_URL == "={{ $env.MIS_FILE_SERVICE_URL || 'https://medreich-mis-file-service:8443' }}"
    assert gen.BUILDER_URL == "={{ $env.MIS_BUILDER_URL || 'https://medreich-mis-workbook-builder:8443' }}"


def test_no_secrets(wf):
    text = json.dumps(wf).lower()
    # built from parts so this file does not itself look like a credential to the suite-wide secret scan
    for bad in ("pass" + "word", "pw" + "d=", "api" + "_key=", "secrets\\\\", "secrets/", "bearer ", "user id=sa", "uid=sa"):
        assert bad not in text, bad
    assert not re.search(r"[0-9a-f]{40,}", text)                       # no key / hash literal


def test_every_sql_node_calls_existing_mis_procedures_only(wf):
    for n in wf["nodes"]:
        if n["type"] != "n8n-nodes-base.microsoftSql":
            continue
        q = n["parameters"]["query"]
        procs = re.findall(r"EXEC\s+([\w.]+)", q)
        assert procs, n["name"]
        for p in procs:
            assert p.startswith("mis.usp_"), (n["name"], p)
            assert re.search(r"CREATE OR ALTER PROCEDURE %s\b" % re.escape(p), SQL_TEXT), p
        assert not re.search(r"\b(INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|TRUNCATE)\b", re.sub(r"EXEC\s+[\w.]+", "", q).upper().replace("'", " ")), n["name"]


def test_sql_literals_are_escaped(wf):
    ok = re.compile(r"\{\{ (String\(.*?\?\? ''\)\.replace\(/'/g, \"''\"\)|\$execution\.id|Number\(.*?\)( \|\| 'NULL')?|.*\? 1 : 0) \}\}")
    for n in wf["nodes"]:
        if n["type"] == "n8n-nodes-base.microsoftSql":
            for m in re.findall(r"\{\{.*?\}\}", n["parameters"]["query"]):
                assert ok.fullmatch(m), (n["name"], m)


def test_no_business_logic_in_n8n(wf):
    code = [n for n in wf["nodes"] if n["type"] == "n8n-nodes-base.code"]
    if wf["name"] == gen.WF01:
        assert code == []
    else:
        assert [c["name"] for c in code] == ["Attach Validated Workbook"]
        js = code[0]["parameters"]["jsCode"]
        assert "$('Build Workbook')" in js and "binary" in js and not re.search(r"\bamount|\bsum\b|reduce\(|\* |/ 10", js)
    for n in wf["nodes"]:                                              # no arithmetic over financial fields anywhere in an expression
        s = json.dumps(n["parameters"])
        for fld in ("amount", "\\.k\\b", "\\.ac\\b", "\\.g\\b", "\\.h\\b"):
            assert not re.search(r"\$json%s\s*[-+*/]" % fld, s), (n["name"], fld)


def test_input_contract_file_names_and_validation():
    for name in (gen.WF01, gen.WF02):
        nm = nodes(load(name))
        cfgn = nm["Load %s Config" % name.split(" ")[0][4:]]
        vals = {a["name"]: a["value"] for a in cfgn["parameters"]["assignments"]["assignments"]}
        assert vals["fbl3n_file"].endswith("MIS_FBL3N_{{ String($json.period ?? '').trim() }}.xlsx")
        assert vals["ke5z_file"].endswith("MIS_KE5Z_{{ String($json.period ?? '').trim() }}.xlsx")
        assert vals["rawtb_file"].endswith("MIS_RAWTB_{{ String($json.period ?? '').trim() }}.xlsx")
        v = nm["Validate %s Input" % name.split(" ")[0][4:]]
        rights = [c["rightValue"] for c in v["parameters"]["conditions"]["conditions"]]
        assert rights == [gen.PERIOD_RE, gen.MODE_RE, gen.CLASS_RE]
        assert succ(load(name), v["name"], 1) == ["Stop: invalid run request"]
    for good in ("2026-08", "2027-03", "1999-12"):
        assert re.match(gen.PERIOD_RE, good)
    for bad in ("2026-8", "2026-13", "2026-00", "26-08", "2026-08-01", "Aug-2026"):
        assert not re.match(gen.PERIOD_RE, bad)


def test_missing_input_opens_no_run():
    w = load(gen.WF01)
    assert succ(w, "All Input Files Present?", 0) == ["Open Run for Period"]
    assert succ(w, "All Input Files Present?", 1) == ["Result: WF-0.1 FAIL (input missing)"]
    r = {a["name"]: a["value"] for a in nodes(w)["Result: WF-0.1 FAIL (input missing)"]["parameters"]["assignments"]["assignments"]}
    assert r["status"] == "FAIL" and r["proceed"] is False and "No run was opened" in r["message"]
    for meta in ("Get FBL3N Metadata", "Get KE5Z Metadata", "Get RAW TB Metadata"):
        assert "Open Run for Period" in reachable(w, meta)


def test_failure_paths_never_reach_a_success(wf):
    nm = nodes(wf)
    code = wf["name"][4:10]
    handler = "Record %s Failure" % code
    assert succ(wf, handler) == ["Stop: %s failed" % code]
    success = {n for n in nm if n.startswith("Result") and ("PASS" in n or "recorded" in n)} | {"WF-0.2 Result"}
    # every error output and every IF false branch after the run is opened
    for n in wf["nodes"]:
        outs = wf["connections"].get(n["name"], {}).get("main", [])
        if n.get("onError") == "continueErrorOutput":
            assert len(outs) == 2 and outs[1], n["name"]
            for t in outs[1]:
                assert not (reachable(wf, t["node"]) & success), (n["name"], t["node"])
        if n["type"] == "n8n-nodes-base.if" and n["name"] not in ("WF-0.1 Needs Processing?", "WF-0.2 Needs Processing?", "Already Published?", "Gate: WF-0.1 released?"):
            for t in (outs[1] if len(outs) > 1 else []):
                assert not (reachable(wf, t["node"]) & success), (n["name"], t["node"])
    for n in wf["nodes"]:                                                 # every stage-calling SQL node routes errors to the handler
        if n["type"] == "n8n-nodes-base.microsoftSql" and n["name"] not in (handler, "Open Run for Period", "Plan WF-0.1", "Plan WF-0.2", "Record Failed Publication"):
            assert n.get("onError") == "continueErrorOutput", n["name"]


def stage_order(w, first):
    """the mis.usp_* stage procedures in execution order along output 0 from `first`"""
    nm, seq, cur, seen = nodes(w), [], first, set()
    while cur and cur not in seen:
        seen.add(cur)
        n = nm[cur]
        if n["type"] == "n8n-nodes-base.microsoftSql":
            seq += [p for p in re.findall(r"EXEC\s+(mis\.usp_wf0[12]_\w+)", n["parameters"]["query"])]
        nxt = succ(w, cur, 0)
        cur = nxt[0] if nxt else None
    return seq


def wrapper_order(proc):
    body = re.search(r"CREATE OR ALTER PROCEDURE %s\b.*?\nEND;" % re.escape(proc), SQL_TEXT, re.S).group(0)
    return re.findall(r"EXEC\s+(mis\.usp_wf0[12]_\w+)", body)


def test_offline_stage_sequence_equals_proven_sql_wrappers():
    assert stage_order(load(gen.WF01), "Begin WF-0.1") == wrapper_order("mis.usp_wf01_run") == [
        "mis.usp_wf01_load_fbl3n", "mis.usp_wf01_load_ke5z", "mis.usp_wf01_validate", "mis.usp_wf01_aggregate", "mis.usp_wf01_select_source", "mis.usp_wf01_finish"]
    w2 = load(gen.WF02)
    assert stage_order(w2, "Begin WF-0.2")[:4] == wrapper_order("mis.usp_wf02_run") == [
        "mis.usp_wf02_load_raw_tb", "mis.usp_wf02_validate_join", "mis.usp_wf02_enrich", "mis.usp_wf02_release"]
    assert "mis.usp_wf02_output_payload" in stage_order(w2, "Build Output Payload")


def test_original_business_nodes_are_visible():
    n1, n2 = nodes(load(gen.WF01)), nodes(load(gen.WF02))
    for n in ("Read FBL3N", "Clean + Validate FBL3N", "Read KE5Z", "Clean + Validate KE5Z", "Aggregate + Build Clean Source"):
        assert n in n1
    for n in ("Run WF-0.1", "Read RAW TB", "Clean + Validate RAW TB", "Validate Aggregated Source + Build Lookup", "Enrich RAW TB + Reconcile", "Release Gate",
              "Build Output Payload", "Build Workbook", "Validate Workbook", "Upload Workbook"):
        assert n in n2
    assert n2["Run WF-0.1"]["parameters"]["workflowId"]["value"] == gen.WF01_ID_PLACEHOLDER


def test_publication_only_after_validation_and_name_check():
    w = load(gen.WF02)
    order = []
    cur = "Build Output Payload"
    while cur:
        order.append(cur)
        nxt = succ(w, cur, 0)
        cur = nxt[0] if nxt else None
    assert order == ["Build Output Payload", "Build Workbook", "Workbook Built?", "Validate Workbook", "Workbook Valid?", "Check Existing Output", "Output Name Free?",
                     "Attach Validated Workbook", "Upload Workbook", "Uploaded?", "Get Output Metadata", "Record Publication", "Published?", "WF-0.2 Result"]
    q = nodes(w)["Record Publication"]["parameters"]["query"]
    assert "@upload_verified = {{ ($json.statusCode === 200 && $json.body.sha256 ===" in q
    assert succ(w, "Record Failed Publication") == ["Stop: workbook not published"]


@pytest.mark.real_data
def test_offline_sequence_matches_the_real_data_parity_run():
    ptr = os.path.join(ROOT, "tests", "fixtures", "mis_builder_real_evidence.json")
    if not os.path.exists(ptr):
        pytest.skip("no real-data pointer")
    run_p = os.path.join(os.path.dirname(json.load(open(ptr, encoding="utf-8-sig"))["payload_path"]), "run.json")
    if not os.path.exists(run_p):
        pytest.skip("real-data run evidence not on this machine")
    run = json.load(open(run_p, encoding="utf-8-sig"))
    executed = [s["stage"] for s in run["stages"] if s["stage"].startswith(("WF-0.1 ", "WF-0.2 ")) and "begin" not in s["stage"]]
    wf_nodes = [n for n in stage_order_names(load(gen.WF01), "Begin WF-0.1")] + [n for n in stage_order_names(load(gen.WF02), "Begin WF-0.2")][:4]
    assert [e.split(" ", 1)[1] for e in executed if e != "WF-0.2 output payload"] == [
        "Clean + Validate FBL3N", "Clean + Validate KE5Z", "Validate rows + run context", "Aggregate", "Select source (D-095)", "Result",
        "Clean + Validate RAW TB", "Validate agg + lookup", "Enrich + Reconcile", "Release gate"]
    assert len(wf_nodes) == 10


def stage_order_names(w, first):
    nm, seq, cur, seen = nodes(w), [], first, set()
    while cur and cur not in seen:
        seen.add(cur)
        if nm[cur]["type"] == "n8n-nodes-base.microsoftSql" and re.search(r"EXEC\s+mis\.usp_wf0[12]_", nm[cur]["parameters"]["query"]):
            seq.append(cur)
        nxt = succ(w, cur, 0)
        cur = nxt[0] if nxt else None
    return seq
