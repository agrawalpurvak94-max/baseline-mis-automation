"""Author native pivot parts (cache definition + records + 3 pivot tables) directly as OOXML into a base .xlsx.
Pure zipfile + string templating (no pivot-capable library exists in this environment). Output stays inside the workspace.
Run: python -B inject_pivots.py <base.xlsx> <out.xlsx> <cache_variant_rows_json|V0> [refresh_on_load 0|1] [cache_age_days]"""
import sys, os, re, zipfile, datetime, time
sys.dont_write_bytecode = True
from xml.sax.saxutils import escape, quoteattr
from spike0_common import *

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = {"def": "application/vnd.openxmlformats-officedocument.spreadsheetml.pivotCacheDefinition+xml",
      "rec": "application/vnd.openxmlformats-officedocument.spreadsheetml.pivotCacheRecords+xml",
      "tbl": "application/vnd.openxmlformats-officedocument.spreadsheetml.pivotTable+xml"}


def serial(dt):
    return (dt - datetime.datetime(1899, 12, 30)).total_seconds() / 86400.0


def q(s):
    return quoteattr(s)


def table_rows(rows):
    """records as list of 26-field lists (python values) using the same derivations as the sheet formulas"""
    out = []
    for r in rows:
        d = derived(r)
        out.append([r["cocd"], r["gl"], r["short"], r["main"], r["grp"], d["F"], d["G"], d["H"], d["I"], d["J"], d["K"]] + r["units"])
    return out


def build_cache(rows, refreshed, refresh_on_load):
    recs = table_rows(rows)
    shared = {}  # field idx -> list of strings (first-appearance order)
    for fi in (2, 3, 4):
        seen = []
        for rec in recs:
            if rec[fi] not in seen:
                seen.append(rec[fi])
        shared[fi] = seen
    cf = []
    for fi, name in enumerate(FIELDS):
        if fi in shared:
            items = "".join(f"<s v={q(v)}/>" for v in shared[fi])
            cf.append(f'<cacheField name={q(name)} numFmtId="0"><sharedItems count="{len(shared[fi])}">{items}</sharedItems></cacheField>')
        else:
            vals = [rec[fi] for rec in recs]
            is_int = all(float(v).is_integer() for v in vals) and fi in (0, 1)
            attrs = 'containsSemiMixedTypes="0" containsString="0" containsNumber="1"' + (' containsInteger="1"' if is_int else "")
            mn, mx = min(vals), max(vals)
            cf.append(f'<cacheField name={q(name)} numFmtId="0"><sharedItems {attrs} minValue="{mn!r}" maxValue="{mx!r}"/></cacheField>')
    definition = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                  f'<pivotCacheDefinition xmlns="{NS}" xmlns:r="{RNS}" r:id="rId1" refreshedBy="spike0" refreshedDate="{refreshed!r}" '
                  f'createdVersion="6" refreshedVersion="6" minRefreshableVersion="3" recordCount="{len(recs)}" '
                  f'refreshOnLoad="{1 if refresh_on_load else 0}">'
                  f'<cacheSource type="worksheet"><worksheetSource ref="A{HEADER_ROW}:Z{HEADER_ROW + len(recs)}" sheet={q(SRC)}/></cacheSource>'
                  f'<cacheFields count="{len(FIELDS)}">{"".join(cf)}</cacheFields></pivotCacheDefinition>')
    body = []
    for rec in recs:
        cells = []
        for fi, v in enumerate(rec):
            if fi in shared:
                cells.append(f'<x v="{shared[fi].index(v)}"/>')
            else:
                cells.append(f'<n v="{v!r}"/>')
        body.append("<r>" + "".join(cells) + "</r>")
    records = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<pivotCacheRecords xmlns="{NS}" xmlns:r="{RNS}" count="{len(recs)}">'
               + "".join(body) + "</pivotCacheRecords>")
    return definition, records, shared


def sorted_positions(shared_list):
    """display order = case-insensitive ascending; returns (items_xml, pos_of_shared_index)"""
    order = sorted(range(len(shared_list)), key=lambda i: shared_list[i].lower())
    return order, {sidx: p for p, sidx in enumerate(order)}


