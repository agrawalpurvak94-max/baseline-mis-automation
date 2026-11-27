"""Deterministic generator for the COMPACT MIS business workflows (DL-034) - same business process, same SQL logic, same services as the validated
build_mis_wf0.py (v1, 43 / 47 nodes), with 18 / 19 nodes:
  MIS-WF-0.1 v2 - SAP Input Processing
  MIS-WF-0.2 v2 - RAW TB Build, Reconciliation & Release
Node budget is met by grouping cohesive steps behind stage-level SQL procedures (sql/repeatable/R__08_mis_compact_workflow.sql) and service contracts, not by
moving logic into n8n: there is NO Code node; every visible business stage still calls the proven procedures; the per-file intake runs as items through ONE
Read / Intake / Stage chain; the builder validates against the SQL expectation inside POST /build; the File Service's PUT answer (201 + sha-256 + size of the
stored file, 409 on an existing name) is the read-back; SQL decides publication and RAISES when it is not verified.
Usage: python n8n/build_mis_wf0_v2.py   /   import build_mis_wf0_v2; build_mis_wf0_v2.build_all() -> {filename: json_text}"""
import json
import os
import uuid

import build_mis_wf0 as v1
from build_mis_wf0 import WF, FS, WB, sq, err_text

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "workflows")
WF01 = "MIS-WF-0.1 v2 - SAP Input Processing"
WF02 = "MIS-WF-0.2 v2 - RAW TB Build, Reconciliation & Release"
WF01_ID_PLACEHOLDER = "REPLACE_WITH_MIS-WF-0.1-v2_ID"
PHASE = v1.PHASE
MANUAL = "Manual Trigger (non-production)"
# 2026-11-27: literal (no $env) service URLs for the v2 Config nodes only -- v1.FILE_SERVICE_URL/BUILDER_URL read
# $env.MIS_FILE_SERVICE_URL/MIS_BUILDER_URL, which the shared n8n instance's own default now blocks
# (NodeOperationError "access to env vars denied", N8N_BLOCK_ENV_ACCESS_IN_NODE). These are the SAME literal
# fallback values v1's constants already carried (the Docker-DNS names on mis-net), just with the $env lookup
# dropped -- v1 and its legacy workflows are untouched, so this is scoped to the v2 Config nodes only.
FILE_SERVICE_URL = "=https://medreich-mis-file-service:8443"
BUILDER_URL = "=https://medreich-mis-workbook-builder:8443"
# non-production manual defaults (used ONLY when the manual trigger fired; an orchestrator call must supply every field)
MANUAL_DEFAULTS = {"period": "2026-08", "mode": "TEST", "data_classification": "REAL_DEV", "submission_label": ""}


def req(field):
    """request field: the manual default when the manual trigger fired, else exactly what the caller passed (never defaulted)"""
    return "={{ $('%s').isExecuted ? '%s' : String($json.%s ?? '').trim() }}" % (MANUAL, MANUAL_DEFAULTS[field], field)


def switch(w, n, key, outputs, pos, notes):
    rules = []
    for i, val in enumerate(outputs):
        rules.append({"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 1},
                                     "conditions": [{"id": str(uuid.uuid5(v1.NS, w.name + "|" + n + "|r%d" % i)), "leftValue": "={{ $json.%s }}" % key, "rightValue": val,
                                                     "operator": {"type": "string", "operation": "equals"}}], "combinator": "and"},
                      "renameOutput": True, "outputKey": val})
    return w.node(n, "n8n-nodes-base.switch", 3, {"rules": {"values": rules}, "options": {"fallbackOutput": "extra", "renameFallbackOutput": "UNEXPECTED"}}, pos, notes=notes)


def triggers(w):
    w.node("When Executed by Another Workflow", "n8n-nodes-base.executeWorkflowTrigger", 1, {}, [0, 0],
           notes="Called by MIS-WF-0.2 v2 (or an orchestrator) with {period: 'YYYY-MM', mode, data_classification[, submission_label]}. Nothing is defaulted on this path.")
    w.node(MANUAL, "n8n-nodes-base.manualTrigger", 1, {}, [0, 200],
           notes="Non-production manual run: uses the defaults written in the config node (period %(period)s, mode %(mode)s, %(data_classification)s)." % MANUAL_DEFAULTS)


