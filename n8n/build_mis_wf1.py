"""Deterministic generator for the WF-1 (Inputs) n8n workflow.

Same conventions as n8n/build_mis_wf0_v2.py: stable UUIDs derived from node/field names (so the
export is byte-identical across runs), credentials referenced BY NAME with id 'REPLACE_AT_IMPORT'
(never a secret), and no business logic in any n8n node.

WF-1 is a THIN orchestrator over the already-verified offline implementation:
    structural validation + cell staging  -> Workbook Builder phase `mis_wf1_inputs`
                                             (services/mis_workbook_builder/mis_wf1_inputs.py)
    typed lines / split / reconciliation  -> mis.usp_wf1_* procedures (R__11)
    tolerance                             -> mis.usp_resolve_tolerance + mis.fn_within_tolerance (R__10)
n8n contributes routing and error handling only.

Node budget: 13 nodes (limit 14). The 13th is the File Service read: the builder is
never given filesystem access, so input bytes travel the same two-step path the deployed
WF-0.1 v2 already uses (Read SAP Input -> Intake SAP Input).

Usage:  python -I -B n8n/build_mis_wf1.py
"""
import hashlib
import json
import pathlib
import uuid

REPO = pathlib.Path(__file__).resolve().parents[1]
OUT = REPO / "n8n" / "workflows" / "MIS-WF-1 - Inputs.json"

WORKFLOW_NAME = "MIS-WF-1 - Inputs"
SQL_CRED = "Medreich MIS — Dev"
FAS_CRED = "Medreich MIS File Service API Key"
WBB_CRED = "Medreich MIS Workbook Builder API Key"
CRED_ID = "REPLACE_AT_IMPORT"
BUILDER_PHASE = "mis_wf1_inputs"

_NS = uuid.UUID("6f1b2d4e-8a3c-4f57-9b0d-2e7a51c4d8f3")


def sid(*parts: str) -> str:
    """Stable id from a name, so regenerating does not churn the diff."""
    return str(uuid.uuid5(_NS, "|".join(parts)))


def cfg(name: str):
    """Read a Load WF-1 Config field."""
    return "$('Load WF-1 Config').first().json." + name


def sqlstr(expr: str) -> str:
    """A T-SQL unicode literal built from an n8n expression, with the quote doubled."""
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


def if_equals(left, right):
    return {
        "conditions": {
            "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose"},
            "conditions": [{
                "id": sid(WORKFLOW_NAME, "cond", left, right),
                "leftValue": left,
                "rightValue": right,
                "operator": {"type": "string", "operation": "equals"},
            }],
            "combinator": "and",
        },
        "options": {},
    }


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
# 3  config. Literals are the verified defaults; WF-6 overrides them (D-067). The output sheet names
#    are NOT overridable (D-074), so they are not exposed as inputs at all.
# --------------------------------------------------------------------------------------------------
manual = "$('Manual Trigger (non-production)').isExecuted"
nodes.append(node(
    "Load WF-1 Config", "set",
    assignments([
        ("period", f"={{{{ {manual} ? '2026-07' : String($json.reporting_period ?? $json.period ?? '').trim() }}}}", "string"),
        ("mode", f"={{{{ {manual} ? 'TEST' : String($json.mode ?? 'TEST').trim() }}}}", "string"),
        ("company_code", f"={{{{ {manual} ? '1000' : String($json.company_code ?? '1000').trim() }}}}", "string"),
        # The File Service rejects any name containing a space (400 FILENAME_NOT_ALLOWED, verified
        # 2026-10-25), so the served name follows the WF-0 convention MIS_<KIND>_<YYYY-MM>.xlsx.
        # The owner-supplied 'Raw TB 2.xlsx' is byte-identical to this served copy
        # (sha256 77c089b1...); see docs/migration/phase-3-wf1-offline.md INT-02.
        ("file_name", f"={{{{ {manual} ? 'MIS_RAWTB_2026-07.xlsx' : String($json.file_name ?? '').trim() }}}}", "string"),
        ("source_kind", f"={{{{ {manual} ? 'CLIENT_WORKBOOK' : String($json.source_kind ?? 'CLIENT_WORKBOOK').trim() }}}}", "string"),
        ("raw_tb_source_sheet", f"={{{{ {manual} ? 'RAW TB' : String($json.raw_tb_source_sheet ?? 'RAW TB').trim() }}}}", "string"),
        ("budget_source_sheet", f"={{{{ {manual} ? 'Budget 26-27' : String($json.budget_source_sheet ?? 'Budget 26-27').trim() }}}}", "string"),
        # Additive, disclosed (2026-11-04 five-month live test): default "1" preserves every
        # already-validated run's exact prior strict-budget behaviour; "0" is for real monthly
        # exports supplied with no separate Budget tab at all (see mis_wf1_inputs.validate_inputs).
        ("require_budget", "={{ String($json.require_budget ?? '1').trim() }}", "string"),
        ("config_version", "={{ String($json.config_version ?? 'V0014').trim() }}", "string"),
        # Docker-network hostnames, matching the deployed MIS-WF-0.1's 'Load WF-0.1 Config' node and
        # the n8n credentials' domain allowlist (medreich-mis-file-service / medreich-mis-workbook-
        # builder). 127.0.0.1:1844x is the HOST-mapped port for testing from outside Docker only;
        # from inside the n8n container it resolves to n8n itself, and the credential blocks it
        # anyway ("Domain not allowed", found by the 2026-10-26 live run).
        # 2026-11-27: plain literal, no $env -- the shared n8n instance's N8N_BLOCK_ENV_ACCESS_IN_NODE
        # guard (default-on) throws on ANY $env read, including one guarded by ||, before the fallback
        # is ever reached (see n8n/build_mis_wf0_v2.py's own note; same fix as the v2 WF-0 Config nodes).
        ("file_service_base_url", "=https://medreich-mis-file-service:8443", "string"),
        ("builder_base_url", "=https://medreich-mis-workbook-builder:8443", "string"),
    ]),
    pos=(-400, 130), type_version=3.4,
))

