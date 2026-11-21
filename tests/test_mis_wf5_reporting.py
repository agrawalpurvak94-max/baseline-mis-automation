"""WF-5 (Plant-Level MIS Engine) offline oracle tests -- ported from the executed Google source
MIS Google/phase1/tests/test_wf5_logic.py + test_wf5_d066.py (same relationship
test_mis_wf4_reporting.py has to test_wf4_logic.py). Exercises
services/mis_workbook_builder/mis_wf5_reporting.py on a synthetic 'Current Month PL' fixture
(the same fixture shape the Google suite uses) AND on the real, hash-verified latest WF-4 output.

Not ported (not applicable on-prem): the Google n8n-JSON-shape tests (test_wf5.py) and the
A1-matrix-renderer tests (render_operating_statement_a1 / render_plant_pl_a1 do not exist in this
module -- the on-prem workbook builder, mis_wf5_workbook.py, writes real xlsxwriter formulas
directly and is tested at the content level in test_mis_wf5_workbook.py instead, per the WF-4
`docs/migration/phase-6-wf4-offline.md` Sec.5 lesson: a cached-value/shape check is not enough,
formula correctness needs its own dedicated test against real data).

One deliberate numeric departure from the Google suite: the Google fixture asserts
`recon_tolerance_lakh == 0.01` (INR 1,000); this project's centralized tolerance is INR 100
(`ref.tolerance_policy`), so the on-prem config carries `0.001` and the boundary/R2 tests below
assert against that figure instead (CLAUDE.md Sec.3, same departure WF-4 already made).
"""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "services", "mis_workbook_builder"))
import mis_wf5_reporting as W  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WF4_OUTPUT = r"C:\Medreich-Replica\files\MedreichMIS\Output\MIS_WF4_REPORT_849f894fe5a5.xlsx"

# --------------------------------------------------------------------------- #
# synthetic Current Month PL fixture (same shape as the Google oracle suite)
# --------------------------------------------------------------------------- #
PC_ORDER = ["1410", "1130", "1700", "1170", "1180", "1510",
            "1000", "1010", "1900", "1910",
            "1120", "1150", "1460", "1715", "1799"]

CMPL_HEADER = (["CoCd", "GL", "Short Text", "Main grouping", "Grouping",
                "SGNA", "Manufacturing", "R & D", "TBL", "diff", "TOTAL"] + PC_ORDER)


def _row(gl, short, main, grouping, units):
    u = {pc: 0.0 for pc in PC_ORDER}
    u.update({str(k): float(v) for k, v in units.items()})
    tbl = round(sum(u.values()), 6)
    base = [1000, gl, short, main, grouping, 0.0, 0.0, 0.0, tbl, 0.0, tbl]
    return base + [u[pc] for pc in PC_ORDER]


# RAW sign: revenue negative, expenses positive (as WF-4 writes Current Month PL)
DATA = [
    _row(3001000, "Domestic Sales", "Sales", "Domestic", {"1170": -5000, "1180": -3000}),
    _row(3002000, "Export Sales", "Sales", "Exports",
         {"1410": -8000, "1130": -6000, "1170": -7000, "1180": -3000, "1000": -19740.75}),
    _row(3104000, "Job Works Rev", "Sales", "Other Operational Income Toll", {"1170": -400}),
    _row(3105000, "R&D income", "Sales", "Other Operational Income R & D", {"1510": -300}),
    _row(3106000, "Export incance", "Sales", "Other Operational Income export", {"1180": -120}),
    _row(3107000, "Misc op income", "Sales", "Other Operational Income", {"1170": -260}),
    _row(3108000, "RM&PM recovery", "Sales", "Other Operational Income RM & PM", {"1130": -70}),
    _row(3900000, "Interest income", "Non Operational Income", "Other Non Operational Income", {"1000": -85}),
    _row(4001000, "RM consumption", "Cogs", "Consumption",
         {"1410": 4000, "1130": 3000, "1170": 3500, "1180": 2000}),
    _row(4051000, "Price diff", "Cogs", "Contra", {"1410": 50, "1170": 40}),
    _row(5101000, "Salaries", "Expenses", "Manpower Cost",
         {"1410": 280, "1130": 324, "1170": 536, "1180": 236, "1000": 700, "1010": 300}),
    _row(5201000, "Power", "Expenses", "Energy Cost",
         {"1410": 48, "1130": 36, "1170": 203, "1180": 53, "1900": 10}),
    _row(5301000, "Upkeep", "Expenses", "Facility Maintenance",
         {"1410": 29, "1130": 25, "1170": 72, "1180": 26}),
    _row(5401000, "Lab", "Expenses", "Laboratory expenses",
         {"1410": 30, "1130": 35, "1170": 49, "1180": 13, "1510": 90}),
    _row(5501000, "Consumables", "Expenses", "General Consumables",
         {"1410": 4, "1130": 2, "1170": 10, "1180": 6}),
    _row(5601000, "Admin", "Expenses", "Admin Overheads", {"1170": 12, "1000": 6}),
    _row(5602000, "Legal", "Expenses", "Legal & Professional", {"1170": 4}),
    _row(5603000, "Travel", "Expenses", "Travelling Expenses", {"1170": 3, "1000": 2}),
    _row(5604000, "Phone", "Expenses", "Communication", {"1170": 2}),
    _row(5701000, "Job charges", "Expenses", "Conversion Charges", {"1170": 0.27}),
    _row(5801000, "Freight out", "Expenses", "Forwarding / Distribution", {"1170": 5, "1000": 3}),
    _row(5901000, "R&D spend", "Expenses", "R & D Expenses", {"1510": 120}),
    _row(5951000, "Promo", "Expenses", "Sales Promotlon", {"1170": 7}),
    _row(6001000, "Depn", "Depreciation", "Depreciation",
         {"1410": 24, "1130": 47, "1170": 172, "1180": 53}),
    _row(6002000, "Amort", "Depreciation", "Amortisation", {"1170": 3}),
    _row(7001000, "Interest", "Finance", "lnterest", {"1000": 480}),
    _row(8001000, "Income tax", "Tax", "Tax", {"1000": 725}),
]

