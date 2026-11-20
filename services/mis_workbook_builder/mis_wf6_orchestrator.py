"""WF-6 (Master Orchestrator) -- the Python reference/oracle for the ORCHESTRATION DECISION LOGIC.

Ported from MIS Google/phase1/wf6_logic.py (the Google oracle for the executed Google WF-6,
workflow id uFfe6CNEK7r39KNS -- see docs/migration/phase-8-wf6-offline.md Sec.2 for the full
forensic account this is based on), adapted to the On-Prem SQL-backed design.

Unlike every other phase's oracle (mis_wf1_inputs.py .. mis_wf5_reporting.py), WF-6 never
recomputes a financial figure -- there is nothing to independently recompute. What this module
specifies and tests is the DECISION LOGIC: how a child's raw status becomes a verdict, how five
verdicts plus a control ledger become one final status, and the review-registry shape. The
authoritative, binding implementation of this same logic is SQL (sql/repeatable/R__19_mis_wf6_procs.sql,
mis.usp_wf6_record_child / mis.usp_wf6_finish) -- this module exists so the decision table can be
unit-tested fast, offline, without a database, exactly as every other phase's oracle lets its own
business logic be unit-tested before the SQL port. tests/test_mis_wf6_orchestrator.py asserts this
module and the SQL agree on every case exercised by both (see that test file's own cross-check).

DELIBERATE DEPARTURE FROM GOOGLE (docs/migration/phase-8-wf6-offline.md Sec.2): Google's WF-6
scraped a run_id out of a 14-range sheet read and reported a false MISMATCH when the read silently
returned only 1 of 14 ranges. On-prem, every child's run_id is a real SQL column in its own
calc.wfN_result row; `adjudicate_child` here (and mis.usp_wf6_record_child in SQL) requires that
row to exist and agree with what was claimed -- there is no sheet to scrape, so this class of
defect cannot recur by construction.
"""
from __future__ import annotations

# --------------------------------------------------------------------------- #
# 1. STATUS NORMALISATION -- exactly mis.usp_wf6_record_child's CASE expression
# --------------------------------------------------------------------------- #
# Google's own _STATUS_MAP (wf6_logic.py) additionally mapped 'FAILED' -> 'FAIL' (WF-1's own
# throw-vocabulary) -- on-prem no phase ever returns 'FAILED' (CLAUDE.md Sec.5.1-5.5's settled
# status vocabulary is PENDING/RUNNING/PASS/[WARN|PASS_WITH_WARNINGS|REVIEW]/FAIL per phase), so
# that branch is kept here only for parity/documentation, never exercised on-prem.
_STATUS_MAP = {
    "PASS": "PASS",
    "PASS_WITH_WARNINGS": "REVIEW",
    "WARN": "REVIEW",
    "REVIEW": "REVIEW",
    "FAIL": "FAIL",
    "FAILED": "FAIL",
}

WORKFLOW_ORDER = ["WF-1", "WF-2", "WF-3", "WF-4", "WF-5"]


def normalise_verdict(raw_status: str | None) -> str:
    """Fail-closed: anything not in the map (None, PENDING, RUNNING, a typo, …) is FAIL."""
    if raw_status is None:
        return "FAIL"
    return _STATUS_MAP.get(str(raw_status), "FAIL")


def adjudicate_child(workflow: str, *, child_run_id: str, found_row: dict | None,
                     claimed_status: str | None = None) -> dict:
    """Mirrors mis.usp_wf6_record_child's own adjudication exactly, as a pure function:
    `found_row` stands in for "the child's own calc.wfN_result row, re-queried by child_run_id"
    (None means the row does not exist -- the fail-closed case SQL's `@actual_status IS NULL`
    THROW covers). `claimed_status`, if given and it disagrees with found_row['status'], is also
    a fail-closed refusal in SQL (THROW 50627) -- represented here as a raised ValueError, not a
    verdict, since both are "refuse to record", not "record as FAIL"."""
    if found_row is None:
        raise ValueError(
            f"{workflow}: no such child_run_id '{child_run_id}' in that workflow's own "
            "calc.wfN_result - refusing to record an unverifiable child (fail closed)")
    actual_status = found_row.get("status")
    if claimed_status is not None and claimed_status != actual_status:
        raise ValueError(
            f"{workflow}: claimed_status '{claimed_status}' disagrees with the child's own "
            f"recorded status '{actual_status}' - refusing to trust the caller over SQL")
    verdict = normalise_verdict(actual_status)
    return {
        "workflow": workflow,
        "child_run_id": child_run_id,
        "raw_status": actual_status,
        "verdict": verdict,
        "business_validated": found_row.get("business_validated"),
        "output_file": found_row.get("output_file"),
        "output_sha256": found_row.get("output_sha256"),
    }


