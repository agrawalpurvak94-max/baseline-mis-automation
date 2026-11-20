"""Offline tests for the WF-2 (TB Current month) oracle, services/mis_workbook_builder/mis_wf2_tbcm.py.

Per the OFFLINE FIRST rule: these pin the business rules BEFORE sql/repeatable/R__12_mis_wf2_procs.sql.
Categories covered, per the WF-2 directive: normal, boundary, empty-input, duplicate-input, failure,
reconciliation. "Retry" (idempotent re-open of a terminal run) is a SQL-level concern, covered by
tests/test_mis_wf2_workflow_static.py's terminal-state-protection check and the live SQL parity
harness, not here (this module has no state to retry against).
"""
import hashlib
import sys
from decimal import Decimal

import pytest

from conftest import REPO, ROOT

sys.path.insert(0, str(REPO / "services" / "mis_workbook_builder"))
import mis_wf1_inputs as wf1  # noqa: E402
import mis_wf2_tbcm as wf2  # noqa: E402

REAL_INPUT = ROOT / "Input" / "Raw TB 2.xlsx"
REAL_SHA = "77c089b1673b0af6281acfd7f03d08281d424dc222aba028131c8af418bda674"
needs_real = pytest.mark.skipif(not REAL_INPUT.exists(), reason="real input not present on this machine")


def mk(gl, bal=0, debit=0, credit=0, units=None, short_text="x", crcy="INR"):
    """Build a RawRow with keyword amounts, for compact test tables."""
    return wf2.RawRow(
        row_no=0, gl_raw=str(gl), short_text=short_text, crcy=crcy,
        bal_carryforward=Decimal(str(bal)), debit=Decimal(str(debit)), credit=Decimal(str(credit)),
        units={i: Decimal(str(v)) for i, v in (units or {}).items()},
    )


# ---- gl_class boundary -----------------------------------------------------------------------------
@pytest.mark.parametrize("gl,expected", [
    (1000000, "BS"), (2999998, "BS"), (2999999, "PL"), (3000000, "PL"), (9999999, "PL"),
])
def test_gl_class_boundary(gl, expected):
    assert wf2.gl_class(gl) == expected


# ---- dedup: first occurrence wins, extras are non-blocking duplicates -----------------------------
def test_duplicate_gl_first_occurrence_wins_and_extras_are_flagged():
    rows = [mk(3101100, bal=100), mk(3101100, bal=999), mk(3101100, bal=999)]
    for i, r in enumerate(rows):
        r.row_no = i + 6
    lines, dupes, frac = wf2.build_lines(rows)
    assert len(lines) == 1 and lines[0].gl == 3101100 and lines[0].company_total == Decimal(100)
    assert dupes == [3101100, 3101100]
    assert frac == []


def test_no_duplicates_in_a_clean_set():
    rows = [mk(1410000, bal=1), mk(3101100, bal=2)]
    for i, r in enumerate(rows):
        r.row_no = i + 6
    lines, dupes, frac = wf2.build_lines(rows)
    assert len(lines) == 2 and dupes == []


# ---- fractional GL: flagged and excluded, never silently truncated --------------------------------
def test_fractional_gl_is_flagged_and_excluded():
    rows = [mk(3101100, bal=1), mk("3101100.5", bal=2)]
    rows[0].row_no, rows[1].row_no = 6, 7
    lines, dupes, frac = wf2.build_lines(rows)
    assert [l.gl for l in lines] == [3101100]
    assert frac == [7]
    assert dupes == []


def test_fractional_gl_does_not_count_as_a_duplicate_of_its_integer_part():
    rows = [mk("3101100.5", bal=1)]
    rows[0].row_no = 6
    lines, dupes, frac = wf2.build_lines(rows)
    assert lines == [] and dupes == [] and frac == [6]


# ---- empty input ------------------------------------------------------------------------------------
def test_empty_input_produces_no_lines_no_duplicates_no_fractional():
    lines, dupes, frac = wf2.build_lines([])
    assert lines == [] and dupes == [] and frac == []
    result = wf2.build_and_classify([], {}, {})
    assert result.lines == [] and result.bs_count == 0 and result.pl_count == 0
    assert result.status() == "PASS"               # nothing to fail on; the builder's own gate catches a truly empty workbook


