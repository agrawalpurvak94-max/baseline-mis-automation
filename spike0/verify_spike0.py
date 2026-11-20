"""Spike 0 verification. Reads Excel job result JSONs (jobs/out) and the synthetic expected values; writes per-test results.
Tolerance = INR 100 on exact values (lakh cells: 100/1e5 = 0.001).  Outputs only inside the workspace."""
import sys, os, json, re, zipfile
sys.dont_write_bytecode = True
from spike0_common import *

JOBS_OUT = os.path.join(ROOT, "jobs", "out")
TOL_INR = 100.0
TOL_LAKH = TOL_INR / 1e5


def load(job):
    with open(os.path.join(JOBS_OUT, f"{job}.result.json"), encoding="utf-8") as f:
        return json.load(f)


def cells(j, key, which="dump"):
    if key not in j["steps"][which]:                       # fail closed: a missing dump range is an error, never "no cells"
        raise KeyError(f"required dump range missing from result: {which}[{key!r}]")
    arr = j["steps"][which][key]
    if isinstance(arr, dict):
        arr = [arr]
    return {c["a"]: c for c in arr}


def val(cmap, a):
    c = cmap.get(a)
    if c is None:
        return None
    if c.get("err"):
        return c.get("text") or "#ERR"
    return c.get("v")


def within(a, b, tol):
    return a is not None and b is not None and isinstance(a, (int, float)) and abs(a - b) <= tol


def expected_leaves(rows):
    agg = aggregate(rows)
    leaves = sorted(agg.keys(), key=lambda k: (k[0].lower(), k[1].lower()))
    return agg, leaves


def r2_pivot_creation(j, rows):
    pv = j["steps"]["pivots_before"]
    agg, leaves = expected_leaves(rows)
    n = len(leaves)
    want = {"PT_Mapping_Func": ("Mapping ", f"A4:F{6 + n}", ["Sum of SGNA ", "Sum of Manfacturing ", "Sum of R & D", "Sum of TBL  "]),
            "PT_Mapping_TBL": ("Mapping ", f"H2:J{3 + n}", ["Sum of TBL  "]),
            "PT_Plant_Units": ("Plant wise income and exp pivot", f"A3:P{5 + 20}", [f"Sum of {u}" for u in UNITS])}
    out = {"pivots_loaded": [p["name"] for p in pv], "checks": []}
    for p in pv:
        w = want.get(p["name"])
        ok_sheet = w and p["sheet"] == w[0]
        ok_src = p["source"] == "'Current month PL'!R5C1:R304C26"
        ok_recs = p["cache_record_count"] == len(rows)
        ok_df = w and list(p["data_fields"]) == w[2]
        out["checks"].append({"pivot": p["name"], "sheet_ok": bool(ok_sheet), "source_ok": ok_src, "record_count_ok": ok_recs,
                              "data_field_names_exact": bool(ok_df), "range_loaded": p["range2"], "range_predicted": w[1] if w else None,
                              "page_fields": p["page_fields"], "row_fields": p["row_fields"]})
    out["PASS"] = (len(pv) == 3 and all(c["sheet_ok"] and c["source_ok"] and c["record_count_ok"] and c["data_field_names_exact"] for c in out["checks"]))
    return out


