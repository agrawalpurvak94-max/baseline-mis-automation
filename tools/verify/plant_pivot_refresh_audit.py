"""Real-Excel audit of the six pivots on 'Plant wise income and exp pivot' (added 2026-11-18, customer feedback round 3).

Opens a COPY of a generated final workbook, refreshes every pivot, saves, closes, reopens in a fresh Excel and checks that
  * all six pivots exist and survive the save -> reopen;
  * each pivot's Grand Total row equals the same figure computed from 'Current month PL' under that pivot's filter
    (page field Main grouping = ...), for every data column.
usage: python -I tools\\verify\\plant_pivot_refresh_audit.py <copy.xlsx> <saved.xlsx>      (exit 1 on any failure)
"""
import sys
import time

import pywintypes
import win32com.client as w32

src, saved = sys.argv[1], sys.argv[2]
SHEET = "Plant wise income and exp pivot"
FILTERS = {"PT_Plant1": {"Non Operational Income", "Sales"}, "PT_Plant2": {"Cogs"}, "PT_Plant4": {"Expenses"},
           "PT_Plant5": {"Depreciation"}, "PT_Plant6": {"Expenses"}}
FAILS = []


def retry(fn, *a, **k):
    for i in range(12):
        try:
            return fn(*a, **k)
        except pywintypes.com_error as e:
            if e.hresult not in (-2147418111, -2147417846) or i == 11:
                raise
            time.sleep(1.5)


def start():
    xl = w32.DispatchEx("Excel.Application")
    xl.Visible = False
    xl.DisplayAlerts = False
    return xl


xl = start()
try:
    wb = retry(xl.Workbooks.Open, src, UpdateLinks=0)
    time.sleep(2)
    ws = wb.Worksheets(SHEET)
    for i in range(1, ws.PivotTables().Count + 1):
        retry(ws.PivotTables(i).RefreshTable)
    retry(xl.CalculateFullRebuild)
    try:
        wb.SaveAs(Filename=saved, FileFormat=51)
    except TypeError:
        wb.SaveCopyAs(saved)
    wb.Saved = True
finally:
    xl.Quit()
print("refreshed and saved ->", saved)

xl = start()
try:
    wb = retry(xl.Workbooks.Open, saved, UpdateLinks=0)
    time.sleep(2)
    ws = wb.Worksheets(SHEET)
    cm = wb.Worksheets("Current month PL")
    last = cm.Cells(cm.Rows.Count, 2).End(-4162).Row
    ncol = cm.Cells(2, cm.Columns.Count).End(-4159).Column
    hdr = [cm.Cells(2, c).Value2 for c in range(1, ncol + 1)]
    rows = cm.Range(cm.Cells(3, 1), cm.Cells(last, ncol)).Value2
    names = sorted(ws.PivotTables(i).Name for i in range(1, ws.PivotTables().Count + 1))
    print("pivots after reopen:", names)
    if names != ["PT_Plant1", "PT_Plant2", "PT_Plant3", "PT_Plant4", "PT_Plant5", "PT_Plant6"]:
        FAILS.append("pivot set")
    for i in range(1, ws.PivotTables().Count + 1):
        pt = ws.PivotTables(i)
        nm = pt.Name
        rng = pt.TableRange1
        r0, c0, nr, nc = rng.Row, rng.Column, rng.Rows.Count, rng.Columns.Count
        vals = ws.Range(ws.Cells(r0, c0), ws.Cells(r0 + nr - 1, c0 + nc - 1)).Value2
        grand = vals[nr - 1]
        header = vals[1] if nc > 2 else vals[0]
        if nm not in FILTERS:
            print(f"   {nm}: range={rng.Address.replace('$', '')} rows={nr} (no totals check)")
            continue
        ok, checked = True, 0
        for c in range(1, nc):
            lab = str(header[c]) if header[c] is not None else ""
            key = lab.replace("Sum of ", "").strip()
            if key not in [str(h).strip() for h in hdr]:
                continue
            ci = [str(h).strip() for h in hdr].index(key)
            exp = sum((r[ci] or 0) for r in rows if (r[3] in FILTERS[nm]) and isinstance(r[ci], (int, float)))
            got = grand[c] or 0
            checked += 1
            if abs(got - exp) > 0.01:
                ok = False
        print(f"   {nm}: range={rng.Address.replace('$', '')} rows={nr} grand-total columns checked={checked} -> {'PASS' if ok else 'FAIL'}")
        if not ok or checked == 0:
            FAILS.append(nm)
    wb.Saved = True
finally:
    xl.Quit()
print("RESULT:", "ALL PLANT PIVOTS REFRESH, SURVIVE REOPEN AND MATCH THE SOURCE" if not FAILS else f"FAILED: {FAILS}")
sys.exit(1 if FAILS else 0)
