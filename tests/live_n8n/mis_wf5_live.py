"""Live n8n driver for MIS-WF-5 - Plant-Level Reporting ONLY. Mirrors mis_wf4_live.py.
n8n public API only (X-N8N-API-KEY from N8N_API_KEY or C:\\Medreich-Replica\\secrets\\n8n_api_key.
txt); the key is never printed, logged or written. Only the workflow named
'MIS-WF-5 - Plant-Level Reporting' and a harness named 'MIS-WF5-TEST-Harness (temporary)' are ever
created, activated, executed, deactivated or deleted by this tool. WF-5 is independent of
WF-0/WF-1/WF-2/WF-3/WF-4: no Execute-Workflow chaining to any of them, and (deliberately, this
phase) no trigger wiring to WF-6 either.

Commands:
  status   read-only: prints whether MIS-WF-5 - Plant-Level Reporting exists, its id and active flag.
  import   --sql-credential-id ID --fas-credential-id ID --wbb-credential-id ID
  run      --out DIR --tag T
"""
import argparse
import datetime
import json
import os
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "n8n"))
sys.path.insert(0, HERE)
from n8n_live import Api, load_key, list_workflows, API_SETTINGS  # noqa: E402

WF_NAME = "MIS-WF-5 - Plant-Level Reporting"
WF_JSON = os.path.join(REPO, "n8n", "workflows", "MIS-WF-5 - Plant-Level Reporting.json")
HARNESS = "MIS-WF5-TEST-Harness (temporary)"
_NS = uuid.UUID("2b6f1d4a-9c7e-4a3b-8f1d-6e2c5a9b7d3f")   # same namespace build_mis_wf5.py uses


def _load_wf():
    with open(WF_JSON, encoding="utf-8") as fh:
        return json.load(fh)


def bind(wf, sql_id, fas_id, wbb_id):
    by_name = {"Medreich MIS \u2014 Dev": sql_id,
               "Medreich MIS File Service API Key": fas_id,
               "Medreich MIS Workbook Builder API Key": wbb_id}
    nodes = json.loads(json.dumps(wf["nodes"]))
    for n in nodes:
        for ctype, ref in (n.get("credentials") or {}).items():
            if ref["name"] not in by_name:
                raise SystemExit("unexpected credential name on node %s: %s" % (n["name"], ref["name"]))
            ref["id"] = by_name[ref["name"]]
    st = {k: v for k, v in wf["settings"].items() if k in API_SETTINGS}
    st.update({"saveDataSuccessExecution": "all", "saveDataErrorExecution": "all"})
    return {"name": wf["name"], "nodes": nodes, "connections": wf["connections"], "settings": st}


def cmd_status(a):
    api = Api(load_key())
    existing = {w["name"]: w for w in list_workflows(api)}
    w = existing.get(WF_NAME)
    print(json.dumps({"exists": bool(w), "id": w["id"] if w else None, "active": w.get("active") if w else None}))
    return 0


def cmd_import(a):
    api = Api(load_key())
    existing = {w["name"]: w for w in list_workflows(api)}
    if WF_NAME in existing and not getattr(a, "update", False):
        print(json.dumps({"id": existing[WF_NAME]["id"], "action": "already present - not duplicated"}))
        return 0
    wf = bind(_load_wf(), a.sql_credential_id, a.fas_credential_id, a.wbb_credential_id)
    if WF_NAME in existing and getattr(a, "update", False):
        # --update: PUT the regenerated node/connection definition onto the SAME workflow id,
        # same convention mis_wf6_live.py already uses -- the workflow identity (and WF-6's own
        # fixed-id reference to it) stays put across a node-level fix (Workbook Service
        # Consolidation task, 2026-11-04: Publish Output now targets /files/intermediate/).
        wf_id = existing[WF_NAME]["id"]
        st, js = api.call("PUT", "/api/v1/workflows/%s" % wf_id, wf)
        if st not in (200, 201):
            raise SystemExit("update failed: HTTP %s %s" % (st, js))
        print(json.dumps({"id": js["id"], "action": "updated in place"}))
        return 0
    st, js = api.call("POST", "/api/v1/workflows", wf)
    if st not in (200, 201):
        raise SystemExit("import failed: HTTP %s %s" % (st, js))
    print(json.dumps({"id": js["id"], "action": "imported inactive"}))
    return 0


def harness(wf_id, path, payload):
    nid = lambda s: str(uuid.uuid5(_NS, HARNESS + "|" + s))
    assigns = [{"id": nid("a_" + k), "name": k, "value": v, "type": "string"} for k, v in payload.items()]
    nodes = [
        {"id": nid("hook"), "name": "Webhook", "type": "n8n-nodes-base.webhook", "typeVersion": 2,
         "position": [0, 0], "webhookId": nid("wh"),
         "parameters": {"httpMethod": "POST", "path": path, "responseMode": "lastNode", "options": {}}},
        {"id": nid("set"), "name": "Shape WF-6 Payload", "type": "n8n-nodes-base.set", "typeVersion": 3.4,
         "position": [240, 0],
         "parameters": {"assignments": {"assignments": assigns}, "options": {}}},
        {"id": nid("ex"), "name": "Run MIS-WF-5", "type": "n8n-nodes-base.executeWorkflow", "typeVersion": 1.1,
         "position": [480, 0],
         "parameters": {"workflowId": {"__rl": True, "value": wf_id, "mode": "id"}, "options": {}}},
    ]
    conns = {"Webhook": {"main": [[{"node": "Shape WF-6 Payload", "type": "main", "index": 0}]]},
             "Shape WF-6 Payload": {"main": [[{"node": "Run MIS-WF-5", "type": "main", "index": 0}]]}}
    return {"name": HARNESS, "nodes": nodes, "connections": conns,
            "settings": {"executionOrder": "v1", "saveDataSuccessExecution": "all", "saveDataErrorExecution": "all"}}


