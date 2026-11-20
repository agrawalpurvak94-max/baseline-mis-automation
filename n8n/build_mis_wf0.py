"""Deterministic generator for the VISIBLE MIS business workflows (rebuild of the original WF-0.1 / WF-0.2, docs/n8n in the parent repo):
  MIS-WF-0.1 - SAP Input Processing
  MIS-WF-0.2 - RAW TB Build, Reconciliation & Release
Every business stage of the original JavaScript workflow is one visible n8n node calling ONE SQL Server procedure in MedreichMIS_Dev (the procedures were
proven against the offline oracle and the original JavaScript on the real 2026-08 data); files come from / go to the MIS File Service; the SAP files are
read and the output workbook is built + validated by the MIS phase of the shared Workbook Builder. n8n computes nothing financial. There is exactly ONE
Code node ("Attach Validated Workbook") and it only re-attaches the built file's bytes for the upload (n8n drops an item's binary on an HTTP call).
Credentials are referenced by NAME only (ids are bound at import); no secret appears here. Re-running produces byte-identical files.
Usage: python n8n/build_mis_wf0.py    /    import build_mis_wf0; build_mis_wf0.build_all() -> {filename: json_text}"""
import json
import os
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "workflows")
NS = uuid.UUID("0f3c1d9a-2b7e-4c55-8e0a-4d6f2a9b7c31")
SQL = {"microsoftSql": {"id": "REPLACE_AT_IMPORT", "name": "Medreich MIS — Dev"}}
FS = {"httpHeaderAuth": {"id": "REPLACE_AT_IMPORT", "name": "Medreich MIS File Service API Key"}}
WB = {"httpHeaderAuth": {"id": "REPLACE_AT_IMPORT", "name": "Medreich MIS Workbook Builder API Key"}}
FILE_SERVICE_URL = "={{ $env.MIS_FILE_SERVICE_URL || 'https://medreich-mis-file-service:8443' }}"
BUILDER_URL = "={{ $env.MIS_BUILDER_URL || 'https://medreich-mis-workbook-builder:8443' }}"
PHASE = "/v1/phases/mis_wf0_raw_tb"
WF01 = "MIS-WF-0.1 - SAP Input Processing"
WF02 = "MIS-WF-0.2 - RAW TB Build, Reconciliation & Release"
WF01_ID_PLACEHOLDER = "REPLACE_WITH_MIS-WF-0.1_ID"
PERIOD_RE = r"^\d{4}-(0[1-9]|1[0-2])$"
MODE_RE = r"^(TEST|PARALLEL_VALIDATION|PRODUCTION)$"
CLASS_RE = r"^(SYNTHETIC|REAL_DEV)$"
BATCH_SIZE = 1000


def sq(expr):
    """an n8n expression rendered as the BODY of a T-SQL N'...' literal (single quotes doubled)"""
    return "{{ String(%s ?? '').replace(/'/g, \"''\") }}" % expr


def err_text():
    """the message of whatever reached a failure handler: an n8n error output item, or an IF that rejected a check"""
    return ("($json.error ? (typeof $json.error === 'string' ? $json.error : ([$json.error.httpCode ? 'HTTP ' + $json.error.httpCode : '', $json.error.message, "
            "typeof $json.error.description === 'string' ? $json.error.description : JSON.stringify($json.error.description ?? '')].filter(x => x).join(' | '))) "
            ": ($json.message || ('check failed: ' + JSON.stringify($json).slice(0, 400))))")