def causes_expr(stage_nodes):
    """ALL error evidence of the execution, not only the item that reached the handler: the error output (output 1) of every stage node that ran, plus the incoming
    items. The two SAP files are parallel items, so the real cause (e.g. HTTP 422 WRONG_FILE_KIND at intake) can differ from the error that finally reached the
    handler (e.g. the 'inputs not completely staged' guard) - both are recorded. Diagnostics only; no business logic."""
    names = json.dumps(stage_nodes)
    return ("(() => { const out = []; const txt = (e) => typeof e === 'string' ? e : [e.httpCode ? 'HTTP ' + e.httpCode : '', e.message, "
            "typeof e.description === 'string' ? e.description : JSON.stringify(e.description ?? '')].filter(x => x).join(' | '); "
            "const add = (n, it) => { const e = it.json.error; if (e) out.push(n + ': ' + txt(e)); }; "
            "%s.forEach(n => { if ($(n).isExecuted) $(n).all(1).forEach(it => add(n, it)); }); "
            "$input.all().forEach(it => add($prevNode.name, it)); "
            "return out.length ? [...new Set(out)].join(' || ') : 'failure without error text at ' + $prevNode.name; })()" % names)


def failure(w, code, run_expr, pos, stage_nodes):
    f = w.sql("Record %s Failure" % code, "EXEC mis.usp_wf_record_failure @run_id = N'%s', @workflow_code = '%s', @failed_node = N'%s', @message = N'%s', @n8n_execution_id = N'{{ $execution.id }}'"
              % (sq(run_expr), code, sq("$prevNode.name"), sq(causes_expr(stage_nodes))), pos,
              "Central failure handler: a RUNNING step is closed as a technical FAIL (run -> FAILED_TECHNICAL); an earlier failure (read / intake / staging) is recorded as an event and the same submission can be retried. The recorded message carries the error output of EVERY stage that ran. Then the workflow STOPS with an error - never a success.",
              once=True, on_error=False)
    s = w.stop("Stop: %s failed" % code, "{{ $json.message }}", [pos[0] + 220, pos[1]])
    w.link(f, s)
    return f


def stage(w, n, query, pos, notes, fail, prev):
    w.sql(n, query, pos, notes, once=True)
    w.link(prev, n)
    w.link(n, fail, 1)
    return n


def result(w, n, fields, pos):
    types = {"proceed": "boolean", "reused": "boolean", "published": "boolean", "blocking_count": "number", "info_count": "number", "rows_in": "number", "rows_out": "number",
             "data_rows": "number", "pl_rows": "number", "recon_pass": "number", "recon_fail": "number", "build_id": "number"}
    return w.setn(n, [(k, "={{ $json.%s }}" % k, types.get(k, "string")) for k in fields] + [("n8n_execution_id", "={{ $execution.id }}", "string")], pos,
                  notes="The workflow's single result: the SQL result row of whichever path ran (same contract on every path).")


