"""WF-6A -- the final MERGED customer-facing workbook. Added 2026-11-03 (Step 3 of the
EXECUTION AUTHORIZATION continuation).

Assembles ONE physical xlsxwriter workbook (never merges separately-built .xlsx byte blobs --
that would mean reconciling independently-numbered shared-string tables, style indices and pivot
cache IDs across files, a genuinely novel and riskier operation this phase deliberately avoids)
by calling each already-proven phase's own private `_write_*` worksheet functions directly
against ONE shared `wb`/`fmt`, in the EXACT required tab order, then injecting every genuine
native PivotTable (Mapping 's 6 + WF-5's own 3-level Plant-wise pivot) as sequential OOXML
post-processing steps on the resulting bytes -- the same inject-after-write split every pivot
phase in this project already uses.

Required tab order (trailing spaces load-bearing):
  1. PL INR  (WF-4, budget INCLUDED -- reinstated 2026-11-05 per explicit owner direction;
      previously Budget-free, see the dated note below)
  2. PL USD (new, added 2026-11-05 board-workbook enhancement -- optional, see `_write_pl_usd`'s
      own docstring; OMITTED entirely unless the new usd_* payload keys are supplied)
  3. Mapping  (new, 6 pivots + B29)
  4. PL  (new)
  5. BS  (new)
  6. BS PL Format (new, added 2026-11-05 -- see services/mis_workbook_builder/
      mis_wf5_bs_pl_format.py's own docstring for its full row-to-source trace)
  7. Current month PL (WF-4)
  8. TB Current month  (new)
  9. RAW TB (WF-4)
 10. Budget 26-27 (WF-4, reinstated 2026-11-05 -- see the dated note below)
 11. Plant wise Exp -- NOT BUILT, see module docstring §"Known gap" below
 12. Plant wise P&L (WF-5, renamed)
 13. Plant wise (WF-5's own `Plant-wise Operating Statement`, renamed -- owner Decision 3)
 14. Plant wise income and exp pivot (WF-5)

**2026-11-05 correction, board-workbook enhancement session:** phase-9's own original decision
(below) excluded `Budget 26-27` as both a worksheet AND a concept from this merge, because at
that time no WF-4/WF-5 history or budget-column feature existed for this final deliverable to
show. The owner has now explicitly asked for the Budget sheet AND populated Budget columns back
in `PL INR ` -- `include_budget` is `True` again, and `_write_budget` is called same as WF-4's
own standalone build. The ORIGINAL reasoning for dropping it (quoted verbatim, kept for context,
no longer the operative decision): "the final 11-tab customer deliverable excludes `Budget 26-27`
as a worksheet AND as a concept (spec: "must not appear... as a formula dependency")".

KNOWN GAP, disclosed not padded: `Plant wise Exp` is NOT produced by this module. Per
MIS Google/docs/workbook/02-formula-audit.md Layer 6 (`Plant wise Exp`): "Rows 7-15 and 20-... =
pasted values... No live link -- must be rebuilt as formulas over the pivot / `Plant wise`." The
ORIGINAL source has no live Google-side formula for this tab to trace and port -- it was always
hand-pasted. Building it would mean DESIGNING new formulas from scratch, which the owner's own
directive for this round explicitly asked NOT to do ("the user does not want the 4 remaining tabs
independently redesigned as new business logic"). This is therefore a genuine stop condition for
this one tab, not an oversight -- the merged workbook below has 10 of the 11 required tabs, with
`Plant wise Exp`'s absence stated plainly in every report this phase produces, never silently
omitted or stood in for with an invented placeholder.

PL /BS 's one amount column, and TB Current month 's own BCF/Debit/Credit/unit columns, are live
VLOOKUP formulas against THIS SAME merged workbook's own `RAW TB` tab (written once, by WF-4's
own `_write_raw_tb`, and read by every downstream tab -- never re-embedded a second time).
`Plant wise P&L`/`Plant wise`/the plant pivot read THIS SAME workbook's own `Current month PL`
tab (written once, by WF-4's own `_write_current_month_pl`) -- WF-5's OWN read-only embed of a
SECOND "Current Month PL" copy is deliberately NOT called here (it would collide with the
already-present tab of the same name; every WF-5 formula/pivot references the sheet BY NAME, so
the single, already-present tab satisfies them exactly as well as a duplicate would).
"""
from __future__ import annotations