def pivot_fields_xml(axis_map, data_idx, shared, hide_subtotal_idx=()):
    out = []
    for fi in range(len(FIELDS)):
        attrs = 'compact="0" outline="0" showAll="0"'
        if fi in axis_map:
            order, _ = sorted_positions(shared[fi])
            items = "".join(f'<item x="{si}"/>' for si in order)
            sub = ' defaultSubtotal="0"' if fi in hide_subtotal_idx else ""
            tail = "" if fi in hide_subtotal_idx else '<item t="default"/>'
            n = len(order) + (0 if fi in hide_subtotal_idx else 1)
            out.append(f'<pivotField axis="{axis_map[fi]}" {attrs}{sub}><items count="{n}">{items}{tail}</items></pivotField>')
        elif fi in data_idx:
            out.append(f'<pivotField dataField="1" {attrs}/>')
        else:
            out.append(f"<pivotField {attrs}/>")
    return f'<pivotFields count="{len(FIELDS)}">' + "".join(out) + "</pivotFields>"


def leaves(rows, shared):
    """(main_pos, grp_pos) leaves in display order for rows present in the cache"""
    _, mpos = sorted_positions(shared[3]); _, gpos = sorted_positions(shared[4])
    seen = set()
    for r in rows:
        seen.add((mpos[shared[3].index(r["main"])], gpos[shared[4].index(r["grp"])], r["main"], r["grp"]))
    return sorted(seen, key=lambda t: (t[0], t[1]))


def row_items_two_level(lv):
    items, prev_main = [], None
    for m, g, *_ in lv:
        if m != prev_main:
            items.append(f'<i><x v="{m}"/><x v="{g}"/></i>' if (m or g) else "<i><x/><x/></i>")
        else:
            items.append(f'<i r="1"><x v="{g}"/></i>')
        prev_main = m
    items.append('<i t="grand"><x/></i>')
    return f'<rowItems count="{len(items)}">' + "".join(items) + "</rowItems>"


