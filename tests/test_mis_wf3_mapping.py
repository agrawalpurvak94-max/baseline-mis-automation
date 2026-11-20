"""Offline tests for the WF-3 (Mapping + Currency + Budget Ingestion) oracle,
services/mis_workbook_builder/mis_wf3_mapping.py.

Per the OFFLINE FIRST rule: these pin the business rules BEFORE sql/repeatable/R__13_mis_wf3_procs.
sql. Categories covered: normal, boundary, empty-input, duplicate-input, negative/failure,
reconciliation (count-based, matching the executed Google WF-3's own reconciliation shape), and a
real-input section that independently re-derives every budget count the executed WF-3 Result
reported (docs/migration/phase-5-wf3-offline.md Sec.4), plus the RAW TB split WF-1/WF-2 already
verified on the same file.
"""
import hashlib
import sys
from decimal import Decimal

import openpyxl
import pytest

from conftest import REPO, ROOT

sys.path.insert(0, str(REPO / "services" / "mis_workbook_builder"))
import mis_wf1_inputs as wf1  # noqa: E402
import mis_wf3_mapping as wf3  # noqa: E402

REAL_INPUT = ROOT / "Input" / "Raw TB 2.xlsx"
REAL_SHA = "77c089b1673b0af6281acfd7f03d08281d424dc222aba028131c8af418bda674"
needs_real = pytest.mark.skipif(not REAL_INPUT.exists(), reason="real input not present on this machine")


def mk_raw(gl, bal=0, debit=0, credit=0, short_text="x", crcy="INR"):
    return wf3.RawRow(
        row_no=0, gl_raw=str(gl), short_text=short_text, crcy=crcy,
        bal_carryforward=Decimal(str(bal)), debit=Decimal(str(debit)), credit=Decimal(str(credit)),
    )


def entry(main, group):
    return wf3.MappingEntry(main_grouping=main, grouping_name=group)


def mk_budget_row(row_no, label, values):
    return wf3.BudgetSourceRow(row_no=row_no, label=label, period_values=values)


# ---- gl_class boundary -------------------------------------------------------------------------

def test_gl_class_boundary():
    assert wf3.gl_class(2999998) == "BS"
    assert wf3.gl_class(2999999) == "PL"          # the executed rule: 2999999 itself is PL
    assert wf3.gl_class(3000000) == "PL"


# ---- RAW TB parse / dedup / fractional ---------------------------------------------------------

def test_build_lines_dedup_first_occurrence_wins():
    rows = [mk_raw(3101100, bal=100), mk_raw(3101100, bal=200)]
    lines, dup, frac = wf3.build_lines(rows)
    assert len(lines) == 1
    assert lines[0].company_total == 100
    assert dup == [3101100]
    assert frac == []


def test_build_lines_fractional_gl_excluded_not_truncated():
    rows = [mk_raw("3101100.5", bal=10)]
    lines, dup, frac = wf3.build_lines(rows)
    assert lines == []
    assert frac == [0]


def test_build_lines_empty_input():
    lines, dup, frac = wf3.build_lines([])
    assert lines == [] and dup == [] and frac == []


def test_parse_raw_rows_skips_blank_gl():
    matrix = [[None] * 10 for _ in range(6)]
    matrix[5][wf3.GL_COL - 1] = ""   # row 6, blank GL
    rows = wf3.parse_raw_rows(matrix, first_data_row=6)
    assert rows == []


# ---- exclusions (D-053) -------------------------------------------------------------------------

def test_exclusion_removes_gl_before_mapping():
    rows = [mk_raw(2799998, bal=5), mk_raw(3101100, bal=7)]
    lines, _, _ = wf3.build_lines(rows)
    result = wf3.apply_exclusions(lines)
    assert result.excluded_gls == [2799998]
    assert [l.gl for l in result.included] == [3101100]


def test_exclusion_config_valid_default():
    assert wf3.validate_exclusion_config(wf3.APPROVED_EXCLUSIONS) == []


def test_exclusion_config_invalid_missing_reason_blocks():
    bad = {2799998: {"description": "x", "reason": "", "status": "EXCLUDED_BY_CLIENT"}}
    problems = wf3.validate_exclusion_config(bad)
    assert any("reason" in p for p in problems)


