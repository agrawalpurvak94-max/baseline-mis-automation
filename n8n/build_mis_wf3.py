"""Deterministic generator for the WF-3 (Mapping + Currency + Budget Ingestion) n8n workflow.

Same conventions as n8n/build_mis_wf1.py / build_mis_wf2.py: stable UUIDs derived from node/field
names, credentials referenced BY NAME with id 'REPLACE_AT_IMPORT' (never a secret), no business
logic in any n8n node.

STRICT 8-10 NODE LIMIT (the WF-3 directive, unlike WF-1/WF-2's 13-node precedent): every business
step beyond the mandatory trigger/config/HTTP-transfer/failure-recording nodes is consolidated into
ONE mssql node that calls all eight mis.usp_wf3_* procedures in sequence (R__13). The two IF gates
WF-1/WF-2 use ("Submission Accepted?", "Validation Passed?") are DELIBERATELY REMOVED here and their
job is pushed into SQL instead: mis.usp_wf3_stage_cells(@validation_ok) THROWs if the shared
builder's own structural gate did not pass, and every procedure already THROWs if the run is not
RUNNING -- so an unvalidated or already-terminal input can never reach the business logic, with no
separate n8n IF node needed. This is a genuine architectural simplification (the gate IS business
logic, so SQL Server -- the business-processing engine -- is the right place for it), not a
corner cut; see docs/migration/phase-5-wf3-offline.md Sec.5 for the full node-budget accounting.

WF-3 is a THIN orchestrator over the offline-verified implementation:
    RAW TB + BUDGET parsing (reused, not duplicated) -> the EXISTING Workbook Builder phase
                                               `mis_wf1_inputs` (same stateless POST /validate call
                                               WF-1/WF-2 use; WF-3 needs no new, permanent builder
                                               phase of its own)
    typed lines / exclusions / triple-carry classification / currency / budget / reconcile / finish
                                               -> mis.usp_wf3_* procedures (R__13)
n8n contributes routing and error handling only.

WF-3 is INDEPENDENT of WF-1 and WF-2: its own run_id (via mis.usp_run_create), its own calc.wf3_*
tables, no Execute-Workflow edge to either. It calls the shared builder route purely for its
stateless parsing side effect.

Node budget: 10 nodes (limit 10, target 8 -- not reachable without dropping either a trigger or the
mandatory two-step File-Service-then-builder transfer pattern, both of which are established,
audited conventions from WF-0.1/WF-1/WF-2; 10 is the honest floor, not an unexplained overrun).

Usage:  python -I -B n8n/build_mis_wf3.py
"""
import hashlib
import json
import pathlib
import uuid

REPO = pathlib.Path(__file__).resolve().parents[1]
OUT = REPO / "n8n" / "workflows" / "MIS-WF-3 - Mapping Currency Budget.json"

WORKFLOW_NAME = "MIS-WF-3 - Mapping Currency Budget"
SQL_CRED = "Medreich MIS — Dev"
FAS_CRED = "Medreich MIS File Service API Key"
WBB_CRED = "Medreich MIS Workbook Builder API Key"
CRED_ID = "REPLACE_AT_IMPORT"
BUILDER_PHASE = "mis_wf1_inputs"          # reused: WF-3 needs no builder phase of its own

_NS = uuid.UUID("3f7a1c9e-5b2d-4e8f-a1c3-6d9b4f2e7a0c")   # own namespace, distinct from WF-1/WF-2


def sid(*parts: str) -> str:
    return str(uuid.uuid5(_NS, "|".join(parts)))


def cfg(name: str):
    return "$('Load WF-3 Config').first().json." + name


def sqlstr(expr: str) -> str:
    return "N'{{ String(" + expr + " ?? '').replace(/'/g, \"''\") }}'"


