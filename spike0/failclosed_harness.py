"""R8 -- fail-closed harness (pure Python, synthetic). Covers: control-data faults, malformed Excel job results, failed audit-registry write,
stale pivot manifests; plus a contrast run of the EXISTING WF-6 oracle (read in place, bytecode disabled) on the same empty/partial inputs.
All writes go to test-output/evidence/spike0/ (new files only; nothing is deleted)."""
import sys, os, json, copy, stat, importlib.util, datetime
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tests"))
from parent_layout import GOOGLE_ROOT as _GOOGLE_ROOT      # where the parent keeps the Google MIS project (layout-tolerant, read-only)
import result_guard as rg
from spike0_common import *

OUTD = os.path.join(EVID, "failclosed")
GT = os.path.join(OUTD, "guard_tests")
os.makedirs(GT, exist_ok=True)

EXPECTED = {"children": ["WF-1", "WF-2", "WF-3", "WF-4", "WF-5"],
            "client_tabs": ["PL INR ", "Mapping ", "PL ", "BS ", "Current month PL", "Plant wise P&L", "Plant wise", "Plant wise income and exp pivot"],
            "pivots": ["PT_Mapping_Func", "PT_Mapping_TBL", "PT_Plant_Units"], "tolerance_inr": 100}
RUN = "MED-MIS-20261022-120000-abc123"


class RegistryWriteFailed(Exception):
    pass


def healthy_controls():
    return {"run_id": RUN,
            "children": [{"workflow": w, "run_id": RUN, "status": "PASS", "tolerance_inr": 100} for w in EXPECTED["children"]],
            "sheets": [{"name": t, "scanned": True, "error_token_count": 0, "rows": 10} for t in EXPECTED["client_tabs"]],
            "pivots": [{"name": n, "cache_records": 299, "source_rows": 299, "refreshed_after_data": True, "grand_total_diff_inr": 0.0} for n in EXPECTED["pivots"]],
            "scan_list": list(EXPECTED["client_tabs"])}


def completeness(name, data, expected_names, key="name"):
    if data is None or (isinstance(data, list) and len(data) == 0):
        return "MISSING", [f"{name}: no data returned"]
    if not isinstance(data, list) or not all(isinstance(x, dict) for x in data):
        return "MALFORMED", [f"{name}: not a list of records"]
    names = [x.get(key) for x in data]
    if any(n in (None, "") for n in names):
        return "MALFORMED", [f"{name}: record without {key}"]
    miss = [n for n in expected_names if n not in names]
    extra = [n for n in names if n not in expected_names]
    if miss or extra or len(set(names)) != len(names):
        return "INCOMPLETE", [f"{name}: missing={miss} extra={extra}"]
    return "COMPLETE", []


def evaluate(ctl):
    """tri-state; comparisons are executed ONLY when every required dataset is COMPLETE"""
    out = {"datasets": {}, "findings": [], "run_id_compared": False}
    ds = {"children": completeness("children", ctl.get("children"), EXPECTED["children"], "workflow"),
          "sheets": completeness("sheets", ctl.get("sheets"), EXPECTED["client_tabs"]),
          "pivots": completeness("pivots", ctl.get("pivots"), EXPECTED["pivots"])}
    for k, (state, why) in ds.items():
        out["datasets"][k] = state; out["findings"] += [f"OPMIS_CONTROL_DATA_{state}: {w}" for w in why]
    sl = ctl.get("scan_list")
    if sl is None or sorted(sl) != sorted(EXPECTED["client_tabs"]):
        out["findings"].append(f"OPMIS_SCAN_LIST_NE_CONTRACT: {sl}")
    if not all(s == "COMPLETE" for s in out["datasets"].values()):
        out["status"] = "FAIL"; out["reason"] = "required control data not COMPLETE (comparisons not executed)"; return out
    out["run_id_compared"] = True                                    # only now
    if any((not c.get("run_id")) or c["run_id"] != ctl.get("run_id") for c in ctl["children"]):
        out["findings"].append("RUN_ID_MISMATCH")
    if any(c.get("tolerance_inr") != EXPECTED["tolerance_inr"] for c in ctl["children"]):
        out["findings"].append("TOLERANCE_NE_100_INR")
    for s in ctl["sheets"]:
        if s.get("scanned") is not True:
            out["findings"].append(f"SHEET_NOT_SCANNED:{s['name']}")
        if s.get("error_token_count", 1) != 0:
            out["findings"].append(f"ERROR_TOKENS:{s['name']}")
    for p in ctl["pivots"]:
        if p.get("cache_records") != p.get("source_rows"):
            out["findings"].append(f"PIVOT_STALE_RECORDS:{p['name']}")
        if p.get("refreshed_after_data") is not True:
            out["findings"].append(f"PIVOT_STALE_TIME:{p['name']}")
        if not isinstance(p.get("grand_total_diff_inr"), (int, float)) or abs(p["grand_total_diff_inr"]) > 100:
            out["findings"].append(f"PIVOT_TOTAL_DIFF_GT_100:{p['name']}")
    out["status"] = "FAIL" if out["findings"] else "PASS"
    return out