def pivot_tables(rows, shared):
    lv = leaves(rows, shared)
    nleaf = len(lv)
    _, gpos = sorted_positions(shared[4])
    common = ('applyNumberFormats="0" applyBorderFormats="0" applyFontFormats="0" applyPatternFormats="0" applyAlignmentFormats="0" '
              'applyWidthHeightFormats="1" dataCaption="Values" updatedVersion="6" minRefreshableVersion="3" useAutoFormatting="1" '
              'itemPrintTitles="1" createdVersion="6" indent="0" compact="0" compactData="0" gridDropZones="1" multipleFieldFilters="0"')
    style = '<pivotTableStyleInfo name="PivotStyleLight16" showRowHeaders="1" showColHeaders="1" showRowStripes="0" showColStripes="0" showLastColumn="1"/>'
    # PT1: Mapping A4 -- rows Main grouping > Grouping ; data SGNA,Mfg,R&D,TBL on columns
    p1_end = 4 + 1 + 1 + nleaf  # caption row 4, header row 5, leaves 6.., grand row
    p1 = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<pivotTableDefinition xmlns="{NS}" name="PT_Mapping_Func" cacheId="1" {common}>'
          f'<location ref="A4:F{p1_end}" firstHeaderRow="1" firstDataRow="2" firstDataCol="2"/>'
          + pivot_fields_xml({3: "axisRow", 4: "axisRow"}, {5, 6, 7, 8}, shared, hide_subtotal_idx=(3,))
          + '<rowFields count="2"><field x="3"/><field x="4"/></rowFields>' + row_items_two_level(lv)
          + '<colFields count="1"><field x="-2"/></colFields>'
          + '<colItems count="4"><i><x/></i><i i="1"><x v="1"/></i><i i="2"><x v="2"/></i><i i="3"><x v="3"/></i></colItems>'
          + '<dataFields count="4"><dataField name="Sum of SGNA " fld="5" baseField="0" baseItem="0"/>'
            '<dataField name="Sum of Manfacturing " fld="6" baseField="0" baseItem="0"/>'
            '<dataField name="Sum of R &amp; D" fld="7" baseField="0" baseItem="0"/>'
            '<dataField name="Sum of TBL  " fld="8" baseField="0" baseItem="0"/></dataFields>' + style + "</pivotTableDefinition>")
    # PT2: Mapping H2 -- rows Main grouping > Grouping ; data TBL
    p2_end = 2 + 1 + nleaf
    p2 = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<pivotTableDefinition xmlns="{NS}" name="PT_Mapping_TBL" cacheId="1" {common}>'
          f'<location ref="H2:J{p2_end}" firstHeaderRow="1" firstDataRow="1" firstDataCol="2"/>'
          + pivot_fields_xml({3: "axisRow", 4: "axisRow"}, {8}, shared, hide_subtotal_idx=(3,))
          + '<rowFields count="2"><field x="3"/><field x="4"/></rowFields>' + row_items_two_level(lv)
          + '<colItems count="1"><i/></colItems>'
          + '<dataFields count="1"><dataField name="Sum of TBL  " fld="8" baseField="0" baseItem="0"/></dataFields>' + style + "</pivotTableDefinition>")
    # PT3: plant sheet A3 -- rows Grouping ; page Main grouping ; 15 unit data fields on columns
    groups_sorted = sorted(range(len(shared[4])), key=lambda i: shared[4][i].lower())
    ri = ["<i><x/></i>"] + [f'<i><x v="{p}"/></i>' for p in range(1, len(groups_sorted))] + ['<i t="grand"><x/></i>']
    p3_end = 3 + 1 + len(groups_sorted) + 1
    ci = '<i><x/></i>' + "".join(f'<i i="{k}"><x v="{k}"/></i>' for k in range(1, 15))
    df = "".join(f'<dataField name="Sum of {UNITS[k]}" fld="{11 + k}" baseField="0" baseItem="0"/>' for k in range(15))
    p3 = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<pivotTableDefinition xmlns="{NS}" name="PT_Plant_Units" cacheId="1" {common}>'
          f'<location ref="A3:P{p3_end}" firstHeaderRow="1" firstDataRow="2" firstDataCol="1" rowPageCount="1" colPageCount="1"/>'
          + pivot_fields_xml({3: "axisPage", 4: "axisRow"}, set(range(11, 26)), shared)
          + '<rowFields count="1"><field x="4"/></rowFields>' + f'<rowItems count="{len(ri)}">' + "".join(ri) + "</rowItems>"
          + '<colFields count="1"><field x="-2"/></colFields>' + f'<colItems count="15">{ci}</colItems>'
          + '<pageFields count="1"><pageField fld="3" hier="-1"/></pageFields>'
          + f'<dataFields count="15">{df}</dataFields>' + style + "</pivotTableDefinition>")
    return [("PT_Mapping_Func", p1, "Mapping "), ("PT_Mapping_TBL", p2, "Mapping "), ("PT_Plant_Units", p3, "Plant wise income and exp pivot")], {
        "predicted": {"PT_Mapping_Func": f"A4:F{p1_end}", "PT_Mapping_TBL": f"H2:J{p2_end}", "PT_Plant_Units": f"A3:P{p3_end}"}, "n_leaves": nleaf}


