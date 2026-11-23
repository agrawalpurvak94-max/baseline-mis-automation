"""Customer format profiles applied at WRITE time (added 2026-11-18, customer-feedback implementation).

`StyledWorkbook` is an `xlsxwriter.Workbook` whose `add_worksheet(name)` returns a `StyledSheet` for every sheet that
has a profile in `format_profiles/` (generated from the customer's reference workbook by
tools/build_format_profile.py) and a plain worksheet for every other sheet. A `StyledSheet` re-styles each cell a
writer produces:
  * "aligned" profiles (PL INR, PL USD, Budget): the reference style at the same (row, column), plus reference-styled
    blank cells (spacer rows, borders, section fills) written at `close()`;
  * "tabular" profiles (Current month PL, RAW TB, PL, BS): header-row style and data-row style per column.
Sheet-level settings (gridlines, zoom, frozen panes, row heights, column widths) come from the profile; the
profile's widths are a MINIMUM -- a column widens when its real figures need it, so no month renders `#####`.
Writers keep full control of values and formulas; only presentation is replaced. A writer's explicit yellow
(`#FFFF00`) manual-input fill is preserved on top of the reference style. Display only: stored values untouched.
"""
from __future__ import annotations

import json
import os

import xlsxwriter

PROFILE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "format_profiles")
_PAD = 5.0 / 7.0          # xlsxwriter adds ~5px of padding to a requested width
YELLOW = "FFFF00"

# Tabular profiles are anchored on the REFERENCE sheet's header/data rows. Where the generated sheet keeps its header on a
# different row (Current month PL: header row 2 because WF-5 and the Mapping pivots read it there; BS : header row 5), the
# writer's own rows are used so header style lands on the header and data style on the data. Customer feedback
# 2026-11-18 #1: with the reference anchors (5/6) Current month PL's first data rows were unstyled and a data row got the
# header style (large centred font) -- the "formatting error".
WRITER_ANCHORS = {"Current month PL": (2, 3), "BS ": (5, 6)}


def load_profiles(directory: str = PROFILE_DIR) -> dict:
    out = {}
    if os.path.isdir(directory):
        for fn in sorted(os.listdir(directory)):
            if fn.endswith(".json"):
                d = json.load(open(os.path.join(directory, fn), encoding="utf-8"))
                out[d["sheet"]] = d
    return out


def _text_len(value: float, nf: str) -> int:
    if "0.00" in (nf or ""):
        return len(f"{abs(value):,.2f}") + 3
    return len(f"{abs(round(value)):,}") + 3


