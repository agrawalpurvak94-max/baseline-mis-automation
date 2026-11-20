"""Live n8n driver for MIS-WF-6 - Master Orchestrator ONLY. Mirrors mis_wf5_live.py.
n8n public API only (X-N8N-API-KEY from N8N_API_KEY or C:\\Medreich-Replica\\secrets\\n8n_api_key.
txt); the key is never printed, logged or written. Only the workflow named
'MIS-WF-6 - Master Orchestrator' and a harness named 'MIS-WF6-TEST-Harness (temporary)' are ever
created, activated, executed, deactivated or deleted by this tool -- it never creates, modifies or
deletes MIS-WF-1..5 themselves, only reads their ids and (transiently, for the duration of the run)
their active flag, restoring each to its original state afterward.

Commands:
  status   read-only: prints whether MIS-WF-6 exists, its id, active flag, and whether all five
           children (MIS-WF-1..5) are present (required before import/run).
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

WF_NAME = "MIS-WF-6 - Master Orchestrator"
WF_JSON = os.path.join(REPO, "n8n", "workflows", "MIS-WF-6 - Master Orchestrator.json")
HARNESS = "MIS-WF6-TEST-Harness (temporary)"
_NS = uuid.UUID("7a1c4e8d-3f6b-4d2a-9e5c-1b8f6a2d4c7e")   # same namespace build_mis_wf6.py uses

CHILD_NAMES = {
    "WF-1": "MIS-WF-1 - Inputs",
    "WF-2": "MIS-WF-2 - TB Current Month",
    "WF-3": "MIS-WF-3 - Mapping Currency Budget",
    "WF-4": "MIS-WF-4 - Aggregation Report Generation",
    "WF-5": "MIS-WF-5 - Plant-Level Reporting",
}
PLACEHOLDER_BY_CHILD = {
    "WF-1": "REPLACE_WITH_MIS_WF1_ID", "WF-2": "REPLACE_WITH_MIS_WF2_ID",
    "WF-3": "REPLACE_WITH_MIS_WF3_ID", "WF-4": "REPLACE_WITH_MIS_WF4_ID",
    "WF-5": "REPLACE_WITH_MIS_WF5_ID",
}


def _load_wf():
    with open(WF_JSON, encoding="utf-8") as fh:
        return json.load(fh)


def bind(wf, sql_id, fas_id, wbb_id, child_ids):
    """child_ids: {'WF-1': real_id, ..., 'WF-5': real_id}."""
    by_name = {"Medreich MIS \u2014 Dev": sql_id,
               "Medreich MIS File Service API Key": fas_id,
               "Medreich MIS Workbook Builder API Key": wbb_id}
    nodes = json.loads(json.dumps(wf["nodes"]))
    for n in nodes:
        for ctype, ref in (n.get("credentials") or {}).items():
            if ref["name"] not in by_name:
                raise SystemExit("unexpected credential name on node %s: %s" % (n["name"], ref["name"]))
            ref["id"] = by_name[ref["name"]]
        if n["type"] == "n8n-nodes-base.executeWorkflow":
            placeholder = n["parameters"]["workflowId"]["value"]
            matches = [wf_code for wf_code, ph in PLACEHOLDER_BY_CHILD.items() if ph == placeholder]
            if not matches:
                raise SystemExit("unexpected Execute Workflow placeholder on node %s: %s" % (n["name"], placeholder))
            n["parameters"]["workflowId"]["value"] = child_ids[matches[0]]
    st = {k: v for k, v in wf["settings"].items() if k in API_SETTINGS}
    st.update({"saveDataSuccessExecution": "all", "saveDataErrorExecution": "all"})
    return {"name": wf["name"], "nodes": nodes, "connections": wf["connections"], "settings": st}


def _children_status(api):
    existing = {w["name"]: w for w in list_workflows(api)}
    out = {}
    for wf_code, name in CHILD_NAMES.items():
        w = existing.get(name)
        out[wf_code] = {"present": bool(w), "id": w["id"] if w else None, "active": w.get("active") if w else None}
    return out


def cmd_status(a):
    api = Api(load_key())
    existing = {w["name"]: w for w in list_workflows(api)}
    w = existing.get(WF_NAME)
    print(json.dumps({"exists": bool(w), "id": w["id"] if w else None, "active": w.get("active") if w else None,
                       "children": _children_status(api)}))
    return 0


def cmd_import(a):
    api = Api(load_key())
    existing = {w["name"]: w for w in list_workflows(api)}
    if WF_NAME in existing and not a.update:
        print(json.dumps({"id": existing[WF_NAME]["id"], "action": "already present - not duplicated"}))
        return 0
    children = _children_status(api)
    missing = [c for c, s in children.items() if not s["present"]]
    if missing:
        raise SystemExit("cannot import MIS-WF-6: missing child workflow(s): %s" % missing)
    wf = bind(_load_wf(), a.sql_credential_id, a.fas_credential_id, a.wbb_credential_id,
              {c: children[c]["id"] for c in children})
    if WF_NAME in existing and a.update:
        # --update: PUT the new node/connection definition onto the SAME workflow id (the
        # generator's node count changed -- 17 -> 21, the finalization chain -- but the
        # workflow identity and any execution history stay with the same id, same convention
        # as every other phase's own re-import-after-a-fix).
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
        {"id": nid("set"), "name": "Shape Payload", "type": "n8n-nodes-base.set", "typeVersion": 3.4,
         "position": [240, 0],
         "parameters": {"assignments": {"assignments": assigns}, "options": {}}},
        {"id": nid("ex"), "name": "Run MIS-WF-6", "type": "n8n-nodes-base.executeWorkflow", "typeVersion": 1.1,
         "position": [480, 0],
         "parameters": {"workflowId": {"__rl": True, "value": wf_id, "mode": "id"}, "options": {}}},
    ]
    conns = {"Webhook": {"main": [[{"node": "Shape Payload", "type": "main", "index": 0}]]},
             "Shape Payload": {"main": [[{"node": "Run MIS-WF-6", "type": "main", "index": 0}]]}}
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
        raise SystemExit("MIS-WF-6 - Master Orchestrator is not imported yet; run 'import' first")
    wf_id = existing[WF_NAME]["id"]
    was_active = existing[WF_NAME].get("active")
    children = _children_status(api)
    child_was_active = {c: s["active"] for c, s in children.items()}

    started = datetime.datetime.now(datetime.timezone.utc).isoformat()
    st, js = api.call("GET", "/api/v1/executions?workflowId=%s&limit=250" % wf_id)
    if st != 200:
        raise SystemExit("GET /executions failed: HTTP %s %s" % (st, js))
    before = {e["id"] for e in js.get("data", [])}
    path = "mis-wf6-live-" + uuid.uuid4().hex + uuid.uuid4().hex
    payload = {"reporting_period": getattr(a, "period", "2026-07"), "mode": "TEST", "company_code": "1000"}
    if getattr(a, "file_name", None):
        payload["file_name"] = a.file_name
    if getattr(a, "wf4_output_file_name", None):
        payload["wf4_output_file_name"] = a.wf4_output_file_name
    if getattr(a, "raw_tb_sheet", None):
        payload["raw_tb_source_sheet"] = a.raw_tb_sheet
    if getattr(a, "require_budget", None) is not None:
        payload["require_budget"] = a.require_budget
    st, js = api.call("POST", "/api/v1/workflows", harness(wf_id, path, payload))
    if st not in (200, 201):
        raise SystemExit("harness import failed: HTTP %s %s" % (st, js))
    hid = js["id"]
    response = None
    activated_children = []
    try:
        # Found live (2026-10-29): n8n refuses to publish/activate a workflow whose
        # Execute-Workflow nodes reference an UNPUBLISHED sub-workflow ("Cannot publish workflow:
        # Node ... references workflow ... which is not published"). Every one of MIS-WF-6's five
        # children must therefore be activated BEFORE MIS-WF-6 itself -- the reverse of the order
        # every prior phase's own driver needed (they had no Execute-Workflow children of their
        # own). Documented in docs/migration/phase-8-wf6-offline.md.
        for c, s in children.items():
            if not s["active"]:
                st2, js2 = api.call("POST", "/api/v1/workflows/%s/activate" % s["id"])
                if st2 != 200:
                    raise SystemExit("could not activate child %s: HTTP %s %s" % (c, st2, js2))
                activated_children.append(c)
        st, js = api.call("POST", "/api/v1/workflows/%s/activate" % wf_id)
        if st != 200:
            raise SystemExit("could not publish MIS-WF-6: HTTP %s %s" % (st, js))
        st, js = api.call("POST", "/api/v1/workflows/%s/activate" % hid)
        if st != 200:
            raise SystemExit("harness activation failed: HTTP %s %s" % (st, js))
        t0 = datetime.datetime.now(datetime.timezone.utc)
        # Bumped from 900s (prior phase-8 green run, 5 children only) to 1200s: the finalization
        # chain added after Finish WF-6 (prepare combined payload, build the 10-tab workbook,
        # publish, record + dormant audit) is a genuine additional sequential cost on top of the
        # original 5-child chain, not assumed free.
        st, js = api.call("POST", "/webhook/" + path, {}, auth=False, timeout=1200)
        secs = (datetime.datetime.now(datetime.timezone.utc) - t0).total_seconds()
        response = {"http": st, "seconds": round(secs, 1), "body": js}
        print("MIS-WF-6 -> HTTP", st, "%.0fs" % secs, json.dumps(js, default=str)[:400])
    finally:
        api.call("POST", "/api/v1/workflows/%s/deactivate" % hid)
        print("harness deleted:", api.call("DELETE", "/api/v1/workflows/%s" % hid)[0])
        for c in activated_children:
            api.call("POST", "/api/v1/workflows/%s/deactivate" % children[c]["id"])
        if not was_active:
            print("MIS-WF-6 restored inactive:", api.call("POST", "/api/v1/workflows/%s/deactivate" % wf_id)[0])
    st, js = api.call("GET", "/api/v1/executions?workflowId=%s&limit=250" % wf_id)
    execs = {e["id"]: detail(api, e["id"]) for e in js.get("data", []) if e["id"] not in before}
    active_after = api.call("GET", "/api/v1/workflows/%s" % wf_id)[1].get("active")
    children_active_after = {c: api.call("GET", "/api/v1/workflows/%s" % s["id"])[1].get("active")
                             for c, s in children.items()}
    os.makedirs(a.out, exist_ok=True)
    p = os.path.join(a.out, "live_wf6_%s.json" % a.tag)
    if os.path.exists(p):
        raise SystemExit("evidence exists (never overwritten): " + p)
    json.dump({"started_utc": started, "workflow_id": wf_id, "active_after": active_after,
               "children_active_after": children_active_after, "response": response, "executions": execs},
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
    p.add_argument("--update", action="store_true",
                    help="update the existing MIS-WF-6 workflow in place instead of skipping")
    p = sub.add_parser("run")
    p.add_argument("--out", required=True)
    p.add_argument("--tag", required=True)
    # Additive, disclosed (2026-11-04 five-month test): prior to this, cmd_run always sent the
    # literal payload {"reporting_period": "2026-07", "mode": "TEST", "company_code": "1000"} --
    # every live run of MIS-WF-6, including every one this project has ever documented as a
    # success, therefore processed the SAME single 2026-07 POC sample file regardless of what
    # "period" meant in that run's own evidence. These three optional overrides let a caller name
    # a different period/file/hand-off name per run; omitting all three reproduces the exact prior
    # payload byte-for-byte.
    p.add_argument("--period", default="2026-07")
    p.add_argument("--file-name", default=None,
                    help="RAW TB file name as already served under File Service Input/ "
                         "(omit to keep the default MIS_RAWTB_2026-07.xlsx)")
    p.add_argument("--wf4-output-file-name", default=None,
                    help="WF-4 output hand-off file name as already served under File Service "
                         "Input/ (omit to keep the default MIS_WF4OUTPUT_2026-07.xlsx)")
    p.add_argument("--raw-tb-sheet", default=None,
                    help="RAW TB worksheet name inside file-name, if different from 'RAW TB'")
    p.add_argument("--require-budget", default=None, choices=["0", "1"],
                    help="0 skips every budget-sheet/budget-content structural check (real "
                         "monthly exports with no separate Budget tab); omit to keep default 1")
    a = ap.parse_args()
    sys.exit({"status": cmd_status, "import": cmd_import, "run": cmd_run}[a.cmd](a))
