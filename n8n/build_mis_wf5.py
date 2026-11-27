"""Deterministic generator for the WF-5 (Plant-Level MIS Engine) n8n workflow.

Same conventions as build_mis_wf4.py: stable UUIDs derived from node/field names, credentials
referenced BY NAME with id 'REPLACE_AT_IMPORT', no business logic in any n8n node, a single
`executeWorkflowTrigger` (not a bare Manual Trigger -- n8n refuses to ACTIVATE a workflow whose
only trigger is Manual, the same WF-4 finding this project already carries forward).

Node budget: 8-12 (WF-5's own directive), target 10. WF-5 needs the same shape as WF-4 -- read an
upstream file, parse it, run the SQL pipeline, build + publish a deliverable -- so it lands at the
same 12-node floor WF-4 already established for that exact combination of responsibilities, not an
unexplained overrun.

WF-5 is a THIN orchestrator over the offline-verified implementation:
    upstream input                             -> the LATEST VALIDATED WF-4 output workbook's own
                                                   'Current Month PL' tab (File Service /files/output,
                                                   READ ONLY -- WF-5 never writes to a WF-1..WF-4 file)
    xlsx parsing (keeps parsing out of n8n)    -> the NEW Workbook Builder phase `mis_wf5_reporting`
                                                   (POST /v1/phases/mis_wf5_reporting/parse)
    line/unit grain, plant-column partition,
    Operating Statement/P&L fold, pivot check,
    reconciliation R1-R6, WF-5 Review, status   -> mis.usp_wf5_* procedures (R__17)
    output workbook generation (genuine live
    formulas + a native 3-level pivot)          -> the SAME Workbook Builder phase
                                                   (POST /v1/phases/mis_wf5_reporting/build),
                                                   image medreich-workbook-builder:mis-v6
                                                   (additive cutover from mis-v5)
n8n contributes routing and the JSON-reshaping needed to bridge SQL's per-field JSON text columns
into the builder's expected payload shape (pure data reshaping, never business arithmetic -- the
same posture as WF-4's own `reshape_iife`), plus the output-file publish + verify step. The full
business-rule config (services/mis_workbook_builder/wf5_report_config.json) is embedded VERBATIM
in "Load WF-5 Config" -- the SAME pattern the EXECUTED Google WF-5's own "Load WF-5 Config" Code
node uses (M0-Baseline/snapshots/20261021T152346Z/definitions/WF-5__ygBkKMIQE7ioyLUj.json), a
deliberate departure from WF-4's config node (which carries only scalars, because WF-4's row
structure is already fully SQL-ref-table-driven and never needed the raw config object at the
builder boundary) -- both are legitimate, phase-appropriate choices per CLAUDE.md Sec.3's
precedence (the executed Google workflow's own behaviour), not an unexplained inconsistency.

WF-5 is INDEPENDENT of WF-1/WF-2/WF-3/WF-4: its own run_id, its own calc.wf5_* tables, no Execute-
Workflow edge to any of them, no shared SQL state. Reads the upstream WF-4 output file but never
holds a live SQL dependency on WF-4's own run/calc rows.

Usage:  python -I -B n8n/build_mis_wf5.py
"""
import hashlib
import json
import pathlib
import re
import uuid

REPO = pathlib.Path(__file__).resolve().parents[1]
OUT = REPO / "n8n" / "workflows" / "MIS-WF-5 - Plant-Level Reporting.json"
WF5_CONFIG = REPO / "services" / "mis_workbook_builder" / "wf5_report_config.json"

WORKFLOW_NAME = "MIS-WF-5 - Plant-Level Reporting"
SQL_CRED = "Medreich MIS — Dev"
FAS_CRED = "Medreich MIS File Service API Key"
WBB_CRED = "Medreich MIS Workbook Builder API Key"
CRED_ID = "REPLACE_AT_IMPORT"
BUILDER_PHASE = "mis_wf5_reporting"

_NS = uuid.UUID("2b6f1d4a-9c7e-4a3b-8f1d-6e2c5a9b7d3f")   # own namespace, distinct from WF-1..WF-4


def sid(*parts: str) -> str:
    return str(uuid.uuid5(_NS, "|".join(parts)))


def cfg(name: str):
    return "$('Load WF-5 Config').first().json." + name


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
        p["contentType"] = "raw"
        p["rawContentType"] = "application/json"
        p["body"] = "=" + raw_body_expr
    return p


