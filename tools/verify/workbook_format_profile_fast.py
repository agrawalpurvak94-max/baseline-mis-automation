"""Fast, openpyxl-free twin of tools/verify/workbook_format_profile.py (added 2026-11-19, customer feedback round 5).

Reads the styles straight from the xlsx's OOXML parts for the NAMED sheets only (the customer's reference workbook is
~7 MB with a 52 MB sheet; `openpyxl.load_workbook` on it takes minutes, this takes seconds) and writes the SAME JSON schema
as workbook_format_profile.py, so tools/build_format_profile.py consumes it unchanged.

Behaviour difference from the openpyxl extractor (deliberate -- it is the root cause of customer comment #3, "BS PL Format:
solid lines are broken"): an empty cell is kept when it carries a LEFT or RIGHT border as well as a fill or a top/bottom
border. The old filter dropped blank cells whose only formatting was a vertical border line, so every blank row between two
filled rows lost its line and the column borders came out dashed.

usage: python -I tools/verify/workbook_format_profile_fast.py <xlsx> <out.json> "<sheet>|<sheet>..."
"""
import json
import re
import sys
import zipfile
from xml.etree import ElementTree as ET

from openpyxl.styles.numbers import BUILTIN_FORMATS

M = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS = {"m": M}


def _color(e):
    if e is None:
        return None
    a = e.attrib
    if "rgb" in a:
        return "rgb:" + a["rgb"]
    if "theme" in a:
        return f"theme:{a['theme']}:{round(float(a.get('tint', 0) or 0), 2)}"
    if "indexed" in a:
        return f"idx:{a['indexed']}"
    return None


def _read_styles(z):
    st = ET.fromstring(z.read("xl/styles.xml"))
    nf_el = st.find("m:numFmts", NS)
    numfmts = {int(n.get("numFmtId")): n.get("formatCode") for n in (nf_el if nf_el is not None else [])}
    fonts = []
    for f in st.find("m:fonts", NS):
        nm, sz, c = f.find("m:name", NS), f.find("m:sz", NS), f.find("m:color", NS)
        fonts.append([nm.get("val") if nm is not None else None, float(sz.get("val")) if sz is not None else None,
                      f.find("m:b", NS) is not None and f.find("m:b", NS).get("val", "1") not in ("0", "false"),
                      f.find("m:i", NS) is not None and f.find("m:i", NS).get("val", "1") not in ("0", "false"),
                      _color(c)])
    fills = []
    for f in st.find("m:fills", NS):
        pf = f.find("m:patternFill", NS)
        if pf is None or pf.get("patternType") in (None, "none"):
            fills.append(None)
        else:
            fills.append([pf.get("patternType"), _color(pf.find("m:fgColor", NS))])
    borders = []
    for b in st.find("m:borders", NS):
        borders.append([(b.find("m:" + s, NS).get("style") or "") if b.find("m:" + s, NS) is not None else ""
                        for s in ("left", "right", "top", "bottom")])
    xfs = []
    for x in st.find("m:cellXfs", NS):
        al = x.find("m:alignment", NS)
        nid = int(x.get("numFmtId", 0))
        xfs.append({"font": int(x.get("fontId", 0)), "fill": int(x.get("fillId", 0)), "bd": int(x.get("borderId", 0)),
                    "nf": numfmts.get(nid) or BUILTIN_FORMATS.get(nid, "General"),
                    "al": [al.get("horizontal") if al is not None else None,
                           al.get("indent") if al is not None else 0,
                           (al.get("wrapText") in ("1", "true")) if al is not None else False]})
    return fonts, fills, borders, xfs


def main(path, out, want):
    z = zipfile.ZipFile(path)
    fonts, fills, borders, xfs = _read_styles(z)
    ss = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")):
            ss.append("".join(t.text or "" for t in si.iter("{%s}t" % M)))
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
    prof = {}
    for sh in wb.find("m:sheets", NS):
        name = sh.get("name")
        if want and name not in want:
            continue
        part = "xl/" + rels[sh.get("{%s}id" % R)].lstrip("/").replace("xl/", "")
        root = ET.fromstring(z.read(part))
        tab = root.find("m:sheetPr/m:tabColor", NS)
        d = {"tab": _color(tab), "rowh": {}, "cells": {}}
        for row in root.iter("{%s}row" % M):
            if row.get("ht"):
                d["rowh"][int(row.get("r"))] = float(row.get("ht"))
            for c in row.iter("{%s}c" % M):
                xf = xfs[int(c.get("s", 0))]
                bd = borders[xf["bd"]]
                fill = fills[xf["fill"]]
                has_value = c.find("m:v", NS) is not None or c.find("m:f", NS) is not None or c.find("m:is", NS) is not None
                if not has_value and not (fill or any(bd)):
                    continue
                d["cells"][c.get("r")] = {"font": fonts[xf["font"]], "fill": fill, "bd": bd, "nf": xf["nf"], "al": xf["al"]}
        prof[name] = d
    json.dump(prof, open(out, "w"), default=str)
    print("ok", {k: len(v["cells"]) for k, v in prof.items()})


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3].split("|") if len(sys.argv) > 3 else None)
