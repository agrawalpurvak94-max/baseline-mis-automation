"""Business-rule scenarios on the REAL data. Each scenario mutates the real extracted matrices in one controlled way, runs BOTH the original n8n JavaScript and the Python
oracle, requires them to agree, and checks the outcome against an explicit expectation derived from the documented rules (docs/n8n/00-wf0-raw-tb-architecture.md).
Usage: python -I -B scenarios_real.py <evidence_dir> <wf01.json> <wf02.json> <report.json>      (reads <evidence_dir>/inputs, writes <evidence_dir>/scenarios/*)"""
import copy
import json
import os
import random
import subprocess
import sys
from collections import Counter
from decimal import Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import compare_real as cr   # noqa: E402

PERIOD = {"label": "FY27-P1", "fy_start": "2026-04-01", "period_end": "2026-04-30", "ke5z_period_from": 1, "ke5z_period_to": 1}
NODE = "node"


def run_both(d, inputs, wf01, wf02, period=None):
    os.makedirs(d, exist_ok=True)
    idir = os.path.join(d, "inputs")
    os.makedirs(idir, exist_ok=True)
    for k in ("fbl3n", "ke5z", "raw_tb_input"):
        json.dump(inputs[k], open(os.path.join(idir, k + ".json"), "w", encoding="utf-8", newline="\n"))
    pf = "null"
    if period:
        pf = os.path.join(d, "period.json")
        json.dump(period, open(pf, "w", encoding="utf-8"))
    js_out, or_out = os.path.join(d, "js.json"), os.path.join(d, "oracle.json")
    subprocess.run([NODE, os.path.join(HERE, "n8n_js_runner.js"), wf01, wf02, idir, js_out, pf], check=True, capture_output=True)
    subprocess.run([sys.executable, "-I", "-B", os.path.join(HERE, "run_oracle_real.py"), idir, or_out, pf], check=True, capture_output=True)
    return json.load(open(js_out, encoding="utf-8")), json.load(open(or_out, encoding="utf-8"))


def brief(js, orc):
    w1, w2 = orc["wf01"], orc["wf02"]
    f = lambda w: Counter((e["code"], e["severity"]) for e in w["validation_errors"])
    return {"wf01_status": w1["status"], "wf01_proceed": w1["proceed"], "wf02_status": w2["status"], "wf02_proceed": w2["proceed"], "wf01_findings": dict(f(w1)), "wf02_findings": dict(f(w2)),
            "wf01_summary": w1["validation_summary"], "wf02_summary": w2["validation_summary"]}


def enriched_by_gl(orc):
    return {r["gl"]: r for r in orc["wf02"]["enriched_rows"]}


