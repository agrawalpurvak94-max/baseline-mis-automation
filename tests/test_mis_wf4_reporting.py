"""Offline tests for the WF-4 (Consolidated MIS Reporting Engine) oracle,
services/mis_workbook_builder/mis_wf4_reporting.py.

Per the OFFLINE FIRST rule: these pin the business rules BEFORE sql/repeatable/R__15_mis_wf4_procs
.sql. Categories: normal, boundary, empty-input, failure, reconciliation, and a real-input section
that targets the EXACT figures the executed Google WF-4 Result reported (execution 10114, same
run_id MED-MIS-20261021-145350-b47a8c shared across the whole WF-6 chain, same real workbook WF-1/
WF-2/WF-3 already validate) -- since WF-4 uses the SAME BS_PL_WORKBOOK classification authority
WF-3 already confirmed working, the real-data figures should match closely.
"""
import hashlib
import sys
from decimal import Decimal

import pytest

from conftest import REPO, ROOT

sys.path.insert(0, str(REPO / "services" / "mis_workbook_builder"))
import mis_wf1_inputs as wf1  # noqa: E402
import mis_wf4_reporting as wf4  # noqa: E402

REAL_INPUT = ROOT / "Input" / "Raw TB 2.xlsx"
REAL_SHA = "77c089b1673b0af6281acfd7f03d08281d424dc222aba028131c8af418bda674"
needs_real = pytest.mark.skipif(not REAL_INPUT.exists(), reason="real input not present on this machine")


@pytest.fixture(scope="module")
def cfg():
    return wf4.load_config()


def mk_raw(gl, bal=0, debit=0, credit=0, units=None, short_text="x", crcy="INR"):
    return wf4.RawRow(
        row_no=0, gl_raw=str(gl), short_text=short_text, crcy=crcy,
        bal_carryforward=Decimal(str(bal)), debit=Decimal(str(debit)), credit=Decimal(str(credit)),
        units={i: Decimal(str(v)) for i, v in (units or {}).items()},
    )


def entry(main, grp):
    return wf4.MappingEntry(main_grouping=main, grouping_name=grp)


# ---- config loads -------------------------------------------------------------------------------

def test_config_loads_58_pl_inr_lines(cfg):
    assert len(cfg["pl_inr"]["lines"]) == 58


def test_config_poc_hardcodes_use_the_executed_override_values(cfg):
    """Config default meiji=817 / intercompany_usd=7603.76 were NOT what produced the accepted
    Trial-4 output; the executed WF-6 Trial Configuration override (117 / 3829) is."""
    assert cfg["poc_hardcodes"]["meiji_sales_lakh"]["value"] == 117.0
    assert cfg["poc_hardcodes"]["intercompany_sales_usd_lakh"]["value"] == 3829.0
    assert cfg["poc_hardcodes"]["manpower_reclass_lakh"]["value"] == 1010.0
    assert cfg["poc_hardcodes"]["sales_promotion_ic_lakh"]["value"] == 363.36


# ---- RAW TB parse / classify ---------------------------------------------------------------------

def test_classify_pl_lines_unmapped_blocking():
    rows = [mk_raw(9999999, bal=100)]
    lines, _, _ = wf4.build_lines(rows)
    classified, unmapped = wf4.classify_pl_lines(lines, {})
    assert unmapped == [9999999]
    assert classified[0].mapped is False


def test_classify_pl_lines_bs_gl_excluded_from_pl_classification():
    rows = [mk_raw(1100000, bal=100)]           # BS GL
    lines, _, _ = wf4.build_lines(rows)
    classified, unmapped = wf4.classify_pl_lines(lines, {})
    assert classified == [] and unmapped == []


def test_classify_pl_lines_mapped():
    rows = [mk_raw(3101100, bal=100)]
    op = {("1000", 3101100): entry("Sales", "Domestic")}
    lines, _, _ = wf4.build_lines(rows)
    classified, unmapped = wf4.classify_pl_lines(lines, op)
    assert unmapped == []
    assert classified[0].op_main == "Sales" and classified[0].op_mapping == "Domestic"


