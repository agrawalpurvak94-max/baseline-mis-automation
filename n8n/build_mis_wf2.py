"""Deterministic generator for the WF-2 (TB Current month) n8n workflow.

Same conventions as n8n/build_mis_wf1.py: stable UUIDs derived from node/field names, credentials
referenced BY NAME with id 'REPLACE_AT_IMPORT' (never a secret), no business logic in any n8n node.

WF-2 is a THIN orchestrator over the offline-verified implementation:
    RAW TB parsing (reused, not duplicated) -> the EXISTING Workbook Builder phase `mis_wf1_inputs`
                                               (same stateless POST /validate call WF-1 uses; WF-2
                                               needs no new, permanent builder phase of its own)
    typed lines / dedup / classify / reconcile / finish -> mis.usp_wf2_* procedures (R__12)
    tolerance                             -> mis.usp_resolve_tolerance + mis.fn_within_tolerance (R__10)
n8n contributes routing and error handling only.

WF-2 is INDEPENDENT of WF-1: its own run_id (via mis.usp_run_create), its own calc.wf2_* tables. It
calls the shared builder route purely for its stateless parsing side effect, never WF-1's SQL state.

Node budget: 13 nodes (limit 14), matching WF-1's precedent (service hostnames, result-set
discipline and the isExecuted-guarded failure recorder are carried over from the start, having been
found live, 2026-10-26, on WF-1 -- see CLAUDE.md Sec.5.2).

Usage:  python -I -B n8n/build_mis_wf2.py
"""
import hashlib
import json
import pathlib
import uuid

REPO = pathlib.Path(__file__).resolve().parents[1]
OUT = REPO / "n8n" / "workflows" / "MIS-WF-2 - TB Current Month.json"

WORKFLOW_NAME = "MIS-WF-2 - TB Current Month"
SQL_CRED = "Medreich MIS — Dev"
FAS_CRED = "Medreich MIS File Service API Key"
WBB_CRED = "Medreich MIS Workbook Builder API Key"
CRED_ID = "REPLACE_AT_IMPORT"
BUILDER_PHASE = "mis_wf1_inputs"          # reused: WF-2 needs no builder phase of its own

_NS = uuid.UUID("8a2c4e6f-1b3d-4a5c-9e7f-2d4b6a8c0e1f")


def sid(*parts: str) -> str:
    return str(uuid.uuid5(_NS, "|".join(parts)))


def cfg(name: str):
    return "$('Load WF-2 Config').first().json." + name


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
# 3  config. WF-2 needs no Budget sheet and no output-sheet names (it writes nothing to a workbook).
# --------------------------------------------------------------------------------------------------
manual = "$('Manual Trigger (non-production)').isExecuted"
nodes.append(node(
    "Load WF-2 Config", "set",
    assignments([
        ("period", f"={{{{ {manual} ? '2026-07' : String($json.reporting_period ?? $json.period ?? '').trim() }}}}", "string"),
        ("mode", f"={{{{ {manual} ? 'TEST' : String($json.mode ?? 'TEST').trim() }}}}", "string"),
        ("company_code", f"={{{{ {manual} ? '1000' : String($json.company_code ?? '1000').trim() }}}}", "string"),
        # Same served-input convention WF-1 uses (the File Service rejects a filename with a space;
        # 'Raw TB 2.xlsx' is byte-identical to this served copy, sha256 77c089b1...).
        ("file_name", f"={{{{ {manual} ? 'MIS_RAWTB_2026-07.xlsx' : String($json.file_name ?? '').trim() }}}}", "string"),
        ("source_kind", f"={{{{ {manual} ? 'CLIENT_WORKBOOK' : String($json.source_kind ?? 'CLIENT_WORKBOOK').trim() }}}}", "string"),
        ("raw_tb_source_sheet", f"={{{{ {manual} ? 'RAW TB' : String($json.raw_tb_source_sheet ?? 'RAW TB').trim() }}}}", "string"),
        # Additive, disclosed (2026-11-04 five-month live test); default "1" preserves existing behaviour.
        ("require_budget", "={{ String($json.require_budget ?? '1').trim() }}", "string"),
        ("config_version", "={{ String($json.config_version ?? 'V0015').trim() }}", "string"),
        # Docker-network hostnames (matching the n8n credentials' domain allowlist and the deployed
        # MIS-WF-0.1 / the corrected MIS-WF-1 -- see CLAUDE.md Sec.5.2 D1, found live 2026-10-26).
        # 2026-11-27: plain literal, no $env -- the shared n8n instance's N8N_BLOCK_ENV_ACCESS_IN_NODE
        # guard (default-on) throws on ANY $env read, including one guarded by ||, before the fallback
        # is ever reached (see n8n/build_mis_wf0_v2.py's own note; same fix as the v2 WF-0 Config nodes).
        ("file_service_base_url", "=https://medreich-mis-file-service:8443", "string"),
        ("builder_base_url", "=https://medreich-mis-workbook-builder:8443", "string"),
    ]),
    pos=(-400, 130), type_version=3.4,
))

