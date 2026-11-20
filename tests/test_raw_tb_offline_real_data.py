"""WF-0.1 / WF-0.2 business rules proven OFFLINE on the REAL working workbook ("Creating RAW TB from Plant wise PL.xls.xlsx": real FBL3N / KE5Z dumps, the historical RAW TBL).
Three kinds of test (labelled):
  real_data          recomputed IN-PROCESS here: the workbook is re-read (read-only) and the Python oracle (parent repo, read-only import, no bytecode) is run on it, then compared with the
                     RECORDED output of the ORIGINAL n8n JavaScript and with the historical reference. Skipped (with the reason) if the working workbook is not on this machine.
  recorded_evidence  hash-pinned outputs of the harness (original n8n JS executed with node; 16 scenarios; formula audit; REAL Excel recalculation of the generated workbook).
  static             structure of the baseline workflow JSON.
Nothing here starts n8n, SQL or Excel. The Excel result is the recorded output of a supervised Excel job (Excel build 20430)."""
import hashlib
import json
from decimal import Decimal
import os
import pathlib
import sys

import pytest

from conftest import REPO, ROOT, PARENT, GOOGLE, RAW_TB, resolve_root_path

HARNESS = REPO / "tests" / "raw_tb_offline"
sys.path.insert(0, str(HARNESS))
import compare_real          # noqa: E402
import build_output_workbook as bow   # noqa: E402
import check_excel_recalc    # noqa: E402
import extract_inputs        # noqa: E402
import independent_checks    # noqa: E402

POINTER = REPO / "tests" / "fixtures" / "raw_tb_offline_evidence.json"
WORKBOOK = RAW_TB / "RAW TB Creation" / "Creating RAW TB from Plant wise PL.xls.xlsx"
WF01_JSON = GOOGLE / "docs" / "n8n" / "WF-0.1 - SAP Input Processing.json"
WF02_JSON = GOOGLE / "docs" / "n8n" / "WF-0.2 - RAW TB Build, Reconciliation & Release.json"
UNIT = ["1410", "1120", "1130", "1150", "1460", "1700", "1715", "1799", "1000", "1010", "1900", "1910", "1170", "1180", "1510"]


def rd(p):
    return pathlib.Path(p).read_text(encoding="utf-8-sig")


def sha(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def ev():
    ptr = json.loads(rd(POINTER))
    base = resolve_root_path(ptr["dir"])
    for rel, h in ptr["sha256"].items():
        assert sha(base / pathlib.Path(*rel.split("/"))) == h, rel
    return base


@pytest.fixture(scope="module")
def src_info(ev):
    kv = dict(line.split("=", 1) for line in rd(ev / "source_workbook.txt").splitlines() if "=" in line)
    return kv


needs_workbook = pytest.mark.skipif(not WORKBOOK.exists(), reason="the real working workbook is not on this machine (parent project folder 'RAW TB Creation')")


@pytest.fixture(scope="module")
def real(src_info):
    """The REAL workbook, re-read now (read-only). The file must still be the one the evidence was produced from."""
    assert sha(WORKBOOK) == src_info["sha256"], "the working workbook changed since the evidence was recorded - re-run the offline harness"
    return extract_inputs.extract(str(WORKBOOK))


@pytest.fixture(scope="module")
def oracle_now(real):
    """The Python oracle (authoritative rules), run NOW on the real data with the declared April-2026 period."""
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(GOOGLE))
    from phase1.config import load_config
    from phase1.wf0_logic import RunContext, ReportingPeriod, load_wf0_config, DEFAULT_WF0_CONFIG_PATH, run_wf0_1, run_wf0_2
    rp = ReportingPeriod(label="FY27-P1", fy_start="2026-04-01", period_end="2026-04-30", ke5z_period_from=1, ke5z_period_to=1)
    ctx = RunContext(run_id="PYTEST-REAL", company_code="1000", reporting_period=rp)
    cfg, pcfg = load_wf0_config(DEFAULT_WF0_CONFIG_PATH), load_config()
    r1 = run_wf0_1(fbl3n_rows=real["fbl3n.json"], ke5z_rows=real["ke5z.json"], run_context=ctx, project_cfg=pcfg, wf0_cfg=cfg, fbl3n_source_file="real", ke5z_source_file="real")
    r2 = run_wf0_2(raw_tb_rows=real["raw_tb_input.json"], aggregated_source=r1.aggregated_source, run_context=ctx, project_cfg=pcfg, wf0_cfg=cfg, raw_tb_source_file="real", wf01_proceed=r1.proceed)
    return {"period": None, "wf01": r1.as_dict(), "wf02": r2.as_dict()}