def inject(base, out, cache_rows, refresh_on_load=False, age_days=0.0):
    refreshed = serial(datetime.datetime.now() - datetime.timedelta(days=age_days)) + 0.001
    definition, records, shared = build_cache(cache_rows, refreshed, refresh_on_load)
    tables, meta = pivot_tables(cache_rows, shared)
    zin = zipfile.ZipFile(base, "r")
    files = {n: zin.read(n) for n in zin.namelist()}
    zin.close()
    wbx = files["xl/workbook.xml"].decode("utf8")
    rels = files["xl/_rels/workbook.xml.rels"].decode("utf8")
    # sheet name -> part
    sheets = re.findall(r'<sheet [^>]*?name="([^"]*)"[^>]*?r:id="([^"]+)"', wbx)
    relmap = dict(re.findall(r'Id="([^"]+)"[^>]*?Target="([^"]+)"', rels)) or {}
    if not relmap:
        relmap = {m[1]: m[0] for m in re.findall(r'Target="([^"]+)"[^>]*?Id="([^"]+)"', rels)}
    part_of = {}
    for name, rid in sheets:
        tgt = relmap[rid]
        part_of[name.replace("&amp;", "&")] = "xl/" + tgt.lstrip("/").replace("xl/", "") if not tgt.startswith("/") else tgt[1:]
    files["xl/pivotCache/pivotCacheDefinition1.xml"] = definition.encode("utf8")
    files["xl/pivotCache/pivotCacheRecords1.xml"] = records.encode("utf8")
    files["xl/pivotCache/_rels/pivotCacheDefinition1.xml.rels"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{REL}"><Relationship Id="rId1" '
        f'Type="{RNS}/pivotCacheRecords" Target="pivotCacheRecords1.xml"/></Relationships>').encode("utf8")
    ct = files["[Content_Types].xml"].decode("utf8")
    add = (f'<Override PartName="/xl/pivotCache/pivotCacheDefinition1.xml" ContentType="{CT["def"]}"/>'
           f'<Override PartName="/xl/pivotCache/pivotCacheRecords1.xml" ContentType="{CT["rec"]}"/>')
    sheet_rel_add = {}
    for i, (nm, xml, sheet) in enumerate(tables, start=1):
        files[f"xl/pivotTables/pivotTable{i}.xml"] = xml.encode("utf8")
        files[f"xl/pivotTables/_rels/pivotTable{i}.xml.rels"] = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{REL}"><Relationship Id="rId1" '
            f'Type="{RNS}/pivotCacheDefinition" Target="../pivotCache/pivotCacheDefinition1.xml"/></Relationships>').encode("utf8")
        add += f'<Override PartName="/xl/pivotTables/pivotTable{i}.xml" ContentType="{CT["tbl"]}"/>'
        sheet_rel_add.setdefault(part_of[sheet], []).append(f'<Relationship Id="rIdPT{i}" Type="{RNS}/pivotTable" Target="../pivotTables/pivotTable{i}.xml"/>')
    ct = ct.replace("</Types>", add + "</Types>")
    files["[Content_Types].xml"] = ct.encode("utf8")
    for part, adds in sheet_rel_add.items():
        rp = part.replace("worksheets/", "worksheets/_rels/") + ".rels"
        if rp in files:
            files[rp] = files[rp].decode("utf8").replace("</Relationships>", "".join(adds) + "</Relationships>").encode("utf8")
        else:
            files[rp] = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{REL}">' + "".join(adds) + "</Relationships>").encode("utf8")
    rels = rels.replace("</Relationships>", f'<Relationship Id="rIdPC1" Type="{RNS}/pivotCacheDefinition" Target="pivotCache/pivotCacheDefinition1.xml"/></Relationships>')
    files["xl/_rels/workbook.xml.rels"] = rels.encode("utf8")
    pc = f'<pivotCaches><pivotCache cacheId="1" xmlns:r="{RNS}" r:id="rIdPC1"/></pivotCaches>'
    if "<calcPr" in wbx:
        wbx = re.sub(r"(<calcPr[^>]*/>)", r"\1" + pc, wbx, count=1)
    else:
        wbx = wbx.replace("</workbook>", pc + "</workbook>")
    files["xl/workbook.xml"] = wbx.encode("utf8")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        # content types first
        zout.writestr("[Content_Types].xml", files.pop("[Content_Types].xml"))
        for n, b in files.items():
            zout.writestr(n, b)
    meta.update({"cache_refreshed_serial": refreshed, "record_count": len(cache_rows), "refresh_on_load": bool(refresh_on_load), "out": out})
    return meta


if __name__ == "__main__":
    base, out = sys.argv[1], sys.argv[2]
    rows = make_dataset()
    m = inject(base, out, rows, refresh_on_load=(len(sys.argv) > 4 and sys.argv[4] == "1"), age_days=float(sys.argv[5]) if len(sys.argv) > 5 else 0.0)
    print(m)
