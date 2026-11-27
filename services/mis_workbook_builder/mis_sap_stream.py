"""Streaming reader for the SAP exports -- the one place that turns .xlsx bytes into MIS staging rows.

WHY (2026-11-26, Full MIS Processing performance). A real cumulative FBL3N export is now 220,495 rows x 80 used
columns (September 2026; April was 35,842 and each month is a superset of the one before it). The Full MIS path used
to walk that same file FOUR times, each walk materialising every cell as a Python object:

    tools/input_layout.analyse_sap   calamine -> a 220,495 x 80 matrix (17.6 M objects)           11.4 s
    tools/input_layout.sap_copy      that matrix -> a 2.76 M-entry {(r,c): v} dict -> sheet XML
                                     -> the written file READ BACK into a second full matrix
                                     -> 2.76 M cell comparisons                                  30.6 s
    mis_wf0_raw_tb.intake            openpyxl re-read of the same bytes -> 220,491 text rows
                                     -> 36.0 MB of JSON batch strings                             84.3 s
    (then the same intake again inside WF-0.1, through n8n, for real)

Measured on the real September file, this machine, 2026-11-26: 126.2 s for the FBL3N alone, and the UI throws the
third step's 36 MB result away -- it only wants the sheet name, the row count and "is this really an FBL3N".
Peak memory, not CPU, is what made the live runs worse still (12 m 49 s of validation for submission c106382e):
the matrix, the cell dict, the read-back matrix and the JSON strings are all live at the same time on a laptop that
is also running SQL Server, n8n and two other containers.

WHAT THIS MODULE DOES. One pass, one row in memory at a time, no intermediate representation:

    open_sheet(b, sheet=None, width=None, errors=None)
                         -> (title, sheet_names, iterator of rows)   rows exactly as openpyxl's own
                            values_only iteration would produce them (see normalise() below)
    read_text_rows(b, cell_text, max_cols, sheet=None)
                         -> (title, sheet_names, list of text rows) exactly as mis_wf0_raw_tb.intake builds
                            them, with the intake's own refusals; this is WF-0's fast reader
    probe(matrix, key, scan_rows, norm, skip_rows=0)
                         -> the facts WF-0's intake reports (row count, file kind, widest row), computed from a
                            matrix ALREADY read, with no JSON built and no second read -- what the UI pre-check
                            actually needs
    batches(rows, batch_size)
                         -> those rows as the intake's JSON batches, built one batch at a time
    sheet_geometry / content_bound / error_cells
                         -> the three facts that decide whether the fast path is safe for a given sheet, and
                            bound the openpyxl fallback when it is not

NOTHING HERE DECIDES A BUSINESS OUTCOME. It reproduces, value for value, what mis_wf0_raw_tb.intake already
produces from the same bytes -- same row numbering (1-based sheet rows), same cell text (_cell_text), same
trailing-empty-cell trimming, same trailing-blank-row trimming, same refusals (wrong kind, too many columns).
tests/test_mis_sap_stream.py pins that equivalence against the unchanged intake on real exports.

The value normalisation below is MOVED here verbatim from tools/input_layout._open_calamine (2026-11-25), which
had already been verified cell by cell against openpyxl on 10 real FBL3N/KE5Z exports plus the owner-supplied
RAW TB, with 0 value or type differences. input_layout now imports it from here, so there is ONE copy of it.
"""
from __future__ import annotations

import io
import json
import re
import xml.etree.ElementTree as ET
import zipfile

from python_calamine import CalamineError, CalamineWorkbook  # noqa: F401  (CalamineError is re-exported)

_SSNS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REF_RE = re.compile(r"^([A-Z]{1,3})(\d+)$")