def test_section_of_from_section_by_main(cfg):
    assert wf4.section_of("Sales", cfg) == "Revenue"
    assert wf4.section_of("Cogs", cfg) == "COGS"
    assert wf4.section_of("Expenses", cfg) == "Operating Expenses"
    assert wf4.section_of("Unknown Thing", cfg) == "UNMAPPED"


# ---- reporting facts: function split, sign, dormant-unit drop ----------------------------------

def test_build_reporting_facts_sign_and_section(cfg):
    rows = [mk_raw(3101100, bal=0, debit=0, credit=100)]   # company_total = -100
    op = {("1000", 3101100): entry("Sales", "Domestic")}
    lines, _, _ = wf4.build_lines(rows)
    classified, _ = wf4.classify_pl_lines(lines, op)
    facts, diag = wf4.build_reporting_facts(classified, cfg)
    assert len(facts) == 1
    assert facts[0].section == "Revenue"
    assert facts[0].tbl == pytest.approx(-100 / cfg["lakh_divisor"])


def test_build_reporting_facts_opex_function_split_manufacturing_unit(cfg):
    # unit position 1 = profit centre 1410 (manufacturing, per cfg.unit_order[0])
    rows = [mk_raw(4000000, bal=0, debit=500, credit=0, units={1: 500})]
    op = {("1000", 4000000): entry("Expenses", "Man power Cost")}
    lines, _, _ = wf4.build_lines(rows)
    classified, _ = wf4.classify_pl_lines(lines, op)
    facts, diag = wf4.build_reporting_facts(classified, cfg)
    f = facts[0]
    assert f.section == "Operating Expenses"
    assert f.manufacturing == pytest.approx(500 / cfg["lakh_divisor"])
    assert f.sgna == 0 and f.rd == 0


def test_build_reporting_facts_dormant_unit_is_manufacturing_like_the_client(cfg):
    """OQ-P2-02 RESOLVED 2026-11-23 (owner: follow the client): unit 1120 (position 2 in cfg.unit_order) was DROPPED from the
    split by the Google config; the client's Current month PL has G = SUM(L:S)+SUM(X:Y), i.e. it is Manufacturing. Nothing is
    dropped any more: the three function columns add up to the GL's total."""
    assert cfg["unit_order"][1] == "1120"
    rows = [mk_raw(4000000, bal=0, debit=500, credit=0, units={2: 500})]
    op = {("1000", 4000000): entry("Expenses", "Man power Cost")}
    lines, _, _ = wf4.build_lines(rows)
    classified, _ = wf4.classify_pl_lines(lines, op)
    facts, diag = wf4.build_reporting_facts(classified, cfg)
    f = facts[0]
    assert f.manufacturing == pytest.approx(500 / cfg["lakh_divisor"]) and f.sgna == 0 and f.rd == 0
    assert f.split_sum == pytest.approx(f.tbl)
    assert diag["function_split_dropped_lakh"] == 0


def test_every_unit_is_in_exactly_one_function(cfg):
    fu = cfg["function_units"]
    placed = fu["MANUFACTURING"] + fu["SGNA"] + fu["RD"]
    assert sorted(placed) == sorted(cfg["unit_order"]) and len(set(placed)) == len(placed) and fu["DROP"] == []


def test_build_reporting_facts_sales_promotion_is_all_sgna_like_the_client(cfg):
    """Client Current month PL (GL 6100100 and 6101120): F = SUM(L:Z), G = 0, H = 0 -- the whole grouping is SGNA."""
    rows = [mk_raw(4000000, bal=0, debit=300, credit=0, units={1: 100, 2: 50, 9: 100, 15: 50})]   # mfg, dormant mfg, sgna, rd
    op = {("1000", 4000000): entry("Expenses", "Sales Promotlon")}
    lines, _, _ = wf4.build_lines(rows)
    classified, _ = wf4.classify_pl_lines(lines, op)
    f = wf4.build_reporting_facts(classified, cfg)[0][0]
    assert f.sgna == pytest.approx(300 / cfg["lakh_divisor"]) and f.manufacturing == 0 and f.rd == 0


