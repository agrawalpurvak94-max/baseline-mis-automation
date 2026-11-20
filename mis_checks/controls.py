"""Fail-closed control decision (Spike 0 §8, DL-011): a control that did not execute is a FAILURE; REVIEW only when every required control
executed and passed and the sole open items are disclosed, registered exceptions. Replaces the legacy WF-6 behaviour (absent controls => REVIEW)."""

STATES = ("PASS", "FAIL", "NOT_EVALUATED")

REQUIRED_CONTROLS = (
    "run_id_identity", "output_identity", "tolerance_policy", "client_sheet_presence", "client_error_scan",
    "pivot_integrity", "source_row_counts", "reconciliation_inr100", "audit_write", "pair_integrity",
)


def normalise_state(raw):
    s = str(raw).strip().upper() if raw is not None else ""
    return s if s in STATES else "NOT_EVALUATED"          # anything unrecognised is NOT evaluated


def decide_status(results, *, required=REQUIRED_CONTROLS, disclosed_items=()):
    """results: {control_name: 'PASS'|'FAIL'|'NOT_EVALUATED'|other}. Returns (status, reasons) with status in PASS|REVIEW|FAIL."""
    reasons = []
    if not isinstance(results, dict) or not results:
        return "FAIL", ["CONTROL_DATA_MISSING"]
    for name in required:
        if name not in results:
            reasons.append(f"CONTROL_ABSENT:{name}")
            continue
        st = normalise_state(results[name])
        if st == "NOT_EVALUATED":
            reasons.append(f"CONTROL_NOT_EVALUATED:{name}")
        elif st == "FAIL":
            reasons.append(f"CONTROL_FAILED:{name}")
    if reasons:
        return "FAIL", reasons
    return ("REVIEW", [f"DISCLOSED_ITEM:{d}" for d in disclosed_items]) if disclosed_items else ("PASS", [])
