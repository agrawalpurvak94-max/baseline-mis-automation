"""WF-1 n8n workflow OFFLINE JSON gate.

Static validation only: this file proves the export is well-formed, thin, fail-closed, secret-free
and contract-consistent. It does NOT and CANNOT prove live n8n compatibility - that is an
integration check, recorded in docs/migration/phase-3-wf1-offline.md.

Node-type/typeVersion pairs are asserted against the set already proven by the deployed
WF-0.1 v2 / WF-0.2 v2 workflows, so WF-1 cannot introduce an unproven node type.
"""
import json
import re

import pytest

from conftest import REPO

WF = REPO / "n8n" / "workflows" / "MIS-WF-1 - Inputs.json"
V2 = REPO / "n8n" / "workflows" / "MIS-WF-0.1 v2 - SAP Input Processing.json"
GEN = REPO / "n8n" / "build_mis_wf1.py"

NODE_LIMIT = 14
# 13 nodes. The 13th is the File Service read: the builder is never given filesystem access, so
# input bytes travel the same two-step path the deployed WF-0.1 v2 uses. Reaching 12 would have
# required an unproven builder->File Service dependency, so 13 is the practical minimum.
NODE_TARGET = 13

FAILURE_NODE = "Record WF-1 Failure"
STOP_NODE = "Stop: WF-1 failed"
OPEN_NODE = "Create Run + Open WF-1"


