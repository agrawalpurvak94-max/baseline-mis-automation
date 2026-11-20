"""Assembles the WF-1-shaped RAW TB workbook for the Full SAP Export execution mode, from:

  * the SAP trial balance the Finance user uploaded (WF-0's own `RAW_TB` input, columns A:M:
    Nature / CoCd / G/L acct / Short Text / Crcy / Balance Carryforward / Debit / Credit /
    Accumulated balance / Total / Total from TB Current month / Difference), and
  * WF-0.2's own RELEASED, published, hash-verified output workbook (`MIS_WF0_RAWTB_*_RELEASED.xlsx`),
    whose `WF0 Working` sheet carries the per-profit-centre plant columns N:AB that WF-0 computes
    from FBL3N + KE5Z, plus the AC reconciliation value.

Why this exists (found by inspection 2026-11-14, not assumed): WF-0.2's published workbook was never
built to be read by WF-1. WF-1 (`mis_wf1_inputs.py`) requires the RAW TB header on ROW 5 with data
from ROW 6 and an exact column-L label ("Total from TB Current month"); WF-0.2's `WF0 Working` sheet
puts its header on ROW 1, data from ROW 2, and leaves column L blank. The two halves of the pipeline
were built independently -- WF-1 has only ever consumed a client-prepared RAW TB.

This module adds NO business rule. The composition it performs is the one the project already
documents (`docs/implementation/03_RAW_TB_OFFLINE_BASELINE.md`: "inputs: the two SAP dumps + RAW TB
columns A:M; reference output: RAW TBL N:AB"): A:M are copied VERBATIM from the user's own SAP TB,
N:AB and AC are copied VERBATIM (cached values) from WF-0.2's released output. Nothing is computed,
rounded, re-classified or defaulted. Every mismatch between the two inputs FAILS CLOSED:

  * WF-0.2 output not released (`WF0 Run` -> `released (proceed)` != TRUE), or wrong sheet set;
  * the SAP TB header is not on row 5 or does not carry `G/L acct` in column D;
  * a GL is duplicated, or present in one input and not the other;
  * any G..J amount differs between the SAP TB and WF-0.2's own copy of it (proves WF-0.2 was run
    on THIS exact TB, not an unrelated historical one).

Verified on real data (2026-11-14): the 2026-08 dev SAP set + its definitive WF-0.2 v2 output
(`MED-MIS-20261024-181126-e4fd86`) assemble to a RAW TB whose 362 GLs and 5,430 plant cells match the
client's own `April RAW TB.xlsx` exactly (0 mismatches) -- see tests/test_mis_ui_dual_mode.py.
"""
from __future__ import annotations

import hashlib
import io
import zipfile
from xml.sax.saxutils import escape, quoteattr

import openpyxl

WF0_SHEETS = ["WF0 Aggregated Source", "WF0 Working", "WF0 Validation", "WF0 Run"]
UNIT_ORDER = ["1410", "1120", "1130", "1150", "1460", "1700", "1715", "1799",
              "1000", "1010", "1900", "1910", "1170", "1180", "1510"]
OUTPUT_SHEET = "RAW TB"
TB_HEADER_ROW = 5                 # WF-1 HEADER_ROW
TB_FIRST_DATA_ROW = 6             # WF-1 FIRST_DATA_ROW
LAST_TB_COL = 13                  # M
GL_IDX = 3                        # column D, 0-based
AMOUNT_IDX = (6, 7, 8, 9)         # G..J, 0-based
UNIT_FIRST_IDX, RECON_IDX = 13, 28  # N (0-based) .. AB, then AC
AMOUNT_TOLERANCE = 1e-6           # identity check only (same source numbers), not a business tolerance
MAX_SCAN_ROWS = 5000


class AssemblyError(Exception):
    """The two inputs cannot be combined faithfully; nothing is written."""


def _norm(v) -> str:
    return " ".join(str(v or "").split()).lower()


def _gl(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)) and float(v) == int(v):
        return int(v)
    s = str(v).strip()
    return int(s) if s.isdigit() else None


def _num(v) -> float:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0


