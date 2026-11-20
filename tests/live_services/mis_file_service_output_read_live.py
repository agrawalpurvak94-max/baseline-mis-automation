"""Live verification of the NEW Output-zone read-back route (GET /files/output/<name>) added
2026-10-29 to close the gap documented in CLAUDE.md §5.5/§6: the Output zone could previously
only be published to (PUT) or probed for metadata (GET .../metadata), never read back as content.
Runs against the real container medreich-mis-file-service (image medreich-file-service:mis-v2),
root C:\\Medreich-Replica\\files\\MedreichMIS -> /data. Writes exactly ONE uniquely named test file
into the real MIS Output folder (kept as evidence; never overwritten) and reads it back three ways
(download, metadata, host filesystem) to confirm all three agree on SHA-256.
Negative/security checks (auth, path traversal, invalid filename, missing file, cross-zone
isolation, existing PUT/metadata/Input behaviour) are exercised offline and exhaustively by
services/mis_file_service/test/server.test.js; this script is the live confirmation that the
real deployed container behaves the same way, not a restatement of that suite.
Usage: python -I -B mis_file_service_output_read_live.py <base_url> <key_file> <ca_cert> <mis_root> <out.json>
"""
import datetime
import hashlib
import json
import os
import ssl
import sys
import urllib.error
import urllib.request


def sha(data_or_path, is_path=True):
    if is_path:
        return hashlib.sha256(open(data_or_path, "rb").read()).hexdigest()
    return hashlib.sha256(data_or_path).hexdigest()


class Svc:
    def __init__(self, base, key, ca):
        self.base, self.key = base.rstrip("/"), key
        self.ctx = ssl.create_default_context(cafile=ca)

    def call(self, method, path, body=None, auth=True, key_override=None):
        req = urllib.request.Request(self.base + path, data=body, method=method)
        if auth:
            req.add_header("X-API-Key", key_override if key_override is not None else self.key)
        if body is not None:
            req.add_header("Content-Type", "application/octet-stream")
        try:
            with urllib.request.urlopen(req, context=self.ctx, timeout=60) as r:
                return r.status, r.read(), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read(), dict(e.headers)


def j(b):
    try:
        return json.loads(b)
    except Exception:
        return None


def main(base, key_file, ca, mis_root, out):
    key = open(key_file, encoding="utf-8").read().strip()
    s = Svc(base, key, ca)
    checks = []

    def check(name, ok, detail=None):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S")
    name = "MIS_FSOUTREADTEST_%s.xlsx" % ts
    payload = ("MIS output-read-back live verification %s\n" % ts).encode() * 50  # non-trivial size
    expected_sha = sha(payload, is_path=False)

    st, b, _ = s.call("PUT", "/files/output/" + name, body=payload)
    up = j(b) or {}
    check("PUT new Output file -> 201 + sha256 matches payload", st == 201 and up.get("sha256") == expected_sha, {"status": st, "body": up})

    st, b, hdrs = s.call("GET", "/files/output/" + name, auth=False)
    check("GET Output content without API key -> 401 (new route still authenticated)", st == 401, st)

    st, b, hdrs = s.call("GET", "/files/output/" + name, key_override="x" * len(key))
    check("GET Output content with wrong API key -> 401", st == 401, st)

    st, b, hdrs = s.call("GET", "/files/output/" + name)
    check("GET Output content -> 200", st == 200, st)
    check("GET Output content -> byte-identical to uploaded payload", b == payload, {"len_got": len(b), "len_expected": len(payload)})
    check("GET Output content -> sha256 matches upload sha256", sha(b, is_path=False) == expected_sha, sha(b, is_path=False))
    check("GET Output content -> Content-Type application/octet-stream", hdrs.get("Content-Type") == "application/octet-stream", hdrs.get("Content-Type"))

    st, b, _ = s.call("GET", "/files/output/%s/metadata" % name)
    md = j(b) or {}
    check("Output metadata sha256 matches the downloaded content's sha256", st == 200 and md.get("sha256") == expected_sha, md)

    host_path = os.path.join(mis_root, "Output", name)
    check("host-filesystem copy sha256 matches too (download == metadata == disk)", os.path.isfile(host_path) and sha(host_path) == expected_sha, host_path)

    st, b, _ = s.call("GET", "/files/output/MIS_FSOUTREADTEST_NEVER_PUBLISHED.xlsx")
    check("GET a never-published Output name -> 404, never 200", st == 404 and (j(b) or {}).get("error") == "NOT_FOUND", st)

    st, b, _ = s.call("GET", "/files/output/..%2F..%2Fsecrets%2Fmis_fas_api_key.txt")
    check("GET Output content with encoded traversal -> 400/404, never the API key", st in (400, 404) and b"mis_fas_api_key" not in b, st)

    st, b, _ = s.call("GET", "/files/output/not-a-valid-name.exe")
    check("GET Output content with disallowed extension -> 400", st == 400, st)

    # Existing routes must be unaffected by the new one.
    st, b, _ = s.call("PUT", "/files/output/" + name, body=b"attempted overwrite via the new route's presence")
    check("existing PUT-no-overwrite rule still enforced (409) after adding the GET route", st == 409, st)
    st, b, _ = s.call("GET", "/files/output/" + name)
    check("content unchanged after the rejected overwrite attempt", b == payload, None)

    rep = {
        "tested_utc": ts,
        "base_url": base,
        "test_output_file": name,
        "test_output_sha256": expected_sha,
        "checks": checks,
        "passed": sum(c["ok"] for c in checks),
        "failed": sum(not c["ok"] for c in checks),
    }
    rep["ok"] = rep["failed"] == 0
    if os.path.exists(out):
        raise SystemExit("evidence file exists (never overwritten): " + out)
    json.dump(rep, open(out, "w", encoding="utf-8", newline="\n"), indent=1, default=str)
    for c in checks:
        print(("PASS " if c["ok"] else "FAIL ") + c["check"])
    print("passed=%d failed=%d" % (rep["passed"], rep["failed"]))
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:6]))
