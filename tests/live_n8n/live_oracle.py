"""Derives the EXPECTED results of the live n8n cases from the authoritative Python oracle (parent repo, read-only import, no bytecode) and writes
<out>/cases_meta.json, <out>/stage.jsonl (rows to stage), <out>/oracle_wf01.json, <out>/oracle_wf02.json and <out>/expected.json, which also embeds the
hand-written EXPECTED_MANUAL and CHECKS that the oracle agrees with it (so the expectation is fixed BEFORE any n8n execution).
Usage: python -I -B live_oracle.py <out_dir>"""
import json
import os
import sys

sys.dont_write_bytecode = True
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.join(os.path.dirname(HERE), "sqlharness"))

from live_cases import CASES, EXPECTED_MANUAL                                  # noqa: E402
from wf01_cases import stage_cell                                              # noqa: E402
import wf02_oracle as w2                                                       # noqa: E402  (also puts the parent repo on sys.path read-only)
from phase1.wf0_logic import run_wf0_1, run_wf0_2                              # noqa: E402


def main(out):
    os.makedirs(out, exist_ok=True)
    meta, o1, o2, checks = [], {}, {}, []
    with open(os.path.join(out, "stage.jsonl"), "w", encoding="utf-8", newline="\n") as sf:
        for c in CASES:
            srcs = [("FBL3N", c["fbl3n"]), ("KE5Z", c["ke5z"])] + ([("RAW_TB", c["raw_tb"])] if c["raw_tb"] else [])
            for src, rows in srcs:
                for i, row in enumerate(rows, start=1):
                    cells = [stage_cell(v) for v in row]
                    sf.write(json.dumps({"case": c["id"], "source": src, "row": i, "cells": cells + [None] * (50 - len(cells))}) + "\n")
            meta.append({"name": c["id"], "workflow": c["workflow"], "kind": c["kind"], "note": c["note"], "company_code": c["company_code"], "period": c["period"],
                         "sources": [s for s, _ in srcs], "rows": {s: len(r) for s, r in srcs}})
            ctx = w2._ctx("ORACLE-" + c["id"], c["company_code"], c["period"])
            r1 = run_wf0_1(fbl3n_rows=c["fbl3n"], ke5z_rows=c["ke5z"], run_context=ctx, project_cfg=w2.PCFG, wf0_cfg=w2.WF0_CFG, fbl3n_source_file="s", ke5z_source_file="s")
            d = r1.as_dict()
            o1[c["id"]] = {"status": d["status"], "proceed": d["proceed"], "validation_summary": d["validation_summary"], "cleanup_summary": d["cleanup_summary"],
                           "aggregation_summary": d["aggregation_summary"], "limitation_count": len(d["input_contract_limitations"]),
                           "findings": [{k: e[k] for k in ("code", "severity", "source", "sheet", "row", "field")} for e in d["validation_errors"]],
                           "aggregated_source": d["aggregated_source"]}
            m = EXPECTED_MANUAL[c["id"]]["wf01"]
            blocking = [e for e in d["validation_errors"] if e["severity"] == "BLOCKING"]
            checks.append({"case": c["id"], "check": "oracle WF-0.1 status/proceed == hand-written expectation", "ok": d["status"] == m["status"] and d["proceed"] == m["proceed"]})
            if "blocking" in m:
                checks.append({"case": c["id"], "check": "oracle WF-0.1 blocking count == expectation", "ok": len(blocking) == m["blocking"]})
            if "amounts" in m:
                got = {"%s|%s|%s" % (r["gl"], r["profit_centre"], r["source"]): "%.3f" % r["amount"] for r in d["aggregated_source"]}
                checks.append({"case": c["id"], "check": "oracle aggregated amounts == hand-calculated amounts", "ok": got == m["amounts"]})
            if "blocking_rows" in m:
                checks.append({"case": c["id"], "check": "oracle blocking finding rows == expectation", "ok": {e["code"]: e["row"] for e in blocking} == m["blocking_rows"]})
            if c["raw_tb"]:
                e2 = run_wf0_2(raw_tb_rows=c["raw_tb"], aggregated_source=r1.aggregated_source, run_context=ctx, project_cfg=w2.PCFG, wf0_cfg=w2.WF0_CFG, raw_tb_source_file="s", wf01_proceed=r1.proceed)
                x = e2.as_dict()
                o2[c["id"]] = {"wf01_status": r1.status, "status": x["status"], "proceed": x["proceed"], "validation_summary": x["validation_summary"], "cleanup_summary": x["cleanup_summary"],
                               "reconciliation_summary": x["reconciliation_summary"], "limitation_count": len(x["input_contract_limitations"]),
                               "findings": [{k: e[k] for k in ("code", "severity", "source", "sheet", "row", "field")} for e in x["validation_errors"]],
                               "enriched_rows": [{k: r[k] for k in ("gl", "nature", "g", "h", "i", "j", "k", "m", "plant_values", "plant_total", "ac", "recon_status", "source_row", "short_text")} for r in x["enriched_rows"]]}
                w = EXPECTED_MANUAL[c["id"]]["wf02"]
                bl2 = [e for e in x["validation_errors"] if e["severity"] == "BLOCKING"]
                checks.append({"case": c["id"], "check": "oracle WF-0.2 status/proceed/blocking == expectation", "ok": x["status"] == w["status"] and x["proceed"] == w["proceed"] and len(bl2) == w["blocking"]})
                checks.append({"case": c["id"], "check": "oracle WF-0.2 PL/BS/pass/fail counts == expectation",
                               "ok": (x["reconciliation_summary"]["pl_row_count"], x["reconciliation_summary"]["bs_row_count"], x["reconciliation_summary"]["reconciliation_pass_count"],
                                      x["reconciliation_summary"]["reconciliation_fail_count"]) == (w["pl_rows"], w["bs_rows"], w["recon_pass"], w["recon_fail"])})
                ac = {str(r["gl"]): "%.3f" % r["ac"] for r in x["enriched_rows"] if r["nature"] == "PL"}
                checks.append({"case": c["id"], "check": "oracle AC per PL GL == hand-calculated AC", "ok": ac == w["ac"]})
    for fn, obj in (("cases_meta.json", meta), ("oracle_wf01.json", o1), ("oracle_wf02.json", o2)):
        json.dump(obj, open(os.path.join(out, fn), "w", encoding="utf-8", newline="\n"), indent=1, sort_keys=True)
    exp = {"purpose": "expectations fixed BEFORE the n8n executions", "expected_manual": EXPECTED_MANUAL, "oracle_agrees_with_manual": all(c["ok"] for c in checks), "checks": checks}
    json.dump(exp, open(os.path.join(out, "expected.json"), "w", encoding="utf-8", newline="\n"), indent=1, sort_keys=True)
    print("cases:", len(CASES), "| oracle agrees with hand-written expectations:", exp["oracle_agrees_with_manual"], "|", sum(1 for c in checks if c["ok"]), "/", len(checks), "checks")
    for c in checks:
        if not c["ok"]:
            print("  MISMATCH", c)
    return 0 if exp["oracle_agrees_with_manual"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