def test_build_reporting_facts_rd_expenses_override_absorbs_whole_split(cfg):
    """mapping == 'R & D Expenses' -> rd = mfg+sgna+rd, mfg=sgna=0 (the whole function split
    folds into R&D for this one named mapping, matching the client's own GETPIVOTDATA pattern)."""
    rows = [mk_raw(4000000, bal=0, debit=300, credit=0, units={1: 100, 9: 200})]  # unit1=mfg, unit9=sgna(1000)
    op = {("1000", 4000000): entry("Expenses", "R & D Expenses")}
    lines, _, _ = wf4.build_lines(rows)
    classified, _ = wf4.classify_pl_lines(lines, op)
    facts, _ = wf4.build_reporting_facts(classified, cfg)
    f = facts[0]
    assert f.manufacturing == 0 and f.sgna == 0
    assert f.rd == pytest.approx(300 / cfg["lakh_divisor"])


def test_build_reporting_facts_non_opex_section_has_no_function_split(cfg):
    rows = [mk_raw(6000000, bal=0, debit=50, credit=0, units={1: 50})]
    op = {("1000", 6000000): entry("Finance", "lnterest")}
    lines, _, _ = wf4.build_lines(rows)
    classified, _ = wf4.classify_pl_lines(lines, op)
    facts, _ = wf4.build_reporting_facts(classified, cfg)
    f = facts[0]
    assert f.manufacturing == 0 and f.sgna == 0 and f.rd == 0
    assert f.section == "Finance"


# ---- budget normalization (own copy; mirrors mis_wf3_mapping's rule exactly) -------------------

def test_normalize_budget_subtotal_label_not_join_eligible():
    rows = [wf4.BudgetSourceRow(row_no=59, label="Sub-Total", period_values=[10.0] * 17)]
    cells = wf4.normalize_budget(rows)
    assert all(not c.join_eligible for c in cells)


def test_normalize_budget_normal_row_month_cols_eligible():
    rows = [wf4.BudgetSourceRow(row_no=3, label="Med India - Domestic", period_values=[10.0] * 17)]
    cells = wf4.normalize_budget(rows)
    month_cells = [c for c in cells if c.period in wf4.YTD_PERIOD_HEADERS]
    assert all(c.join_eligible for c in month_cells)
    assert len(month_cells) == 4


# ---- PL INR aggregation: detail, hardcode, subtotal, KPI ---------------------------------------

def _simple_facts(cfg, **overrides):
    """One fact per section covering the lines exercised by the simple aggregation tests."""
    base = dict(company_code="1000", short_text="", op_main="", op_mapping="", sign=1,
                sgna=0.0, manufacturing=0.0, rd=0.0, tbl=0.0, split_sum=0.0,
                units={c: 0.0 for c in cfg["unit_order"]}, total=0.0, diff=0.0)
    f = dict(base, gl=1, section="Revenue", op_main="Sales", op_mapping="Domestic", tbl=10.0)
    f.update(overrides)
    return [wf4.Fact(**f)]


def test_aggregate_pl_inr_detail_direct_sales_inr(cfg):
    facts = _simple_facts(cfg)
    lines, diag = wf4.aggregate_pl_inr(facts, [], cfg)
    by_key = {l["key"]: l for l in lines}
    # section_sign(Revenue) = -1; component tbl=10 -> actual = -1 * 10 = -10
    assert by_key["direct_sales_inr"]["actual"] == -10.0


def test_aggregate_pl_inr_intercompany_is_hardcode(cfg):
    facts = _simple_facts(cfg)
    lines, _ = wf4.aggregate_pl_inr(facts, [], cfg)
    by_key = {l["key"]: l for l in lines}
    assert by_key["intercompany_sales_usd"]["actual"] == 3829.0


