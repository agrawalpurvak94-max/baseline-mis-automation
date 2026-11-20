"""Python oracle (parent repo, read-only, no bytecode) on EXACTLY the staged rows (intake matrices) with the declared period's window; writes oracle_wf01.json /
oracle_wf02.json in the format of tests/sqlharness/wf01_compare.py / wf02_compare.py, keyed by case id.
Usage: python -I -B real_dev_oracle.py <intake_dir> <out_dir> <YYYY-MM> [case_id]"""
import calendar
import json
import os
import sys

sys.dont_write_bytecode = True
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from parent_layout import GOOGLE_ROOT                                                     # noqa: E402  (where the parent keeps the Google MIS project; layout-tolerant, read-only)
sys.path.insert(0, GOOGLE_ROOT)
from phase1.config import load_config                                                     # noqa: E402
from phase1.wf0_logic import RunContext, ReportingPeriod, load_wf0_config, DEFAULT_WF0_CONFIG_PATH, run_wf0_1, run_wf0_2   # noqa: E402


def window(period):
    """client-confirmed semantics (WF0-BR-2/3): FY starts 1 April; KE5Z periods 1..fiscal period number."""
    y, m = int(period[:4]), int(period[5:7])
    fy = y if m >= 4 else y - 1
    return ReportingPeriod(label=period, fy_start="%04d-04-01" % fy, period_end="%04d-%02d-%02d" % (y, m, calendar.monthrange(y, m)[1]),
                           ke5z_period_from=1, ke5z_period_to=((m - 4) % 12) + 1)


def main(intake_dir, out, period, case="REAL_" + "X"):
    os.makedirs(out, exist_ok=True)
    m = json.load(open(os.path.join(intake_dir, "matrices.json"), encoding="utf-8"))
    rp = window(period)
    ctx = RunContext(run_id="ORACLE-" + case, company_code="1000", reporting_period=rp)
    cfg, pcfg = load_wf0_config(DEFAULT_WF0_CONFIG_PATH), load_config()
    r1 = run_wf0_1(fbl3n_rows=m["FBL3N"], ke5z_rows=m["KE5Z"], run_context=ctx, project_cfg=pcfg, wf0_cfg=cfg, fbl3n_source_file="s", ke5z_source_file="s")
    r2 = run_wf0_2(raw_tb_rows=m["RAWTB"], aggregated_source=r1.aggregated_source, run_context=ctx, project_cfg=pcfg, wf0_cfg=cfg, raw_tb_source_file="s", wf01_proceed=r1.proceed)
    d1, d2 = r1.as_dict(), r2.as_dict()
    keep = lambda errs: [{k: e[k] for k in ("code", "severity", "source", "sheet", "row", "field")} for e in errs]
    o1 = {case: {"status": d1["status"], "proceed": d1["proceed"], "validation_summary": d1["validation_summary"], "cleanup_summary": d1["cleanup_summary"],
                 "aggregation_summary": d1["aggregation_summary"], "limitation_count": len(d1["input_contract_limitations"]), "findings": keep(d1["validation_errors"]),
                 "aggregated_source": d1["aggregated_source"]}}
    o2 = {case: {"wf01_status": d1["status"], "status": d2["status"], "proceed": d2["proceed"], "validation_summary": d2["validation_summary"], "cleanup_summary": d2["cleanup_summary"],
                 "reconciliation_summary": d2["reconciliation_summary"], "limitation_count": len(d2["input_contract_limitations"]), "findings": keep(d2["validation_errors"]),
                 "enriched_rows": [{k: r[k] for k in ("gl", "nature", "g", "h", "i", "j", "k", "m", "plant_values", "plant_total", "ac", "recon_status", "source_row", "short_text")} for r in d2["enriched_rows"]]}}
    json.dump(o1, open(os.path.join(out, "oracle_wf01.json"), "w", encoding="utf-8", newline="\n"), indent=1)
    json.dump(o2, open(os.path.join(out, "oracle_wf02.json"), "w", encoding="utf-8", newline="\n"), indent=1)
    json.dump({"period": period, "fy_start": rp.fy_start, "period_end": rp.period_end, "ke5z_period_from": rp.ke5z_period_from, "ke5z_period_to": rp.ke5z_period_to},
              open(os.path.join(out, "oracle_window.json"), "w", encoding="utf-8"), indent=1)
    print(json.dumps({"window": [rp.fy_start, rp.period_end, rp.ke5z_period_to], "wf01": [d1["status"], d1["validation_summary"]], "wf02": [d2["status"], d2["validation_summary"]]}))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else "REAL_" + sys.argv[3].replace("-", "_"))
