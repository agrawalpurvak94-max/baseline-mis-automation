"""Verifies the LIVE n8n executions of OPMIS-WF-0.1 / OPMIS-WF-0.2 against the expectations that were fixed BEFORE execution.
Inputs (all produced by the live procedure): pre/ (expected.json, oracle_wf01.json, oracle_wf02.json), live_sql_results.json (Collect-LiveRunResults.ps1) and,
optionally, executions.json (what the n8n API reported: id, workflowId, status, finished, mode, startedAt, stoppedAt per execution).
A workflow is reported PASS only if (a) SQL shows its step was executed with an n8n execution id for EVERY case that should have run it, (b) the SQL outcome equals the
hand-written expectation AND the oracle, and (c) executions.json (if given) contains a finished 'success' record for each of those execution ids.
Usage: python -I -B verify_live.py <live_dir> <out.json>"""
import json
import os
import sys
from decimal import Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "sqlharness"))
import wf01_compare   # noqa: E402
import wf02_compare   # noqa: E402


def rd(p):
    return json.load(open(p, encoding="utf-8-sig"))


def step(case, wf):
    return next((s for s in case["steps"] if s["workflow_code"] == wf), None)


def to_wf01(case):
    s = step(case, "WF-0.1")
    return {"result": {"status": s["status"], "proceed": bool(s["proceed"])}, "run_step": {"status": s["status"], "proceed": bool(s["proceed"])},
            "findings": case["wf01_findings"], "selection": case["selection"], "metrics": case["wf01_metrics"]}


def to_wf02(case):
    s1, s2 = step(case, "WF-0.1"), step(case, "WF-0.2")
    return {"wf01": {"status": s1["status"]}, "result": {"status": s2["status"], "proceed": bool(s2["proceed"])}, "run_step": {"status": s2["status"], "proceed": bool(s2["proceed"])},
            "findings": case["wf02_findings"], "metrics": case["wf02_metrics"], "enriched": case["enriched"], "enriched_pc": case["enriched_pc"]}