def test_aggregate_pl_inr_direct_sales_usd_subtracts_ic_and_meiji(cfg):
    facts = [wf4.Fact(gl=1, company_code="1000", short_text="", section="Revenue",
                      op_main="Sales", op_mapping="Exports", sign=-1,
                      sgna=0.0, manufacturing=0.0, rd=0.0, tbl=5000.0, split_sum=0.0,
                      units={c: 0.0 for c in cfg["unit_order"]}, total=0.0, diff=0.0)]
    lines, _ = wf4.aggregate_pl_inr(facts, [], cfg)
    by_key = {l["key"]: l for l in lines}
    # sec_sign(-1) * 5000 = -5000; then - 3829 (IC) - 117 (meiji) = -8946
    assert by_key["direct_sales_usd"]["actual"] == pytest.approx(-8946.0)


def test_aggregate_pl_inr_subtotal_sums_members(cfg):
    facts = _simple_facts(cfg)
    lines, _ = wf4.aggregate_pl_inr(facts, [], cfg)
    by_key = {l["key"]: l for l in lines}
    expected = (by_key["direct_sales_inr"]["actual"] + by_key["direct_sales_usd"]["actual"]
                + by_key["intercompany_sales_usd"]["actual"] + by_key["meiji_sales"]["actual"])
    assert by_key["total_income"]["actual"] == pytest.approx(expected)


def test_aggregate_pl_inr_kpi_formula(cfg):
    facts = _simple_facts(cfg)
    lines, _ = wf4.aggregate_pl_inr(facts, [], cfg)
    by_key = {l["key"]: l for l in lines}
    expected = by_key["total_income"]["actual"] + by_key["total_operational_income"]["actual"]
    assert by_key["total_sales"]["actual"] == pytest.approx(expected)


def test_aggregate_pl_inr_ambiguous_budget_line_is_na(cfg):
    facts = _simple_facts(cfg)
    # ooi_rd was the ambiguous example until the client confirmed its Budget link (row 28) on 2026-11-23; fin_fe (Budget row 87,
    # "June only" in the client's sheet) is still pending.
    budget_rows = [wf4.BudgetSourceRow(row_no=87, label="FE Revaluation loss", period_values=[5.0] * 17)]
    cells = wf4.normalize_budget(budget_rows)
    lines, diag = wf4.aggregate_pl_inr(facts, cells, cfg)
    by_key = {l["key"]: l for l in lines}
    assert by_key["fin_fe"]["budget_status"] == "N/A_AMBIGUOUS"
    assert by_key["fin_fe"]["budget"] is None
    assert "fin_fe" in diag["ambiguous_budget_lines"]


def test_aggregate_pl_inr_ooi_rd_budget_link_confirmed_2026_11_23(cfg):
    """Client feedback 2026-11-23 item 1: PL INR C12 links to Budget row 28 (R & D Income - Direct)."""
    facts = _simple_facts(cfg)
    budget_rows = [wf4.BudgetSourceRow(row_no=28, label="R & D Income - Direct", period_values=[5.0] * 17)]
    lines, diag = wf4.aggregate_pl_inr(facts, wf4.normalize_budget(budget_rows), cfg)
    by_key = {l["key"]: l for l in lines}
    assert by_key["ooi_rd"]["budget_status"] != "N/A_AMBIGUOUS"
    assert by_key["ooi_rd"]["budget"] == pytest.approx(20.0)      # 4 YTD months x 5
    assert "ooi_rd" not in diag["ambiguous_budget_lines"]


def test_aggregate_pl_inr_no_crosswalk_entry_budget_zero(cfg):
    facts = _simple_facts(cfg, gl=2, section="Revenue", op_main="Sales", op_mapping="Other Operational Income Toll", tbl=0.0)
    lines, _ = wf4.aggregate_pl_inr(facts, [], cfg)
    by_key = {l["key"]: l for l in lines}
    assert by_key["ooi_toll"]["budget_status"] == "CLIENT_BUDGET_ZERO"
    assert by_key["ooi_toll"]["budget"] == 0.0