CMPL_VALUES = [["Plant-wise source (Current Month PL)"], list(CMPL_HEADER)] + DATA


@pytest.fixture(scope="module")
def cfg():
    return W.load_config()


def _run(cfg, values, codes=None):
    codes = codes if codes is not None else W.parse_cmpl_unit_headers(values, cfg)
    facts, cmpl_diag = W.parse_current_month_pl(values, cfg, codes)
    plant_cols, plant_diag = W.build_plant_columns(cfg, codes)
    pivot_spec, pivot_gt = W.build_pivot_spec(facts, cfg, codes)
    os_rows, os_diag = W.build_operating_statement(facts, plant_cols, cfg)
    pl_rows, pl_diag = W.build_plant_pl(os_rows, plant_cols, cfg)
    recon = W.reconciliation(facts, os_rows, plant_cols, pivot_gt, cfg, codes, cmpl_diag)
    review = W.build_review(cfg, recon, plant_diag, os_diag, cmpl_diag)
    status, blocking, warnings = W.evaluate_wf5_status(cmpl_diag=cmpl_diag, plant_diag=plant_diag, recon=recon)
    return dict(codes=codes, facts=facts, cmpl_diag=cmpl_diag, plant_cols=plant_cols,
               plant_diag=plant_diag, pivot_spec=pivot_spec, pivot_gt=pivot_gt,
               os_rows=os_rows, os_diag=os_diag, pl_rows=pl_rows, pl_diag=pl_diag,
               recon=recon, review=review, status=status, blocking=blocking, warnings=warnings)


@pytest.fixture(scope="module")
def built(cfg):
    return _run(cfg, CMPL_VALUES)


# ===== 1. config validation ===============================================
def test_config_is_downstream_and_locks_upstream(cfg):
    assert cfg["workflow"] == "WF-5"
    assert cfg["upstream"]["current_month_pl_tab"] == "Current month PL"
    assert set(cfg["upstream"]["locked_upstream"]) == {"WF-1", "WF-2", "WF-3", "WF-4"}
    tabs = set(cfg["output"]["tabs"].values())
    assert len(tabs) == 5
    assert tabs.isdisjoint({"Current month PL", "PL INR ", "Mapping Pivot", "RAW TB", "Budget 26-27"})


def test_config_has_no_unexplained_hardcoded_numbers(cfg):
    for e in cfg["manual_adjustment_register"]["entries"]:
        t = e["wf5_treatment"]
        assert ("NOT applied" in t or "DROPPED" in t or "NOT reproduced" in t or "NOT IN SCOPE" in t)
        assert e["review_category"] in cfg["review_categories"]
    assert cfg["exclude_profitcentres_from_mfg_expense"]["apply"] is False


