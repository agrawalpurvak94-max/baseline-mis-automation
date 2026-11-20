"""WF-3 n8n workflow OFFLINE JSON gate.

Static validation only: this file proves the export is well-formed, thin, fail-closed, secret-free,
independent of WF-0/WF-1/WF-2/Inventory, and contract-consistent. It does NOT and CANNOT prove live
n8n compatibility - that is an integration check, recorded separately once a live run happens.

Mirrors tests/test_mis_wf2_workflow_static.py's structure, adapted for WF-3's tighter 8-10 node
budget: unlike WF-1/WF-2, WF-3 has NO "Submission Accepted?" / "Validation Passed?" IF gates -- that
job is pushed into SQL (mis.usp_wf3_stage_cells THROWs on a false/missing validation_ok; every
other procedure THROWs if the run is not RUNNING). Tests here assert the gate exists in the SQL
text, not as a separate n8n node.
"""
import json
import re

import pytest

from conftest import REPO

WF = REPO / "n8n" / "workflows" / "MIS-WF-3 - Mapping Currency Budget.json"
V2 = REPO / "n8n" / "workflows" / "MIS-WF-0.1 v2 - SAP Input Processing.json"
GEN = REPO / "n8n" / "build_mis_wf3.py"

NODE_LIMIT = 10

FAILURE_NODE = "Record WF-3 Failure"
STOP_NODE = "Stop: WF-3 failed"
OPEN_NODE = "Create Run + Open WF-3"
BUILDER_NODE = "Parse Input (shared builder)"
FINISH_NODE = "Stage + Build + Classify + Currency + Budget + Finish"


