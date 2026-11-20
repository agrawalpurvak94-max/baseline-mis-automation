"""WF-2 n8n workflow OFFLINE JSON gate.

Static validation only: this file proves the export is well-formed, thin, fail-closed, secret-free,
independent of WF-1/WF-0/Inventory, and contract-consistent. It does NOT and CANNOT prove live n8n
compatibility - that is an integration check, recorded separately once a live run happens.

Mirrors tests/test_mis_wf1_workflow_static.py's structure; node-type/typeVersion pairs are asserted
against the same already-proven set WF-1 uses (WF-1 itself passed the same check).
"""
import json
import re

import pytest

from conftest import REPO

WF = REPO / "n8n" / "workflows" / "MIS-WF-2 - TB Current Month.json"
V2 = REPO / "n8n" / "workflows" / "MIS-WF-0.1 v2 - SAP Input Processing.json"
GEN = REPO / "n8n" / "build_mis_wf2.py"

NODE_LIMIT = 14
NODE_TARGET = 13

FAILURE_NODE = "Record WF-2 Failure"
STOP_NODE = "Stop: WF-2 failed"
OPEN_NODE = "Create Run + Open WF-2"
BUILDER_NODE = "Parse RAW TB (shared builder)"
FINISH_NODE = "Build + Classify + Reconcile + Finish"


