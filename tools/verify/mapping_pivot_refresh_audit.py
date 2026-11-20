"""Real Microsoft Excel (COM, pywin32) audit of the `Mapping ` PivotTables -- added 2026-11-18.

Acceptance protocol (customer-feedback reconciliation, Mapping section):
  1 open   2 RefreshAll   3 full recalculation   4 save   5 close
  6 reopen in a FRESH Excel process   7 confirm every pivot is still populated
  8 compare every pivot's groups and grand total against group-by sums computed from the LIVE
    source sheets (`Current month PL` rows 3.., `BS ` rows 6..).

XML presence or a clean save is NOT accepted as proof: an earlier "no exception" probe passed
pivots that collapsed to a single empty cell on refresh (see
docs/migration/customer-mis-feedback-reconciliation.md, defects M-1..M-4).

usage:  python -I tools\\verify\\mapping_pivot_refresh_audit.py <final.xlsx> <saved_copy.xlsx>

Operates on the path given -- pass a COPY; it never writes back to <final.xlsx>. Exit code 1 if any
pivot fails. Manual tool: needs Excel + pywin32 (not in the Docker image). It only quits the Excel
instances it started; never kill EXCEL.EXE globally from a wrapper, that would close a user's own
open Excel session.
"""
import sys
import time, collections, time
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



def start():
    xl = w32.DispatchEx('Excel.Application'); xl.Visible = False; xl.DisplayAlerts = False
    return xl


def grid(rng):
    v = rng.Value2
    if not isinstance(v, tuple):
        return [[v]]
    return [list(r) for r in v]


def pivots(wb):
    out = {}
    for ws in wb.Worksheets:
        for i in range(1, ws.PivotTables().Count + 1):
            pt = ws.PivotTables(i)
            out[pt.Name] = pt
    return out


def snapshot(wb, tag):
    print(f'--- {tag}')
    res = {}
    for name, pt in sorted(pivots(wb).items()):
        rng = pt.TableRange1
        g = grid(rng)
        nonblank = sum(1 for r in g for c in r if c not in (None, ''))
        print(f'   {name:13} range={rng.Address:16} rows={len(g):3} nonblank={nonblank:4} data={[d.Name for d in pt.DataFields]}')
        res[name] = g
    return res


def sheet_rows(ws, r1, r2, c2):
    v = ws.Range(ws.Cells(r1, 1), ws.Cells(r2, c2)).Value2
    return [list(r) for r in v]


def parse_pivot(g, n_label_cols):
    """tabular pivot grid -> {tuple(labels): [values]}; Grand Total under ('Grand Total',)."""
    body = {}
    carry = [None] * n_label_cols
    for row in g:
        labels, vals = row[:n_label_cols], row[n_label_cols:]
        if labels[0] == 'Grand Total':
            body[('Grand Total',)] = vals
            continue
        numeric = all(isinstance(v, (int, float)) or v in (None, '') for v in vals) and any(isinstance(v, (int, float)) for v in vals)
        if not numeric:
            continue                     # header rows ('Sum of ...', 'Row Labels'/'Total')
        if n_label_cols == 1:
            key = ((labels[0] if labels[0] not in (None, '') else '(blank)'),)
        else:
            for k in range(n_label_cols):
                if labels[k] not in (None, ''):
                    carry[k] = labels[k]
            key = tuple(carry)
        body[key] = vals
    return body


# ---------------------------------------------------------------- steps 1-5
xl = start()
try:
    wb = retry(xl.Workbooks.Open, src, UpdateLinks=0)
    time.sleep(2)
    snapshot(wb, 'step1 as opened')
    t = time.time()
    retry(wb.RefreshAll)
    retry(xl.CalculateUntilAsyncQueriesDone)
    snapshot(wb, f'step2 after RefreshAll ({time.time()-t:.1f}s)')
    retry(xl.CalculateFullRebuild)
    snapshot(wb, 'step3 after CalculateFullRebuild')
    try:
        wb.SaveAs(Filename=saved, FileFormat=51)
    except TypeError:            # win32com dynamic dispatch sometimes resolves SaveAs as a property on larger books
        wb.SaveCopyAs(saved)
    print('step4 saved ->', saved)
    wb.Saved = True
finally:
    xl.Quit()
print('step5 closed (Excel quit)')