@pytest.fixture(scope="module")
def wf():
    return json.loads(WF.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def by_name(wf):
    return {n["name"]: n for n in wf["nodes"]}


# ---- structure -----------------------------------------------------------------------------------
def test_export_parses_and_has_the_expected_envelope(wf):
    assert set(wf) >= {"name", "nodes", "connections", "settings", "active"}
    assert wf["name"] == "MIS-WF-1 - Inputs"
    assert wf["settings"]["executionOrder"] == "v1"
    assert wf["settings"]["callerPolicy"] == "workflowsFromSameOwner"


def test_workflow_ships_inactive(wf):
    """A new workflow must never arrive active; activation is a separate, deliberate step."""
    assert wf["active"] is False


def test_node_count_is_within_the_limit_and_meets_the_target(wf):
    n = len(wf["nodes"])
    assert n <= NODE_LIMIT, n
    assert n <= NODE_TARGET, f"{n} nodes exceeds the <= {NODE_TARGET} target"


def test_node_names_and_ids_are_unique(wf):
    names = [n["name"] for n in wf["nodes"]]
    ids = [n["id"] for n in wf["nodes"]]
    assert len(set(names)) == len(names)
    assert len(set(ids)) == len(ids)


def test_every_connection_resolves_to_an_existing_node(wf, by_name):
    for src, outs in wf["connections"].items():
        assert src in by_name, f"connection from unknown node {src!r}"
        for lst in outs.get("main", []):
            for c in lst or []:
                assert c["node"] in by_name, f"{src} -> unknown node {c['node']!r}"
                assert c["type"] == "main" and isinstance(c["index"], int)


def test_node_types_are_only_ones_already_proven_by_the_deployed_v2_workflows(wf):
    proven = {(n["type"], n["typeVersion"]) for n in json.loads(V2.read_text(encoding="utf-8"))["nodes"]}
    used = {(n["type"], n["typeVersion"]) for n in wf["nodes"]}
    unproven = used - proven
    assert not unproven, f"WF-1 introduces node type/version not proven by WF-0.1 v2: {unproven}"


def test_every_node_is_reachable_from_a_trigger(wf, by_name):
    triggers = [n["name"] for n in wf["nodes"]
                if n["type"].endswith(("manualTrigger", "executeWorkflowTrigger"))]
    assert len(triggers) == 2, triggers
    seen, stack = set(triggers), list(triggers)
    while stack:
        cur = stack.pop()
        for lst in wf["connections"].get(cur, {}).get("main", []):
            for c in lst or []:
                if c["node"] not in seen:
                    seen.add(c["node"])
                    stack.append(c["node"])
    assert seen == set(by_name), f"unreachable: {set(by_name) - seen}"


# ---- credentials and secrets ---------------------------------------------------------------------
def test_credentials_are_referenced_by_name_with_no_embedded_id(wf):
    found = set()
    for n in wf["nodes"]:
        for ctype, c in (n.get("credentials") or {}).items():
            assert c["id"] == "REPLACE_AT_IMPORT", (n["name"], c)
            found.add((ctype, c["name"]))
    assert ("microsoftSql", "Medreich MIS — Dev") in found
    assert ("httpHeaderAuth", "Medreich MIS File Service API Key") in found
    assert ("httpHeaderAuth", "Medreich MIS Workbook Builder API Key") in found


def test_export_embeds_no_secret_or_connection_material(wf):
    blob = json.dumps(wf)
    forbidden = [
        r"(?i)\bpassword\s*[:=]", r"(?i)\bpwd\s*[:=]", r"(?i)api[_-]?key\s*[:=]\s*[\"'][^\"']+",
        r"(?i)\bbearer\s+[A-Za-z0-9._-]{12,}", r"(?i)\bsecret\s*[:=]\s*[\"'][^\"']+",
        r"(?i)Integrated Security", r"(?i)\bsa\b\s*[:=]", r"(?i)MedreichInventoryDev",
    ]
    for pat in forbidden:
        assert not re.search(pat, blob), pat
    # the only hosts are the two MIS services, reached by their Docker-network name (matching the
    # deployed MIS-WF-0.1 and the n8n credentials' domain allowlist) -- never the host-mapped
    # loopback ports, which n8n's own credential restriction refuses (found by the live run)
    for m in re.finditer(r"https?://([A-Za-z0-9_.\-]+)", blob):
        assert m.group(1) in {"medreich-mis-file-service", "medreich-mis-workbook-builder"}, m.group(0)


def test_no_inventory_or_wf0_object_is_referenced(wf):
    blob = json.dumps(wf)
    for bad in ("usp_wf01_", "usp_wf02_", "MedreichInventoryDev", "mis_wf0_raw_tb", "inventory"):
        assert bad not in blob, bad


# ---- thin orchestrator ---------------------------------------------------------------------------
def test_there_are_no_code_nodes_at_all(wf):
    """Business logic lives in the builder service and in SQL, never in n8n."""
    assert [n["name"] for n in wf["nodes"] if n["type"].endswith(".code")] == []


def test_no_business_arithmetic_is_duplicated_in_any_node(wf):
    """Guards against a threshold or classification rule creeping into an expression."""
    blob = json.dumps(wf)
    for bad in ("2999999", "100000", "0.01", "SUM(", "bs_count", "pl_count",
                "within_tolerance", "variance", "tolerance_inr"):
        assert bad not in blob, f"business logic {bad!r} must not appear in the workflow"


def test_set_node_only_carries_configuration(wf, by_name):
    params = json.dumps(by_name["Load WF-1 Config"]["parameters"])
    assert "RAW TB" in params and "Budget 26-27" in params
    assert "CLIENT_WORKBOOK" in params
    for bad in ("2999999", "tolerance", "SUM("):
        assert bad not in params, bad


# ---- the data contract ---------------------------------------------------------------------------
def test_sql_nodes_call_only_the_wf1_and_shared_run_procedures(wf):
    allowed = {
        "mis.usp_run_create", "mis.usp_run_begin_step", "mis.usp_wf_record_failure",
        "mis.usp_wf1_open", "mis.usp_wf1_stage_cells", "mis.usp_wf1_record_checks",
        "mis.usp_wf1_build_lines",
        "mis.usp_wf1_reconcile", "mis.usp_wf1_finish",
    }
    called = set()
    for n in wf["nodes"]:
        if n["type"].endswith(".microsoftSql"):
            q = n["parameters"]["query"]
            called |= set(re.findall(r"EXEC\s+(mis\.usp_\w+)", q))
    assert called, "no procedure calls found"
    assert called <= allowed, f"unexpected procedure(s): {called - allowed}"


def test_every_sql_literal_is_quote_escaped(wf):
    """Every interpolated T-SQL string literal must double the quote character."""
    for n in wf["nodes"]:
        if not n["type"].endswith(".microsoftSql"):
            continue
        q = n["parameters"]["query"]
        for m in re.finditer(r"N'\{\{(.+?)\}\}'", q, re.S):
            inner = m.group(1)
            assert "replace(/'/g" in inner, (n["name"], inner[:90])


def test_provenance_hash_is_captured_before_the_run_is_opened(wf, by_name):
    """V0014 refuses a real input without its hash, so the metadata call must precede the open."""
    q = by_name[OPEN_NODE]["parameters"]["query"]
    assert "@source_sha256" in q
    assert "Get Input Metadata" in q, "the hash must come from the metadata node"
    nxt = wf["connections"]["Get Input Metadata"]["main"][0]
    assert [c["node"] for c in nxt] == [OPEN_NODE]


def test_run_lineage_fields_are_all_traceable(wf):
    q = " ".join(n["parameters"]["query"] for n in wf["nodes"]
                 if n["type"].endswith(".microsoftSql"))
    for field in ("@reporting_period", "@source_kind", "@source_file", "@source_sha256",
                  "@config_version", "@run_id", "@n8n_execution_id", "@workflow_code"):
        assert field in q, field


def test_strict_header_validation_is_requested_explicitly(wf, by_name):
    """OQ-P3-01: a missing or blank required header must fail, so strict is pinned in the URL."""
    url = by_name["Validate + Stage Input"]["parameters"]["url"]
    assert "strict=1" in url
    assert "/v1/phases/mis_wf1_inputs/validate" in url


def test_builder_call_passes_the_run_and_both_source_sheets(wf, by_name):
    url = by_name["Validate + Stage Input"]["parameters"]["url"]
    for part in ("run_id=", "file_name=", "raw_tb_sheet=", "budget_sheet="):
        assert part in url, part


# ---- fail closed ---------------------------------------------------------------------------------
def test_every_fallible_node_routes_its_error_to_the_failure_recorder(wf, by_name):
    fallible = [n["name"] for n in wf["nodes"]
                if n.get("onError") == "continueErrorOutput"]
    assert len(fallible) >= 5, fallible
    for name in fallible:
        outs = wf["connections"][name]["main"]
        assert len(outs) == 2, (name, outs)
        assert [c["node"] for c in outs[1]] == [FAILURE_NODE], (name, outs[1])


def test_both_gates_route_their_false_branch_to_the_failure_recorder(wf):
    for gate in ("Submission Accepted?", "Validation Passed?"):
        outs = wf["connections"][gate]["main"]
        assert len(outs) == 2, gate
        assert [c["node"] for c in outs[1]] == [FAILURE_NODE], gate


def test_the_failure_path_terminates_in_stop_and_error(wf, by_name):
    assert by_name[STOP_NODE]["type"].endswith(".stopAndError")
    assert [c["node"] for c in wf["connections"][FAILURE_NODE]["main"][0]] == [STOP_NODE]
    assert by_name[FAILURE_NODE].get("alwaysOutputData") is True, \
        "the recorder must emit even when the failing node produced nothing"


def test_the_success_path_cannot_reach_stop_and_error(wf):
    """A completed run must not be routed into the error terminator - that would report a false
    failure; equally the stop node must not sit on the happy path."""
    finish = wf["connections"]["Build + Reconcile + Finish"]["main"]
    assert finish[0] == [], "the finish node's SUCCESS output must terminate the workflow"
    assert [c["node"] for c in finish[1]] == [FAILURE_NODE]


def test_validation_gate_compares_against_the_recorded_flag(wf, by_name):
    """validation_ok is a SQL bit, surfaced by the mssql node as a native JS boolean; String(true)
    is 'true', never '1' (matches the proven WF-0.1 'Gate: WF-0.1 released?' pattern)."""
    cond = by_name["Validation Passed?"]["parameters"]["conditions"]["conditions"][0]
    assert "validation_ok" in cond["leftValue"]
    assert cond["rightValue"] == "true"


def test_terminal_state_protection_is_honoured_by_the_gate(wf, by_name):
    """usp_wf1_open returns ALREADY_COMPLETED for a finished run; the gate only proceeds on RUN, so
    a repeat execution cannot redo completed work. open_action/run_id come back from usp_wf1_open's
    own result set -- never from a raw SELECT against calc.wf1_result in the n8n node itself
    (mis_n8n_app holds EXECUTE ONLY on schema mis; a direct table SELECT is denied, found live
    2026-10-26), so the terminal-state literals are asserted against the proc body, not the node."""
    q = by_name[OPEN_NODE]["parameters"]["query"]
    assert "calc.wf1_result" not in q and "SELECT TOP" not in q
    proc = (REPO / "sql" / "repeatable" / "R__11_mis_wf1_procs.sql").read_text(encoding="utf-8")
    assert "open_action = 'ALREADY_COMPLETED'" in proc and "open_action = 'RUN'" in proc
    cond = by_name["Submission Accepted?"]["parameters"]["conditions"]["conditions"][0]
    assert "open_action" in cond["leftValue"]
    assert cond["rightValue"] == "RUN"


# ---- generator -----------------------------------------------------------------------------------
def test_generator_is_deterministic_by_construction():
    src = GEN.read_text(encoding="utf-8")
    assert "uuid5" in src, "ids must be derived, not random"
    for bad in ("uuid4", "random", "datetime.now", "time.time"):
        assert bad not in src, f"{bad} would make the export non-reproducible"


def test_generator_embeds_no_credential_id():
    assert "REPLACE_AT_IMPORT" in GEN.read_text(encoding="utf-8")


# ---- integration constraints discovered live, pinned so they cannot regress --------------------
def test_default_file_name_is_servable_by_the_file_service(by_name):
    """INT-02: the File Service rejects any filename containing a space with
    400 FILENAME_NOT_ALLOWED (verified live 2026-10-25). The configured default must therefore
    carry no space, and follows the WF-0 convention MIS_<KIND>_<YYYY-MM>.xlsx."""
    params = json.dumps(by_name["Load WF-1 Config"]["parameters"])
    m = re.search(r"'(MIS_[A-Z0-9]+_\d{4}-\d{2}\.xlsx)'", params)
    assert m, "no MIS_<KIND>_<YYYY-MM>.xlsx default found"
    assert " " not in m.group(1)
    assert "Raw TB 2.xlsx" not in params, \
        "the space-bearing owner filename cannot be served by the File Service"


def test_metadata_node_requests_the_full_response_so_sha256_is_reachable(by_name):
    """The workflow reads $json.body.sha256; that only exists when fullResponse is set."""
    opts = by_name["Get Input Metadata"]["parameters"]["options"]["response"]["response"]
    assert opts["fullResponse"] is True
    assert opts["neverError"] is True


# ---- failure-recorder run_id fix (found live 2026-10-29, docs/migration/phase-8-wf6-offline.md
#      Sec.9): $('Create Run + Open WF-1') throws when resolved from a node reached via another
#      node's error output -- an n8n platform behaviour -- so the fix reads $json.run_id (already
#      carried forward by every node up to the failure point) first, with the cross-node reference
#      only as a try/catch-guarded fallback. ------------------------------------------------------
def test_failure_recorder_reads_json_run_id_first_not_only_the_cross_node_reference(by_name):
    q = by_name[FAILURE_NODE]["parameters"]["query"]
    assert "$json.run_id ||" in q or "$json.run_id ??" in q, \
        "the failure recorder must try $json.run_id before the cross-node reference"


def test_failure_recorder_guards_the_cross_node_reference_with_try_catch(by_name):
    q = by_name[FAILURE_NODE]["parameters"]["query"]
    assert "try {" in q and "catch (e)" in q, \
        "the cross-node $('Create Run + Open WF-1') reference must never be allowed to throw unguarded"
