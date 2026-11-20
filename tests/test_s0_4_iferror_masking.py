"""R-S0-4  IFERROR masks missing items / bad references: GETPIVOTDATA errors must stay visible, never become a plausible value."""
import pytest

from mis_checks import ooxml
from mis_checks.readouts import lint_readout, classify_readout_value
from conftest import recorded_json
from contracts import as_list

DF = ["Sum of SGNA ", "Sum of Manfacturing ", "Sum of R & D", "Sum of TBL  "]
PIVOT_SHEETS = ("Mapping ", "Plant wise income and exp pivot")
GOOD = '=-GETPIVOTDATA("TBL  ",\'Mapping \'!$H$2,"Main grouping ","Sales","Grouping ","Domestic ")/100000'


def lint(formula, cache):
    return lint_readout(formula, cache_fields=cache["fields"], items_by_field=cache["items_by_field"],
                        data_field_captions=DF + ["TBL  "], pivot_sheets=PIVOT_SHEETS)


@pytest.fixture(scope="module")
def cache(fixtures):
    return ooxml.read_pivot_cache(fixtures["healthy"]["path"])


@pytest.mark.model
@pytest.mark.parametrize("formula", [
    '=IFERROR(GETPIVOTDATA("TBL  ",\'Mapping \'!$H$2,"Main grouping ","Sales","Grouping ","Nonexistent"),"MISSING")',
    '=IFERROR(GETPIVOTDATA("TBL  ",\'Mapping \'!$H$2,"Main grouping ","Sales","Grouping ","Domestic "),0)',
    '=IFNA(-GETPIVOTDATA("TBL  ",\'Mapping \'!$H$2,"Main grouping ","Sales","Grouping ","Domestic ")/100000,0)',
    "=IFERROR(VLOOKUP(B6,'Mapping '!$H$3:$J$24,3,FALSE),0)",
])
def test_error_masking_wrappers_around_pivot_reads_are_flagged(formula, cache):
    assert "READOUT_ERROR_MASKED" in lint(formula, cache)


@pytest.mark.model
def test_unwrapped_good_readout_is_clean(cache):
    assert lint(GOOD, cache) == []


@pytest.mark.model
def test_iferror_on_a_non_pivot_lookup_is_not_flagged_by_this_rule(cache):
    assert lint("=IFERROR(VLOOKUP(B6,'Current month PL'!$B$6:$K$304,8,FALSE),0)", cache) == []


@pytest.mark.model
@pytest.mark.parametrize("formula,code", [
    ('=GETPIVOTDATA("TBL",\'Mapping \'!$H$2,"Main grouping ","Sales","Grouping ","Exports")', "GPD_DATA_FIELD_BAD_SPACING"),
    ('=GETPIVOTDATA("TBL  ",\'Mapping \'!$H$2,"Main grouping","Sales","Grouping ","Exports")', "GPD_FIELD_BAD_SPACING"),
    ('=GETPIVOTDATA("TBL  ",\'Mapping \'!$H$2,"Main grouping ","Sales","Grouping ","Domestic")', "GPD_ITEM_BAD_SPACING"),
    ('=GETPIVOTDATA("TBL  ",\'Mapping \'!$H$2,"Main grouping ","Sales","Grouping ","Nonexistent")', "GPD_ITEM_UNKNOWN"),
    ('=GETPIVOTDATA("Nope",\'Mapping \'!$H$2,"Main grouping ","Sales")', "GPD_DATA_FIELD_UNKNOWN"),
    ('=GETPIVOTDATA("TBL  ",\'Mapping \'!$H$2,"No such field ","Sales")', "GPD_FIELD_UNKNOWN"),
    ('=GETPIVOTDATA(A1,\'Mapping \'!$H$2,"Main grouping ","Sales")', "GPD_DATA_FIELD_NOT_LITERAL"),
    ('=GETPIVOTDATA("TBL  ",\'Mapping \'!$H$2,"Main grouping ",A2)', "GPD_PAIR_NOT_LITERAL"),
])
def test_bad_references_are_diagnosed_statically(formula, code, cache):
    assert code in lint(formula, cache)


@pytest.mark.fixture_generated
def test_every_production_style_readout_in_the_fixture_is_lint_clean(fixtures, cache):
    forms = ooxml.read_sheet_formulas(fixtures["healthy"]["path"], "PL INR ")
    real = {a: f for a, f in forms.items() if "GETPIVOTDATA" in f.upper() and int(a[1:]) < 40}      # rows 40+ are deliberate probes
    assert sorted(real) == ["C12", "C13", "C6", "C7"], "fixture must contain exactly the four real read-outs (guards against a vacuous pass)"
    bad = {a: lint(f, cache) for a, f in real.items() if lint(f, cache)}
    assert bad == {}, bad


@pytest.mark.fixture_generated
def test_deliberate_probes_in_the_fixture_are_the_ones_the_lint_flags(fixtures, cache):
    forms = ooxml.read_sheet_formulas(fixtures["healthy"]["path"], "PL INR ")
    assert "READOUT_ERROR_MASKED" in lint(forms["C43"], cache)
    assert "GPD_ITEM_UNKNOWN" in lint(forms["C40"], cache)
    assert "GPD_DATA_FIELD_BAD_SPACING" in lint(forms["C41"], cache)
    assert "GPD_FIELD_BAD_SPACING" in lint(forms["C42"], cache)


@pytest.mark.model
def test_masking_sentinel_text_is_never_accepted_as_a_number():
    assert classify_readout_value("MISSING", 95.3, rendered=True, item_present=True, tol=0.001) == "FAIL_SENTINEL_TEXT"
    assert classify_readout_value("#REF!", 95.3, rendered=True, item_present=True, tol=0.001) == "FAIL_ERROR"


@pytest.mark.recorded_evidence
def test_recorded_excel_unmasked_errors_are_loud_and_iferror_hides_them():
    j = recorded_json("jobs/out/j11_V0r_full.result.json")
    c = {x["a"]: x for x in as_list(j["steps"]["dump"]["PL INR !B5:C44"])}
    for a in ("C40", "C41", "C42"):
        assert c[a]["err"] is True and c[a]["text"] == "#REF!"                 # bare GETPIVOTDATA -> visible #REF!
    assert c["C43"]["err"] is False and c["C43"]["v"] == "MISSING"             # same failing call wrapped in IFERROR -> plausible text
    assert c["C6"]["err"] is False and abs(c["C6"]["v"] - 95.3020508) < 1e-6   # healthy read-out
