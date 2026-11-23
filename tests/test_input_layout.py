"""Input layout tolerance (tools/input_layout.py) -- offline.

Proof standard for a VALID layout variation: after intake, the cells WF-1's own parser extracts
(mis_wf1_inputs.validate_and_extract -- the exact cells n8n stages into SQL, and the same parse WF-2..WF-5
use) are IDENTICAL to the baseline file's. WF-1..WF-6 are deterministic functions of those cells, so the
financial data and every workbook calculation are identical. (A live end-to-end confirmation on real
July data is recorded in docs/migration/ui-dual-mode-execution.md Sec.7.)
Proof standard for an INVALID input: a LayoutError naming the problem, before any workflow could start.
Real files are READ only, and those tests skip when the files are absent.
"""
import copy
import io
import os
import sys

import openpyxl
import pytest
from openpyxl.styles import Border, Font, PatternFill, Side

from conftest import REPO

sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "services" / "mis_workbook_builder"))

import input_layout as il  # noqa: E402
import mis_wf0_raw_tb  # noqa: E402
import mis_wf1_inputs as wf1  # noqa: E402
import raw_tb_assembly as asm  # noqa: E402
from test_mis_ui_dual_mode import (FBL3N_HDR, FBL3N_ROWS, SAP_ALIASES, _raw_tb_bytes, _sap_file,  # noqa: E402
                                   _sap_tb_bytes, _wf0_bytes)

SHEET = "RAW TBL"


# ---------------------------------------------------------------------------------------------
# helpers: build a variant from the baseline's VALUES (never from styles)
# ---------------------------------------------------------------------------------------------
def matrix(b, sheet=None):
    return il.read_matrix(b, sheet)[0]


def write(m, sheet=SHEET, styled=False):
    """Unstyled variants are written EXACTLY (repr numbers): openpyxl's writer rounds to '%.16g', which would
    make the variant file itself differ from the source it was built from (found in the first test run)."""
    if not styled:
        return asm._xlsx_bytes(sheet, {(r, c): v for r, row in enumerate(m, 1) for c, v in enumerate(row, 1)
                                       if v is not None})
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    for r, row in enumerate(m, 1):
        for c, v in enumerate(row, 1):
            if v is not None:
                cell = ws.cell(row=r, column=c, value=v)
                if styled:
                    cell.font = Font(name="Courier New", size=8, bold=True, color="FF7F0000")
                    cell.fill = PatternFill("solid", fgColor="FFDDEBF7")
                    cell.border = Border(left=Side(style="thick"), bottom=Side(style="dashed"))
                    cell.number_format = "#,##0.000;[Red](#,##0.000)" if isinstance(v, float) else "@"
    if styled:
        for k in range(1, 40):
            ws.column_dimensions[il.col_letter(k)].width = 7 + (k % 5) * 4
        ws.freeze_panes = "E6"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def ins_rows(m, at, n=1):
    return m[:at] + [[] for _ in range(n)] + m[at:]


def ins_col(m, at):
    return [(row + [None] * (at - len(row)))[:at] + [None] + row[at:] for row in m]


def swap(m, a, b):
    out = copy.deepcopy(m)
    for row in out:
        row += [None] * (max(a, b) + 1 - len(row))
        row[a], row[b] = row[b], row[a]
    return out


def put(m, r, c, v):
    out = copy.deepcopy(m)
    while len(out) <= r:
        out.append([])
    out[r] += [None] * (c + 1 - len(out[r]))
    out[r][c] = v
    return out