def test_aggregate_pl_inr_budget_crosswalk_1to1(cfg):
    facts = _simple_facts(cfg)
    budget_rows = [wf4.BudgetSourceRow(row_no=3, label="Med India - Domestic", period_values=[100.0] * 17)]
    cells = wf4.normalize_budget(budget_rows)
    lines, diag = wf4.aggregate_pl_inr(facts, cells, cfg)
    by_key = {l["key"]: l for l in lines}
    # 4 YTD months x 100 = 400
    assert by_key["direct_sales_inr"]["budget"] == pytest.approx(400.0)
    assert 3 in diag["budget_rows_consumed"]


# ---- mapping pivot reconciliation ----------------------------------------------------------------

def test_mapping_pivot_reconciles_clean(cfg):
    facts = _simple_facts(cfg)
    gt = wf4.build_mapping_pivot(facts, cfg["unit_order"])
    rec = wf4.mapping_pivot_reconciliation(gt, facts, cfg)
    assert rec["reconciled"] is True
    assert rec["diff"] == 0.0


def test_mapping_pivot_unit_totals_cross_check(cfg):
    facts = [wf4.Fact(gl=1, company_code="1000", short_text="", section="Revenue",
                      op_main="Sales", op_mapping="Domestic", sign=-1,
                      sgna=0.0, manufacturing=0.0, rd=0.0, tbl=1.0, split_sum=0.0,
                      units={c: (1.0 if c == cfg["unit_order"][0] else 0.0) for c in cfg["unit_order"]},
                      total=1.0, diff=0.0)]
    gt = wf4.build_mapping_pivot(facts, cfg["unit_order"])
    raw_totals = {cfg["unit_order"][0]: 1.0}
    rec = wf4.mapping_pivot_reconciliation(gt, facts, cfg, raw_tb_unit_totals=raw_totals)
    assert rec["reconciled"] is True


# ---- budget reconciliation (4-level) --------------------------------------------------------------

def test_budget_reconciliation_no_silent_loss(cfg):
    rows = [
        wf4.BudgetSourceRow(row_no=3, label="Med India - Domestic", period_values=[100.0] * 17),
        wf4.BudgetSourceRow(row_no=5, label="Med India - Meiji", period_values=[0.0] * 17),   # n/c-dead
    ]
    cells = wf4.normalize_budget(rows)
    recon = wf4.budget_reconciliation(cells, cfg, consumed_rows=[3])
    assert recon["no_silent_budget_loss"] is True
    assert recon["level4_residual_lakh"] == pytest.approx(0.0)


# ---- status ladder --------------------------------------------------------------------------------

def test_status_fail_on_unmapped_pl_gl():
    status, blocking, warnings = wf4.evaluate_wf4_status(
        unmapped_pl_gls=[9999999],
        facts_diag={"function_split_dropped_lakh": 0.0},
        pl_inr_diag={"duplicate_budget_consumption": {}, "ambiguous_budget_lines": []},
        budget_recon={"residual_within_tolerance": True, "level4_residual_lakh": 0.0},
        pl_recon={"all_reconciled": True, "unexplained_differences": []},
        pivot_recon={"reconciled": True, "diff": 0.0},
    )
    assert status == "FAIL"
    assert any("UNMAPPED" in b for b in blocking)


def test_status_pass_with_warnings_on_dropped_function_split():
    status, blocking, warnings = wf4.evaluate_wf4_status(
        unmapped_pl_gls=[],
        facts_diag={"function_split_dropped_lakh": 1.5},
        pl_inr_diag={"duplicate_budget_consumption": {}, "ambiguous_budget_lines": []},
        budget_recon={"residual_within_tolerance": True, "level4_residual_lakh": 0.0},
        pl_recon={"all_reconciled": True, "unexplained_differences": []},
        pivot_recon={"reconciled": True, "diff": 0.0},
    )
    assert status == "PASS_WITH_WARNINGS"
    assert blocking == []