def main(ev, wf01, wf02, rep_path):
    base_in = {k: json.load(open(os.path.join(ev, "inputs", k + ".json"), encoding="utf-8")) for k in ("fbl3n", "ke5z", "raw_tb_input")}
    base_js, base_or = run_both(os.path.join(ev, "scenarios", "S00_base"), base_in, wf01, wf02)
    base_gl = enriched_by_gl(base_or)
    raw_rows = lambda inp: [r for r in inp["raw_tb_input"][5:] if r and r[3] != ""]
    pl_gl = next(r[3] for r in raw_rows(base_in) if r[3] >= 3000000 and r[3] != 7401000 and base_gl[r[3]]["plant_total"] not in (0, None))
    out = []

    def scenario(sid, desc, expect, mutate, period=None):
        inp = copy.deepcopy(base_in)
        info = mutate(inp) or {}
        js, orc = run_both(os.path.join(ev, "scenarios", sid), inp, wf01, wf02, period)
        b = brief(js, orc)
        probs = cr.js_vs_oracle(js, orc)
        ok, why = expect(js, orc, b, info)
        sb = dict(b)
        for k in ("wf01_findings", "wf02_findings"):
            sb[k] = {f"{c}|{s}": n for (c, s), n in b[k].items()}
        out.append({"id": sid, "description": desc, "js_equals_oracle": not probs, "js_vs_oracle_problems": probs[:5], "expectation_met": bool(ok), "expectation_detail": why, **sb})
        print(f"{sid} js==oracle:{not probs} expectation:{ok}  {desc}")

    # ---- order independence -------------------------------------------------------------------------------------------------------------------
    def shuffle(inp):
        r = random.Random(20261023)
        for k, hdr in (("fbl3n", 1), ("ke5z", 1)):
            body = [x for x in inp[k][hdr:] if x]
            r.shuffle(body)
            inp[k] = inp[k][:hdr] + body
        rt = inp["raw_tb_input"]
        head, data = rt[:5], rt[5:]
        r.shuffle(data)
        inp["raw_tb_input"] = head + data

    def e_shuffle(js, orc, b, info):
        a, g = enriched_by_gl(base_or), enriched_by_gl(orc)
        same = set(a) == set(g) and all(a[k]["plant_values"] == g[k]["plant_values"] and a[k]["ac"] == g[k]["ac"] and a[k]["k"] == g[k]["k"] for k in a)
        agg = lambda o: sorted((x["gl"], x["profit_centre"], x["source"], x["amount"], x["source_decision"]) for x in o["wf01"]["aggregated_source"])
        return same and agg(orc) == agg(base_or) and b["wf02_status"] == "PASS", "enriched rows (by GL) and the aggregated source identical to the unshuffled run"
    scenario("S01_shuffled_inputs", "all three inputs shuffled: the (GL, profit centre) keyed result is order independent", e_shuffle, shuffle)

    # ---- tolerance boundary ---------------------------------------------------------------------------------------------------------------------
    def bump(delta):
        def m(inp):
            for r in inp["raw_tb_input"][5:]:
                if r and r[3] == pl_gl:
                    r[6] = r[6] + delta
            return {"gl": pl_gl}
        return m
    scenario("S02_tolerance_exactly_100_passes", "K moved by exactly INR 100 for one PL GL -> PASS (<= 100)",
             lambda js, orc, b, i: (b["wf02_status"] == "PASS" and abs(enriched_by_gl(orc)[i["gl"]]["ac"] + 100) < 0.0005 and enriched_by_gl(orc)[i["gl"]]["recon_status"] == "PASS", "AC = -100.000, PASS"), bump(100))
    scenario("S03_tolerance_100_01_fails", "K moved by INR 100.01 -> FAIL, one WF0_RECON_FAIL, release denied",
             lambda js, orc, b, i: (b["wf02_status"] == "FAIL" and not b["wf02_proceed"] and b["wf02_findings"] == {("WF0_RECON_FAIL", "BLOCKING"): 1, ("WF0_NATURE_MISMATCH", "INFO"): 1} or
                                     (b["wf02_status"] == "FAIL" and sum(v for (c, s), v in b["wf02_findings"].items() if c == "WF0_RECON_FAIL") == 1), "exactly one reconciliation failure"), bump(100.01))

    # ---- WF-0.1 validation ---------------------------------------------------------------------------------------------------------------------
    def bad_pc(inp):
        inp["fbl3n"][10][11] = 9999
        return {"row": 11}
    scenario("S04_invalid_profit_centre_blocks_chain", "one FBL3N line with profit centre 9999 -> WF-0.1 FAIL; WF-0.2 blocked (UPSTREAM)",
             lambda js, orc, b, i: (b["wf01_status"] == "FAIL" and not b["wf01_proceed"] and b["wf02_status"] == "FAIL" and b["wf01_findings"].get(("WF0_INVALID_PROFIT_CENTRE", "BLOCKING")) == 1
                                     and b["wf02_findings"].get(("WF0_UPSTREAM_WF01_NOT_PASSED", "BLOCKING")) == 1, "1 invalid profit centre; WF-0.2 reports upstream not passed"), bad_pc)

    def blank_amount(inp):
        inp["fbl3n"][20][7] = ""
        inp["fbl3n"][20] = inp["fbl3n"][20][:7] + [""] + inp["fbl3n"][20][8:]
    scenario("S05_blank_amount_blocks", "one FBL3N line with a blank amount -> WF0_INVALID_AMOUNT, FAIL",
             lambda js, orc, b, i: (b["wf01_status"] == "FAIL" and b["wf01_findings"].get(("WF0_INVALID_AMOUNT", "BLOCKING")) == 1, "1 invalid amount"), blank_amount)

    def junk(inp):
        r = random.Random(5)
        for k, hdr in (("fbl3n", list(inp["fbl3n"][0])), ("ke5z", list(inp["ke5z"][0]))):
            for _ in range(7):
                pos = r.randint(2, len(inp[k]) - 3)
                inp[k].insert(pos, r.choice([[], hdr, ["Result", "", "", "", "", "", "", 123.45], ["", "", "", "", "", "", "", 99.9]]))
    def e_junk(js, orc, b, i):
        agg = lambda o: sorted((x["gl"], x["profit_centre"], x["source"], x["amount"]) for x in o["wf01"]["aggregated_source"])
        s0, s1 = base_or["wf01"]["validation_summary"], orc["wf01"]["validation_summary"]
        return (agg(orc) == agg(base_or) and b["wf01_status"] == "PASS" and s1["fbl3n_excluded_row_count"] == s0["fbl3n_excluded_row_count"] + 7 and s1["ke5z_excluded_row_count"] == s0["ke5z_excluded_row_count"] + 7,
                "aggregates unchanged; exactly 7 extra rows excluded per source (INFO, content-based)")
    scenario("S06_junk_rows_cleaned_by_content", "7 blank / repeated-header / footer / total rows inserted at random positions in each SAP dump -> cleaned, result unchanged", e_junk, junk)

    def dup_lines(inp):
        inp["fbl3n"] = inp["fbl3n"][:1] + inp["fbl3n"][1:101] + inp["fbl3n"][1:] + []
    def e_dup(js, orc, b, i):
        a0 = {(x["gl"], x["profit_centre"]): x["amount"] for x in base_or["wf01"]["aggregated_source"] if x["source"] == "FBL3N"}
        a1 = {(x["gl"], x["profit_centre"]): x["amount"] for x in orc["wf01"]["aggregated_source"] if x["source"] == "FBL3N"}
        first = [r for r in base_in["fbl3n"][1:101]]
        extra = Counter()
        for r in first:
            extra[(r[4], str(r[11]))] += Decimal(repr(r[7]))
        ok = all(abs(Decimal(repr(a1[k])) - (Decimal(repr(a0[k])) + extra.get(k, Decimal(0)))) < Decimal("0.0011") for k in a0)
        return ok and b["wf01_status"] == "PASS", "the first 100 lines duplicated: those keys' sums = base + the duplicated lines (summed, never de-duplicated)"
    scenario("S07_duplicate_lines_are_summed", "100 FBL3N lines present twice -> amounts summed twice (legitimate SAP line-item pattern, never de-duplicated)", e_dup, dup_lines)

    # ---- RAW TB validation ---------------------------------------------------------------------------------------------------------------------
    def drop_gl(inp):
        inp["raw_tb_input"] = [r for r in inp["raw_tb_input"] if not (r and len(r) > 3 and r[3] == pl_gl)]
    scenario("S08_aggregate_gl_missing_from_raw_tb", "the RAW TB row of an aggregated GL is removed -> WF0_AGGREGATE_GL_NOT_IN_RAW_TB (blocking), money never silently dropped",
             lambda js, orc, b, i: (b["wf02_status"] == "FAIL" and b["wf02_findings"].get(("WF0_AGGREGATE_GL_NOT_IN_RAW_TB", "BLOCKING")) == 1, "1 orphan aggregate GL"), drop_gl)

    def dup_raw(inp):
        row = next(r for r in inp["raw_tb_input"][5:] if r and r[3] == pl_gl)
        inp["raw_tb_input"].append(list(row))
    scenario("S09_duplicate_raw_tb_gl", "a RAW TB GL row duplicated -> WF0_DUPLICATE_RAW_TB_GL (blocking)",
             lambda js, orc, b, i: (b["wf02_status"] == "FAIL" and b["wf02_findings"].get(("WF0_DUPLICATE_RAW_TB_GL", "BLOCKING")) == 1, "1 duplicate GL"), dup_raw)

    def bad_cocd(inp):
        for r in inp["raw_tb_input"][5:]:
            if r and r[3] == pl_gl:
                r[2] = 2000
    scenario("S10_raw_tb_company_code_mismatch", "one RAW TB row with company code 2000 -> WF0_COMPANY_CODE_MISMATCH (blocking)",
             lambda js, orc, b, i: (b["wf02_status"] == "FAIL" and b["wf02_findings"].get(("WF0_COMPANY_CODE_MISMATCH", "BLOCKING")) == 1, "1 company code mismatch"), bad_cocd)

    def hdr_missing(inp):
        inp["raw_tb_input"][4][9] = "Closing"
    scenario("S11_raw_tb_required_column_missing", "RAW TB header 'Accumulated balance' renamed -> WF0_REQUIRED_COLUMN_MISSING (blocking), no guessing",
             lambda js, orc, b, i: (b["wf02_status"] == "FAIL" and b["wf02_findings"].get(("WF0_REQUIRED_COLUMN_MISSING", "BLOCKING")) == 1, "missing column reported"), hdr_missing)

    def nature_lower(inp):
        for r in inp["raw_tb_input"][5:]:
            if r and r[3] == pl_gl:
                r[1] = "pl"
    scenario("S12_nature_disagreement_is_info_not_blocking", "RAW TB Nature typed 'pl' for a PL GL -> disclosed (INFO), canonical Nature still derived from the GL rule, run PASSes",
             lambda js, orc, b, i: (b["wf02_status"] == "PASS" and b["wf02_findings"].get(("WF0_NATURE_MISMATCH", "INFO")) == 2, "3111300 (historical) + the edited row = 2 INFO"), nature_lower)

    # ---- 7401000 routing (client rule WF0-BR-1c: FBL3N; historical dump has it only in KE5Z) -------------------------------------------------------
    def drop_7401000_ke5z(inp):
        inp["ke5z"] = [r for r in inp["ke5z"] if not (r and len(r) > 1 and r[1] == 7401000)]
    scenario("S13_7401000_absent_from_both_sources", "7401000 removed from KE5Z (it is not in FBL3N) -> RAW TB K 1,726,797.33 vs plant total 0 -> reconciliation FAIL (no silent loss)",
             lambda js, orc, b, i: (b["wf02_status"] == "FAIL" and enriched_by_gl(orc)[7401000]["recon_status"] == "FAIL" and b["wf02_findings"].get(("WF0_RECON_FAIL", "BLOCKING")) == 1, "only GL 7401000 fails"), drop_7401000_ke5z)

    def move_7401000_to_fbl3n(inp):
        rows = [r for r in inp["ke5z"] if r and len(r) > 1 and r[1] == 7401000]
        inp["ke5z"] = [r for r in inp["ke5z"] if not (r and len(r) > 1 and r[1] == 7401000)]
        for n, r in enumerate(rows):
            inp["fbl3n"].insert(len(inp["fbl3n"]) - 2, [9000000000 + n, "SA", "30.04.2026", "30.04.2026", 7401000, r[3], "INR", r[3], "INR", 0, "moved", r[0], ""])
    def e_move(js, orc, b, i):
        e0, e1 = base_gl[7401000], enriched_by_gl(orc)[7401000]
        return (b["wf02_status"] == "PASS" and e1["plant_values"] == e0["plant_values"] and orc["wf01"]["validation_summary"]["source_location_exception_count"] == 0,
                "7401000 now authoritative from FBL3N: same plant values as the historical KE5Z route, no pending exception")
    scenario("S14_7401000_in_fbl3n_is_authoritative", "7401000 supplied via FBL3N (the client's final routing rule) -> used directly, identical plant values, no source-location exception", e_move, move_7401000_to_fbl3n)

    def reject_pending(inp):
        for r in inp["raw_tb_input"][5:]:
            if r and r[3] == 7401000:
                r[6] = r[6] + 500
    scenario("S15_pending_source_exception_rejected", "7401000's K moved by 500 while its only source is KE5Z -> exception REJECTED (blocking); the KE5Z amount is not used",
             lambda js, orc, b, i: (b["wf02_status"] == "FAIL" and b["wf02_findings"].get(("WF0_SOURCE_LOCATION_EXCEPTION_REJECTED", "BLOCKING")) == 1 and enriched_by_gl(orc)[7401000]["plant_total"] == 0, "rejected, plant total 0"), reject_pending)

    # ---- declared reporting period --------------------------------------------------------------------------------------------------------------
    def out_of_period(inp):
        inp["fbl3n"][30][3] = "15.03.2026"
    scenario("S16_posting_date_outside_declared_period", "with the declared April-2026 period, one posting date 15.03.2026 -> WF0_INVALID_DATE (blocking)",
             lambda js, orc, b, i: (b["wf01_status"] == "FAIL" and b["wf01_findings"].get(("WF0_INVALID_DATE", "BLOCKING")) == 1, "1 date outside 01.04.2026..30.04.2026"), out_of_period, PERIOD)

    bb = brief(base_js, base_or)
    for k in ("wf01_findings", "wf02_findings"):
        bb[k] = {f"{c}|{s}": n for (c, s), n in bb[k].items()}
    res = {"base": bb, "scenarios": out, "all_js_equal_oracle": all(s["js_equals_oracle"] for s in out), "all_expectations_met": all(s["expectation_met"] for s in out)}
    json.dump(res, open(rep_path, "w", encoding="utf-8", newline="\n"), indent=1, default=str)
    print("scenarios", len(out), "| JS == oracle in all:", res["all_js_equal_oracle"], "| expectations met in all:", res["all_expectations_met"])
    return 0 if res["all_js_equal_oracle"] and res["all_expectations_met"] else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:5]))
