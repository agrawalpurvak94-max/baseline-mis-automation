"""Deterministic generator for the WF-4 (Consolidated MIS Reporting Engine) n8n workflow.

Same conventions as build_mis_wf1/2/3.py: stable UUIDs derived from node/field names, credentials
referenced BY NAME with id 'REPLACE_AT_IMPORT', no business logic in any n8n node.

STRICT 8-12 NODE LIMIT (the WF-4 directive). WF-4 is the FIRST workflow here that must both
aggregate/reconcile (like WF-1/2/3) AND generate + publish an output deliverable (CLAUDE.md
Sec.6's binding publication rule) -- two responsibilities WF-1/2/3 never had together. Fitting
both within 12 nodes means carrying only ONE trigger, not WF-1/2/3's usual two: n8n refuses to
ACTIVATE a workflow whose only trigger is a bare Manual Trigger ("Workflow cannot be activated
because it has no trigger node" -- found live, 2026-10-27, on this exact workflow), so the single
trigger kept is `executeWorkflowTrigger` ("When Executed by WF-6"), not Manual Trigger -- it is
both activatable AND needs no production wiring to WF-6 (the connections graph has no edge INTO
it from anywhere in this workflow; the harness's own temporary Execute-Workflow node is what
calls it for a live test, exactly the pattern WF-1/2/3 already use with their second trigger).
This is a disclosed trade-off (one trigger instead of two), not an oversight -- see
docs/migration/phase-6-wf4-offline.md Sec.5. Adding a genuine WF-6 edge later is a connections-
only change, not a node-count change.

WF-4 is a THIN orchestrator over the offline-verified implementation:
    PL universe + classification (reused, not duplicated) -> the EXISTING Workbook Builder phase
                                               `mis_wf1_inputs` (same stateless POST /validate call
                                               WF-1/WF-2/WF-3 use; WF-4 needs no new intake phase)
    aggregation / PL INR / pivot-check / budget+PL reconciliation -> mis.usp_wf4_* procedures (R__15)
    output workbook generation (genuine live formulas + native pivot, never bare numbers) ->
                                               the NEW Workbook Builder phase `mis_wf4_reporting`
                                               (POST /v1/phases/mis_wf4_reporting/build), image
                                               medreich-workbook-builder:mis-v5 (additive cutover
                                               from mis-v4; WF-0/WF-1 routes verified unchanged)
n8n contributes routing, the JSON-reshaping needed to bridge SQL's per-field JSON text columns
into the builder's expected payload shape (data reshaping, never business arithmetic -- the same
posture as WF-2's `.filter(c => c.s === 'RAW_TB')` and WF-1/2/3's IIFE failure-message patterns),
and the output-file publish + verify step.

WF-4 is INDEPENDENT of WF-1/WF-2/WF-3: its own run_id, its own calc.wf4_* tables, no Execute-
Workflow edge to any of them, no shared SQL state.

Node budget: 12 (limit 12, target 10 -- not reachable without either dropping the two-step
File-Service-then-builder transfer pattern or the two NEW mandatory publish/verify nodes, neither
of which is safe to cut; 12 is the honest floor, not an unexplained overrun).

Usage:  python -I -B n8n/build_mis_wf4.py
"""
import hashlib
import json
import pathlib
import uuid

REPO = pathlib.Path(__file__).resolve().parents[1]
OUT = REPO / "n8n" / "workflows" / "MIS-WF-4 - Aggregation Report Generation.json"

WORKFLOW_NAME = "MIS-WF-4 - Aggregation Report Generation"
SQL_CRED = "Medreich MIS — Dev"
FAS_CRED = "Medreich MIS File Service API Key"
WBB_CRED = "Medreich MIS Workbook Builder API Key"
CRED_ID = "REPLACE_AT_IMPORT"
BUILDER_INTAKE_PHASE = "mis_wf1_inputs"      # reused: WF-4 needs no new intake phase
BUILDER_REPORT_PHASE = "mis_wf4_reporting"   # NEW: the output-workbook-with-formulas phase

