"""Standalone, manually-invoked verification script: forces a WF-6A `TB Current month ` candidate
workbook through a REAL Microsoft Excel recalculation and diffs every formula cell's recalculated
value against its cached value (the value Python/SQL stamped in independently when the file was
built). Same pattern, same reason, as tools/verify/wf4_excel_recalc_audit.py /
wf5_excel_recalc_audit.py (CLAUDE.md Sec.5.4): a cached value set independently by Python/SQL can
look correct to every check that never asks Excel to actually compute the formula text -- this is
this tab's OWN first-time-build round of exactly that discipline (docs/migration/
mis-workbook-builder-inventory.md Sec.2.3's own standing lesson for every new tab).

Usage:
    python tools\\verify\\wf6a_tb_current_month_excel_recalc_audit.py <path-to-workbook.xlsx>

Requires: pywin32, a real Excel Desktop install, an interactive desktop session. Deliberately
OUTSIDE services/ and never imported by pytest or shipped in the Docker builder image.
"""
from __future__ import annotations

import datetime
import json
import os
import shutil
import sys

TOLERANCE = 100.0 / 100000.0  # INR 100, expressed in INR lakh -- the project's one central tolerance

SHEETS_TO_CHECK = ["TB Current month ", "RAW TB"]


def _num(v):
    if v is None or isinstance(v, str):
        return None
    return float(v)


def recalc_and_diff(src_path: str, sheets: list[str] | None = None) -> dict:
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
    error_tokens = []
    toks = ("#REF!", "#DIV/0!", "#VALUE!", "#N/A", "#NAME?", "#NUM!", "#NULL!")
    checked = 0
    for sheet in (sheets or SHEETS_TO_CHECK):
        if sheet not in wb_cached.sheetnames or sheet not in wb_recalc.sheetnames:
            continue
        wsc = wb_cached[sheet]
        wsr = wb_recalc[sheet]
        for row in range(1, wsc.max_row + 1):
            for col in range(1, wsc.max_column + 1):
                rv = wsr.cell(row=row, column=col).value
                if isinstance(rv, str):
                    for t in toks:
                        if t in rv:
                            error_tokens.append({"sheet": sheet, "cell": wsr.cell(row=row, column=col).coordinate, "value": rv})
                cached = _num(wsc.cell(row=row, column=col).value)
                recalculated = _num(rv)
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
        "error_token_count": len(error_tokens),
        "error_tokens": error_tokens[:50],
    }


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    sheets = sys.argv[2:] or None
    result = recalc_and_diff(sys.argv[1], sheets)
    out_dir = os.environ.get("WF6A_AUDIT_OUT") or os.path.join(os.path.dirname(__file__), "..", "..", "test-output")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"wf6a_tbcm_excel_recalc_audit_{datetime.datetime.now():%Y%m%dT%H%M%S}.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2)
    print(f"checked {result['cells_checked']} cells, {result['mismatch_count']} mismatches beyond "
          f"INR 100 tolerance, {result['error_token_count']} error tokens. Evidence: {out_path}")
    if result["mismatch_count"] or result["error_token_count"]:
        for m in result["mismatches"][:20]:
            print(" MISMATCH", m)
        for e in result["error_tokens"][:20]:
            print(" ERROR", e)
        sys.exit(1)


if __name__ == "__main__":
    main()
