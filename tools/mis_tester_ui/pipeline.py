"""Execution backend for the MIS Finance UI -- two independent execution modes over ONE MIS engine.

  direct   Direct RAW TB Processing   RAW TB (+ Budget)               -> WF-1 .. WF-6
  fullsap  Full MIS Processing         FBL3N + KE5Z + SAP TB + Budget  -> WF-0.1 -> WF-0.2 -> WF-1 .. WF-6

No business logic lives here. Every rule is delegated to code that already exists and is already
validated:
  * input structure  -> mis_wf1_inputs.validate_and_extract (the SAME 15 checks the Workbook
                        Builder runs inside WF-1) and mis_wf0_raw_tb.intake (the SAME intake WF-0.1
                        calls for each SAP file);
  * Budget            -> tools/splice_budget_sheet.splice (ZIP-level, never alters the RAW TB's own
                        bytes);
  * WF-0.2 -> WF-1    -> tools/raw_tb_assembly.assemble (A:M verbatim from the SAP TB, N:AB/AC
                        verbatim from WF-0.2's released output, fail-closed on any mismatch);
  * execution         -> tests/live_n8n/mis_wf0_live.py (WF-0.1/0.2 v2) and
                        tools/run_five_month_e2e_live.py (WF-4 pre-run + WF-6 orchestrating
                        WF-1..WF-5 + Finalize) -- the exact drivers used for every documented live run;
  * status / lineage  -> SQL (calc.wf6_result, calc.wf6_child_run), never inferred.

State is persisted per submission in results/<job_id>/job.json (never deleted), so a restart of
this app never shows a stale "running" page: a job found RUNNING at start-up is marked INTERRUPTED
and is never re-run automatically.
"""
from __future__ import annotations

import datetime
import hashlib
import io
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile

REPO = os.environ.get("MIS_REPO_DIR") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the checkout this file lives in
for _p in (os.path.join(REPO, "tools"), os.path.join(REPO, "services", "mis_workbook_builder")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import input_layout        # noqa: E402  (header detection / canonical layout, tools/input_layout.py)
import mis_wf0_raw_tb      # noqa: E402  (WF-0 intake -- same code as the builder container)
import mis_sap_stream      # noqa: E402  (the shared streaming SAP reader WF-0's intake uses)
import mis_wf1_inputs      # noqa: E402  (WF-1 15 structural checks -- same code as the builder container)
import raw_tb_assembly     # noqa: E402
import sap_tb_normalise    # noqa: E402  (raw SAP 'G/L Account Balances' download -> the RAW TB A:M contract)
import splice_budget_sheet  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))

# Every path/endpoint in one place; tests override CFG, never the module constants.
CFG = {
    "results_dir": os.path.join(HERE, "results"),
    # Defaults are this pilot machine's layout; every one can be overridden with an environment variable (docs/deployment/DEPLOYMENT_GUIDE.md).
    "input_dir": os.environ.get("MIS_INPUT_DIR", r"C:\Medreich-Replica\files\MedreichMIS\Input"),
    "fas_base": os.environ.get("MIS_FAS_BASE_URL", "https://127.0.0.1:18443"),
    "fas_key_file": os.environ.get("MIS_FAS_KEY_FILE", r"C:\Medreich-Replica\secrets\mis_fas_api_key.txt"),
    "fas_cert": os.environ.get("MIS_FAS_CERT_FILE", r"C:\Medreich-Replica\certs\file-service.crt"),
    "wbb_base": os.environ.get("MIS_WBB_BASE_URL", "https://127.0.0.1:18444"),
    "n8n_base": os.environ.get("N8N_BASE_URL", "http://localhost:5678"),
    "n8n_key_file": os.environ.get("MIS_N8N_KEY_FILE", r"C:\Medreich-Replica\secrets\n8n_api_key.txt"),
    # 2026-11-27: externalised (DEPLOYMENT_GUIDE.md already told a customer installer to "point the
    # relevant script's path at it" -- this was the one CFG entry that still ignored that and silently
    # fell back to the dev-laptop path instead of failing loud). MIS_SQL_CONN_FILE takes precedence.
    "sql_conn_file": os.environ.get("MIS_SQL_CONN_FILE", os.path.join(REPO, "secrets", "mis_dev_app.connection.txt")),
    "e2e_script": os.path.join(REPO, "tools", "run_five_month_e2e_live.py"),
    "wf0_driver": os.path.join(REPO, "tests", "live_n8n", "mis_wf0_live.py"),
    "wf0_mode": "TEST",                 # PRODUCTION is refused by SQL while DL-028 is open
    "wf0_data_classification": "REAL_DEV",
    "max_file_bytes": 50 * 1024 * 1024,
    "header_scan_rows": input_layout.DEFAULT_SCAN_ROWS,   # how far down the header row is searched for
    "subprocess_timeout": 1800,
    "poll_seconds": 4,
}

BUDGET_SHEET = splice_budget_sheet.BUDGET_SHEET_NAME          # "Budget 26-27" -- the name WF-1 reads
BUDGET_CHECKS = {"T3_budget_sheet_exists", "budget_period_header", "budget_data_region",
                 "budget_identifier_column", "budget_amounts_present"}
SAP_KINDS = [("fbl3n", "FBL3N", "FBL3N export"), ("ke5z", "KE5Z", "KE5Z export"), ("raw-tb", "RAWTB", "SAP trial balance")]

MODES = {
    "direct": {"label": "Direct RAW TB Processing", "sequence": "WF-1 → WF-2 → WF-3 → WF-4 → WF-5 → WF-6"},
    "fullsap": {"label": "Full MIS Processing", "sequence": "WF-0.1 → WF-0.2 → WF-1 → WF-2 → WF-3 → WF-4 → WF-5 → WF-6"},
}
STAGES = [
    ("received", "Files received"),
    ("validation", "Input validation"),
    ("phase0", "Phase 0: SAP processing (WF-0.1, WF-0.2)"),
    ("prepare", "RAW TB prepared for WF-1"),
    ("calculation", "MIS calculation (WF-1 to WF-5)"),
    ("publication", "Final workbook generation and publication (WF-6)"),
]
CHILD_ORDER = ["WF-1", "WF-2", "WF-3", "WF-4", "WF-5"]

TERMINAL = {"invalid", "completed", "review", "failed", "interrupted"}
_LOCK = threading.Lock()
_ACTIVE = {"job_id": None}
_JOB_LOCK = threading.RLock()


