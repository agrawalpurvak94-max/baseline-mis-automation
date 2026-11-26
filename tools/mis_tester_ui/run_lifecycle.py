"""Finance-controlled DELETE / SUPERSEDE of a MIS run (2026-11-20). Soft deletion only: nothing is physically removed.

What "delete" means here: the run stops being a candidate for the period's report. It stays fully on record.
  * SQL        run.* / calc.* / out.* / stg.* rows are untouched. A decision row is ADDED (ctl.run_supersession, append-only) naming the
               submission, who, when, why, and every SQL run it produced (WF-6 master, WF-4 pre-run, WF-1..WF-5, WF-0).
  * The run's own record (results/<job>/job.json and its files) keeps every original field, input file reference, timestamp and run id;
               a `supersession` block is ADDED and a copy is written next to it as supersession.json.
  * n8n        executions are never touched. Before anything is recorded the run is checked not to be executing (this application,
               SQL's WF-6 master, n8n's running executions); an unsafe moment is refused, not worked around.
  * Files      the published workbook stays where it is (the File Service has no delete, and none is wanted). It is no longer offered for
               download from this application; its name and SHA-256 are in the decision row so it can be identified and moved by an
               administrator if the customer-visible folder must be tidied.
  * Manual Entries input sets (ctl.manual_input_set) are not referenced and cannot be changed by this module.

The pilot UI has no authentication: the actor is the Windows user running the application (pipeline.actor()). No approval step or
segregation of duties exists and none is claimed - the record says who did it and why, nothing more.
"""
from __future__ import annotations

import datetime
import json
import os
import re

import pipeline

ACTIONS = {"SUPERSEDED": "Superseded", "DELETED": "Deleted"}
ELIGIBLE_STATES = ("completed", "review", "failed", "interrupted")
MIN_REASON = 5
MAX_REASON = 1000
RECENT_MINUTES = 30                      # same window the application already uses to treat a WF-6 master as "possibly still running"


class LifecycleError(ValueError):
    """A message safe to show to the Finance user. Nothing was changed when this is raised."""


# ----------------------------------------------------------------------------------------------------------------------
# what a run produced in SQL
# ----------------------------------------------------------------------------------------------------------------------
def run_ids_of(job: dict) -> list[dict]:
    """Every SQL run id the submission produced, [{"run_id", "role"}] (the master first). Pure: reads the submission record only."""
    lin, out, seen = job.get("lineage") or {}, [], set()

    def add(rid, role):
        if rid and rid not in seen:
            seen.add(rid)
            out.append({"run_id": str(rid), "role": role})

    add(lin.get("master_run_id") or (job.get("result") or {}).get("run_id"), "MASTER")
    add(lin.get("wf4_prestage_run_id"), "WF4_PRESTAGE")
    for k in lin.get("children") or []:
        add(k.get("run_id"), k.get("workflow") or "CHILD")
    add(lin.get("wf0_run_id"), "WF-0")
    return out


# ----------------------------------------------------------------------------------------------------------------------
# eligibility
# ----------------------------------------------------------------------------------------------------------------------
def _minutes_since(ts: str | None) -> float | None:
    if not ts:
        return None
    try:
        t = datetime.datetime.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return None
    return (datetime.datetime.now(datetime.timezone.utc) - t).total_seconds() / 60.0


def eligibility(job: dict | None) -> tuple[bool, str]:
    """(allowed, reason). Pure given the submission record: it never touches SQL or n8n (see `safety_check` for those)."""
    if not job:
        return False, "Unknown submission."
    if pipeline.is_superseded(job):
        return False, "This run has already been deleted or superseded."
    state = job.get("state")
    if state == "running" or job.get("job_id") == pipeline.active_job_id():
        return False, "This run is actively processing and cannot be deleted or superseded. Wait for it to finish."
    if state not in ELIGIBLE_STATES:
        return False, "Only a finished run (completed, failed or interrupted) can be deleted or superseded; this one is only " + \
                      {"ready": "checked, not started", "invalid": "rejected at the file check", "validating": "being checked"}.get(state, str(state)) + "."
    return True, ""