def wf1_cells(b, sheet=SHEET, from_row=1):
    """The RAW TB cells WF-1 hands to SQL that WF-1..WF-5 actually consume: the title/header rows 1..5, and
    every row from 6 with a G/L account in column D (mis.usp_wf1_build_lines anchors on column D; WF-2..WF-5
    likewise). A stray cell far below the data (every real file has a '#REF!' there) is never consumed."""
    res = wf1.validate_and_extract(b, raw_tb_source_sheet=sheet, require_budget=False)
    assert res["validation_ok"], res["failed"]
    cells = [c for c in res["cells"] if c["s"] == "RAW_TB"]
    anchored = {c["r"] for c in cells if c["c"] == wf1.GL_COL and c["r"] >= wf1.FIRST_DATA_ROW}
    return sorted((c["r"], c["c"], c["v"]) for c in cells
                  if c["r"] >= from_row and (c["r"] <= wf1.HEADER_ROW or c["r"] in anchored))


def intake(b, sheet=SHEET):
    """what the Finance UI does: analyse; canonical copy only when needed. -> (bytes for WF-1, report)"""
    rep = il.analyse_raw_tb(b, sheet)
    if not rep["normalization_needed"]:
        return b, rep
    out, meta = il.canonical_raw_tb(b, rep)
    return out, rep


BASE = _raw_tb_bytes(sheet=SHEET)
BM = matrix(BASE)
H, D0 = 4, 5          # 0-based header row / first data row of the baseline


# ---------------------------------------------------------------------------------------------
# valid layout variations -> identical WF-1 cells
# ---------------------------------------------------------------------------------------------
VALID = {
    "header on row 6": ins_rows(BM, 0, 1),
    "extra blank rows above the header": ins_rows(BM, 0, 4),
    "title rows removed: header on row 2": BM[3:],
    "blank leading column": ins_col(BM, 0),
    "two blank leading columns": ins_col(ins_col(BM, 0), 0),
    "reordered text columns (CoCd <-> Short Text)": swap(BM, 2, 4),
    "reordered amount columns (Debit <-> Credit)": swap(BM, 7, 8),
    "reordered plant columns (1410 <-> 1510)": swap(BM, 13, 27),
    "blank rows inside the data": ins_rows(ins_rows(BM, D0 + 200, 2), D0 + 40, 1),
    "blank rows between header and data": ins_rows(BM, D0, 2),
    "everything at once": ins_rows(swap(ins_col(ins_rows(BM, D0 + 100, 1), 0), 14, 15), 0, 3),
}


@pytest.mark.parametrize("name", list(VALID))
def test_valid_layout_variation_gives_identical_wf1_data(name):
    out, rep = intake(write(VALID[name]))
    assert rep["normalization_needed"] and rep["actions"]
    # a file supplied WITHOUT its title rows cannot reproduce them: compare from the header row down
    from_row = wf1.HEADER_ROW if name.startswith("title rows removed") else 1
    assert wf1_cells(out, from_row=from_row) == wf1_cells(BASE, from_row=from_row)
    assert rep["data_rows"] == 320


def test_different_excel_formatting_is_passed_through_unchanged():
    styled = write(BM, styled=True)
    out, rep = intake(styled)
    assert not rep["normalization_needed"] and out is styled          # the uploaded bytes themselves
    assert wf1_cells(styled) == wf1_cells(BASE)


def test_baseline_layout_is_passed_through_unchanged():
    out, rep = intake(BASE)
    assert out is BASE and rep["header_row"] == 5 and not rep["actions"]


def test_numbers_stored_as_text_with_thousands_separators_are_kept_verbatim():
    m = put(put(BM, D0 + 3, 6, "1,234,567.89"), D0 + 160, 13, " 2,500.5 ")
    out, rep = intake(write(m))
    assert out is not None and not rep["normalization_needed"]


def test_populated_column_inside_the_table_is_flagged_and_not_used():
    m = [row[:12] + [("Remarks" if i == H else ("note" if i > H else None))] + row[12:] for i, row in enumerate(BM)]
    out, rep = intake(write(m))
    assert any("'Remarks' sits inside the table" in w for w in rep["warnings"])
    assert wf1_cells(out) == wf1_cells(BASE)


