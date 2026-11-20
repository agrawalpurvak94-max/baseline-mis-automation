"""WF-1 (Inputs) OFFLINE gate.

Every matrix built here is a LABELLED FIXTURE derived from the verified source geometry
(MIS Google/config/project-config.json raw_tb_structure / budget_structure and the executed
`validate` Code node). NONE of them is a real SAP export. The real client workbook
'Raw TB 2.xlsx' was supplied into the isolated workspace's Input\\ directory on 2026-10-25
(see docs/migration/phase-3-wf1-offline.md and medreich-mis-dev-migration.md for its current
location, which moved with the 2026-10-25 workspace migration).

One test additionally runs the oracle over the RAW TB tab of the real client reference workbook
(Trial-2). That is real client structure, still not a SAP export, and is labelled accordingly.

No SQL, Docker, n8n, Excel or network.
"""
import pathlib

import openpyxl
import pytest

from conftest import REPO, ROOT, PARENT

import sys

sys.path.insert(0, str(REPO / "services" / "mis_workbook_builder"))
import mis_wf1_inputs as wf1  # noqa: E402

REF_XLSX = PARENT / "On-Prem MIS" / "Trial MIS" / "Medreich India - Trial - 2.xlsx"

RAW_TAB = "RAW TB"
BUD_TAB = "Budget 26-27"
TABS = [RAW_TAB, BUD_TAB]

HEADER_TEXT = {
    2: "Nature", 3: "CoCd", 4: "G/L acct", 5: "Short Text", 6: "Crcy",
    7: "Balance Carryforward", 8: "Debit rept.period", 9: "Credit report per.",
    10: "Accumulated balance", 11: "Total", 12: "Total from TB Current month", 13: "Difference",
}


# ---- FIXTURE BUILDERS (not real SAP data) --------------------------------------------------------
def fixture_raw_tb(data_rows=386, bs_rows=120, gl_start=1100000, pl_gl_start=3101100,
                   unit_order=None, header_text=None, blank_gl_rows=(), bad_gl_rows=(),
                   bad_numeric_rows=(), unit_amount=100.0, k_amount=1500.0, gl_override=None):
    """Build a RAW TB matrix with the verified geometry: header row 5, data from row 6,
    columns B..M labelled, 15 unit columns at N..AB, recon column AC."""
    unit_order = wf1.UNIT_ORDER if unit_order is None else unit_order
    header_text = HEADER_TEXT if header_text is None else header_text
    width = wf1.RECON_COL
    m = [[None] * width for _ in range(wf1.HEADER_ROW)]
    for col, label in header_text.items():
        m[wf1.HEADER_ROW - 1][col - 1] = label
    for i, pc in enumerate(unit_order):
        if wf1.UNIT_FIRST_COL - 1 + i < width:
            m[wf1.HEADER_ROW - 1][wf1.UNIT_FIRST_COL - 1 + i] = pc

    for n in range(data_rows):
        row_no = wf1.FIRST_DATA_ROW + n
        row = [None] * width
        if gl_override and row_no in gl_override:
            gl = gl_override[row_no]
        elif n < bs_rows:
            gl = gl_start + n * 10
        else:
            gl = pl_gl_start + (n - bs_rows) * 10
        row[wf1.GL_COL - 1] = gl
        if row_no in blank_gl_rows:
            row[wf1.GL_COL - 1] = ""
        if row_no in bad_gl_rows:
            row[wf1.GL_COL - 1] = "not-a-gl"
        row[2] = "1000"
        row[4] = f"Account {gl}"
        row[5] = "INR"
        for c in wf1.NUMERIC_COLS:
            row[c - 1] = 0.0
        row[wf1.TOTAL_K_COL - 1] = k_amount
        if row_no in bad_numeric_rows:
            row[wf1.NUMERIC_COLS[0] - 1] = "oops"
        if isinstance(gl, int) and gl >= wf1.BS_BELOW:
            per_unit = k_amount / len(unit_order)
            for i in range(len(unit_order)):
                row[wf1.UNIT_FIRST_COL - 1 + i] = per_unit
        m.append(row)
    return m


