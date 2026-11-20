"""Fast, read-only headline-stats companion to wf6_trial_workbook_forensics.py -- sheet names/
order/visibility, used-range extent, and a formula/cell count per sheet, using openpyxl read_only
mode (much faster than the full structural pass, no style/fill/number-format introspection).
Scratch tool for this Stage-1 forensics pass only -- not part of the project's permanent toolset.
"""
import json
import sys

import openpyxl


def stats(path):
    wb = openpyxl.load_workbook(path, data_only=False, read_only=True, keep_links=False)
    out = {"sheet_order": list(wb.sheetnames), "sheets": {}}
    for name in wb.sheetnames:
        ws = wb[name]
        formula_count = 0
        max_r = 0
        max_c = 0
        for row in ws.iter_rows():
            for cell in row:
                if cell.value is not None:
                    if cell.row > max_r:
                        max_r = cell.row
                    if cell.column > max_c:
                        max_c = cell.column
                    if isinstance(cell.value, str) and cell.value.startswith("="):
                        formula_count += 1
        out["sheets"][name] = {
            "visibility": ws.sheet_state,
            "real_max_row": max_r,
            "real_max_col": max_c,
            "formula_count": formula_count,
        }
    wb.close()
    return out


if __name__ == "__main__":
    result = {}
    for p in sys.argv[1:]:
        print(f"scanning {p}", file=sys.stderr)
        result[p] = stats(p)
    print(json.dumps(result, indent=2))