def test_parse_raw_rows_skips_blank_gl_rows():
    matrix = [[] for _ in range(6)]
    matrix.append([None, "PL", "1000", None, "short", "INR"])   # row 7, blank GL (col D)
    rows = wf2.parse_raw_rows(matrix, first_data_row=6)
    assert rows == []


# ---- reconciliation: zero / under / at-boundary / over / negative / BS excluded -------------------
@pytest.mark.parametrize("bal,debit,credit,unit_total,expected_variance,expected_within", [
    (1000, 0, 0, 1000, 0, True),             # exact match
    (1000, 0, 0, 1050, 50, True),            # under tolerance
    (1000, 0, 0, 1100, 100, True),           # AT the boundary passes
    (1000, 0, 0, 1100.000001, Decimal("100.000001"), False),   # just above
    (1000, 0, 0, 900, -100, True),           # negative, at boundary, sign irrelevant
    (1000, 0, 0, 750, -250, False),          # negative, over
])
def test_reconciliation_variance_and_tolerance(bal, debit, credit, unit_total, expected_variance, expected_within):
    row = mk(3101100, bal=bal, debit=debit, credit=credit, units={1: unit_total})
    row.row_no = 6
    lines, _, _ = wf2.build_lines([row])
    (line,) = lines
    assert line.variance == Decimal(str(expected_variance))
    assert line.within_tolerance is expected_within


def test_bs_rows_are_never_judged_for_reconciliation():
    row = mk(1410000, bal=0, debit=0, credit=0, units={1: 999999})     # huge unit sum, BS GL
    row.row_no = 6
    lines, _, _ = wf2.build_lines([row])
    (line,) = lines
    assert line.gl_class == "BS" and line.variance == 0 and line.within_tolerance is True


# ---- classification: dual authority, mapped / unmapped / BS / disagreement ------------------------
def test_pl_gl_mapped_by_both_authorities_in_agreement():
    line = wf2.build_lines([mk(3101100, bal=0)])[0][0]
    m = wf2.MappingEntry("Sales", "Forwarding / Distribution")
    c = wf2.classify_line(line, m, m)
    assert c.mapping_status == "MAPPED" and c.authority_agree is True


def test_pl_gl_mapped_by_both_authorities_in_disagreement_is_warn_not_fail():
    line = wf2.build_lines([mk(3111300, bal=0)])[0][0]
    ref = wf2.MappingEntry("Expenses", "Sales Promotlon")
    bspl = wf2.MappingEntry("Expenses", "Forwarding / Distribution")
    c = wf2.classify_line(line, ref, bspl)
    assert c.mapping_status == "MAPPED" and c.authority_agree is False


def test_pl_gl_mapped_by_only_one_authority_is_mapped_not_a_disagreement():
    line = wf2.build_lines([mk(5100450, bal=0)])[0][0]              # the reference tab's extra GL
    c = wf2.classify_line(line, wf2.MappingEntry("Expenses", "Manpower Cost"), None)
    assert c.mapping_status == "MAPPED" and c.authority_agree is None


def test_pl_gl_unmapped_by_both_authorities_is_blocking():
    line = wf2.build_lines([mk(3999998, bal=0)])[0][0]
    c = wf2.classify_line(line, None, None)
    assert c.mapping_status == "REVIEW_UNMAPPED_PL_GL"


def test_bs_gl_is_always_bs_not_in_coa_never_checked_against_the_pl_only_authorities():
    line = wf2.build_lines([mk(1410000, bal=0)])[0][0]
    c = wf2.classify_line(line, wf2.MappingEntry("whatever", "whatever"), None)
    assert c.mapping_status == "BS_NOT_IN_COA"


# ---- GL 3104000 explicit acceptance -----------------------------------------------------------------
def test_gl_3104000_ok_when_at_least_one_authority_confirms_the_explicit_mapping():
    line = wf2.build_lines([mk(wf2.GL_3104000, bal=0)])[0][0]
    ref = wf2.MappingEntry("Sales", "Other Operational Income Toll")
    result = wf2.Wf2Result(lines=[wf2.classify_line(line, ref, None)])
    present, ok = result.gl_3104000_status()
    assert present is True and ok is True


