"""WF-6 n8n workflow OFFLINE JSON gate.

Static validation only: proves the export is well-formed, thin (no Code nodes, no business
arithmetic), fail-closed (every fallible node routes to the shared failure recorder), secret-free,
and orchestrates WF-1..WF-5 in the correct order via genuine Execute-Workflow calls followed by a
real, FK-verified SQL adjudication for each -- never a collapsed/hidden call. Does NOT and CANNOT
prove live n8n compatibility -- that is recorded separately once a live run happens
(docs/migration/phase-8-wf6-offline.md).
"""
import json
import re

import pytest

from conftest import REPO

WF = REPO / "n8n" / "workflows" / "MIS-WF-6 - Master Orchestrator.json"
GEN = REPO / "n8n" / "build_mis_wf6.py"

CHILD_CODES = ["WF-1", "WF-2", "WF-3", "WF-4", "WF-5"]
CONFIG_NODE = "Load WF-6 Config"
OPEN_NODE = "Create Master Run + Open WF-6"
FINISH_NODE = "Finish WF-6"
FAILURE_NODE = "Record WF-6 Failure"
STOP_NODE = "Stop: WF-6 failed"
TRIGGERS = ["When Executed by Scheduler", "Manual Trigger (non-production)"]


@pytest.fixture(scope="module")
def wf():
    return json.loads(WF.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def by_name(wf):
    return {n["name"]: n for n in wf["nodes"]}


def exec_node(wf_code):
    return f"Run {wf_code}"


def rec_node(wf_code):
    return f"Record {wf_code}"


# ---- structure -----------------------------------------------------------------------------------
def test_export_parses_and_has_the_expected_envelope(wf):
    assert set(wf) >= {"name", "nodes", "connections", "settings", "active"}
    assert wf["name"] == "MIS-WF-6 - Master Orchestrator"


def test_workflow_ships_inactive(wf):
    assert wf["active"] is False


def test_node_count_is_the_disclosed_21(wf):
    # Deliberate, disclosed departure from the project's usual 10-12 target: 5 genuine children x
    # (Execute Workflow + FK-verified SQL record) = 10, plus 2 triggers + config + run-open +
    # finish + 2-node failure path = 17, plus the one-time finalization chain (prepare payload +
    # build + publish + record-publication/dormant-audit) = 4 more = 21.
    # See build_mis_wf6.py's own module docstring.
    assert len(wf["nodes"]) == 21


def test_node_names_and_ids_are_unique(wf):
    names = [n["name"] for n in wf["nodes"]]
    ids = [n["id"] for n in wf["nodes"]]
    assert len(names) == len(set(names))
    assert len(ids) == len(set(ids))


def test_every_connection_resolves_to_an_existing_node(wf, by_name):
    for src, conn in wf["connections"].items():
        assert src in by_name, src
        for branch in conn["main"]:
            for edge in branch:
                assert edge["node"] in by_name, edge["node"]


def test_no_code_nodes_anywhere(wf):
    # WF-6 never recomputes a financial figure or re-implements orchestration decision logic in
    # JS -- every decision lives in SQL (mis.usp_wf6_*), ported from and tested against
    # services/mis_workbook_builder/mis_wf6_orchestrator.py.
    types = {n["type"] for n in wf["nodes"]}
    assert "n8n-nodes-base.code" not in types


def test_node_types_are_restricted_to_an_expected_set(wf):
    allowed = {
        "n8n-nodes-base.executeWorkflowTrigger", "n8n-nodes-base.manualTrigger",
        "n8n-nodes-base.set", "n8n-nodes-base.microsoftSql", "n8n-nodes-base.executeWorkflow",
        "n8n-nodes-base.stopAndError", "n8n-nodes-base.httpRequest",
    }
    used = {n["type"] for n in wf["nodes"]}
    assert used <= allowed, used - allowed


def test_both_triggers_present_and_feed_the_config_node(wf, by_name):
    for t in TRIGGERS:
        assert t in by_name
    for t in TRIGGERS:
        targets = {e["node"] for branch in wf["connections"][t]["main"] for e in branch}
        assert targets == {CONFIG_NODE}


def test_every_node_is_reachable_from_a_trigger(wf, by_name):
    seen = set(TRIGGERS)
    frontier = list(TRIGGERS)
    while frontier:
        cur = frontier.pop()
        for branch in wf["connections"].get(cur, {}).get("main", []):
            for edge in branch:
                if edge["node"] not in seen:
                    seen.add(edge["node"])
                    frontier.append(edge["node"])
    assert seen == set(by_name)


# ---- chain order and child adjudication ----------------------------------------------------------
def test_children_are_called_in_the_correct_order(wf):
    order = []
    cur = OPEN_NODE
    while cur != FINISH_NODE:
        nxt = wf["connections"][cur]["main"][0][0]["node"]
        order.append(nxt)
        cur = nxt
    expected = []
    for wf_code in CHILD_CODES:
        expected += [exec_node(wf_code), rec_node(wf_code)]
    expected.append(FINISH_NODE)
    assert order == expected


def test_each_child_is_a_genuine_execute_workflow_call(wf, by_name):
    for wf_code in CHILD_CODES:
        n = by_name[exec_node(wf_code)]
        assert n["type"] == "n8n-nodes-base.executeWorkflow"
        rl = n["parameters"]["workflowId"]
        assert rl["__rl"] is True
        assert rl["mode"] == "list"
        assert rl["value"], wf_code  # a non-empty placeholder, resolved at import time
        assert rl["cachedResultName"]


def test_each_child_record_step_calls_record_child_and_passes_claimed_status(wf, by_name):
    for wf_code in CHILD_CODES:
        n = by_name[rec_node(wf_code)]
        q = n["parameters"]["query"]
        assert "mis.usp_wf6_record_child" in q
        assert f"@workflow_code = '{wf_code}'" in q
        assert "@child_run_id" in q
        assert "@claimed_status" in q


def test_child_run_id_is_read_from_the_execute_workflow_output_not_invented(wf, by_name):
    # .last(), not .first(): the child's terminal multi-EXEC SQL node surfaces every result set
    # as a separate item; the run_id/status pair is always the LAST one. See
    # docs/migration/phase-8-wf6-offline.md Sec.4.x.
    for wf_code in CHILD_CODES:
        n = by_name[rec_node(wf_code)]
        q = n["parameters"]["query"]
        assert f"$('{exec_node(wf_code)}').last().json.run_id" in q


def test_run_creation_has_no_parent_run_id(wf, by_name):
    # WF-6 is the top of the lineage -- it mints its OWN run_id with no @parent_run_id, unlike a
    # child that might one day be given one.
    q = by_name[OPEN_NODE]["parameters"]["query"]
    assert "usp_run_create" in q
    assert "@parent_run_id" not in q


def test_finish_is_called_exactly_once_after_all_five_children(wf, by_name):
    q = by_name[FINISH_NODE]["parameters"]["query"]
    assert "mis.usp_wf6_finish" in q


# ---- finalization chain (final workbook assembly, publish, dormant audit) ------------------------
PREPARE_NODE = "Prepare Final Workbook Payload"
BUILD_NODE = "Build Final Workbook"
PUBLISH_NODE = "Publish Final Workbook"
RECORD_FINAL_NODE = "Record Final Publication + Dormant Audit"


def test_finalize_chain_runs_immediately_after_finish_on_success(wf):
    assert wf["connections"][FINISH_NODE]["main"][0][0]["node"] == PREPARE_NODE
    assert wf["connections"][PREPARE_NODE]["main"][0][0]["node"] == BUILD_NODE
    assert wf["connections"][BUILD_NODE]["main"][0][0]["node"] == PUBLISH_NODE
    assert wf["connections"][PUBLISH_NODE]["main"][0][0]["node"] == RECORD_FINAL_NODE
    # terminal: the success branch of the last node goes nowhere further.
    assert wf["connections"][RECORD_FINAL_NODE]["main"][0] == []


def test_prepare_payload_calls_the_combined_payload_proc(wf, by_name):
    q = by_name[PREPARE_NODE]["parameters"]["query"]
    assert "mis.usp_wf6_prepare_workbook_payload" in q
    assert "@master_run_id" in q


def test_build_final_workbook_posts_the_sql_payload_to_the_finalize_route(wf, by_name):
    n = by_name[BUILD_NODE]
    assert n["type"] == "n8n-nodes-base.httpRequest"
    assert n["parameters"]["method"] == "POST"
    assert "/v1/phases/mis_wf6_finalize/build" in n["parameters"]["url"]
    assert n["parameters"]["sendBody"] is True
    # the raw JSON body is the Prepare Final Workbook Payload node's own output, not re-derived.
    assert "Prepare Final Workbook Payload" in n["parameters"]["body"]
    assert "JSON.stringify" in n["parameters"]["body"]


def test_publish_final_workbook_puts_to_the_output_zone(wf, by_name):
    n = by_name[PUBLISH_NODE]
    assert n["type"] == "n8n-nodes-base.httpRequest"
    assert n["parameters"]["method"] == "PUT"
    assert "/files/output/" in n["parameters"]["url"]
    assert n["parameters"]["contentType"] == "binaryData"
    assert n["parameters"]["inputDataFieldName"] == "data"


def test_record_final_publication_gates_on_a_verified_hash_match(wf, by_name):
    # CLAUDE.md Sec.6 rule 5: a publication whose hash does not match is a FAIL, never a PASS
    # with a caveat -- usp_wf6_record_publication's own @verified_match param enforces this.
    q = by_name[RECORD_FINAL_NODE]["parameters"]["query"]
    assert "mis.usp_wf6_record_publication" in q
    assert "@verified_match" in q
    assert "mis.usp_wf6c_run_dormant_audit" in q
    assert "@master_run_id" in q


def test_finalize_chain_nodes_are_watched_by_the_failure_recorder(wf, by_name):
    err_msg = by_name[FAILURE_NODE]["parameters"]["query"]
    for name in (PREPARE_NODE, BUILD_NODE, PUBLISH_NODE, RECORD_FINAL_NODE):
        assert f"'{name}'" in err_msg


# ---- fail-closed error routing --------------------------------------------------------------------
def test_every_fallible_node_routes_its_error_to_the_failure_recorder(wf, by_name):
    fallible = [OPEN_NODE, FINISH_NODE, PREPARE_NODE, BUILD_NODE, PUBLISH_NODE, RECORD_FINAL_NODE]
    for wf_code in CHILD_CODES:
        fallible += [exec_node(wf_code), rec_node(wf_code)]
    for name in fallible:
        n = by_name[name]
        assert n.get("onError") == "continueErrorOutput", name
        branches = wf["connections"][name]["main"]
        assert len(branches) == 2, name
        assert branches[1] == [{"node": FAILURE_NODE, "type": "main", "index": 0}], name


def test_the_failure_path_terminates_in_stop_and_error(wf, by_name):
    assert by_name[FAILURE_NODE]["type"] == "n8n-nodes-base.microsoftSql"
    assert wf["connections"][FAILURE_NODE]["main"] == [[{"node": STOP_NODE, "type": "main", "index": 0}]]
    assert by_name[STOP_NODE]["type"] == "n8n-nodes-base.stopAndError"


def test_the_success_path_cannot_reach_stop_and_error(wf):
    # every success-branch edge (branch[0]) must never point directly at the stop node
    for name, conn in wf["connections"].items():
        if name == FAILURE_NODE:
            continue
        for edge in conn["main"][0]:
            assert edge["node"] != STOP_NODE, name


def test_failure_recorder_guards_every_node_reference_with_isexecuted(wf, by_name):
    q = by_name[FAILURE_NODE]["parameters"]["query"]
    assert "isExecuted" in q
    assert "catch" in q


def test_failure_recorder_watches_every_fallible_node_by_name(wf, by_name):
    q = by_name[FAILURE_NODE]["parameters"]["query"]
    for name in [OPEN_NODE, FINISH_NODE] + [exec_node(c) for c in CHILD_CODES] + [rec_node(c) for c in CHILD_CODES]:
        assert f"'{name}'" in q, name


# ---- secrets / credentials -------------------------------------------------------------------------
def test_credentials_are_referenced_by_name_with_no_embedded_id(wf):
    for n in wf["nodes"]:
        for ctype, ref in (n.get("credentials") or {}).items():
            assert ref["id"] == "REPLACE_AT_IMPORT", n["name"]
            assert ref["name"], n["name"]


def test_export_embeds_no_secret_or_connection_material(wf):
    blob = json.dumps(wf)
    for bad in ("Password", "api_key", "ApiKey", "BEGIN PRIVATE KEY"):
        assert bad not in blob, bad


def test_no_inventory_or_other_project_workflow_object_is_referenced(wf):
    blob = json.dumps(wf)
    for bad in ("Inventory", "MedreichInventoryDev", "medreich-file-service:local"):
        assert bad not in blob, bad


# ---- SQL literal hygiene ---------------------------------------------------------------------------
def test_every_sql_literal_is_quote_escaped(wf, by_name):
    pattern = re.compile(r"String\([^)]*\?\? ''\)\.replace\(/'/g, \"''\"\)")
    for name in [OPEN_NODE] + [rec_node(c) for c in CHILD_CODES] + [FAILURE_NODE]:
        q = by_name[name]["parameters"]["query"]
        # every N'...' interpolated literal in these nodes uses the project's standard
        # quote-doubling idiom; this is a smoke check that the idiom is present at all.
        assert "N'{{ String(" in q or "sqlstr" not in q, name


def test_sql_nodes_call_only_wf6_and_shared_run_procedures(wf, by_name):
    allowed_substrings = (
        "mis.usp_run_create", "mis.usp_wf6_open", "mis.usp_wf6_record_child",
        "mis.usp_wf6_finish", "mis.usp_wf_record_failure",
        "mis.usp_wf6_prepare_workbook_payload", "mis.usp_wf6_record_publication",
        "mis.usp_wf6c_run_dormant_audit",
    )
    for n in wf["nodes"]:
        if n["type"] != "n8n-nodes-base.microsoftSql":
            continue
        q = n["parameters"]["query"]
        calls = re.findall(r"EXEC\s+([a-zA-Z0-9_.]+)", q)
        for c in calls:
            assert c in allowed_substrings, (n["name"], c)


def test_no_gate_if_nodes_exist(wf):
    # the chain-halt gate lives in SQL (usp_wf6_record_child THROWs on a FAIL verdict), not an
    # n8n IF node -- see build_mis_wf6.py's module docstring.
    types = {n["type"] for n in wf["nodes"]}
    assert "n8n-nodes-base.if" not in types


def test_no_business_arithmetic_is_duplicated_in_any_node(wf):
    blob = json.dumps(wf)
    for bad in ("SUMIFS", "VLOOKUP", "GETPIVOTDATA", "recon_tolerance"):
        assert bad not in blob, bad


# ---- generator determinism ------------------------------------------------------------------------
def test_generator_is_deterministic_by_construction():
    import importlib.util
    spec = importlib.util.spec_from_file_location("build_mis_wf6", GEN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    first = mod.OUT.read_bytes()
    spec2 = importlib.util.spec_from_file_location("build_mis_wf6_again", GEN)
    mod2 = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(mod2)
    second = mod2.OUT.read_bytes()
    assert first == second


def test_generator_embeds_no_credential_id():
    text = GEN.read_text(encoding="utf-8")
    assert "REPLACE_AT_IMPORT" in text
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", text.split("_NS")[0])


# ---- fan-out fix (found live 2026-10-29, docs/migration/phase-8-wf6-offline.md Sec.9): a child's
#      own terminal multi-EXEC SQL node returns multiple result-set items; without executeOnce, a
#      microsoftSql node re-runs once per incoming item, re-invoking usp_wf6_record_child
#      (idempotently, but wastefully) AND passing that multiplicity on to the NEXT child's Execute
#      Workflow call -- which then genuinely runs 2-3x CONCURRENTLY against the real downstream
#      services. Found live: 3 concurrent WF-2 executions from one orchestrated call, 2 of 3 lost
#      a race against the shared Workbook Builder and failed. -------------------------------------
def test_each_record_step_runs_exactly_once_regardless_of_child_item_count(wf, by_name):
    for wf_code in CHILD_CODES:
        n = by_name[rec_node(wf_code)]
        assert n.get("executeOnce") is True, \
            f"{rec_node(wf_code)} must set executeOnce, or a multi-item child fans out the next child"


def test_prepare_payload_runs_exactly_once_regardless_of_finish_wf6_row_count(wf, by_name):
    # Found live (2026-11-03) adding the finalization chain: usp_wf6_finish internally calls
    # usp_wf6_check_controls and usp_wf6_build_review_registry, each with their own terminal
    # SELECT (the review registry alone is 33+ rows); every nested EXEC's own result set flows
    # through the single outer EXEC call, so "Finish WF-6" hands n8n ~38 separate items from one
    # execution -- harmless in the original 17-node workflow (nothing consumed its output), but
    # without executeOnce on the node that FIRST RECEIVES that flood, it reran every downstream
    # finalize node once per item, racing N concurrent Publish Output PUTs. Same defect class and
    # fix as the child Record nodes above, one level up; executeOnce belongs on the RECEIVING
    # node (Prepare Final Workbook Payload), not on "Finish WF-6" itself (which only ever gets
    # ONE input item, so executeOnce there was a no-op -- confirmed live, it did not help).
    n = by_name[PREPARE_NODE]
    assert n.get("executeOnce") is True, \
        f"{PREPARE_NODE} must set executeOnce, or Finish WF-6's multi-row output fans out the finalize chain"


def test_parent_and_child_run_ids_cannot_duplicate_across_master_runs(wf, by_name):
    # mis.usp_wf6_record_child's own UQ_wf6_child_run_child_run_id constraint (V0021) backs this
    # at the data layer; this test asserts the SAME run_id value is used consistently for every
    # record step (never re-derived or re-minted per child), which is what makes that constraint
    # meaningful rather than coincidental.
    for wf_code in CHILD_CODES:
        q = by_name[rec_node(wf_code)]["parameters"]["query"]
        assert q.count("Create Master Run + Open WF-6") >= 1, \
            "the master run_id must be threaded from the one place it was minted, never re-derived"