def test_config_function_reclass_unchanged():
    """2026-11-20: OBR-10/OBR-11/OBR-11B are now APPLIED (ref.wf4_gl_function_override / V0028) --
    no longer the disclosed-but-unused carry-forward this pin originally checked. See
    docs/migration/wf4-wf5-function-reclass-obr10-obr11-fix.md."""
    cfg = W.load_config()
    fr = cfg["function_reclass"]
    entries = {e["obr"]: e for e in fr["entries"]}
    assert set(entries) == {"OBR-10", "OBR-11", "OBR-11B"}
    assert {e["gl"] for e in entries.values()} == {6101510, 5501020}
    for e in entries.values():
        assert "amount" not in e["rule"]
        assert e["wf4_applies"] is True and e["wf5_applies"] is True


def test_centralized_tolerance_not_the_looser_google_default(cfg):
    """CLAUDE.md Sec.3 binding rule: the INR 100 centralized tolerance, never a workflow-specific
    one. 0.001 lakh = INR 100; Google's own wf5-config.json default (0.01 lakh = INR 1,000) must
    NOT be used."""
    assert cfg["recon_tolerance_lakh"] == pytest.approx(100 / 100_000)
    assert cfg["recon_tolerance_inr"] == 100


# ===== 2. CMPL parse =====================================================
def test_cmpl_headers_dynamic(built):
    assert built["codes"] == PC_ORDER


def test_cmpl_parse_row_count_and_amounts(built):
    facts = built["facts"]
    assert len(facts) == len(DATA)
    exp = next(f for f in facts if f["grouping"] == "Exports")
    assert exp["units"]["1410"] == -8000
    assert exp["units"]["1000"] == -19740.75
    assert built["cmpl_diag"]["per_row_total_vs_units_max_lakh"] <= 0.0001


# ===== 3. plant column partition / Japan / POC ============================
def test_plant_columns_partition_every_profit_centre_once(built):
    d = built["plant_diag"]
    assert d["partition_ok"] is True
    assert d["profit_centres_not_covered"] == []
    assert d["profit_centres_double_covered"] == {}


def test_no_japan_column_anywhere(built):
    assert built["plant_diag"]["japan_excluded"] is True
    assert built["pl_diag"]["japan_column_present"] is False
    for lab in built["pl_diag"]["column_labels"]:
        assert "japan" not in lab.lower()


def test_poc_validated_plant_is_unit7_1170(built, cfg):
    assert cfg["plants"]["poc_validated_plant"] == "1170"
    poc = [c for c in built["plant_cols"] if c["poc_validated"]]
    assert len(poc) == 1 and poc[0]["code"] == "1170" and poc[0]["label"] == "Unit-7"


def test_co_column_aggregates_the_four_sgna_profit_centres(built):
    co = next(c for c in built["plant_cols"] if c["group"] == "CO")
    assert set(co["profit_centres"]) == {"1000", "1010", "1900", "1910"}


def test_other_column_is_the_dormant_unused_set(built):
    oth = next(c for c in built["plant_cols"] if c["group"] == "OTHER")
    assert set(oth["profit_centres"]) == {"1120", "1150", "1460", "1715", "1799"}


# ===== 4. aggregation / sign / no double count ===========================
def test_income_line_sign_is_flipped_positive(built):
    exports = next(r for r in built["os_rows"] if r["key"] == "exports")
    assert exports["values"]["Unit-1"] == 8000.0
    assert exports["values"]["Unit-7"] == 7000.0
    assert exports["total"] == pytest.approx(8000 + 6000 + 7000 + 3000 + 19740.75)


def test_exports_reallocation_NOT_applied_co_retains_revenue(built):
    exports = next(r for r in built["os_rows"] if r["key"] == "exports")
    co_label = next(c["label"] for c in built["plant_cols"] if c["group"] == "CO")
    assert exports["values"][co_label] == pytest.approx(19740.75)


def test_mfg_expense_sign_is_positive_and_admin_folds_four_groupings(built):
    admin = next(r for r in built["os_rows"] if r["key"] == "mfg_admin")
    assert admin["values"]["Unit-7"] == pytest.approx(12 + 4 + 3 + 2)
    co_label = next(c["label"] for c in built["plant_cols"] if c["group"] == "CO")
    assert admin["values"][co_label] == pytest.approx(6 + 2)


def test_total_column_equals_sum_of_plant_columns_every_line(built):
    labels = [c["label"] for c in built["plant_cols"]]
    for r in built["os_rows"]:
        if r["row_type"] != "DETAIL" or r["na"]:
            continue
        s = sum(r["values"][l] or 0.0 for l in labels)
        assert s == pytest.approx(r["total"] or 0.0, abs=1e-6), r["key"]


