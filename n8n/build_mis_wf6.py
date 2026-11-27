"""Deterministic generator for the WF-6 (Master Orchestrator) n8n workflow.

Same conventions as build_mis_wf4.py/build_mis_wf5.py: stable UUIDs derived from node/field
names, credentials referenced BY NAME with id 'REPLACE_AT_IMPORT', no business logic in any n8n
node. The FIVE "Run WF-N" nodes reference their child workflow BY ID using n8n's resource-locator
"list" mode with a placeholder value + a cached name -- the same convention the EXECUTED Google
WF-6 itself used for its own five child links (docs/migration/phase-8-wf6-offline.md Sec.2,
WF6_WORKFLOW_PROVENANCE.md: "All child links use the 'list' mode with the child id and a cached
name"). The placeholder ids are resolved to the REAL imported workflow ids by
tests/live_n8n/mis_wf6_live.py's own `bind()` step, at import time -- never baked into this
generator, which cannot know them in advance (mirrors the existing credential-id-at-import
pattern, CLAUDE.md Sec.6).

WF-6 is the ONLY workflow that orchestrates the full chain. WF-1..WF-5 are called UNCHANGED via
Execute Workflow -- this generator writes NO node into any of their JSON files. (The SQL layer
DOES carry one small, disclosed, additive change to each of usp_wf1_finish/usp_wf2_finish/
usp_wf3_finish/usp_wf4_finish -- adding `run_id` to their own terminal SELECT, so WF-6 can identify
which calc.wfN_result row a given Execute-Workflow call produced; see Sec.4.x of
docs/migration/phase-8-wf6-offline.md for the full rationale. No n8n node of theirs changed.)

Node budget: this project's established target is 10-12 nodes for a single aggregate+publish
workflow (WF-4/WF-5's own disclosed departure). WF-6 orchestrates FIVE independent children, each
needing its own Execute-Workflow call AND its own FK-verified SQL adjudication (never collapsed
into one call, so a downstream child is never invoked once an earlier one has failed -- the task's
own explicit requirement) -- 2 nodes x 5 children = 10 nodes on their own, before the trigger,
config, run-creation, finish and failure path. The honest total here is higher than 12 and is
disclosed as such (same posture as every other phase's own node-count departure), per the explicit
instruction NOT to evade the count by hiding processing in a child workflow or omitting error
handling.

Failure propagation: mis.usp_wf6_record_child (R__19) THROWs immediately (AFTER recording, for
audit) when a child's own verdict is FAIL -- so the SAME onError -> continueErrorOutput ->
failure-recorder -> stopAndError convention every other node in this project already uses is
suficient to halt the chain at exactly the failed step, with NO separate IF-gate node needed per
child (live-verified, see that doc's Sec.4.x).

Usage:  python -I -B n8n/build_mis_wf6.py
"""
import hashlib
import json
import pathlib
import uuid

REPO = pathlib.Path(__file__).resolve().parents[1]
OUT = REPO / "n8n" / "workflows" / "MIS-WF-6 - Master Orchestrator.json"

WORKFLOW_NAME = "MIS-WF-6 - Master Orchestrator"
SQL_CRED = "Medreich MIS — Dev"
FAS_CRED = "Medreich MIS File Service API Key"
WBB_CRED = "Medreich MIS Workbook Builder API Key"
CRED_ID = "REPLACE_AT_IMPORT"
FINALIZE_PHASE = "mis_wf6_finalize"

