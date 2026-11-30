"""Input layout tolerance for MIS intake (Finance UI, both execution modes) -- 2026-11-14.

Finance must not have to hand-reformat an otherwise valid SAP export or RAW TB because the header is
on row 6 instead of row 5, a blank column or title rows were added, columns were reordered, or the
workbook is formatted differently. WF-1..WF-5 cannot absorb that themselves: WF-1's parser and every
WF-1..WF-5 SQL procedure read the RAW TB BY POSITION (header row 5, data from row 6, G/L in column D,
plant columns N..AB by offset). Changing them would change validated business logic. Instead this
module sits IN FRONT of them:

  analyse  -> locate the header row by required column NAMES within a bounded, configurable range;
              map every contract column by name; reject (never guess) a missing, duplicated or
              ambiguous header with a specific message; validate every identifier and number.
  canonical-> only when the layout differs from the contract: write a copy in the exact contract
              layout, values copied verbatim (exact IEEE doubles, strings unchanged), self-checked
              cell by cell against the source. A file that already matches is passed on UNCHANGED.

Nothing here computes, rounds, re-classifies or defaults a value. Presentation (fonts, fills, borders,
widths, number formats) never matters: values are read, styles are not.

Contracts (unchanged, taken from the code that consumes them, never re-declared here):
  RAW TB      mis_wf1_inputs.HEADER_LABELS (columns B..M by label) + UNIT_ORDER (plant columns N..AB)
              + column AC (the reconciliation column directly right of plant 1510; its header is blank
              in every real file and no WF-1..WF-5 procedure reads it -- carried for fidelity only).
  SAP files   ref.sap_header_alias (the same table WF-0's SQL loaders map by), passed in by the caller.
              WF-0 tolerates: FBL3N/KE5Z header on row 1 only; SAP trial balance header within the first
              ref.parameter raw_tb_header_scan_rows (10) rows. Columns are already mapped by name there.

Deliberately NOT changed (existing, documented behaviour of the engine): rows after the last G/L row
and columns right of AC are outside the RAW TB contract and are ignored by WF-1 -- every real monthly
file has such content (a stray '#REF!' ~130 rows below the data, side columns AD/AE); they are
reported as information, not copied. SAP rows whose key column is not a plausible G/L account are
excluded by WF-0 as non-transaction rows (subtotals, repeated headers) with an INFO finding.
"""
from __future__ import annotations

import difflib
import hashlib
import io
import re

import openpyxl

import mis_sap_stream as sap_stream
from mis_sap_stream import CalamineError

import mis_wf1_inputs as wf1
import raw_tb_assembly as asm

DEFAULT_SCAN_ROWS = 20           # how far down a header row is searched for (configurable by the caller)
MAX_COLS = 80                    # how far right a header is searched for
MAX_ROWS = 1_000_000              # headroom for cumulative-YTD FBL3N/KE5Z growth through a fiscal year (observed:
                                   # Apr 35.8k, May 70.3k, Jun 106.6k, Jul 146.4k, Aug 183.1k, Sep 220.5k, Oct 256.0k
                                   # data rows - each month's export is a superset of the one before it, per the
                                   # client's own SAP download convention; a file that still exceeds this is refused
                                   # (see read_matrix below), never silently truncated. The PREVIOUS value, 60000,
                                   # was sized for April alone ("FBL3N exports run to ~36k rows") and silently cut
                                   # off the tail of every later month's cumulative export once it grew past that -
                                   # the root cause of the May/June Full SAP reconciliation failures (2026-11-24/25).
CANON_HEADER_ROW = wf1.HEADER_ROW            # 5
CANON_FIRST_DATA_ROW = wf1.FIRST_DATA_ROW    # 6
GL_COL = wf1.GL_COL                          # 4 (D)
UNIT_FIRST_COL = wf1.UNIT_FIRST_COL          # 14 (N)
RECON_COL = wf1.RECON_COL                    # 29 (AC)
TEXT_COLS = {2, 3, 5, 6}                     # Nature, CoCd, Short Text, Crcy
NUMERIC_COLS = list(range(7, 14))            # G..M
GL_MIN, GL_MAX = wf1.GL_MIN, wf1.GL_MAX
FIELD_NAMES = {2: "Nature", 3: "CoCd", 4: "G/L acct", 5: "Short Text", 6: "Crcy", 7: "Balance Carryforward",
               8: "Debit rept.period", 9: "Credit report per.", 10: "Accumulated balance", 11: "Total",
               12: "Total from TB Current month", 13: "Difference"}