STUCK_MASTER_MARK = "STUCK_MASTER_RUN"     # app.py matches this to offer the force-confirmation step, never shown to Finance verbatim


def safety_check(job: dict, force: bool = False) -> str:
    """Refuses (raises LifecycleError) while the run could still be executing; otherwise returns what was verified, for the audit
    record. Completed runs are finished by definition. A failed/interrupted run is checked against SQL's own WF-6 master row and,
    when it ended only moments ago, against n8n's running executions. Read-only: n8n and SQL are never changed here.

    `force=True` is Finance's own explicit override of ONE check only: a WF-6 master row stuck at SQL state RUNNING because its
    chain crashed before mis.usp_wf6_finish ever ran (a real, documented failure mode - a run can be stuck this way forever).
    The n8n live-running-execution check below is NEVER affected by `force`: that is the one signal that reflects whether
    something is actually executing right now, and it is never bypassed."""
    notes = []
    mrid = (job.get("lineage") or {}).get("master_run_id")
    if job.get("state") in ("completed", "review"):
        return "run finished; no execution can be in progress"
    if mrid:
        try:
            rows = pipeline.sql_rows("SELECT status, DATEDIFF(minute, started_utc, SYSUTCDATETIME()) AS age_min FROM calc.wf6_result WHERE run_id = ?", (mrid,))
        except Exception as e:  # noqa: BLE001
            raise LifecycleError("SQL Server could not be reached, so it cannot be confirmed that this run has stopped. Nothing was changed. "
                                 "Start the MIS services and try again.") from e
        if rows and rows[0]["status"] == "RUNNING" and (rows[0]["age_min"] is None or rows[0]["age_min"] < RECENT_MINUTES):
            if not force:
                raise LifecycleError(f"[{STUCK_MASTER_MARK}] SQL still shows this run's WF-6 master ({mrid}) as running (started "
                                     f"{rows[0]['age_min']} minute(s) ago). It may still be executing in n8n, or this may be a stale "
                                     f"row left by a chain that crashed before finishing. Wait for it to finish, or for "
                                     f"{RECENT_MINUTES} minutes to pass, then try again - or force the decision through once you "
                                     f"have confirmed in n8n that nothing is actually running.")
            notes.append(f"FORCE OVERRIDE: SQL master {mrid} still shows RUNNING (age {rows[0]['age_min']} min) - "
                         f"Finance confirmed outside this application that nothing is actually executing")
        else:
            notes.append(f"SQL master {mrid}: " + (rows[0]["status"] if rows else "no row"))
    else:
        notes.append("no SQL master run (stopped before WF-6 opened)")
    recent = _minutes_since(job.get("finished_utc"))
    if recent is not None and recent < RECENT_MINUTES:
        n = pipeline.n8n_running_count()        # the live signal: never skipped, never affected by `force`
        if n:
            raise LifecycleError(f"n8n reports {n} execution(s) still running and this run ended only {int(recent)} minute(s) ago. "
                                 f"Wait until n8n is idle, then try again.")
        notes.append("n8n running executions: " + ("none" if n == 0 else "could not be checked"))
    else:
        notes.append("ended more than 30 minutes ago")
    return "; ".join(notes)[:300]