class WF:
    def __init__(self, name):
        self.name, self.nodes, self.conns = name, [], {}

    def node(self, n, typ, ver, params, pos, **extra):
        d = {"id": str(uuid.uuid5(NS, self.name + "|" + n)), "name": n, "type": typ, "typeVersion": ver, "position": pos, "parameters": params}
        d.update(extra)
        self.nodes.append(d)
        return n

    def link(self, a, b, out=0):
        m = self.conns.setdefault(a, {"main": []})["main"]
        while len(m) <= out:
            m.append([])
        m[out].append({"node": b, "type": "main", "index": 0})

    def chain(self, *names):
        for a, b in zip(names, names[1:]):
            self.link(a, b)

    # ---- node kinds ---------------------------------------------------------------------------------------------------------------------
    def sql(self, n, query, pos, notes, once=False, on_error=True):
        extra = {"credentials": SQL, "notes": notes}
        if once:
            extra["executeOnce"] = True
        if on_error:
            extra["onError"] = "continueErrorOutput"
        return self.node(n, "n8n-nodes-base.microsoftSql", 1.1, {"operation": "executeQuery", "query": "=" + query, "options": {}}, pos, **extra)

    def http(self, n, method, url, pos, cred, notes, file_response=False, never_error=True, full=True, binary_body=False, raw_json_body=None, headers=None,
             timeout=300000, on_error=True):
        resp = {"neverError": never_error, "fullResponse": full}
        if file_response:
            resp["responseFormat"] = "file"
        p = {"method": method, "url": "=" + url, "authentication": "predefinedCredentialType", "nodeCredentialType": "httpHeaderAuth",
             "sendBody": bool(binary_body or raw_json_body), "options": {"allowUnauthorizedCerts": True, "timeout": timeout, "response": {"response": resp}}}
        if binary_body:
            p.update({"contentType": "binaryData", "inputDataFieldName": "data"})
        if raw_json_body:
            p.update({"contentType": "raw", "rawContentType": "application/json", "body": "=" + raw_json_body})
        if headers:
            p.update({"sendHeaders": True, "headerParameters": {"parameters": [{"name": k, "value": "=" + v} for k, v in headers]}})
        extra = {"credentials": cred, "notes": notes}
        if on_error:
            extra["onError"] = "continueErrorOutput"
        return self.node(n, "n8n-nodes-base.httpRequest", 4.2, p, pos, **extra)

    def iff(self, n, conds, pos, notes, once=False):
        c = []
        for i, (left, op, right) in enumerate(conds):
            left = left if "{{" in left else "{{ %s }}" % left
            o ={"equals_s": {"type": "string", "operation": "equals"}, "regex": {"type": "string", "operation": "regex"},
                 "equals_n": {"type": "number", "operation": "equals"}, "gt_n": {"type": "number", "operation": "gt"},
                 "true": {"type": "boolean", "operation": "true", "singleValue": True}}[op]
            c.append({"id": str(uuid.uuid5(NS, self.name + "|" + n + "|c%d" % i)), "leftValue": "=" + left, "rightValue": right, "operator": o})
        extra = {"notes": notes}
        if once:
            extra["executeOnce"] = True
        return self.node(n, "n8n-nodes-base.if", 2, {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose"},
                                                                     "conditions": c, "combinator": "and"}, "options": {}}, pos, **extra)

    def setn(self, n, fields, pos, notes=None, once=False):
        a = [{"id": str(uuid.uuid5(NS, self.name + "|" + n + "|" + k)), "name": k, "value": v, "type": t} for k, v, t in fields]
        extra = {"notes": notes} if notes else {}
        if once:
            extra["executeOnce"] = True
        return self.node(n, "n8n-nodes-base.set", 3.4, {"assignments": {"assignments": a}, "options": {}}, pos, **extra)

    def stop(self, n, msg, pos):
        return self.node(n, "n8n-nodes-base.stopAndError", 1, {"errorMessage": "=" + msg}, pos)

    def split(self, n, field, pos):
        return self.node(n, "n8n-nodes-base.splitOut", 1, {"fieldToSplitOut": field, "options": {}}, pos)

    def done(self, description):
        return {"name": self.name, "nodes": self.nodes, "connections": self.conns,
                "settings": {"executionOrder": "v1", "saveManualExecutions": True, "callerPolicy": "workflowsFromSameOwner"},
                "active": False, "pinData": {},
                "meta": {"description": description, "generator": "n8n/build_mis_wf0.py",
                         "business_logic": "none in n8n - every stage calls one SQL Server procedure (MedreichMIS_Dev); files via the MIS File Service; workbook via the MIS Workbook Builder phase mis_wf0_raw_tb"},
                "tags": []}


def cfg(wf_cfg_node, key):
    return "$('%s').first().json.%s" % (wf_cfg_node, key)


# ---- shared fragments ---------------------------------------------------------------------------------------------------------------------
def run_request_nodes(w, cfg_node, title, x0):
    """triggers -> request -> config -> validation (period / mode / classification are mandatory, never defaulted)"""
    w.node("When Executed by Another Workflow", "n8n-nodes-base.executeWorkflowTrigger", 1, {}, [x0, 0],
           notes="Called by MIS-WF-0.2 (or a future orchestrator) with {period: 'YYYY-MM', mode, data_classification}.")
    w.node("Manual Trigger (non-production)", "n8n-nodes-base.manualTrigger", 1, {}, [x0, 200])
    w.setn("Manual Run Request", [("period", "2026-08", "string"), ("mode", "TEST", "string"), ("data_classification", "REAL_DEV", "string")], [x0 + 220, 200],
           notes="Non-production manual run: the declared reporting period YYYY-MM and how the data is classified. The files are found by name: MIS_FBL3N_<period>.xlsx, MIS_KE5Z_<period>.xlsx, MIS_RAWTB_<period>.xlsx in the MIS File Service Input folder.")
    w.setn(cfg_node, [("period", "={{ String($json.period ?? '').trim() }}", "string"), ("mode", "={{ String($json.mode ?? '').trim() }}", "string"),
                      ("data_classification", "={{ String($json.data_classification ?? '').trim() }}", "string"),
                      ("file_service_base_url", FILE_SERVICE_URL, "string"), ("builder_base_url", BUILDER_URL, "string"),
                      ("fbl3n_file", "=MIS_FBL3N_{{ String($json.period ?? '').trim() }}.xlsx", "string"),
                      ("ke5z_file", "=MIS_KE5Z_{{ String($json.period ?? '').trim() }}.xlsx", "string"),
                      ("rawtb_file", "=MIS_RAWTB_{{ String($json.period ?? '').trim() }}.xlsx", "string"), ("batch_size", BATCH_SIZE, "number")],
           [x0 + 440, 100], notes="Run configuration (no secrets): MIS service endpoints on the mis-net network and the per-period input file names (production input contract).")
    w.iff("Validate %s Input" % title, [(cfg(cfg_node, "period"), "regex", PERIOD_RE), (cfg(cfg_node, "mode"), "regex", MODE_RE),
                                         (cfg(cfg_node, "data_classification"), "regex", CLASS_RE)], [x0 + 660, 100],
          notes="The declared reporting period must be YYYY-MM (month 01-12); mode and data_classification are mandatory. SQL re-validates all of it.")
    w.stop("Stop: invalid run request", "{{ 'Invalid %s run request: period must be YYYY-MM, mode TEST|PARALLEL_VALIDATION|PRODUCTION, data_classification SYNTHETIC|REAL_DEV. Received: ' + JSON.stringify($('%s').first().json) }}"
           % (title, cfg_node), [x0 + 880, 260])
    w.link("When Executed by Another Workflow", cfg_node)
    w.chain("Manual Trigger (non-production)", "Manual Run Request", cfg_node, "Validate %s Input" % title)
    w.link("Validate %s Input" % title, "Stop: invalid run request", 1)