_NUM_RE = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")
_THOUSANDS_RE = re.compile(r"^[+-]?\d{1,3}(,\d{3})+(\.\d+)?$")
SAP_KEY_FIELD = "gl"
SAP_AMOUNT_FIELDS = {"FBL3N": ["amount_local"], "KE5Z": ["amount_pclc"],
                     "RAW_TB": ["bal_carryforward", "debit", "credit", "accumulated_balance"]}
WF0_MAX_HEADER_ROW = {"FBL3N": 1, "KE5Z": 1, "RAW_TB": 10}   # what WF-0's own intake + SQL accept today


class LayoutError(Exception):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def col_letter(c: int) -> str:
    return asm._col(c)


def norm(v) -> str:
    """same normalisation as SQL mis.fn_norm_header: tabs/newlines/NBSP -> space, collapse, trim, lower"""
    s = "" if v is None else str(v)
    for ch in ("\t", "\n", "\r", " "):
        s = s.replace(ch, " ")
    return re.sub(r" +", " ", s).strip().lower()


def _blank(v) -> bool:
    return v is None or (isinstance(v, str) and v.strip() == "")


def _plant_code(v) -> str | None:
    if isinstance(v, bool) or _blank(v):
        return None
    if isinstance(v, (int, float)) and float(v) == int(v):
        return str(int(v))
    s = str(v).strip()
    return s if re.fullmatch(r"\d{4}", s) else None


def is_number(v) -> bool:
    """A cell WF-1's SQL (mis.fn_parse_decimal: commas stripped, digits/sign/point/exponent only) parses
    to the value the user sees. Anything else -- '(1,234.00)', '12x', '-', '#N/A' -- is NOT a number."""
    if isinstance(v, bool):
        return False
    if isinstance(v, (int, float)):
        return v == v and v not in (float("inf"), float("-inf"))
    if not isinstance(v, str):
        return False
    s = v.strip()
    # SQL strips EVERY comma, so '1.234,56' would load as 1.23456 and '12,34' as 1234: a comma is accepted
    # only as a genuine thousands separator ('1,234,567.89')
    if "," in s and not _THOUSANDS_RE.match(s):
        return False
    return bool(_NUM_RE.match(s.replace(",", "")))


def gl_value(v) -> int | None:
    if isinstance(v, bool) or _blank(v):
        return None
    if isinstance(v, (int, float)):
        return int(v) if float(v) == int(v) else None
    s = str(v).strip()
    return int(s) if s.isdigit() else None


def _open_calamine(b: bytes, sheet: str | None):
    """-> (title, sheet_names, row iterator, closer). Rows are position-indexed and padded to MAX_COLS,
    exactly like openpyxl's own values_only row iteration with min_row=1, max_col=MAX_COLS -- verified
    cell-by-cell against openpyxl (2026-11-25) on 10 real FBL3N/KE5Z exports (April-August, 0 to 183,057
    rows each) plus the owner-supplied RAW TB, 0 value or type differences.

    The reader and its value normalisation (calamine's blank '' -> None, whole-float -> int, and the
    leading-column padding its iter_rows() needs, each with the real test failure that found it) MOVED to
    services/mis_workbook_builder/mis_sap_stream.py on 2026-11-26, so WF-0's own intake and this module
    share ONE definition of how a calamine cell becomes the value openpyxl would have given. Behaviour
    here is unchanged; mis_sap_stream.open_sheet carries the full reasoning."""
    title, names, rows = sap_stream.open_sheet(b, sheet, width=MAX_COLS)
    return title, names, rows, (lambda: None)


def _open_openpyxl(b: bytes, sheet: str | None, max_rows: int):
    wb = openpyxl.load_workbook(io.BytesIO(b), read_only=True, data_only=True)
    names = list(wb.sheetnames)
    ws = wb[sheet] if sheet else wb.worksheets[0]
    rows = (list(row) for row in ws.iter_rows(min_row=1, max_row=max_rows + 1, max_col=MAX_COLS, values_only=True))
    return ws.title, names, rows, wb.close


