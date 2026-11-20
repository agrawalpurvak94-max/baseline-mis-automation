"""R4 (Excel side) + stale-pivot fail-closed evidence.  For each stale variant job: guard-validate the result, then compare
GETPIVOTDATA read-outs / pivot grand totals BEFORE the refresh (stale cache) and AFTER (refreshed) against independently computed values.
Reports what actually happened; makes no assumption about what Excel 'should' do."""
import sys, os, json, copy, datetime
sys.dont_write_bytecode = True
import result_guard as rg
import verify_spike0 as v
import gen_workbook as gw
import freshness
from spike0_common import *
TOL_INR = v.TOL_INR
TOL_LAKH = v.TOL_LAKH

JOBS = {"V1_value_changed": "j20_mut_V1_value_changed", "V2_row_appended": "j25_mut_V2_row_appended", "V3_row_removed": "j22_mut_V3_row_removed",
        "V4_header_renamed": "j23_mut_V4_header_renamed", "V5_new_item": "j24_mut_V5_new_item"}
KEYS = ["Mapping !A1:J32", "Plant wise income and exp pivot!A1:P27", "PL INR !B5:C44", "Plant wise!A1:D12"]


def readouts(rows):
    agg = aggregate(rows)
    g = lambda k: agg.get(k, {"F": 0.0, "G": 0.0, "H": 0.0, "I": 0.0})
    return {"C6": -g(("Sales", "Domestic "))["I"] / 1e5,
            "C7": -g(("Sales", "Exports"))["I"] / 1e5 - 3828.5432 - 116.68,
            "C12": g(("Expenses", "Energy Cost"))["F"] / 1e5,
            "C13": sum(derived(r)["H"] for r in rows) / 1e5,
            "grand_TBL": sum(derived(r)["I"] for r in rows)}


def effective_rows(variant, base):
    rows, extra = gw.apply_variant(base, variant)
    if extra.get("clear_last"):
        rows = rows[:-1]                       # last row blanked in the sheet -> contributes nothing
    return rows                                 # appended row (V2) lies outside A5:Z304 so it is NOT part of the cache range


def collect(j, which):
    c = (lambda k: v.cells(j, k, which))
    pl = c("PL INR !B5:C44"); mp = c("Mapping !A1:J32")
    n_leaf_rows = [a for a in range(6, 31) if v.val(mp, f"B{a}") is not None]
    last = max(n_leaf_rows) if n_leaf_rows else None
    return {"C6": v.val(pl, "C6"), "C7": v.val(pl, "C7"), "C12": v.val(pl, "C12"), "C13": v.val(pl, "C13"),
            "grand_TBL": v.val(mp, f"F{last + 1}") if last else None, "mapping_leaf_rows": len(n_leaf_rows)}


def close(a, e, tol):
    return isinstance(a, (int, float)) and isinstance(e, (int, float)) and abs(a - e) <= tol


