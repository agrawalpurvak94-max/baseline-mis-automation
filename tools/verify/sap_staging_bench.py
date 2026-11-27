"""How long each SAP-staging mechanism takes on THIS SQL Server -- and proof they stage the SAME rows.

    python -I tools\\verify\\sap_staging_bench.py [path\\to\\fbl3n.xlsx] [--rows 1000000]

Everything is staged into session-local #temp tables with the same shape as stg.sap_export_row, so no schema, no
table and no row of the pilot database is touched, and the connection is never left outside a rollback. Three
mechanisms, the same rows every time:

  A  the shipped pattern        mis.usp_stage_rows_batch (R__06): OPENJSON(@rows_json) WITH (... cells AS JSON)
                                + 50 x JSON_VALUE('$[i]') + COUNT(*) FROM OPENJSON(cells)  = 52 JSON parses/row
  B  single-parse               R__30's rewrite: ONE OPENJSON ... WITH resolves the row number and all 50 nested
                                array positions ('$.cells[0]' ... '$.cells[49]'), plus one unkeyed OPENJSON of the
                                array for its element count and longest element              = 2 JSON parses/row
  C  no JSON at all             pyodbc executemany with fast_executemany: the rows cross as typed TDS parameter
                                arrays and the server parses nothing

A and B are compared cell for cell -- CHECKSUM_AGG over all 50 columns plus the row numbers and cell counts --
because a faster shredding that stages a DIFFERENT row is worthless. The run FAILS, loudly, on any difference.
(tools/verify/r30_acceptance.py adds a full EXCEPT in both directions, which a checksum cannot fake, and compares
the real PROCEDURES rather than the statements; this file is the timing instrument.) Written 2026-11-26 for the
Full MIS Processing performance work.
"""
from __future__ import annotations

