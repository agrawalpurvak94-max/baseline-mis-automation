"""Live, controlled test of the MIS Finance UI over real HTTP against the real services.

Starts tools/mis_tester_ui/app.py's Flask app on 127.0.0.1:<port> (no browser), then drives it exactly
as a browser would: multipart upload -> review page -> Run MIS -> status polling -> download. Every
stage transition the UI reports is recorded with its timestamp, and the final workbook is verified
independently of the UI three ways: SQL calc.wf6_result (+ calc.wf1_result.source_sha256 of the WF-1
child, proving WF-1 read exactly the prepared RAW TB), a File Service read-back, and the downloaded bytes.

Usage (from repo root):
  python -I -B tests/live_ui/mis_ui_live.py direct  --period 2026-07 --raw-tb <xlsx> --budget <xlsx> --out <dir>
  python -I -B tests/live_ui/mis_ui_live.py fullsap --period 2026-04 --fbl3n <xlsx> --ke5z <xlsx> --sap-tb <xlsx> --budget <xlsx> --out <dir>
  python -I -B tests/live_ui/mis_ui_live.py negative --out <dir>          # Test C cases that must never start a run
Evidence: <out>/ui_live_<mode>_<ts>.json (never overwritten).
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import sys
import threading
import time

import requests

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
UI = os.path.join(REPO, "tools", "mis_tester_ui")
sys.path.insert(0, UI)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def start_server(port):
    import app as ui_app
    import pipeline
    pipeline.recover_interrupted()
    t = threading.Thread(target=lambda: ui_app.app.run(host="127.0.0.1", port=port, debug=False, threaded=True,
                                                      use_reloader=False), daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            if requests.get(base + "/", timeout=2).status_code == 200:
                return base, pipeline
        except requests.RequestException:
            time.sleep(0.2)
    raise SystemExit("UI server did not start")


def submit(base, mode, period, files):
    y, m = period.split("-")
    r = requests.post(f"{base}/validate/{mode}", data={"year": y, "month": str(int(m))},
                      files={k: (os.path.basename(p), open(p, "rb").read()) for k, p in files.items()},
                      allow_redirects=False, timeout=600)
    assert r.status_code == 302, (r.status_code, r.text[:500])
    job_id = re.search(r"/review/([0-9a-f]{32})", r.headers["Location"]).group(1)
    review_html = requests.get(base + r.headers["Location"], timeout=60).text
    return job_id, review_html


def run_and_watch(base, job_id, timeout=2400):
    r = requests.post(f"{base}/run/{job_id}", data={"ack": "1"}, allow_redirects=False, timeout=120)
    if r.status_code != 302:
        return {"started": False, "http": r.status_code, "page_excerpt": re.sub(r"\s+", " ", r.text)[:1500]}, None
    seen, t0 = [], time.time()
    while time.time() - t0 < timeout:
        j = requests.get(f"{base}/api/job/{job_id}", timeout=30).json()
        snap = {k: (s["state"], s["detail"]) for k, s in j["stages"].items()}
        if not seen or seen[-1]["stages"] != snap:
            seen.append({"t": round(time.time() - t0, 1), "state": j["state"], "stages": snap})
            print(f"[{seen[-1]['t']:>7}s] {j['state']:<10} " + " | ".join(f"{k}:{v[0]}" for k, v in snap.items()), flush=True)
        if j["state"] not in ("running",):
            return {"started": True, "transitions": seen, "seconds": round(time.time() - t0, 1)}, j
        time.sleep(3)
    return {"started": True, "transitions": seen, "timeout": True}, None


def independent_checks(base, pipeline, job):
    out = {}
    res = job.get("result") or {}
    rid = (job.get("lineage") or {}).get("master_run_id")
    if rid:
        out["sql_master"] = pipeline.sql_rows(
            "SELECT run_id, reporting_period, status, chain_completed, failure_count, review_count, output_file, "
            "output_sha256, output_published, business_validated FROM calc.wf6_result WHERE run_id = ?", (rid,))
        out["sql_children"] = pipeline.sql_rows(
            "SELECT c.workflow_code, c.child_run_id, c.raw_status, c.verdict, r.parent_run_id FROM calc.wf6_child_run c "
            "JOIN run.run r ON r.run_id = c.child_run_id WHERE c.run_id = ? ORDER BY c.sequence_no", (rid,))
        wf1 = next((c["child_run_id"] for c in out["sql_children"] if c["workflow_code"] == "WF-1"), None)
        if wf1:
            row = pipeline.sql_rows("SELECT status, source_sha256 FROM calc.wf1_result WHERE run_id = ?", (wf1,))
            out["sql_wf1"] = row
            p = job.get("prepared_input") or {}
            out["wf1_read_exactly_the_prepared_raw_tb"] = bool(row) and str(row[0].get("source_sha256", "")).lower() == p.get("sha256")
    if res.get("output_file"):
        st, content = pipeline.fas_get("output", res["output_file"])
        out["file_service_readback"] = {"http": st, "sha256": sha(content) if st == 200 else None}
        d = requests.get(f"{base}/download/{job['job_id']}", timeout=120)
        out["ui_download"] = {"http": d.status_code, "sha256": sha(d.content) if d.status_code == 200 else None,
                              "bytes": len(d.content)}
        sql_sha = (out.get("sql_master") or [{}])[0].get("output_sha256")
        out["three_way_hash_match"] = (sql_sha is not None and out["ui_download"]["sha256"] == str(sql_sha).lower()
                                       == out["file_service_readback"]["sha256"])
        try:
            import openpyxl
            import io
            out["final_sheets"] = openpyxl.load_workbook(io.BytesIO(d.content), read_only=True).sheetnames
        except Exception as e:  # noqa: BLE001
            out["final_sheets"] = f"unreadable: {e}"
    return out


def write(out_dir, name, payload):
    os.makedirs(out_dir, exist_ok=True)
    p = os.path.join(out_dir, name)
    if os.path.exists(p):
        raise SystemExit("evidence exists (never overwritten): " + p)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=1, default=str)
    print("evidence ->", p)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["direct", "fullsap", "negative"])
    ap.add_argument("--period")
    ap.add_argument("--raw-tb")
    ap.add_argument("--fbl3n")
    ap.add_argument("--ke5z")
    ap.add_argument("--sap-tb")
    ap.add_argument("--budget")
    ap.add_argument("--out", required=True)
    ap.add_argument("--port", type=int, default=5152)
    a = ap.parse_args()
    base, pipeline = start_server(a.port)
    ts = datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    ev = {"mode": a.mode, "started": ts, "base": base}

    if a.mode == "negative":
        cases = []
        def case(name, mode, files, period="2026-07"):
            job_id, html = submit(base, mode, period, files)
            j = requests.get(f"{base}/api/job/{job_id}", timeout=30).json()
            run = requests.post(f"{base}/run/{job_id}", data={"ack": "1"}, allow_redirects=False, timeout=60)
            cases.append({"case": name, "job_id": job_id, "state": j["state"], "errors": j["validation"]["errors"],
                          "run_attempt_http": run.status_code, "run_started": run.status_code == 302})
            print(name, "->", j["state"], j["validation"]["errors"][:2], "| run attempt HTTP", run.status_code)
        inp = r"C:\Medreich-Replica\files\MedreichMIS\Input"
        case("C1 missing Budget (Direct)", "direct", {"raw_tb_file": os.path.join(inp, "July Raw TB.xlsx")})
        case("C2 wrong file kind: FBL3N slot holds a RAW TB", "fullsap",
             {"fbl3n_file": os.path.join(inp, "July Raw TB.xlsx"), "ke5z_file": os.path.join(inp, "MIS_KE5Z_2026-08.xlsx"),
              "sap_tb_file": os.path.join(inp, "MIS_RAWTB_2026-08.xlsx"), "budget_file": a.budget})
        case("C3 same file in two slots", "direct", {"raw_tb_file": os.path.join(inp, "July Raw TB.xlsx"),
                                                     "budget_file": os.path.join(inp, "July Raw TB.xlsx")})
        case("C4 SAP set differs from the one already registered for 2026-08", "fullsap",
             {"fbl3n_file": os.path.join(inp, "MIS_FBL3N_2026-08.xlsx"), "ke5z_file": os.path.join(inp, "MIS_KE5Z_2026-08.xlsx"),
              "sap_tb_file": os.path.join(inp, "April RAW TB.xlsx"), "budget_file": a.budget}, period="2026-08")
        ev["cases"] = cases
        ev["no_run_started"] = not any(c["run_started"] for c in cases)
        write(a.out, f"ui_live_negative_{ts}.json", ev)
        return 0

    files = ({"raw_tb_file": a.raw_tb, "budget_file": a.budget} if a.mode == "direct" else
             {"fbl3n_file": a.fbl3n, "ke5z_file": a.ke5z, "sap_tb_file": a.sap_tb, "budget_file": a.budget})
    ev["inputs"] = {k: {"path": p, "sha256": sha(open(p, "rb").read())} for k, p in files.items()}
    job_id, html = submit(base, a.mode, a.period, files)
    j = requests.get(f"{base}/api/job/{job_id}", timeout=30).json()
    ev["job_id"], ev["validation"] = job_id, j["validation"]
    print("validation:", j["state"], "| errors:", j["validation"]["errors"], "| warnings:", j["validation"]["warnings"])
    if j["state"] != "ready":
        write(a.out, f"ui_live_{a.mode}_{ts}.json", ev)
        return 1
    # duplicate-click protection, live: a second POST of the same job must not start a second run
    watch, job = run_and_watch(base, job_id)
    second = requests.post(f"{base}/run/{job_id}", data={"ack": "1"}, allow_redirects=False, timeout=60)
    ev["second_click_after_finish"] = {"http": second.status_code, "location": second.headers.get("Location")}
    ev["watch"], ev["job"] = watch, job
    if job:
        status_html = requests.get(f"{base}/status/{job_id}", timeout=30).text
        ev["status_page_says"] = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", status_html))[:1500]
        ev["independent"] = independent_checks(base, pipeline, job)
        print("final state:", job["state"], "| independent:", json.dumps(
            {k: v for k, v in ev["independent"].items() if k in ("three_way_hash_match", "wf1_read_exactly_the_prepared_raw_tb", "final_sheets")}))
    write(a.out, f"ui_live_{a.mode}_{ts}.json", ev)
    return 0


if __name__ == "__main__":
    sys.exit(main())