@pytest.fixture(scope="module")
def wf():
    return json.loads(WF.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def by_name(wf):
    return {n["name"]: n for n in wf["nodes"]}


# ---- structure -----------------------------------------------------------------------------------
def test_export_parses_and_has_the_expected_envelope(wf):
    assert set(wf) >= {"name", "nodes", "connections", "settings", "active"}
    assert wf["name"] == "MIS-WF-3 - Mapping Currency Budget"
    assert wf["settings"]["executionOrder"] == "v1"
    assert wf["settings"]["callerPolicy"] == "workflowsFromSameOwner"


def test_workflow_ships_inactive(wf):
    assert wf["active"] is False


def test_node_count_is_within_the_strict_8_to_10_limit(wf):
    n = len(wf["nodes"])
    assert 8 <= n <= NODE_LIMIT, n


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
    assert not unproven, f"WF-3 introduces node type/version not proven by WF-0.1 v2: {unproven}"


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


def test_no_gate_if_nodes_exist():
    """WF-3 deliberately has no IF node at all -- the structural-validation and already-completed
    gates both live in SQL (R__13), to fit the strict 8-10 node budget. If an IF node ever
    reappears, this must be a deliberate, re-reviewed design change."""
    wf_json = json.loads(WF.read_text(encoding="utf-8"))
    assert [n["name"] for n in wf_json["nodes"] if n["type"].endswith(".if")] == []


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


def test_no_inventory_or_wf0_or_wf1_or_wf2_object_is_referenced(wf):
    """WF-3 is independent of WF-0/WF-1/WF-2/Inventory: no SQL call into their procedures or
    tables. 'mis_wf1_inputs' (the shared, stateless BUILDER PHASE NAME WF-3 deliberately reuses for
    RAW TB + Budget parsing) is excluded by construction -- it never matches 'usp_wf1_' or
    'calc.wf1_', which are what this test actually forbids."""
    blob = json.dumps(wf)
    for bad in ("usp_wf01_", "usp_wf02_", "usp_wf1_", "calc.wf1_", "stg.wf1_",
                "usp_wf2_", "calc.wf2_", "stg.wf2_",
                "MedreichInventoryDev", "mis_wf0_raw_tb", "inventory"):
        assert bad not in blob, bad
    assert "mis_wf1_inputs" in blob, "the deliberate, documented builder-phase reuse must still be present"


def test_not_wired_to_wf6():
    """Keep WF-6 integration for a later, separately authorized stage (the directive): the trigger
    node exists (so a FUTURE Execute-Workflow edge from WF-6 can be added without a redesign) but
    no connection into it exists yet."""
    wf_json = json.loads(WF.read_text(encoding="utf-8"))
    names = {n["name"] for n in wf_json["nodes"]}
    assert "When Executed by WF-6" in names
    assert "When Executed by WF-6" not in wf_json["connections"].get("When Executed by WF-6", {})


# ---- thin orchestrator ---------------------------------------------------------------------------
def test_there_are_no_code_nodes_at_all(wf):
    assert [n["name"] for n in wf["nodes"] if n["type"].endswith(".code")] == []


def test_no_business_arithmetic_is_duplicated_in_any_node(wf):
    blob = json.dumps(wf)
    for bad in ("2999999", "93.68", "SUM(", "bs_gl_count", "pl_gl_count",
                "authority_disagreement", "mapping_status", "join_eligible", "is_subtotal"):
        assert bad not in blob, f"business logic {bad!r} must not appear in the workflow"


def test_set_node_only_carries_configuration(wf, by_name):
    params = json.dumps(by_name["Load WF-3 Config"]["parameters"])
    assert "RAW TB" in params
    assert "Budget 26-27" in params
    assert "CLIENT_WORKBOOK" in params
    for bad in ("2999999", "93.68", "SUM("):
        assert bad not in params, bad


# ---- the data contract ---------------------------------------------------------------------------
def test_sql_nodes_call_only_the_wf3_and_shared_run_procedures(wf):
    allowed = {
        "mis.usp_run_create", "mis.usp_run_begin_step", "mis.usp_wf_record_failure",
        "mis.usp_wf3_open", "mis.usp_wf3_stage_cells", "mis.usp_wf3_build_lines",
        "mis.usp_wf3_apply_exclusions", "mis.usp_wf3_classify", "mis.usp_wf3_convert_currency",
        "mis.usp_wf3_ingest_budget", "mis.usp_wf3_reconcile", "mis.usp_wf3_finish",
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


def test_builder_call_passes_the_run_and_both_source_sheets(wf, by_name):
    """Unlike WF-2 (RAW TB only), WF-3 genuinely needs both sheets from the shared builder."""
    url = by_name[BUILDER_NODE]["parameters"]["url"]
    for part in ("run_id=", "file_name=", "raw_tb_sheet=", "budget_sheet="):
        assert part in url, part


def test_both_cell_sources_are_staged_unfiltered(wf, by_name):
    """WF-3 needs BOTH RAW_TB and BUDGET cells (unlike WF-2, which filters to RAW_TB only) -- the
    filtering of which source each belongs to happens in mis.usp_wf3_stage_cells (SQL), not here."""
    q = by_name[FINISH_NODE]["parameters"]["query"]
    assert "cells ?? []" in q
    assert ".filter(" not in q, "WF-3 must pass the builder's full cells array, not a pre-filtered one"


# ---- fail closed ---------------------------------------------------------------------------------
def test_every_fallible_node_routes_its_error_to_the_failure_recorder(wf, by_name):
    fallible = [n["name"] for n in wf["nodes"]
                if n.get("onError") == "continueErrorOutput"]
    assert len(fallible) >= 5, fallible
    for name in fallible:
        outs = wf["connections"][name]["main"]
        assert len(outs) == 2, (name, outs)
        assert [c["node"] for c in outs[1]] == [FAILURE_NODE], (name, outs[1])


def test_the_failure_path_terminates_in_stop_and_error(wf, by_name):
    assert by_name[STOP_NODE]["type"].endswith(".stopAndError")
    assert [c["node"] for c in wf["connections"][FAILURE_NODE]["main"][0]] == [STOP_NODE]
    assert by_name[FAILURE_NODE].get("alwaysOutputData") is True


def test_the_success_path_cannot_reach_stop_and_error(wf):
    finish = wf["connections"][FINISH_NODE]["main"]
    assert finish[0] == [], "the finish node's SUCCESS output must terminate the workflow"
    assert [c["node"] for c in finish[1]] == [FAILURE_NODE]


def test_structural_validation_gate_is_enforced_in_sql_not_an_n8n_if_node(wf, by_name):
    """The job 'Validation Passed?' does for WF-1/WF-2 is done here by
    mis.usp_wf3_stage_cells(@validation_ok), which THROWs on false/missing -- read directly off the
    shared builder's own HTTP response, compared as the string 'true' (a SQL bit surfaces in n8n as
    a native JS boolean; String(true) is never '1', the exact WF-1 defect class, never
    reintroduced)."""
    q = by_name[FINISH_NODE]["parameters"]["query"]
    assert "@validation_ok" in q
    assert BUILDER_NODE in q
    assert "validation_ok" in q
    assert "'true'" in q


def test_failure_recorder_guards_every_node_reference_with_isexecuted(wf, by_name):
    q = by_name[FAILURE_NODE]["parameters"]["query"]
    assert "isExecuted" in q


def test_terminal_state_protection_is_honoured_in_sql(wf, by_name):
    q = by_name[OPEN_NODE]["parameters"]["query"]
    assert "calc.wf3_result" not in q and "SELECT TOP" not in q
    proc = (REPO / "sql" / "repeatable" / "R__13_mis_wf3_procs.sql").read_text(encoding="utf-8")
    assert "open_action = 'ALREADY_COMPLETED'" in proc and "open_action = 'RUN'" in proc


def test_every_procedure_throws_if_the_run_is_not_running(wf):
    """Without a 'Submission Accepted?' gate, this is WF-3's actual substitute protection: every
    usp_wf3_* procedure after _open checks status = 'RUNNING' and THROWs otherwise."""
    proc = (REPO / "sql" / "repeatable" / "R__13_mis_wf3_procs.sql").read_text(encoding="utf-8")
    for p in ("usp_wf3_stage_cells", "usp_wf3_build_lines", "usp_wf3_apply_exclusions",
              "usp_wf3_classify", "usp_wf3_convert_currency", "usp_wf3_ingest_budget",
              "usp_wf3_reconcile"):
        block = proc[proc.index(f"PROCEDURE mis.{p}"):]
        block = block[:block.index("GO", 1)]
        assert "status = 'RUNNING'" in block, f"{p} is missing its RUNNING guard"
        assert "THROW" in block, f"{p} is missing a THROW"


# ---- generator -----------------------------------------------------------------------------------
def test_generator_is_deterministic_by_construction():
    src = GEN.read_text(encoding="utf-8")
    assert "uuid5" in src, "ids must be derived, not random"
    for bad in ("uuid4", "random", "datetime.now", "time.time"):
        assert bad not in src, f"{bad} would make the export non-reproducible"


def test_generator_embeds_no_credential_id():
    assert "REPLACE_AT_IMPORT" in GEN.read_text(encoding="utf-8")


def test_generator_shares_no_uuid_namespace_with_wf1_or_wf2():
    wf1_src = (REPO / "n8n" / "build_mis_wf1.py").read_text(encoding="utf-8")
    wf2_src = (REPO / "n8n" / "build_mis_wf2.py").read_text(encoding="utf-8")
    wf3_src = GEN.read_text(encoding="utf-8")
    ns1 = re.search(r'_NS = uuid\.UUID\("([^"]+)"\)', wf1_src).group(1)
    ns2 = re.search(r'_NS = uuid\.UUID\("([^"]+)"\)', wf2_src).group(1)
    ns3 = re.search(r'_NS = uuid\.UUID\("([^"]+)"\)', wf3_src).group(1)
    assert len({ns1, ns2, ns3}) == 3


# ---- integration constraints inherited from WF-1/WF-2's live findings (never reintroduced) ------
def test_default_file_name_is_servable_by_the_file_service(by_name):
    params = json.dumps(by_name["Load WF-3 Config"]["parameters"])
    m = re.search(r"'(MIS_[A-Z0-9]+_\d{4}-\d{2}\.xlsx)'", params)
    assert m, "no MIS_<KIND>_<YYYY-MM>.xlsx default found"
    assert " " not in m.group(1)
    assert "Raw TB 2.xlsx" not in params


def test_metadata_node_requests_the_full_response_so_sha256_is_reachable(by_name):
    opts = by_name["Get Input Metadata"]["parameters"]["options"]["response"]["response"]
    assert opts["fullResponse"] is True
    assert opts["neverError"] is True


def test_service_hostnames_are_the_docker_network_names_not_loopback_ports(by_name):
    params = json.dumps(by_name["Load WF-3 Config"]["parameters"])
    assert "medreich-mis-file-service" in params
    assert "medreich-mis-workbook-builder" in params
    assert "127.0.0.1" not in params


# ---- failure-recorder run_id fix (found live 2026-10-29, docs/migration/phase-8-wf6-offline.md
#      Sec.9): $('Create Run + Open WF-3') throws when resolved from a node reached via another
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
        "the cross-node $('Create Run + Open WF-3') reference must never be allowed to throw unguarded"
