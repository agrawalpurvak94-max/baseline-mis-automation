"""Splices the real FY2026-27 `Budget 26-27` sheet from the customer's own reference workbook
(`Medreich India - June 26.xlsx`) into a COPY of a historical monthly RAW TB export that is
missing one -- never touching the original input file.

Why this exists: the five real historical monthly RAW TB exports (April-August 2026) carry no
`Budget 26-27` tab at all (CLAUDE.md Sec.5.4/Defect-004, `Test Run 4th Nov.md`), so every
budget-dependent figure for those months is currently 0/degenerate, not because the budget doesn't
exist but because it was never supplied alongside those particular files. The reference
workbook's own `Budget 26-27` tab (owner-confirmed, board-workbook enhancement session,
2026-11-05) carries the real FY2026-27 budget plan -- ONE annual plan, not month-specific -- in
EXACTLY the shape `services/mis_workbook_builder/mis_wf4_workbook.py` already parses
(`BUDGET_HEADER_ROW=2`, label column B, period columns C..S), confirmed cell-by-cell identical in
row labels and column headers to the POC file's own `Budget 26-27` tab. Splicing it in, rather
than leaving these months' budget columns blank, lets WF-1 run with `require_budget=1` (the
existing default) instead of the `require_budget=0` workaround, producing real (not degenerate)
budget-dependent figures.

Verified safe to copy standalone: the reference workbook's `Budget 26-27` sheet has ZERO
cross-sheet formula references (checked directly, 2026-11-05) -- every formula on it (the Q1-Q4/
FY-total SUM columns) sums only cells within that same sheet.

Mechanism: direct ZIP-level surgery (the SAME technique already proven in this project's
`services/mis_workbook_builder/mis_wf6a_mapping.py`), not an openpyxl load-modify-save round trip
of the historical file. Found live, 2026-11-05: a real historical RAW TB export's own worksheet
`<dimension>` tag can declare a wildly inflated extent (`A1:AU1048334` on a file with only 17,290
actual cells -- a single stray far-flung cell, not real data); loading that file in openpyxl's
normal (write-capable) mode and re-saving it is catastrophically slow (tens of millions of
notional empty rows) and carries a real, if small, risk of altering the original sheet's own
formatting on re-serialisation. ZIP surgery sidesteps this entirely -- every existing ZIP member
of the historical file is copied into the output BYTE-FOR-BYTE unchanged except the three
bookkeeping parts a new sheet always requires (`xl/workbook.xml`, its own `.rels`,
`[Content_Types].xml`), and ONE new worksheet part is added for `Budget 26-27` itself. The
self-check below proves every other member's bytes are identical, which is a strictly stronger
guarantee than a cell-by-cell content comparison.

Usage: python -I -B splice_budget_sheet.py <historical_raw_tb.xlsx> <reference_workbook.xlsx> <output.xlsx>
       (refuses to overwrite an existing output path, and refuses to run if the input already has
       a 'Budget 26-27' sheet)
"""
from __future__ import annotations

import os
import re
import sys
import zipfile
from xml.sax.saxutils import escape, quoteattr

import openpyxl

BUDGET_SHEET_NAME = "Budget 26-27"
NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
SHEET_CT = "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"


def _col_letter(idx0: int) -> str:
    n = idx0 + 1
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


# The reference workbook's own real extent for this sheet (confirmed directly, 2026-11-05:
# A1:U112) -- bounding the read_only iteration to this explicitly, rather than trusting whatever
# `<dimension>` tag the sheet carries, keeps this fast and sidesteps the exact inflated-dimension
# performance trap `_sheet_xml`'s own module docstring documents for a DIFFERENT (historical RAW
# TB) sheet -- read_only mode streams lazily either way, but bounding is cheap insurance.
_REF_BUDGET_MAX_ROW, _REF_BUDGET_MAX_COL = 150, 24


