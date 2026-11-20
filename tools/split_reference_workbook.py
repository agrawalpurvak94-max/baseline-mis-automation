"""Derives the three PRODUCTION-FORMAT input files (one worksheet each, the SAP exports exactly as stored) from the historical reference workbook, for a
declared reporting period. The reference workbook is opened read-only and never written.
  MIS_FBL3N_<period>.xlsx   sheet 'FBL3N' = every row of 'FBL3N- SAP download-Depreciatio' (header, 35,790 lines, the blank row and SAP's total row)
  MIS_KE5Z_<period>.xlsx    sheet 'KE5Z'  = every row of 'KE5Z-SAP download-Depreciation'
  MIS_RAWTB_<period>.xlsx   sheet 'RAW TB' = 'RAW TBL' rows 1..last GL row, columns A:M (cached values; no plant columns - those are what WF-0.2 builds)
Usage: python -I -B split_reference_workbook.py <reference.xlsx> <out_dir> <YYYY-MM>     (refuses to overwrite)"""
import hashlib
import json
import os
import re
import sys

import openpyxl
import xlsxwriter

SRC = {"FBL3N": ("FBL3N- SAP download-Depreciatio", None), "KE5Z": ("KE5Z-SAP download-Depreciation", None), "RAWTB": ("RAW TBL", 13)}
SHEET = {"FBL3N": "FBL3N", "KE5Z": "KE5Z", "RAWTB": "RAW TB"}


def main(ref, out, period):
    if not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", period):
        raise SystemExit("period must be YYYY-MM")
    os.makedirs(out, exist_ok=True)
    wb = openpyxl.load_workbook(ref, read_only=True, data_only=True)
    manifest = {"reference": os.path.basename(ref), "reference_sha256": hashlib.sha256(open(ref, "rb").read()).hexdigest(), "period": period, "files": {}}
    for kind, (sheet, maxc) in SRC.items():
        rows = list(wb[sheet].iter_rows(values_only=True, max_col=maxc))
        if kind == "RAWTB":
            last = max(i for i, r in enumerate(rows, 1) if len(r) > 3 and r[3] not in (None, ""))
            rows = rows[:last]
        else:
            while rows and all(v in (None, "") for v in rows[-1]):
                rows.pop()
        fn = os.path.join(out, "MIS_%s_%s.xlsx" % (kind, period))
        if os.path.exists(fn):
            raise SystemExit("refusing to overwrite " + fn)
        x = xlsxwriter.Workbook(fn)
        ws = x.add_worksheet(SHEET[kind])
        for r, row in enumerate(rows):
            for c, v in enumerate(row):
                if v is None:
                    continue
                if isinstance(v, bool):
                    ws.write_boolean(r, c, v)
                elif isinstance(v, (int, float)):
                    ws.write_number(r, c, v)
                else:
                    ws.write_string(r, c, str(v))
        x.close()
        manifest["files"][kind] = {"file": os.path.basename(fn), "sheet": SHEET[kind], "source_sheet": sheet, "rows": len(rows), "sha256": hashlib.sha256(open(fn, "rb").read()).hexdigest()}
    print(json.dumps(manifest, indent=1))
    return manifest


if __name__ == "__main__":
    m = main(sys.argv[1], sys.argv[2], sys.argv[3])
    json.dump(m, open(os.path.join(sys.argv[2], "..", "Reference", "split_manifest_%s.json" % sys.argv[3]), "w", encoding="utf-8"), indent=1)