def _col0(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def error_cells(b: bytes) -> dict | None:
    """-> {(row, col0): '#REF!' ...} for every ERROR cell in a single-worksheet workbook; {} when there are none.
    None means "could not be determined" -- the caller must then use openpyxl, never guess.

    WHY THIS EXISTS (found 2026-11-26 by the parity harness, not assumed). python-calamine returns '' for an
    error cell: it does not expose the cached error text at all. The owner-supplied RAW TB carries a stray
    '#REF!' in AE520, about 150 rows below the last G/L row -- already documented in this project's own notes.
    openpyxl (data_only=True) returns the string '#REF!' there, so row 520 is the last NON-blank row and WF-0's
    intake stages 520 rows; calamine alone would see the row as blank, trim everything after row 367 and stage
    367. That is a real change to what WF-0 records (rows_in_file, the staged rows and 153 WF0_BLANK_ROW_EXCLUDED
    findings), so it is corrected here rather than tolerated: the error text is read straight out of the sheet XML
    and put back where calamine left a blank.

    Cost: a C-level byte search for 't="e"' over the decompressed sheet part, which finds nothing on every real
    FBL3N/KE5Z export (they are pure data) and costs nothing there. Only a file that genuinely HAS an error cell
    pays for the XML walk that extracts them.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(b)) as z:
            parts = [n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)]
            if len(parts) != 1:          # more than one worksheet: not a valid MIS input anyway, and resolving
                return None              # name -> part needs workbook.xml + rels. Fall back rather than guess.
            with z.open(parts[0]) as fh:
                found, tail = False, b""
                while True:
                    chunk = fh.read(1 << 20)
                    if not chunk:
                        break
                    if b't="e"' in tail + chunk:
                        found = True
                        break
                    tail = chunk[-8:]
                if not found:
                    return {}
            out = {}
            with z.open(parts[0]) as fh:
                for _ev, el in ET.iterparse(fh, events=("end",)):
                    if el.tag == _SSNS + "c":
                        if el.get("t") == "e":
                            m = _REF_RE.match(el.get("r") or "")
                            v = el.find(_SSNS + "v")
                            if m and v is not None and v.text:
                                out[(int(m.group(2)), _col0(m.group(1)))] = v.text
                        el.clear()
                    elif el.tag == _SSNS + "row":
                        el.clear()
            return out
    except (zipfile.BadZipFile, KeyError, ET.ParseError, OSError):
        return None


def normalise(v):
    """calamine's cell value -> the value openpyxl's values_only iteration gives for the same cell.

    A truly blank cell comes back as '' from calamine (openpyxl gives None); normalised to None here so every
    caller -- which treats blank as `None or whitespace-only` in most places, but filters strictly on
    `is not None` in sap_copy()/canonical_rows() -- sees IDENTICAL values whichever engine produced them.

    calamine always returns a numeric cell as Python float, never int, regardless of whether the cell's own
    stored text had a decimal point (openpyxl preserves that distinction). A whole-number float is coerced to
    int here to match openpyxl's result for the overwhelmingly common case (every real file in this project --
    SAP's own exports and this project's own converter -- writes a bare integer with no decimal point for a
    GL/plant/document-number cell). Found 2026-11-25 via a real test failure: mis_wf1_inputs.py stringifies a
    cell verbatim (str(v)), so 1410 vs 1410.0 is a real, not cosmetic, difference downstream. Never changes the
    NUMERIC value, only whether Python calls it int or float -- a financial amount's value is unaffected.
    """
    if v == "":
        return None
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v


class UnreadableErrorCells(Exception):
    """The workbook may contain error cells whose text cannot be recovered -- use openpyxl for this file."""


class OutsideDeclaredDimension(Exception):
    """This sheet holds cells to the right of its own <dimension> -- use openpyxl for this file."""


def sheet_geometry(b: bytes) -> tuple[int | None, int | None]:
    """-> (columns, rows) of the worksheet's own <dimension ref>, or (None, None) if it cannot be read.

    openpyxl in read-only mode takes a worksheet's width and height from this tag, and it does NOT look outside
    it: a cell written to the right of the declared range is simply not returned. Found 2026-11-26 by the parity
    harness on the owner-supplied SAP trial balance, whose dimension is A1:AF1048334 (32 columns) while six real
    rows carry Finance's own side notes out at columns AP..AU -- 'Reclass of EPCG depreciation - March 25' and
    friends, the AD/AE-and-beyond side content this project's notes already describe as outside the RAW TB
    contract. openpyxl drops them, calamine reads them, so the two readers stage different rows for that file.

    This is used for two separate things, and only the first one changes anything:
      * read_text_rows() refuses the fast path (OutsideDeclaredDimension) for a sheet that has such content, so
        WF-0 keeps staging EXACTLY what it staged before. Changing what is recorded in stg.sap_export_row is not
        a performance decision.
      * the openpyxl fallback is bounded by the real last row instead of the declared one, which is what makes a
        520-row trial balance with a 1,048,334-row dimension stop taking ten seconds.
    """
    head = _sheet_head(b)
    if head is None:
        return None, None
    m = re.search(rb'<dimension ref="(?:[A-Z]{1,3}\d+:)?([A-Z]{1,3})(\d+)"', head)
    if not m:
        return None, None
    return _col0(m.group(1).decode()) + 1, int(m.group(2))


def _sheet_head(b: bytes, limit: int = 1 << 20) -> bytes | None:
    """The worksheet part up to and including its <sheetData> opening tag, or None if it cannot be read.

    Everything the schema allows before <sheetData> -- <dimension> among it -- is in here, so a <dimension> that
    is absent from this is absent from the file. 4 KB was the first attempt and was enough for every file then at
    hand; it is read up to `limit` now because <cols> blocks and <sheetViews> can be long, and a <dimension>
    missed for being a few bytes late would silently cost a file the fast path.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(b)) as z:
            parts = [n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)]
            if len(parts) != 1:
                return None
            with z.open(parts[0]) as fh:
                head = b""
                while len(head) < limit:
                    chunk = fh.read(1 << 16)
                    if not chunk:
                        break
                    head += chunk
                    if b"<sheetData" in head:
                        break
        return head
    except (zipfile.BadZipFile, KeyError, OSError):
        return None


