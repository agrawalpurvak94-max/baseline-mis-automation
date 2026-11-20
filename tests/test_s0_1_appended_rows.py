"""R-S0-1  Appended source rows are silently omitted when the source (cache) range is not extended."""
import pytest

import freshness
from mis_checks import source_range as sr
from conftest import recorded_json
from contracts import facts_by_name


def detect(fx):
    return freshness.detect(fx["path"], fx["data_written"])


@pytest.mark.fixture_generated
def test_positive_control_healthy_fixture_is_fresh(fixtures):
    r = detect(fixtures["healthy"])
    assert r["fresh"] is True and r["reasons"] == []


@pytest.mark.fixture_generated
def test_row_appended_outside_cached_range_is_flagged(fixtures):
    r = detect(fixtures["appended"])
    assert r["fresh"] is False
    assert any(x.startswith("ROWS_OUTSIDE_CACHED_RANGE") for x in r["reasons"])
    assert "data to row 305, cache ends row 304" in " ".join(r["reasons"])
    assert r["metrics"]["max_used_row_in_source_columns"] == 305


@pytest.mark.fixture_generated
def test_flagged_even_though_cache_timestamp_is_fresh(fixtures):
    """Freshness alone is insufficient: the cache is NOT older than the data write, yet the appended row is still caught."""
    r = detect(fixtures["appended"])
    assert not any(x.startswith("CACHE_OLDER_THAN_DATA_WRITE") for x in r["reasons"])
    assert r["fresh"] is False


@pytest.mark.model
def test_expected_cache_ref_is_computed_from_row_count_not_hardcoded():
    assert sr.expected_cache_ref(header_row=5, n_rows=299) == "A5:Z304"
    assert sr.expected_cache_ref(header_row=5, n_rows=300) == "A5:Z305"      # one more SQL row => the range MUST grow
    assert sr.expected_cache_ref(header_row=5, n_rows=0) == "A5:Z5"
    with pytest.raises(ValueError):
        sr.expected_cache_ref(header_row=5, n_rows=-1)


@pytest.mark.model
@pytest.mark.parametrize("used_max_row,ref,records,expected,code", [
    (304, "A5:Z304", 299, 299, None),                                   # healthy
    (305, "A5:Z304", 299, 299, "ROWS_OUTSIDE_CACHED_RANGE"),            # THE spike-0 case: one appended row
    (305, "A5:Z304", 299, 300, "ROWS_OUTSIDE_CACHED_RANGE"),            # SQL says 300 rows, cache still 299
    (303, "A5:Z304", 299, 299, "SOURCE_ROWS_298_NE_EXPECTED_299"),      # a row disappeared
    (304, "A5:Z304", 298, 299, "RECORDCOUNT_298_NE_RANGE_ROWS_299"),    # cache has fewer records than its own range
])
def test_source_range_findings(used_max_row, ref, records, expected, code):
    f = sr.check_source_range(used_max_row=used_max_row, cache_ref=ref, record_count=records, expected_rows=expected)
    if code is None:
        assert f == []
    else:
        assert any(x.startswith(code) for x in f), f


@pytest.mark.model
@pytest.mark.parametrize("missing", ["used_max_row", "cache_ref", "record_count", "expected_rows"])
def test_missing_inputs_fail_closed(missing):
    args = dict(used_max_row=304, cache_ref="A5:Z304", record_count=299, expected_rows=299)
    args[missing] = None
    f = sr.check_source_range(**args)
    assert f == [f"NOT_EVALUATED:{missing}"]


@pytest.mark.model
def test_malformed_cache_ref_fails_closed():
    assert sr.check_source_range(used_max_row=304, cache_ref="Current month PL", record_count=299, expected_rows=299) == ["CACHE_REF_MALFORMED"]


@pytest.mark.recorded_evidence
def test_recorded_excel_refresh_silently_ignored_the_appended_row():
    """Real Excel (Spike 0 job j25): refresh succeeded, values and footprints did not change, no error -- only the detector caught it."""
    r4 = recorded_json("test-output/evidence/spike0/R4_excel_variants.json")["V2_row_appended"]
    assert r4["guard_ok"] is True
    assert r4["values_changed_by_refresh"] is False
    assert r4["detector_on_refreshed_copy"]["fresh"] is False
    assert any(x.startswith("ROWS_OUTSIDE_CACHED_RANGE") for x in r4["detector_on_refreshed_copy"]["reasons"])
    j = recorded_json("jobs/out/j25_mut_V2_row_appended.result.json")
    assert j["status"] == "OK" and j["steps"]["mutations_applied"] == 12
    before, after = facts_by_name(j, "pivots_before"), facts_by_name(j, "pivots_after")
    for name, a in after.items():
        assert a["cache_record_count"] == 299 == before[name]["cache_record_count"]      # still 299 records: row 305 never entered the cache
        assert a["source"].endswith("R304C26")