def test_populated_columns_right_of_the_format_are_reported_and_not_used():
    m = [row[:31] + (["side", 1.5] if i >= H else [None, None]) for i, row in enumerate(BM)]   # rows are padded to 80
    out, rep = intake(write(m))
    assert not rep["normalization_needed"] and any("AF, AG" in i for i in rep["info"])


def test_content_below_the_last_gl_row_is_reported_and_not_used():
    m = put(BM, len(BM) + 120, 2, "#REF!")
    out, rep = intake(write(m))
    assert not rep["normalization_needed"] and any("below the last G/L row" in i for i in rep["info"])


def test_canonical_copy_preserves_exact_decimal_precision():
    m = put(BM, D0 + 7, 6, 351.59999999999997)
    out, _ = intake(write(ins_rows(m, 0, 1)))                   # forces a canonical copy
    assert matrix(out)[D0 + 7][6] == 351.59999999999997


def test_normalization_keeps_every_populated_row():
    out, rep = intake(write(VALID["everything at once"]))
    gls_in = [r[4] for r in VALID["everything at once"] if len(r) > 4 and isinstance(r[4], int)]
    gls_out = [r[3] for r in matrix(out)[D0:] if isinstance(r[3], int)]
    assert gls_out == gls_in and len(gls_out) == 320


# ---------------------------------------------------------------------------------------------
# invalid inputs -> specific error, nothing guessed
# ---------------------------------------------------------------------------------------------
INVALID = [
    ("missing header", put(BM, H, 5, None), "required column 'Crcy' was not found on header row 5"),
    ("misspelled header", put(BM, H, 4, "Short Txt"), "Closest header found: 'short txt'"),
    ("misspelled key header", put(BM, H, 3, "G/L accnt"), "no header row with a 'g/l acct' column"),
    ("duplicated header", put(BM, H, 30, "Debit rept.period"), "'Debit rept.period' appears 2 times"),
    ("missing plant column", put(BM, H, 20, None), "plant column '1799' was not found"),
    ("duplicated plant column", put(BM, H, 31, 1410), "plant column '1410' appears 2 times"),
    ("unknown plant code", put(BM, H, 18, 1777), "plant code '1777', which is not an approved plant"),
    ("two header rows", put(BM, 1, 3, "G/L acct"), "header row is ambiguous"),
    ("header below the search range", ins_rows(BM, 0, 20), "was found in rows 1 to 20"),
    ("text in an amount column", put(BM, D0 + 10, 6, "abc"), "G16 ('Balance Carryforward') holds 'abc'"),
    ("text in a plant column", put(BM, D0 + 300, 13, "12x"), "holds '12x', which is not a number"),
    ("bracket negative", put(BM, D0 + 20, 10, "(1,234.00)"), "holds '(1,234.00)'"),
    ("european decimal comma", put(BM, D0 + 21, 7, "1.234,56"), "holds '1.234,56'"),
    ("formula error value", put(BM, D0 + 22, 12, "#N/A"), "holds '#N/A'"),
    ("malformed G/L", put(BM, D0 + 5, 3, "11000AB"), "holds '11000AB', which is not a valid 7-digit G/L account"),
    ("G/L out of range", put(BM, D0 + 6, 3, 99), "holds '99', which is not a valid 7-digit G/L account"),
    ("row with values but no G/L", put(put(BM, D0 + 30, 3, None), D0 + 30, 3, None), "has values"),
]


@pytest.mark.parametrize("name, m, needle", INVALID, ids=[x[0] for x in INVALID])
def test_invalid_input_is_stopped_with_a_specific_message(name, m, needle):
    with pytest.raises(il.LayoutError) as e:
        il.analyse_raw_tb(write(m), SHEET)
    assert any(needle in p for p in e.value.problems), e.value.problems


def test_every_problem_is_reported_not_just_the_first():
    m = put(put(BM, D0 + 1, 6, "x"), D0 + 2, 15, "y")
    with pytest.raises(il.LayoutError) as e:
        il.analyse_raw_tb(write(m), SHEET)
    assert len(e.value.problems) == 2


