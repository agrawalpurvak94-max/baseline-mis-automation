"""Standalone MIS Flask application factory (contract v1).

Replaces the earlier `shared_app.create_app()` wiring: `mis_app.py` used to do
`import shared_app; app = shared_app.create_app()`, which pulled Inventory Automation's own
Phase 1/2/3 business routes (YMMAGE2, Inventory Holding, Bulk & FG) into the same Flask app and
container as MIS's routes. This module re-implements only the generic, business-logic-free
plumbing MIS actually needs -- the X-API-Key guard and the /healthz, /v1/contract, /v1/phases,
/v1/phases/<phase> metadata routes -- and registers nothing but MIS's own phases (via
`mis_phase_registry`). No Inventory Automation module, path, image, or route is imported by or
reachable from this app.

Every MIS business route itself (the WF-0/WF-1/WF-4/WF-5/WF-6 `@app.before_request` hooks) is
still wired up by `mis_app.py`, unchanged -- this module only provides the app object they attach
to and the same generic auth/metadata surface the prior shared app provided.
"""
from __future__ import annotations

import hmac
import os

from flask import Flask, jsonify, request

import mis_phase_registry as phase_registry

# Matches the effective cap the prior shared_app wiring set: max(service.py's 64 MiB, ih_service.py's
# 128 MiB) = 128 MiB. Kept the same so no existing caller sees a smaller request-body limit.
MAX_CONTENT_LENGTH = 128 * 1024 * 1024


def _authorized() -> bool:
    path = os.environ.get("API_KEY_FILE")
    if not path:
        return False  # refuse everything rather than run unauthenticated
    with open(path, encoding="utf-8") as f:
        expected = f.read().strip()
    return hmac.compare_digest(request.headers.get("X-API-Key", ""), expected)


def guard():
    """Return a 401 Flask response if the request's X-API-Key does not match, else None."""
    if not _authorized():
        return jsonify({"error": "UNAUTHORIZED"}), 401
    return None


def create_app() -> Flask:
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = MAX_CONTENT_LENGTH

    @app.get("/healthz")
    def healthz():
        return jsonify({"status": "ok", "service": phase_registry.SERVICE_NAME,
                         "contract_version": phase_registry.CONTRACT_VERSION,
                         "phases": list(phase_registry.VALID_PHASES)})

    def unknown(phase):
        return jsonify({"error": "UNKNOWN_PHASE", "phase": phase,
                         "valid_phases": list(phase_registry.VALID_PHASES)}), 404

    @app.get("/v1/contract")
    def contract():
        denied = guard()
        if denied:
            return denied
        return jsonify({"service": phase_registry.SERVICE_NAME,
                         "contract_version": phase_registry.CONTRACT_VERSION,
                         "phases": phase_registry.describe_all()})

    @app.get("/v1/phases")
    def phases():
        denied = guard()
        if denied:
            return denied
        return jsonify({"contract_version": phase_registry.CONTRACT_VERSION,
                         "phases": list(phase_registry.VALID_PHASES)})

    @app.get("/v1/phases/<phase>")
    def phase_description(phase):
        denied = guard()
        if denied:
            return denied
        if phase not in phase_registry.VALID_PHASES:
            return unknown(phase)
        return jsonify(phase_registry.describe(phase))

    return app
