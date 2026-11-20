"""Compares what desktop Excel computed after a FULL recalculation of the builder's real-data workbook (cells dumped by the supervised Excel job) with the SQL
engine results in the payload (Nature B, K, M, AC per RAW TB row; N:AB = SUM of the aggregated source per GL x profit centre; blank where no record), every
formula against its template, and counts error cells. Usage: python -I -B check_builder_excel_recalc.py <excel_result.json> <payload.json> <report.json>"""
import json
import os
import sys
from decimal import Decimal

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "services", "mis_workbook_builder"))
import mis_wf0_raw_tb as mis   # noqa: E402

TOL = Decimal("0.001")


def D(x):
    return Decimal(repr(x)) if isinstance(x, float) else Decimal(str(x))


def col(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def main(res_p, payload_p, out):
    res = json.load(open(res_p, encoding="utf-8-sig"))
    p = json.load(open(payload_p, encoding="utf-8-sig"))
    cells = {}
    for key, lst in res["steps"]["dump"].items():
        sheet = key.split("!")[0]
        for c in lst:
            cells[(sheet, c["a"])] = c
    W = "WF0 Working"
    errs = [k for k, c in cells.items() if c.get("err")]
    sums = {}
    for a in p["aggregated_source"]:
        sums[(int(a["gl"]), str(a["profit_centre"]))] = sums.get((int(a["gl"]), str(a["profit_centre"])), Decimal(0)) + D(a["amount"])
    bad_f, bad_v, checked = [], [], 0
    for n, r in enumerate(p["raw_tb"], 2):
        g = lambda c: cells.get((W, c + str(n)), {})
        for c in ("B", "K", "M", "AC"):
            if g(c).get("f") != mis.TEMPL[c].format(r=n):
                bad_f.append(c + str(n))
        if g("B").get("v") != ("BS" if r["gl"] < 2999999 else "PL"):
            bad_v.append(("B%d" % n, g("B").get("v")))
        for c, k in (("K", "k"), ("M", "m"), ("AC", "ac")):
            v = g(c).get("v")
            if v is None or abs(D(v) - D(r[k])) > TOL:
                bad_v.append((c + str(n), v, r[k]))
        for i, pc in enumerate(mis.UNIT_ORDER):
            a = col(14 + i) + str(n)
            c = cells.get((W, a), {})
            if c.get("f") != mis.NAB.format(r=n, pc=pc):
                bad_f.append(a)
            exp = sums.get((int(r["gl"]), pc))
            v = c.get("v")
            if exp is None:
                if v not in (None, ""):
                    bad_v.append((a, v, None))
            elif v in (None, "") or abs(D(v) - exp) > TOL:
                bad_v.append((a, v, str(exp)))
            checked += 1
    pl = [r for r in p["raw_tb"] if r["gl"] >= 2999999]
    rep = {"excel_result": res_p, "excel_status": res.get("status"), "excel_version": res.get("excel_version"), "excel_build": res.get("excel_build"),
           "recalc_ms": res.get("steps", {}).get("recalc_ms"),"rows": len(p["raw_tb"]), "plant_cells_checked": checked, "pl_rows": len(pl),
           "formula_mismatches": bad_f[:10], "value_mismatches": bad_v[:10], "error_cells": [list(k) for k in errs[:10]], "error_cell_count": len(errs)}
    rep["ok"] = not (bad_f or bad_v or errs) and checked == len(p["raw_tb"]) * 15
    json.dump(rep, open(out, "w", encoding="utf-8", newline="\n"), indent=1, default=str)
    print(json.dumps(rep, default=str)[:1200])
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