def intake_nodes(w, cfg_node, run_expr, kind, label, source_code, file_key, meta_node, x0, y, fail_node, prev):
    """Read <file> -> builder intake -> identity check -> register -> batches -> stage (one SQL call per batch) -> staged-count check. Returns the last node."""
    rd = w.http("Read %s" % label, "GET", "{{ %s }}/files/input/{{ %s }}" % (cfg(cfg_node, "file_service_base_url"), cfg(cfg_node, file_key)), [x0, y], FS,
                "Downloads the %s input file from the MIS File Service Input folder (read only)." % label, file_response=True, never_error=False, full=False)
    it = w.http("Intake %s" % label, "POST", "{{ %s }}%s/intake/%s?file_name={{ %s }}&batch_size={{ %s }}" % (cfg(cfg_node, "builder_base_url"), PHASE, kind, cfg(cfg_node, file_key), cfg(cfg_node, "batch_size")),
                [x0 + 220, y], WB, "Workbook Builder intake (phase mis_wf0_raw_tb): exactly one worksheet, the key header of a %s file, the file name for the declared period; returns sha256, row count and the staging batches." % label,
                never_error=False, full=False, binary_body=True)
    vi = w.iff("Verify %s Identity" % label, [("$json.sha256", "equals_s", "={{ $('%s').first().json.body.sha256 }}" % meta_node),
                                               ("$json.rows_in_file", "gt_n", 0), ("$json.batch_count", "gt_n", 0)], [x0 + 440, y],
               notes="The file the builder read is byte-identical (sha-256) to the file the run was opened with, and it is not empty.")
    rg = w.sql("Register %s" % label, "EXEC mis.usp_run_register_file @run_id = N'%s', @logical_name = '%s', @file_name = N'%s', @sha256 = '%s', @bytes = %s, @rows_in_file = %s, @storage_zone = 'MIS_FILE_SERVICE_INPUT'"
               % (sq(run_expr), source_code, sq(cfg(cfg_node, file_key)), sq("$json.sha256"), "{{ Number($json.bytes) }}", "{{ Number($json.rows_in_file) }}"), [x0 + 660, y],
               "Registers the input file on the run (idempotent for the same name + sha-256; a different file for the same run is refused).")
    bt = w.setn("%s Batches" % label, [("batches", "={{ $('Intake %s').first().json.batches }}" % label, "array")], [x0 + 880, y])
    sp = w.split("Split %s Batches" % label, "batches", [x0 + 1100, y])
    st = w.sql("Stage %s Rows" % label, "EXEC mis.usp_stage_rows_batch @run_id = N'%s', @source_code = '%s', @batch_no = {{ Number($json.batch_no) }}, @rows_json = N'%s'"
               % (sq(run_expr), source_code, sq("$json.rows_json")), [x0 + 1320, y],
               "One call per batch. Idempotent: identical rows already staged are skipped; a different row for the same run/row is refused (inputs immutable).")
    vs = w.iff("Verify %s Staged" % label, [("{{ Math.max(...$('Stage %s Rows').all().map(i => Number(i.json.staged_total))) }}" % label, "equals_n", "={{ Number($('Intake %s').first().json.rows_in_file) }}" % label),
                                             ("{{ $('Stage %s Rows').all().length }}" % label, "equals_n", "={{ Number($('Intake %s').first().json.batch_count) }}" % label)],
               [x0 + 1540, y], notes="Every batch was staged and the run holds exactly the file's rows.", once=True)
    w.link(prev, rd)
    w.chain(rd, it, vi, rg, bt, sp, st, vs)
    for n in (rd, it, rg, st):
        w.link(n, fail_node, 1)
    for n in (vi, vs):
        w.link(n, fail_node, 1)
    return vs


def stage_nodes(w, run_expr, stages, x0, y, fail_node, prev):
    """one visible node per SQL stage procedure; any technical error -> the failure handler"""
    last = prev
    for i, (n, proc, note) in enumerate(stages):
        w.sql(n, "EXEC %s @run_id = N'%s'" % (proc, sq(run_expr)), [x0 + 220 * i, y], note, once=True)
        w.link(last, n)
        w.link(n, fail_node, 1)
        last = n
    return last