# ---- MIS-WF-0.1 v2 (18 nodes) -----------------------------------------------------------------------------------------------------------------
def build_wf01():
    w = WF(WF01)
    triggers(w)
    C = "Load WF-0.1 Config"
    P = "String(%s).trim()" % req("period")[4:-3]
    w.setn(C, [("period", req("period"), "string"), ("mode", req("mode"), "string"), ("data_classification", req("data_classification"), "string"),
               ("submission_label", req("submission_label"), "string"),
               ("file_service_base_url", FILE_SERVICE_URL, "string"), ("builder_base_url", BUILDER_URL, "string"),
               ("inputs", "={{ [['FBL3N', 'FBL3N'], ['KE5Z', 'KE5Z'], ['RAW_TB', 'RAWTB']].map(x => ({ logical_name: x[0], file_name: 'MIS_' + x[1] + '_' + %s + '.xlsx' })) }}" % P, "array")],
           [220, 100], notes="Run request + configuration (no secrets): the declared period, mode, classification, optional submission label, the MIS service endpoints and the three input file names of the production contract MIS_<KIND>_<YYYY-MM>.xlsx. SQL validates all of it.")
    sp = w.split("Split Input Files", "inputs", [440, 100])
    md = w.http("Get Input File Metadata", "GET", "{{ $('%s').first().json.file_service_base_url }}/files/input/{{ encodeURIComponent($json.file_name) }}/metadata" % C, [660, 100], FS,
                "One call per input file (3 items): name, size and sha-256 from the MIS File Service; 404 = missing. Statuses are judged by SQL in the next node.", on_error=False)
    inputs = ("JSON.stringify($('Get Input File Metadata').all().map((m, i) => ({ logical_name: $('Split Input Files').all()[i].json.logical_name, "
              "file_name: $('Split Input Files').all()[i].json.file_name, http_status: m.json.statusCode, sha256: (m.json.body || {}).sha256 ?? null, size: (m.json.body || {}).size ?? null })))")
    CF = "$('%s').first().json" % C
    op = w.sql("Open Submission", "EXEC mis.usp_wf01_open_submission @period_code = N'%s', @mode = N'%s', @data_classification = N'%s', @inputs_json = N'%s', @submission_label = N'%s', @n8n_execution_id = N'{{ $execution.id }}'"
               % (sq(CF + ".period"), sq(CF + ".mode"), sq(CF + ".data_classification"), sq(inputs), sq(CF + ".submission_label")), [880, 100],
               "SQL: validates the period / mode / classification, requires all three files present, opens the run - or REUSES it for the same files (duplicate submission) - records the submitted files and plans WF-0.1. Returns one row per SAP file to load (action RUN), or ONE result row (REQUEST_INVALID / INPUT_MISSING: no run opened; ALREADY_COMPLETED: the recorded result).",
               once=True, on_error=False)
    acc = w.iff("Submission Accepted?", [("$json.action", "equals_s", "RUN")], [1100, 100], notes="true = load and process (2 items: FBL3N, KE5Z); false = return the SQL result row unchanged")
    RUN = "$('Open Submission').first().json.run_id"
    fail = failure(w, "WF-0.1", RUN, [3080, 400], ["Read SAP Input", "Intake SAP Input", "Stage SAP Input", "Clean + Validate FBL3N", "Clean + Validate KE5Z", "Validate Rows + Run Context", "Aggregate + Build Clean Source", "Finish WF-0.1"])
    rd = w.http("Read SAP Input", "GET", "{{ %s.file_service_base_url }}/files/input/{{ encodeURIComponent($json.file_name) }}" % CF, [1320, 0], FS,
                "Downloads each SAP export (FBL3N, KE5Z) from the MIS File Service Input folder (read only).", file_response=True, never_error=False, full=False)
    it = w.http("Intake SAP Input", "POST", "{{ %s.builder_base_url }}%s/intake/{{ $('Open Submission').item.json.intake_kind }}?file_name={{ encodeURIComponent($('Open Submission').item.json.file_name) }}&batch_size=1000"
                % (CF, PHASE), [1540, 0], WB, "Workbook Builder intake per file: exactly one worksheet, the key header of its kind (wrong kind = HTTP 422), the declared-period file name; returns sha-256, row count and the staging batches.",
                never_error=False, full=False, binary_body=True)
    st = w.sql("Stage SAP Input", "EXEC mis.usp_stage_input_file_fast @run_id = N'%s', @logical_name = '%s', @intake_json = N'%s'"
               % (sq(RUN), sq("$('Open Submission').item.json.logical_name"), sq("JSON.stringify($json)")), [1760, 0],
               "SQL per file: the bytes read must be the submitted file (name + sha-256 recorded at open), register, stage every batch (idempotent; a different row is refused) and require staged rows = file rows. Raises on any violation. "
               "Uses R__30's usp_stage_input_file_fast (2026-11-26): same parameters, same THROW numbers/messages, same result columns as usp_stage_input_file -- a single-parse shred instead of a per-batch cursor, proven byte-identical on every real export this project has (tools/verify/r30_acceptance.py).")
    w.link("When Executed by Another Workflow", C)
    w.link(MANUAL, C)
    w.chain(C, sp, md, op, acc)
    w.link(acc, rd)
    w.chain(rd, it, st)
    for n in (rd, it, st):
        w.link(n, fail, 1)
    last = st
    stages = [("Clean + Validate FBL3N", "EXEC mis.usp_wf01_assert_inputs_staged @run_id = N'%s'; EXEC mis.usp_run_begin_step @run_id = N'%s', @workflow_code = 'WF-0.1', @n8n_execution_id = N'{{ $execution.id }}'; EXEC mis.usp_wf01_load_fbl3n @run_id = N'%s'" % (sq(RUN), sq(RUN), sq(RUN)),
               "Guard (both SAP files registered and completely staged, else RAISES before anything starts), starts WF-0.1 for the run (lineage: this n8n execution id), then the original 'Clean + Validate FBL3N': header location, row cleanup, GL / profit centre / amount / date parsing, findings."),
              ("Clean + Validate KE5Z", "EXEC mis.usp_wf01_load_ke5z @run_id = N'%s'" % sq(RUN), "Original 'Clean + Validate KE5Z': header location, row cleanup, company code, posting period, findings."),
              ("Validate Rows + Run Context", "EXEC mis.usp_wf01_validate @run_id = N'%s'" % sq(RUN), "Run-context checks: reporting window, approved profit centres, KE5Z GL routes, per-row validation."),
              ("Aggregate + Build Clean Source", "EXEC mis.usp_wf01_aggregate @run_id = N'%s', @emit = 0; EXEC mis.usp_wf01_select_source @run_id = N'%s'" % (sq(RUN), sq(RUN)),
               "Original 'Aggregate + Build Clean Source': per (GL, profit centre, source) totals and the D-095 source selection (KE5Z-owned GLs from KE5Z, others from FBL3N; source-location exceptions flagged)."),
              ("Finish WF-0.1", "EXEC mis.usp_wf01_finish_result @run_id = N'%s'" % sq(RUN), "Closes WF-0.1: PASS / FAIL + proceed + counts (a business FAIL is returned, never thrown) as the common result row.")]
    for i, (n, q, note) in enumerate(stages):
        last = stage(w, n, q, [1980 + 220 * i - (220 * 3 if i >= 3 else 0), 0 if i < 3 else 250], note, fail, last)
    res = result(w, "WF-0.1 Result", ["workflow", "action", "run_id", "reused", "period", "data_classification", "mode", "status", "proceed", "blocking_count", "info_count",
                                      "rows_in", "rows_out", "message", "rawtb_file", "rawtb_sha256"], [2860, 150])
    w.link(last, res)
    w.link(acc, res, 1)
    return w.done("Compact rebuild (DL-034) of the original WF-0.1 - SAP Input Processing: SQL opens/reuses the run for the declared period and its three files; FBL3N and "
                  "KE5Z are read from the MIS File Service, taken in by the Workbook Builder and staged by SQL; the WF-0.1 stages run in SQL Server, one visible node each.")


