"""Build the synthetic fixtures: V0 healthy + stale variants. All outputs under test-output/synthetic. Each fixture gets a manifest
recording the builder-side data-write time (local naive) used by the freshness detector.
V1..V5: content changed AFTER the cache was built (cache time is fresh, content stale). V6: same content, cache older than the data write."""
import sys, os, json, datetime
sys.dont_write_bytecode = True
import gen_workbook as gw, inject_pivots as ip
from spike0_common import *

SPEC = {"V0_healthy": 0.0, "V1_value_changed": 0.0, "V2_row_appended": 0.0, "V3_row_removed": 0.0, "V4_header_renamed": 0.0,
        "V5_new_item": 0.0, "V6_time_only": 1.0}

if __name__ == "__main__":
    cache_rows = make_dataset()                      # the cache is ALWAYS built from the baseline (V0) data
    for variant, age in SPEC.items():
        base = os.path.join(SYN, f"spike0_{variant}_base.xlsx")
        out = os.path.join(SYN, f"spike0_{variant}.xlsx")
        if os.path.exists(out):
            print("exists, not overwriting:", out); continue
        gw.build(variant, base)
        data_written = datetime.datetime.now()       # builder-side time the source data were written
        m = ip.inject(base, out, cache_rows, refresh_on_load=False, age_days=age)
        man = {"variant": variant, "xlsx": out, "data_written_local": data_written.isoformat(timespec="seconds"),
               "cache_age_days": age, "predicted_footprints": m["predicted"], "record_count": m["record_count"]}
        with open(os.path.join(SYN, f"spike0_{variant}.manifest.json"), "w", encoding="utf-8") as f:
            json.dump(man, f, indent=1)
        print("built", variant, os.path.getsize(out), "bytes")
