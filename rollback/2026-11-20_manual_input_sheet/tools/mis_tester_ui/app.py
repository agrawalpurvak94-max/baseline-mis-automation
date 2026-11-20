"""MIS Finance UI -- a local web page from which a Finance user runs the On-Prem MIS engine in
one of two independent modes, with no commands and no technical intervention:

  * Full MIS Processing          FBL3N + KE5Z + SAP trial balance + Budget
                                 -> WF-0.1 -> WF-0.2 -> WF-1 .. WF-6
  * Direct RAW TB Processing     RAW TB (+ Budget) -> WF-1 .. WF-6   (WF-0 bypassed entirely; the
                                 uploaded RAW TB is the authoritative input, never regenerated)

Flow for both: upload -> validation (the existing WF-1 / WF-0 validators, nothing new) -> review
-> confirm -> live stage-by-stage status from SQL -> verified final workbook download.

This file only handles HTTP; all execution logic is in pipeline.py. It adds no business logic.

Local use only: binds to 127.0.0.1, has no login, and triggers real runs (real SQL rows, real
published files). Never expose it on a network.

Supersedes the single-form 'MIS Pipeline Tester' of 2026-11-05 (rollback copy:
test-output/rollback/ui-dual-mode-20261114T193522/). Start it with:  python app.py
"""
import os
import threading
import time
import webbrowser
from datetime import datetime

from flask import Flask, abort, redirect, render_template, request, send_file, url_for

import manual_store
import pipeline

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
            errors.append("The FX rate must be a positive number (or leave it blank).")
    return year, month, fx_rate, errors


def _upload(field):
    f = request.files.get(field)
    if not f or not f.filename:
        return "", None
    return os.path.basename(f.filename), f.read()


def _home(tab="direct", errors=None, status=200):
    return render_template("index.html", tab=tab, months=list(enumerate(MONTH_NAMES, start=1)),
                           current_year=datetime.now().year, errors=errors or [],
                           jobs=pipeline.list_jobs(), active=pipeline.active_job_id(),
                           form=request.form if request.method == "POST" else {}), status


@app.route("/", methods=["GET"])
def home():
    tab = request.args.get("tab", "direct")
    return _home(tab if tab in pipeline.MODES else "direct")


@app.route("/validate/<mode>", methods=["POST"])
def validate(mode):
    if mode not in pipeline.MODES:
        abort(404)
    year, month, fx_rate, errors = _period_form()
    if errors:
        return _home(mode, errors, 400)
    job = pipeline.new_job(mode, year, month, fx_rate)
    if mode == "direct":
        job = pipeline.validate_direct(job, _upload("raw_tb_file"), _upload("budget_file"))
    else:
        job = pipeline.validate_fullsap(job, _upload("fbl3n_file"), _upload("ke5z_file"),
                                        _upload("sap_tb_file"), _upload("budget_file"))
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
    if not job or job["state"] not in ("completed", "review") or not res.get("final_path") \
            or not os.path.exists(res["final_path"]):
        abort(404)
    with open(res["final_path"], "rb") as f:
        if pipeline.sha256(f.read()) != str(res.get("output_sha256", "")).lower():
            abort(409)                                      # never hand out a file that no longer matches SQL
    return send_file(res["final_path"], as_attachment=True, download_name=res["output_file"])


@app.errorhandler(413)
def too_large(_e):
    return _home(request.path.rsplit("/", 1)[-1] if request.path.startswith("/validate/") else "direct",
                 [f"The upload is too large. Each file may be at most "
                  f"{pipeline.CFG['max_file_bytes'] // 1048576} MB."], 413)


@app.template_filter("short")
def short(v, n=16):
    return (str(v)[:n] + "...") if v and len(str(v)) > n else (v or "")


# ----------------------------------------------------------------------------------------------------------------------
# Manual Entries (pilot persistence, 2026-11-19) -- all logic in manual_store.py / SQL R__24; these routes only render and redirect.
# ----------------------------------------------------------------------------------------------------------------------
def _manual_page(period, msg=None, errors=None):
    rows = manual_store.view(period)
    who, _ = manual_store.identity()
    return render_template("manual.html", period=period, rows=rows, msg=msg, errors=errors or [], who=who)


def _latest_period():
    from datetime import date
    t = date.today()
    return f"{t.year:04d}-{t.month:02d}"


@app.route("/manual", methods=["GET"])
def manual_home():
    return redirect(url_for("manual_period", period=(request.args.get("period") or _latest_period()).strip()))


@app.route("/manual/<period>", methods=["GET"])
def manual_period(period):
    try:
        return _manual_page(period, msg=request.args.get("msg"))
    except manual_store.ManualError as e:
        return render_template("manual.html", period=period, rows=[], msg=None, errors=[str(e)], who=manual_store.identity()[0]), 400


@app.route("/manual/<period>/save", methods=["POST"])
def manual_save(period):
    try:
        res = manual_store.save(period, request.form, reason=request.form.get("reason", ""),
                                supersede=bool(request.form.get("supersede")), include_defaults=bool(request.form.get("include_defaults")))
        msg = f"Saved {res['saved']} value(s); {res['unchanged']} unchanged."
        return _manual_page(period, msg=msg, errors=res["errors"])
    except manual_store.ManualError as e:
        return render_template("manual.html", period=period, rows=[], msg=None, errors=[str(e)], who=manual_store.identity()[0]), 400


@app.route("/manual/<period>/approve", methods=["POST"])
def manual_approve(period):
    try:
        n = manual_store.approve(period)
        return _manual_page(period, msg=f"Approved {n} value(s).")
    except manual_store.ManualError as e:
        return render_template("manual.html", period=period, rows=[], msg=None, errors=[str(e)], who=manual_store.identity()[0]), 400


@app.route("/manual/<period>/history/<path:skey>", methods=["GET"])
def manual_history(period, skey):
    try:
        rows = manual_store.history(period, skey)
    except manual_store.ManualError as e:
        abort(400, str(e))
    label = next((r["label"] for r in manual_store.view(period) if r["skey"] == skey), skey)
    return render_template("manual_history.html", period=period, skey=skey, label=label, rows=rows)


@app.route("/manual/<period>/carry", methods=["GET", "POST"])
def manual_carry(period):
    src = (request.values.get("from") or "").strip()
    proposal, errors, msg = None, [], None
    try:
        if request.method == "POST":
            res = manual_store.carry_confirm(src, period, request.form.getlist("keys"))
            msg = "Carried: " + ", ".join(f"{r['input_key']} ({r['outcome'].lower()})" for r in res)
        if src:
            proposal = manual_store.carry_proposal(src, period)
    except manual_store.ManualError as e:
        errors.append(str(e))
    return render_template("manual_carry.html", period=period, src=src, proposal=proposal, errors=errors, msg=msg)


if __name__ == "__main__":
    n = pipeline.recover_interrupted()
    if n:
        print(f"{n} run(s) were in progress when the app last closed; marked INTERRUPTED (not re-run).")
    url = "http://127.0.0.1:5151/"

    def _open_browser():
        time.sleep(1.2)
        webbrowser.open(url)

    if not os.environ.get("MIS_UI_NO_BROWSER"):          # Start-MIS-Pilot.ps1 -NoBrowser sets this
        threading.Thread(target=_open_browser, daemon=True).start()
    app.run(host="127.0.0.1", port=5151, debug=False, threaded=True)
