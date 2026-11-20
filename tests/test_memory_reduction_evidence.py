"""Recorded evidence of the memory reduction (DL-035); marker real_data, skipped when the evidence folder is not on this machine. Asserts the MEASURED numbers:
builder idle / peak under the real-data live suite, headroom on a year-end-sized (3x) intake, File Service peak, the staging tables per row (normalised: the DB kept
growing with test runs while measuring), the SQL stage timing before/after, and the final live n8n run on the lean configuration (results, parity, Excel)."""
import json
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PTR = os.path.join(ROOT, "tests", "fixtures", "mis_wf0_refactor_evidence.json")
pytestmark = pytest.mark.real_data
BASELINE_ALL_TABLES_MB = 264.6          # printed by the baseline query (all user tables, uncompressed, 556,389 staged export rows) - see docs/implementation/06_*.md


def rd(p):
    return json.load(open(p, encoding="utf-8-sig"))


@pytest.fixture(scope="module")
def mem():
    if not os.path.exists(PTR):
        pytest.skip("no evidence pointer")
    d = os.path.join(rd(PTR)["dir"], "memory")
    if not os.path.isdir(d):
        pytest.skip("memory evidence not on this machine")
    return d


def peak(mem, f, name):
    j = rd(os.path.join(mem, f))
    return j["idle_before_mib"][name], j["peak_mib"][name]


B, F = "medreich-mis-workbook-builder", "medreich-mis-file-service"


def test_builder_idle_halved_and_peak_reduced(mem):
    idle0, peak0 = peak(mem, "builder_peak_before.json", B)
    idle1, peak1 = peak(mem, "builder_peak_after.json", B)
    assert idle1 <= 0.5 * idle0                       # 112.4 -> 47.3 MiB (-58 %)
    assert peak1 <= 0.6 * peak0                       # 152.9 -> 86.4 MiB (-44 %)


def test_year_end_sized_intake_has_large_headroom_under_the_1_gib_cap(mem):
    _, p3 = peak(mem, "builder_peak_yearend_3x.json", B)
    assert p3 < 1024 / 4                              # 3x the real FBL3N (107,374 rows) peaks at ~170 MiB: >= 4x headroom under 1 GiB


def test_file_service_stays_tiny_and_is_now_capped(mem):
    _, p0 = peak(mem, "fs_peak_before.json", F)
    _, p1 = peak(mem, "fs_peak_after.json", F)
    assert p0 < 40 and p1 < 40 and p1 < 128 / 3       # 22 -> 24 MiB: not reduced (already minimal), bounded by a 128 MiB cap


def per_row_kb(rows):
    return {r["tbl"]: r["used_mb"] * 1024 / r["row_count"] for r in rows}


def test_staging_tables_per_row_footprint(mem):
    before, after = per_row_kb(rd(os.path.join(mem, "sql_tables_before.json"))), per_row_kb(rd(os.path.join(mem, "sql_tables_final.json")))
    assert 1 - after["stg.sap_export_row"] / before["stg.sap_export_row"] >= 0.75          # PAGE
    assert 1 - after["stg.sap_fbl3n_line"] / before["stg.sap_fbl3n_line"] >= 0.40          # ROW
    assert 1 - after["stg.sap_ke5z_line"] / before["stg.sap_ke5z_line"] >= 0.40            # ROW
    comp = {r["tbl"]: r["comp"] for r in rd(os.path.join(mem, "sql_tables_final.json"))}
    assert comp["stg.sap_export_row"] == "PAGE" and comp["stg.sap_fbl3n_line"] == "ROW" and comp["stg.sap_ke5z_line"] == "ROW"


def test_combined_mis_owned_memory_is_at_least_halved(mem):
    """builder peak + file service peak + table pages for the SAME data (the three big tables normalised per row; the small remainder unchanged)"""
    tb, ta = rd(os.path.join(mem, "sql_tables_before.json")), per_row_kb(rd(os.path.join(mem, "sql_tables_final.json")))
    big = {r["tbl"]: r for r in tb}
    tables_before = BASELINE_ALL_TABLES_MB
    rest = BASELINE_ALL_TABLES_MB - sum(r["used_mb"] for r in tb)
    tables_after = rest + sum(ta[t] * big[t]["row_count"] / 1024 for t in big)
    before = peak(mem, "builder_peak_before.json", B)[1] + peak(mem, "fs_peak_before.json", F)[1] + tables_before
    after = peak(mem, "builder_peak_after.json", B)[1] + peak(mem, "fs_peak_after.json", F)[1] + tables_after
    assert after <= 0.5 * before, (before, after)


def test_no_meaningful_cpu_penalty_on_the_heaviest_sql_stage(mem):
    b, a = rd(os.path.join(mem, "load_fbl3n_before.json")), rd(os.path.join(mem, "load_fbl3n_after2.json"))
    assert a["median_ms"] <= 1.15 * b["median_ms"]    # steady state 7.95 s -> 7.98 s (same cached re-run)


def test_final_live_run_on_the_lean_configuration(mem):
    d = rd(os.path.join(mem, "live_lean_final.json"))
    by = {x["request"]["id"]: x for x in d["responses"]}
    m1 = by["M1_fresh_real_2026_08"]["body"]
    assert (m1["action"], m1["status"], m1["proceed"], m1["published"], m1["data_rows"], m1["pl_rows"], m1["recon_pass"], m1["recon_fail"]) == ("PROCESSED", "PASS", True, True, 362, 151, 151, 0)
    assert by["M2_duplicate_of_M1"]["body"]["action"] == "ALREADY_PUBLISHED" and by["M3_wf01_duplicate"]["body"]["action"] == "ALREADY_COMPLETED"
    assert by["M5_invalid_period"]["body"]["status"] == "FAIL" and by["M6_missing_inputs"]["body"]["action"] == "INPUT_MISSING" and by["M9_invalid_mode"]["body"]["action"] == "REQUEST_INVALID"
    assert by["M7_wrong_file_kind"]["http"] == 500 and by["M8_wrong_file_kind_retry"]["http"] == 500
    assert d["active_after"] == {k: False for k in d["workflow_ids"].values()}
    p, x = rd(os.path.join(mem, "parity_lean.json")), rd(os.path.join(mem, "excel_recalc_lean.json"))
    assert p["ok"] is True and x["ok"] is True and x["error_cell_count"] == 0 and x["plant_cells_checked"] == 5430