def append_registry(path, row):
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    except Exception as e:
        raise RegistryWriteFailed(f"{type(e).__name__}: {e}")


def run_with_registry(ctl, reg_path):
    ev = evaluate(ctl)
    published = False
    if ev["status"] == "PASS":
        try:
            append_registry(reg_path, {"run_id": ctl.get("run_id"), "status": "PASS"})
            published = True
        except RegistryWriteFailed as e:
            ev["status"] = "FAIL"; ev["findings"].append(f"OPMIS_REGISTRY_WRITE_FAILED: {e}")
    return ev, published


def cases():
    H = healthy_controls
    c = []
    def mk(name, fn, expect_code):
        x = H(); fn(x); c.append((name, x, expect_code))
    mk("F01 child result missing (4 of 5)", lambda x: x["children"].pop(), "OPMIS_CONTROL_DATA_INCOMPLETE")
    mk("F02 sheet manifest returns ONE sheet instead of 8 (multi-range defect pattern)", lambda x: x.update(sheets=x["sheets"][:1]), "OPMIS_CONTROL_DATA_INCOMPLETE")
    mk("F03 empty control data (sheet manifest [])", lambda x: x.update(sheets=[]), "OPMIS_CONTROL_DATA_MISSING")
    mk("F04 control data absent (None)", lambda x: x.update(pivots=None), "OPMIS_CONTROL_DATA_MISSING")
    mk("F05 malformed record (child without run_id key name)", lambda x: x["children"][0].pop("workflow"), "OPMIS_CONTROL_DATA_MALFORMED")
    mk("F06 missing tab (client tab absent from manifest)", lambda x: x["sheets"].pop(3), "OPMIS_CONTROL_DATA_INCOMPLETE")
    mk("F07 tab present but not scanned", lambda x: x["sheets"][2].update(scanned=False), "SHEET_NOT_SCANNED")
    mk("F08 scan list omits a client tab", lambda x: x["scan_list"].pop(), "OPMIS_SCAN_LIST_NE_CONTRACT")
    mk("F09 error tokens in a client tab", lambda x: x["sheets"][4].update(error_token_count=3), "ERROR_TOKENS")
    mk("F10 run_id mismatch (all data complete)", lambda x: x["children"][2].update(run_id="MED-MIS-X"), "RUN_ID_MISMATCH")
    mk("F11 child run_id NULL", lambda x: x["children"][1].update(run_id=None), "RUN_ID_MISMATCH")
    mk("F12 tolerance != 100 INR (0.01 lakh = 1000 INR)", lambda x: x["children"][3].update(tolerance_inr=1000), "TOLERANCE_NE_100_INR")
    mk("F13 stale pivot: cache records != source rows", lambda x: x["pivots"][0].update(cache_records=298), "PIVOT_STALE_RECORDS")
    mk("F14 stale pivot: cache older than data write", lambda x: x["pivots"][1].update(refreshed_after_data=False), "PIVOT_STALE_TIME")
    mk("F15 pivot total differs by 150 INR", lambda x: x["pivots"][2].update(grand_total_diff_inr=150.0), "PIVOT_TOTAL_DIFF_GT_100")
    mk("F16 pivot total differs by exactly 100.0 INR (boundary: must PASS)", lambda x: x["pivots"][2].update(grand_total_diff_inr=100.0), None)
    mk("F17 pivot missing from manifest", lambda x: x["pivots"].pop(), "OPMIS_CONTROL_DATA_INCOMPLETE")
    return c


