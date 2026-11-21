"""Production end-to-end live test driver, one real historical month at a time, through the SAME
MIS-WF-6 Master Orchestrator used for every other live run in this project.

Why this exists: the project's three live drivers (mis_wf4_live.py / mis_wf5_live.py /
mis_wf6_live.py) already each accept --period/--file-name/--raw-tb-sheet/--require-budget, but
every documented live run before 2026-11-05 either used the single original 2026-07 POC sample or
ran one phase at a time by hand. This script wires those same drivers together for a REAL,
owner-supplied historical month end to end -- WF-4 standalone (to produce a FRESH validated
output artifact for that exact month), a filesystem-level hand-off copy of that artifact into the
Input zone under a versioned name (the established WF-4->WF-5 pattern, CLAUDE.md Sec.5.5 --
never overwriting a prior hand-off file, per the no-deletion/no-overwrite policy), then the full
WF-6 orchestration (WF-1..WF-5 + Finalize) for the same month -- and independently verifies the
published final workbook three ways (SQL calc.wf6_result, the n8n HTTP response, a separate File
Service GET) before declaring success, exactly as every other live verification in this project
does. Never trusts a single channel's word for "it worked".

Usage: python -I -B run_five_month_e2e_live.py <PERIOD_TAG> <YYYY-MM> <raw_tb_file_name> <out_dir>
                                               [<raw_tb_sheet> [<require_budget 0|1>]]
  PERIOD_TAG      short tag used only in this script's own file names, e.g. APR2026
  YYYY-MM         reporting_period passed to every child, e.g. 2026-04
  raw_tb_file_name  RAW TB file already served under File Service Input/, e.g.
                    MIS_RAWTB_APR2026_BUDGET.xlsx
  out_dir         where this run's own JSON evidence is written (never overwritten)
  raw_tb_sheet    OPTIONAL (additive 2026-11-14, UI dual-mode task): the RAW TB worksheet name;
                  omitted = "RAW TBL", the exact prior behaviour
  require_budget  OPTIONAL (same): "1" when the file carries a validated 'Budget 26-27' sheet;
                  omitted = "0", the exact prior behaviour

Requires N8N_API_KEY in the environment (never read or printed by this script directly from the
secrets file -- the caller is expected to export it, same convention as every other live driver
invocation in this project).
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import ssl
import subprocess
import sys
import urllib.error
import urllib.request

REPO = r"C:\Medreich-Replica\Medreich-MIS-Dev\repo"
SQL_CONN_FILE = os.path.join(REPO, "secrets", "mis_dev_app.connection.txt")
FAS_KEY_FILE = r"C:\Medreich-Replica\secrets\mis_fas_api_key.txt"
FAS_CERT = r"C:\Medreich-Replica\certs\file-service.crt"
FAS_BASE = "https://127.0.0.1:18443"
INPUT_DIR = r"C:\Medreich-Replica\files\MedreichMIS\Input"
RAW_TB_SHEET = "RAW TBL"


def _sql_fields():
    fields = {}
    with open(SQL_CONN_FILE, "r", encoding="utf-8") as f:
        for line in f:
            s = line.rstrip("\n")
            if not s.strip() or s.strip().startswith("#"):
                continue
            m = re.match(r"^([A-Za-z_ ]+?)\s*[:=]\s*(.*)$", s)
            if m:
                fields[m.group(1).strip().lower()] = m.group(2).strip()
    return fields


def sql_query(sql, params=()):
    import pyodbc
    f = _sql_fields()
    conn_str = (
        "DRIVER={ODBC Driver 18 for SQL Server};"
        f"SERVER={f.get('server')};DATABASE={f.get('database', 'MedreichMIS_Dev')};"
        f"UID={f.get('login') or f.get('user')};PWD={f.get('password')};"
        "TrustServerCertificate=yes;Encrypt=yes;"
    )
    conn = pyodbc.connect(conn_str)
    cur = conn.cursor()
    cur.execute(sql, params)
    cols = [d[0] for d in cur.description]
    row = cur.fetchone()
    conn.close()
    return dict(zip(cols, row)) if row else None


def fas_get(zone, name):
    with open(FAS_KEY_FILE, "r", encoding="utf-8") as f:
        key = f.read().strip()
    ctx = ssl.create_default_context(cafile=FAS_CERT)
    req = urllib.request.Request(f"{FAS_BASE}/files/{zone}/{name}", headers={"X-API-Key": key})
    try:
        resp = urllib.request.urlopen(req, context=ctx, timeout=60)
        return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def run_driver(script, args):
    cmd = [sys.executable, "-I", "-B", os.path.join(REPO, "tests", "live_n8n", script)] + args
    print(">>>", " ".join(cmd))
    proc = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=1500)
    print(proc.stdout[-4000:])
    if proc.returncode != 0:
        print(proc.stderr[-4000:], file=sys.stderr)
        raise SystemExit(f"{script} failed, exit {proc.returncode}")
    return proc.stdout


def main():
    tag, period, raw_tb_file, out_dir = sys.argv[1:5]
    raw_tb_sheet = sys.argv[5] if len(sys.argv) > 5 else RAW_TB_SHEET
    require_budget = sys.argv[6] if len(sys.argv) > 6 else "0"
    if require_budget not in ("0", "1"):
        raise SystemExit(f"require_budget must be 0 or 1, got {require_budget!r}")
    os.makedirs(out_dir, exist_ok=True)

    # ---- Step 0 (2026-11-21): one active run / one current report per reporting period. Checked BEFORE the WF-4 pre-run, because a WF-4 run
    # that passes becomes the month's history source even if the WF-6 master is then refused. mis.usp_wf6_open enforces the same rule again.
    guard = sql_query("SELECT mis.fn_period_run_block(?, NULL) AS b", (period,))
    if guard and guard["b"]:
        raise SystemExit("period guard: " + guard["b"])

    # ---- Step 1: WF-4 standalone live, to get a FRESH validated output for this exact month ----
    # --require-budget 0: the real monthly RAW TB exports have no "Budget 26-27" tab (CLAUDE.md
    # Defect-004, disclosed) -- mis_wf4_live.py defaults to requiring one ("1") if not told
    # otherwise, which would fail-closed on every real file. Budget-dependent figures stay
    # degenerate until the budget-splice step (plan section 4) lands; this is not a silent skip.
    wf4_tag = f"e2e-{tag.lower()}-wf4"
    run_driver("mis_wf4_live.py", [
        "run", "--out", out_dir, "--tag", wf4_tag,
        "--period", period, "--file-name", raw_tb_file, "--raw-tb-sheet", raw_tb_sheet,
        "--require-budget", require_budget,
    ])
    wf4_evidence = json.load(open(os.path.join(out_dir, f"live_wf4_{wf4_tag}.json"), encoding="utf-8"))
    wf4_body = wf4_evidence["response"]["body"]
    wf4_run_id = wf4_body["run_id"]
    wf4_output_name = wf4_body["output_file_name"]
    wf4_sha = wf4_body["output_sha256"]
    print(f"WF-4 run_id={wf4_run_id} output={wf4_output_name} sha256={wf4_sha}")

    row = sql_query(
        "SELECT output_published, output_file_name, output_sha256 FROM calc.wf4_result WHERE run_id = ?",
        (wf4_run_id,))
    assert row and row["output_published"], f"WF-4 run {wf4_run_id} did not record output_published=1: {row}"
    assert row["output_file_name"] == wf4_output_name and row["output_sha256"] == wf4_sha, \
        f"WF-4 SQL record disagrees with the HTTP response: {row}"

    st, content = fas_get("intermediate", wf4_output_name)
    assert st == 200, f"File Service GET /files/intermediate/{wf4_output_name} -> HTTP {st}"
    actual_sha = hashlib.sha256(content).hexdigest()
    assert actual_sha == wf4_sha, f"Intermediate-zone content hash mismatch: {actual_sha} != {wf4_sha}"
    print(f"WF-4 output independently verified via File Service Intermediate zone: {len(content)} bytes, hash match")

    # ---- Step 2: filesystem-level hand-off copy into Input/, versioned, never overwritten ----
    handoff_name = f"MIS_WF4OUTPUT_{tag}_e2e.xlsx"
    handoff_path = os.path.join(INPUT_DIR, handoff_name)
    if os.path.exists(handoff_path):
        raise SystemExit(f"refusing to overwrite existing hand-off file: {handoff_path}")
    with open(handoff_path, "wb") as f:
        f.write(content)
    print(f"hand-off copy written: {handoff_path}")

    # ---- Step 3: full WF-6 orchestration (WF-1..WF-5 + Finalize) for the same month ----
    wf6_tag = f"e2e-{tag.lower()}-wf6"
    run_driver("mis_wf6_live.py", [
        "run", "--out", out_dir, "--tag", wf6_tag,
        "--period", period, "--file-name", raw_tb_file, "--raw-tb-sheet", raw_tb_sheet,
        "--wf4-output-file-name", handoff_name,
        "--require-budget", require_budget,
    ])
    wf6_evidence = json.load(open(os.path.join(out_dir, f"live_wf6_{wf6_tag}.json"), encoding="utf-8"))
    wf6_body = wf6_evidence["response"]["body"]
    wf6_run_id = wf6_body["run_id"]
    output_file = wf6_body["output_file"]
    output_sha = wf6_body["output_sha256"]
    print(f"WF-6 run_id={wf6_run_id} output={output_file} sha256={output_sha}")

    row = sql_query(
        "SELECT status, chain_completed, failure_count, review_count, output_published, "
        "output_file, output_sha256 FROM calc.wf6_result WHERE run_id = ?", (wf6_run_id,))
    print("SQL calc.wf6_result:", json.dumps(row, default=str))
    assert row and row["chain_completed"] and row["failure_count"] == 0, f"chain did not complete cleanly: {row}"
    assert row["output_published"] and row["output_file"] == output_file and row["output_sha256"] == output_sha, \
        f"WF-6 SQL record disagrees with the HTTP response: {row}"

    st, content2 = fas_get("output", output_file)
    assert st == 200, f"File Service GET /files/output/{output_file} -> HTTP {st}"
    actual_sha2 = hashlib.sha256(content2).hexdigest()
    assert actual_sha2 == output_sha, f"Output-zone content hash mismatch: {actual_sha2} != {output_sha}"
    print(f"WF-6 final output independently verified via File Service Output zone: {len(content2)} bytes, hash match")

    result = {
        "tag": tag, "period": period, "raw_tb_file": raw_tb_file,
        "raw_tb_sheet": raw_tb_sheet, "require_budget": require_budget,
        "wf4_run_id": wf4_run_id, "wf6_run_id": wf6_run_id,
        "handoff_path": handoff_path, "final_output_file": output_file, "final_output_sha256": output_sha,
        "wf6_status": row["status"], "review_count": row["review_count"],
        "verified_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    summary_path = os.path.join(out_dir, f"e2e_{tag.lower()}_summary.json")
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1, default=str)
    print("SUMMARY:", json.dumps(result, default=str))
    print("summary written to", summary_path)


if __name__ == "__main__":
    main()
