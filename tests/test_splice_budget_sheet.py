"""Offline tests for tools/splice_budget_sheet.py -- the board-workbook enhancement's data-prep
step that splices the real FY2026-27 `Budget 26-27` sheet into a copy of a historical RAW TB
export that is missing one (CLAUDE.md Sec.5.4/Defect-004; `Test Run 4th Nov.md`).

Uses small SYNTHETIC fixtures built with openpyxl, not the real customer files (which live
outside the repo, on OneDrive) -- keeps this test fast, deterministic and independent of any
external path. The tool's own zip-surgery approach was specifically chosen because a real
historical RAW TB export's `<dimension>` tag can be wildly inflated (confirmed live, 2026-11-05:
A1:AU1048334 on a file with 17,290 real cells); these synthetic fixtures deliberately reproduce
that same inflated-dimension shape so the regression actually exercises what broke the first,
openpyxl-load-and-resave attempt, not just the happy path.
"""
import sys
import zipfile

import openpyxl
import pytest

from conftest import REPO

sys.path.insert(0, str(REPO / "tools"))
import splice_budget_sheet as splice_mod  # noqa: E402


def _make_historical_fixture(path, inflate_dimension: bool = True):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "RAW TBL"
    ws["D5"] = "G/L Account"
    ws["D6"] = 1000000
    ws["D7"] = 2000000
    wb.save(path)
    if inflate_dimension:
        # Reproduce the real defect's own shape: a worksheet whose <dimension> tag vastly
        # overstates its real content -- a single stray cell far out, same as the live finding.
        with zipfile.ZipFile(path, "r") as z:
            files = {n: z.read(n) for n in z.namelist()}
        sheet_part = "xl/worksheets/sheet1.xml"
        xml = files[sheet_part].decode("utf-8")
        xml = xml.replace('<dimension ref="D5:D7"/>', '<dimension ref="A1:AU1048334"/>')
        xml = xml.replace("</sheetData>", '<row r="1048334"><c r="A1048334" t="inlineStr">'
                                         '<is><t>stray</t></is></c></row></sheetData>')
        files[sheet_part] = xml.encode("utf-8")
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for n, b in files.items():
                z.writestr(n, b)


def _make_reference_fixture(path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Budget 26-27"
    ws["B1"] = "Med Ltd"
    ws["B2"] = "Partiulars"
    ws["C2"] = "Apr'26"
    ws["D2"] = "May'26"
    ws["E2"] = "Q1"
    ws["B3"] = "Med India - Domestic"
    ws["C3"] = 100.0
    ws["D3"] = 200.0
    ws["E3"] = "=SUM(C3:D3)"
    wb.save(path)
    # openpyxl never evaluates formulas, so E3 would otherwise have NO cached value -- the real
    # reference workbook (last saved by actual Excel) always does. Inject one directly, the same
    # way `_make_historical_fixture` injects its own XML-level fixture detail.
    with zipfile.ZipFile(path, "r") as z:
        files = {n: z.read(n) for n in z.namelist()}
    xml = files["xl/worksheets/sheet1.xml"].decode("utf-8")
    xml = xml.replace("<f>SUM(C3:D3)</f>", "<f>SUM(C3:D3)</f><v>300</v>")
    files["xl/worksheets/sheet1.xml"] = xml.encode("utf-8")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for n, b in files.items():
            z.writestr(n, b)


class TestSpliceBudgetSheet:
    def test_splice_adds_budget_sheet_and_preserves_original_bytes(self, tmp_path):
        hist = tmp_path / "historical.xlsx"
        ref = tmp_path / "reference.xlsx"
        out = tmp_path / "spliced.xlsx"
        _make_historical_fixture(hist)
        _make_reference_fixture(ref)

        with zipfile.ZipFile(hist) as z:
            original_sheet1_bytes = z.read("xl/worksheets/sheet1.xml")

        result = splice_mod.splice(str(hist), str(ref), str(out))
        assert out.exists()
        assert result["budget_sheet_part"] not in zipfile.ZipFile(hist).namelist()

        with zipfile.ZipFile(out) as z:
            assert z.read("xl/worksheets/sheet1.xml") == original_sheet1_bytes, (
                "the ORIGINAL sheet's bytes must be untouched by the splice")
            assert result["budget_sheet_part"] in z.namelist()

    def test_spliced_workbook_opens_and_has_both_sheets(self, tmp_path):
        hist, ref, out = tmp_path / "h.xlsx", tmp_path / "r.xlsx", tmp_path / "o.xlsx"
        _make_historical_fixture(hist)
        _make_reference_fixture(ref)
        splice_mod.splice(str(hist), str(ref), str(out))

        wb = openpyxl.load_workbook(str(out), read_only=True, data_only=True)
        assert "RAW TBL" in wb.sheetnames
        assert "Budget 26-27" in wb.sheetnames
        ws = wb["Budget 26-27"]
        assert ws["B3"].value == "Med India - Domestic"
        assert ws["C3"].value == 100.0
        assert ws["D3"].value == 200.0
        assert ws["E3"].value == 300.0   # the SUM formula's cached value, independently checked

    def test_spliced_budget_formula_text_is_preserved_not_flattened_to_a_value(self, tmp_path):
        hist, ref, out = tmp_path / "h.xlsx", tmp_path / "r.xlsx", tmp_path / "o.xlsx"
        _make_historical_fixture(hist)
        _make_reference_fixture(ref)
        splice_mod.splice(str(hist), str(ref), str(out))

        wb = openpyxl.load_workbook(str(out), read_only=True, data_only=False)
        ws = wb["Budget 26-27"]
        assert ws["E3"].value == "=SUM(C3:D3)"

    def test_original_raw_tb_rows_are_untouched_even_with_an_inflated_dimension_tag(self, tmp_path):
        """Regression for the exact live defect (2026-11-05): a naive openpyxl load-modify-save
        of the historical file either hung (catastrophically slow) or risked altering the
        original sheet on re-serialisation. This fixture deliberately carries the SAME inflated
        <dimension ref="A1:AU1048334"/> shape the real file had."""
        hist, ref, out = tmp_path / "h.xlsx", tmp_path / "r.xlsx", tmp_path / "o.xlsx"
        _make_historical_fixture(hist, inflate_dimension=True)
        _make_reference_fixture(ref)
        splice_mod.splice(str(hist), str(ref), str(out))

        wb = openpyxl.load_workbook(str(out), read_only=True, data_only=True)
        ws = wb["RAW TBL"]
        assert ws["D5"].value == "G/L Account"
        assert ws["D6"].value == 1000000
        assert ws["D7"].value == 2000000

    def test_refuses_to_overwrite_existing_output(self, tmp_path):
        hist, ref, out = tmp_path / "h.xlsx", tmp_path / "r.xlsx", tmp_path / "o.xlsx"
        _make_historical_fixture(hist)
        _make_reference_fixture(ref)
        out.write_bytes(b"already here")
        with pytest.raises(SystemExit):
            splice_mod.splice(str(hist), str(ref), str(out))

    def test_refuses_to_splice_a_second_budget_sheet(self, tmp_path):
        hist, ref, out1, out2 = (tmp_path / "h.xlsx", tmp_path / "r.xlsx",
                                 tmp_path / "o1.xlsx", tmp_path / "o2.xlsx")
        _make_historical_fixture(hist)
        _make_reference_fixture(ref)
        splice_mod.splice(str(hist), str(ref), str(out1))
        with pytest.raises(SystemExit):
            splice_mod.splice(str(out1), str(ref), str(out2))