def failure_nodes(w, wf_code, run_expr, pos):
    f = w.sql("Record %s Failure" % wf_code, "EXEC mis.usp_wf_record_failure @run_id = N'%s', @workflow_code = '%s', @failed_node = N'%s', @message = N'%s', @n8n_execution_id = N'{{ $execution.id }}'"
              % (sq(run_expr), wf_code, sq("$prevNode.name"), sq(err_text())), pos,
              "Failure handler: closes a RUNNING step as a technical FAIL (run -> FAILED_TECHNICAL) or records an input failure event; then the workflow STOPS with an error. Never a success.",
              once=True, on_error=False)
    s = w.stop("Stop: %s failed" % wf_code, "{{ $json.message }}", [pos[0] + 220, pos[1]])
    w.link(f, s)
    return f


RESULT_FIELDS = ["status", "proceed", "blocking_count", "info_count", "rows_in", "rows_out", "message"]


def result_node(w, n, wf_code, src, extra, pos, action):
    f = [("workflow", wf_code, "string"), ("action", action, "string")]
    types = {"proceed": "boolean", "blocking_count": "number", "info_count": "number", "rows_in": "number", "rows_out": "number"}
    for k in RESULT_FIELDS:
        f.append((k, "={{ %s.%s }}" % (src, k), types.get(k, "string")))
    f += extra + [("n8n_execution_id", "={{ $execution.id }}", "string")]
    return w.setn(n, f, pos)


