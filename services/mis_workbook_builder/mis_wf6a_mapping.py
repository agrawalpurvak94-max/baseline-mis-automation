"""WF-6A -- `Mapping ` worksheet builder: the 6 genuine native PivotTables + the `B29` manual
input cell. Added 2026-11-02 (continuing the same WF-6A session).

SOURCE (traced, not invented): `MIS Google/docs/workbook/02-formula-audit.md` Layer 2b, confirmed
field-for-field by Stage 1's own real Excel COM pass
(docs/migration/final-workbook-forensics.md Sec.9.4). `Mapping ` is TEMPLATE-INTRINSIC (a
pre-existing Excel pivot dashboard in the client's own workbook; confirmed by reading Google's
`wf4_logic.py`/`wf6_logic.py` directly -- neither contains Mapping-generation logic). Six genuine
PivotTables, five sourced from `Current month PL`, one from `BS `:

| Row fields | Page fields (evidenced) | Data fields | Source |
|---|---|---|---|
| Main grouping, Grouping | -- | Sum of SGNA, Manufacturing, R & D, TBL | Current month PL |
| Main grouping, Grouping | -- | Sum of TBL | Current month PL |
| Main grouping, Grouping | -- | Sum of TBL | Current month PL |
| Main grouping | ~~Grouping~~ DROPPED (see below) | Sum of TBL | Current month PL |
| Grouping | ~~Main grouping~~ DROPPED (see below) | Sum of TBL | Current month PL |
| MIS format | ~~G/L acct, Short Text~~ DROPPED (see below) | Sum of Balance | BS  |

**Page/filter fields on pivots 4/5/6 are DROPPED, owner-approved (2026-11-02/03) -- see the
dedicated comment in `inject_pivots` for the full account.** Row/data fields, source ranges and
aggregation (everything that determines the DISPLAYED numbers) are unchanged and COM-verified; an
unfiltered ("(All)") page field is a display-only no-op, so this changes nothing about what the
pivot actually shows. Two independent real-Excel-COM rounds on the page-field construct itself
(one shape Excel refused to open, one that opened but crashed Excel during full recalculation)
both failed with no reference example available to check the correct OOXML shape against;
spending further rounds on a construct that cannot change any displayed figure was judged not
worth the risk of further Excel crashes. Recorded as a known limitation, not silently dropped.

Two distinct pivot CACHES (one per distinct source range) hold five and one PivotTable
definitions respectively -- the same "shared cache, several pivotTable definitions" pattern a
single Excel workbook always uses when multiple pivots share a source, not an invented mechanism.

ANCHORS are computed dynamically (`inject_pivots`), stacked vertically in column A starting two
rows below `B29`, NOT copied from the original Trial workbook's own fixed cell ranges (A4:F19,
H2:J28, etc.). Found live, 2026-11-02: those exact ranges were sized for the ORIGINAL specimen's
own leaf counts; this real dataset has 41 distinct Main-grouping x Grouping combinations (not the
~15 the original's A4:F19 had room for before colliding with A35's own pivot), and copying the
literal anchors verbatim made two pivot tables claim overlapping cells -- real Microsoft Excel did
not just reject this, it CRASHED outright while opening (`The RPC server is unavailable`), a
failure mode openpyxl-based checks cannot see at all since openpyxl never validates pivot-location
overlap. Field structure (the evidenced part) is unchanged; only the on-sheet position is
dynamic -- disclosed as a deliberate deviation from the original's own exact layout, not a defect.

KNOWN LIMITATION (2026-11-03, after 8 real-Excel-COM rounds), partially closed 2026-11-05 -- every
pivot cache is still authored with `refreshOnLoad="0"` -- with it set to "1" (needed for Excel to
auto-populate the grid on open), opening+recalculating all 6 pivots together crashed real Excel
outright (`The RPC server is unavailable`) even after fixing every other defect this phase found
(row-item compression, cell-range overlap, numeric-sharedItems typing, per-pivot dataField
consistency, and moving to one independent cache per pivot instead of 2 shared ones). A further,
narrower probe found that single-row-field pivots specifically (4, 5, 6 -- the ones whose own page
field was already dropped) additionally CRASH if a user or script calls `PivotTable.RefreshTable()`
on them explicitly; pivots 1-3 (two row fields) refresh cleanly via the identical call. No
structural difference was found between the two groups' own OOXML by direct inspection. Root cause
of the RefreshTable() crash itself was NOT isolated -- recorded as the single most concrete,
bisectable open item for a future round, not guessed around.

**2026-11-05 fix (`_pivot_display_rows_xml`, called from `inject_pivots`):** since
`refreshOnLoad="0"` means nothing ever populates the pivot's own display cells, and neither of the
two ways Excel would normally populate them (refresh-on-load, explicit RefreshTable()) is safe to
use, the customer-reported "grid appears blank" symptom is fixed by pre-computing each pivot's own
display grid (header + one row per leaf + grand total) directly from the SAME records already fed
into its cache -- the identical aggregation Excel's own pivot engine would perform -- and writing
it as plain worksheet cells at build time. The pivotTable/pivotCache definitions are UNCHANGED and
still genuine, independently refreshable native PivotTable objects; this only pre-seeds the
INITIAL display so the file shows correct numbers the instant it opens, with no refresh attempted.
**Still open, unchanged by this fix:** a human manually clicking "Refresh All" in interactive
Excel still carries the same unverified crash risk for pivots 4/5/6 described above (an
interactive, non-automated Excel session was not separately tested); this fix only removes the
need to ever do that for the file to look correct on delivery. Cell styling for the pre-seeded grid
is plain (no custom `PivotStyleLight16` banding) -- a disclosed, separate cosmetic follow-up.

`B29 = 1010` is the single authoritative home for the HO->plant manpower reclass -- per the
owner's WF-6A Decision 1 (already determined, docs/migration/phase-9-wf6a-final-workbook-
generation.md Sec.1, from `ref.wf4_pl_inr_adjustment` evidence: `manpower_reclass_lakh` IS this
same parameter). Written here as a hardcoded, EDITABLE, yellow-filled (`#FFFF00`, the SAME
convention `mis_wf4_workbook.py` already established for its own 9 disclosed POC constants) value
with an attached cell comment naming it a manual customer entry. `PL INR `'s own `mfg_manpower`/
`sga_manpower` adjustments can now reference `'Mapping '!$B$29` directly instead of re-embedding
the literal (see `mis_wf6a_final_workbook.py`'s assembly step, which wires this).

NOT reproduced: the original's own `A20:F21`/`R15`/`S15`/`S17` GETPIVOTDATA tie-out/reconciliation
formulas (02-formula-audit.md's own "known, unresolved" Mfg/SGNA-split gap and net-residual rows)
-- these are DIAGNOSTIC rows reading the pivots' own caches for a KNOWN, already-disclosed,
unresolved discrepancy (CLAUDE.md's standing OQ-P2-02/variance items), not required report content,
and reproducing them would require re-deriving the exact same unresolved gap this project has
already decided not to force to zero. Disclosed as an open item, not silently dropped.
"""
from __future__ import annotations

import datetime
import io
import re
import zipfile
from xml.sax.saxutils import escape, quoteattr

import xlsxwriter

PHASE = "mis_wf6a_mapping"

MAPPING_SHEET = "Mapping "
CMPL_SHEET = "Current month PL"      # must match mis_wf4_workbook.py's own corrected constant
BS_SHEET = "BS "                      # must match mis_wf6a_pl_bs.py's own constant

B29_ROW, B29_COL = 28, 1   # 0-indexed -> B29

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = {"def": "application/vnd.openxmlformats-officedocument.spreadsheetml.pivotCacheDefinition+xml",
      "rec": "application/vnd.openxmlformats-officedocument.spreadsheetml.pivotCacheRecords+xml",
      "tbl": "application/vnd.openxmlformats-officedocument.spreadsheetml.pivotTable+xml"}


def describe() -> dict:
    return {
        "phase": PHASE,
        "contract_version": "1",
        "notes": "Renders `Mapping ` as 6 genuine native Excel PivotTables (field-for-field "
                "matching the Stage 1 Excel-COM-confirmed inventory) plus the `B29` manual input "
                "cell -- never a SUMIFS/static substitute. Authored directly as OOXML (no Excel "
                "COM), the same technique mis_wf4_workbook.inject_mapping_pivot and "
                "mis_wf5_workbook's own pivot injector already proved.",
    }


