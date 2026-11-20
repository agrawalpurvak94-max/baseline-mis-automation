"""Key isolation between the MIS services and the Inventory services: each MIS service must accept ONLY its own MIS key and refuse the Inventory key (401).
Keys are read from files into memory only; never printed or written. Usage: python -I -B key_isolation_live.py <out.json>"""
import json
import os
import ssl
import sys
import urllib.error
import urllib.request

S = r"C:\Medreich-Replica\secrets"
C = r"C:\Medreich-Replica\certs"
CASES = [("MIS File Service", "https://127.0.0.1:18443/files/input", C + r"\file-service.crt", "mis_fas_api_key.txt", "fas_api_key.txt"),
         ("MIS Workbook Builder", "https://127.0.0.1:18444/v1/phases/mis_wf0_raw_tb", C + r"\workbook-builder.crt", "mis_wbb_api_key.txt", "wbb_api_key.txt")]


def status(url, ca, key):
    ctx = ssl.create_default_context(cafile=ca)
    ctx.check_hostname = False
    req = urllib.request.Request(url, headers={"X-API-Key": key})
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=30) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def main(out):
    checks = []
    for name, url, ca, mis_key, inv_key in CASES:
        mk, ik = (open(os.path.join(S, f), encoding="utf-8").read().strip() for f in (mis_key, inv_key))
        checks.append({"check": "%s accepts its MIS key" % name, "ok": status(url, ca, mk) == 200})
        checks.append({"check": "%s refuses the Inventory key (401)" % name, "ok": status(url, ca, ik) == 401})
        checks.append({"check": "%s MIS key differs from the Inventory key" % name, "ok": mk != ik})
    rep = {"checks": checks, "ok": all(c["ok"] for c in checks)}
    if os.path.exists(out):
        raise SystemExit("evidence exists: " + out)
    json.dump(rep, open(out, "w", encoding="utf-8"), indent=1)
    for c in checks:
        print(("PASS " if c["ok"] else "FAIL ") + c["check"])
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
