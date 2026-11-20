"""Build the synthetic 8-sheet workbook (no pivots) with openpyxl.  Output -> C:\\Medreich-MIS-Dev\\test-output\\synthetic.
Run: python -B gen_workbook.py [variant]   (PYTHONPYCACHEPREFIX redirected by the caller)"""
import sys, os, copy
sys.dont_write_bytecode = True
from openpyxl import Workbook
from openpyxl.styles import Alignment
from spike0_common import *

ACC0 = '_(* #,##0_);_(* \\(#,##0\\);_(* "-"??_);_(@_)'
ACC2 = '_(* #,##0.00_);_(* \\(#,##0.00\\);_(* "-"??_);_(@_)'
PCT = '0%'

VARIANTS = ["V0_healthy", "V1_value_changed", "V2_row_appended", "V3_row_removed", "V4_header_renamed", "V5_new_item"]


def apply_variant(rows, variant):
    rows = copy.deepcopy(rows)
    extra = {"append_row": None, "clear_last": False, "rename_header": None}
    if variant == "V1_value_changed":
        rows[9]["units"][0] += 250.00
    elif variant == "V2_row_appended":
        extra["append_row"] = {"cocd": 1000, "gl": 5509999, "short": "SYN-NEW", "main": "Expenses", "grp": "Energy Cost",
                               "units": [1234.56] + [0.0] * 14}
    elif variant == "V3_row_removed":
        extra["clear_last"] = True
    elif variant == "V4_header_renamed":
        extra["rename_header"] = ("E", "Grouping")
    elif variant == "V5_new_item":
        rows[19]["grp"] = "Zz New Grouping"
    return rows, extra


def write_data_row(ws, r, row):
    d = derived(row)
    ws.cell(r, 1, row["cocd"]); ws.cell(r, 2, row["gl"]); ws.cell(r, 3, row["short"])
    ws.cell(r, 4, row["main"]); ws.cell(r, 5, row["grp"])
    ws.cell(r, 6, f"=SUM(T{r}:W{r})"); ws.cell(r, 7, f"=SUM(L{r}:S{r})+SUM(X{r}:Y{r})"); ws.cell(r, 8, f"=Z{r}")
    ws.cell(r, 9, d["I"]); ws.cell(r, 10, f"=I{r}-K{r}"); ws.cell(r, 11, f"=SUM(L{r}:Z{r})")
    for i, v in enumerate(row["units"]):
        ws.cell(r, 12 + i, v)
    for c in range(6, 27):
        ws.cell(r, c).number_format = ACC0