_NS = uuid.UUID("7c4e9a1f-3d6b-4f2a-8e5c-1a9d7b3f6c2e")   # own namespace, distinct from WF-1/2/3


def sid(*parts: str) -> str:
    return str(uuid.uuid5(_NS, "|".join(parts)))


def cfg(name: str):
    return "$('Load WF-4 Config').first().json." + name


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
         raw_body_expr=None, response_format=None, never_error=False, full_response=False,
         timeout=300000):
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
    if raw_body_expr:
        # "raw" body mode: the expression's own string result (our own JSON.stringify(...)) is
        # sent verbatim -- "json" body mode instead pre-validates the UI field as a JSON template
        # with embedded {{ }} placeholders, which a single whole-field IIFE expression fails
        # (found live, 2026-10-27: "The value in the 'JSON Body' field is not valid JSON").
        p["contentType"] = "raw"
        p["rawContentType"] = "application/json"
        p["body"] = "=" + raw_body_expr
    return p


# --------------------------------------------------------------------------------------------------
# 1  trigger. n8n refuses to ACTIVATE a workflow whose only trigger is a bare Manual Trigger
#    ("Workflow cannot be activated because it has no trigger node" -- found live, 2026-10-27,
#    the first time WF-4's live harness tried to activate it); `executeWorkflowTrigger` is the
#    minimal node type that both qualifies for activation AND needs no production wiring to WF-6
#    (the connection graph here still has nothing feeding into it -- it is a trigger TYPE, not a
#    live edge from WF-6; the harness's own temporary Execute-Workflow node is what calls it for
#    a live test, the same pattern WF-1/2/3 already use with their second trigger). Config below
#    defaults every field with `??` rather than branching on a separate Manual Trigger's
#    isExecuted flag, since there is now only the one trigger.
# --------------------------------------------------------------------------------------------------
nodes = [
    node("When Executed by WF-6", "executeWorkflowTrigger", {}, pos=(-620, 120), type_version=1),
]

# --------------------------------------------------------------------------------------------------
# 2  config
# --------------------------------------------------------------------------------------------------
nodes.append(node(
    "Load WF-4 Config", "set",
    assignments([
        ("period", "={{ String($json.reporting_period ?? $json.period ?? '2026-07').trim() }}", "string"),
        ("mode", "={{ String($json.mode ?? 'TEST').trim() }}", "string"),
        ("company_code", "={{ String($json.company_code ?? '1000').trim() }}", "string"),
        ("file_name", "={{ String($json.file_name ?? 'MIS_RAWTB_2026-07.xlsx').trim() }}", "string"),
        ("source_kind", "={{ String($json.source_kind ?? 'CLIENT_WORKBOOK').trim() }}", "string"),
        ("raw_tb_source_sheet", "={{ String($json.raw_tb_source_sheet ?? 'RAW TB').trim() }}", "string"),
        ("budget_source_sheet", "={{ String($json.budget_source_sheet ?? 'Budget 26-27').trim() }}", "string"),
        # Additive, disclosed (2026-11-04 five-month live test); default "1" preserves existing behaviour.
        ("require_budget", "={{ String($json.require_budget ?? '1').trim() }}", "string"),
        ("config_version", "={{ String($json.config_version ?? 'V0017').trim() }}", "string"),
        # 2026-11-27: plain literal, no $env -- the shared n8n instance's N8N_BLOCK_ENV_ACCESS_IN_NODE
        # guard (default-on) throws on ANY $env read, including one guarded by ||, before the fallback
        # is ever reached (see n8n/build_mis_wf0_v2.py's own note; same fix as the v2 WF-0 Config nodes).
        ("file_service_base_url", "=https://medreich-mis-file-service:8443", "string"),
        ("builder_base_url", "=https://medreich-mis-workbook-builder:8443", "string"),
    ]),
    pos=(-400, 120), type_version=3.4,
))

