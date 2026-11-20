"""Runs the Python oracle (parent repo phase1/wf0_logic.py, READ-ONLY import by path, no bytecode) on the REAL extracted matrices.
Usage: python -I -B run_oracle_real.py <inputs_dir> <out_file> [period_json|null]"""
import json
import os
import sys

sys.dont_write_bytecode = True
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from parent_layout import GOOGLE_ROOT                                                    # noqa: E402  (where the parent keeps the Google MIS project; layout-tolerant, read-only)
sys.path.insert(0, GOOGLE_ROOT)
from phase1.config import load_config                                                    # noqa: E402
from phase1.wf0_logic import (RunContext, ReportingPeriod, load_wf0_config, DEFAULT_WF0_CONFIG_PATH, run_wf0_1, run_wf0_2)   # noqa: E402


def main(inp, out, period_arg):
    load = lambda n: json.load(open(os.path.join(inp, n), encoding="utf-8"))
    fbl, ke, raw = load("fbl3n.json"), load("ke5z.json"), load("raw_tb_input.json")
    period = (json.load(open(period_arg, encoding="utf-8-sig")) if os.path.exists(period_arg) else json.loads(period_arg)) if period_arg and period_arg != "null" else None
    rp = ReportingPeriod(label=period["label"], fy_start=period["fy_start"], period_end=period["period_end"], ke5z_period_from=period["ke5z_period_from"], ke5z_period_to=period["ke5z_period_to"]) if period else None
    ctx = RunContext(run_id="ORACLE-REAL", company_code="1000", reporting_period=rp)
    cfg, pcfg = load_wf0_config(DEFAULT_WF0_CONFIG_PATH), load_config()
    r1 = run_wf0_1(fbl3n_rows=fbl, ke5z_rows=ke, run_context=ctx, project_cfg=pcfg, wf0_cfg=cfg, fbl3n_source_file="real", ke5z_source_file="real")
    r2 = run_wf0_2(raw_tb_rows=raw, aggregated_source=r1.aggregated_source, run_context=ctx, project_cfg=pcfg, wf0_cfg=cfg, raw_tb_source_file="real", wf01_proceed=r1.proceed)
    json.dump({"period": period, "wf01": r1.as_dict(), "wf02": r2.as_dict()}, open(out, "w", encoding="utf-8", newline="\n"))
    print(json.dumps({"wf01": [r1.status, r1.proceed, r1.validation_summary], "wf02": [r2.status, r2.proceed, r2.validation_summary]}))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "null")
