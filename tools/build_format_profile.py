"""Generate the per-sheet customer format profiles from the customer's reference workbook.

Pipeline:  Trial - 2.xlsx --(tools/verify/workbook_format_profile.py)--> profile.json
           profile.json   --(this script)-->  services/mis_workbook_builder/format_profiles/<n>.json

A profile holds RESOLVED styles (theme/indexed colours -> RGB; border/alignment names -> xlsxwriter values) so the
builder never needs the reference workbook at run time. Two kinds of sheet map:
  * "aligned"  -- the generated sheet has the SAME row/column layout as the reference (PL INR, PL USD, Budget):
                  every styled reference cell is copied by (row, col).
  * "tabular"  -- variable-length data sheets: one style per column for the header row and one for data rows
                  (the modal reference style over the first data rows).
Usage: python -I tools\\build_format_profile.py <profile.json> [<out_dir>]
"""
import json
import os
import re
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "services", "mis_workbook_builder"))
import mis_format_profile as fp  # noqa: E402
from openpyxl.styles.colors import COLOR_INDEX  # noqa: E402
from openpyxl.utils import column_index_from_string as CI, get_column_letter  # noqa: E402

THEME_ORDER = ["lt1", "dk1", "lt2", "dk2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6"]
BORDER = {"": 0, "thin": 1, "medium": 2, "dashed": 3, "dotted": 4, "thick": 5, "double": 6, "hair": 7,
          "mediumDashed": 8, "dashDot": 9, "mediumDashDot": 10, "dashDotDot": 11, "mediumDashDotDot": 12, "slantDashDot": 13}

# sheet -> (kind, options). Sheets not listed get NO profile (their writers keep their own formatting).
SHEETS = {
    "PL INR ": ("aligned", {"rows": 82, "cols": 47, "unhide": True}),
    "PL USD": ("aligned", {"rows": 82, "cols": 51, "unhide": True}),
    "Budget 26-27": ("aligned", {"rows": 120, "cols": 21}),
    "Current month PL": ("tabular", {"hdr_row": 5, "data_row": 6, "sample_rows": 120}),
    "RAW TB": ("tabular", {"hdr_row": 5, "data_row": 6, "sample_rows": 120}),
    "PL ": ("tabular", {"hdr_row": 5, "data_row": 6, "sample_rows": 120}),
    "BS ": ("tabular", {"hdr_row": 4, "data_row": 5, "sample_rows": 120}),
    # 2026-11-18 (customer feedback #3, #9): the Mapping sheet and BS PL Format copy the reference cell by cell.
    "Mapping ": ("aligned", {"rows": 100, "cols": 28}),
    "BS PL format": ("aligned", {"rows": 142, "cols": 40, "out_name": "BS PL Format"}),
    # round 3 (2026-11-18): the three plant sheets copy the reference cell by cell (same rows/columns as the reference layout)
    "Plant wise": ("aligned", {"rows": 50, "cols": 20}),
    "Plant wise P&L": ("aligned", {"rows": 60, "cols": 16}),
    "Plant wise income and exp pivot": ("aligned", {"rows": 125, "cols": 20}),
    # Plant wise Exp: the reference layout is only a STYLE SOURCE -- mis_wf6a_plant_exp copies it block by block onto this build's
    # rows (month blocks <- reference rows 5-17, YTD block <- rows 207-219), so it is registered under a name no sheet uses.
    "Plant wise Exp": ("aligned", {"rows": 220, "cols": 14, "out_name": "Plant wise Exp (reference)"}),
}


def resolve(c):
    if not c:
        return None
    if c.startswith("rgb:"):
        v = c[4:]
        return "#" + v[-6:]
    if c.startswith("theme:"):
        _, i, tint = c.split(":")
        base = fp.THEME[THEME_ORDER[int(i)]] if THEME_ORDER[int(i)] in fp.THEME else {"lt1": "FFFFFF", "dk1": "000000"}[THEME_ORDER[int(i)]]
        return "#" + fp._lighten(base, float(tint))
    if c.startswith("idx:"):
        i = int(c[4:])
        return "#" + COLOR_INDEX[i][-6:] if i < len(COLOR_INDEX) else None
    return None


def style_of(x):
    f = x["font"]
    st = {"font_name": f[0] or "Calibri", "font_size": f[1] or 11}
    if f[2]:
        st["bold"] = 1
    if f[3]:
        st["italic"] = 1
    col = resolve(f[4])
    if col and col != "#000000":
        st["font_color"] = col
    if x["fill"]:
        bg = resolve(x["fill"][1])
        if bg:
            st["bg_color"] = bg
            st["pattern"] = 1
    for name, v in zip(("left", "right", "top", "bottom"), x["bd"]):
        if v:
            st[name] = BORDER.get(v, 1)
    if x["nf"] and x["nf"] != "General":
        st["num_format"] = x["nf"]
    al = x["al"]
    if al[0] and al[0] != "general":
        st["align"] = al[0]
    if al[1]:
        st["indent"] = int(al[1])
    if al[2]:
        st["text_wrap"] = 1
    return st


