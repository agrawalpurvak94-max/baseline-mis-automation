"""R1 -- workbook creation / formula-preservation / name-fidelity. Compares the AUTHORED workbook (openpyxl + injected pivot parts) with the copy
Excel saved after open+refresh+recalc.  OOXML-level only; no cell values are printed."""
import sys, os, re, zipfile, json, collections
sys.dont_write_bytecode = True
import lxml.etree as ET
from spike0_common import *

M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
RNS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def _rc(ref):
    m = re.fullmatch(r"([A-Z]+)(\d+)", ref); col = 0
    for ch in m.group(1):
        col = col * 26 + ord(ch) - 64
    return int(m.group(2)), col


def _colname(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26); s = chr(65 + r) + s
    return s


def expand_shared(master_text, master_ref, child_ref):
    """translate relative A1 references of a shared-formula master to the child cell (simple formulas without quoted text)"""
    dr = _rc(child_ref)[0] - _rc(master_ref)[0]; dc = _rc(child_ref)[1] - _rc(master_ref)[1]
    def sub(m):
        cabs, col, rabs, row = m.group(1), m.group(2), m.group(3), int(m.group(4))
        c = _rc(col + "1")[1]
        return f"{cabs}{col if cabs else _colname(c + dc)}{rabs}{row if rabs else row + dr}"
    return re.sub(r"(\$?)([A-Z]{1,3})(\$?)(\d+)", sub, master_text)


def inventory(path):
    z = zipfile.ZipFile(path)
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
    sheets = []
    for s in wb.find(M + "sheets"):
        t = rels[s.get(RNS + "id")]
        sheets.append((s.get("name"), t[1:] if t.startswith("/") else "xl/" + t))
    inv = {"sheet_names": [n for n, _ in sheets], "defined_names": len(wb.findall(f"{M}definedNames/{M}definedName")),
           "external_links": len([n for n in z.namelist() if n.startswith("xl/externalLinks/")]),
           "pivot_tables": sorted(re.search(r'name="([^"]+)"', z.read(n).decode("utf8")).group(1) for n in z.namelist() if n.startswith("xl/pivotTables/pivotTable") and n.endswith(".xml")),
           "per_sheet": {}}
    cd = next((n for n in z.namelist() if n.startswith("xl/pivotCache/pivotCacheDefinition") and n.endswith(".xml")), None)
    if cd:
        c = ET.fromstring(z.read(cd))
        inv["cache_fields"] = [f.get("name") for f in c.find(M + "cacheFields")]
        inv["cache_source"] = {k: v for k, v in c.find(f"{M}cacheSource/{M}worksheetSource").attrib.items()}
    for name, part in sheets:
        formulas, shared_children, merges, errors = [], 0, [], 0
        masters = {}
        for ev, el in ET.iterparse(z.open(part), events=("end",)):
            if el.tag == M + "c":
                f = el.find(M + "f")
                if f is not None:
                    ref_ = el.get("r")
                    if f.get("t") == "shared" and not (f.text or "").strip():
                        shared_children += 1
                        mt, mref = masters[f.get("si")]
                        formulas.append(re.sub(r"\s+", "", expand_shared(mt, mref, ref_)))   # expanded text, comparable with the authored per-cell formula
                    else:
                        txt = re.sub(r"\s+", "", f.text or "")
                        if f.get("t") == "shared":
                            masters[f.get("si")] = (txt, ref_)
                        formulas.append(txt)
                if el.get("t") == "e":
                    errors += 1
                el.clear()
            elif el.tag == M + "mergeCell":
                merges.append(el.get("ref"))
        inv["per_sheet"][name] = {"formula_cells": len(formulas), "explicit_formulas": formulas, "merges": sorted(merges), "error_cells": errors}
    return inv


def main():
    a = inventory(os.path.join(SYN, "spike0_V0r_healthy.xlsx"))
    b = inventory(os.path.join(ROOT, "jobs", "out", "j11_V0r_full_refreshed.xlsx"))
    r = {"checks": []}
    def chk(name, ok, detail=""):
        r["checks"].append({"check": name, "ok": bool(ok), "detail": "" if ok else detail}); return ok
    chk("sheet names + order identical (trailing spaces preserved)", a["sheet_names"] == b["sheet_names"], f"{a['sheet_names']} vs {b['sheet_names']}")
    chk("authored sheet names include all 8 client names verbatim", a["sheet_names"] == SHEETS, str(a["sheet_names"]))
    chk("exactly 8 sheets", len(b["sheet_names"]) == 8)
    chk("no defined names / no external links (authored)", a["defined_names"] == 0 and a["external_links"] == 0)
    chk("no defined names / no external links (Excel-saved)", b["defined_names"] == 0 and b["external_links"] == 0)
    chk("3 native pivot tables survive Excel open/save", a["pivot_tables"] == b["pivot_tables"] and len(b["pivot_tables"]) == 3, f"{a['pivot_tables']} vs {b['pivot_tables']}")
    chk("pivot cache field names (incl. trailing spaces) preserved", a.get("cache_fields") == b.get("cache_fields") == FIELDS, "cache field list differs")
    chk("pivot cache source preserved", a.get("cache_source") == b.get("cache_source"), f"{a.get('cache_source')} vs {b.get('cache_source')}")
    tot_a = tot_b = 0
    for n in a["sheet_names"]:
        pa, pb = a["per_sheet"][n], b["per_sheet"][n]
        tot_a += pa["formula_cells"]; tot_b += pb["formula_cells"]
        chk(f"[{n!r}] formula cell count identical", pa["formula_cells"] == pb["formula_cells"], f"{pa['formula_cells']} vs {pb['formula_cells']}")
        chk(f"[{n!r}] merged ranges identical", pa["merges"] == pb["merges"], f"{pa['merges']} vs {pb['merges']}")
        missing = [f for f in pa["explicit_formulas"] if f not in set(pb["explicit_formulas"])]
        chk(f"[{n!r}] every authored explicit formula text present after Excel save", not missing, f"{len(missing)} differ, e.g. {missing[:2]}")
    r["totals"] = {"authored_formula_cells": tot_a, "excel_saved_formula_cells": tot_b}
    r["authored_error_cells_total"] = sum(v["error_cells"] for v in a["per_sheet"].values())
    r["excel_saved_error_cells_by_sheet"] = {n: v["error_cells"] for n, v in b["per_sheet"].items() if v["error_cells"]}
    r["PASS"] = all(c["ok"] for c in r["checks"])
    p = save_json(r, "R1_workbook_fidelity.json")
    bad = [c for c in r["checks"] if not c["ok"]]
    print(f"checks: {len(r['checks']) - len(bad)}/{len(r['checks'])} ok; formula cells authored={tot_a} excel_saved={tot_b}")
    for c in bad:
        print("  DIFF:", c)
    print("error cells in Excel-saved copy by sheet (intentional probes/defect replicas):", r["excel_saved_error_cells_by_sheet"])
    print("PASS:", r["PASS"], "->", p)


if __name__ == "__main__":
    main()
