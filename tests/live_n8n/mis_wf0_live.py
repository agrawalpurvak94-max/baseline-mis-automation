"""Live n8n driver for the VISIBLE MIS workflows (MIS-WF-0.1 / MIS-WF-0.2). n8n public API only (X-N8N-API-KEY from N8N_API_KEY or repo\\secrets); keys are never
printed, logged or written. Only objects whose name starts with 'MIS-WF-0.' or 'MIS-TEST-Harness' or the two 'Medreich MIS ...' credentials are ever created,
activated, executed or deleted. Commands:
  credentials                  create the n8n credentials 'Medreich MIS File Service API Key' / 'Medreich MIS Workbook Builder API Key' (httpHeaderAuth X-API-Key) from
                               C:\\Medreich-Replica\\secrets\\mis_fas_api_key.txt / mis_wbb_api_key.txt, unless already recorded in the state file.
  import --sql-credential-id   import MIS-WF-0.1 then MIS-WF-0.2 (its 'Run WF-0.1' bound to the new id) as INACTIVE workflows; skipped if the name exists.
  run --requests R.json --out DIR --tag T
                               execute each request {id, workflow: WF-0.1|WF-0.2, period, mode, data_classification} through a TEMPORARY harness (random-path webhook ->
                               Execute Workflow); the MIS workflows are published only for the duration and restored to inactive; the harness is deleted.
                               Writes DIR/live_<T>.json: webhook responses + every MIS execution started during the run with its node-level detail."""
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
import build_mis_wf0 as gen_v1         # noqa: E402
import build_mis_wf0_v2 as gen_v2      # noqa: E402
from n8n_live import Api, load_key, list_workflows, API_SETTINGS   # noqa: E402

SECRETS = r"C:\Medreich-Replica\secrets"
STATE = os.path.join(os.path.dirname(REPO), "test-output", "state", "mis_n8n_ids.json")
CREDS = {"Medreich MIS File Service API Key": "mis_fas_api_key.txt", "Medreich MIS Workbook Builder API Key": "mis_wbb_api_key.txt"}
HOSTS = {"Medreich MIS File Service API Key": "medreich-mis-file-service", "Medreich MIS Workbook Builder API Key": "medreich-mis-workbook-builder"}   # each key usable only for its own MIS host
HARNESS = "MIS-TEST-Harness (temporary)"
gen = gen_v1          # the generator in use: v1 (43 / 47 nodes, validated) or v2 (compact, DL-034); chosen by --gen
WFKEY = "workflows"   # state-file key of the workflow ids of the chosen generator


def state():
    return json.load(open(STATE, encoding="utf-8")) if os.path.exists(STATE) else {}


def save_state(s):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump(s, open(STATE, "w", encoding="utf-8"), indent=1)


def cmd_credentials(a):
    api, s = Api(load_key()), state()
    s.setdefault("credentials", {})
    for name, f in CREDS.items():
        if name in s["credentials"]:
            print(name, "already created:", s["credentials"][name])
            continue
        key = open(os.path.join(SECRETS, f), encoding="utf-8").read().strip()
        st, js = api.call("POST", "/api/v1/credentials", {"name": name, "type": "httpHeaderAuth", "data": {"name": "X-API-Key", "value": key,
                                                                                                        "allowedHttpRequestDomains": "domains", "allowedDomains": HOSTS[name]}})
        del key
        if st not in (200, 201):
            raise SystemExit("credential %s not created: HTTP %s %s" % (name, st, {k: v for k, v in (js or {}).items() if k != "data"}))
        s["credentials"][name] = js["id"]
        save_state(s)
        print(name, "created:", js["id"])
    return 0


def bind(wf, ids):
    nodes = json.loads(json.dumps(wf["nodes"]))
    for n in nodes:
        for ctype, ref in (n.get("credentials") or {}).items():
            ref["id"] = ids[ref["name"]]
        if n["type"] == "n8n-nodes-base.executeWorkflow":
            n["parameters"]["workflowId"]["value"] = ids["MIS-WF-0.1"]
    st = {k: v for k, v in wf["settings"].items() if k in API_SETTINGS}
    st.update({"saveDataSuccessExecution": "all", "saveDataErrorExecution": "all"})
    return {"name": wf["name"], "nodes": nodes, "connections": wf["connections"], "settings": st}


