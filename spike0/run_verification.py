"""Guarded verification runner. For each job: (1) fail-closed result validation (result_guard), (2) independent recomputation and comparison
(verify_spike0 functions, INR 100 on exact values).  A test is PASS only if the guard AND the comparison pass; any exception => FAIL.
Usage: python -B run_verification.py <job> <input_name> [passes]"""
import sys, os, json, traceback
sys.dont_write_bytecode = True
import result_guard as rg
import verify_spike0 as v
from spike0_common import *

DUMP_KEYS = ["Mapping !A1:J32", "Plant wise income and exp pivot!A1:P27", "PL INR !B5:C44", "Current month PL!A1:K12", "Current month PL!F6:K304",
             "PL !A5:F27", "BS !A4:K14", "Plant wise!A1:D12", "Plant wise P&L!A1:C9"]


def guarded(name, fn, *a):
    try:
        out = fn(*a)
        return out
    except Exception as e:  # fail closed
        return {"PASS": False, "error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc().splitlines()[-3:]}


def main(job, input_name, passes):
    rows = make_dataset()
    j, g = rg.load_result(job)
    result = {"job": job, "guard_findings_failed": [], "tests": {}}
    if j is None:
        result["guard_findings_failed"] = g.failed()
        result["verdict"] = "FAIL (result unreadable)"
        save_json(result, f"verify_{job}.json"); print(result["verdict"], g.failed()); return result
    rg.validate(job, j, g, input_name=input_name, expect="OK", require_refresh=True, passes=passes, require_dump_keys=DUMP_KEYS)
    result["guard_findings_failed"] = g.failed()
    result["guard_ok"] = g.ok
    # second-refresh consistency (R8-excel): digests of every dumped range must be identical across passes
    rp = (j.get("steps") or {}).get("refresh_passes") or []
    cons = {"passes": len(rp), "identical_digests": None, "digests": None}
    if len(rp) >= 2:
        d0 = rp[0].get("digests") or {}
        cons["identical_digests"] = all((p.get("digests") or {}) == d0 and len(d0) > 0 for p in rp[1:])
        cons["digests"] = d0
        cons["refresh_dates_advance"] = all(rp[i + 1]["cache_refresh_dates"][0] > rp[i]["cache_refresh_dates"][0] for i in range(len(rp) - 1))
    result["tests"]["R8_second_refresh_consistency"] = {"PASS": bool(cons.get("identical_digests")) and bool(cons.get("refresh_dates_advance")), **cons}
    if g.ok:
        for name, fn in (("R2_pivot_creation", v.r2_pivot_creation), ("R3_refresh", v.r3_refresh), ("R5_formula_recalc", v.r5_recalc),
                         ("R6_getpivotdata", v.r6_getpivotdata), ("R7_reconciliation_inr100", v.r7_reconciliation)):
            result["tests"][name] = guarded(name, fn, j, rows)
    else:
        for name in ("R2_pivot_creation", "R3_refresh", "R5_formula_recalc", "R6_getpivotdata", "R7_reconciliation_inr100"):
            result["tests"][name] = {"PASS": False, "blocked_by_guard": True}
    result["verdict"] = "PASS" if g.ok and all(t.get("PASS") for t in result["tests"].values()) else "FAIL"
    p = save_json(result, f"verify_{job}.json")
    print("guard_ok:", g.ok, "| failed guard checks:", [f["check"] for f in g.failed()])
    for k, t in result["tests"].items():
        print(f"{k:32s} PASS={t.get('PASS')}" + (f"  error={t.get('error')}" if t.get("error") else ""))
    print("verdict:", result["verdict"], "->", p)
    return result


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else None)
