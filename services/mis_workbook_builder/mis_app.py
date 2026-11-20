"""MIS deployment of the standalone MIS Workbook Builder (contract v1).

Runs a self-contained MIS-only Flask application (`mis_flask_app.create_app()` - no Inventory
Automation module, image, or route involved) carrying five MIS phases:
  GET  /v1/phases                                   lists every MIS phase (mis_wf0_raw_tb, mis_wf1_inputs, mis_wf4_reporting, mis_wf5_reporting, mis_wf6_finalize)
  GET  /v1/phases/mis_wf0_raw_tb                    description (contract)
  POST /v1/phases/mis_wf0_raw_tb/intake/<kind>      kind = fbl3n | ke5z | raw-tb   body = the .xlsx bytes, ?file_name=MIS_<KIND>_<YYYY-MM>.xlsx&batch_size=1000
  POST /v1/phases/mis_wf0_raw_tb/build              body = JSON payload from mis.usp_wf02_output_payload -> .xlsx bytes (+ X-Workbook-Sha256 / -Summary / X-Output-File-Name)
  POST /v1/phases/mis_wf0_raw_tb/validate           body = .xlsx bytes, header X-Expected (JSON) -> {passed, checks[], failed[]}
Same authentication as every other route (X-API-Key against API_KEY_FILE), same 401 / 400 / 404 / 503 conventions. Every MIS route is answered by the
`@app.before_request` hooks below, before Flask's own routing would otherwise 404 it; no Inventory Automation route exists in this application at all.

(2026-11-20, isolation refactor: previously this module did `import shared_app; app = shared_app.create_app()`, which mounted Inventory Automation's own
Phase 1/2/3 business routes into this same process. That coupling is removed -- see mis_flask_app.py / mis_phase_registry.py. No MIS business module below
changed; only how this file builds and registers the Flask app.)
"""
import hashlib
import json
import threading

from flask import Response, jsonify, request

import mis_flask_app
import mis_phase_registry as phase_registry
import mis_wf0_raw_tb as mis
import mis_wf1_inputs as wf1                      # WF-1 (Inputs): additive, WF-0 behaviour untouched
import mis_wf4_workbook as wf4                     # WF-4 (Reporting output workbook): additive, WF-0/WF-1 untouched
import mis_wf5_workbook as wf5                     # WF-5 (Plant-Level MIS output workbook): additive, WF-0..WF-4 untouched
import mis_wf6_finalize as wf6                     # WF-6 Finalize (10-tab merged workbook): additive, WF-0..WF-5 untouched

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_HEAVY = threading.BoundedSemaphore(1)

# register the phases so /healthz, /v1/contract and /v1/phases list them
phase_registry.register(mis.PHASE, mis.describe)
phase_registry.register(wf1.PHASE, wf1.describe)
phase_registry.register(wf4.PHASE, wf4.describe)
phase_registry.register(wf5.PHASE, wf5.describe)
phase_registry.register(wf6.PHASE, wf6.describe)

app = mis_flask_app.create_app()
PREFIX = "/v1/phases/" + mis.PHASE
WF1_PREFIX = "/v1/phases/" + wf1.PHASE
WF4_PREFIX = "/v1/phases/" + wf4.PHASE
WF5_PREFIX = "/v1/phases/" + wf5.PHASE
WF6_PREFIX = "/v1/phases/" + wf6.PHASE


def _busy():
    r = jsonify({"error": "BUSY", "message": "another MIS build/validation is running in this worker; retry shortly"})
    r.status_code = 503
    r.headers["Retry-After"] = "30"
    return r


