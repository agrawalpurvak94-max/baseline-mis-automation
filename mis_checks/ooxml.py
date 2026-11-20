"""Read-only OOXML readers (zipfile + lxml). Handle BOTH inline strings and shared strings, explicit and shared formulas (Spike 0 K-9)."""
import re
import zipfile
import lxml.etree as ET

M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
RNS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def col_to_idx(col):
    n = 0
    for ch in col:
        n = n * 26 + ord(ch) - 64
    return n


def idx_to_col(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def parse_ref(ref):
    m = re.fullmatch(r"([A-Z]+)(\d+):([A-Z]+)(\d+)", ref)
    if not m:
        raise ValueError(f"bad range: {ref!r}")
    return col_to_idx(m.group(1)), int(m.group(2)), col_to_idx(m.group(3)), int(m.group(4))


def _sheet_part(z, name):
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
    for s in wb.find(M + "sheets"):
        if s.get("name") == name:
            t = rels[s.get(RNS + "id")]
            return t[1:] if t.startswith("/") else "xl/" + t
    raise KeyError(f"sheet not found (exact name incl. spaces): {name!r}")


def sheet_names(path):
    with zipfile.ZipFile(path) as z:
        return [s.get("name") for s in ET.fromstring(z.read("xl/workbook.xml")).find(M + "sheets")]


def _shared_strings(z):
    out = []
    if "xl/sharedStrings.xml" in z.namelist():
        for ev, el in ET.iterparse(z.open("xl/sharedStrings.xml"), events=("end",)):
            if el.tag == M + "si":
                out.append("".join(t.text or "" for t in el.iter(M + "t")))
                el.clear()
    return out


def read_sheet_cells(path, sheet):
    """-> {addr: {'formula': str|None, 'shared_child': bool, 'value': str|float|None, 'type': t}}"""
    cells = {}
    with zipfile.ZipFile(path) as z:
        part = _sheet_part(z, sheet)
        ss = _shared_strings(z)
        for ev, el in ET.iterparse(z.open(part), events=("end",)):
            if el.tag != M + "c":
                continue
            addr, t = el.get("r"), el.get("t")
            f, v = el.find(M + "f"), el.find(M + "v")
            val = None
            if t == "inlineStr":
                val = "".join(x.text or "" for x in el.iter(M + "t"))
            elif v is not None and v.text is not None:
                val = ss[int(v.text)] if t == "s" else (float(v.text) if t in (None, "n") else v.text)
            ftxt, child = None, False
            if f is not None:
                if f.get("t") == "shared" and not (f.text or "").strip():
                    child = True
                else:
                    ftxt = f.text or ""
            if val is not None or f is not None:
                cells[addr] = {"formula": ftxt, "shared_child": child, "value": val, "type": t}
            el.clear()
    return cells


def read_sheet_formulas(path, sheet):
    return {a: c["formula"] for a, c in read_sheet_cells(path, sheet).items() if c["formula"]}


def count_nonblank(path, sheet, ref):
    c1, r1, c2, r2 = parse_ref(ref)
    n = 0
    for addr, c in read_sheet_cells(path, sheet).items():
        m = re.fullmatch(r"([A-Z]+)(\d+)", addr)
        col, row = col_to_idx(m.group(1)), int(m.group(2))
        if c1 <= col <= c2 and r1 <= row <= r2 and (c["value"] not in (None, "") or c["formula"] or c["shared_child"]):
            n += 1
    return n


def read_pivot_cache(path):
    with zipfile.ZipFile(path) as z:
        name = next((n for n in z.namelist() if n.startswith("xl/pivotCache/pivotCacheDefinition") and n.endswith(".xml")), None)
        if not name:
            raise KeyError("no pivot cache definition")
        cd = ET.fromstring(z.read(name))
        ws = cd.find(f"{M}cacheSource/{M}worksheetSource")
        fields, items = [], {}
        for cf in cd.find(M + "cacheFields"):
            fields.append(cf.get("name"))
            si = cf.find(M + "sharedItems")
            if si is not None:
                strs = [x.get("v") for x in si if x.tag == M + "s"]
                if strs:
                    items[cf.get("name")] = strs
        return {"fields": fields, "items_by_field": items, "source_sheet": ws.get("sheet"), "source_ref": ws.get("ref"),
                "record_count": int(cd.get("recordCount")), "refresh_on_load": cd.get("refreshOnLoad") == "1"}


def pivot_table_names(path):
    with zipfile.ZipFile(path) as z:
        return sorted(re.search(r'name="([^"]+)"', z.read(n).decode("utf8")).group(1)
                      for n in z.namelist() if n.startswith("xl/pivotTables/pivotTable") and n.endswith(".xml"))
