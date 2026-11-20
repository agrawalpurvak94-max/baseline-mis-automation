"""Live contract test of the MIS File Service instance (container medreich-mis-file-service, root C:\\Medreich-Replica\\files\\MedreichMIS -> /data).
Read-mostly: the only write is ONE uniquely named test file PUT into the MIS Output folder (kept as evidence; never overwritten). The Inventory folders
(C:\\Medreich-Replica\\files\\Input / Output) are only LISTED on the host to prove they are not visible through the MIS service; nothing in them is read,
written, moved or deleted. The API key is read from a file into memory only and never printed or written.
Usage: python -I -B mis_file_service_live.py <base_url> <key_file> <ca_cert> <mis_root> <inventory_root> <out.json>"""
import datetime
import hashlib
import json
import os
import ssl
import sys
import urllib.error
import urllib.request


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


class Svc:
    def __init__(self, base, key, ca):
        self.base, self.key = base.rstrip("/"), key
        self.ctx = ssl.create_default_context(cafile=ca)
        self.ctx.check_hostname = False          # self-signed cert CN = medreich-file-service; chain is still verified against the cert file

    def call(self, method, path, body=None, auth=True):
        req = urllib.request.Request(self.base + path, data=body, method=method)
        if auth:
            req.add_header("X-API-Key", self.key)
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


def main(base, key_file, ca, mis_root, inv_root, out):
    key = open(key_file, encoding="utf-8").read().strip()
    s = Svc(base, key, ca)
    checks = []

    def check(name, ok, detail=None):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    mis_in = os.path.join(mis_root, "Input")
    before = {n: (sha(os.path.join(mis_in, n)), os.path.getmtime(os.path.join(mis_in, n))) for n in os.listdir(mis_in) if os.path.isfile(os.path.join(mis_in, n))}
    inv_names = set()
    for sub in ("Input", "Output"):
        d = os.path.join(inv_root, sub)
        if os.path.isdir(d):
            inv_names |= {n for n in os.listdir(d) if os.path.isfile(os.path.join(d, n))}

    st, b, _ = s.call("GET", "/healthz", auth=False)
    check("healthz 200 ok (input readable, output writable)", st == 200 and j(b) == {"status": "ok", "input_dir_ok": True, "output_dir_ok": True}, j(b))
    st, b, _ = s.call("GET", "/files/input", auth=False)
    check("list without X-API-Key -> 401", st == 401, st)
    s_bad = Svc(base, "x" * len(key), ca)
    st, _, _ = s_bad.call("GET", "/files/input")
    check("list with wrong key -> 401", st == 401, st)

    st, b, _ = s.call("GET", "/files/input")
    listed = sorted(f["name"] for f in (j(b) or {}).get("files", []))
    check("list 200 = exactly the MIS Input files", st == 200 and listed == sorted(before), listed)
    check("no Inventory file name visible through the MIS service", not (set(listed) & (inv_names - set(before))), sorted(set(listed) & inv_names))

    for n, (h, _) in sorted(before.items()):
        st, b, _ = s.call("GET", "/files/input/%s/metadata" % n)
        md = j(b) or {}
        check("metadata %s sha256 = host file sha256" % n, st == 200 and md.get("sha256") == h and md.get("size") == os.path.getsize(os.path.join(mis_in, n)), {"status": st, "sha256": md.get("sha256")})
    small = min(before, key=lambda n: os.path.getsize(os.path.join(mis_in, n)))
    st, b, _ = s.call("GET", "/files/input/" + small)
    check("download %s bytes = host bytes" % small, st == 200 and hashlib.sha256(b).hexdigest() == before[small][0], st)

    for bad, why in (("..%2F..%2Fsecrets%2Ffas_api_key.txt", "encoded traversal"), ("..%5CInput%5Cx.xlsx", "encoded backslash"), (".hidden.xlsx", "leading dot"),
                     ("MIS_FBL3N_2026-08.exe", "extension not allowed")):
        st, b, _ = s.call("GET", "/files/input/%s/metadata" % bad)
        check("reject %s -> 400/404, never 200" % why, st in (400, 404), {"status": st, "body": j(b)})
    st, _, _ = s.call("GET", "/files/input/MIS_FBL3N_1999-01.xlsx/metadata")
    check("missing input -> 404", st == 404, st)
    st, _, _ = s.call("PUT", "/files/input/MIS_FBL3N_2026-08.xlsx", body=b"x")
    check("PUT into Input not routed (inputs immutable) -> 404", st == 404, st)
    st, _, _ = s.call("DELETE", "/files/input/MIS_FBL3N_2026-08.xlsx")
    check("DELETE not routed -> 404", st == 404, st)

    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S")
    name = "MIS_FSTEST_%s.xlsx" % ts
    payload = ("MIS file-service contract test %s\n" % ts).encode()
    st, b, _ = s.call("PUT", "/files/output/" + name, body=payload)
    up = j(b) or {}
    check("PUT new unique output -> 201 + sha256", st == 201 and up.get("sha256") == hashlib.sha256(payload).hexdigest(), {"status": st, "body": up})
    st, b, _ = s.call("GET", "/files/output/%s/metadata" % name)
    check("output metadata sha256 = uploaded sha256", st == 200 and (j(b) or {}).get("sha256") == hashlib.sha256(payload).hexdigest(), st)
    st, b, _ = s.call("PUT", "/files/output/" + name, body=b"overwrite attempt")
    check("PUT same output name again -> 409 (never overwritten)", st == 409, j(b))
    st, b, _ = s.call("GET", "/files/output/%s/metadata" % name)
    check("output unchanged after rejected overwrite", (j(b) or {}).get("sha256") == hashlib.sha256(payload).hexdigest(), None)
    check("output landed in the MIS Output folder on the host", os.path.isfile(os.path.join(mis_root, "Output", name)), name)
    check("output did NOT land in the Inventory Output folder", not os.path.exists(os.path.join(inv_root, "Output", name)), None)

    after = {n: (sha(os.path.join(mis_in, n)), os.path.getmtime(os.path.join(mis_in, n))) for n in os.listdir(mis_in) if os.path.isfile(os.path.join(mis_in, n))}
    check("MIS inputs unchanged (sha256 + mtime)", after == before, None)

    rep = {"tested_utc": ts, "base_url": base, "test_output_file": name, "checks": checks, "passed": sum(c["ok"] for c in checks), "failed": sum(not c["ok"] for c in checks)}
    rep["ok"] = rep["failed"] == 0
    if os.path.exists(out):
        raise SystemExit("evidence file exists (never overwritten): " + out)
    json.dump(rep, open(out, "w", encoding="utf-8", newline="\n"), indent=1, default=str)
    for c in checks:
        print(("PASS " if c["ok"] else "FAIL ") + c["check"])
    print("passed=%d failed=%d" % (rep["passed"], rep["failed"]))
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:7]))
