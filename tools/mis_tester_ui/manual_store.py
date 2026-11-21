"""Manual Entries for the Finance UI (2026-11-20): the saved values, the downloadable template, and the upload -> SQL path.

Persistence is the existing input-set model, nothing new: one IMMUTABLE set per accepted upload (ctl.manual_input_set / _value), the newest
set of a period is the one a run uses, every upload is kept (that is the version history), and the engine records which set each WF-4 run
used (calc.wf4_result.manual_input_set_id). `save_upload` calls the existing loader mis.usp_manual_input_load; the Sales Register history
of earlier months is composed THERE (in SQL), never re-uploaded.

The file is an optional field of the run forms (Full MIS / Direct RAW TB). It is CHECKED when the files are checked (`check_upload`, kept with
the run's other inputs) and SAVED to SQL when the run starts (`commit_job_upload`).

Locking (the amendment path): once a period has a CURRENT report - a finished run that has not been deleted or superseded - its Manual
Entries are not replaced behind that report's back. To change them, supersede that run first (reason required), then upload. Nothing is
overwritten either way: a new upload is a new version.

Labels come from the builder's own table (mis_wf6a_manual_entries.LABELS), so these pages can never show a different wording from the tab.
"""
from __future__ import annotations

import re
import sys

import manual_input_file
import manual_template
import pipeline

sys.path.insert(0, pipeline.REPO if hasattr(pipeline, "REPO") else "")


class ManualError(ValueError):
    """A message safe to show to the Finance user."""


def check_period(period: str) -> str:
    if not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", period or ""):
        raise ManualError("Reporting period must look like 2026-07.")
    return period


def _labels() -> dict:
    try:
        import mis_wf6a_manual_entries as me
        return {k: v[0] for k, v in me.LABELS.items()}
    except Exception:  # noqa: BLE001  - the page still works, showing the keys
        return {}


def sets(period: str) -> list[dict]:
    """Every accepted version of the period, newest first. The newest one is the one a run uses."""
    check_period(period)
    return pipeline.sql_rows(
        "SELECT set_id, reporting_period, source_file, source_sha256, value_count, loaded_by, loaded_utc, origin, carried_from "
        "FROM ctl.manual_input_set WHERE reporting_period = ? ORDER BY set_id DESC", (period,))


def view(period: str) -> list[dict]:
    """The values of the period's latest accepted set, one row per input, with the wording from the builder."""
    check_period(period)
    rows = pipeline.sql_rows("EXEC mis.usp_manual_input_values @reporting_period = ?", (period,))
    labels = _labels()
    out = []
    for r in rows:
        amt = r["amount"]
        out.append({"key": r["input_key"], "label": labels.get(r["input_key"], r["input_key"]),
                    "amount": None if amt is None else float(amt), "set_id": r["set_id"],
                    "source_file": r["source_file"], "loaded_by": r["loaded_by"], "loaded_utc": r["loaded_utc"],
                    "origin": r.get("origin"), "carried_from": r.get("carried_from")})
    return out


# ----------------------------------------------------------------------------------------------------------------------
# template
# ----------------------------------------------------------------------------------------------------------------------
def template_inputs(period: str) -> list[dict]:
    """The values the template shows: the period's own latest set if it has one, else the latest EARLIER month's carried forward
    (labelled as such in the tab), else nothing. Read-only - downloading a template never writes to SQL."""
    check_period(period)
    rows = pipeline.sql_rows("EXEC mis.usp_manual_input_values @reporting_period = ?", (period,))
    if rows:
        return rows
    prev = pipeline.manual_previous_period(period)
    if not prev:
        return []
    return [{**r, "origin": "CARRIED_FORWARD", "carried_from": prev, "set_id": None}
            for r in pipeline.sql_rows("EXEC mis.usp_manual_input_values @reporting_period = ?", (prev,))]


def template(period: str) -> tuple[str, bytes]:
    check_period(period)
    try:
        rate = pipeline.frozen_usd_rate(period)
    except Exception:  # noqa: BLE001
        rate = None
    return manual_template.template_name(period), manual_template.build(period, template_inputs(period), rate[0] if rate else None)


# ----------------------------------------------------------------------------------------------------------------------
# upload
# ----------------------------------------------------------------------------------------------------------------------
def history(period: str) -> dict:
    """{input_key: amount} of the Sales Register re-allocation SQL already holds for months BEFORE `period` (what an upload may only repeat)."""
    check_period(period)
    prev = pipeline.manual_previous_period(period)
    if not prev:
        return {}
    out = {}
    for r in pipeline.sql_rows("EXEC mis.usp_manual_input_values @reporting_period = ?", (prev,)):
        m = manual_input_file.realloc_month(r["input_key"])
        if m and m < period and r["amount"] is not None:
            out[r["input_key"]] = float(r["amount"])
    return out


