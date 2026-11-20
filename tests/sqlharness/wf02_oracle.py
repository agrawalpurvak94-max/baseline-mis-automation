"""Runs the authoritative WF-0.1 + WF-0.2 Python oracles (parent repo, READ-ONLY import by path, no bytecode) on the synthetic WF-0.2 cases and writes
cases_meta.json, stage.jsonl (FBL3N / KE5Z / RAW_TB rows) and oracle.json into <out_dir>.   Usage: python -I -B wf02_oracle.py <out_dir>"""
import json
import os
import sys

sys.dont_write_bytecode = True
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
from parent_layout import GOOGLE_ROOT                                   # noqa: E402  (where the parent keeps the Google MIS project; layout-tolerant, read-only)
sys.path.insert(1, GOOGLE_ROOT)

from wf01_cases import stage_cell                                      # noqa: E402
from wf02_cases import build_cases                                     # noqa: E402
from phase1.config import load_config                                  # noqa: E402
from phase1.wf0_logic import (RunContext, ReportingPeriod, load_wf0_config, DEFAULT_WF0_CONFIG_PATH, run_wf0_1, run_wf0_2)   # noqa: E402

WF0_CFG = load_wf0_config(DEFAULT_WF0_CONFIG_PATH)
PCFG = load_config()


def _ctx(run_id, company, period):
    rp = None
    if period:
        rp = ReportingPeriod(label=period["label"], fy_start=period["fy_start"], period_end=period["period_end"],
                             ke5z_period_from=period["ke5z_period_from"], ke5z_period_to=period["ke5z_period_to"])
    return RunContext(run_id=run_id, company_code=company, reporting_period=rp)


def agg_for(f, k, period, company):
    r = run_wf0_1(fbl3n_rows=f, ke5z_rows=k, run_context=_ctx("AGG", company, period), project_cfg=PCFG, wf0_cfg=WF0_CFG, fbl3n_source_file="s", ke5z_source_file="s")
    return [x.as_dict() for x in r.aggregated_source]


def main(out):
    os.makedirs(out, exist_ok=True)
    cases = build_cases(agg_for)
    meta, results = [], {}
    with open(os.path.join(out, "stage.jsonl"), "w", encoding="utf-8", newline="\n") as sf:
        for c in cases:
            for src, rows in (("FBL3N", c["fbl3n"]), ("KE5Z", c["ke5z"]), ("RAW_TB", c["raw_tb"])):
                for i, row in enumerate(rows, start=1):
                    cells = [stage_cell(v) for v in row]
                    assert len(cells) <= 50
                    sf.write(json.dumps({"case": c["name"], "source": src, "row": i, "cells": cells + [None] * (50 - len(cells))}) + "\n")
            meta.append({"name": c["name"], "note": c["note"], "company_code": c["company_code"], "period": c["period"],
                         "fbl3n_rows": len(c["fbl3n"]), "ke5z_rows": len(c["ke5z"]), "raw_tb_rows": len(c["raw_tb"])})
            ctx = _ctx("ORACLE-" + c["name"], c["company_code"], c["period"])
            r1 = run_wf0_1(fbl3n_rows=c["fbl3n"], ke5z_rows=c["ke5z"], run_context=ctx, project_cfg=PCFG, wf0_cfg=WF0_CFG, fbl3n_source_file="s", ke5z_source_file="s")
            r2 = run_wf0_2(raw_tb_rows=c["raw_tb"], aggregated_source=r1.aggregated_source, run_context=ctx, project_cfg=PCFG, wf0_cfg=WF0_CFG,
                           raw_tb_source_file="s", wf01_proceed=r1.proceed)
            d = r2.as_dict()
            results[c["name"]] = {
                "wf01_status": r1.status, "status": d["status"], "proceed": d["proceed"], "validation_summary": d["validation_summary"], "cleanup_summary": d["cleanup_summary"],
                "reconciliation_summary": d["reconciliation_summary"], "limitation_count": len(d["input_contract_limitations"]),
                "findings": [{k: e[k] for k in ("code", "severity", "source", "sheet", "row", "field")} for e in d["validation_errors"]],
                "enriched_rows": [{k: r[k] for k in ("gl", "nature", "g", "h", "i", "j", "k", "m", "plant_values", "plant_total", "ac", "recon_status", "source_row", "short_text")} for r in d["enriched_rows"]],
            }
    json.dump(meta, open(os.path.join(out, "cases_meta.json"), "w", encoding="utf-8", newline="\n"), indent=1)
    json.dump(results, open(os.path.join(out, "oracle.json"), "w", encoding="utf-8", newline="\n"), indent=1, sort_keys=True)
    print("oracle cases:", len(cases), "->", out)


if __name__ == "__main__":
    main(sys.argv[1])