def node(name, ntype, params, *, pos, type_version, creds=None, on_error=None,
         always_output=None, retry=None):
    n = {
        "parameters": params,
        "id": sid(WORKFLOW_NAME, name),
        "name": name,
        "type": "n8n-nodes-base." + ntype,
        "typeVersion": type_version,
        "position": list(pos),
    }
    if creds:
        n["credentials"] = {k: {"id": CRED_ID, "name": v} for k, v in creds.items()}
    if on_error:
        n["onError"] = on_error
    if always_output is not None:
        n["alwaysOutputData"] = always_output
    if retry:
        n["retryOnFail"] = True
        n["maxTries"] = retry
    return n


def assignments(pairs):
    return {"assignments": {"assignments": [
        {"id": sid(WORKFLOW_NAME, "assign", k), "name": k, "value": v, "type": t}
        for k, v, t in pairs
    ]}, "options": {}}


def mssql(query):
    return {"operation": "executeQuery", "query": "=" + query, "options": {}}


def http(method, url, cred_header, *, body=False, content_type=None, input_field=None,
         response_format=None, never_error=False, full_response=False, timeout=300000):
    resp = {"response": {"neverError": never_error, "fullResponse": full_response}}
    if response_format:
        resp["response"]["responseFormat"] = response_format
    p = {
        "method": method,
        "url": "=" + url,
        "authentication": "predefinedCredentialType",
        "nodeCredentialType": "httpHeaderAuth",
        "sendBody": body,
        "options": {"allowUnauthorizedCerts": True, "timeout": timeout, "response": resp},
    }
    if content_type:
        p["contentType"] = content_type
    if input_field:
        p["inputDataFieldName"] = input_field
    return p


# --------------------------------------------------------------------------------------------------
# 1-2  triggers
# --------------------------------------------------------------------------------------------------
nodes = [
    node("When Executed by WF-6", "executeWorkflowTrigger", {}, pos=(-620, 40), type_version=1),
    node("Manual Trigger (non-production)", "manualTrigger", {}, pos=(-620, 220), type_version=1),
]

# --------------------------------------------------------------------------------------------------
# 3  config. WF-3 is the first phase that needs BOTH the RAW TB sheet AND the Budget sheet name
#    from the shared builder's response.
# --------------------------------------------------------------------------------------------------
manual = "$('Manual Trigger (non-production)').isExecuted"
nodes.append(node(
    "Load WF-3 Config", "set",
    assignments([
        ("period", f"={{{{ {manual} ? '2026-07' : String($json.reporting_period ?? $json.period ?? '').trim() }}}}", "string"),
        ("mode", f"={{{{ {manual} ? 'TEST' : String($json.mode ?? 'TEST').trim() }}}}", "string"),
        ("company_code", f"={{{{ {manual} ? '1000' : String($json.company_code ?? '1000').trim() }}}}", "string"),
        ("file_name", f"={{{{ {manual} ? 'MIS_RAWTB_2026-07.xlsx' : String($json.file_name ?? '').trim() }}}}", "string"),
        ("source_kind", f"={{{{ {manual} ? 'CLIENT_WORKBOOK' : String($json.source_kind ?? 'CLIENT_WORKBOOK').trim() }}}}", "string"),
        ("raw_tb_source_sheet", f"={{{{ {manual} ? 'RAW TB' : String($json.raw_tb_source_sheet ?? 'RAW TB').trim() }}}}", "string"),
        ("budget_source_sheet", f"={{{{ {manual} ? 'Budget 26-27' : String($json.budget_source_sheet ?? 'Budget 26-27').trim() }}}}", "string"),
        # Additive, disclosed (2026-11-04 five-month live test); default "1" preserves existing behaviour.
        ("require_budget", "={{ String($json.require_budget ?? '1').trim() }}", "string"),
        ("config_version", "={{ String($json.config_version ?? 'V0016').trim() }}", "string"),
        # Docker-network hostnames (matching the n8n credentials' domain allowlist -- the exact
        # defect class WF-1 found live 2026-10-26, never reintroduced since).
        # 2026-11-27: plain literal, no $env -- the shared n8n instance's N8N_BLOCK_ENV_ACCESS_IN_NODE
        # guard (default-on) throws on ANY $env read, including one guarded by ||, before the fallback
        # is ever reached (see n8n/build_mis_wf0_v2.py's own note; same fix as the v2 WF-0 Config nodes).
        ("file_service_base_url", "=https://medreich-mis-file-service:8443", "string"),
        ("builder_base_url", "=https://medreich-mis-workbook-builder:8443", "string"),
    ]),
    pos=(-400, 130), type_version=3.4,
))