def test_subtotals_do_not_double_count(built):
    ti = next(r for r in built["os_rows"] if r["key"] == "total_income")
    inc_detail = [r for r in built["os_rows"]
                  if r["row_type"] == "DETAIL" and not r["na"]
                  and r["key"] in built["os_diag"]["income_line_keys"]]
    for lab in built["pl_diag"]["column_labels"]:
        assert ti["values"][lab] == pytest.approx(sum(r["values"][lab] or 0.0 for r in inc_detail))


def test_cogs_is_rendered_na_per_plant(built):
    for key in ("cogs_rmpm", "cogs_other", "material_consumption"):
        row = [r for r in built["os_rows"] if r["key"] == key]
        assert len(row) == 1, key
        assert row[0]["na"] is True, key
        assert all(v is None for v in row[0]["values"].values()), key


def test_rollups_exclude_cogs_and_match_formula(built):
    te = next(r for r in built["os_rows"] if r["key"] == "total_expenses")
    mfg_sub = next(r for r in built["os_rows"] if r["key"] == "mfg_subtotal")
    depr = next(r for r in built["os_rows"] if r["key"] == "depreciation")
    for lab in built["pl_diag"]["column_labels"]:
        assert te["values"][lab] == pytest.approx((mfg_sub["values"][lab] or 0.0) + (depr["values"][lab] or 0.0))
    npf = next(r for r in built["os_rows"] if r["key"] == "net_profit")
    ti = next(r for r in built["os_rows"] if r["key"] == "total_income")
    for lab in built["pl_diag"]["column_labels"]:
        assert npf["values"][lab] == pytest.approx((ti["values"][lab] or 0.0) - (te["values"][lab] or 0.0))


# ===== 5. reconciliation R1..R6 =========================================
def test_recon_R1_total_equals_sum_columns(built):
    r1 = next(c for c in built["recon"]["checks"] if c["id"] == "R1")
    assert r1["ok"] is True and r1["offenders"] == []


def test_recon_R2_other_column_near_zero(built):
    r2 = next(c for c in built["recon"]["checks"] if c["id"] == "R2")
    assert r2["ok"] is True and r2["value_lakh"] == 0.0


def test_recon_R3_poc_plant_fully_covered(built):
    r3 = next(c for c in built["recon"]["checks"] if c["id"] == "R3")
    assert r3["ok"] is True, r3
    assert r3["diff"] == 0.0


def test_recon_R4_pivot_grand_totals_tie_to_cmpl_columns(built):
    r4 = next(c for c in built["recon"]["checks"] if c["id"] == "R4")
    assert r4["ok"] is True and r4["offenders"] == []


def test_recon_R6_export_residual_is_disclosed_not_forced(built):
    r6 = next(c for c in built["recon"]["checks"] if c["id"] == "R6")
    assert r6["hard_fail"] is False and r6["review_category"] == "EXTERNAL SOURCE"
    assert r6["co_column_exports_lakh"] == pytest.approx(19740.75)
    assert r6["reallocation_amount_lakh"] == 19740.75


def test_recon_overall_reconciled(built):
    assert built["recon"]["reconciled"] is True
    assert built["recon"]["hard_failed"] == []


# ===== 6. Review output ==================================================
def test_review_has_a_row_for_every_register_entry_classified(built, cfg):
    cats = {r[1] for r in built["review"]}
    assert cats.issubset(set(cfg["review_categories"] + ["PASS_WITH_WARNINGS"]))
    reg_ids = {e["id"] for e in cfg["manual_adjustment_register"]["entries"]}
    for rid in reg_ids:
        assert any(rid in r[10] for r in built["review"]), rid


def test_review_row_export_reallocation_is_external_source(built):
    hits = [r for r in built["review"] if "PWA-1" in r[10]]
    assert hits and hits[0][1] == "EXTERNAL SOURCE"
    assert "OBR-3" in hits[0][11]
    assert hits[0][9] == "class 5"


def test_review_classifies_unresolved_constants(built):
    for rid in ("PWA-3", "PWA-8"):
        hit = next(r for r in built["review"] if rid in r[10])
        assert hit[1] == "UNRESOLVED"


def test_review_japan_and_cogs_and_ccpc_are_not_in_poc(built):
    labels = " | ".join(r[4] for r in built["review"])
    assert "Japan" in labels and "Material Consumption (per plant)" in labels and "CCPC" in labels
    for needle in ("Japan / Non-Japan", "CCPC $/1000"):
        hit = next(r for r in built["review"] if needle in r[4])
        assert hit[1] == "NOT IN POC"


def test_review_never_hides_a_reconciliation_failure(built):
    checknames = {c.get("check") for c in built["recon"]["checks"]}
    reviewed = {r[4] for r in built["review"]}
    assert len({c for c in checknames if c in reviewed}) >= 4


