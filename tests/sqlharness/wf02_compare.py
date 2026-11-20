"""WF-0.2 oracle-vs-SQL comparison (pure Python, deterministic). Contract: status/proceed; findings multiset (code, severity, source, sheet, row, field)
excluding OPMIS_INPUT_CONTRACT_LIMITATION (compared by count); the oracle's summary counters; every enriched row (GL, Nature, G/H/I/J/K/M, plant total, AC,
recon status) and every profit-centre cell (blank in the oracle = ABSENT row in SQL) within 0.0005 INR."""
import json
import sys
from collections import Counter
from decimal import Decimal

LIMIT = "OPMIS_INPUT_CONTRACT_LIMITATION"
TOL = Decimal("0.0005")
UNIT_ORDER = ["1410", "1120", "1130", "1150", "1460", "1700", "1715", "1799", "1000", "1010", "1900", "1910", "1170", "1180", "1510"]
SUMMARY = {"raw_tb_input_row_count": "raw_tb_input_row_count", "raw_tb_cleaned_row_count": "raw_tb_cleaned_row_count", "raw_tb_excluded_row_count": "raw_tb_excluded_row_count",
           "raw_tb_enriched_row_count": "raw_tb_enriched_row_count", "aggregated_source_record_count": "aggregated_source_record_count",
           "aggregated_source_matched_count": "aggregated_source_matched_count", "blocking_error_count": "blocking_error_count", "info_limitation_count": "info_limitation_count"}
RECON = {"tolerance_inr": "tolerance_inr", "pl_row_count": "pl_row_count", "bs_row_count": "bs_row_count", "reconciliation_pass_count": "reconciliation_pass_count",
         "reconciliation_fail_count": "reconciliation_fail_count", "rows_with_at_least_one_missing_join": "rows_with_at_least_one_missing_join"}


def _fkey(f):
    return (f["code"], f["severity"], f["source"], f.get("sheet"), f.get("row"), f.get("field"))


def D(x):
    return Decimal(repr(x)) if isinstance(x, float) else Decimal(str(x))


def compare_case(name, o, s):
    problems = []
    res = s["result"]
    if o["status"] != res["status"]:
        problems.append(f"status oracle={o['status']} sql={res['status']}")
    if bool(o["proceed"]) != bool(res["proceed"]):
        problems.append("proceed differs")
    if o["wf01_status"] != s["wf01"]["status"]:
        problems.append(f"WF-0.1 status oracle={o['wf01_status']} sql={s['wf01']['status']}")
    if (s["run_step"]["status"], bool(s["run_step"]["proceed"])) != (o["status"], bool(o["proceed"])):
        problems.append("run_step row disagrees with the oracle")
    of = Counter(_fkey(f) for f in o["findings"])
    sf_all = s["findings"]
    sf = Counter(_fkey(f) for f in sf_all if f["code"] != LIMIT)
    if of != sf:
        problems.append("findings differ: only-oracle=%s only-sql=%s" % (sorted((of - sf).items(), key=str)[:5], sorted((sf - of).items(), key=str)[:5]))
    lim = sum(1 for f in sf_all if f["code"] == LIMIT)
    if lim != o["limitation_count"]:
        problems.append(f"limitation count oracle={o['limitation_count']} sql={lim}")
    m = {x["metric"]: Decimal(x["value"]) for x in s["metrics"]}
    for k in SUMMARY:
        if m.get(k) != D(o["validation_summary"][k]):
            problems.append(f"metric {k} oracle={o['validation_summary'][k]} sql={m.get(k)}")
    for k in RECON:
        if m.get(k) != D(o["reconciliation_summary"][k]):
            problems.append(f"metric {k} oracle={o['reconciliation_summary'][k]} sql={m.get(k)}")
    cs = o["cleanup_summary"]
    for k, key in (("raw_tb_blank_row_count", "blank_row_count"), ("raw_tb_non_data_row_count", "non_data_row_count")):
        if key in cs and m.get(k) != D(cs[key]):
            problems.append(f"metric {k} oracle={cs[key]} sql={m.get(k)}")
    if "header_row" in cs and m.get("raw_tb_header_row") != D(cs["header_row"]):
        problems.append(f"header row oracle={cs['header_row']} sql={m.get('raw_tb_header_row')}")
    oe = {r["source_row"]: r for r in o["enriched_rows"]}
    se = {int(r["source_row"]): r for r in s["enriched"]}
    if set(oe) != set(se):
        problems.append("enriched rows differ: only-oracle=%s only-sql=%s" % (sorted(set(oe) - set(se))[:5], sorted(set(se) - set(oe))[:5]))
    pcs = {}
    for r in s["enriched_pc"]:
        pcs.setdefault(int(r["source_row"]), {})[str(r["profit_centre"])] = D(r["amount"])
    for row in set(oe) & set(se):
        a, b = oe[row], se[row]
        if a["gl"] != int(b["gl"]) or a["nature"] != b["nature"] or a["recon_status"] != b["recon_status"]:
            problems.append(f"row {row}: gl/nature/status oracle={(a['gl'], a['nature'], a['recon_status'])} sql={(b['gl'], b['nature'], b['recon_status'])}")
        for fld in ("g", "h", "i", "j", "k", "m", "plant_total", "ac"):
            if abs(D(a[fld]) - D(b[fld])) > TOL:
                problems.append(f"row {row} {fld} oracle={a[fld]} sql={b[fld]}")
        ov = {pc: v for pc, v in a["plant_values"].items() if v is not None}
        sv = pcs.get(row, {})
        if set(ov) != set(sv):
            problems.append(f"row {row}: populated profit centres differ oracle={sorted(ov)} sql={sorted(sv)}")
        for pc in set(ov) & set(sv):
            if abs(D(ov[pc]) - sv[pc]) > TOL:
                problems.append(f"row {row} pc {pc} oracle={ov[pc]} sql={sv[pc]}")
    return problems


def compare_all(oracle, sql_results):
    return {name: (compare_case(name, o, sql_results[name]) if name in sql_results else ["no SQL result for this case"]) for name, o in oracle.items()}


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
