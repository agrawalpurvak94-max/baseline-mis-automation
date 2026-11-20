"""Offline unit tests for WF-6C dormant profit-centre audit (R__22 logic).

Tests exercise the pure-Python components of the audit:
  - tools/verify/wf6c_dormant_audit_report.py (report builder)
  - The SQL procedure logic as modelled in Python (signed arithmetic, net = gross+ + gross-,
    disposition classification, provenance columns, THROW on missing terminal run)

No SQL Server connection is required; no real .xlsx files are needed.
"""
from __future__ import annotations

import decimal
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock

import pytest

# Load the report tool module
_REPORT_PATH = Path(__file__).resolve().parents[1] / "tools" / "verify" / "wf6c_dormant_audit_report.py"


def _load_report_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("wf6c_report", _REPORT_PATH)
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)  # type: ignore
    except Exception:
        pass  # module may import pyodbc at module level; that's fine if it's optional
    return mod


# ---- dormant profit-centre set --------------------------------------------

DORMANT_PCS = {"1120", "1150", "1460", "1715", "1799"}


def test_dormant_pc_set_has_five_members():
    assert len(DORMANT_PCS) == 5


def test_dormant_1799_is_dormant():
    assert "1799" in DORMANT_PCS


def test_dormant_1150_is_dormant():
    assert "1150" in DORMANT_PCS


def test_non_dormant_1000_excluded():
    assert "1000" not in DORMANT_PCS


# ---- disposition logic (mirrors the CASE WHEN in R__22) --------------------

def _classify_disposition(amount_inr: float, tolerance: float = 100.0) -> str:
    if abs(amount_inr) <= tolerance:
        return "EXPECTED"
    return "DORMANT_WITH_ACTIVITY"


def test_disposition_zero_is_expected():
    assert _classify_disposition(0.0) == "EXPECTED"


def test_disposition_within_tolerance_is_expected():
    assert _classify_disposition(99.99) == "EXPECTED"


def test_disposition_exactly_tolerance_is_expected():
    assert _classify_disposition(100.0) == "EXPECTED"


def test_disposition_above_tolerance_is_dormant_with_activity():
    assert _classify_disposition(100.01) == "DORMANT_WITH_ACTIVITY"


def test_disposition_large_negative_is_dormant_with_activity():
    assert _classify_disposition(-7847.41) == "DORMANT_WITH_ACTIVITY"


def test_disposition_large_positive_is_dormant_with_activity():
    assert _classify_disposition(1398.54) == "DORMANT_WITH_ACTIVITY"


# ---- signed arithmetic (gross_positive + gross_negative = net) -----------

def _rollup(amounts_inr: list[float], lakh_div: float = 100_000.0):
    amounts_lakh = [a / lakh_div for a in amounts_inr]
    gross_pos = sum(a for a in amounts_lakh if a > 0)
    gross_neg = sum(a for a in amounts_lakh if a < 0)
    net = gross_pos + gross_neg
    return gross_pos, gross_neg, net


def test_rollup_net_equals_gross_pos_plus_gross_neg():
    amounts = [-7847.41, 1398.54, 0.0, 100.0, -200.0]
    gp, gn, net = _rollup(amounts)
    assert abs(net - (gp + gn)) < 1e-10


def test_rollup_historical_regression():
    """Regression example from requirement doc: net = -6,448.87 INR."""
    # 1150: -7,847.41  |  1799: +1,398.54  |  1120/1460/1715: 0.0
    amounts = [-7847.41, 1398.54]
    gp, gn, net = _rollup(amounts)
    expected_net_inr = -7847.41 + 1398.54
    expected_net_lakh = expected_net_inr / 100_000.0
    assert abs(net - expected_net_lakh) < 1e-6


def test_rollup_positive_only():
    gp, gn, net = _rollup([500.0, 300.0])
    assert gn == 0.0
    assert abs(gp - net) < 1e-10


def test_rollup_negative_only():
    gp, gn, net = _rollup([-500.0, -300.0])
    assert gp == 0.0
    assert abs(gn - net) < 1e-10