# ---------------------------------------------------------------------------------------------
# small utilities
# ---------------------------------------------------------------------------------------------
def utcnow() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def job_dir(job_id: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{32}", job_id or ""):
        raise ValueError("invalid job id")
    return os.path.join(CFG["results_dir"], job_id)


def save_job(job: dict) -> None:
    with _JOB_LOCK:
        d = job_dir(job["job_id"])
        os.makedirs(d, exist_ok=True)
        tmp = os.path.join(d, "job.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(job, f, indent=1, default=str)
        os.replace(tmp, os.path.join(d, "job.json"))


def load_job(job_id: str) -> dict | None:
    try:
        p = os.path.join(job_dir(job_id), "job.json")
    except ValueError:
        return None
    if not os.path.exists(p):
        return None
    with _JOB_LOCK, open(p, encoding="utf-8") as f:
        return json.load(f)


def _all_jobs_sorted() -> list[dict]:
    """Every submission on disk, newest first. The one full scan behind both list_jobs() and list_jobs_page()."""
    out = []
    root = CFG["results_dir"]
    if not os.path.isdir(root):
        return out
    for name in os.listdir(root):
        j = load_job(name) if re.fullmatch(r"[0-9a-f]{32}", name) else None
        if j:
            out.append(j)
    out.sort(key=lambda j: j.get("created_utc", ""), reverse=True)
    return out


def list_jobs(limit: int = 15) -> list[dict]:
    return _all_jobs_sorted()[:limit]


def list_jobs_page(page: int = 1, per_page: int = 12) -> tuple[list[dict], int]:
    """(jobs on this page, total submission count), newest first. Page 1 is the first page; an out-of-range page clamps to the
    last one that has rows (never raises - Run History pagination should never 404 on a stale link)."""
    all_jobs = _all_jobs_sorted()
    total = len(all_jobs)
    pages = max(1, -(-total // per_page))          # ceil division without importing math
    page = min(max(1, page), pages)
    start = (page - 1) * per_page
    return all_jobs[start:start + per_page], total


def log(job: dict, msg: str) -> None:
    job.setdefault("log", []).append(f"{utcnow()}  {msg}")


def set_stage(job: dict, key: str, state: str, detail: str | None = None) -> None:
    with _JOB_LOCK:
        st = job["stages"][key]
        if state == "running" and st["state"] != "running":
            st["started_utc"] = utcnow()
        if state in ("done", "failed", "skipped"):
            st["finished_utc"] = utcnow()
        st["state"] = state
        if detail is not None:
            st["detail"] = detail
        save_job(job)


def recover_interrupted() -> int:
    """At start-up: any job still RUNNING belongs to a previous process that is gone. Never re-run
    it -- mark it INTERRUPTED so the Finance user sees an honest state instead of a stale spinner."""
    n = 0
    for j in list_jobs(limit=10_000):
        if j.get("state") == "running":
            j["state"] = "interrupted"
            j["error"] = {"phase": next((k for k, s in j["stages"].items() if s["state"] == "running"), None),
                          "message": "The MIS application was closed while this run was in progress, so its final "
                                     "result was not captured here. It has NOT been re-run. Ask the MIS administrator "
                                     "to check the SQL run record before submitting this period again.",
                          "detail": ""}
            for s in j["stages"].values():
                if s["state"] == "running":
                    s["state"] = "failed"
            save_job(j)
            n += 1
    return n


# ---------------------------------------------------------------------------------------------
# external services (thin wrappers; monkeypatched in tests)
# ---------------------------------------------------------------------------------------------
def _read_secret(path: str) -> str:
    with open(path, encoding="utf-8-sig") as f:
        return f.read().strip()


def fas_get(zone: str, name: str, metadata: bool = False):
    key = _read_secret(CFG["fas_key_file"])
    ctx = ssl.create_default_context(cafile=CFG["fas_cert"])
    url = f"{CFG['fas_base']}/files/{zone}/{urllib.parse.quote(name)}" + ("/metadata" if metadata else "")
    req = urllib.request.Request(url, headers={"X-API-Key": key})
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=60) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def _sql_conn():
    import pyodbc
    fields = {}
    with open(CFG["sql_conn_file"], encoding="utf-8") as f:
        for line in f:
            s = line.rstrip("\n")
            if not s.strip() or s.strip().startswith("#"):
                continue
            m = re.match(r"^([A-Za-z_ ]+?)\s*[:=]\s*(.*)$", s)
            if m:
                fields[m.group(1).strip().lower()] = m.group(2).strip()
    return pyodbc.connect(
        "DRIVER={ODBC Driver 18 for SQL Server};"
        f"SERVER={fields.get('server')};DATABASE={fields.get('database', 'MedreichMIS_Dev')};"
        f"UID={fields.get('login') or fields.get('user')};PWD={fields.get('password')};"
        "TrustServerCertificate=yes;Encrypt=yes;", timeout=10)


def sql_rows(sql: str, params=()) -> list[dict]:
    conn = _sql_conn()
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    finally:
        conn.close()


def sql_call(sql: str, params=()) -> list[dict]:
    """Runs one statement that may WRITE (a stored procedure that records something), commits it, and returns any rows it
    produced. One connection, one transaction: if the procedure throws, nothing is committed. Tests replace this function."""
    conn = _sql_conn()
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        rows = [dict(zip([d[0] for d in cur.description], r)) for r in cur.fetchall()] if cur.description else []
        conn.commit()
        return rows
    finally:
        conn.close()


IDENTITY_BASIS = "WINDOWS_USER (local app, no authentication)"


def actor() -> tuple[str, str]:
    """(who, how we know). The pilot UI has no login, so the identity is the Windows user running it - recorded as exactly that.
    No role, approval or segregation of duties exists in this application and none is implied by the name."""
    import getpass
    try:
        who = getpass.getuser()
    except Exception:  # noqa: BLE001
        who = ""
    return (who or "unknown"), IDENTITY_BASIS


def n8n_running_count() -> int | None:
    """How many n8n executions are running right now (None = could not be asked). Read-only; n8n is never changed."""
    try:
        req = urllib.request.Request(CFG["n8n_base"] + "/api/v1/executions?status=running&limit=20",
                                     headers={"X-N8N-API-KEY": _read_secret(CFG["n8n_key_file"])})
        with urllib.request.urlopen(req, timeout=10) as r:
            body = json.loads(r.read())
        return len(body.get("data") or [])
    except Exception:  # noqa: BLE001
        return None


def manual_period_state(period: str) -> dict | None:
    """The period's current Manual Entries input set (what a run of that period would use), or None when it has none yet."""
    rows = sql_rows("SELECT TOP (1) set_id, origin, carried_from, source_file, loaded_by, loaded_utc FROM ctl.manual_input_set "
                    "WHERE reporting_period = ? ORDER BY set_id DESC", (period,))
    return rows[0] if rows else None


def manual_previous_period(period: str) -> str | None:
    rows = sql_rows("SELECT TOP (1) reporting_period FROM ctl.manual_input_set WHERE reporting_period < ? "
                    "ORDER BY reporting_period DESC, set_id DESC", (period,))
    return rows[0]["reporting_period"] if rows else None


_ALIASES: dict = {}


def sap_header_aliases() -> dict:
    """WF-0's own header contract (ref.sap_header_alias -- the table its SQL loaders map columns by), so the
    UI's pre-checks can never drift from what WF-0 accepts: {source: {field: {"required", "aliases"}}}."""
    if not _ALIASES:
        out: dict = {}
        for r in sql_rows("SELECT source_code, field_code, is_required, alias FROM ref.sap_header_alias"):
            f = out.setdefault(r["source_code"], {}).setdefault(r["field_code"], {"required": False, "aliases": set()})
            f["required"] = f["required"] or bool(r["is_required"])
            f["aliases"].add(input_layout.norm(r["alias"]))
        _ALIASES.update(out)
    return _ALIASES


def frozen_usd_rate(period: str):
    """The rate WF-6 already froze for this month (ref.wf4_usd_rate_history), or None."""
    rows = sql_rows("SELECT usd_rate, CONVERT(varchar(10), recorded_utc, 120) AS recorded FROM ref.wf4_usd_rate_history "
                    "WHERE reporting_period = ?", (period,))
    return (rows[0]["usd_rate"], rows[0]["recorded"]) if rows else None


def current_usd_rate():
    rows = sql_rows("SELECT param_value FROM ref.parameter WHERE param_name = 'wf6_pl_usd_current_rate'")
    return rows[0]["param_value"] if rows else None


def budget_usd_rate():
    """PL USD's Budget-side rate (V0030, 2026-11-21) -- FIXED for the whole fiscal year, separate from
    current_usd_rate() above. Client feedback PL USD item 1."""
    rows = sql_rows("SELECT param_value FROM ref.parameter WHERE param_name = 'pl_usd_budget_rate'")
    return rows[0]["param_value"] if rows else None


def _same_rate(a, b) -> bool:
    try:
        return a is not None and b is not None and abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return False


def _usd_rate_plan(job: dict) -> None:
    """WF-6 Finalize freezes ref.parameter.wf6_pl_usd_current_rate as the run's month's USD rate
    (usp_wf6_prepare_workbook_payload -> usp_wf6_record_usd_rate) and THROWs if that month already has a
    DIFFERENT frozen rate. Found live 2026-11-14 (Test B, April locked at 87, parameter at 93): a re-run of
    any closed month then fails at the very end with an opaque HTTP 500. Decide the rate here, up front.

    Called from preflight() -- BEFORE any uploaded file is parsed (2026-11-26). Idempotent: _finish_validation
    calls it again for any caller that did not go through preflight(), and a plan already decided is kept."""
    if job.get("usd_rate_plan") is not None:
        return
    v, entered = job["validation"], (job.get("fx_rate") or "").strip()
    try:
        frozen, param = frozen_usd_rate(job["period"]), current_usd_rate()
    except Exception:  # noqa: BLE001
        v["warnings"].append("The USD rate history could not be checked (SQL not reachable). It is checked again "
                             "when the run starts.")
        return
    plan = {"param_before": param, "frozen": str(frozen[0]) if frozen else None, "entered": entered or None}
    if frozen:
        if entered and not _same_rate(entered, frozen[0]):
            v["errors"].append(f"The USD rate for {job['period']} is already locked at {float(frozen[0]):g} "
                               f"(since {frozen[1]}) and cannot be changed. Leave the USD rate blank to use it.")
        plan["use"] = str(frozen[0])
        v["info"].append(f"USD rate for {job['period']}: {float(frozen[0]):g}, locked since {frozen[1]}; it is used as is.")
    elif entered:
        plan["use"] = entered
        v["info"].append(f"USD rate for {job['period']}: {entered} (entered by you); this run locks it for this month.")
    else:
        # client decision 2026-11-23: the USD rate is MANDATORY for a month that has no locked rate yet -- the engine never falls back to
        # a rate left on file (the earlier test values 89/93 ended up in the client's PL USD that way).
        plan["use"] = None
        v["errors"].append(f"Enter the USD rate for {job['period']}. It is required (no rate is locked for this month yet) and the engine "
                           "never uses a rate left on file.")
    job["usd_rate_plan"] = plan


def set_usd_rate(rate: str) -> None:
    """Writes ref.parameter.wf6_pl_usd_current_rate (the value WF-6 Finalize freezes for the run's month)."""
    conn = _sql_conn()
    try:
        cur = conn.cursor()
        cur.execute("UPDATE ref.parameter SET param_value = ? WHERE param_name = 'wf6_pl_usd_current_rate'", (str(rate),))
        conn.commit()
    finally:
        conn.close()


def services_check() -> list[str]:
    """Pre-run readiness, so a Finance user is told BEFORE anything starts. Returns problems."""
    problems = []

    def reachable(name, fn):
        try:
            st = fn()
        except urllib.error.HTTPError as e:
            st = e.code
        except Exception:  # noqa: BLE001
            problems.append(f"{name} is not reachable.")
            return
        if st >= 500:
            problems.append(f"{name} answered HTTP {st}.")

    def wbb():
        ctx = ssl.create_default_context()
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE   # liveness only; no data exchanged
        with urllib.request.urlopen(CFG["wbb_base"] + "/healthz", context=ctx, timeout=10) as r:
            return r.status

    def n8n():
        req = urllib.request.Request(CFG["n8n_base"] + "/api/v1/workflows?limit=1",
                                     headers={"X-N8N-API-KEY": _read_secret(CFG["n8n_key_file"])})
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status

    reachable("The MIS File Service", lambda: fas_get("input", "readiness-probe.xlsx", metadata=True)[0])
    reachable("The MIS Workbook Builder", wbb)
    reachable("n8n", n8n)
    try:
        sql_rows("SELECT 1 AS ok")
    except Exception:  # noqa: BLE001
        problems.append("SQL Server (MedreichMIS_Dev) is not reachable.")
    if problems:
        # NOT deploy\Start-MisServices.ps1: as of 2026-11-14 it still pins the builder to mis-v3 (live is
        # mis-v8) and recreates the container -- running it would silently downgrade the builder.
        problems.append("Nothing was started. Ask the MIS administrator to start the MIS services (Docker Desktop, "
                        "then the existing containers medreich-mis-file-service and medreich-mis-workbook-builder) "
                        "and try again.")
    return problems


def sql_runs_in_progress(minutes: int = 30) -> list[str]:
    """A WF-6 master started in the last `minutes` and still RUNNING -- e.g. someone running a driver
    from the command line. Old RUNNING rows (abandoned historical attempts) are ignored by the window."""
    rows = sql_rows("SELECT run_id FROM calc.wf6_result WHERE status = 'RUNNING' "
                    "AND started_utc >= DATEADD(minute, ?, SYSUTCDATETIME())", (-minutes,))
    return [r["run_id"] for r in rows]


# ---------------------------------------------------------------------------------------------
# validation (no new business rules -- existing validators only, plus file hygiene)
# ---------------------------------------------------------------------------------------------
def _sheetnames(b: bytes) -> list[str]:
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(b), read_only=True)
    try:
        return list(wb.sheetnames)
    finally:
        wb.close()


def _file_hygiene(label: str, original_name: str, b: bytes | None, errors: list[str]) -> bool:
    if b is None or not original_name:
        errors.append(f"{label}: no file was uploaded.")
        return False
    if not original_name.lower().endswith(".xlsx"):
        errors.append(f"{label}: '{original_name}' is not an Excel .xlsx file.")
        return False
    if len(b) == 0:
        errors.append(f"{label}: '{original_name}' is empty.")
        return False
    if len(b) > CFG["max_file_bytes"]:
        errors.append(f"{label}: '{original_name}' is {len(b) / 1048576:.1f} MB; the limit is "
                      f"{CFG['max_file_bytes'] // 1048576} MB.")
        return False
    if b[:4] != b"PK\x03\x04" or not zipfile.is_zipfile(io.BytesIO(b)):
        errors.append(f"{label}: '{original_name}' is not a valid Excel workbook (it may be corrupt or "
                      f"saved in the old .xls format).")
        return False
    return True


_DATE_RE = re.compile(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})")


def tb_title_period(b: bytes, sheet: str, above_row: int = 5) -> str | None:
    """The 'TRIAL BALANCE - DD.MM.YYYY' title the SAP TB / RAW TB carries above its header row -> 'YYYY-MM'."""
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(b), read_only=True, data_only=True)
    try:
        ws = wb[sheet]
        for row in ws.iter_rows(min_row=1, max_row=max(1, above_row - 1), max_col=input_layout.MAX_COLS, values_only=True):
            for v in row:
                if isinstance(v, (datetime.date, datetime.datetime)):
                    return f"{v.year:04d}-{v.month:02d}"
                if isinstance(v, str) and "balance" in v.lower():
                    m = _DATE_RE.search(v)
                    if m:
                        return f"{int(m.group(3)):04d}-{int(m.group(2)):02d}"
    finally:
        wb.close()
    return None