import io

import xlsxwriter

import mis_format_profile as fmtprofile
import mis_sheet_style as sheetstyle
import mis_wf6a_manual_entries as manual
import mis_wf6a_pl_statements as statements
import mis_wf4_workbook as wf4
import mis_wf5_bs_pl_format as bspl
import mis_wf5_workbook as wf5
import mis_wf6a_mapping as mapping
import mis_wf6a_pl_bs as plbs
import mis_wf6a_plant_sheets as plant
import mis_wf6a_plant_exp as plant_exp
import mis_wf6a_tb_current_month as tbcm

PHASE = "mis_wf6a_final_workbook"

REQUIRED_TAB_ORDER = [
    "PL INR ",
    # "PL USD" -- new 2026-11-05, OMITTED from this list (not yet unconditionally required):
    # present only when the optional usd_* payload keys are supplied, same opt-in convention as
    # every other additive feature in this project.
    "Mapping ", "PL ", "BS ",
    # "BS PL Format" -- new 2026-11-05, see module docstring point 6 above.
    "BS PL Format",
    "Current month PL", "TB Current month ", "RAW TB",
    # "Budget 26-27" -- REINSTATED 2026-11-05 (owner direction) -- see module docstring's dated
    # correction above. Always present now (include_budget is no longer conditional in this merge).
    "Budget 26-27",
    # "Manual Entries" -- NEW 2026-11-18: the single Finance-controlled input sheet (see mis_wf6a_manual_entries.py).
    "Manual Entries",
    # "Plant wise Exp" -- NOT BUILT, see module docstring.
    "Plant wise P&L", "Plant wise", "Plant wise income and exp pivot",
]


def describe() -> dict:
    return {
        "phase": PHASE,
        "contract_version": "1",
        "notes": "Assembles the final merged customer workbook: 10 of the 11 required tabs "
                "(Plant wise Exp disclosed as not built, no Google-side formula to trace),"
                " Budget 26-27 completely absent, all genuine native PivotTables (Mapping 's 6 +"
                " WF-5's own 3-level plant pivot) preserved as real, refreshable pivot objects.",
    }


def _compute_os_row_of(cfg: dict) -> dict[str, int]:
    """Pure function of `cfg["operating_statement"]["rows"]`'s own order -- reproduces EXACTLY
    the row numbering `mis_wf5_workbook._write_operating_statement` computes internally, so
    `_write_plant_pl` (tab 9, `Plant wise P&L`) can be called BEFORE `_write_operating_statement`
    (tab 10, `Plant wise`) and still get the correct row references -- required because the
    target tab ORDER (P&L before the Operating Statement) is the opposite of the DATA dependency
    order WF-5's own standalone builder uses (it writes the Operating Statement first purely
    because nothing forced it to do otherwise standalone). Never duplicated business logic --
    this is the identical `i`/`row_of[key] = rn` loop, read directly from
    mis_wf5_workbook._write_operating_statement, not re-derived independently."""
    row_of: dict[str, int] = {}
    i = 0
    for spec in cfg["operating_statement"]["rows"]:
        r0 = wf5.OS_FIRST_DATA_ROW - 1 + i
        rn = r0 + 1
        if spec["kind"] == "header":
            i += 1
            continue
        row_of[spec["key"]] = rn
        i += 1
    return row_of


class PayloadError(ValueError):
    pass