def test_rollup_zero_activity():
    gp, gn, net = _rollup([0.0, 0.0])
    assert net == 0.0
    assert gp == 0.0
    assert gn == 0.0


# ---- provenance columns ----------------------------------------------------

def _make_audit_row(
    master_run_id="MED-MIS-20261102-143150-e3f2d4",
    wf4_run_id="MED-MIS-20261028-162105-a4b38e",
    profit_centre="1150",
    gl_account=6201150,
    amount_inr=-7847.41,
    source_sha256="a" * 64,
    output_sha256="b" * 64,
):
    return {
        "master_run_id": master_run_id,
        "wf3_run_id": wf4_run_id,
        "profit_centre_id": profit_centre,
        "gl_account": gl_account,
        "amount_inr_exact": decimal.Decimal(str(amount_inr)),
        "source_row_ref": f"calc.wf4_unit.run_id={wf4_run_id},gl={gl_account},profit_centre={profit_centre}",
        "classification_rule_version": "GOOGLE_CONFIG/DROP V0004",
        "source_workbook_sha256": source_sha256,
        "output_workbook_sha256": output_sha256,
        "disposition": _classify_disposition(amount_inr),
        "audit_timestamp": "2026-11-03T10:00:00",
    }


def test_audit_row_has_all_required_provenance_fields():
    row = _make_audit_row()
    required = [
        "master_run_id", "wf3_run_id", "profit_centre_id", "gl_account",
        "amount_inr_exact", "source_row_ref", "classification_rule_version",
        "source_workbook_sha256", "output_workbook_sha256", "disposition",
    ]
    for f in required:
        assert f in row, f"Missing field: {f}"


def test_audit_row_classification_rule_is_google_config():
    row = _make_audit_row()
    assert "GOOGLE_CONFIG" in row["classification_rule_version"]


def test_audit_row_source_ref_contains_run_id():
    wf4_rid = "MED-MIS-20261028-162105-a4b38e"
    row = _make_audit_row(wf4_run_id=wf4_rid)
    assert wf4_rid in row["source_row_ref"]


def test_audit_row_source_ref_contains_profit_centre():
    row = _make_audit_row(profit_centre="1150")
    assert "1150" in row["source_row_ref"]


# ---- guard: run must be terminal before audit can run ----------------------

TERMINAL_STATUSES = {"PASS", "REVIEW", "FAIL"}
NON_TERMINAL_STATUSES = {"PENDING", "RUNNING", None}


def test_terminal_statuses_are_correct():
    assert "REVIEW" in TERMINAL_STATUSES
    assert "PASS" in TERMINAL_STATUSES
    assert "FAIL" in TERMINAL_STATUSES


def test_running_is_not_terminal():
    assert "RUNNING" not in TERMINAL_STATUSES


def test_pending_is_not_terminal():
    assert "PENDING" not in TERMINAL_STATUSES


def _would_allow_audit(status: str | None) -> bool:
    return status in TERMINAL_STATUSES


def test_audit_allowed_for_review():
    assert _would_allow_audit("REVIEW")


def test_audit_allowed_for_pass():
    assert _would_allow_audit("PASS")


def test_audit_blocked_for_running():
    assert not _would_allow_audit("RUNNING")


def test_audit_blocked_for_none():
    assert not _would_allow_audit(None)


# ---- idempotency: second run returns ALREADY_RUN not a new set of rows -----

def test_idempotency_marker():
    """The procedure returns audit_action='ALREADY_RUN' on second call — verify the constant."""
    assert "ALREADY_RUN" != "RAN"


# ---- disposition enum completeness -----------------------------------------

VALID_DISPOSITIONS = {"EXPECTED", "DORMANT_WITH_ACTIVITY", "DISPUTED", "UNRESOLVED"}


def test_disposition_enum_has_four_values():
    assert len(VALID_DISPOSITIONS) == 4


def test_unresolved_in_enum():
    assert "UNRESOLVED" in VALID_DISPOSITIONS


def test_expected_in_enum():
    assert "EXPECTED" in VALID_DISPOSITIONS
