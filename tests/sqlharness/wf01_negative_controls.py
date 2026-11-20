"""Negative controls for the parity comparison: each deliberately corrupted SQL result MUST be detected (proves the comparison is not vacuous).
Usage: python -I -B wf01_negative_controls.py <dir containing oracle.json and sql_results.json> <out.json>"""
import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wf01_compare import compare_all   # noqa: E402


def run(d):
    o = json.load(open(os.path.join(d, "oracle.json"), encoding="utf-8"))
    s = json.load(open(os.path.join(d, "sql_results.json"), encoding="utf-8-sig"))
    base_failed = sum(1 for v in compare_all(o, s).values() if v)

    def mutate(fn):
        s2 = copy.deepcopy(s)
        fn(s2)
        return sum(1 for v in compare_all(o, s2).values() if v)

    real = lambda x: next(f for f in x["c03_validation_failures"]["findings"] if f["code"] == "WF0_INVALID_PROFIT_CENTRE")
    sel0 = lambda x: x["c01_clean_basic"]["selection"][0]
    tests = {
        "amount_off_by_0.001": lambda x: sel0(x).__setitem__("amount", str(float(sel0(x)["amount"]) + 0.001)),
        "drop_a_finding": lambda x: x["c03_validation_failures"]["findings"].remove(real(x)),
        "change_a_row_reference": lambda x: real(x).__setitem__("row", 99),
        "flip_status": lambda x: x["c01_clean_basic"]["result"].__setitem__("status", "FAIL"),
        "drop_a_selection_row": lambda x: x["c15_larger_population"]["selection"].pop(),
        "wrong_source_decision": lambda x: [r.__setitem__("source_decision", "AUTHORITATIVE_SOURCE_USED") for r in x["c07_source_selection"]["selection"]],
        "wrong_metric": lambda x: [m.__setitem__("value", "0") for m in x["c13_non_data_rows"]["metrics"] if m["metric"] == "ke5z_excluded_row_count"],
        "shuffled_copy_diverges": lambda x: x["c02_clean_basic_shuffled"]["selection"].pop(),
    }
    out = {"baseline_failed_cases": base_failed, "controls": {k: mutate(fn) for k, fn in tests.items()}}
    out["all_detected"] = base_failed == 0 and all(v > 0 for v in out["controls"].values())
    return out


if __name__ == "__main__":
    r = run(sys.argv[1])
    json.dump(r, open(sys.argv[2], "w", encoding="utf-8", newline="\n"), indent=1)
    print(json.dumps(r))
    sys.exit(0 if r["all_detected"] else 1)