@app.before_request
def _wf1_routes():
    """WF-1 (Inputs). Handled BEFORE the WF-0 hook and entirely separately, so no WF-0 or Inventory
    route changes behaviour. Stateless: this phase writes nothing to SQL."""
    path = request.path.rstrip("/")
    if not path.startswith(WF1_PREFIX):
        return None
    denied = mis_flask_app.guard()
    if denied:
        return denied
    rest = path[len(WF1_PREFIX):]
    if rest == "" and request.method == "GET":
        return jsonify(wf1.describe())
    if rest == "/validate" and request.method == "POST":
        if not _HEAVY.acquire(blocking=False):
            return _busy()
        try:
            strict_arg = str(request.args.get("strict", "1")).strip().lower()
            if strict_arg not in ("0", "1", "true", "false"):
                return jsonify({"error": "BAD_REQUEST",
                                "message": "strict must be 0 or 1"}), 400
            # require_budget: additive, disclosed (2026-11-04 five-month live test) override.
            # Default "1" preserves every already-validated caller's exact prior behaviour.
            require_budget_arg = str(request.args.get("require_budget", "1")).strip().lower()
            if require_budget_arg not in ("0", "1", "true", "false"):
                return jsonify({"error": "BAD_REQUEST",
                                "message": "require_budget must be 0 or 1"}), 400
            out = wf1.validate_and_extract(
                request.get_data(),
                raw_tb_source_sheet=request.args.get("raw_tb_sheet") or "RAW TB",
                budget_source_sheet=request.args.get("budget_sheet") or "Budget 26-27",
                strict=strict_arg in ("1", "true"),
                require_budget=require_budget_arg in ("1", "true"),
            )
        except wf1.Wf1InputError as e:
            return jsonify({"error": "INPUT_REJECTED", "message": str(e)}), 422
        finally:
            _HEAVY.release()
        out["run_id"] = request.args.get("run_id")
        out["file_name"] = request.args.get("file_name")
        return jsonify(out)
    return jsonify({"error": "NOT_FOUND",
                    "message": "unknown WF-1 route %s %s" % (request.method, request.path)}), 404


@app.before_request
def _wf4_routes():
    """WF-4 (Consolidated MIS Reporting Engine) output workbook. Handled BEFORE the WF-0/WF-1
    hooks and entirely separately, so no WF-0/WF-1 route changes behaviour. Stateless: SQL Server
    computes every value; this phase only renders them as formulas (never re-derives a number)."""
    path = request.path.rstrip("/")
    if not path.startswith(WF4_PREFIX):
        return None
    denied = mis_flask_app.guard()
    if denied:
        return denied
    rest = path[len(WF4_PREFIX):]
    if rest == "" and request.method == "GET":
        return jsonify(wf4.describe())
    if rest == "/build" and request.method == "POST":
        # force=True: n8n's httpRequest node (raw body mode, rawContentType="application/json")
        # does not reliably set a Content-Type the strict mimetype check accepts, so get_json
        # with only silent=True returned None for a genuinely valid JSON body (found live,
        # 2026-10-27). force=True parses the body as JSON regardless of the Content-Type header.
        payload = request.get_json(silent=True, force=True)
        if payload is None:
            return jsonify({"error": "PAYLOAD_REJECTED", "message": "the body must be a JSON object (see GET /v1/phases/mis_wf4_reporting)"}), 400
        if not _HEAVY.acquire(timeout=240):
            return _busy()
        try:
            data = wf4.build(payload)
        except wf4.PayloadError as e:
            return jsonify({"error": "PAYLOAD_REJECTED", "message": str(e)}), 400
        finally:
            _HEAVY.release()
        sha = hashlib.sha256(data).hexdigest()
        resp = Response(data, mimetype=XLSX_MIME)
        resp.headers["X-Workbook-Bytes"] = str(len(data))
        resp.headers["X-Workbook-Sha256"] = sha
        resp.headers["X-Output-File-Name"] = "MIS_WF4_REPORT_%s.xlsx" % sha[:12]
        resp.headers["Content-Disposition"] = 'attachment; filename="%s"' % resp.headers["X-Output-File-Name"]
        return resp
    return jsonify({"error": "NOT_FOUND", "message": "unknown WF-4 route %s %s" % (request.method, request.path)}), 404