def build(variant="V0_healthy", out=None):
    base_rows = make_dataset()
    rows, extra = apply_variant(base_rows, variant)
    wb = Workbook()
    wb.remove(wb.active)
    ws = {n: wb.create_sheet(n) for n in SHEETS}
    # --- Current month PL (pivot source)
    s = ws[SRC]
    s["A1"] = "Synthetic Current month PL (Spike 0)"; s["J1"] = "Total"; s["K1"] = f"=SUM(K{FIRST_DATA_ROW}:K{FIRST_DATA_ROW + N_ROWS - 1})"
    s["K1"].number_format = ACC0
    hdr = FIELDS[:]
    for c, name in enumerate(hdr, start=1):
        s.cell(HEADER_ROW, c, name)
    for i, row in enumerate(rows):
        write_data_row(s, FIRST_DATA_ROW + i, row)
    last = FIRST_DATA_ROW + N_ROWS - 1
    if extra["append_row"]:
        write_data_row(s, last + 1, extra["append_row"])
    if extra["clear_last"]:
        for c in range(1, 27):
            s.cell(last, c).value = None
    if extra["rename_header"]:
        col, name = extra["rename_header"]
        s[f"{col}{HEADER_ROW}"] = name
    s.freeze_panes = "A6"
    # --- Mapping (pivot host)  -- left empty on purpose; pivots authored in OOXML
    ws["Mapping "]["A1"] = "Mapping (pivot host, synthetic)"
    # (plant pivot host left completely empty: the page-field area of PT_Plant_Units occupies A1:B1)
    # --- PL INR : read-outs in the client family
    p = ws["PL INR "]
    p.merge_cells("B1:D1"); p["B1"] = "PL INR (synthetic, lakh)"
    p["C5"] = "YTD"; p["B5"] = "Particulars"
    p["B6"] = "Direct Sales INR "; p["C6"] = '=-GETPIVOTDATA("TBL  ",\'Mapping \'!$H$2,"Main grouping ","Sales","Grouping ","Domestic ")/100000'
    p["B7"] = "Direct Sales USD "; p["C7"] = '=-GETPIVOTDATA("TBL  ",\'Mapping \'!$H$2,"Main grouping ","Sales","Grouping ","Exports")/100000-C8-C9'
    p["B8"] = "lnter-company Sales USD "; p["C8"] = 3828.5432
    p["B9"] = "Meiji sales"; p["C9"] = 116.68
    p["B10"] = "Total lncome"; p["C10"] = "=SUM(C6:C9)"
    p["B12"] = "SGNA Energy Cost (GETPIVOTDATA)"
    p["C12"] = '=GETPIVOTDATA("Sum of SGNA ",\'Mapping \'!$A$4,"Main grouping ","Expenses","Grouping ","Energy Cost")/100000'
    p["B13"] = "R & D (grand total, GETPIVOTDATA)"; p["C13"] = '=GETPIVOTDATA("Sum of R & D",\'Mapping \'!$A$4)/100000'
    labels = ["Admin Overheads", "Energy Cost", "Laboratory expenses", "Manpower Cost"]
    for i, lab in enumerate(labels):
        r = 20 + i
        p[f"B{r}"] = lab
        p[f"C{r}"] = f"=SUMIF('Mapping '!$B$6:$B$30,$B{r},'Mapping '!$D$6:$D$30)/100000"   # Mfg column by address
    p["B24"] = "Sub-total (SUBTOTAL)"; p["C24"] = "=SUBTOTAL(9,C20:C23)"
    p["B26"] = "Dormant-unit memo"; p["C26"] = 0
    p["B27"] = "Hedging (N/A row)"; p["C27"] = "N/A"
    p["B28"] = "Blank row"; p["C28"] = None
    # fault probes (expected #REF! or masked)
    p["B40"] = "PROBE missing item"; p["C40"] = '=GETPIVOTDATA("TBL  ",\'Mapping \'!$H$2,"Main grouping ","Sales","Grouping ","Nonexistent")'
    p["B41"] = "PROBE wrong data-field spacing"; p["C41"] = '=GETPIVOTDATA("TBL",\'Mapping \'!$H$2,"Main grouping ","Sales","Grouping ","Exports")'
    p["B42"] = "PROBE wrong row-field spacing"; p["C42"] = '=GETPIVOTDATA("TBL  ",\'Mapping \'!$H$2,"Main grouping","Sales","Grouping","Exports")'
    p["B43"] = "PROBE IFERROR masking"; p["C43"] = '=IFERROR(GETPIVOTDATA("TBL  ",\'Mapping \'!$H$2,"Main grouping ","Sales","Grouping ","Nonexistent"),"MISSING")'
    p["B44"] = "PROBE plain error"; p["C44"] = "=1/0"
    for r in list(range(6, 14)) + list(range(20, 25)):
        p[f"C{r}"].number_format = ACC2
    # --- PL / BS : VLOOKUP chain
    pl = ws["PL "]; pl["A5"] = "CoCd"; pl["B5"] = "GL"; pl["F5"] = "TBL"
    for i in range(20):
        r = 6 + i; pl[f"A{r}"] = 1000; pl[f"B{r}"] = rows[i]["gl"]
        pl[f"F{r}"] = f"=IFERROR(VLOOKUP(B{r},'Current month PL'!$B$6:$K$304,8,FALSE),0)"; pl[f"F{r}"].number_format = ACC0
    pl["A27"] = 1000; pl["B27"] = 9999999; pl["F27"] = "=IFERROR(VLOOKUP(B27,'Current month PL'!$B$6:$K$304,8,FALSE),0)"
    bs = ws["BS "]; bs["A4"] = "CoCd"; bs["B4"] = "G/L acct"; bs["K4"] = "Jul-26"
    for i in range(10):
        r = 5 + i; bs[f"A{r}"] = 1000; bs[f"B{r}"] = 1100000 + i; bs[f"F{r}"] = "N/A" if i % 2 else "Balance Sheet"
        bs[f"K{r}"] = f"=IFERROR(VLOOKUP(B{r},'Current month PL'!$B$6:$K$304,8,FALSE),0)"
    # --- Plant wise / P&L : refs into pivot sheet (predicted addresses) and guards
    pw = ws["Plant wise"]; pw["A1"] = "Plant wise (synthetic)"; pw.merge_cells("A1:D1")
    groups_sorted = sorted({g for gs in TAXONOMY.values() for g in gs}, key=str.lower)  # predicted PT_Plant_Units row order
    row_of = lambda g: 5 + groups_sorted.index(g)      # data rows start at row 5 (A3 caption, A4 header)
    pw["A6"] = "Exports"; pw["C6"] = f"='Plant wise income and exp pivot'!B{row_of('Exports')}"
    pw["A7"] = "Income"; pw["C7"] = "=C6*-1"
    pw["A8"] = "Manpower Cost"; pw["C8"] = f"='Plant wise income and exp pivot'!B{row_of('Manpower Cost')}"
    pw["A9"] = "Margin %"; pw["C9"] = '=IF(C8=0,"",C7/C8)'; pw["C9"].number_format = PCT
    pw["A10"] = "Zero-denominator %"; pw["C10"] = '=IF(C26=0,"",C7/C26)'; pw["C26"] = 0
    pw["A11"] = "COGS - RMPM"; pw["C11"] = "N/A"
    pw["A12"] = "Unguarded % (client defect)"; pw["C12"] = "=C7/C26"
    pl2 = ws["Plant wise P&L"]; pl2["A1"] = "Plant wise P&L (synthetic)"; pl2.merge_cells("A1:L1")
    pl2["A7"] = "Exports"; pl2["C7"] = "='Plant wise'!C6"; pl2["A8"] = "Margin %"; pl2["C8"] = "='Plant wise'!C9"
    pl2["A9"] = "RMPM"; pl2["C9"] = "='Plant wise'!C11"
    for name in ("PL INR ", "Plant wise", "Plant wise P&L"):
        ws[name].sheet_view.zoomScale = 90
    wb.calculation.fullCalcOnLoad = True
    out = out or os.path.join(SYN, f"spike0_{variant}_base.xlsx")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    wb.save(out)
    return out, rows


if __name__ == "__main__":
    vs = sys.argv[1:] or VARIANTS
    for v in vs:
        out, rows = build(v)
        print("built", out, os.path.getsize(out), "bytes")
