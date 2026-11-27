"""MIS Finance UI -- a local web page from which a Finance user runs the On-Prem MIS engine in
one of two independent modes, with no commands and no technical intervention:

  * Full MIS Processing          FBL3N + KE5Z + SAP trial balance + Budget
                                 -> WF-0.1 -> WF-0.2 -> WF-1 .. WF-6
  * Direct RAW TB Processing     RAW TB (+ Budget) -> WF-1 .. WF-6   (WF-0 bypassed entirely; the
                                 uploaded RAW TB is the authoritative input, never regenerated)

Flow for both: upload -> validation (the existing WF-1 / WF-0 validators, nothing new) -> review
-> confirm -> live stage-by-stage status from SQL -> verified final workbook download.

This file only handles HTTP; all execution logic is in pipeline.py. It adds no business logic.

Local use only by default: binds to 127.0.0.1, has no login, and triggers real runs (real SQL
rows, real published files). The bind address is overridable (MIS_UI_HOST/MIS_UI_PORT, 2026-11-27)
for a customer install that needs it reachable from elsewhere on its own network, but the shipped
default stays 127.0.0.1 and this app still has NO AUTHENTICATION -- binding it to a non-loopback
address is a deliberate customer/administrator decision (put it behind their own reverse proxy or
VPN), never something this file decides on its own.

Supersedes the single-form 'MIS Pipeline Tester' of 2026-11-05 (rollback copy:
test-output/rollback/ui-dual-mode-20261114T193522/). Start it with:  python app.py
(serves via waitress, a production WSGI server, not the Flask dev server -- 2026-11-27)
"""
import io
import logging
import os
import threading
import time
import webbrowser
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler

from flask import Flask, abort, redirect, render_template, request, send_file, url_for

import gl_override_store
import manual_store
import pipeline
import run_lifecycle

MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July",
               "August", "September", "October", "November", "December"]

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 4 * pipeline.CFG["max_file_bytes"] + 1024 * 1024


def _period_form():
    errors = []
    year = request.form.get("year", type=int)
    month = request.form.get("month", type=int)
    fx_rate = (request.form.get("fx_rate") or "").strip()
    if not year or year < 2020 or year > 2035:
        errors.append("Please enter a valid year.")
    if not month or month < 1 or month > 12:
        errors.append("Please choose the reporting month.")
    if fx_rate:
        try:
            if float(fx_rate) <= 0:
                raise ValueError
        except ValueError:
            errors.append("The FX rate must be a positive number (it is required for a month with no locked rate).")
    return year, month, fx_rate, errors


# the stored-input role behind each upload field, per mode (used only to REUSE a replaced run's files)
_FIELD_ROLE = {"direct": {"raw_tb_file": "raw_tb", "budget_file": "budget", "manual_file": "manual"},
               "fullsap": {"fbl3n_file": "fbl3n", "ke5z_file": "ke5z", "sap_tb_file": "raw-tb", "budget_file": "budget", "manual_file": "manual"}}


def _upload(field, reuse=None):
    f = request.files.get(field)
    if f and f.filename:
        return os.path.basename(f.filename), f.read()
    if reuse and field in reuse:
        return reuse[field]
    return "", None


def _reusable_inputs(orig, mode):
    """{field: (original_name, bytes)} of the files of the run being replaced, for the SAME mode only. Read-only: the originals stay."""
    if not orig or orig.get("mode") != mode:
        return {}
    by_role = {i["role"]: i for i in orig.get("inputs", [])}
    out = {}
    for field, role in _FIELD_ROLE[mode].items():
        i = by_role.get(role)
        if i and os.path.exists(i.get("stored_path", "")):
            with open(i["stored_path"], "rb") as fh:
                out[field] = (i["original_name"], fh.read())
    return out


def _replaces_ctx(job_id):
    """The banner data for 'you are preparing a replacement for run X', or None (not a superseded run / unknown)."""
    if not job_id:
        return None
    orig = pipeline.load_job(job_id) if len(job_id) == 32 else None
    if not orig or not pipeline.is_superseded(orig):
        return None
    sup = orig["supersession"]
    return {"job_id": job_id, "short": job_id[:8], "period": orig["period"], "mode": orig["mode"], "mode_label": orig["mode_label"],
            "action_label": sup.get("action_label"), "reason": sup.get("reason"), "actor": sup.get("actor"),
            "when": str(sup.get("action_utc"))[:16].replace("T", " ")}