def _read_reference_budget_sheet(reference_path: str, sheet_name: str = BUDGET_SHEET_NAME):
    """Returns (dimensions_str, cells) where cells is a list of
    (row1, col1, kind, value) with kind in ('s', 'n', 'f'); 'f' values are (formula_text, cached).
    Uses `read_only=True` deliberately -- a full (write-capable) openpyxl load of this ~7MB,
    35-sheet reference workbook takes tens of seconds; read_only mode streams each sheet lazily
    and bounded here to ~150 rows, finishing in ~1-2s.

    `sheet_name` (additive, 2026-11-14, UI dual-mode task): the SOURCE sheet to read, for a Budget
    workbook uploaded by a Finance user whose single sheet is not literally named 'Budget 26-27'.
    The spliced sheet is ALWAYS written as BUDGET_SHEET_NAME regardless (the name WF-1 reads)."""
    wb = openpyxl.load_workbook(reference_path, read_only=True, data_only=False)
    wb_vals = openpyxl.load_workbook(reference_path, read_only=True, data_only=True)
    ws = wb[sheet_name]
    ws_vals = wb_vals[sheet_name]
    formula_rows = list(ws.iter_rows(min_row=1, max_row=_REF_BUDGET_MAX_ROW, max_col=_REF_BUDGET_MAX_COL))
    value_rows = list(ws_vals.iter_rows(min_row=1, max_row=_REF_BUDGET_MAX_ROW, max_col=_REF_BUDGET_MAX_COL))
    cells = []
    max_row_seen, max_col_seen = 0, 0
    for row_f, row_v in zip(formula_rows, value_rows):
        for cf, cv in zip(row_f, row_v):
            if cf.value is None:
                continue
            row, col = cf.row, cf.column
            max_row_seen, max_col_seen = max(max_row_seen, row), max(max_col_seen, col)
            if isinstance(cf.value, str) and cf.value.startswith("="):
                cached = cv.value if isinstance(cv.value, (int, float)) else 0
                cells.append((row, col, "f", (cf.value[1:], cached)))
            elif isinstance(cf.value, (int, float)):
                cells.append((row, col, "n", cf.value))
            else:
                cells.append((row, col, "s", str(cf.value)))
    dims = f"A1:{_col_letter(max_col_seen - 1)}{max_row_seen}"
    wb.close()
    wb_vals.close()
    return dims, cells


def _sheet_xml(dims: str, cells: list) -> bytes:
    rows: dict[int, list] = {}
    for row, col, kind, val in cells:
        rows.setdefault(row, []).append((col, kind, val))
    row_xml = []
    for r in sorted(rows):
        cell_xml = []
        for col, kind, val in sorted(rows[r]):
            ref = f"{_col_letter(col - 1)}{r}"
            if kind == "s":
                cell_xml.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(val)}</t></is></c>')
            elif kind == "n":
                cell_xml.append(f'<c r="{ref}"><v>{val}</v></c>')
            else:
                formula, cached = val
                cell_xml.append(f'<c r="{ref}"><f>{escape(formula)}</f><v>{cached}</v></c>')
        row_xml.append(f'<row r="{r}">' + "".join(cell_xml) + "</row>")
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<worksheet xmlns="{NS}"><dimension ref="{dims}"/><sheetData>' + "".join(row_xml) +
        "</sheetData></worksheet>"
    ).encode("utf-8")