def guard_tests():
    """malformed / stale / inconsistent Excel job RESULTS must be rejected by result_guard"""
    base, g0 = rg.load_result("j11_V0r_full")
    res = []
    def rec(name, ok_expected_fail, g):
        res.append({"case": name, "rejected": (not g.ok), "expected_rejected": ok_expected_fail, "pass": (not g.ok) == ok_expected_fail, "failed_checks": [f["check"] for f in g.failed()][:4]})
    KEYS = ["Mapping !A1:J32", "Plant wise income and exp pivot!A1:P27", "PL INR !B5:C44", "Current month PL!A1:K12", "Current month PL!F6:K304", "PL !A5:F27", "BS !A4:K14", "Plant wise!A1:D12", "Plant wise P&L!A1:C9"]
    def run(name, mutate, expect_reject=True, **kw):
        j = copy.deepcopy(base); mutate(j)
        g = rg.Guard(); g.check("loaded", True)
        rg.validate("j11_V0r_full", j, g, input_name="j11_V0r_full.xlsx", expect="OK", require_refresh=True, passes=2, require_dump_keys=KEYS, **kw)
        rec(name, expect_reject, g)
    run("G00 POSITIVE CONTROL: unmodified j11 result", lambda j: None, expect_reject=False)
    run("G01 status FAILED_EXCEL while OK expected", lambda j: j.update(status="FAILED_EXCEL"))
    run("G02 new Excel PID equals a pre-existing PID", lambda j: j.update(preexisting_excel_pids=[j["new_excel_pid"]]))
    run("G03 pre-existing Excel no longer alive afterwards", lambda j: j.update(preexisting_excel_pids=[4242], preexisting_pids_still_alive=[]))
    run("G04 new Excel process did not exit", lambda j: j.update(new_pid_exited=False))
    run("G05 Excel had to be force-killed", lambda j: j.update(new_pid_force_killed=True))
    run("G06 refresh dates did not advance", lambda j: [p.update(cache_refresh_date=j["steps"]["pivots_before"][0]["cache_refresh_date"]) for p in j["steps"]["pivots_after"]])
    run("G07 refresh_passes evidence removed", lambda j: j["steps"].pop("refresh_passes"))
    run("G08 required dump range missing", lambda j: j["steps"]["dump"].pop("PL INR !B5:C44"))
    run("G09 required dump range empty", lambda j: j["steps"]["dump"].update({"PL INR !B5:C44": []}))
    run("G10 pivots_after empty", lambda j: j["steps"].update(pivots_after=[]))
    run("G11 out_copy path outside workspace", lambda j: j.update(out_copy=r"C:\Windows\System32\drivers\etc\hosts"))
    run("G12 out_copy missing file", lambda j: j.update(out_copy=os.path.join(ROOT, "jobs", "out", "does_not_exist.xlsx")))
    run("G13 out_copy not recorded", lambda j: j.pop("out_copy"))
    run("G14 finished before started", lambda j: j.update(finished_utc="2000-01-01T00:00:00Z"))
    run("G15 wrong refresh pass count", lambda j: j["steps"].update(refresh_passes=j["steps"]["refresh_passes"][:1]))
    # file-level cases (written as NEW files in the guard_tests dir)
    def file_case(name, content, job, mtime_offset=None):
        p = os.path.join(GT, f"{job}.result.json")
        if not os.path.exists(p):
            with open(p, "wb") as f:
                f.write(content)
        j, g = rg.load_result(job, out_dir=GT)
        rec(name, True, g)
    file_case("G20 empty result file", b"", "gt_empty")
    file_case("G21 truncated JSON", json.dumps(base).encode()[:5000], "gt_trunc")
    file_case("G22 JSON array instead of object", b"[1,2,3]", "gt_array")
    file_case("G23 wrong job name inside file", json.dumps({**{"job": "someone_else"}, "status": "OK"}).encode(), "gt_wrongjob")
    j, g = rg.load_result("gt_does_not_exist", out_dir=GT); rec("G24 result file missing", True, g)
    j, g = rg.load_result("x", out_dir=r"C:\Windows\Temp"); rec("G25 result directory outside workspace", True, g)
    return res


