"""Reads the REAL working workbook (read-only, never modified/copied) and writes the matrices the existing WF-0.1 / WF-0.2 workflows consumed, plus the reference values.
  fbl3n.json / ke5z.json   the two SAP dumps exactly as stored (cached values), shaped like a Google Sheets `values.get` (UNFORMATTED_VALUE) reply:
                           trailing empty cells trimmed, a wholly blank row = [] (the workflow's Clean nodes must cope with blank + total rows by content)
  raw_tb_input.json        sheet `RAW TBL` rows 1..last, columns A..M only (the SAP-extract-shaped input WF-0.2 reads: no plant columns N:AB)
  reference.json           the historical RAW TBL N:AB constants + cached K / M / AC / Nature per GL (the process the SOP describes), and the two pivot sheets
Usage: python -I -B extract_inputs.py <workbook.xlsx> <out_dir>      (out_dir is created; existing files are never overwritten)"""
import json
import os
import sys

import openpyxl

FBL3N, KE5Z, RAW, PIV1, PIV2 = "FBL3N- SAP download-Depreciatio", "KE5Z-SAP download-Depreciation", "RAW TBL", "PIVOT", "Pivot- Dep"
UNIT_ORDER = ["1410", "1120", "1130", "1150", "1460", "1700", "1715", "1799", "1000", "1010", "1900", "1910", "1170", "1180", "1510"]


def sheets_shape(rows):
    out = []
    for r in rows:
        r = ["" if v is None else v for v in r]
        while r and r[-1] == "":
            r.pop()
        out.append(r)
    while out and not out[-1]:
        out.pop()
    return out


def extract(wb_path):
    """In-memory extraction (used by main and by the pytest regression tests): {file name -> object}."""
    wb = openpyxl.load_workbook(wb_path, read_only=True, data_only=True)
    res = {}
    res["fbl3n.json"] = sheets_shape(wb[FBL3N].iter_rows(values_only=True))
    res["ke5z.json"] = sheets_shape(wb[KE5Z].iter_rows(values_only=True))
    raw = list(wb[RAW].iter_rows(min_row=1, max_row=400, max_col=30, values_only=True))
    last = max(i for i, r in enumerate(raw, 1) if r[3] not in (None, ""))
    res["raw_tb_input.json"] = sheets_shape([r[:13] for r in raw[:last]])
    ref = {"last_row": last, "header_row": 5, "unit_order": UNIT_ORDER, "rows": []}
    for i in range(5, last):                                           # sheet rows 6..last
        r = raw[i]
        ref["rows"].append({"sheet_row": i + 1, "nature": r[1], "cocd": r[2], "gl": r[3], "short_text": r[4], "g": r[6], "h": r[7], "i": r[8], "j": r[9], "k": r[10], "m": r[12],
                            "plant": {pc: r[13 + n] for n, pc in enumerate(UNIT_ORDER)}, "ac": r[28]})
    ref["pivot_fbl3n"] = sheets_shape(wb[PIV1].iter_rows(values_only=True))
    ref["pivot_dep"] = sheets_shape(wb[PIV2].iter_rows(values_only=True))
    ref["title_row3"] = list(raw[2][:13])
    res["reference.json"] = ref
    return res


def main(wb_path, out):
    os.makedirs(out, exist_ok=True)
    res = extract(wb_path)
    for fn, obj in res.items():
        p = os.path.join(out, fn)
        if os.path.exists(p):
            raise SystemExit("refusing to overwrite " + p)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            json.dump(obj, f, ensure_ascii=False)
    print({k: (len(v) if isinstance(v, list) else len(v["rows"])) for k, v in res.items()})


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