def _budget_source_sheet(names: list[str], label: str, errors: list[str]) -> str | None:
    if BUDGET_SHEET in names:
        return BUDGET_SHEET
    if len(names) == 1:
        return names[0]
    errors.append(f"{label}: the Budget workbook must contain a sheet named '{BUDGET_SHEET}' "
                  f"(found: {', '.join(names)}).")
    return None


def _wf1_check(combined: bytes, sheet: str, require_budget: bool = True) -> dict:
    try:
        res = mis_wf1_inputs.validate_and_extract(combined, raw_tb_source_sheet=sheet, require_budget=require_budget)
    except mis_wf1_inputs.Wf1InputError as e:
        return {"validation_ok": False, "checks": [], "failed": [], "error": str(e)}
    return {"validation_ok": bool(res["validation_ok"]), "failed": res["failed"], "geometry": res["geometry"],
            "checks": [{"name": c["check_name"], "ok": bool(c["ok"]), "detail": c["detail"]} for c in res["checks"]]}


_CHECK_TEXT = {
    "T2_raw_tb_sheet_exists": "the RAW TB worksheet was not found",
    "T3_budget_sheet_exists": f"the '{BUDGET_SHEET}' worksheet was not found",
    "raw_header_labels": "the RAW TB header row (row 5, columns B to M) does not have the expected column titles",
    "raw_unit_columns_order": "the RAW TB plant columns (N to AB, row 5) are missing or not in the expected order 1410, 1120, ... 1510",
    "raw_data_region": "the RAW TB data region (from row 6) has too few or too many rows",
    "raw_gl_column_populated": "some RAW TB rows have no G/L account in column D",
    "raw_gl_range": "some G/L accounts in column D are outside the valid 7-digit range",
    "raw_bs_and_pl_present": "the RAW TB must contain both Balance Sheet and P&L accounts",
    "raw_numeric_columns": "columns G to J must contain numbers only (a text value was found)",
    "budget_period_header": "the Budget header row does not show the FY 2026-27 periods",
    "budget_data_region": "the Budget data region has too few or too many rows",
    "budget_identifier_column": "the Budget line labels in column B are missing",
    "budget_amounts_present": "the Budget contains too few numeric amounts",
}


def _explain(check: dict) -> str:
    base = _CHECK_TEXT.get(check["name"], check["name"].replace("_", " "))
    return f"{base}." + (f" (detail: {check['detail'][:200]})" if check.get("detail") else "")


def new_job(mode: str, year: int, month: int, fx_rate: str = "") -> dict:
    job_id = uuid.uuid4().hex
    job = {
        "job_id": job_id, "mode": mode, "mode_label": MODES[mode]["label"], "sequence": MODES[mode]["sequence"],
        "period": f"{year:04d}-{month:02d}", "fx_rate": fx_rate or "", "created_utc": utcnow(),
        "state": "validating", "inputs": [], "validation": {"errors": [], "warnings": [], "info": [], "checks": []},
        "prepared_input": None, "fingerprint": None, "lineage": {}, "result": None, "error": None, "log": [],
        "stages": {k: {"label": lbl, "state": "pending", "detail": "", "started_utc": None, "finished_utc": None}
                   for k, lbl in STAGES},
    }
    if mode == "direct":
        job["stages"]["phase0"].update(state="skipped", detail="Bypassed in this mode: your RAW TB is used exactly as uploaded.")
    os.makedirs(os.path.join(job_dir(job_id), "inputs"), exist_ok=True)
    return job


def ensure_manual_set(job: dict) -> dict:
    """Make sure this run's reporting period HAS a Manual Entries input set, without an upload (2026-11-20 design change).

    Finance may have uploaded this month's Manual Entries already (the Manual Entries tab -> manual_store.save_upload); if so the period HAS
    a set and it is simply reused. When nothing was uploaded the run creates the set itself -- carrying the previous month's values forward
    (clearly marked in the tab), else starting the required inputs at 0 when there is no earlier month at all. Either way WF-4 calculates
    from exactly the set recorded here.
    """
    try:
        who, basis = actor()
        row = sql_call("EXEC mis.usp_manual_input_ensure @reporting_period = ?, @loaded_by = ?, @identity_basis = ?",
                       (job["period"], who, basis))[0]
    except Exception as e:  # noqa: BLE001
        msg = " ".join(str(a) for a in e.args)
        hit = re.search(r"(mis\.usp_manual_input_ensure:[^\(\[]+)", msg)
        raise PhaseError("prepare", (hit.group(1).strip() if hit else "The Manual Entries for this month could not be prepared."), msg[-300:]) from e
    job.setdefault("lineage", {})["manual_input_set_id"] = int(row["set_id"])
    job["manual"] = {"set_id": int(row["set_id"]), "origin": row.get("origin"), "carried_from": row.get("carried_from")}
    return row


def record_budget_format(job: dict) -> None:
    """Records the UPLOADED Budget sheet's formatting (hidden rows, outline levels, widths, row heights, tab colour) for this run's period, so the
    Budget tab of the workbook is a replica of the upload (client feedback 2026-11-23). Never blocks a run: if the upload cannot be read the builder
    falls back to its zero-row rule and the log says so."""
    import budget_format
    try:
        who, _basis = actor()
        rec = budget_format.record(sql_call, job, who)
    except Exception as e:  # noqa: BLE001
        log(job, f"Budget formatting of the upload could not be recorded ({' '.join(str(a) for a in e.args)[-200:]}); the Budget tab uses the zero-row rule instead.")
        return
    if rec is None:
        log(job, "Budget formatting: no readable Budget upload found; the Budget tab uses the zero-row rule instead.")
        return
    job.setdefault("lineage", {})["budget_format_id"] = rec["format_id"]
    log(job, f"Budget formatting of the upload recorded (record {rec['format_id']}, {'new' if rec['created'] else 'unchanged'}): "
             f"{len(rec['hidden_rows'])} hidden row(s) will be hidden in the workbook's Budget tab.")


def _record_input(job: dict, role: str, label: str, original_name: str, b: bytes) -> str:
    path = os.path.join(job_dir(job["job_id"]), "inputs", f"{role}.xlsx")
    with open(path, "xb") as f:
        f.write(b)
    job["inputs"].append({"role": role, "label": label, "original_name": original_name,
                          "stored_path": path, "sha256": sha256(b), "bytes": len(b), "received_utc": utcnow()})
    return path


def preflight(job: dict) -> bool:
    """Every check that is decided by the SUBMISSION ALONE -- its reporting period and its USD rate -- run BEFORE a
    single uploaded byte is parsed. Returns True when the submission may go on to its file checks.

    Why this is a separate FIRST step (2026-11-26). The SAP exports are large and checking them takes minutes (a real
    September FBL3N is 220,495 rows; submission c106382e on 2026-11-25 spent 12 minutes 49 seconds on its three SAP
    files), while every check in here is a few millisecond-scale SQL lookups. That submission then failed on ONE line
    -- 'The USD rate for 2026-09 is already locked at 89' -- an answer that did not depend on any uploaded file. A
    period-scoped problem now stops the submission immediately and the file checks are never started, so Finance is
    told in about a second instead of thirteen minutes.

    Nothing here is a new rule and nothing here is new code: the USD-rate rule is _usd_rate_plan (unchanged, just
    called earlier), the one-active-run rule is period_block -> mis.fn_period_run_block (R__19, which _run asks again,
    fail-closed, as the hard stop before anything is created), and the one-current-report rule is
    period_current_report over this application's own run records. All three were already asked -- two of them only
    when the run STARTED, which on a Full MIS submission is after the files have been checked.
    """
    v = job["validation"]
    _usd_rate_plan(job)

    jobs = list_jobs(limit=10_000)
    cur = period_current_report(job["period"], jobs, exclude=job["job_id"])
    if cur:
        v["errors"].append(
            f"A report for {job['period']} already exists (submission {cur['job_id'][:8]}, {cur['created_utc'][:10]}). "
            f"To produce a corrected one, first delete or supersede that run in Recent submissions (a reason is "
            f"required), then submit again. Nothing is deleted - the earlier run stays on record.")
    else:
        for other in jobs:
            if other["job_id"] != job["job_id"] and other["period"] == job["period"] and other["state"] == "running":
                v["errors"].append(f"Another run for {job['period']} is already in progress (submission "
                                   f"{other['job_id'][:8]}). Only one run per reporting period can be active.")
                break
    blocked = period_block(job["period"])          # the SAME call _run makes
    if blocked is SQL_UNREACHABLE_BLOCK:
        # not an answer, so it must not refuse a submission on its own: the file checks go ahead, and _run asks
        # again and fails closed before anything is created.
        v["warnings"].append("SQL Server could not be asked whether another run for this reporting period exists. "
                             "It is asked again when the run starts, and the run is refused if it still cannot answer.")
    elif blocked:
        v["errors"].append(blocked)

    if v["errors"]:
        v["info"].append("The uploaded files were NOT checked: this has to be put right first. Nothing was started.")
        return False
    return True