def test_exclusion_config_invalid_wrong_status_blocks():
    bad = {2799998: {"description": "x", "reason": "y", "status": "MAYBE"}}
    problems = wf3.validate_exclusion_config(bad)
    assert any("status" in p for p in problems)


# ---- classification: operational (PRIMARY) + COA (enrichment) + reference (OQ-P2-01 carry) ------

def test_classify_mapped_all_three_agree():
    line = wf3.Line(row_no=1, gl=3101100, gl_class="PL", short_text=None, crcy="INR", company_total=Decimal(100))
    op = entry("Sales", "Domestic")
    c = wf3.classify_line(line, op, entry("Sales", "Domestic"), entry("Sales", "Domestic"))
    assert c.mapping_status == "MAPPED"
    assert c.coa_status == "PRESENT"
    assert c.authority_disagreement is False
    assert c.oq_p2_01_disagreement is False


def test_classify_unmapped_pl_gl_blocking():
    line = wf3.Line(row_no=1, gl=9999999, gl_class="PL", short_text=None, crcy="INR", company_total=Decimal(0))
    c = wf3.classify_line(line, None, None, None)
    assert c.mapping_status == "UNMAPPED"
    assert c.coa_status == "NOT_IN_COA"


def test_classify_authority_disagreement_operational_vs_coa_whitespace():
    line = wf3.Line(row_no=1, gl=4015000, gl_class="PL", short_text=None, crcy="INR", company_total=Decimal(0))
    op = entry("Cogs", "Sampling - BO material")
    coa = entry("Cogs", "Sampling  - BO material")   # double space, matches the real executed finding
    c = wf3.classify_line(line, op, coa, None)
    assert c.mapping_status == "MAPPED"
    assert c.authority_disagreement is True


def test_classify_oq_p2_01_disagreement_never_overrides_operational():
    line = wf3.Line(row_no=1, gl=5100450, gl_class="PL", short_text=None, crcy="INR", company_total=Decimal(0))
    op = entry("Sales", "Domestic")
    ref = entry("Expenses", "Something Else")
    c = wf3.classify_line(line, op, None, ref)
    assert c.mapping_status == "MAPPED"
    assert c.operational.main_grouping == "Sales"     # operational value stands, never overridden
    assert c.oq_p2_01_disagreement is True


def test_classify_bs_gl_never_consults_coa_or_reference():
    line = wf3.Line(row_no=1, gl=1100000, gl_class="BS", short_text=None, crcy="INR", company_total=Decimal(0))
    c = wf3.classify_line(line, entry("x", "y"), entry("Sales", "Domestic"), entry("Sales", "Domestic"))
    assert c.coa_status is None
    assert c.authority_disagreement is False
    assert c.oq_p2_01_disagreement is False


def test_classify_unmapped_bs_gl_is_non_blocking():
    line = wf3.Line(row_no=1, gl=1199999, gl_class="BS", short_text=None, crcy="INR", company_total=Decimal(0))
    c = wf3.classify_line(line, None, None, None)
    assert c.mapping_status == "UNMAPPED"


def test_gl_3104000_present_and_ok():
    line = wf3.Line(row_no=1, gl=wf3.GL_3104000, gl_class="PL", short_text=None, crcy="INR", company_total=Decimal(0))
    c = wf3.classify_line(line, entry(wf3.GL_3104000_MAIN, wf3.GL_3104000_GROUP), None, None)
    present, ok = wf3.gl_3104000_status([c])
    assert present is True and ok is True


def test_gl_3104000_present_but_wrong_is_blocking():
    line = wf3.Line(row_no=1, gl=wf3.GL_3104000, gl_class="PL", short_text=None, crcy="INR", company_total=Decimal(0))
    c = wf3.classify_line(line, entry("Wrong", "Mapping"), None, None)
    present, ok = wf3.gl_3104000_status([c])
    assert present is True and ok is False


def test_gl_3104000_absent_is_informational_not_fail():
    present, ok = wf3.gl_3104000_status([])
    assert present is False and ok is None


# ---- currency conversion ------------------------------------------------------------------------

def test_currency_ok_divides_never_multiplies():
    res = wf3.convert_inr_to_usd(Decimal("936800"), "INR", Decimal("93.68"))
    assert res.status == "OK"
    assert res.converted_usd == Decimal("10000.00")


def test_currency_zero_amount_ok():
    res = wf3.convert_inr_to_usd(Decimal("0"), "INR", Decimal("93.68"))
    assert res.status == "OK" and res.converted_usd == Decimal("0.00")


