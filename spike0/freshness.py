"""OOXML-side pivot-cache freshness detector (no Excel needed).  Compares a workbook's pivot cache with its own source range.
Fail-closed: anything unreadable or unexpected => fresh=False with a reason.  Input must be inside the workspace.
`data_written` (naive local datetime) is supplied by the BUILDER (not read from docProps): the time the source data was last written."""
import sys, os, re, zipfile, datetime
sys.dont_write_bytecode = True
import lxml.etree as ET
from spike0_common import FIELDS, UNITS
from result_guard import inside_workspace

M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
RNS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def _serial_to_dt(s):
    return datetime.datetime(1899, 12, 30) + datetime.timedelta(days=float(s))


def _col_to_idx(col):
    n = 0
    for ch in col:
        n = n * 26 + ord(ch) - 64
    return n


def _shared_strings(z):
    out = []
    if "xl/sharedStrings.xml" in z.namelist():
        for ev, el in ET.iterparse(z.open("xl/sharedStrings.xml"), events=("end",)):
            if el.tag == M + "si":
                out.append("".join(t.text or "" for t in el.iter(M + "t")))
                el.clear()
    return out


def _sheet_part(z, sheet_name):
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
    for s in wb.find(M + "sheets"):
        if s.get("name") == sheet_name:
            t = rels[s.get(RNS + "id")]
            return t[1:] if t.startswith("/") else "xl/" + t
    return None


def detect(path, data_written):
    r = {"path_ok": inside_workspace(path), "fresh": False, "reasons": [], "metrics": {}}
    if not r["path_ok"]:
        r["reasons"].append("PATH_OUTSIDE_WORKSPACE"); return r
    try:
        z = zipfile.ZipFile(path)
        names = z.namelist()
        cdef_name = next((n for n in names if n.startswith("xl/pivotCache/pivotCacheDefinition")), None)
        if not cdef_name:
            r["reasons"].append("NO_PIVOT_CACHE"); return r
        cd = ET.fromstring(z.read(cdef_name))
        ws = cd.find(f"{M}cacheSource/{M}worksheetSource")
        sheet, ref = ws.get("sheet"), ws.get("ref")
        m = re.fullmatch(r"([A-Z]+)(\d+):([A-Z]+)(\d+)", ref)
        c1, r1, c2, r2 = _col_to_idx(m.group(1)), int(m.group(2)), _col_to_idx(m.group(3)), int(m.group(4))
        rc = int(cd.get("recordCount"))
        refreshed = _serial_to_dt(cd.get("refreshedDate"))
        fields = [cf.get("name") for cf in cd.find(M + "cacheFields")]
        shared = []
        for cf in cd.find(M + "cacheFields"):
            si = cf.find(M + "sharedItems")
            shared.append([x.get("v") for x in si] if si is not None and any(x.tag == M + "s" for x in si) else None)
        r["metrics"].update({"source_sheet": sheet, "source_ref": ref, "record_count": rc, "cache_refreshed": refreshed.isoformat(timespec="seconds"),
                             "data_written": data_written.isoformat(timespec="seconds")})
        # --- cache records
        rec_name = next((n for n in names if n.startswith("xl/pivotCache/pivotCacheRecords")), None)
        records = []
        if rec_name:
            for ev, el in ET.iterparse(z.open(rec_name), events=("end",)):
                if el.tag == M + "r":
                    row = []
                    for ch in el:
                        if ch.tag == M + "x":
                            row.append(("x", int(ch.get("v"))))
                        elif ch.tag == M + "n":
                            row.append(("n", float(ch.get("v"))))
                        else:
                            row.append(("s", ch.get("v")))
                    records.append(row); el.clear()
        # --- source sheet cells
        part = _sheet_part(z, sheet)
        if not part:
            r["reasons"].append("SOURCE_SHEET_MISSING"); return r
        ss = _shared_strings(z)
        grid, maxrow = {}, 0
        for ev, el in ET.iterparse(z.open(part), events=("end",)):
            if el.tag == M + "c":
                ref_ = el.get("r"); mm = re.fullmatch(r"([A-Z]+)(\d+)", ref_)
                col, row = _col_to_idx(mm.group(1)), int(mm.group(2))
                f, v, t = el.find(M + "f"), el.find(M + "v"), el.get("t")
                if t == "inlineStr":                      # this openpyxl build writes inline strings
                    grid[(row, col)] = ("c", "".join(x.text or "" for x in el.iter(M + "t")))
                    v = v if v is not None else el.find(M + "is")
                elif v is not None and v.text is not None:
                    val = ss[int(v.text)] if t == "s" else (float(v.text) if t in (None, "n") else v.text)
                    grid[(row, col)] = ("f", val) if f is not None else ("c", val)
                elif f is not None:
                    grid[(row, col)] = ("f", None)
                if col <= 26 and row >= r1 and (v is not None or f is not None):
                    maxrow = max(maxrow, row)
                el.clear()
        r["metrics"]["max_used_row_in_source_columns"] = maxrow
        # --- checks
        if rc != r2 - r1:
            r["reasons"].append(f"RECORDCOUNT_{rc}_NE_RANGE_ROWS_{r2 - r1}")
        if len(records) != rc:
            r["reasons"].append(f"RECORDS_PRESENT_{len(records)}_NE_RECORDCOUNT_{rc}")
        if maxrow > r2:
            r["reasons"].append(f"ROWS_OUTSIDE_CACHED_RANGE (data to row {maxrow}, cache ends row {r2})")
        hdr = [grid.get((r1, c), (None, None))[1] for c in range(c1, c2 + 1)]
        hdr = [str(h) if h is not None else None for h in hdr]
        if hdr != fields:
            diff = [(i, a, b) for i, (a, b) in enumerate(zip(hdr, fields)) if a != b]
            r["reasons"].append(f"HEADER_NE_CACHE_FIELDS {diff[:3]}")
        # compare constants (cols: 1..5 text/num, 9 'I' const, 12..26 units) record vs sheet; derive F,G,H,J,K from units
        mism = 0
        const_cols = [0, 1, 2, 3, 4, 8] + list(range(11, 26))
        for i, rec in enumerate(records[: r2 - r1]):
            srow = r1 + 1 + i
            for ci in const_cols:
                kind, v = rec[ci]
                if kind == "x":
                    v = shared[ci][v] if shared[ci] else v
                cell = grid.get((srow, c1 + ci))
                sv = cell[1] if cell else None
                if isinstance(v, float) or isinstance(sv, float):
                    try:
                        if sv is None or abs(float(v) - float(sv)) > 0.005:
                            mism += 1
                    except Exception:
                        mism += 1
                elif (v if v is not None else None) != (sv if sv is not None else None):
                    mism += 1
        r["metrics"]["constant_cell_mismatches_cache_vs_sheet"] = mism
        if mism:
            r["reasons"].append(f"CACHE_VALUES_NE_SOURCE ({mism} cells)")
        if refreshed < data_written:
            r["reasons"].append(f"CACHE_OLDER_THAN_DATA_WRITE ({refreshed.isoformat(timespec='seconds')} < {data_written.isoformat(timespec='seconds')})")
    except Exception as e:
        r["reasons"].append(f"UNREADABLE:{type(e).__name__}")
        return r
    r["fresh"] = len(r["reasons"]) == 0
    return r


if __name__ == "__main__":
    import json
    p = sys.argv[1]
    dw = datetime.datetime.fromisoformat(sys.argv[2])
    print(json.dumps(detect(p, dw), indent=1))
