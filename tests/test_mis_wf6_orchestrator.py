"""Offline tests for services/mis_workbook_builder/mis_wf6_orchestrator.py -- the WF-6 decision
logic oracle. See docs/migration/phase-8-wf6-offline.md. These exercise the SAME decision table
sql/repeatable/R__19_mis_wf6_procs.sql implements in SQL; tests/real_dev/Invoke-Wf6SqlSmoke.ps1 is
the live cross-check against the real database using real historical WF-1..WF-5 run data.
"""
import pytest

from services.mis_workbook_builder.mis_wf6_orchestrator import (
    adjudicate_child, check_controls, check_ordering, decide_final_status, normalise_verdict,
)


# --------------------------------------------------------------------------- status normalisation
@pytest.mark.parametrize("raw,expected", [
    ("PASS", "PASS"),
    ("PASS_WITH_WARNINGS", "REVIEW"),
    ("WARN", "REVIEW"),
    ("REVIEW", "REVIEW"),
    ("FAIL", "FAIL"),
    ("FAILED", "FAIL"),
    (None, "FAIL"),
    ("", "FAIL"),
    ("SOMETHING_UNKNOWN", "FAIL"),
    ("PENDING", "FAIL"),
    ("RUNNING", "FAIL"),
])
def test_normalise_verdict(raw, expected):
    assert normalise_verdict(raw) == expected


# --------------------------------------------------------------------------- adjudicate_child
def test_adjudicate_child_pass():
    row = {"status": "PASS", "business_validated": 1, "output_file": None, "output_sha256": None}
    r = adjudicate_child("WF-1", child_run_id="X", found_row=row)
    assert r["verdict"] == "PASS"
    assert r["raw_status"] == "PASS"


def test_adjudicate_child_review_from_pass_with_warnings():
    row = {"status": "PASS_WITH_WARNINGS"}
    r = adjudicate_child("WF-4", child_run_id="X", found_row=row)
    assert r["verdict"] == "REVIEW"


def test_adjudicate_child_missing_row_fails_closed():
    with pytest.raises(ValueError, match="no such child_run_id"):
        adjudicate_child("WF-3", child_run_id="GHOST", found_row=None)


def test_adjudicate_child_claimed_status_mismatch_refuses():
    row = {"status": "PASS"}
    with pytest.raises(ValueError, match="disagrees with the child's own recorded status"):
        adjudicate_child("WF-2", child_run_id="X", found_row=row, claimed_status="FAIL")


def test_adjudicate_child_claimed_status_matching_is_fine():
    row = {"status": "PASS"}
    r = adjudicate_child("WF-2", child_run_id="X", found_row=row, claimed_status="PASS")
    assert r["verdict"] == "PASS"


def test_adjudicate_child_unrecognised_status_fails_closed():
    row = {"status": "SOME_NEW_VALUE_NOBODY_DEFINED"}
    r = adjudicate_child("WF-5", child_run_id="X", found_row=row)
    assert r["verdict"] == "FAIL"


# --------------------------------------------------------------------------- check_ordering
def test_check_ordering_in_order_is_fine():
    recorded = [{"workflow": "WF-1", "verdict": "PASS"}, {"workflow": "WF-2", "verdict": "PASS"}]
    check_ordering(recorded, "WF-3")  # must not raise


def test_check_ordering_rejects_skip_ahead():
    recorded = [{"workflow": "WF-1", "verdict": "PASS"}]
    with pytest.raises(ValueError, match="has not been recorded yet"):
        check_ordering(recorded, "WF-3")  # WF-2 missing


def test_check_ordering_rejects_continuing_after_upstream_fail():
    recorded = [{"workflow": "WF-1", "verdict": "PASS"}, {"workflow": "WF-2", "verdict": "FAIL"}]
    with pytest.raises(ValueError, match="already FAILed"):
        check_ordering(recorded, "WF-3")


def test_check_ordering_first_child_needs_no_predecessor():
    check_ordering([], "WF-1")  # must not raise


# --------------------------------------------------------------------------- check_controls
def test_check_controls_all_pass_five_children():
    children = [{"workflow": w, "verdict": "PASS", "output_file": None, "output_sha256": None}
                for w in ["WF-1", "WF-2", "WF-3", "WF-4", "WF-5"]]
    ctl = check_controls(children=children, resolved_tolerance_inr=100.0)
    assert all(v["ok"] for v in ctl.values())


def test_check_controls_tolerance_mismatch_fails_closed():
    children = [{"workflow": "WF-1", "verdict": "PASS", "output_file": None, "output_sha256": None}]
    ctl = check_controls(children=children, resolved_tolerance_inr=1000.0)
    assert ctl["tolerance_consistency"]["ok"] is False


def test_check_controls_tolerance_resolution_failure_fails_closed():
    # usp_resolve_tolerance THROWs on failed resolution (SQL); the Python oracle models that as
    # resolved_tolerance_inr=None, which must never equal the expected value.
    children = []
    ctl = check_controls(children=children, resolved_tolerance_inr=None)
    assert ctl["tolerance_consistency"]["ok"] is False


def test_check_controls_output_without_sha256_fails_closed():
    children = [{"workflow": "WF-4", "verdict": "PASS", "output_file": "x.xlsx", "output_sha256": None}]
    ctl = check_controls(children=children, resolved_tolerance_inr=100.0)
    assert ctl["output_workbook_consistency"]["ok"] is False