def main(d, out_path, only_cases=None, only_wfs=None, sql_file="live_sql_results.json"):
    pre = os.path.join(d, "pre")
    exp = rd(os.path.join(pre, "expected.json"))
    man = exp["expected_manual"]
    o1, o2 = rd(os.path.join(pre, "oracle_wf01.json")), rd(os.path.join(pre, "oracle_wf02.json"))
    live = rd(os.path.join(d, sql_file))
    for case in live["cases"].values():                  # PowerShell serialises a 0/1-row result as ""/{} instead of []/[{}]
        for k in ("steps", "wf01_findings", "wf01_metrics", "selection", "wf02_findings", "wf02_metrics", "enriched", "enriched_pc", "events"):
            v = case.get(k)
            case[k] = [v] if isinstance(v, dict) and v else ([x for x in v if isinstance(x, dict) and x] if isinstance(v, list) else [])
        if isinstance(case.get("run"), list):
            case["run"] = case["run"][0]
    runs = rd(os.path.join(d, "run", "runs.json"))["runs"]
    api = None
    wf_ids = None
    if os.path.exists(os.path.join(d, "executions.json")):
        api = rd(os.path.join(d, "executions.json"))
    elif os.path.isdir(os.path.join(d, "n8n")):                      # union of every phase file written by n8n_live.py run
        ex = {}
        for fn in sorted(os.listdir(os.path.join(d, "n8n"))):
            if fn.startswith("executions_") and fn.endswith(".json"):
                for e in rd(os.path.join(d, "n8n", fn))["executions"]:
                    ex[str(e["id"])] = e
        api = {"executions": list(ex.values())} if ex else None
        for fn in sorted(os.listdir(os.path.join(d, "n8n"))):
            if fn.startswith("executions_") and fn.endswith(".json"):
                wf_ids = rd(os.path.join(d, "n8n", fn)).get("workflow_ids") or wf_ids
    api_by_id = {str(e["id"]): e for e in api["executions"]} if api else {}
    res = {"wf01": {"cases": {}}, "wf02": {"cases": {}}}
    for wf, key in (("WF-0.1", "wf01"), ("WF-0.2", "wf02")):
        if only_wfs and wf not in only_wfs:
            continue
        expect_cases = [c for c, r in runs.items() if (r["workflow"] == "WF-0.1" and key == "wf01") or key == "wf01" or (r["workflow"] == "WF-0.2" and key == "wf02")]
        expect_cases = [c for c in expect_cases if not only_cases or c in only_cases]
        for cid in expect_cases:
            case = live["cases"][cid]
            checks = []
            s = step(case, wf)

            def chk(name, ok, detail=""):
                checks.append({"check": name, "ok": bool(ok), "detail": str(detail)})

            chk("a %s step row exists for the prepared run (the procedure was invoked)" % wf, s is not None)
            if s is None:
                res[key]["cases"][cid] = {"run_id": case["run_id"], "checks": checks, "pass": False}
                continue
            exec_id = s["n8n_execution_id"]
            chk("the step recorded the calling n8n execution id", exec_id not in (None, ""), exec_id)
            if api is not None:
                e = api_by_id.get(str(exec_id))
                chk("n8n reports an execution with that id", e is not None, exec_id)
                if wf_ids and e is not None:
                    want_id = next((v for n, v in wf_ids.items() if n.startswith("OPMIS-" + wf)), None)
                    chk("that execution belongs to the imported OPMIS-%s workflow in n8n" % wf, e.get("workflowId") == want_id, (e.get("workflowId"), want_id))
                chk("that n8n execution finished with status 'success' (the workflow itself did not error)", e is not None and e.get("finished") is True and e.get("status") == "success", e and (e.get("status"), e.get("finished")))
            else:
                chk("n8n execution record checked via the n8n API", False, "executions.json not available - the n8n side is UNVERIFIED")
            if key == "wf01":
                m = man[cid]["wf01"]
                cmp_ = wf01_compare.compare_case(cid, o1[cid], to_wf01(case))
                chk("SQL outcome equals the oracle (findings, counters, every aggregate row)", not cmp_, cmp_[:3])
                chk("status/proceed equal the hand-written expectation", (s["status"], bool(s["proceed"])) == (m["status"], m["proceed"]), (s["status"], s["proceed"]))
                blocking = [f for f in case["wf01_findings"] if f["severity"] == "BLOCKING"]
                if "blocking" in m:
                    chk("blocking finding count equals the expectation", len(blocking) == m["blocking"], len(blocking))
                if "blocking_rows" in m:
                    chk("blocking findings are at the expected rows", {f["code"]: f["row"] for f in blocking} == m["blocking_rows"], {f["code"]: f["row"] for f in blocking})
                if "amounts" in m:
                    got = {"%s|%s|%s" % (r["gl"], r["profit_centre"], r["source"]): "%.3f" % Decimal(r["amount"]) for r in case["selection"]}
                    chk("aggregated amounts equal the hand-calculated amounts", got == m["amounts"], got)
                if m["proceed"] is False:
                    chk("run state is FAILED_BUSINESS (not a silent success)", case["run"]["state"] == "FAILED_BUSINESS", case["run"]["state"])
            else:
                m = man[cid]["wf02"]
                s1 = step(case, "WF-0.1")
                chk("WF-0.1 ran first in n8n for the same run and PASSed", s1 is not None and s1["status"] == "PASS" and s1["n8n_execution_id"] not in (None, ""), s1 and s1["status"])
                cmp_ = wf02_compare.compare_case(cid, o2[cid], to_wf02(case))
                chk("SQL outcome equals the oracle (findings, counters, every enriched row and profit-centre cell)", not cmp_, cmp_[:3])
                chk("status/proceed equal the hand-written expectation", (s["status"], bool(s["proceed"])) == (m["status"], m["proceed"]), (s["status"], s["proceed"]))
                bl = [f for f in case["wf02_findings"] if f["severity"] == "BLOCKING"]
                chk("blocking finding count equals the expectation", len(bl) == m["blocking"], len(bl))
                if "blocking_codes" in m:
                    chk("blocking finding codes equal the expectation", sorted(f["code"] for f in bl) == sorted(m["blocking_codes"]), [f["code"] for f in bl])
                ac = {str(r["gl"]): "%.3f" % Decimal(r["ac"]) for r in case["enriched"] if r["nature"] == "PL"}
                chk("reconciliation differences (AC) equal the hand-calculated values", ac == m["ac"], ac)
                st = {str(r["gl"]): r["recon_status"] for r in case["enriched"]}
                if "failed_gl" in m:
                    chk("only the expected GL failed reconciliation", [g for g, v in st.items() if v == "FAIL"] == [str(m["failed_gl"])], st)
                if "accepted_exception_gl" in m or cid in ("LIVE-C", "LIVE-D"):
                    chk("the pending source-location exception (GL 7102100) was accepted", any(f["code"] == "WF0_SOURCE_LOCATION_EXCEPTION" and f["severity"] == "INFO" for f in case["wf02_findings"]))
                if m["proceed"] is False:
                    chk("release denied: step FAIL, proceed=0, run state FAILED_BUSINESS", s["status"] == "FAIL" and not s["proceed"] and case["run"]["state"] == "FAILED_BUSINESS", case["run"]["state"])
                else:
                    chk("released: step PASS, proceed=1, run state IN_PROGRESS (not COMPLETED: later workflows have not run)", s["status"] == "PASS" and s["proceed"] and case["run"]["state"] == "IN_PROGRESS", case["run"]["state"])
                chk("tolerance used = INR %s (ref.tolerance_policy)" % man[cid]["wf02"].get("tolerance_inr", "100"), next((Decimal(x["value"]) for x in case["wf02_metrics"] if x["metric"] == "tolerance_inr"), None) == Decimal("100"))
            res[key]["cases"][cid] = {"run_id": case["run_id"], "n8n_execution_id": exec_id, "checks": checks, "pass": all(c["ok"] for c in checks)}
    # isolation / lineage facts
    inv = live.get("inventory_access_of_mis_dev_app") or []
    inv = [inv] if isinstance(inv, dict) else [x for x in inv if isinstance(x, dict)]           # an empty result set serialises as {} / [] / ""
    res["isolation"] = {"mis_dev_app_has_database_access_to_MedreichInventoryDev": [bool(x["has_access"]) for x in inv] or "database not visible to the login",
                        "all_prepared_runs_distinct": len({r["run_id"] for r in runs.values()}) == len(runs)}
    ids = [c["n8n_execution_id"] for k in ("wf01", "wf02") for c in res[k]["cases"].values() if c.get("n8n_execution_id")]
    want01 = [c for c in runs if not only_cases or c in only_cases]
    want02 = [c for c in runs if runs[c]["workflow"] == "WF-0.2" and (not only_cases or c in only_cases)]
    for key, wfcode, want in (("wf01", "WF-0.1", want01), ("wf02", "WF-0.2", want02)):
        res[key]["expected_cases"] = want
        res[key]["verified"] = not only_wfs or wfcode in only_wfs
        res[key]["pass"] = bool(res[key]["verified"] and sorted(res[key]["cases"]) == sorted(want) and all(c["pass"] for c in res[key]["cases"].values()))
    res["execution_ids_seen"] = ids
    with open(out_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(res, fh, indent=1)
    print("WF-0.1 live%s:" % (" (cases %s)" % ",".join(res["wf01"]["expected_cases"]) if only_cases else ""), "PASS" if res["wf01"]["pass"] else ("NOT PASS" if res["wf01"]["verified"] else "not verified in this phase"),
          "| WF-0.2 live:", "PASS" if res["wf02"]["pass"] else ("NOT PASS" if res["wf02"]["verified"] else "not verified in this phase"))
    for k in ("wf01", "wf02"):
        for cid, c in res[k]["cases"].items():
            for x in c["checks"]:
                if not x["ok"]:
                    print("  [%s %s] FAILED: %s (%s)" % (k, cid, x["check"], x["detail"]))
    ok = [res[k]["pass"] for k in ("wf01", "wf02") if res[k]["verified"] and (res[k]["expected_cases"] or k == "wf01")]
    return 0 if ok and all(ok) else 1


if __name__ == "__main__":
    a = sys.argv
    sys.exit(main(a[1], a[2], set(a[3].split(",")) if len(a) > 3 and a[3] else None, set(a[4].split(",")) if len(a) > 4 and a[4] else None, a[5] if len(a) > 5 else "live_sql_results.json"))