@pytest.fixture(scope="module")
def wf():
    return json.loads(WF.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def by_name(wf):
    return {n["name"]: n for n in wf["nodes"]}


# ---- structure -----------------------------------------------------------------------------------
def test_export_parses_and_has_the_expected_envelope(wf):
    assert set(wf) >= {"name", "nodes", "connections", "settings", "active"}
    assert wf["name"] == "MIS-WF-2 - TB Current Month"
    assert wf["settings"]["executionOrder"] == "v1"
    assert wf["settings"]["callerPolicy"] == "workflowsFromSameOwner"


def test_workflow_ships_inactive(wf):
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
    assert not unproven, f"WF-2 introduces node type/version not proven by WF-0.1 v2: {unproven}"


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
    for m in re.finditer(r"https?://([A-Za-z0-9_.\-]+)", blob):
        assert m.group(1) in {"medreich-mis-file-service", "medreich-mis-workbook-builder"}, m.group(0)


def test_no_inventory_or_wf0_or_wf1_object_is_referenced(wf):
    """WF-2 is independent of WF-0/WF-1/Inventory: no SQL call into their procedures or tables.
    'mis_wf1_inputs' (the shared, stateless BUILDER PHASE NAME WF-2 deliberately reuses for RAW TB
    parsing) is excluded from this check by construction -- it never matches 'usp_wf1_' or
    'calc.wf1_', which are what this test actually forbids."""
    blob = json.dumps(wf)
    for bad in ("usp_wf01_", "usp_wf02_", "usp_wf1_", "calc.wf1_", "stg.wf1_",
                "MedreichInventoryDev", "mis_wf0_raw_tb", "inventory"):
        assert bad not in blob, bad
    assert "mis_wf1_inputs" in blob, "the deliberate, documented builder-phase reuse must still be present"


# ---- thin orchestrator ---------------------------------------------------------------------------
def test_there_are_no_code_nodes_at_all(wf):
    assert [n["name"] for n in wf["nodes"] if n["type"].endswith(".code")] == []


def test_no_business_arithmetic_is_duplicated_in_any_node(wf):
    blob = json.dumps(wf)
    for bad in ("2999999", "100000", "0.01", "SUM(", "bs_gl_count", "pl_gl_count",
                "within_tolerance", "variance", "tolerance_inr", "authority_agree", "mapping_status"):
        assert bad not in blob, f"business logic {bad!r} must not appear in the workflow"


def test_set_node_only_carries_configuration(wf, by_name):
    params = json.dumps(by_name["Load WF-2 Config"]["parameters"])
    assert "RAW TB" in params
    assert "CLIENT_WORKBOOK" in params
    for bad in ("2999999", "tolerance", "SUM("):
        assert bad not in params, bad


# ---- the data contract ---------------------------------------------------------------------------
def test_sql_nodes_call_only_the_wf2_and_shared_run_procedures(wf):
    allowed = {
        "mis.usp_run_create", "mis.usp_run_begin_step", "mis.usp_wf_record_failure",
        "mis.usp_wf2_open", "mis.usp_wf2_stage_cells", "mis.usp_wf2_build_lines",
        "mis.usp_wf2_classify", "mis.usp_wf2_reconcile", "mis.usp_wf2_finish",
    }
    called = set()
    for n in wf["nodes"]:
        if n["type"].endswith(".microsoftSql"):
            q = n["parameters"]["query"]
            called |= set(re.findall(r"EXEC\s+(mis\.usp_\w+)", q))
    assert called, "no procedure calls found"
    assert called <= allowed, f"unexpected procedure(s): {called - allowed}"


def test_every_sql_literal_is_quote_escaped(wf):
    for n in wf["nodes"]:
        if not n["type"].endswith(".microsoftSql"):
            continue
        q = n["parameters"]["query"]
        for m in re.finditer(r"N'\{\{(.+?)\}\}'", q, re.S):
            inner = m.group(1)
            assert "replace(/'/g" in inner, (n["name"], inner[:90])


def test_provenance_hash_is_captured_before_the_run_is_opened(wf, by_name):
    q = by_name[OPEN_NODE]["parameters"]["query"]
    assert "@source_sha256" in q
    assert "Get Input Metadata" in q
    nxt = wf["connections"]["Get Input Metadata"]["main"][0]
    assert [c["node"] for c in nxt] == [OPEN_NODE]


def test_run_lineage_fields_are_all_traceable(wf):
    q = " ".join(n["parameters"]["query"] for n in wf["nodes"]
                 if n["type"].endswith(".microsoftSql"))
    for field in ("@reporting_period", "@source_kind", "@source_file", "@source_sha256",
                  "@config_version", "@run_id", "@n8n_execution_id", "@workflow_code"):
        assert field in q, field


def test_strict_header_validation_is_requested_explicitly(wf, by_name):
    url = by_name[BUILDER_NODE]["parameters"]["url"]
    assert "strict=1" in url
    assert "/v1/phases/mis_wf1_inputs/validate" in url


def test_builder_call_passes_the_run_and_source_sheet(wf, by_name):
    """WF-2 never sends budget_sheet: it has no Budget-sheet concern at all (unlike WF-1), so the
    shared builder call is reused purely for RAW TB parsing."""
    url = by_name[BUILDER_NODE]["parameters"]["url"]
    for part in ("run_id=", "file_name=", "raw_tb_sheet="):
        assert part in url, part
    assert "budget_sheet=" not in url


def test_only_raw_tb_cells_are_staged(wf, by_name):
    """The builder route also returns BUDGET cells (WF-1's concern); WF-2 must filter them out
    before staging, never pass them through to mis.usp_wf2_stage_cells unfiltered."""
    q = by_name["Stage Cells"]["parameters"]["query"]
    assert "RAW_TB" in q
    assert "filter" in q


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
    assert by_name[FAILURE_NODE].get("alwaysOutputData") is True


def test_the_success_path_cannot_reach_stop_and_error(wf):
    finish = wf["connections"][FINISH_NODE]["main"]
    assert finish[0] == [], "the finish node's SUCCESS output must terminate the workflow"
    assert [c["node"] for c in finish[1]] == [FAILURE_NODE]


def test_validation_gate_compares_against_the_builders_own_response(wf, by_name):
    """validation_ok comes from the shared builder's HTTP response, read directly off that node
    (never off $json, which at this point in the chain is 'Stage Cells'' own, deliberately empty,
    output) -- and is compared as the string 'true', matching the fixed WF-1 pattern exactly
    (a SQL bit surfaces in n8n as a native JS boolean; String(true) is never '1')."""
    cond = by_name["Validation Passed?"]["parameters"]["conditions"]["conditions"][0]
    assert "validation_ok" in cond["leftValue"]
    assert BUILDER_NODE in cond["leftValue"]
    assert cond["rightValue"] == "true"


def test_failure_recorder_guards_every_node_reference_with_isexecuted(wf, by_name):
    """A node referenced via $(n) that has not executed yet throws at the data-proxy layer, outside
    the reach of a JS try/catch (found live on WF-1, 2026-10-26). Guarded here from the start."""
    q = by_name[FAILURE_NODE]["parameters"]["query"]
    assert "isExecuted" in q


def test_terminal_state_protection_is_honoured_by_the_gate(wf, by_name):
    q = by_name[OPEN_NODE]["parameters"]["query"]
    assert "calc.wf2_result" not in q and "SELECT TOP" not in q
    proc = (REPO / "sql" / "repeatable" / "R__12_mis_wf2_procs.sql").read_text(encoding="utf-8")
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


def test_generator_shares_no_uuid_namespace_with_wf1():
    """Distinct namespace constants so a WF-1 node id can never collide with a WF-2 node id."""
    wf1_src = (REPO / "n8n" / "build_mis_wf1.py").read_text(encoding="utf-8")
    wf2_src = GEN.read_text(encoding="utf-8")
    ns1 = re.search(r'_NS = uuid\.UUID\("([^"]+)"\)', wf1_src).group(1)
    ns2 = re.search(r'_NS = uuid\.UUID\("([^"]+)"\)', wf2_src).group(1)
    assert ns1 != ns2


# ---- integration constraints discovered live on WF-1, pinned so WF-2 cannot repeat them --------
def test_default_file_name_is_servable_by_the_file_service(by_name):
    params = json.dumps(by_name["Load WF-2 Config"]["parameters"])
    m = re.search(r"'(MIS_[A-Z0-9]+_\d{4}-\d{2}\.xlsx)'", params)
    assert m, "no MIS_<KIND>_<YYYY-MM>.xlsx default found"
    assert " " not in m.group(1)
    assert "Raw TB 2.xlsx" not in params


def test_metadata_node_requests_the_full_response_so_sha256_is_reachable(by_name):
    opts = by_name["Get Input Metadata"]["parameters"]["options"]["response"]["response"]
    assert opts["fullResponse"] is True
    assert opts["neverError"] is True


def test_service_hostnames_are_the_docker_network_names_not_loopback_ports(by_name):
    """Found live on WF-1, 2026-10-26: 127.0.0.1:1844x is the HOST-mapped port, refused by the n8n
    credentials' domain allowlist from inside the n8n container. Never introduced here."""
    params = json.dumps(by_name["Load WF-2 Config"]["parameters"])
    assert "medreich-mis-file-service" in params
    assert "medreich-mis-workbook-builder" in params
    assert "127.0.0.1" not in params


# ---- failure-recorder run_id fix (found live 2026-10-29, docs/migration/phase-8-wf6-offline.md
#      Sec.9): $('Create Run + Open WF-2') throws when resolved from a node reached via another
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
        "the cross-node $('Create Run + Open WF-2') reference must never be allowed to throw unguarded"