def lock_reason(period: str, ignore_job: str | None = None) -> str | None:
    """Why this period's Manual Entries cannot be replaced right now, or None. The amendment path is: supersede the current report first."""
    cur = pipeline.period_current_report(period, exclude=ignore_job)
    if cur:
        return (f"A report for {period} has already been produced (submission {cur['job_id'][:8]}, {cur['created_utc'][:10]}), and it was "
                f"calculated from the Manual Entries on file. To change them, first delete or supersede that run in Recent submissions "
                f"(a reason is required), then upload the corrected Manual Entries and run {period} again.")
    if pipeline.active_job_id() and pipeline.active_job_id() != ignore_job:
        active = pipeline.load_job(pipeline.active_job_id())
        if active and active.get("period") == period:
            return f"A run for {period} is in progress. Wait for it to finish before uploading Manual Entries for that month."
    return None


def check_upload(period: str, filename: str, data: bytes | None, ignore_job: str | None = None) -> dict:
    """Validate an uploaded file for `period` WITHOUT saving anything. -> the reader's result plus {"errors": [...]} merged with the lock.
    Nothing here writes to SQL or to disk."""
    check_period(period)
    errors: list[str] = []
    if not data or not filename:
        return {"ok": False, "errors": ["No Manual Entries file was uploaded."], "warnings": [], "info": [], "values": [], "period": None}
    if not pipeline._file_hygiene("Manual Entries", filename, data, errors):
        return {"ok": False, "errors": errors, "warnings": [], "info": [], "values": [], "period": None}
    res = manual_input_file.parse(data, period, history(period))
    reason = lock_reason(period, ignore_job)
    if reason:
        res["errors"].insert(0, reason)
        res["ok"] = False
    # the same numbers as the month before is allowed but must be a conscious act: say so
    try:
        prev = pipeline.manual_previous_period(period)
        if res["ok"] and prev:
            before = {r["input_key"]: r["amount"] for r in pipeline.sql_rows("EXEC mis.usp_manual_input_values @reporting_period = ?", (prev,))}
            req = [v for v in res["values"] if v["key"] in manual_input_file.REQUIRED_KEYS]
            if req and all(before.get(v["key"]) is not None and abs(float(before[v["key"]]) - v["amount"]) < 1e-6 for v in req):
                res["warnings"].append(f"Every required value is identical to {prev}'s. If that is not intended, you may have uploaded last month's file.")
    except Exception:  # noqa: BLE001 - a comparison aid only
        pass
    return res


def commit_job_upload(job: dict) -> dict | None:
    """Called when a run STARTS: store the Manual Entries file that was checked with this submission as a NEW version of the period's input
    set (mis.usp_manual_input_load), then the run's own ensure_manual_set finds it and reuses it. Re-checks everything first - the file, the
    period, the history and the lock may have moved since the files were checked. Identical to the latest version already stored (same
    SHA-256, uploaded) -> reused, no duplicate version. Raises pipeline.PhaseError (nothing saved) when it can no longer be accepted."""
    mu = job.get("manual_upload")
    if not mu:
        return None
    import json
    period = job["period"]
    entry = next((i for i in job["inputs"] if i["role"] == "manual"), None)
    if not entry:
        raise pipeline.PhaseError("prepare", "The Manual Entries file of this submission is missing. Nothing was saved or run.", "")
    with open(entry["stored_path"], "rb") as f:
        data = f.read()
    if pipeline.sha256(data) != entry["sha256"]:
        raise pipeline.PhaseError("prepare", "The Manual Entries file changed after it was checked. It was NOT used.", "")
    latest = pipeline.sql_rows("SELECT TOP (1) set_id, source_sha256, origin FROM ctl.manual_input_set WHERE reporting_period = ? ORDER BY set_id DESC", (period,))
    if latest and latest[0]["origin"] == "UPLOAD" and str(latest[0]["source_sha256"]).strip().lower() == entry["sha256"]:
        mu.update(set_id=int(latest[0]["set_id"]), reused=True)
        return mu
    res = check_upload(period, entry["original_name"], data, ignore_job=job["job_id"])
    if not res["ok"]:
        raise pipeline.PhaseError("prepare", "The Manual Entries file can no longer be accepted: " + " ".join(res["errors"]), "")
    who, basis = pipeline.actor()
    payload = json.dumps([{"key": v["key"], "amount": v["amount"]} for v in res["values"]])
    try:
        rows = pipeline.sql_call(
            "EXEC mis.usp_manual_input_load @reporting_period = ?, @source_file = ?, @source_sha256 = ?, @loaded_by = ?, "
            "@identity_basis = ?, @values = ?, @origin = 'UPLOAD'",
            (period, entry["original_name"], entry["sha256"], who, basis, payload))
    except Exception as e:  # noqa: BLE001
        msg = " ".join(str(a) for a in e.args)
        hit = re.search(r"(mis\.usp_manual_input_load:[^\[]+)", msg)
        raise pipeline.PhaseError("prepare", (hit.group(1).strip() if hit else "The Manual Entries could not be saved to SQL Server.")
                                  + " Nothing was run.", msg[-300:]) from e
    r = rows[0]
    mu.update(set_id=int(r["set_id"]), reused=False, uploaded_count=int(r.get("uploaded_count", r["value_count"])),
              history_count=int(r.get("history_count", 0)))
    return mu