# ===== 7. status ladder / determinism / no-throw ========================
def test_status_pass_with_warnings_on_clean_fixture(built):
    assert built["status"] == "PASS_WITH_WARNINGS"
    assert built["blocking"] == []
    assert built["warnings"]


def test_status_fail_on_broken_partition(cfg):
    codes = W.parse_cmpl_unit_headers(CMPL_VALUES, cfg)
    facts, cmpl_diag = W.parse_current_month_pl(CMPL_VALUES, cfg, codes)
    plant_cols, plant_diag = W.build_plant_columns(cfg, codes + ["9999"])
    assert plant_diag["partition_ok"] is False
    status, blocking, _ = W.evaluate_wf5_status(
        cmpl_diag=cmpl_diag, plant_diag=plant_diag, recon={"hard_failed": [], "soft_failed": []})
    assert status == "FAIL"
    assert any("partition" in b for b in blocking)


def test_status_fail_on_empty_cmpl(cfg):
    facts, cmpl_diag = W.parse_current_month_pl([["t"], list(CMPL_HEADER)], cfg, PC_ORDER)
    status, blocking, _ = W.evaluate_wf5_status(
        cmpl_diag=cmpl_diag, plant_diag={"partition_ok": True, "profit_centres_not_covered": [],
                                         "profit_centres_double_covered": {}},
        recon={"hard_failed": [], "soft_failed": []})
    assert status == "FAIL" and any("empty" in b for b in blocking)


def test_status_fail_on_upstream_blocking(built):
    status, blocking, _ = W.evaluate_wf5_status(
        cmpl_diag=built["cmpl_diag"], plant_diag=built["plant_diag"], recon=built["recon"],
        upstream_blocking_rows=2)
    assert status == "FAIL" and any("WF-4" in b and "BLOCKING" in b for b in blocking)


def test_status_fail_if_wf4_output_modified(built):
    status, blocking, _ = W.evaluate_wf5_status(
        cmpl_diag=built["cmpl_diag"], plant_diag=built["plant_diag"], recon=built["recon"],
        wf4_tabs_unmodified=False)
    assert status == "FAIL" and any("modified by WF-5" in b for b in blocking)


def test_determinism_same_inputs_same_outputs(cfg):
    def run():
        b = _run(cfg, CMPL_VALUES)
        return json.dumps([b["os_rows"], b["recon"]["checks"], b["review"]], sort_keys=True, default=str)
    assert run() == run()


def test_oracle_never_raises_on_degenerate_input(cfg):
    for vals in ([], [[]], [["title"]], [["title"], list(CMPL_HEADER)]):
        codes = W.parse_cmpl_unit_headers(vals, cfg) or PC_ORDER
        b = _run(cfg, vals, codes)
        assert b["status"] in ("FAIL", "PASS_WITH_WARNINGS", "PASS")


def test_no_client_manual_adjustment_value_appears_as_a_wf5_number(built):
    banned = {4143.6, 2821.49, 1873.87, 1104.41, 2355.24, 2450.28, 624.16, 46.65, 0.44}
    for r in built["os_rows"] + built["pl_rows"]:
        for v in (r.get("values") or {}).values():
            if isinstance(v, (int, float)):
                assert round(abs(v), 2) not in banned
        if isinstance(r.get("total"), (int, float)):
            assert round(abs(r["total"]), 2) not in banned


# ===== BUG-1 (profit-centre header guard) regression, ported from D-064d ==
def test_bug1_phantom_headers_not_treated_as_profit_centres(cfg):
    hdr = list(CMPL_HEADER) + ["Main grouping", "Grouping", "Mapping status"]
    vals = [["title"], hdr] + [_row(3001000, "x", "Sales", "Domestic", {"1170": -5})]
    codes = W.parse_cmpl_unit_headers(vals, cfg)
    assert codes == PC_ORDER
    assert "Main grouping" not in codes and "Grouping" not in codes and "Mapping status" not in codes


def test_bug1_scan_stops_at_first_non_numeric_header(cfg):
    hdr = list(CMPL_HEADER[:11]) + ["1410", "1130", "Recon", "1700"]
    vals = [["t"], hdr, [1000, 3001000, "x", "Sales", "Domestic"] + [0] * 4]
    assert W.parse_cmpl_unit_headers(vals, cfg) == ["1410", "1130"]


def test_bug1_real_numeric_profit_centres_still_detected_and_ordered(cfg):
    order = ["1410", "1170", "1180", "9001", "12345"]
    hdr = list(CMPL_HEADER[:11]) + order
    vals = [["t"], hdr, [1000, 3001000, "x", "Sales", "Domestic"] + [0] * len(order)]
    assert W.parse_cmpl_unit_headers(vals, cfg) == order


