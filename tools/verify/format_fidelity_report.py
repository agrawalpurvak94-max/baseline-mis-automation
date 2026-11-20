"""Format fidelity: generated workbook vs the customer's reference workbook (added 2026-11-18).

Both workbooks are first reduced to profiles by tools/verify/workbook_format_profile.py; this compares them.
 * aligned sheets (PL INR, PL USD, Budget 26-27): every STYLED reference cell is compared with the generated cell at the
   same (row, col) on font name/size/bold/italic, fill, borders, number format and alignment (RESOLVED colours);
 * tabular sheets: the modal data-row style per column vs the reference's, plus the header row;
 * sheet settings: gridlines, frozen panes, zoom, row heights and column widths (generated width must be >= reference
   width -- widths widen to fit real figures, never narrow).
usage: python -I tools\\verify\\format_fidelity_report.py <reference_profile.json> <generated_profile.json>
"""
import json
import os
import re
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE)))
import build_format_profile as bfp  # noqa: E402
from openpyxl.utils import column_index_from_string as CI  # noqa: E402

ALIGNED = {"PL INR ": (82, 47), "PL USD": (82, 51), "Budget 26-27": (120, 21)}
TABULAR = {"Current month PL": (5, 6), "RAW TB": (5, 6), "PL ": (5, 6), "BS ": (4, 5)}
KEYS = ("font_name", "font_size", "bold", "italic", "bg_color", "left", "right", "top", "bottom", "num_format", "align")


def norm(st):
    d = {k: st.get(k) for k in KEYS}
    d["bold"] = bool(d["bold"])
    d["italic"] = bool(d["italic"])
    if d["bg_color"] in (None, "#FFFFFF"):
        d["bg_color"] = None
    d["font_size"] = float(d["font_size"] or 0)
    for k in ("left", "right", "top", "bottom"):
        d[k] = d[k] or 0
    d["num_format"] = (d["num_format"] or "General").replace('"-"', "\\-")
    return d


def coords(sd):
    out = {}
    for k, x in sd["cells"].items():
        m = re.fullmatch(r"([A-Z]+)(\d+)", k)
        out[(int(m.group(2)), CI(m.group(1)))] = x
    return out


def main(ref_p, gen_p):
    R, G = json.load(open(ref_p, encoding="utf-8")), json.load(open(gen_p, encoding="utf-8"))
    tot_ok = tot = 0
    for name, (rows, cols) in ALIGNED.items():
        if name not in R or name not in G:
            print(f"{name!r}: missing in one profile"); continue
        rc, gc = coords(R[name]), coords(G[name])
        n = ok = 0
        diff = Counter()
        for (r, c), x in rc.items():
            if r > rows or c > cols:
                continue
            n += 1
            a = norm(bfp.style_of(x))
            g = gc.get((r, c))
            b = norm(bfp.style_of(g)) if g else None
            if b == a:
                ok += 1
            else:
                for k in KEYS:
                    if b is None or a[k] != b[k]:
                        diff[k] += 1
        tot, tot_ok = tot + n, tot_ok + ok
        print(f"{name!r:16} styled reference cells {n:5} | identical style {ok:5} ({100*ok/max(n,1):.1f}%) | top differences {dict(diff.most_common(4))}")
    for name, (hdr_row, data_row) in TABULAR.items():
        if name not in R or name not in G:
            print(f"{name!r}: missing"); continue
        def modal(sd, lo, hi=None):
            by = {}
            for (r, c), x in coords(sd).items():
                if (r == lo) if hi is None else (hi <= r < hi + 100):
                    by.setdefault(c, []).append(json.dumps(norm(bfp.style_of(x)), sort_keys=True))
            return {c: Counter(v).most_common(1)[0][0] for c, v in by.items()}
        for label, args in (("header", (hdr_row,)), ("data", (hdr_row, data_row))):
            rm = modal(R[name], args[0], args[1] if len(args) > 1 else None)
            gm = modal(G[name], args[0], args[1] if len(args) > 1 else None)
            common = [c for c in rm if c in gm]
            same = sum(1 for c in common if rm[c] == gm[c])
            print(f"{name!r:18} {label:6} columns compared {len(common):3} | same modal style {same:3} ({100*same/max(len(common),1):.0f}%)")
    print("--- sheet settings ---")
    for name in list(ALIGNED) + list(TABULAR):
        if name in R and name in G:
            a, g = R[name], G[name]
            wlow = [k for k, w in a["colw"].items() if k in g["colw"] and g["colw"][k] + 0.75 < w and k < 25]
            print(f"{name!r:18} gridlines ref/gen {a['gridlines']}/{g['gridlines']} | freeze {a['freeze']}/{g['freeze']} | "
                  f"zoom {a['zoom']}/{g['zoom']} | row heights ref {len(a['rowh'])} gen {len(g['rowh'])} | cols narrower than ref: {wlow[:6]}")
    print(f"ALIGNED SHEETS TOTAL: {tot_ok}/{tot} cells identical ({100*tot_ok/max(tot,1):.1f}%)")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
