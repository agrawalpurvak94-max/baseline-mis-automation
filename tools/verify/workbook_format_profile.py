"""Extract a per-sheet format/formula profile from an xlsx into JSON (fonts, fills, borders, number formats,
widths, heights, merges, freeze panes, gridlines, formulas + cached values). Read-only; opens the file given.
Added 2026-11-18 for the customer-feedback reconciliation (the basis for a per-sheet style profile).
usage: python -I tools/verify/workbook_format_profile.py <xlsx> <out.json> [sheet names, "|" separated]
"""
import json, sys
import openpyxl
from openpyxl.utils import get_column_letter

path, out = sys.argv[1], sys.argv[2]
want = sys.argv[3].split('|') if len(sys.argv) > 3 else None

def color(c):
    if c is None:
        return None
    if c.type == 'rgb':
        return 'rgb:' + str(c.rgb)
    if c.type == 'theme':
        return f'theme:{c.theme}:{round(c.tint or 0, 2)}'
    if c.type == 'indexed':
        return f'idx:{c.indexed}'
    return None

def side(s):
    return (s.style or '') if s is not None else ''

wbf = openpyxl.load_workbook(path)
wbv = openpyxl.load_workbook(path, data_only=True)
prof = {}
for ws in wbf.worksheets:
    if want and ws.title not in want:
        continue
    wv = wbv[ws.title]
    d = {
        'dims': ws.dimensions, 'state': ws.sheet_state,
        'freeze': ws.freeze_panes, 'gridlines': ws.sheet_view.showGridLines,
        'zoom': ws.sheet_view.zoomScale, 'tab': color(ws.sheet_properties.tabColor),
        'merged': [str(m) for m in ws.merged_cells.ranges],
        'colw': {k: round(v.width, 2) for k, v in ws.column_dimensions.items() if v.width},
        'colhidden': [k for k, v in ws.column_dimensions.items() if v.hidden],
        'rowh': {k: v.height for k, v in ws.row_dimensions.items() if v.height},
        'rowhidden': [k for k, v in ws.row_dimensions.items() if v.hidden],
        'default_row_h': ws.sheet_format.defaultRowHeight,
        'default_col_w': ws.sheet_format.defaultColWidth,
        'print_area': str(ws.print_area) if ws.print_area else None,
        'orientation': ws.page_setup.orientation, 'fit': ws.page_setup.fitToWidth,
        'pivots': len(getattr(ws, '_pivots', [])),
        'cells': {},
    }
    for row in ws.iter_rows():
        for c in row:
            has_fmt = c.has_style
            # left/right borders count too (customer feedback 2026-11-19 #3): a blank cell whose only formatting is a vertical
            # border line used to be dropped here, which broke every solid column line on BS PL Format.
            if c.value is None and not (has_fmt and (c.fill.fgColor.type != 'rgb' or c.fill.fgColor.rgb not in ('00000000', None) or c.border.top.style or c.border.bottom.style or c.border.left.style or c.border.right.style)):
                continue
            v = wv[c.coordinate].value
            d['cells'][c.coordinate] = {
                'v': c.value if not hasattr(c.value, 'text') else 'ARRAY:' + str(c.value.text),
                'cv': v,
                'font': [c.font.name, c.font.sz, bool(c.font.b), bool(c.font.i), color(c.font.color)],
                'fill': [c.fill.fill_type, color(c.fill.fgColor)] if c.fill.fill_type else None,
                'bd': [side(c.border.left), side(c.border.right), side(c.border.top), side(c.border.bottom)],
                'nf': c.number_format,
                'al': [c.alignment.horizontal, c.alignment.indent, c.alignment.wrap_text],
                'cm': c.comment.text[:80] if c.comment else None,
            }
    prof[ws.title] = d
json.dump(prof, open(out, 'w'), default=str)
print('ok', {k: (v['dims'], len(v['cells'])) for k, v in prof.items()})
