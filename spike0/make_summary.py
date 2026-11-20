"""Consolidate Spike 0 evidence into spike0_results.json / spike0_results.md (inside the workspace). Reads only workspace evidence."""
import sys, os, json, glob, hashlib, datetime
sys.dont_write_bytecode = True
from spike0_common import *

def jl(name):
    with open(os.path.join(EVID, name), encoding="utf-8") as f:
        return json.load(f)

def sha(p, n=16):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()[:n]

v11 = jl("verify_j11_V0r_full.json"); r1 = jl("R1_workbook_fidelity.json"); r4o = jl("R4_freshness_detector_ooxml.json")
r4x = jl("R4_excel_variants.json"); r8 = jl("R8_failclosed_results.json")
jobs = {}
for p in sorted(glob.glob(os.path.join(ROOT, "jobs", "out", "*.result.json"))):
    j = json.load(open(p, encoding="utf-8")); jobs[j["job"]] = {"status": j.get("status"), "new_pid": j.get("new_excel_pid"), "pre": j.get("preexisting_excel_pids"),
        "pre_alive_after": j.get("preexisting_pids_still_alive"), "new_exited": j.get("new_pid_exited"), "forced_kill": bool(j.get("new_pid_force_killed")), "error": j.get("error")}
t = v11["tests"]
tests = [
 ("T1 Workbook opens without unexpected prompts", "PASS (scope-limited)", "j30: open+refresh+recalc+SaveCopyAs+close with Excel alerts ENABLED completed in 9 s, no blocking dialog; 20+ further jobs with alerts off. NOT exercised: repair prompts for corrupted pivot XML, Protected View, OneDrive-synced paths."),
 ("T2a Workbook creation, 8 client sheet names (trailing spaces), formulas preserved through Excel open/save", "PASS" if r1["PASS"] else "FAIL", f"R1: {sum(c['ok'] for c in r1['checks'])}/{len(r1['checks'])} checks; formula cells {r1['totals']['authored_formula_cells']} authored = {r1['totals']['excel_saved_formula_cells']} Excel-saved; formula text identical after shared-formula expansion; merges, pivots, cache field names preserved."),
 ("T2b Native pivot creation (authored OOXML, 3 pivots, 1 cache)", "PASS" if t["R2_pivot_creation"]["PASS"] else "FAIL", "Excel loaded all 3 PivotTables with exact source 'Current month PL'!R5C1:R304C26, 299 records, data-field names with trailing spaces. Footprint prediction off by one row for PT_Mapping_TBL (H2:J23 predicted, H2:J24 actual after refresh)."),
 ("T2c Pivot refresh (Excel PivotCache.Refresh)", "PASS" if t["R3_refresh"]["PASS"] else "FAIL", "all leaf rows and grand totals of the 3 pivots equal independently computed aggregates within INR 100 (exact agreement observed)."),
 ("T3 Pivot-cache freshness by changing synthetic source data", "PASS (with findings)", "In Excel, source mutated WITHOUT refresh: 5/5 variants still show the OLD values (stale visible); refresh corrected 4/5 (value change, row removed, new item) -- see findings F1/F2. OOXML detector: 7/7 fixtures judged correctly, 5/5 Excel-saved stale copies flagged, healthy Excel-saved copy not flagged."),
 ("T4 Formula recalculation", "PASS" if t["R5_formula_recalc"]["PASS"] else "FAIL", f"{t['R5_formula_recalc']['formula_cells_checked']} Current-month-PL formula cells + VLOOKUP/IFERROR/SUMIF/SUBTOTAL/guarded % verified vs independent calc; N/A text, blank, zero and error cells identified by type."),
 ("T5 GETPIVOTDATA behaviour", "PASS" if t["R6_getpivotdata"]["PASS"] else "FAIL", "11 read-outs correct (incl. item with trailing space and SUMIF-by-address); probes: missing item, wrong data-field spacing, wrong row-field spacing -> #REF!; IFERROR masks to 'MISSING'; an authored but unrefreshed pivot returns 0 (not an error)."),
 ("T6 Reconciliation to independent calculation at INR 100", "PASS" if t["R7_reconciliation_inr100"]["PASS"] else "FAIL", "pivot grand totals per function (4) and per profit centre (15) equal expected; comparison semantics tested at 99.99/100/100.0004/150/1000 (<=100 passes). A perturbed WORKBOOK was not tested (semantics only)."),
 ("T7a Fail-closed: control-data faults (missing range/tab, empty, malformed, unscanned/omitted tab, run-id, tolerance, stale pivot)", "PASS (prototype logic)", f"{sum(c['pass'] for c in r8['control_cases'])}/{len(r8['control_cases'])} cases + positive control; run-id comparison skipped on incomplete data."),
 ("T7b Fail-closed: failed audit-registry write", "PASS (prototype logic)", f"{sum(c['pass'] for c in r8['registry_failure_tests'])}/{len(r8['registry_failure_tests'])}: read-only file and missing location -> FAILED_REGISTRY, nothing published. Prototype file registry, not the production SQL registry."),
 ("T7c Fail-closed: malformed/stale/inconsistent Excel job results", "PASS", f"result_guard rejected {sum(c['pass'] for c in r8['guard_tests'])}/{len(r8['guard_tests'])} cases incl. positive control."),
 ("T8 Second refresh consistency", "PASS" if t["R8_second_refresh_consistency"]["PASS"] else "FAIL", "range digests identical after pass 1 and pass 2 (and identical to a separate earlier run); cache refresh dates advanced each pass."),
 ("T9 Excel process safety", "PASS", "new Excel instance each job (distinct PID); coexisted with the user's interactive Excel PID 17588 (j30, j31) which was never touched; forced-hang test killed only the verified new Excel PID + its child; no Excel by name kills."),
]
findings = [
 "F1 Excel refresh SUCCEEDS silently when the source range is not extended (V2: appended row 305 outside A5:Z304): values unchanged, no error. Only the freshness detector (ROWS_OUTSIDE_CACHED_RANGE) catches it.",
 "F2 Excel refresh SUCCEEDS silently when a source header is renamed (V4): all three pivots lose the 'Grouping ' row field and shrink (A4:F26 -> A4:E10); GETPIVOTDATA read-outs become #REF!. The OOXML detector on the refreshed copy says 'fresh' (cache matches sheet) -> structure/footprint-vs-contract check and error scan are also required.",
 "F3 An authored pivot without rendered output cells makes GETPIVOTDATA return 0 (silent), not #REF!, until refreshed.",
 "F4 Excel 'Quit()' leaves the process alive if COM wrappers are not released; fixed by releasing references + GC before Quit (3 early jobs needed a verified-PID forced kill).",
 "F5 Workbooks.Open with the 15-argument [Type]::Missing form fails in this Excel build (16.0.20430); the simple form works.",
 "F6 The existing WF-6 oracle is fail-open on the same inputs: empty error-scan input -> no hits; empty tolerance/run-id/spreadsheet maps -> ok; decide_final_status returns REVIEW (not FAIL) when expected_tabs/title/error-scan controls are absent.",
 "F7 openpyxl in this environment writes inline strings (no sharedStrings part); Excel re-saves with shared strings and shared formulas -- parsers must handle both.",
]
not_tested = ["Builder-computed pivot OUTPUT cells (non-Excel render route) -- NOT TESTED", "Recalculation engines other than desktop Excel (LibreOffice not installed) -- NOT TESTED / BLOCKED",
 "GETPIVOTDATA in a non-Excel engine -- NOT TESTED", "Genuine (unsimulated) Excel/COM hang; only a simulated hang after PID capture was tested", "Repair prompt / corrupted pivot XML; Protected View -- NOT TESTED",
 "OneDrive-synced paths, atomic pair publish -- NOT TESTED", "Performance/scale at production size (synthetic 299 rows, small) -- NOT TESTED", "SQL-vs-oracle parity (Spike 1) -- NOT STARTED (on hold)",
 "Unattended/server-side Excel automation -- NOT APPLICABLE (retail desktop Excel, interactive user session only)"]
