"""Pivot-vs-contract checks and the acceptance decision. Freshness is NECESSARY but NEVER SUFFICIENT (Spike 0 K-3)."""


def check_pivot(facts, contract):
    """facts: one pivot dict as recorded from Excel (name, sheet, range1, range2, source, cache_record_count, data_fields, row_fields,
    col_fields, page_fields). contract: expected values. Returns a list of finding codes (empty = pass)."""
    f = []
    if not facts:
        return ["NOT_EVALUATED:pivot_facts"]
    if not contract:
        return ["NOT_EVALUATED:pivot_contract"]
    if facts.get("sheet") != contract.get("sheet"):
        f.append(f"PIVOT_SHEET_{facts.get('sheet')!r}_NE_{contract.get('sheet')!r}")
    for key, code in (("row_fields", "ROW_FIELDS"), ("data_fields", "DATA_FIELDS"), ("page_fields", "PAGE_FIELDS"), ("col_fields", "COL_FIELDS")):
        if key in contract and list(facts.get(key) or []) != list(contract[key]):
            missing = [x for x in contract[key] if x not in (facts.get(key) or [])]
            f.append(f"PIVOT_{code}_MISMATCH" + (f":missing={missing}" if missing else ""))
    if "source" in contract and facts.get("source") != contract["source"]:
        f.append("PIVOT_SOURCE_MISMATCH")
    if "record_count" in contract and facts.get("cache_record_count") != contract["record_count"]:
        f.append("PIVOT_RECORDCOUNT_MISMATCH")
    for key in ("range1", "range2"):
        if key in contract and facts.get(key) != contract[key]:
            f.append(f"PIVOT_FOOTPRINT_{key.upper()}_MISMATCH:{facts.get(key)}_NE_{contract[key]}")
    return f


def decide(*, freshness_ok, pivot_findings, readout_findings, reconciliation_ok, controls_state):
    """ACCEPT only if every ingredient is explicitly good. None/unknown anywhere => REJECT (fail closed). Returns (decision, reasons)."""
    reasons = []
    if freshness_ok is not True:
        reasons.append("FRESHNESS_NOT_PROVEN" if freshness_ok is None else "FRESHNESS_FAILED")
    if pivot_findings is None or pivot_findings:
        reasons.append("PIVOT_CHECKS_FAILED_OR_MISSING")
    if readout_findings is None or readout_findings:
        reasons.append("READOUT_CHECKS_FAILED_OR_MISSING")
    if reconciliation_ok is not True:
        reasons.append("RECONCILIATION_NOT_PROVEN")
    if controls_state != "PASS":
        reasons.append(f"CONTROLS_{controls_state}")
    return ("ACCEPT" if not reasons else "REJECT"), reasons