def test_bug1_wf4_and_wf5_parsers_share_the_numeric_code_rule():
    import mis_wf4_reporting as W4
    for bad in ("Main grouping", "Grouping", "Mapping status", "", "Recon", "1410x", "TOTAL"):
        assert not W._is_profit_centre_code(bad)
    assert W._is_profit_centre_code("1410")
    # WF-4's gl_class boundary rule is independent of WF-5's profit-centre guard, but both modules
    # must agree that a profit-centre code is strictly a 3-5 digit number (no WF4-specific helper
    # of the same name exists -- this asserts WF-4 is importable alongside WF-5 without collision)
    assert W4.gl_class(2999999) == "PL" and W4.gl_class(2999998) == "BS"


# ===== BUG-7-equivalent: R2 tolerance is the CENTRALIZED project control ===
def test_bug7_r2_uses_centralized_tolerance_lakh(cfg):
    codes = W.parse_cmpl_unit_headers(CMPL_VALUES, cfg)
    facts, cd = W.parse_current_month_pl(CMPL_VALUES, cfg, codes)
    pcs, _ = W.build_plant_columns(cfg, codes)
    _, gt = W.build_pivot_spec(facts, cfg, codes)
    osr, _ = W.build_operating_statement(facts, pcs, cfg)
    rc = W.reconciliation(facts, osr, pcs, gt, cfg, codes, cd)
    r2 = next(c for c in rc["checks"] if c["id"] == "R2")
    assert r2["tolerance_lakh"] == pytest.approx(0.001)
    oth = next(c["label"] for c in pcs if c["group"] == "OTHER")
    for r in osr:
        if r["row_type"] == "DETAIL" and not r["na"]:
            r["values"][oth] = 0.002
            break
    rc2 = W.reconciliation(facts, osr, pcs, gt, cfg, codes, cd)
    assert next(c for c in rc2["checks"] if c["id"] == "R2")["ok"] is False


def test_bug7_boundary_values(cfg):
    tol = cfg["recon_tolerance_lakh"]
    assert round(0.00099, 10) <= tol
    assert round(0.00100, 10) <= tol
    assert not (round(0.001001, 10) <= tol)


# ===== GAP-1-equivalent: written client-output error tokens fail WF-5 =====
def test_gap1_scan_error_tokens_finds_every_error_family():
    grid = [["ok", 1.0], ["=SUM(A1:A2)", "#REF!"], ["#DIV/0!", "#VALUE!"], ["#N/A", "#NAME?"]]
    hits = W.scan_error_tokens(grid)
    toks = {h["token"] for h in hits}
    assert {"#REF!", "#DIV/0!", "#VALUE!", "#N/A", "#NAME?"}.issubset(toks)
    assert W.scan_error_tokens([["all", "fine"], [1, 2]]) == []


def test_gap1_status_fails_on_client_output_error_tokens_even_when_reconciled(built):
    clean = built["recon"]
    assert clean["reconciled"] is True and clean["hard_failed"] == []
    status, blocking, _ = W.evaluate_wf5_status(
        cmpl_diag=built["cmpl_diag"], plant_diag=built["plant_diag"], recon=clean,
        client_output_error_tokens=[{"tab": "Plant wise", "row": 9,
                                     "col": 2, "token": "#REF!"}])
    assert status == "FAIL"
    assert any("GAP-1" in b and "#REF!" in b for b in blocking)


def test_gap1_status_passes_when_client_output_clean(built):
    status, _, _ = W.evaluate_wf5_status(
        cmpl_diag=built["cmpl_diag"], plant_diag=built["plant_diag"], recon=built["recon"],
        client_output_error_tokens=[])
    assert status == "PASS_WITH_WARNINGS"


# ===== D-066 client-presentation structure (ported from test_wf5_d066.py) ==
def _osk(b):
    return [r["key"] for r in b["os_rows"]]


def _plk(b):
    return [r["key"] for r in b["pl_rows"]]