def _finish_validation(job: dict, files_checked: bool = True) -> dict:
    v = job["validation"]
    job["fingerprint"] = sha256("|".join([job["mode"], job["period"]] + sorted(i["sha256"] for i in job["inputs"])).encode())
    if not v["errors"]:
        _usd_rate_plan(job)
    if not v["errors"]:
        _manual_entries_notes(job)
    ok = not v["errors"]
    if ok:
        # mis.usp_wf6_get_pl_inr_history uses the LATEST successful WF-4 run of each month (R__23), so every
        # run silently becomes that month's history in later months' PL INR grids -- say so up front.
        v["info"].append(f"When this run completes, its figures become the {job['period']} figures that later "
                         f"months' PL INR history uses (the latest successful run of each month is used).")
    job["state"] = "ready" if ok else "invalid"
    job["stages"]["received"].update(state="done", detail=f"{len(job['inputs'])} file(s) received and hashed (SHA-256).",
                                     finished_utc=utcnow())
    job["stages"]["validation"].update(
        state="done" if ok else "failed", finished_utc=utcnow(),
        detail="All checks passed." if ok else
        (f"{len(v['errors'])} problem(s) to fix." if files_checked else
         f"{len(v['errors'])} problem(s) to fix before the files are checked."))
    if not ok:
        job["error"] = {"phase": "validation", "message":
                        ("The uploaded files did not pass input validation. Nothing was started." if files_checked else
                         "This submission cannot be run for this reporting period, so the uploaded files were not "
                         "checked at all. Nothing was started."), "detail": ""}
    save_job(job)
    return job


def attach_manual(job: dict, name: str, data: bytes | None) -> None:
    """The optional 'Manual Entries' file of a submission (current reporting month only). CHECKED here with the other files - period must match
    the submission's, keys and values valid, no future/earlier-month entries - and kept with the run's inputs (hashed). Nothing is written to
    SQL until the run starts (manual_store.commit_job_upload). Problems become validation errors, so nothing is started."""
    if not name or data is None:
        return
    import manual_store
    v = job["validation"]
    try:
        res = manual_store.check_upload(job["period"], name, data, ignore_job=job["job_id"])
    except Exception:  # noqa: BLE001
        v["errors"].append("Manual Entries: the file could not be checked (SQL Server not reachable). Nothing was started.")
        return
    tag = lambda m: m if m.startswith("Manual Entries") else "Manual Entries: " + m   # noqa: E731
    v["errors"].extend(tag(e) for e in res["errors"])
    v["warnings"].extend(tag(w) for w in res["warnings"])
    v["info"].extend(tag(i) for i in res["info"])
    if res["ok"]:
        _record_input(job, "manual", "Manual Entries", os.path.basename(name), data)
        job["manual_upload"] = {"filename": os.path.basename(name), "sha256": res["sha256"], "values": sum(1 for x in res["values"] if x["amount"] is not None),
                                "set_id": None}


def _manual_entries_notes(job: dict) -> None:
    """Tell Finance, BEFORE the run, which Manual Entries it will use for this month. An upload (or the client's seeded values) is an
    information line; anything else is a WARNING that needs the same acknowledgement as any other warning on this page."""
    v, period = job["validation"], job["period"]
    mu = job.get("manual_upload")
    if mu:                                           # a file was uploaded with this submission: it is saved when the run starts
        v["info"].append(f"Manual Entries for {period}: the uploaded file '{mu['filename']}' ({mu['values']} entered value(s)) passed its checks "
                         f"and will be saved as a new version when the run starts; the run calculates from it.")
        return
    try:
        st = manual_period_state(period)
        prev = None if st else manual_previous_period(period)
    except Exception:  # noqa: BLE001
        v["warnings"].append(f"The Manual Entries on file for {period} could not be checked (SQL not reachable). They are looked up again "
                             f"when the run starts.")
        return
    origin = (st or {}).get("origin") or ""
    if st and origin in ("UPLOAD", "SEEDED") or (st and not origin):
        what = "uploaded" if origin == "UPLOAD" else "loaded"
        job["manual"] = {"set_id": int(st["set_id"]), "origin": origin or None, "carried_from": None}
        v["info"].append(f"Manual Entries for {period}: input set {st['set_id']} ({what} by {st['loaded_by']}, {str(st['loaded_utc'])[:16]} UTC, "
                         f"{st['source_file']}) will be used.")
    elif st:
        job["manual"] = {"set_id": int(st["set_id"]), "origin": origin, "carried_from": st.get("carried_from")}
        v["warnings"].append(
            f"No Manual Entries have been uploaded for {period}. This run will use input set {st['set_id']}, "
            + (f"which carries forward {st.get('carried_from')}'s values." if origin == "CARRIED_FORWARD" else "where every manual input is 0.")
            + " If you have this month's completed Manual Entries, upload them on the Manual Entries tab first.")
    else:
        job["manual"] = {"set_id": None, "origin": "CARRIED_FORWARD" if prev else "EMPTY", "carried_from": prev}
        v["warnings"].append(
            f"No Manual Entries have been uploaded for {period}. "
            + (f"This run will carry forward {prev}'s values." if prev else "There is no earlier month on file, so every manual input starts at 0.")
            + " If you have this month's completed Manual Entries, upload them on the Manual Entries tab first.")


def _check_duplicates(files: list[tuple[str, bytes | None]], errors: list[str]) -> None:
    seen = {}
    for label, b in files:
        if b is None:
            continue
        h = sha256(b)
        if h in seen:
            errors.append(f"{label} and {seen[h]} are the same file. Please upload the correct file for each slot.")
        else:
            seen[h] = label


def validate_direct(job: dict, raw: tuple[str, bytes | None], budget: tuple[str, bytes | None]) -> dict:
    v, errors = job["validation"], job["validation"]["errors"]
    raw_name, raw_b = raw
    bud_name, bud_b = budget
    have_budget = bool(bud_name) and bud_b is not None
    if not _file_hygiene("RAW TB", raw_name, raw_b, errors):
        return _finish_validation(job)
    if have_budget and not _file_hygiene("Budget", bud_name, bud_b, errors):
        return _finish_validation(job)
    _check_duplicates([("RAW TB", raw_b), ("Budget", bud_b if have_budget else None)], errors)
    if errors:
        return _finish_validation(job)

    # stored and hashed first, so the submission's record lists what was uploaded even if it is refused below
    raw_path = _record_input(job, "raw_tb", "RAW TB", raw_name, raw_b)
    bud_path = _record_input(job, "budget", "Budget", bud_name, bud_b) if have_budget else None
    if not preflight(job):                     # period + USD rate, before a single cell is read
        return _finish_validation(job, files_checked=False)

    names = _sheetnames(raw_b)
    data_sheets = [s for s in names if s != BUDGET_SHEET]
    if len(data_sheets) != 1:
        errors.append(f"RAW TB: the workbook must contain exactly one RAW TB worksheet (found: {', '.join(names)}).")
        return _finish_validation(job)
    sheet = data_sheets[0]
    embedded_budget = BUDGET_SHEET in names
    if embedded_budget and have_budget:
        errors.append(f"RAW TB already contains a '{BUDGET_SHEET}' sheet AND a separate Budget file was uploaded. "
                      f"Upload only one Budget so there is no doubt which one is used.")
        return _finish_validation(job)
    if not embedded_budget and not have_budget:
        errors.append("Budget: no Budget file was uploaded. The Budget is required.")
        return _finish_validation(job)

    # layout: header row / columns by name / identifiers / numbers (tools/input_layout.py)
    base_path = _layout_raw_tb(job, raw_b, sheet, raw_path)
    if base_path is None:
        return _finish_validation(job)
    normalized = base_path != raw_path

    combined_path = os.path.join(job_dir(job["job_id"]), "prepared_raw_tb.xlsx")
    if have_budget:
        src = _budget_source_sheet(_sheetnames(bud_b), "Budget", errors)
        if src is None:
            return _finish_validation(job)
        try:
            splice_budget_sheet.splice(base_path, bud_path, combined_path, source_sheet=src)
        except (SystemExit, Exception) as e:  # noqa: BLE001 -- splice reports problems via SystemExit
            errors.append(f"The Budget could not be attached to the RAW TB: {e}")
            return _finish_validation(job)
        v["info"].append(f"Budget sheet '{src}' from '{bud_name}' attached as '{BUDGET_SHEET}'. "
                         f"Every RAW TB worksheet byte is unchanged by this step (verified).")
    elif normalized:                                   # the RAW TB's own Budget sheet, copied from the ORIGINAL upload
        try:
            splice_budget_sheet.splice(base_path, raw_path, combined_path, source_sheet=BUDGET_SHEET)
        except (SystemExit, Exception) as e:  # noqa: BLE001
            errors.append(f"The RAW TB's own '{BUDGET_SHEET}' sheet could not be carried over: {e}")
            return _finish_validation(job)
        v["info"].append(f"The RAW TB's own '{BUDGET_SHEET}' sheet is used (carried over unchanged).")
    else:
        shutil.copyfile(raw_path, combined_path)
        v["info"].append(f"The RAW TB already contains its '{BUDGET_SHEET}' sheet; it is used as uploaded.")

    with open(combined_path, "rb") as f:
        combined = f.read()
    res = _wf1_check(combined, sheet, require_budget=True)
    v["checks"] = res["checks"]
    if res.get("error"):
        errors.append(f"RAW TB: {res['error']}")
    for c in res["checks"]:
        if not c["ok"]:
            errors.append(("Budget: " if c["name"] in BUDGET_CHECKS else "RAW TB: ") + _explain(c))
    _period_warning(job, raw_b, sheet, "RAW TB")
    job["prepared_input"] = {"path": combined_path, "sha256": sha256(combined), "bytes": len(combined),
                             "sheet": sheet, "require_budget": "1"}
    return _finish_validation(job)


def _layout_summary(rep: dict) -> dict:
    return {k: v for k, v in rep.items() if k not in ("kept_rows", "colmap", "info", "warnings")}


