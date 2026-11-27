"""Acceptance run for R__30 (the faster SAP staging path) -- WITHOUT applying it.

    python -I tools\\verify\\r30_acceptance.py            # behaviour + limits only (fast)
    python -I tools\\verify\\r30_acceptance.py --files    # also every real customer export it can find

R__30 is not applied and this script does not apply it. Both of its procedures are created INSIDE a transaction
that is always rolled back, so they are exercised for real -- same THROWs, same result sets, same staged rows --
and are gone again when the script exits (checked at the end). Nothing in the pilot database is changed: every
scenario runs in its own transaction, and the equivalence/timing part stages into session-local #temp tables.

Three questions, each answered by execution and not by reading the SQL:

  1. EQUIVALENCE  does the new shredding stage the same cells? Fingerprint (CHECKSUM_AGG over all 50 columns,
                  row numbers and cell counts) AND a full EXCEPT in both directions, which a checksum cannot fake.
  2. BEHAVIOUR    does every refusal still fire, with the same error number, and does every success return the
                  same result set and leave the same staged rows? The shipped procedure and the _fast procedure
                  are called on the same input and their outcomes compared.
  3. LIMITS       what happens at the edges of the contract -- 50 vs 51 cells, and a cell longer than the
                  nvarchar(500) a staged cell is allowed to be. Reported as measured, for both paths.
"""
from __future__ import annotations