def _done_notice(job_id):
    """The confirmation shown after a run was deleted/superseded."""
    j = pipeline.load_job(job_id) if job_id and len(job_id) == 32 else None
    if not j or not pipeline.is_superseded(j):
        return None
    sup = j["supersession"]
    try:
        active = run_lifecycle.history_exclusion_active()
    except Exception:  # noqa: BLE001
        active = None
    return {"short": job_id[:8], "period": j["period"], "label": sup.get("action_label"), "history_active": active}


RUNS_PER_PAGE = 12


def _page_window(page: int, total_pages: int) -> list[int | None]:
    """Google-style page list: first, last, a few around the current page, None marking a gap. E.g. [1, None, 4, 5, 6, None, 12]."""
    if total_pages <= 7:
        return list(range(1, total_pages + 1))
    pages = {1, total_pages, page, page - 1, page + 1, page - 2, page + 2}
    pages = sorted(p for p in pages if 1 <= p <= total_pages)
    out: list[int | None] = []
    prev = None
    for p in pages:
        if prev is not None and p - prev > 1:
            out.append(None)
        out.append(p)
        prev = p
    return out


def _home(tab="direct", errors=None, status=200, form=None, replaces=None, done=None, page=None, force_offer=None):
    page = page if page is not None else request.args.get("page", 1, type=int) or 1
    jobs, total = pipeline.list_jobs_page(page, RUNS_PER_PAGE)
    total_pages = max(1, -(-total // RUNS_PER_PAGE))
    page = min(max(1, page), total_pages)
    if form is None:
        form = request.form if request.method == "POST" else {}
    return render_template("index.html", tab=tab, months=list(enumerate(MONTH_NAMES, start=1)),
                           current_year=datetime.now().year, errors=errors or [],
                           jobs=jobs, active=pipeline.active_job_id(), form=form,
                           lifecycle=run_lifecycle.annotate(jobs), replaces=replaces, done=_done_notice(done),
                           page=page, total_pages=total_pages, page_window=_page_window(page, total_pages),
                           force_offer=force_offer), status


@app.route("/", methods=["GET"])
def home():
    tab = request.args.get("tab", "direct")
    replaces = _replaces_ctx(request.args.get("replaces"))
    if replaces and tab not in pipeline.MODES:
        tab = replaces["mode"]
    if tab not in pipeline.MODES:
        tab = "direct"
    form = None
    if replaces:                                    # preselect the replaced run's month; the files are asked for again (or reused)
        y, m = replaces["period"].split("-")
        form = {"year": int(y), "month": int(m)}
    return _home(tab, form=form, replaces=replaces, done=request.args.get("done"))


@app.route("/validate/<mode>", methods=["POST"])
def validate(mode):
    if mode not in pipeline.MODES:
        abort(404)
    year, month, fx_rate, errors = _period_form()
    if errors:
        return _home(mode, errors, 400)
    period = f"{year:04d}-{month:02d}"
    replaces_id = (request.form.get("replaces") or "").strip() or None
    orig = None
    if replaces_id:
        problem = run_lifecycle.replacement_problem(replaces_id, period)
        if problem:
            return _home(mode, [problem], 400, replaces=_replaces_ctx(replaces_id))
        orig = pipeline.load_job(replaces_id)
    reuse = _reusable_inputs(orig, mode) if (orig and request.form.get("reuse_inputs") == "1") else None
    job = pipeline.new_job(mode, year, month, fx_rate)
    if replaces_id:
        job["replaces"] = replaces_id                  # linked to the run it replaces, in this record and (at start) in SQL
    pipeline.attach_manual(job, *_upload("manual_file", reuse))        # optional; checked with the other files, saved when the run starts
    if mode == "direct":
        job = pipeline.validate_direct(job, _upload("raw_tb_file", reuse), _upload("budget_file", reuse))
    else:
        job = pipeline.validate_fullsap(job, _upload("fbl3n_file", reuse), _upload("ke5z_file", reuse),
                                        _upload("sap_tb_file", reuse), _upload("budget_file", reuse))
    return redirect(url_for("review", job_id=job["job_id"]))


@app.route("/review/<job_id>", methods=["GET"])
def review(job_id):
    job = pipeline.load_job(job_id)
    if not job:
        abort(404)
    if job["state"] not in ("ready", "invalid"):
        return redirect(url_for("status", job_id=job_id))
    return render_template("review.html", job=job, active=pipeline.active_job_id(),
                           start_error=request.args.get("start_error"))


@app.route("/run/<job_id>", methods=["POST"])
def run(job_id):
    job = pipeline.load_job(job_id)
    if not job:
        abort(404)
    if job["state"] not in ("ready", "invalid"):          # a double-click / resubmit lands on the status page
        return redirect(url_for("status", job_id=job_id))
    reason = pipeline.start(job_id, acknowledged=request.form.get("ack") == "1")
    if reason:
        return render_template("review.html", job=job, active=pipeline.active_job_id(), start_error=reason), 409
    return redirect(url_for("status", job_id=job_id))


@app.route("/status/<job_id>", methods=["GET"])
def status(job_id):
    job = pipeline.load_job(job_id)
    if not job:
        abort(404)
    if job["state"] in ("ready", "invalid"):
        return redirect(url_for("review", job_id=job_id))
    return render_template("status.html", job=job)


@app.route("/api/job/<job_id>", methods=["GET"])
def api_job(job_id):
    job = pipeline.load_job(job_id)
    if not job:
        abort(404)
    return {k: v for k, v in job.items() if k not in ("e2e_output_tail", "phase0_output_tail")}


@app.route("/download/<job_id>", methods=["GET"])
def download(job_id):
    job = pipeline.load_job(job_id)
    res = (job or {}).get("result") or {}
    if job and pipeline.is_superseded(job):
        return ("This run was " + job["supersession"].get("action_label", "superseded").lower() + " and its workbook is no longer offered "
                "for download. The file and the run record are kept for audit.", 410)
    if not job or job["state"] not in ("completed", "review") or not res.get("final_path") \
            or not os.path.exists(res["final_path"]):
        abort(404)
    with open(res["final_path"], "rb") as f:
        if pipeline.sha256(f.read()) != str(res.get("output_sha256", "")).lower():
            abort(409)                                      # never hand out a file that no longer matches SQL
    return send_file(res["final_path"], as_attachment=True, download_name=res["output_file"])


@app.route("/healthz", methods=["GET"])
def healthz():
    """Liveness + real dependency reachability (File Service, Workbook Builder, n8n, SQL Server) --
    the same checks already run before a submission starts (pipeline.services_check()), exposed here
    so deploy tooling / a load balancer / the admin can ask without triggering a run. 200 = every
    dependency reachable; 503 = this process is up but at least one dependency is not (never a crash)."""
    problems = pipeline.services_check()
    body = {"status": "ok" if not problems else "degraded", "problems": problems,
            "time_utc": datetime.now(timezone.utc).isoformat()}
    return body, (200 if not problems else 503)


@app.errorhandler(413)
def too_large(_e):
    return _home(request.path.rsplit("/", 1)[-1] if request.path.startswith("/validate/") else "direct",
                 [f"The upload is too large. Each file may be at most "
                  f"{pipeline.CFG['max_file_bytes'] // 1048576} MB."], 413)


@app.template_filter("short")
def short(v, n=16):
    return (str(v)[:n] + "...") if v and len(str(v)) > n else (v or "")


# ----------------------------------------------------------------------------------------------------------------------
# Manual Entries (2026-11-20): the optional 'Manual Entries' file field of both run forms (checked with the other files, saved when the run
# starts -- pipeline.attach_manual / manual_store.commit_job_upload), the template download beside it, and the read-only view of what is saved.
# ----------------------------------------------------------------------------------------------------------------------
def _latest_period():
    from datetime import date
    t = date.today()
    return f"{t.year:04d}-{t.month:02d}"


def _manual_period_arg():
    """(period or None, errors) from the month/year the template is requested for."""
    year = request.values.get("year", type=int)
    month = request.values.get("month", type=int)
    if not year or year < 2020 or year > 2035 or not month or month < 1 or month > 12:
        return None, ["Please choose the reporting month and year first, then download the Manual Entries template."]
    return f"{year:04d}-{month:02d}", []


@app.route("/manual/template", methods=["GET"])
def manual_template_download():
    period, errors = _manual_period_arg()
    if errors:
        return _home("direct", errors, 400, form=request.args)
    try:
        name, data = manual_store.template(period)
    except manual_store.ManualError as e:
        return _home("direct", [str(e)], 400, form=request.args)
    except Exception:  # noqa: BLE001 - e.g. SQL not reachable: say so plainly
        return _home("direct", ["The template could not be prepared (SQL Server could not be reached). Nothing was changed."], 503,
                     form=request.args)
    return send_file(io.BytesIO(data), as_attachment=True, download_name=name,
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.route("/manual", methods=["GET"])
def manual_home():
    return redirect(url_for("manual_period", period=(request.args.get("period") or _latest_period()).strip()))


@app.route("/manual/<period>", methods=["GET"])
def manual_period(period):
    try:
        view = manual_store.view(period)
    except manual_store.ManualError as e:
        return render_template("manual.html", period=period, view=None, sets=[], errors=[str(e)]), 400
    return render_template("manual.html", period=period, view=view, sets=manual_store.sets(period), errors=[])


# ----------------------------------------------------------------------------------------------------------------------
# Delete / supersede a run (2026-11-20): Finance-controlled, soft, with a mandatory reason. See run_lifecycle.py.
# ----------------------------------------------------------------------------------------------------------------------
@app.route("/supersede/<job_id>", methods=["POST"])
def supersede(job_id):
    job = pipeline.load_job(job_id) if len(job_id) == 32 else None
    if not job:
        abort(404)
    action, reason = request.form.get("action"), request.form.get("reason")
    force = request.form.get("force") == "1"
    force_note = request.form.get("force_note")
    try:
        rec = run_lifecycle.supersede(job_id, action, reason, request.form.get("confirm") == "1", force=force, force_note=force_note)
    except run_lifecycle.LifecycleError as e:
        msg = str(e)
        tab = job["mode"] if job["mode"] in pipeline.MODES else "direct"
        if run_lifecycle.STUCK_MASTER_MARK in msg and not force:
            # Finance's own authoritative override: offer the force-confirmation step instead of a dead end.
            shown = msg.replace(f"[{run_lifecycle.STUCK_MASTER_MARK}] ", "")
            return _home(tab, [shown], 409, force_offer={"job_id": job_id, "action": action, "reason": reason})
        return _home(tab, [msg.replace(f"[{run_lifecycle.STUCK_MASTER_MARK}] ", "")], 409)
    if rec["action"] == "SUPERSEDED":                              # straight on to the replacement for the same month
        return redirect(url_for("home", tab=job["mode"], replaces=job_id, done=job_id))
    return redirect(url_for("home", tab=job["mode"], done=job_id))


# ----------------------------------------------------------------------------------------------------------------------
# GL Classification (2026-11-26): Finance classifies a new GL (Main grouping, Grouping/Mapping, BS or PL) so a GL that
# post-dates the frozen reference-data authorities never blocks WF-2/WF-3/WF-4 waiting on a code change from this team.
# See gl_override_store.py and sql/repeatable/R__29_mis_gl_classification_override_procs.sql.
# ----------------------------------------------------------------------------------------------------------------------
def _gl_page(errors=None, status=200, lookup_gl=None, lookup_rows=None, form=None):
    try:
        active = gl_override_store.list_active()
        hist = gl_override_store.history()
    except Exception:  # noqa: BLE001 - SQL not reachable: say so plainly, still render the page
        active, hist = [], []
        errors = (errors or []) + ["Active overrides and history could not be loaded (SQL Server could not be reached)."]
    return render_template("gl_classification.html", active=active, history=hist, errors=errors or [],
                           lookup_gl=lookup_gl, lookup_rows=lookup_rows, form=form or {}), status


@app.route("/gl-classification", methods=["GET"])
def gl_classification():
    return _gl_page()


@app.route("/gl-classification/lookup", methods=["GET"])
def gl_classification_lookup():
    gl = request.args.get("gl", type=int)
    company_code = (request.args.get("company_code") or "1000").strip() or "1000"
    if not gl:
        return _gl_page(["Enter a GL number to look it up."], 400)
    try:
        rows = gl_override_store.lookup(gl, company_code)
    except Exception:  # noqa: BLE001
        return _gl_page(["The lookup could not be completed (SQL Server could not be reached)."], 503,
                        lookup_gl=gl, form={"gl": gl, "company_code": company_code})
    return _gl_page(lookup_gl=gl, lookup_rows=rows, form={"gl": gl, "company_code": company_code})


@app.route("/gl-classification/add", methods=["POST"])
def gl_classification_add():
    f = request.form
    try:
        gl_override_store.add(f.get("gl", type=int), f.get("company_code"), f.get("gl_class"), f.get("main_grouping"),
                              f.get("grouping_name"), f.get("schedule_name"), f.get("mapping_name"), f.get("responsible"),
                              f.get("status"), f.get("reason"))
    except gl_override_store.GlOverrideError as e:
        return _gl_page([str(e)], 409, form=f)
    return redirect(url_for("gl_classification"))


@app.route("/gl-classification/<int:override_id>/edit", methods=["POST"])
def gl_classification_edit(override_id):
    f = request.form
    try:
        gl_override_store.edit(override_id, f.get("gl_class"), f.get("main_grouping"), f.get("grouping_name"),
                               f.get("schedule_name"), f.get("mapping_name"), f.get("responsible"),
                               f.get("status"), f.get("reason"))
    except gl_override_store.GlOverrideError as e:
        return _gl_page([str(e)], 409)
    return redirect(url_for("gl_classification"))


@app.route("/gl-classification/<int:override_id>/retire", methods=["POST"])
def gl_classification_retire(override_id):
    try:
        gl_override_store.retire(override_id, request.form.get("reason"))
    except gl_override_store.GlOverrideError as e:
        return _gl_page([str(e)], 409)
    return redirect(url_for("gl_classification"))


def _configure_logging():
    """Rotating file log (logs/mis_ui.log, 5 x 5 MB) + stdout -- stdout is already redirected to
    app_server.log by Start-MIS-Pilot.ps1's WMI launch, so this adds structured, size-bounded history
    without changing that script. MIS_UI_LOG_DIR overrides where the file lands (default: alongside
    this file, same convention as results_dir)."""
    log_dir = os.environ.get("MIS_UI_LOG_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs"))
    os.makedirs(log_dir, exist_ok=True)
    file_handler = RotatingFileHandler(os.path.join(log_dir, "mis_ui.log"), maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
    file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[file_handler, logging.StreamHandler()])
    logging.getLogger("waitress").setLevel(logging.INFO)
    return logging.getLogger("mis_ui")


if __name__ == "__main__":
    log = _configure_logging()
    n = pipeline.recover_interrupted()
    if n:
        log.warning("%d run(s) were in progress when the app last closed; marked INTERRUPTED (not re-run).", n)

    host = os.environ.get("MIS_UI_HOST", "127.0.0.1")     # default unchanged: local-only, no auth (see module docstring)
    port = int(os.environ.get("MIS_UI_PORT", "5151"))
    open_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    url = f"http://{open_host}:{port}/"

    def _open_browser():
        time.sleep(1.2)
        webbrowser.open(url)

    if not os.environ.get("MIS_UI_NO_BROWSER"):          # Start-MIS-Pilot.ps1 -NoBrowser sets this
        threading.Thread(target=_open_browser, daemon=True).start()

    log.info("Starting MIS Finance UI on %s:%s (waitress, production WSGI server)", host, port)
    from waitress import serve
    serve(app, host=host, port=port, threads=8)