def read_matrix(b: bytes, sheet: str | None = None, max_rows: int = MAX_ROWS) -> tuple[list[list], str, list[str]]:
    """Reads every row of the sheet into memory, up to `max_rows`. If the sheet genuinely has MORE data rows than
    that, raises LayoutError instead of silently returning a truncated matrix - callers (analyse_sap, sap_copy)
    must never receive a partial file without being told. This is driven purely by actually walking the rows (not
    by the worksheet's own <dimension> tag, which can be inflated well past where real data stops - see the
    blank_run break below), so an inflated dimension on an otherwise-small file is never mistaken for truncation.

    Reads via python-calamine (a Rust-backed engine), not openpyxl -- measured ~15-18x faster on real SAP
    exports (an August-sized 183,057-row file: 191s with openpyxl, 10s with calamine) with 0 value or type
    differences across every real file tested (2026-11-25). Falls back to the openpyxl path, unchanged
    from before this switch, only if calamine itself cannot open the file (CalamineError) -- so a file
    openpyxl could read is never newly refused; it is only ever read faster."""
    try:
        title, names, row_iter, closer = _open_calamine(b, sheet)
    except (CalamineError, sap_stream.UnreadableErrorCells):
        title, names, row_iter, closer = _open_openpyxl(b, sheet, max_rows)
    try:
        m, blank_run, truncated = [], 0, False
        for row in row_iter:
            if len(m) == max_rows:
                truncated = True
                break
            m.append(row)
            blank_run = blank_run + 1 if all(_blank(v) for v in row) else 0
            if blank_run >= 2000:            # same idea as WF-1: an inflated <dimension> is not data
                break
    finally:
        closer()
    if truncated:
        raise LayoutError([f"{title}: this worksheet has more than {max_rows} rows of data; WF-0 refuses to "
                           f"parse it rather than silently drop rows past that point. Contact the MIS "
                           f"administrator to raise the supported row limit (tools/input_layout.py MAX_ROWS)."])
    while m and all(_blank(v) for v in m[-1]):
        m.pop()
    return m, title, names


def _cell(m, r, c):
    if r < 1 or r > len(m):
        return None
    row = m[r - 1]
    return row[c - 1] if 0 < c <= len(row) else None


def _closest(label: str, headers: list[str]) -> str:
    hit = difflib.get_close_matches(label, [h for h in headers if h], n=1, cutoff=0.6)
    return f" Closest header found: '{hit[0]}'." if hit else ""


def _find_header_row(m, key_labels: set[str], scan_rows: int, what: str, problems: list[str]) -> int | None:
    rows = [r for r in range(1, min(scan_rows, len(m)) + 1)
            if any(norm(v) in key_labels for v in (m[r - 1] or []))]
    shown = " / ".join(sorted(key_labels))
    if not rows:
        problems.append(f"{what}: no header row with a '{shown}' column was found in rows 1 to {scan_rows}. "
                        f"The header row must contain the column titles; up to {scan_rows - 1} title or blank rows above it are fine.")
        return None
    if len(rows) > 1:
        problems.append(f"{what}: a '{shown}' header appears on more than one row ({', '.join(map(str, rows))}); "
                        f"the header row is ambiguous, so nothing was guessed. Keep one header row.")
        return None
    return rows[0]