# ---- MIS-WF-0.2 v2 (19 nodes) -----------------------------------------------------------------------------------------------------------------
def build_wf02():
    w = WF(WF02)
    triggers(w)
    C = "Load WF-0.2 Config"
    w.setn(C, [("period", req("period"), "string"), ("mode", req("mode"), "string"), ("data_classification", req("data_classification"), "string"),
               ("submission_label", req("submission_label"), "string"),
               ("file_service_base_url", FILE_SERVICE_URL, "string"), ("builder_base_url", BUILDER_URL, "string")], [220, 100],
           notes="Run request + configuration (no secrets). WF-0.1 v2 validates the request and the input contract.")
    r1 = w.node("Run WF-0.1", "n8n-nodes-base.executeWorkflow", 1.1, {"workflowId": {"__rl": True, "value": WF01_ID_PLACEHOLDER, "mode": "id"}, "options": {}}, [440, 100],
                notes="Runs MIS-WF-0.1 v2 for the same request (as the original WF-0.2 ran WF-0.1); returns its result row (run_id, status, proceed, rawtb_file, ...).")
    op = w.sql("Open WF-0.2", "EXEC mis.usp_wf02_open @run_id = N'%s', @wf01_message = N'%s'" % (sq("$json.run_id"), sq("$json.message")), [660, 100],
               "SQL: WF-0.1 must have released the run (else BLOCKED); plans WF-0.2; route RUN (process), PUBLISH (completed earlier, workbook not yet published) or DONE (blocked, or already published = the recorded result).",
               once=True, on_error=False)
    rt = switch(w, "Route WF-0.2", "route", ["RUN", "PUBLISH", "DONE"], [880, 100], "Genuine business routing decided by SQL; an unexpected route is a defect and goes to the failure handler.")
    RUN = "$('Run WF-0.1').first().json.run_id"
    CF = "$('%s').first().json" % C
    fail = failure(w, "WF-0.2", RUN, [3740, 400], ["Read RAW TB", "Intake RAW TB", "Stage RAW TB", "Clean + Validate RAW TB", "Validate Aggregated Source + Build Lookup", "Enrich RAW TB + Reconcile", "Release Gate + Build Output Payload", "Build + Validate Workbook", "Upload Workbook", "Record Publication"])
    rd = w.http("Read RAW TB", "GET", "{{ %s.file_service_base_url }}/files/input/{{ encodeURIComponent($('Open WF-0.2').first().json.rawtb_file) }}" % CF, [1100, 0], FS,
                "Downloads the RAW TB the run was opened with (read only).", file_response=True, never_error=False, full=False)
    it = w.http("Intake RAW TB", "POST", "{{ %s.builder_base_url }}%s/intake/raw-tb?file_name={{ encodeURIComponent($('Open WF-0.2').first().json.rawtb_file) }}&batch_size=1000" % (CF, PHASE),
                [1320, 0], WB, "Workbook Builder intake of the RAW TB.", never_error=False, full=False, binary_body=True)
    st = w.sql("Stage RAW TB", "EXEC mis.usp_stage_input_file_fast @run_id = N'%s', @logical_name = 'RAW_TB', @intake_json = N'%s'" % (sq(RUN), sq("JSON.stringify($json)")), [1540, 0],
               "SQL: the RAW TB read must be the submitted one (sha-256), register, stage, count check. Raises on any violation. "
               "Uses R__30's usp_stage_input_file_fast (2026-11-26) -- see the WF-0.1 Stage SAP Input node for the full note.", once=True)
    w.link("When Executed by Another Workflow", C)
    w.link(MANUAL, C)
    w.chain(C, r1, op, rt)
    w.link(rt, rd, 0)
    w.chain(rd, it, st)
    for n in (rd, it, st):
        w.link(n, fail, 1)
    last = st
    stages = [("Clean + Validate RAW TB", "EXEC mis.usp_run_begin_step @run_id = N'%s', @workflow_code = 'WF-0.2', @n8n_execution_id = N'{{ $execution.id }}'; EXEC mis.usp_wf02_load_raw_tb @run_id = N'%s'" % (sq(RUN), sq(RUN)),
               "Starts WF-0.2 (lineage), then the original 'Clean + Validate RAW TB': header row, GL / Nature / company code, G/H/I/J, Nature correction findings (e.g. GL 3111300 BS -> PL)."),
              ("Validate Aggregated Source + Build Lookup", "EXEC mis.usp_wf02_validate_join @run_id = N'%s'" % sq(RUN),
               "Original node: the WF-0.1 hand-off is complete and joinable by (GL, profit centre); source-location exceptions pending (e.g. GL 7401000)."),
              ("Enrich RAW TB + Reconcile", "EXEC mis.usp_wf02_enrich @run_id = N'%s'" % sq(RUN),
               "Original node: plant columns N:AB, K = G+H-I, M = J-K, AC = sum(plants) - K for PL rows within the approved INR 100 tolerance.")]
    for i, (n, q, note) in enumerate(stages):
        last = stage(w, n, q, [1760 + 220 * i, 0], note, fail, last)
    rp = w.sql("Release Gate + Build Output Payload", "EXEC mis.usp_wf02_release_and_payload @run_id = N'%s'" % sq(RUN), [2420, 250],
               "Original node 'Release Gate + Build Output Payload': PASS / FAIL + proceed (only if WF-0.2 is still running), then the builder payload, the deterministic output name and the counts the workbook must reproduce (expected_json).",
               once=True)
    w.link(last, rp)
    w.link(rt, rp, 1)
    w.link(rp, fail, 1)
    PAY = "$('Release Gate + Build Output Payload').first().json"
    bw = w.http("Build + Validate Workbook", "POST", "{{ %s.builder_base_url }}%s/build" % (CF, PHASE), [2640, 250], WB,
                "Workbook Builder: builds WF0 Aggregated Source / WF0 Working (live formulas B, K, M, N:AB, AC with cached values) / WF0 Validation / WF0 Run, validates every formula and value, and validates against the SQL counts (X-Expected) in the same call. Any failure = HTTP error = failure handler; nothing is uploaded.",
                file_response=True, never_error=False, full=True, raw_json_body="{{ %s.payload }}" % PAY, headers=[("X-Expected", "{{ %s.expected_json }}" % PAY)], timeout=900000)
    up = w.http("Upload Workbook", "PUT", "{{ %s.file_service_base_url }}/files/output/{{ encodeURIComponent(%s.output_file_name) }}" % (CF, PAY), [2860, 250], FS,
                "Uploads the validated bytes to the MIS File Service Output folder. The service never overwrites (409) and answers 201 with the sha-256 and size of the STORED file (the read-back).",
                never_error=True, full=True, binary_body=True)
    BH = "$('Build + Validate Workbook').first().json.headers"
    rec = w.sql("Record Publication", "EXEC mis.usp_wf02_record_publication @run_id = N'%s', @output_file_name = N'%s', @builder_file_name = N'%s', @builder_sha256 = '%s', @builder_bytes = {{ Number(%s['x-workbook-bytes']) || 'NULL' }}, @builder_validation_passed = {{ %s['x-validation'] === 'passed:self+sql-expectation' ? 1 : 0 }}, @upload_http_status = {{ Number($json.statusCode) || 'NULL' }}, @upload_sha256 = '%s', @upload_bytes = {{ Number(($json.body || {}).size) || 'NULL' }}, @detail = N'%s', @open_action = '%s', @n8n_execution_id = N'{{ $execution.id }}'"
                % (sq(RUN), sq(PAY + ".output_file_name"), sq(BH + "['x-output-file-name']"), sq(BH + "['x-workbook-sha256']"), BH, BH, sq("($json.body || {}).sha256"),
                   sq("'upload HTTP ' + $json.statusCode + '; builder ' + %s['x-validation']" % BH), sq("$('Open WF-0.2').first().json.action")), [3080, 250],
                "SQL: PUBLISHED only when the builder validated against the SQL expectation, the name is SQL's deterministic name and the File Service's stored sha-256 / size equal the built file; otherwise records FAILED and RAISES (-> failure handler). Never a quiet non-publication.",
                once=True)
    res = result(w, "WF-0.2 Result", ["workflow", "action", "run_id", "status", "proceed", "data_rows", "pl_rows", "recon_pass", "recon_fail", "published", "build_id",
                                      "output_file_name", "output_sha256", "message"], [3300, 150])
    w.chain(rp, bw, up, rec, res)
    for n in (bw, up, rec):
        w.link(n, fail, 1)
    w.link(rt, res, 2)
    w.link(rt, fail, 3)
    return w.done("Compact rebuild (DL-034) of the original WF-0.2 - RAW TB Build, Reconciliation & Release: runs MIS-WF-0.1 v2; SQL routes the run; the RAW TB is read, taken "
                  "in and staged; the WF-0.2 stages run in SQL Server; the Workbook Builder builds and validates the workbook against the SQL counts; the File Service "
                  "stores it without overwriting; SQL records the verified publication or raises.")


def build_all():
    out = {}
    for wf in (build_wf01(), build_wf02()):
        out[wf["name"] + ".json"] = json.dumps(wf, indent=2, sort_keys=False, ensure_ascii=True) + "\n"
    return out


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    for fn, text in build_all().items():
        with open(os.path.join(OUT, fn), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        print("wrote", fn, len(text))