# child workflow placeholders -- resolved to real ids at import time by mis_wf6_live.py's bind().
# Extra fields beyond {reporting_period, mode, company_code} are EACH CHILD'S OWN declared
# `executeWorkflowTrigger` input schema -- found live, 2026-10-29 (docs/migration/
# phase-8-wf6-offline.md Sec.4.x): the trigger declares these fields with EMPTY-STRING defaults,
# so when a caller omits one, n8n substitutes "" rather than letting the child's own "Load WF-N
# Config" node apply its literal fallback -- an empty file_name then fails the File Service's
# FILENAME_NOT_ALLOWED check. These literals are EXACTLY what each child's own standalone live
# driver (tests/live_n8n/mis_wfN_live.py) already supplies and has separately proven correct --
# not invented here, and not a business-rule choice WF-6 is making.
# "file_name"/"wf4_output_file_name" below are expressions reading Load WF-6 Config's own
# (now-parameterized, additive 2026-11-04) fields -- NOT literals -- so each child receives
# whichever file the caller named, defaulting to the exact prior 2026-07 literal when omitted.
_FILE_NAME_EXPR = "={{ " + "$('Load WF-6 Config').first().json.file_name" + " }}"
_WF4_OUTPUT_FILE_NAME_EXPR = "={{ " + "$('Load WF-6 Config').first().json.wf4_output_file_name" + " }}"
# raw_tb_source_sheet/require_budget: same additive parameterization (2026-11-04) -- real monthly
# exports use a differently-named RAW TB tab and carry no separate Budget tab at all; omitting
# either reproduces the exact prior literal ("RAW TB" / require everything).
_RAW_TB_SHEET_EXPR = "={{ " + "$('Load WF-6 Config').first().json.raw_tb_source_sheet" + " }}"
_REQUIRE_BUDGET_EXPR = "={{ " + "$('Load WF-6 Config').first().json.require_budget" + " }}"

CHILDREN = [
    ("WF-1", "MIS-WF-1 - Inputs", "REPLACE_WITH_MIS_WF1_ID", {
        "file_name": _FILE_NAME_EXPR, "source_kind": "CLIENT_WORKBOOK",
        "raw_tb_source_sheet": _RAW_TB_SHEET_EXPR, "budget_source_sheet": "Budget 26-27",
        "require_budget": _REQUIRE_BUDGET_EXPR, "config_version": "V0014",
    }),
    ("WF-2", "MIS-WF-2 - TB Current Month", "REPLACE_WITH_MIS_WF2_ID", {
        "file_name": _FILE_NAME_EXPR, "source_kind": "CLIENT_WORKBOOK",
        "raw_tb_source_sheet": _RAW_TB_SHEET_EXPR, "require_budget": _REQUIRE_BUDGET_EXPR,
        "config_version": "V0015",
    }),
    ("WF-3", "MIS-WF-3 - Mapping Currency Budget", "REPLACE_WITH_MIS_WF3_ID", {
        "file_name": _FILE_NAME_EXPR, "source_kind": "CLIENT_WORKBOOK",
        "raw_tb_source_sheet": _RAW_TB_SHEET_EXPR, "budget_source_sheet": "Budget 26-27",
        "require_budget": _REQUIRE_BUDGET_EXPR, "config_version": "V0016",
    }),
    ("WF-4", "MIS-WF-4 - Aggregation Report Generation", "REPLACE_WITH_MIS_WF4_ID", {
        "file_name": _FILE_NAME_EXPR, "source_kind": "CLIENT_WORKBOOK",
        "raw_tb_source_sheet": _RAW_TB_SHEET_EXPR, "budget_source_sheet": "Budget 26-27",
        "require_budget": _REQUIRE_BUDGET_EXPR, "config_version": "V0017",
    }),
    ("WF-5", "MIS-WF-5 - Plant-Level Reporting", "REPLACE_WITH_MIS_WF5_ID", {
        "wf4_output_file_name": _WF4_OUTPUT_FILE_NAME_EXPR,
    }),
]

_NS = uuid.UUID("7a1c4e8d-3f6b-4d2a-9e5c-1b8f6a2d4c7e")   # WF-6's own namespace


def sid(*parts: str) -> str:
    return str(uuid.uuid5(_NS, "|".join(parts)))


def cfg(name: str):
    return "$('Load WF-6 Config').first().json." + name


def sqlstr(expr: str) -> str:
    return "N'{{ String(" + expr + " ?? '').replace(/'/g, \"''\") }}'"


def node(name, ntype, params, *, pos, type_version, creds=None, on_error=None,
         always_output=None, retry=None, execute_once=None):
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
    if execute_once is not None:
        n["executeOnce"] = execute_once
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
# 1-2  triggers -- Manual (standalone, non-production) + executeWorkflowTrigger (future WF-7/
#      scheduler callability). Same two-trigger convention WF-1/2/3's own Manual Trigger
#      (non-production) + When-Executed-By pair already uses (CLAUDE.md Sec.6), the proven pattern
#      for a workflow n8n will actually let an operator ACTIVATE (a bare Manual Trigger alone is
#      refused -- the WF-4 finding this project already carries forward).
# --------------------------------------------------------------------------------------------------
nodes = [
    node("When Executed by Scheduler", "executeWorkflowTrigger", {}, pos=(-860, 40), type_version=1),
    node("Manual Trigger (non-production)", "manualTrigger", {}, pos=(-860, 220), type_version=1),
]

