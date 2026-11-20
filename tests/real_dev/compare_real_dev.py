"""SQL (MedreichMIS_Dev, the real-data run) vs the Python oracle on the same staged rows, using the proven comparison modules, plus a cross-check against the RECORDED
output of the ORIGINAL n8n JavaScript on the same real data (docs/implementation/03_RAW_TB_OFFLINE_BASELINE.md).
Usage: python -I -B compare_real_dev.py <evidence_dir> <collected.json> <case_id> <js_results.json> <report.json>"""
import json
import os
import sys
from decimal import Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "sqlharness"))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "live_n8n"))
import wf01_compare      # noqa: E402
import wf02_compare      # noqa: E402
from verify_live import to_wf01, to_wf02   # noqa: E402


def rd(p):
    return json.load(open(p, encoding="utf-8-sig"))


def norm(case):
    for k in ("steps", "wf01_findings", "wf01_metrics", "selection", "wf02_findings", "wf02_metrics", "enriched", "enriched_pc", "events"):
        v = case.get(k)
        case[k] = [v] if isinstance(v, dict) and v else ([x for x in v if isinstance(x, dict) and x] if isinstance(v, list) else [])
    return case


def D(x):
    return Decimal(repr(x)) if isinstance(x, float) else Decimal(str(x))


def main(ev, collected_p, case, js_p, out_p):
    col = rd(collected_p)
    c = norm(col["cases"][case])
    o1, o2 = rd(os.path.join(ev, "oracle", "oracle_wf01.json")), rd(os.path.join(ev, "oracle", "oracle_wf02.json"))
    p1 = wf01_compare.compare_case(case, o1[case], to_wf01(c))
    p2 = wf02_compare.compare_case(case, o2[case], to_wf02(c))
    # cross-check with the original n8n JavaScript's recorded output on the same real data
    js = rd(js_p)
    jsa = {(r["gl"], str(r["profit_centre"]), r["source"]): D(r["amount"]) for r in js["wf01_result"]["aggregated_source"]}
    sqa = {(int(r["gl"]), str(r["profit_centre"]), r["source"]): D(r["amount"]) for r in c["selection"]}
    jse = {r["gl"]: r for r in js["wf02_enriched"]}
    pcs = {}
    for r in c["enriched_pc"]:
        pcs.setdefault(int(r["source_row"]), {})[str(r["profit_centre"])] = D(r["amount"])
    js_diff = [k for k in set(jsa) | set(sqa) if k not in jsa or k not in sqa or abs(jsa[k] - sqa[k]) > Decimal("0.0005")]
    cell_diff = []
    for e in c["enriched"]:
        j = jse.get(int(e["gl"]))
        if j is None:
            cell_diff.append(("missing gl in js", e["gl"]))
            continue
        for pc, v in j["plant_values"].items():
            s = pcs.get(int(e["source_row"]), {}).get(pc)
            if (v is None) != (s is None) or (v is not None and abs(D(v) - s) > Decimal("0.0005")):
                cell_diff.append((e["gl"], pc, v, str(s)))
        for f in ("k", "m", "ac"):
            if abs(D(j[f]) - D(e[f])) > Decimal("0.0005"):
                cell_diff.append((e["gl"], f, j[f], e[f]))
        if j["recon_status"] != e["recon_status"]:
            cell_diff.append((e["gl"], "recon_status", j["recon_status"], e["recon_status"]))
    steps = {s["workflow_code"]: s for s in c["steps"]}
    rep = {"case": case, "run_id": c["run_id"], "data_classification": c["run"].get("data_classification"), "wf01_step": steps.get("WF-0.1"), "wf02_step": steps.get("WF-0.2"),
           "sql_vs_oracle_wf01": p1, "sql_vs_oracle_wf02": p2, "sql_vs_original_js_aggregates_diff": js_diff[:10], "sql_vs_original_js_raw_tb_diff": cell_diff[:10],
           "counts": {"aggregated_records_sql": len(sqa), "aggregated_records_js": len(jsa), "enriched_rows_sql": len(c["enriched"]), "plant_cells_sql": len(c["enriched_pc"]),
                      "findings_wf01": len(c["wf01_findings"]), "findings_wf02": len(c["wf02_findings"])}}
    rep["ok"] = not (p1 or p2 or js_diff or cell_diff)
    json.dump(rep, open(out_p, "w", encoding="utf-8", newline="\n"), indent=1, default=str)
    print(json.dumps({k: v for k, v in rep.items() if k not in ("wf01_step", "wf02_step")}, default=str)[:1500])
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:6]))