@app.before_request
def _wf5_routes():
    """WF-5 (Plant-Level MIS Engine) output workbook. Handled BEFORE the WF-0/WF-1/WF-4 hooks and
    entirely separately, so no earlier phase's route changes behaviour. Stateless: SQL Server
    computes every value (mis.usp_wf5_*); this phase only renders them as formulas / a genuine
    native pivot against an embedded, read-only copy of the upstream WF-4 'Current Month PL' tab
    -- it never reads or writes any WF-1..WF-4 output file itself."""
    path = request.path.rstrip("/")
    if not path.startswith(WF5_PREFIX):
        return None
    denied = mis_flask_app.guard()
    if denied:
        return denied
    rest = path[len(WF5_PREFIX):]
    if rest == "" and request.method == "GET":
        return jsonify(wf5.describe())
    if rest == "/parse" and request.method == "POST":
        if not _HEAVY.acquire(timeout=240):
            return _busy()
        try:
            cells = wf5.parse_current_month_pl_cells(request.get_data())
        except wf5.ParseError as e:
            return jsonify({"error": "INPUT_REJECTED", "message": str(e)}), 422
        finally:
            _HEAVY.release()
        return jsonify({"sha256": hashlib.sha256(request.get_data()).hexdigest(), "cells": cells})
    if rest == "/build" and request.method == "POST":
        payload = request.get_json(silent=True, force=True)
        if payload is None:
            return jsonify({"error": "PAYLOAD_REJECTED", "message": "the body must be a JSON object (see GET /v1/phases/mis_wf5_reporting)"}), 400
        if not _HEAVY.acquire(timeout=240):
            return _busy()
        try:
            data = wf5.build(payload)
        except wf5.PayloadError as e:
            return jsonify({"error": "PAYLOAD_REJECTED", "message": str(e)}), 400
        finally:
            _HEAVY.release()
        sha = hashlib.sha256(data).hexdigest()
        resp = Response(data, mimetype=XLSX_MIME)
        resp.headers["X-Workbook-Bytes"] = str(len(data))
        resp.headers["X-Workbook-Sha256"] = sha
        resp.headers["X-Output-File-Name"] = "MIS_WF5_REPORT_%s.xlsx" % sha[:12]
        resp.headers["Content-Disposition"] = 'attachment; filename="%s"' % resp.headers["X-Output-File-Name"]
        return resp
    return jsonify({"error": "NOT_FOUND", "message": "unknown WF-5 route %s %s" % (request.method, request.path)}), 404