def test_status_fail_on_pivot_not_reconciled():
    status, blocking, _ = wf4.evaluate_wf4_status(
        unmapped_pl_gls=[],
        facts_diag={"function_split_dropped_lakh": 0.0},
        pl_inr_diag={"duplicate_budget_consumption": {}, "ambiguous_budget_lines": []},
        budget_recon={"residual_within_tolerance": True, "level4_residual_lakh": 0.0},
        pl_recon={"all_reconciled": True, "unexplained_differences": []},
        pivot_recon={"reconciled": False, "diff": 5.0},
    )
    assert status == "FAIL"


def test_status_empty_input_pass():
    status, blocking, warnings = wf4.evaluate_wf4_status(
        unmapped_pl_gls=[],
        facts_diag={"function_split_dropped_lakh": 0.0},
        pl_inr_diag={"duplicate_budget_consumption": {}, "ambiguous_budget_lines": []},
        budget_recon={"residual_within_tolerance": True, "level4_residual_lakh": 0.0},
        pl_recon={"all_reconciled": True, "unexplained_differences": []},
        pivot_recon={"reconciled": True, "diff": 0.0},
    )
    assert status == "PASS_WITH_WARNINGS"   # the POC-hardcodes-in-use warning always fires


# ---- real input: cross-check against the executed Google WF-4 Result (execution 10114) ---------

def _load_real_bspl_lookup():
    """Loads ref.pl_bs_mapping-equivalent lookups would need SQL; offline, this test instead
    confirms the RAW TB split (GL universe) that feeds WF-4 matches WF-1/WF-2/WF-3's own verified
    expectation on the same file -- full BS_PL_WORKBOOK classification is verified live against
    SQL Server by tests/real_dev/Invoke-Wf4SqlSmoke.ps1, not duplicated here."""
    raw, _, tabs = wf1.read_source_matrices(str(REAL_INPUT))
    return raw, tabs


@needs_real
def test_real_input_provenance_is_pinned():
    assert hashlib.sha256(REAL_INPUT.read_bytes()).hexdigest() == REAL_SHA


@needs_real
def test_real_input_raw_tb_split_matches_wf1_wf2_wf3():
    raw, tabs = _load_real_bspl_lookup()
    assert "RAW TB" in tabs
    rows = wf4.parse_raw_rows(raw)
    lines, dup, frac = wf4.build_lines(rows)
    assert len(lines) == 386
    assert sum(1 for l in lines if l.gl_class == "BS") == 213
    assert sum(1 for l in lines if l.gl_class == "PL") == 173          # matches the executed WF-4's inputs.normalized_pl_facts exactly
    assert dup == [] and frac == []


def _real_bspl_lookup_path():
    """BS_PL_WORKBOOK mapping, exported from SQL Server (ref.pl_bs_mapping, source_authority=
    'BS_PL_WORKBOOK') -- see docs/migration/phase-6-wf4-offline.md Sec.4 for how/when this is
    regenerated. Not committed as a repo fixture; the test skips cleanly if absent (this module's
    classification is otherwise verified live against SQL Server, same convention as WF-3)."""
    import os
    return os.path.join(os.environ.get("TEMP", ""), "wf4_bspl_mapping.json")


_BSPL_FIXTURE = _real_bspl_lookup_path()


@needs_real
@pytest.mark.skipif(not __import__("os").path.exists(_BSPL_FIXTURE),
                    reason="BS_PL_WORKBOOK mapping export not present (see docs/migration/phase-6-wf4-offline.md Sec.4)")