def test_currency_negative_amount_valid():
    res = wf3.convert_inr_to_usd(Decimal("-9368"), "INR", Decimal("93.68"))
    assert res.status == "OK" and res.converted_usd == Decimal("-100.00")


def test_currency_missing_amount():
    res = wf3.convert_inr_to_usd(None, "INR", Decimal("93.68"))
    assert res.status == "MISSING_AMOUNT" and res.converted_usd is None


def test_currency_unknown_source_currency():
    res = wf3.convert_inr_to_usd(Decimal("100"), "EUR", Decimal("93.68"))
    assert res.status == "UNKNOWN_SOURCE_CURRENCY"


def test_currency_already_usd_passthrough():
    res = wf3.convert_inr_to_usd(Decimal("100"), "USD", Decimal("93.68"))
    assert res.status == "ALREADY_USD" and res.converted_usd == Decimal("100")


def test_currency_rate_invalid_zero_never_falls_back():
    res = wf3.convert_inr_to_usd(Decimal("100"), "INR", Decimal("0"))
    assert res.status == "FX_RATE_INVALID" and res.converted_usd is None


def test_currency_rate_invalid_negative():
    res = wf3.convert_inr_to_usd(Decimal("100"), "INR", Decimal("-1"))
    assert res.status == "FX_RATE_INVALID"


# ---- budget: is_subtotal / join_eligible / business key --------------------------------------

def test_budget_subtotal_label_row_is_subtotal_on_every_column():
    vals = [10.0] * 17
    cells = wf3.normalize_budget([mk_budget_row(59, "Sub-Total", vals)])
    assert all(c.is_subtotal for c in cells)
    assert all(not c.join_eligible for c in cells)


def test_budget_normal_row_month_cols_join_eligible_quarter_fy_not():
    vals = [10.0] * 17
    cells = wf3.normalize_budget([mk_budget_row(3, "Med India - Domestic", vals)])
    month_idx = [0, 1, 2, 4, 5, 6, 8, 9, 10, 12, 13, 14]
    qfy_idx = [3, 7, 11, 15, 16]
    for i in month_idx:
        assert cells[i].join_eligible is True
        assert cells[i].is_subtotal is False
    for i in qfy_idx:
        assert cells[i].is_subtotal is True
        assert cells[i].join_eligible is False


def test_budget_blank_label_row_never_join_eligible():
    vals = [0.0] * 17
    cells = wf3.normalize_budget([mk_budget_row(100, "", vals)])
    assert all(not c.join_eligible for c in cells)
    assert all(c.business_key is None for c in cells)


def test_budget_subtotal_label_collision_not_reported_as_duplicate():
    """D-054: 5 distinct Sub-Total rows sharing the same label must not collide as duplicates,
    because they are entirely is_subtotal / not join_eligible on every column."""
    vals = [10.0] * 17
    rows = [mk_budget_row(r, "Sub-Total", vals) for r in (59, 73, 79, 88, 95)]
    cells = wf3.normalize_budget(rows)
    validation = wf3.validate_budget(cells)
    assert validation.duplicate_keys == []
    assert validation.conflicting_keys == []


def test_budget_duplicate_key_on_join_eligible_rows_detected():
    vals = [10.0] * 17
    rows = [mk_budget_row(3, "Repeated Line", vals), mk_budget_row(4, "Repeated Line", vals)]
    cells = wf3.normalize_budget(rows)
    validation = wf3.validate_budget(cells)
    assert len(validation.duplicate_keys) == 12   # 12 month columns collide


def test_budget_conflicting_key_different_amount():
    rows = [
        mk_budget_row(3, "Repeated Line", [10.0] * 17),
        mk_budget_row(4, "Repeated Line", [20.0] * 17),
    ]
    cells = wf3.normalize_budget(rows)
    validation = wf3.validate_budget(cells)
    assert len(validation.conflicting_keys) == 12


def test_budget_text_amount_is_warning_status():
    vals = ["N/A"] + [0.0] * 16
    cells = wf3.normalize_budget([mk_budget_row(3, "Line", vals)])
    assert cells[0].status == "TEXT_BUDGET"


def test_budget_blank_cell_status():
    vals = [None] * 17
    cells = wf3.normalize_budget([mk_budget_row(3, "Line", vals)])
    assert all(c.status == "BLANK_BUDGET" for c in cells)