# ----------------------------------------------------------------------------------------------------------------------
# the action
# ----------------------------------------------------------------------------------------------------------------------
def supersede(job_id: str, action: str, reason: str, confirmed: bool, force: bool = False, force_note: str | None = None) -> dict:
    """Delete (soft) or supersede one finished submission. Raises LifecycleError, with nothing changed, if any rule is not met.
    Order: validate -> safety checks -> SQL decision row (the authority) -> the submission's own record. Returns the record.

    `force`/`force_note`: Finance's explicit, separately-confirmed override of the one stale-SQL-state guard in `safety_check`
    (a WF-6 master row stuck at RUNNING by a crashed chain). Never affects the live n8n-running check, and is always recorded
    (force_override=1, force_note) on the decision row so the override itself is part of the permanent audit trail."""
    if not confirmed:
        raise LifecycleError("Please tick the confirmation box. Nothing was changed.")
    action = (action or "").strip().upper()
    if action not in ACTIONS:
        raise LifecycleError("Choose whether the run is Superseded (to be run again) or Deleted. Nothing was changed.")
    reason = re.sub(r"\s+", " ", (reason or "")).strip()
    if len(reason) < MIN_REASON:
        raise LifecycleError(f"A reason is required (at least {MIN_REASON} characters) so the audit trail explains why. Nothing was changed.")
    if len(reason) > MAX_REASON:
        raise LifecycleError(f"The reason is too long (limit {MAX_REASON} characters). Nothing was changed.")
    force_note = re.sub(r"\s+", " ", (force_note or "")).strip() or None
    if force and (not force_note or len(force_note) < MIN_REASON):
        raise LifecycleError(f"Forcing this decision through requires its own note (at least {MIN_REASON} characters) confirming "
                             f"what was checked in n8n. Nothing was changed.")
    with pipeline._LOCK:                                                 # the same lock that starts a run: no start can slip in between
        job = pipeline.load_job(job_id)
        ok, why = eligibility(job)
        if not ok:
            raise LifecycleError(why + " Nothing was changed.")
        checked = safety_check(job, force=force)
        who, basis = pipeline.actor()
        res = job.get("result") or {}
        try:
            rows = pipeline.sql_call(
                "EXEC mis.usp_run_supersede @job_id = ?, @reporting_period = ?, @action = ?, @reason = ?, @actor = ?, @identity_basis = ?, "
                "@job_state = ?, @mode = ?, @master_run_id = ?, @output_file = ?, @output_sha256 = ?, @n8n_check = ?, @run_ids = ?, "
                "@force = ?, @force_note = ?",
                (job_id, job["period"], action, reason, who, basis, job["state"], job.get("mode"),
                 (job.get("lineage") or {}).get("master_run_id"), res.get("output_file"),
                 (str(res["output_sha256"]).lower() if res.get("output_sha256") else None), checked, json.dumps(run_ids_of(job)),
                 1 if force else 0, force_note))
        except Exception as e:  # noqa: BLE001
            if "50985" in " ".join(str(a) for a in e.args):               # SQL already holds the decision: bring the submission's record in line
                try:
                    reconcile(job_id)
                except Exception:  # noqa: BLE001
                    pass
                raise LifecycleError("SQL already records this run as deleted or superseded; its record here has been brought in line.") from e
            raise LifecycleError(_sql_message(e) + " Nothing was changed.") from e
        rec = {"action": action, "action_label": ACTIONS[action], "reason": reason, "actor": who, "identity_basis": basis,
               "action_utc": pipeline.utcnow(), "state_at_action": job["state"],
               "supersession_id": int(rows[0]["supersession_id"]) if rows else None,
               "sql_runs": [{"run_id": r["run_id"], "role": r["role"], "n8n_execution_id": r.get("n8n_execution_id")} for r in rows],
               "checked": checked, "output_file": res.get("output_file"), "output_sha256": res.get("output_sha256"),
               "files_retained": True, "force_override": force, "force_note": force_note}
        _record_on_job(job, rec)
        return rec


def _record_on_job(job: dict, rec: dict) -> None:
    """ADD the decision to the submission's record. Every original field is left exactly as it was."""
    job["supersession"] = rec
    pipeline.log(job, f"{rec['action_label'].upper()} by {rec['actor']}: {rec['reason']}")
    pipeline.save_job(job)
    path = os.path.join(pipeline.job_dir(job["job_id"]), "supersession.json")
    if not os.path.exists(path):                                          # written once, never overwritten
        with open(path, "x", encoding="utf-8") as f:
            json.dump(rec, f, indent=1, default=str)


