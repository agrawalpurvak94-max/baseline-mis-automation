"""Live HTTP contract test of the MIS Workbook Builder (container medreich-mis-workbook-builder, image built standalone via
services/mis_workbook_builder/Dockerfile.mis -- mis_flask_app.create_app() + mis_phase_registry, no Inventory Automation module/route). Stateless: nothing is
written anywhere except the evidence folder. The API key is read from a file into memory only and never printed or written.
Cases: auth, phase listing (exactly the 5 MIS phases, no Inventory phase), known Inventory routes/phases absent (404), intake valid / wrong kind / bad name /
unknown kind / empty body, build valid (real SQL payload, raw and n8n-wrapped) / malformed / not JSON, validate valid / tampered / garbage / missing
expectation.
Usage: python -I -B mis_builder_live.py <base_url> <key_file> <ca_cert> <input_dir> <intake_summary.json> <run.json> <payload.json> <out_dir>

(2026-11-20, isolation refactor: this file used to assert "every shared phase still listed" / "shared phase still answered by the shared app" -- that was
proof the OLD shared_app.create_app() wiring worked, which is exactly the coupling Phase B1 removed. Updated to assert the opposite: the MIS phase registry
now lists only MIS's own 5 phases, and every known Inventory phase name / route is genuinely gone (404), not just hidden.)"""
import hashlib
import io
import json
import os
import ssl
import sys
import urllib.error
import urllib.request

import openpyxl

PH = "/v1/phases/mis_wf0_raw_tb"
MIS_PHASES = ("mis_wf0_raw_tb", "mis_wf1_inputs", "mis_wf4_reporting", "mis_wf5_reporting", "mis_wf6_finalize")
# Known Inventory Automation phase names / routes that were live inside this process before the
# Phase B1 isolation refactor (mis_app.py no longer imports shared_app/ih_service/phase_registry).
INVENTORY_PHASES = ("phase1_ymmage2", "phase2_inventory_holding", "phase3_bulk_fg")
INVENTORY_ROUTES = ("/build", "/build-pilot", "/ih/parse-am-list", "/ih/build-workbook", "/ih/validate-workbook", "/p3/build-bulk-fg")


class Svc:
    def __init__(self, base, key, ca):
        self.base, self.key = base.rstrip("/"), key
        self.ctx = ssl.create_default_context(cafile=ca)
        self.ctx.check_hostname = False          # self-signed cert; chain verified against the cert file

    def call(self, method, path, body=None, ctype=None, headers=None, auth=True):
        req = urllib.request.Request(self.base + path, data=body, method=method)
        if auth:
            req.add_header("X-API-Key", self.key)
        if ctype:
            req.add_header("Content-Type", ctype)
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, context=self.ctx, timeout=300) as r:
                return r.status, r.read(), {k.lower(): v for k, v in r.headers.items()}
        except urllib.error.HTTPError as e:
            return e.code, e.read(), {k.lower(): v for k, v in e.headers.items()}


def j(b):
    try:
        return json.loads(b)
    except Exception:
        return None


def rd(p):
    return json.load(open(p, encoding="utf-8-sig"))