# ---- the working materials -----------------------------------------------------------------------------------------------------------------
@pytest.mark.recorded_evidence
def test_working_workbook_was_not_modified_and_baseline_workflows_are_the_ones_executed(ev, src_info):
    assert src_info["path"].endswith("Creating RAW TB from Plant wise PL.xls.xlsx") and len(src_info["sha256"]) == 64
    if WORKBOOK.exists():
        assert sha(WORKBOOK) == src_info["sha256"]
    for p in (WF01_JSON, WF02_JSON):
        assert p.exists()
    wf1, wf2 = json.loads(rd(WF01_JSON)), json.loads(rd(WF02_JSON))
    assert [n["name"] for n in wf1["nodes"]].count("Clean + Validate FBL3N") == 1 and len(wf1["nodes"]) == 10 and len(wf2["nodes"]) == 14
    tr = json.loads(rd(ev / "js_as_is" / "js_results_period_apr2026.json"))
    assert [t["node"] for t in tr["wf01_trace"]] == ["Manual Trigger", "Load WF-0.1 Config", "Validate WF-0.1 Input", "Read FBL3N", "Clean + Validate FBL3N", "Read KE5Z", "Clean + Validate KE5Z",
                                                      "Aggregate + Build Clean Source", "WF-0.1 Result"]
    assert [t["node"] for t in tr["wf02_trace"]][-1] == "WF-0.2 Result" and len(tr["wf02_trace"]) == 14


@needs_workbook
@pytest.mark.real_data
def test_real_dump_shapes_match_the_documented_live_figures(real):
    f, k, r = real["fbl3n.json"], real["ke5z.json"], real["raw_tb_input.json"]
    assert len(f) == 35793 and len(k) == 4270 and len(r) == 367              # 35,792 / 4,269 data rows incl. blank + SAP total rows (architecture doc: 35,792 -> 35,790, 4,269 -> 4,267)
    assert f[0][4] == "G/L Acct" and f[0][11] == "Profit Ctr" and f[0][7] == "Amount in Local Crcy"
    assert [str(c).strip() for c in k[0]][:4] == ["Profit Ctr", "Account", "Acc.Text", "In PCLC"]   # KE5Z column ORDER differs from FBL3N: columns are located by header name
    assert f[-2] == [] and k[-2] == []                                        # a wholly blank row precedes the SAP grand-total row in each dump


# ---- WF-0.1 -----------------------------------------------------------------------------------------------------------------------------------
@needs_workbook
@pytest.mark.real_data
def test_wf01_cleanup_counts_on_the_real_dumps(oracle_now):
    s = oracle_now["wf01"]["validation_summary"]
    assert (s["fbl3n_input_row_count"], s["fbl3n_cleaned_row_count"], s["fbl3n_excluded_row_count"]) == (35792, 35790, 2)
    assert (s["ke5z_input_row_count"], s["ke5z_cleaned_row_count"], s["ke5z_excluded_row_count"]) == (4269, 4267, 2)
    codes = [e["code"] for e in oracle_now["wf01"]["validation_errors"]]
    assert codes.count("WF0_BLANK_ROW_EXCLUDED") == 2 and codes.count("WF0_NON_DATA_ROW_EXCLUDED") == 2          # the blank row and the SAP total row of each dump, excluded by CONTENT


@needs_workbook
@pytest.mark.real_data
def test_wf01_aggregation_counts_and_routing_on_the_real_dumps(oracle_now):
    w = oracle_now["wf01"]
    s = w["validation_summary"]
    assert s["fbl3n_aggregation_count"] == 473 and s["ke5z_aggregation_count"] == 74 and len(w["aggregated_source"]) == 547
    assert s["blocking_error_count"] == 0 and w["status"] == "PASS" and w["proceed"] is True
    assert s["ke5z_routing_exclusion_count"] == 12                                       # the 12 KE5Z lines of GL 7401000 (not in the 14-GL master) - INFO, never blocking
    pend = [r for r in w["aggregated_source"] if r["validation_status"] == "PENDING"]
    assert {r["gl"] for r in pend} == {7401000} and len(pend) == 5 and all(r["source"] == "KE5Z" and r["expected_source"] == "FBL3N" and r["exception_code"] == "WF0_SOURCE_LOCATION_EXCEPTION" for r in pend)
    assert not [r for r in w["aggregated_source"] if r["source"] == "KE5Z" and r["gl"] not in {7401000, 7101100, 7101200, 7102100, 7102400, 7103100, 7103500, 7104100, 7105100, 7107100, 7108100, 7108700, 7109100, 7109500, 7409000}]


