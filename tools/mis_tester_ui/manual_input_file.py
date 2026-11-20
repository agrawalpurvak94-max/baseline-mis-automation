"""Reads the completed 'Manual Entries' tab of a workbook the client sends back with a RAW TB (2026-11-20).

The tab is read by HEADER NAME and by INPUT KEY, never by cell address, so Finance can add a comment or move a column without breaking
it. Nothing here calculates anything: it checks the file and hands the values to SQL (mis.usp_manual_input_load), which validates them
again and stores them as one immutable input set for the reporting period.

Pure file logic: no database, no network. Covered by tests/test_mis_manual_input_file.py.
"""
from __future__ import annotations

import hashlib
import io
import re

from openpyxl import load_workbook

SHEET = "Manual Entries"
KEY_HEADER = "Input key"
AMOUNT_HEADER = "Amount"
PERIOD_RE = re.compile(r"Reporting period:\s*(\d{4}-(0[1-9]|1[0-2]))")
# Must equal the builder's REQUIRED set (services/mis_workbook_builder/mis_wf6a_manual_entries.py LABELS). Pinned by a test.
REQUIRED_KEYS = frozenset({
    "manpower_reclass_lakh", "sales_promotion_ic_lakh", "intercompany_sales_usd_lakh", "meiji_sales_lakh",
    "adj_ay13_lakh", "adj_ay22_lakh", "adj_ay27_residual_lakh", "adj_ay33_lakh", "other_income_gl_adj_lakh",
})
OPTIONAL_PREFIXES = ("cogs_rmpm:", "cogs_other:", "japan:", "exports_realloc:")


def _key_ok(k: str) -> bool:
    return k in REQUIRED_KEYS or k.startswith(OPTIONAL_PREFIXES)


def parse(b: bytes, expected_period: str) -> dict:
    """-> {"ok", "errors", "warnings", "values": [{"key", "amount", "cell"}], "period", "sha256", "bytes"}.
    `expected_period` is the run's YYYY-MM; a workbook for another month is refused."""
    out = {"ok": False, "errors": [], "warnings": [], "values": [], "period": None,
           "sha256": hashlib.sha256(b).hexdigest(), "bytes": len(b)}
    try:
        wb = load_workbook(io.BytesIO(b), read_only=True, data_only=True)
    except Exception as e:  # noqa: BLE001
        out["errors"].append(f"Manual Entries file: it could not be opened as an Excel workbook ({type(e).__name__}).")
        return out
    if SHEET not in wb.sheetnames:
        out["errors"].append(f"Manual Entries file: there is no '{SHEET}' tab. Use the workbook produced by this engine and fill its Manual Entries tab.")
        wb.close()
        return out
    ws = wb[SHEET]
    rows = list(ws.iter_rows(values_only=True))
    wb.close()

    # reporting period, from the note line the engine writes at the top of the tab
    for r in rows[:4]:
        for cell in r:
            m = PERIOD_RE.search(str(cell)) if cell is not None else None
            if m:
                out["period"] = m.group(1)
                break
        if out["period"]:
            break
    if not out["period"]:
        out["errors"].append("Manual Entries file: the 'Reporting period: YYYY-MM' line is missing from the tab.")
    elif out["period"] != expected_period:
        out["errors"].append(f"Manual Entries file is for {out['period']}, but this run is for {expected_period}. "
                             f"Upload the file for {expected_period}.")

    # header row: the row that carries both headers, found by text
    hdr_idx = key_col = amt_col = None
    for i, r in enumerate(rows):
        texts = [str(c).strip() if c is not None else "" for c in r]
        if KEY_HEADER in texts and AMOUNT_HEADER in texts:
            hdr_idx, key_col, amt_col = i, texts.index(KEY_HEADER), texts.index(AMOUNT_HEADER)
            break
    if hdr_idx is None:
        out["errors"].append(f"Manual Entries file: the tab has no '{KEY_HEADER}' and '{AMOUNT_HEADER}' header row. "
                             "Use a workbook produced by this engine version.")
        return out

    seen: dict[str, str] = {}
    for i in range(hdr_idx + 1, len(rows)):
        r = rows[i]
        key = str(r[key_col]).strip() if key_col < len(r) and r[key_col] is not None else ""
        if not key:
            continue
        cell = f"{_col_letter(amt_col)}{i + 1}"
        raw = r[amt_col] if amt_col < len(r) else None
        if raw is None or (isinstance(raw, str) and raw.strip() == ""):
            amount = None
        elif isinstance(raw, bool):
            out["errors"].append(f"{cell} ({key}): the amount must be a number, not a true/false value.")
            continue
        elif isinstance(raw, (int, float)):
            amount = float(raw)
        else:
            out["errors"].append(f"{cell} ({key}): '{raw}' is not a number. Type the amount as a number (no text, no units).")
            continue
        if not _key_ok(key):
            out["errors"].append(f"{cell}: unknown input key '{key}'. Do not edit the 'Input key' column.")
            continue
        if key in seen:
            out["errors"].append(f"{cell}: input key '{key}' appears more than once (also at {seen[key]}).")
            continue
        seen[key] = cell
        out["values"].append({"key": key, "amount": amount, "cell": cell})

    missing = sorted(k for k in REQUIRED_KEYS if k not in seen)
    if missing:
        out["errors"].append("Manual Entries file: these required inputs are missing from the tab: " + ", ".join(missing) + ".")
    blank_required = sorted(v["key"] for v in out["values"] if v["key"] in REQUIRED_KEYS and v["amount"] is None)
    if blank_required:
        out["errors"].append("These required inputs are blank - type 0 if there is none: " + ", ".join(blank_required) + ".")
    optional_blank = [v["key"] for v in out["values"] if v["key"].startswith(OPTIONAL_PREFIXES) and v["amount"] is None]
    if optional_blank:
        out["warnings"].append(f"{len(optional_blank)} optional input(s) are blank (shown as N/A on the plant sheets).")

    out["ok"] = not out["errors"]
    return out


def _col_letter(i0: int) -> str:
    n, s = i0 + 1, ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s