# ---- MIS-WF-0.1 -----------------------------------------------------------------------------------------------------------------------------
def build_wf01():
    w = WF(WF01)
    C = "Load WF-0.1 Config"
    run_request_nodes(w, C, "WF-0.1", 0)
    RUN = "$('Open Run for Period').first().json.run_id"
    y = 100
    m1 = w.http("Get FBL3N Metadata", "GET", "{{ %s }}/files/input/{{ %s }}/metadata" % (cfg(C, "file_service_base_url"), cfg(C, "fbl3n_file")), [880, y], FS,
                "Name, size and sha-256 of MIS_FBL3N_<period>.xlsx (404 = missing).", on_error=False)
    m2 = w.http("Get KE5Z Metadata", "GET", "{{ %s }}/files/input/{{ %s }}/metadata" % (cfg(C, "file_service_base_url"), cfg(C, "ke5z_file")), [1100, y], FS,
                "Name, size and sha-256 of MIS_KE5Z_<period>.xlsx (404 = missing).", on_error=False)
    m3 = w.http("Get RAW TB Metadata", "GET", "{{ %s }}/files/input/{{ %s }}/metadata" % (cfg(C, "file_service_base_url"), cfg(C, "rawtb_file")), [1320, y], FS,
                "Name, size and sha-256 of MIS_RAWTB_<period>.xlsx (404 = missing). The run is one submission of all three files.", on_error=False)
    pr = w.iff("All Input Files Present?", [("{{ $('%s').first().json.statusCode }}" % m, "equals_n", 200) for m in (m1, m2, m3)], [1540, y],
               notes="All three files of the declared period must exist. A missing file opens NO run and stages nothing.")
    miss = w.setn("Result: WF-0.1 FAIL (input missing)", [("workflow", "WF-0.1", "string"), ("action", "INPUT_MISSING", "string"), ("status", "FAIL", "string"),
                                                         ("proceed", False, "boolean"), ("period", "={{ %s }}" % cfg(C, "period"), "string"),
                                                         ("message", "={{ 'Input file(s) missing from the MIS File Service Input folder for period ' + %s + ': ' + [[%s, %s], [%s, %s], [%s, %s]].filter(x => x[1] !== 200).map(x => x[0] + ' (HTTP ' + x[1] + ')').join(', ') + '. No run was opened and nothing was staged.' }}"
                                                          % (cfg(C, "period"), cfg(C, "fbl3n_file"), "$('%s').first().json.statusCode" % m1, cfg(C, "ke5z_file"), "$('%s').first().json.statusCode" % m2,
                                                             cfg(C, "rawtb_file"), "$('%s').first().json.statusCode" % m3), "string"),
                                                         ("n8n_execution_id", "={{ $execution.id }}", "string")], [1760, 300])
    op = w.sql("Open Run for Period", "EXEC mis.usp_run_open_for_period @period_code = '%s', @mode = '%s', @data_classification = '%s', @fbl3n_file = N'%s', @fbl3n_sha256 = '%s', @ke5z_file = N'%s', @ke5z_sha256 = '%s', @rawtb_file = N'%s', @rawtb_sha256 = '%s', @trigger_type = 'N8N_MIS_WF0', @n8n_execution_id = N'{{ $execution.id }}'"
               % (sq(cfg(C, "period")), sq(cfg(C, "mode")), sq(cfg(C, "data_classification")), sq(cfg(C, "fbl3n_file")), sq("$('%s').first().json.body.sha256" % m1),
                  sq(cfg(C, "ke5z_file")), sq("$('%s').first().json.body.sha256" % m2), sq(cfg(C, "rawtb_file")), sq("$('%s').first().json.body.sha256" % m3)),
               [1760, y], "Opens (or, for the SAME files of the same period/mode/classification, REUSES) the run. SQL validates the period, the file names against the declared period and the hashes.",
               on_error=False)
    pl = w.sql("Plan WF-0.1", "EXEC mis.usp_wf_step_plan @run_id = N'%s', @workflow_code = 'WF-0.1'" % sq(RUN), [1980, y],
               "RUN, or ALREADY_COMPLETED for a duplicate submission (the recorded result is returned; nothing is reprocessed).", on_error=False)
    need = w.iff("WF-0.1 Needs Processing?", [("$json.action", "equals_s", "RUN")], [2200, y], notes="false = duplicate submission of a completed run")
    fail = failure_nodes(w, "WF-0.1", RUN, [5500, 500])
    w.link("Validate WF-0.1 Input", m1)
    w.chain(m1, m2, m3, pr)
    w.link(pr, op)
    w.link(pr, miss, 1)
    w.chain(op, pl, need)
    last = intake_nodes(w, C, RUN, "fbl3n", "FBL3N", "FBL3N", "fbl3n_file", m1, 2420, 0, fail, need)
    last = intake_nodes(w, C, RUN, "ke5z", "KE5Z", "KE5Z", "ke5z_file", m2, 2420, 250, fail, last)
    # the If's TRUE output is the one wired by intake_nodes (output 0); make sure the FALSE output goes to the recorded-result node
    begin = w.sql("Begin WF-0.1", "EXEC mis.usp_run_begin_step @run_id = N'%s', @workflow_code = 'WF-0.1', @n8n_execution_id = N'{{ $execution.id }}'; SELECT N'%s' AS run_id, 'RUNNING' AS status"
                  % (sq(RUN), sq(RUN)), [2420, 500], "Marks WF-0.1 RUNNING for this run (lineage: this n8n execution id).", once=True)
    w.link(last, begin)
    w.link(begin, fail, 1)
    stages = [("Clean + Validate FBL3N", "mis.usp_wf01_load_fbl3n", "Original node 'Clean + Validate FBL3N': header location, row cleanup, GL/profit-centre/amount/date parsing, findings."),
              ("Clean + Validate KE5Z", "mis.usp_wf01_load_ke5z", "Original node 'Clean + Validate KE5Z': header location, row cleanup, company code, posting period, findings."),
              ("Validate Rows + Run Context", "mis.usp_wf01_validate", "Run-context checks: reporting window (FY start .. period end; KE5Z periods 1..n), approved profit centres, duplicates."),
              ("Aggregate + Build Clean Source", "mis.usp_wf01_aggregate", "Original node 'Aggregate + Build Clean Source': per (GL, profit centre, source) totals."),
              ("Select Source (D-095)", "mis.usp_wf01_select_source", "D-095 source selection: KE5Z-owned GLs from KE5Z, all others from FBL3N; source-location exceptions flagged."),
              ("WF-0.1 Result (SQL)", "mis.usp_wf01_finish", "Closes WF-0.1: status PASS/FAIL, proceed, counts, message (business FAILs are returned, never thrown).")]
    fin = stage_nodes(w, RUN, stages, 2640, 500, fail, begin)
    gate = w.iff("Gate: WF-0.1 released?", [("$json.proceed", "true", "")], [3980, 500], notes="proceed = WF-0.1 PASS with no blocking finding")
    extra = [("run_id", "={{ %s }}" % RUN, "string"), ("period", "={{ %s }}" % cfg(C, "period"), "string"),
             ("data_classification", "={{ $('Open Run for Period').first().json.data_classification }}", "string"),
             ("reused_run", "={{ $('Open Run for Period').first().json.reused }}", "boolean"),
             ("rawtb_file", "={{ %s }}" % cfg(C, "rawtb_file"), "string"), ("rawtb_sha256", "={{ $('Get RAW TB Metadata').first().json.body.sha256 }}", "string")]
    ok = result_node(w, "Result: WF-0.1 PASS", "WF-0.1", "$json", extra, [4200, 400], "PROCESSED")
    nok = result_node(w, "Result: WF-0.1 FAIL", "WF-0.1", "$json", extra, [4200, 600], "PROCESSED")
    rec = result_node(w, "Result: WF-0.1 (recorded, duplicate submission)", "WF-0.1", "$('Plan WF-0.1').first().json", extra, [2420, -200], "ALREADY_COMPLETED")
    w.link(fin, gate)
    w.link(gate, ok)
    w.link(gate, nok, 1)
    w.link(need, rec, 1)
    return w.done("Rebuild of the original WF-0.1 - SAP Input Processing: reads MIS_FBL3N_<period>.xlsx and MIS_KE5Z_<period>.xlsx from the MIS File Service, intakes them "
                  "through the Workbook Builder, stages them in SQL Server and runs the WF-0.1 stages (one SQL procedure per visible node). Returns status/proceed for the run.")