def _col_letter(idx0: int) -> str:
    n = idx0 + 1
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _q(s: str) -> str:
    return quoteattr(s)


def _write_mapping_base(wb, fmt, b29_value: float = 1010.0, link=None):
    """The Mapping sheet itself, before pivot injection: just the B29 cell. The 6 pivots are laid onto this SAME sheet by
    `inject_pivots` afterward (xlsxwriter has no pivot support, so the sheet exists first via the normal write path).

    link (2026-11-18): (address, value) of the `Manual Entries` manpower-reclass cell. When given, B29 is a FORMULA that
    displays that single authoritative input (red, as in the customer's own sheet) -- there is no second place to type
    it. Default None keeps the standalone behaviour (a yellow, hand-typed constant) unchanged."""
    ws = wb.add_worksheet(MAPPING_SHEET)
    ws.write_string(B29_ROW, 0, "Reclass")        # the customer's own label next to the reclass cell (A29)
    if link:
        addr, val = link
        red = wb.add_format({"num_format": "#,##0.00", "bg_color": "#FF0000", "font_name": "Arial", "font_size": 10})
        ws.write_formula(B29_ROW, B29_COL, f"={addr}", red, float(val))
        ws.write_comment(B29_ROW, B29_COL,
                         "HO-to-plant manpower reclass (INR lakh), shown here from the single authoritative input on the "
                         "'Manual Entries' sheet -- edit it THERE. Adds into PL INR's Manufacturing Manpower Cost and "
                         "subtracts from SG&A Manpower Cost.", {"width": 320, "height": 120})
        return ws
    ws.write_number(B29_ROW, B29_COL, float(b29_value), fmt["poc"])
    ws.write_comment(B29_ROW, B29_COL,
                      "MANUAL CUSTOMER ENTRY -- may change. HO-to-plant manpower reclass (INR "
                      "lakh). Adds into PL INR's Manufacturing Manpower Cost, subtracts from its "
                      "SG&A Manpower Cost (same parameter as 'manpower_reclass_lakh' in "
                      "ref.parameter -- WF-6A Decision 1, 2026-11-02).",
                      {"width": 320, "height": 140})
    return ws


# ============================================================================================
# Pivot cache #1 -- sourced from Current month PL (5 pivots: field-for-field COM-confirmed).
# ============================================================================================

_CMPL_FIELDS = ["CoCd", "GL", "Short Text", "Main grouping", "Grouping",
               "SGNA", "Manufacturing", "R & D", "TBL", "diff", "TOTAL"]
_CMPL_STRING_FIELDS = (0, 2, 3, 4)   # CoCd, Short Text, Main grouping, Grouping


# Header row (1-indexed) of each pivot SOURCE sheet, i.e. where the cacheSource range must START.
# Customer-feedback reconciliation, 2026-11-18 (docs/migration/customer-mis-feedback-
# reconciliation.md, defect M-3): `_build_cache_xml` used to hard-code the source range as
# `A2:<lastcol><5 + n_records>` for BOTH caches. That is right for neither: `Current month PL`'s
# header is row 2 and its last data row is `2 + n` (the range overshot by 3 blank rows, which a
# refresh turns into a "(blank)" group), and `BS `'s header is row 5 (the range started 3 rows too
# high, so a refresh read three blank/title rows as the field-name row and lost the data field).
# These two constants must match mis_wf4_workbook.py (CMPL header row 2) and
# mis_wf6a_pl_bs.HEADER_ROW (5) exactly; tests/test_mis_wf6a_mapping_refresh_contract.py pins both.
CMPL_HEADER_ROW = 2
BS_HEADER_ROW = 5


def _build_cmpl_cache(facts: list[dict], unit_order: list[str], cache_id: int, extra_shared: tuple = ()):
    field_names = _CMPL_FIELDS + list(unit_order)
    recs = []
    for f in sorted(facts, key=lambda x: (x["main_grouping"], x["grouping"], x["gl"])):
        row = [f["cocd"], f["gl"], f.get("short_text") or "", f["main_grouping"], f["grouping"],
              round(f.get("sgna", 0.0), 6), round(f.get("manufacturing", 0.0), 6), round(f.get("rd", 0.0), 6),
              round(f.get("tbl", 0.0), 6), round(f.get("diff", 0.0), 6), round(f.get("total", 0.0), 6)
              ] + [round((f.get("units") or {}).get(c, 0.0), 6) for c in unit_order]   # 6 dp (was 4): 4 dp x ~150 GLs left PL INR AT101 up to INR 100 off
        recs.append(row)
    return _build_cache_xml(field_names, tuple(_CMPL_STRING_FIELDS) + tuple(extra_shared), recs, cache_id, CMPL_SHEET,
                            header_row=CMPL_HEADER_ROW)


_BS_FIELDS = ["CoCd", "G/L acct", "Responsible", "Schedule", "Short Text", "MIS format", "Mapping name", "Balance"]
# Customer layout (feedback 2026-11-18 #8/#9): the BS sheet is A CoCd, B G/L acct, C Responsible, D Schedule, E Short Text,
# F MIS format, G Mapping name, then one balance column per month up to the current month -- the LAST one is the pivot's
# data field (its header text, e.g. 'Jul-26', is the field name). `monthly` = {"current": "2026-07", "gl_history": {...}}.
# Only field 5 (MIS format) is actually used as a row field by pivot 6 -- the page fields that
# would have needed GL (numeric)/Short Text as shared items were dropped (owner-approved
# 2026-11-02/03, see inject_pivots). GL is deliberately NOT included here even though it is a
# candidate key: a real Excel-COM round isolated that a NUMERIC field in the shared-items set
# without the <sharedItems> element's own type-declaring attributes (containsString/
# containsNumber/etc.) made Excel refuse to even open the file (pivot6-only bisection candidate,
# 2026-11-03) -- `_build_cache_xml` below now sets those attributes correctly for any numeric
# shared field, but since no pivot needs GL as a row/page field anymore, it is simply left out of
# this set entirely rather than relying on that fix being exercised untested.
_BS_SHARED_FIELDS = (1, 4, 5)   # G/L acct and Short Text are the BS pivot's page fields (as in the reference); MIS format is its row field


def _bs_month_cols(monthly):
    """(header texts of the month columns, index of the current month among them)."""
    import mis_wf6a_pl_bs as plbs
    if not monthly:
        return [plbs.BS_BALANCE_HEADER], 0
    periods = plbs.fiscal_year_months(monthly["current"])
    kc = periods.index(monthly["current"])
    return [plbs.bs_month_header(p) for p in periods[:kc + 1]], kc


def _build_bs_cache(bs_rows: list[dict], cache_id: int, monthly=None):
    import mis_wf6a_pl_bs as plbs
    months, kc = _bs_month_cols(monthly)
    field_names = _BS_FIELDS[:7] + months
    hist = (monthly or {}).get("gl_history") or {}
    periods = plbs.fiscal_year_months(monthly["current"]) if monthly else []
    recs = []
    for r in sorted(bs_rows, key=lambda x: (x.get("mis_format") or "", x["gl"])):
        vals = []
        for k in range(len(months)):
            if monthly and k < kc:
                h = hist.get(periods[k])
                vals.append(round(h.get(int(r["gl"]), 0.0), 4) if h is not None else 0.0)   # cache only; the sheet shows N/A
            else:
                vals.append(round(float(r.get("expected_balance") or 0.0), 4))
        recs.append([1000, r["gl"], r.get("responsible") or "", r.get("schedule_name") or "", r.get("short_text") or "",
                    r.get("mis_format") or "", r.get("mapping_name") or ""] + vals)
    return _build_cache_xml(field_names, _BS_SHARED_FIELDS, recs, cache_id, BS_SHEET,
                            header_row=BS_HEADER_ROW)