def test_budget_negative_amount_status():
    vals = [-5.0] + [0.0] * 16
    cells = wf3.normalize_budget([mk_budget_row(3, "Line", vals)])
    assert cells[0].status == "NEGATIVE_BUDGET"


# ---- overall status gate ------------------------------------------------------------------------

def _basic_budget_rows():
    return [mk_budget_row(3, "Normal Line", [10.0] * 17)]


def test_status_pass_clean_run():
    rows = [mk_raw(3101100, bal=100)]
    op = {("1000", 3101100): entry("Sales", "Domestic")}
    result = wf3.build_result(rows, op, op, op, _basic_budget_rows())
    assert result.status() == "PASS"


def test_status_fail_unmapped_pl_gl():
    rows = [mk_raw(9999999, bal=100)]
    result = wf3.build_result(rows, {}, {}, {}, _basic_budget_rows())
    assert result.status() == "FAIL"
    assert 9999999 in result.unmapped_pl_gls


def test_status_fail_fractional_gl():
    rows = [mk_raw("3101100.25", bal=100)]
    result = wf3.build_result(rows, {}, {}, {}, _basic_budget_rows())
    assert result.status() == "FAIL"


def test_status_fail_gl_3104000_present_but_wrong():
    rows = [mk_raw(wf3.GL_3104000, bal=100)]
    op = {("1000", wf3.GL_3104000): entry("Wrong", "Mapping")}
    result = wf3.build_result(rows, op, {}, {}, _basic_budget_rows())
    assert result.status() == "FAIL"


def test_status_fail_invalid_fx_rate():
    rows = [mk_raw(3101100, bal=100)]
    op = {("1000", 3101100): entry("Sales", "Domestic")}
    result = wf3.build_result(rows, op, op, op, _basic_budget_rows(), fx_rate=Decimal("0"))
    assert result.status() == "FAIL"


def test_status_fail_exclusion_config_invalid():
    rows = [mk_raw(3101100, bal=100)]
    op = {("1000", 3101100): entry("Sales", "Domestic")}
    bad = {2799998: {"description": "", "reason": "", "status": "WRONG"}}
    result = wf3.build_result(rows, op, op, op, _basic_budget_rows(), exclusions=bad)
    assert result.status() == "FAIL"


def test_status_warn_duplicate_gl():
    rows = [mk_raw(3101100, bal=100), mk_raw(3101100, bal=50)]
    op = {("1000", 3101100): entry("Sales", "Domestic")}
    result = wf3.build_result(rows, op, op, op, _basic_budget_rows())
    assert result.status() == "PASS_WITH_WARNINGS"
    assert result.duplicate_gls == [3101100]


def test_status_warn_authority_disagreement_never_fails():
    rows = [mk_raw(4015000, bal=100)]
    op = {("1000", 4015000): entry("Cogs", "Sampling - BO material")}
    coa = {("1000", 4015000): entry("Cogs", "Sampling  - BO material")}
    result = wf3.build_result(rows, op, coa, {}, _basic_budget_rows())
    assert result.status() == "PASS_WITH_WARNINGS"


def test_status_warn_oq_p2_01_disagreement_never_fails():
    rows = [mk_raw(5100450, bal=100)]
    op = {("1000", 5100450): entry("Sales", "Domestic")}
    ref = {("1000", 5100450): entry("Expenses", "Other")}
    result = wf3.build_result(rows, op, {}, ref, _basic_budget_rows())
    assert result.status() == "PASS_WITH_WARNINGS"


def test_status_fail_takes_priority_over_warn():
    rows = [mk_raw(9999999, bal=100), mk_raw(4015000, bal=50)]
    op = {("1000", 4015000): entry("Cogs", "Sampling - BO material")}
    coa = {("1000", 4015000): entry("Cogs", "Sampling  - BO material")}
    result = wf3.build_result(rows, op, coa, {}, _basic_budget_rows())
    assert result.status() == "FAIL"


def test_status_empty_input_pass():
    result = wf3.build_result([], {}, {}, {}, [])
    assert result.status() == "PASS"
    assert result.lines == []


# ---- real input: RAW TB split (cross-checked against WF-1/WF-2's own verified expectation) ------

