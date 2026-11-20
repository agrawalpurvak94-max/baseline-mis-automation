"""R-S0-7  Fail-closed control completeness: REVIEW only after every required control executed and passed."""
import importlib.util

import pytest

from mis_checks.controls import decide_status, normalise_state, REQUIRED_CONTROLS
from conftest import GOOGLE

ALL_PASS = {c: "PASS" for c in REQUIRED_CONTROLS}


@pytest.mark.model
def test_all_controls_pass_gives_pass():
    assert decide_status(ALL_PASS) == ("PASS", [])


@pytest.mark.model
def test_review_requires_all_controls_executed_and_only_disclosed_items():
    st, why = decide_status(ALL_PASS, disclosed_items=["POC_MANPOWER_1010", "MEIJI_817"])
    assert st == "REVIEW" and why == ["DISCLOSED_ITEM:POC_MANPOWER_1010", "DISCLOSED_ITEM:MEIJI_817"]


@pytest.mark.model
@pytest.mark.parametrize("results", [None, {}, [], "PASS", 0])
def test_missing_or_malformed_control_data_is_fail_not_review(results):
    assert decide_status(results, disclosed_items=["X"]) == ("FAIL", ["CONTROL_DATA_MISSING"])


@pytest.mark.model
@pytest.mark.parametrize("control", REQUIRED_CONTROLS)
def test_each_required_control_absent_is_fail_even_with_disclosures(control):
    r = {k: v for k, v in ALL_PASS.items() if k != control}
    st, why = decide_status(r, disclosed_items=["X"])
    assert st == "FAIL" and why == [f"CONTROL_ABSENT:{control}"]


@pytest.mark.model
@pytest.mark.parametrize("state,tag", [("NOT_EVALUATED", "CONTROL_NOT_EVALUATED"), ("FAIL", "CONTROL_FAILED"), (None, "CONTROL_NOT_EVALUATED"),
                                       ("", "CONTROL_NOT_EVALUATED"), ("OK", "CONTROL_NOT_EVALUATED"), (True, "CONTROL_NOT_EVALUATED")])
def test_non_pass_state_of_any_control_is_fail(state, tag):
    for control in REQUIRED_CONTROLS:
        st, why = decide_status({**ALL_PASS, control: state}, disclosed_items=["X"])
        assert st == "FAIL" and why == [f"{tag}:{control}"]


@pytest.mark.model
def test_state_normalisation_is_case_and_space_tolerant_but_closed():
    assert normalise_state(" pass ") == "PASS" and normalise_state("fail") == "FAIL"
    assert normalise_state("true") == "NOT_EVALUATED" and normalise_state(True) == "NOT_EVALUATED"


@pytest.mark.model
def test_all_problems_are_reported_together():
    r = {**ALL_PASS, "audit_write": "FAIL"}; del r["pivot_integrity"]
    st, why = decide_status(r)
    assert st == "FAIL" and set(why) == {"CONTROL_FAILED:audit_write", "CONTROL_ABSENT:pivot_integrity"}


@pytest.mark.model
def test_failure_is_never_downgraded_by_disclosed_items():
    st, _ = decide_status({**ALL_PASS, "reconciliation_inr100": "FAIL"}, disclosed_items=["a", "b", "c"])
    assert st == "FAIL"


@pytest.mark.model
def test_required_control_set_covers_every_spike0_finding_area():
    for c in ("pivot_integrity", "source_row_counts", "client_error_scan", "reconciliation_inr100", "audit_write", "run_id_identity"):
        assert c in REQUIRED_CONTROLS


@pytest.mark.legacy_characterization
def test_legacy_wf6_oracle_is_fail_open_on_absent_controls_characterised_not_endorsed():
    """Read-only characterisation of the parent oracle (NOT part of the new system): absent controls => not FAIL. This is the defect fixed above."""
    spec = importlib.util.spec_from_file_location("wf6_logic_inplace", str(GOOGLE / "phase1" / "wf6_logic.py"))
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    cfg = mod.load_config(str(GOOGLE / "config" / "wf6-config.json"))
    kids = [{"workflow": w, "verdict": "PASS", "raw_status": "PASS"} for w in ("WF-1", "WF-2", "WF-3", "WF-4", "WF-5")]
    controls = {"run_id_consistency": {"ok": True}, "output_spreadsheet_consistency": {"ok": True}, "tolerance_consistency": {"ok": True},
                "run_config_valid": True, "override_validation_ok": True}
    legacy = mod.decide_final_status(cfg, children=kids, controls=controls, review_registry=[])
    assert legacy["status"] == "REVIEW" and legacy["failures"] == []              # fail-open: three controls never ran
    assert decide_status({k: "PASS" for k in ("run_id_identity", "tolerance_policy")}, disclosed_items=["wf5"])[0] == "FAIL"   # new policy