def _build_cache_xml(field_names: list[str], shared_field_idxs: tuple, recs: list[list], cache_id: int,
                     source_sheet: str, header_row: int = CMPL_HEADER_ROW):
    """shared_field_idxs: fields needing an enumerable shared-items list because they're used as
    a ROW or PAGE field by at least one pivot. ANY field whose own values are all TEXT is ALSO
    forced into the shared set regardless of this argument -- a non-shared cacheField is only
    valid for a NUMERIC summary (<sharedItems minValue=".." maxValue="..">), and a text value
    there is not a valid float; found live, 2026-11-03 (BS cache's own Short Text/Responsible/
    Schedule/Mapping name columns -- never a row/page field, so not in shared_field_idxs, but
    still TEXT): openpyxl's own strict schema validation caught this (`expected <class 'float'>`,
    minValue='Equity'), a check real Excel's own lenient reader apparently also failed on, since
    an earlier version of this bug made Excel refuse to open the file outright."""
    text_field_idxs = {fi for fi in range(len(field_names))
                       if recs and all(isinstance(rec[fi], str) for rec in recs)}
    shared_field_idxs = set(shared_field_idxs) | text_field_idxs
    shared = {}
    for fi in shared_field_idxs:
        seen = []
        for rec in recs:
            if rec[fi] not in seen:
                seen.append(rec[fi])
        shared[fi] = seen

    cache_fields = []
    for fi, name in enumerate(field_names):
        if fi in shared:
            vals = shared[fi]
            all_numeric = all(not isinstance(v, str) for v in vals)
            items = "".join(
                (f"<s v={_q(str(v))}/>" if isinstance(v, str) else f'<n v="{v}"/>')
                for v in vals
            )
            # A shared-items list of NUMBERS needs the <sharedItems> element's own type-declaring
            # attributes (containsString/containsNumber/minValue/maxValue) -- found live,
            # 2026-11-03: omitting them (while still emitting <n> children) made real Excel
            # refuse to even OPEN the file (isolated via a single-pivot, numeric-row-field
            # bisection candidate), a failure mode openpyxl never notices since it does not
            # validate cacheField/sharedItems type consistency.
            if all_numeric and vals:
                is_int = all(float(v) == int(v) for v in vals)
                attrs = (f' containsSemiMixedTypes="0" containsString="0" containsNumber="1"'
                         + (' containsInteger="1"' if is_int else '') + f' minValue="{min(vals)}" maxValue="{max(vals)}"')
            else:
                attrs = ""
            cache_fields.append(f'<cacheField name={_q(name)} numFmtId="0"><sharedItems{attrs} count="{len(vals)}">{items}</sharedItems></cacheField>')
        else:
            vals = [rec[fi] for rec in recs] or [0]
            mn, mx = min(vals), max(vals)
            cache_fields.append(f'<cacheField name={_q(name)} numFmtId="0"><sharedItems containsSemiMixedTypes="0" containsString="0" containsNumber="1" minValue="{mn}" maxValue="{mx}"/></cacheField>')

    refreshed = (datetime.datetime.now() - datetime.datetime(1899, 12, 30)).total_seconds() / 86400.0 + 0.001
    # Exact source extent: header row + one row per record (see CMPL_HEADER_ROW's note above).
    last_row = header_row + len(recs)
    definition = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<pivotCacheDefinition xmlns="{NS}" xmlns:r="{RNS}" r:id="rId1" refreshedBy="mis-wf6a" '
        f'refreshedDate="{refreshed}" createdVersion="6" refreshedVersion="6" minRefreshableVersion="3" '
        f'recordCount="{len(recs)}" refreshOnLoad="0">'
        # refreshOnLoad="0" (not "1"): the records this cache carries are ALREADY the correct,
        # SQL-sourced truth (same discipline as every other formula/value in this project) --
        # Excel does not need to re-read them from the worksheet source range. Found live,
        # 2026-11-03: with 6 caches all set refreshOnLoad="1", a full recalculation
        # (CalculateFullRebuild) crashed real Excel outright even after every other pivot defect
        # this phase found was fixed (row-item compression, cell-range overlap, numeric-
        # sharedItems typing, dataField consistency, and switching to one cache per pivot) --
        # isolated to this ONE remaining variable once the others were exhausted.
        f'<cacheSource type="worksheet"><worksheetSource ref="A{header_row}:{_col_letter(len(field_names) - 1)}{last_row}" sheet={_q(source_sheet)}/></cacheSource>'
        f'<cacheFields count="{len(field_names)}">{"".join(cache_fields)}</cacheFields></pivotCacheDefinition>'
    ).encode("utf-8")

    body = []
    for rec in recs:
        cells = []
        for fi, v in enumerate(rec):
            if fi in shared:
                cells.append(f'<x v="{shared[fi].index(v)}"/>')
            else:
                cells.append(f'<n v="{v}"/>')
        body.append("<r>" + "".join(cells) + "</r>")
    records = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<pivotCacheRecords xmlns="{NS}" xmlns:r="{RNS}" count="{len(recs)}">' + "".join(body) + "</pivotCacheRecords>"
    ).encode("utf-8")
    return {"definition": definition, "records": records, "field_names": field_names, "shared": shared, "recs": recs, "cache_id": cache_id}


def _sorted_positions(vals):
    order = sorted(range(len(vals)), key=lambda i: str(vals[i]).lower())
    return order, {sidx: p for p, sidx in enumerate(order)}


def _count_row_leaves(cache, row_field_idxs: list[int]) -> int:
    """How many distinct row-hierarchy leaves this pivot will actually have against real data --
    needed to lay pivots out WITHOUT overlapping (found live, 2026-11-02: the real dataset has 41
    distinct Main-grouping x Grouping combinations, not the handful the original Trial
    workbook's own fixed cell ranges (A4:F19 etc.) were sized for -- using those exact anchors
    verbatim made pivot 1's own range extend down into pivot 5's anchor row, two pivot tables
    claiming the same cells, which real Excel did not just reject but CRASHED on opening (`The
    RPC server is unavailable` -- openpyxl never notices this at all, since it does not validate
    pivot location overlap). Anchors are now computed dynamically from this count instead of
    copied from the original workbook's own, differently-sized, specimen data)."""
    shared = cache["shared"]
    leaves = {tuple(shared[fi].index(rec[fi]) for fi in row_field_idxs) for rec in cache["recs"]}
    return len(leaves)


def _item_visible(value, allowed) -> bool:
    """Whitespace-tolerant membership for a row-field item filter. Customer feedback 2026-11-19: the Mapping pivot
    `PT_Mapping3` (N2) filter was written with the REFERENCE workbook's literals (`Non Operational Income `, `Finance `,
    trailing space included) but the facts carry the stripped spellings, so an exact match hid Finance and Non Operational
    Income altogether (the pivot showed Depreciation only, the reference shows all four). The pivot's own ITEM text is
    always taken from the facts; only the filter comparison ignores leading/trailing blanks."""
    return str(value).strip() in {str(a).strip() for a in allowed}


def _rec_ok(cache, rec, visible: dict, page_sel: dict) -> bool:
    """True when a cache record passes the pivot's filters: `visible` {field: allowed values} (row-field item filter) and
    `page_sel` {field: the one selected value} (page-field selection)."""
    for fi, vals in visible.items():
        if not _item_visible(rec[fi], vals):
            return False
    for fi, v in page_sel.items():
        if rec[fi] != v:
            return False
    return True