def cmd_import(a):
    api, s = Api(load_key()), state()
    ids = dict(s.get("credentials", {}))
    ids["Medreich MIS \u2014 Dev"] = a.sql_credential_id
    if set(CREDS) - set(ids):
        raise SystemExit("run 'credentials' first")
    existing = {w["name"]: w["id"] for w in list_workflows(api)}
    s.setdefault(WFKEY, {})
    for name in (gen.WF01, gen.WF02):
        if name in existing:
            s[WFKEY][name] = existing[name]
            print(name, "already present:", existing[name], "(not duplicated)")
            continue
        wf = json.loads(gen.build_all()[name + ".json"])
        ids["MIS-WF-0.1"] = s[WFKEY].get(gen.WF01, "")
        st, js = api.call("POST", "/api/v1/workflows", bind(wf, ids))
        if st not in (200, 201):
            raise SystemExit("import of %s failed: HTTP %s %s" % (name, st, js))
        s[WFKEY][name] = js["id"]
        save_state(s)
        print(name, "imported inactive:", js["id"])
    return 0


def cmd_update(a):
    """re-deploy the regenerated MIS-WF-0.1 / 0.2 onto their EXISTING ids (from the state file); they stay inactive"""
    api, s = Api(load_key()), state()
    ids = dict(s["credentials"])
    ids["Medreich MIS — Dev"] = a.sql_credential_id
    ids["MIS-WF-0.1"] = s[WFKEY][gen.WF01]
    for name in (gen.WF01, gen.WF02):
        wid = s[WFKEY][name]
        st, cur = api.call("GET", "/api/v1/workflows/%s" % wid)
        if st != 200 or cur.get("name") != name:
            raise SystemExit("refusing to update %s: not the MIS workflow recorded in the state file" % wid)
        st, js = api.call("PUT", "/api/v1/workflows/%s" % wid, bind(json.loads(gen.build_all()[name + ".json"]), ids))
        if st != 200:
            raise SystemExit("update of %s failed: HTTP %s %s" % (name, st, js))
        print(name, "updated:", wid, "active:", js.get("active"))
    return 0


def harness(id01, id02, path):
    nid = lambda x: str(uuid.uuid5(gen_v1.NS, HARNESS + "|" + x))
    ex = lambda n, wid, pos: {"id": nid(n), "name": n, "type": "n8n-nodes-base.executeWorkflow", "typeVersion": 1.1, "position": pos,
                              "parameters": {"workflowId": {"__rl": True, "value": wid, "mode": "id"}, "options": {}}}
    f = lambda k: {"id": nid(k), "name": k, "value": "={{ $json.body.%s }}" % k, "type": "string"}
    nodes = [{"id": nid("hook"), "name": "Webhook", "type": "n8n-nodes-base.webhook", "typeVersion": 2, "position": [0, 0], "webhookId": nid("wh"),
              "parameters": {"httpMethod": "POST", "path": path, "responseMode": "lastNode", "options": {}}},
             {"id": nid("set"), "name": "Run Request", "type": "n8n-nodes-base.set", "typeVersion": 3.4, "position": [220, 0],
              "parameters": {"assignments": {"assignments": [f("period"), f("mode"), f("data_classification"), {"id": nid("submission_label"), "name": "submission_label", "value": "={{ $json.body.submission_label ?? \"\" }}", "type": "string"}]}, "options": {}}},
             {"id": nid("if"), "name": "Which workflow?", "type": "n8n-nodes-base.if", "typeVersion": 2, "position": [440, 0],
              "parameters": {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict"},
                                            "conditions": [{"id": nid("c"), "leftValue": "={{ $('Webhook').first().json.body.workflow }}", "rightValue": "WF-0.1",
                                                            "operator": {"type": "string", "operation": "equals"}}], "combinator": "and"}, "options": {}}},
             ex("Run MIS-WF-0.1", id01, [660, -100]), ex("Run MIS-WF-0.2", id02, [660, 100])]
    c = lambda b: {"node": b, "type": "main", "index": 0}
    return {"name": HARNESS, "nodes": nodes, "connections": {"Webhook": {"main": [[c("Run Request")]]}, "Run Request": {"main": [[c("Which workflow?")]]},
                                                               "Which workflow?": {"main": [[c("Run MIS-WF-0.1")], [c("Run MIS-WF-0.2")]]}},
            "settings": {"executionOrder": "v1", "saveDataSuccessExecution": "all", "saveDataErrorExecution": "all"}}


def detail(api, eid):
    st, js = api.call("GET", "/api/v1/executions/%s?includeData=true" % eid, timeout=300)
    if st != 200:
        return {"error": "HTTP %s" % st}
    rd = (((js.get("data") or {}).get("resultData")) or {})
    run = rd.get("runData") or {}
    nodes = {}
    for name, runs in run.items():
        r = runs[-1]
        outs = ((r.get("data") or {}).get("main") or [])
        nodes[name] = {"status": r.get("executionStatus"), "error": (r.get("error") or {}).get("message") if r.get("error") else None,
                       "items_out": [len(o) if o else 0 for o in outs]}
    last = rd.get("lastNodeExecuted")
    last_json = None
    try:
        last_json = run[last][-1]["data"]["main"][0][0]["json"] if last and run[last][-1].get("data") else None
    except (KeyError, IndexError, TypeError):
        pass
    if isinstance(last_json, dict):
        last_json = {k: (v if len(json.dumps(v, default=str)) < 2000 else "<%d chars>" % len(json.dumps(v, default=str))) for k, v in last_json.items()}
    return {"workflowId": js.get("workflowId"), "status": js.get("status"), "finished": js.get("finished"), "mode": js.get("mode"), "startedAt": js.get("startedAt"),
            "stoppedAt": js.get("stoppedAt"), "workflow_error": (rd.get("error") or {}).get("message"), "last_node": last, "last_node_json": last_json, "nodes": nodes}


