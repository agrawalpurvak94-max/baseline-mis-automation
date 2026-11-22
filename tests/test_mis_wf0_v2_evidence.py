"""Recorded evidence of the compact-workflow refactor (DL-034), pinned to the evidence folder (pointer tests/fixtures/mis_wf0_refactor_evidence.json; marker real_data,
skipped when the evidence is not on this machine): backup hashes of the validated v1 workflows, node-count budget, SQL round trips before/after, offline SQL proof on the
real 2026-08 data (parity, negatives, duplicates, guard), the definitive live n8n run (results of every case, workflows restored inactive), Excel recalculation of the
published workbook, and the unchanged v1 workflow files."""
import hashlib
import json
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PTR = os.path.join(ROOT, "tests", "fixtures", "mis_wf0_refactor_evidence.json")
pytestmark = pytest.mark.real_data


def rd(p):
    return json.load(open(p, encoding="utf-8-sig"))


@pytest.fixture(scope="module")
def ev():
    if not os.path.exists(PTR):
        pytest.skip("no refactor evidence pointer")
    d = rd(PTR)["dir"]
    if not os.path.isdir(d):
        pytest.skip("refactor evidence not on this machine")
    return d


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def test_the_pre_refactor_backup_is_intact(ev):
    """The frozen pre-refactor backup still matches its own SHA256SUMS.

    This used to also demand that the repository's workflow files and generator equal the backup byte for byte. That held only until
    the customer-neutral release (b5142a5, 2026-11-20), which deliberately changed them (overridable service URLs, neutral names). The
    repository's CURRENT files are pinned by test_mis_wf0_workflows_static.test_generator_is_deterministic_and_files_are_current
    (generator output == committed JSON), so the backup is evidence of the original state and nothing more."""
    sums = {l.split("  ", 1)[1].strip(): l.split("  ", 1)[0] for l in open(os.path.join(ev, "backup", "SHA256SUMS.txt"), encoding="utf-8-sig").read().splitlines() if "  " in l}
    for fn in ("MIS-WF-0.1 - SAP Input Processing.json", "MIS-WF-0.2 - RAW TB Build, Reconciliation & Release.json"):
        assert sums[fn] == sha(os.path.join(ev, "backup", fn)), fn


def test_node_counts_before_and_after(ev):
    n = lambda t: len(rd(os.path.join(ev, "inventory_%s.json" % t)))
    assert (n("before_wf01"), n("before_wf02")) == (43, 47)
    assert (n("after_wf01"), n("after_wf02")) == (18, 19)


def test_sql_round_trips_before_and_after(ev):
    calls = lambda t: sum(r["items_out"] for r in rd(os.path.join(ev, "inventory_%s.json" % t)) if r["type"] == "microsoftSql" and r["executed"])
    assert (calls("before_wf01"), calls("before_wf02")) == (52, 11)
    run = rd(os.path.join(ev, "offline_sql_final", "compact_run.json"))
    assert run["wf01_round_trips"] == 8 and run["wf02_round_trips_before_publication"] == 6        # + 1 for Record Publication = 7


def test_offline_sql_proof_on_real_data(ev):
    run = rd(os.path.join(ev, "offline_sql_final", "compact_run.json"))
    assert run["all_negative_ok"] is True and run["duplicate"]["ok"] is True and run["publish_route"]["ok"] is True and run["payload_idempotent"]["ok"] is True
    for k in ("guard raised before any step was started", "same submission is retryable (reused run, action RUN)", "guard passes once both files are staged",
              "failed publications never count as published (route stays PUBLISH)", "WF-0.2 without a released WF-0.1 -> BLOCKED"):
        assert run["negative"][k]["ok"] is True, k
    assert run["wf01_result"]["status"] == "PASS" and run["wf01_result"]["rows_out"] == 547
    pc = run["payload_counts"]
    assert (pc["data_rows"], pc["aggregated_rows"], pc["pl_rows"], pc["recon_pass"], pc["recon_fail"], float(pc["tolerance_inr"])) == (362, 547, 151, 151, 0, 100.0)


def test_parity_with_oracle_and_original_javascript(ev):
    for f in ("parity_compact.json", "parity_def.json"):
        p = rd(os.path.join(ev, f))
        assert p["ok"] is True and p["sql_vs_oracle_wf01"] == [] and p["sql_vs_oracle_wf02"] == [] and p["sql_vs_original_js_aggregates_diff"] == [] and p["sql_vs_original_js_raw_tb_diff"] == []
        assert p["counts"]["aggregated_records_sql"] == p["counts"]["aggregated_records_js"] == 547 and p["counts"]["enriched_rows_sql"] == 362


def test_definitive_live_run(ev):
    d = rd(os.path.join(ev, "live_v2_def.json"))
    by = {x["request"]["id"]: x for x in d["responses"]}
    b = lambda k: by[k]["body"]
    assert by["D1_fresh_real_2026_08"]["http"] == 200 and (b("D1_fresh_real_2026_08")["action"], b("D1_fresh_real_2026_08")["status"], b("D1_fresh_real_2026_08")["proceed"],
                                                           b("D1_fresh_real_2026_08")["published"]) == ("PROCESSED", "PASS", True, True)
    d1 = b("D1_fresh_real_2026_08")
    assert (d1["data_rows"], d1["pl_rows"], d1["recon_pass"], d1["recon_fail"]) == (362, 151, 151, 0)
    assert b("D2_duplicate_of_D1")["action"] == "ALREADY_PUBLISHED" and b("D2_duplicate_of_D1")["run_id"] == d1["run_id"] and b("D2_duplicate_of_D1")["output_sha256"] == d1["output_sha256"]
    assert b("D3_wf01_duplicate")["action"] == "ALREADY_COMPLETED" and b("D3_wf01_duplicate")["run_id"] == d1["run_id"]
    assert b("D4_v1_run_already_published")["action"] == "ALREADY_PUBLISHED"
    assert (b("D5_invalid_period")["action"], b("D5_invalid_period")["status"], b("D5_invalid_period")["proceed"], b("D5_invalid_period")["run_id"]) == ("BLOCKED", "FAIL", False, None)
    assert (b("D6_missing_inputs")["action"], b("D6_missing_inputs")["status"], b("D6_missing_inputs")["run_id"]) == ("INPUT_MISSING", "FAIL", None)
    assert (b("D9_invalid_mode")["action"], b("D9_invalid_mode")["status"]) == ("REQUEST_INVALID", "FAIL")
    for k in ("D7_wrong_file_kind", "D8_wrong_file_kind_retry"):                       # a wrong file never produces a result: the execution errors
        assert by[k]["http"] == 500
    assert d["active_after"] == {k: False for k in d["workflow_ids"].values()}


def test_excel_recalculation_of_the_published_workbook(ev):
    x = rd(os.path.join(ev, "excel_recalc_def.json"))
    assert x["ok"] is True and x["excel_build"] == 20430 and x["rows"] == 362 and x["plant_cells_checked"] == 5430 and x["pl_rows"] == 151
    assert x["formula_mismatches"] == [] and x["value_mismatches"] == [] and x["error_cell_count"] == 0