def _layout_raw_tb(job: dict, raw_b: bytes, sheet: str, raw_path: str) -> str | None:
    """Direct mode: the path of the RAW TB WF-1 will receive -- the ORIGINAL upload when its layout already
    matches the format, else a canonical copy (values verbatim, self-checked). None = blocking problems."""
    v = job["validation"]
    try:
        m = input_layout.read_matrix(raw_b, sheet)[0]
        rep = input_layout.analyse_raw_tb(raw_b, sheet, plants=True, scan_rows=CFG["header_scan_rows"], matrix=m)
    except input_layout.LayoutError as e:
        v["errors"].extend(e.problems)
        job.setdefault("layout", {})["RAW TB"] = {"blocking": e.problems}
        return None
    v["warnings"].extend(rep["warnings"])
    v["info"].extend(rep["info"])
    rec = _layout_summary(rep)
    job.setdefault("layout", {})["RAW TB"] = rec
    if not rep["normalization_needed"]:
        rec["result"] = "layout matches the RAW TB format; the uploaded file is used unchanged"
        return raw_path
    try:
        canon, meta = input_layout.canonical_raw_tb(raw_b, rep, matrix=m)
    except input_layout.LayoutError as e:
        v["errors"].extend(e.problems)
        return None
    path = os.path.join(job_dir(job["job_id"]), "normalized_raw_tb.xlsx")
    with open(path, "xb") as f:
        f.write(canon)
    rec.update(meta, result="layout normalised into the RAW TB format (values copied unchanged)", normalized_path=path)
    v["info"].append("RAW TB layout normalised, values unchanged: " + "; ".join(rep["actions"]) + ".")
    return path


def _period_warning(job: dict, b: bytes, sheet: str, label: str) -> None:
    hdr = ((job.get("layout") or {}).get(label) or {}).get("header_row") or 5
    found = tb_title_period(b, sheet, above_row=hdr)
    if found is None:
        job["validation"]["warnings"].append(
            f"{label}: no 'TRIAL BALANCE - DD.MM.YYYY' date was found above the header row, so the reporting period "
            f"{job['period']} could not be cross-checked against the file.")
    elif found != job["period"]:
        job["validation"]["warnings"].append(
            f"{label}: the file's own title is dated {found}, but you selected {job['period']}. Make sure this "
            f"is the right file for this period.")


def _canonical(kind_name: str, period: str) -> str:
    return f"MIS_{kind_name}_{period}.xlsx"


def _normalise_sap_tb(job: dict, paths: dict, sap_tb, errors: list) -> tuple:
    """Converts a raw SAP 'G/L Account Balances' download into the RAW TB A:M contract, in place.

    Returns the (name, bytes) the rest of validate_fullsap should use. The uploaded file is preserved
    beside the converted one (raw-tb.source.xlsx) and its own SHA-256 stays on the submission record --
    only the WORKING copy at raw-tb.xlsx is replaced, which is what every downstream step reads
    (the Budget probe via paths['raw-tb'], WF-0 via wf0_input_path, then raw_tb_assembly).

    A file that is already in the A:M contract is returned unchanged and nothing is written.
    """
    name, b = sap_tb
    try:
        conv = sap_tb_normalise.normalise(b)
    except sap_tb_normalise.NormaliseError as e:
        errors.extend(f"SAP trial balance: {p}" for p in e.problems)
        return sap_tb
    except Exception as e:  # noqa: BLE001  -- an unreadable workbook; the normal checks say it better
        job.setdefault("layout", {})["SAP trial balance"] = {"conversion_skipped": str(e)}
        return sap_tb
    if conv is None:
        return sap_tb
    converted, report = conv
    jd = os.path.join(job_dir(job["job_id"]), "inputs")
    with open(os.path.join(jd, "raw-tb.source.xlsx"), "xb") as f:   # the upload, kept exactly as received
        f.write(b)
    with open(paths["raw-tb"], "wb") as f:                          # the working copy every step reads
        f.write(converted)
    for rec in job["inputs"]:
        if rec["role"] == "raw-tb":
            rec["converted"] = {"from": "SAP G/L Account Balances download", "sha256": sha256(converted),
                                "bytes": len(converted), "gl_rows": report["gl_rows"],
                                "excluded": report["excluded"], "source_path": os.path.join(jd, "raw-tb.source.xlsx")}
    job.setdefault("layout", {})["SAP trial balance (conversion)"] = report
    job["validation"]["info"].extend(sap_tb_normalise.messages(report))
    # A converted file carries no "TRIAL BALANCE - DD.MM.YYYY" title, so _period_warning's cross-check
    # cannot fire for it. SAP's own "Reporting Periods" banner is the better evidence and says the same
    # thing, so the period IS still cross-checked -- it is never silently skipped.
    rp = report.get("reporting_period")
    if rp is None:
        job["validation"]["warnings"].append(
            "SAP trial balance: the download carries no 'Reporting Periods' line, so the reporting period "
            f"{job['period']} could not be cross-checked against the file.")
    elif rp["period"] != job["period"]:
        job["validation"]["errors"].append(
            f"SAP trial balance: this download is for {rp['period']}, not the reporting period {job['period']} "
            f"you selected (it says '{rp['text']}'). Nothing was started.")
    else:
        job["validation"]["info"].append(
            f"SAP trial balance: the download states '{rp['text']}', which matches the reporting period "
            f"{job['period']}.")
        if rp["first_period"] != 1:
            job["validation"]["warnings"].append(
                f"SAP trial balance: this download starts at fiscal period {rp['first_period']}, not 01. Every "
                f"month supplied so far was pulled cumulatively from 01, and the RAW TB format assumes that; "
                f"a part-year pull would change what the monthly columns mean.")
    return (name, converted)


def validate_fullsap(job: dict, fbl3n, ke5z, sap_tb, budget) -> dict:
    v, errors = job["validation"], job["validation"]["errors"]
    slots = [("FBL3N export", fbl3n), ("KE5Z export", ke5z), ("SAP trial balance", sap_tb), ("Budget", budget)]
    ok = all([_file_hygiene(lbl, n, b, errors) for lbl, (n, b) in slots])
    if not ok:
        return _finish_validation(job)
    _check_duplicates([(lbl, b) for lbl, (_, b) in slots], errors)
    if errors:
        return _finish_validation(job)

    # Every uploaded file is stored and hashed FIRST, so the submission's own record lists all four of them even
    # when it is refused below without any of them being read.
    paths = {role: _record_input(job, role, label, name, b)
             for (role, _kind, label), (name, b) in zip(SAP_KINDS, (fbl3n, ke5z, sap_tb))}
    bud_path = _record_input(job, "budget", "Budget", budget[0], budget[1])
    # BEFORE the FBL3N / KE5Z / SAP TB checks: they take minutes on a real cumulative export, and none of their
    # work can change the answers below (2026-11-26 -- see preflight()).
    if not preflight(job):
        return _finish_validation(job, files_checked=False)

    # The SAP trial balance may be the raw SAP 'G/L Account Balances' download (RFSSLD00) rather than the
    # A:M sheet Finance prepare by hand. Convert it HERE, before any check reads it, so WF-0's own alias
    # check, the A:M contract check, the Budget probe and raw_tb_assembly all see the one layout this
    # project has validated. A file already in the A:M contract is passed through untouched (plan() -> None).
    # The upload itself is never modified: it stays on disk as raw-tb.source.xlsx with its own hash.
    sap_tb = _normalise_sap_tb(job, paths, sap_tb, errors)
    if errors:
        return _finish_validation(job)

    try:
        aliases = sap_header_aliases()
    except Exception:  # noqa: BLE001
        errors.append("WF-0's column definitions could not be loaded (SQL Server not reachable), so the SAP files "
                      "cannot be checked. Nothing was started; try again once the MIS services are running.")
        return _finish_validation(job)
    for (role, kind_name, label), (name, b) in zip(SAP_KINDS, (fbl3n, ke5z, sap_tb)):
        canonical = _canonical(kind_name, job["period"])
        source = {"fbl3n": "FBL3N", "ke5z": "KE5Z", "raw-tb": "RAW_TB"}[role]
        try:
            rep, matrix = input_layout.analyse_sap(b, source, aliases[source], scan_rows=CFG["header_scan_rows"],
                                                   what=label, return_matrix=True)
        except input_layout.LayoutError as e:
            errors.extend(e.problems)
            job.setdefault("layout", {})[label] = {"blocking": e.problems}
            continue
        job.setdefault("layout", {})[label] = rec = dict(rep)
        if rep["normalization_needed"]:
            b, meta = input_layout.sap_copy(b, rep, matrix=matrix)
            wf0_path = os.path.join(job_dir(job["job_id"]), "inputs", f"{role}.wf0.xlsx")
            with open(wf0_path, "xb") as f:
                f.write(b)
            rec.update(meta, result="WF-0 receives a copy with the leading title rows left out (all data unchanged)")
            v["info"].append(f"{label}: " + "; ".join(rep["actions"]) + ".")
            v["info"].append(f"{label}: source worksheet had {meta['source_rows']} row(s); {meta['copied_rows']} "
                             f"row(s) carried into the copy WF-0 receives (every row below the dropped title rows).")
        else:
            rec["result"] = "layout accepted by WF-0 as is; the uploaded file is used unchanged"
            v["info"].append(f"{label}: source worksheet had {rep['source_rows']} row(s); all of them are used, unchanged.")
        if role == "raw-tb":
            try:
                tb_rep = input_layout.analyse_raw_tb(b, rep["sheet"], plants=False, scan_rows=CFG["header_scan_rows"],
                                                     what=label)
                rec["raw_tb_columns"] = tb_rep["columns"]
                v["warnings"].extend(tb_rep["warnings"])
            except input_layout.LayoutError as e:
                errors.extend(e.problems)
                continue
        # WF-0's own intake rules, applied to the matrix analyse_sap has ALREADY read, instead of re-opening the
        # file and building the staging payload only to discard it (2026-11-26). The pre-check wants three facts --
        # row count, worksheet name, "is this really a <kind>" -- and mis_sap_stream.probe computes exactly those
        # from the same rules (mis_wf0_raw_tb.KIND, same key header, same scan_rows, same trailing-cell trimming).
        # Measured on the real September FBL3N: 84.3 s -> 0.4 s, and 36.0 MB of JSON no longer built at all. The
        # authoritative intake still runs, unchanged, inside WF-0.1 where its payload is actually used.
        k = mis_wf0_raw_tb.KIND[role]
        pr = mis_sap_stream.probe(matrix, k["key"], k["scan_rows"], mis_wf0_raw_tb._intake_norm,
                                  skip_rows=rep["drop_leading_rows"])
        if not pr["kind_ok"]:
            errors.append(f"{label}: this does not look like a {kind_name} export (no {k['key']!r} header in the "
                          f"first {k['scan_rows']} row(s)).")
            continue
        if pr["max_cells"] > mis_wf0_raw_tb.MAX_COLS:
            errors.append(f"{label}: a row has {pr['max_cells']} populated columns; at most "
                          f"{mis_wf0_raw_tb.MAX_COLS} are supported.")
            continue
        v["info"].append(f"{label}: {pr['rows_in_file']} rows on worksheet '{rep['sheet']}' "
                         f"(identified as {kind_name}).")
        # WF-0.1 blocks a posting with no usable Profit Centre, but only after it has parsed the whole
        # export -- minutes in, in a findings sheet. Apply WF-0.1's own rule to the matrix already read,
        # so Finance is told now, in plain words, with the document numbers. Same rows, same verdict,
        # nothing relaxed; see input_layout.profit_centre_check.
        pc_rep = input_layout.profit_centre_check(matrix, rep, source, label)
        if pc_rep is not None:
            rec["profit_centre"] = {k: pc_rep[k] for k in ("blank", "unapproved", "groups")}
            errors.extend(input_layout.profit_centre_messages(pc_rep))
            continue
        existing = os.path.join(CFG["input_dir"], canonical)
        if os.path.exists(existing):
            with open(existing, "rb") as f:
                same = sha256(f.read()) == sha256(b)
            if same:
                v["info"].append(f"{label}: an identical file was already submitted for {job['period']}; WF-0 will "
                                 f"reuse its recorded result rather than process it twice.")
            else:
                errors.append(f"{label}: a DIFFERENT {kind_name} file was already submitted for {job['period']} "
                              f"({canonical}). WF-0 accepts one SAP input set per period and never overwrites it. "
                              f"Contact the MIS administrator if this period's SAP exports must be replaced.")
    if errors:
        return _finish_validation(job)

    src = _budget_source_sheet(_sheetnames(budget[1]), "Budget", errors)
    if src is None:
        return _finish_validation(job)
    # Budget structure is checked by WF-1's own budget checks, on a scratch copy of the SAP TB with the
    # Budget attached. Only the budget checks are read here: the SAP TB has no plant columns yet, so the
    # RAW TB checks are run again, in full, on the assembled RAW TB before WF-1 is allowed to start.
    probe = os.path.join(job_dir(job["job_id"]), "budget_probe.xlsx")
    try:
        splice_budget_sheet.splice(paths["raw-tb"], bud_path, probe, source_sheet=src)
    except (SystemExit, Exception) as e:  # noqa: BLE001
        errors.append(f"Budget: could not be read for validation: {e}")
        return _finish_validation(job)
    with open(probe, "rb") as f:
        tb_sheet = _sheetnames(sap_tb[1])[0]
        res = _wf1_check(f.read(), tb_sheet, require_budget=True)
    v["checks"] = [c for c in res["checks"] if c["name"] in BUDGET_CHECKS]
    for c in v["checks"]:
        if not c["ok"]:
            errors.append("Budget: " + _explain(c))
    job["lineage"]["budget_source_sheet"] = src
    _period_warning(job, sap_tb[1], tb_sheet, "SAP trial balance")
    v["info"].append("The full RAW TB checks (all 15 WF-1 checks) run again on the RAW TB that WF-0.2 produces, "
                     "before WF-1 is allowed to start.")
    return _finish_validation(job)


