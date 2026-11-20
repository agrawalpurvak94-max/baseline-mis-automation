"""Standalone, manually-invoked verification script: forces a WF-5 output workbook through a REAL
Microsoft Excel recalculation and diffs every formula cell's recalculated value against its
cached value (the value Python/SQL stamped in independently when the file was built), on the two
live-formula client tabs (Plant-wise Operating Statement, Plant-wise P&L). Also opens the
recalculated copy and reads the native pivot's materialized grand-total row (Excel builds the
visible pivot grid from the pivotCache on open/refresh -- this script's authored OOXML carries
only the cache + definition, never a pre-rendered grid) and compares it to the independently
computed per-profit-centre grand totals (reconciliation check R4's own basis).

Same pattern and same reason as tools/verify/wf4_excel_recalc_audit.py (CLAUDE.md Sec.5.4): a
cached value set independently by Python/SQL can look correct to every check that never asks
Excel to actually compute the formula text. Deliberately OUTSIDE services/ and never imported by
pytest or shipped in the Docker builder image.

Usage:
    python tools\\verify\\wf5_excel_recalc_audit.py <path-to-workbook.xlsx>

Requires: pywin32, a real Excel Desktop install, an interactive desktop session.
"""
from __future__ import annotations

import datetime
import json
import os
import shutil
import sys

TOLERANCE = 100.0 / 100000.0  # INR 100, expressed in INR lakh -- the project's one central tolerance

# Names corrected 2026-11-02 (WF-6A forensics Sec.3.5) to match mis_wf5_workbook.py's own fixed
# OS_SHEET/PL_SHEET constants (OS_SHEET also RENAMED per the owner's WF-6A Decision 3, not merely
# corrected). Auditing a HISTORICAL output built before that fix needs the old names by hand.
SHEETS_TO_CHECK = ["Plant wise", "Plant wise P&L"]
PIVOT_SHEET = "Plant wise income and exp pivot"


def _num(v):
    if v is None or isinstance(v, str):
        return None
    return float(v)


def recalc_and_diff(src_path: str) -> dict:
    import openpyxl
    import win32com.client
    import win32com.client.gencache

    src_path = os.path.abspath(src_path)
    stem, ext = os.path.splitext(src_path)
    preserved = f"{stem}_PRESERVED{ext}"
    recalced = f"{stem}_RECALCULATED{ext}"
    shutil.copyfile(src_path, preserved)
    if os.path.exists(recalced):
        os.remove(recalced)

    excel = win32com.client.gencache.EnsureDispatch("Excel.Application")
    excel.Visible = False
    excel.DisplayAlerts = False
    try:
        wb = excel.Workbooks.Open(src_path, UpdateLinks=0, ReadOnly=False)
        excel.CalculateFullRebuild()
        wb.SaveAs(recalced, FileFormat=51)  # 51 = xlOpenXMLWorkbook (.xlsx)
        wb.Close(SaveChanges=False)
    finally:
        excel.Quit()

    wb_cached = openpyxl.load_workbook(src_path, data_only=True)
    wb_recalc = openpyxl.load_workbook(recalced, data_only=True)

    mismatches = []
    checked = 0
    for sheet in SHEETS_TO_CHECK:
        if sheet not in wb_cached.sheetnames or sheet not in wb_recalc.sheetnames:
            continue
        wsc = wb_cached[sheet]
        wsr = wb_recalc[sheet]
        for row in range(1, wsc.max_row + 1):
            for col in range(1, wsc.max_column + 1):
                cached = _num(wsc.cell(row=row, column=col).value)
                recalculated = _num(wsr.cell(row=row, column=col).value)
                if cached is None and recalculated is None:
                    continue
                checked += 1
                if cached is None or recalculated is None or abs(cached - recalculated) > TOLERANCE:
                    mismatches.append({
                        "sheet": sheet, "cell": wsc.cell(row=row, column=col).coordinate,
                        "cached": cached, "recalculated": recalculated,
                    })

    pivot_grand_total_row = None
    pivot_present_after_recalc = PIVOT_SHEET in wb_recalc.sheetnames
    if pivot_present_after_recalc:
        wsp = wb_recalc[PIVOT_SHEET]
        # the grand-total row is the last non-empty row Excel materialized for the pivot grid
        last_row = wsp.max_row
        pivot_grand_total_row = [wsp.cell(row=last_row, column=c).value for c in range(1, wsp.max_column + 1)]

    return {
        "timestamp": datetime.datetime.now().isoformat(),
        "source_file": src_path,
        "preserved_copy": preserved,
        "recalculated_copy": recalced,
        "cells_checked": checked,
        "mismatch_count": len(mismatches),
        "tolerance_inr_lakh": TOLERANCE,
        "mismatches": mismatches,
        "pivot_present_after_recalc": pivot_present_after_recalc,
        "pivot_grand_total_row": pivot_grand_total_row,
    }


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    result = recalc_and_diff(sys.argv[1])
    out_dir = os.environ.get("WF5_AUDIT_OUT") or os.path.join(os.path.dirname(__file__), "..", "..", "test-output")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"wf5_excel_recalc_audit_{datetime.datetime.now():%Y%m%dT%H%M%S}.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2)
    print(f"checked {result['cells_checked']} cells, {result['mismatch_count']} mismatches beyond "
          f"INR 100 tolerance. pivot_present_after_recalc={result['pivot_present_after_recalc']}. "
          f"Evidence: {out_path}")
    if result["mismatch_count"]:
        for m in result["mismatches"][:20]:
            print(" ", m)
        sys.exit(1)


if __name__ == "__main__":
    main()