def test_gl_3104000_fails_when_present_but_neither_authority_confirms_it():
    line = wf2.build_lines([mk(wf2.GL_3104000, bal=0)])[0][0]
    wrong = wf2.MappingEntry("Expenses", "Something Else")
    result = wf2.Wf2Result(lines=[wf2.classify_line(line, wrong, wrong)])
    present, ok = result.gl_3104000_status()
    assert present is True and ok is False
    assert result.status() == "FAIL"


def test_gl_3104000_absent_this_period_is_informational_not_fail():
    result = wf2.build_and_classify([mk(3101100, bal=0)], {3101100: wf2.MappingEntry("a", "b")}, {})
    present, ok = result.gl_3104000_status()
    assert present is False and ok is None
    assert result.status() == "PASS"


# ---- overall status gate ------------------------------------------------------------------------
def test_status_pass_clean_run():
    rows = [mk(3101100, bal=0, units={1: 0})]
    result = wf2.build_and_classify(rows, {3101100: wf2.MappingEntry("Sales", "x")}, {})
    assert result.status() == "PASS"


def test_status_fail_on_unmapped_pl_gl():
    rows = [mk(3999998, bal=0, units={1: 0})]
    result = wf2.build_and_classify(rows, {}, {})
    assert result.status() == "FAIL"
    assert result.unmapped_pl_gls == [3999998]


def test_status_fail_on_reconciliation_breach():
    rows = [mk(3101100, bal=0, units={1: 500})]           # variance 500, way over tolerance
    result = wf2.build_and_classify(rows, {3101100: wf2.MappingEntry("a", "b")}, {})
    assert result.status() == "FAIL"
    assert result.recon_breaches == [3101100]


def test_status_fail_on_fractional_gl():
    rows = [mk("3101100.5", bal=0)]
    result = wf2.build_and_classify(rows, {}, {})
    assert result.status() == "FAIL"
    assert result.fractional_gls


def test_status_warn_on_duplicate_gl_with_no_fail_condition():
    rows = [mk(3101100, bal=0, units={1: 0}), mk(3101100, bal=999, units={1: 999})]
    result = wf2.build_and_classify(rows, {3101100: wf2.MappingEntry("a", "b")}, {})
    assert result.status() == "WARN"
    assert result.duplicate_gls == [3101100]


def test_status_warn_on_authority_disagreement_with_no_fail_condition():
    rows = [mk(3111300, bal=0, units={1: 0})]
    result = wf2.build_and_classify(
        rows,
        {3111300: wf2.MappingEntry("Expenses", "Sales Promotlon")},
        {3111300: wf2.MappingEntry("Expenses", "Forwarding / Distribution")},
    )
    assert result.status() == "WARN"
    assert result.authority_disagreements == [3111300]


def test_fail_takes_priority_over_warn_when_both_conditions_are_present():
    rows = [mk(3999998, bal=0, units={1: 0}),              # unmapped -> FAIL
            mk(3101100, bal=0, units={1: 0}), mk(3101100, bal=1, units={1: 1})]   # duplicate -> WARN-only
    result = wf2.build_and_classify(rows, {3101100: wf2.MappingEntry("a", "b")}, {})
    assert result.status() == "FAIL"


# ---- real input (offline, structure/counts only; full dual-authority classification is verified
#      live against SQL Server by tests/real_dev/Invoke-Wf2SqlParity.ps1, not duplicated here) ----
@needs_real
def test_real_input_provenance_is_pinned():
    assert hashlib.sha256(REAL_INPUT.read_bytes()).hexdigest() == REAL_SHA


@needs_real
def test_real_input_line_and_split_counts_match_the_verified_wf1_expectation():
    raw, _, tabs = wf1.read_source_matrices(str(REAL_INPUT))
    assert "RAW TB" in tabs
    rows = wf2.parse_raw_rows(raw)
    result = wf2.build_and_classify(rows, {}, {})         # empty lookups: every PL GL reports UNMAPPED here by design
    assert len(result.lines) == 386
    assert result.bs_count == 213
    assert result.pl_count == 173
    assert result.duplicate_gls == []
    assert result.fractional_gls == []