# ---------------------------------------------------------------------------------------------
# RAW TB contract (Direct mode RAW TB; Full SAP mode's SAP trial balance = the same A:M, no plants)
# ---------------------------------------------------------------------------------------------
def analyse_raw_tb(b: bytes, sheet: str, plants: bool = True, scan_rows: int = DEFAULT_SCAN_ROWS,
                   what: str = "RAW TB", matrix=None) -> dict:
    """-> report. Raises LayoutError with every problem found (never the first only)."""
    m = matrix if matrix is not None else read_matrix(b, sheet)[0]
    problems, info, warnings = [], [], []
    h = _find_header_row(m, {"g/l acct"}, scan_rows, what, problems)
    if h is None:
        raise LayoutError(problems)
    hdr = m[h - 1] + [None] * (MAX_COLS - len(m[h - 1]))
    hnorm = [norm(v) for v in hdr]
    colmap: dict[int, int] = {}                       # canonical column -> source column
    for canon, spec in wf1.HEADER_LABELS.items():
        labels = (spec,) if isinstance(spec, str) else tuple(spec)
        hits = [c for c, n in enumerate(hnorm, 1) if n in labels]
        if not hits:
            problems.append(f"{what}: required column '{FIELD_NAMES[canon]}' was not found on header row {h}."
                            + _closest(labels[0], hnorm))
        elif len(hits) > 1:
            problems.append(f"{what}: column '{FIELD_NAMES[canon]}' appears {len(hits)} times on header row {h} "
                            f"(columns {', '.join(col_letter(c) for c in hits)}); it is not clear which one to use.")
        else:
            colmap[canon] = hits[0]
    plant_src: dict[str, int] = {}
    if plants:
        codes = {c: _plant_code(v) for c, v in enumerate(hdr, 1)}
        for code in wf1.UNIT_ORDER:
            hits = [c for c, x in codes.items() if x == code]
            if not hits:
                problems.append(f"{what}: plant column '{code}' was not found on header row {h}. "
                                f"Expected plant columns: {', '.join(wf1.UNIT_ORDER)}.")
            elif len(hits) > 1:
                problems.append(f"{what}: plant column '{code}' appears {len(hits)} times on header row {h} "
                                f"(columns {', '.join(col_letter(c) for c in hits)}).")
            else:
                plant_src[code] = hits[0]
        # a plant-like code INSIDE the plant block that is not an approved plant (outside the block, a 4-digit
        # header is just an unrelated side column -- every real file has some -- and is reported as such)
        lo, hi = (min(plant_src.values()), max(plant_src.values())) if plant_src else (0, -1)
        unknown = [(c, x) for c, x in codes.items() if x and x not in wf1.UNIT_ORDER and lo < c < hi]
        for c, x in unknown:
            problems.append(f"{what}: column {col_letter(c)} has the plant code '{x}', which is not an approved plant "
                            f"(approved: {', '.join(wf1.UNIT_ORDER)}).")
    if problems:
        raise LayoutError(problems)
    for k, code in enumerate(wf1.UNIT_ORDER):
        if code in plant_src:
            colmap[UNIT_FIRST_COL + k] = plant_src[code]
    if plants:                                        # AC: directly right of the plant block, header blank (as in every real file)
        ac = max(plant_src.values()) + 1
        if ac not in colmap.values() and (_blank(hdr[ac - 1]) or norm(hdr[ac - 1]) == "reconciliation"):
            colmap[RECON_COL] = ac
    mapped_src = set(colmap.values())
    last_contract_src = max(mapped_src)

    gl_src = colmap[4]
    gl_rows = [r for r in range(h + 1, len(m) + 1) if not _blank(_cell(m, r, gl_src))]
    if not gl_rows:
        raise LayoutError([f"{what}: no data rows were found below header row {h} (column 'G/L acct' is empty)."])
    first, last = gl_rows[0], gl_rows[-1]
    kept, dropped_blank = [], []
    for r in range(h + 1, last + 1):
        g = _cell(m, r, gl_src)
        contract_vals = [_cell(m, r, s) for s in mapped_src]
        if _blank(g):
            if all(_blank(v) for v in contract_vals):
                if r > first:
                    dropped_blank.append(r)
                continue
            filled = [f"{col_letter(s)}{r}" for s in sorted(mapped_src) if not _blank(_cell(m, r, s))][:4]
            problems.append(f"{what}: row {r} has values ({', '.join(filled)}) but no G/L account. Every data row needs a "
                            f"G/L account in the 'G/L acct' column; nothing was dropped.")
            continue
        gv = gl_value(g)
        if gv is None or not (GL_MIN <= gv <= GL_MAX):
            problems.append(f"{what}: cell {col_letter(gl_src)}{r} holds '{g}', which is not a valid 7-digit G/L account.")
        for canon, s in sorted(colmap.items()):
            if canon in TEXT_COLS or canon == 4:
                continue
            v = _cell(m, r, s)
            if not _blank(v) and not is_number(v):
                problems.append(f"{what}: cell {col_letter(s)}{r} ('{FIELD_NAMES.get(canon) or _plant_name(canon)}') holds "
                                f"'{v}', which is not a number. Fix the cell (no value is ever replaced by zero).")
        kept.append(r)
    if len(problems) > 25:
        problems = problems[:25] + [f"... and {len(problems) - 25} more problem(s) of the same kind."]
    if problems:
        raise LayoutError(problems)

    # columns outside the contract
    outside = []
    for c in range(1, MAX_COLS + 1):
        if c in mapped_src:
            continue
        populated = sum(1 for r in kept if not _blank(_cell(m, r, c)))
        label = "" if _blank(hdr[c - 1]) else f" '{hdr[c - 1]}'"
        if not populated:
            continue
        if c < last_contract_src:
            warnings.append(f"{what}: column {col_letter(c)}{label} sits inside the table but is not part of the RAW TB "
                            f"format ({populated} value(s)); it is NOT used. Make sure nothing in it is needed.")
        else:
            outside.append(col_letter(c))
    if outside:
        info.append(f"{what}: column(s) {', '.join(outside)} are right of the RAW TB format and are not used (as before).")
    below = [(r, c) for r in range(last + 1, len(m) + 1) for c in range(1, MAX_COLS + 1) if not _blank(_cell(m, r, c))]
    if below:
        r0, c0 = below[0]
        info.append(f"{what}: {len(below)} cell(s) below the last G/L row {last} are not data and are not used "
                    f"(as before), e.g. {col_letter(c0)}{r0} = '{_cell(m, r0, c0)}'.")

    actions = []
    if h != CANON_HEADER_ROW:
        actions.append(f"header found on row {h}; placed on row {CANON_HEADER_ROW} as the format requires")
    moved = [(canon, s) for canon, s in sorted(colmap.items()) if canon != s]
    if moved:
        actions.append("columns mapped by header name: " + ", ".join(
            f"{FIELD_NAMES.get(canon) or _plant_name(canon)} {col_letter(s)}->{col_letter(canon)}" for canon, s in moved[:20])
            + (" ..." if len(moved) > 20 else ""))
    if first != h + 1:
        actions.append(f"{first - h - 1} blank row(s) between the header and the first data row removed")
    if dropped_blank:
        actions.append(f"{len(dropped_blank)} completely blank row(s) inside the data removed (rows "
                       f"{', '.join(map(str, dropped_blank[:10]))}{' ...' if len(dropped_blank) > 10 else ''})")
    return {"sheet": sheet, "header_row": h, "first_data_row": first, "last_data_row": last, "data_rows": len(kept),
            "columns": {(FIELD_NAMES.get(k) or _plant_name(k)): col_letter(s) for k, s in sorted(colmap.items())},
            "colmap": {str(k): s for k, s in colmap.items()}, "kept_rows": kept, "actions": actions,
            "normalization_needed": bool(actions), "info": info, "warnings": warnings, "plants": plants}