def test_check_controls_chain_incomplete_with_fewer_than_five():
    children = [{"workflow": "WF-1", "verdict": "PASS", "output_file": None, "output_sha256": None}]
    ctl = check_controls(children=children, resolved_tolerance_inr=100.0)
    assert ctl["chain_completed"]["ok"] is False


# --------------------------------------------------------------------------- decide_final_status
def _ok_controls():
    return {
        "chain_completed": {"ok": True, "detail": ""},
        "run_id_consistency": {"ok": True, "detail": ""},
        "output_workbook_consistency": {"ok": True, "detail": ""},
        "tolerance_consistency": {"ok": True, "detail": ""},
    }


def test_decide_final_status_pass_when_no_reviews_and_everything_ok():
    children = [{"workflow": w, "verdict": "PASS", "raw_status": "PASS"} for w in
                ["WF-1", "WF-2", "WF-3", "WF-4", "WF-5"]]
    r = decide_final_status(children=children, controls=_ok_controls(), review_count=0)
    assert r["status"] == "PASS"
    assert r["failures"] == []


def test_decide_final_status_review_when_reviews_present_but_chain_ok():
    children = [{"workflow": w, "verdict": "PASS", "raw_status": "PASS"} for w in
                ["WF-1", "WF-2", "WF-3", "WF-4", "WF-5"]]
    r = decide_final_status(children=children, controls=_ok_controls(), review_count=33)
    assert r["status"] == "REVIEW"


def test_decide_final_status_fail_on_any_child_fail():
    children = [{"workflow": "WF-1", "verdict": "PASS", "raw_status": "PASS"},
                {"workflow": "WF-2", "verdict": "FAIL", "raw_status": "FAIL"}]
    ctl = dict(_ok_controls())
    ctl["chain_completed"] = {"ok": False, "detail": "children_recorded=2 fail_count=1"}
    r = decide_final_status(children=children, controls=ctl, review_count=0)
    assert r["status"] == "FAIL"
    assert any("WF-2 FAILED" in f for f in r["failures"])


def test_decide_final_status_fail_on_control_breach_even_with_no_child_fail():
    children = [{"workflow": w, "verdict": "PASS", "raw_status": "PASS"} for w in
                ["WF-1", "WF-2", "WF-3", "WF-4", "WF-5"]]
    ctl = dict(_ok_controls())
    ctl["tolerance_consistency"] = {"ok": False, "detail": "resolved_tolerance_inr=1000.0"}
    r = decide_final_status(children=children, controls=ctl, review_count=0)
    assert r["status"] == "FAIL"
    assert any("tolerance_consistency failed" in f for f in r["failures"])


def test_decide_final_status_fail_when_output_recorded_but_not_published():
    children = [{"workflow": w, "verdict": "PASS", "raw_status": "PASS"} for w in
                ["WF-1", "WF-2", "WF-3", "WF-4", "WF-5"]]
    r = decide_final_status(children=children, controls=_ok_controls(), review_count=0,
                            output_recorded=True, output_published=False, content_audit_passed=True)
    assert r["status"] == "FAIL"
    assert any("publication/content-audit verification" in f for f in r["failures"])


def test_decide_final_status_fail_when_output_recorded_but_content_audit_not_passed():
    children = [{"workflow": w, "verdict": "PASS", "raw_status": "PASS"} for w in
                ["WF-1", "WF-2", "WF-3", "WF-4", "WF-5"]]
    r = decide_final_status(children=children, controls=_ok_controls(), review_count=0,
                            output_recorded=True, output_published=True, content_audit_passed=False)
    assert r["status"] == "FAIL"


def test_decide_final_status_pass_when_output_published_and_audited():
    children = [{"workflow": w, "verdict": "PASS", "raw_status": "PASS"} for w in
                ["WF-1", "WF-2", "WF-3", "WF-4", "WF-5"]]
    r = decide_final_status(children=children, controls=_ok_controls(), review_count=0,
                            output_recorded=True, output_published=True, content_audit_passed=True)
    assert r["status"] == "PASS"


# --------------------------------------------------------------------------- real-world scenario
def test_real_historical_five_runs_reproduce_the_live_sql_smoke_outcome():
    """Mirrors tests/real_dev/Invoke-Wf6SqlSmoke.ps1's real result on the actual historical
    WF-1..WF-5 run_ids (CLAUDE.md Sec.5.1-5.5): WF-1 PASS, WF-2 WARN, WF-3/WF-4/WF-5
    PASS_WITH_WARNINGS, chain_completed, 0 failures, final status REVIEW -- not Google's FAIL."""
    raw = {"WF-1": "PASS", "WF-2": "WARN", "WF-3": "PASS_WITH_WARNINGS",
           "WF-4": "PASS_WITH_WARNINGS", "WF-5": "PASS_WITH_WARNINGS"}
    children = []
    for wf in ["WF-1", "WF-2", "WF-3", "WF-4", "WF-5"]:
        check_ordering(children, wf)
        row = {"status": raw[wf]}
        children.append(adjudicate_child(wf, child_run_id=f"{wf}-run", found_row=row))

    assert [c["verdict"] for c in children] == ["PASS", "REVIEW", "REVIEW", "REVIEW", "REVIEW"]

    ctl = check_controls(children=children, resolved_tolerance_inr=100.0)
    assert all(v["ok"] for v in ctl.values())

    r = decide_final_status(children=children, controls=ctl, review_count=33)
    assert r["status"] == "REVIEW"
    assert r["failures"] == []
