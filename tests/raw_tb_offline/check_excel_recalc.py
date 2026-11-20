"""Compares the values Excel computed (cells dumped by the supervised Excel job after a full recalculation of the generated workbook) with
  (a) the expected values from the oracle (K, M, plant values, AC, recon status),   (b) the historical reference RAW TBL (N:AB constants), and counts error cells.
Usage: python -I -B check_excel_recalc.py <excel_result.json> <oracle.json> <reference.json> <report.json>"""
import json
import re
import sys
from decimal import Decimal

UNIT = ["1410", "1120", "1130", "1150", "1460", "1700", "1715", "1799", "1000", "1010", "1900", "1910", "1170", "1180", "1510"]
TOL = Decimal("0.001")
COLS = {"B": 2, "D": 4, "K": 11, "M": 13, "AC": 29}


def D(x):
    return Decimal(repr(x)) if isinstance(x, float) else Decimal(str(x))


def col_letter(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def main(res_p, or_p, ref_p, out_p):
    res = json.load(open(res_p, encoding="utf-8-sig"))
    orc = json.load(open(or_p, encoding="utf-8"))
    ref = json.load(open(ref_p, encoding="utf-8"))
    dump = res["steps"]["dump"]
    cells = next(v for k, v in dump.items() if k.startswith("WF0 Working!"))
    if isinstance(cells, dict):
        cells = [cells]
    cell = {c["a"]: c for c in cells}
    enriched = orc["wf02"]["enriched_rows"]
    refgl = {r["gl"]: r for r in ref["rows"]}
    rep = {"excel_version": res.get("excel_version"), "excel_build": res.get("excel_build"), "rows_checked": len(enriched), "error_cells": [], "formula_cells_with_formula_text": 0,
           "nature_diff_vs_expected": [], "k_diff": [], "m_diff": [], "ac_diff": [], "nab_diff_vs_oracle": [], "nab_diff_vs_reference": [], "nab_cells_equal_oracle": 0, "nab_cells_equal_reference": 0,
           "blank_formula_results": 0, "recon_pass": 0, "recon_fail": 0}
    for c in cells:
        if c.get("err"):
            rep["error_cells"].append(c["a"])
        if str(c.get("f", "")).startswith("="):
            rep["formula_cells_with_formula_text"] += 1
    for i, e in enumerate(enriched):
        r = i + 2
        g = lambda col: cell.get(f"{col}{r}", {}).get("v")
        if g("D") != e["gl"]:
            rep["nature_diff_vs_expected"].append(f"row {r}: GL {g('D')} != {e['gl']}")
            continue
        if g("B") != e["nature"]:
            rep["nature_diff_vs_expected"].append(f"row {r}: {g('B')} != {e['nature']}")
        if abs(D(g("K")) - D(e["k"])) > TOL:
            rep["k_diff"].append(r)
        if abs(D(g("M")) - D(e["m"])) > TOL:
            rep["m_diff"].append(r)
        # AC: for PL rows the exact difference; the oracle rounds to 3 dp
        if abs(D(g("AC")) - D(e["ac"])) > TOL:
            rep["ac_diff"].append((r, g("AC"), e["ac"]))
        if e["nature"] == "PL":
            rep["recon_pass" if abs(D(g("AC"))) <= Decimal(100) else "recon_fail"] += 1
        rr = refgl.get(e["gl"])
        for n, pc in enumerate(UNIT):
            v = g(col_letter(14 + n))
            ex = e["plant_values"].get(pc)
            v_blank = v in (None, "")
            if v_blank:
                rep["blank_formula_results"] += 1
            if (ex is None) != v_blank or (ex is not None and abs(D(v) - D(ex)) > TOL):
                rep["nab_diff_vs_oracle"].append((r, pc, v, ex))
            else:
                rep["nab_cells_equal_oracle"] += 0 if v_blank else 1
            if rr is not None:
                rv = rr["plant"].get(pc)
                rv_blank = rv in (None, "")
                if (rv_blank != v_blank) or (not rv_blank and abs(D(v) - D(rv)) > TOL):
                    rep["nab_diff_vs_reference"].append((r, pc, v, rv))
                elif not v_blank:
                    rep["nab_cells_equal_reference"] += 1
    rep["ok"] = not (rep["error_cells"] or rep["k_diff"] or rep["m_diff"] or rep["ac_diff"] or rep["nab_diff_vs_oracle"] or rep["nab_diff_vs_reference"] or rep["recon_fail"])
    rep["nature_notes"] = rep["nature_diff_vs_expected"]
    json.dump(rep, open(out_p, "w", encoding="utf-8", newline="\n"), indent=1, default=str)
    print({k: (len(v) if isinstance(v, list) else v) for k, v in rep.items() if k != "nature_notes"})
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:5]))