def _pivot_table_xml(cache, name: str, row_field_idxs: list[int], page_field_idxs: list[int],
                     data_field_idxs: list[int], anchor_row0: int, anchor_col0: int,
                     data_label_prefix: str = "Sum of", global_data_field_idxs: set[int] | None = None,
                     visible: dict | None = None, page_sel: dict | None = None):
    """Builds ONE pivotTable definition against an already-built cache. row_field_idxs: field
    indices for the row axis (outer-to-inner). page_field_idxs: field indices filtered via a page
    field (shown as a report filter, not expanded into rows). data_field_idxs: field indices
    aggregated as SUM value fields IN THIS PIVOT's OWN Values area.

    global_data_field_idxs: the UNION of data-field indices across EVERY pivot sharing this same
    cache (defaults to data_field_idxs when only one pivot uses the cache). Found live,
    2026-11-03: `<pivotField dataField="1">` is a FIELD-level capability flag in the shared cache
    model, not a per-pivot "is this field currently in MY Values area" flag -- two sibling
    pivotTables on the SAME cache that declared DIFFERENT `dataField="1"` sets for the same field
    indices (because each only flagged ITS OWN subset) made real Excel crash outright during full
    recalculation (`The RPC server is unavailable`), isolated via a two-pivot, same-cache
    bisection candidate after a single pivot alone, and two pivots with IDENTICAL field roles,
    both proved crash-free -- the one remaining variable was differing dataField flag sets."""
    if global_data_field_idxs is None:
        global_data_field_idxs = set(data_field_idxs)
    field_names, shared = cache["field_names"], cache["shared"]
    visible, page_sel = visible or {}, page_sel or {}
    recs = [r for r in cache["recs"] if _rec_ok(cache, r, visible, page_sel)]

    def positions_for(fi):
        return _sorted_positions(shared[fi])

    # Build the row-hierarchy leaf set (unique combinations of the row fields, in sorted order).
    row_orders = [positions_for(fi) for fi in row_field_idxs]
    leaves = sorted({tuple(row_orders[k][1][shared[row_field_idxs[k]].index(rec[row_field_idxs[k]])] for k in range(len(row_field_idxs))) for rec in recs})

    # Row-item compression: `r="N"` means "reuse the first N OUTER levels from the row directly
    # above, show only the remaining (changed-onward) <x> values" -- an OOXML multi-level-
    # hierarchy mechanism. N must be the length of the common PREFIX between this leaf's outer
    # levels (leaf[:-1]) and the previous leaf's outer levels, computed from the START, never a
    # blanket "outer differs y/n" boolean -- for a SINGLE row field (leaf[:-1] always `()`), the
    # common prefix is always length 0, so `r` is correctly always 0 (full value shown every row,
    # never compressed) -- a prior version of this function always emitted `r="1"` whenever
    # `leaf[:-1] != prev[:-1]` was False, which is trivially ALWAYS false when there is only one
    # row field (two empty tuples are always equal), producing an `r="1"` with no outer level to
    # actually reuse -- invalid OOXML that real Microsoft Excel refused to even OPEN (caught by
    # this phase's own first real-Excel-COM round, not by openpyxl, which never validates this).
    row_items = []
    prev = None
    for leaf in leaves:
        r = 0
        if prev is not None:
            for a, b in zip(leaf[:-1], prev[:-1]):
                if a != b:
                    break
                r += 1
        shown = leaf[r:]
        if r == 0:
            row_items.append("<i>" + "".join(f'<x v="{v}"/>' for v in shown) + "</i>")
        else:
            row_items.append(f'<i r="{r}">' + "".join(f'<x v="{v}"/>' for v in shown) + "</i>")
        prev = leaf
    row_items.append('<i t="grand"><x/></i>')

    def pivot_field_xml(fi):
        if fi in row_field_idxs:
            order, _ = positions_for(fi)
            # defaultSubtotal="0" and NO trailing `<item t="default"/>` -- the customer's own
            # Mapping pivots are authored this way (reference `Mapping ` pivotTable3/4/5/6: the
            # `Main grouping` row field carries defaultSubtotal="0"), and it is REQUIRED here, not
            # cosmetic: with default subtotals on, the first real Refresh makes Excel insert one
            # subtotal row per Main grouping, the pivot grows past this module's 2-row stacking
            # gap, overlaps the pivot below it, and Excel (alerts suppressed) collapses it to a
            # single cell. Reproduced and fixed against real Excel COM, 2026-11-18, defect M-1 in
            # docs/migration/customer-mis-feedback-reconciliation.md.
            vis = visible.get(fi)
            items = "".join((f'<item h="1" x="{i}"/>' if (vis is not None and not _item_visible(shared[fi][i], vis)) else f'<item x="{i}"/>')
                            for i in order)
            return (f'<pivotField axis="axisRow" compact="0" outline="0" showAll="0" defaultSubtotal="0">'
                    f'<items count="{len(order)}">{items}</items></pivotField>')
        if fi in page_field_idxs and fi in visible and fi not in page_sel:
            # Page field filtered to a SET of items (the reference's `Main grouping = Non Operational Income + Sales`, or a
            # single item such as Cogs): every item listed, the others hidden; no item= on the <pageField>.
            order, _ = positions_for(fi)
            vis = visible[fi]
            items = "".join((f'<item h="1" x="{i}"/>' if not _item_visible(shared[fi][i], vis) else f'<item x="{i}"/>') for i in order)
            return (f'<pivotField axis="axisPage" compact="0" outline="0" multipleItemSelectionAllowed="1" showAll="0" '
                    f'defaultSubtotal="0"><items count="{len(order)}">{items}</items></pivotField>')
        if fi in page_field_idxs:
            # A page field with ONE item selected (the reference's `Main grouping = Expenses`): every item listed, the
            # selection carried by <pageField item="position">.
            order, _ = positions_for(fi)
            items = "".join(f'<item x="{i}"/>' for i in order)
            return (f'<pivotField axis="axisPage" compact="0" outline="0" showAll="0" defaultSubtotal="0">'
                    f'<items count="{len(order)}">{items}</items></pivotField>')
        if fi in page_field_idxs:
            # No <items> listing, showAll="1" (no filter applied, "(All)" selected) -- the
            # minimal, known-valid shape for an UNFILTERED page/report-filter field. An earlier
            # version listed every item explicitly (the same shape a ROW field needs) with
            # showAll="0" -- real Microsoft Excel did not reject this gracefully, it CRASHED
            # outright while opening the file (`The RPC server is unavailable`), isolated by this
            # phase's own bisection (a pivot4-only, single-page-field candidate reproduced the
            # identical crash) -- openpyxl never notices, since it does not validate pivotField
            # item/showAll consistency against how a page field is actually meant to be shaped.
            return '<pivotField axis="axisPage" compact="0" outline="0" showAll="1"/>'
        if fi in global_data_field_idxs:
            return '<pivotField dataField="1" compact="0" outline="0" showAll="0"/>'
        return '<pivotField compact="0" outline="0" showAll="0"/>'

    data_field_defs = "".join(
        f'<dataField name={_q(f"{data_label_prefix} " + field_names[fi])} fld="{fi}" baseField="0" baseItem="0"/>'
        for fi in data_field_idxs
    )
    multi_df = len(data_field_idxs) > 1
    n_rows_total = (2 if multi_df else 1) + len(leaves) + 1   # ["Values" caption] + header row + leaves + grand total
    last_row = anchor_row0 + n_rows_total
    # -1: row-label columns (len(row_field_idxs)) + data columns (len(data_field_idxs)) gives the
    # TOTAL column COUNT; the last 0-indexed column is one less than that count.
    last_col = anchor_col0 + len(row_field_idxs) + len(data_field_idxs) - 1
    page_block = ""
    if page_field_idxs:
        def _pf(fi):
            if fi in page_sel:
                pos = positions_for(fi)[1][shared[fi].index(page_sel[fi])]
                return f'<pageField fld="{fi}" item="{pos}" hier="-1"/>'
            return f'<pageField fld="{fi}" hier="-1"/>'
        page_block = f'<pageFields count="{len(page_field_idxs)}">' + "".join(_pf(fi) for fi in page_field_idxs) + '</pageFields>'
    style = '<pivotTableStyleInfo name="PivotStyleLight16" showRowHeaders="1" showColHeaders="1" showRowStripes="0" showColStripes="0" showLastColumn="1"/>'
    first_data_col = len(row_field_idxs) if row_field_idxs else 1
    # A pivot with ONE data field has no "Values" column field: the standard form (what Excel
    # itself writes, and what the customer's reference pivots use) is firstHeaderRow == firstDataRow,
    # no <colFields>, and a single empty <i/> column item. Authoring the multi-data-field form
    # (colFields x="-2" + firstDataRow="2") for a one-data-field pivot is what made
    # PivotTable.RefreshTable() crash Excel outright (RPC failure) for pivots 2-6 -- the "root cause
    # NOT isolated" item this module's own docstring carried; isolated 2026-11-18 (defect M-2).
    single_df = len(data_field_idxs) == 1
    if single_df:
        first_data_row = 1
        col_fields_xml = ""
        col_items_xml = '<colItems count="1"><i/></colItems>'
    else:
        first_data_row = 2
        col_fields_xml = '<colFields count="1"><field x="-2"/></colFields>'
        col_items_xml = f'<colItems count="{len(data_field_idxs)}">' + "".join(
            (f'<i><x/></i>' if k == 0 else f'<i i="{k}"><x v="{k}"/></i>') for k in range(len(data_field_idxs))) + '</colItems>'
    xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<pivotTableDefinition xmlns="{NS}" name={_q(name)} cacheId="{cache["cache_id"]}" applyNumberFormats="0" '
        f'applyBorderFormats="0" applyFontFormats="0" applyPatternFormats="0" applyAlignmentFormats="0" '
        f'applyWidthHeightFormats="1" dataCaption="Values" updatedVersion="6" minRefreshableVersion="3" '
        f'useAutoFormatting="1" itemPrintTitles="1" createdVersion="6" indent="0" compact="0" '
        f'compactData="0" gridDropZones="1" multipleFieldFilters="0">'
        f'<location ref="{_col_letter(anchor_col0)}{anchor_row0 + 1}:{_col_letter(last_col)}{last_row}" '
        f'firstHeaderRow="1" firstDataRow="{first_data_row}" firstDataCol="{first_data_col}"'
        + (f' rowPageCount="{len(page_field_idxs)}" colPageCount="1"' if page_field_idxs else '') + '/>'
        f'<pivotFields count="{len(field_names)}">' + "".join(pivot_field_xml(i) for i in range(len(field_names))) + '</pivotFields>'
        f'<rowFields count="{len(row_field_idxs)}">' + "".join(f'<field x="{fi}"/>' for fi in row_field_idxs) + '</rowFields>'
        f'<rowItems count="{len(row_items)}">' + "".join(row_items) + '</rowItems>'
        + col_fields_xml + col_items_xml
        + page_block +
        f'<dataFields count="{len(data_field_idxs)}">{data_field_defs}</dataFields>' + style +
        '</pivotTableDefinition>'
    ).encode("utf-8")
    return xml