def r3_refresh(j, rows):
    agg, leaves = expected_leaves(rows)
    res = {"tests": []}
    # PT_Mapping_Func: header row 5, leaves rows 6.., grand row 6+n
    m = cells(j, "Mapping !A1:J32")
    carry = None
    got = {}
    for r in range(6, 6 + len(leaves)):
        a = val(m, f"A{r}")
        carry = a if a is not None else carry
        got[(carry, val(m, f"B{r}"))] = [val(m, f"{c}{r}") for c in "CDEF"]
    ok = True; diffs = []
    for k in leaves:
        e = [agg[k]["F"], agg[k]["G"], agg[k]["H"], agg[k]["I"]]
        a = got.get(k)
        if a is None or not all(within(x, y, TOL_INR) for x, y in zip(a, e)):
            ok = False; diffs.append({"leaf": k, "actual": a, "expected": e})
    grand = [val(m, f"{c}{6 + len(leaves)}") for c in "CDEF"]
    eg = [sum(agg[k][f] for k in leaves) for f in "FGHI"]
    ok_grand = all(within(x, y, TOL_INR) for x, y in zip(grand, eg))
    res["tests"].append({"pivot": "PT_Mapping_Func", "leaf_rows_match": ok, "n_leaves": len(leaves), "mismatches": diffs[:5], "grand_total_match": ok_grand,
                         "grand_actual": grand, "grand_expected": eg, "footprint_actual": [p["range2"] for p in j["steps"]["pivots_after"] if p["name"] == "PT_Mapping_Func"][0]})
    # PT_Mapping_TBL: leaves rows 4.., grand row 4+n ; columns H main, I grouping, J TBL
    carry = None; ok2 = True; diffs2 = []
    for i, k in enumerate(leaves):
        r = 4 + i
        a = val(m, f"H{r}"); carry = a if a is not None else carry
        if (carry, val(m, f"I{r}")) != k or not within(val(m, f"J{r}"), agg[k]["I"], TOL_INR):
            ok2 = False; diffs2.append({"row": r, "label": (carry, val(m, f"I{r}")), "J": val(m, f"J{r}"), "expected": agg[k]["I"]})
    ok_grand2 = within(val(m, f"J{4 + len(leaves)}"), sum(agg[k]["I"] for k in leaves), TOL_INR)
    res["tests"].append({"pivot": "PT_Mapping_TBL", "leaf_rows_match": ok2, "mismatches": diffs2[:5], "grand_total_match": ok_grand2,
                         "footprint_actual": [p["range2"] for p in j["steps"]["pivots_after"] if p["name"] == "PT_Mapping_TBL"][0], "footprint_predicted_before_run": f"H2:J{3 + len(leaves)}"})
    # PT_Plant_Units: groupings (all mains) rows 5.. ; cols B..P units
    pm = cells(j, "Plant wise income and exp pivot!A1:P27")
    groups = sorted({k[1] for k in leaves}, key=str.lower)
    gagg = {}
    for k in leaves:
        a = gagg.setdefault(k[1], [0.0] * 15)
        for i in range(15):
            a[i] += agg[k]["units"][i]
    ok3 = True; diffs3 = []
    for i, g in enumerate(groups):
        r = 5 + i
        if val(pm, f"A{r}") != g:
            ok3 = False; diffs3.append({"row": r, "label_actual": val(pm, f"A{r}"), "expected": g}); continue
        for u in range(15):
            col = chr(ord("B") + u)
            if not within(val(pm, f"{col}{r}") or 0.0, gagg[g][u], TOL_INR):
                ok3 = False; diffs3.append({"row": r, "col": col, "actual": val(pm, f"{col}{r}"), "expected": gagg[g][u]})
    res["tests"].append({"pivot": "PT_Plant_Units", "rows_match": ok3, "mismatches": diffs3[:5], "n_groups": len(groups),
                         "page_field_cells": {"A1": val(pm, "A1"), "B1": val(pm, "B1")}, "footprint_actual": [p["range2"] for p in j["steps"]["pivots_after"] if p["name"] == "PT_Plant_Units"][0]})
    res["PASS"] = all(t.get("leaf_rows_match", True) and t.get("grand_total_match", True) and t.get("rows_match", True) for t in res["tests"])
    # before-refresh: authored pivot had no output cells
    res["output_cells_before_refresh_Mapping"] = len(j["steps"].get("dump_before", {}).get("Mapping !A1:J32", [])) if isinstance(j["steps"].get("dump_before"), dict) else None
    return res


def r5_recalc(j, rows):
    cm = cells(j, "Current month PL!F6:K304")
    bad = []
    for i, r in enumerate(rows):
        d = derived(r); rr = FIRST_DATA_ROW + i
        for col, key in (("F", "F"), ("G", "G"), ("H", "H"), ("J", "J"), ("K", "K")):
            a = val(cm, f"{col}{rr}")
            a = 0.0 if a is None else a
            if not within(a, d[key], TOL_INR):
                bad.append((f"{col}{rr}", a, d[key]))
    k1 = val(cells(j, "Current month PL!A1:K12"), "K1")
    exp_k1 = sum(derived(r)["K"] for r in rows)
    pl = cells(j, "PL !A5:F27")
    pl_bad = []
    for i in range(20):
        rr = 6 + i; e = derived(rows[i])["I"]
        if not within(val(pl, f"F{rr}"), e, TOL_INR):
            pl_bad.append((f"F{rr}", val(pl, f"F{rr}"), e))
    pl_missing = val(pl, "F27")
    bs = cells(j, "BS !A4:K14")
    plant = cells(j, "Plant wise!A1:D12")
    tmap = cells(j, "Plant wise P&L!A1:C9")
    errs = []
    for key in ("Current month PL!F6:K304", "PL !A5:F27", "BS !A4:K14", "Plant wise!A1:D12", "Plant wise P&L!A1:C9", "PL INR !B5:C44"):
        for c in j["steps"]["dump"].get(key, []):
            if c.get("err"):
                errs.append((key, c["a"], c.get("text"), c.get("code")))
    return {"formula_cells_checked": len(rows) * 5, "mismatches_current_month_PL": bad[:5], "n_mismatches": len(bad), "K1_actual": k1, "K1_expected": exp_k1,
            "K1_ok": within(k1, exp_k1, TOL_INR), "PL_vlookup_mismatches": pl_bad, "PL_unknown_gl_iferror_result": pl_missing,
            "BS_NA_text_cells": sum(1 for c in bs.values() if c.get("v") == "N/A"),
            "plant_wise_guard_C9_blank_or_ratio": val(plant, "C9"), "plant_wise_zero_denominator_guard_C10": val(plant, "C10"),
            "plant_wise_unguarded_C12": val(plant, "C12"), "plant_wise_NA_C11": val(plant, "C11"), "plant_PL_refs": [val(tmap, "C7"), val(tmap, "C8"), val(tmap, "C9")],
            "error_cells_by_type": errs, "PASS": (len(bad) == 0 and within(k1, exp_k1, TOL_INR) and not pl_bad)}


