"""R-S0-3  An unrendered PivotTable makes GETPIVOTDATA return 0 (silently). A zero is a value that needs proof."""
import pytest

from mis_checks import ooxml
from mis_checks.readouts import classify_readout_value
from conftest import recorded_json, recorded_path
from contracts import as_list

AREAS = {"Mapping ": ["A4:F26", "H2:J24"], "Plant wise income and exp pivot": ["A1:P25"]}


@pytest.mark.fixture_generated
@pytest.mark.parametrize("sheet,ref", [(s, r) for s, refs in AREAS.items() for r in refs])
def test_authored_pivot_without_output_cells_is_detected_as_unrendered(fixtures, sheet, ref):
    assert ooxml.count_nonblank(fixtures["healthy"]["path"], sheet, ref) == 0


@pytest.mark.recorded_evidence
@pytest.mark.parametrize("sheet,ref", [("Mapping ", "A4:F26"), ("Mapping ", "H2:J24"), ("Plant wise income and exp pivot", "A3:P25")])
def test_excel_refreshed_copy_has_rendered_output(sheet, ref):
    p = recorded_path("jobs/out/j11_V0r_full_refreshed.xlsx")
    assert ooxml.count_nonblank(p, sheet, ref) > 30


@pytest.mark.recorded_evidence
def test_recorded_unrefreshed_getpivotdata_returned_zero_not_an_error():
    j = recorded_json("jobs/out/j12_V1_value_changed.result.json")
    before = {c["a"]: c for c in as_list(j["steps"]["dump_before"]["PL INR !B5:C44"])}
    assert [before[a]["v"] for a in ("C6", "C12", "C13")] == [0, 0, 0] and all(not before[a]["err"] for a in ("C6", "C12", "C13"))
    mapping_cells = as_list(j["steps"]["dump_before"]["Mapping !A1:J32"])
    assert [c["a"] for c in mapping_cells] == ["A1"]                                   # no pivot output at all, yet the read-outs "worked"


@pytest.mark.model
@pytest.mark.parametrize("value,expected,rendered,item,state", [
    (95.30, 95.30, True, True, "PASS"),                    # healthy
    (0, 95.30, False, True, "FAIL_UNRENDERED"),            # the spike-0 case: unrendered pivot, value 0
    (95.30, 95.30, False, True, "FAIL_UNRENDERED"),        # a correct-looking number from an unrendered pivot is still not trusted
    (0, 0.0, False, True, "FAIL_UNRENDERED"),              # legitimate zero needs a rendered pivot
    (0, 0.0, True, False, "FAIL_ITEM_ABSENT"),             # legitimate zero needs the item to exist in the output
    (0, 0.0, True, True, "PASS"),                          # proven zero
    (0, 95.30, True, True, "FAIL_ZERO_UNPROVEN"),          # expected non-zero but zero returned
    (96.00, 95.30, True, True, "FAIL_MISMATCH"),
    ("#REF!", 95.30, True, True, "FAIL_ERROR"),
    ("MISSING", 95.30, True, True, "FAIL_SENTINEL_TEXT"),  # IFERROR sentinel text in a numeric read-out
    (None, 95.30, True, True, "NOT_EVALUATED"),
    (95.30, None, True, True, "NOT_EVALUATED"),
])
def test_zero_and_readout_classification(value, expected, rendered, item, state):
    assert classify_readout_value(value, expected, rendered=rendered, item_present=item, tol=0.001) == state


@pytest.mark.model
def test_tolerance_boundary_uses_less_or_equal():
    # exactly representable binary values: a decimal boundary such as 100.001 vs tol 0.001 is NOT exact in float64 (documented gap:
    # production reconciliation must compare exact decimals / integer paise, see Q-003 rounding contract)
    assert classify_readout_value(100.5, 100.0, rendered=True, item_present=True, tol=0.5) == "PASS"
    assert classify_readout_value(100.5078125, 100.0, rendered=True, item_present=True, tol=0.5) == "FAIL_MISMATCH"
    assert classify_readout_value(99.5, 100.0, rendered=True, item_present=True, tol=0.5) == "PASS"
