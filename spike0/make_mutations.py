"""Write the in-Excel source mutations for the freshness jobs (synthetic data only) to test-output/synthetic/mutations.json"""
import sys, json, os
sys.dont_write_bytecode = True
from spike0_common import *
rows = make_dataset()
S = "Current month PL"
r15 = FIRST_DATA_ROW + 9
d9 = derived(rows[9])
new_row = FIRST_DATA_ROW + N_ROWS      # 305
m = {
 "V1_value_changed": [{"sheet": S, "addr": f"L{r15}", "value": rows[9]["units"][0] + 250.0}, {"sheet": S, "addr": f"I{r15}", "value": d9["I"] + 250.0}],
 "V2_row_appended": [{"sheet": S, "addr": a, "value": v} for a, v in [(f"A{new_row}", 1000), (f"B{new_row}", 5509999), (f"C{new_row}", "SYN-NEW"), (f"D{new_row}", "Expenses"), (f"E{new_row}", "Energy Cost"),
        (f"F{new_row}", f"=SUM(T{new_row}:W{new_row})"), (f"G{new_row}", f"=SUM(L{new_row}:S{new_row})+SUM(X{new_row}:Y{new_row})"), (f"H{new_row}", f"=Z{new_row}"),
        (f"I{new_row}", 1234.56), (f"J{new_row}", f"=I{new_row}-K{new_row}"), (f"K{new_row}", f"=SUM(L{new_row}:Z{new_row})"), (f"L{new_row}", 1234.56)]],
 "V3_row_removed": [{"sheet": S, "addr": f"A{FIRST_DATA_ROW + N_ROWS - 1}:Z{FIRST_DATA_ROW + N_ROWS - 1}", "clear": True}],
 "V4_header_renamed": [{"sheet": S, "addr": "E5", "value": "Grouping"}],
 "V5_new_item": [{"sheet": S, "addr": f"E{FIRST_DATA_ROW + 19}", "value": "Zz New Grouping"}],
}
p = os.path.join(SYN, "mutations.json"); json.dump(m, open(p, "w"), indent=1); print("wrote", p, {k: len(v) for k, v in m.items()})