# --------------------------------------------------------------------------------------------------
# 4  provenance BEFORE anything else (same pattern as WF-1)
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
# 5  create the run and open WF-2 in one round trip; run_id/open_action/status come back from
#    mis.usp_wf2_open's OWN result set -- never a raw SELECT against calc.wf2_result here
#    (mis_n8n_app holds EXECUTE ONLY on schema mis; see CLAUDE.md Sec.5.2 D2).
# --------------------------------------------------------------------------------------------------
sha_expr = "($('Get Input Metadata').first().json.body?.sha256 ?? '')"
nodes.append(node(
    "Create Run + Open WF-2", "microsoftSql",
    mssql(
        "DECLARE @rid nvarchar(40); "
        "EXEC mis.usp_run_create "
        f"@company_code = {sqlstr(cfg('company_code'))}, "
        f"@mode = '{{{{ {cfg('mode')} }}}}', "
        "@trigger_type = 'MANUAL', "
        f"@period_label = {sqlstr(cfg('period'))}, "
        "@run_id_out = @rid OUTPUT, @emit = 0; "
        "EXEC mis.usp_wf2_open @run_id = @rid, "
        f"@reporting_period = {sqlstr(cfg('period'))}, "
        f"@raw_tb_source_sheet = {sqlstr(cfg('raw_tb_source_sheet'))}, "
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
# 7  fetch the workbook bytes from the File Service (same two-step transfer WF-0.1 v2 / WF-1 use)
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
# 8  REUSE the existing WF-1 builder phase purely for its stateless RAW TB parsing side effect.
#    strict=1: a structurally broken input (even a Budget-only defect) is distrusted wholesale,
#    same posture WF-1 takes -- documented, not hidden (docs/migration/phase-4-wf2-offline.md Sec.4).
# --------------------------------------------------------------------------------------------------
nodes.append(node(
    "Parse RAW TB (shared builder)", "httpRequest",
    http("POST",
         "{{ " + cfg("builder_base_url") + " }}/v1/phases/" + BUILDER_PHASE + "/validate"
         "?run_id={{ encodeURIComponent($('Create Run + Open WF-2').first().json.run_id) }}"
         "&file_name={{ encodeURIComponent(" + cfg("file_name") + ") }}"
         "&raw_tb_sheet={{ encodeURIComponent(" + cfg("raw_tb_source_sheet") + ") }}"
         "&strict=1"
         "&require_budget={{ encodeURIComponent(" + cfg("require_budget") + ") }}",
         WBB_CRED, body=True, content_type="binaryData", input_field="data", timeout=600000),
    pos=(700, 40), type_version=4.2,
    creds={"httpHeaderAuth": WBB_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 9  stage the RAW_TB cells only (a BUDGET cell in the same response is ignored by the proc itself).
#    No trailing SELECT by design -- the validation gate below reads the BUILDER's own response,
#    not this node's output, so no result-set is needed here.
# --------------------------------------------------------------------------------------------------
nodes.append(node(
    "Stage Cells", "microsoftSql",
    mssql(
        "EXEC mis.usp_wf2_stage_cells "
        "@run_id = " + sqlstr("$('Create Run + Open WF-2').first().json.run_id") + ", "
        "@cells_json = " + sqlstr("JSON.stringify(($('Parse RAW TB (shared builder)').first().json.cells ?? []).filter(c => c.s === 'RAW_TB'))")
    ),
    pos=(920, 40), type_version=1.1,
    creds={"microsoftSql": SQL_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 10  gate: fail closed on the shared builder's own structural validation_ok. validation_ok is a
#     JS boolean once parsed from the HTTP response -- String(true) is 'true', never '1' (the exact
#     bug found live on WF-1, 2026-10-26; fixed there and never introduced here).
# --------------------------------------------------------------------------------------------------
nodes.append(node(
    "Validation Passed?", "if",
    if_equals("={{ String($('Parse RAW TB (shared builder)').first().json.validation_ok) }}", "true"),
    pos=(1140, 40), type_version=2,
))

# --------------------------------------------------------------------------------------------------
# 11  typed lines, dual-authority classification, reconciliation and the terminal state. One round
#     trip: only the LAST procedure (usp_wf2_finish) returns a result set, so this node always
#     carries exactly one n8n item downstream (the lesson from WF-1's live 2026-10-26 defect).
# --------------------------------------------------------------------------------------------------
rid = sqlstr("$('Create Run + Open WF-2').first().json.run_id")
nodes.append(node(
    "Build + Classify + Reconcile + Finish", "microsoftSql",
    mssql(
        f"EXEC mis.usp_run_begin_step @run_id = {rid}, @workflow_code = 'WF-2', "
        f"@n8n_execution_id = {sqlstr('$execution.id')}; "
        f"EXEC mis.usp_wf2_build_lines @run_id = {rid}; "
        f"EXEC mis.usp_wf2_classify @run_id = {rid}; "
        f"EXEC mis.usp_wf2_reconcile @run_id = {rid}; "
        f"EXEC mis.usp_wf2_finish @run_id = {rid}"
    ),
    pos=(1360, 40), type_version=1.1,
    creds={"microsoftSql": SQL_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 12-13  failure path. Reuses the SAME shared failure-recording procedure WF-1 uses
#        (mis.usp_wf_record_failure, R__07) -- no new proc needed. $(n).isExecuted is checked
#        BEFORE $(n).all(): referencing an unexecuted node via $(n) throws at the data-proxy layer,
#        outside a try/catch (found live on WF-1, 2026-10-26; guarded here from the start).
# --------------------------------------------------------------------------------------------------
err_msg = (
    "(() => { const out = []; const add = (n) => { try { if (!$(n).isExecuted) return; "
    "for (const it of $(n).all()) { "
    "const e = it.json.error; if (e) out.push(n + ': ' + (typeof e === 'string' ? e : "
    "[e.httpCode ? 'HTTP ' + e.httpCode : '', e.message].filter(x => x).join(' | '))); } } "
    "catch (x) {} }; "
    "['Get Input Metadata','Create Run + Open WF-2','Read Input Workbook',"
    "'Parse RAW TB (shared builder)','Stage Cells','Build + Classify + Reconcile + Finish'].forEach(add); "
    "return out.length ? out.join(' ;; ') : 'WF-2 failed at ' + ($prevNode.name ?? 'unknown'); })()"
)
# See build_mis_wf1.py's identical fix (docs/migration/phase-8-wf6-offline.md Sec.9):
# $('Create Run + Open WF-2') throws when resolved from a node reached via another node's error
# output -- an n8n platform behaviour -- so $json.run_id (already carried forward) is read first.
_wf2_failure_run_id_expr = (
    "(() => { try { return $json.run_id || $('Create Run + Open WF-2').first().json.run_id || ''; } "
    "catch (e) { return $json.run_id || ''; } })()"
)
nodes.append(node(
    "Record WF-2 Failure", "microsoftSql",
    mssql(
        "EXEC mis.usp_wf_record_failure "
        "@run_id = " + sqlstr(_wf2_failure_run_id_expr) + ", "
        "@workflow_code = 'WF-2', "
        "@failed_node = " + sqlstr("$prevNode.name") + ", "
        "@message = " + sqlstr(err_msg)
    ),
    pos=(1360, 260), type_version=1.1,
    creds={"microsoftSql": SQL_CRED}, always_output=True,
))
nodes.append(node(
    "Stop: WF-2 failed", "stopAndError",
    {"errorMessage": "={{ $json.message ?? 'WF-2 failed' }}"},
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
    return {"main": [
        [{"node": ok_target, "type": "main", "index": 0}],
        [{"node": "Record WF-2 Failure", "type": "main", "index": 0}],
    ]}


connections = {
    "When Executed by WF-6": main("Load WF-2 Config"),
    "Manual Trigger (non-production)": main("Load WF-2 Config"),
    "Load WF-2 Config": main("Get Input Metadata"),
    "Get Input Metadata": ok_or_fail("Create Run + Open WF-2"),
    "Create Run + Open WF-2": ok_or_fail("Submission Accepted?"),
    "Submission Accepted?": branch("Read Input Workbook", "Record WF-2 Failure"),
    "Read Input Workbook": ok_or_fail("Parse RAW TB (shared builder)"),
    "Parse RAW TB (shared builder)": ok_or_fail("Stage Cells"),
    "Stage Cells": ok_or_fail("Validation Passed?"),
    "Validation Passed?": branch("Build + Classify + Reconcile + Finish", "Record WF-2 Failure"),
    "Record WF-2 Failure": main("Stop: WF-2 failed"),
}
# the success path ends at the finish node; only its ERROR output reaches the stop node
connections["Build + Classify + Reconcile + Finish"] = {"main": [
    [],
    [{"node": "Record WF-2 Failure", "type": "main", "index": 0}],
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
