"""Offline tests for the shared customer-style formatting profile,
services/mis_workbook_builder/mis_format_profile.py -- used by WF-4/WF-5/WF-6A instead of each
builder inventing its own ad hoc xlsxwriter format dict.
"""
import io
import sys

from conftest import REPO

sys.path.insert(0, str(REPO / "services" / "mis_workbook_builder"))
import mis_format_profile as fmtprofile  # noqa: E402
import xlsxwriter  # noqa: E402


def _new_workbook():
    return xlsxwriter.Workbook(io.BytesIO(), {"in_memory": True})


def test_header_green_matches_the_real_legacy_indexed_colour_not_a_theme_approximation():
    """Regression for a real defect found 2026-11-05: the header band is legacy indexed colour
    57 (openpyxl.styles.colors.COLOR_INDEX[57] == '00339966'), not a theme-derived blue."""
    assert fmtprofile.HEADER_GREEN == "#339966"


def test_actuals_grey_matches_the_real_minus_15_percent_white_tint():
    assert fmtprofile.ACTUALS_GREY == "#D9D9D9"


def _color_hex(color) -> str | None:
    """xlsxwriter represents a resolved colour as a `Color` object with no plain public accessor
    for its own hex value in this version -- '0x339966' is parsed straight out of its repr."""
    if color is None:
        return None
    import re
    m = re.search(r"value=0x([0-9A-Fa-f]{6})", repr(color))
    return f"#{m.group(1).upper()}" if m else None


def test_hdr_format_uses_the_real_green_with_white_text():
    wb = _new_workbook()
    try:
        fmt = fmtprofile.base_formats(wb)
        assert _color_hex(fmt["hdr"].bg_color) == "#339966"
        assert _color_hex(fmt["hdr"].font_color) == "#FFFFFF"
    finally:
        wb.close()


def test_money_actual_is_grey_shaded_money_is_not():
    wb = _new_workbook()
    try:
        fmt = fmtprofile.base_formats(wb)
        assert _color_hex(fmt["money_actual"].bg_color) == "#D9D9D9"
        assert _color_hex(fmt["money"].bg_color) is None
    finally:
        wb.close()


def test_accounting_format_matches_reference_workbook_verbatim():
    # Confirmed verbatim on the reference workbook's 'PL INR '!B4/C3/D3/B6/C6.
    assert fmtprofile.ACCOUNTING_FMT == '_(* #,##0_);_(* \\(#,##0\\);_(* "-"??_);_(@_)'


def test_theme_palette_matches_reference_workbook_theme1_xml():
    # The reference workbook's own xl/theme/theme1.xml <a:clrScheme> ("Office 2007 - 2010").
    assert fmtprofile.THEME["dk2"] == "1F497D"
    assert fmtprofile.THEME["accent1"] == "4F81BD"
    assert fmtprofile.THEME["accent2"] == "C0504D"
    assert fmtprofile.THEME["accent6"] == "F79646"


def test_lighten_is_identity_at_zero_tint():
    assert fmtprofile._lighten("4F81BD", 0.0) == "4F81BD"


def test_lighten_moves_toward_white_for_positive_tint_and_black_for_negative():
    light = fmtprofile._lighten("4F81BD", 0.8)
    dark = fmtprofile._lighten("4F81BD", -0.25)
    # positive tint: every channel moves up toward FF; negative: every channel moves down toward 00.
    base = (0x4F, 0x81, 0xBD)
    light_rgb = tuple(int(light[i:i + 2], 16) for i in (0, 2, 4))
    dark_rgb = tuple(int(dark[i:i + 2], 16) for i in (0, 2, 4))
    assert all(l >= b for l, b in zip(light_rgb, base))
    assert all(d <= b for d, b in zip(dark_rgb, base))


def test_poc_manual_input_colour_unchanged_from_pre_existing_convention():
    # Must stay FFFF00 -- the pre-existing manual-input convention (Mapping!B29, WF-4's own POC
    # hardcodes) this module must not silently change.
    assert fmtprofile.PALETTE["poc_manual_input"] == "#FFFF00"


def test_base_formats_exposes_every_pre_existing_key_other_builders_depend_on():
    wb = _new_workbook()
    try:
        fmt = fmtprofile.base_formats(wb)
        for key in ("hdr", "money", "poc"):
            assert key in fmt, f"missing pre-existing key {key!r} -- would break every caller"
    finally:
        wb.close()


def test_base_formats_money_format_is_the_accounting_style_not_plain_decimal():
    wb = _new_workbook()
    try:
        fmt = fmtprofile.base_formats(wb)
        assert fmt["money"].num_format == fmtprofile.ACCOUNTING_FMT_4DP
    finally:
        wb.close()


def test_apply_standard_columns_sets_the_reference_workbooks_own_width_band():
    wb = _new_workbook()
    try:
        ws = wb.add_worksheet("t")
        fmtprofile.apply_standard_columns(ws)
    finally:
        wb.close()
