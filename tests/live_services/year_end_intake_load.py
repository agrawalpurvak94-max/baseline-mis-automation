"""Memory headroom test (no data is stored anywhere): builds IN MEMORY a year-end-sized FBL3N workbook (the real 2026-08 FBL3N repeated N times, ~107k rows at N=3) from the
real MIS input file, posts it to the MIS Workbook Builder intake and prints status / rows / batches / elapsed. Nothing is written to disk or to the MIS folders, and the
intake only parses (it never stores). Run it under Measure-ContainerPeak.ps1 to read the container's peak memory.
Usage: python -I -B year_end_intake_load.py <base_url> <key_file> <ca_cert> <fbl3n_xlsx> <repeat>"""
import io
import ssl
import sys
import time
import urllib.error
import urllib.request

import openpyxl


def main(base, key_file, ca, src, repeat):
    key = open(key_file, encoding="utf-8").read().strip()
    wb = openpyxl.load_workbook(src, read_only=True, data_only=True)
    rows = list(wb.worksheets[0].iter_rows(values_only=True))
    wb.close()
    header, body = rows[0], [r for r in rows[1:] if any(c not in (None, "") for c in r)]
    out = openpyxl.Workbook(write_only=True)
    ws = out.create_sheet("FBL3N")
    ws.append(list(header))
    for _ in range(int(repeat)):
        for r in body:
            ws.append(list(r))
    buf = io.BytesIO()
    out.save(buf)
    data = buf.getvalue()
    ctx = ssl.create_default_context(cafile=ca)
    ctx.check_hostname = False
    req = urllib.request.Request(base.rstrip("/") + "/v1/phases/mis_wf0_raw_tb/intake/fbl3n?file_name=MIS_FBL3N_2026-08.xlsx&batch_size=1000", data=data, method="POST",
                                 headers={"X-API-Key": key, "Content-Type": "application/octet-stream"})
    t = time.time()
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=600) as r:
            import json
            j = json.loads(r.read())
            print("HTTP", r.status, "rows_in_file", j["rows_in_file"], "batches", j["batch_count"], "file_bytes", len(data), "elapsed_s %.1f" % (time.time() - t))
    except urllib.error.HTTPError as e:
        print("HTTP", e.code, e.read()[:200])
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:6]))
