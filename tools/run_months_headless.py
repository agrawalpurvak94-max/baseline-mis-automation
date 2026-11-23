"""Supersede the current reports of the given periods (soft, append-only, reason recorded) and re-run each month, in order, through the Finance UI's own
pipeline (new_job -> attach_manual -> validate_direct -> _run) -- the same path the web form uses, so SQL, n8n, the File Service and the Workbook
Builder are all exercised for real. Earlier months must run first: a month's PL/BS history is the earlier months' stored runs.

usage:  set MIS_TRIAL_INPUT_DIR to the folder with the months' RAW TBs, 'Budget 26 -27.xlsx' and the 'Manual Entries YYYY-MM (from client workbook).xlsx' files
        python -I tools/run_months_headless.py 2026-04 2026-05 ... [--no-supersede] [--supersede-only] [--no-manual]
Nothing is deleted; superseded reports and every input file are retained."""
import glob
import json
import os
import re
import sys
import time

UI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "mis_tester_ui")
sys.path.insert(0, UI)
sys.path.insert(0, os.path.dirname(UI))
os.chdir(UI)
import pipeline as P  # noqa: E402
import run_lifecycle as L  # noqa: E402

RAW = {4: "April RAW TB.xlsx", 5: "May Raw TB.xlsx", 6: "June Raw TB.xlsx", 7: "July Raw TB.xlsx", 8: "August RAW TB.xlsx", 9: "Sep Raw TB.xlsx"}
REASON = ("Superseded 2026-11-23 to re-run with the client-feedback fixes: dormant units in Manufacturing, Sales Promotion all-SGNA, "
          "PL INR AT101 checkpoint, C12 Budget link, Budget tab formatted like the upload, BS PL Format visible months.")


def supersede_current(period: str) -> None:
    blocked = P.period_block(period)
    if not blocked:
        print(f"{period}: no current report - nothing to supersede")
        return
    m = re.search(r"MED-MIS-\d{8}-\d{6}-[0-9a-f]{6}", blocked)
    if not m:
        raise SystemExit(f"{period}: cannot tell which run blocks it: {blocked}")
    target = None
    for jp in glob.glob(os.path.join(UI, "results", "*", "job.json")):
        try:
            j = json.load(open(jp, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if (j.get("lineage") or {}).get("master_run_id") == m.group(0):
            target = j["job_id"]
            break
    if not target:
        # a report produced by an earlier harness run (no UI submission record): record the same append-only supersession directly, under a
        # deterministic 32-hex id derived from the master run id, with the master and every child run linked to it in SQL.
        import hashlib
        master = m.group(0)
        who, basis = P.actor()
        kids = P.sql_rows("SELECT run_id FROM run.run WHERE parent_run_id = ?", (master,))
        runs = [{"run_id": master, "role": "MASTER"}] + [{"run_id": k["run_id"], "role": "CHILD"} for k in kids]
        jid = hashlib.md5(master.encode()).hexdigest()
        rows = P.sql_call(
            "EXEC mis.usp_run_supersede @job_id = ?, @reporting_period = ?, @action = ?, @reason = ?, @actor = ?, @identity_basis = ?, "
            "@job_state = ?, @mode = ?, @master_run_id = ?, @n8n_check = ?, @run_ids = ?",
            (jid, period, "SUPERSEDED", REASON + " (earlier harness run, no UI submission record)", who, basis, "review", "direct", master,
             "legacy harness run - no n8n check", json.dumps(runs)))
        print(f"{period}: superseded legacy master {master} with {len(kids)} child run(s), supersession_id={rows[0]['supersession_id']}")
        return
    rec = L.supersede(target, "SUPERSEDED", REASON, True)
    print(f"{period}: superseded job {target[:8]} (master {m.group(0)}), supersession_id={rec['supersession_id']}")


def run_month(period: str, use_manual: bool) -> dict:
    y, m = int(period[:4]), int(period[5:7])
    tm = os.environ["MIS_TRIAL_INPUT_DIR"]
    raw = (RAW[m], open(os.path.join(tm, RAW[m]), "rb").read())
    bud = ("Budget 26 -27.xlsx", open(os.path.join(tm, "Budget 26 -27.xlsx"), "rb").read())
    job = P.new_job("direct", y, m, "")
    mf = os.path.join(tm, f"Manual Entries {period} (from client workbook).xlsx")
    if use_manual and os.path.exists(mf):
        P.attach_manual(job, os.path.basename(mf), open(mf, "rb").read())
    P.validate_direct(job, raw, bud)
    job = P.load_job(job["job_id"])
    print(f"{period}: job {job['job_id'][:8]} state={job['state']}")
    if job["state"] != "ready":
        print(json.dumps(job["validation"], indent=1)[:3000])
        raise SystemExit(f"{period}: validation did not pass")
    for w in job["validation"].get("warnings", [])[:6]:
        print("   warning:", str(w)[:200])
    P._ACTIVE["job_id"] = job["job_id"]
    t = time.time()
    P._run(job["job_id"])
    job = P.load_job(job["job_id"])
    r = job.get("result") or {}
    print(f"{period}: {'OK' if job['state'] in ('completed', 'review') else 'FAILED'} job state={job['state']} ({time.time() - t:.0f}s) "
          f"status={r.get('status')} chain_completed={r.get('chain_completed')} failure_count={r.get('failure_count')} "
          f"output={r.get('output_file')}")
    if job["state"] == "failed":
        print("   error:", str(job.get("error"))[:1500])
    return job


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = {a for a in sys.argv[1:] if a.startswith("--")}
    if not os.environ.get("MIS_TRIAL_INPUT_DIR"):
        sys.exit("Set MIS_TRIAL_INPUT_DIR.")
    if "--no-supersede" not in flags:
        for p in args:
            supersede_current(p)
    if "--supersede-only" in flags:
        sys.exit(0)
    for p in args:
        j = run_month(p, "--no-manual" not in flags)
        if j["state"] not in ("completed", "review"):
            sys.exit(f"stopping: {p} did not complete")
