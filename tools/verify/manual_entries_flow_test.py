"""Real-Excel flow-through test for the `Manual Entries` sheet (added 2026-11-18).

Changes Finance-controlled inputs on a COPY of a generated final workbook, recalculates, and checks that every
dependent sheet moves by exactly the expected amount:
  1. manpower reclass +100  -> PL INR Manufacturing Manpower +100, SG&A Manpower -100, Mapping!B29 shows it
  2. current-month FX rate  -> PL USD current-month figures scale by old/new
  3. per-plant RM PM + Other COGS entered for the first plant -> plant-wise COGS, Material Consumption, Gross Margin,
     GM % and the Plant wise P&L restatements update; before entry they read N/A (never 0)
usage: python -I tools\\verify\\manual_entries_flow_test.py <workbook.xlsx>      (pass a COPY; nothing is saved)
"""
import sys
import time

import pywintypes
import win32com.client as w32

path = sys.argv[1]
FAILS = []


def retry(fn, *a, **k):
    for i in range(12):
        try:
            return fn(*a, **k)
        except pywintypes.com_error as e:
            if e.hresult not in (-2147418111, -2147417846) or i == 11:
                raise
            time.sleep(1.5)


def check(ok, label, detail=""):
    print(f"   {'PASS' if ok else 'FAIL'}  {label}" + (f"  [{detail}]" if detail else ""))
    if not ok:
        FAILS.append(label)


def find_row(ws, col, pred, first=1, last=200):
    for r in range(first, last + 1):
        v = ws.Cells(r, col).Value2
        if isinstance(v, str) and pred(v):
            return r
    return None