def run():
    base = make_dataset()
    out = {}
    for variant, job in JOBS.items():
        j, g = rg.load_result(job)
        entry = {"job": job}
        if j is None:
            entry["verdict"] = "FAIL (result unreadable)"; out[variant] = entry; continue
        rg.validate(job, j, g, input_name=f"{job}.xlsx", expect="OK", require_refresh=True, passes=1, require_dump_keys=KEYS)
        entry["guard_ok"] = g.ok; entry["guard_failed"] = [f["check"] for f in g.failed()]
        if not g.ok:
            entry["verdict"] = "FAIL (guard)"; out[variant] = entry; continue
        pb = {p["name"]: p for p in j["steps"]["pivots_before"]}; pa = {p["name"]: p for p in j["steps"]["pivots_after"]}
        stale_exp = readouts(base)                       # what a stale (V0-built) cache must still show
        fresh_exp = readouts(effective_rows(variant, base))
        before = collect(j, "dump_before"); after = collect(j, "dump")
        cmp = lambda act, exp: {k: {"actual": act[k], "expected": exp[k], "ok": close(act[k], exp[k], TOL_LAKH if k != "grand_TBL" else TOL_INR)} for k in ("C6", "C7", "C12", "C13", "grand_TBL")}
        entry["before_refresh_vs_V0_data(stale cache)"] = cmp(before, stale_exp)
        entry["after_refresh_vs_current_source_in_range"] = cmp(after, fresh_exp)
        entry["stale_values_visible_before_refresh"] = all(x["ok"] for x in entry["before_refresh_vs_V0_data(stale cache)"].values())
        entry["refresh_corrected_values"] = all(x["ok"] for x in entry["after_refresh_vs_current_source_in_range"].values())
        entry["values_changed_by_refresh"] = any(not close(before[k], after[k], TOL_LAKH if k != "grand_TBL" else TOL_INR) for k in ("C6", "C7", "C12", "C13", "grand_TBL"))
        entry["cache_facts"] = {n: {"records_before": pb[n]["cache_record_count"], "records_after": pa[n]["cache_record_count"], "source_before": pb[n]["source"],
                                    "source_after": pa[n]["source"], "refresh_before": pb[n]["cache_refresh_date"], "refresh_after": pa[n]["cache_refresh_date"],
                                    "range_before": pb[n]["range2"], "range_after": pa[n]["range2"], "data_fields_after": len(pa[n]["data_fields"])} for n in pa}
        # error cells after refresh in read-out areas (e.g. header rename may break GETPIVOTDATA)
        errs = [(k, c["a"], c.get("text")) for k in ("PL INR !B5:C44",) for c in j["steps"]["dump"][k] if c.get("err") and c["a"] not in ("C40", "C41", "C42", "C44")]
        entry["unexpected_error_cells_after_refresh"] = errs
        # OOXML freshness detector on the genuinely stale file (saved by Excel AFTER the source mutation, BEFORE refresh) and on the refreshed copy
        dw = datetime.datetime.fromisoformat(j["started_utc"].replace("Z", "+00:00")).astimezone().replace(tzinfo=None)
        entry["detector_on_stale_copy"] = freshness.detect(j["stale_copy"], dw)
        entry["detector_on_refreshed_copy"] = freshness.detect(j["out_copy"], dw)
        entry["excel_pivots_after_mutation_before_refresh"] = {p["name"]: {"records": p["cache_record_count"], "refresh": p["cache_refresh_date"], "range": p["range2"]} for p in j["steps"].get("pivots_after_mutation_before_refresh", [])}
        out[variant] = entry
    # healthy control: Excel-saved refreshed copy of the unmutated workbook must be judged fresh (detector false-positive check)
    hj, hg = rg.load_result("j11_V0r_full")
    hdw = datetime.datetime.fromisoformat(hj["started_utc"].replace("Z", "+00:00")).astimezone().replace(tzinfo=None)
    out["_healthy_control_excel_saved_copy"] = freshness.detect(hj["out_copy"], hdw)
    p = save_json(out, "R4_excel_variants.json")
    for variant, e in out.items():
        print(f"{variant:20s} guard_ok={e.get('guard_ok')} stale_visible_before={e.get('stale_values_visible_before_refresh')} "
              f"refresh_corrected={e.get('refresh_corrected_values')} changed_by_refresh={e.get('values_changed_by_refresh')} errs_after={e.get('unexpected_error_cells_after_refresh')}")
        for n, f in (e.get("cache_facts") or {}).items():
            if n == "PT_Mapping_Func":
                print(f"{'':20s} {n}: records {f['records_before']}->{f['records_after']} range {f['range_before']}->{f['range_after']} source {f['source_before']}->{f['source_after']} datafields_after={f['data_fields_after']}")
    for variant, e in out.items():
        if variant.startswith("_"):
            print(f"{variant}: detector_fresh={e['fresh']} reasons={e['reasons']}")
        else:
            print(f"{variant:20s} detector(stale copy): fresh={e['detector_on_stale_copy']['fresh']} {e['detector_on_stale_copy']['reasons']}")
            print(f"{'':20s} detector(refreshed copy): fresh={e['detector_on_refreshed_copy']['fresh']} {e['detector_on_refreshed_copy']['reasons']}")
    print("saved", p)


if __name__ == "__main__":
    run()
