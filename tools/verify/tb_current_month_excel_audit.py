"""Real Microsoft Excel (COM, pywin32) audit of the `TB Current month ` sheet -- added 2026-11-18.

Protocol: 1 open  2 full recalculation  3 check formulas/values  4 save a copy  5 close
          6 reopen in a FRESH Excel process  7 confirm formats and values persisted.

Checks (all against what EXCEL computed, never the cached values the builder wrote):
  * every GL once, none missing/duplicated versus `RAW TB`
  * G/H/I equal RAW TB by GL; J = G+H-I; L..Z equal RAW TB's unit columns by GL
  * Nature (B) = BS/PL by the settled `gl < 2999999` rule
  * control row 3 (G3:J3) and AA2 equal the column sums; the per-row AA check is listed (not forced to 0)
  * `PL ` and `BS ` amounts (VLOOKUP into column J) equal TB column J for the same GL
  * NO amount cell *renders* as `#####` or in scientific notation (cell .Text is inspected)
  * no Excel error values anywhere in the sheet
  * after save -> reopen: number formats, widths, fonts, fills and values are unchanged

usage:  python -I tools\\verify\\tb_current_month_excel_audit.py <workbook.xlsx> <saved_copy.xlsx>
Pass a COPY; the input is never written back. Exit code 1 on any failure. Manual tool (Excel +
pywin32, not in the Docker image). Only quits the Excel instances it starts -- never kill EXCEL.EXE
globally.
"""
import sys
import time
import win32com.client as w32

src, saved = sys.argv[1], sys.argv[2]


def retry(fn, *a, tries=12, **kw):
    """Excel answers 'Call was rejected by callee' (RPC_E_CALL_REJECTED) while it is busy loading or
    recalculating a large workbook; retry the COM call a few times before giving up."""
    import pywintypes
    for i in range(tries):
        try:
            return fn(*a, **kw)
        except pywintypes.com_error as e:
            if e.hresult not in (-2147418111, -2147417846) or i == tries - 1:
                raise
            time.sleep(1.5)

SHEET = 'TB Current month '
FAILS = []


def check(ok, label, detail=''):
    print(f"   {'PASS' if ok else 'FAIL'}  {label}" + (f"  [{detail}]" if detail else ''))
    if not ok:
        FAILS.append(label)


def start():
    xl = w32.DispatchEx('Excel.Application')
    xl.Visible = False
    xl.DisplayAlerts = False
    return xl


def block(ws, r1, r2, c1, c2):
    v = ws.Range(ws.Cells(r1, c1), ws.Cells(r2, c2)).Value2
    return [list(r) for r in v] if isinstance(v, tuple) else [[v]]


def is_err(v):
    return isinstance(v, int) and v <= -2146826200


def snapshot_formats(ws):
    return {
        'G6.nf': ws.Range('G6').NumberFormat, 'L7.nf': ws.Range('L7').NumberFormat,
        'AA7.nf': ws.Range('AA7').NumberFormat,
        'widthG': round(ws.Columns(7).ColumnWidth, 2), 'widthJ': round(ws.Columns(10).ColumnWidth, 2),
        'widthAA': round(ws.Columns(27).ColumnWidth, 2),
        'font': (ws.Range('D6').Font.Name, ws.Range('D6').Font.Size),
        'hdrfill': ws.Range('D5').Interior.Color, 'bodyfill': ws.Range('D6').Interior.Color,
        'ctlfill': ws.Range('G3').Interior.Color, 'hdrh': ws.Rows(5).RowHeight,
    }