# --------------------------------------------------------------------------------------------------
# 4  provenance BEFORE anything else: a real input may not be opened without its hash (V0014)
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
# 5  create the run and open WF-1 in one round trip; the hash comes from node 4
# --------------------------------------------------------------------------------------------------
sha_expr = "($('Get Input Metadata').first().json.body?.sha256 ?? '')"
nodes.append(node(
    "Create Run + Open WF-1", "microsoftSql",
    mssql(
        # mis_n8n_app holds EXECUTE ONLY on schema mis (no direct table SELECT, B-07), so run_id and
        # open_action come back from mis.usp_wf1_open's own result set -- never from a raw SELECT
        # against calc.wf1_result here (that was tried and denied by SQL Server on the live run).
        "DECLARE @rid nvarchar(40); "
        "EXEC mis.usp_run_create "
        f"@company_code = {sqlstr(cfg('company_code'))}, "
        f"@mode = '{{{{ {cfg('mode')} }}}}', "
        "@trigger_type = 'MANUAL', "
        f"@period_label = {sqlstr(cfg('period'))}, "
        "@run_id_out = @rid OUTPUT, @emit = 0; "
        "EXEC mis.usp_wf1_open @run_id = @rid, "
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
# 6  gate: only a freshly opened run proceeds
# --------------------------------------------------------------------------------------------------
nodes.append(node(
    "Submission Accepted?", "if", if_equals("={{ $json.open_action }}", "RUN"),
    pos=(260, 130), type_version=2,
))

# --------------------------------------------------------------------------------------------------
# 7  fetch the workbook bytes from the File Service. Same two-step file transfer the deployed
#    WF-0.1 v2 uses (Read SAP Input -> Intake SAP Input): the builder never reaches the filesystem
#    itself, so the File Service stays the single gatekeeper for input bytes.
# --------------------------------------------------------------------------------------------------
nodes.append(node(
    "Read Input Workbook", "httpRequest",
    http("GET",
         "{{ " + cfg("file_service_base_url") + " }}/files/input/{{ encodeURIComponent(" + cfg("file_name") + ") }}",
         FAS_CRED, response_format="file", timeout=600000),
    pos=(480, 40), type_version=4.2,
    creds={"httpHeaderAuth": FAS_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 8  the builder parses the workbook, runs the 15 STRICT checks and stages the cells.
#    strict=1 is explicit: OQ-P3-01 requires a missing/blank required header to FAIL.
# --------------------------------------------------------------------------------------------------
nodes.append(node(
    "Validate + Stage Input", "httpRequest",
    http("POST",
         "{{ " + cfg("builder_base_url") + " }}/v1/phases/" + BUILDER_PHASE + "/validate"
         "?run_id={{ encodeURIComponent($('Create Run + Open WF-1').first().json.run_id) }}"
         "&file_name={{ encodeURIComponent(" + cfg("file_name") + ") }}"
         "&raw_tb_sheet={{ encodeURIComponent(" + cfg("raw_tb_source_sheet") + ") }}"
         "&budget_sheet={{ encodeURIComponent(" + cfg("budget_source_sheet") + ") }}"
         "&strict=1"
         "&require_budget={{ encodeURIComponent(" + cfg("require_budget") + ") }}",
         WBB_CRED, body=True, content_type="binaryData", input_field="data", timeout=600000),
    pos=(700, 40), type_version=4.2,
    creds={"httpHeaderAuth": WBB_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 9  stage the cells and record the checks in one round trip. usp_wf1_stage_cells THROWs on an
#    empty/malformed matrix; usp_wf1_record_checks refuses anything other than exactly 15 checks.
# --------------------------------------------------------------------------------------------------
nodes.append(node(
    "Stage Cells + Record Checks", "microsoftSql",
    mssql(
        "EXEC mis.usp_wf1_stage_cells "
        "@run_id = " + sqlstr("$('Create Run + Open WF-1').first().json.run_id") + ", "
        "@cells_json = " + sqlstr("JSON.stringify($json.cells ?? [])") + "; "
        "EXEC mis.usp_wf1_record_checks "
        "@run_id = " + sqlstr("$('Create Run + Open WF-1').first().json.run_id") + ", "
        "@checks_json = " + sqlstr("JSON.stringify($json.checks ?? [])")
    ),
    pos=(920, 40), type_version=1.1,
    creds={"microsoftSql": SQL_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 9  gate: fail closed on validation
# --------------------------------------------------------------------------------------------------
nodes.append(node(
    # calc.wf1_result.validation_ok is a SQL bit; the mssql node surfaces a bit as a native JS
    # boolean (true/false), not 0/1 -- String(true) is 'true', never '1' (found live, 2026-10-26;
    # matches the proven WF-0.1 pattern, build_mis_wf0.py's "Gate: WF-0.1 released?": $json.proceed
    # compared against the literal 'true').
    "Validation Passed?", "if", if_equals("={{ String($json.validation_ok) }}", "true"),
    pos=(1140, 40), type_version=2,
))

# --------------------------------------------------------------------------------------------------
# 10  typed lines, the 15-way split, the reconciliation and the terminal state. One round trip:
#     the procedures THROW on any problem, so a failure routes out of this node, not past it.
# --------------------------------------------------------------------------------------------------
rid = sqlstr("$('Create Run + Open WF-1').first().json.run_id")
nodes.append(node(
    "Build + Reconcile + Finish", "microsoftSql",
    mssql(
        f"EXEC mis.usp_run_begin_step @run_id = {rid}, @workflow_code = 'WF-1', "
        # $execution.id is an n8n system value and cannot contain a quote, but it is escaped anyway
        # so that EVERY interpolated literal in this workflow is uniformly safe and the static gate
        # can assert that rule without exceptions.
        f"@n8n_execution_id = {sqlstr('$execution.id')}; "
        f"EXEC mis.usp_wf1_build_lines @run_id = {rid}; "
        f"EXEC mis.usp_wf1_reconcile @run_id = {rid}; "
        f"EXEC mis.usp_wf1_finish @run_id = {rid}"
    ),
    pos=(1360, 40), type_version=1.1,
    creds={"microsoftSql": SQL_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 11-12  failure path. Every error output lands here, is recorded against the run, then stops the
#        execution so a failure can never be reported as success.
# --------------------------------------------------------------------------------------------------
err_msg = (
    # $(n).isExecuted is checked BEFORE $(n).all(): referencing an unexecuted node via $(n) throws
    # at the data-proxy layer, outside the reach of this try/catch (found live, 2026-10-26 -- an
    # early failure, before 'Create Run + Open WF-1' ran, crashed this very recorder instead of
    # being recorded).
    "(() => { const out = []; const add = (n) => { try { if (!$(n).isExecuted) return; "
    "for (const it of $(n).all()) { "
    "const e = it.json.error; if (e) out.push(n + ': ' + (typeof e === 'string' ? e : "
    "[e.httpCode ? 'HTTP ' + e.httpCode : '', e.message].filter(x => x).join(' | '))); } } "
    "catch (x) {} }; "
    "['Get Input Metadata','Create Run + Open WF-1','Read Input Workbook',"
    "'Validate + Stage Input','Stage Cells + Record Checks','Build + Reconcile + Finish'].forEach(add); "
    "return out.length ? out.join(' ;; ') : 'WF-1 failed at ' + ($prevNode.name ?? 'unknown'); })()"
)
#   Found live, 2026-10-29 (docs/migration/phase-8-wf6-offline.md Sec.9): referencing an EARLIER
#   node by name (`$('Create Run + Open WF-1')`) from a node reached via another node's ERROR
#   output throws inside n8n's own expression evaluator -- a platform behaviour, not something
#   this project's code controls -- and n8n silently renders the literal string "undefined"
#   instead of propagating that throw, which then made `mis.usp_wf_record_failure`'s own
#   "Unknown run_id" guard fire on every genuine failure (never caught before, because no
#   standalone run had ever taken this error branch with the system under real load). Fixed by
#   reading `$json.run_id` first -- the CURRENT item already carries it forward from 'Create Run +
#   Open WF-1' through every node up to the failure point, because none of them replace $json
#   wholesale before this point in the chain -- falling back to the (try/catch-guarded) cross-node
#   reference only if that is somehow empty, and never letting that reference's own throw escape.
_wf1_failure_run_id_expr = (
    "(() => { try { return $json.run_id || $('Create Run + Open WF-1').first().json.run_id || ''; } "
    "catch (e) { return $json.run_id || ''; } })()"
)
nodes.append(node(
    "Record WF-1 Failure", "microsoftSql",
    mssql(
        "EXEC mis.usp_wf_record_failure "
        "@run_id = " + sqlstr(_wf1_failure_run_id_expr) + ", "
        "@workflow_code = 'WF-1', "
        "@failed_node = " + sqlstr("$prevNode.name") + ", "
        "@message = " + sqlstr(err_msg)
    ),
    pos=(1360, 260), type_version=1.1,
    creds={"microsoftSql": SQL_CRED}, always_output=True,
))
nodes.append(node(
    "Stop: WF-1 failed", "stopAndError",
    {"errorMessage": "={{ $json.message ?? 'WF-1 failed' }}"},
    pos=(1580, 260), type_version=1,
))

# --------------------------------------------------------------------------------------------------
# connections
# --------------------------------------------------------------------------------------------------
def main(*targets):
    return {"main": [[{"node": t, "type": "main", "index": 0} for t in targets]]}


def branch(true_target, false_target):
    return {"main": [
        [{"node": true_target, "type": "main", "index": 0}],
        [{"node": false_target, "type": "main", "index": 0}],
    ]}


def ok_or_fail(ok_target):
    """Main output continues; the error output goes to the failure recorder."""
    return {"main": [
        [{"node": ok_target, "type": "main", "index": 0}],
        [{"node": "Record WF-1 Failure", "type": "main", "index": 0}],
    ]}


connections = {
    "When Executed by WF-6": main("Load WF-1 Config"),
    "Manual Trigger (non-production)": main("Load WF-1 Config"),
    "Load WF-1 Config": main("Get Input Metadata"),
    "Get Input Metadata": ok_or_fail("Create Run + Open WF-1"),
    "Create Run + Open WF-1": ok_or_fail("Submission Accepted?"),
    "Submission Accepted?": branch("Read Input Workbook", "Record WF-1 Failure"),
    "Read Input Workbook": ok_or_fail("Validate + Stage Input"),
    "Validate + Stage Input": ok_or_fail("Stage Cells + Record Checks"),
    "Stage Cells + Record Checks": ok_or_fail("Validation Passed?"),
    "Validation Passed?": branch("Build + Reconcile + Finish", "Record WF-1 Failure"),
    "Build + Reconcile + Finish": ok_or_fail("Stop: WF-1 failed"),
    "Record WF-1 Failure": main("Stop: WF-1 failed"),
}
# the success path ends at the finish node; only its ERROR output reaches the stop node
connections["Build + Reconcile + Finish"] = {"main": [
    [],
    [{"node": "Record WF-1 Failure", "type": "main", "index": 0}],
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
print(f"  nodes      : {len(nodes)}  (limit 14)")
print(f"  size       : {OUT.stat().st_size:,} bytes")
print(f"  sha256     : {hashlib.sha256(OUT.read_bytes()).hexdigest()}")
print(f"  active     : {workflow['active']}")