xl = w32.DispatchEx("Excel.Application")
xl.Visible = False
xl.DisplayAlerts = False
try:
    wb = retry(xl.Workbooks.Open, path, UpdateLinks=0)
    time.sleep(2)
    retry(xl.CalculateFullRebuild)
    me, inr, usd, mp = (wb.Worksheets(n) for n in ("Manual Entries", "PL INR ", "PL USD", "Mapping "))
    pw, pp = wb.Worksheets("Plant wise"), wb.Worksheets("Plant wise P&L")

    def val(ws, addr):
        return ws.Range(addr).Value2

    # ---------- 1. manpower reclass ----------
    r_me = find_row(me, 1, lambda s: "manpower" in s.lower())
    mfg = find_row(inr, 2, lambda s: s.strip() == "Manpower Cost", 28, 36)
    sga = find_row(inr, 2, lambda s: s.strip() == "Manpower Cost", 40, 46)
    base = (val(me, f"C{r_me}"), val(inr, f"AT{mfg}"), val(inr, f"AT{sga}"), val(mp, "B29"))
    me.Range(f"C{r_me}").Value2 = base[0] + 100
    retry(xl.Calculate)
    after = (val(inr, f"AT{mfg}"), val(inr, f"AT{sga}"), val(mp, "B29"))
    print(f"--- 1. manpower reclass {base[0]} -> {base[0] + 100}")
    check(abs(after[0] - base[1] - 100) < 1e-6, "PL INR Manufacturing Manpower (YTD) +100", f"{base[1]:.2f} -> {after[0]:.2f}")
    check(abs(after[1] - base[2] + 100) < 1e-6, "PL INR SG&A Manpower (YTD) -100", f"{base[2]:.2f} -> {after[1]:.2f}")
    check(abs(after[2] - base[3] - 100) < 1e-6, "Mapping!B29 follows the Manual Entries cell", f"{base[3]} -> {after[2]}")
    me.Range(f"C{r_me}").Value2 = base[0]

    # ---------- 2. FX rate ----------
    r_rate = [r for r in range(1, 200) if isinstance(me.Cells(r, 1).Value2, str) and me.Cells(r, 1).Value2.startswith("USD rate")][-1]
    old = val(me, f"C{r_rate}")
    row_d = find_row(inr, 2, lambda s: s.strip().startswith("Direct Sales INR"), 6, 7)
    cur_col = None
    for c in range(4, 28, 2):
        if usd.Cells(1, c).Value2 == old:
            cur_col = c
    cm_before = usd.Cells(row_d, cur_col).Value2
    me.Range(f"C{r_rate}").Value2 = old + 7
    retry(xl.Calculate)
    cm_after = usd.Cells(row_d, cur_col).Value2
    print(f"--- 2. current-month USD rate {old} -> {old + 7}")
    check(abs(cm_after - cm_before * old / (old + 7)) < 1e-6, "PL USD current-month figure scales by old/new rate", f"{cm_before:.2f} -> {cm_after:.2f}")
    me.Range(f"C{r_rate}").Value2 = old

    # ---------- 3. per-plant COGS (customer layout 2026-11-18: Plant wise = labels in B, Unit-1 in C; RM PM r24, Other cogs r25,
    #            Material Consumption r26, Consumption r10, Gross Margin % r12, Total Expenses r41, Gross Profit r43) ----------
    r_rm = find_row(me, 1, lambda s: s.startswith("RM PM - Unit-1"))
    r_ot = find_row(me, 1, lambda s: s.startswith("Other COGS - Unit-1"))
    print(f"--- 3. plant COGS inputs ({me.Cells(r_rm, 1).Value2} / {me.Cells(r_ot, 1).Value2})")
    b = [pw.Cells(r, 3).Value2 for r in (24, 26, 10, 12)]
    check(all(x == "N/A" for x in b), "before entry the COGS-dependent cells read N/A (not 0)", str(b))
    ti, te0 = pw.Cells(23, 3).Value2, pw.Cells(41, 3).Value2
    me.Range(f"C{r_rm}").Value2 = 500
    me.Range(f"C{r_ot}").Value2 = 300
    retry(xl.Calculate)
    check(pw.Cells(24, 3).Value2 == 500, "Plant wise RM PM = entered value")
    check(pw.Cells(26, 3).Value2 == 800, "Material Consumption = RM PM + Other cogs (800)")
    check(abs(pw.Cells(41, 3).Value2 - (te0 + 800)) < 1e-6, "Total Expenses now includes Material Consumption", f"{te0:.2f} + 800")
    check(abs(pw.Cells(43, 3).Value2 - (ti - te0 - 800)) < 1e-6, "Gross Profit = Total Income - Total Expenses")
    sales = pw.Cells(16, 3).Value2 + pw.Cells(17, 3).Value2
    check(abs(pw.Cells(10, 3).Value2 - 800 / sales) < 1e-9, "Consumption = Material Consumption / sales")
    check(pp.Cells(28, 3).Value2 == 800, "Plant wise P&L Material Consumption restates the same figure")
    check(pw.Cells(26, 5).Value2 == "N/A", "a plant with no input stays N/A", str(pw.Cells(26, 5).Value2))

    # ---------- 4. Unit-7 Japan carve-out ----------
    r_jp = find_row(me, 1, lambda s: s.startswith("Japan - Exports"))
    u7_before = pp.Cells(18, 5).Value2
    print(f"--- 4. Japan carve-out ({me.Cells(r_jp, 1).Value2})")
    me.Range(f"C{r_jp}").Value2 = 250
    retry(xl.Calculate)
    check(pp.Cells(18, 6).Value2 == 250, "Japan column shows the entered carve-out")
    check(abs(pp.Cells(18, 5).Value2 - (u7_before - 250)) < 1e-6, "Unit-7 Non-Japan = Unit-7 less Japan", f"{u7_before:.2f} -> {pp.Cells(18, 5).Value2:.2f}")

    # ---------- 5. Sales Register export re-allocation (Manual Entries C3) ----------
    r_ra = find_row(me, 1, lambda s: s == "Exports re-allocation - Unit-1")
    c16, m16, n16 = pw.Cells(16, 3).Value2, pw.Cells(16, 13).Value2, pw.Cells(16, 14).Value2
    print(f"--- 5. exports re-allocation ({me.Cells(r_ra, 1).Value2}, {me.Cells(r_ra, 2).Value2})")
    me.Range(f"C{r_ra}").Value2 = 100
    retry(xl.Calculate)
    check(abs(pw.Cells(16, 3).Value2 - (c16 + 100)) < 1e-6, "Unit-1 Exports gains the entered amount", f"{c16:.2f} -> {pw.Cells(16, 3).Value2:.2f}")
    check(abs(pw.Cells(16, 13).Value2 - (m16 - 100)) < 1e-6, "CO Exports gives up the same amount", f"{m16:.2f} -> {pw.Cells(16, 13).Value2:.2f}")
    check(abs(pw.Cells(16, 14).Value2 - n16) < 1e-6, "company Exports total is unchanged")
    check(abs(pp.Cells(18, 3).Value2 - (c16 + 100)) < 1e-6, "Plant wise P&L Unit-1 Exports follows")
    wb.Saved = True
finally:
    xl.Quit()
print("RESULT:", "ALL FLOW-THROUGH CHECKS PASSED" if not FAILS else f"{len(FAILS)} FAILED: {FAILS}")
sys.exit(1 if FAILS else 0)
