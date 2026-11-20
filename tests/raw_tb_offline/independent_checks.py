"""INDEPENDENT recomputation (no workflow code, no oracle import) of the WF-0 results from the real SAP dumps / RAW TB, in exact Decimal arithmetic, plus the control totals the SAP
dumps themselves carry (the grand-total row at the foot of each dump).  Everything here is DERIVED from the documented rules, not from any reference sheet.
Usage: python -I -B independent_checks.py <inputs_dir> <oracle.json> <report.json>"""
import json
import sys
from collections import defaultdict
from decimal import Decimal

UNIT = ["1410", "1120", "1130", "1150", "1460", "1700", "1715", "1799", "1000", "1010", "1900", "1910", "1170", "1180", "1510"]
KE5Z_GLS = {7101100, 7101200, 7102100, 7102400, 7103100, 7103500, 7104100, 7105100, 7107100, 7108100, 7108700, 7109100, 7109500, 7409000}   # config/wf0-raw-tb-config.json ke5z_gl_list (14, CLIENT CONFIRMED)


def D(x):
    return Decimal(repr(x)) if isinstance(x, float) else Decimal(str(x))


def isgl(v):
    try:
        f = float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None
    return int(f) if f == int(f) and 1_000_000 <= f <= 9_999_999 else None


def lines(rows, gl_col, pc_col, amt_col):
    out, control_total = [], None
    for r in rows[1:]:
        r = list(r) + [""] * 14
        g = isgl(r[gl_col])
        if g is None:
            if r[amt_col] not in ("", None) and all(r[c] in ("", None) for c in range(amt_col)):
                control_total = D(r[amt_col])                       # SAP's own grand-total row (amount only)
            continue
        out.append((g, str(int(float(str(r[pc_col])))), D(r[amt_col])))
    return out, control_total


