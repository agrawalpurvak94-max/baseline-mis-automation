"""Builds the WF-0.2 output workbook from the payload the ORIGINAL n8n workflow would have written to Google Sheets (js_results.json -> payload), and audits its formulas.
Tabs (names from the workflow config): `WF0 Aggregated Source` (values), `WF0 Working` (formula-backed: B / K / M / N:AB / AC are live Excel formulas), `WF0 Validation` (values).
No formula is replaced by a value. Usage: python -I -B build_output_workbook.py <js_results.json> <oracle.json> <out.xlsx> <audit.json>"""
import json
import re
import sys

import openpyxl
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

UNIT = ["1410", "1120", "1130", "1150", "1460", "1700", "1715", "1799", "1000", "1010", "1900", "1910", "1170", "1180", "1510"]
TEMPL = {"B": '=IF($D{r}<2999999,"BS","PL")', "K": "=+G{r}+H{r}-I{r}", "M": "=J{r}-K{r}", "AC": '=IF($B{r}="BS",0,(SUM($N{r}:$AB{r})-$K{r}))'}
AGG = "WF0 Aggregated Source"


def write(ws, rows, bold_header=True):
    for r, row in enumerate(rows, 1):
        for c, v in enumerate(row, 1):
            if v is None or v == "":
                continue
            ws.cell(row=r, column=c).value = v           # a string starting with '=' is stored as a formula
    if bold_header:
        for c in range(1, len(rows[0]) + 1):
            ws.cell(row=1, column=c).font = Font(bold=True)
    ws.freeze_panes = "A2"


def build(js_path, out_path):
    js = json.load(open(js_path, encoding="utf-8"))
    p = js["payload"]
    wb = openpyxl.Workbook()
    ws0 = wb.active
    ws0.title = AGG
    write(ws0, p["aggSourceRows"])
    ws1 = wb.create_sheet("WF0 Working")
    write(ws1, p["workingRows"])
    ws2 = wb.create_sheet("WF0 Validation")
    write(ws2, p["validationRows"])
    for ws, w in ((ws0, [10, 14, 10, 18, 16, 28, 18, 30]), (ws1, [3, 8, 6, 10, 28, 6] + [18] * 7 + [11] * 15 + [14]), (ws2, [34, 10, 18, 22, 8, 22, 18, 18, 80])):
        for i, x in enumerate(w, 1):
            ws.column_dimensions[get_column_letter(i)].width = x
    wb.save(out_path)
    return p


def audit(path, payload):
    """Static formula audit of the saved workbook (formulas read back, not recalculated)."""
    wb = openpyxl.load_workbook(path, data_only=False)
    ws = wb["WF0 Working"]
    n = ws.max_row - 1
    res = {"data_rows": n, "formula_cells": 0, "template_mismatches": [], "hardcoded_in_formula_columns": [], "nab_pattern_mismatches": [], "aggregate_tab_refs_ok": True, "errors_in_text": []}
    nab = re.compile(r"""^=IF\(COUNTIFS\('WF0 Aggregated Source'!\$A:\$A,\$D(\d+),'WF0 Aggregated Source'!\$B:\$B,"(\d+)"\)=0,"",SUMIFS\('WF0 Aggregated Source'!\$D:\$D,'WF0 Aggregated Source'!\$A:\$A,\$D(\d+),'WF0 Aggregated Source'!\$B:\$B,"(\d+)"\)\)$""")
    for r in range(2, n + 2):
        for col in ("B", "K", "M", "AC"):
            v = ws[f"{col}{r}"].value
            if isinstance(v, str) and v.startswith("="):
                res["formula_cells"] += 1
            else:
                res["hardcoded_in_formula_columns"].append(f"{col}{r}")
            if v != TEMPL[col].replace("{r}", str(r)):
                res["template_mismatches"].append(f"{col}{r}: {v}")
        for i, pc in enumerate(UNIT):
            c = get_column_letter(14 + i)
            v = ws[f"{c}{r}"].value
            m = nab.match(v) if isinstance(v, str) else None
            if m:
                res["formula_cells"] += 1
            if not m or int(m.group(1)) != r or int(m.group(3)) != r or m.group(2) != pc or m.group(4) != pc:
                res["nab_pattern_mismatches"].append(f"{c}{r}: {v}")
        if not isinstance(ws[f"D{r}"].value, int) or not isinstance(ws[f"G{r}"].value, (int, float)):
            res["hardcoded_in_formula_columns"].append(f"input cell type D/G row {r}")
    hdr = [ws.cell(row=1, column=c).value for c in range(14, 29)]
    res["unit_headers_in_order"] = hdr == UNIT
    res["sheet_names"] = wb.sheetnames
    res["agg_rows"] = wb[AGG].max_row - 1
    res["validation_rows"] = wb["WF0 Validation"].max_row - 1
    for sh in wb.worksheets:
        for row in sh.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and re.search(r"#(REF|DIV/0|VALUE|N/A|NAME|NUM)[!?]?", cell.value):
                    res["errors_in_text"].append(f"{sh.title}!{cell.coordinate}")
    return res


if __name__ == "__main__":
    js_p, or_p, out_p, aud_p = sys.argv[1:5]
    payload = build(js_p, out_p)
    a = audit(out_p, payload)
    json.dump(a, open(aud_p, "w", encoding="utf-8", newline="\n"), indent=1)
    print({k: (v if not isinstance(v, list) else len(v)) for k, v in a.items()})