def xml_props(ref_xlsx, sheet_name, unhide):
    """Exact column widths / hidden flags / frozen pane / gridlines / zoom from the reference sheet XML."""
    import zipfile
    z = zipfile.ZipFile(ref_xlsx)
    wb = z.read("xl/workbook.xml").decode("utf8")
    rels = z.read("xl/_rels/workbook.xml.rels").decode("utf8")
    rid = re.search(r'<sheet name="%s" [^>]*r:id="([^"]+)"' % re.escape(sheet_name.replace("&", "&amp;")), wb).group(1)
    t = re.search(r'<Relationship [^>]*Id="%s"[^>]*Target="([^"]+)"' % rid, rels) or re.search(r'<Relationship [^>]*Target="([^"]+)"[^>]*Id="%s"' % rid, rels)
    s = z.read("xl/" + t.group(1)).decode("utf8", "ignore")
    head = s[:200000]
    widths, hidden = {}, []
    cols = re.search(r"<cols>.*?</cols>", head, re.S)
    for c in re.findall(r"<col [^>]*>", cols.group(0) if cols else ""):
        mn, mx = int(re.search(r'min="(\d+)"', c).group(1)), int(re.search(r'max="(\d+)"', c).group(1))
        w = re.search(r'width="([\d.]+)"', c)
        for i in range(mn, min(mx, 80) + 1):
            if w:
                widths[i] = float(w.group(1))
            if 'hidden="1"' in c and not unhide:
                hidden.append(i)
    pane = re.search(r"<pane [^>]*>", head)
    freeze = None
    if pane and 'state="frozen"' in pane.group(0):
        xs = int(re.search(r'xSplit="(\d+)"', pane.group(0)).group(1)) if "xSplit" in pane.group(0) else 0
        ys = int(re.search(r'ySplit="(\d+)"', pane.group(0)).group(1)) if "ySplit" in pane.group(0) else 0
        freeze = [ys, xs]
    grid = not re.search(r'showGridLines="0"', head[:2000])
    zoom = re.search(r'zoomScale="(\d+)"', head[:2000])
    fmt = re.search(r'<sheetFormatPr[^>]*defaultRowHeight="([\d.]+)"', head)
    return {"gridlines": grid, "zoom": int(zoom.group(1)) if zoom else None, "freeze": freeze, "colw": widths,
            "hidden": hidden, "default_row_h": float(fmt.group(1)) if fmt else None}


def props_of(sd, ref_xlsx, name, unhide):
    p = xml_props(ref_xlsx, name, unhide)
    p["rowh"] = {int(k): v for k, v in sd["rowh"].items()}
    p["tab"] = sd.get("tab")
    return p


def main(src, ref_xlsx, out_dir):
    prof = json.load(open(src, encoding="utf-8"))
    os.makedirs(out_dir, exist_ok=True)
    for name, (kind, opt) in SHEETS.items():
        key = name if name in prof else name.strip()
        if key not in prof:
            print("skip (not in profile):", name)
            continue
        sd = prof[key]
        styles, sid = [], {}

        def intern(st):
            k = json.dumps(st, sort_keys=True)
            if k not in sid:
                sid[k] = len(styles)
                styles.append(st)
            return sid[k]

        out = {"sheet": opt.get("out_name", name), "kind": kind, "props": props_of(sd, ref_xlsx, name, opt.get("unhide", False))}
        if kind == "aligned":
            cells = {}
            for coord, x in sd["cells"].items():
                m = re.fullmatch(r"([A-Z]+)(\d+)", coord)
                c, r = CI(m.group(1)), int(m.group(2))
                if r <= opt["rows"] and c <= opt["cols"]:
                    cells[f"{r},{c}"] = intern(style_of(x))
            out["cells"] = cells
        else:
            hdr, data = {}, {}
            by_col = {}
            for coord, x in sd["cells"].items():
                m = re.fullmatch(r"([A-Z]+)(\d+)", coord)
                c, r = CI(m.group(1)), int(m.group(2))
                if r == opt["hdr_row"]:
                    hdr[c] = intern(style_of(x))
                elif opt["data_row"] <= r < opt["data_row"] + opt["sample_rows"]:
                    by_col.setdefault(c, []).append(json.dumps(style_of(x), sort_keys=True))
            for c, lst in by_col.items():
                data[c] = intern(json.loads(Counter(lst).most_common(1)[0][0]))
            out.update({"hdr_row": opt["hdr_row"], "data_row": opt["data_row"], "hdr": hdr, "data": data})
        out["styles"] = styles
        fn = re.sub(r"[^A-Za-z0-9]+", "_", name.strip()).strip("_").lower() + ".json"
        json.dump(out, open(os.path.join(out_dir, fn), "w", encoding="utf-8"), separators=(",", ":"))
        print(f"{name!r:20} {kind:8} styles={len(styles):3} -> {fn}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else os.path.join(os.path.dirname(HERE), "services", "mis_workbook_builder", "format_profiles"))
