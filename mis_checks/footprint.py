"""Pivot footprint model (Spike 0 K-2/§7: `PT_Mapping_TBL` was predicted one row short).

Rule derived from Excel-rendered evidence (tabular layout, row fields only on rows, Sigma-values on columns, no column field):
    height(range1) = n_leaves + 3      (caption row + header row + n leaves + grand-total row)
    width(range1)  = n_row_fields + n_data_fields
    range2         = range1 extended UP by (n_page_fields + 1) rows when page fields exist (page area + blank spacer row)
The same height rule holds for ONE data field and for MANY data fields; the spike-0 authoring model wrongly omitted the caption row for the
single-data-field shape (`legacy_spike0_range2_single_data`).
`VERIFIED_POINTS` lists the only (n_row_fields, n_data_fields, n_page_fields, n_leaves) combinations that were actually observed in Excel;
any other combination is returned with verified=False (no over-claiming)."""
import re
from mis_checks.ooxml import idx_to_col, col_to_idx

# observed in Excel 16.0.20430 (jobs j11 healthy, j22/j24 with 21 leaves) -- see tests/fixtures/provenance.json
VERIFIED_POINTS = {
    (2, 4, 0, 20): "j11 PT_Mapping_Func A4:F26",
    (2, 4, 0, 21): "j22/j24 PT_Mapping_Func A4:F27",
    (2, 1, 0, 20): "j11 PT_Mapping_TBL H2:J24",
    (2, 1, 0, 21): "j22/j24 PT_Mapping_TBL H2:J25",
    (1, 15, 1, 20): "j11 PT_Plant_Units range1 A3:P25 range2 A1:P25",
    (1, 15, 1, 21): "j22/j24 PT_Plant_Units A3:P26 / A1:P26",
}


class UnsupportedShape(ValueError):
    pass


def _split(anchor):
    m = re.fullmatch(r"([A-Z]+)(\d+)", anchor)
    if not m:
        raise ValueError(f"bad anchor {anchor!r}")
    return col_to_idx(m.group(1)), int(m.group(2))


def predict_footprint(*, anchor, n_leaves, n_row_fields, n_data_fields, n_page_fields=0, layout="tabular", n_col_fields=0):
    if layout != "tabular" or n_col_fields != 0:
        raise UnsupportedShape("only tabular layout with no column fields is modelled (compact/outline/column-field pivots are UNTESTED)")
    if n_leaves < 0 or n_row_fields < 1 or n_data_fields < 1:
        raise ValueError("invalid shape")
    c, r = _split(anchor)
    last_col, last_row = c + n_row_fields + n_data_fields - 1, r + n_leaves + 2
    range1 = f"{idx_to_col(c)}{r}:{idx_to_col(last_col)}{last_row}"
    top2 = r - (n_page_fields + 1) if n_page_fields else r
    range2 = f"{idx_to_col(c)}{top2}:{idx_to_col(last_col)}{last_row}"
    key = (n_row_fields, n_data_fields, n_page_fields, n_leaves)
    return {"range1": range1, "range2": range2, "verified": key in VERIFIED_POINTS, "evidence": VERIFIED_POINTS.get(key)}


def legacy_spike0_range2_single_data(*, anchor, n_leaves, n_row_fields=2, n_data_fields=1):
    """The WRONG model used when authoring PT_Mapping_TBL in Spike 0 (height n_leaves + 2). Kept only so a regression test can prove it is wrong."""
    c, r = _split(anchor)
    return f"{idx_to_col(c)}{r}:{idx_to_col(c + n_row_fields + n_data_fields - 1)}{r + n_leaves + 1}"


def check_authored_location(authored_ref, predicted):
    """The authored <location ref> must equal the rule's range1; otherwise the authored and the refreshed file disagree."""
    return [] if authored_ref == predicted["range1"] else [f"AUTHORED_LOCATION_{authored_ref}_NE_RULE_{predicted['range1']}"]
