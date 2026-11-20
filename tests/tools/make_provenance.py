"""One-off: record SHA-256 of the Spike 0 artefacts that recorded-evidence tests read. Refuses to overwrite an existing provenance file."""
import hashlib, json, os, sys
ROOT = r"C:\Medreich-Replica\Medreich-MIS-Dev"  # authoritative since the 2026-10-25 migration; this tool is one-off and already run
OUT = os.path.join(ROOT, "repo", "tests", "fixtures", "provenance.json")
FILES = ["jobs/out/j02_V0_refresh.result.json", "jobs/out/j10_V0r_full.result.json", "jobs/out/j11_V0r_full.result.json",
         "jobs/out/j11_V0r_full_refreshed.xlsx", "jobs/out/j12_V1_value_changed.result.json", "jobs/out/j21_mut_V2_row_appended.result.json",
         "jobs/out/j22_mut_V3_row_removed.result.json", "jobs/out/j23_mut_V4_header_renamed.result.json", "jobs/out/j24_mut_V5_new_item.result.json",
         "jobs/out/j25_mut_V2_row_appended.result.json", "jobs/out/j30_alerts_ON.result.json",
         "test-output/evidence/spike0/R4_excel_variants.json", "test-output/evidence/spike0/verify_j11_V0r_full.json",
         "test-output/evidence/spike0/R8_failclosed_results.json", "test-output/evidence/spike0/spike0_results.md",
         "bin/excel_job.ps1", "bin/Invoke-ExcelJob.ps1", "bin/diag_open.ps1"]
if os.path.exists(OUT):
    sys.exit("provenance.json exists -- not overwriting")
os.makedirs(os.path.dirname(OUT), exist_ok=True)
rec = {}
for f in FILES:
    p = os.path.join(ROOT, *f.split("/"))
    h = hashlib.sha256(open(p, "rb").read()).hexdigest()
    rec[f] = {"sha256": h, "bytes": os.path.getsize(p)}
json.dump({"note": "hash-pinned Spike 0 artefacts used by recorded_evidence/static tests. A mismatch means the evidence changed -> tests FAIL (not skip).", "files": rec}, open(OUT, "w"), indent=1)
print("wrote", OUT, len(rec), "files")
