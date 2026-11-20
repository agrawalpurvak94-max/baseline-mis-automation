"""Offline tests of the live n8n driver for the MIS workflows (tests/live_n8n/mis_wf0_live.py): credential binding, sub-workflow id binding, the temporary harness
touches only MIS objects, no secret is embedded, and only MIS names can be created/updated."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests", "live_n8n"))
sys.path.insert(0, os.path.join(ROOT, "n8n"))
import build_mis_wf0 as gen   # noqa: E402
import mis_wf0_live as live   # noqa: E402

IDS = {"Medreich MIS — Dev": "SQLID", "Medreich MIS File Service API Key": "FSID", "Medreich MIS Workbook Builder API Key": "WBID", "MIS-WF-0.1": "WF01ID"}


def test_bind_sets_every_credential_and_the_subworkflow_id():
    for name in (gen.WF01, gen.WF02):
        body = live.bind(json.loads(gen.build_all()[name + ".json"]), IDS)
        assert set(body) == {"name", "nodes", "connections", "settings"} and body["name"] == name
        for n in body["nodes"]:
            for ref in (n.get("credentials") or {}).values():
                assert ref["id"] == IDS[ref["name"]]
            if n["type"] == "n8n-nodes-base.executeWorkflow":
                assert n["parameters"]["workflowId"]["value"] == "WF01ID"
        assert "REPLACE_AT_IMPORT" not in json.dumps(body) and "REPLACE_WITH" not in json.dumps(body)
        assert body["settings"]["saveDataSuccessExecution"] == "all"


def test_harness_is_mis_only_and_routes_by_workflow():
    h = live.harness("A", "B", "mis-live-x")
    assert h["name"].startswith("MIS-TEST-Harness")
    ex = {n["name"]: n["parameters"]["workflowId"]["value"] for n in h["nodes"] if n["type"] == "n8n-nodes-base.executeWorkflow"}
    assert ex == {"Run MIS-WF-0.1": "A", "Run MIS-WF-0.2": "B"}
    sets = [n for n in h["nodes"] if n["type"] == "n8n-nodes-base.set"][0]
    assert [a["name"] for a in sets["parameters"]["assignments"]["assignments"]] == ["period", "mode", "data_classification", "submission_label"]


def test_tool_never_embeds_or_prints_keys():
    src = open(os.path.join(ROOT, "tests", "live_n8n", "mis_wf0_live.py"), encoding="utf-8").read()
    assert "print(key" not in src and "del key" in src
    assert set(live.CREDS) == set(live.HOSTS) and all(h.startswith("medreich-mis-") for h in live.HOSTS.values())
    assert "refusing to update" in src                                           # update only touches the recorded MIS workflow ids, verified by name