def test_operating_statement_row_hierarchy(built):
    hdrs = [r["label"] for r in built["os_rows"] if r["row_type"] == "SECTION_HEADER"]
    assert hdrs == ["Income", "COGS", "Profitability", "Manufacturing Expenses:", "Operational statistics"]
    keys = _osk(built)
    for k in ("exports", "domestic", "toll_manufacturing", "product_development",
              "export_incentives", "other_income", "total_income"):
        assert k in keys
    assert keys.index("total_income") > keys.index("other_income")
    assert keys.index("cogs_rmpm") < keys.index("cogs_other") < keys.index("material_consumption")
    mfg7 = ["mfg_manpower", "mfg_energy", "mfg_facility", "mfg_lab",
            "mfg_consumables", "mfg_admin", "mfg_conversion"]
    for a, b in zip(mfg7, mfg7[1:]):
        assert keys.index(a) < keys.index(b)
    assert keys.index("mfg_subtotal") > keys.index("mfg_conversion")
    assert keys.index("depreciation") > keys.index("mfg_subtotal")
    assert next(r for r in built["os_rows"] if r["key"] == "mfg_subtotal")["label"] == "Total"
    assert next(r for r in built["os_rows"] if r["key"] == "net_profit")["label"] == "Net Profit"


def test_plant_pl_row_hierarchy_is_distinct(built):
    hdrs = [r["label"] for r in built["pl_rows"] if r["row_type"] == "SECTION_HEADER"]
    assert hdrs == ["SUMMARY", "SALES", "COGS", "MANUFACTURING EXPENSES"]
    keys = _plk(built)
    for k in ("summary_income", "summary_expenses", "summary_finance_cost", "summary_pat",
              "summary_consumption", "summary_gross_margin", "summary_gross_margin_pct"):
        assert k in keys
    assert keys.index("domestic") < keys.index("hedging") < keys.index("toll_manufacturing")
    assert next(r for r in built["pl_rows"] if r["key"] == "mfg_subtotal")["label"] == "Sub-total"
    assert next(r for r in built["pl_rows"] if r["key"] == "net_profit")["label"] == "Gross Profit"
    assert "net_profit_pct" not in keys and "cash_profit_pct" not in keys
    assert "qty_lakhs" not in keys and "ccpc" not in keys
    assert set(_osk(built)) != set(keys)


def test_hedging_row_present_na_with_documented_gl_source(built, cfg):
    hl = cfg["hedging_line"]
    assert hl["candidate_gls"] == [3909500]
    assert "6508000" in hl["excluded_gls"] and "6508100" in hl["excluded_gls"]
    assert hl["poc_render"] == "N/A"
    hrow = next(r for r in built["pl_rows"] if r["key"] == "hedging")
    assert hrow["na"] is True and all(v is None for v in hrow["values"].values())
    assert "hedging" not in [l["key"] for l in cfg["income_lines"]["lines"]]
    ti = next(l for l in cfg["rollup_lines"]["lines"] if l["key"] == "total_income")
    assert "hedging" not in ti["members"]
    hit = next(r for r in built["review"] if "OBR-18" in r[11])
    assert "3909500" in hit[10] and "6508100" in hit[10]


def test_hedging_does_not_consume_unrealised_forex(built, cfg):
    assert "6508100" not in json.dumps(cfg["income_lines"])
    assert "6508000" not in json.dumps(cfg["income_lines"])
    for _s, ln, _sg, main in W._iter_line_specs(cfg):
        for g in ln.get("groupings", []):
            assert "6508100" not in str(g) and "6508000" not in str(g)
    hedge_os = [r for r in built["os_rows"] if r["key"] == "hedging"]
    assert hedge_os == []


def test_rm_pm_and_other_cogs_rows_exist_na_with_future_hook(built, cfg):
    cl = {l["key"]: l for l in cfg["cogs_lines"]["lines"]}
    assert cl["cogs_rmpm"]["label_operating_statement"] == "COGS - RMPM"
    assert cl["cogs_rmpm"]["label_plant_pl"] == "RM PM"
    assert cl["cogs_other"]["label_operating_statement"] == "COGS - Other"
    assert cl["cogs_other"]["label_plant_pl"] == "Other COGS"
    hook = cl["cogs_rmpm"]["deterministic_total_source"]
    assert hook["main_grouping"] == "Cogs" and "Actual RM & PM, Sales Register" in hook["groupings"]
    for keys in (_osk(built), _plk(built)):
        assert "cogs_rmpm" in keys and "cogs_other" in keys
    assert next(r for r in built["pl_rows"] if r["key"] == "cogs_rmpm")["label"] == "RM PM"
    assert next(r for r in built["pl_rows"] if r["key"] == "cogs_other")["label"] == "Other COGS"
    assert any("RM PM" in r[4] and r[1] == "EXTERNAL SOURCE" for r in built["review"])
    assert any("Other COGS" in r[4] and r[1] == "UNRESOLVED" for r in built["review"])