# --------------------------------------------------------------------------------------------------
# 4  provenance BEFORE anything else (same pattern as WF-1/WF-2)
# --------------------------------------------------------------------------------------------------
nodes.append(node(
    "Get Input Metadata", "httpRequest",
    http("GET",
         "{{ " + cfg("file_service_base_url") + " }}/files/input/{{ encodeURIComponent(" + cfg("file_name") + ") }}/metadata",
         FAS_CRED, never_error=True, full_response=True),
    pos=(-180, 130), type_version=4.2,
    creds={"httpHeaderAuth": FAS_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 5  create the run and open WF-3 in one round trip; run_id/open_action/status come back from
#    mis.usp_wf3_open's OWN result set -- never a raw SELECT against calc.wf3_result here
#    (mis_n8n_app holds EXECUTE ONLY on schema mis).
# --------------------------------------------------------------------------------------------------
sha_expr = "($('Get Input Metadata').first().json.body?.sha256 ?? '')"
nodes.append(node(
    "Create Run + Open WF-3", "microsoftSql",
    mssql(
        "DECLARE @rid nvarchar(40); "
        "EXEC mis.usp_run_create "
        f"@company_code = {sqlstr(cfg('company_code'))}, "
        f"@mode = '{{{{ {cfg('mode')} }}}}', "
        "@trigger_type = 'MANUAL', "
        f"@period_label = {sqlstr(cfg('period'))}, "
        "@run_id_out = @rid OUTPUT, @emit = 0; "
        "EXEC mis.usp_wf3_open @run_id = @rid, "
        f"@reporting_period = {sqlstr(cfg('period'))}, "
        f"@raw_tb_source_sheet = {sqlstr(cfg('raw_tb_source_sheet'))}, "
        f"@budget_source_sheet = {sqlstr(cfg('budget_source_sheet'))}, "
        f"@source_kind = '{{{{ {cfg('source_kind')} }}}}', "
        f"@source_file = {sqlstr(cfg('file_name'))}, "
        f"@source_sha256 = {sqlstr(sha_expr)}, "
        f"@config_version = {sqlstr(cfg('config_version'))}"
    ),
    pos=(40, 130), type_version=1.1,
    creds={"microsoftSql": SQL_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 6  fetch the workbook bytes from the File Service (same two-step transfer WF-0.1 v2 / WF-1 / WF-2
#    use -- the builder never gets filesystem access). No "Submission Accepted?" IF gate: an
#    ALREADY_COMPLETED run_id cannot occur here (a fresh run_id is minted every time by
#    usp_run_create above), and every downstream procedure THROWs if the run is not RUNNING anyway,
#    so the same failure is caught either way -- just in SQL instead of an extra n8n node.
# --------------------------------------------------------------------------------------------------
nodes.append(node(
    "Read Input Workbook", "httpRequest",
    http("GET",
         "{{ " + cfg("file_service_base_url") + " }}/files/input/{{ encodeURIComponent(" + cfg("file_name") + ") }}",
         FAS_CRED, response_format="file", timeout=600000),
    pos=(260, 40), type_version=4.2,
    creds={"httpHeaderAuth": FAS_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 7  REUSE the existing WF-1 builder phase for its stateless RAW TB + BUDGET parsing side effect.
#    strict=1: a structurally broken input is distrusted wholesale (same posture WF-1/WF-2 take).
# --------------------------------------------------------------------------------------------------
nodes.append(node(
    "Parse Input (shared builder)", "httpRequest",
    http("POST",
         "{{ " + cfg("builder_base_url") + " }}/v1/phases/" + BUILDER_PHASE + "/validate"
         "?run_id={{ encodeURIComponent($('Create Run + Open WF-3').first().json.run_id) }}"
         "&file_name={{ encodeURIComponent(" + cfg("file_name") + ") }}"
         "&raw_tb_sheet={{ encodeURIComponent(" + cfg("raw_tb_source_sheet") + ") }}"
         "&budget_sheet={{ encodeURIComponent(" + cfg("budget_source_sheet") + ") }}"
         "&strict=1"
         "&require_budget={{ encodeURIComponent(" + cfg("require_budget") + ") }}",
         WBB_CRED, body=True, content_type="binaryData", input_field="data", timeout=600000),
    pos=(480, 40), type_version=4.2,
    creds={"httpHeaderAuth": WBB_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 8  ONE consolidated round trip: stage BOTH cell sets (RAW_TB + BUDGET), then build lines,
#    exclusions, triple-carry classification, currency conversion, budget ingestion, count
#    reconciliation and the terminal finish -- in that order, in a single batch. Only the LAST
#    statement (usp_wf3_finish) returns a result set, so this node always carries exactly one n8n
#    item downstream (the lesson from WF-1's live 2026-10-26 defect: two SELECTs in one batch
#    surface as two separate items). @validation_ok is read straight off the builder's own HTTP
#    response and is the ENTIRE structural gate -- see the module docstring.
# --------------------------------------------------------------------------------------------------
rid = sqlstr("$('Create Run + Open WF-3').first().json.run_id")
builder_json = "$('Parse Input (shared builder)').first().json"
nodes.append(node(
    "Stage + Build + Classify + Currency + Budget + Finish", "microsoftSql",
    mssql(
        f"EXEC mis.usp_run_begin_step @run_id = {rid}, @workflow_code = 'WF-3', "
        f"@n8n_execution_id = {sqlstr('$execution.id')}; "
        "EXEC mis.usp_wf3_stage_cells "
        f"@run_id = {rid}, "
        f"@cells_json = {sqlstr(f'JSON.stringify(({builder_json}.cells ?? []))')}, "
        f"@validation_ok = {{{{ String({builder_json}.validation_ok) === 'true' ? 1 : 0 }}}}, "
        f"@require_budget = {{{{ String({cfg('require_budget')}) === '0' ? 0 : 1 }}}}; "
        f"EXEC mis.usp_wf3_build_lines @run_id = {rid}; "
        f"EXEC mis.usp_wf3_apply_exclusions @run_id = {rid}; "
        f"EXEC mis.usp_wf3_classify @run_id = {rid}; "
        f"EXEC mis.usp_wf3_convert_currency @run_id = {rid}; "
        f"EXEC mis.usp_wf3_ingest_budget @run_id = {rid}; "
        f"EXEC mis.usp_wf3_reconcile @run_id = {rid}; "
        f"EXEC mis.usp_wf3_finish @run_id = {rid}"
    ),
    pos=(700, 40), type_version=1.1,
    creds={"microsoftSql": SQL_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 9-10  failure path. Reuses the SAME shared failure-recording procedure WF-1/WF-2 use
#       (mis.usp_wf_record_failure, R__07). $(n).isExecuted is checked BEFORE $(n).all().
# --------------------------------------------------------------------------------------------------
err_msg = (
    "(() => { const out = []; const add = (n) => { try { if (!$(n).isExecuted) return; "
    "for (const it of $(n).all()) { "
    "const e = it.json.error; if (e) out.push(n + ': ' + (typeof e === 'string' ? e : "
    "[e.httpCode ? 'HTTP ' + e.httpCode : '', e.message].filter(x => x).join(' | '))); } } "
    "catch (x) {} }; "
    "['Get Input Metadata','Create Run + Open WF-3','Read Input Workbook',"
    "'Parse Input (shared builder)','Stage + Build + Classify + Currency + Budget + Finish'].forEach(add); "
    "return out.length ? out.join(' ;; ') : 'WF-3 failed at ' + ($prevNode.name ?? 'unknown'); })()"
)
# See build_mis_wf1.py's identical fix (docs/migration/phase-8-wf6-offline.md Sec.9):
# $('Create Run + Open WF-3') throws when resolved from a node reached via another node's error
# output -- an n8n platform behaviour -- so $json.run_id (already carried forward) is read first.
_wf3_failure_run_id_expr = (
    "(() => { try { return $json.run_id || $('Create Run + Open WF-3').first().json.run_id || ''; } "
    "catch (e) { return $json.run_id || ''; } })()"
)
nodes.append(node(
    "Record WF-3 Failure", "microsoftSql",
    mssql(
        "EXEC mis.usp_wf_record_failure "
        "@run_id = " + sqlstr(_wf3_failure_run_id_expr) + ", "
        "@workflow_code = 'WF-3', "
        "@failed_node = " + sqlstr("$prevNode.name") + ", "
        "@message = " + sqlstr(err_msg)
    ),
    pos=(700, 260), type_version=1.1,
    creds={"microsoftSql": SQL_CRED}, always_output=True,
))
nodes.append(node(
    "Stop: WF-3 failed", "stopAndError",
    {"errorMessage": "={{ $json.message ?? 'WF-3 failed' }}"},
    pos=(920, 260), type_version=1,
))

# --------------------------------------------------------------------------------------------------
# connections
# --------------------------------------------------------------------------------------------------
def main(*targets):
    return {"main": [[{"node": t, "type": "main", "index": 0} for t in targets]]}


def ok_or_fail(ok_target):
    return {"main": [
        [{"node": ok_target, "type": "main", "index": 0}],
        [{"node": "Record WF-3 Failure", "type": "main", "index": 0}],
    ]}


connections = {
    "When Executed by WF-6": main("Load WF-3 Config"),
    "Manual Trigger (non-production)": main("Load WF-3 Config"),
    "Load WF-3 Config": main("Get Input Metadata"),
    "Get Input Metadata": ok_or_fail("Create Run + Open WF-3"),
    "Create Run + Open WF-3": ok_or_fail("Read Input Workbook"),
    "Read Input Workbook": ok_or_fail("Parse Input (shared builder)"),
    "Parse Input (shared builder)": ok_or_fail("Stage + Build + Classify + Currency + Budget + Finish"),
    "Record WF-3 Failure": main("Stop: WF-3 failed"),
}
# the success path ends at the finish node; only its ERROR output reaches the stop node
connections["Stage + Build + Classify + Currency + Budget + Finish"] = {"main": [
    [],
    [{"node": "Record WF-3 Failure", "type": "main", "index": 0}],
]}

workflow = {
    "name": WORKFLOW_NAME,
    "nodes": nodes,
    "connections": connections,
    "settings": {"executionOrder": "v1", "saveManualExecutions": True,
                 "callerPolicy": "workflowsFromSameOwner"},
    "active": False,
    "pinData": {},
    "meta": {"instanceId": "mis-on-prem"},
    "tags": [],
}

OUT.parent.mkdir(parents=True, exist_ok=True)
blob = json.dumps(workflow, indent=2, ensure_ascii=False, sort_keys=False) + "\n"
OUT.write_text(blob, encoding="utf-8", newline="\n")
print(f"wrote {OUT}")
print(f"  nodes      : {len(nodes)}  (limit 10, target 8)")
print(f"  size       : {OUT.stat().st_size:,} bytes")
print(f"  sha256     : {hashlib.sha256(OUT.read_bytes()).hexdigest()}")
print(f"  active     : {workflow['active']}")
