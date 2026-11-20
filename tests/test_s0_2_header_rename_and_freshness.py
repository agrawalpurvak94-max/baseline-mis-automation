"""R-S0-2  Renamed/missing pivot fields and stale or MISLEADING freshness indicators."""
import pytest

import freshness
from mis_checks import ooxml
from mis_checks.pivot_contract import check_pivot, decide
from conftest import recorded_json
from contracts import CONTRACT, facts_by_name, as_list


def detect(fx):
    return freshness.detect(fx["path"], fx["data_written"])


@pytest.mark.fixture_generated
def test_header_rename_detected_with_exact_trailing_space_semantics(fixtures):
    r = detect(fixtures["header_renamed"])
    assert r["fresh"] is False
    assert any("HEADER_NE_CACHE_FIELDS" in x and "(4, 'Grouping', 'Grouping ')" in x for x in r["reasons"]), r["reasons"]


@pytest.mark.fixture_generated
@pytest.mark.parametrize("key,reason", [("value_changed", "CACHE_VALUES_NE_SOURCE"), ("removed", "CACHE_VALUES_NE_SOURCE"),
                                        ("new_item", "CACHE_VALUES_NE_SOURCE"), ("time_only", "CACHE_OLDER_THAN_DATA_WRITE")])
def test_stale_variants_flagged_with_expected_reason(fixtures, key, reason):
    r = detect(fixtures[key])
    assert r["fresh"] is False
    assert any(x.startswith(reason) for x in r["reasons"]), r["reasons"]


@pytest.mark.fixture_generated
def test_refresh_on_load_flag_is_not_accepted_as_freshness(fixtures):
    fx = fixtures["value_changed_refresh_on_load"]
    assert ooxml.read_pivot_cache(fx["path"])["refresh_on_load"] is True           # the fixture really carries refreshOnLoad=1
    r = detect(fx)
    assert r["fresh"] is False and any(x.startswith("CACHE_VALUES_NE_SOURCE") for x in r["reasons"])


@pytest.mark.model
def test_freshness_alone_never_accepts():
    d, why = decide(freshness_ok=True, pivot_findings=[], readout_findings=[], reconciliation_ok=None, controls_state="PASS")
    assert d == "REJECT" and "RECONCILIATION_NOT_PROVEN" in why
    d, why = decide(freshness_ok=True, pivot_findings=["PIVOT_ROW_FIELDS_MISMATCH"], readout_findings=[], reconciliation_ok=True, controls_state="PASS")
    assert d == "REJECT" and "PIVOT_CHECKS_FAILED_OR_MISSING" in why
    d, why = decide(freshness_ok=None, pivot_findings=[], readout_findings=[], reconciliation_ok=True, controls_state="PASS")
    assert d == "REJECT" and "FRESHNESS_NOT_PROVEN" in why
    d, why = decide(freshness_ok=True, pivot_findings=None, readout_findings=[], reconciliation_ok=True, controls_state="PASS")
    assert d == "REJECT"                                                           # missing evidence => reject
    assert decide(freshness_ok=True, pivot_findings=[], readout_findings=[], reconciliation_ok=True, controls_state="PASS") == ("ACCEPT", [])


@pytest.mark.recorded_evidence
@pytest.mark.parametrize("name", ["PT_Mapping_Func", "PT_Mapping_TBL", "PT_Plant_Units"])
def test_recorded_healthy_pivots_satisfy_the_contract(name):
    j = recorded_json("jobs/out/j11_V0r_full.result.json")
    assert check_pivot(facts_by_name(j)[name], CONTRACT[name]) == []


@pytest.mark.recorded_evidence
def test_recorded_header_rename_dropped_pivot_fields_and_is_detected():
    """Real Excel (j23): the refresh succeeded but the 'Grouping ' row field vanished from every pivot and the footprints shrank."""
    j = recorded_json("jobs/out/j23_mut_V4_header_renamed.result.json")
    assert j["status"] == "OK"                                                     # Excel itself reported success
    after = facts_by_name(j)
    f_func = check_pivot(after["PT_Mapping_Func"], CONTRACT["PT_Mapping_Func"])
    assert any(x.startswith("PIVOT_ROW_FIELDS_MISMATCH:missing=['Grouping ']") for x in f_func), f_func
    assert any(x.startswith("PIVOT_FOOTPRINT_RANGE1_MISMATCH:A4:E10_NE_A4:F26") for x in f_func), f_func
    assert after["PT_Plant_Units"]["row_fields"] == []                              # plant pivot lost its only row field
    assert any("PIVOT_ROW_FIELDS_MISMATCH" in x for x in check_pivot(after["PT_Plant_Units"], CONTRACT["PT_Plant_Units"]))
    pl = {c["a"]: c for c in as_list(j["steps"]["dump"]["PL INR !B5:C44"])}
    assert pl["C6"]["err"] is True and pl["C6"]["text"] == "#REF!" and pl["C12"]["text"] == "#REF!"   # GETPIVOTDATA broke loudly here


@pytest.mark.recorded_evidence
def test_recorded_freshness_indicator_was_misleading_so_acceptance_must_still_reject():
    r4 = recorded_json("test-output/evidence/spike0/R4_excel_variants.json")["V4_header_renamed"]
    assert r4["detector_on_refreshed_copy"]["fresh"] is True                       # the cache looked perfectly fresh after the rename
    j = recorded_json("jobs/out/j23_mut_V4_header_renamed.result.json")
    findings = [x for n, f in facts_by_name(j).items() for x in check_pivot(f, CONTRACT[n])]
    d, why = decide(freshness_ok=r4["detector_on_refreshed_copy"]["fresh"], pivot_findings=findings, readout_findings=[],
                    reconciliation_ok=True, controls_state="PASS")
    assert d == "REJECT" and "PIVOT_CHECKS_FAILED_OR_MISSING" in why