@app.before_request
def _wf6_routes():
    """WF-6 Finalize (10-tab merged customer workbook). Handled BEFORE the WF-0..WF-5 hooks and
    entirely separately; no earlier phase's route changes behaviour. Stateless: SQL Server computes
    every value (R__15/R__17/R__20/R__21); this route is pure data-shape plumbing and final-workbook
    assembly via mis_wf6a_final_workbook.build()."""
    path = request.path.rstrip("/")
    if not path.startswith(WF6_PREFIX):
        return None
    denied = mis_flask_app.guard()
    if denied:
        return denied
    rest = path[len(WF6_PREFIX):]
    if rest == "" and request.method == "GET":
        return jsonify(wf6.describe())
    if rest == "/build" and request.method == "POST":
        payload = request.get_json(silent=True, force=True)
        if payload is None:
            return jsonify({"error": "PAYLOAD_REJECTED",
                            "message": "the body must be a JSON object (see GET /v1/phases/mis_wf6_finalize)"}), 400
        if not _HEAVY.acquire(timeout=300):
            return _busy()
        try:
            data = wf6.build(payload)
        except wf6.PayloadError as e:
            return jsonify({"error": "PAYLOAD_REJECTED", "message": str(e)}), 400
        finally:
            _HEAVY.release()
        sha = hashlib.sha256(data).hexdigest()
        resp = Response(data, mimetype=XLSX_MIME)
        resp.headers["X-Workbook-Bytes"] = str(len(data))
        resp.headers["X-Workbook-Sha256"] = sha
        # Human-readable deterministic name (added 2026-11-05, owner direction: "output sheet
        # should not be random, it should be MED INDIA MIS <Month - Year>") -- derived from the
        # payload's own wf4_pl_inr_current_period ('YYYY-MM'), never invented. File-Service-safe
        # (no spaces -- CLAUDE.md Sec.6 rule 3). Falls back to the pre-2026-11-05 hash-based name
        # only if that key is absent (a caller that never supplied the PL INR history feature).
        #
        # Found live, 2026-11-05 (five-month E2E production test): a purely "MED_INDIA_MIS_
        # <Month>-<Year>.xlsx" name with NO per-run distinguishing suffix collided with
        # HTTP 409 ALREADY_EXISTS the moment the SAME period was finalized a second time -- the
        # File Service's Output-zone PUT route deliberately never overwrites an existing name
        # (services/mis_file_service/server.js: "Callers needing a fresh write use a new (e.g.
        # run-id-stamped) name"), and a real client WILL legitimately re-run a month's report
        # (a data correction, a re-run after a fix -- exactly what this project's own 2026-11-05
        # session just did for April). A short content-hash suffix keeps the name still clearly
        # readable as "MED INDIA MIS <Month-Year>" while making every distinct build's own file
        # genuinely unique, and keeps a byte-identical re-publish idempotent (same content -> same
        # suffix -> same name -> the File Service's own existing-file check correctly recognizes
        # it as already published rather than creating a misleading duplicate -- CLAUDE.md Sec.6
        # rule 6).
        period = payload.get("wf4_pl_inr_current_period") if isinstance(payload, dict) else None
        if period and len(period) == 7 and period[4] == "-":
            month_name = ["January", "February", "March", "April", "May", "June", "July",
                         "August", "September", "October", "November", "December"][int(period[5:7]) - 1]
            file_name = "MED_INDIA_MIS_%s-%s_%s.xlsx" % (month_name, period[:4], sha[:8])
        else:
            file_name = "MIS_FINAL_REPORT_%s.xlsx" % sha[:12]
        resp.headers["X-Output-File-Name"] = file_name
        resp.headers["Content-Disposition"] = 'attachment; filename="%s"' % file_name
        return resp
    return jsonify({"error": "NOT_FOUND",
                    "message": "unknown WF-6 route %s %s" % (request.method, request.path)}), 404