@needs_real
def test_real_input_provenance_is_pinned():
    assert hashlib.sha256(REAL_INPUT.read_bytes()).hexdigest() == REAL_SHA


@needs_real
def test_real_input_raw_tb_split_matches_wf1_wf2():
    raw, _, tabs = wf1.read_source_matrices(str(REAL_INPUT))
    assert "RAW TB" in tabs
    rows = wf3.parse_raw_rows(raw)
    lines, dup, frac = wf3.build_lines(rows)
    assert len(lines) == 386
    assert sum(1 for l in lines if l.gl_class == "BS") == 213
    assert sum(1 for l in lines if l.gl_class == "PL") == 173
    assert dup == [] and frac == []


@needs_real
def test_real_input_exclusion_gl_is_bs_and_removed():
    raw, _, _ = wf1.read_source_matrices(str(REAL_INPUT))
    rows = wf3.parse_raw_rows(raw)
    lines, _, _ = wf3.build_lines(rows)
    assert wf3.gl_class(2799998) == "BS"
    partition = wf3.apply_exclusions(lines)
    assert partition.excluded_gls == [2799998]
    assert len(partition.included) == 385


@needs_real
def test_real_input_gl_3104000_present():
    raw, _, _ = wf1.read_source_matrices(str(REAL_INPUT))
    rows = wf3.parse_raw_rows(raw)
    lines, _, _ = wf3.build_lines(rows)
    assert any(l.gl == wf3.GL_3104000 for l in lines)


# ---- real input: budget -- independently re-derives EVERY count the executed Google WF-3 Result
#      reported (execution 10113, 2026-10-21), against the SAME real workbook ------------------

def _load_real_budget_rows():
    """Values only (data_only=True) -- matches what the shared builder route actually returns to
    n8n/SQL at runtime. is_subtotal comes from wf3.DEFAULT_SUBTOTAL_LABELS (reference data), not a
    live formula read; see the module docstring on normalize_budget for why."""
    wbv = openpyxl.load_workbook(str(REAL_INPUT), data_only=True, read_only=True)
    wsv = wbv["Budget 26-27"]
    rv = list(wsv.iter_rows(values_only=True))
    rows = []
    for i in range(wf3.BUDGET_FIRST_DATA_ROW, 106):
        label = rv[i - 1][1]
        label = str(label).strip() if label is not None else ""
        vals = list(rv[i - 1][2:19])
        has_data = label != "" or any(v is not None and v != "" for v in vals)
        if not has_data:
            continue
        rows.append(wf3.BudgetSourceRow(row_no=i, label=label, period_values=vals))
    return rows


@needs_real
def test_real_budget_source_row_count():
    rows = _load_real_budget_rows()
    assert len(rows) == 89          # 88 labelled + 1 stray zero-value row (row 100)


@needs_real
def test_real_budget_normalized_totals_match_executed_wf3_result():
    """join_eligible/subtotal are 948/553, not the executed Google Result's 951/550 -- a disclosed,
    3-cell divergence (row 45 "Material Consumption" Jan/Feb/Mar'27 use `=(SUM(...))/1`, which a
    cell-level SUM regex misses; this label-based method classifies the whole row consistently
    instead). See the DEFAULT_SUBTOTAL_LABELS docstring and phase-5-wf3-offline.md Sec.4. Every
    other count matches the executed WF-3 Result exactly."""
    rows = _load_real_budget_rows()
    cells = wf3.normalize_budget(rows)
    assert len(cells) == 1513
    assert sum(1 for c in cells if c.join_eligible) == 948
    assert sum(1 for c in cells if c.is_subtotal) == 553
    assert sum(1 for c in cells if c.status == "ZERO") == 555
    assert sum(1 for c in cells if c.status == "BLANK_BUDGET") == 99
    assert sum(1 for c in cells if c.status == "NEGATIVE_BUDGET") == 0
    assert sum(1 for c in cells if c.status == "TEXT_BUDGET") == 0


@needs_real
def test_real_budget_unique_keys_and_no_blocking_duplicates():
    rows = _load_real_budget_rows()
    cells = wf3.normalize_budget(rows)
    validation = wf3.validate_budget(cells)
    assert validation.unique_key_count == 1445      # 1513 - 68 (5-way Sub-Total label collisions)
    assert validation.duplicate_keys == []           # scoped to join_eligible rows only (D-054)
    assert validation.conflicting_keys == []