def check_ordering(recorded: list[dict], next_workflow: str) -> None:
    """Mirrors mis.usp_wf6_record_child's two ordering THROWs (50623/50624): raises ValueError if
    `next_workflow` cannot legitimately be recorded yet, given what has already been recorded."""
    idx = WORKFLOW_ORDER.index(next_workflow)
    recorded_by_wf = {c["workflow"]: c for c in recorded}
    for earlier in WORKFLOW_ORDER[:idx]:
        if earlier not in recorded_by_wf:
            raise ValueError(
                f"{next_workflow}: an earlier child ({earlier}) in the chain has not been "
                "recorded yet - the chain must run in order")
        if recorded_by_wf[earlier]["verdict"] == "FAIL":
            raise ValueError(
                f"{next_workflow}: an earlier child ({earlier}) already FAILed - the chain "
                "must halt, not continue")


# --------------------------------------------------------------------------- #
# 2. CROSS-WORKFLOW CONTROLS -- mirrors mis.usp_wf6_check_controls
# --------------------------------------------------------------------------- #
def check_controls(*, children: list[dict], resolved_tolerance_inr: float | None,
                   expected_tolerance_inr: float = 100.0) -> dict:
    """`children`: the list returned by repeated adjudicate_child calls, one per recorded WF.
    Returns the same four named controls the SQL ledger records, each {ok, detail}."""
    fail_count = sum(1 for c in children if c["verdict"] == "FAIL")
    chain_completed = len(children) == 5 and fail_count == 0

    bad_output = [c for c in children if c.get("output_file") and not (
        c.get("output_sha256") and len(c["output_sha256"]) == 64)]

    # run_id_consistency is structurally guaranteed on-prem (Sec above) -- represented here as
    # "every recorded child really was adjudicated against a real found_row", which
    # adjudicate_child already enforces by raising otherwise. Modelled as always-true in the
    # pure-python oracle; SQL's own version additionally re-checks run.run.parent_run_id, which
    # has no pure-python analogue (there is no "run.run" here).
    return {
        "chain_completed": {"ok": chain_completed,
                            "detail": f"children_recorded={len(children)} fail_count={fail_count}"},
        "run_id_consistency": {"ok": True, "detail": "structurally guaranteed (see module docstring)"},
        "output_workbook_consistency": {"ok": not bad_output,
                                        "detail": f"children_with_output={sum(1 for c in children if c.get('output_file'))} bad={len(bad_output)}"},
        "tolerance_consistency": {"ok": resolved_tolerance_inr == expected_tolerance_inr,
                                  "detail": f"resolved_tolerance_inr={resolved_tolerance_inr}"},
    }


# --------------------------------------------------------------------------- #
# 3. FINAL ACCEPTANCE LADDER -- mirrors mis.usp_wf6_finish
# --------------------------------------------------------------------------- #
def decide_final_status(*, children: list[dict], controls: dict, review_count: int,
                        output_recorded: bool = False, output_published: bool = False,
                        content_audit_passed: bool = False) -> dict:
    """Returns {status, failures[]}. status in {PASS, REVIEW, FAIL}."""
    failures: list[str] = []

    fail_children = [c for c in children if c["verdict"] == "FAIL"]
    for c in fail_children:
        failures.append(f"{c['workflow']} FAILED ({c.get('raw_status')})")

    chain_completed = controls.get("chain_completed", {}).get("ok", False)
    if not chain_completed and not fail_children:
        failures.append("the WF-1..WF-5 chain did not complete")

    for name, result in controls.items():
        if name == "chain_completed":
            continue
        if not result.get("ok", False):
            failures.append(f"{name} failed: {result.get('detail', '')}")

    if output_recorded and (not output_published or not content_audit_passed):
        failures.append("an output file is recorded but publication/content-audit "
                        "verification did not pass")

    if failures:
        return {"status": "FAIL", "failures": failures}
    if review_count > 0:
        return {"status": "REVIEW", "failures": []}
    return {"status": "PASS", "failures": []}
