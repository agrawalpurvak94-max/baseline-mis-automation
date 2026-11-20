"""Runs the authoritative WF-0.1 Python oracle (parent repo, READ-ONLY import by path, no bytecode written) on the synthetic cases and writes
  <out>/cases_meta.json   case list (name, company, period, row counts)
  <out>/stage.jsonl       one line per staged row: {case, source, row, cells[50]}  (text cells; row 1 = header)
  <out>/oracle.json       oracle results per case
Usage: python -I -B wf01_oracle.py <out_dir>        (the parent repo is only imported, never written)"""
import json
import os
import sys

sys.dont_write_bytecode = True
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
from parent_layout import GOOGLE_ROOT                                  # noqa: E402  (where the parent keeps the Google MIS project; layout-tolerant, read-only)
sys.path.insert(1, GOOGLE_ROOT)

from wf01_cases import build_cases, stage_cell                       # noqa: E402
from phase1.config import load_config                                 # noqa: E402
from phase1.wf0_logic import (RunContext, ReportingPeriod, load_wf0_config, DEFAULT_WF0_CONFIG_PATH, run_wf0_1)   # noqa: E402


def main(out):
    os.makedirs(out, exist_ok=True)
    wf0_cfg = load_wf0_config(DEFAULT_WF0_CONFIG_PATH)
    pcfg = load_config()
    cases = build_cases()
    meta, results = [], {}
    with open(os.path.join(out, "stage.jsonl"), "w", encoding="utf-8", newline="\n") as sf:
        for c in cases:
            for src, rows in (("FBL3N", c["fbl3n"]), ("KE5Z", c["ke5z"])):
                for i, row in enumerate(rows, start=1):
                    cells = [stage_cell(v) for v in row]
                    if len(cells) > 50:
                        raise SystemExit("case row wider than 50 columns")
                    sf.write(json.dumps({"case": c["name"], "source": src, "row": i, "cells": cells + [None] * (50 - len(cells))}) + "\n")
            meta.append({"name": c["name"], "note": c["note"], "company_code": c["company_code"], "period": c["period"],
                         "fbl3n_rows": len(c["fbl3n"]), "ke5z_rows": len(c["ke5z"])})
            rp = None
            if c["period"]:
                p = c["period"]
                rp = ReportingPeriod(label=p["label"], fy_start=p["fy_start"], period_end=p["period_end"],
                                     ke5z_period_from=p["ke5z_period_from"], ke5z_period_to=p["ke5z_period_to"])
            res = run_wf0_1(fbl3n_rows=c["fbl3n"], ke5z_rows=c["ke5z"], run_context=RunContext(run_id="ORACLE-" + c["name"], company_code=c["company_code"], reporting_period=rp),
                            project_cfg=pcfg, wf0_cfg=wf0_cfg, fbl3n_source_file="synthetic", ke5z_source_file="synthetic")
            d = res.as_dict()
            results[c["name"]] = {
                "status": d["status"], "proceed": d["proceed"], "validation_summary": d["validation_summary"], "cleanup_summary": d["cleanup_summary"],
                "aggregation_summary": d["aggregation_summary"], "limitation_count": len(d["input_contract_limitations"]),
                "findings": [{k: e[k] for k in ("code", "severity", "source", "sheet", "row", "field")} for e in d["validation_errors"]],
                "aggregated_source": d["aggregated_source"],
            }
    with open(os.path.join(out, "cases_meta.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(meta, f, indent=1)
    with open(os.path.join(out, "oracle.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(results, f, indent=1, sort_keys=True)
    print("oracle cases:", len(cases), "->", out)


if __name__ == "__main__":
    main(sys.argv[1])