# --------------------------------------------------------------------------------------------------
# 1  trigger -- single executeWorkflowTrigger (see module docstring: WF-4's own finding).
# --------------------------------------------------------------------------------------------------
nodes = [
    node("When Executed by WF-6", "executeWorkflowTrigger", {}, pos=(-620, 120), type_version=1),
]

# --------------------------------------------------------------------------------------------------
# 2  config -- a SET node (n8n-nodes-base.set, the type already proven by WF-0.1 v2 -- CLAUDE.md
#    Sec.6 restricts every node here to an already-proven type/version, so this is a `set` node,
#    NOT a Code node, even though the EXECUTED Google WF-5's own "Load WF-5 Config" node is a Code
#    node (M0-Baseline/snapshots/20261021T152346Z/definitions/WF-5__ygBkKMIQE7ioyLUj.json) -- the
#    project's own binding node-type restriction outranks matching that one implementation detail;
#    WF-5 still reproduces the EXECUTED BEHAVIOUR (the full business-rule config made available to
#    every downstream node under the SAME field name, `cfg`), just via a proven node type. Scalars
#    get ordinary string assignments; the full wf5_report_config.json is embedded verbatim as ONE
#    `object`-typed assignment (`cfg`) so every downstream expression can read
#    `$('Load WF-5 Config').first().json.cfg.<key>` exactly as if it had come from a Code node.
# --------------------------------------------------------------------------------------------------
_wf5_cfg_text = WF5_CONFIG.read_text(encoding="utf-8")
_wf5_cfg_obj = json.loads(_wf5_cfg_text)                      # validated: must parse as JSON
_wf5_cfg_json_literal = json.dumps(_wf5_cfg_obj, ensure_ascii=False)
# n8n's expression parser finds the END of a `{{ ... }}` expression by scanning for the first
# literal "}}" -- compact JSON is FULL of adjacent closing braces from nested objects, so the
# unmodified literal truncates the expression mid-JSON ("invalid syntax", found live, 2026-10-29).
# Inserting a space between every pair of adjacent "}" removes every literal "}}" token while
# staying valid JS object-literal syntax (whitespace between tokens is insignificant).
_wf5_cfg_json_literal = re.sub(r"(?<=\})(?=\})", " ", _wf5_cfg_json_literal)

nodes.append(node(
    "Load WF-5 Config", "set",
    assignments([
        ("period", "={{ String($json.reporting_period ?? $json.period ?? '2026-07').trim() }}", "string"),
        ("mode", "={{ String($json.mode ?? 'TEST').trim() }}", "string"),
        ("company_code", "={{ String($json.company_code ?? '1000').trim() }}", "string"),
        ("wf4_output_file_name", "={{ String($json.wf4_output_file_name ?? 'MIS_WF4OUTPUT_2026-07.xlsx').trim() }}", "string"),
        # 2026-11-27: plain literal, no $env -- the shared n8n instance's N8N_BLOCK_ENV_ACCESS_IN_NODE
        # guard (default-on) throws on ANY $env read, including one guarded by ||, before the fallback
        # is ever reached (see n8n/build_mis_wf0_v2.py's own note; same fix as the v2 WF-0 Config nodes).
        ("file_service_base_url", "=https://medreich-mis-file-service:8443", "string"),
        ("builder_base_url", "=https://medreich-mis-workbook-builder:8443", "string"),
        ("cfg", "={{ " + _wf5_cfg_json_literal + " }}", "object"),
    ]),
    pos=(-400, 120), type_version=3.4,
))