import json
import os
import random
import string
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for _p in (os.path.join(REPO, "tools", "mis_tester_ui"), os.path.join(REPO, "tools"),
           os.path.join(REPO, "services", "mis_workbook_builder")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pipeline  # noqa: E402  -- used only for its sanctioned SQL connection helper

C = [f"c{i:02d}" for i in range(1, 51)]
COLS = ", ".join(C)
NCOLS = ", ".join("n." + c for c in C)
DECL = ", ".join(f"{c} nvarchar(500) NULL" for c in C)
JSON_VALUES = ", ".join(f"JSON_VALUE(j.cells, '$[{i}]')" for i in range(50))
WITH_LIST = ", ".join(f"{c} nvarchar(500) '$.cells[{i}]'" for i, c in enumerate(C))
MAKE = "IF OBJECT_ID('tempdb..#n') IS NOT NULL DROP TABLE #n; " \
       f"CREATE TABLE #n (source_row int NULL, n_cells int NULL, {DECL});"

STMT_A = f"""INSERT #n (source_row, n_cells, {COLS})
SELECT j.[row], (SELECT COUNT(*) FROM OPENJSON(j.cells)), {JSON_VALUES}
FROM OPENJSON(?) WITH ([row] int '$.row', cells nvarchar(max) '$.cells' AS JSON) j;"""

# ONE OPENJSON over the batch resolves the row number AND all 50 nested array positions -- `OPENJSON(array) WITH`
# returns a row PER ELEMENT, so putting the cell paths in a CROSS APPLY over `cells` multiplies every staged row by
# its own cell count (measured: 220,491 rows became 3,421,979). The >50-cell refusal still needs the array's own
# length, and the over-long-cell refusal its longest element: one unkeyed OPENJSON yields both, so the guard R__30
# carries costs no further parse. It is included here because a B measured without it is not the B being applied.
STMT_B = f"""INSERT #n (source_row, n_cells, {COLS})
SELECT j.[row], q.n_cells, {COLS}
FROM OPENJSON(?) WITH ([row] int '$.row', cells nvarchar(max) '$.cells' AS JSON, {WITH_LIST}) j
CROSS APPLY (SELECT n_cells = COUNT(*), max_len = MAX(LEN([value])) FROM OPENJSON(j.cells)) q;"""

STMT_C = f"INSERT #n (source_row, n_cells, {COLS}) VALUES (?, ?, {', '.join(['?'] * 50)})"
FINGERPRINT = f"SELECT COUNT(*), SUM(CAST(source_row AS bigint)), SUM(n_cells), CHECKSUM_AGG(CHECKSUM(source_row, n_cells, {COLS})) FROM #n"


def json_batches(rows, size=1000):
    """rows = [[cell, ...], ...] 0-based -> the intake's own JSON batches (1-based sheet row numbers)."""
    return [json.dumps([{"row": i + 1, "cells": c} for i, c in enumerate(rows[k:k + size], start=k)],
                       separators=(",", ":")) for k in range(0, len(rows), size)]


def synthetic(n, width=13):
    """An export of `n` rows shaped like an FBL3N (GL, profit centre, amount, date, company code, texts)."""
    random.seed(7)
    words = ["".join(random.choices(string.ascii_uppercase + " ", k=18)) for _ in range(200)]
    return [["%07d" % (5100000 + i % 900), "1410", "%.2f" % (i * 1.37 % 90000), "01.09.2026", "1000",
             words[i % 200], str(i), "INR", None, words[(i * 7) % 200], "40", "S", "X"][:width] for i in range(n)]


def real_rows(path):
    import mis_wf0_raw_tb as W
    s = time.perf_counter()
    with open(path, "rb") as f:
        _title, rows = W._read_rows(f.read())
    return rows, time.perf_counter() - s


def bench(label, rows):
    jb = json_batches(rows)
    print(f"\n=== {label}: {len(rows):,} rows, {len(jb)} batch(es) of 1000, "
          f"{sum(len(x) for x in jb) / 1048576:.1f} MB of JSON ===", flush=True)
    conn = pipeline._sql_conn()
    conn.autocommit = False
    out, prints = {}, {}
    try:
        cur = conn.cursor()
        for key, stmt in (("A shipped pattern (52 JSON parses/row)", STMT_A),
                          ("B single-parse OPENJSON WITH (2/row)", STMT_B)):
            cur.execute(MAKE)
            s = time.perf_counter()
            for j in jb:
                cur.execute(stmt, j)
            out[key] = time.perf_counter() - s
            cur.execute(FINGERPRINT)
            prints[key] = tuple(cur.fetchone())
            print(f"{out[key]:9.2f}s  {key}   staged={prints[key][0]:,}", flush=True)
            conn.rollback()

        cur.execute(MAKE)
        cur.fast_executemany = True
        s = time.perf_counter()
        for k in range(0, len(rows), 5000):          # one chunk of parameters at a time: a 1,000,000-row
            cur.executemany(STMT_C, [               # export would otherwise need every tuple live at once
                tuple([i + 1, len(c)] + (list(c) + [None] * 50)[:50])
                for i, c in enumerate(rows[k:k + 5000], start=k)])
        out["C pyodbc fast_executemany (no JSON)"] = time.perf_counter() - s
        cur.execute(FINGERPRINT)
        prints["C pyodbc fast_executemany (no JSON)"] = tuple(cur.fetchone())
        print(f"{out['C pyodbc fast_executemany (no JSON)']:9.2f}s  C pyodbc fast_executemany (no JSON)   "
              f"staged={prints['C pyodbc fast_executemany (no JSON)'][0]:,}", flush=True)
        conn.rollback()
    finally:
        conn.rollback()
        conn.close()

    a, b = [k for k in prints if k.startswith("A")][0], [k for k in prints if k.startswith("B")][0]
    same = prints[a] == prints[b]
    print(f"           A vs B staged rows: {'IDENTICAL' if same else 'DIFFERENT'}  "
          f"(count, row-number sum, cell-count sum, 50-column checksum) A={prints[a]} B={prints[b]}", flush=True)
    return out, same


def main(argv):
    path, nrows = None, 1_000_000
    args = list(argv)
    if "--rows" in args:
        i = args.index("--rows")
        nrows = int(args[i + 1])
        del args[i:i + 2]
    if args:
        path = args[0]
    report, ok = {}, True
    if path:
        rows, read_s = real_rows(path)
        print(f"{os.path.basename(path)}: {len(rows):,} rows read in {read_s:.2f}s (streaming reader)", flush=True)
        report["real_file"] = {"path": os.path.basename(path), "rows": len(rows), "read_seconds": round(read_s, 2)}
        r, same = bench(os.path.basename(path), rows)
        report["real_file"]["staging"] = {k: round(v, 2) for k, v in r.items()}
        ok = ok and same
    if nrows:
        r, same = bench(f"synthetic {nrows:,}-row export (13 columns)", synthetic(nrows))
        report[f"synthetic_{nrows}"] = {k: round(v, 2) for k, v in r.items()}
        ok = ok and same
    print("\n" + json.dumps(report, indent=1), flush=True)
    print("RESULT: " + ("A and B stage identical rows." if ok else "A and B DIFFER -- do not adopt B."), flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
