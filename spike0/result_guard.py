"""Fail-closed validation of Excel job result files. A result is trusted only if EVERY check passes.
Rejects: missing/empty/malformed JSON, wrong job, non-OK status (unless the caller expects a failure), PIDs inconsistent
with the safety record, missing refresh evidence, paths outside the isolated workspace, stale results, bad output copies.
Never prints cell contents (only counts/names/codes)."""
import os, json, hashlib, zipfile, datetime, sys
sys.dont_write_bytecode = True
from spike0_common import ROOT

JOBS = os.path.join(ROOT, "jobs")
OUT = os.path.join(JOBS, "out")
WORK = os.path.join(JOBS, "work")


def inside_workspace(path):
    try:
        rp = os.path.realpath(path)
    except Exception:
        return False
    root = os.path.realpath(ROOT)
    return rp == root or rp.startswith(root + os.sep)


def sha256(path, n=24):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()[:n]


def _ts(s):
    return datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))


class Guard:
    def __init__(self):
        self.findings = []

    def check(self, name, ok, detail=""):
        self.findings.append({"check": name, "ok": bool(ok), "detail": detail if not ok else ""})
        return bool(ok)

    @property
    def ok(self):
        return all(f["ok"] for f in self.findings) and len(self.findings) > 0

    def failed(self):
        return [f for f in self.findings if not f["ok"]]


def load_result(job, out_dir=None):
    """returns (result_dict|None, Guard). Fails closed on anything unexpected."""
    g = Guard()
    path = os.path.join(out_dir or OUT, f"{job}.result.json")
    g.check("result_path_inside_workspace", inside_workspace(path), path)
    g.check("result_file_exists", os.path.isfile(path), "missing result file")
    if not g.ok:
        return None, g
    g.check("result_file_not_empty", os.path.getsize(path) > 10, "empty file")
    try:
        with open(path, encoding="utf-8") as f:
            j = json.load(f)
    except Exception as e:
        g.check("result_json_wellformed", False, type(e).__name__)
        return None, g
    g.check("result_is_object", isinstance(j, dict), type(j).__name__)
    if not isinstance(j, dict):
        return None, g
    g.check("job_name_matches", j.get("job") == job, f"{j.get('job')!r}")
    return j, g


def validate(job, j, g, *, input_name=None, expect="OK", require_refresh=False, require_dump_keys=(), passes=None, require_copy=True, out_dir=None):
    """expect='OK' => status must be OK; any other value => status must equal that exact failure status (negative tests)."""
    g.check("status_expected", j.get("status") == expect, f"status={j.get('status')!r} expected={expect!r}")
    for k in ("started_utc", "finished_utc", "preexisting_excel_pids", "new_excel_pid", "excel_build", "steps"):
        g.check(f"field_present:{k}", k in j and j[k] is not None, "missing")
    if not g.ok and expect == "OK":
        return g
    # --- process-safety record
    pre = j.get("preexisting_excel_pids")
    pre = [pre] if isinstance(pre, int) else (pre or [])
    new = j.get("new_excel_pid")
    g.check("new_pid_is_int_gt0", isinstance(new, int) and new > 0, repr(new))
    g.check("new_pid_not_preexisting", new not in pre, f"new={new} pre={pre}")
    still = j.get("preexisting_pids_still_alive")
    still = [still] if isinstance(still, int) else (still or [])
    g.check("preexisting_excel_unchanged", sorted(still) == sorted(pre), f"alive={still} pre={pre}")
    g.check("new_excel_process_exited", j.get("new_pid_exited") is True, repr(j.get("new_pid_exited")))
    g.check("no_forced_kill_needed", not j.get("new_pid_force_killed"), "Excel had to be force-killed (PID only)")
    # --- timing sanity + staleness
    try:
        t0, t1 = _ts(j["started_utc"]), _ts(j["finished_utc"])
        g.check("time_order", t1 >= t0, "finished before started")
    except Exception:
        g.check("time_parse", False, "bad timestamps")
    resfile = os.path.join(out_dir or OUT, f"{job}.result.json")
    if input_name:
        inp = os.path.join(WORK, input_name)
        g.check("input_inside_workspace", inside_workspace(inp), inp)
        g.check("input_exists", os.path.isfile(inp), inp)
        if os.path.isfile(inp) and os.path.isfile(resfile):
            g.check("result_not_older_than_input", os.path.getmtime(resfile) >= os.path.getmtime(inp) - 1, "stale result (older than its input)")
    if expect != "OK":
        return g
    steps = j.get("steps") or {}
    pb, pa = steps.get("pivots_before"), steps.get("pivots_after")
    g.check("pivots_before_listed", isinstance(pb, list) and len(pb) > 0, "no pivots reported before")
    g.check("pivots_after_listed", isinstance(pa, list) and len(pa) > 0, "no pivots reported after")
    if require_refresh and isinstance(pb, list) and isinstance(pa, list):
        by = {p["name"]: p for p in pb}
        advanced = 0
        for p in pa:
            b = by.get(p["name"])
            if b and p.get("cache_refresh_date") and b.get("cache_refresh_date") and p["cache_refresh_date"] > b["cache_refresh_date"]:
                advanced += 1
        g.check("every_pivot_cache_refresh_date_advanced", advanced == len(pa) and len(pa) > 0, f"{advanced}/{len(pa)} caches advanced")
        rp = steps.get("refresh_passes")
        g.check("refresh_pass_evidence_present", isinstance(rp, list) and len(rp) >= 1, "no refresh_passes evidence")
        if passes is not None:
            g.check("expected_refresh_pass_count", isinstance(rp, list) and len(rp) == passes, f"{len(rp) if isinstance(rp, list) else None} != {passes}")
    dump = steps.get("dump") or {}
    for k in require_dump_keys:
        g.check(f"dump_key:{k}", isinstance(dump.get(k), list) and len(dump[k]) > 0, "missing or empty dump range")
    if require_copy:
        oc = j.get("out_copy")
        g.check("out_copy_recorded", bool(oc), "no out_copy")
        if oc:
            g.check("out_copy_inside_workspace", inside_workspace(oc), "path outside workspace")
            ok_file = os.path.isfile(oc) and os.path.getsize(oc) > 1000
            g.check("out_copy_exists", ok_file, "missing/small")
            if ok_file:
                try:
                    z = zipfile.ZipFile(oc)
                    g.check("out_copy_zip_integrity", z.testzip() is None, "corrupt zip")
                    g.check("out_copy_has_pivot_parts", any(n.startswith("xl/pivotTables/pivotTable") for n in z.namelist()), "no pivot parts in saved copy")
                except Exception as e:
                    g.check("out_copy_is_xlsx", False, type(e).__name__)
    return g