def _read_tb(tb_bytes: bytes):
    """-> (preamble rows 1..5, data rows), each 13 cells in the RAW TB A:M layout.

    2026-11-14 (layout tolerance): the header row is LOCATED by name (tools/input_layout.py) and columns
    B..M are MAPPED by their header names, instead of requiring the header on row 5 and every column in
    its fixed position -- the same tolerance WF-0's own SQL loader already has for this file. A missing,
    duplicated or ambiguous header, a malformed G/L account or a non-numeric amount stops the assembly."""
    import input_layout  # lazy: input_layout itself imports this module
    try:
        m, title, names = input_layout.read_matrix(tb_bytes)
    except Exception as e:  # noqa: BLE001
        raise AssemblyError(f"the SAP trial balance is not a readable .xlsx workbook: {e}") from e
    if len(names) != 1:
        raise AssemblyError(f"the SAP trial balance must contain exactly one worksheet, found {names}")
    try:
        rep = input_layout.analyse_raw_tb(tb_bytes, title, plants=False, what="SAP trial balance", matrix=m)
    except input_layout.LayoutError as e:
        raise AssemblyError("; ".join(e.problems)) from e
    cells = input_layout.canonical_rows(m, rep)
    preamble = [[cells.get((r, c)) for c in range(1, LAST_TB_COL + 1)] for r in range(1, TB_HEADER_ROW + 1)]
    data = [[cells.get((r, c)) for c in range(1, LAST_TB_COL + 1)]
            for r in range(TB_FIRST_DATA_ROW, TB_FIRST_DATA_ROW + rep["data_rows"])]
    return preamble, data


def _read_wf0(wf0_bytes: bytes):
    try:
        wb = openpyxl.load_workbook(io.BytesIO(wf0_bytes), read_only=True, data_only=True)
    except Exception as e:  # noqa: BLE001
        raise AssemblyError(f"the WF-0.2 output is not a readable .xlsx workbook: {e}") from e
    try:
        if wb.sheetnames != WF0_SHEETS:
            raise AssemblyError(f"the WF-0.2 output has an unexpected sheet set {wb.sheetnames} (expected {WF0_SHEETS})")
        run = {str(r[0]): r[1] for r in wb["WF0 Run"].iter_rows(min_row=2, max_col=2, values_only=True) if r and r[0]}
        ws = wb["WF0 Working"]
        header, data = None, []
        for n, row in enumerate(ws.iter_rows(min_row=1, max_row=MAX_SCAN_ROWS, max_col=RECON_IDX + 1, values_only=True), 1):
            row = list(row) + [None] * (RECON_IDX + 1 - len(row))
            if n == 1:
                header = row
            elif _gl(row[GL_IDX]) is not None:
                data.append(row)
    finally:
        wb.close()
    if str(run.get("released (proceed)", "")).upper() != "TRUE":
        raise AssemblyError("the WF-0.2 output is NOT released (released (proceed) != TRUE) -- it must not feed WF-1")
    units = [str(_gl(v)) if _gl(v) is not None else str(v) for v in header[UNIT_FIRST_IDX:UNIT_FIRST_IDX + len(UNIT_ORDER)]]
    if units != UNIT_ORDER:
        raise AssemblyError(f"the WF-0.2 output's plant columns are {units}, expected {UNIT_ORDER}")
    return run, data


def _col(c: int) -> str:
    s = ""
    while c:
        c, r = divmod(c - 1, 26)
        s = chr(65 + r) + s
    return s


_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_RNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PNS = "http://schemas.openxmlformats.org/package/2006/relationships"


def _xlsx_bytes(sheet: str, cells: dict) -> bytes:
    """A minimal one-sheet OOXML workbook written directly, so every number is serialised with
    repr() -- the shortest string that round-trips the exact IEEE double. openpyxl's writer uses
    '%.16g' (measured 2026-11-14: 351.59999999999997 is written as 351.6), which would make the
    'verbatim' claim of this module false in the 16th-17th significant digit. Same technique as
    tools/splice_budget_sheet._sheet_xml. Unknown cell types fail closed."""
    rows: dict[int, list] = {}
    for (r, c), v in cells.items():
        rows.setdefault(r, []).append((c, v))
    out = []
    for r in sorted(rows):
        xs = []
        for c, v in sorted(rows[r]):
            ref = f"{_col(c)}{r}"
            if isinstance(v, bool):
                xs.append(f'<c r="{ref}" t="b"><v>{int(v)}</v></c>')
            elif isinstance(v, int):
                xs.append(f'<c r="{ref}"><v>{v}</v></c>')
            elif isinstance(v, float):
                if v != v or v in (float("inf"), float("-inf")):
                    raise AssemblyError(f"cell {ref} holds a non-finite number")
                xs.append(f'<c r="{ref}"><v>{repr(v)}</v></c>')
            elif isinstance(v, str):
                xs.append(f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(v)}</t></is></c>')
            else:
                raise AssemblyError(f"cell {ref} holds an unsupported value type {type(v).__name__}")
        out.append(f'<row r="{r}">{"".join(xs)}</row>')
    last_r = max(rows) if rows else 1
    last_c = max((c for (_, c) in cells), default=1)
    sheet_xml = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<worksheet xmlns="{_NS}">'
                 f'<dimension ref="A1:{_col(last_c)}{last_r}"/><sheetData>{"".join(out)}</sheetData></worksheet>')
    parts = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '</Types>'),
        "_rels/.rels": (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{_PNS}">'
            f'<Relationship Id="rId1" Type="{_RNS}/officeDocument" Target="xl/workbook.xml"/></Relationships>'),
        "xl/workbook.xml": (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<workbook xmlns="{_NS}" xmlns:r="{_RNS}">'
            f'<sheets><sheet name={quoteattr(sheet)} sheetId="1" r:id="rId1"/></sheets></workbook>'),
        "xl/_rels/workbook.xml.rels": (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{_PNS}">'
            f'<Relationship Id="rId1" Type="{_RNS}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>'),
        "xl/worksheets/sheet1.xml": sheet_xml,
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, xml in parts.items():
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))   # fixed: same inputs -> same bytes
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, xml.encode("utf-8"))
    return buf.getvalue()