# ---------------------------------------------------------------------------------------------
# execution
# ---------------------------------------------------------------------------------------------
def can_start(job: dict, acknowledged: bool) -> str | None:
    """None if the job may start; otherwise the reason it may not."""
    if job["state"] != "ready":
        return "This submission cannot be started (it is not in a validated, ready state)."
    if job["validation"]["warnings"] and not acknowledged:
        return "Please confirm you have reviewed the warnings before running."
    jobs = list_jobs(limit=10_000)
    for other in jobs:
        if other["job_id"] == job["job_id"] or is_superseded(other):         # a superseded run no longer counts as "already done"
            continue
        if other.get("fingerprint") == job["fingerprint"]:
            if other["state"] == "running":
                return "This exact submission (same mode, period and files) is already running."
            if other["state"] in ("completed", "review"):
                return (f"This exact submission (same mode, period and files) already completed on "
                        f"{other['created_utc'][:10]} (submission {other['job_id'][:8]}). Its final workbook is "
                        f"available from that submission; it is not re-run automatically.")
    # one ACTIVE run per reporting period: another submission for this period that is running, or the period's current report
    for other in jobs:
        if other["job_id"] != job["job_id"] and other["period"] == job["period"] and other["state"] == "running":
            return (f"Another run for {job['period']} is already in progress (submission {other['job_id'][:8]}). "
                    f"Only one run per reporting period can be active.")
    cur = period_current_report(job["period"], jobs, exclude=job["job_id"])
    if cur:
        return (f"A report for {job['period']} already exists (submission {cur['job_id'][:8]}, "
                f"{cur['created_utc'][:10]}). To produce a corrected one, first delete or supersede that run in Recent "
                f"submissions (a reason is required), then run again. Nothing is deleted - the earlier run stays on record.")
    return None


SQL_UNREACHABLE_BLOCK = ("SQL Server could not be asked whether another run for this reporting period exists, "
                         "so nothing was started.")


def period_block(period: str) -> str | None:
    """The database's own answer to 'may a run for this reporting period start now?' (mis.fn_period_run_block, R__19): None = yes, else a
    message for the Finance user. FAILS CLOSED: if SQL cannot be asked, the run does not start.

    The unreachable case returns the SQL_UNREACHABLE_BLOCK constant itself, so preflight() can tell 'the database says this
    period is blocked' (an answer, and a reason to refuse a submission before its files are read) apart from 'the database
    could not be asked' (not an answer: the file checks still run, and _run asks again and fails closed)."""
    try:
        rows = sql_rows("SELECT mis.fn_period_run_block(?, NULL) AS b", (period,))
    except Exception:  # noqa: BLE001
        return SQL_UNREACHABLE_BLOCK
    msg = (rows[0]["b"] if rows else None)
    return None if not msg else msg.split(": ", 1)[-1]


def is_superseded(job: dict) -> bool:
    """True once Finance has deleted/superseded this submission (run_lifecycle.supersede). Its original record is untouched."""
    return bool(job.get("supersession"))


def period_current_report(period: str, jobs: list[dict] | None = None, exclude: str | None = None) -> dict | None:
    """The period's CURRENT report: the newest submission of that period that finished with a published workbook (completed/review),
    provided it has not been deleted or superseded. If the newest finished submission WAS superseded the period has no current report
    (every older one predates it). None when the period has no finished submission."""
    jobs = list_jobs(limit=10_000) if jobs is None else jobs
    done = [j for j in jobs if j["period"] == period and j["state"] in ("completed", "review") and j["job_id"] != exclude]
    if not done:
        return None
    newest = max(done, key=lambda j: j.get("created_utc", ""))
    return None if is_superseded(newest) else newest


def start(job_id: str, acknowledged: bool) -> str | None:
    """Start a validated job in the background. Returns None on success, else a user-facing reason."""
    with _LOCK:
        job = load_job(job_id)
        if job is None:
            return "Unknown submission."
        reason = can_start(job, acknowledged)
        if reason:
            return reason
        if _ACTIVE["job_id"]:
            return (f"Another MIS run is in progress (submission {_ACTIVE['job_id'][:8]}). Only one run at a "
                    f"time is allowed; please wait for it to finish.")
        problems = services_check()
        if problems:
            return " ".join(problems)
        try:
            busy = sql_runs_in_progress()
        except Exception:  # noqa: BLE001
            busy = []
        if busy:
            return (f"A MIS orchestration started outside this application is still running ({busy[0]}). "
                    f"Please wait for it to finish.")
        _ACTIVE["job_id"] = job_id
        job["state"] = "running"
        job["started_utc"] = utcnow()
        job["acknowledged_warnings"] = bool(acknowledged)
        _link_replacement(job, "STARTED")
        save_job(job)
    threading.Thread(target=_run, args=(job_id,), daemon=True).start()
    return None


def _link_replacement(job: dict, stage: str) -> None:
    """A replacement run is linked to the submission it replaces, in SQL (append-only) as well as in its own record. Best effort: a
    failure to record the link never stops or fails the run - it is logged, and job['replaces'] still carries it."""
    orig = job.get("replaces")
    if not orig:
        return
    try:
        who, _ = actor()
        sql_call("EXEC mis.usp_run_replacement_link @original_job_id = ?, @replacement_job_id = ?, @stage = ?, "
                 "@replacement_state = ?, @replacement_master_run_id = ?, @actor = ?",
                 (orig, job["job_id"], stage, job.get("state") if stage == "FINISHED" else None,
                  (job.get("lineage") or {}).get("master_run_id") if stage == "FINISHED" else None, who))
    except Exception as e:  # noqa: BLE001
        log(job, f"WARNING: the link to the replaced run {orig[:8]} could not be recorded in SQL ({type(e).__name__}); "
                 f"this submission's own record still names it.")


def active_job_id() -> str | None:
    return _ACTIVE["job_id"]


def _n8n_env() -> dict:
    env = dict(os.environ)
    if not env.get("N8N_API_KEY") and os.path.exists(CFG["n8n_key_file"]):
        env["N8N_API_KEY"] = _read_secret(CFG["n8n_key_file"])
    return env


