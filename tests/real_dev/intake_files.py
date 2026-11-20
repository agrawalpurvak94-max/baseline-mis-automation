"""Runs the Workbook Builder's MIS intake (services/mis_workbook_builder/mis_wf0_raw_tb.intake - the same code the builder endpoint runs) on the three input files
of a period and writes <out>/intake_<KIND>.json (sha256, rows_in_file, batches) plus <out>/matrices.json (the staged rows as matrices, for the oracle).
Usage: python -I -B intake_files.py <input_dir> <YYYY-MM> <out_dir> [batch_size]"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "services", "mis_workbook_builder"))
import mis_wf0_raw_tb as mis   # noqa: E402

KINDS = {"FBL3N": "fbl3n", "KE5Z": "ke5z", "RAWTB": "raw-tb"}


def main(inp, period, out, bs=1000):
    os.makedirs(out, exist_ok=True)
    mats, summ = {}, {}
    for K, kind in KINDS.items():
        fn = "MIS_%s_%s.xlsx" % (K, period)
        data = open(os.path.join(inp, fn), "rb").read()
        r = mis.intake(kind, data, fn, bs)
        json.dump(r, open(os.path.join(out, "intake_%s.json" % K), "w", encoding="utf-8", newline="\n"))
        rows = [row for b in r["batches"] for row in json.loads(b["rows_json"])]
        mats[K] = [row["cells"] for row in rows]
        summ[K] = {"file": fn, "sha256": r["sha256"], "rows_in_file": r["rows_in_file"], "batches": r["batch_count"], "sheet": r["sheet_name"]}
    json.dump(mats, open(os.path.join(out, "matrices.json"), "w", encoding="utf-8", newline="\n"))
    json.dump(summ, open(os.path.join(out, "intake_summary.json"), "w", encoding="utf-8", newline="\n"), indent=1)
    print(json.dumps(summ))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 1000)
