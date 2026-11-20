"""Copy ONLY the cell fills of a freshly built format profile onto an existing one (added 2026-11-19, customer feedback
round 5, comments #1 / #6: "Actuals columns have patchy grey, everything should follow solid grey").

Why a separate step: the customer's newer reference (April 26 V2) fixed the Actuals shading, but it also differs from the
reference the committed PL INR / PL USD profiles were built from in bold / italic / number formats / freeze panes that nobody
asked to change. Adopting the whole new profile would silently restyle those. This tool takes `bg_color` / `pattern` from the
NEW profile cell by cell (a cell the old profile lacks gets the new cell's whole style; a cell whose new fill is none loses
its fill) and leaves every other style attribute of the old profile untouched. A reference yellow (`#FFFF00`) is never copied:
in this workbook yellow marks a manual input and is decided by the writer (mis_sheet_style.StyledSheet._format).

Second step, `--solid-actuals <profile.json> <last_row>`: the customer's rule is that EVERY cell of an Actuals column is solid
grey, but even the newer reference has a few stray white cells (PL USD row 36 of the quarter Actual columns) and a stray
yellow flag (PL USD Z34) that the profile drops to white. After the sync this step paints any Actuals cell (monthly Actual
Apr..Mar = D,F,..,Z; quarter Actual = AC,AE,AG,AI; YTD Actual = AT) from row 6 to <last_row> that has no grey with `#D9D9D9`.

usage: python -I tools/sync_profile_fills.py <old_profile.json> <new_profile.json> <out_profile.json> [max_row]
       python -I tools/sync_profile_fills.py --solid-actuals <profile.json> <last_row>
"""
import json
import sys

YELLOW = "#FFFF00"


def main(old_path, new_path, out_path, max_row=10 ** 9):
    old, new = json.load(open(old_path)), json.load(open(new_path))
    styles = old["styles"]
    index = {json.dumps(s, sort_keys=True): i for i, s in enumerate(styles)}

    def intern(st):
        k = json.dumps(st, sort_keys=True)
        if k not in index:
            index[k] = len(styles)
            styles.append(st)
        return index[k]

    n_changed = 0
    for key, nsid in new["cells"].items():
        r = int(key.split(",")[0])
        if r > max_row:
            continue
        nst = new["styles"][nsid]
        nbg = nst.get("bg_color")
        if (nbg or "").upper() == YELLOW:
            continue
        osid = old["cells"].get(key)
        if osid is None:
            if nbg:                                   # a filled cell the old profile did not style at all
                old["cells"][key] = intern(dict(nst))
                n_changed += 1
            continue
        ost = dict(styles[osid])
        if (ost.get("bg_color") or "").upper() == YELLOW or (ost.get("bg_color"), ost.get("pattern")) == (nbg, nst.get("pattern")):
            continue
        if nbg:
            ost["bg_color"], ost["pattern"] = nbg, nst.get("pattern", 1)
        else:
            ost.pop("bg_color", None)
            ost.pop("pattern", None)
        old["cells"][key] = intern(ost)
        n_changed += 1
    json.dump(old, open(out_path, "w", encoding="utf-8"), separators=(",", ":"))
    print(f"fills synced on {n_changed} cells -> {out_path}")


ACTUAL_COLS = [4 + 2 * k for k in range(12)] + [29, 31, 33, 35, 46]      # D..Z (months), AC/AE/AG/AI (quarters), AT = col 46 (YTD)
GREYS = {"#D9D9D9", "#BFBFBF"}


def solid_actuals(path, last_row, first_row=6):
    prof = json.load(open(path))
    styles = prof["styles"]
    index = {json.dumps(s, sort_keys=True): i for i, s in enumerate(styles)}
    fixed = 0
    for r in range(first_row, last_row + 1):
        for c in ACTUAL_COLS:
            key = f"{r},{c}"
            sid = prof["cells"].get(key)
            st = dict(styles[sid]) if sid is not None else {}
            if (st.get("bg_color") or "").upper() in GREYS:
                continue
            st["bg_color"], st["pattern"] = "#D9D9D9", 1
            k = json.dumps(st, sort_keys=True)
            if k not in index:
                index[k] = len(styles)
                styles.append(st)
            prof["cells"][key] = index[k]
            fixed += 1
    json.dump(prof, open(path, "w", encoding="utf-8"), separators=(",", ":"))
    print(f"solid grey painted on {fixed} Actuals cells -> {path}")


if __name__ == "__main__" and sys.argv[1] == "--solid-actuals":
    solid_actuals(sys.argv[2], int(sys.argv[3]))
elif __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 10 ** 9)