def assemble(tb_bytes: bytes, wf0_bytes: bytes) -> tuple[bytes, dict]:
    """-> (xlsx bytes of a one-sheet 'RAW TB' workbook in WF-1's layout, report). Raises AssemblyError."""
    preamble, tb_rows = _read_tb(tb_bytes)
    run, wf0_rows = _read_wf0(wf0_bytes)

    tb_gls = [_gl(r[GL_IDX]) for r in tb_rows]
    wf0_by_gl: dict[int, list] = {}
    for r in wf0_rows:
        g = _gl(r[GL_IDX])
        if g in wf0_by_gl:
            raise AssemblyError(f"GL {g} appears more than once in the WF-0.2 output")
        wf0_by_gl[g] = r
    if len(set(tb_gls)) != len(tb_gls):
        dup = sorted({g for g in tb_gls if tb_gls.count(g) > 1})
        raise AssemblyError(f"GL(s) duplicated in the SAP trial balance: {dup[:10]}")
    only_tb, only_wf0 = sorted(set(tb_gls) - set(wf0_by_gl)), sorted(set(wf0_by_gl) - set(tb_gls))
    if only_tb or only_wf0:
        raise AssemblyError(f"the SAP trial balance and the WF-0.2 output cover different GLs "
                            f"(only in TB: {only_tb[:10]}; only in WF-0.2: {only_wf0[:10]})")
    for r in tb_rows:
        w = wf0_by_gl[_gl(r[GL_IDX])]
        for i in AMOUNT_IDX:
            if abs(_num(r[i]) - _num(w[i])) > AMOUNT_TOLERANCE:
                raise AssemblyError(f"GL {_gl(r[GL_IDX])}: column {chr(65 + i)} is {r[i]} in the SAP trial balance but "
                                    f"{w[i]} in the WF-0.2 output -- WF-0.2 was not run on this trial balance")

    cells: dict[tuple[int, int], object] = {}
    for n, row in enumerate(preamble, 1):
        for c, v in enumerate(row, 1):
            if v is not None:
                cells[(n, c)] = v
    for k, unit in enumerate(UNIT_ORDER):
        cells[(TB_HEADER_ROW, UNIT_FIRST_IDX + 1 + k)] = int(unit)
    cells[(TB_HEADER_ROW, RECON_IDX + 1)] = "Reconciliation"
    plant_cells = 0
    for n, r in enumerate(tb_rows, TB_FIRST_DATA_ROW):
        for c, v in enumerate(r, 1):
            if v is not None:
                cells[(n, c)] = v
        w = wf0_by_gl[_gl(r[GL_IDX])]
        for idx in range(UNIT_FIRST_IDX, UNIT_FIRST_IDX + len(UNIT_ORDER)):
            if isinstance(w[idx], (int, float)) and not isinstance(w[idx], bool):
                cells[(n, idx + 1)] = w[idx]
                plant_cells += 1
        if isinstance(w[RECON_IDX], (int, float)) and not isinstance(w[RECON_IDX], bool):
            cells[(n, RECON_IDX + 1)] = w[RECON_IDX]
    data = _xlsx_bytes(OUTPUT_SHEET, cells)
    report = {
        "rows": len(tb_rows), "plant_cells": plant_cells,
        "wf0_run_id": run.get("run_id"), "wf0_period": run.get("period"), "wf0_status": run.get("wf02_status"),
        "sap_tb_sha256": hashlib.sha256(tb_bytes).hexdigest(), "wf0_output_sha256": hashlib.sha256(wf0_bytes).hexdigest(),
        "assembled_sha256": hashlib.sha256(data).hexdigest(), "assembled_bytes": len(data), "sheet": OUTPUT_SHEET,
    }
    return data, report