def test_real_input_full_pipeline_reconciles_cleanly(cfg):
    """End-to-end run against the real workbook: structural counts must match the executed
    Google WF-4 Result exactly (173 PL facts, 7 sections, Current Month PL 173x26 grain, Mapping
    Pivot reconciled with zero diff); PL reconciliation and the 4-level Budget waterfall must both
    be internally consistent (no unexplained difference, no silent Budget loss). Absolute monetary
    figures are NOT asserted against Google's Trial-4 numbers -- this real workbook and Trial-4's
    Google-side input share the same GL/row-count SHAPE but are different accounting periods'
    actuals (OQ-P1-09); see docs/migration/phase-6-wf4-offline.md Sec.4 for the full analysis."""
    import json as _json

    with open(_BSPL_FIXTURE, encoding="utf-8-sig") as f:
        bspl = _json.load(f)
    op_lookup = {}
    for r in bspl:
        key = (str(r["cocd"]).strip(), int(r["gl"]))
        if r["side"] == "PL":
            op_lookup[key] = wf4.MappingEntry(main_grouping=r["main_grouping"], grouping_name=r["grouping_name"])
        else:
            op_lookup[key] = wf4.MappingEntry(main_grouping=r["mis_format"], grouping_name=r["mapping_name"])

    raw, bud, tabs = wf1.read_source_matrices(str(REAL_INPUT))
    raw_rows = wf4.parse_raw_rows(raw)
    lines, dup, frac = wf4.build_lines(raw_rows)
    classified, unmapped = wf4.classify_pl_lines(lines, op_lookup)
    assert unmapped == []
    assert len(classified) == 173

    facts, facts_diag = wf4.build_reporting_facts(classified, cfg)
    assert len(facts) == 173
    assert sorted(facts_diag["sections"]) == sorted([
        "COGS", "Depreciation & Amortisation", "Finance", "Operating Expenses",
        "Other Income", "Revenue", "Tax",
    ])

    cmpl_rows = wf4.build_current_month_pl(facts, cfg["unit_order"])
    assert len(cmpl_rows) == 173
    assert len(wf4.current_month_pl_header(cfg["unit_order"])) == 26

    gt = wf4.build_mapping_pivot(facts, cfg["unit_order"])
    pivot_recon = wf4.mapping_pivot_reconciliation(gt, facts, cfg)
    assert pivot_recon["reconciled"] is True
    assert pivot_recon["diff"] == 0.0

    budget_rows = []
    for i in range(2, len(bud)):
        row_no = i + 1
        label = bud[i][1] if len(bud[i]) > 1 else None
        label = str(label).strip() if label is not None else ""
        vals = list(bud[i][2:19]) if len(bud[i]) > 2 else [None] * 17
        if label == "" and not any(v is not None and v != "" for v in vals):
            continue
        budget_rows.append(wf4.BudgetSourceRow(row_no=row_no, label=label, period_values=vals))
    assert len(budget_rows) == 89          # matches WF-3's own independently-verified structural figure

    budget_cells = wf4.normalize_budget(budget_rows)
    pl_inr_lines, pl_inr_diag = wf4.aggregate_pl_inr(facts, budget_cells, cfg)
    assert pl_inr_diag["duplicate_budget_consumption"] == {}

    budget_recon = wf4.budget_reconciliation(budget_cells, cfg, pl_inr_diag["budget_rows_consumed"])
    assert budget_recon["no_silent_budget_loss"] is True
    assert budget_recon["level4_residual_lakh"] == pytest.approx(0.0, abs=0.01)

    pl_recon = wf4.pl_reconciliation(classified, facts, pl_inr_diag, cfg)
    assert pl_recon["all_reconciled"] is True

    status, blocking, warnings = wf4.evaluate_wf4_status(
        unmapped_pl_gls=unmapped, facts_diag=facts_diag, pl_inr_diag=pl_inr_diag,
        budget_recon=budget_recon, pl_recon=pl_recon, pivot_recon=pivot_recon,
    )
    assert status == "PASS_WITH_WARNINGS"
    assert blocking == []