class StyledSheet:
    def __init__(self, ws, wb, prof: dict):
        self.ws, self.wb, self.prof = ws, wb, prof
        self._written: set = set()
        self._cache: dict = {}
        self._need: dict = {}
        self._force_hidden: set = set()
        self._force_visible: set = set()
        self._force_col: dict = {}
        self._force_row: dict = {}
        self._force_hidden_rows: set = set()
        self.hdr_row = prof.get("hdr_row")
        self.data_row = prof.get("data_row")
        if prof.get("kind") == "tabular" and prof.get("sheet") in WRITER_ANCHORS:
            self.hdr_row, self.data_row = WRITER_ANCHORS[prof["sheet"]]
        p = prof["props"]
        if p.get("gridlines") is False:
            ws.hide_gridlines(2)
        if p.get("zoom"):
            ws.set_zoom(p["zoom"])
        if p.get("freeze"):
            fr = self.hdr_row if (prof.get("sheet") in WRITER_ANCHORS and prof.get("kind") == "tabular") else p["freeze"][0]
            ws.freeze_panes(fr, p["freeze"][1])
        for c, w in p["colw"].items():
            c = int(c)
            hidden = c in p["hidden"]
            ws.set_column(c - 1, c - 1, max(w - _PAD, 0), None, {"hidden": hidden})
        for r, h in p["rowh"].items():
            ws.set_row(int(r) - 1, h)

    # ---- passthrough for everything not intercepted (write_comment, merge_range, ...) ----
    def __getattr__(self, name):
        return getattr(self.ws, name)

    # presentation calls from the writers are ignored: the profile owns them
    def set_column(self, *a, **k):
        return None

    def force_hidden(self, cols0):
        """Hide these 0-indexed columns in the finished sheet (customer feedback 2026-11-19: PL INR / PL USD hide the columns of
        months and quarters that have not happened yet). The profile still owns widths; the hidden flag is applied last, in
        `finalize`, so it also wins over a width widened to fit data."""
        self._force_hidden.update(int(c) for c in cols0)

    def write_exact(self, r, c, value=None, fmt=None, formula=None):
        """Write one cell EXACTLY as given (format, value, formula), bypassing the customer style profile. Used where the uploaded file itself is the
        formatting authority (Budget tab, client 2026-11-23). Marks the cell written so `finalize` does not lay a profile blank over it."""
        self._written.add((int(r), int(c)))
        if formula is not None:
            self.ws.write_formula(r, c, "=" + formula.lstrip("="), fmt, value if value is not None else 0)
        elif value is None or value == "":
            self.ws.write_blank(r, c, None, fmt)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            self.ws.write_number(r, c, value, fmt)
        else:
            self.ws.write_string(r, c, str(value), fmt)

    def claim_all_cells(self):
        """Mark every cell of the profile as written, so `finalize` adds no profile-styled blanks (the uploaded file's own styling stands alone)."""
        for key in self.prof.get("cells", {}):
            r, c = (int(x) - 1 for x in key.split(","))
            self._written.add((r, c))

    def force_visible(self, cols0):
        """Show these 0-indexed columns even where the style profile marks them hidden (client feedback 2026-11-23: BS PL
        Format -- the profile was taken from the client's multi-year sheet, whose old-year columns D:BT are hidden, but this
        engine writes the CURRENT fiscal year into D onwards, so April itself was hidden). Applied in `finalize` before
        `force_hidden`, so a column asked to be both ends up hidden."""
        self._force_visible.update(int(c) for c in cols0)

    def force_col(self, c0, width=None, level=None, hidden=None):
        """State a column's width / outline level / hidden flag explicitly (client feedback 2026-11-23: the Budget tab follows the UPLOADED
        file's own formatting, which wins over the style profile). Applied in `finalize`; a width is never narrower than the data needs."""
        spec = self._force_col.setdefault(int(c0), {})
        for k, v in (("width", width), ("level", level), ("hidden", hidden)):
            if v is not None:
                spec[k] = v

    def force_row(self, r0, height=None, hidden=None):
        """State a row's height / hidden flag explicitly (same purpose as `force_col`)."""
        spec = self._force_row.setdefault(int(r0), {})
        for k, v in (("height", height), ("hidden", hidden)):
            if v is not None:
                spec[k] = v

    def force_hidden_rows(self, rows0):
        """Hide these 0-indexed rows in the finished sheet (client feedback 2026-11-20: PL INR rows 77/79/81 asked to be
        'deleted' -- a physical delete would renumber every row below and every cross-sheet/ROW_MAP reference, so these
        blank spacer rows are hidden instead, giving the same visual result without moving a single formula). Applied
        last, in `finalize`, like `force_hidden` for columns."""
        self._force_hidden_rows.update(int(r) for r in rows0)

    def set_row(self, *a, **k):
        return None

    def freeze_panes(self, *a, **k):
        return None

    def hide_gridlines(self, *a, **k):
        return None

    def set_zoom(self, *a, **k):
        return None

    # ---- style resolution ----
    def _style(self, r: int, c: int):
        pf = self.prof
        if pf["kind"] == "aligned":
            sid = pf["cells"].get(f"{r + 1},{c + 1}")
        else:
            if r + 1 == self.hdr_row:
                sid = pf["hdr"].get(str(c + 1))
            elif r + 1 >= self.data_row:
                sid = pf["data"].get(str(c + 1))
            else:
                sid = None
        return sid

    def _format(self, r: int, c: int, orig, no_fill: bool = False):
        sid = self._style(r, c)
        if sid is None:
            return orig
        yellow = str(getattr(orig, "bg_color", "") or "").upper().lstrip("#") == YELLOW
        key = (sid, yellow, no_fill)
        if key not in self._cache:
            st = dict(self.prof["styles"][sid])
            if no_fill:
                # Client feedback (2026-11-20, Mapping tab only -- opt-in via profile prop "no_fill_blanks"): a cell
                # nothing was ever written to should not carry the reference's fill colour (e.g. Mapping!C1:E1/C2:E2 --
                # genuinely blank, coloured only because the reference workbook happens to colour that grid position).
                # NOT applied by default: PL INR/PL USD deliberately keep a SOLID fill on blank Actuals cells too (the
                # round-5 "patchy grey" fix), so this stays sheet-specific, never a blanket change.
                st.pop("bg_color", None)
                st.pop("pattern", None)
            elif yellow:
                st["bg_color"], st["pattern"] = "#" + YELLOW, 1
            elif str(st.get("bg_color", "")).upper().lstrip("#") == YELLOW:
                # Yellow is THIS workbook's manual-input marker (see Manual Entries). The reference also paints some
                # non-input cells yellow (e.g. PL USD!AT1); never carry that onto a cell the writer did not mark.
                st.pop("bg_color", None)
                st.pop("pattern", None)
            self._cache[key] = self.wb.add_format(st)
        return self._cache[key]

    def _track(self, r, c, fmt, value):
        self._written.add((r, c))
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            nf = getattr(fmt, "num_format", "") if fmt is not None else ""
            n = _text_len(float(value), nf if isinstance(nf, str) else "")
            self._need[c] = max(self._need.get(c, 0), n)

    # ---- intercepted writers ----
    def write(self, r, c, *args):
        args = list(args)
        fmt = args[1] if len(args) > 1 and not isinstance(args[1], (int, float, str)) else None
        if isinstance(args[0], str) and args[0].startswith("="):
            return self.write_formula(r, c, args[0], fmt, args[2] if len(args) > 2 else 0)
        if isinstance(args[0], (int, float)) and not isinstance(args[0], bool):
            return self.write_number(r, c, args[0], fmt)
        return self.write_string(r, c, args[0], fmt)

    def write_string(self, r, c, s, fmt=None):
        f = self._format(r, c, fmt)
        self._track(r, c, f, None)
        return self.ws.write_string(r, c, s, f)

    def write_number(self, r, c, n, fmt=None):
        f = self._format(r, c, fmt)
        self._track(r, c, f, n)
        return self.ws.write_number(r, c, n, f)

    def write_formula(self, r, c, formula, fmt=None, value=0):
        f = self._format(r, c, fmt)
        self._track(r, c, f, value)
        return self.ws.write_formula(r, c, formula, f, value)

    def write_blank(self, r, c, blank=None, fmt=None):
        f = self._format(r, c, fmt)
        self._track(r, c, f, None)
        return self.ws.write_blank(r, c, blank, f)

    def merge_range(self, r1, c1, r2, c2, data, fmt=None):
        f = self._format(r1, c1, fmt)
        for rr in range(r1, r2 + 1):
            for cc in range(c1, c2 + 1):
                self._written.add((rr, cc))
        return self.ws.merge_range(r1, c1, r2, c2, data, f)

    def write_row(self, r, c, data, fmt=None):
        for i, v in enumerate(data):
            self.write(r, c + i, v, fmt)

    # ---- finish ----
    def finalize(self):
        pf = self.prof
        if pf["kind"] == "aligned":
            no_fill_blanks = bool(pf["props"].get("no_fill_blanks"))
            for key, sid in pf["cells"].items():
                r, c = (int(x) - 1 for x in key.split(","))
                if (r, c) not in self._written:
                    self.ws.write_blank(r, c, None, self._format(r, c, None, no_fill=no_fill_blanks))
        widths = pf["props"]["colw"]
        for c, n in self._need.items():
            base = float(widths.get(str(c + 1), widths.get(c + 1, 8.43)))
            if n > base:
                self.ws.set_column(c, c, max(n - _PAD, 0), None, {"hidden": (c + 1) in pf["props"]["hidden"]})
        for c in sorted(self._force_visible):
            w = max(float(widths.get(str(c + 1), widths.get(c + 1, 8.43))), self._need.get(c, 0))
            self.ws.set_column(c, c, max(w - _PAD, 0), None, {"hidden": False})
        for c in sorted(self._force_hidden):
            w = max(float(widths.get(str(c + 1), widths.get(c + 1, 8.43))), self._need.get(c, 0))
            self.ws.set_column(c, c, max(w - _PAD, 0), None, {"hidden": True})
        for c, spec in sorted(self._force_col.items()):
            base = float(widths.get(str(c + 1), widths.get(c + 1, 8.43)))
            w = max(float(spec.get("width", base)), self._need.get(c, 0))
            hidden = spec.get("hidden", ((c + 1) in pf["props"]["hidden"]) or c in self._force_hidden)
            opts = {"hidden": bool(hidden)}
            if spec.get("level"):
                opts["level"] = int(spec["level"])
            self.ws.set_column(c, c, max(w - _PAD, 0), None, opts)
        for r, spec in sorted(self._force_row.items()):
            self.ws.set_row(r, spec.get("height"), None, {"hidden": bool(spec.get("hidden")) or r in self._force_hidden_rows})
        for r in sorted(self._force_hidden_rows):
            if r not in self._force_row:
                self.ws.set_row(r, None, None, {"hidden": True})


class StyledWorkbook(xlsxwriter.Workbook):
    def __init__(self, filename=None, options=None, profiles=None):
        super().__init__(filename, options or {})
        self._profiles = load_profiles() if profiles is None else profiles
        self._styled: list = []

    def add_worksheet(self, name=None, *a, **k):
        ws = super().add_worksheet(name, *a, **k)
        prof = self._profiles.get(name)
        if not prof:
            return ws
        sw = StyledSheet(ws, self, prof)
        self._styled.append(sw)
        return sw

    def close(self):
        for sw in self._styled:
            sw.finalize()
        self._styled = []
        return super().close()