# ---- MIS-WF-0.2 -----------------------------------------------------------------------------------------------------------------------------
def build_wf02():
    w = WF(WF02)
    C = "Load WF-0.2 Config"
    run_request_nodes(w, C, "WF-0.2", 0)
    RUN = "$('Run WF-0.1').first().json.run_id"
    r1 = w.node("Run WF-0.1", "n8n-nodes-base.executeWorkflow", 1.1, {"workflowId": {"__rl": True, "value": WF01_ID_PLACEHOLDER, "mode": "id"}, "options": {}}, [880, 100],
                notes="Runs MIS-WF-0.1 for the same period / mode / classification (as the original WF-0.2 ran WF-0.1). Returns its result item (run_id, status, proceed, ...).")
    g1 = w.iff("WF-0.1 Released?", [("$json.proceed", "true", ""), ("$json.run_id", "regex", r"^MED-MIS-\d{8}-\d{6}-[0-9a-f]{6}$")], [1100, 100],
               notes="WF-0.2 never runs on an unreleased WF-0.1 hand-off.")
    blk = w.setn("Result: WF-0.2 BLOCKED (WF-0.1 not released)", [("workflow", "WF-0.2", "string"), ("action", "BLOCKED", "string"), ("status", "FAIL", "string"),
                                                                   ("proceed", False, "boolean"), ("run_id", "={{ $json.run_id }}", "string"),
                                                                   ("message", "={{ 'WF-0.2 not run: WF-0.1 did not release the run. WF-0.1: ' + ($json.message || JSON.stringify($json)) }}", "string"),
                                                                   ("wf01_result", "={{ $json }}", "object"), ("n8n_execution_id", "={{ $execution.id }}", "string")], [1320, 300])
    pl = w.sql("Plan WF-0.2", "EXEC mis.usp_wf_step_plan @run_id = N'%s', @workflow_code = 'WF-0.2'" % sq(RUN), [1320, 100],
               "RUN, or ALREADY_COMPLETED for a duplicate submission (then only the publication is checked).", on_error=False)
    need = w.iff("WF-0.2 Needs Processing?", [("$json.action", "equals_s", "RUN")], [1540, 100], notes="false = WF-0.2 already completed for this run")
    fail = failure_nodes(w, "WF-0.2", RUN, [6200, 700])
    w.link("Validate WF-0.2 Input", r1)
    w.chain(r1, g1)
    w.link(g1, pl)
    w.link(g1, blk, 1)
    w.link(pl, need)
    m3 = w.http("Get RAW TB Metadata", "GET", "{{ %s }}/files/input/{{ %s }}/metadata" % (cfg(C, "file_service_base_url"), cfg(C, "rawtb_file")), [1760, 0], FS,
                "sha-256 of MIS_RAWTB_<period>.xlsx now.", on_error=False)
    same = w.iff("RAW TB Is The Submitted File?", [("{{ $json.statusCode }}", "equals_n", 200), ("{{ $json.body.sha256 }}", "equals_s", "={{ $('Run WF-0.1').first().json.rawtb_sha256 }}")],
                 [1980, 0], notes="The RAW TB file must be the one the run was opened with (same sha-256); a replaced file is refused, never silently used.")
    w.link(need, m3)
    w.link(m3, same)
    w.link(same, fail, 1)
    last = intake_nodes(w, C, RUN, "raw-tb", "RAW TB", "RAW_TB", "rawtb_file", m3, 2200, 0, fail, same)
    begin = w.sql("Begin WF-0.2", "EXEC mis.usp_run_begin_step @run_id = N'%s', @workflow_code = 'WF-0.2', @n8n_execution_id = N'{{ $execution.id }}'; SELECT N'%s' AS run_id, 'RUNNING' AS status"
                  % (sq(RUN), sq(RUN)), [2200, 250], "Marks WF-0.2 RUNNING for this run.", once=True)
    w.link(last, begin)
    w.link(begin, fail, 1)
    stages = [("Clean + Validate RAW TB", "mis.usp_wf02_load_raw_tb", "Original node 'Clean + Validate RAW TB': header row, GL/Nature/company code, G/H/I/J amounts, Nature correction findings."),
              ("Validate Aggregated Source + Build Lookup", "mis.usp_wf02_validate_join", "Original node 'Validate Aggregated Source + Build Lookup': the WF-0.1 hand-off is complete and joinable by (GL, profit centre)."),
              ("Enrich RAW TB + Reconcile", "mis.usp_wf02_enrich", "Original node 'Enrich RAW TB + Reconcile': plant columns N:AB, K = G+H-I, M = J-K, AC = sum(plants) - K for PL within the INR tolerance."),
              ("Release Gate", "mis.usp_wf02_release", "Original node 'Release Gate': PASS/FAIL + proceed for the run (business FAILs are returned, never thrown).")]
    rel = stage_nodes(w, RUN, stages, 2420, 250, fail, begin)
    lp = w.sql("Get Latest Publication", "EXEC mis.usp_out_latest_build @run_id = N'%s'" % sq(RUN), [3320, 250],
               "Whether this run's RAW TB workbook is already PUBLISHED (a duplicate submission returns it; nothing is rebuilt or overwritten).", once=True)
    w.link(rel, lp)
    w.link(need, lp, 1)
    w.link(lp, fail, 1)
    pubd = w.iff("Already Published?", [("$json.published", "true", "")], [3540, 250], notes="true = duplicate submission: return the recorded publication")
    w.link(lp, pubd)
    rec = w.setn("Result: WF-0.2 (recorded, already published)", [("workflow", "WF-0.2", "string"), ("action", "ALREADY_PUBLISHED", "string"),
                                                                   ("run_id", "={{ %s }}" % RUN, "string"),
                                                                   ("status", "={{ $('Plan WF-0.2').first().json.status ?? $('Release Gate').first().json.status }}", "string"),
                                                                   ("proceed", "={{ $('Plan WF-0.2').first().json.proceed }}", "boolean"),
                                                                   ("published", True, "boolean"), ("output_file_name", "={{ $json.output_file_name }}", "string"),
                                                                   ("output_sha256", "={{ $json.file_service_sha256 }}", "string"), ("build_id", "={{ $json.build_id }}", "number"),
                                                                   ("message", "={{ 'Duplicate submission: WF-0.2 already completed and its workbook ' + $json.output_file_name + ' is already published (build ' + $json.build_id + '). Nothing rebuilt or overwritten.' }}", "string"),
                                                                   ("n8n_execution_id", "={{ $execution.id }}", "string")], [3760, 50])
    w.link(pubd, rec)
    PAY = "$('Build Output Payload').first().json"
    bp = w.sql("Build Output Payload", "EXEC mis.usp_wf02_output_payload @run_id = N'%s'" % sq(RUN), [3760, 450],
               "Original node 'Release Gate + Build Output Payload': the payload (run, unit order, decision-aware aggregated source, RAW TB rows, findings) + the counts the workbook must reproduce + the deterministic output file name.",
               once=True)
    w.link(pubd, bp, 1)
    w.link(bp, fail, 1)
    bw = w.http("Build Workbook", "POST", "{{ %s }}%s/build" % (cfg(C, "builder_base_url"), PHASE), [3980, 450], WB,
                "Workbook Builder phase mis_wf0_raw_tb: WF0 Aggregated Source / WF0 Working (live formulas B, K, M, N:AB, AC with cached values) / WF0 Validation / WF0 Run. The builder validates before answering.",
                file_response=True, never_error=True, full=True, raw_json_body="{{ %s.payload }}" % PAY, timeout=900000)
    built = w.iff("Workbook Built?", [("{{ $json.statusCode }}", "equals_n", 200), ("{{ $json.headers['x-output-file-name'] }}", "equals_s", "={{ %s.output_file_name }}" % PAY)],
                  [4200, 450], notes="HTTP 200 and the file name the SQL run expects.")
    expected = ("{{ JSON.stringify({ data_rows: Number(%s.data_rows), aggregated_rows: Number(%s.aggregated_rows), finding_rows: Number(%s.finding_rows), pl_rows: Number(%s.pl_rows), "
                "recon_pass: Number(%s.recon_pass), recon_fail: Number(%s.recon_fail), proceed: %s.proceed === true || %s.proceed === 1 || %s.proceed === 'true', run_id: %s, "
                "tolerance_inr: Number(%s.tolerance_inr) }) }}") % ((PAY,) * 9 + (RUN, PAY))
    vw = w.http("Validate Workbook", "POST", "{{ %s }}%s/validate" % (cfg(C, "builder_base_url"), PHASE), [4420, 450], WB,
                "Independent validation of the built bytes against the counts SQL reported: sheet set, every formula vs its template, every cached value re-evaluated, error tokens, reconciliation, gate.",
                never_error=False, full=False, binary_body=True, headers=[("X-Expected", expected)], timeout=900000)
    ok = w.iff("Workbook Valid?", [("$json.passed", "true", ""), ("$json.sha256", "equals_s", "={{ $('Build Workbook').first().json.headers['x-workbook-sha256'] }}")], [4640, 450],
               notes="Validation passed AND the validated bytes are the built bytes.")
    ex = w.http("Check Existing Output", "GET", "{{ %s }}/files/output/{{ %s.output_file_name }}/metadata" % (cfg(C, "file_service_base_url"), PAY), [4860, 450], FS,
                "Never overwrite: the output name must be free (404) before uploading.", on_error=False)
    free = w.iff("Output Name Free?", [("{{ $json.statusCode }}", "equals_n", 404)], [5080, 450], notes="An existing file without a PUBLISHED record is a conflict: nothing is overwritten.")
    att = w.node("Attach Validated Workbook", "n8n-nodes-base.code", 2,
                 {"jsCode": "// Transport only (no business logic): re-attach the built, validated workbook bytes for the upload - n8n drops an item's binary on an HTTP call.\n"
                            "const b = $('Build Workbook').first();\n"
                            "if (!b.binary || !b.binary.data) throw new Error('built workbook bytes are not available');\n"
                            "return [{ json: { built_sha256: b.json.headers['x-workbook-sha256'] }, binary: { data: b.binary.data } }];"},
                 [5300, 450], notes="Transport only: carries the built bytes to the upload.")
    up = w.http("Upload Workbook", "PUT", "{{ %s }}/files/output/{{ %s.output_file_name }}" % (cfg(C, "file_service_base_url"), PAY), [5520, 450], FS,
                "Uploads to the MIS File Service Output folder (the service refuses to overwrite an existing name).", never_error=True, full=True, binary_body=True, on_error=False)
    upok = w.iff("Uploaded?", [("{{ $json.statusCode }}", "equals_n", 201), ("{{ $json.body.sha256 }}", "equals_s", "={{ $('Build Workbook').first().json.headers['x-workbook-sha256'] }}")],
                 [5740, 450], notes="201 Created with the built sha-256.")
    om = w.http("Get Output Metadata", "GET", "{{ %s }}/files/output/{{ %s.output_file_name }}/metadata" % (cfg(C, "file_service_base_url"), PAY), [5960, 450], FS,
                "Read-back of the published file.", on_error=False)
    VW, BW = "$('Validate Workbook').first().json", "$('Build Workbook').first().json.headers"
    rp = w.sql("Record Publication", "EXEC mis.usp_out_record_build @run_id = N'%s', @output_file_name = N'%s', @builder_sha256 = '%s', @file_service_sha256 = '%s', @bytes = {{ Number(%s.size) || 'NULL' }}, @builder_validation_passed = {{ %s.passed === true ? 1 : 0 }}, @upload_verified = {{ ($json.statusCode === 200 && $json.body.sha256 === %s['x-workbook-sha256'] && Number($json.body.size) === Number(%s.size)) ? 1 : 0 }}, @detail = N'%s', @n8n_execution_id = N'{{ $execution.id }}'"
               % (sq(RUN), sq(PAY + ".output_file_name"), sq(BW + "['x-workbook-sha256']"), sq("$json.body.sha256"), VW, VW, BW, VW,
                  sq("'read-back HTTP ' + $json.statusCode + '; ' + %s.checks.length + ' validation checks passed'" % VW)), [6180, 450],
               "PUBLISHED only when the builder validation passed AND the read-back sha-256 / size equal the built file (also enforced by a CHECK constraint); otherwise FAILED.", once=True)
    pubok = w.iff("Published?", [("$json.status", "equals_s", "PUBLISHED")], [6400, 450], notes="SQL recorded the publication as PUBLISHED (verified), not FAILED.")
    res = w.setn("WF-0.2 Result", [("workflow", "WF-0.2", "string"), ("action", "={{ $('Plan WF-0.2').first().json.action === 'RUN' ? 'PROCESSED' : 'PUBLISHED_FOR_COMPLETED_RUN' }}", "string"),
                                   ("run_id", "={{ %s }}" % RUN, "string"), ("period", "={{ %s }}" % cfg(C, "period"), "string"),
                                   ("status", "={{ JSON.parse(%s.payload).run.status }}" % PAY, "string"), ("proceed", "={{ %s.proceed }}" % PAY, "boolean"),
                                   ("data_rows", "={{ %s.data_rows }}" % PAY, "number"), ("pl_rows", "={{ %s.pl_rows }}" % PAY, "number"),
                                   ("recon_pass", "={{ %s.recon_pass }}" % PAY, "number"), ("recon_fail", "={{ %s.recon_fail }}" % PAY, "number"),
                                   ("published", True, "boolean"), ("build_id", "={{ $json.build_id }}", "number"), ("output_file_name", "={{ $json.output_file_name }}", "string"),
                                   ("output_sha256", "={{ $('Get Output Metadata').first().json.body.sha256 }}", "string"),
                                   ("message", "={{ (%s.proceed ? 'WF-0.2 PASS: RAW TB released; ' : 'WF-0.2 FAIL: RAW TB NOT released (see WF0 Validation); ') + 'workbook ' + $json.output_file_name + ' published and verified.' }}" % PAY, "string"),
                                   ("n8n_execution_id", "={{ $execution.id }}", "string")], [6620, 350])
    rf = w.sql("Record Failed Publication", "EXEC mis.usp_out_record_build @run_id = N'%s', @output_file_name = N'%s', @builder_sha256 = '%s', @file_service_sha256 = NULL, @bytes = NULL, @builder_validation_passed = 0, @upload_verified = 0, @detail = N'%s', @n8n_execution_id = N'{{ $execution.id }}'"
               % (sq(RUN), sq(PAY + ".output_file_name"), sq("($('Build Workbook').first().json.headers || {})['x-workbook-sha256']"),
                  sq("'not published at node ' + $prevNode.name + ': ' + JSON.stringify($json).slice(0, 1500)")), [5080, 750],
               "Records a FAILED publication (builder rejection, failed validation, name conflict or unverified upload) - then the workflow stops with an error.", once=True, on_error=False)
    rfs = w.stop("Stop: workbook not published", "{{ 'WF-0.2: the RAW TB workbook was NOT published for run ' + %s + ' (build record ' + $json.build_id + ', status ' + $json.status + '). See the node before Record Failed Publication.' }}" % RUN, [5300, 750])
    w.chain(bp, bw, built, vw, ok, ex, free, att, up, upok, om, rp, pubok, res)
    w.link(bw, rf, 1)          # transport error reaching the builder
    w.link(vw, rf, 1)          # the builder could not validate (HTTP error)
    w.link(rp, fail, 1)        # the publication record itself could not be written
    for n in (built, ok, free, upok, pubok):
        w.link(n, rf, 1)
    w.link(rf, rfs)
    return w.done("Rebuild of the original WF-0.2 - RAW TB Build, Reconciliation & Release: runs MIS-WF-0.1, then reads MIS_RAWTB_<period>.xlsx from the MIS File Service, "
                  "stages it, runs the WF-0.2 stages in SQL Server (one procedure per visible node), builds the RAW TB workbook with the MIS Workbook Builder, validates it, "
                  "publishes it to the MIS File Service Output folder (never overwriting) and records the verified publication in SQL.")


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
