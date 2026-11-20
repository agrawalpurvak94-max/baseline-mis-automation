"""Read-out (GETPIVOTDATA / pivot-address SUMIF) lint and value classification.
`classify_readout_value` is a MODEL of observed Excel behaviour (Spike 0 K-4/K-5): an unrendered pivot yields 0 silently; IFERROR masks missing
items. It is not Excel itself -- the live counterparts are the NOT_RUN excel_integration tests."""
import re

ERR_TOKENS = ("#REF!", "#DIV/0!", "#VALUE!", "#N/A", "#NAME?", "#NUM!", "#ERROR!")
MASKERS = ("IFERROR", "IFNA", "ISERROR", "ISNA")


def _split_args(s):
    args, depth, cur, q = [], 0, "", False
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == '"':
            if q and i + 1 < len(s) and s[i + 1] == '"':
                cur += '""'; i += 2; continue
            q = not q; cur += ch
        elif not q and ch == "(":
            depth += 1; cur += ch
        elif not q and ch == ")":
            depth -= 1; cur += ch
        elif not q and ch == "," and depth == 0:
            args.append(cur); cur = ""
        else:
            cur += ch
        i += 1
    args.append(cur)
    return args


def _lit(a):
    a = a.strip()
    if len(a) >= 2 and a[0] == '"' and a[-1] == '"':
        return a[1:-1].replace('""', '"')
    return None


def parse_getpivotdata(formula):
    """-> list of calls: {'data_field': str|None, 'anchor': str, 'pairs': [(field, item)]} (literal args only)."""
    f = formula.lstrip("=")
    out = []
    for m in re.finditer(r"GETPIVOTDATA\(", f, flags=re.I):
        start, depth, q, i = m.end(), 1, False, m.end()
        while i < len(f) and depth:
            ch = f[i]
            if ch == '"':
                q = not q
            elif not q and ch == "(":
                depth += 1
            elif not q and ch == ")":
                depth -= 1
            i += 1
        args = _split_args(f[start:i - 1])
        pairs = [(_lit(args[k]), _lit(args[k + 1])) for k in range(2, len(args) - 1, 2)]
        out.append({"data_field": _lit(args[0]), "anchor": args[1].strip() if len(args) > 1 else None, "pairs": pairs})
    return out


def lint_readout(formula, *, cache_fields, items_by_field, data_field_captions=(), pivot_sheets=()):
    """Findings for one read-out formula. Spacing is significant: 'TBL' != 'TBL  ', 'Domestic' != 'Domestic '."""
    f = []
    u = formula.upper()
    reads_pivot = "GETPIVOTDATA" in u or any(f"'{s.upper()}'!" in u for s in pivot_sheets)
    if reads_pivot and any(re.search(rf"\b{m}\s*\(", u) for m in MASKERS):
        f.append("READOUT_ERROR_MASKED")
    valid_data = set(cache_fields) | set(data_field_captions)
    for call in parse_getpivotdata(formula):
        df = call["data_field"]
        if df is None:
            f.append("GPD_DATA_FIELD_NOT_LITERAL")
        elif df not in valid_data:
            f.append("GPD_DATA_FIELD_BAD_SPACING" if any(df.strip() == v.strip() for v in valid_data) else "GPD_DATA_FIELD_UNKNOWN")
        for fld, item in call["pairs"]:
            if fld is None or item is None:
                f.append("GPD_PAIR_NOT_LITERAL"); continue
            if fld not in cache_fields:
                f.append("GPD_FIELD_BAD_SPACING" if any(fld.strip() == c.strip() for c in cache_fields) else "GPD_FIELD_UNKNOWN"); continue
            items = items_by_field.get(fld)
            if items is not None and item not in items:
                f.append("GPD_ITEM_BAD_SPACING" if any(item.strip() == i.strip() for i in items) else "GPD_ITEM_UNKNOWN")
    return f


def classify_readout_value(value, expected, *, rendered, item_present, tol):
    """Return a state string. PASS requires: no error/sentinel, pivot rendered, item present, value within tol of SQL's expected value.
    A zero is a value that needs proof: unrendered pivot or absent item => FAIL even when expected is also zero."""
    if isinstance(value, str):
        return "FAIL_ERROR" if value.strip() in ERR_TOKENS else "FAIL_SENTINEL_TEXT"
    if value is None or expected is None:
        return "NOT_EVALUATED"
    if rendered is not True:
        return "FAIL_UNRENDERED"
    if item_present is not True:
        return "FAIL_ITEM_ABSENT"
    if value == 0 and expected != 0:
        return "FAIL_ZERO_UNPROVEN"
    return "PASS" if abs(value - expected) <= tol else "FAIL_MISMATCH"