import json
import os
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for _p in (os.path.join(REPO, "tools", "mis_tester_ui"), os.path.join(REPO, "tools"),
           os.path.join(REPO, "services", "mis_workbook_builder")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pipeline                                     # noqa: E402  -- only for its sanctioned SQL connection helper

R30 = os.path.join(REPO, "sql", "repeatable", "R__30_mis_sap_staging_fast.sql")
C = [f"c{i:02d}" for i in range(1, 51)]
COLS = ", ".join(C)
DECL = ", ".join(f"{c} nvarchar(500) NULL" for c in C)
JSON_VALUES = ", ".join(f"JSON_VALUE(j.cells, '$[{i}]')" for i in range(50))
WITH_LIST = ", ".join(f"{c} nvarchar(500) '$.cells[{i}]'" for i, c in enumerate(C))
FP = f"SELECT COUNT(*), SUM(CAST(source_row AS bigint)), SUM(n_cells), CHECKSUM_AGG(CHECKSUM(source_row, n_cells, {COLS}))"
FP_STG = f"SELECT COUNT(*), SUM(CAST(source_row AS bigint)), 0, CHECKSUM_AGG(CHECKSUM(source_row, {COLS}))"

RUN = "MED-MIS-20991231-000000-r30acc"             # never committed: every transaction here is rolled back


def make(t):
    return f"IF OBJECT_ID('tempdb..{t}') IS NOT NULL DROP TABLE {t}; CREATE TABLE {t} (source_row int NULL, n_cells int NULL, {DECL});"


def stmt_a(t):
    return (f"INSERT {t} (source_row, n_cells, {COLS})\n"
            f"SELECT j.[row], (SELECT COUNT(*) FROM OPENJSON(j.cells)), {JSON_VALUES}\n"
            f"FROM OPENJSON(?) WITH ([row] int '$.row', cells nvarchar(max) '$.cells' AS JSON) j;")


def stmt_b(t):
    """Exactly what R__30 does, including its over-long-cell guard: one OPENJSON resolves the row number and all
    50 nested positions, and ONE unkeyed OPENJSON of the array yields the element count and the longest element
    together. Measuring a B without the guard would report a time that is not the time of the thing being applied."""
    return (f"INSERT {t} (source_row, n_cells, {COLS})\n"
            f"SELECT j.[row], q.n_cells, {COLS}\n"
            f"FROM OPENJSON(?) WITH ([row] int '$.row', cells nvarchar(max) '$.cells' AS JSON, {WITH_LIST}) j\n"
            f"CROSS APPLY (SELECT n_cells = COUNT(*), max_len = MAX(LEN([value])) FROM OPENJSON(j.cells)) q;")


def batches(rows, size=1000):
    return [json.dumps([{"row": i + 1, "cells": c} for i, c in enumerate(rows[k:k + size], start=k)],
                       separators=(",", ":")) for k in range(0, len(rows), size)]


# ----------------------------------------------------------------------------------------------------------------
# 1. equivalence and timing on a real file
# ----------------------------------------------------------------------------------------------------------------
def equivalence(conn, label, rows):
    jb = batches(rows)
    cur = conn.cursor()
    out = {}
    for t, stmt in (("#a", stmt_a("#a")), ("#b", stmt_b("#b"))):
        cur.execute(make(t))
        s = time.perf_counter()
        for j in jb:
            cur.execute(stmt, j)
        out[t] = time.perf_counter() - s
    cur.execute(FP + " FROM #a")
    fa = tuple(cur.fetchone())
    cur.execute(FP + " FROM #b")
    fb = tuple(cur.fetchone())
    # a checksum can collide; an EXCEPT cannot. Both directions, all 52 columns.
    sel = f"SELECT source_row, n_cells, {COLS} FROM "
    cur.execute(f"SELECT COUNT(*) FROM ({sel}#a EXCEPT {sel}#b) x")
    a_not_b = cur.fetchone()[0]
    cur.execute(f"SELECT COUNT(*) FROM ({sel}#b EXCEPT {sel}#a) x")
    b_not_a = cur.fetchone()[0]
    conn.rollback()
    ok = fa == fb and a_not_b == 0 and b_not_a == 0
    speed = out["#a"] / max(out["#b"], 1e-9)
    print(f"  {label:34s} rows={fa[0]:>9,}  cells={fa[2]:>10,}  A {out['#a']:7.2f}s  B {out['#b']:7.2f}s  "
          f"x{speed:4.1f}  {'IDENTICAL' if ok else 'DIFFERENT'}"
          f"{'' if ok else ' (A-B=%d, B-A=%d)' % (a_not_b, b_not_a)}", flush=True)
    return {"rows": fa[0], "cells": fa[2], "a_seconds": round(out["#a"], 2), "b_seconds": round(out["#b"], 2),
            "speedup": round(speed, 1), "fingerprint_equal": fa == fb,
            "except_a_not_b": a_not_b, "except_b_not_a": b_not_a, "ok": ok}


# ----------------------------------------------------------------------------------------------------------------
# 2. the real procedures, created inside a transaction that is rolled back
# ----------------------------------------------------------------------------------------------------------------
def r30_sql():
    with open(R30, "r", encoding="utf-8") as f:
        text = f.read()
    return [b for b in (x.strip() for x in text.replace("\r\n", "\n").split("\nGO")) if "CREATE OR ALTER" in b]


def seed(cur, sha, name, logical="FBL3N"):
    cur.execute("INSERT run.run (run_id, company_code, mode, trigger_type, state, period_label) "
                "VALUES (?, N'1000', 'TEST', 'R30_ACCEPT', 'CREATED', N'2099-01')", RUN)
    cur.execute("INSERT run.run_submission_file (run_id, logical_name, file_name, sha256, bytes) VALUES (?,?,?,?,?)",
                RUN, logical, name, sha, 1)


def call(conn, create_fast, body, sha, name):
    """Run `body(cur)` with the run seeded, inside a transaction this function always rolls back.

    Returns ('ok', [result rows], staged fingerprint) or ('err', number, message).
    """
    cur = conn.cursor()
    try:
        if create_fast:
            for b in r30_sql():
                cur.execute(b)
        seed(cur, sha, name)
        rs = body(cur)
        cur.execute(FP_STG + " FROM stg.sap_export_row WHERE run_id = ?", RUN)
        return ("ok", [tuple(x) for x in rs], tuple(cur.fetchone()))
    except Exception as e:                                    # pyodbc.Error -- the server's own refusal
        msg = str(e).replace("\n", " ")
        num = None
        for tok in ("50001", "50002", "50070", "50071", "50072", "50073", "50074", "50075", "50101", "50102",
                    "50103", "50104", "50105", "50106", "8152", "2628", "String or binary data"):
            if tok in msg:
                num = tok
                break
        return ("err", num, msg[:400])
    finally:
        conn.rollback()


def rows_json(rows):
    return json.dumps([{"row": r, "cells": c} for r, c in rows], separators=(",", ":"))


def intake_json(name, sha, rows, nbatch=None, rows_in_file=None, size=2):
    bs = [{"batch_no": n + 1, "rows_json": rows_json(rows[k:k + size])}
          for n, k in enumerate(range(0, len(rows), size))]
    return json.dumps({"file_name": name, "sha256": sha, "bytes": 1,
                       "rows_in_file": len(rows) if rows_in_file is None else rows_in_file,
                       "batch_count": len(bs) if nbatch is None else nbatch, "batches": bs}, separators=(",", ":"))


def describe(r):
    if r[0] == "err":
        return "THROW %s" % r[1]
    return "ok staged=%s fp=%s rs=%s" % (r[2][0], r[2][3], r[1])


def behaviour(conn):
    """Shipped procedure vs _fast procedure on the same input -- same outcome, scenario by scenario."""
    sha, name = "b" * 64, "MIS_FBL3N_2099-01.xlsx"
    three = [(1, ["a", "b", "c"]), (2, ["d", None, "f"]), (3, [None, None, None])]
    fifty = [(1, [str(i) for i in range(50)])]
    fiftyone = [(1, [str(i) for i in range(51)])]
    long500, long501, long5000 = "x" * 500, "x" * 501, "x" * 5000
    pad505 = "x" * 500 + "     "           # 505 characters, the last 5 of them spaces: LEN() is 500

    def batch(proc, rj, run=RUN, src="FBL3N"):
        def body(cur):
            return cur.execute("EXEC mis.%s @run_id=?, @source_code=?, @batch_no=1, @rows_json=?" % proc,
                               run, src, rj).fetchall()
        return body

    def twice(proc, rj1, rj2):
        def body(cur):
            cur.execute("EXEC mis.%s @run_id=?, @source_code='FBL3N', @batch_no=1, @rows_json=?" % proc,
                        RUN, rj1).fetchall()
            return cur.execute("EXEC mis.%s @run_id=?, @source_code='FBL3N', @batch_no=2, @rows_json=?" % proc,
                               RUN, rj2).fetchall()
        return body

    def file(proc, ij):
        def body(cur):
            return cur.execute("EXEC mis.%s @run_id=?, @logical_name='FBL3N', @intake_json=?" % proc,
                               RUN, ij).fetchall()
        return body

    B, BF = "usp_stage_rows_batch", "usp_stage_rows_batch_fast"
    F, FF = "usp_stage_input_file", "usp_stage_input_file_fast"
    cases = [
        ("batch: 3 rows, NULLs and gaps", batch(B, rows_json(three)), batch(BF, rows_json(three))),
        ("batch: exactly 50 cells", batch(B, rows_json(fifty)), batch(BF, rows_json(fifty))),
        ("batch: 51 cells -> 50073", batch(B, rows_json(fiftyone)), batch(BF, rows_json(fiftyone))),
        ("batch: row number 0 -> 50072", batch(B, rows_json([(0, ["a"])])), batch(BF, rows_json([(0, ["a"])]))),
        ("batch: duplicate row -> 50074", batch(B, rows_json([(1, ["a"]), (1, ["b"])])), batch(BF, rows_json([(1, ["a"]), (1, ["b"])]))),
        ("batch: not JSON -> 50071", batch(B, "not json"), batch(BF, "not json")),
        ("batch: unknown run -> 50001", batch(B, rows_json(three), run="MED-MIS-nope"), batch(BF, rows_json(three), run="MED-MIS-nope")),
        ("batch: bad source_code -> 50002", batch(B, rows_json(three), src="NOPE"), batch(BF, rows_json(three), src="NOPE")),
        ("batch: re-stage IDENTICAL", twice(B, rows_json(three), rows_json(three)), twice(BF, rows_json(three), rows_json(three))),
        ("batch: re-stage CHANGED -> 50070", twice(B, rows_json(three), rows_json([(1, ["a", "b", "CHANGED"])])), twice(BF, rows_json(three), rows_json([(1, ["a", "b", "CHANGED"])]))),
        ("batch: NULL -> value -> 50070", twice(B, rows_json(three), rows_json([(2, ["d", "WAS NULL", "f"])])), twice(BF, rows_json(three), rows_json([(2, ["d", "WAS NULL", "f"])]))),
        ("batch: value -> NULL -> 50070", twice(B, rows_json(three), rows_json([(1, ["a", "b", None])])), twice(BF, rows_json(three), rows_json([(1, ["a", "b", None])]))),
        ("batch: cell of exactly 500 chars", batch(B, rows_json([(1, [long500])])), batch(BF, rows_json([(1, [long500])]))),
        ("batch: 505 chars, last 5 spaces", batch(B, rows_json([(1, [pad505])])), batch(BF, rows_json([(1, [pad505])]))),
        ("batch: row with no cells key", lambda cur: cur.execute(
            "EXEC mis.%s @run_id=?, @source_code='FBL3N', @batch_no=1, @rows_json=?" % B, RUN,
            '[{"row":1}]').fetchall(), lambda cur: cur.execute(
            "EXEC mis.%s @run_id=?, @source_code='FBL3N', @batch_no=1, @rows_json=?" % BF, RUN,
            '[{"row":1}]').fetchall()),
        ("batch: empty cells array", batch(B, rows_json([(1, [])])), batch(BF, rows_json([(1, [])]))),
        ("batch: cell of 501 chars [INTENDED]", batch(B, rows_json([(1, [long501])])), batch(BF, rows_json([(1, [long501])]))),
        ("batch: cell of 5000 chars [INTENDED]", batch(B, rows_json([(1, [long5000])])), batch(BF, rows_json([(1, [long5000])]))),
        ("file: 3 rows in 2 batches", file(F, intake_json(name, sha, three)), file(FF, intake_json(name, sha, three))),
        ("file: wrong sha -> 50103", file(F, intake_json(name, "c" * 64, three)), file(FF, intake_json(name, "c" * 64, three))),
        ("file: wrong name -> 50103", file(F, intake_json("MIS_FBL3N_2099-02.xlsx", sha, three)), file(FF, intake_json("MIS_FBL3N_2099-02.xlsx", sha, three))),
        ("file: no rows -> 50104", file(F, intake_json(name, sha, three, rows_in_file=0)), file(FF, intake_json(name, sha, three, rows_in_file=0))),
        ("file: batch_count wrong -> 50105", file(F, intake_json(name, sha, three, nbatch=9)), file(FF, intake_json(name, sha, three, nbatch=9))),
        ("file: rows_in_file too high -> 50106", file(F, intake_json(name, sha, three, rows_in_file=99)), file(FF, intake_json(name, sha, three, rows_in_file=99))),
        ("file: 51 cells -> 50073", file(F, intake_json(name, sha, fiftyone)), file(FF, intake_json(name, sha, fiftyone))),
        ("file: not JSON -> 50101", file(F, "not json"), file(FF, "not json")),
        # the shipped procedure reached 50071 through the batch procedure it EXEC'd per batch
        ("file: a batch is malformed -> 50071", file(F, json.dumps(
            {"file_name": name, "sha256": sha, "bytes": 1, "rows_in_file": 1, "batch_count": 1,
             "batches": [{"batch_no": 1, "rows_json": "not json"}]})), file(FF, json.dumps(
            {"file_name": name, "sha256": sha, "bytes": 1, "rows_in_file": 1, "batch_count": 1,
             "batches": [{"batch_no": 1, "rows_json": "not json"}]}))),
        ("file: cell of 501 chars [INTENDED]", file(F, intake_json(name, sha, [(1, [long501])])), file(FF, intake_json(name, sha, [(1, [long501])]))),
    ]
    results, bad, intended = [], 0, 0
    for label, old_body, new_body in cases:
        o = call(conn, False, old_body, sha, name)
        n = call(conn, True, new_body, sha, name)
        same = o[0] == n[0] and (o[1] == n[1] if o[0] == "err" else (o[1] == n[1] and o[2] == n[2]))
        # the three documented cases: a cell longer than 500 characters. The shipped procedure refuses it with
        # error 8152 up to 4,000 characters and SILENTLY STAGES NULL above that; _fast refuses it by number.
        is_intended = "[INTENDED]" in label
        if not same:
            if is_intended and n[0] == "err" and n[1] == "50075":
                intended += 1
            else:
                bad += 1
        tag = "SAME" if same else ("DOC " if is_intended and n[1] == "50075" else "DIFF")
        print(f"  {tag}  {label:38s} shipped: {describe(o):52s} fast: {describe(n)}", flush=True)
        results.append({"case": label, "shipped": describe(o), "fast": describe(n), "same": same,
                        "intended_difference": (not same) and is_intended,
                        "shipped_message": o[2] if o[0] == "err" else None,
                        "fast_message": n[2] if n[0] == "err" else None})
    return results, bad, intended


def real_files():
    """The real customer SAP exports this machine still has: per reporting period, the submission whose FBL3N is
    the LARGEST, which is the month's full cumulative export (a period may have several submissions, some of them
    retries with a trimmed or synthetic file).

    Both forms of each file are covered, because both are really staged on a Full MIS run:
      *.xlsx       what Finance uploaded
      *.wf0.xlsx   the copy input_layout.sap_copy makes when the export has leading title rows -- this is the
                   file WF-0 actually receives and stages, so leaving it out would test the wrong bytes.
    """
    root = os.path.join(REPO, "tools", "mis_tester_ui", "results")
    best = {}
    for d in sorted(os.listdir(root)):
        jf = os.path.join(root, d, "job.json")
        fb = os.path.join(root, d, "inputs", "fbl3n.xlsx")
        if not (os.path.exists(jf) and os.path.exists(fb)):
            continue
        try:
            job = json.load(open(jf, encoding="utf-8"))
        except Exception:
            continue
        per = str(job.get("period") or "")
        if not per.startswith("2026-0") or str(job.get("mode")) != "fullsap":
            continue
        size = os.path.getsize(fb)
        if size > best.get(per, (0, None))[0]:
            best[per] = (size, d)
    out = []
    for per, (_sz, d) in sorted(best.items()):
        for fn in ("fbl3n.xlsx", "fbl3n.wf0.xlsx", "ke5z.xlsx", "ke5z.wf0.xlsx",
                   "raw-tb.xlsx", "raw-tb.wf0.xlsx"):
            p = os.path.join(root, d, "inputs", fn)
            if os.path.exists(p):
                out.append((f"{per} {fn[:-5]}", p))
    return out


def main(argv):
    conn = pipeline._sql_conn()
    conn.autocommit = False
    report = {}
    try:
        print("\n=== 2. BEHAVIOUR: the real procedures, shipped vs _fast, same input "
              "(each case in its own rolled-back transaction) ===", flush=True)
        cases, bad, intended = behaviour(conn)
        report["behaviour"] = {"cases": len(cases), "unexpected_differences": bad,
                               "documented_differences": intended, "detail": cases}

        if "--files" in argv:
            print("\n=== 1. EQUIVALENCE + TIMING on the real customer exports "
                  "(#temp only; fingerprint AND EXCEPT both ways) ===", flush=True)
            import mis_wf0_raw_tb as W
            report["files"] = {}
            for label, path in real_files():
                with open(path, "rb") as f:
                    b = f.read()
                s = time.perf_counter()
                _t, rows = W._read_rows(b)
                read_s = time.perf_counter() - s
                r = equivalence(conn, label, rows)
                r.update({"read_seconds": round(read_s, 2), "mb": round(len(b) / 1048576, 1)})
                report["files"][label] = r
            report["files_ok"] = all(v["ok"] for v in report["files"].values())
    finally:
        conn.rollback()
        conn.close()

    # the two procedures must NOT exist afterwards: this script applies nothing
    c2 = pipeline._sql_conn()
    cur = c2.cursor()
    cur.execute("SELECT COUNT(*) FROM sys.objects WHERE name IN "
                "('usp_stage_rows_batch_fast','usp_stage_input_file_fast')")
    left = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM run.run WHERE run_id = ?", RUN)
    runs = cur.fetchone()[0]
    c2.close()
    report["procs_left_behind"] = left
    report["test_runs_left_behind"] = runs
    print(f"\nleft in the database afterwards: {left} procedure(s), {runs} test run row(s) -- both must be 0",
          flush=True)
    print(json.dumps({k: v for k, v in report.items() if k != "behaviour"}, indent=1), flush=True)
    ok = bad == 0 and left == 0 and runs == 0 and report.get("files_ok", True)
    print("RESULT: " + ("R__30 matches the shipped behaviour on every case."
                        if ok else "DIVERGENCE -- see above."), flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