def fixture_budget(data_rows=60, labelled_rows=None, numeric_cells_per_row=4,
                   header="MIS Line Apr-26 May-26 Jun-26 Jul-26"):
    labelled_rows = data_rows if labelled_rows is None else labelled_rows
    width = wf1.BUDGET_NUM_LAST_COL
    m = [[None] * width for _ in range(wf1.BUDGET_HEADER_ROW)]
    for i, tok in enumerate(header.split()):
        if i < width:
            m[wf1.BUDGET_HEADER_ROW - 1][i] = tok
    for n in range(data_rows):
        row = [None] * width
        if n < labelled_rows:
            row[wf1.BUDGET_IDENTIFIER_COL - 1] = f"MIS-LINE-{n:03d}"
        for c in range(numeric_cells_per_row):
            col = wf1.BUDGET_NUM_FIRST_COL + c
            if col <= wf1.BUDGET_NUM_LAST_COL:
                row[col - 1] = 1000.0 + n
        m.append(row)
    return m


def run(raw=None, bud=None, tabs=None, **kw):
    return wf1.validate_inputs(
        fixture_raw_tb() if raw is None else raw,
        fixture_budget() if bud is None else bud,
        TABS if tabs is None else tabs,
        **kw,
    )


def names(res):
    return {c.name for c in res.checks}


def failed(res):
    return {c.name for c in res.failed}


# ---- the happy path ------------------------------------------------------------------------------
def test_valid_fixture_passes_all_fifteen_checks():
    res = run()
    assert res.validation_ok, failed(res)
    assert len(res.checks) == 15, [c.name for c in res.checks]
    assert res.raw_data_rows == 386
    assert res.raw_last_row == wf1.FIRST_DATA_ROW + 386 - 1


def test_check_names_match_the_executed_workflow():
    """The 15 names are the executed JS `add(...)` labels, in order. Renaming one would break
    traceability back to the Google workflow, so the list is pinned."""
    assert [c.name for c in run().checks] == [
        "T2_raw_tb_sheet_exists",
        "T3_budget_sheet_exists",
        "source_sheet_names_distinct_and_nonblank",
        "both_source_ranges_returned",
        "raw_header_labels",
        "raw_unit_columns_order",
        "raw_data_region",
        "raw_gl_column_populated",
        "raw_gl_range",
        "raw_bs_and_pl_present",
        "raw_numeric_columns",
        "budget_period_header",
        "budget_data_region",
        "budget_identifier_column",
        "budget_amounts_present",
    ]


def test_validation_is_fail_closed():
    """validation_ok is every-check-passed, so a single failure stops the run."""
    res = run(tabs=[BUD_TAB])
    assert not res.validation_ok
    assert "T2_raw_tb_sheet_exists" in failed(res)


def test_output_is_deterministic_across_repeated_runs():
    a, b = run().as_dict(), run().as_dict()
    assert a == b


# ---- empty / missing input -----------------------------------------------------------------------
def test_empty_matrices_fail_without_raising():
    res = run(raw=[], bud=[])
    assert not res.validation_ok
    assert "both_source_ranges_returned" in failed(res)


def test_missing_sheets_fail():
    res = run(tabs=[])
    assert {"T2_raw_tb_sheet_exists", "T3_budget_sheet_exists"} <= failed(res)


@pytest.mark.parametrize("raw_name,bud_name,expect_fail", [
    ("RAW TB", "Budget 26-27", False),
    ("RAW TB", "RAW TB", True),          # not distinct
    ("", "Budget 26-27", True),          # blank
    ("   ", "Budget 26-27", True),       # whitespace only
])
def test_d074_source_sheet_names_must_be_distinct_and_nonblank(raw_name, bud_name, expect_fail):
    res = wf1.validate_inputs(fixture_raw_tb(), fixture_budget(),
                              [raw_name, bud_name, "RAW TB", "Budget 26-27"],
                              raw_tb_source_sheet=raw_name, budget_source_sheet=bud_name)
    assert ("source_sheet_names_distinct_and_nonblank" in failed(res)) is expect_fail