# ---------------------------------------------------------------- steps 6-8
xl = start()
fail = 0
try:
    wb = retry(xl.Workbooks.Open, saved, UpdateLinks=0)
    time.sleep(2)
    snap = snapshot(wb, 'step6/7 REOPENED in fresh Excel')
    cm = wb.Worksheets('Current month PL'); bs = wb.Worksheets('BS ')
    last_cm = cm.Cells(cm.Rows.Count, 2).End(-4162).Row
    last_bs = bs.Cells(bs.Rows.Count, 2).End(-4162).Row
    C = sheet_rows(cm, 3, last_cm, 11)      # A..K : D main, E grouping, F SGNA, G Mfg, H R&D, I TBL
    last_bc = bs.Cells(5, bs.Columns.Count).End(-4159).Column     # the BS sheet's last month column = the pivot's data field
    B = sheet_rows(bs, 6, last_bs, last_bc)  # F mis_format, last column = current month balance
    # Customer layout (2026-11-18): PT_Mapping1 shows Main grouping = Expenses only; PT_Mapping2 Cogs + Sales; PT_Mapping3 the
    # four non-operating groups; PT_Mapping5 is the Grouping list under a Main grouping = Expenses page filter.
    # 2026-11-19: the facts carry the STRIPPED spellings ('Finance', 'Non Operational Income'); the old literals had a trailing
    # space, so this audit used to expect the same wrong Depreciation-only grid the builder produced. Compare stripped.
    F1, F2, F3 = {'Expenses'}, {'Cogs', 'Sales'}, {'Non Operational Income', 'Finance', 'Tax', 'Depreciation'}
    exp_two = collections.defaultdict(lambda: [0.0] * 4)
    exp_main = collections.defaultdict(float); exp_grp = collections.defaultdict(float); exp_bs = collections.defaultdict(float)
    for r in C:
        main, grp = r[3], r[4]
        s, m, rd, tbl = (r[5] or 0), (r[6] or 0), (r[7] or 0), (r[8] or 0)
        for k, v in enumerate((s, m, rd, tbl)):
            exp_two[(main, grp)][k] += v
        exp_main[main] += tbl
        if main == 'Expenses':
            exp_grp[grp] += tbl
    for r in B:
        exp_bs[r[5] if r[5] not in (None, '') else '(blank)'] += (r[last_bc - 1] if isinstance(r[last_bc - 1], (int, float)) else 0)
    print(f'--- step8 compare vs live source: Current month PL rows={len(C)}, BS rows={len(B)}')
    checks = [
        ('PT_Mapping1', 2, {k: v for k, v in exp_two.items() if k[0].strip() in F1}, 4),
        ('PT_Mapping2', 2, {k: [v[3]] for k, v in exp_two.items() if k[0].strip() in F2}, 1),
        ('PT_Mapping3', 2, {k: [v[3]] for k, v in exp_two.items() if k[0].strip() in F3}, 1),
        ('PT_Mapping4', 1, {(k,): [v] for k, v in exp_main.items()}, 1),
        ('PT_Mapping5', 1, {(k,): [v] for k, v in exp_grp.items()}, 1),
        ('PT_Mapping6', 1, {(k,): [v] for k, v in exp_bs.items()}, 1),
    ]
    for name, nlab, expected, nval in checks:
        got = parse_pivot(snap[name], nlab)
        gt = got.pop(('Grand Total',), None)
        bad = 0
        for key, ev in expected.items():
            gv = got.get(tuple(key) if isinstance(key, tuple) else (key,))
            if gv is None:
                bad += 1
                continue
            if any(abs((gv[i] or 0) - ev[i]) > 0.001 for i in range(nval)):
                bad += 1
        extra = [k for k in got if k not in {tuple(x) if isinstance(x, tuple) else (x,) for x in expected}]
        gt_exp = [sum(v[i] for v in expected.values()) for i in range(nval)]
        gt_ok = gt is not None and all(abs((gt[i] or 0) - gt_exp[i]) < 0.01 for i in range(nval))
        status = 'PASS' if (bad == 0 and not extra and gt_ok) else 'FAIL'
        if status == 'FAIL':
            fail += 1
        print(f'   {name}: {status}  expected_keys={len(expected)} mismatched={bad} unexpected_keys={len(extra)} grand_total_ok={gt_ok}')
    wb.Saved = True
finally:
    xl.Quit()
print('RESULT:', 'ALL PIVOTS MATCH LIVE SOURCE' if fail == 0 else f'{fail} PIVOT(S) FAILED')
sys.exit(1 if fail else 0)
