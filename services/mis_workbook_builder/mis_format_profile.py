"""Shared customer-style formatting profile, reused by every workbook-writing phase (WF-4, WF-5,
WF-6A) instead of each module inventing its own ad hoc `wb.add_format({...})` dicts.

Every constant here is taken directly from the customer's own reference workbook
(`Medreich India - June 26.xlsx`), not invented:
  - Font: `Arial Narrow`, 10pt body / 12pt label column -- confirmed on `PL INR '!B4/C3/D3` etc.
  - Accounting number format: the exact format string found on the real cells (parenthesised
    negatives, blank zero, `_(* ...)` padding so decimal points still align across columns).
  - **The PL INR /PL USD/BS PL Format header band is `#339966`** -- confirmed 2026-11-05 by
    reading the real cell fill directly: it is NOT a theme colour at all, it is the LEGACY
    indexed palette entry 57 (`openpyxl.styles.colors.COLOR_INDEX[57] == "00339966"`). An earlier
    pass of this module wrongly assumed a theme-derived light blue here -- fixed.
  - **Every "Actuals" column's own data body (not the header, not "Budget" columns) carries a
    light grey fill** -- confirmed directly on `'PL INR '!D6`/`D25`: `theme=0` (lt1/white)
    `tint=-0.15`, i.e. `#D9D9D9`. "Budget" column cells in the same rows have NO fill at all.
    Subtotal rows additionally carry a thin top+bottom border (confirmed on `'PL INR '!C25:D25`).
  - Other theme palette entries (`accent1`..`accent6`/`dk2`) are the workbook's own
    `xl/theme/theme1.xml` colour scheme ("Office 2007 - 2010"), read directly out of the file --
    used only for tabs that are NOT part of the green/grey financial-statement convention above.
  - The POC yellow highlight (`FFFF00`) matches the project's own pre-existing manual-input
    convention (`Mapping!B29`, the nine WF-4 POC-constant cells) -- kept, not changed.

This module only hands back xlsswriter format *specs* (plain dicts) and small write-time helpers;
it never opens a workbook itself.
"""
from __future__ import annotations

FONT_NAME = "Arial Narrow"
FONT_SIZE_BODY = 10
FONT_SIZE_LABEL = 12

# _(* #,##0_);_(* \(#,##0\);_(* "-"??_);_(@_) -- confirmed verbatim on 'PL INR '!B4/C3/D3/B6/C6.
ACCOUNTING_FMT = '_(* #,##0_);_(* \\(#,##0\\);_(* "-"??_);_(@_)'
ACCOUNTING_FMT_4DP = '_(* #,##0.0000_);_(* \\(#,##0.0000\\);_(* "-"??_);_(@_)'

# The reference workbook's own theme1.xml <a:clrScheme> ("Office 2007 - 2010"), read verbatim.
THEME = {
    "dk1": "000000", "lt1": "FFFFFF", "dk2": "1F497D", "lt2": "EEECE1",
    "accent1": "4F81BD", "accent2": "C0504D", "accent3": "9BBB59",
    "accent4": "8064A2", "accent5": "4BACC6", "accent6": "F79646",
}

# The real financial-statement header/shading colours (PL INR /PL USD/BS PL Format) -- see the
# module docstring's own 2026-11-05 correction. Legacy indexed colour 57 and a -15% white tint,
# both read directly off the real file, not derived from the theme palette above.
HEADER_GREEN = "#339966"
ACTUALS_GREY = "#D9D9D9"


def _lighten(hexcolor: str, tint: float) -> str:
    """Excel's own linear tint approximation (positive tint lightens toward white, negative
    darkens toward black) -- the same transform behind every `theme="N" tint="..."` fill the
    reference workbook's own `styles.xml` uses for its section-header fills."""
    r, g, b = int(hexcolor[0:2], 16), int(hexcolor[2:4], 16), int(hexcolor[4:6], 16)
    if tint >= 0:
        r = round(r + (255 - r) * tint)
        g = round(g + (255 - g) * tint)
        b = round(b + (255 - b) * tint)
    else:
        r, g, b = round(r * (1 + tint)), round(g * (1 + tint)), round(b * (1 + tint))
    return f"{r:02X}{g:02X}{b:02X}"


# Named roles, each resolved from the REAL theme -- not an invented palette. One tint pair per
# accent lets each worksheet section keep a distinct colour, matching the customer's own
# "colourful tables" convention (confirmed: the reference file's `styles.xml` carries this exact
# set of theme+tint pairs across its own section headers), rather than one flat corporate blue.
PALETTE = {
    "header_blue": "#" + _lighten(THEME["accent1"], 0.8),      # light blue section header
    "header_blue_dark": "#" + _lighten(THEME["accent1"], 0.6),
    "header_navy": "#" + THEME["dk2"],                          # dark navy band / title bar
    "header_navy_text": "#FFFFFF",
    "section_green": "#" + _lighten(THEME["accent3"], 0.8),     # e.g. Sales / income blocks
    "section_red": "#" + _lighten(THEME["accent2"], 0.8),       # e.g. Expense blocks
    "section_orange": "#" + _lighten(THEME["accent6"], 0.8),    # e.g. subtotal/variance blocks
    "section_teal": "#" + _lighten(THEME["accent5"], 0.8),      # e.g. plant/unit blocks
    "subtotal_band": "#" + _lighten(THEME["dk2"], 0.6),
    "grand_total_band": "#" + _lighten(THEME["dk2"], -0.25),
    "poc_manual_input": "#FFFF00",                              # pre-existing convention, unchanged
}