def splice(historical_path: str, reference_path: str, output_path: str,
           source_sheet: str = BUDGET_SHEET_NAME) -> dict:
    if os.path.exists(output_path):
        raise SystemExit(f"refusing to overwrite existing output path: {output_path}")

    zin = zipfile.ZipFile(historical_path, "r")
    names = zin.namelist()
    files = {n: zin.read(n) for n in names}
    zin.close()

    wbx = files["xl/workbook.xml"].decode("utf-8")
    if re.search(rf'name="{re.escape(BUDGET_SHEET_NAME)}"', wbx):
        raise SystemExit(f"{historical_path} already has a '{BUDGET_SHEET_NAME}' sheet -- refusing to splice a second one")
    rels = files["xl/_rels/workbook.xml.rels"].decode("utf-8")
    ct = files["[Content_Types].xml"].decode("utf-8")

    existing_sheet_nums = [int(m.group(1)) for n in files
                           if (m := re.match(r"xl/worksheets/sheet(\d+)\.xml$", n))]
    next_num = max(existing_sheet_nums, default=0) + 1
    existing_rids = [int(m.group(1)) for m in re.finditer(r'Id="rId(\d+)"', rels)]
    next_rid = max(existing_rids, default=0) + 1
    existing_sheet_ids = [int(m.group(1)) for m in re.finditer(r'<sheet [^>]*sheetId="(\d+)"', wbx)]
    next_sheet_id = max(existing_sheet_ids, default=0) + 1

    dims, cells = _read_reference_budget_sheet(reference_path, source_sheet)
    sheet_part = f"xl/worksheets/sheet{next_num}.xml"
    files[sheet_part] = _sheet_xml(dims, cells)

    # xmlns:r is redeclared on the <sheet> element itself (not assumed to already be bound on
    # <workbook>) -- found live in this tool's own test fixtures, 2026-11-05: a minimal openpyxl-
    # authored workbook.xml binds the `r` prefix LOCALLY on each existing <sheet> tag, not on
    # <workbook>, so a new <sheet> tag omitting it is invalid XML even though the file otherwise
    # already uses r:id elsewhere. Harmless to redeclare when an ancestor already binds it too.
    new_sheet_tag = (f'<sheet xmlns:r="{RNS}" name={quoteattr(BUDGET_SHEET_NAME)} '
                     f'sheetId="{next_sheet_id}" r:id="rId{next_rid}"/>')
    wbx = wbx.replace("</sheets>", new_sheet_tag + "</sheets>")
    files["xl/workbook.xml"] = wbx.encode("utf-8")

    rels = rels.replace("</Relationships>",
                        f'<Relationship Id="rId{next_rid}" Type="{RNS}/worksheet" Target="worksheets/sheet{next_num}.xml"/></Relationships>')
    files["xl/_rels/workbook.xml.rels"] = rels.encode("utf-8")

    ct = ct.replace("</Types>", f'<Override PartName="/{sheet_part}" ContentType="{SHEET_CT}"/></Types>')
    files["[Content_Types].xml"] = ct.encode("utf-8")

    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for n, b in files.items():
            zout.writestr(n, b)

    # ---- self-check: every ORIGINAL member must be byte-for-byte identical in the output; only
    # the 3 bookkeeping parts may differ, and exactly one new part (the budget sheet) may appear.
    zin2 = zipfile.ZipFile(historical_path, "r")
    zout2 = zipfile.ZipFile(output_path, "r")
    changed_originals = []
    allowed_to_change = {"xl/workbook.xml", "xl/_rels/workbook.xml.rels", "[Content_Types].xml"}
    for n in zin2.namelist():
        if n in allowed_to_change:
            continue
        if zin2.read(n) != zout2.read(n):
            changed_originals.append(n)
    new_members = set(zout2.namelist()) - set(zin2.namelist())
    zin2.close()
    zout2.close()

    problems = []
    if changed_originals:
        problems.append(f"these pre-existing ZIP members changed bytes (must never happen): {changed_originals}")
    if new_members != {sheet_part}:
        problems.append(f"expected exactly one new member ({sheet_part!r}), got {sorted(new_members)}")

    check_wb = openpyxl.load_workbook(output_path, read_only=True, data_only=True)
    if BUDGET_SHEET_NAME not in check_wb.sheetnames:
        problems.append(f"'{BUDGET_SHEET_NAME}' sheet is missing after splice")
    check_wb.close()

    if problems:
        os.remove(output_path)
        raise SystemExit("splice self-check FAILED, output removed:\n  " + "\n  ".join(problems))

    return {"output_path": output_path, "sheet_count_before": len(existing_sheet_nums),
           "budget_sheet_dims": dims, "budget_sheet_part": sheet_part}


def main():
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    historical_path, reference_path, output_path = sys.argv[1:4]
    result = splice(historical_path, reference_path, output_path)
    print(f"OK: wrote {result['output_path']}")
    print(f"  every pre-existing ZIP member verified byte-identical")
    print(f"  '{BUDGET_SHEET_NAME}' spliced in as {result['budget_sheet_part']}, dims={result['budget_sheet_dims']}")


if __name__ == "__main__":
    main()