def _pivot_display_cells(cache, row_field_idxs: list[int], data_field_idxs: list[int], anchor_row0: int,
                         anchor_col0: int, page_field_idxs=None, visible=None, page_sel=None,
                         data_label_prefix: str = "Sum of") -> list:
    """The pivot's own DISPLAY grid as plain cells -- [(row1, col0, kind, value)] with kind 's' (text) or 'n' (number) --
    the same aggregation Excel's engine performs on a refresh, computed in Python from the SAME records fed into the cache.
    Why this is necessary: refreshOnLoad="0" and an explicit RefreshTable() crashed real Excel for some pivots, so nothing
    else ever writes the grid. The pivotTable/pivotCache definitions stay genuine, refreshable native objects.

    Customer layout (2026-11-18 #9): honours the pivot's filters (`visible` = allowed row-field items, `page_sel` = the
    selected page-field item), writes the page-field cells two rows above the table (field name | selection or (All)),
    and for a multi-data-field pivot the 'Values' caption row above the header row. The caller merges these into the
    sheet (several pivots share rows, and the Reclass cell lives on one of them)."""
    visible, page_sel, page_field_idxs = visible or {}, page_sel or {}, page_field_idxs or []
    field_names, shared = cache["field_names"], cache["shared"]
    recs = [r for r in cache["recs"] if _rec_ok(cache, r, visible, page_sel)]
    cells = []

    def positions_for(fi):
        return _sorted_positions(shared[fi])

    row_orders = [positions_for(fi) for fi in row_field_idxs]
    groups: dict = {}
    for rec in recs:
        key = tuple(row_orders[k][1][shared[row_field_idxs[k]].index(rec[row_field_idxs[k]])]
                    for k in range(len(row_field_idxs)))
        groups.setdefault(key, []).append(rec)
    leaves = sorted(groups.keys())

    def label_for(key):
        return [shared[row_field_idxs[k]][row_orders[k][0][key[k]]] for k in range(len(row_field_idxs))]

    n_rf = len(row_field_idxs)
    multi = len(data_field_idxs) > 1
    first_row1 = anchor_row0 + 1                       # first row of the pivot's location (1-indexed)
    for pi, fi in enumerate(page_field_idxs):          # page fields sit above the table, one row each, ending two rows up
        r1 = first_row1 - 2 - (len(page_field_idxs) - 1 - pi)
        cells.append((r1, anchor_col0, "s", field_names[fi]))
        if fi in page_sel:
            shown = str(page_sel[fi])
        elif fi in visible:
            present = [v for v in shared[fi] if _item_visible(v, visible[fi])]
            shown = str(present[0]) if len(present) == 1 else "(Multiple Items)"
        else:
            shown = "(All)"
        cells.append((r1, anchor_col0 + 1, "s", shown))
    if multi:
        cells.append((first_row1, anchor_col0 + n_rf, "s", "Values"))
        header_row1 = first_row1 + 1
    else:
        header_row1 = first_row1
    cells.append((header_row1, anchor_col0, "s", "Row Labels" if n_rf == 1 else field_names[row_field_idxs[0]]))
    for ci in range(1, n_rf):
        cells.append((header_row1, anchor_col0 + ci, "s", field_names[row_field_idxs[ci]]))
    for di, fi in enumerate(data_field_idxs):
        cells.append((header_row1, anchor_col0 + n_rf + di, "s", f"{data_label_prefix} {field_names[fi]}"))

    totals = [0.0] * len(data_field_idxs)
    for li, key in enumerate(leaves):
        row1 = header_row1 + 1 + li
        for ci, lbl in enumerate(label_for(key)):
            cells.append((row1, anchor_col0 + ci, "s", str(lbl) if str(lbl) != "" else "(blank)"))
        for di, fi in enumerate(data_field_idxs):
            tot = sum(float(r[fi]) for r in groups[key])
            totals[di] += tot
            cells.append((row1, anchor_col0 + n_rf + di, "n", round(tot, 6)))
    grand1 = header_row1 + len(leaves) + 1
    cells.append((grand1, anchor_col0, "s", "Grand Total"))
    for di in range(len(data_field_idxs)):
        cells.append((grand1, anchor_col0 + n_rf + di, "n", round(totals[di], 6)))
    return cells


def _merge_cells_into_sheet(sheet_xml: str, cells: list) -> str:
    """Merge [(row1, col0, kind, value)] into a worksheet's <sheetData>, keeping every cell already there. A cell that
    already exists (a styled blank, the Reclass value) keeps its style and takes the new content only when it was empty;
    rows and cells are re-emitted in ascending order, as Excel requires."""
    m = re.search(r"<sheetData\s*/>|<sheetData>(.*?)</sheetData>", sheet_xml, re.S)
    body = (m.group(1) or "") if m else ""
    rows: dict = {}
    for rm in re.finditer(r'<row ([^>]*?)(?:/>|>(.*?)</row>)', body, re.S):
        attrs, inner = rm.group(1), rm.group(2) or ""
        rn = int(re.search(r'\br="(\d+)"', attrs).group(1))
        attrs = re.sub(r'\s*spans="[^"]*"', "", attrs)
        cd = {}
        for cm in re.finditer(r'<c ([^>]*?)(?:/>|>(.*?)</c>)', inner, re.S):
            ref = re.search(r'\br="([A-Z]+)(\d+)"', cm.group(1))
            cd[_col_index(ref.group(1))] = cm.group(0)
        rows[rn] = [attrs, cd]
    for r1, c0, kind, value in cells:
        attrs_cd = rows.setdefault(r1, [f'r="{r1}"', {}])
        cd = attrs_cd[1]
        old = cd.get(c0)
        st = ""
        if old:
            sm = re.search(r'\ss="(\d+)"', old.split(">")[0])
            st = f' s="{sm.group(1)}"' if sm else ""
            if re.search(r"<v>|<is>|<f>", old):       # already holds content (e.g. the Reclass value) -> keep it
                continue
        ref = f"{_col_letter(c0)}{r1}"
        if kind == "n":
            cd[c0] = f'<c r="{ref}"{st}><v>{value}</v></c>'
        else:
            cd[c0] = f'<c r="{ref}"{st} t="inlineStr"><is><t>{escape(str(value))}</t></is></c>'
    out = "".join(f'<row {rows[r][0]}>' + "".join(rows[r][1][c] for c in sorted(rows[r][1])) + "</row>"
                  for r in sorted(rows))
    new = f"<sheetData>{out}</sheetData>"
    return sheet_xml[:m.start()] + new + sheet_xml[m.end():] if m else sheet_xml.replace("</worksheet>", new + "</worksheet>")


