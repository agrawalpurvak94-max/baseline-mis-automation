"""Standalone, manually-invoked verification script: forces a WF-4 output workbook through a REAL
Microsoft Excel recalculation and diffs every formula cell's recalculated value against its
cached value (the value Python/SQL stamped in independently when the file was built).

This is deliberately OUTSIDE services/ and is never imported by pytest or shipped in the Docker
builder image -- tests/test_isolation_and_determinism.py's FORBIDDEN_IMPORTS rule keeps
win32com/comtypes out of the tracked package on purpose (the production container has no Office
and never will). Every prior WF-4 defect (pivot-cache XML, missing lakh division, missing sheet
qualifier) looked correct to every check that only ever re-read a cached value; this script is the
first thing in this project's history that actually asks Excel to compute the number itself.

Usage:
    python tools\\verify\\wf4_excel_recalc_audit.py <path-to-workbook.xlsx>

Requires: pywin32 (`pip install pywin32`), a real Excel Desktop install, and an interactive
desktop session (Excel COM automation does not work headless/over SSH without one).
"""
from __future__ import annotations

import datetime
import json
import os
import shutil
import sys

TOLERANCE = 100.0 / 100000.0  # INR 100, expressed in INR lakh -- the project's one central tolerance

# Names corrected 2026-11-02 (WF-6A forensics Sec.3.2/3.3) to match mis_wf4_workbook.py's own
# fixed CMPL_SHEET/PLINR_SHEET constants. Auditing a HISTORICAL output built before that fix
# (e.g. MIS_WF4_REPORT_849f894fe5a5.xlsx) needs the old names passed by hand instead.
SHEETS_TO_CHECK = ["PL INR ", "Current month PL"]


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

    # gencache.EnsureDispatch (early-bound, generates wrapper classes from Excel's own type
    # library), NOT DispatchEx (late/dynamic binding) -- dynamic dispatch against this Excel
    # install intermittently confuses method vs. property resolution for SaveAs/SaveCopyAs/Close
    # ("Unable to get the SaveAs property of the Workbook class"), found live while building this
    # script; early binding does not have that failure mode.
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

    return {
        "timestamp": datetime.datetime.now().isoformat(),
        "source_file": src_path,
        "preserved_copy": preserved,
        "recalculated_copy": recalced,
        "cells_checked": checked,
        "mismatch_count": len(mismatches),
        "tolerance_inr_lakh": TOLERANCE,
        "mismatches": mismatches,
    }


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    result = recalc_and_diff(sys.argv[1])
    out_dir = os.environ.get("WF4_AUDIT_OUT") or os.path.join(os.path.dirname(__file__), "..", "..", "test-output")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"wf4_excel_recalc_audit_{datetime.datetime.now():%Y%m%dT%H%M%S}.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2)
    print(f"checked {result['cells_checked']} cells, {result['mismatch_count']} mismatches beyond "
          f"INR 100 tolerance. Evidence: {out_path}")
    if result["mismatch_count"]:
        for m in result["mismatches"][:20]:
            print(" ", m)
        sys.exit(1)


if __name__ == "__main__":
    main()
