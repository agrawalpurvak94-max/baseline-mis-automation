"""Compares the oracle result to the SQL result per case (pure Python, deterministic; used by the harness run and by the pytest that re-checks the recorded evidence).
Parity contract (docs/design/02 section B, 07 section 3): status/proceed; findings as a multiset of (code, severity, source, sheet, row, field), excluding the
SQL-only OPMIS_INPUT_CONTRACT_LIMITATION rows (compared by count against the oracle's input_contract_limitations); the oracle's summary counters;
aggregated source rows within 0.0005 INR (amounts are 3-dp values)."""
import json
import sys
from collections import Counter
from decimal import Decimal

SUMMARY_KEYS = ["fbl3n_input_row_count", "fbl3n_cleaned_row_count", "fbl3n_excluded_row_count", "ke5z_input_row_count", "ke5z_cleaned_row_count", "ke5z_excluded_row_count",
                "fbl3n_aggregation_count", "ke5z_aggregation_count", "ke5z_routing_exclusion_count", "source_location_exception_count",
                "nonauthoritative_source_present_count", "blocking_error_count", "info_limitation_count"]
EXTRA_KEYS = {"fbl3n_blank_row_count": ("fbl3n", "blank_row_count"), "fbl3n_non_data_row_count": ("fbl3n", "non_data_row_count"),
              "ke5z_blank_row_count": ("ke5z", "blank_row_count"), "ke5z_non_data_row_count": ("ke5z", "non_data_row_count")}
LIMIT = "OPMIS_INPUT_CONTRACT_LIMITATION"
TOL = Decimal("0.0005")


def _fkey(f):
    return (f["code"], f["severity"], f["source"], f.get("sheet"), f.get("row"), f.get("field"))


def compare_case(name, o, s):
    problems = []
    res = s["result"]
    if o["status"] != res["status"]:
        problems.append(f"status oracle={o['status']} sql={res['status']}")
    if bool(o["proceed"]) != bool(res["proceed"]):
        problems.append(f"proceed oracle={o['proceed']} sql={res['proceed']}")
    if (s["run_step"]["status"], bool(s["run_step"]["proceed"])) != (o["status"], bool(o["proceed"])):
        problems.append("run_step row disagrees with the oracle status/proceed")
    of = Counter(_fkey(f) for f in o["findings"])
    sf_all = s["findings"]
    sf = Counter(_fkey(f) for f in sf_all if f["code"] != LIMIT)
    if of != sf:
        problems.append("findings differ: only-oracle=%s only-sql=%s" % (sorted((of - sf).items(), key=str)[:5], sorted((sf - of).items(), key=str)[:5]))
    lim = sum(1 for f in sf_all if f["code"] == LIMIT)
    if lim != o["limitation_count"]:
        problems.append(f"limitation count oracle={o['limitation_count']} sql={lim}")
    m = {x["metric"]: Decimal(x["value"]) for x in s["metrics"]}
    vs = o["validation_summary"]
    for k in SUMMARY_KEYS:
        if m.get(k) != Decimal(vs[k]):
            problems.append(f"metric {k} oracle={vs[k]} sql={m.get(k)}")
    for k, (src, key) in EXTRA_KEYS.items():
        if m.get(k) != Decimal(o["cleanup_summary"][src][key]):
            problems.append(f"metric {k} oracle={o['cleanup_summary'][src][key]} sql={m.get(k)}")
    if m.get("total_aggregated_records") != Decimal(o["aggregation_summary"]["total_aggregated_records"]):
        problems.append("total_aggregated_records differs")
    oa = {(r["gl"], str(r["profit_centre"]), r["source"]): r for r in o["aggregated_source"]}
    sa = {(int(r["gl"]), str(r["profit_centre"]), r["source"]): r for r in s["selection"]}
    if set(oa) != set(sa):
        problems.append("aggregated keys differ: only-oracle=%s only-sql=%s" % (sorted(set(oa) - set(sa))[:5], sorted(set(sa) - set(oa))[:5]))
    for k in set(oa) & set(sa):
        a, b = oa[k], sa[k]
        if abs(Decimal(repr(a["amount"])) - Decimal(b["amount"])) > TOL:
            problems.append(f"amount {k} oracle={a['amount']} sql={b['amount']}")
        for fld in ("expected_source", "source_decision", "validation_status", "exception_code"):
            if a[fld] != b[fld]:
                problems.append(f"{fld} {k} oracle={a[fld]} sql={b[fld]}")
    return problems


def compare_all(oracle, sql_results):
    report = {}
    for name, o in oracle.items():
        if name not in sql_results:
            report[name] = ["no SQL result for this case"]
            continue
        report[name] = compare_case(name, o, sql_results[name])
    # order independence: c02 is a shuffle of c01; all non-row-ref outcomes must be identical
    if "c01_clean_basic" in sql_results and "c02_clean_basic_shuffled" in sql_results:
        def sig(n):
            s = sql_results[n]
            return (sorted((x["gl"], x["profit_centre"], x["source"], x["amount"]) for x in s["selection"]),
                    sorted(Counter((f["code"], f["severity"], f["source"]) for f in s["findings"]).items()), s["result"]["status"])
        if sig("c01_clean_basic") != sig("c02_clean_basic_shuffled"):
            report["c02_clean_basic_shuffled"].append("order independence violated: SQL result differs between c01 and its shuffled copy")
    return report


if __name__ == "__main__":
    oracle = json.load(open(sys.argv[1], encoding="utf-8"))
    sql = json.load(open(sys.argv[2], encoding="utf-8-sig"))
    rep = compare_all(oracle, sql)
    out = {"cases": len(rep), "failed": sorted(k for k, v in rep.items() if v), "problems": rep}
    json.dump(out, open(sys.argv[3], "w", encoding="utf-8", newline="\n"), indent=1)
    print("cases", out["cases"], "failed", len(out["failed"]))
    for k in out["failed"]:
        print(" FAIL", k, rep[k][:6])
    sys.exit(1 if out["failed"] else 0)