def cmd_run(a):
    api, s = Api(load_key()), state()
    id01, id02 = s[WFKEY][gen.WF01], s[WFKEY][gen.WF02]
    reqs = json.load(open(a.requests, encoding="utf-8-sig"))["requests"]
    started = datetime.datetime.now(datetime.timezone.utc).isoformat()
    before = {}
    for wid in (id01, id02):
        st, js = api.call("GET", "/api/v1/executions?workflowId=%s&limit=250" % wid)
        before[wid] = {e["id"] for e in js.get("data", [])}
    path = "mis-live-" + uuid.uuid4().hex + uuid.uuid4().hex
    st, js = api.call("POST", "/api/v1/workflows", harness(id01, id02, path))
    if st not in (200, 201):
        raise SystemExit("harness import failed: HTTP %s %s" % (st, js))
    hid, responses = js["id"], []
    try:
        for wid in (id01, id02):            # sub-workflows must be published while an active workflow references them; restored below
            st, js = api.call("POST", "/api/v1/workflows/%s/activate" % wid)
            if st != 200:
                raise SystemExit("could not publish %s: HTTP %s %s" % (wid, st, js))
        st, js = api.call("POST", "/api/v1/workflows/%s/activate" % hid)
        if st != 200:
            raise SystemExit("harness activation failed: HTTP %s %s" % (st, js))
        for r in reqs:
            t0 = datetime.datetime.now(datetime.timezone.utc)
            st, js = api.call("POST", "/webhook/" + path, {k: r.get(k, "") for k in ("workflow", "period", "mode", "data_classification", "submission_label")}, auth=False, timeout=3600)
            secs = (datetime.datetime.now(datetime.timezone.utc) - t0).total_seconds()
            responses.append({"request": r, "http": st, "seconds": round(secs, 1), "body": js})
            print(r["id"], r["workflow"], r["period"], r["mode"], "-> HTTP", st, "%.0fs" % secs, json.dumps(js, default=str)[:300])
    finally:
        api.call("POST", "/api/v1/workflows/%s/deactivate" % hid)
        print("harness deleted:", api.call("DELETE", "/api/v1/workflows/%s" % hid)[0])
        for wid in (id01, id02):
            print("restored inactive:", wid, api.call("POST", "/api/v1/workflows/%s/deactivate" % wid)[0])
    execs = {}
    for wid in (id01, id02):
        st, js = api.call("GET", "/api/v1/executions?workflowId=%s&limit=250" % wid)
        for e in js.get("data", []):
            if e["id"] not in before[wid]:
                execs[e["id"]] = detail(api, e["id"])
    st, js = api.call("GET", "/api/v1/workflows/%s" % id01)
    active_after = {wid: api.call("GET", "/api/v1/workflows/%s" % wid)[1].get("active") for wid in (id01, id02)}
    os.makedirs(a.out, exist_ok=True)
    p = os.path.join(a.out, "live_%s.json" % a.tag)
    if os.path.exists(p):
        raise SystemExit("evidence exists (never overwritten): " + p)
    json.dump({"started_utc": started, "workflow_ids": {gen.WF01: id01, gen.WF02: id02}, "active_after": active_after, "responses": responses, "executions": execs},
              open(p, "w", encoding="utf-8", newline="\n"), indent=1, default=str)
    print("executions recorded:", len(execs), "->", p, "| active after:", active_after)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("credentials")
    p = sub.add_parser("import"); p.add_argument("--sql-credential-id", required=True)
    p = sub.add_parser("update"); p.add_argument("--sql-credential-id", required=True)
    p = sub.add_parser("run"); p.add_argument("--requests", required=True); p.add_argument("--out", required=True); p.add_argument("--tag", required=True)
    for sp in sub.choices.values():
        sp.add_argument("--gen", choices=("v1", "v2"), default="v1")
    a = ap.parse_args()
    if a.gen == "v2":
        gen, WFKEY = gen_v2, "workflows_v2"
    sys.exit({"credentials": cmd_credentials, "import": cmd_import, "update": cmd_update, "run": cmd_run}[a.cmd](a))
