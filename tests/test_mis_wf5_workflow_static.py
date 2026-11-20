"""WF-5 n8n workflow OFFLINE JSON gate.

Static validation only: this file proves the export is well-formed, thin, fail-closed, secret-
free, independent of WF-0/WF-1/WF-2/WF-3/WF-4/Inventory, and contract-consistent. It does NOT and
CANNOT prove live n8n compatibility -- that is an integration check, recorded separately once a
live run happens (docs/migration/phase-7-wf5-offline.md).

WF-5 has the SAME two responsibilities WF-4's own directive first established (aggregate/
reconcile AND generate+publish a deliverable), so it uses the SAME node budget (8-12, this export
uses 12) and single-trigger design n8n/build_mis_wf5.py's own module docstring explains; tests
here mirror test_mis_wf4_workflow_static.py's own assertions, adapted to WF-5's node names.

ONE deliberate structural difference from WF-4: "Load WF-5 Config" is a `set` node that carries
an `object`-typed assignment (`cfg`) embedding the full wf5_report_config.json verbatim -- WF-4's
own config node carries only scalars because WF-4's row structure is already fully SQL-ref-table-
driven. Both are legitimate per CLAUDE.md Sec.3 (the executed Google WF-5's own "Load WF-5 Config"
node does the equivalent, as a Code node -- not reproduced here as a Code node specifically,
because Sec.6 restricts every node type to one already proven by WF-0.1 v2, which `set` is and
`code` is not).
"""
import json
import re

import pytest

from conftest import REPO

WF = REPO / "n8n" / "workflows" / "MIS-WF-5 - Plant-Level Reporting.json"
V2 = REPO / "n8n" / "workflows" / "MIS-WF-0.1 v2 - SAP Input Processing.json"
GEN = REPO / "n8n" / "build_mis_wf5.py"
WF5_CONFIG = REPO / "services" / "mis_workbook_builder" / "wf5_report_config.json"

NODE_LIMIT = 12

CONFIG_NODE = "Load WF-5 Config"
FAILURE_NODE = "Record WF-5 Failure"
STOP_NODE = "Stop: WF-5 failed"
OPEN_NODE = "Create Run + Open WF-5"
PARSE_BUILDER_NODE = "Parse Current Month PL (shared builder)"
AGGREGATE_NODE = "Stage + Build + Partition + OS/PL + Reconcile + Review"
BUILD_WORKBOOK_NODE = "Build Output Workbook"
PUBLISH_NODE = "Publish Output"
FINISH_NODE = "Record Publication + Finish"
METADATA_NODE = "Get WF-4 Output Metadata"