def dimension_is_absent(b: bytes) -> bool | None:
    """True when the worksheet declares NO <dimension> at all; False when it declares one; None if unknowable.

    This distinction is worth a function of its own, and it was found by measurement (2026-11-26). The reason
    read_text_rows refuses a sheet whose content lies outside its declared <dimension> is that openpyxl cannot
    SEE such cells, so the two readers would stage different rows. When nothing is declared, there is no declared
    range for content to lie outside of -- openpyxl has nothing to bound its own iteration by either -- so the
    fast path is safe and refusing it only costs time.

    It costs real time: the largest real customer export in this project (the September 2026 FBL3N, 220,491 rows,
    12.7 MB) carries NO <dimension> -- it is written with inline strings by a non-Excel writer -- so treating
    "cannot read a dimension" as "must use openpyxl" sent exactly the biggest file down the slow path, 117 s
    instead of 23 s. Parity for that file was then proved row by row against openpyxl before this was relied on.
    """
    head = _sheet_head(b)
    if head is None:
        return None
    if b"<dimension" in head:
        return False
    # the schema puts <dimension> before <sheetData>; if the opening tag was reached, nothing was missed
    return b"<sheetData" in head or None


def open_sheet(b: bytes, sheet: str | None = None, width: int | None = None, errors: dict | None = None):
    """-> (sheet title, [sheet names], iterator of rows). One row is built at a time; the sheet is never
    materialised. Raises CalamineError if the bytes are not a workbook calamine can open.

    `width`: pad/truncate every row to exactly this many columns (what openpyxl's max_col=<width> does).
    None (the default) gives the sheet's own width measured from column A -- what openpyxl's read-only
    iter_rows(values_only=True) returns without max_col, which is what the intake contract is written against.

    calamine's own iter_rows() is NOT anchored at column A: it silently trims to the sheet's actual used COLUMN
    range (ws.start[1]), while it already auto-pads leading/internal blank ROWS to their true row position. The
    leading columns are padded back here. (Found 2026-11-25: a canonical RAW TB copy never uses column A, so
    every column came back shifted left by one. Re-padding the ROW axis as well is WRONG -- iter_rows() already
    includes those rows -- and shifted every row down instead.)

    `errors`: {(row, col0): error text} to put back where calamine left a blank -- see error_cells(). Pass it
    explicitly, or leave it None to have it worked out here. A workbook whose error cells cannot be determined
    raises UnreadableErrorCells so the caller uses openpyxl instead of silently losing them.
    """
    if errors is None:
        errors = error_cells(b)
        if errors is None:
            raise UnreadableErrorCells("the error cells of this workbook could not be read")
    wb = CalamineWorkbook.from_filelike(io.BytesIO(b))
    names = list(wb.sheet_names)
    ws = wb.get_sheet_by_name(sheet) if sheet else wb.get_sheet_by_index(0)
    col_offset = ws.start[1] if ws.height else 0
    pad = [None] * col_offset
    err_rows = {r for r, _c in errors} if errors else set()
    last_err_row = max(err_rows) if err_rows else 0

    def rows():
        n = 0
        for row in ws.iter_rows():
            n += 1
            r = pad + [normalise(v) for v in row]
            if n in err_rows:
                for (er, ec), txt in errors.items():
                    if er == n:
                        if ec >= len(r):
                            r += [None] * (ec + 1 - len(r))
                        r[ec] = txt
            if width is not None:
                del r[width:]                                  # openpyxl's max_col=<width> truncates ...
                if len(r) < width:
                    r += [None] * (width - len(r))             # ... and always pads back up to it
            yield r
        # calamine stops at the sheet's last row that holds a VALUE; an error cell is not one of those, so a
        # file whose only content past that point is an error cell (the RAW TB's stray '#REF!') needs those
        # rows emitted here, exactly as openpyxl's dimension-driven iteration emits them.
        while n < last_err_row:
            n += 1
            r = [None] * (width or 0)
            for (er, ec), txt in errors.items():
                if er == n:
                    if ec >= len(r):
                        r += [None] * (ec + 1 - len(r))
                    r[ec] = txt
            if width is not None:
                del r[width:]
                if len(r) < width:
                    r += [None] * (width - len(r))
            yield r

    return ws.name, names, rows()


