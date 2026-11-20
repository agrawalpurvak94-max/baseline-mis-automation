"""Live n8n driver for the MIS validation (OPMIS-WF-0.1 / OPMIS-WF-0.2). Uses ONLY the n8n public API (X-N8N-API-KEY) on http://localhost:5678.
The API key is read from the environment variable N8N_API_KEY or from repo\\secrets\\n8n_api_key.txt (git-ignored); it is never printed, logged, written to evidence or
sent anywhere except as the request header. Commands:
  probe                         health check (+ key check and MIS workflow lookup when a key is available). Read-only.
  import --credential-id ID     import OPMIS-WF-0.1/0.2 from n8n/workflows/*.json as INACTIVE workflows (skipped if a workflow with that exact name already exists).
  run --runs runs.json --out DIR   execute the prepared runs through a TEMPORARY MIS-only harness workflow (webhook with a random path -> Execute Workflow), then
                                   deactivate and delete the harness and write DIR/executions.json from the API. Touches no other workflow.
  cleanup                       deactivate + delete a leftover harness (name starts with 'OPMIS-TEST-Harness').
Only workflows whose name starts with 'OPMIS-' are ever created, activated, executed or deleted by this tool."""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "n8n"))
import build_opmis   # noqa: E402

BASE = os.environ.get("N8N_BASE_URL", "http://localhost:5678")
KEY_FILE = os.path.join(REPO, "secrets", "n8n_api_key.txt")
API_SETTINGS = {"executionOrder", "saveManualExecutions", "callerPolicy", "saveDataErrorExecution", "saveDataSuccessExecution", "saveExecutionProgress", "executionTimeout", "timezone"}
HARNESS_PREFIX = "OPMIS-TEST-Harness"


def load_key():
    k = os.environ.get("N8N_API_KEY", "").strip()
    if not k and os.path.exists(KEY_FILE):
        k = open(KEY_FILE, encoding="utf-8-sig").read().strip()
        if k.lower().startswith("n8n_api_key="):
            k = k.split("=", 1)[1].strip()
    return k


class Api:
    def __init__(self, key):
        self.key = key

    def call(self, method, path, body=None, auth=True, timeout=120):
        h = {"Accept": "application/json"}
        if auth:
            h["X-N8N-API-KEY"] = self.key
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            h["Content-Type"] = "application/json"
        req = urllib.request.Request(BASE + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw)
            except Exception:
                return e.code, {"error": raw[:300].decode("utf-8", "replace")}


# ---- pure builders (unit-tested offline) --------------------------------------------------------------------------------------------------
def import_body(wf, credential_id):
    """The public API accepts only name/nodes/connections/settings(+staticData). Credentials are bound by (id, name); the error workflow placeholder is dropped
    (OPMIS-WF-99 does not exist yet); full execution data is saved so every run leaves an auditable n8n record."""
    nodes = json.loads(json.dumps(wf["nodes"]))
    for n in nodes:
        for ctype, ref in (n.get("credentials") or {}).items():
            ref["id"] = None if credential_id in (None, "", "by-name") else credential_id      # null id = n8n resolves the credential by (name, type) at run time
    st = {k: v for k, v in wf["settings"].items() if k in API_SETTINGS}
    st.update({"saveDataSuccessExecution": "all", "saveDataErrorExecution": "all"})
    return {"name": wf["name"], "nodes": nodes, "connections": wf["connections"], "settings": st}


def harness_workflow(id01, id02, path):
    """Temporary MIS-only harness: POST webhook {workflow, run_id} -> Set run_id -> Execute the matching OPMIS workflow -> respond with its last node."""
    name = HARNESS_PREFIX + " (temporary)"
    nid = lambda s: str(uuid.uuid5(build_opmis.NS, name + "|" + s))
    def ex(n, wf_id, pos):
        return {"id": nid(n), "name": n, "type": "n8n-nodes-base.executeWorkflow", "typeVersion": 1.1, "position": pos,
                "parameters": {"workflowId": {"__rl": True, "value": wf_id, "mode": "id"}, "options": {}}}
    nodes = [
        {"id": nid("hook"), "name": "Webhook", "type": "n8n-nodes-base.webhook", "typeVersion": 2, "position": [0, 0], "webhookId": nid("wh"),
         "parameters": {"httpMethod": "POST", "path": path, "responseMode": "lastNode", "options": {}}},
        {"id": nid("set"), "name": "Pass run_id", "type": "n8n-nodes-base.set", "typeVersion": 3.4, "position": [240, 0],
         "parameters": {"assignments": {"assignments": [{"id": nid("a1"), "name": "run_id", "value": "={{ $json.body.run_id }}", "type": "string"}]}, "options": {}}},
        {"id": nid("if"), "name": "Which workflow?", "type": "n8n-nodes-base.if", "typeVersion": 2, "position": [480, 0],
         "parameters": {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict"},
                                       "conditions": [{"id": nid("c1"), "leftValue": "={{ $('Webhook').first().json.body.workflow }}", "rightValue": "WF-0.1", "operator": {"type": "string", "operation": "equals"}}],
                                       "combinator": "and"}, "options": {}}},
        ex("Run OPMIS-WF-0.1", id01, [720, -100]), ex("Run OPMIS-WF-0.2", id02, [720, 100]),
    ]
    c = lambda a, b, i=0: {"node": b, "type": "main", "index": i}
    conns = {"Webhook": {"main": [[c(0, "Pass run_id")]]}, "Pass run_id": {"main": [[c(0, "Which workflow?")]]},
             "Which workflow?": {"main": [[c(0, "Run OPMIS-WF-0.1")], [c(0, "Run OPMIS-WF-0.2")]]}}
    return {"name": name, "nodes": nodes, "connections": conns, "settings": {"executionOrder": "v1", "saveDataSuccessExecution": "all", "saveDataErrorExecution": "all"}}