def _col_index(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


class PayloadError(ValueError):
    pass


_REQUIRED_KEYS = ("facts", "unit_order", "bs_rows")

# Field indices, shared between `compute_pivots` and `inject_pivots` -- kept as one module-level
# source of truth rather than two independently maintained copies.
_MAIN, _GROUPING = 3, 4
_SGNA, _MFG, _RD, _TBL = 5, 6, 7, 8
_BS_MIS_FORMAT = 5
_BS_GL, _BS_SHORT_TEXT = 1, 4
_BS_BALANCE = 7   # first month column; the current month's column is 7 + k (see compute_pivots)

PT_MAPPING6_BS_PIVOT_NAME = "PT_Mapping6"


_MAIN_EXPENSES = ("Expenses",)
_MAIN_COGS_SALES = ("Cogs", "Sales")
_MAIN_OTHER = ("Non Operational Income ", "Finance ", "Tax", "Depreciation")

# Customer layout (feedback 2026-11-18 #9: "why are the top 32 rows empty, why are we not following the attached format"):
# the SIX pivots sit where the customer's own Mapping sheet puts them, side by side from row 2, with the same filters --
#   PT_Mapping1 A4   Main grouping = Expenses only, Grouping rows, SGNA / Manufacturing / R & D / TBL
#   PT_Mapping2 H2   Main grouping = Cogs + Sales, Grouping rows, TBL
#   PT_Mapping3 N2   Main grouping = Non Operational Income / Finance / Tax / Depreciation, Grouping rows, TBL
#   PT_Mapping4 R4   Main grouping rows (all), page field Grouping (All), TBL
#   PT_Mapping5 A37  page field Main grouping = Expenses, Grouping rows, TBL
#   PT_Mapping6 A62  BS: MIS format rows, page fields G/L acct + Short Text (All), the current month's balance
# (name, source, rows, pages, data, (row1 of the location's first row, col0), visible {field: values}, page_sel {field: value})
def _pivot_specs(bs_balance_idx: int = 7):
    return [
        ("PT_Mapping1", "cmpl", [_MAIN, _GROUPING], [], [_SGNA, _MFG, _RD, _TBL], (4, 0), {_MAIN: _MAIN_EXPENSES}, {}),
        ("PT_Mapping2", "cmpl", [_MAIN, _GROUPING], [], [_TBL], (2, 7), {_MAIN: _MAIN_COGS_SALES}, {}),
        ("PT_Mapping3", "cmpl", [_MAIN, _GROUPING], [], [_TBL], (2, 13), {_MAIN: _MAIN_OTHER}, {}),
        ("PT_Mapping4", "cmpl", [_MAIN], [_GROUPING], [_TBL], (4, 17), {}, {}),
        ("PT_Mapping5", "cmpl", [_GROUPING], [_MAIN], [_TBL], (37, 0), {}, {_MAIN: "Expenses"}),
        ("PT_Mapping6", "bs", [_BS_MIS_FORMAT], [_BS_GL, _BS_SHORT_TEXT], [bs_balance_idx], (62, 0), {}, {}),
    ]


# ---------------------------------------------------------------------------------------------------------------------
# GETPIVOTDATA sources for `PL INR `!AT (customer feedback 2026-11-19 #2/#6)
# ---------------------------------------------------------------------------------------------------------------------
# The customer's own PL INR takes every YTD Actual from the `Mapping ` sheet's pivots, e.g.
#   AT7 = -GETPIVOTDATA("TBL ",'Mapping '!$H$2,"Main grouping ","Sales","Grouping ","Exports")/100000-AT8-AT9
# not from GL-wise SUMIFs over `Current month PL`. These helpers build exactly that, from THIS build's pivot layout
# (`_pivot_specs`, the single source of truth for anchors, filters and data fields), so the formula can never point at a
# pivot cell range that is not there. Amounts need no /100000: this workbook's `Current month PL` (and so every pivot) is
# already in INR lakh (the customer's reference holds whole INR there).
_FUNC_FIELD = {"TBL": _TBL, "SGNA": _SGNA, "MANUFACTURING": _MFG, "RD": _RD}


def _abs_addr(row1: int, col0: int) -> str:
    return f"'{MAPPING_SHEET}'!${_col_letter(col0)}${row1}"


def _gpd_q(s) -> str:
    return '"' + str(s).replace('"', '""') + '"'


def getpivotdata_terms(function: str, pairs, all_pairs):
    """Terms (formula text without a leading '=') whose sum is the `function` column total of the (Main grouping, Grouping)
    `pairs`, read from the Mapping pivots; None when some pair is not held by any pivot (the caller then keeps its GL-wise
    SUMIF for that component and records the fallback -- never a silent zero).
      * pairs == every pair under a Main grouping, function TBL      -> one term on PT_Mapping4 (rows = Main grouping)
      * pairs == every pair a (Main, Grouping) pivot shows           -> that pivot's grand total
      * otherwise                                                    -> one term per pair on the pivot that holds it."""
    pairs = {(str(m), str(g)) for m, g in pairs}
    all_pairs = {(str(m), str(g)) for m, g in all_pairs}
    if not pairs:
        return []
    fi_fn = _FUNC_FIELD[function]
    specs = [sp for sp in _pivot_specs() if sp[1] == "cmpl"]
    fname = lambda fi: _CMPL_FIELDS[fi]
    # 1) grand total of a two-row-field pivot
    for name, _src, rows, _pg, data, (row1, col0), vis, _ps in specs:
        if rows == [_MAIN, _GROUPING] and fi_fn in data and _MAIN in vis:
            held = {pr for pr in all_pairs if _item_visible(pr[0], vis[_MAIN])}
            if len(held) > 1 and held == pairs:
                return [f'GETPIVOTDATA({_gpd_q(fname(fi_fn))},{_abs_addr(row1, col0)})']
    terms, left = [], set(pairs)
    # 2) whole Main grouping on the single-row-field pivot (TBL only)
    p4 = next((sp for sp in specs if sp[2] == [_MAIN] and _TBL in sp[4]), None)
    if p4 is not None and fi_fn == _TBL:
        for main in sorted({m for m, _ in pairs}):
            all_g = {pr for pr in all_pairs if pr[0] == main}
            if len(all_g) > 1 and all_g <= pairs:
                terms.append(f'GETPIVOTDATA({_gpd_q(fname(_TBL))},{_abs_addr(p4[5][0], p4[5][1])},'
                             f'{_gpd_q(fname(_MAIN))},{_gpd_q(main)})')
                left -= all_g
    # 3) one term per remaining pair
    for main, grp in sorted(left):
        hit = next((sp for sp in specs if sp[2] == [_MAIN, _GROUPING] and fi_fn in sp[4] and _MAIN in sp[6]
                    and _item_visible(main, sp[6][_MAIN])), None)
        if hit is None:
            return None
        terms.append(f'GETPIVOTDATA({_gpd_q(fname(fi_fn))},{_abs_addr(hit[5][0], hit[5][1])},'
                     f'{_gpd_q(fname(_MAIN))},{_gpd_q(main)},{_gpd_q(fname(_GROUPING))},{_gpd_q(grp)})')
    return terms


def other_main_sumif_term(grouping_label: str) -> str:
    """SUMIF the PT_Mapping3 'Other' pivot's Grouping column (Non Operational Income / Finance / Tax /
    Depreciation) for `grouping_label`'s TBL total -- for a PL INR DETAIL component whose classification has ZERO
    matching facts this period (e.g. no Tax GL posted yet), so `getpivotdata_terms` has no (Main, Grouping) pair to
    anchor a GETPIVOTDATA on. A GETPIVOTDATA call to a pivot ITEM that is not there this period raises #REF! on real
    Excel recalculation, but the client's own reference workbook's equivalent cell (e.g. PL INR AT76, Tax) is a plain
    SUMIF over this pivot's own Grouping/Total columns instead -- safe with no match (SUMIF returns 0, never an
    error) and still a genuinely live, traceable formula, never a pasted number (client feedback 2026-11-24 item 6).
    Full-column ranges: O/P (PT_Mapping3's own two columns, anchor-derived, never shared with another pivot) are
    used instead of a row-bounded range so the formula stays correct however many Grouping rows this period's pivot
    happens to hold."""
    spec = next(sp for sp in _pivot_specs() if sp[0] == "PT_Mapping3")
    row1, col0 = spec[5]
    g_col, t_col = _col_letter(col0 + 1), _col_letter(col0 + 2)

    def rng(c):
        return f"'{MAPPING_SHEET}'!${c}${row1 + 1}:${c}$1048576"

    return f"SUMIF({rng(g_col)},{_gpd_q(grouping_label)},{rng(t_col)})"


def compute_pivots(payload: dict, cache_id_start: int = 1) -> list[dict]:
    """Pure computation of all 6 pivots' caches + anchors at the customer's own positions (see _pivot_specs). Returns
    [{"cache","name","row","page","data","anchor": (row0, col0),"height","visible","page_sel"}] -- row0 is the 0-indexed
    first row of the pivot's location."""
    if not isinstance(payload, dict):
        raise PayloadError("payload must be a JSON object")
    missing = [k for k in _REQUIRED_KEYS if k not in payload]
    if missing:
        raise PayloadError(f"payload missing required key(s): {missing}")

    monthly = payload.get("bs_monthly")
    months, _kc = _bs_month_cols(monthly)
    bs_balance_idx = 7 + len(months) - 1
    pivots = []
    for cache_idx, (name, source, row_fi, page_fi, data_fi, (row1, col0), vis_names, page_names) in enumerate(
            _pivot_specs(bs_balance_idx), start=cache_id_start):
        cache = (_build_cmpl_cache(payload["facts"], payload["unit_order"], cache_id=cache_idx) if source == "cmpl"
                else _build_bs_cache(payload["bs_rows"], cache_id=cache_idx, monthly=monthly))
        visible = {fi: set(v) for fi, v in vis_names.items()}
        page_sel = {fi: v for fi, v in page_names.items() if v in cache["shared"].get(fi, [])}   # a selection absent from the data falls back to (All)
        recs = [r for r in cache["recs"] if _rec_ok(cache, r, visible, page_sel)]
        shared = cache["shared"]
        n_leaves = len({tuple(shared[fi].index(rec[fi]) for fi in row_fi) for rec in recs})
        height = (2 if len(data_fi) > 1 else 1) + n_leaves + 1
        pivots.append({"cache": cache, "name": name, "row": row_fi, "page": page_fi, "data": data_fi,
                       "anchor": (row1 - 1, col0), "height": height, "visible": visible, "page_sel": page_sel})
    return pivots


def pt_mapping6_range(payload: dict, cache_id_start: int = 1) -> str:
    """The BS pivot's (`PT_Mapping6`) own A1-notation range for THIS build, e.g. `A63:B81` --
    matches the reference workbook's own `'Mapping '!$A$63:$B$81` VLOOKUP target shape (Row
    Labels / Sum of <period> header row, one row per MIS-format line, a Grand Total row), just at
    whatever anchor this build's dynamic layout actually placed it (never the reference's own
    fixed address, which this project's pivots deliberately do not reuse -- see `inject_pivots`'
    own docstring for why). Used by `mis_wf5_bs_pl_format.py` to build a live, formula-traced
    cross-sheet lookup into the Mapping sheet's own BS pivot rather than re-deriving the same
    figures independently."""
    pivots = compute_pivots(payload, cache_id_start=cache_id_start)
    p6 = next(p for p in pivots if p["name"] == PT_MAPPING6_BS_PIVOT_NAME)
    row0, col0 = p6["anchor"]
    last_row0 = row0 + p6["height"] - 1
    # +1 spare row: after a real refresh Excel shows the blank MIS-format group as its own "(blank)" row, one row longer than
    # the pre-seeded grid; the VLOOKUP range must cover the refreshed pivot too.
    return f"{_col_letter(col0)}{row0 + 1}:{_col_letter(col0 + 1)}{last_row0 + 2}"


def inject_pivots(xlsx_bytes: bytes, payload: dict, cache_id_start: int = 1, pivots: list | None = None,
                  sheet: str | None = None) -> bytes:
    """payload: {facts (same shape as mis_wf4_workbook's Current month PL facts, with main_grouping/
    grouping keys instead of op_main/op_mapping), unit_order, bs_rows (same shape as
    mis_wf6a_pl_bs's bs_rows, with expected_balance attached)}. Injects 6 pivotTables (6
    independent caches) onto the ALREADY-EXISTING `Mapping ` sheet (written by
    `_write_mapping_base`) -- a different surgery than mis_wf4_workbook.inject_mapping_pivot,
    which creates a BRAND NEW sheet because its own pivot's host sheet does not otherwise exist;
    here the sheet already holds `B29`.

    cache_id_start: the first `cacheId` number to use (default 1). MUST be set above the highest
    `cacheId` any EARLIER pivot-injection step already used on this same workbook (e.g.
    mis_wf5_workbook.inject_plant_pivot hardcodes `cacheId="1"`) -- found live, 2026-11-03, in
    the final-workbook merge: calling this with the default after WF-5's own pivot injection
    collided on `cacheId="1"`, and openpyxl's own loader raised `KeyError` trying to resolve a
    pivotTable's cacheId against a cache that a DIFFERENT pivotTable's identical ID had
    overwritten. This function also now MERGES into an existing `<pivotCaches>` element if the
    workbook already has one (from an earlier injection step) rather than inserting a SECOND
    `<pivotCaches>` element -- `<workbook>` permits exactly one."""
    # Field structure (row/page/data fields) is the COM-confirmed, evidenced part (module
    # docstring table) -- ANCHORS are computed dynamically below, not copied from the original
    # Trial workbook's own fixed cell ranges (A4:F19 etc.), which were sized for THAT specimen's
    # own leaf counts, not this real dataset's (41 distinct Main-grouping x Grouping
    # combinations, vs whatever the original had room for in rows 4-19). All 6 pivots are
    # stacked vertically in column A, each starting 2 rows below the previous one's actual last
    # row -- the only layout guaranteed never to overlap regardless of real data volume. The
    # stack starts at row 32 (2 clear rows below `B29`) so the manual-input cell is never inside
    # any pivot's own claimed range.
    #
    # Page/filter fields DROPPED from pivots 4/5/6 (owner-approved functional simplification,
    # 2026-11-02/03): the evidenced field structure gives pivots 4/5/6 a page field in its
    # default, unfiltered "(All)" state -- which never changes the DISPLAYED numbers (a page
    # field only narrows the dataset when an actual filter selection is applied; "(All)" is a
    # no-op). Row fields, data fields, source ranges and aggregation (the parts that determine
    # what is actually displayed) are UNCHANGED and verified correct below -- only the inert
    # filter capability is omitted, disclosed here and in
    # docs/migration/phase-9-wf6a-final-workbook-generation.md as a known limitation.
    #
    # ONE INDEPENDENT PIVOT CACHE PER PIVOT TABLE (not 2 shared caches for 6 pivots), decided
    # 2026-11-03: multiple pivotTableDefinitions with DIFFERING field roles sharing ONE cache
    # repeatedly crashed real Excel during full recalculation across several real, distinct
    # defects this phase found and fixed one at a time (an invalid row-item compression
    # attribute, a cell-range overlap, a missing numeric-sharedItems type declaration, and an
    # inconsistent per-pivot `dataField` capability flag) -- after fixing all four, a 5-pivot
    # shared-cache combination STILL failed to even open, with no further bisectable defect
    # found. A genuine native PivotTable does not require sharing a cache with its siblings --
    # nothing in the OOXML spec mandates it, and every SINGLE-pivot-per-cache candidate this
    # phase built (pivot1 alone, the fixed pivot6 alone, two structurally-IDENTICAL pivots
    # sharing one cache) opened and recalculated cleanly. Giving each pivot table its own cache
    # (duplicating the same underlying Current month PL/BS record data 5 times and 1 time
    # respectively) trades a small amount of file size for the ONE architecture this phase has
    # actually proven safe, end to end, avoiding further open-ended OOXML cache-sharing
    # debugging with no reference implementation available to check against. The 6 pivots are
    # still genuine, independently refreshable native PivotTables -- Excel does not require or
    # expect sibling pivots to share a cache merely because they read the same source range.
    pivots = pivots if pivots is not None else compute_pivots(payload, cache_id_start=cache_id_start)

    pivot_xmls = [
        _pivot_table_xml(p["cache"], p["name"], p["row"], p["page"], p["data"], p["anchor"][0], p["anchor"][1],
                         visible=p["visible"], page_sel=p["page_sel"])
        for p in pivots
    ]

    zin = zipfile.ZipFile(io.BytesIO(xlsx_bytes), "r")
    files = {n: zin.read(n) for n in zin.namelist()}
    zin.close()

    wbx = files["xl/workbook.xml"].decode("utf-8")
    rels = files["xl/_rels/workbook.xml.rels"].decode("utf-8")
    sheets = re.findall(r'<sheet [^>]*?name="([^"]*)"[^>]*?r:id="([^"]+)"', wbx)
    relmap = dict(re.findall(r'Id="([^"]+)"[^>]*?Target="([^"]+)"', rels))
    part_of = {}
    for name, rid in sheets:
        tgt = relmap[rid]
        part_of[name] = "xl/" + tgt.lstrip("/").replace("xl/", "")

    mapping_sheet_part = part_of[sheet or MAPPING_SHEET]   # EXISTING part -- found, not created

    # ---- pre-populate each pivot's own DISPLAY grid as plain cells (see
    # _pivot_display_rows_xml's own docstring: refreshOnLoad="0" + a RefreshTable() crash risk on
    # pivots 4/5/6 means nothing else will ever write these cells, so the grid is genuinely blank
    # on open unless written here) ------------------------------------------------------------
    grid_cells = []
    for p in pivots:
        grid_cells += _pivot_display_cells(p["cache"], p["row"], p["data"], p["anchor"][0], p["anchor"][1],
                                           page_field_idxs=p["page"], visible=p["visible"], page_sel=p["page_sel"])
    files[mapping_sheet_part] = _merge_cells_into_sheet(files[mapping_sheet_part].decode("utf-8"), grid_cells).encode("utf-8")

    # ---- one independent pivot cache PER PIVOT (see pivot_specs' own comment above) ------
    ct_adds = []
    rels_adds = []
    pc_entries = []
    for i, p in enumerate(pivots, start=1):
        cache = p["cache"]
        cid = cache["cache_id"]
        files[f"xl/pivotCache/pivotCacheDefinition{cid}.xml"] = cache["definition"]
        files[f"xl/pivotCache/pivotCacheRecords{cid}.xml"] = cache["records"]
        files[f"xl/pivotCache/_rels/pivotCacheDefinition{cid}.xml.rels"] = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{REL}">'
            f'<Relationship Id="rId1" Type="{RNS}/pivotCacheRecords" Target="pivotCacheRecords{cid}.xml"/></Relationships>'
        ).encode("utf-8")
        ct_adds.append(f'<Override PartName="/xl/pivotCache/pivotCacheDefinition{cid}.xml" ContentType="{CT["def"]}"/>')
        ct_adds.append(f'<Override PartName="/xl/pivotCache/pivotCacheRecords{cid}.xml" ContentType="{CT["rec"]}"/>')
        rels_adds.append(f'<Relationship Id="rIdPC{cid}" Type="{RNS}/pivotCacheDefinition" Target="pivotCache/pivotCacheDefinition{cid}.xml"/>')
        pc_entries.append(f'<pivotCache cacheId="{cid}" xmlns:r="{RNS}" r:id="rIdPC{cid}"/>')

    # ---- six pivotTable parts, each wired to the Mapping sheet's OWN _rels ----------------
    # pivotTable FILE numbering must also avoid colliding with any pivotTable part an EARLIER
    # injection step already wrote (e.g. mis_wf5_workbook.inject_plant_pivot's own
    # pivotTable1.xml) -- found live, 2026-11-03, alongside the cacheId collision this
    # function's own cache_id_start parameter fixes; scanned from the zip's actual contents,
    # not assumed, the same pattern mis_wf4_workbook.inject_mapping_pivot already uses for its
    # own new worksheet part numbering.
    existing_pt_nums = [int(m.group(1)) for n in files if (m := re.match(r"xl/pivotTables/pivotTable(\d+)\.xml$", n))]
    pt_start = max(existing_pt_nums, default=0) + 1

    sheet_rel_path = mapping_sheet_part.replace("worksheets/", "worksheets/_rels/") + ".rels"
    existing_sheet_rels = files.get(sheet_rel_path)
    sheet_rel_body = ""
    if existing_sheet_rels:
        sheet_rel_body = existing_sheet_rels.decode("utf-8")
        sheet_rel_body = sheet_rel_body.replace("</Relationships>", "")
    else:
        sheet_rel_body = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{REL}">'

    pt_numbers = []
    for offset, xml in enumerate(pivot_xmls):
        pt_num = pt_start + offset
        pt_numbers.append(pt_num)
        files[f"xl/pivotTables/pivotTable{pt_num}.xml"] = xml
        cache_id = pivots[offset]["cache"]["cache_id"]
        files[f"xl/pivotTables/_rels/pivotTable{pt_num}.xml.rels"] = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{REL}">'
            f'<Relationship Id="rId1" Type="{RNS}/pivotCacheDefinition" Target="../pivotCache/pivotCacheDefinition{cache_id}.xml"/></Relationships>'
        ).encode("utf-8")
        sheet_rel_body += f'<Relationship Id="rIdPT{pt_num}" Type="{RNS}/pivotTable" Target="../pivotTables/pivotTable{pt_num}.xml"/>'
    sheet_rel_body += "</Relationships>"
    files[sheet_rel_path] = sheet_rel_body.encode("utf-8")

    ct = files["[Content_Types].xml"].decode("utf-8")
    add = "".join(ct_adds) + "".join(f'<Override PartName="/xl/pivotTables/pivotTable{n}.xml" ContentType="{CT["tbl"]}"/>' for n in pt_numbers)
    files["[Content_Types].xml"] = (ct.replace("</Types>", add + "</Types>")).encode("utf-8")

    rels = rels.replace("</Relationships>", "".join(rels_adds) + "</Relationships>")
    files["xl/_rels/workbook.xml.rels"] = rels.encode("utf-8")

    # MERGE into an existing <pivotCaches> element if an earlier injection step already added
    # one (found live, 2026-11-03: blindly inserting a SECOND <pivotCaches> element -- which is
    # what this code did before -- produces invalid OOXML, since <workbook> permits exactly one;
    # openpyxl's own loader raised a KeyError trying to resolve a pivotTable's cacheId once two
    # <pivotCaches> blocks with colliding IDs both existed).
    new_entries = "".join(pc_entries)
    if "<pivotCaches>" in wbx:
        wbx = wbx.replace("</pivotCaches>", new_entries + "</pivotCaches>", 1)
    elif "<calcPr" in wbx:
        wbx = re.sub(r"(<calcPr[^>]*/>)", r"\1<pivotCaches>" + new_entries + "</pivotCaches>", wbx, count=1)
    else:
        wbx = wbx.replace("</workbook>", f"<pivotCaches>{new_entries}</pivotCaches></workbook>")
    files["xl/workbook.xml"] = wbx.encode("utf-8")

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        zout.writestr("[Content_Types].xml", files.pop("[Content_Types].xml"))
        for n, b in files.items():
            zout.writestr(n, b)
    return out.getvalue()


