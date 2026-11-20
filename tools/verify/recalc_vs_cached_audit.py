"""Excel recalculation vs the cached (python-twin) values for PL INR / PL USD. usage: stm_excel_check.py <xlsx>"""
import sys, time
import openpyxl, pywintypes
import win32com.client as w32

path = sys.argv[1]
SHEETS = sys.argv[2:] or ['PL INR ', 'PL USD']


def retry(fn, *a, **k):
    for i in range(12):
        try:
            return fn(*a, **k)
        except pywintypes.com_error as e:
            if e.hresult not in (-2147418111, -2147417846) or i == 11:
                raise
            time.sleep(1.5)


cached = openpyxl.load_workbook(path, data_only=True)
xl = w32.DispatchEx('Excel.Application'); xl.Visible = False; xl.DisplayAlerts = False
try:
    wb = retry(xl.Workbooks.Open, path, UpdateLinks=0); time.sleep(2)
    retry(xl.CalculateFullRebuild)
    for nm in SHEETS:
        if nm not in [s.Name for s in wb.Worksheets]:
            print(nm, 'MISSING'); continue
        ws = wb.Worksheets(nm); cw = cached[nm]
        rng = ws.Range(ws.Cells(1, 1), ws.Cells(150, 70))
        vals = rng.Value2
        bad, errs, hashes, na, nnum, shown = [], [], 0, 0, 0, 0
        for r in range(1, 151):
            for c in range(1, 71):
                v = vals[r - 1][c - 1]
                cv = cw.cell(r, c).value
                if isinstance(v, int) and v <= -2146826200:
                    errs.append((ws.Cells(r, c).Address, v)); continue
                if v == 'N/A':
                    na += 1
                if isinstance(v, (int, float)):
                    nnum += 1
                    if isinstance(cv, (int, float)):
                        if abs(v - cv) > 0.001 + 1e-6 * abs(cv):
                            bad.append((ws.Cells(r, c).Address, round(v, 4), round(cv, 4)))
                    elif cv is not None and cv != '':
                        bad.append((ws.Cells(r, c).Address, round(v, 4), cv))
                    t = ws.Cells(r, c).Text
                    if t.startswith('#'):
                        hashes += 1
                elif isinstance(v, str) and isinstance(cv, (int, float)):
                    bad.append((ws.Cells(r, c).Address, v, cv))
        print(f"{nm!r}: numeric cells {nnum} | 'N/A' {na} | Excel errors {len(errs)} | ##### {hashes} | recalc != cached {len(bad)}")
        for e in errs[:6]: print('   ERR', e)
        for b in bad[:12]: print('   DIFF', b)
    wb.Saved = True
finally:
    xl.Quit()