def test_existing_wf1_checks_are_not_weakened():
    """the canonical copy still goes through all 15 WF-1 checks; a defect WF-1 already catches stays caught"""
    m = BM[:H + 1] + BM[H + 1:H + 101]                           # 100 data rows < WF-1's DATA_ROWS_MIN (300)
    out, _ = intake(write(ins_rows(m, 0, 1)))
    res = wf1.validate_and_extract(out, raw_tb_source_sheet=SHEET, require_budget=False)
    assert not res["validation_ok"] and "raw_data_region" in res["failed"]


# ---------------------------------------------------------------------------------------------
# Full SAP mode: SAP exports (WF-0's alias contract) + the WF-0.2 -> WF-1 assembly
# ---------------------------------------------------------------------------------------------
def test_fbl3n_with_title_rows_gets_a_wf0_copy_with_identical_data():
    plain = _sap_file(FBL3N_HDR, FBL3N_ROWS)
    titled = _sap_file(FBL3N_HDR, FBL3N_ROWS, title_rows=2)
    with pytest.raises(mis_wf0_raw_tb.IntakeError, match="WRONG_FILE_KIND"):        # what WF-0 does today
        mis_wf0_raw_tb.intake("fbl3n", titled, file_name="MIS_FBL3N_2026-07.xlsx")
    rep = il.analyse_sap(titled, "FBL3N", SAP_ALIASES["FBL3N"])
    assert rep["header_row"] == 3 and rep["normalization_needed"] and rep["drop_leading_rows"] == 2
    copy_b, _ = il.sap_copy(titled, rep)
    a = mis_wf0_raw_tb.intake("fbl3n", copy_b, file_name="MIS_FBL3N_2026-07.xlsx")
    b = mis_wf0_raw_tb.intake("fbl3n", plain, file_name="MIS_FBL3N_2026-07.xlsx")
    assert a["batches"] == b["batches"]                           # the exact rows WF-0 stages into SQL


def test_fbl3n_reordered_and_blank_leading_column_need_no_copy():
    m = [[None] + list(reversed(r)) for r in [FBL3N_HDR] + FBL3N_ROWS]
    b = write(m, sheet="Sheet1")
    rep = il.analyse_sap(b, "FBL3N", SAP_ALIASES["FBL3N"])
    assert not rep["normalization_needed"] and rep["columns"]["gl"] == "D"     # WF-0's SQL maps by name already


@pytest.mark.parametrize("hdr, rows, needle", [
    (FBL3N_HDR + ["Profit Ctr"], FBL3N_ROWS, "'profit_centre' column appears 2 times"),
    (["Company Code", "G/L Acct", "Amount in local crcy", "Profit Ctr"], FBL3N_ROWS, "required column 'pstng date'"),
    (FBL3N_HDR, FBL3N_ROWS[:2] + [[1000, "01.07.2026", 3101200, "12x", "1410"]], "holds '12x', which is not a number"),
    (["Account", "Profit Ctr", "In PClC"], [[3101100, "1410", 1.0]], "does not look like an FBL3N export"),
], ids=["duplicated", "missing", "invalid amount", "wrong file"])
def test_invalid_fbl3n_is_stopped(hdr, rows, needle):
    with pytest.raises(il.LayoutError) as e:
        il.analyse_sap(_sap_file(hdr, rows), "FBL3N", SAP_ALIASES["FBL3N"])
    assert any(needle in p for p in e.value.problems), e.value.problems


def test_fbl3n_subtotal_rows_keep_wf0s_existing_handling():
    """rows whose key column is not a G/L account are excluded by WF-0 itself (INFO) -- not re-ruled here"""
    rows = FBL3N_ROWS + [[None, None, "Total", 999999.0, None]]
    assert il.analyse_sap(_sap_file(FBL3N_HDR, rows), "FBL3N", SAP_ALIASES["FBL3N"])


