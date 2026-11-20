"""R-S0-6  Pivot footprint prediction, including the PT_Mapping_TBL off-by-one (caption row omitted)."""
import pytest

from mis_checks.footprint import predict_footprint, legacy_spike0_range2_single_data, check_authored_location, UnsupportedShape, VERIFIED_POINTS
from mis_checks.pivot_contract import check_pivot
from conftest import recorded_json
from contracts import CONTRACT, facts_by_name

SHAPES = {"PT_Mapping_Func": dict(anchor="A4", n_row_fields=2, n_data_fields=4, n_page_fields=0),
          "PT_Mapping_TBL": dict(anchor="H2", n_row_fields=2, n_data_fields=1, n_page_fields=0),
          "PT_Plant_Units": dict(anchor="A3", n_row_fields=1, n_data_fields=15, n_page_fields=1)}


@pytest.mark.model
@pytest.mark.parametrize("name", SHAPES)
def test_rule_reproduces_every_observed_excel_footprint_at_20_leaves(name):
    p = predict_footprint(n_leaves=20, **SHAPES[name])
    assert (p["range1"], p["range2"]) == (CONTRACT[name]["range1"], CONTRACT[name]["range2"])
    assert p["verified"] is True and p["evidence"]


@pytest.mark.model
def test_the_spike0_off_by_one_for_pt_mapping_tbl():
    wrong = legacy_spike0_range2_single_data(anchor="H2", n_leaves=20)
    right = predict_footprint(anchor="H2", n_leaves=20, n_row_fields=2, n_data_fields=1)["range1"]
    assert wrong == "H2:J23" and right == "H2:J24" and wrong != right


@pytest.mark.model
@pytest.mark.parametrize("n,func,tbl,plant", [(20, "A4:F26", "H2:J24", "A3:P25"), (21, "A4:F27", "H2:J25", "A3:P26"),
                                              (22, "A4:F28", "H2:J26", "A3:P27")])
def test_footprint_grows_one_row_per_leaf(n, func, tbl, plant):
    assert predict_footprint(n_leaves=n, **SHAPES["PT_Mapping_Func"])["range1"] == func
    assert predict_footprint(n_leaves=n, **SHAPES["PT_Mapping_TBL"])["range1"] == tbl
    assert predict_footprint(n_leaves=n, **SHAPES["PT_Plant_Units"])["range1"] == plant


@pytest.mark.model
def test_only_observed_combinations_are_claimed_verified():
    assert len(VERIFIED_POINTS) == 6
    assert predict_footprint(n_leaves=22, **SHAPES["PT_Mapping_Func"])["verified"] is False       # extrapolation, not evidence
    assert predict_footprint(anchor="A4", n_leaves=20, n_row_fields=3, n_data_fields=2)["verified"] is False


@pytest.mark.model
def test_page_field_extends_range2_upward_only():
    p = predict_footprint(n_leaves=20, **SHAPES["PT_Plant_Units"])
    assert p["range1"] == "A3:P25" and p["range2"] == "A1:P25"
    p2 = predict_footprint(anchor="A5", n_leaves=20, n_row_fields=1, n_data_fields=15, n_page_fields=2)
    assert p2["range2"].startswith("A2:") and p2["range1"].startswith("A5:") and p2["verified"] is False


@pytest.mark.model
@pytest.mark.parametrize("kw", [dict(layout="compact"), dict(layout="outline"), dict(n_col_fields=1)])
def test_unmodelled_layouts_are_refused_not_guessed(kw):
    with pytest.raises(UnsupportedShape):
        predict_footprint(anchor="A4", n_leaves=20, n_row_fields=2, n_data_fields=4, **kw)


@pytest.mark.model
@pytest.mark.parametrize("kw", [dict(n_leaves=-1), dict(n_row_fields=0), dict(n_data_fields=0)])
def test_invalid_shapes_raise(kw):
    a = dict(anchor="A4", n_leaves=20, n_row_fields=2, n_data_fields=4); a.update(kw)
    with pytest.raises(ValueError):
        predict_footprint(**a)
    with pytest.raises(ValueError):
        predict_footprint(**{**a, "anchor": "4A"})


@pytest.mark.model
def test_authored_location_must_match_the_rule():
    p = predict_footprint(anchor="H2", n_leaves=20, n_row_fields=2, n_data_fields=1)
    assert check_authored_location("H2:J24", p) == []
    assert check_authored_location("H2:J23", p) == ["AUTHORED_LOCATION_H2:J23_NE_RULE_H2:J24"]


@pytest.mark.recorded_evidence
@pytest.mark.parametrize("job,n", [("j11_V0r_full", 20), ("j22_mut_V3_row_removed", 21), ("j24_mut_V5_new_item", 21)])
def test_rule_matches_recorded_excel_output(job, n):
    after = facts_by_name(recorded_json(f"jobs/out/{job}.result.json"))
    for name, shape in SHAPES.items():
        p = predict_footprint(n_leaves=n, **shape)
        assert (after[name]["range1"], after[name]["range2"]) == (p["range1"], p["range2"]), (job, name)


@pytest.mark.recorded_evidence
def test_recorded_healthy_run_has_no_footprint_findings():
    after = facts_by_name(recorded_json("jobs/out/j11_V0r_full.result.json"))
    for name in SHAPES:
        assert [x for x in check_pivot(after[name], CONTRACT[name]) if "FOOTPRINT" in x] == []
