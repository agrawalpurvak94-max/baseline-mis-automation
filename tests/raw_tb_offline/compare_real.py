"""Three-way comparison on the REAL data:  (1) original n8n JavaScript  vs  (2) Python oracle  vs  (3) the historical reference (RAW TBL N:AB / K / M / AC / Nature and the
two pivot sheets of the working workbook).  Pure Python, deterministic.  Usage: python -I -B compare_real.py <out_dir> <js_results.json> <oracle.json> <report.json>
(<out_dir> holds inputs/reference.json)."""
import json
import sys
from collections import Counter, defaultdict
from decimal import Decimal

UNIT = ["1410", "1120", "1130", "1150", "1460", "1700", "1715", "1799", "1000", "1010", "1900", "1910", "1170", "1180", "1510"]
TOL = Decimal("0.001")


def D(x):
    return Decimal(repr(x)) if isinstance(x, float) else Decimal(str(x))


def fkey(f):
    # `sheet` is a TRANSPORT label (the n8n JS records the Google tab name, the oracle the logical source name) - not part of the business finding
    return (f["code"], f["severity"], f["source"], f.get("row"), f.get("field"))


def js_vs_oracle(js, orc):
    probs = []
    j1, o1 = js["wf01_result"], orc["wf01"]
    for k, v in o1["validation_summary"].items():
        if D(j1["validation_summary"][k]) != D(v):
            probs.append(f"WF-0.1 summary {k}: js={j1['validation_summary'][k]} oracle={v}")
    key = lambda r: (r["gl"], str(r["profit_centre"]), r["source"], r["expected_source"], r["source_decision"], r["validation_status"], r["exception_code"])
    ja = {key(r): D(r["amount"]) for r in j1["aggregated_source"]}
    oa = {key(r): D(r["amount"]) for r in o1["aggregated_source"]}
    if set(ja) != set(oa):
        probs.append(f"WF-0.1 aggregated keys differ: only-js={sorted(set(ja) - set(oa))[:3]} only-oracle={sorted(set(oa) - set(ja))[:3]}")
    probs += [f"WF-0.1 amount {k}: js={ja[k]} oracle={oa[k]}" for k in set(ja) & set(oa) if abs(ja[k] - oa[k]) > TOL][:5]
    if Counter(fkey(f) for f in j1["validation_errors"]) != Counter(fkey(f) for f in o1["validation_errors"]):
        probs.append("WF-0.1 findings differ")
    j2, o2 = js["wf02_result"], orc["wf02"]
    for k, v in o2["validation_summary"].items():
        if D(j2["validation_summary"][k]) != D(v):
            probs.append(f"WF-0.2 summary {k}: js={j2['validation_summary'][k]} oracle={v}")
    if Counter(fkey(f) for f in j2["validation_errors"]) != Counter(fkey(f) for f in o2["validation_errors"]):
        probs.append("WF-0.2 findings differ")
    je = {r["source_row"]: r for r in js["wf02_enriched"]}
    oe = {r["source_row"]: r for r in o2["enriched_rows"]}
    if set(je) != set(oe):
        probs.append("WF-0.2 enriched row sets differ")
    for sr in set(je) & set(oe):
        a, b = je[sr], oe[sr]
        if (a["gl"], a["nature"], a["recon_status"]) != (b["gl"], b["nature"], b["recon_status"]):
            probs.append(f"row {sr}: gl/nature/status differ")
        for f in ("g", "h", "i", "j", "k", "m", "plant_total", "ac"):
            if abs(D(a[f]) - D(b[f])) > TOL:
                probs.append(f"row {sr} {f}: js={a[f]} oracle={b[f]}")
        for pc in UNIT:
            x, y = a["plant_values"].get(pc), b["plant_values"].get(pc)
            if (x is None) != (y is None) or (x is not None and abs(D(x) - D(y)) > TOL):
                probs.append(f"row {sr} pc {pc}: js={x} oracle={y}")
    return probs


