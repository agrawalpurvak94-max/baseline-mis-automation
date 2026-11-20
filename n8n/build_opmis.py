"""Deterministic generator for the thin OPMIS n8n workflows (SQL Server does the work; n8n only triggers, calls ONE stored procedure, gates on `proceed`).
No Code nodes, no financial arithmetic, no secrets: the SQL credential is referenced by NAME (placeholder id, bound at import time to the runtime
credential for mis_n8n_app). Output: n8n/workflows/<name>.json. Re-running produces byte-identical files.
Usage: python n8n/build_opmis.py          (writes the files)      /      import build_opmis; build_opmis.build_all() -> {filename: json_text}"""
import json
import os
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "workflows")
NS = uuid.UUID("5b0c8f7e-7d4e-4a54-9a63-6d1b0a0f4b11")
CRED_TYPE = "microsoftSql"
CRED_NAME = "Medreich MIS — Dev"                              # the dedicated MIS SQL credential (login mis_n8n_app, database MedreichMIS_Dev); the id below is a placeholder, never a secret
CRED_ID = "REPLACE_AT_IMPORT"
RUN_ID_REGEX = r"^MED-MIS-\d{8}-\d{6}-[0-9a-f]{6}$"


def _id(wf, node):
    return str(uuid.uuid5(NS, wf + "|" + node))


def sql_step_workflow(code, title, procedure, description):
    """Trigger -> validate run_id format -> EXEC <procedure> -> IF proceed -> terminal result (PASS / FAIL, never throws on a business FAIL)."""
    name = "OPMIS-%s - %s" % (code, title)
    nodes, conns = [], {}

    def node(n, typ, ver, params, pos, **extra):
        d = {"id": _id(name, n), "name": n, "type": typ, "typeVersion": ver, "position": pos, "parameters": params}
        d.update(extra)
        nodes.append(d)
        return n

    t1 = node("When Executed by Another Workflow", "n8n-nodes-base.executeWorkflowTrigger", 1, {}, [0, 0])
    t2 = node("Manual Trigger (non-production)", "n8n-nodes-base.manualTrigger", 1, {}, [0, 200])
    man = node("Manual Input (run_id)", "n8n-nodes-base.set", 3.4,
               {"assignments": {"assignments": [{"id": _id(name, "a1"), "name": "run_id", "value": "", "type": "string"}]}, "options": {}}, [240, 200],
               notes="Non-production only: type the run_id minted by mis.usp_run_create. The orchestrator passes it in production.")
    chk = node("Valid run_id?", "n8n-nodes-base.if", 2,
               {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict"},
                               "conditions": [{"id": _id(name, "c1"), "leftValue": "={{ $json.run_id }}", "rightValue": RUN_ID_REGEX, "operator": {"type": "string", "operation": "regex"}}],
                               "combinator": "and"}, "options": {}}, [480, 100])
    bad = node("Stop: malformed run_id", "n8n-nodes-base.stopAndError", 1,
               {"errorMessage": "run_id is not a MED-MIS-YYYYMMDD-HHMMSS-<rand6> identifier"}, [720, 220])
    sql = node("Run %s" % procedure.split(".")[-1], "n8n-nodes-base.microsoftSql", 1.1,
               {"operation": "executeQuery", "query": "=EXEC %s @run_id = '{{ $json.run_id }}', @n8n_execution_id = '{{ $execution.id ?? '' }}'" % procedure, "options": {}}, [720, 0],
               credentials={CRED_TYPE: {"id": CRED_ID, "name": CRED_NAME}},
               retryOnFail=True, maxTries=3, waitBetweenTries=2000,
               notes="The procedure is idempotent per run_id (a re-run rewrites only this step's rows). Business FAILs are RETURNED, technical errors are raised.")
    gate = node("Gate: proceed?", "n8n-nodes-base.if", 2,
                {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose"},
                                "conditions": [{"id": _id(name, "c2"), "leftValue": "={{ $json.proceed }}", "rightValue": "", "operator": {"type": "boolean", "operation": "true", "singleValue": True}}],
                                "combinator": "and"}, "options": {}}, [960, 0])

    def result(n, ok, pos):
        flds = [("workflow", "OPMIS-" + code, "string"), ("run_id", "={{ $('%s').first().json.run_id }}" % chk, "string"),
                ("status", "={{ $json.status }}", "string"), ("proceed", "={{ $json.proceed }}", "boolean"), ("blocking_count", "={{ $json.blocking_count }}", "number"),
                ("info_count", "={{ $json.info_count }}", "number"), ("rows_in", "={{ $json.rows_in }}", "number"), ("rows_out", "={{ $json.rows_out }}", "number"),
                ("message", "={{ $json.message }}", "string"), ("n8n_execution_id", "={{ $execution.id }}", "string"), ("static_validation_only", False, "boolean")]
        return node(n, "n8n-nodes-base.set", 3.4, {"assignments": {"assignments": [{"id": _id(name, n + k), "name": k, "value": v, "type": t} for k, v, t in flds]}, "options": {}}, pos)

    ok = result("Result: PASS (proceed)", True, [1200, -100])
    fail = result("Result: FAIL (stop the chain)", False, [1200, 100])
    conns[t1] = {"main": [[{"node": chk, "type": "main", "index": 0}]]}
    conns[t2] = {"main": [[{"node": man, "type": "main", "index": 0}]]}
    conns[man] = {"main": [[{"node": chk, "type": "main", "index": 0}]]}
    conns[chk] = {"main": [[{"node": sql, "type": "main", "index": 0}], [{"node": bad, "type": "main", "index": 0}]]}
    conns[sql] = {"main": [[{"node": gate, "type": "main", "index": 0}]]}
    conns[gate] = {"main": [[{"node": ok, "type": "main", "index": 0}], [{"node": fail, "type": "main", "index": 0}]]}
    wf = {"name": name, "nodes": nodes, "connections": conns,
          "settings": {"executionOrder": "v1", "errorWorkflow": "REPLACE_WITH_OPMIS-WF-99_ID", "saveManualExecutions": True, "callerPolicy": "workflowsFromSameOwner"},
          "active": False, "pinData": {},
          "meta": {"description": description, "generator": "n8n/build_opmis.py", "business_logic": "none - all rules live in SQL procedure " + procedure},
          "tags": []}
    return wf


WORKFLOWS = [
    ("WF-0.1", "SAP Input Processing", "mis.usp_wf01_run",
     "Runs WF-0.1 in SQL Server: SAP export cleanup, validation, aggregation and D-095 source selection for the staged FBL3N/KE5Z rows of the run. Returns status/proceed."),
    ("WF-0.2", "RAW TB Build, Reconciliation & Release", "mis.usp_wf02_run",
     "Runs WF-0.2 in SQL Server: joins the WF-0.1 hand-off onto the staged RAW TB by (GL, profit centre), builds K/M/AC, reconciles within the INR tolerance and applies the release gate."),
]


def build_all():
    out = {}
    for code, title, proc, desc in WORKFLOWS:
        wf = sql_step_workflow(code, title, proc, desc)
        out["OPMIS-%s - %s.json" % (code, title)] = json.dumps(wf, indent=2, sort_keys=False, ensure_ascii=True) + "\n"
    return out


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    for fn, text in build_all().items():
        with open(os.path.join(OUT, fn), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        print("wrote", fn, len(text))