# --------------------------------------------------------------------------------------------------
# 3  provenance BEFORE anything else
# --------------------------------------------------------------------------------------------------
nodes.append(node(
    "Get Input Metadata", "httpRequest",
    http("GET",
         "{{ " + cfg("file_service_base_url") + " }}/files/input/{{ encodeURIComponent(" + cfg("file_name") + ") }}/metadata",
         FAS_CRED, never_error=True, full_response=True),
    pos=(-180, 120), type_version=4.2,
    creds={"httpHeaderAuth": FAS_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 4  create the run and open WF-4
# --------------------------------------------------------------------------------------------------
sha_expr = "($('Get Input Metadata').first().json.body?.sha256 ?? '')"
nodes.append(node(
    "Create Run + Open WF-4", "microsoftSql",
    mssql(
        "DECLARE @rid nvarchar(40); "
        "EXEC mis.usp_run_create "
        f"@company_code = {sqlstr(cfg('company_code'))}, "
        f"@mode = '{{{{ {cfg('mode')} }}}}', "
        "@trigger_type = 'MANUAL', "
        f"@period_label = {sqlstr(cfg('period'))}, "
        "@run_id_out = @rid OUTPUT, @emit = 0; "
        "EXEC mis.usp_wf4_open @run_id = @rid, "
        f"@reporting_period = {sqlstr(cfg('period'))}, "
        f"@raw_tb_source_sheet = {sqlstr(cfg('raw_tb_source_sheet'))}, "
        f"@budget_source_sheet = {sqlstr(cfg('budget_source_sheet'))}, "
        f"@source_kind = '{{{{ {cfg('source_kind')} }}}}', "
        f"@source_file = {sqlstr(cfg('file_name'))}, "
        f"@source_sha256 = {sqlstr(sha_expr)}, "
        f"@config_version = {sqlstr(cfg('config_version'))}"
    ),
    pos=(40, 120), type_version=1.1,
    creds={"microsoftSql": SQL_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 5  fetch the workbook bytes (two-step transfer: builder never gets filesystem access)
# --------------------------------------------------------------------------------------------------
nodes.append(node(
    "Read Input Workbook", "httpRequest",
    http("GET",
         "{{ " + cfg("file_service_base_url") + " }}/files/input/{{ encodeURIComponent(" + cfg("file_name") + ") }}",
         FAS_CRED, response_format="file", timeout=600000),
    pos=(260, 30), type_version=4.2,
    creds={"httpHeaderAuth": FAS_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 6  REUSE the existing WF-1 builder phase for RAW TB + BUDGET structural validation and cells.
# --------------------------------------------------------------------------------------------------
nodes.append(node(
    "Parse Input (shared builder)", "httpRequest",
    http("POST",
         "{{ " + cfg("builder_base_url") + " }}/v1/phases/" + BUILDER_INTAKE_PHASE + "/validate"
         "?run_id={{ encodeURIComponent($('Create Run + Open WF-4').first().json.run_id) }}"
         "&file_name={{ encodeURIComponent(" + cfg("file_name") + ") }}"
         "&raw_tb_sheet={{ encodeURIComponent(" + cfg("raw_tb_source_sheet") + ") }}"
         "&budget_sheet={{ encodeURIComponent(" + cfg("budget_source_sheet") + ") }}"
         "&strict=1"
         "&require_budget={{ encodeURIComponent(" + cfg("require_budget") + ") }}",
         WBB_CRED, body=True, content_type="binaryData", input_field="data", timeout=600000),
    pos=(480, 30), type_version=4.2,
    creds={"httpHeaderAuth": WBB_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 7  ONE consolidated round trip: stage cells, build lines/facts/budget/PL INR/pivot-check/
#    reconcile, then prepare the builder JSON payload as the FINAL (only) result set.
# --------------------------------------------------------------------------------------------------
rid = sqlstr("$('Create Run + Open WF-4').first().json.run_id")
builder_json = "$('Parse Input (shared builder)').first().json"
nodes.append(node(
    "Stage + Build + Facts + Budget + PL INR + Reconcile", "microsoftSql",
    mssql(
        f"EXEC mis.usp_run_begin_step @run_id = {rid}, @workflow_code = 'WF-4', "
        f"@n8n_execution_id = {sqlstr('$execution.id')}; "
        "EXEC mis.usp_wf4_stage_cells "
        f"@run_id = {rid}, "
        f"@cells_json = {sqlstr(f'JSON.stringify(({builder_json}.cells ?? []))')}, "
        f"@validation_ok = {{{{ String({builder_json}.validation_ok) === 'true' ? 1 : 0 }}}}, "
        f"@require_budget = {{{{ String({cfg('require_budget')}) === '0' ? 0 : 1 }}}}; "
        f"EXEC mis.usp_wf4_build_lines @run_id = {rid}; "
        f"EXEC mis.usp_wf4_build_facts @run_id = {rid}; "
        f"EXEC mis.usp_wf4_ingest_budget @run_id = {rid}; "
        f"EXEC mis.usp_wf4_build_pl_inr @run_id = {rid}; "
        f"EXEC mis.usp_wf4_check_pivot @run_id = {rid}; "
        f"EXEC mis.usp_wf4_reconcile @run_id = {rid}; "
        f"EXEC mis.usp_wf4_prepare_workbook_payload @run_id = {rid}"
    ),
    pos=(700, 30), type_version=1.1,
    creds={"microsoftSql": SQL_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 8  Build Output Workbook -- reshapes the SQL node's per-field JSON TEXT columns into the
#    builder's expected payload shape (pure data reshaping, never business arithmetic -- the same
#    posture as WF-2's `.filter()` and WF-1/2/3's IIFE failure-message expressions) and POSTs to
#    the NEW mis_wf4_reporting/build route. Every numeric cell in the response is a live formula.
# --------------------------------------------------------------------------------------------------
sql_json = "$('Stage + Build + Facts + Budget + PL INR + Reconcile').first().json"
reshape_iife = (
    "(() => {"
    f"const p = {sql_json};"
    # Only the 8 TOP-LEVEL columns are JSON TEXT (each its own nvarchar(max) @variable in
    # mis.usp_wf4_prepare_workbook_payload) and need JSON.parse. Fields NESTED inside them (units,
    # values_, components, adjustments, sum_keys, budget_rows-within-a-crosswalk-entry) were built
    # as a FOR JSON PATH subquery NESTED inside that SAME outer FOR JSON PATH query -- SQL Server
    # embeds a nested FOR JSON subquery as native JSON (an actual array/object), never as escaped
    # text, so those arrive here ALREADY as JS arrays (found live, 2026-10-27: "TypeError: the
    # JSON object must be str ... not list" when this code wrongly re-parsed them).
    "const rr = JSON.parse(p.raw_rows || '[]').map(r => ({...r, units: Object.fromEntries((r.units || []).map(u => [u.position_no, u.amount]))}));"
    "const br = JSON.parse(p.budget_rows || '[]').map(b => ({row_no: b.row_no, label: b.label, values: (b.values_ || []).map(v => v.amount_inr_lakh)}));"
    "const facts = JSON.parse(p.facts || '[]').map(f => ({...f, units: Object.fromEntries((f.units || []).map(u => [u.key, u.value]))}));"
    "const unitOrder = JSON.parse(p.unit_order || '[]').map(u => u.code);"
    "const lineDefs = JSON.parse(p.pl_inr_line_defs || '[]').map(l => ({...l, components: l.components || [], adjustments: l.adjustments || [], sum_keys: (l.sum_keys || []).map(m => m.member_key)}));"
    "const results = JSON.parse(p.pl_inr_results || '[]');"
    "const xwalkArr = JSON.parse(p.crosswalk || '[]');"
    "const crosswalk = Object.fromEntries(xwalkArr.map(e => [e.key, {budget_rows: (e.budget_rows || []).map(r => r.budget_row), status: e.status}]));"
    "const hcArr = JSON.parse(p.poc_hardcodes || '[]');"
    "const hardcodes = Object.fromEntries(hcArr.map(h => [h.key, {value: h.value, label: h.label, source: h.source, status: h.status}]));"
    "return JSON.stringify({raw_rows: rr, budget_rows: br, facts: facts, unit_order: unitOrder, "
    "pl_inr_line_defs: lineDefs, pl_inr_results: results, crosswalk_by_key: crosswalk, poc_hardcodes: hardcodes});"
    "})()"
)
nodes.append(node(
    "Build Output Workbook", "httpRequest",
    http("POST", "{{ " + cfg("builder_base_url") + " }}/v1/phases/" + BUILDER_REPORT_PHASE + "/build",
         WBB_CRED, body=True,
         raw_body_expr="{{ " + reshape_iife + " }}",
         full_response=True, timeout=300000),
    pos=(920, 30), type_version=4.2,
    creds={"httpHeaderAuth": WBB_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 9  Publish Output -- upload the built workbook bytes to the File Service's Intermediate zone, not
#    Output. WF-4's report is a diagnostic artifact nothing downstream reads back (WF-5 reads a
#    separate filesystem hand-off, WF-6 Finalize rebuilds the real deliverable from SQL alone); it
#    must never share the customer-visible Output folder with WF-6's actual final workbook (Workbook
#    Service Consolidation task, 2026-11-04). Same publish-verify-hash flow, different zone.
# --------------------------------------------------------------------------------------------------
out_name_expr = "$('Build Output Workbook').first().json.headers['x-output-file-name']"
nodes.append(node(
    "Publish Output", "httpRequest",
    http("PUT",
         "{{ " + cfg("file_service_base_url") + " }}/files/intermediate/{{ encodeURIComponent(" + out_name_expr + ") }}",
         FAS_CRED, body=True, content_type="binaryData", input_field="data", full_response=True, timeout=300000),
    pos=(1140, 30), type_version=4.2,
    creds={"httpHeaderAuth": FAS_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 10  Record Publication + Finish -- verifies the published copy's SHA-256 against the builder's
#     own X-Workbook-Sha256 header (never trusts a 200 status alone -- CLAUDE.md Sec.6), THEN
#     finishes the run. usp_wf4_finish refuses PASS/PASS_WITH_WARNINGS without a verified row.
# --------------------------------------------------------------------------------------------------
built_sha = "$('Build Output Workbook').first().json.headers['x-workbook-sha256']"
published_sha = "($('Publish Output').first().json.body?.sha256 ?? $('Publish Output').first().json.headers['x-workbook-sha256'] ?? '')"
built_bytes = "$('Build Output Workbook').first().json.headers['x-workbook-bytes']"
nodes.append(node(
    "Record Publication + Finish", "microsoftSql",
    mssql(
        "EXEC mis.usp_wf4_record_publication "
        f"@run_id = {rid}, "
        f"@output_file_name = {sqlstr(out_name_expr)}, "
        f"@output_sha256 = '{{{{ {built_sha} }}}}', "
        f"@output_bytes = {{{{ Number({built_bytes}) || 0 }}}}, "
        f"@verified_match = {{{{ String({built_sha}).toLowerCase() === String({published_sha}).toLowerCase() ? 1 : 0 }}}}; "
        f"EXEC mis.usp_wf4_finish @run_id = {rid}"
    ),
    pos=(1360, 30), type_version=1.1,
    creds={"microsoftSql": SQL_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 11-12  failure path.
# --------------------------------------------------------------------------------------------------
err_msg = (
    "(() => { const out = []; const add = (n) => { try { if (!$(n).isExecuted) return; "
    "for (const it of $(n).all()) { "
    "const e = it.json.error; if (e) out.push(n + ': ' + (typeof e === 'string' ? e : "
    "[e.httpCode ? 'HTTP ' + e.httpCode : '', e.message].filter(x => x).join(' | '))); } } "
    "catch (x) {} }; "
    "['Get Input Metadata','Create Run + Open WF-4','Read Input Workbook',"
    "'Parse Input (shared builder)','Stage + Build + Facts + Budget + PL INR + Reconcile',"
    "'Build Output Workbook','Publish Output','Record Publication + Finish'].forEach(add); "
    "return out.length ? out.join(' ;; ') : 'WF-4 failed at ' + ($prevNode.name ?? 'unknown'); })()"
)
# See build_mis_wf1.py's identical fix (docs/migration/phase-8-wf6-offline.md Sec.9):
# $('Create Run + Open WF-4') throws when resolved from a node reached via another node's error
# output -- an n8n platform behaviour -- so $json.run_id (already carried forward) is read first.
_wf4_failure_run_id_expr = (
    "(() => { try { return $json.run_id || $('Create Run + Open WF-4').first().json.run_id || ''; } "
    "catch (e) { return $json.run_id || ''; } })()"
)
nodes.append(node(
    "Record WF-4 Failure", "microsoftSql",
    mssql(
        "EXEC mis.usp_wf_record_failure "
        "@run_id = " + sqlstr(_wf4_failure_run_id_expr) + ", "
        "@workflow_code = 'WF-4', "
        "@failed_node = " + sqlstr("$prevNode.name") + ", "
        "@message = " + sqlstr(err_msg)
    ),
    pos=(1360, 260), type_version=1.1,
    creds={"microsoftSql": SQL_CRED}, always_output=True,
))
nodes.append(node(
    "Stop: WF-4 failed", "stopAndError",
    {"errorMessage": "={{ $json.message ?? 'WF-4 failed' }}"},
    pos=(1580, 260), type_version=1,
))

# --------------------------------------------------------------------------------------------------
# connections
# --------------------------------------------------------------------------------------------------
def main(*targets):
    return {"main": [[{"node": t, "type": "main", "index": 0} for t in targets]]}


def ok_or_fail(ok_target):
    return {"main": [
        [{"node": ok_target, "type": "main", "index": 0}],
        [{"node": "Record WF-4 Failure", "type": "main", "index": 0}],
    ]}


connections = {
    "When Executed by WF-6": main("Load WF-4 Config"),
    "Load WF-4 Config": main("Get Input Metadata"),
    "Get Input Metadata": ok_or_fail("Create Run + Open WF-4"),
    "Create Run + Open WF-4": ok_or_fail("Read Input Workbook"),
    "Read Input Workbook": ok_or_fail("Parse Input (shared builder)"),
    "Parse Input (shared builder)": ok_or_fail("Stage + Build + Facts + Budget + PL INR + Reconcile"),
    "Stage + Build + Facts + Budget + PL INR + Reconcile": ok_or_fail("Build Output Workbook"),
    "Build Output Workbook": ok_or_fail("Publish Output"),
    "Publish Output": ok_or_fail("Record Publication + Finish"),
    "Record WF-4 Failure": main("Stop: WF-4 failed"),
}
connections["Record Publication + Finish"] = {"main": [
    [],
    [{"node": "Record WF-4 Failure", "type": "main", "index": 0}],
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
print(f"  nodes      : {len(nodes)}  (limit 12, target 10)")
print(f"  size       : {OUT.stat().st_size:,} bytes")
print(f"  sha256     : {hashlib.sha256(OUT.read_bytes()).hexdigest()}")
print(f"  active     : {workflow['active']}")
