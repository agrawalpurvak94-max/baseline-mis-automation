"""The uploaded Budget sheet's own FORMATTING, read from the file the Finance user uploaded (client feedback 2026-11-23, item 3:
"the Budget tab should be an exact replica of the uploaded Budget file; the upload file is the holy grail of truth").

Why this exists: the engine stages only the Budget's cell VALUES (stg.wf4_cell). Hidden rows, column outline levels, widths and row heights of the upload
never reached the workbook builder. This module reads them straight from the uploaded .xlsx (ZIP/XML level, no Excel, no openpyxl -- a Budget
sheet is small, but the RAW TB it may be embedded in is not) and `record()` stores them per reporting period (ctl.budget_sheet_format, V0031).
mis.usp_wf6_prepare_workbook_payload returns the newest record as `wf4_budget_format`; services/mis_workbook_builder/mis_wf4_workbook.apply_budget_format
applies it. Nothing here changes the Budget's values.

Read-only on the upload. Pure functions except `record()`, which writes one append-only row through the stored procedure.
"""
from __future__ import annotations

import colorsys
import hashlib
import io
import json
import re
import zipfile
from xml.etree import ElementTree as ET

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
_THEME_ORDER = ["lt1", "dk1", "lt2", "dk2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6", "hlink", "folHlink"]


def _sheet_path(z: zipfile.ZipFile, sheet: str) -> str:
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rid = None
    for s in wb.find("m:sheets", NS):
        if s.get("name") == sheet:
            rid = s.get("{%s}id" % NS["r"])
    if rid is None:
        raise ValueError(f"sheet '{sheet}' not found")
    rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    for rel in rels:
        if rel.get("Id") == rid:
            t = rel.get("Target")
            return t.lstrip("/") if t.startswith("/") else "xl/" + t
    raise ValueError("sheet relationship not found")


def _theme_rgb(z: zipfile.ZipFile, index: int) -> str | None:
    try:
        th = ET.fromstring(z.read("xl/theme/theme1.xml"))
        scheme = th.find(".//a:clrScheme", NS)
        el = scheme.find("a:" + _THEME_ORDER[index], NS)
        c = el[0]
        return (c.get("val") if c.tag.endswith("srgbClr") else c.get("lastClr")) or None
    except Exception:  # noqa: BLE001
        return None