def _sql_message(e: Exception) -> str:
    msg = " ".join(str(a) for a in e.args)
    hit = re.search(r"(mis\.usp_run_supersede:[^\[\(]+)", msg)
    if hit:
        return hit.group(1).strip()
    return "The decision could not be recorded in SQL Server."


def reconcile(job_id: str) -> bool:
    """Repairs the one inconsistent case: SQL recorded the decision but the submission's own record was not updated (e.g. a crash between
    the two writes). Reads SQL's row and writes it onto the submission. True if a repair was made. Never changes SQL."""
    job = pipeline.load_job(job_id)
    if not job or pipeline.is_superseded(job):
        return False
    rows = pipeline.sql_rows("EXEC mis.usp_run_supersession_list @reporting_period = ?", (job["period"],))
    row = next((r for r in rows if r["job_id"] == job_id), None)
    if not row:
        return False
    _record_on_job(job, {"action": row["action"], "action_label": ACTIONS[row["action"]], "reason": row["reason"], "actor": row["actor"],
                         "identity_basis": row["identity_basis"], "action_utc": str(row["action_utc"]), "state_at_action": row["job_state"],
                         "supersession_id": int(row["supersession_id"]), "sql_runs": [], "checked": row.get("n8n_check"),
                         "output_file": row.get("output_file"), "output_sha256": row.get("output_sha256"), "files_retained": True,
                         "force_override": bool(row.get("force_override")), "force_note": row.get("force_note"),
                         "reconciled_from_sql": True})
    return True


# ----------------------------------------------------------------------------------------------------------------------
# what the Run History shows
# ----------------------------------------------------------------------------------------------------------------------
def annotate(jobs: list[dict]) -> dict[str, dict]:
    """{job_id: {"label", "tone", "note", "can_supersede", "why_not"}} for the Run History rows. Pure: no SQL."""
    all_jobs = pipeline.list_jobs(limit=10_000)
    out = {}
    for j in jobs:
        ok, why = eligibility(j)
        sup = j.get("supersession")
        cur = pipeline.period_current_report(j["period"], all_jobs)
        info = {"label": None, "tone": None, "note": "", "can_supersede": ok, "why_not": why}
        if sup:
            info.update(label=sup.get("action_label") or "Superseded", tone="muted",
                        note=f"{sup.get('action_label')} by {sup.get('actor')} on {str(sup.get('action_utc'))[:16].replace('T', ' ')} - {sup.get('reason')}")
        elif j["state"] in ("completed", "review"):
            if cur and cur["job_id"] == j["job_id"]:
                info.update(label="Current report", tone="ok")
            else:
                info.update(label="Earlier run", tone="muted", note="a later run of this period exists")
        out[j["job_id"]] = info
    return out


def history_exclusion_active() -> bool:
    """True once the reviewed SQL change (R__23) is applied, i.e. the PL INR / PL USD / BS / plant-expense HISTORY selections already leave a
    superseded run out. False = the decision is recorded and the run is out of the UI, but SQL history can still pick its stored figures."""
    rows = pipeline.sql_rows("SELECT CASE WHEN OBJECT_DEFINITION(OBJECT_ID(N'mis.usp_wf6_get_pl_inr_history')) LIKE N'%run_supersession_run%' "
                             "THEN 1 ELSE 0 END AS active")
    return bool(rows and rows[0]["active"])


def replacement_problem(replaces_id: str | None, period: str) -> str | None:
    """None when `replaces_id` is a valid submission to be replaced for `period`, else why not. Used when a replacement is validated."""
    if not replaces_id:
        return None
    orig = pipeline.load_job(replaces_id) if re.fullmatch(r"[0-9a-f]{32}", replaces_id or "") else None
    if not orig:
        return "The run to be replaced could not be found."
    if not pipeline.is_superseded(orig):
        return "The run to be replaced has not been deleted or superseded yet."
    if orig["period"] != period:
        return f"A replacement must be for the same reporting period as the run it replaces ({orig['period']})."
    return None