def main(base, key_file, ca, inp, summary_p, run_p, payload_p, out):
    os.makedirs(out, exist_ok=True)
    s = Svc(base, open(key_file, encoding="utf-8").read().strip(), ca)
    summ, run, payload_txt = rd(summary_p), rd(run_p), open(payload_p, encoding="utf-8-sig").read()
    exp = run["expected"]
    checks = []

    def check(name, ok, detail=None):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    st, b, _ = s.call("GET", "/healthz", auth=False)
    check("healthz 200", st == 200, j(b))
    st, _, _ = s.call("GET", PH, auth=False)
    check("MIS route without X-API-Key -> 401", st == 401, st)
    st, b, _ = s.call("GET", "/v1/phases")
    phases = j(b)
    names = sorted(p["phase"] if isinstance(p, dict) else p for p in (phases.get("phases", phases) if isinstance(phases, dict) else phases or []))
    check("phase list is exactly the 5 MIS phases, no more, no less", st == 200 and names == sorted(MIS_PHASES), names)
    for inv_phase in INVENTORY_PHASES:
        check("Inventory phase %s absent from /v1/phases" % inv_phase, inv_phase not in names, names)
        st, _, _ = s.call("GET", "/v1/phases/" + inv_phase)
        check("GET /v1/phases/%s -> 404 UNKNOWN_PHASE (not answered by any Inventory app)" % inv_phase, st == 404, st)
    for inv_route in INVENTORY_ROUTES:
        st, _, _ = s.call("GET", inv_route)
        check("known Inventory route GET %s -> 404 (route does not exist in this app)" % inv_route, st == 404, st)
    st, b, _ = s.call("GET", PH)
    check("MIS phase description", st == 200 and (j(b) or {}).get("phase") == "mis_wf0_raw_tb", (j(b) or {}).get("capabilities"))

    kinds = {"FBL3N": "fbl3n", "KE5Z": "ke5z", "RAWTB": "raw-tb"}
    for K, kind in kinds.items():
        fn = summ[K]["file"]
        data = open(os.path.join(inp, fn), "rb").read()
        st, b, _ = s.call("POST", "%s/intake/%s?file_name=%s" % (PH, kind, fn), body=data, ctype="application/octet-stream")
        r = j(b) or {}
        check("intake %s valid -> 200, sha256 + rows = local intake" % K, st == 200 and r.get("sha256") == summ[K]["sha256"] == hashlib.sha256(data).hexdigest()
              and r.get("rows_in_file") == summ[K]["rows_in_file"] and r.get("batch_count") == summ[K]["batches"], {k: r.get(k) for k in ("rows_in_file", "batch_count")})
    small = open(os.path.join(inp, summ["RAWTB"]["file"]), "rb").read()
    fb = open(os.path.join(inp, summ["FBL3N"]["file"]), "rb").read()
    st, b, _ = s.call("POST", PH + "/intake/ke5z", body=fb, ctype="application/octet-stream")
    check("intake FBL3N bytes as ke5z -> 422 WRONG_FILE_KIND", st == 422 and "WRONG_FILE_KIND" in (j(b) or {}).get("message", ""), st)
    st, b, _ = s.call("POST", PH + "/intake/raw-tb?file_name=MIS_FBL3N_2026-08.xlsx", body=small, ctype="application/octet-stream")
    check("intake with a mismatched file name -> 400", st == 400, (j(b) or {}).get("message"))
    st, _, _ = s.call("POST", PH + "/intake/budget", body=small, ctype="application/octet-stream")
    check("intake unknown kind -> 404", st == 404, st)
    st, _, _ = s.call("POST", PH + "/intake/fbl3n", body=b"", ctype="application/octet-stream")
    check("intake empty body (missing input) -> 400", st == 400, st)
    st, _, _ = s.call("POST", PH + "/intake/fbl3n", body=b"not an xlsx", ctype="application/octet-stream")
    check("intake non-xlsx -> 400", st == 400, st)

    st, wb, h = s.call("POST", PH + "/build", body=payload_txt.encode("utf-8"), ctype="application/json")
    summary = j(h.get("x-workbook-summary", "")) or {}
    check("build real payload -> 200 xlsx", st == 200 and wb[:2] == b"PK", st)
    check("X-Workbook-Sha256 = sha256 of the body", h.get("x-workbook-sha256") == hashlib.sha256(wb).hexdigest(), h.get("x-workbook-sha256"))
    check("X-Output-File-Name = SQL output_file_name", h.get("x-output-file-name") == exp["output_file_name"], h.get("x-output-file-name"))
    check("summary counts = SQL expectation", all(summary.get(k) == exp[k] for k in ("data_rows", "aggregated_rows", "finding_rows", "pl_rows", "recon_pass", "recon_fail"))
          and summary.get("proceed") == bool(exp["proceed"]), {k: (summary.get(k), exp.get(k)) for k in ("data_rows", "pl_rows", "recon_pass", "recon_fail")})
    built = os.path.join(out, h.get("x-output-file-name") or "built.xlsx")
    if st == 200:
        open(built, "wb").write(wb)
    st2, wb2, h2 = s.call("POST", PH + "/build", body=json.dumps({"payload": payload_txt}).encode("utf-8"), ctype="application/json")
    check("build n8n-wrapped {payload: <json text>} -> 200, same counts", st2 == 200 and j(h2.get("x-workbook-summary", "")).get("pl_rows") == exp["pl_rows"], st2)
    bad = json.loads(payload_txt)
    bad.pop("raw_tb")
    st, b, _ = s.call("POST", PH + "/build", body=json.dumps(bad).encode("utf-8"), ctype="application/json")
    check("build payload missing raw_tb -> 400 PAYLOAD_REJECTED", st == 400 and (j(b) or {}).get("error") == "PAYLOAD_REJECTED", (j(b) or {}).get("message"))
    st, b, _ = s.call("POST", PH + "/build", body=b"{not json", ctype="application/json")
    check("build non-JSON body -> 400", st == 400, st)
    st, b, _ = s.call("POST", PH + "/build", body=json.dumps({"payload": "{broken"}).encode(), ctype="application/json")
    check("build wrapped non-JSON text -> 400", st == 400, st)

    xexp = json.dumps({k: exp[k] for k in ("data_rows", "aggregated_rows", "finding_rows", "pl_rows", "recon_pass", "recon_fail", "run_id")} | {"proceed": bool(exp["proceed"]), "tolerance_inr": float(exp["tolerance_inr"])})
    st, b, _ = s.call("POST", PH + "/validate", body=wb, ctype="application/octet-stream", headers={"X-Expected": xexp})
    v = j(b) or {}
    check("validate built workbook -> passed", st == 200 and v.get("passed") is True and v.get("sha256") == hashlib.sha256(wb).hexdigest(), v.get("failed"))
    t = openpyxl.load_workbook(io.BytesIO(wb))
    t["WF0 Working"]["K5"] = "=G5+H5"
    tb = io.BytesIO()
    t.save(tb)
    st, b, _ = s.call("POST", PH + "/validate", body=tb.getvalue(), ctype="application/octet-stream", headers={"X-Expected": xexp})
    check("validate tampered workbook -> passed=false (never a false success)", st == 200 and (j(b) or {}).get("passed") is False, [f["check"] for f in (j(b) or {}).get("failed", [])])
    st, b, _ = s.call("POST", PH + "/validate", body=b"garbage", ctype="application/octet-stream", headers={"X-Expected": xexp})
    check("validate garbage -> passed=false", st == 200 and (j(b) or {}).get("passed") is False, st)
    st, b, _ = s.call("POST", PH + "/validate", body=wb, ctype="application/octet-stream")
    check("validate without X-Expected -> 400", st == 400, st)
    st, b, _ = s.call("POST", PH + "/validate", body=wb, ctype="application/octet-stream", headers={"X-Expected": json.dumps(json.loads(xexp) | {"recon_fail": 1})})
    check("validate with a wrong expectation -> passed=false", (j(b) or {}).get("passed") is False, st)
    # mis-v2: build + validation against the SQL expectation in ONE call (compact WF-0.2)
    st, wb3, h3 = s.call("POST", PH + "/build", body=payload_txt.encode("utf-8"), ctype="application/json", headers={"X-Expected": xexp})
    check("build with X-Expected (SQL counts) -> 200, X-Validation passed:self+sql-expectation, X-Workbook-Bytes",
          st == 200 and h3.get("x-validation") == "passed:self+sql-expectation" and h3.get("x-workbook-bytes") == str(len(wb3)), (st, h3.get("x-validation")))
    st, b, _ = s.call("POST", PH + "/build", body=payload_txt.encode("utf-8"), ctype="application/json", headers={"X-Expected": json.dumps(json.loads(xexp) | {"recon_fail": 1})})
    check("build with a wrong X-Expected -> 422 EXPECTATION_MISMATCH (no workbook returned)", st == 422 and (j(b) or {}).get("error") == "EXPECTATION_MISMATCH", st)
    st, b, _ = s.call("POST", PH + "/build", body=payload_txt.encode("utf-8"), ctype="application/json", headers={"X-Expected": "{not json"})
    check("build with a malformed X-Expected -> 400", st == 400, st)
    st, _, _ = s.call("DELETE", PH + "/build")
    check("unknown MIS route -> 404", st == 404, st)

    rep = {"base_url": base, "built_workbook": built if os.path.exists(built) else None, "built_sha256": hashlib.sha256(wb).hexdigest() if wb[:2] == b"PK" else None,
           "checks": checks, "passed": sum(c["ok"] for c in checks), "failed": sum(not c["ok"] for c in checks)}
    rep["ok"] = rep["failed"] == 0
    p = os.path.join(out, "builder_live.json")
    if os.path.exists(p):
        raise SystemExit("evidence exists (never overwritten): " + p)
    json.dump(rep, open(p, "w", encoding="utf-8", newline="\n"), indent=1, default=str)
    for c in checks:
        print(("PASS " if c["ok"] else "FAIL ") + c["check"] + ("" if c["ok"] else "  " + json.dumps(c["detail"], default=str)[:200]))
    print("passed=%d failed=%d" % (rep["passed"], rep["failed"]))
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:9]))