def _plant_name(canon: int) -> str:
    if canon == RECON_COL:
        return "Reconciliation (AC)"
    k = canon - UNIT_FIRST_COL
    return f"plant {wf1.UNIT_ORDER[k]}" if 0 <= k < len(wf1.UNIT_ORDER) else col_letter(canon)


def canonical_rows(m, rep) -> dict[tuple[int, int], object]:
    """{(row, col): value} in the contract layout: up to 4 rows directly above the header (title/totals,
    remapped), the header on row 5 (the source's own header text), the kept data rows from row 6."""
    colmap = {int(k): s for k, s in rep["colmap"].items()}
    h, cells = rep["header_row"], {}
    for canon_r, src_r in zip(range(1, CANON_HEADER_ROW), range(h - CANON_HEADER_ROW + 1, h)):
        for canon_c, s in colmap.items():
            v = _cell(m, src_r, s)
            if src_r >= 1 and not _blank(v):
                cells[(canon_r, canon_c)] = v
    for canon_c, s in colmap.items():
        v = _cell(m, h, s)
        if not _blank(v):
            cells[(CANON_HEADER_ROW, canon_c)] = v
    for out_r, src_r in enumerate(rep["kept_rows"], CANON_FIRST_DATA_ROW):
        for canon_c, s in colmap.items():
            v = _cell(m, src_r, s)
            if v is not None:
                cells[(out_r, canon_c)] = v
    return cells


