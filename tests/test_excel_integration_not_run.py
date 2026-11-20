"""Live Excel integration tests: DEFINED but NOT_RUN. They are auto-skipped (see conftest) and never start Excel.
The model / recorded-evidence tests elsewhere are NOT a substitute; running these requires a supervised interactive desktop session
inside the validated envelope (config/validated_excel_environment.json) and an explicit approval."""
import pytest

pytestmark = pytest.mark.excel_integration


def test_live_refresh_ignores_appended_row_when_range_not_extended():             # R-S0-1
    raise AssertionError("live test not implemented; NOT_RUN")


def test_live_header_rename_drops_pivot_fields_and_freshness_still_looks_fine():  # R-S0-2
    raise AssertionError("live test not implemented; NOT_RUN")


def test_live_unrendered_pivot_getpivotdata_returns_zero():                      # R-S0-3
    raise AssertionError("live test not implemented; NOT_RUN")


def test_live_iferror_masks_missing_pivot_item():                                # R-S0-4
    raise AssertionError("live test not implemented; NOT_RUN")


def test_live_job_kills_only_its_own_verified_excel_pid():                       # R-S0-5
    raise AssertionError("live test not implemented; NOT_RUN")


def test_live_pivot_footprint_matches_rule_for_n_leaves_20_21_22():              # R-S0-6
    raise AssertionError("live test not implemented; NOT_RUN")


def test_live_unattended_session_behaviour():                                     # R-S0-8 (never validated)
    raise AssertionError("live test not implemented; NOT_RUN")