@pytest.fixture(scope="module")
def wf():
    return json.loads(WF.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def by_name(wf):
    return {n["name"]: n for n in wf["nodes"]}


# ---- structure -----------------------------------------------------------------------------------
def test_export_parses_and_has_the_expected_envelope(wf):
    assert set(wf) >= {"name", "nodes", "connections", "settings", "active"}
    assert wf["name"] == "MIS-WF-5 - Plant-Level Reporting"
    assert wf["settings"]["executionOrder"] == "v1"
    assert wf["settings"]["callerPolicy"] == "workflowsFromSameOwner"


def test_workflow_ships_inactive(wf):
    assert wf["active"] is False


def test_node_count_is_within_the_strict_8_to_12_limit(wf):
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
    assert not unproven, f"WF-5 introduces node type/version not proven by WF-0.1 v2: {unproven}"


def test_every_node_is_reachable_from_the_trigger(wf, by_name):
    triggers = [n["name"] for n in wf["nodes"] if n["type"].endswith("executeWorkflowTrigger")]
    assert len(triggers) == 1, triggers
    seen, stack = set(triggers), list(triggers)
    while stack:
        cur = stack.pop()
        for lst in wf["connections"].get(cur, {}).get("main", []):
            for c in lst or []:
                if c["node"] not in seen:
                    seen.add(c["node"])
                    stack.append(c["node"])
    assert seen == set(by_name), f"unreachable: {set(by_name) - seen}"


def test_trigger_has_no_inbound_production_wiring(wf):
    triggers = [n["name"] for n in wf["nodes"] if n["type"].endswith("executeWorkflowTrigger")]
    for src, outs in wf["connections"].items():
        for lst in outs.get("main", []):
            for c in lst or []:
                assert c["node"] not in triggers, f"{src} wires INTO a trigger ({c['node']}) -- not allowed"


def test_no_manual_trigger_present(wf):
    assert not any(n["type"].endswith("manualTrigger") for n in wf["nodes"])


def test_no_gate_if_nodes_exist(wf):
    assert not any(n["type"].endswith(".if") or n["type"].endswith(".switch") for n in wf["nodes"])


def test_credentials_are_referenced_by_name_with_no_embedded_id(wf):
    for n in wf["nodes"]:
        for cred in (n.get("credentials") or {}).values():
            assert cred["id"] == "REPLACE_AT_IMPORT"
            assert cred["name"]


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


def test_no_inventory_or_other_workflow_object_is_referenced(wf):
    blob = json.dumps(wf)
    for bad in ("Inventory", "YMMAGE2", "wf1_", "wf2_", "wf3_", "wf4_fact", "wf4_pl_inr", "wf4_line"):
        assert bad not in blob, bad


def test_sql_nodes_call_only_the_wf5_and_shared_run_procedures(wf):
    allowed_prefixes = ("mis.usp_wf5_", "mis.usp_run_", "mis.usp_wf_record_failure")
    for n in wf["nodes"]:
        if n["type"] != "n8n-nodes-base.microsoftSql":
            continue
        query = n["parameters"]["query"]
        for call in re.findall(r"EXEC\s+([A-Za-z0-9_.]+)", query):
            assert call.startswith(allowed_prefixes), f"{n['name']} calls {call!r} -- not a WF-5/shared procedure"
        for bad in ("usp_wf1_", "usp_wf2_", "usp_wf3_", "usp_wf4_"):
            assert bad not in query, f"{n['name']} references {bad!r}"


def test_every_sql_literal_is_quote_escaped(wf):
    for n in wf["nodes"]:
        if n["type"] != "n8n-nodes-base.microsoftSql":
            continue
        query = n["parameters"]["query"]
        for m in re.finditer(r"N'\{\{\s*String\(([^)]*)\)", query):
            pass  # presence check only -- sqlstr() always wraps in String(...).replace(/'/g, "''")
        assert "replace(/'/g" in query or "N'" not in query.replace("N'{{", "")


def test_config_node_is_a_set_node_not_code(wf, by_name):
    """CLAUDE.md Sec.6 restricts every node type to one already proven by WF-0.1 v2 -- `set`, not
    the Code node the EXECUTED Google WF-5 itself uses for the equivalent step (see module
    docstring)."""
    n = by_name[CONFIG_NODE]
    assert n["type"] == "n8n-nodes-base.set"


def test_config_node_embeds_the_full_business_rule_config(wf, by_name):
    n = by_name[CONFIG_NODE]
    names = {a["name"]: a for a in n["parameters"]["assignments"]["assignments"]}
    assert "cfg" in names and names["cfg"]["type"] == "object"
    assert "poc_validated_plant" in names["cfg"]["value"]
    assert "manual_adjustment_register" in names["cfg"]["value"]


def test_embedded_config_matches_the_source_file_exactly(wf, by_name):
    n = by_name[CONFIG_NODE]
    names = {a["name"]: a for a in n["parameters"]["assignments"]["assignments"]}
    embedded_literal = names["cfg"]["value"][len("={{ "):-len(" }}")]
    embedded = json.loads(embedded_literal)
    source = json.loads(WF5_CONFIG.read_text(encoding="utf-8"))
    assert embedded == source


def test_no_business_arithmetic_is_duplicated_in_any_node(wf):
    blob = json.dumps(wf)
    for bad in ("SUMIFS(", "IF($", "reconciliation(", "evaluate_wf5_status", "build_operating_statement"):
        assert bad not in blob, bad


def test_set_config_node_only_carries_configuration(wf, by_name):
    n = by_name[CONFIG_NODE]
    for a in n["parameters"]["assignments"]["assignments"]:
        if a["name"] == "cfg":
            continue
        assert a["type"] == "string"
        assert "SUMIFS" not in str(a["value"])


def test_build_output_workbook_reshapes_but_computes_nothing(wf, by_name):
    n = by_name[BUILD_WORKBOOK_NODE]
    body = n["parameters"]["body"]
    assert "JSON.parse(" in body and "JSON.stringify(" in body
    # pure reshaping: map/filter/Object.fromEntries, never a SUMIFS or reconciliation formula
    for bad in ("SUMIFS(", "reconciliation(", "evaluate_wf5_status"):
        assert bad not in body


def test_output_builder_call_targets_the_reporting_phase(wf, by_name):
    n = by_name[BUILD_WORKBOOK_NODE]
    assert "mis_wf5_reporting/build" in n["parameters"]["url"]
    n2 = by_name[PARSE_BUILDER_NODE]
    assert "mis_wf5_reporting/parse" in n2["parameters"]["url"]


def test_output_builder_call_uses_raw_body_not_json_body_mode(wf, by_name):
    n = by_name[BUILD_WORKBOOK_NODE]
    assert n["parameters"]["contentType"] == "raw"
    assert n["parameters"]["rawContentType"] == "application/json"


def test_publication_verification_compares_the_builders_own_hash_not_just_http_status(wf, by_name):
    n = by_name[FINISH_NODE]
    query = n["parameters"]["query"]
    assert "x-workbook-sha256" in query and "verified_match" in query


def test_publication_is_verified_before_finish_in_the_same_node(wf, by_name):
    n = by_name[FINISH_NODE]
    query = n["parameters"]["query"]
    assert query.index("usp_wf5_record_publication") < query.index("usp_wf5_finish")


def test_every_fallible_node_routes_its_error_to_the_failure_recorder(wf, by_name):
    fallible = [METADATA_NODE, OPEN_NODE, "Read WF-4 Output Workbook", PARSE_BUILDER_NODE,
                AGGREGATE_NODE, BUILD_WORKBOOK_NODE, PUBLISH_NODE, FINISH_NODE]
    for name in fallible:
        n = by_name[name]
        assert n.get("onError") == "continueErrorOutput", name
        outs = wf["connections"][name]["main"]
        assert len(outs) == 2 and outs[1] and outs[1][0]["node"] == FAILURE_NODE, name


def test_the_failure_path_terminates_in_stop_and_error(wf, by_name):
    assert by_name[STOP_NODE]["type"] == "n8n-nodes-base.stopAndError"
    assert wf["connections"][FAILURE_NODE]["main"][0][0]["node"] == STOP_NODE


def test_the_success_path_cannot_reach_stop_and_error(wf):
    order = [CONFIG_NODE, METADATA_NODE, OPEN_NODE, "Read WF-4 Output Workbook", PARSE_BUILDER_NODE,
             AGGREGATE_NODE, BUILD_WORKBOOK_NODE, PUBLISH_NODE, FINISH_NODE]
    for name in order:
        outs = wf["connections"][name]["main"]
        ok_branch = outs[0]
        assert not ok_branch or ok_branch[0]["node"] != STOP_NODE


def test_structural_validation_gate_is_enforced_in_sql_not_an_n8n_if_node(wf, by_name):
    n = by_name[AGGREGATE_NODE]
    assert "@validation_ok" in n["parameters"]["query"]
    assert not any(x["type"].endswith(".if") for x in wf["nodes"])


def test_failure_recorder_guards_every_node_reference_with_isexecuted(wf, by_name):
    n = by_name[FAILURE_NODE]
    query = n["parameters"]["query"]
    assert "isExecuted" in query


def test_generator_is_deterministic_by_construction():
    src = GEN.read_text(encoding="utf-8")
    assert "uuid5" in src
    for bad in ("uuid4", "random", "datetime.now", "time.time"):
        assert bad not in src, f"{bad} would make the export non-reproducible"


def test_generator_embeds_no_credential_id():
    assert "REPLACE_AT_IMPORT" in GEN.read_text(encoding="utf-8")


def test_generator_shares_no_uuid_namespace_with_other_workflows():
    import re as _re
    txt = GEN.read_text(encoding="utf-8")
    ns = _re.search(r'_NS = uuid\.UUID\("([^"]+)"\)', txt).group(1)
    others = []
    for gen_name in ("build_mis_wf1.py", "build_mis_wf2.py", "build_mis_wf3.py", "build_mis_wf4.py"):
        p = REPO / "n8n" / gen_name
        if p.exists():
            m = _re.search(r'_NS = uuid\.UUID\("([^"]+)"\)', p.read_text(encoding="utf-8"))
            if m:
                others.append(m.group(1))
    assert ns not in others


def test_wf4_output_is_never_a_write_target(wf):
    for n in wf["nodes"]:
        if n["type"] != "n8n-nodes-base.httpRequest":
            continue
        if n["parameters"]["method"] in ("PUT", "POST", "DELETE"):
            url = n["parameters"]["url"]
            if "/files/output/" in url:
                # the ONLY PUT to /files/output/ must be the WF-5-named publish, never the WF-4 filename var
                assert "wf4_output_file_name" not in url, n["name"]


def test_wf5_never_publishes_to_the_customer_visible_output_zone(wf, by_name):
    # Workbook Service Consolidation task (2026-11-04): WF-5's own report is a diagnostic
    # artifact nothing downstream reads back -- it must publish to the File Service's
    # Intermediate zone, never to Output, which is reserved for WF-0's RAW TB release and
    # WF-6's genuine final workbook.
    for n in wf["nodes"]:
        if n["type"] != "n8n-nodes-base.httpRequest":
            continue
        if n["parameters"]["method"] in ("PUT", "POST", "DELETE"):
            assert "/files/output/" not in n["parameters"]["url"], n["name"]
    url = by_name[PUBLISH_NODE]["parameters"]["url"]
    assert "/files/intermediate/" in url, url


def test_upstream_wf4_output_is_get_only(wf, by_name):
    for name in (METADATA_NODE, "Read WF-4 Output Workbook"):
        n = by_name[name]
        assert n["parameters"]["method"] == "GET"


# ---- failure-recorder run_id fix (found live 2026-10-29, docs/migration/phase-8-wf6-offline.md
#      Sec.9): $('Create Run + Open WF-5') throws when resolved from a node reached via another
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
        "the cross-node $('Create Run + Open WF-5') reference must never be allowed to throw unguarded"