# --------------------------------------------------------------------------------------------------
# 3  config
# --------------------------------------------------------------------------------------------------
nodes.append(node(
    "Load WF-6 Config", "set",
    assignments([
        ("period", "={{ String($json.reporting_period ?? $json.period ?? '2026-07').trim() }}", "string"),
        ("mode", "={{ String($json.mode ?? 'TEST').trim() }}", "string"),
        ("company_code", "={{ String($json.company_code ?? '1000').trim() }}", "string"),
        # Additive, disclosed (2026-11-04 five-month test): WF-6 previously hardcoded every
        # child's own file_name/wf4_output_file_name to the single 2026-07 POC sample regardless
        # of which period was passed in, so no period other than 2026-07 could ever be tested
        # end-to-end. These two fields let a caller (the live driver, or a future scheduler)
        # name a DIFFERENT served file per run; omitting them reproduces the exact prior literal,
        # so every already-validated 2026-07 run is byte-for-byte unaffected.
        ("file_name", "={{ String($json.file_name ?? 'MIS_RAWTB_2026-07.xlsx').trim() }}", "string"),
        ("wf4_output_file_name", "={{ String($json.wf4_output_file_name ?? 'MIS_WF4OUTPUT_2026-07.xlsx').trim() }}", "string"),
        ("raw_tb_source_sheet", "={{ String($json.raw_tb_source_sheet ?? 'RAW TB').trim() }}", "string"),
        ("require_budget", "={{ String($json.require_budget ?? '1').trim() }}", "string"),
        # 2026-11-27: plain literal, no $env -- the shared n8n instance's N8N_BLOCK_ENV_ACCESS_IN_NODE
        # guard (default-on) throws on ANY $env read, including one guarded by ||, before the fallback
        # is ever reached (see n8n/build_mis_wf0_v2.py's own note; same fix as the v2 WF-0 Config nodes).
        ("file_service_base_url", "=https://medreich-mis-file-service:8443", "string"),
        ("builder_base_url", "=https://medreich-mis-workbook-builder:8443", "string"),
    ]),
    pos=(-620, 120), type_version=3.4,
))

# --------------------------------------------------------------------------------------------------
# 4  mint the MASTER run_id (no parent -- WF-6 sits at the top of the lineage) and open WF-6.
# --------------------------------------------------------------------------------------------------
nodes.append(node(
    "Create Master Run + Open WF-6", "microsoftSql",
    mssql(
        "DECLARE @rid nvarchar(40); "
        "EXEC mis.usp_run_create "
        f"@company_code = {sqlstr(cfg('company_code'))}, "
        f"@mode = '{{{{ {cfg('mode')} }}}}', "
        "@trigger_type = 'MANUAL', "
        f"@period_label = {sqlstr(cfg('period'))}, "
        "@run_id_out = @rid OUTPUT, @emit = 0; "
        "EXEC mis.usp_wf6_open @run_id = @rid, "
        f"@reporting_period = {sqlstr(cfg('period'))}, "
        f"@company_code = {sqlstr(cfg('company_code'))}"
    ),
    pos=(-380, 120), type_version=1.1,
    creds={"microsoftSql": SQL_CRED}, on_error="continueErrorOutput",
))

rid = sqlstr("$('Create Master Run + Open WF-6').first().json.run_id")