# ------------------------------------------------------------------ steps 1-5
xl = start()
try:
    wb = retry(xl.Workbooks.Open, src, UpdateLinks=0)
    time.sleep(2)
    print('--- step1/2: opened, full recalculation')
    t = time.time()
    retry(xl.CalculateFullRebuild)
    print(f'   recalculated in {time.time()-t:.1f}s')
    ws = wb.Worksheets(SHEET)
    last = ws.Cells(ws.Rows.Count, 4).End(-4162).Row
    ncol = 27
    T = block(ws, 6, last, 1, ncol)
    raw = wb.Worksheets('RAW TB')
    rlast = raw.Cells(raw.Rows.Count, 4).End(-4162).Row
    R = block(raw, 6, rlast, 1, 28)
    rawby = {}
    for r in R:
        if r[3] is not None:
            rawby[int(r[3])] = r
    print('--- step3: values and formulas as computed by Excel')
    gls = [int(r[3]) for r in T]
    check(len(gls) == len(set(gls)), 'no duplicate GL rows', f'{len(gls)} rows')
    check(set(gls) == set(rawby), 'every RAW TB GL present, none extra', f'{len(rawby)} RAW TB GLs')
    bad_gh = bad_j = bad_u = bad_n = 0
    errs = 0
    for r in T:
        gl = int(r[3]); rw = rawby.get(gl)
        if rw is None:
            continue
        g, h, i, j = r[6], r[7], r[8], r[9]
        if any(abs((a or 0) - (rw[k] or 0)) > 0.005 for a, k in ((g, 6), (h, 7), (i, 8))):
            bad_gh += 1
        if abs((j or 0) - ((g or 0) + (h or 0) - (i or 0))) > 0.005:
            bad_j += 1
        for u in range(15):
            if abs((r[11 + u] or 0) - (rw[13 + u] or 0)) > 0.005:
                bad_u += 1
                break
        if r[1] != ('BS' if gl < 2999999 else 'PL'):
            bad_n += 1
        errs += sum(1 for c in r if is_err(c))
    check(bad_gh == 0, 'G/H/I equal RAW TB for every GL', f'{bad_gh} mismatches')
    check(bad_j == 0, 'J = G + H - I on every row', f'{bad_j} mismatches')
    check(bad_u == 0, 'L..Z equal RAW TB unit columns for every GL', f'{bad_u} rows differ')
    check(bad_n == 0, 'Nature (B) follows gl < 2999999 -> BS else PL', f'{bad_n} mismatches')
    check(errs == 0, 'no Excel error values in the data block', f'{errs} errors')
    sg = sum((r[6] or 0) for r in T); sh = sum((r[7] or 0) for r in T); si = sum((r[8] or 0) for r in T); sj = sum((r[9] or 0) for r in T)
    c3 = block(ws, 3, 3, 7, 10)[0]
    check(all(abs(a - b) < 0.01 for a, b in zip(c3, (sg, sh, si, sj))), 'control row 3 (G3:J3) equals the column sums',
          f'G3:J3={[round(x,2) for x in c3]}')
    aa = [r[26] for r in T]
    aa2 = block(ws, 2, 2, 27, 27)[0][0]
    check(abs(aa2 - sum(aa)) < 0.01, 'AA2 equals the sum of the per-row AA check', f'AA2={aa2:,.2f}')
    nz = [(int(r[3]), round(r[26], 2)) for r in T if abs(r[26] or 0) > 0.01]
    print(f'   INFO  per-row unit-split check is non-zero on {len(nz)} rows (a data observation, not forced to 0): {nz[:5]}')
    check(abs(sj) < 0.01 and abs(sh - si) < 0.01, 'trial balance nets to zero (Debit = Credit, sum of J = 0)',
          f'debit={sh:,.2f} credit={si:,.2f} J={sj:,.4f}')

    # rendered text: the real "#####" / scientific-notation symptom
    hashes = sci = 0
    for ci in list(range(7, 11)) + list(range(12, 28)):
        for ri in range(6, last + 1):
            txt = ws.Cells(ri, ci).Text
            if txt.startswith('#'):
                hashes += 1
            if 'E+' in txt or 'E-' in txt:
                sci += 1
    for ci in range(7, 11):
        for ri in (3,):
            if ws.Cells(ri, ci).Text.startswith('#'):
                hashes += 1
    check(hashes == 0, 'no amount cell renders as #####', f'{hashes} cells')
    check(sci == 0, 'no amount cell renders in scientific notation', f'{sci} cells')

    # PL / BS chain: their VLOOKUPs hit this sheet's column J
    tbj = {int(r[3]): r[9] for r in T}
    for nm, col in (('PL ', 6), ('BS ', 8)):
        if nm in [s.Name for s in wb.Worksheets]:
            w2 = wb.Worksheets(nm); l2 = w2.Cells(w2.Rows.Count, 2).End(-4162).Row
            if nm == 'BS ':      # customer layout (2026-11-18): one column per month; the LAST one is the current month's live VLOOKUP
                col = w2.Cells(5, w2.Columns.Count).End(-4159).Column
            B = block(w2, 6, l2, 1, max(col, 8))
            bad = sum(1 for r in B if abs((r[col - 1] or 0) - tbj.get(int(r[1]), 0)) > 0.005)
            check(bad == 0, f"'{nm}' amounts equal TB Current month column J by GL", f'{bad} mismatches of {len(B)}')
    fmt1 = snapshot_formats(ws)
    print('   formats before save:', fmt1)
    try:
        wb.SaveAs(Filename=saved, FileFormat=51)
    except TypeError:            # win32com dynamic dispatch sometimes resolves SaveAs as a property on larger books
        wb.SaveCopyAs(saved)
    wb.Saved = True
    print('--- step4: saved ->', saved)
finally:
    xl.Quit()
print('--- step5: closed')

# ------------------------------------------------------------------ steps 6-7
xl = start()
try:
    wb = retry(xl.Workbooks.Open, saved, UpdateLinks=0)
    time.sleep(2)
    print('--- step6/7: reopened in a fresh Excel process')
    ws = wb.Worksheets(SHEET)
    fmt2 = snapshot_formats(ws)
    check(fmt1 == fmt2, 'number formats, widths, font, fills and header height persist after save/reopen')
    if fmt1 != fmt2:
        print('   before:', fmt1, '\n   after: ', fmt2)
    last = ws.Cells(ws.Rows.Count, 4).End(-4162).Row
    T2 = block(ws, 6, last, 1, 27)
    check(all(abs((a[9] or 0) - (b[9] or 0)) < 1e-6 for a, b in zip(T, T2)), 'column J values unchanged after reopen')
    h2 = sum(1 for ci in list(range(7, 11)) + list(range(12, 28)) for ri in range(6, last + 1) if ws.Cells(ri, ci).Text.startswith('#'))
    check(h2 == 0, 'still no ##### after reopen', f'{h2} cells')
    wb.Saved = True
finally:
    xl.Quit()
print('RESULT:', 'ALL CHECKS PASSED' if not FAILS else f'{len(FAILS)} CHECK(S) FAILED: {FAILS}')
sys.exit(1 if FAILS else 0)