def oracle_contrast():
    spec = importlib.util.spec_from_file_location("wf6_logic_inplace", os.path.join(_GOOGLE_ROOT, "phase1", "wf6_logic.py"))
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)                    # read-only import; bytecode disabled
    cfg = mod.load_config(os.path.join(_GOOGLE_ROOT, "config", "wf6-config.json"))
    out = {}
    out["scan_error_tokens(cfg, {})  [no tab data at all]"] = {"hits": len(mod.scan_error_tokens(cfg, {})), "meaning": "returns no hits => 'no errors' although nothing was scanned"}
    out["scan_error_tokens(cfg, {one non-client tab with #REF!})"] = {"hits": len(mod.scan_error_tokens(cfg, {"TB Current month": [["#NAME?"]]})), "meaning": "non-client tabs are ignored"}
    out["tolerance_consistency(cfg, {})"] = mod.tolerance_consistency(cfg, {})
    out["run_id_consistency(minted, {})"] = mod.run_id_consistency(RUN, {})
    out["output_spreadsheet_consistency(id, {})"] = mod.output_spreadsheet_consistency("sheet-id", {})
    kids = [{"workflow": w, "verdict": "PASS", "raw_status": "PASS"} for w in EXPECTED["children"]]
    controls = {"run_id_consistency": {"ok": True}, "output_spreadsheet_consistency": {"ok": True}, "tolerance_consistency": {"ok": True},
                "run_config_valid": True, "override_validation_ok": True}                    # NOTE: no expected_tabs, no title_resolved, no client_output_error_tokens
    fin = mod.decide_final_status(cfg, children=kids, controls=controls, review_registry=[])
    out["decide_final_status(controls WITHOUT expected_tabs/title/error-scan keys)"] = {"status": fin["status"], "failures": fin["failures"], "meaning": "not FAIL although three controls never ran"}
    return out


def main():
    results = {"control_cases": [], "guard_tests": None, "registry_failure_tests": [], "oracle_contrast": None}
    reg = os.path.join(OUTD, "registry_positive.jsonl")
    # positive control
    ev, pub = run_with_registry(healthy_controls(), reg)
    results["positive_control"] = {"status": ev["status"], "published": pub, "run_id_compared": ev["run_id_compared"], "pass": ev["status"] == "PASS" and pub}
    ok_all = results["positive_control"]["pass"]
    for name, ctl, code in cases():
        ev = evaluate(ctl)
        if code is None:
            good = ev["status"] == "PASS"
        else:
            good = ev["status"] == "FAIL" and any(f.startswith(code) for f in ev["findings"])
            if "INCOMPLETE" in (code or "") or "MISSING" in (code or "") or "MALFORMED" in (code or ""):
                good = good and ev["run_id_compared"] is False         # run ids must NOT be compared on incomplete data
        results["control_cases"].append({"case": name, "status": ev["status"], "run_id_compared": ev["run_id_compared"], "findings": ev["findings"][:3], "pass": good})
        ok_all &= good
    # failed audit write: (a) read-only registry file, (b) registry directory missing
    ro = os.path.join(OUTD, "registry_readonly.jsonl")
    if not os.path.exists(ro):
        open(ro, "w").close()
    os.chmod(ro, stat.S_IREAD)
    ev, pub = run_with_registry(healthy_controls(), ro)
    results["registry_failure_tests"].append({"case": "F20 audit registry write fails (read-only file)", "status": ev["status"], "published": pub, "findings": ev["findings"][-1:], "pass": ev["status"] == "FAIL" and not pub and any("REGISTRY_WRITE_FAILED" in f for f in ev["findings"])})
    os.chmod(ro, stat.S_IREAD | stat.S_IWRITE)                  # restore (no deletion)
    ev, pub = run_with_registry(healthy_controls(), os.path.join(OUTD, "no_such_dir", "registry.jsonl"))
    results["registry_failure_tests"].append({"case": "F21 audit registry location missing", "status": ev["status"], "published": pub, "findings": ev["findings"][-1:], "pass": ev["status"] == "FAIL" and not pub})
    ok_all &= all(t["pass"] for t in results["registry_failure_tests"])
    results["guard_tests"] = guard_tests()
    ok_all &= all(t["pass"] for t in results["guard_tests"])
    try:
        results["oracle_contrast"] = oracle_contrast()
    except Exception as e:
        results["oracle_contrast"] = {"error": f"{type(e).__name__}: {e}"}
    results["PASS"] = bool(ok_all)
    p = save_json(results, "R8_failclosed_results.json")
    n = lambda lst: f"{sum(1 for x in lst if x['pass'])}/{len(lst)}"
    print("positive control:", results["positive_control"]["pass"])
    print("control-data fault cases passed:", n(results["control_cases"]))
    print("registry failure cases passed :", n(results["registry_failure_tests"]))
    print("result-guard cases passed     :", n(results["guard_tests"]))
    for t in results["control_cases"] + results["registry_failure_tests"] + results["guard_tests"]:
        if not t["pass"]:
            print("  NOT AS EXPECTED:", t)
    print("oracle contrast:", json.dumps(results["oracle_contrast"], default=str)[:900])
    print("OVERALL:", results["PASS"], "->", p)


if __name__ == "__main__":
    main()