# --------------------------------------------------------------------------------------------------
# 3  confirm the upstream WF-4 output exists before reading it (two-step transfer: the builder
#    never gets filesystem access, same WF-1/2/3/4 pattern).
#
#    Reads from the File Service INPUT zone, NOT /files/output/ -- found live, 2026-10-29: the
#    File Service's Output zone is PUBLISH-ONLY (PUT works; GET /files/output/<name> -- the
#    content route, not /metadata, which DOES work -- returns 404 NO_SUCH_ROUTE by design, since
#    Output is a customer drop zone, never meant to be read back by another workflow). Input GET
#    is the only proven read route (CLAUDE.md Sec.1's own File Service zones). This project's
#    documented, disclosed upstream hand-off for THIS phase (pending a future WF-6 orchestration
#    convention): the latest validated WF-4 output is copied, filesystem-side, into
#    <File Service Input>\MIS_WF4OUTPUT_<period>.xlsx (the same mechanism that already populates
#    every other Input-zone file here) before WF-5 runs -- see
#    docs/migration/phase-7-wf5-offline.md Sec.2 for the full evidence trail and the open question
#    this leaves for WF-6.
# --------------------------------------------------------------------------------------------------
nodes.append(node(
    "Get WF-4 Output Metadata", "httpRequest",
    http("GET",
         "{{ " + cfg("file_service_base_url") + " }}/files/input/{{ encodeURIComponent(" + cfg("wf4_output_file_name") + ") }}/metadata",
         FAS_CRED, never_error=True, full_response=True),
    pos=(-180, 120), type_version=4.2,
    creds={"httpHeaderAuth": FAS_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 4  create the run and open WF-5
# --------------------------------------------------------------------------------------------------
sha_expr = "($('Get WF-4 Output Metadata').first().json.body?.sha256 ?? '')"
nodes.append(node(
    "Create Run + Open WF-5", "microsoftSql",
    mssql(
        "DECLARE @rid nvarchar(40); "
        "EXEC mis.usp_run_create "
        f"@company_code = {sqlstr(cfg('company_code'))}, "
        f"@mode = '{{{{ {cfg('mode')} }}}}', "
        "@trigger_type = 'MANUAL', "
        f"@period_label = {sqlstr(cfg('period'))}, "
        "@run_id_out = @rid OUTPUT, @emit = 0; "
        "EXEC mis.usp_wf5_open @run_id = @rid, "
        f"@reporting_period = {sqlstr(cfg('period'))}, "
        f"@wf4_output_file = {sqlstr(cfg('wf4_output_file_name'))}, "
        f"@wf4_output_sha256 = {sqlstr(sha_expr)}"
    ),
    pos=(40, 120), type_version=1.1,
    creds={"microsoftSql": SQL_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 5  fetch the upstream WF-4 output workbook bytes
# --------------------------------------------------------------------------------------------------
nodes.append(node(
    "Read WF-4 Output Workbook", "httpRequest",
    http("GET",
         "{{ " + cfg("file_service_base_url") + " }}/files/input/{{ encodeURIComponent(" + cfg("wf4_output_file_name") + ") }}",
         FAS_CRED, response_format="file", timeout=600000),
    pos=(260, 30), type_version=4.2,
    creds={"httpHeaderAuth": FAS_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 6  parse the upstream 'Current Month PL' tab into a flat cell list (shared builder; keeps xlsx
#    parsing out of n8n Code nodes -- CLAUDE.md architecture doctrine).
# --------------------------------------------------------------------------------------------------
nodes.append(node(
    "Parse Current Month PL (shared builder)", "httpRequest",
    http("POST",
         "{{ " + cfg("builder_base_url") + " }}/v1/phases/" + BUILDER_PHASE + "/parse",
         WBB_CRED, body=True, content_type="binaryData", input_field="data", timeout=120000),
    pos=(480, 30), type_version=4.2,
    creds={"httpHeaderAuth": WBB_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 7  ONE consolidated round trip: stage the parsed cells, build the line/unit grain, the plant-
#    column partition, every Operating Statement / Plant-wise P&L cell, the pivot check, R1-R6
#    reconciliation, the WF-5 Review audit trail, then prepare the builder JSON payload as the
#    FINAL (only) result set.
# --------------------------------------------------------------------------------------------------
rid = sqlstr("$('Create Run + Open WF-5').first().json.run_id")
parsed_json = "$('Parse Current Month PL (shared builder)').first().json"
nodes.append(node(
    "Stage + Build + Partition + OS/PL + Reconcile + Review", "microsoftSql",
    mssql(
        "DECLARE @rid2 nvarchar(40) = " + rid + "; "
        "EXEC mis.usp_run_begin_step @run_id = @rid2, @workflow_code = 'WF-5', "
        f"@n8n_execution_id = {sqlstr('$execution.id')}; "
        "EXEC mis.usp_wf5_stage_cmpl_cells @run_id = @rid2, "
        f"@cells_json = {sqlstr(f'JSON.stringify(({parsed_json}.cells ?? []))')}, "
        f"@validation_ok = {{{{ Array.isArray({parsed_json}.cells) && {parsed_json}.cells.length > 0 ? 1 : 0 }}}}; "
        "EXEC mis.usp_wf5_build_lines @run_id = @rid2; "
        "EXEC mis.usp_wf5_build_partition @run_id = @rid2; "
        "EXEC mis.usp_wf5_build_os_pl @run_id = @rid2; "
        "EXEC mis.usp_wf5_check_pivot @run_id = @rid2; "
        "EXEC mis.usp_wf5_reconcile @run_id = @rid2, @wf4_output_unmodified = 1; "
        "EXEC mis.usp_wf5_build_review @run_id = @rid2; "
        "EXEC mis.usp_wf5_prepare_workbook_payload @run_id = @rid2"
    ),
    pos=(700, 30), type_version=1.1,
    creds={"microsoftSql": SQL_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 8  Build Output Workbook -- reshapes the SQL node's per-field JSON TEXT columns into the
#    builder's expected payload shape (pure data reshaping, never business arithmetic) and POSTs
#    to mis_wf5_reporting/build. Every numeric cell in the response is a live formula or a
#    genuine native pivot field.
# --------------------------------------------------------------------------------------------------
sql_json = "$('Stage + Build + Partition + OS/PL + Reconcile + Review').first().json"
reshape_iife = (
    "(() => {"
    f"const p = {sql_json};"
    "const unitOrder = JSON.parse(p.unit_order || '[]').map(u => u.code);"
    "const plantColsRaw = JSON.parse(p.plant_cols || '[]');"
    "const plantCols = plantColsRaw.map(c => ({code: c.code, label: c.label, group: c.group, "
    "poc_validated: !!c.poc_validated, profit_centres: (c.profit_centres || []).map(x => x.profit_centre)}));"
    "const codeToLabel = Object.fromEntries(plantCols.map(c => [c.code, c.label]));"
    "const cmplRows = JSON.parse(p.cmpl_rows || '[]').map(r => ({...r, "
    "units: Object.fromEntries((r.units || []).map(u => [u.profit_centre, u.amount_lakh]))}));"
    "const reshapeRows = (raw) => raw.map(r => ({"
    "key: r.line_key, label: r.label, row_type: 'X', "
    "values: Object.fromEntries((r.results || []).filter(x => codeToLabel[x.plant_column_code]).map(x => [codeToLabel[x.plant_column_code], x.amount_lakh])), "
    "total: r.total_lakh, na: (r.kind === 'na') || !!r.total_is_na, ref_key: r.os_key}));"
    "const osRows = reshapeRows(JSON.parse(p.os_rows || '[]'));"
    "const plRows = reshapeRows(JSON.parse(p.pl_rows || '[]'));"
    "const reviewHeader = ['Control ID','Category','Report','Plant','Line','GL','Automation amount (INR L)',"
    "'Client amount (INR L)','Variance','Source classification','Explanation','Action required','POC status'];"
    "const reviewKeys = ['control_id','category','report','plant','line','gl','auto_amount','client_amount',"
    "'variance','source_class','explanation','action_required','poc_status'];"
    "const reviewRows = JSON.parse(p.review_rows || '[]').map(r => reviewKeys.map(k => r[k] ?? null));"
    "const configDisclosure = [['status', p.status], ['pl_fact_count', p.pl_fact_count], "
    "['partition_ok', !!p.partition_ok], ['reconciled', !!p.reconciled], "
    "['hard_fail_count', p.hard_fail_count], ['warning_count', p.warning_count]];"
    "return JSON.stringify({cmpl_rows: cmplRows, unit_order: unitOrder, plant_cols: plantCols, "
    "cfg: " + cfg("cfg") + ", review_header: reviewHeader, review_rows: reviewRows, "
    "config_disclosure: configDisclosure, os_rows: osRows, pl_rows: plRows});"
    "})()"
)
nodes.append(node(
    "Build Output Workbook", "httpRequest",
    http("POST", "{{ " + cfg("builder_base_url") + " }}/v1/phases/" + BUILDER_PHASE + "/build",
         WBB_CRED, body=True,
         raw_body_expr="{{ " + reshape_iife + " }}",
         full_response=True, timeout=300000),
    pos=(920, 30), type_version=4.2,
    creds={"httpHeaderAuth": WBB_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 9  Publish Output -- upload the built workbook bytes to the File Service's Intermediate zone, not
#    Output. WF-5's report is a diagnostic artifact nothing downstream reads back (WF-6 Finalize
#    rebuilds the real deliverable from SQL alone); it must never share the customer-visible Output
#    folder with WF-6's actual final workbook (Workbook Service Consolidation task, 2026-11-04).
#    Same publish-verify-hash flow, different zone.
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
#     finishes the run. usp_wf5_finish refuses PASS/PASS_WITH_WARNINGS without a verified row.
# --------------------------------------------------------------------------------------------------
built_sha = "$('Build Output Workbook').first().json.headers['x-workbook-sha256']"
published_sha = "($('Publish Output').first().json.body?.sha256 ?? $('Publish Output').first().json.headers['x-workbook-sha256'] ?? '')"
built_bytes = "$('Build Output Workbook').first().json.headers['x-workbook-bytes']"
nodes.append(node(
    "Record Publication + Finish", "microsoftSql",
    mssql(
        "EXEC mis.usp_wf5_record_publication "
        f"@run_id = {rid}, "
        f"@output_file_name = {sqlstr(out_name_expr)}, "
        f"@output_sha256 = '{{{{ {built_sha} }}}}', "
        f"@output_bytes = {{{{ Number({built_bytes}) || 0 }}}}, "
        f"@verified_match = {{{{ String({built_sha}).toLowerCase() === String({published_sha}).toLowerCase() ? 1 : 0 }}}}; "
        f"EXEC mis.usp_wf5_finish @run_id = {rid}"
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
    "['Get WF-4 Output Metadata','Create Run + Open WF-5','Read WF-4 Output Workbook',"
    "'Parse Current Month PL (shared builder)','Stage + Build + Partition + OS/PL + Reconcile + Review',"
    "'Build Output Workbook','Publish Output','Record Publication + Finish'].forEach(add); "
    "return out.length ? out.join(' ;; ') : 'WF-5 failed at ' + ($prevNode.name ?? 'unknown'); })()"
)
# See build_mis_wf1.py's identical fix (docs/migration/phase-8-wf6-offline.md Sec.9):
# $('Create Run + Open WF-5') throws when resolved from a node reached via another node's error
# output -- an n8n platform behaviour -- so $json.run_id (already carried forward) is read first.
_wf5_failure_run_id_expr = (
    "(() => { try { return $json.run_id || $('Create Run + Open WF-5').first().json.run_id || ''; } "
    "catch (e) { return $json.run_id || ''; } })()"
)
nodes.append(node(
    "Record WF-5 Failure", "microsoftSql",
    mssql(
        "EXEC mis.usp_wf_record_failure "
        "@run_id = " + sqlstr(_wf5_failure_run_id_expr) + ", "
        "@workflow_code = 'WF-5', "
        "@failed_node = " + sqlstr("$prevNode.name") + ", "
        "@message = " + sqlstr(err_msg)
    ),
    pos=(1360, 260), type_version=1.1,
    creds={"microsoftSql": SQL_CRED}, always_output=True,
))
nodes.append(node(
    "Stop: WF-5 failed", "stopAndError",
    {"errorMessage": "={{ $json.message ?? 'WF-5 failed' }}"},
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
        [{"node": "Record WF-5 Failure", "type": "main", "index": 0}],
    ]}


connections = {
    "When Executed by WF-6": main("Load WF-5 Config"),
    "Load WF-5 Config": main("Get WF-4 Output Metadata"),
    "Get WF-4 Output Metadata": ok_or_fail("Create Run + Open WF-5"),
    "Create Run + Open WF-5": ok_or_fail("Read WF-4 Output Workbook"),
    "Read WF-4 Output Workbook": ok_or_fail("Parse Current Month PL (shared builder)"),
    "Parse Current Month PL (shared builder)": ok_or_fail("Stage + Build + Partition + OS/PL + Reconcile + Review"),
    "Stage + Build + Partition + OS/PL + Reconcile + Review": ok_or_fail("Build Output Workbook"),
    "Build Output Workbook": ok_or_fail("Publish Output"),
    "Publish Output": ok_or_fail("Record Publication + Finish"),
    "Record WF-5 Failure": main("Stop: WF-5 failed"),
}
connections["Record Publication + Finish"] = {"main": [
    [],
    [{"node": "Record WF-5 Failure", "type": "main", "index": 0}],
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