def r6_getpivotdata(j, rows):
    agg, leaves = expected_leaves(rows)
    p = cells(j, "PL INR !B5:C44")
    g = lambda k: agg[k]
    e6 = -g(("Sales", "Domestic "))["I"] / 1e5
    e7 = -g(("Sales", "Exports"))["I"] / 1e5 - 3828.5432 - 116.68
    e10 = e6 + e7 + 3828.5432 + 116.68
    e12 = g(("Expenses", "Energy Cost"))["F"] / 1e5
    e13 = sum(derived(r)["H"] for r in rows) / 1e5
    sumif = {lab: g(("Expenses", lab))["G"] / 1e5 for lab in ("Admin Overheads", "Energy Cost", "Laboratory expenses", "Manpower Cost")}
    checks = [("C6 GETPIVOTDATA Sales/Domestic(trailing space item)", val(p, "C6"), e6), ("C7 GETPIVOTDATA Sales/Exports minus rows 8,9", val(p, "C7"), e7),
              ("C10 SUM", val(p, "C10"), e10), ("C12 GETPIVOTDATA SGNA Energy Cost", val(p, "C12"), e12), ("C13 GETPIVOTDATA R&D grand total", val(p, "C13"), e13)]
    for i, lab in enumerate(sumif):
        checks.append((f"C{20 + i} SUMIF-by-address {lab}", val(p, f"C{20 + i}"), sumif[lab]))
    checks.append(("C24 SUBTOTAL", val(p, "C24"), sum(sumif.values())))
    rows_out = [{"cell": n, "actual": a, "expected": e, "ok": within(a, e, TOL_LAKH)} for n, a, e in checks]
    probes = {"C40 missing item": val(p, "C40"), "C41 data-field spacing 'TBL'": val(p, "C41"), "C42 row-field spacing": val(p, "C42"),
              "C43 IFERROR-wrapped missing item": val(p, "C43"), "C44 =1/0": val(p, "C44"), "C27 N/A text": val(p, "C27"), "C28 blank": val(p, "C28")}
    return {"readouts": rows_out, "probes": probes, "PASS": all(r["ok"] for r in rows_out)}


def r7_reconciliation(j, rows):
    agg, leaves = expected_leaves(rows)
    m = cells(j, "Mapping !A1:J32")
    n = len(leaves)
    grand = {c: val(m, f"{c}{6 + n}") for c in "CDEF"}
    eg = {"C": sum(agg[k]["F"] for k in leaves), "D": sum(agg[k]["G"] for k in leaves), "E": sum(agg[k]["H"] for k in leaves), "F": sum(agg[k]["I"] for k in leaves)}
    per_function = {c: {"actual": grand[c], "expected": eg[c], "diff_inr": None if grand[c] is None else grand[c] - eg[c], "ok": within(grand[c], eg[c], TOL_INR)} for c in "CDEF"}
    pm = cells(j, "Plant wise income and exp pivot!A1:P27")
    gr = 5 + len({k[1] for k in leaves})
    per_unit = {}
    for u in range(15):
        col = chr(ord("B") + u)
        e = sum(r["units"][u] for r in rows)
        a = val(pm, f"{col}{gr}")
        per_unit[UNITS[u]] = {"actual": a, "expected": e, "diff_inr": None if a is None else a - e, "ok": within(a, e, TOL_INR)}
    # threshold semantics (the comparison function used above)
    sem = {f"diff={d}": within(1000.0 + d, 1000.0, TOL_INR) for d in (99.99, 100.0, 100.0004, 150.0, 1000.0)}
    return {"per_function": per_function, "per_unit": per_unit, "threshold_semantics_(<=100_passes)": sem,
            "PASS": all(v["ok"] for v in per_function.values()) and all(v["ok"] for v in per_unit.values()) and sem["diff=100.0"] and not sem["diff=100.0004"]}


if __name__ == "__main__":
    job = sys.argv[1]
    rows = make_dataset()
    j = load(job)
    out = {"job": job, "status": j["status"], "R2_pivot_creation": r2_pivot_creation(j, rows), "R3_refresh": r3_refresh(j, rows),
           "R5_recalc": r5_recalc(j, rows), "R6_getpivotdata": r6_getpivotdata(j, rows), "R7_reconciliation": r7_reconciliation(j, rows)}
    p = save_json(out, f"verify_{job}.json")
    for k, v in out.items():
        if isinstance(v, dict) and "PASS" in v:
            print(f"{k:22s} PASS={v['PASS']}")
    print("saved", p)