def build(payload: dict) -> bytes:
    """Standalone entry point. payload needs {facts, unit_order, bs_rows, cmpl_rows_for_embed} --
    embeds Current month PL (so the Current-month-PL-sourced pivots have something real to point
    at) using the SAME facts, then injects all 6 pivots + writes B29."""
    import mis_wf4_workbook as wf4   # reused ONLY for its proven _write_current_month_pl writer;
    # this is WF-4's own already-validated embedding mechanism, not touched, just called.

    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True, "strings_to_numbers": False, "strings_to_formulas": False})
    fmt = {
        "hdr": wb.add_format({"bold": True, "bg_color": "#D9E1F2", "border": 1}),
        "money": wb.add_format({"num_format": "#,##0.0000"}),
        "poc": wb.add_format({"num_format": "#,##0.0000", "bg_color": "#FFFF00"}),
    }
    cmpl_facts_for_embed = [
        {"gl": f["gl"], "cocd": f["cocd"], "short_text": f.get("short_text"),
         "op_main": f["main_grouping"], "op_mapping": f["grouping"], "sgna": f.get("sgna", 0.0),
         "manufacturing": f.get("manufacturing", 0.0), "rd": f.get("rd", 0.0), "tbl": f.get("tbl", 0.0),
         "diff": f.get("diff", 0.0), "total": f.get("total", 0.0), "units": f.get("units", {})}
        for f in payload["facts"]
    ]
    wf4._write_current_month_pl(wb, fmt, cmpl_facts_for_embed, payload["unit_order"])
    _write_mapping_base(wb, fmt, payload.get("b29_value", 1010.0))
    wb.close()
    base = buf.getvalue()
    return inject_pivots(base, payload)