def vs_reference(ref, orc):
    """Generated (oracle == js) vs the historical RAW TBL."""
    gen = {r["gl"]: r for r in orc["wf02"]["enriched_rows"]}
    rows = ref["rows"]
    out = {"reference_rows": len(rows), "generated_rows": len(gen), "nature_differences": [], "k_differences": [], "m_differences": [], "cell_equal": 0, "cell_differ": [], "cell_ref_only": [], "cell_gen_only": [],
           "gl_missing_in_generated": [], "gl_extra_in_generated": sorted(set(gen) - {r["gl"] for r in rows}), "ac_reference_nonzero": [], "plant_total_by_pc": {}}
    for r in rows:
        g = gen.get(r["gl"])
        if g is None:
            out["gl_missing_in_generated"].append(r["gl"])
            continue
        if r["nature"] != g["nature"]:
            out["nature_differences"].append({"gl": r["gl"], "reference": r["nature"], "generated": g["nature"], "sheet_row": r["sheet_row"]})
        if r["k"] is not None and abs(D(r["k"]) - D(g["k"])) > TOL:
            out["k_differences"].append({"gl": r["gl"], "reference": r["k"], "generated": g["k"]})
        if r["m"] is not None and abs(D(r["m"]) - D(g["m"])) > TOL:
            out["m_differences"].append({"gl": r["gl"], "reference": r["m"], "generated": g["m"]})
        for pc in UNIT:
            rv, gv = r["plant"].get(pc), g["plant_values"].get(pc)
            rv = None if rv in (None, "") else rv
            if rv is None and gv is None:
                continue
            if rv is not None and gv is not None:
                if abs(D(rv) - D(gv)) <= TOL:
                    out["cell_equal"] += 1
                else:
                    out["cell_differ"].append({"gl": r["gl"], "pc": pc, "reference": rv, "generated": gv})
            elif rv is not None:
                out["cell_ref_only"].append({"gl": r["gl"], "pc": pc, "reference": rv})
            else:
                out["cell_gen_only"].append({"gl": r["gl"], "pc": pc, "generated": gv})
        if r["ac"] not in (None, 0) and abs(D(r["ac"])) > Decimal("0.001"):
            out["ac_reference_nonzero"].append({"gl": r["gl"], "ac": r["ac"]})
    tot_ref, tot_gen = defaultdict(Decimal), defaultdict(Decimal)
    for r in rows:
        for pc in UNIT:
            if r["plant"].get(pc) not in (None, ""):
                tot_ref[pc] += D(r["plant"][pc])
    for g in gen.values():
        for pc in UNIT:
            if g["plant_values"].get(pc) is not None:
                tot_gen[pc] += D(g["plant_values"][pc])
    out["plant_total_by_pc"] = {pc: {"reference": str(tot_ref[pc]), "generated": str(tot_gen[pc]), "diff": str(tot_gen[pc] - tot_ref[pc])} for pc in UNIT}
    return out


def pivot_check(ref_pivot, aggregated, source, gl_filter=None):
    """Historical pivot sheet (GL rows x profit-centre columns) vs the generated aggregates of one source."""
    hdr = ref_pivot[3]
    pcs = [str(x) for x in hdr[1:-1]]
    piv = {}
    for row in ref_pivot[4:]:
        if not row or str(row[0]).strip() in ("", "Grand Total"):
            continue
        for pc, v in zip(pcs, row[1:-1]):
            if v not in (None, ""):
                piv[(int(row[0]), pc)] = D(v)
    gen = {(r["gl"], str(r["profit_centre"])): D(r["amount"]) for r in aggregated if r["source"] == source}
    only_p = sorted(set(piv) - set(gen))
    only_g = sorted(set(gen) - set(piv))
    diff = [(k, str(piv[k]), str(gen[k])) for k in set(piv) & set(gen) if abs(piv[k] - gen[k]) > TOL]
    return {"pivot_cells": len(piv), "generated_cells": len(gen), "equal": len(set(piv) & set(gen)) - len(diff), "differ": diff[:10], "differ_n": len(diff), "only_in_pivot": only_p[:10], "only_in_generated": only_g[:10]}


def main(d, js_p, or_p, rep_p):
    js, orc = json.load(open(js_p, encoding="utf-8")), json.load(open(or_p, encoding="utf-8"))
    ref = json.load(open(d + "/inputs/reference.json", encoding="utf-8"))
    rep = {"js_vs_oracle": js_vs_oracle(js, orc), "vs_reference": vs_reference(ref, orc)}
    agg = orc["wf01"]["aggregated_source"]
    rep["pivot_fbl3n"] = pivot_check(ref["pivot_fbl3n"], agg, "FBL3N")
    rep["pivot_dep_vs_ke5z"] = pivot_check(ref["pivot_dep"], agg, "KE5Z")
    json.dump(rep, open(rep_p, "w", encoding="utf-8", newline="\n"), indent=1, default=str)
    r = rep["vs_reference"]
    print("JS vs oracle problems:", len(rep["js_vs_oracle"]))
    print("reference: rows", r["reference_rows"], "generated", r["generated_rows"], "| nature diffs", r["nature_differences"], "| K diffs", len(r["k_differences"]), "| M diffs", len(r["m_differences"]))
    print("cells: equal", r["cell_equal"], "differ", len(r["cell_differ"]), "ref-only", len(r["cell_ref_only"]), "gen-only", len(r["cell_gen_only"]), "| GL missing", r["gl_missing_in_generated"], "extra", r["gl_extra_in_generated"])
    print("pivot FBL3N:", {k: v for k, v in rep["pivot_fbl3n"].items() if k != "differ"}, "\npivot Dep vs KE5Z:", {k: v for k, v in rep["pivot_dep_vs_ke5z"].items() if k != "differ"})
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:5]))
