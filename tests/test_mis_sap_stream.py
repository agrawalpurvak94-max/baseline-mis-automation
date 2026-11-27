"""The streaming SAP reader must produce EXACTLY what WF-0's openpyxl intake produced (2026-11-26).

The reader was introduced for speed only -- the real September FBL3N went from 77.9 s to 9.4 s -- so every test
here is an equivalence test against mis_wf0_raw_tb._read_rows_openpyxl, which is the ORIGINAL reader kept in place
untouched as the fallback. Nothing here asserts a business rule; it asserts that the fast path changed nothing.

OFFLINE: every workbook is built in memory by _xlsx() below. No SQL Server, no Docker, no subprocess, no file from
the workspace (which a fresh clone would not have). The equivalence on the REAL exports is a separate, on-demand
check -- tools/verify/sap_staging_bench.py and the parity harness recorded in
docs/migration/full-mis-performance-2026-11-26.md.
"""
from __future__ import annotations

import datetime
import io
import os
import sys
import zipfile

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (os.path.join(REPO, "services", "mis_workbook_builder"), os.path.join(REPO, "tools")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import mis_sap_stream as S          # noqa: E402
import mis_wf0_raw_tb as W          # noqa: E402

_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_RNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PNS = "http://schemas.openxmlformats.org/package/2006/relationships"


def _col(c: int) -> str:
    s = ""
    while c:
        c, r = divmod(c - 1, 26)
        s = chr(65 + r) + s
    return s


def _cell_xml(ref, v):
    """`v` may be a number, a string, None, or ('e', '#REF!') for a genuine ERROR cell."""
    if v is None:
        return ""
    if isinstance(v, tuple) and v[0] == "e":
        return f'<c r="{ref}" t="e"><v>{v[1]}</v></c>'
    if isinstance(v, bool):
        return f'<c r="{ref}" t="b"><v>{int(v)}</v></c>'
    if isinstance(v, (int, float)):
        return f'<c r="{ref}"><v>{v!r}</v></c>'
    return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{v}</t></is></c>'


def _xlsx(rows, sheet="Sheet1", dimension=None):
    """A minimal one-sheet .xlsx. `rows` = {row_number: {col_number: value}}; 1-based, gaps allowed."""
    body = []
    for r in sorted(rows):
        cells = "".join(_cell_xml(f"{_col(c)}{r}", v) for c, v in sorted(rows[r].items()))
        body.append(f'<row r="{r}">{cells}</row>')
    last_r = max(rows) if rows else 1
    last_c = max((c for cs in rows.values() for c in cs), default=1)
    dim = f"A1:{_col(last_c)}{last_r}" if dimension is None else dimension
    parts = {
        "[Content_Types].xml":
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '</Types>',
        "_rels/.rels":
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{_PNS}">'
            f'<Relationship Id="rId1" Type="{_RNS}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml":
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="{_NS}" xmlns:r="{_RNS}">'
            f'<sheets><sheet name="{sheet}" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels":
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{_PNS}">'
            f'<Relationship Id="rId1" Type="{_RNS}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml":
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="{_NS}">'
            + (f'<dimension ref="{dim}"/>' if dim else "")
            + f'<sheetData>{"".join(body)}</sheetData></worksheet>',
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, s in parts.items():
            z.writestr(n, s)
    return buf.getvalue()


def _fbl3n(extra=None, **kw):
    """A workbook shaped like an FBL3N export: the 'G/L acct' key header on row 1, data below it."""
    rows = {1: {1: "Pstng Date", 2: "G/L acct", 3: "Amount in local crcy", 4: "Profit Ctr"}}
    for i in range(2, 7):
        rows[i] = {1: "01.09.2026", 2: 5100000 + i, 3: 123.45 * i, 4: 1410}
    if extra:
        rows.update(extra)
    return _xlsx(rows, **kw)


def both(data):
    """-> (openpyxl result, streaming result); each is (sheet title, rows) or ('IntakeError', message)."""
    out = []
    for fn in (W._read_rows_openpyxl, W._read_rows):
        try:
            out.append(fn(data))
        except W.IntakeError as e:
            out.append(("IntakeError", str(e)))
    return out[0], out[1]


# ---------------------------------------------------------------------------------------------------------------
# equivalence
# ---------------------------------------------------------------------------------------------------------------
def test_plain_export_reads_identically():
    old, new = both(_fbl3n())
    assert old == new
    assert new[1][0][:2] == ["Pstng Date", "G/L acct"]


def test_whole_number_cell_is_an_int_in_both_readers():
    """1410 vs 1410.0 is a real downstream difference -- mis_wf1_inputs stringifies cells verbatim."""
    old, new = both(_fbl3n())
    assert old[1][1][3] == new[1][1][3] == "1410"


def test_trailing_empty_cells_are_trimmed_identically():
    old, new = both(_fbl3n(extra={7: {1: "01.09.2026", 2: 5100099, 8: None, 12: None}}))
    assert old == new
    assert len(new[1][6]) == 2                                 # row 7: the two None cells are not staged


def test_interior_blank_cell_is_none_not_empty_string_in_both():
    """A blank cell inside a row must stage as SQL NULL, not as ''. calamine returns '' for it."""
    old, new = both(_fbl3n(extra={7: {1: "01.09.2026", 3: 55.5}}))
    assert old == new
    assert new[1][6] == ["01.09.2026", None, "55.5"]           # row 7, column B skipped


def test_trailing_blank_rows_are_dropped_identically():
    old, new = both(_fbl3n(extra={9: {}, 10: {}, 11: {}}))
    assert old == new
    assert len(new[1]) == 6


def test_inflated_dimension_does_not_add_rows():
    """Real RAW TBs carry a dimension of A1:AF1048334 with only 520 real rows -- openpyxl walks every one of
    those rows (which is most of the 8 s it spends on a 520-row file); the row it STAGES must still be the
    same. A smaller inflation is used here so the offline suite stays fast."""
    old, new = both(_fbl3n(dimension="A1:AF5000"))
    assert old == new
    assert len(new[1]) == 6


def test_leading_blank_columns_are_padded_back():
    """calamine's iter_rows() trims unused LEADING columns; openpyxl counts from A."""
    rows = {1: {3: "G/L acct", 4: "Amount in local crcy"}, 2: {3: 5100001, 4: 9.5}}
    old, new = both(_xlsx(rows))
    assert old == new
    assert new[1][1][:3] == [None, None, "5100001"]


def test_date_cells_become_the_same_sap_text():
    """_cell_text renders a native date as dd.mm.yyyy; both readers must hand it the same datetime."""
    assert W._cell_text(datetime.datetime(2026, 9, 1)) == "01.09.2026"


def test_blank_worksheet_is_refused_by_both():
    old, new = both(_xlsx({1: {}}))
    assert old[1] == new[1] == []


# ---------------------------------------------------------------------------------------------------------------
# error cells: python-calamine returns '' for them and cannot expose the text (found by the parity harness)
# ---------------------------------------------------------------------------------------------------------------
def test_error_cell_is_preserved_and_keeps_the_rows_above_it():
    """The owner-supplied RAW TB has a stray '#REF!' ~150 rows below its data. openpyxl reports it, so that row
    is the last non-blank row and the blank rows above it are staged too; calamine alone would trim all of them
    and stage 153 rows fewer. The error text is read out of the sheet XML and put back."""
    data = _fbl3n(extra={20: {31: ("e", "#REF!")}})
    old, new = both(data)
    assert old == new, "the error cell changed the staged rows"
    assert len(new[1]) == 20
    assert new[1][19][30] == "#REF!"
    assert new[1][6] == []                                     # rows 7..19 staged as blank rows, as before


def test_error_cells_are_found_without_reading_the_sheet_twice():
    assert S.error_cells(_fbl3n()) == {}
    assert S.error_cells(_fbl3n(extra={20: {31: ("e", "#REF!")}})) == {(20, 30): "#REF!"}


def test_unreadable_error_cells_force_the_openpyxl_path(monkeypatch):
    """Fail safe, never guess: when the error cells of a workbook cannot be determined, the fast reader must
    refuse it and _read_rows must fall back to openpyxl rather than risk dropping an error cell."""
    data = _fbl3n()
    monkeypatch.setattr(S, "error_cells", lambda b: None)
    with pytest.raises(S.UnreadableErrorCells):
        S.open_sheet(data)
    assert W._read_rows(data) == W._read_rows_openpyxl(data)


def test_a_file_calamine_cannot_open_still_goes_through_openpyxl():
    """The fallback must keep accepting anything the original reader accepted."""
    assert S.error_cells(b"not a workbook at all") is None
    with pytest.raises(W.IntakeError) as e:
        W._read_rows(b"not a workbook at all")
    assert "not a readable .xlsx workbook" in str(e.value)


# ---------------------------------------------------------------------------------------------------------------
# the intake contract itself
# ---------------------------------------------------------------------------------------------------------------
def test_intake_result_is_unchanged_by_the_fast_reader():
    data = _fbl3n()
    res = W.intake("fbl3n", data, file_name="MIS_FBL3N_2026-09.xlsx")
    assert res["rows_in_file"] == 6
    assert res["sheet_name"] == "Sheet1"
    assert res["batch_count"] == 1
    assert '"row":1' in res["batches"][0]["rows_json"]
    assert res["bytes"] == len(data)


def test_intake_batching_matches_the_original_shape():
    rows = {1: {1: "G/L acct", 2: "Amount in local crcy"}}
    for i in range(2, 2502):
        rows[i] = {1: 5100000 + i, 2: 1.5}
    res = W.intake("fbl3n", _xlsx(rows), file_name="MIS_FBL3N_2026-09.xlsx", batch_size=1000)
    assert res["rows_in_file"] == 2501
    assert res["batch_count"] == 3
    assert [b["batch_no"] for b in res["batches"]] == [1, 2, 3]
    assert '"row":1001' in res["batches"][1]["rows_json"]
    assert '"row":2501' in res["batches"][2]["rows_json"]


def test_wrong_file_kind_is_still_refused_with_the_same_message():
    with pytest.raises(W.IntakeError) as e:
        W.intake("ke5z", _fbl3n(), file_name="MIS_KE5Z_2026-09.xlsx")
    assert str(e.value).startswith("WRONG_FILE_KIND")


def test_more_than_fifty_populated_columns_is_still_refused():
    rows = {1: {1: "G/L acct"}, 2: {c: f"v{c}" for c in range(1, 52)}}
    with pytest.raises(W.IntakeError) as e:
        W.intake("fbl3n", _xlsx(rows), file_name="MIS_FBL3N_2026-09.xlsx")
    assert "populated columns" in str(e.value)


# ---------------------------------------------------------------------------------------------------------------
# probe(): the UI pre-check's cheap stand-in for a full intake
# ---------------------------------------------------------------------------------------------------------------
def _matrix(data, width=80):
    _t, _n, rows = S.open_sheet(data, width=width)
    return list(rows)


def test_probe_reports_what_the_intake_would_report():
    data = _fbl3n()
    res = W.intake("fbl3n", data, file_name="MIS_FBL3N_2026-09.xlsx")
    k = W.KIND["fbl3n"]
    pr = S.probe(_matrix(data), k["key"], k["scan_rows"], W._intake_norm)
    assert pr["rows_in_file"] == res["rows_in_file"]
    assert pr["kind_ok"] is True
    assert pr["max_cells"] == 4


def test_probe_sees_the_wrong_kind():
    data = _fbl3n()
    k = W.KIND["ke5z"]
    assert S.probe(_matrix(data), k["key"], k["scan_rows"], W._intake_norm)["kind_ok"] is False


def test_probe_skip_rows_matches_the_copy_wf0_actually_receives():
    """A header on row 5 means sap_copy hands WF-0 a copy with 4 title rows left out; the probe has to measure
    THAT file, not the upload, or the row count it reports to Finance is 4 too high."""
    rows = {1: {1: "TRIAL BALANCE"}, 2: {}, 3: {}, 4: {},
            5: {1: "G/L acct", 2: "Amount in local crcy"}}
    for i in range(6, 16):
        rows[i] = {1: 5100000 + i, 2: 2.5}
    data = _xlsx(rows)
    k = W.KIND["fbl3n"]
    pr = S.probe(_matrix(data), k["key"], k["scan_rows"], W._intake_norm, skip_rows=4)
    assert pr["rows_in_file"] == 11                             # header + 10 data rows
    assert pr["kind_ok"] is True                                # the key header is row 1 of the copy
    assert S.probe(_matrix(data), k["key"], k["scan_rows"], W._intake_norm)["kind_ok"] is False


def test_probe_never_copies_the_matrix():
    """A 220,495 x 80 matrix must not be duplicated cell for cell just to count its rows."""
    m = _matrix(_fbl3n())
    before = [list(r) for r in m]
    S.probe(m, "g/l acct", 1, W._intake_norm)
    assert [list(r) for r in m] == before


# ---------------------------------------------------------------------------------------------------------------
# cells outside the declared <dimension>: openpyxl cannot see them, calamine can (found by the parity harness)
# ---------------------------------------------------------------------------------------------------------------
def test_content_past_the_declared_dimension_falls_back_to_openpyxl():
    """The owner-supplied SAP trial balance declares A1:AF1048334 (32 columns) but six rows carry Finance's side
    notes out at columns AP..AU. openpyxl does not return them; calamine does. Staging those cells would change
    what WF-0 records, so the fast reader must decline the file and the result must stay openpyxl's."""
    note = {1: "01.09.2026", 2: 5100003, 3: 1.5, 4: 1410, 40: "Reclass of EPCG depreciation - March 25"}
    data = _fbl3n(extra={3: note}, dimension="A1:D6")
    with pytest.raises(S.OutsideDeclaredDimension):
        S.read_text_rows(data, W._cell_text, W.MAX_COLS)
    old, new = both(data)
    assert old == new
    assert len(new[1][2]) == 4                                 # the out-of-dimension note is NOT staged
    assert "Reclass" not in str(new[1])


def test_sheet_geometry_reads_the_declared_width_and_height():
    assert S.sheet_geometry(_fbl3n(dimension="A1:AF1048334")) == (32, 1048334)
    assert S.sheet_geometry(_fbl3n()) == (4, 6)
    assert S.sheet_geometry(b"not a workbook") == (None, None)


def test_a_sheet_with_no_dimension_tag_takes_the_fast_path_and_still_matches_openpyxl():
    """Changed 2026-11-26 after measuring it. This used to fall back, on the reasoning that an unreadable
    dimension is unsafe. But the ONLY reason a declared dimension matters is that openpyxl cannot see cells
    outside it -- and when nothing is declared there is no outside, and openpyxl is equally unbounded.

    It was costing the largest real file in the project the fast path: the September 2026 FBL3N (220,491 rows,
    12.7 MB) declares no <dimension> at all -- it is written with inline strings by a non-Excel writer -- so it
    read in 117 s instead of 23 s. Parity on that real file was proved row by row against openpyxl before this
    was changed; this test pins the same thing on a built-in-memory workbook, including a row whose content
    reaches far past where any dimension would have been declared."""
    far = {1: "01.09.2026", 2: 5100003, 3: 1.5, 4: 1410, 40: "a note way out at column AN"}
    for data in (_fbl3n(dimension=""), _fbl3n(extra={3: far}, dimension="")):
        assert S.sheet_geometry(data) == (None, None)
        assert S.dimension_is_absent(data) is True
        title, names, rows = S.read_text_rows(data, W._cell_text, W.MAX_COLS)   # no refusal
        assert names == ["Sheet1"] and title == "Sheet1"
        assert (title, rows) == W._read_rows_openpyxl(data)                     # ... and identical output
        assert W._read_rows(data) == W._read_rows_openpyxl(data)


def test_a_dimension_that_is_present_but_unreadable_still_falls_back(monkeypatch):
    """The distinction is 'declares none' vs 'declares something we could not use'. Only the first is safe, so
    the second must keep refusing the fast path -- the case this whole mechanism exists for."""
    data = _fbl3n()
    assert S.dimension_is_absent(data) is False                 # it does declare one
    monkeypatch.setattr(S, "sheet_geometry", lambda b: (None, None))   # ... but it cannot be used
    with pytest.raises(S.OutsideDeclaredDimension):
        S.read_text_rows(data, W._cell_text, W.MAX_COLS)
    assert W._read_rows(data) == W._read_rows_openpyxl(data)     # and the fallback gives the original result


def test_dimension_is_absent_says_unknowable_for_bytes_that_are_not_a_workbook():
    assert S.dimension_is_absent(b"not a workbook") is None


def test_the_openpyxl_fallback_is_bounded_by_real_content_not_the_dimension():
    """What makes the fallback cheap: a 520-row trial balance with a 1,048,334-row dimension must not cost a
    walk over a million rows. The bound may only ever drop rows openpyxl would have returned blank."""
    data = _fbl3n(extra={20: {31: ("e", "#REF!")}}, dimension="A1:AF500000")
    assert S.content_bound(data) == 20                          # last value row 6, last error row 20
    assert W._read_rows_openpyxl(data, max_row=S.content_bound(data)) == W._read_rows_openpyxl(data)


def test_intake_still_works_if_the_image_has_no_calamine(monkeypatch):
    """Deployment safety: Dockerfile.mis lists its modules and dependencies explicitly, and a builder that
    cannot import a module does not boot at all. The fast reader is therefore optional -- without it the intake
    falls back to openpyxl and produces the same result, just slower."""
    data = _fbl3n()
    expected = W.intake("fbl3n", data, file_name="MIS_FBL3N_2026-09.xlsx")
    monkeypatch.setattr(W, "mis_sap_stream", None)
    assert W._read_rows(data) == W._read_rows_openpyxl(data)
    assert W.intake("fbl3n", data, file_name="MIS_FBL3N_2026-09.xlsx") == expected
    with pytest.raises(W.IntakeError) as e:
        W.intake("ke5z", data, file_name="MIS_KE5Z_2026-09.xlsx")
    assert str(e.value).startswith("WRONG_FILE_KIND")