def canonical_raw_tb(b: bytes, rep: dict, matrix=None) -> tuple[bytes, dict]:
    """The contract-layout copy (one sheet, same name), self-checked cell by cell against the source."""
    m = matrix if matrix is not None else read_matrix(b, rep["sheet"])[0]
    cells = canonical_rows(m, rep)
    try:
        out = asm._xlsx_bytes(rep["sheet"], cells)
    except asm.AssemblyError as e:
        raise LayoutError([f"{rep['sheet']}: {e}"]) from e
    back, _, _ = read_matrix(out, rep["sheet"])
    bad = [(r, c) for (r, c), v in cells.items() if _cell(back, r, c) != v]
    extra = [(r, c) for r, row in enumerate(back, 1) for c, v in enumerate(row, 1) if v is not None and (r, c) not in cells]
    if bad or extra:
        raise LayoutError([f"internal self-check failed: {len(bad)} cell(s) changed, {len(extra)} unexpected; the "
                           f"normalised copy was NOT used"])
    return out, {"normalized_sha256": hashlib.sha256(out).hexdigest(), "normalized_bytes": len(out),
                 "cells_copied": len(cells), "self_check": "every copied cell re-read and equal to the source"}


# ---------------------------------------------------------------------------------------------
# SAP exports (Full SAP mode): FBL3N, KE5Z, SAP trial balance -- WF-0's own alias contract
# ---------------------------------------------------------------------------------------------
def analyse_sap(b: bytes, source: str, aliases: dict, scan_rows: int = DEFAULT_SCAN_ROWS, what: str | None = None,
                return_matrix: bool = False):
    """aliases = {field_code: {"required": bool, "aliases": {normalised alias, ...}}} for `source` (from
    ref.sap_header_alias). -> report incl. whether WF-0 needs a copy with the header moved up.
    `return_matrix=True` also returns the matrix this function already read, so a caller that goes on to call
    sap_copy() can pass it straight in instead of re-reading the same (possibly 150k+ row) file from scratch -- the
    read is the expensive part (a single read_matrix() pass on a real ~180k-row export measured ~190s), so avoiding a
    second, fully redundant pass over the identical original bytes is a real, not cosmetic, saving."""
    what = what or source
    m, title, names = read_matrix(b)
    problems = []
    if len(names) != 1:
        raise LayoutError([f"{what}: the file must contain exactly one worksheet (found: {', '.join(names)})."])
    key = aliases[SAP_KEY_FIELD]["aliases"]
    h = _find_header_row(m, key, scan_rows, what, problems)
    if h is None:
        kind = {"FBL3N": "an FBL3N", "KE5Z": "a KE5Z", "RAW_TB": "an SAP trial balance"}[source]
        raise LayoutError([f"{what}: this does not look like {kind} export. " + problems[0].split(": ", 1)[1]])
    hnorm = [norm(v) for v in m[h - 1]]
    fields = {}
    for field, spec in aliases.items():
        hits = [c for c, n in enumerate(hnorm, 1) if n in spec["aliases"]]
        if len(hits) > 1:
            problems.append(f"{what}: the '{field}' column appears {len(hits)} times on header row {h} (columns "
                            f"{', '.join(col_letter(c) for c in hits)}); WF-0 would silently use the first one, so the "
                            f"file is stopped instead. Remove or rename the extra column.")
        elif not hits and spec["required"]:
            want = " / ".join(sorted(spec["aliases"]))
            problems.append(f"{what}: required column '{want}' was not found on header row {h}." + _closest(sorted(spec["aliases"])[0], hnorm))
        elif hits:
            fields[field] = hits[0]
    if problems:
        raise LayoutError(problems)
    gl_c, bad = fields[SAP_KEY_FIELD], []
    for r in range(h + 1, len(m) + 1):
        gv = gl_value(_cell(m, r, gl_c))
        if gv is None or not (GL_MIN <= gv <= GL_MAX):
            continue                                  # WF-0 excludes these as non-transaction rows (INFO), unchanged
        for f in SAP_AMOUNT_FIELDS[source]:
            v = _cell(m, r, fields[f])
            if not _blank(v) and not is_number(v):
                bad.append(f"{what}: cell {col_letter(fields[f])}{r} ('{f}') holds '{v}', which is not a number.")
    if bad:
        raise LayoutError(bad[:25] + ([f"... and {len(bad) - 25} more."] if len(bad) > 25 else []))
    needs_copy = h > WF0_MAX_HEADER_ROW[source]
    keep_above = 0 if source in ("FBL3N", "KE5Z") else min(4, h - 1)
    result = {"sheet": title, "header_row": h, "columns": {f: col_letter(c) for f, c in fields.items()},
              "normalization_needed": needs_copy, "drop_leading_rows": (h - 1 - keep_above) if needs_copy else 0,
              "source_rows": len(m),   # every row actually read from the worksheet (header + data + any title rows)
              "actions": ([f"header found on row {h}; WF-0 accepts it only up to row {WF0_MAX_HEADER_ROW[source]}, so "
                           f"{h - 1 - keep_above} title/blank row(s) above it are left out of the copy WF-0 receives"]
                          if needs_copy else [])}
    return (result, m) if return_matrix else result


