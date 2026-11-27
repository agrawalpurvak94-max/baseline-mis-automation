"""Phase B2.2: confirms the MIS workflow files centralize both MIS service URLs through the
`$env.MIS_BUILDER_URL` / `$env.MIS_FILE_SERVICE_URL` override-with-fallback pattern, and that the
two superseded OPMIS-* files (which never had the hard-coded literal) still have none of it either.

2026-11-27 (narrowed further, not weakened): ALL of the LIVE files (v2 WF-0.1/WF-0.2 + WF-1..WF-6)
are now a disclosed exception. The shared n8n instance's own `$env`-access guard (n8n's
`N8N_BLOCK_ENV_ACCESS_IN_NODE`, default-on in the version actually running) throws
`NodeOperationError: access to env vars denied` on ANY `$env` read -- including one guarded by
`||`, since the guard fires before the fallback is ever reached -- which made every v2 WF-0
submission fail at its own Config node, and would fail WF-1..WF-6 identically the moment any of
them actually imports/activates against this same shared instance. Changing that shared instance's
env was explicitly ruled out (it also serves Inventory Automation and an unrelated Expense-platform
project on the same n8n container; see n8n/build_mis_wf0_v2.py's own note). Fixed MIS-side only:
every live generator's `FILE_SERVICE_URL`/`BUILDER_URL` are now PLAIN literals (no `$env`),
byte-identical to the override pattern's own fallback value, so behaviour is unchanged when the env
var was never set anyway (true on every MIS deployment so far). Only the two legacy v1 WF-0.1/0.2
files remain on the override pattern -- confirmed dead code, superseded by the v2 driver the live
UI actually calls (tools/mis_tester_ui/pipeline.py), kept untouched as a disclosed, lower-priority
cleanup rather than a deployment blocker. Offline, JSON-only -- no subprocess/SQL/Docker imports,
per this repo's test convention.
"""
import json

from conftest import REPO

WFDIR = REPO / "n8n" / "workflows"

EXPECTED_FS = "={{ $env.MIS_FILE_SERVICE_URL || 'https://medreich-mis-file-service:8443' }}"
EXPECTED_WB = "={{ $env.MIS_BUILDER_URL || 'https://medreich-mis-workbook-builder:8443' }}"

LITERAL_FS = "=https://medreich-mis-file-service:8443"
LITERAL_WB = "=https://medreich-mis-workbook-builder:8443"

# legacy v1, confirmed dead -- superseded by the v2 driver; still uses the $env override pattern
ENV_OVERRIDE_FILES = [
    "MIS-WF-0.1 - SAP Input Processing.json",
    "MIS-WF-0.2 - RAW TB Build, Reconciliation & Release.json",
]

# disclosed exception, 2026-11-27: every LIVE file, literal URLs, no $env (see module docstring)
LITERAL_URL_FILES = [
    "MIS-WF-0.1 v2 - SAP Input Processing.json",
    "MIS-WF-0.2 v2 - RAW TB Build, Reconciliation & Release.json",
    "MIS-WF-1 - Inputs.json",
    "MIS-WF-2 - TB Current Month.json",
    "MIS-WF-3 - Mapping Currency Budget.json",
    "MIS-WF-4 - Aggregation Report Generation.json",
    "MIS-WF-5 - Plant-Level Reporting.json",
    "MIS-WF-6 - Master Orchestrator.json",
]

TARGET_FILES = ENV_OVERRIDE_FILES + LITERAL_URL_FILES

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


def test_legacy_v1_wf0_files_still_use_the_env_override_pattern():
    for fname in ENV_OVERRIDE_FILES:
        with open(WFDIR / fname, encoding="utf-8") as fh:
            data = json.load(fh)
        values = _set_node_assignments(data)
        fs_hits = [v for v in values if v[1] == "file_service_base_url"]
        wb_hits = [v for v in values if v[1] == "builder_base_url"]
        assert len(fs_hits) == 1, f"{fname}: expected exactly one file_service_base_url assignment, found {len(fs_hits)}"
        assert len(wb_hits) == 1, f"{fname}: expected exactly one builder_base_url assignment, found {len(wb_hits)}"
        assert fs_hits[0][2] == EXPECTED_FS, f"{fname}: file_service_base_url does not use the expected env-override expression"
        assert wb_hits[0][2] == EXPECTED_WB, f"{fname}: builder_base_url does not use the expected env-override expression"


def test_live_files_use_a_plain_literal_with_no_env_access():
    """The disclosed exception (module docstring): every live file must have NO `$env` anywhere,
    and their literal URL must be byte-identical to the override pattern's own fallback value."""
    for fname in LITERAL_URL_FILES:
        with open(WFDIR / fname, encoding="utf-8") as fh:
            data = json.load(fh)
        values = _set_node_assignments(data)
        fs_hits = [v for v in values if v[1] == "file_service_base_url"]
        wb_hits = [v for v in values if v[1] == "builder_base_url"]
        assert len(fs_hits) == 1 and fs_hits[0][2] == LITERAL_FS, f"{fname}: file_service_base_url must be the plain literal {LITERAL_FS!r}"
        assert len(wb_hits) == 1 and wb_hits[0][2] == LITERAL_WB, f"{fname}: builder_base_url must be the plain literal {LITERAL_WB!r}"
        text = (WFDIR / fname).read_text(encoding="utf-8")
        assert "$env" not in text, f"{fname}: must not reference $env anywhere (that is the whole point of this exception)"


def test_no_plain_literal_service_url_remains_in_the_env_override_files():
    plain_fs = '"https://medreich-mis-file-service:8443"'
    plain_wb = '"https://medreich-mis-workbook-builder:8443"'
    for fname in ENV_OVERRIDE_FILES:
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