# --------------------------------------------------------------------------------------------------
# 5-14  five children, each a genuine Execute-Workflow call followed by its own FK-verified SQL
#       adjudication. onError on EITHER node routes straight to the shared failure path -- no IF
#       gate needed per child (see module docstring: usp_wf6_record_child throws immediately on a
#       FAIL verdict, after recording it for audit).
# --------------------------------------------------------------------------------------------------
x = -140
y_exec, y_rec = 30, 210
child_exec_names = {}
child_rec_names = {}
for wf_code, wf_cached_name, placeholder_id, extra_fields in CHILDREN:
    exec_name = f"Run {wf_code}"
    rec_name = f"Record {wf_code}"
    child_exec_names[wf_code] = exec_name
    child_rec_names[wf_code] = rec_name

    # workflowInputs (mappingMode defineBelow) IS required here, found live 2026-10-29: each
    # child's own `executeWorkflowTrigger` declares an input schema with EMPTY-STRING defaults
    # for every field (file_name, source_kind, raw_tb_source_sheet, ...) -- a caller that omits
    # one gets "" substituted by n8n itself, BEFORE the child's own "Load WF-N Config" node ever
    # gets a chance to apply its literal fallback, which then fails the File Service's
    # FILENAME_NOT_ALLOWED check on an empty filename. Every field below is EXACTLY what that
    # child's own standalone live driver (tests/live_n8n/mis_wfN_live.py) already supplies and has
    # separately proven correct -- WF-6 is not inventing or choosing any of these values.
    input_values = {
        "reporting_period": "={{ " + cfg("period") + " }}",
        "mode": "={{ " + cfg("mode") + " }}",
        "company_code": "={{ " + cfg("company_code") + " }}",
    }
    input_values.update({k: v for k, v in extra_fields.items()})
    nodes.append(node(
        exec_name, "executeWorkflow",
        {
            "workflowId": {
                "__rl": True, "value": placeholder_id, "mode": "list",
                "cachedResultName": wf_cached_name,
            },
            "workflowInputs": {"mappingMode": "defineBelow", "value": input_values},
            "options": {"waitForSubWorkflow": True},
        },
        pos=(x, y_exec), type_version=1.2,
        on_error="continueErrorOutput",
    ))

    # .last(), not .first(): found live 2026-10-29 (docs/migration/phase-8-wf6-offline.md
    # Sec.4.x) -- waitForSubWorkflow:true surfaces EVERY result set the child's own terminal
    # multi-EXEC SQL node produced as a SEPARATE item (e.g. WF-1's own build/reconcile/finish
    # calls each return one), not just the final one. The child's OWN run_id/status -- what
    # usp_wfN_finish's own SELECT returns -- is always the LAST item, never the first.
    claimed_status_expr = sqlstr(f"($('{exec_name}').last().json.status ?? '')")
    child_run_id_expr = sqlstr(f"($('{exec_name}').last().json.run_id ?? '')")
    nodes.append(node(
        rec_name, "microsoftSql",
        mssql(
            f"EXEC mis.usp_wf6_record_child @run_id = {rid}, @workflow_code = '{wf_code}', "
            f"@child_run_id = {child_run_id_expr}, @claimed_status = {claimed_status_expr}"
        ),
        pos=(x, y_rec), type_version=1.1,
        creds={"microsoftSql": SQL_CRED}, on_error="continueErrorOutput",
        # executeOnce=True -- found live 2026-10-29 (phase-8-wf6-offline.md Sec.9): WF-N's own
        # terminal multi-EXEC node returns multiple result-set items (the SAME quirk .last() above
        # already works around); without executeOnce, a microsoftSql node with no "Execute Once"
        # runs its query ONCE PER INCOMING ITEM by default, re-calling usp_wf6_record_child
        # (idempotently, but wastefully) once per extra item, and -- critically -- passing that
        # SAME multiplicity on to the NEXT child's Execute Workflow call, causing it to run 2-3x
        # CONCURRENTLY against the real downstream services (found live: 3 concurrent WF-2
        # executions, 2 of 3 lost a race against the shared Workbook Builder and failed). Every
        # expression here already reads via $(nodeName).last(), independent of which "current
        # item" triggered this execution, so running exactly once is correct and sufficient to
        # stop the fan-out at its origin -- the first node after a multi-item child.
        execute_once=True,
    ))
    x += 220