def base_formats(wb) -> dict:
    """Builds the standard shared format set against an open xlsxwriter.Workbook. Every existing
    caller's `fmt["hdr"]`/`fmt["money"]`/`fmt["poc"]` keys are preserved so this is a drop-in
    replacement for the ad hoc dict each builder used to construct inline -- no call site other
    than the dict's own construction needs to change.

    "hdr" now uses the REAL green header band (`HEADER_GREEN`), white bold text, matching
    PL INR /PL USD/BS PL Format's own real formatting (2026-11-05 correction -- see module
    docstring). "money_actual"/"subtotal_actual" are the grey-shaded variants for "Actuals"
    columns specifically; "money"/"subtotal" (unchanged keys) stay unshaded, for "Budget" columns
    and every other sheet that never had this grey-column convention to begin with."""
    return {
        "hdr": wb.add_format({
            "bold": True, "bg_color": HEADER_GREEN, "font_color": "#FFFFFF", "border": 1,
            "font_name": FONT_NAME, "font_size": FONT_SIZE_BODY, "align": "center",
            "valign": "vcenter",
        }),
        "hdr_navy": wb.add_format({
            "bold": True, "bg_color": PALETTE["header_navy"], "font_color": PALETTE["header_navy_text"],
            "border": 1, "font_name": FONT_NAME, "font_size": FONT_SIZE_LABEL,
        }),
        "label": wb.add_format({"font_name": FONT_NAME, "font_size": FONT_SIZE_LABEL}),
        "money": wb.add_format({
            "num_format": ACCOUNTING_FMT_4DP, "font_name": FONT_NAME, "font_size": FONT_SIZE_BODY,
        }),
        "money_int": wb.add_format({
            "num_format": ACCOUNTING_FMT, "font_name": FONT_NAME, "font_size": FONT_SIZE_BODY,
        }),
        "poc": wb.add_format({
            "num_format": ACCOUNTING_FMT_4DP, "bg_color": PALETTE["poc_manual_input"],
            "font_name": FONT_NAME, "font_size": FONT_SIZE_BODY,
        }),
        "subtotal": wb.add_format({
            "bold": True, "num_format": ACCOUNTING_FMT_4DP,
            "font_name": FONT_NAME, "font_size": FONT_SIZE_BODY, "top": 1, "bottom": 1,
        }),
        "money_actual": wb.add_format({
            "num_format": ACCOUNTING_FMT_4DP, "bg_color": ACTUALS_GREY,
            "font_name": FONT_NAME, "font_size": FONT_SIZE_BODY,
        }),
        "subtotal_actual": wb.add_format({
            "bold": True, "bg_color": ACTUALS_GREY, "num_format": ACCOUNTING_FMT_4DP,
            "font_name": FONT_NAME, "font_size": FONT_SIZE_BODY, "top": 1, "bottom": 1,
        }),
        "grand_total": wb.add_format({
            "bold": True, "bg_color": PALETTE["grand_total_band"], "font_color": "#FFFFFF",
            "num_format": ACCOUNTING_FMT_4DP, "font_name": FONT_NAME, "font_size": FONT_SIZE_BODY,
            "top": 6, "bottom": 1,
        }),
        "section_green": wb.add_format({"bold": True, "bg_color": PALETTE["section_green"],
                                        "font_name": FONT_NAME, "font_size": FONT_SIZE_BODY}),
        "section_red": wb.add_format({"bold": True, "bg_color": PALETTE["section_red"],
                                      "font_name": FONT_NAME, "font_size": FONT_SIZE_BODY}),
        "section_orange": wb.add_format({"bold": True, "bg_color": PALETTE["section_orange"],
                                         "font_name": FONT_NAME, "font_size": FONT_SIZE_BODY}),
        "section_teal": wb.add_format({"bold": True, "bg_color": PALETTE["section_teal"],
                                       "font_name": FONT_NAME, "font_size": FONT_SIZE_BODY}),
    }


# Reference workbook's own observed column-width bands (PL INR /Mapping /BS /PL all share this
# shape: a near-zero spacer column A, a wide label column B, then narrow data columns).
COL_WIDTH_SPACER = 0.55
COL_WIDTH_LABEL = 33.5
COL_WIDTH_DATA = 8.3


def apply_standard_columns(ws, label_col_idx: int = 1, spacer_col_idx: int = 0,
                          data_col_start: int = 2, data_col_end: int = 60):
    """Reproduces the reference workbook's own narrow-spacer / wide-label / narrow-data column
    band on a worksheet. Column indices are 0-based (xlsxwriter convention)."""
    ws.set_column(spacer_col_idx, spacer_col_idx, COL_WIDTH_SPACER)
    ws.set_column(label_col_idx, label_col_idx, COL_WIDTH_LABEL)
    ws.set_column(data_col_start, data_col_end, COL_WIDTH_DATA)