def test_sap_tb_header_beyond_wf0s_range_gets_a_copy_wf0_accepts():
    m = ins_rows(matrix(_sap_tb_bytes()), 0, 8)                   # header on row 13; WF-0 looks in rows 1-10
    b = write(m, sheet="RAW TB")
    with pytest.raises(mis_wf0_raw_tb.IntakeError):
        mis_wf0_raw_tb.intake("raw-tb", b, file_name="MIS_RAWTB_2026-07.xlsx")
    rep = il.analyse_sap(b, "RAW_TB", SAP_ALIASES["RAW_TB"])
    copy_b, _ = il.sap_copy(b, rep)
    assert il.analyse_sap(copy_b, "RAW_TB", SAP_ALIASES["RAW_TB"])["header_row"] == 5
    mis_wf0_raw_tb.intake("raw-tb", copy_b, file_name="MIS_RAWTB_2026-07.xlsx")


@pytest.mark.parametrize("name, fn", [
    ("header on row 7", lambda m: ins_rows(m, 0, 2)),
    ("blank leading column", lambda m: ins_col(m, 0)),
    ("reordered columns", lambda m: swap(swap(m, 2, 4), 7, 8)),
    ("blank rows inside the data", lambda m: ins_rows(m, D0 + 60, 2)),
])
def test_assembly_is_identical_for_sap_tb_layout_variations(name, fn):
    base, _ = asm.assemble(_sap_tb_bytes(), _wf0_bytes())
    var, _ = asm.assemble(write(fn(matrix(_sap_tb_bytes())), sheet="RAW TB"), _wf0_bytes())
    assert wf1_cells(var, asm.OUTPUT_SHEET) == wf1_cells(base, asm.OUTPUT_SHEET)


# ---------------------------------------------------------------------------------------------
# the layer as the Finance UI uses it (tools/mis_tester_ui/pipeline.py), both modes
# ---------------------------------------------------------------------------------------------
sys.path.insert(0, str(REPO / "tools" / "mis_tester_ui"))
import hashlib  # noqa: E402

import pipeline  # noqa: E402
from test_mis_ui_dual_mode import FBL3N, KE5Z, Fakes, _budget_bytes, _wait, env  # noqa: E402,F401


def test_direct_mode_normalises_records_and_keeps_the_original(env):
    upload = write(ins_col(ins_rows(BM, 0, 2), 0))                 # header on row 7, data from column B
    job = pipeline.validate_direct(pipeline.new_job("direct", 2026, 7, "90"), ("Shifted RAW TB.xlsx", upload),
                                   ("Budget.xlsx", _budget_bytes()))
    assert job["state"] == "ready", job["validation"]["errors"]
    lay = job["layout"]["RAW TB"]
    assert lay["header_row"] == 7 and lay["normalized_sha256"] and lay["actions"]
    stored = next(i for i in job["inputs"] if i["role"] == "raw_tb")
    assert stored["sha256"] == hashlib.sha256(upload).hexdigest() == hashlib.sha256(open(stored["stored_path"], "rb").read()).hexdigest()
    prepared = open(job["prepared_input"]["path"], "rb").read()
    assert wf1_cells(prepared) == wf1_cells(BASE)                  # WF-1 receives the baseline data
    assert any("layout normalised" in i for i in job["validation"]["info"])


def test_direct_mode_stops_an_invalid_plant_value_before_anything_runs(env):
    job = pipeline.validate_direct(pipeline.new_job("direct", 2026, 7, "90"), ("Bad.xlsx", write(put(BM, D0 + 300, 13, "12x"))),
                                   ("Budget.xlsx", _budget_bytes()))
    assert job["state"] == "invalid" and pipeline.can_start(job, True) is not None
    assert any("holds '12x', which is not a number" in e for e in job["validation"]["errors"])
    assert job["layout"]["RAW TB"]["blocking"]