# --------------------------------------------------------------------------------------------------------------
# the intake contract, streamed
# --------------------------------------------------------------------------------------------------------------
def _trim(cells: list) -> list:
    """Drop trailing empty cells -- mis_wf0_raw_tb.intake's own `while cells and cells[-1] in (None, "")` loop."""
    while cells and cells[-1] in (None, ""):
        cells.pop()
    return cells


def content_bound(b: bytes, sheet: str | None = None) -> int | None:
    """The last sheet row that can possibly hold anything openpyxl would report as non-blank: the last row with a
    VALUE (calamine) or with an ERROR cell (error_cells). openpyxl cannot see past the <dimension> and cannot see
    a cell calamine missed, so capping its max_row here provably drops only rows it would have returned blank --
    and those are trimmed by the intake anyway. None = could not be determined; do not cap."""
    errs = error_cells(b)
    if errs is None:
        return None
    try:
        wb = CalamineWorkbook.from_filelike(io.BytesIO(b))
        ws = wb.get_sheet_by_name(sheet) if sheet else wb.get_sheet_by_index(0)
        return max([ws.height] + [r for r, _c in errs])
    except CalamineError:
        return None


def read_text_rows(b: bytes, cell_text, max_cols: int, sheet: str | None = None):
    """-> (sheet title, [sheet names], list of text rows) exactly as mis_wf0_raw_tb.intake builds them:
    cells as text via `cell_text`, trailing empty cells trimmed, trailing blank rows dropped.

    `cell_text` is passed in (mis_wf0_raw_tb._cell_text) rather than copied, so there is no second definition of
    how a cell becomes text. Raises ValueError("row %d has %d populated columns...") with the same row number
    and wording the intake uses, so its caller can raise its own IntakeError unchanged.

    Only ONE row object exists at a time while reading; the returned list is the single unavoidable copy (SQL is
    sent whole batches, and the row count has to be known before the first batch is built).
    """
    width, _rows = sheet_geometry(b)
    if width is None:
        # No usable declared dimension. If the sheet declares NONE, there is nothing for content to lie outside
        # of and openpyxl is equally unbounded, so the fast path is safe (dimension_is_absent). Anything else --
        # a dimension present but unparseable, or a part that cannot be read at all -- goes to openpyxl.
        if dimension_is_absent(b) is not True:
            raise OutsideDeclaredDimension("the worksheet's declared dimension could not be read")
    title, names, rows = open_sheet(b, sheet)
    out: list[list] = []
    for row in rows:
        cells = _trim([cell_text(v) for v in row])
        if width is not None and len(cells) > width:
            # a cell to the right of the declared dimension: openpyxl would not return it, so this file must go
            # through openpyxl or WF-0 would start staging content it has never staged (see sheet_geometry)
            raise OutsideDeclaredDimension("row %d has content at column %d, past the declared width %d"
                                           % (len(out) + 1, len(cells), width))
        if len(cells) > max_cols:
            raise ValueError("row %d has %d populated columns; at most %d are supported"
                             % (len(out) + 1, len(cells), max_cols))
        out.append(cells)
    while out and not out[-1]:
        out.pop()
    return title, names, out