# ---------------------------------------------------------------------------------------------
# Profit Centre pre-check (2026-11-30)
# ---------------------------------------------------------------------------------------------
# WF-0.1 raises a BLOCKING WF0_INVALID_PROFIT_CENTRE finding for every transaction row whose Profit
# Centre is blank or outside the approved 15, and then refuses to release the run. That is correct --
# a cost with no profit centre cannot be allocated to a plant, and the trial balance DOES include it
# (verified 2026-11-30 on the customer's own September files: GL 5501720 TB accumulated 15,052,338.63
# == the cumulative FBL3N total INCLUDING the blank rows, likewise GL 6508100 at 98,825,540.00), so
# dropping such a row would silently put the plant columns out of balance against column K.
#
# The problem was WHEN it was reported: only after WF-0.1 had parsed a 220k-row export, minutes into a
# submission, in a findings sheet. This check applies WF-0.1's own rule to the matrix analyse_sap has
# ALREADY read, so Finance is told at upload time, in plain words, with the document numbers they need
# to fix it in SAP. It changes no business rule and relaxes nothing: the same rows that block here are
# exactly the rows WF-0.1 would block on.
APPROVED_PROFIT_CENTRES = tuple(wf1.UNIT_ORDER)   # == ref.approved_profit_centre (both 15, compared 2026-11-30)


def _col_index(letter: str) -> int:
    n = 0
    for ch in letter:
        n = n * 26 + (ord(ch.upper()) - 64)
    return n


def profit_centre_check(m: list[list], rep: dict, source: str, what: str,
                        approved: tuple[str, ...] = APPROVED_PROFIT_CENTRES) -> dict | None:
    """-> None when every transaction row carries an approved Profit Centre (nothing to say), else a
    report of the offending rows grouped by G/L account. Never raises: the caller decides."""
    cols = rep.get("columns") or {}
    if "profit_centre" not in cols or SAP_KEY_FIELD not in cols:
        return None
    pc_c, gl_c = _col_index(cols["profit_centre"]), _col_index(cols[SAP_KEY_FIELD])
    amount_field = SAP_AMOUNT_FIELDS.get(source, [None])[0]
    am_c = _col_index(cols[amount_field]) if amount_field in cols else None
    date_c = _col_index(cols["posting_date"]) if "posting_date" in cols else None
    h = rep["header_row"]
    # DocumentNo is not in ref.sap_header_alias (WF-0 does not map it), but it is what Finance needs to
    # find the posting in SAP, so it is located directly off the header row when it is there.
    hnorm = [norm(v) for v in (m[h - 1] if h <= len(m) else [])]
    doc_c = next((c for c, n in enumerate(hnorm, 1) if n in ("documentno", "document no", "document number")), None)

    bad = []
    for r in range(h + 1, len(m) + 1):
        gv = gl_value(_cell(m, r, gl_c))
        if gv is None or not (GL_MIN <= gv <= GL_MAX):
            continue                                   # a non-transaction row; WF-0 excludes it anyway
        raw = _cell(m, r, pc_c)
        if _plant_code(raw) in approved:
            continue
        amt = _cell(m, r, am_c) if am_c else None
        bad.append({"row": r, "gl": gv,
                    "value": "" if _blank(raw) else str(raw).strip(),
                    "amount": float(str(amt).replace(",", "")) if is_number(amt) else None,
                    "document": "" if (doc_c is None or _blank(_cell(m, r, doc_c))) else str(_cell(m, r, doc_c)).strip(),
                    "posting_date": "" if (date_c is None or _blank(_cell(m, r, date_c))) else str(_cell(m, r, date_c)).strip()})
    if not bad:
        return None

    groups = {}
    for x in bad:
        g = groups.setdefault(x["gl"], {"gl": x["gl"], "rows": [], "net": 0.0, "unknown_amount": False})
        g["rows"].append(x)
        if x["amount"] is None:
            g["unknown_amount"] = True
        else:
            g["net"] += x["amount"]
    for g in groups.values():
        # a group whose rows cancel out exactly (the month-end FX revaluation pairs on GL 6508100 are
        # the real example) carries no value into the plant columns; one that does not is real money
        g["nets_to_zero"] = (not g["unknown_amount"]) and abs(g["net"]) < 0.005
    return {"what": what, "source": source, "blank": sum(1 for x in bad if not x["value"]),
            "unapproved": sum(1 for x in bad if x["value"]), "rows": bad,
            "groups": [groups[k] for k in sorted(groups)], "approved": list(approved)}