@needs_workbook
@pytest.mark.real_data
def test_wf01_amounts_equal_the_historical_pivots_cell_by_cell(real, oracle_now):
    agg = oracle_now["wf01"]["aggregated_source"]
    a = compare_real.pivot_check(real["reference.json"]["pivot_fbl3n"], agg, "FBL3N")
    b = compare_real.pivot_check(real["reference.json"]["pivot_dep"], agg, "KE5Z")
    assert (a["pivot_cells"], a["equal"], a["differ_n"], a["only_in_pivot"], a["only_in_generated"]) == (473, 473, 0, [], [])
    assert (b["pivot_cells"], b["equal"], b["differ_n"], b["only_in_pivot"], b["only_in_generated"]) == (74, 74, 0, [], [])


@needs_workbook
@pytest.mark.real_data
def test_independent_decimal_recomputation_and_sap_control_totals(real, oracle_now, tmp_path):
    inp = tmp_path / "in"
    inp.mkdir()
    for fn in ("fbl3n.json", "ke5z.json", "raw_tb_input.json"):
        (inp / fn).write_text(json.dumps(real[fn]), encoding="utf-8")
    orc = tmp_path / "orc.json"
    orc.write_text(json.dumps(oracle_now), encoding="utf-8")
    out = tmp_path / "r.json"
    assert independent_checks.main(str(inp), str(orc), str(out)) == 0
    r = json.loads(out.read_text(encoding="utf-8"))
    assert r["fbl3n_control_total"]["diff"] == "0.00" and r["ke5z_control_total"]["diff"] == "0.00"          # SAP's own grand-total row == the sum of the lines, both dumps
    assert Decimal(r["aggregated_max_abs_diff"]) == 0 and r["amount_accounting"]["balances"] is True and r["raw_tb"]["worst_abs_ac"] == "0"


# ---- WF-0.2 -----------------------------------------------------------------------------------------------------------------------------------
@needs_workbook
@pytest.mark.real_data
def test_wf02_reconciliation_on_the_real_raw_tb(oracle_now):
    w, s = oracle_now["wf02"], oracle_now["wf02"]["validation_summary"]
    assert w["status"] == "PASS" and w["proceed"] is True and s["tolerance_inr"] == 100
    assert (s["raw_tb_input_row_count"], s["raw_tb_cleaned_row_count"], s["raw_tb_enriched_row_count"]) == (362, 362, 362)
    assert (s["pl_row_count"], s["bs_row_count"], s["reconciliation_pass_count"], s["reconciliation_fail_count"]) == (151, 211, 151, 0)
    assert s["aggregated_source_record_count"] == 547 and s["aggregated_source_matched_count"] == 542
    assert [(e["code"], e["severity"], e["row"]) for e in w["validation_errors"]] == [("WF0_NATURE_MISMATCH", "INFO", 220), ("WF0_SOURCE_LOCATION_EXCEPTION", "INFO", 367)]


@needs_workbook
@pytest.mark.real_data
def test_gl_3111300_is_pl_not_the_historical_bs_hardcode_and_it_is_disclosed(real, oracle_now):
    hist = {r["gl"]: r for r in real["reference.json"]["rows"]}
    gen = {r["gl"]: r for r in oracle_now["wf02"]["enriched_rows"]}
    assert hist[3111300]["nature"] == "BS" and gen[3111300]["nature"] == "PL"                              # WF0-BR-5: client confirmed P&L; the historical cell was a template defect
    diffs = [g for g in gen if hist[g]["nature"] != gen[g]["nature"]]
    assert diffs == [3111300]                                                                              # the ONLY Nature disagreement with the historical sheet
    assert gen[3111300]["recon_status"] == "PASS"


@needs_workbook
@pytest.mark.real_data
def test_generated_plant_values_equal_the_historical_raw_tb_n_ab(real, oracle_now):
    r = compare_real.vs_reference(real["reference.json"], oracle_now)
    assert r["reference_rows"] == r["generated_rows"] == 362 and r["gl_missing_in_generated"] == [] and r["gl_extra_in_generated"] == []
    assert r["cell_equal"] == 547 and r["cell_differ"] == [] and r["cell_ref_only"] == [] and r["cell_gen_only"] == []     # blanks stay blank, values equal
    assert r["k_differences"] == [] and r["m_differences"] == []
    assert all(abs(float(v["diff"])) < 0.01 for v in r["plant_total_by_pc"].values())                                       # per-profit-centre column totals