def run_process(cmd: list[str], on_line=None) -> tuple[int, str]:
    """Runs a driver, streaming its stdout lines to on_line. -> (returncode, combined output)."""
    proc = subprocess.Popen(cmd, cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", env=_n8n_env())
    out = []
    timed_out = threading.Event()

    def _kill():
        timed_out.set()
        proc.kill()

    watchdog = threading.Timer(CFG["subprocess_timeout"], _kill)
    watchdog.daemon = True
    watchdog.start()
    try:
        for line in proc.stdout:
            out.append(line)
            if on_line:
                try:
                    on_line(line.rstrip("\n"))
                except Exception:  # noqa: BLE001 -- progress display must never break the run
                    pass
        proc.wait()
    finally:
        watchdog.cancel()
    if timed_out.is_set():
        out.append("\nTIMEOUT: the driver exceeded the time limit and was stopped.\n")
        return (proc.returncode or 1), "".join(out)
    return proc.returncode, "".join(out)


def _write_input_zone(name: str, b: bytes) -> None:
    """Writes the Input-zone copy a run's own files are staged under. An existing identical file is a no-op.

    2026-11-26: a DIFFERENT existing file at this name is now OVERWRITTEN, not refused. This is only ever called
    from inside _run(), which already checked period_block() as its very first step - so by the time this runs,
    the reporting period is confirmed open for a fresh run (either nothing has run for it yet, or every earlier
    run was superseded/deleted). A content mismatch at this point is stale staging data from that superseded
    attempt (e.g. Finance re-running the month with a corrected SAP export under the same canonical name,
    MIS_FBL3N_<period>.xlsx etc.) - not a conflict to block on. The published OUTPUT workbook keeps its own,
    separate, genuinely-immutable never-overwrite rule (File Service ALREADY_EXISTS, see _friendly()) - that
    protects a finished deliverable; this is only transient upload staging for WF-0/WF-1 to read."""
    path = os.path.join(CFG["input_dir"], name)
    if os.path.exists(path):
        with open(path, "rb") as f:
            if sha256(f.read()) == sha256(b):
                return
    with open(path, "wb") as f:
        f.write(b)


def _verify_served(name: str, expected_sha: str) -> None:
    st, body = fas_get("input", name, metadata=True)
    if st != 200:
        raise RuntimeError(f"the File Service cannot see the prepared input {name} (HTTP {st})")
    meta = json.loads(body)
    if str(meta.get("sha256", "")).lower() != expected_sha:
        raise RuntimeError(f"the File Service's SHA-256 for {name} does not match the prepared file")


def _friendly(raw: str) -> str:
    if "50636" in raw or "already has a DIFFERENT frozen rate on file" in raw:
        return ("This month already has its USD rate locked in from an earlier run, and a different rate was "
                "entered this time. Leave the FX rate blank, or enter the same rate as before, then submit again.")
    if "ALREADY_EXISTS" in raw:
        return ("A report with this exact name already exists and the system never overwrites a published report. "
                "Nothing was lost. Ask the MIS administrator to review this submission's evidence folder.")
    if "INPUT_MISSING" in raw:
        return "WF-0 could not find all three SAP files in the MIS input folder. Nothing was processed."
    if "NOT released" in raw or "NOT_RELEASED" in raw:
        return ("WF-0.2 did not release the RAW TB (its reconciliation or validation did not pass), so the MIS "
                "engine was not started. The WF-0 validation sheet lists the reasons.")
    if "Connection refused" in raw or "URLError" in raw or "timed out" in raw:
        return "A MIS service stopped responding during the run. Ask the MIS administrator to check the services."
    if "TIMEOUT" in raw:
        return "The run took longer than the 30-minute limit and was stopped."
    return "The run stopped with a technical error. Share the technical detail below with the MIS administrator."


def _poll_progress(job: dict, stop: threading.Event, since_utc: str) -> None:
    """Real backend state only: the WF-6 master opened after this job started, and its recorded children."""
    since = datetime.datetime.strptime(since_utc, "%Y-%m-%dT%H:%M:%SZ")
    while not stop.wait(CFG["poll_seconds"]):
        try:
            m = sql_rows("SELECT TOP 1 run_id, status, chain_completed, failure_count, review_count, output_published "
                         "FROM calc.wf6_result WHERE started_utc >= ? ORDER BY started_utc DESC", (since,))
            if not m:
                continue
            m = m[0]
            kids = sql_rows("SELECT workflow_code, raw_status, verdict FROM calc.wf6_child_run WHERE run_id = ? "
                            "ORDER BY sequence_no", (m["run_id"],))
            with _JOB_LOCK:
                job["lineage"]["master_run_id"] = m["run_id"]
                done = [k["workflow_code"] for k in kids]
                job["lineage"]["children_progress"] = [{"workflow": k["workflow_code"], "status": k["raw_status"],
                                                        "verdict": k["verdict"]} for k in kids]
                nxt = next((c for c in CHILD_ORDER if c not in done), None)
                if nxt:
                    detail = (f"Master run {m['run_id']}: completed {', '.join(done) or 'none yet'}; now running {nxt}.")
                    job["stages"]["calculation"]["detail"] = detail
                elif job["stages"]["calculation"]["state"] == "running":
                    job["stages"]["calculation"].update(state="done", finished_utc=utcnow(),
                                                        detail=f"Master run {m['run_id']}: WF-1 to WF-5 recorded.")
                    job["stages"]["publication"].update(state="running", started_utc=utcnow(),
                                                        detail="Building, publishing and verifying the final workbook.")
                save_job(job)
        except Exception:  # noqa: BLE001 -- progress display only
            continue


def wf0_command(req_path: str, out_dir: str, tag: str) -> list[str]:
    # `--gen` is defined on each SUBCOMMAND of mis_wf0_live.py, so it must follow `run` (found live
    # 2026-11-14: '--gen v2 run' is rejected by argparse). Pinned by a test against the real parser.
    return [sys.executable, "-I", "-B", CFG["wf0_driver"], "run", "--requests", req_path, "--out", out_dir,
            "--tag", tag, "--gen", "v2"]


def e2e_command(tag: str, period: str, input_name: str, out_dir: str, sheet: str, require_budget: str) -> list[str]:
    return [sys.executable, "-I", "-B", CFG["e2e_script"], tag, period, input_name, out_dir, sheet, require_budget]


def wf0_input_path(job: dict, role: str) -> str:
    """the WF-0 copy (leading title rows left out) when one was made at validation, else the original upload"""
    p = os.path.join(job_dir(job["job_id"]), "inputs", f"{role}.wf0.xlsx")
    return p if os.path.exists(p) else os.path.join(job_dir(job["job_id"]), "inputs", f"{role}.xlsx")


def _run_phase0(job: dict) -> bytes:
    """WF-0.1 -> WF-0.2 via the existing v2 driver; returns the verified RELEASED WF-0.2 output bytes."""
    jd = job_dir(job["job_id"])
    set_stage(job, "phase0", "running", "Copying the SAP exports to the MIS input folder.")
    for role, kind_name, _ in SAP_KINDS:
        with open(wf0_input_path(job, role), "rb") as f:
            _write_input_zone(_canonical(kind_name, job["period"]), f.read())
    req_path = os.path.join(jd, "wf0_request.json")
    with open(req_path, "w", encoding="utf-8") as f:
        json.dump({"requests": [{"id": "UI-" + job["job_id"][:8], "workflow": "WF-0.2", "period": job["period"],
                                 "mode": CFG["wf0_mode"], "data_classification": CFG["wf0_data_classification"],
                                 "submission_label": ""}]}, f, indent=1)
    tag = "wf0-" + job["job_id"][:8]
    set_stage(job, "phase0", "running", "Running WF-0.1 (SAP input processing) and WF-0.2 (RAW TB build, reconciliation, release).")
    rc, out = run_process(wf0_command(req_path, jd, tag))
    job["phase0_output_tail"] = out[-4000:]
    if rc != 0:
        raise PhaseError("phase0", _friendly(out), out[-3000:])
    with open(os.path.join(jd, f"live_{tag}.json"), encoding="utf-8") as f:
        ev = json.load(f)
    resp = ev["responses"][0]
    body = resp.get("body")
    body = body[-1] if isinstance(body, list) and body else body
    if resp.get("http") != 200 or not isinstance(body, dict):
        raise PhaseError("phase0", "WF-0 ended with a technical error. Nothing downstream was started.",
                         json.dumps(resp, default=str)[:3000])
    job["lineage"].update(wf0_run_id=body.get("run_id"), wf0_status=body.get("status"), wf0_action=body.get("action"),
                          wf0_output_file=body.get("output_file_name"), wf0_output_sha256=body.get("output_sha256"))
    if not body.get("proceed") or not body.get("output_file_name"):
        raise PhaseError("phase0", _friendly("NOT released") + f" WF-0 said: {body.get('message') or body.get('status')}",
                         json.dumps(body, default=str)[:3000])
    st, wf0_bytes = fas_get("output", body["output_file_name"])
    if st != 200:
        raise PhaseError("phase0", f"The WF-0.2 RAW TB could not be read back from the File Service (HTTP {st}).", "")
    if body.get("output_sha256") and sha256(wf0_bytes) != str(body["output_sha256"]).lower():
        raise PhaseError("phase0", "The WF-0.2 RAW TB read back from the File Service does not match its recorded "
                                   "SHA-256. It was NOT used.", "")
    with open(os.path.join(jd, body["output_file_name"]), "xb") as f:
        f.write(wf0_bytes)
    set_stage(job, "phase0", "done", f"WF-0.2 run {body.get('run_id')}: {body.get('status')}, released; "
                                     f"{body['output_file_name']} verified (SHA-256).")
    return wf0_bytes


def _prepare_fullsap(job: dict, wf0_bytes: bytes) -> None:
    jd = job_dir(job["job_id"])
    set_stage(job, "prepare", "running", "Assembling the RAW TB from the SAP trial balance and the WF-0.2 output.")
    with open(wf0_input_path(job, "raw-tb"), "rb") as f:          # exactly the bytes WF-0 processed
        tb_bytes = f.read()
    try:
        assembled, report = raw_tb_assembly.assemble(tb_bytes, wf0_bytes)
    except raw_tb_assembly.AssemblyError as e:
        raise PhaseError("prepare", f"The WF-0.2 RAW TB could not be handed to WF-1: {e}", "")
    if report["wf0_run_id"] != job["lineage"].get("wf0_run_id"):
        raise PhaseError("prepare", "The WF-0.2 output belongs to a different run than the one just executed.", "")
    job["lineage"]["assembly"] = report
    asm_path = os.path.join(jd, "assembled_raw_tb.xlsx")
    with open(asm_path, "xb") as f:
        f.write(assembled)
    combined_path = os.path.join(jd, "prepared_raw_tb.xlsx")
    try:
        splice_budget_sheet.splice(asm_path, os.path.join(jd, "inputs", "budget.xlsx"), combined_path,
                                   source_sheet=job["lineage"].get("budget_source_sheet", BUDGET_SHEET))
    except (SystemExit, Exception) as e:  # noqa: BLE001
        raise PhaseError("prepare", f"The Budget could not be attached to the assembled RAW TB: {e}", "")
    with open(combined_path, "rb") as f:
        combined = f.read()
    res = _wf1_check(combined, raw_tb_assembly.OUTPUT_SHEET, require_budget=True)
    job["lineage"]["assembled_wf1_checks"] = res["checks"]
    if not res["validation_ok"]:
        bad = "; ".join(_explain(c) for c in res["checks"] if not c["ok"]) or res.get("error", "")
        raise PhaseError("prepare", f"The RAW TB produced by WF-0.2 did not pass WF-1's input checks: {bad}", "")
    job["prepared_input"] = {"path": combined_path, "sha256": sha256(combined), "bytes": len(combined),
                             "sheet": raw_tb_assembly.OUTPUT_SHEET, "require_budget": "1"}


class PhaseError(Exception):
    def __init__(self, phase, message, detail):
        super().__init__(message)
        self.phase, self.message, self.detail = phase, message, detail


def _run(job_id: str) -> None:
    job = load_job(job_id)
    stop = threading.Event()
    restore_rate = None
    try:
        # FIRST, before anything is created, changed or run: one active run / one current report per reporting period. This is the shared
        # execution path of the UI AND the headless runner (which calls _run directly, bypassing start()/can_start), so the rule cannot be
        # sidestepped there. SQL (mis.usp_wf6_open) enforces the same rule again as the hard stop for any other caller.
        blocked = period_block(job["period"])
        if blocked:
            raise PhaseError("prepare", blocked, "")
        # the rate is set for THIS run only and restored afterwards, so one month's rate never leaks into the next run
        plan = job.get("usd_rate_plan") or {}
        before = current_usd_rate()
        frozen = frozen_usd_rate(job["period"])
        if frozen and plan.get("use") and not _same_rate(frozen[0], plan["use"]):
            raise PhaseError("prepare", f"The USD rate for {job['period']} was locked at {float(frozen[0]):g} after these "
                                        f"files were checked. Please check the files again.", "")
        if plan.get("use") and not _same_rate(before, plan["use"]):
            set_usd_rate(plan["use"])
            restore_rate = before
            log(job, f"USD rate set to {plan['use']} for this run (was {before}; restored afterwards).")

        if job["mode"] == "fullsap":
            wf0_bytes = _run_phase0(job)
            _prepare_fullsap(job, wf0_bytes)
        else:
            set_stage(job, "prepare", "running", "Re-checking the validated RAW TB.")

        # one hand-off for both modes: the exact validated bytes, under a unique mode-tagged name
        p = job["prepared_input"]
        with open(p["path"], "rb") as f:
            combined = f.read()
        if sha256(combined) != p["sha256"]:
            raise PhaseError("prepare", "The prepared RAW TB changed after validation. It was NOT used.", "")
        mode_tag = "DIRECT" if job["mode"] == "direct" else "FULLSAP"
        input_name = f"MIS_RAWTB_{mode_tag}_{job['period']}_{job_id[:8]}.xlsx"
        _write_input_zone(input_name, combined)
        _verify_served(input_name, p["sha256"])
        p["input_zone_name"] = input_name
        set_stage(job, "prepare", "done", f"{input_name} placed in the MIS input folder; the File Service's SHA-256 "
                                          f"matches ({p['sha256'][:16]}...).")

        if job.get("manual_upload"):                 # the Manual Entries file checked with this submission becomes the period's newest version
            import manual_store
            mu = manual_store.commit_job_upload(job)
            save_job(job)
            log(job, f"Manual Entries for {job['period']}: '{mu['filename']}' " + (f"is already stored as input set {mu['set_id']}; reused."
                if mu.get("reused") else f"saved as new input set {mu['set_id']} ({mu.get('history_count', 0)} earlier-month Sales Register entries kept from SQL)."))
        record_budget_format(job)
        mi = ensure_manual_set(job)
        if mi.get("origin") == "CARRIED_FORWARD":
            log(job, f"Manual Entries for {job['period']}: input set {mi['set_id']}, values carried forward from "
                     f"{mi.get('carried_from')}. Confirm or overtype them in the Manual Entries tab of the workbook you download.")
        elif mi.get("origin") == "EMPTY":
            log(job, f"Manual Entries for {job['period']}: input set {mi['set_id']} - no earlier month on file, so every manual input "
                     f"starts at 0. Enter this month's values in the Manual Entries tab of the workbook you download.")
        else:
            log(job, f"Manual Entries for {job['period']}: using input set {mi['set_id']}.")
        set_stage(job, "calculation", "running", "Running WF-4 once on its own to stage its output for WF-5.")
        tag = f"UI{mode_tag}-{job['period'].replace('-', '')}-{job_id[:8]}"
        e2e_dir = os.path.join(job_dir(job_id), "e2e")
        since = utcnow()
        poller = threading.Thread(target=_poll_progress, args=(job, stop, since), daemon=True)
        poller.start()

        def on_line(line):
            if "mis_wf6_live.py" in line and line.startswith(">>>"):
                with _JOB_LOCK:
                    job["stages"]["calculation"]["detail"] = "Running the WF-6 master orchestration (WF-1 to WF-5)."
                    save_job(job)
            m = re.match(r"WF-4 run_id=(\S+)", line)
            if m:
                with _JOB_LOCK:
                    job["lineage"]["wf4_prestage_run_id"] = m.group(1)
                    save_job(job)

        rc, out = run_process(e2e_command(tag, job["period"], input_name, e2e_dir, p["sheet"], p["require_budget"]),
                              on_line=on_line)
        stop.set()
        poller.join(timeout=10)
        job["e2e_output_tail"] = out[-6000:]
        master = _master_record(job)
        if rc != 0:
            chain_done = bool((master or {}).get("chain_completed")) or job["stages"]["calculation"]["state"] == "done"
            if chain_done and job["stages"]["calculation"]["state"] != "done":
                set_stage(job, "calculation", "done", f"Master run {master['run_id']}: WF-1 to WF-5 recorded.")
            reason = (master or {}).get("failure_reason") or ""
            msg = _friendly(out)
            if chain_done and not (master or {}).get("output_published"):
                msg = ("All MIS calculations (WF-1 to WF-5) finished, but the final workbook could not be prepared or "
                       "published, so no workbook is offered. " + msg)
            raise PhaseError("publication" if chain_done else "calculation",
                             msg + (f" Recorded reason: {reason}" if reason else ""), out[-3000:])

        with open(os.path.join(e2e_dir, f"e2e_{tag.lower()}_summary.json"), encoding="utf-8") as f:
            summary = json.load(f)
        job["lineage"]["wf4_prestage_run_id"] = summary.get("wf4_run_id")
        job["lineage"]["master_run_id"] = summary["wf6_run_id"]
        master = _master_record(job)
        if job["stages"]["calculation"]["state"] != "done":
            set_stage(job, "calculation", "done", f"Master run {summary['wf6_run_id']}: WF-1 to WF-5 recorded.")
        st, content = fas_get("output", summary["final_output_file"])
        if st != 200 or sha256(content) != str(master["output_sha256"]).lower():
            raise PhaseError("publication", "The final workbook could not be read back with a matching SHA-256, so it "
                                            "is not offered for download.", f"HTTP {st}")
        final_path = os.path.join(job_dir(job_id), summary["final_output_file"])
        with open(final_path, "xb") as f:
            f.write(content)
        job["result"] = {**master, "final_path": final_path}
        set_stage(job, "publication", "done", f"{summary['final_output_file']} published and verified "
                                              f"(SHA-256 {master['output_sha256'][:16]}...).")
        job["state"] = {"PASS": "completed", "REVIEW": "review"}.get(master["status"], "failed")
        if job["state"] == "failed":
            job["error"] = {"phase": "publication", "message": f"WF-6 finished with status {master['status']}.",
                            "detail": master.get("failure_reason") or ""}
    except PhaseError as e:
        stop.set()
        _fail(job, e.phase, e.message, e.detail)
    except Exception as e:  # noqa: BLE001
        stop.set()
        phase = next((k for k, s in job["stages"].items() if s["state"] == "running"), "prepare")
        _fail(job, phase, _friendly(str(e)) + f" ({e})", traceback.format_exc()[-3000:])
    finally:
        if restore_rate is not None:
            try:
                set_usd_rate(restore_rate)
                log(job, f"USD rate restored to {restore_rate}.")
            except Exception as e:  # noqa: BLE001
                log(job, f"WARNING: could not restore the USD rate to {restore_rate}: {e}")
        job["finished_utc"] = utcnow()
        _link_replacement(job, "FINISHED")
        save_job(job)
        with _LOCK:
            _ACTIVE["job_id"] = None


def _master_record(job: dict) -> dict | None:
    rid = job["lineage"].get("master_run_id")
    if not rid:
        return None
    try:
        rows = sql_rows("SELECT run_id, reporting_period, status, chain_completed, chain_halted_at, failure_count, "
                        "failure_reason, review_count, output_file, output_sha256, output_published, business_validated "
                        "FROM calc.wf6_result WHERE run_id = ?", (rid,))
        kids = sql_rows("SELECT workflow_code, child_run_id, raw_status, verdict, business_validated "
                        "FROM calc.wf6_child_run WHERE run_id = ? ORDER BY sequence_no", (rid,))
    except Exception:  # noqa: BLE001
        return None
    if not rows:
        return None
    rec = {k: (bool(v) if k in ("chain_completed", "output_published", "business_validated") and v is not None else v)
           for k, v in rows[0].items()}
    job["lineage"]["children"] = [{"workflow": k["workflow_code"], "run_id": k["child_run_id"], "status": k["raw_status"],
                                   "verdict": k["verdict"]} for k in kids]
    return rec


def _fail(job: dict, phase: str, message: str, detail: str) -> None:
    job["state"] = "failed"
    job["error"] = {"phase": phase, "message": message, "detail": detail}
    if phase in job["stages"]:
        job["stages"][phase]["state"] = "failed"
        job["stages"][phase]["finished_utc"] = utcnow()
    for s in job["stages"].values():
        if s["state"] == "running":
            s["state"] = "failed"
    master = _master_record(job)
    if master:
        job["result"] = master