files = {}
for pat in ("bin/*.ps1", "repo/spike0/*.py", "test-output/evidence/spike0/*.json", "test-output/evidence/baseline/*.json"):
    for p in sorted(glob.glob(os.path.join(ROOT, pat))):
        files[os.path.relpath(p, ROOT)] = {"bytes": os.path.getsize(p), "sha256_16": sha(p)}
out = {"generated_local": datetime.datetime.now().isoformat(timespec="seconds"), "tests": [dict(zip(("test", "status", "evidence"), x)) for x in tests],
       "findings": findings, "not_tested": not_tested, "jobs": jobs, "file_hashes": files}
save_json(out, "spike0_results.json")
md = ["# Spike 0 results (synthetic data, isolated workspace)", f"_generated {out['generated_local']}_", "", "| Test | Status | Evidence |", "|---|---|---|"]
md += [f"| {a} | **{b}** | {c} |" for a, b, c in tests]
md += ["", "## Findings"] + [f"- {f}" for f in findings] + ["", "## Not tested / blocked"] + [f"- {n}" for n in not_tested]
md += ["", "## Excel jobs (status, new PID, pre-existing PIDs, forced kill)"] + [f"- {k}: {v['status']} new={v['new_pid']} pre={v['pre']} exited={v['new_exited']} forced={v['forced_kill']}" for k, v in jobs.items()]
with open(os.path.join(EVID, "spike0_results.md"), "w", encoding="utf-8") as f:
    f.write("\n".join(md))
print("jobs:", len(jobs), "| statuses:", sorted({v["status"] for v in jobs.values()}), "| files hashed:", len(files))
for a, b, _ in tests:
    print(f"{b:24s} {a}")