def test_gross_profit_formula_traced(built, cfg):
    nl = next(l for l in cfg["rollup_lines"]["lines"] if l["key"] == "net_profit")
    assert nl["formula"] == "total_income - total_expenses"
    assert nl["label_operating_statement"] == "Net Profit" and nl["label_plant_pl"] == "Gross Profit"
    npf = next(r for r in built["os_rows"] if r["key"] == "net_profit")
    ti = next(r for r in built["os_rows"] if r["key"] == "total_income")
    te = next(r for r in built["os_rows"] if r["key"] == "total_expenses")
    for lab in built["pl_diag"]["column_labels"]:
        assert npf["values"][lab] == pytest.approx((ti["values"][lab] or 0.0) - (te["values"][lab] or 0.0))


def test_cash_profit_formula_is_gross_profit_plus_depreciation(built, cfg):
    cl = next(l for l in cfg["rollup_lines"]["lines"] if l["key"] == "cash_profit")
    assert cl["formula"] == "net_profit + depreciation"
    cp = next(r for r in built["os_rows"] if r["key"] == "cash_profit")
    npr = next(r for r in built["os_rows"] if r["key"] == "net_profit")
    dep = next(r for r in built["os_rows"] if r["key"] == "depreciation")
    for lab in built["pl_diag"]["column_labels"]:
        assert cp["values"][lab] == pytest.approx((npr["values"][lab] or 0.0) + (dep["values"][lab] or 0.0))


def test_no_forwarding_rd_expenses_sales_promo_as_client_rows(built, cfg):
    banned = {"mfg_forwarding", "mfg_rd_expenses", "mfg_sales_promo"}
    assert banned.isdisjoint(set(_osk(built)))
    assert banned.isdisjoint(set(_plk(built)))
    sl = cfg["mfg_expense_lines"]["support_line"]
    assert sl["client_facing"] is False
    assert set(sl["groupings"]) == {"Forwarding / Distribution", "R & D Expenses", "Sales Promotlon"}
    r3 = next(c for c in built["recon"]["checks"] if c["id"] == "R3")
    assert r3["ok"] is True and r3["diff"] == 0.0
    assert "support_groupings_lakh" in r3


def test_mfg_subtotal_members_are_only_the_seven_client_rows(built, cfg):
    ms = next(l for l in cfg["rollup_lines"]["lines"] if l["key"] == "mfg_subtotal")
    assert ms["members"] == ["mfg_manpower", "mfg_energy", "mfg_facility", "mfg_lab",
                             "mfg_consumables", "mfg_admin", "mfg_conversion"]
    sub = next(r for r in built["os_rows"] if r["key"] == "mfg_subtotal")
    for lab in built["pl_diag"]["column_labels"]:
        s = sum(next(r for r in built["os_rows"] if r["key"] == k)["values"][lab] or 0.0
                for k in ms["members"])
        assert sub["values"][lab] == pytest.approx(s)


def test_no_fabricated_value_for_any_na_row(built):
    for r in built["os_rows"] + built["pl_rows"]:
        if r["na"]:
            assert r["total"] is None
            assert all(v is None for v in (r["values"] or {}).values())


# ===== Real-data integration (the authoritative latest WF-4 output) =======
@pytest.mark.skipif(not os.path.exists(WF4_OUTPUT), reason="latest validated WF-4 output not present")
def test_real_wf4_output_current_month_pl_reconciles():
    import hashlib
    import openpyxl
    with open(WF4_OUTPUT, "rb") as fh:
        digest = hashlib.sha256(fh.read()).hexdigest()
    assert digest == "849f894fe5a50196e35e529f3107a210c8c9f7b3f6af3afa4c304b7172fc3a1f", \
        "the latest WF-4 output on disk no longer matches the hash recorded in CLAUDE.md Sec.5.4"

    wb = openpyxl.load_workbook(WF4_OUTPUT, data_only=True)
    ws = wb["Current Month PL"]
    values = [[c.value for c in row] for row in ws.iter_rows()]

    cfg = W.load_config()
    b = _run(cfg, values)
    assert b["cmpl_diag"]["fact_count"] == 173            # the known PL-row count (CLAUDE.md Sec.5.1)
    assert b["plant_diag"]["partition_ok"] is True
    assert b["recon"]["reconciled"] is True
    r1 = next(c for c in b["recon"]["checks"] if c["id"] == "R1")
    r3 = next(c for c in b["recon"]["checks"] if c["id"] == "R3")
    r4 = next(c for c in b["recon"]["checks"] if c["id"] == "R4")
    assert r1["ok"] and r3["ok"] and r4["ok"]
    assert b["status"] == "PASS_WITH_WARNINGS"
    assert b["blocking"] == []