@needs_workbook
@pytest.mark.real_data
def test_7401000_historical_ke5z_route_is_reproduced_through_the_exception_rule(oracle_now):
    e = {r["gl"]: r for r in oracle_now["wf02"]["enriched_rows"]}[7401000]
    assert round(e["k"], 2) == 1726797.33 and round(e["plant_total"], 2) == 1726797.33 and e["recon_status"] == "PASS"
    assert {pc for pc, v in e["plant_values"].items() if v is not None} == {"1410", "1130", "1000", "1170", "1510"}


# ---- original n8n JavaScript (recorded) == oracle ----------------------------------------------------------------------------------------------
@needs_workbook
@pytest.mark.real_data
def test_recorded_output_of_the_original_n8n_javascript_equals_the_oracle_run_now(ev, oracle_now):
    js = json.loads(rd(ev / "js_as_is" / "js_results_period_apr2026.json"))
    assert compare_real.js_vs_oracle(js, oracle_now) == []


@pytest.mark.recorded_evidence
def test_original_javascript_equals_oracle_without_and_with_a_declared_period(ev):
    for tag in ("null", "apr2026"):
        js = json.loads(rd(ev / "js_as_is" / f"js_results_period_{tag}.json"))
        orc = json.loads(rd(ev / "oracle" / f"oracle_period_{tag}.json"))
        assert compare_real.js_vs_oracle(js, orc) == [], tag
        assert js["wf01_result"]["status"] == js["wf02_result"]["status"] == "PASS"
    rep = json.loads(rd(ev / "compare_report_period_null.json"))
    assert rep["js_vs_oracle"] == [] and rep["vs_reference"]["cell_equal"] == 547


# ---- scenarios on the real data (recorded; JS == oracle; expectation met) --------------------------------------------------------------------
@pytest.mark.recorded_evidence
@pytest.mark.parametrize("sid", ["S01_shuffled_inputs", "S02_tolerance_exactly_100_passes", "S03_tolerance_100_01_fails", "S04_invalid_profit_centre_blocks_chain", "S05_blank_amount_blocks",
                                 "S06_junk_rows_cleaned_by_content", "S07_duplicate_lines_are_summed", "S08_aggregate_gl_missing_from_raw_tb", "S09_duplicate_raw_tb_gl",
                                 "S10_raw_tb_company_code_mismatch", "S11_raw_tb_required_column_missing", "S12_nature_disagreement_is_info_not_blocking", "S13_7401000_absent_from_both_sources",
                                 "S14_7401000_in_fbl3n_is_authoritative", "S15_pending_source_exception_rejected", "S16_posting_date_outside_declared_period"])
def test_business_rule_scenario_on_real_data(ev, sid):
    rep = json.loads(rd(ev / "scenarios_report.json"))
    s = next(x for x in rep["scenarios"] if x["id"] == sid)
    assert s["js_equals_oracle"] is True and s["expectation_met"] is True, s["expectation_detail"]
    assert rep["base"]["wf02_status"] == "PASS"


@needs_workbook
@pytest.mark.real_data
def test_tolerance_boundary_rerun_in_process_on_the_real_raw_tb(real):
    """INR 100 passes, 100.01 fails - re-executed now (not just recorded), full precision decision."""
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(GOOGLE))
    from phase1.config import load_config
    from phase1.wf0_logic import RunContext, load_wf0_config, DEFAULT_WF0_CONFIG_PATH, run_wf0_1, run_wf0_2
    cfg, pcfg, ctx = load_wf0_config(DEFAULT_WF0_CONFIG_PATH), load_config(), RunContext(run_id="PYTEST-TOL", company_code="1000")
    r1 = run_wf0_1(fbl3n_rows=real["fbl3n.json"], ke5z_rows=real["ke5z.json"], run_context=ctx, project_cfg=pcfg, wf0_cfg=cfg, fbl3n_source_file="r", ke5z_source_file="r")
    res = {}
    for delta in (100, 100.01):
        raw = json.loads(json.dumps(real["raw_tb_input.json"]))
        for row in raw[5:]:
            if row and row[3] == 3101100:
                row[6] += delta
        r2 = run_wf0_2(raw_tb_rows=raw, aggregated_source=r1.aggregated_source, run_context=ctx, project_cfg=pcfg, wf0_cfg=cfg, raw_tb_source_file="r", wf01_proceed=r1.proceed)
        res[delta] = (r2.status, [e.code for e in r2.validation_errors if e.severity == "BLOCKING"])
    assert res[100] == ("PASS", []) and res[100.01] == ("FAIL", ["WF0_RECON_FAIL"])