def run_order(runs, cases=None, steps=None):
    """WF-0.1 for every selected case first; then WF-0.2 for the selected cases that need it (WF-0.2 requires WF-0.1 PASS of the SAME run).
    `cases` / `steps` restrict a phase (e.g. cases LIVE-A,LIVE-B with steps WF-0.1)."""
    sel = {cid: r for cid, r in runs.items() if not cases or cid in cases}
    seq = [("WF-0.1", cid, r["run_id"]) for cid, r in sel.items()]
    seq += [("WF-0.2", cid, r["run_id"]) for cid, r in sel.items() if r["workflow"] == "WF-0.2"]
    return [s for s in seq if not steps or s[0] in steps]


# ---- commands ----------------------------------------------------------------------------------------------------------------------------
def list_workflows(api):
    out, cursor = [], None
    while True:
        st, js = api.call("GET", "/api/v1/workflows?limit=100" + ("&cursor=" + cursor if cursor else ""))
        if st != 200:
            raise SystemExit("GET /workflows failed: HTTP %s %s" % (st, js))
        out += js["data"]
        cursor = js.get("nextCursor")
        if not cursor:
            return out


def cmd_probe(a):
    st, js = Api("").call("GET", "/healthz", auth=False)
    print("healthz:", st, js)
    key = load_key()
    if not key:
        print("N8N_API_KEY: NOT AVAILABLE (env var unset and %s absent) -> no authenticated call is possible" % os.path.relpath(KEY_FILE, REPO))
        return 2
    api = Api(key)
    st, _ = api.call("GET", "/api/v1/workflows?limit=1")
    print("authenticated API:", st)
    if st != 200:
        return 2
    wfs = list_workflows(api)
    mine = [(w["id"], w["name"], w.get("active")) for w in wfs if w["name"].startswith("OPMIS-")]
    print("workflows total:", len(wfs), "| OPMIS-*:", mine)
    return 0


def cmd_import(a):
    api = Api(load_key())
    existing = {w["name"]: w for w in list_workflows(api)}
    ids = {}
    for fn, text in build_opmis.build_all().items():
        wf = json.loads(text)
        if wf["name"] in existing:
            ids[wf["name"]] = {"id": existing[wf["name"]]["id"], "action": "already present - not duplicated (inspect/validate it instead)"}
            continue
        st, js = api.call("POST", "/api/v1/workflows", import_body(wf, a.credential_id))
        if st not in (200, 201):
            raise SystemExit("import of %s failed: HTTP %s %s" % (wf["name"], st, js))
        ids[wf["name"]] = {"id": js["id"], "action": "imported inactive"}
    print(json.dumps(ids, indent=1))
    return 0


