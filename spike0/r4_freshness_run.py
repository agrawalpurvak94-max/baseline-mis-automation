"""R4 (OOXML side): run the freshness detector over every fixture and compare with the expected verdicts."""
import sys, os, json, datetime
sys.dont_write_bytecode = True
import freshness
from spike0_common import *

EXPECT_FRESH = {"V0r_healthy": True, "V1_value_changed": False, "V2_row_appended": False, "V3_row_removed": False,
                "V4_header_renamed": False, "V5_new_item": False, "V6_time_only": False}
res, ok = {}, True
for v, want in EXPECT_FRESH.items():
    man = json.load(open(os.path.join(SYN, f"spike0_{v}.manifest.json")))
    r = freshness.detect(man["xlsx"], datetime.datetime.fromisoformat(man["data_written_local"]))
    res[v] = {"detector_says_fresh": r["fresh"], "expected_fresh": want, "agree": r["fresh"] == want, "reasons": r["reasons"], "metrics": r["metrics"]}
    ok &= (r["fresh"] == want)
    print(f"{v:20s} detector_fresh={r['fresh']!s:5s} expected={want!s:5s} {'OK ' if r['fresh'] == want else 'DISAGREE'} {r['reasons']}")
res["_all_verdicts_as_expected"] = ok
p = save_json(res, "R4_freshness_detector_ooxml.json")
print("ALL AS EXPECTED:", ok, "->", p)