# ---- formulas: static audit + REAL Excel recalculation (recorded) -----------------------------------------------------------------------------
@pytest.mark.recorded_evidence
def test_generated_workbook_keeps_every_required_formula_live(ev):
    wbp = ev / "outputs" / "WF0_RAW_TB_working_output_apr2026.xlsx"
    a = bow.audit(str(wbp), None)
    assert a["sheet_names"] == ["WF0 Aggregated Source", "WF0 Working", "WF0 Validation"]
    assert a["data_rows"] == 362 and a["formula_cells"] == 362 * 19 == 6878
    assert a["template_mismatches"] == [] and a["hardcoded_in_formula_columns"] == [] and a["nab_pattern_mismatches"] == [] and a["unit_headers_in_order"] is True
    assert a["agg_rows"] == 547 and a["validation_rows"] == 2 and a["errors_in_text"] == []


@pytest.mark.recorded_evidence
def test_excel_recalculation_of_the_generated_workbook_reproduces_the_reference(ev):
    out = ev / "outputs" / "excel_recalc_check.json"
    r = json.loads(rd(out))
    assert r["ok"] is True and r["excel_build"] == 20430 and r["rows_checked"] == 362
    assert r["error_cells"] == [] and r["formula_cells_with_formula_text"] == 6878
    assert (r["nab_cells_equal_oracle"], r["nab_cells_equal_reference"], r["blank_formula_results"]) == (547, 547, 4883)
    assert r["k_diff"] == [] and r["m_diff"] == [] and r["ac_diff"] == [] and (r["recon_pass"], r["recon_fail"]) == (151, 0)
    # and the check itself recomputes from the recorded Excel dump
    again = ev / "outputs" / "_again.json"
    try:
        assert check_excel_recalc.main(str(ev / "outputs" / "excel_recalc_result.json"), str(ev / "oracle" / "oracle_period_apr2026.json"), str(ev / "inputs" / "reference.json"), str(again)) == 0
    finally:
        if again.exists():
            again.unlink()


@pytest.mark.recorded_evidence
def test_excel_recalculated_copy_carries_cached_values_the_openpyxl_file_does_not(ev):
    import openpyxl
    plain = openpyxl.load_workbook(ev / "outputs" / "WF0_RAW_TB_working_output_apr2026.xlsx", data_only=True)["WF0 Working"]
    calc = openpyxl.load_workbook(ev / "outputs" / "WF0_RAW_TB_working_output_apr2026_RECALCULATED_BY_EXCEL.xlsx", data_only=True)["WF0 Working"]
    assert plain["K2"].value is None                       # a workbook written by a library has FORMULAS but no cached values: nothing may read it as data until Excel recalculates
    assert calc["K2"].value is not None and calc["B2"].value in ("BS", "PL")
    f = openpyxl.load_workbook(ev / "outputs" / "WF0_RAW_TB_working_output_apr2026_RECALCULATED_BY_EXCEL.xlsx", data_only=False)["WF0 Working"]
    assert str(f["K2"].value).startswith("=") and str(f["N2"].value).startswith("=IF(COUNTIFS(")      # Excel's save kept the formulas


# ---- the baseline workflow itself ---------------------------------------------------------------------------------------------------------------
@pytest.mark.static
def test_baseline_workflow_node_inventory_is_what_the_documentation_describes():
    wf1, wf2 = json.loads(rd(WF01_JSON)), json.loads(rd(WF02_JSON))
    t = lambda w: {n["name"]: n["type"].split(".")[-1] for n in w["nodes"]}
    assert t(wf1) == {"Manual Trigger": "manualTrigger", "When Executed by Another Workflow": "executeWorkflowTrigger", "Load WF-0.1 Config": "code", "Validate WF-0.1 Input": "code",
                      "Read FBL3N": "httpRequest", "Clean + Validate FBL3N": "code", "Read KE5Z": "httpRequest", "Clean + Validate KE5Z": "code", "Aggregate + Build Clean Source": "code", "WF-0.1 Result": "code"}
    assert [k for k, v in t(wf2).items() if v == "httpRequest"] == ["Read RAW TB", "Ensure Output Tabs", "Write WF0 Aggregated Source", "Write WF0 Working", "Write WF0 Validation"]
    assert t(wf2)["Run WF-0.1"] == "executeWorkflow" and sum(1 for v in t(wf2).values() if v == "code") == 7
    # every Google Sheets integration node of the baseline carries a PLACEHOLDER credential only (nothing to leak)
    for w in (wf1, wf2):
        for n in w["nodes"]:
            for c in (n.get("credentials") or {}).values():
                assert c["id"].startswith("REPLACE_")