def profit_centre_messages(rep: dict) -> list[str]:
    """Plain English for the Finance UI: what is wrong, which documents, and what to do about it."""
    what, out = rep["what"], []
    n = len(rep["rows"])
    parts = []
    if rep["blank"]:
        parts.append(f"{rep['blank']} with no Profit Centre at all")
    if rep["unapproved"]:
        parts.append(f"{rep['unapproved']} with a Profit Centre that is not one of the {len(rep['approved'])} approved plants")
    out.append(f"{what}: {n} posting(s) cannot be assigned to a plant - " + " and ".join(parts) +
               ". The MIS splits every cost across plants using the Profit Centre, so these postings have "
               "nowhere to go and the run was not started. Nothing was changed and nothing was left out.")

    for g in rep["groups"]:
        rows = g["rows"]
        shown = "; ".join(
            (f"document {x['document']}" if x["document"] else f"row {x['row']}")
            + (f" of {x['posting_date']}" if x["posting_date"] else "")
            + (f", {x['amount']:,.2f}" if x["amount"] is not None else "")
            for x in rows[:6])
        more = f" and {len(rows) - 6} more" if len(rows) > 6 else ""
        if g["nets_to_zero"]:
            out.append(f"{what}: G/L {g['gl']} - {len(rows)} posting(s) that cancel each other out exactly "
                       f"(they add up to 0.00), so no value is at stake, but they still need a Profit Centre "
                       f"before the run can go ahead: {shown}{more}.")
        else:
            out.append(f"{what}: G/L {g['gl']} - {len(rows)} posting(s) worth {g['net']:,.2f} in total that are "
                       f"not reaching any plant: {shown}{more}.")

    out.append(f"{what}: what to do - open each document above in SAP, set its Profit Centre to one of "
               f"{', '.join(rep['approved'])}, then download the export again and upload it here. "
               f"If a posting genuinely belongs to no single plant (a Head Office cost, for example), tell the "
               f"MIS team which plant it should go to - it will not be guessed, because that would change the "
               f"plant-wise figures without anyone deciding it.")
    return out


def sap_copy(b: bytes, rep: dict, matrix: list[list] | None = None) -> tuple[bytes, dict]:
    """WF-0's copy with only leading title/blank rows removed; every other row and column kept verbatim.
    `matrix`, when given, must be the exact matrix analyse_sap() already read from these same bytes (via
    return_matrix=True) -- passing it skips a second full read_matrix() pass over the original file."""
    m, title = (matrix, rep["sheet"]) if matrix is not None else read_matrix(b)[:2]
    n = rep["drop_leading_rows"]
    cells = {(r - n, c): v for r, row in enumerate(m, 1) if r > n for c, v in enumerate(row, 1) if v is not None}
    try:
        out = asm._xlsx_bytes(title, cells)
    except asm.AssemblyError as e:
        raise LayoutError([f"{title}: {e}"]) from e

    # MEASURED 2026-11-26, recorded so it is not re-attempted blind: doing this self-check row by row off a
    # streaming re-read, instead of building a second full matrix, was tried and REVERTED. It produced the
    # identical output bytes and metadata but the same 2,038 MB peak Python heap and the same time, because the
    # peak is not the read-back -- it is the 2,760,501-entry cell dict above plus the row strings and the joined
    # sheet XML inside asm._xlsx_bytes. That is where the next round of work on this function belongs.
    back, _, _ = read_matrix(out)
    if any(_cell(back, r, c) != v for (r, c), v in cells.items()):
        raise LayoutError(["internal self-check failed on the WF-0 copy; it was NOT used"])
    return out, {"normalized_sha256": hashlib.sha256(out).hexdigest(), "normalized_bytes": len(out), "cells_copied": len(cells),
                 "source_rows": len(m), "copied_rows": len(m) - n}