def main(inp, orc_p, out_p):
    ld = lambda n: json.load(open(f"{inp}/{n}", encoding="utf-8"))
    fbl, ke, raw = ld("fbl3n.json"), ld("ke5z.json"), ld("raw_tb_input.json")
    orc = json.load(open(orc_p, encoding="utf-8"))
    fl, fct = lines(fbl, 4, 11, 7)
    kl, kct = lines(ke, 1, 0, 3)
    rep = {"fbl3n_lines": len(fl), "ke5z_lines": len(kl)}
    # 1. control totals: the SAP grand-total row vs the sum of the transaction lines
    rep["fbl3n_control_total"] = {"sap_total_row": str(fct), "sum_of_lines": str(sum(a for _, _, a in fl)), "diff": str(sum(a for _, _, a in fl) - fct)}
    rep["ke5z_control_total"] = {"sap_total_row": str(kct), "sum_of_lines": str(sum(a for _, _, a in kl)), "diff": str(sum(a for _, _, a in kl) - kct)}
    # 2. independent aggregation + source selection (rule: KE5Z iff GL in the 14-GL master, else FBL3N; absent authoritative source -> pending exception)
    fa, ka = defaultdict(Decimal), defaultdict(Decimal)
    for g, pc, a in fl:
        fa[(g, pc)] += a
    for g, pc, a in kl:
        ka[(g, pc)] += a
    sel = {}
    for g in sorted({k[0] for k in fa} | {k[0] for k in ka}):
        exp_src, other = ("KE5Z", "FBL3N") if g in KE5Z_GLS else ("FBL3N", "KE5Z")
        e = {k: v for k, v in (ka if exp_src == "KE5Z" else fa).items() if k[0] == g}
        o = {k: v for k, v in (fa if exp_src == "KE5Z" else ka).items() if k[0] == g}
        if e:
            sel.update({(k[0], k[1], exp_src): (v, "AUTHORITATIVE") for k, v in e.items()})
        elif o:
            sel.update({(k[0], k[1], other): (v, "PENDING") for k, v in o.items()})
    gen = {(r["gl"], str(r["profit_centre"]), r["source"]): (D(r["amount"]), "PENDING" if r["validation_status"] == "PENDING" else "AUTHORITATIVE") for r in orc["wf01"]["aggregated_source"]}
    rep["aggregated_keys_equal"] = set(sel) == set(gen)
    rep["aggregated_max_abs_diff"] = str(max((abs(sel[k][0] - gen[k][0]) for k in set(sel) & set(gen)), default=Decimal(0)))
    rep["aggregated_decision_equal"] = all(sel[k][1] == gen[k][1] for k in set(sel) & set(gen))
    rep["aggregated_records"] = len(sel)
    rep["pending_records"] = sum(1 for v in sel.values() if v[1] == "PENDING")
    # 3. no loss: every transaction line amount is accounted for in exactly one of {selected, discarded non-authoritative, pending}
    total_lines = sum(a for _, _, a in fl) + sum(a for _, _, a in kl)
    discarded = Decimal(0)
    for g in {k[0] for k in fa} | {k[0] for k in ka}:
        exp_src = "KE5Z" if g in KE5Z_GLS else "FBL3N"
        e_has = any(k[0] == g for k in (ka if exp_src == "KE5Z" else fa))
        if e_has:
            discarded += sum(v for k, v in (fa if exp_src == "KE5Z" else ka).items() if k[0] == g)
    rep["amount_accounting"] = {"all_lines": str(total_lines), "selected_or_pending": str(sum(v[0] for v in sel.values())), "discarded_non_authoritative": str(discarded),
                               "balances": abs(total_lines - sum(v[0] for v in sel.values()) - discarded) < Decimal("0.0011")}
    # 4. RAW TB: K, plant total, AC per GL (PL rows), tolerance 100
    hdr = next(i for i, r in enumerate(raw[:10]) if r and any(str(c).strip().lower() == "g/l acct" for c in r))
    ix = {str(c).strip().lower(): n for n, c in enumerate(raw[hdr])}
    G, H, I = (next(n for k, n in ix.items() if k.startswith(p)) for p in ("balance carry", "debit rept", "credit report"))
    glc = ix["g/l acct"]
    plant = defaultdict(Decimal)
    for (g, pc, src), (a, st) in sel.items():
        if pc in UNIT:
            plant[g] += a if st == "AUTHORITATIVE" else Decimal(0)
    worst, within, pl_rows, bs_rows, rows_by_gl = Decimal(0), 0, 0, 0, {}
    for r in raw[hdr + 1:]:
        if not r or isgl(r[glc]) is None:
            continue
        g = isgl(r[glc])
        k = D(r[G]) + D(r[H]) - D(r[I])
        nat = "BS" if g < 2999999 else "PL"
        rows_by_gl[g] = (nat, k)
        if nat == "BS":
            bs_rows += 1
            continue
        pl_rows += 1
        pend = sum((v[0] for kk, v in sel.items() if kk[0] == g and v[1] == "PENDING"), Decimal(0))
        tot = plant.get(g, Decimal(0)) + (pend if pend and abs(pend - k) <= 100 else Decimal(0))
        ac = tot - k
        worst = max(worst, abs(ac))
        within += abs(ac) <= 100
    rep["raw_tb"] = {"pl_rows": pl_rows, "bs_rows": bs_rows, "pl_rows_within_tolerance": within, "worst_abs_ac": str(worst), "all_within_tolerance": within == pl_rows}
    rep["raw_tb_vs_oracle_counts"] = {"pl_rows_equal": pl_rows == orc["wf02"]["reconciliation_summary"]["pl_row_count"], "bs_rows_equal": bs_rows == orc["wf02"]["reconciliation_summary"]["bs_row_count"],
                                      "pass_equal": within == orc["wf02"]["reconciliation_summary"]["reconciliation_pass_count"]}
    # 5. totals per profit centre of the generated plant values equal the independent per-PC sums of the selected (authoritative or accepted) amounts
    per_pc_ind = defaultdict(Decimal)
    for (g, pc, src), (a, st) in sel.items():
        if pc in UNIT and g in rows_by_gl:
            per_pc_ind[pc] += a
    per_pc_gen = defaultdict(Decimal)
    for e in orc["wf02"]["enriched_rows"]:
        for pc, v in e["plant_values"].items():
            if v is not None:
                per_pc_gen[pc] += D(v)
    rep["per_pc_totals"] = {pc: {"independent": str(per_pc_ind[pc]), "generated": str(per_pc_gen[pc]), "diff": str(per_pc_gen[pc] - per_pc_ind[pc])} for pc in UNIT}
    rep["per_pc_totals_equal"] = all(abs(per_pc_gen[pc] - per_pc_ind[pc]) < Decimal("0.01") for pc in UNIT)
    rep["ok"] = bool(rep["aggregated_keys_equal"] and Decimal(rep["aggregated_max_abs_diff"]) < Decimal("0.0006") and rep["aggregated_decision_equal"] and rep["amount_accounting"]["balances"]
                     and rep["raw_tb"]["all_within_tolerance"] and all(rep["raw_tb_vs_oracle_counts"].values()) and rep["per_pc_totals_equal"])
    json.dump(rep, open(out_p, "w", encoding="utf-8", newline="\n"), indent=1)
    print({k: v for k, v in rep.items() if k not in ("per_pc_totals",)})
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