# ---- missing / wrong columns ---------------------------------------------------------------------
def test_wrong_header_label_fails():
    hdr = dict(HEADER_TEXT)
    hdr[9] = "Totally Different Label"
    res = run(raw=fixture_raw_tb(header_text=hdr))
    assert "raw_header_labels" in failed(res)


def test_the_google_defect_d6_is_reproducible_when_strictness_is_disabled():
    """D6, pinned as a DEFECT of the executed Google workflow so it stays demonstrable.

    The JS test is `actual !== expected && !actual.startsWith(expected) && !expected.startsWith(actual)`.
    A blank cell gives actual == "", and every string startswith(""), so the condition is false and
    the check passes - the executed `raw_header_labels` cannot detect a MISSING label.
    strict_header_labels=False reproduces that. It is NOT the default (see the next test)."""
    hdr = dict(HEADER_TEXT)
    del hdr[9]                                     # drop 'Credit report per.' entirely
    res = wf1.validate_inputs(fixture_raw_tb(header_text=hdr), fixture_budget(), TABS,
                              strict_header_labels=False)
    assert "raw_header_labels" not in failed(res), "the defect must remain reproducible"


@pytest.mark.parametrize("missing_col", list(HEADER_TEXT))
def test_strict_is_the_default_and_any_missing_required_header_fails(missing_col):
    """OQ-P3-01 RESOLVED: strict header validation is REQUIRED and is the DEFAULT, so the Google
    defect is not carried into production. Every one of the 12 required headers is covered."""
    hdr = dict(HEADER_TEXT)
    del hdr[missing_col]
    res = run(raw=fixture_raw_tb(header_text=hdr))          # no flag -> strict by default
    assert "raw_header_labels" in failed(res), f"missing column {missing_col} must fail"
    assert not res.validation_ok


@pytest.mark.parametrize("blank_value", ["", "   ", None])
def test_strict_rejects_blank_and_whitespace_only_headers(blank_value):
    hdr = dict(HEADER_TEXT)
    hdr[9] = blank_value
    res = run(raw=fixture_raw_tb(header_text=hdr))
    assert "raw_header_labels" in failed(res)


def test_header_label_matching_is_prefix_tolerant_as_executed():
    """The JS accepts actual==expected, actual.startsWith(expected) or expected.startsWith(actual)."""
    hdr = dict(HEADER_TEXT)
    hdr[7] = "Balance Carryforward (INR)"          # longer - expected is a prefix
    hdr[10] = "Accumulated"                        # shorter - actual is a prefix
    res = run(raw=fixture_raw_tb(header_text=hdr))
    assert "raw_header_labels" not in failed(res)


def test_unit_columns_out_of_order_fails():
    bad = list(wf1.UNIT_ORDER)
    bad[0], bad[1] = bad[1], bad[0]
    res = run(raw=fixture_raw_tb(unit_order=bad))
    assert "raw_unit_columns_order" in failed(res)


def test_unit_column_headers_are_normalised_like_the_executed_workflow():
    """A Sheets export stores these as numbers (1410.0); an .xlsx as text. Both must pass."""
    for variant in ([1410.0, 1120.0], ["1410", "1120"], [" 1410 ", "1120"]):
        units = list(variant) + wf1.UNIT_ORDER[2:]
        assert "raw_unit_columns_order" not in failed(run(raw=fixture_raw_tb(unit_order=units)))