# --------------------------------------------------------------------------------------------------
# 15  finish -- controls + review registry + the final acceptance ladder.
# --------------------------------------------------------------------------------------------------
nodes.append(node(
    "Finish WF-6", "microsoftSql",
    mssql(f"EXEC mis.usp_wf6_finish @run_id = {rid}"),
    pos=(x, y_exec), type_version=1.1,
    creds={"microsoftSql": SQL_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 16-19  finalization -- the ONE-TIME final-workbook assembly/publish/dormant-audit step, run only
#        after the chain reaches a terminal status (PASS/REVIEW/FAIL -- usp_wf6_prepare_workbook_
#        payload's and usp_wf6c_run_dormant_audit's own guards accept all three, matching CLAUDE.md
#        Sec.6's audit-workbook rule: "generated only after the full chain reaches a terminal
#        state -- never speculatively"). A disclosed further departure from the 10-12 node target,
#        on top of the already-disclosed 17 (module docstring): assembling the approved 10-tab
#        customer deliverable from the already-validated WF-4/WF-5 SQL state, publishing it through
#        the File Service (CLAUDE.md Sec.6's binding publication rule, hash-verified same as every
#        other phase), and running the dormant/disputed-profit-centre audit (OQ-P2-02) are each a
#        genuine, distinct, fallible step -- never collapsed into fewer nodes just to chase a count.
# --------------------------------------------------------------------------------------------------
x += 220
nodes.append(node(
    "Prepare Final Workbook Payload", "microsoftSql",
    mssql(f"EXEC mis.usp_wf6_prepare_workbook_payload @master_run_id = {rid}"),
    pos=(x, y_exec), type_version=1.1,
    creds={"microsoftSql": SQL_CRED}, on_error="continueErrorOutput",
    # executeOnce -- found live 2026-11-03. The REAL fan-out origin is usp_wf6_finish itself: it
    # internally calls usp_wf6_check_controls and usp_wf6_build_review_registry (each with their
    # OWN terminal SELECT -- the review registry alone is 33+ rows), and every nested EXEC's own
    # result set flows through to the ONE outer EXEC call unless captured by INSERT...EXEC --
    # so "Finish WF-6" itself hands n8n ~38 separate items from a single execution, exactly the
    # same multi-result-set shape every "Run WF-N" child already has (and already works around
    # via .last() + executeOnce on the node immediately after it -- the SAME pattern, applied
    # here one level up). An EARLIER attempt put executeOnce on "Finish WF-6" itself instead --
    # wrong node: "Finish WF-6" only ever receives ONE input item, so executeOnce there was a
    # pure no-op and the live run still fanned out 38x downstream (38 concurrent workbook builds,
    # 38 concurrent Publish Output PUTs, 37 of which lost a race and failed). This node is the
    # first to actually RECEIVE that 38-item flood; executeOnce here is what stops it, since this
    # query doesn't read anything item-specific from Finish WF-6's own output (only {rid}, a
    # fixed expression already resolved earlier in the chain).
    execute_once=True,
))

x += 220
prep_json = "$('Prepare Final Workbook Payload').first().json"
nodes.append(node(
    "Build Final Workbook", "httpRequest",
    http("POST", "{{ " + cfg("builder_base_url") + " }}/v1/phases/" + FINALIZE_PHASE + "/build",
         WBB_CRED, body=True,
         raw_body_expr="{{ JSON.stringify(" + prep_json + ") }}",
         full_response=True, timeout=300000),
    pos=(x, y_exec), type_version=4.2,
    creds={"httpHeaderAuth": WBB_CRED}, on_error="continueErrorOutput",
))

x += 220
final_out_name_expr = "$('Build Final Workbook').first().json.headers['x-output-file-name']"
nodes.append(node(
    "Publish Final Workbook", "httpRequest",
    http("PUT",
         "{{ " + cfg("file_service_base_url") + " }}/files/output/{{ encodeURIComponent(" + final_out_name_expr + ") }}",
         FAS_CRED, body=True, content_type="binaryData", input_field="data", full_response=True, timeout=300000),
    pos=(x, y_exec), type_version=4.2,
    creds={"httpHeaderAuth": FAS_CRED}, on_error="continueErrorOutput",
))

x += 220
final_built_sha = "$('Build Final Workbook').first().json.headers['x-workbook-sha256']"
final_published_sha = ("($('Publish Final Workbook').first().json.body?.sha256 ?? "
                        "$('Publish Final Workbook').first().json.headers['x-workbook-sha256'] ?? '')")
wf4_output_sha_expr = "(" + prep_json + ".wf4_output_sha256 ?? '')"
nodes.append(node(
    "Record Final Publication + Dormant Audit", "microsoftSql",
    mssql(
        "EXEC mis.usp_wf6_record_publication "
        f"@run_id = {rid}, "
        f"@output_file = {sqlstr(final_out_name_expr)}, "
        f"@output_sha256 = '{{{{ {final_built_sha} }}}}', "
        f"@verified_match = {{{{ String({final_built_sha}).toLowerCase() === String({final_published_sha}).toLowerCase() ? 1 : 0 }}}}; "
        "EXEC mis.usp_wf6c_run_dormant_audit "
        f"@master_run_id = {rid}, "
        f"@source_sha256 = {sqlstr(wf4_output_sha_expr)}, "
        f"@output_sha256 = '{{{{ {final_built_sha} }}}}'"
    ),
    pos=(x, y_exec), type_version=1.1,
    creds={"microsoftSql": SQL_CRED}, on_error="continueErrorOutput",
))

# --------------------------------------------------------------------------------------------------
# 20-21  failure path. Reuses the SAME shared failure-recording procedure every phase uses
#        (mis.usp_wf_record_failure, R__07) -- no new proc needed.
# --------------------------------------------------------------------------------------------------
_watched_nodes = (
    "['Create Master Run + Open WF-6'," +
    ",".join(f"'{child_exec_names[c[0]]}','{child_rec_names[c[0]]}'" for c in CHILDREN) +
    ",'Finish WF-6','Prepare Final Workbook Payload','Build Final Workbook'," +
    "'Publish Final Workbook','Record Final Publication + Dormant Audit']"
)
err_msg = (
    "(() => { const out = []; const add = (n) => { try { if (!$(n).isExecuted) return; "
    "for (const it of $(n).all()) { "
    "const e = it.json.error; if (e) out.push(n + ': ' + (typeof e === 'string' ? e : "
    "[e.httpCode ? 'HTTP ' + e.httpCode : '', e.message].filter(x => x).join(' | '))); } } "
    "catch (x) {} }; "
    f"{_watched_nodes}.forEach(add); "
    "return out.length ? out.join(' ;; ') : 'WF-6 failed at ' + ($prevNode.name ?? 'unknown'); })()"
)
nodes.append(node(
    "Record WF-6 Failure", "microsoftSql",
    mssql(
        "EXEC mis.usp_wf_record_failure "
        "@run_id = " + sqlstr("(() => { try { return $json.run_id || $('Create Master Run + Open WF-6').first().json.run_id || ''; } catch (e) { return $json.run_id || ''; } })()") + ", "
        "@workflow_code = 'WF-6', "
        "@failed_node = " + sqlstr("$prevNode.name") + ", "
        "@message = " + sqlstr(err_msg)
    ),
    pos=(x, y_rec), type_version=1.1,
    creds={"microsoftSql": SQL_CRED}, always_output=True,
))
nodes.append(node(
    "Stop: WF-6 failed", "stopAndError",
    {"errorMessage": "={{ $json.message ?? 'WF-6 failed' }}"},
    pos=(x + 220, y_rec), type_version=1,
))

# --------------------------------------------------------------------------------------------------
# connections
# --------------------------------------------------------------------------------------------------
def main(*targets):
    return {"main": [[{"node": t, "type": "main", "index": 0} for t in targets]]}


def ok_or_fail(ok_target):
    return {"main": [
        [{"node": ok_target, "type": "main", "index": 0}],
        [{"node": "Record WF-6 Failure", "type": "main", "index": 0}],
    ]}


connections = {
    "When Executed by Scheduler": main("Load WF-6 Config"),
    "Manual Trigger (non-production)": main("Load WF-6 Config"),
    "Load WF-6 Config": main("Create Master Run + Open WF-6"),
    "Create Master Run + Open WF-6": ok_or_fail(child_exec_names["WF-1"]),
    "Record WF-6 Failure": main("Stop: WF-6 failed"),
}
chain = [child_exec_names["WF-1"]]
for i, (wf_code, _, _, _) in enumerate(CHILDREN):
    chain.append(child_rec_names[wf_code])
    if i + 1 < len(CHILDREN):
        chain.append(child_exec_names[CHILDREN[i + 1][0]])
chain.append("Finish WF-6")
chain.append("Prepare Final Workbook Payload")
chain.append("Build Final Workbook")
chain.append("Publish Final Workbook")
chain.append("Record Final Publication + Dormant Audit")
for a, b in zip(chain[:-1], chain[1:]):
    connections[a] = ok_or_fail(b)
connections["Record Final Publication + Dormant Audit"] = {"main": [
    [],
    [{"node": "Record WF-6 Failure", "type": "main", "index": 0}],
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
print(f"  nodes      : {len(nodes)}  (disclosed departure from the 10-12 target -- see module docstring)")
print(f"  size       : {OUT.stat().st_size:,} bytes")
print(f"  sha256     : {hashlib.sha256(OUT.read_bytes()).hexdigest()}")
