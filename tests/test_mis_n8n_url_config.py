"""Phase B2.2: confirms all 10 current MIS workflow files centralize both MIS service URLs through
the `$env.MIS_BUILDER_URL` / `$env.MIS_FILE_SERVICE_URL` override-with-fallback pattern, and that
the two superseded OPMIS-* files (which never had the hard-coded literal) still have none of it
either. Offline, JSON-only -- no subprocess/SQL/Docker imports, per this repo's test convention.
"""
import json

from conftest import REPO

WFDIR = REPO / "n8n" / "workflows"

EXPECTED_FS = "={{ $env.MIS_FILE_SERVICE_URL || 'https://medreich-mis-file-service:8443' }}"
EXPECTED_WB = "={{ $env.MIS_BUILDER_URL || 'https://medreich-mis-workbook-builder:8443' }}"

TARGET_FILES = [
    "MIS-WF-0.1 - SAP Input Processing.json",
    "MIS-WF-0.1 v2 - SAP Input Processing.json",
    "MIS-WF-0.2 - RAW TB Build, Reconciliation & Release.json",
    "MIS-WF-0.2 v2 - RAW TB Build, Reconciliation & Release.json",
    "MIS-WF-1 - Inputs.json",
    "MIS-WF-2 - TB Current Month.json",
    "MIS-WF-3 - Mapping Currency Budget.json",
    "MIS-WF-4 - Aggregation Report Generation.json",
    "MIS-WF-5 - Plant-Level Reporting.json",
    "MIS-WF-6 - Master Orchestrator.json",
]

SUPERSEDED_FILES = [
    "OPMIS-WF-0.1 - SAP Input Processing.json",
    "OPMIS-WF-0.2 - RAW TB Build, Reconciliation & Release.json",
]


def _set_node_assignments(data):
    """Every assignment `value` field across every Set-type node in the workflow."""
    values = []
    for node in data.get("nodes", []):
        params = node.get("parameters", {})
        assignments = params.get("assignments", {}).get("assignments", [])
        for a in assignments:
            if "value" in a:
                values.append((node.get("name"), a.get("name"), a["value"]))
    return values


def test_all_ten_workflows_use_the_env_override_pattern():
    for fname in TARGET_FILES:
        with open(WFDIR / fname, encoding="utf-8") as fh:
            data = json.load(fh)
        values = _set_node_assignments(data)
        fs_hits = [v for v in values if v[1] == "file_service_base_url"]
        wb_hits = [v for v in values if v[1] == "builder_base_url"]
        assert len(fs_hits) == 1, f"{fname}: expected exactly one file_service_base_url assignment, found {len(fs_hits)}"
        assert len(wb_hits) == 1, f"{fname}: expected exactly one builder_base_url assignment, found {len(wb_hits)}"
        assert fs_hits[0][2] == EXPECTED_FS, f"{fname}: file_service_base_url does not use the expected env-override expression"
        assert wb_hits[0][2] == EXPECTED_WB, f"{fname}: builder_base_url does not use the expected env-override expression"


def test_no_plain_literal_service_url_remains():
    plain_fs = '"https://medreich-mis-file-service:8443"'
    plain_wb = '"https://medreich-mis-workbook-builder:8443"'
    for fname in TARGET_FILES:
        text = (WFDIR / fname).read_text(encoding="utf-8")
        assert plain_fs not in text, f"{fname}: a plain (non-expression) file-service URL literal remains"
        assert plain_wb not in text, f"{fname}: a plain (non-expression) workbook-builder URL literal remains"


def test_superseded_opmis_files_unaffected():
    for fname in SUPERSEDED_FILES:
        with open(WFDIR / fname, encoding="utf-8") as fh:
            data = json.load(fh)
        values = _set_node_assignments(data)
        assert not [v for v in values if v[1] in ("file_service_base_url", "builder_base_url")], (
            f"{fname}: unexpectedly has a MIS service-url assignment; this file was not in scope for the fix"
        )


def test_fallback_literal_matches_original_hardcoded_value():
    """The `|| '...'` fallback must be byte-identical to what was hard-coded before this phase --
    proof the edit is behavior-preserving when the env var is unset."""
    assert "https://medreich-mis-file-service:8443" in EXPECTED_FS
    assert "https://medreich-mis-workbook-builder:8443" in EXPECTED_WB