# ---- row-count boundaries ------------------------------------------------------------------------
@pytest.mark.parametrize("rows,ok", [
    (299, False), (300, True), (386, True), (1200, True), (1201, False),
])
def test_raw_data_region_boundaries(rows, ok):
    res = run(raw=fixture_raw_tb(data_rows=rows, bs_rows=min(120, rows // 2)))
    assert ("raw_data_region" not in failed(res)) is ok, res.raw_data_rows


@pytest.mark.parametrize("rows,ok", [
    (39, False), (40, True), (400, True), (401, False),
])
def test_budget_data_region_boundaries(rows, ok):
    res = run(bud=fixture_budget(data_rows=rows))
    assert ("budget_data_region" not in failed(res)) is ok, res.budget_data_rows


def test_last_data_row_has_no_blank_tolerance_as_executed():
    """D2: the executed JS scans the whole matrix and takes the LAST non-blank column D, so an
    interior gap does not truncate the region. The phase1 oracle stops after 5 blanks; the
    executed behaviour is what is reproduced."""
    m = fixture_raw_tb(data_rows=400, bs_rows=120)
    for row in range(100, 110):                    # a 10-row interior hole
        m[row - 1][wf1.GL_COL - 1] = ""
    res = wf1.validate_inputs(m, fixture_budget(), TABS)
    assert res.raw_last_row == wf1.FIRST_DATA_ROW + 400 - 1
    assert "raw_gl_column_populated" in failed(res), "the holes must surface as bad/blank GLs"


# ---- GL validation -------------------------------------------------------------------------------
def test_blank_and_malformed_gls_fail_the_populated_check():
    res = run(raw=fixture_raw_tb(blank_gl_rows=(10,), bad_gl_rows=(11,)))
    assert "raw_gl_column_populated" in failed(res)


@pytest.mark.parametrize("gl,ok", [
    (999_999, False), (1_000_000, True), (9_999_999, True), (10_000_000, False),
])
def test_gl_plausible_range_boundaries(gl, ok):
    m = fixture_raw_tb(gl_override={wf1.FIRST_DATA_ROW: gl})
    res = wf1.validate_inputs(m, fixture_budget(), TABS)
    assert ("raw_gl_range" not in failed(res)) is ok


def test_gl_values_tolerate_thousands_separators_as_executed():
    m = fixture_raw_tb()
    m[wf1.FIRST_DATA_ROW - 1][wf1.GL_COL - 1] = "1,100,000"
    res = wf1.validate_inputs(m, fixture_budget(), TABS)
    assert "raw_gl_column_populated" not in failed(res)
    assert "raw_gl_range" not in failed(res)


def test_bs_and_pl_must_both_be_present():
    only_bs = fixture_raw_tb(data_rows=300, bs_rows=300)
    assert "raw_bs_and_pl_present" in failed(wf1.validate_inputs(only_bs, fixture_budget(), TABS))
    only_pl = fixture_raw_tb(data_rows=300, bs_rows=0)
    assert "raw_bs_and_pl_present" in failed(wf1.validate_inputs(only_pl, fixture_budget(), TABS))


def test_gl_2999999_classifies_as_pl_matching_the_executed_rule_and_the_workbook():
    """D1 - the decisive boundary. Executed JS: `gl < 2999999 -> BS else PL`, identical to the
    workbook formula IF($D<2999999,"BS","PL"). phase1/validate.py would count GL 2999999 in
    NEITHER bucket; the executed rule is authoritative."""
    m = fixture_raw_tb(data_rows=300, bs_rows=299,
                       gl_override={wf1.FIRST_DATA_ROW + 299: 2_999_999})
    res = wf1.validate_inputs(m, fixture_budget(), TABS)
    assert res.stats["bs_count"] == 299
    assert res.stats["pl_count"] == 1, "GL 2999999 must land in PL, not be dropped"
    assert res.stats["bs_count"] + res.stats["pl_count"] == res.stats["gl_count"] == 300


def test_every_gl_lands_in_exactly_one_bucket():
    res = run()
    assert res.stats["bs_count"] + res.stats["pl_count"] == res.stats["gl_count"]


# ---- numeric columns -----------------------------------------------------------------------------
def test_non_numeric_in_g_h_i_j_fails():
    res = run(raw=fixture_raw_tb(bad_numeric_rows=(12,)))
    assert "raw_numeric_columns" in failed(res)


def test_blank_numeric_cells_are_skipped_not_failed():
    """D3: blanks are not errors - the executed JS skips them before the numeric test."""
    m = fixture_raw_tb()
    for col in wf1.NUMERIC_COLS:
        m[wf1.FIRST_DATA_ROW - 1][col - 1] = ""
        m[wf1.FIRST_DATA_ROW][col - 1] = None
    res = wf1.validate_inputs(m, fixture_budget(), TABS)
    assert "raw_numeric_columns" not in failed(res)


# ---- budget --------------------------------------------------------------------------------------
def test_budget_header_without_period_tokens_fails():
    res = run(bud=fixture_budget(header="Line Description Notes"))
    assert "budget_period_header" in failed(res)


@pytest.mark.parametrize("header", ["Apr-26", "FY26", "Q1", "May", "Jun", "Jul", "27"])
def test_budget_header_accepts_each_executed_token(header):
    assert "budget_period_header" not in failed(run(bud=fixture_budget(header=header)))


def test_budget_identifier_column_needs_half_the_rows_labelled():
    assert "budget_identifier_column" in failed(run(bud=fixture_budget(data_rows=60, labelled_rows=29)))
    assert "budget_identifier_column" not in failed(run(bud=fixture_budget(data_rows=60, labelled_rows=30)))


def test_budget_needs_at_least_twenty_numeric_cells():
    assert "budget_amounts_present" in failed(run(bud=fixture_budget(data_rows=40, numeric_cells_per_row=0)))
    assert "budget_amounts_present" not in failed(run(bud=fixture_budget(data_rows=40, numeric_cells_per_row=1)))


def test_budget_formula_strings_are_not_counted_as_amounts():
    """The executed JS excludes values whose first character is '='."""
    m = fixture_budget(data_rows=40, numeric_cells_per_row=0)
    for r in range(wf1.BUDGET_FIRST_DATA_ROW, wf1.BUDGET_FIRST_DATA_ROW + 40):
        m[r - 1][wf1.BUDGET_NUM_FIRST_COL - 1] = "=SUM(A1:A2)"
    assert "budget_amounts_present" in failed(wf1.validate_inputs(fixture_raw_tb(), m, TABS))


# ---- reconciliation (statistic, INR 100) ---------------------------------------------------------
def test_reconciliation_is_in_rupees_and_uses_the_approved_tolerance():
    """Column AC = SUM(N:AB) - K in RUPEES, so INR 100 applies with no lakh conversion.
    BS rows are 0 by the workbook formula."""
    m = fixture_raw_tb(data_rows=300, bs_rows=100, k_amount=1500.0)
    rec = wf1.reconciliation_variances(m, wf1.FIRST_DATA_ROW + 300 - 1)
    assert rec["tolerance_inr"] == 100.0
    assert rec["breach_count"] == 0
    assert abs(rec["worst_abs_variance_inr"]) < 1e-6
    assert len(rec["rows"]) == 300
    assert all(r["variance_inr"] == 0.0 for r in rec["rows"] if r["gl"] < wf1.BS_BELOW)


@pytest.mark.parametrize("delta,breaches", [(0.0, 0), (99.0, 0), (100.0, 0), (100.01, 1), (5000.0, 1)])
def test_reconciliation_breach_detection_at_the_inr_100_boundary(delta, breaches):
    m = fixture_raw_tb(data_rows=300, bs_rows=100, k_amount=1500.0)
    target = wf1.FIRST_DATA_ROW + 150               # a PL row
    m[target - 1][wf1.UNIT_FIRST_COL - 1] += delta
    rec = wf1.reconciliation_variances(m, wf1.FIRST_DATA_ROW + 300 - 1)
    assert rec["breach_count"] == breaches, rec["worst_abs_variance_inr"]


# ---- output contract -----------------------------------------------------------------------------
def test_result_exposes_the_google_output_contract_fields():
    """WF-2 consumed these fields from the executed WF-1 Result; the names are the contract."""
    d = run().as_dict()
    for key in ("validation_ok", "checks", "raw_last_row", "raw_data_rows",
                "budget_last_row", "budget_data_rows"):
        assert key in d, key


def test_regeneration_formula_templates_match_project_config():
    """WF-1 writes B/K/M/AC back as FORMULAS; the templates must stay byte-identical to
    project-config.json raw_tb_structure.regenerate_formulas and the reference workbook."""
    assert wf1.REGENERATE_FORMULAS["B"] == '=IF($D{r}<2999999,"BS","PL")'
    assert wf1.REGENERATE_FORMULAS["K"] == "=+G{r}+H{r}-I{r}"
    assert wf1.REGENERATE_FORMULAS["M"] == "=J{r}-K{r}"
    assert wf1.REGENERATE_FORMULAS["AC"] == '=IF($B{r}="BS",0,(SUM($N{r}:$AB{r})-$K{r}))'
    assert wf1.CARRY_AS_IS_COLUMNS == ["L"]


def test_structural_constants_match_the_verified_source_geometry():
    assert (wf1.HEADER_ROW, wf1.FIRST_DATA_ROW) == (5, 6)
    assert (wf1.UNIT_FIRST_COL, wf1.UNIT_LAST_COL, wf1.RECON_COL) == (14, 28, 29)
    assert (wf1.DATA_ROWS_MIN, wf1.DATA_ROWS_MAX) == (300, 1200)
    assert (wf1.GL_MIN, wf1.GL_MAX) == (1_000_000, 9_999_999)
    assert wf1.BS_BELOW == 2_999_999
    assert len(wf1.UNIT_ORDER) == 15
    assert (wf1.BUDGET_HEADER_ROW, wf1.BUDGET_FIRST_DATA_ROW) == (2, 3)
    assert (wf1.BUDGET_NUM_FIRST_COL, wf1.BUDGET_NUM_LAST_COL) == (3, 19)
    assert (wf1.BUDGET_ROWS_MIN, wf1.BUDGET_ROWS_MAX) == (40, 400)


# ---- the REAL supplied input workbook ------------------------------------------------------------
REAL_INPUT = ROOT / "Input" / "Raw TB 2.xlsx"  # resolves under whichever isolated workspace ROOT is live (old or post-migration path)
REAL_SHA = "77c089b1673b0af6281acfd7f03d08281d424dc222aba028131c8af418bda674"
needs_real = pytest.mark.skipif(not REAL_INPUT.exists(),
                                reason="the approved client input workbook is not on this machine")


@pytest.fixture(scope="module")
def real_input():
    raw, bud, tabs = wf1.read_source_matrices(str(REAL_INPUT))
    res = wf1.validate_inputs(raw, bud, tabs)
    rec = wf1.reconciliation_variances(raw, res.raw_last_row)
    return {"raw": raw, "bud": bud, "tabs": tabs, "res": res, "rec": rec}


@needs_real
def test_real_input_provenance_is_pinned():
    """The approved client workbook, pinned by hash so a swap cannot go unnoticed."""
    import hashlib
    assert hashlib.sha256(REAL_INPUT.read_bytes()).hexdigest() == REAL_SHA


@needs_real
def test_real_input_passes_all_fifteen_checks_under_strict_validation(real_input):
    res = real_input["res"]
    assert res.validation_ok, failed(res)
    assert len(res.checks) == 15
    assert real_input["tabs"] == [RAW_TAB, BUD_TAB]


@needs_real
def test_real_input_geometry_matches_the_verified_expectation(real_input):
    """386 data rows is asserted because the ACTUAL workbook supports it - it equals
    project-config.json raw_tb_structure.expected_data_rows_approx and the reference workbook."""
    res = real_input["res"]
    assert res.raw_data_rows == 386
    assert res.raw_last_row == 391
    assert res.budget_data_rows == 103
    assert res.stats["gl_count"] == 386
    assert res.stats["bs_count"] == 213
    assert res.stats["pl_count"] == 173
    assert res.stats["bs_count"] + res.stats["pl_count"] == res.stats["gl_count"]
    assert res.stats["gl_min"] == 1_100_000
    assert res.stats["gl_max"] == 7_401_000


@needs_real
def test_real_input_reconciles_inside_the_approved_inr_100_tolerance(real_input):
    rec = real_input["rec"]
    assert rec["tolerance_inr"] == 100.0
    assert len(rec["rows"]) == 386
    assert rec["breach_count"] == 0
    assert rec["worst_abs_variance_inr"] < 0.01, rec["worst_abs_variance_inr"]
    assert all(r["variance_inr"] == 0.0 for r in rec["rows"] if r["gl"] < wf1.BS_BELOW)


@needs_real
def test_strict_validation_does_not_change_the_verdict_on_the_real_input(real_input):
    """Enabling strict headers closes the D6 blind spot at no cost on this file: the real workbook
    has no blank required header, so strict and as-executed agree."""
    loose = wf1.validate_inputs(real_input["raw"], real_input["bud"], real_input["tabs"],
                                strict_header_labels=False)
    assert real_input["res"].validation_ok is True
    assert loose.validation_ok is True
    assert failed(real_input["res"]) == failed(loose) == set()


@needs_real
def test_real_input_is_read_deterministically(real_input):
    again = wf1.read_source_matrices(str(REAL_INPUT))
    assert again[2] == real_input["tabs"]
    res2 = wf1.validate_inputs(*again)
    assert res2.as_dict() == real_input["res"].as_dict()


@needs_real
def test_inflated_sheet_dimension_does_not_inflate_the_data_region(real_input):
    """The real workbook declares <dimension> A1:AU1048334 while holding 386 data rows. The bounded
    read must report the true region, and the bound must sit above DATA_ROWS_MAX so an over-long
    input would still fail rather than be truncated into the allowed band."""
    assert real_input["res"].raw_data_rows == 386
    assert wf1.MAX_SCAN_ROWS > wf1.FIRST_DATA_ROW + wf1.DATA_ROWS_MAX


@needs_real
def test_gl_2999999_is_absent_from_the_real_input_so_the_boundary_is_rule_only(real_input):
    """The executed boundary rule is still implemented and unit-tested, but on this dataset no GL
    sits at 2999999 - the nearest PL GL is 3101100. Recorded so the boundary is not claimed as
    exercised by real data."""
    raw, res = real_input["raw"], real_input["res"]
    gls = []
    for r in range(wf1.FIRST_DATA_ROW, res.raw_last_row + 1):
        f = wf1._to_float(wf1._cell(raw, r, wf1.GL_COL))
        if f is not None:
            gls.append(int(f))
    assert 2_999_999 not in gls
    assert min(g for g in gls if g >= wf1.BS_BELOW) == 3_101_100


# ---- independent check against real client structure (NOT a SAP export) --------------------------
@pytest.mark.skipif(not REF_XLSX.exists(), reason="the client reference workbook is not on this machine")
def test_oracle_runs_against_the_real_reference_workbook_raw_tb():
    """Runs the oracle over the RAW TB tab of the client reference workbook. This is REAL CLIENT
    STRUCTURE but still NOT a SAP export, so it is an independent structural check, not real-data
    acceptance. Geometry findings are asserted; the overall verdict is reported, not required."""
    wb = openpyxl.load_workbook(REF_XLSX, read_only=True, data_only=True)
    raw = [list(r) for r in wb["RAW TB"].iter_rows(min_row=1, max_row=420,
                                                   max_col=wf1.RECON_COL, values_only=True)]
    wb.close()

    hdr_ok = []
    for col, expected in wf1.HEADER_LABELS.items():
        actual = wf1._norm(wf1._cell(raw, wf1.HEADER_ROW, col))
        hdr_ok.append(actual == expected or actual.startswith(expected) or expected.startswith(actual))
    assert all(hdr_ok), "the real workbook must satisfy the executed header-label rule"

    units = [wf1._unit_str(wf1._cell(raw, wf1.HEADER_ROW, wf1.UNIT_FIRST_COL + i))
             for i in range(15)]
    assert units == wf1.UNIT_ORDER, units

    last = wf1._raw_last_row(raw)
    rows = last - wf1.FIRST_DATA_ROW + 1
    assert wf1.DATA_ROWS_MIN <= rows <= wf1.DATA_ROWS_MAX, rows

    rec = wf1.reconciliation_variances(raw, last)
    assert rec["tolerance_inr"] == 100.0
    assert len(rec["rows"]) == rows