def detail(api, eid):
    st, js = api.call("GET", "/api/v1/executions/%s?includeData=true" % eid, timeout=300)
    if st != 200:
        return {"error": "HTTP %s" % st}
    rd = ((js.get("data") or {}).get("resultData")) or {}
    run = rd.get("runData") or {}
    nodes = {}
    for name, runs in run.items():
        r = runs[-1]
        outs = (r.get("data") or {}).get("main") or []
        nodes[name] = {"status": r.get("executionStatus"),
                        "error": (r.get("error") or {}).get("message") if r.get("error") else None,
                        "items_out": [len(o) if o else 0 for o in outs]}
    last = rd.get("lastNodeExecuted")
    last_json = None
    try:
        last_json = run[last][-1]["data"]["main"][0][0]["json"] if last and run[last][-1].get("data") else None
    except (KeyError, IndexError, TypeError):
        pass
    if isinstance(last_json, dict):
        last_json = {k: (v if len(json.dumps(v, default=str)) < 2000 else "<%d chars>" % len(json.dumps(v, default=str)))
                     for k, v in last_json.items()}
    return {"workflowId": js.get("workflowId"), "status": js.get("status"), "finished": js.get("finished"),
            "mode": js.get("mode"), "startedAt": js.get("startedAt"), "stoppedAt": js.get("stoppedAt"),
            "workflow_error": (rd.get("error") or {}).get("message"), "last_node": last, "last_node_json": last_json,
            "nodes": nodes}


def cmd_run(a):
    api = Api(load_key())
    existing = {w["name"]: w for w in list_workflows(api)}
    if WF_NAME not in existing:
        raise SystemExit("MIS-WF-5 - Plant-Level Reporting is not imported yet; run 'import' first")
    wf_id = existing[WF_NAME]["id"]
    was_active = existing[WF_NAME].get("active")
    started = datetime.datetime.now(datetime.timezone.utc).isoformat()
    st, js = api.call("GET", "/api/v1/executions?workflowId=%s&limit=250" % wf_id)
    if st != 200:
        raise SystemExit("GET /executions failed: HTTP %s %s" % (st, js))
    before = {e["id"] for e in js.get("data", [])}
    path = "mis-wf5-live-" + uuid.uuid4().hex + uuid.uuid4().hex
    payload = {
        "reporting_period": "2026-07", "mode": "TEST", "company_code": "1000",
        "wf4_output_file_name": "MIS_WF4OUTPUT_2026-07.xlsx",
    }
    st, js = api.call("POST", "/api/v1/workflows", harness(wf_id, path, payload))
    if st not in (200, 201):
        raise SystemExit("harness import failed: HTTP %s %s" % (st, js))
    hid = js["id"]
    response = None
    try:
        st, js = api.call("POST", "/api/v1/workflows/%s/activate" % wf_id)
        if st != 200:
            raise SystemExit("could not publish MIS-WF-5: HTTP %s %s" % (st, js))
        st, js = api.call("POST", "/api/v1/workflows/%s/activate" % hid)
        if st != 200:
            raise SystemExit("harness activation failed: HTTP %s %s" % (st, js))
        t0 = datetime.datetime.now(datetime.timezone.utc)
        st, js = api.call("POST", "/webhook/" + path, {}, auth=False, timeout=600)
        secs = (datetime.datetime.now(datetime.timezone.utc) - t0).total_seconds()
        response = {"http": st, "seconds": round(secs, 1), "body": js}
        print("MIS-WF-5 -> HTTP", st, "%.0fs" % secs, json.dumps(js, default=str)[:400])
    finally:
        api.call("POST", "/api/v1/workflows/%s/deactivate" % hid)
        print("harness deleted:", api.call("DELETE", "/api/v1/workflows/%s" % hid)[0])
        if not was_active:
            print("MIS-WF-5 restored inactive:", api.call("POST", "/api/v1/workflows/%s/deactivate" % wf_id)[0])
    st, js = api.call("GET", "/api/v1/executions?workflowId=%s&limit=250" % wf_id)
    execs = {e["id"]: detail(api, e["id"]) for e in js.get("data", []) if e["id"] not in before}
    active_after = api.call("GET", "/api/v1/workflows/%s" % wf_id)[1].get("active")
    os.makedirs(a.out, exist_ok=True)
    p = os.path.join(a.out, "live_wf5_%s.json" % a.tag)
    if os.path.exists(p):
        raise SystemExit("evidence exists (never overwritten): " + p)
    json.dump({"started_utc": started, "workflow_id": wf_id, "active_after": active_after,
               "response": response, "executions": execs},
              open(p, "w", encoding="utf-8", newline="\n"), indent=1, default=str)
    print("executions recorded:", len(execs), "->", p, "| active after:", active_after)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    p = sub.add_parser("import")
    p.add_argument("--sql-credential-id", required=True)
    p.add_argument("--fas-credential-id", required=True)
    p.add_argument("--wbb-credential-id", required=True)
    p.add_argument("--update", action="store_true")
    p = sub.add_parser("run")
    p.add_argument("--out", required=True)
    p.add_argument("--tag", required=True)
    a = ap.parse_args()
    sys.exit({"status": cmd_status, "import": cmd_import, "run": cmd_run}[a.cmd](a))