def find_kind_header(rows: list, key: str, scan_rows: int, norm) -> bool:
    """intake's own file-kind test: is `key` one of the normalised cells of the first `scan_rows` rows?"""
    return any(key in [norm(c) for c in rows[i]] for i in range(min(scan_rows, len(rows))))


def batches(rows: list, batch_size: int):
    """The intake's `batches` list, built one batch at a time (the whole 36 MB of JSON is never held twice)."""
    out = []
    for n, k in enumerate(range(0, len(rows), batch_size)):
        staged = [{"row": i + 1, "cells": c} for i, c in enumerate(rows[k:k + batch_size], start=k)]
        out.append({"batch_no": n + 1, "rows_json": json.dumps(staged, separators=(",", ":"))})
    return out


# --------------------------------------------------------------------------------------------------------------
# the cheap pre-check: the intake's FACTS without its payload
# --------------------------------------------------------------------------------------------------------------
def probe(matrix: list, key: str, scan_rows: int, norm, skip_rows: int = 0) -> dict:
    """The three things the Finance UI's pre-check wants from a SAP export -- how many rows the loader will read,
    and whether the file is of the kind it was uploaded as -- computed from a matrix that has ALREADY been read
    (tools/input_layout.analyse_sap returns it), so the file is never opened a second time and no JSON is built.

    `matrix` rows may be padded to a fixed width (analyse_sap pads to 80); the padding is ignored here exactly as
    the intake's own trailing-cell trim ignores it, so `rows_in_file` is the number the intake itself would report.
    Measured by counting, never by copying: a 220,495 x 80 matrix would otherwise be duplicated cell for cell.
    Verified against the unchanged intake on the real exports by tests/test_mis_sap_stream.py.

    One documented difference, and the reason this number is reported to Finance as information and never used as
    a control total: tools/input_layout.read_matrix (which produced `matrix`) stops after 2,000 consecutive blank
    rows, so a file with a blank gap that wide in the MIDDLE would be counted short here. WF-0's own intake has no
    such cut-off, and WF-0's completeness assertion (usp_stage_input_file -> OPMIS_STG_COUNT_MISMATCH) compares
    its OWN count against its own staged rows, never against this one.

    `skip_rows`: the leading rows that will NOT reach the intake. tools/input_layout.sap_copy writes WF-0's copy
    with `rep["drop_leading_rows"]` title/blank rows left out and every other row verbatim, so the file the intake
    actually reads is this matrix from that offset -- which is what has to be probed, not the upload.
    """
    blank = (None, "")
    n = len(matrix)
    while n > skip_rows and all(v in blank for v in matrix[n - 1]):
        n -= 1
    widest = 0
    for i in range(skip_rows, n):
        row = matrix[i]
        w = len(row)
        while w and row[w - 1] in blank:
            w -= 1
        if w > widest:
            widest = w
    head = [_trim(list(matrix[i])) for i in range(skip_rows, min(skip_rows + scan_rows, n))]
    return {"rows_in_file": max(0, n - skip_rows),
            "kind_ok": find_kind_header(head, key, scan_rows, norm),
            "max_cells": widest}