def test_fullsap_mode_gives_wf0_the_title_trimmed_copy(env, monkeypatch):
    f = Fakes(env, status="PASS").install(monkeypatch)
    titled = _sap_file(FBL3N_HDR, FBL3N_ROWS, title_rows=3)
    monkeypatch.setattr(pipeline, "ensure_manual_set", lambda job: {"set_id": 999, "origin": "CARRIED_FORWARD", "carried_from": "2026-06"})
    job = pipeline.validate_fullsap(pipeline.new_job("fullsap", 2026, 7, "90"), ("fbl3n.xlsx", titled), ("ke5z.xlsx", KE5Z),
                                    ("tb.xlsx", _sap_tb_bytes()), ("budget.xlsx", _budget_bytes()))
    assert job["state"] == "ready", job["validation"]["errors"]
    lay = job["layout"]["FBL3N export"]
    assert lay["header_row"] == 4 and lay["normalization_needed"]
    assert pipeline.start(job["job_id"], acknowledged=True) is None
    assert _wait(job["job_id"])["state"] == "completed"
    placed = open(os.path.join(pipeline.CFG["input_dir"], "MIS_FBL3N_2026-07.xlsx"), "rb").read()
    assert hashlib.sha256(placed).hexdigest() == lay["normalized_sha256"]       # WF-0 got the copy, not the original
    assert mis_wf0_raw_tb.intake("fbl3n", placed, file_name="MIS_FBL3N_2026-07.xlsx")
    assert f.cmds[0][3] == pipeline.CFG["wf0_driver"]


# ---------------------------------------------------------------------------------------------
# real files (read only; skipped when absent)
# ---------------------------------------------------------------------------------------------
INP = r"C:\Medreich-Replica\files\MedreichMIS\Input"
REAL = [("April RAW TB.xlsx", "RAW TBL"), ("May Raw TB.xlsx", "RAW TBL"), ("June Raw TB.xlsx", "RAW TBL"),
        ("July Raw TB.xlsx", "RAW TBL"), ("August RAW TB.xlsx", "RAW TBL"), ("MIS_RAWTB_2026-07.xlsx", "RAW TB")]


@pytest.mark.parametrize("fname, sheet", REAL, ids=[x[0] for x in REAL])
def test_every_real_raw_tb_is_passed_through_unchanged(fname, sheet):
    p = os.path.join(INP, fname)
    if not os.path.exists(p):
        pytest.skip("real file not present on this machine")
    b = open(p, "rb").read()
    rep = il.analyse_raw_tb(b, sheet)
    assert not rep["normalization_needed"] and not rep["warnings"] and rep["header_row"] == 5


def test_real_july_layout_variants_give_identical_wf1_data():
    p = os.path.join(INP, "July Raw TB.xlsx")
    if not os.path.exists(p):
        pytest.skip("real file not present on this machine")
    orig = open(p, "rb").read()
    m = matrix(orig, SHEET)
    base = wf1_cells(orig)
    for variant in (ins_rows(m, 0, 1), ins_col(m, 0), swap(swap(m, 2, 4), 13, 20), ins_rows(m, 150, 2),
                    ins_rows(swap(ins_col(ins_rows(m, 200, 1), 0), 7, 8), 0, 2)):
        out, rep = intake(write(variant))
        assert rep["normalization_needed"] and wf1_cells(out) == base


@pytest.mark.parametrize("fname, source", [("MIS_FBL3N_2026-08.xlsx", "FBL3N"), ("MIS_KE5Z_2026-08.xlsx", "KE5Z"),
                                           ("MIS_RAWTB_2026-08.xlsx", "RAW_TB")])
def test_real_sap_exports_pass_unchanged(fname, source):
    p = os.path.join(INP, fname)
    if not os.path.exists(p):
        pytest.skip("real file not present on this machine")
    assert not il.analyse_sap(open(p, "rb").read(), source, SAP_ALIASES[source])["normalization_needed"]