_REQUIRED_WF4_KEYS = ("raw_rows", "budget_rows", "facts", "unit_order", "pl_inr_line_defs",
                     "pl_inr_results", "crosswalk_by_key", "poc_hardcodes")
_REQUIRED_WF5_KEYS = ("cfg", "plant_cols", "unit_order", "os_rows", "pl_rows")
_REQUIRED_NEW_KEYS = ("tb_rows", "pl_rows_new", "bs_rows_new", "mapping_facts", "mapping_bs_rows")


def build(payload: dict) -> bytes:
    """payload: {
        wf4: {raw_rows, facts, unit_order, pl_inr_line_defs, pl_inr_results, crosswalk_by_key, poc_hardcodes},
        wf5: {cfg, plant_cols, unit_order, os_rows, pl_rows} -- NOT cmpl_rows: the Plant-wise
            income/expense pivot is sourced from wf4["facts"] (reshaped) instead, so its cache
            stays internally consistent with the actual "Current month PL" tab content this
            same build writes, rather than a possibly-different historical WF-5 run's own data,
        tb_rows: [...] (mis_wf6a_tb_current_month shape, reshaped),
        pl_rows_new: [...] (mis_wf6a_pl_bs PL rows, attach_expected_balance already applied),
        bs_rows_new: [...] (mis_wf6a_pl_bs BS rows, attach_expected_balance already applied),
        mapping_facts: [...] (mis_wf6a_mapping facts shape: main_grouping/grouping keys),
        mapping_bs_rows: [...] (mis_wf6a_mapping bs_rows shape, expected_balance attached),
        b29_value: float (default 1010.0),
    } -> xlsx bytes. Deterministic, offline -- no SQL/HTTP/file I/O performed here."""
    if not isinstance(payload, dict) or "wf4" not in payload or "wf5" not in payload:
        raise PayloadError("payload must be a JSON object with 'wf4' and 'wf5' sub-payloads")
    wf4p, wf5p = payload["wf4"], payload["wf5"]
    missing = [k for k in _REQUIRED_WF4_KEYS if k not in wf4p]
    if missing:
        raise PayloadError(f"payload['wf4'] missing required key(s): {missing}")
    missing = [k for k in _REQUIRED_WF5_KEYS if k not in wf5p]
    if missing:
        raise PayloadError(f"payload['wf5'] missing required key(s): {missing}")
    missing = [k for k in _REQUIRED_NEW_KEYS if k not in payload]
    if missing:
        raise PayloadError(f"payload missing required key(s): {missing}")

    buf = io.BytesIO()
    wb = sheetstyle.StyledWorkbook(buf, {"in_memory": True, "strings_to_numbers": False, "strings_to_formulas": False})
    # fmtprofile.base_formats (added 2026-11-05, board-workbook enhancement): the shared
    # customer-style profile every other writer now uses -- "pct" (not part of the shared
    # profile; every OTHER key this module's own writers need already comes from it) is kept as
    # an additional, additive key on top, preserving every pre-existing fmt["hdr"]/["money"]/
    # ["poc"]/["pct"] caller in this file unchanged (the shared profile's own "hdr"/"money"/"poc"
    # are drop-in replacements for the ad hoc ones this dict used to build inline).
    fmt = fmtprofile.base_formats(wb)
    fmt["pct"] = wb.add_format({"num_format": "0.00%"})

    # ---- 1./2. PL INR + PL USD (customer layout, 2026-11-18): same rows/columns as the customer's own sheets, monthly
    #      Budget/Actual pairs, balancing-figure logic, Budget from the one authoritative Budget sheet, every manual value
    #      read from `Manual Entries` (mis_wf6a_pl_statements / mis_wf6a_manual_entries). ----------------------------------
    line_defs_by_key = {l["line_key"]: l for l in wf4p["pl_inr_line_defs"]}
    monthly_history = wf4p.get("pl_inr_monthly_history")
    fiscal_year_periods = wf4p.get("pl_inr_fiscal_year_periods")
    current_period = wf4p.get("pl_inr_current_period")
    usd_rate_history = wf4p.get("pl_usd_rate_history")
    current_usd_rate = wf4p.get("pl_usd_current_rate")
    rate_by_period = dict(usd_rate_history or {})
    history_available = monthly_history is not None and fiscal_year_periods and current_period
    if history_available and current_usd_rate:
        rate_by_period[current_period] = current_usd_rate
    if current_period:
        me_plan = manual.plan(wf4p, plant.LABELS)   # the customer's 11 unit columns
        stm = statements.write_statements(wb, wf4p, me_plan["refs"])
        row_of_pl_inr = stm["row_of"]
        b29_link = me_plan["refs"].get("hardcode:manpower_reclass_lakh")
    else:
        # Backward-compatible fallback: a payload with no reporting period (every pre-2026-11-05 caller) cannot be laid
        # out month by month, so it keeps the previous single-period PL INR (B/C/D) exactly as before: no PL USD, no
        # monthly grid, no Manual Entries sheet, Mapping!B29 a typed constant.
        me_plan = stm = b29_link = None
        row_of_pl_inr = {l["line_key"]: 3 + i for i, l in enumerate(wf4p["pl_inr_line_defs"])}
        b29_cell_ref = f"'{mapping.MAPPING_SHEET}'!${mapping._col_letter(mapping.B29_COL)}${mapping.B29_ROW + 1}"
        wf4._write_pl_inr(wb, fmt, wf4p["pl_inr_results"], line_defs_by_key, row_of_pl_inr, wf4p["crosswalk_by_key"],
                          wf4p["poc_hardcodes"], wf4p["facts"], include_budget=True,
                          external_primary_cells={"manpower_reclass_lakh": b29_cell_ref})

    # ---- 3. Mapping  (new: base + B29; pivots injected after wb.close()) -----------------
    mapping._write_mapping_base(wb, fmt, payload.get("b29_value", 1010.0), link=b29_link)

    # ---- 4. PL  / 5. BS  (new) -------------------------------------------------------------
    # Monthly columns (customer feedback 2026-11-18 #8): stored per-GL history of the earlier months of the fiscal year.
    gl_history = wf4p.get("gl_history")
    bs_monthly = ({"current": current_period, "gl_history": gl_history}
                  if (current_period and gl_history is not None) else None)
    pl_ws = plbs._write_pl(wb, fmt, payload["pl_rows_new"], monthly=bs_monthly)
    if stm is not None and getattr(pl_ws, "pl_total_inr", None) is not None:
        # Client checkpoint (feedback 2026-11-23): PL INR AT101 = 'PL '!F3/100000 + Net PAT, expected 0.
        statements.write_tb_check(stm, pl_ws.pl_total_inr, plbs.PL_SHEET)
    plbs._write_bs(wb, fmt, payload["bs_rows_new"], monthly=bs_monthly)

    # ---- 6. BS PL Format (new, 2026-11-05) -- reuses the SAME PL INR results/line defs and the
    #         SAME bs_rows already supplied for the Mapping BS pivot; its VLOOKUP points at
    #         THIS build's own dynamic pivot anchor, never the reference workbook's fixed one. --
    mapping_payload = {"facts": payload["mapping_facts"], "unit_order": wf4p["unit_order"],
                       "bs_rows": payload["mapping_bs_rows"], "bs_monthly": bs_monthly}
    mapping_range = mapping.pt_mapping6_range(mapping_payload, cache_id_start=2)
    # BS PL Format's own USD column cross-references `PL USD `'s rate cell directly -- its
    # multi-period mode is therefore gated on the SAME condition PL USD itself used to decide
    # whether to exist at all (history_available AND current_usd_rate), never on
    # history_available alone, or BS PL Format could reference a sheet this build never wrote.
    bs_multi_period = history_available and current_usd_rate
    bspl._write_bs_pl_format(wb, fmt, line_defs_by_key, row_of_pl_inr, wf4p["pl_inr_results"],
                            payload["mapping_bs_rows"], mapping_range,
                            monthly_history=monthly_history if bs_multi_period else None,
                            fiscal_year_periods=fiscal_year_periods if bs_multi_period else None,
                            current_period=current_period,
                            bs_monthly_history=wf4p.get("bs_monthly_history"),
                            rate_by_period=rate_by_period if bs_multi_period else None,
                            stm=stm)

    # ---- 7. Current month PL (WF-4) --------------------------------------------------------
    wf4._write_current_month_pl(wb, fmt, wf4p["facts"], wf4p["unit_order"], wf4p.get("raw_rows"))

    # ---- 8. TB Current month  (new) --------------------------------------------------------
    tbcm._write_tb_current_month(wb, fmt, payload["tb_rows"], wf4p["unit_order"])

    # ---- 9. RAW TB (WF-4 -- the ONE embed; every VLOOKUP/SUMIFS downstream points here) ----
    wf4._write_raw_tb(wb, fmt, wf4p["raw_rows"], wf4p["unit_order"])

    # ---- 10. Budget 26-27 (WF-4, REINSTATED 2026-11-05 -- see module docstring's dated
    #          correction; the embedded source values `PL INR `'s own Budget column formulas
    #          (YTD_MONTH_COLS, 'Budget 26-27'!$C$n etc.) already point at). ------------------
    wf4._write_budget(wb, fmt, wf4p["budget_rows"], wf4p.get("budget_cells"),
                      current_k=statements.month_k(current_period) if current_period else None,
                      budget_format=wf4p.get("budget_format"))

    # ---- 10b. Manual Entries (new 2026-11-18) -- placed right after Budget; the only input sheet -------------------
    if me_plan:
        manual.write(wb, me_plan)
    ws_pe = plant_exp.add_sheet(wb, current_period) if current_period else None    # tab order: after Manual Entries, before Plant wise P&L

    # ---- [Plant wise Exp -- NOT BUILT, disclosed, see module docstring] -------------------

    # ---- 11. Plant wise P&L / 12. Plant wise (WF-5) -- P&L written FIRST (tab order), using
    #         a precomputed os_row_of so it doesn't need the Operating Statement sheet to
    #         already exist (see _compute_os_row_of's own docstring for why). ----------------
    cogs_refs = ({k: v for k, v in me_plan["refs"].items() if isinstance(k, tuple)} if me_plan else None)
    if cogs_refs is not None:
        # client feedback 2026-11-24 item 2 (Plant wise M22, CO Other Income): the client's own CO "Other Income" nets
        # out the two WF-4 POC reclass hardcodes already captured on Manual Entries (PWA-11/OBR-4) plus a disclosed flat
        # -10 lakh nudge (PWA-4/OBR-13). Both hardcode refs are string-keyed in me_plan["refs"] (not tuples), so they are
        # not picked up by the filter above; re-key them here under a tuple so mis_wf6a_plant_sheets.py can read them
        # the same way it already reads every other cogs_refs entry.
        for hk in ("adj_ay13_lakh", "adj_ay22_lakh"):
            ref = (me_plan or {}).get("refs", {}).get(f"hardcode:{hk}")
            if ref:
                cogs_refs[("hc", hk)] = ref
        # client feedback item 12 (Plant wise P&L row 55, CCPC $/1000): the formula needs the run's own stored FX rate
        # cell, not a hardcoded literal (the reference's own row 55 hardcodes an inconsistent 92.4/84 per column -- not
        # reproduced, see mis_wf6a_plant_sheets.py).
        if current_period:
            rate_ref = (me_plan or {}).get("refs", {}).get(f"rate:{current_period}")
            if rate_ref:
                cogs_refs[("rate", current_period)] = rate_ref
    if current_period:
        # Customer layout (round 3, 2026-11-18): tabs in the reference order -- Plant wise P&L, Plant wise, pivot sheet. Sheets are
        # created first (tab order) and filled after, because the P&L re-points into Plant wise's cached twin values.
        ws_pl = wb.add_worksheet(plant.PL_SHEET)
        ws_pw = wb.add_worksheet(plant.PW_SHEET)
        plant.write_pivot_base(wb)
        pw = plant.write_plant_wise(wb, fmt, wf5p["cfg"], wf4p["unit_order"], wf4p["facts"], current_period, cogs_refs, ws=ws_pw)
        plant.write_plant_wise_pl(wb, fmt, current_period, pw, cogs_refs, ws=ws_pl)
        plant_exp.write(ws_pe, fmt, wf5p["cfg"], current_period, pw, wf4p.get("plant_exp_history"), manual_refs=cogs_refs)
    else:
        # Backward-compatible fallback (no reporting period): the previous WF-5 presentation.
        os_row_of = _compute_os_row_of(wf5p["cfg"])
        wf5._write_plant_pl(wb, fmt, wf5p["cfg"], wf5p["plant_cols"], os_row_of, wf5p["pl_rows"], cogs_refs=cogs_refs)
        wf5._write_operating_statement(wb, fmt, wf5p["cfg"], wf5p["plant_cols"], wf5p["unit_order"], wf5p["os_rows"], cogs_refs=cogs_refs)

    wb.close()
    base = buf.getvalue()

    # ---- Pivots, injected as sequential OOXML post-processing (never Excel COM) -----------
    # 13. Plant wise income and exp pivot (WF-5's own genuine 3-level pivot). Sourced from
    # `wf4p["facts"]` (reshaped to the cmpl_rows field names), NOT a separately-supplied
    # `cmpl_rows` -- so the pivot's own cache is INTERNALLY CONSISTENT with the actual "Current
    # month PL" tab content this same candidate just wrote (WF-5's own standalone payload may
    # come from a different historical run; using it here would make the pivot show numbers
    # that don't match the tab it's supposedly pivoting).
    st_by_gl = {int(r["gl"]): (r.get("short_text") or "") for r in (wf4p.get("raw_rows") or [])}
    cmpl_rows_for_pivot = [
        {"cocd": f["cocd"], "gl": f["gl"], "short_text": f.get("short_text") or st_by_gl.get(int(f["gl"]), ""),
         "main_grouping": f["op_main"], "grouping": f["op_mapping"], "sgna": f.get("sgna", 0.0),
         "manufacturing": f.get("manufacturing", 0.0), "rd": f.get("rd", 0.0), "tbl": f.get("tbl", 0.0),
         "diff": f.get("diff", 0.0), "total": f.get("total", 0.0), "units": f.get("units", {})}
        for f in wf4p["facts"]
    ]
    if current_period:
        # six pivots in the customer's layout, injected into the empty pivot sheet (own caches 8..13; Mapping uses 2..7)
        base = mapping.inject_pivots(base, None, pivots=plant.compute_plant_pivots(cmpl_rows_for_pivot, wf4p["unit_order"], 8),
                                     sheet=plant.PIVOT_SHEET)
    else:
        base = wf5.inject_plant_pivot(base, cmpl_rows_for_pivot, wf4p["unit_order"])
    # Mapping 's own 6 genuine pivots (one independent cache each -- see mis_wf6a_mapping.py's
    # own inject_pivots docstring for why: multiple pivots sharing a cache repeatedly crashed
    # real Excel during full recalculation across several distinct defects this phase found).
    # cache_id_start=2: WF-5's own inject_plant_pivot (just above) hardcodes cacheId="1" --
    # Mapping's own 6 caches must start at 2 to avoid colliding with it (found live, 2026-11-03).
    base = mapping.inject_pivots(base, mapping_payload, cache_id_start=2)
    return base