@app.before_request
def _mis_routes():
    path = request.path.rstrip("/")
    if not path.startswith(PREFIX):
        return None                                  # every non-MIS request goes to the unchanged shared routes
    denied = mis_flask_app.guard()
    if denied:
        return denied
    rest = path[len(PREFIX):]
    if rest == "" and request.method == "GET":
        return jsonify(mis.describe())
    if rest.startswith("/intake/") and request.method == "POST":
        kind = rest[len("/intake/"):]
        try:
            out = mis.intake(kind, request.get_data(), request.args.get("file_name"), int(request.args.get("batch_size", "1000")))
        except mis.IntakeError as e:
            code = 422 if "WRONG_FILE_KIND" in str(e) else (404 if "unknown intake kind" in str(e) else 400)
            return jsonify({"error": "INTAKE_FAILED", "message": str(e)}), code
        except ValueError as e:
            return jsonify({"error": "INTAKE_FAILED", "message": str(e)}), 400
        return jsonify(out)
    if rest == "/build" and request.method == "POST":
        sql_expected = None
        if request.headers.get("X-Expected"):          # optional: validate the built bytes against the counts SQL reported, in the same call (compact WF-0.2)
            try:
                sql_expected = json.loads(request.headers["X-Expected"])
                for k in ("data_rows", "aggregated_rows", "finding_rows", "pl_rows", "recon_pass", "recon_fail", "proceed", "run_id"):
                    sql_expected[k]
            except (ValueError, KeyError, TypeError):
                return jsonify({"error": "BAD_REQUEST", "message": "header X-Expected must be JSON with data_rows, aggregated_rows, finding_rows, pl_rows, recon_pass, recon_fail, proceed, run_id"}), 400
        payload = request.get_json(silent=True)
        if payload is None:
            return jsonify({"error": "PAYLOAD_REJECTED", "message": "the body must be the JSON payload of mis.usp_wf02_output_payload"}), 400
        if isinstance(payload, dict) and "payload" in payload and isinstance(payload["payload"], str):
            try:
                payload = json.loads(payload["payload"])        # n8n may wrap the SQL FOR JSON column as {"payload": "<json text>"}
            except ValueError:
                return jsonify({"error": "PAYLOAD_REJECTED", "message": "payload text is not JSON"}), 400
        if not _HEAVY.acquire(timeout=240):
            return _busy()
        try:
            data, summary = mis.build(payload)
        except mis.PayloadError as e:
            return jsonify({"error": "PAYLOAD_REJECTED", "message": str(e)}), 400
        finally:
            _HEAVY.release()
        # build verifies itself before answering: a workbook that does not pass validation is never returned as a success
        rep = mis.validate(data, dict(summary, tolerance_inr=payload["run"]["tolerance_inr"]))
        if not rep["passed"]:
            return jsonify({"error": "BUILD_VALIDATION_FAILED", "failed": rep["failed"]}), 500
        if sql_expected is not None:
            exp = dict(sql_expected)
            exp.setdefault("tolerance_inr", payload["run"]["tolerance_inr"])
            rep2 = mis.validate(data, exp)
            if not rep2["passed"]:
                return jsonify({"error": "EXPECTATION_MISMATCH", "message": "the built workbook does not reproduce the counts SQL reported (X-Expected)",
                                "failed": rep2["failed"]}), 422
        resp = Response(data, mimetype=XLSX_MIME)
        resp.headers["X-Validation"] = "passed:self+sql-expectation" if sql_expected is not None else "passed:self"
        resp.headers["X-Workbook-Bytes"] = str(len(data))
        resp.headers["X-Workbook-Sha256"] = summary["sha256"]
        resp.headers["X-Output-File-Name"] = summary["output_file_name"]
        resp.headers["X-Workbook-Summary"] = json.dumps(summary)
        resp.headers["Content-Disposition"] = 'attachment; filename="%s"' % summary["output_file_name"]
        return resp
    if rest == "/validate" and request.method == "POST":
        try:
            expected = json.loads(request.headers.get("X-Expected", ""))
            for k in ("data_rows", "aggregated_rows", "finding_rows", "pl_rows", "recon_pass", "recon_fail", "proceed", "run_id"):
                expected[k]
        except (ValueError, KeyError):
            return jsonify({"error": "BAD_REQUEST", "message": "header X-Expected must be JSON with data_rows, aggregated_rows, finding_rows, pl_rows, recon_pass, recon_fail, proceed, run_id"}), 400
        data = request.get_data()
        if not _HEAVY.acquire(timeout=240):
            return _busy()
        try:
            rep = mis.validate(data, expected)
        except Exception as e:                       # an unreadable workbook is a failed validation, never a pass
            rep = {"passed": False, "checks": [], "failed": [{"check": "workbook can be validated", "ok": False, "detail": str(e)[:300]}]}
        finally:
            _HEAVY.release()
        rep["sha256"] = hashlib.sha256(data).hexdigest()
        rep["size"] = len(data)
        return jsonify(rep)
    return jsonify({"error": "NOT_FOUND", "message": "unknown MIS route %s %s" % (request.method, request.path)}), 404