def cmd_run(a):
    api = Api(load_key())
    runs = json.load(open(a.runs, encoding="utf-8-sig"))["runs"]
    wfs = {w["name"]: w["id"] for w in list_workflows(api) if w["name"].startswith("OPMIS-")}
    n01 = [n for n in wfs if n.startswith("OPMIS-WF-0.1")]
    n02 = [n for n in wfs if n.startswith("OPMIS-WF-0.2")]
    if len(n01) != 1 or len(n02) != 1:
        raise SystemExit("expected exactly one OPMIS-WF-0.1 and one OPMIS-WF-0.2 workflow, found %s / %s" % (n01, n02))
    id01, id02 = wfs[n01[0]], wfs[n02[0]]
    was_active = {w["id"]: w.get("active") for w in list_workflows(api) if w["id"] in (id01, id02)}
    path = "opmis-live-" + uuid.uuid4().hex + uuid.uuid4().hex                       # unguessable path = the only access control while the harness is active
    hw = harness_workflow(id01, id02, path)
    st, js = api.call("POST", "/api/v1/workflows", hw)
    if st not in (200, 201):
        raise SystemExit("harness import failed: HTTP %s %s" % (st, js))
    hid = js["id"]
    responses = []
    try:
        # n8n requires every sub-workflow referenced by an active workflow to be published: activate the two OPMIS workflows temporarily (they have no
        # external trigger - only an Execute Workflow trigger and a manual trigger) and restore their previous state in the cleanup below
        for wid in (id01, id02):
            st, js = api.call("POST", "/api/v1/workflows/%s/activate" % wid)
            if st != 200:
                raise SystemExit("could not publish OPMIS sub-workflow %s: HTTP %s %s" % (wid, st, js))
        st, js = api.call("POST", "/api/v1/workflows/%s/activate" % hid)
        if st != 200:
            raise SystemExit("harness activation failed: HTTP %s %s" % (st, js))
        for wf, cid, run_id in run_order(runs, a.cases.split(',') if a.cases else None, a.steps.split(',') if a.steps else None):
            st, js = api.call("POST", "/webhook/" + path, {"workflow": wf, "run_id": run_id}, auth=False, timeout=300)
            responses.append({"workflow": wf, "case": cid, "run_id": run_id, "http": st, "body": js if isinstance(js, (dict, list)) else str(js)[:300]})
            print(wf, cid, run_id, "-> HTTP", st)
    finally:
        api.call("POST", "/api/v1/workflows/%s/deactivate" % hid)
        st, _ = api.call("DELETE", "/api/v1/workflows/%s" % hid)
        print("harness deactivated and deleted:", st)
        for wid in (id01, id02):
            if not was_active.get(wid):
                print("OPMIS workflow", wid, "restored to inactive:", api.call("POST", "/api/v1/workflows/%s/deactivate" % wid)[0])
    execs = []
    for name, wid in ((n01[0], id01), (n02[0], id02)):
        cursor = None
        while True:
            st, js = api.call("GET", "/api/v1/executions?workflowId=%s&limit=100%s" % (wid, "&cursor=" + cursor if cursor else ""))
            if st != 200:
                raise SystemExit("GET /executions failed: HTTP %s" % st)
            for e in js["data"]:
                execs.append({k: e.get(k) for k in ("id", "workflowId", "status", "finished", "mode", "startedAt", "stoppedAt")} | {"workflowName": name})
            cursor = js.get("nextCursor")
            if not cursor:
                break
    os.makedirs(a.out, exist_ok=True)
    json.dump({"workflow_ids": {n01[0]: id01, n02[0]: id02}, "executions": execs, "webhook_responses": responses},
              open(os.path.join(a.out, "executions_%s.json" % a.tag), "w", encoding="utf-8", newline="\n"), indent=1)
    print("executions recorded:", len(execs))
    return 0


def cmd_detail(a):
    """Read-only: node-level summary (nodes executed, their status/errors, the Result node output) of the given executions. No payload data beyond the Result node."""
    api = Api(load_key())
    out = {}
    for eid in a.ids.split(","):
        st, js = api.call("GET", "/api/v1/executions/%s?includeData=true" % eid)
        if st != 200:
            raise SystemExit("GET execution %s failed: HTTP %s" % (eid, st))
        rd = (((js.get("data") or {}).get("resultData")) or {}).get("runData") or {}
        nodes = {}
        for name, runs in rd.items():
            r = runs[-1]
            nodes[name] = {"status": r.get("executionStatus"), "error": bool(r.get("error")), "items_out": sum(len(c) for c in ((r.get("data") or {}).get("main") or []) if c)}
        res_node = next((n for n in rd if n.startswith("Result:")), None)
        res_json = None
        if res_node:
            res_json = rd[res_node][-1]["data"]["main"][0][0]["json"]
        out[eid] = {"workflowId": js.get("workflowId"), "status": js.get("status"), "finished": js.get("finished"), "mode": js.get("mode"), "startedAt": js.get("startedAt"), "stoppedAt": js.get("stoppedAt"),
                    "error_at_workflow_level": bool(((js.get("data") or {}).get("resultData") or {}).get("error")), "nodes_executed": nodes, "result_node": res_node, "result_json": res_json}
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, indent=1)
    print("detail written for", len(out), "execution(s)")
    return 0


def cmd_cleanup(a):
    api = Api(load_key())
    for w in list_workflows(api):
        if w["name"].startswith(HARNESS_PREFIX):
            api.call("POST", "/api/v1/workflows/%s/deactivate" % w["id"])
            print("deleted leftover harness:", w["id"], api.call("DELETE", "/api/v1/workflows/%s" % w["id"])[0])
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("probe")
    p = sub.add_parser("import"); p.add_argument("--credential-id", required=True)
    p = sub.add_parser("run"); p.add_argument("--runs", required=True); p.add_argument("--out", required=True)
    p.add_argument("--cases", default=""); p.add_argument("--steps", default=""); p.add_argument("--tag", default="all")
    sub.add_parser("cleanup")
    p = sub.add_parser("detail"); p.add_argument("--ids", required=True); p.add_argument("--out", required=True)
    a = ap.parse_args()
    sys.exit({"probe": cmd_probe, "import": cmd_import, "run": cmd_run, "cleanup": cmd_cleanup, "detail": cmd_detail}[a.cmd](a))
