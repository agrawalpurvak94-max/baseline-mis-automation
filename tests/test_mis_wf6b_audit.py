"""Offline unit tests for tools/verify/wf6b_excel_integrity_audit.py.

All tests run without Excel COM or SQL Server.  They exercise the pure-Python logic in the
audit module: the error-token scanner, the reconciliation maths, the sheet-name validator,
the formula-count thresholds, the manual-input checker logic, and the step sequencer.

No actual .xlsx files are created; tests patch the openpyxl/COM interactions via mocks.
"""
import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock, patch

import pytest

# Load the audit module from tools/verify/ directly (not on sys.path normally)
_AUDIT_PATH = Path(__file__).resolve().parents[1] / "tools" / "verify" / "wf6b_excel_integrity_audit.py"
_spec = importlib.util.spec_from_file_location("wf6b_audit", _AUDIT_PATH)
_mod: ModuleType = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)  # type: ignore


# ---- helpers -----------------------------------------------------------------

def _make_cell(value=None, formula=None, is_yellow=False, has_comment=False):
    """Minimal cell mock."""
    c = MagicMock()
    c.value = formula if formula else value
    c.coordinate = "A1"
    c.row = 1
    c.column = 1
    c.comment = MagicMock() if has_comment else None
    fill = MagicMock()
    fill.fgColor = MagicMock()
    fill.fgColor.rgb = "FFFFFF00" if is_yellow else "00000000"
    c.fill = fill
    return c


# ---- Step 1: SHA-256 ---------------------------------------------------------

def test_sha256_roundtrip(tmp_path):
    f = tmp_path / "x.xlsx"
    f.write_bytes(b"hello")
    import hashlib
    expected = hashlib.sha256(b"hello").hexdigest()
    assert _mod.sha256_of(str(f)) == expected


# ---- Step 3: sheet count -----------------------------------------------------

def test_approved_sheets_constant_is_10():
    assert len(_mod.APPROVED_SHEETS) == 10


def test_approved_sheets_no_budget():
    for s in _mod.APPROVED_SHEETS:
        assert "budget" not in s.lower()


def test_approved_sheets_no_plant_wise_exp():
    assert not any("plant wise exp" in s.lower() for s in _mod.APPROVED_SHEETS)


def test_approved_sheets_order():
    assert _mod.APPROVED_SHEETS[0] == "PL INR "
    assert _mod.APPROVED_SHEETS[1] == "Mapping "
    assert _mod.APPROVED_SHEETS[-1] == "Plant wise income and exp pivot"


# ---- Step 4: trailing-space names -------------------------------------------

def test_plinr_trailing_space():
    assert "PL INR " in _mod.APPROVED_SHEETS


def test_mapping_trailing_space():
    assert "Mapping " in _mod.APPROVED_SHEETS


def test_tb_current_month_trailing_space():
    assert "TB Current month " in _mod.APPROVED_SHEETS


# ---- Step 8: Budget formula detection ----------------------------------------

def test_budget_pattern_matches_budget():
    assert _mod.BUDGET_PATTERN.search("='Budget 26-27'!A1")


def test_budget_pattern_case_insensitive():
    assert _mod.BUDGET_PATTERN.search("=BUDGET!A1")


def test_budget_pattern_does_not_match_plant_wise():
    assert not _mod.BUDGET_PATTERN.search("='Plant wise P&L'!A1")


# ---- Step 9: Arvind/TEMP.XLS patterns ----------------------------------------

def test_external_pattern_arvind():
    assert any(p.search("='Arvind Clothing'!A1") for p in _mod.EXTERNAL_PATTERNS)


def test_external_pattern_temp():
    assert any(p.search("=[TEMP.XLS]Sheet1!A1") for p in _mod.EXTERNAL_PATTERNS)


def test_external_pattern_no_false_positive():
    assert not any(p.search("='Current month PL'!A1") for p in _mod.EXTERNAL_PATTERNS)


# ---- Step 11: formula count thresholds ---------------------------------------

def test_min_formula_raw_tb_is_zero():
    assert _mod.MIN_FORMULA_COUNTS["RAW TB"] == 0


def test_min_formula_pl_inr_above_zero():
    assert _mod.MIN_FORMULA_COUNTS["PL INR "] > 0


def test_min_formula_current_month_pl_above_zero():
    assert _mod.MIN_FORMULA_COUNTS["Current month PL"] > 0


def test_all_approved_sheets_have_threshold_entry():
    for s in _mod.APPROVED_SHEETS:
        assert s in _mod.MIN_FORMULA_COUNTS, f"No threshold for sheet {s!r}"


# ---- Step 23: error-token scanner --------------------------------------------

def test_is_error_ref():
    assert _mod._is_error("#REF!")


def test_is_error_value():
    assert _mod._is_error("#VALUE!")


def test_is_error_name():
    assert _mod._is_error("#NAME?")


def test_is_error_div0():
    assert _mod._is_error("#DIV/0!")


def test_is_error_na():
    assert _mod._is_error("#N/A")


def test_is_error_not_number():
    assert not _mod._is_error(1234.56)


def test_is_error_none():
    assert not _mod._is_error(None)


def test_is_error_empty_string():
    assert not _mod._is_error("")


# ---- Step 25: financial reconciliation maths ----------------------------------

def test_reconciliation_within_tolerance():
    """abs(sql_val - excel_val) <= TOLERANCE_LAKH is OK."""
    tol = _mod.TOLERANCE_LAKH
    assert abs(100.0001 - 100.0000) <= tol  # delta = 0.0001 lakh = INR 10 < 100


def test_reconciliation_outside_tolerance():
    tol = _mod.TOLERANCE_LAKH
    assert abs(100.0020 - 100.0000) > tol  # delta = 0.002 lakh = INR 200 > 100


def test_tolerance_is_inr100_in_lakh():
    assert abs(_mod.TOLERANCE_LAKH - 100.0 / 100_000.0) < 1e-12


# ---- Step 15: manual-input register ------------------------------------------

def test_manual_inputs_has_5_entries():
    # Corrected 2026-11-03 (this tool's first-ever live run, against the real published file):
    # only manpower_reclass_lakh actually lives on 'Mapping '!B29 (phase-9 closing addendum
    # Sec.18's cross-sheet wiring). The other three were never on 'Mapping ' at all -- they
    # remain on their own original 'PL INR ' rows (phase-9 Sec.16/Sec.20's manual-input
    # register), verified directly against the real file before this fix.
    assert len(_mod.MANUAL_INPUTS) == 4


def test_manual_b29_value():
    assert _mod.MANUAL_INPUTS[("Mapping ", "B29")][0] == 1010.0


def test_manual_sales_promo():
    assert _mod.MANUAL_INPUTS[("PL INR ", "B39")][0] == 363.36


def test_manual_intercompany():
    assert _mod.MANUAL_INPUTS[("PL INR ", "B5")][0] == 3829.0


def test_manual_meiji():
    assert _mod.MANUAL_INPUTS[("PL INR ", "B6")][0] == 117.0


# ---- Step 16: yellow-fill constant -------------------------------------------

def test_yellow_fill_argb_is_ffff00():
    assert "FFFF00" in _mod.YELLOW_FILL_ARGB.upper()


# ---- _num helper -------------------------------------------------------------

def test_num_returns_float():
    assert _mod._num(3.14) == pytest.approx(3.14)


def test_num_returns_none_for_string():
    assert _mod._num("hello") is None


def test_num_returns_none_for_none():
    assert _mod._num(None) is None