def _tint(rgb: str, tint: float) -> str:
    r, g, b = (int(rgb[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    l = l * (1 + tint) if tint < 0 else l * (1 - tint) + tint
    r, g, b = colorsys.hls_to_rgb(h, max(0.0, min(1.0, l)), s)
    return "%02X%02X%02X" % (round(r * 255), round(g * 255), round(b * 255))


def extract(xlsx: bytes, sheet: str) -> dict:
    """{"version":1, "sheet":..., "gridlines": bool, "tab_rgb": "RRGGBB"|None, "hidden_rows": [...], "row_heights": {"1": 15.75, ...},
        "cols": [{"min","max","width","hidden","level"}], "default_row_height": float|None}"""
    z = zipfile.ZipFile(io.BytesIO(xlsx))
    root = ET.fromstring(z.read(_sheet_path(z, sheet)))
    out: dict = {"version": 1, "sheet": sheet, "gridlines": True, "tab_rgb": None, "hidden_rows": [], "row_heights": {}, "cols": [],
                 "default_row_height": None}
    tab = root.find("m:sheetPr/m:tabColor", NS)
    if tab is not None:
        if tab.get("rgb"):
            out["tab_rgb"] = tab.get("rgb")[-6:].upper()
        elif tab.get("theme") is not None:
            base = _theme_rgb(z, int(tab.get("theme")))
            if base:
                out["tab_rgb"] = _tint(base.upper(), float(tab.get("tint") or 0))
    view = root.find("m:sheetViews/m:sheetView", NS)
    if view is not None and view.get("showGridLines") in ("0", "false"):
        out["gridlines"] = False
    fp = root.find("m:sheetFormatPr", NS)
    if fp is not None and fp.get("defaultRowHeight"):
        out["default_row_height"] = float(fp.get("defaultRowHeight"))
    for c in root.findall("m:cols/m:col", NS):
        out["cols"].append({"min": int(c.get("min")), "max": int(c.get("max")),
                            "width": float(c.get("width")) if c.get("width") else None,
                            "hidden": c.get("hidden") in ("1", "true"), "level": int(c.get("outlineLevel") or 0)})
    for r in root.findall("m:sheetData/m:row", NS):
        n = int(r.get("r"))
        if r.get("hidden") in ("1", "true"):
            out["hidden_rows"].append(n)
        if r.get("ht") and r.get("customHeight") in ("1", "true"):
            out["row_heights"][str(n)] = float(r.get("ht"))
    out.update(_cell_formats(xlsx, sheet, z))
    return out


# openpyxl border style -> kept as the OOXML name; the builder maps it to xlsxwriter's index
STAGED_LAST_COL = 19            # the engine stages columns A..S of the Budget (labels + 12 months + 4 quarters + FY); T.. are outside that region


def _color(c, z):
    """openpyxl Color -> 'RRGGBB' or None (theme colours resolved through the workbook's own theme and tint)."""
    if c is None:
        return None
    try:
        if c.type == "rgb" and isinstance(c.rgb, str):
            return c.rgb[-6:].upper()
        if c.type == "theme":
            base = _theme_rgb(z, int(c.theme))
            return _tint(base.upper(), float(c.tint or 0)) if base else None
        if c.type == "indexed":
            from openpyxl.styles.colors import COLOR_INDEX
            v = COLOR_INDEX[int(c.indexed)]
            return v[-6:].upper() if isinstance(v, str) and len(v) >= 6 else None
    except Exception:  # noqa: BLE001
        return None
    return None


def _cell_formats(xlsx: bytes, sheet: str, z: zipfile.ZipFile) -> dict:
    """Per-cell formatting of the uploaded sheet (font, solid fill, number format, borders, alignment), the formulas of its cells, and the values of any
    cell outside the staged A..S region. {"styles": [...], "cell_styles": {"r,c": index}, "formulas": {"r,c": "SUM(C3:E3)"}, "extra_cells": [{r,c,v}]}.
    Formulas that point outside the sheet (external links, e.g. '=[1]Adcock!B92') are not captured: their cached value is what the engine stages."""
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(xlsx), data_only=False)
    ws = wb[sheet]
    ws_cached = openpyxl.load_workbook(io.BytesIO(xlsx), data_only=True)[sheet]
    styles, index, cell_styles, formulas, extra = [], {}, {}, {}, []
    for row in ws.iter_rows():
        for c in row:
            has_value = c.value is not None
            st = {
                "font": {"name": c.font.name, "size": float(c.font.sz) if c.font.sz else None, "bold": bool(c.font.b), "italic": bool(c.font.i),
                         "underline": bool(c.font.u), "color": _color(c.font.color, z)},
                "fill": _color(c.fill.fgColor, z) if c.fill and c.fill.fill_type == "solid" else None,
                "numfmt": c.number_format,
                "border": {k: (getattr(c.border, k).style if getattr(c.border, k) is not None else None) for k in ("left", "right", "top", "bottom")},
                "align": {"h": c.alignment.horizontal, "v": c.alignment.vertical, "wrap": bool(c.alignment.wrap_text), "indent": int(c.alignment.indent or 0)},
            }
            key = json.dumps(st, sort_keys=True)
            if key not in index:
                index[key] = len(styles)
                styles.append(st)
            default = (st["fill"] is None and st["numfmt"] == "General" and not any(st["border"].values()) and not st["font"]["bold"]
                       and not st["font"]["italic"] and st["align"]["h"] is None)
            if has_value or not default:
                cell_styles[f"{c.row},{c.column}"] = index[key]
            if isinstance(c.value, str) and c.value.startswith("=") and "[" not in c.value:
                formulas[f"{c.row},{c.column}"] = c.value[1:]
            if has_value and c.column > STAGED_LAST_COL and not (isinstance(c.value, str) and c.value.startswith("=") and "[" in c.value):
                is_f = isinstance(c.value, str) and c.value.startswith("=")
                extra.append({"r": c.row, "c": c.column, "v": ws_cached.cell(c.row, c.column).value if is_f else c.value,
                              "f": c.value[1:] if is_f else None})
    return {"styles": styles, "cell_styles": cell_styles, "formulas": formulas, "extra_cells": extra}


def find_budget_source(job: dict, budget_sheet: str = "Budget 26-27") -> tuple[str, str, bytes] | None:
    """(original file name, sheet name, bytes) of the upload that carries the Budget: the separate Budget file when one was uploaded, else the RAW TB
    upload that already contains the sheet. None when neither can be read."""
    for role in ("budget", "raw_tb"):
        for i in job.get("inputs", []):
            if i.get("role") != role:
                continue
            try:
                with open(i["stored_path"], "rb") as f:
                    data = f.read()
                names = [s.get("name") for s in ET.fromstring(zipfile.ZipFile(io.BytesIO(data)).read("xl/workbook.xml")).find("m:sheets", NS)]
            except Exception:  # noqa: BLE001
                continue
            sheet = budget_sheet if budget_sheet in names else (names[0] if role == "budget" and names else None)
            if sheet:
                return i.get("original_name") or role, sheet, data
    return None


def record(sql_call, job: dict, who: str) -> dict | None:
    """Reads the upload's Budget formatting and records it for the job's reporting period. Returns {"format_id", "created", "hidden_rows"} or None when the
    upload cannot be read (the run then falls back to the builder's zero-row rule; it is never blocked by this)."""
    src = find_budget_source(job)
    if src is None:
        return None
    name, sheet, data = src
    fmt = extract(data, sheet)
    row = sql_call("EXEC mis.usp_budget_format_record @reporting_period = ?, @source_file = ?, @source_sha256 = ?, @sheet_name = ?, "
                   "@format_json = ?, @loaded_by = ?",
                   (job["period"], name[:260], hashlib.sha256(data).hexdigest(), sheet, json.dumps(fmt, sort_keys=True), who))[0]
    return {"format_id": int(row["format_id"]), "created": bool(row["created"]), "hidden_rows": fmt["hidden_rows"]}
