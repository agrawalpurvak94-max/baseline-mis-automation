"""Source-range / row-count checks (Spike 0 K-1: Excel refresh silently ignores rows outside the cached range)."""
from mis_checks.ooxml import idx_to_col, col_to_idx


def expected_cache_ref(*, header_row, n_rows, first_col="A", last_col="Z"):
    """The cache range MUST be computed from the SQL-expected row count, never hard-coded: header row + n_rows data rows."""
    if not isinstance(n_rows, int) or n_rows < 0 or not isinstance(header_row, int) or header_row < 1:
        raise ValueError("header_row and n_rows must be non-negative integers")
    return f"{first_col}{header_row}:{last_col}{header_row + n_rows}"


def check_source_range(*, used_max_row, cache_ref, record_count, expected_rows):
    """Return a list of finding codes (empty = pass). ANY missing input => NOT_EVALUATED finding (fail closed)."""
    f = []
    for name, v in (("used_max_row", used_max_row), ("cache_ref", cache_ref), ("record_count", record_count), ("expected_rows", expected_rows)):
        if v is None:
            f.append(f"NOT_EVALUATED:{name}")
    if f:
        return f
    import re
    m = re.fullmatch(r"([A-Z]+)(\d+):([A-Z]+)(\d+)", cache_ref)
    if not m:
        return ["CACHE_REF_MALFORMED"]
    header_row, end_row = int(m.group(2)), int(m.group(4))
    if used_max_row > end_row:
        f.append(f"ROWS_OUTSIDE_CACHED_RANGE:data_to_row_{used_max_row}_cache_ends_{end_row}")
    if end_row - header_row != record_count:
        f.append(f"RECORDCOUNT_{record_count}_NE_RANGE_ROWS_{end_row - header_row}")
    if record_count != expected_rows:
        f.append(f"RECORDCOUNT_{record_count}_NE_EXPECTED_{expected_rows}")
    if used_max_row - header_row != expected_rows:
        f.append(f"SOURCE_ROWS_{used_max_row - header_row}_NE_EXPECTED_{expected_rows}")
    return f
