"""Seed the Manual Entries input sets from the CLIENT's own monthly workbooks (one-off, 2026-11-20).

The engine does not take manual values as an upload: a run carries the previous month's values forward and the customer types this
month's figures into the generated workbook's `Manual Entries` tab. That leaves the first months with nothing to carry forward, so the
fiscal year is seeded once from the client's own files - the same figures they already report.

Each month is read from the client's `PL INR ` / `Mapping ` cells (see CELLS below), checked against what the engine expects, and stored
as one immutable input set with origin SEEDED. Re-running is safe: a period that already has a set is skipped, not duplicated.

usage:  python -I tools/seed_manual_inputs.py [--apply] [YYYY-MM ...]
        (no --apply = show what would be stored and change nothing)
"""
from __future__ import annotations

import getpass
import json
import os
import sys
import zipfile
from xml.etree import ElementTree as ET

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "tools", "mis_tester_ui"))
sys.path.insert(0, os.path.join(REPO, "services", "mis_workbook_builder"))

M = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS = {"m": M}
CLIENT_DIR = os.environ.get("MIS_CLIENT_WORKBOOK_DIR", "")      # the folder that holds the client's monthly MIS workbooks (never modified)
FILES = {
    "2026-04": "Medreich India - April 26 V2.xlsx",
    "2026-05": "Medreich India - May 26 - V2.xlsx",
    "2026-06": "Medreich India - June 26.xlsx",
    "2026-07": "Medreich India - July 26 V2.xlsx",
    "2026-08": "Medreich India - August 26.xlsx",
    "2026-09": "Medreich India - September 26.xlsx",
}
# input_key -> (sheet, cell). The three reclass blocks are the client's own AW12/AW20/AW25 blocks (April 26 V2).
CELLS = {
    "manpower_reclass_lakh":      ("Mapping ", "B29"),
    "sales_promotion_ic_lakh":    ("PL INR ", "AT49"),
    "intercompany_sales_usd_lakh": ("PL INR ", "AT8"),
    "meiji_sales_lakh":           ("PL INR ", "AT9"),
    "adj_ay13_lakh":              ("PL INR ", "AX13"),   # EPCG depreciation reclass
    "adj_ay22_lakh":              ("PL INR ", "AX22"),   # asset-sale profit
    "adj_ay27_residual_lakh":     ("PL INR ", "AX27"),   # asset-sale loss / disposal
    "adj_ay33_lakh":              ("PL INR ", "AX33"),   # unlabelled in the client sheet; blank -> 0
    "other_income_gl_adj_lakh":   ("PL INR ", "AT71"),
}
BLANK_IS_ZERO = {"adj_ay22_lakh", "adj_ay33_lakh", "other_income_gl_adj_lakh"}


def _sheet_parts(z):
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
    return {s.get("name"): "xl/" + rels[s.get("{%s}id" % R)].lstrip("/").replace("xl/", "") for s in wb.find("m:sheets", NS)}


def read_month(path: str) -> dict:
    """-> {input_key: float}. Cached values only; the client's files are never modified."""
    z = zipfile.ZipFile(path)
    parts = _sheet_parts(z)
    wanted: dict = {}
    for key, (sheet, cell) in CELLS.items():
        wanted.setdefault(sheet, {})[cell] = key
    out: dict = {}
    for sheet, cells in wanted.items():
        if sheet not in parts:
            raise SystemExit(f"{os.path.basename(path)}: no '{sheet}' sheet")
        root = ET.fromstring(z.read(parts[sheet]))
        found = {}
        for c in root.iter("{%s}c" % M):
            if c.get("r") in cells:
                v = c.find("m:v", NS)
                found[c.get("r")] = None if v is None or v.text is None else float(v.text)
        for cell, key in cells.items():
            val = found.get(cell)
            if val is None:
                if key in BLANK_IS_ZERO:
                    val = 0.0
                else:
                    raise SystemExit(f"{os.path.basename(path)}: {sheet}!{cell} ({key}) is blank and is a required input - stopping")
            out[key] = round(val, 6)
    z.close()
    return out


def main(argv):
    apply = "--apply" in argv
    periods = [a for a in argv if a not in ("--apply",)] or sorted(FILES)
    import pipeline
    import mis_wf6a_manual_entries as me
    missing = set(me.LABELS) - set(CELLS)
    if missing:
        raise SystemExit(f"these required inputs have no client cell mapped: {sorted(missing)}")
    if not CLIENT_DIR or not os.path.isdir(CLIENT_DIR):
        raise SystemExit("Set MIS_CLIENT_WORKBOOK_DIR to the folder that holds the client's monthly MIS workbooks.")

    conn = pipeline._sql_conn()
    try:
        cur = conn.cursor()
        for period in periods:
            if period not in FILES:
                print(f"{period}: no client workbook listed - skipped")
                continue
            path = os.path.join(CLIENT_DIR, FILES[period])
            vals = read_month(path)
            have = cur.execute("SELECT TOP (1) set_id, origin FROM ctl.manual_input_set WHERE reporting_period = ? ORDER BY set_id DESC",
                               (period,)).fetchone()
            state = f"already has set {have[0]} ({have[1]})" if have else "no set yet"
            print(f"{period}  {FILES[period]:38} {state}")
            for k in sorted(vals):
                print(f"      {k:30} {vals[k]:>16,.4f}")
            if not apply:
                continue
            if have:
                print("      -> skipped (a period's set is never replaced; use the revision flow)")
                continue
            payload = json.dumps([{"key": k, "amount": v} for k, v in vals.items()])
            cur.execute("EXEC mis.usp_manual_input_load @reporting_period=?, @source_file=?, @source_sha256=?, @loaded_by=?, "
                        "@identity_basis=?, @values=?, @origin=?",
                        (period, FILES[period], pipeline.sha256(open(path, "rb").read()), getpass.getuser() or "unknown",
                         "SEEDED from the client's own workbook", payload, "SEEDED"))
            new = cur.fetchone()
            conn.commit()   # an accepted set is immutable (trigger 50960): everything it records is set by the INSERT itself
            print(f"      -> stored as input set {new[0]}")
        if not apply:
            print("\n(dry run - nothing was written. Re-run with --apply to store these sets.)")
    finally:
        conn.close()


if __name__ == "__main__":
    main(sys.argv[1:])
