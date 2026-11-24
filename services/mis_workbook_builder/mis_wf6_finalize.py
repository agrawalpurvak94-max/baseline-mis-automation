"""WF-6 Finalize -- assembles the 10-tab final merged customer workbook from the combined
SQL payload produced by mis.usp_wf6_prepare_workbook_payload (R__22) and the WF-5 report
config loaded from the filesystem.

Route:
    POST /v1/phases/mis_wf6_finalize/build
        body = JSON from usp_wf6_prepare_workbook_payload (all FOR JSON PATH columns may arrive
               as JSON strings or as already-parsed Python lists/dicts; both are handled)
        -> .xlsx bytes  (+ X-Workbook-Sha256 / X-Workbook-Bytes / X-Output-File-Name headers)

Responsibilities:
    1. Parse every JSON string column from the SQL payload.
    2. Apply the same IIFE-equivalent transformations that WF-4's n8n Code node performs for
       its own standalone build (units list -> dict, crosswalk list -> dict, etc.).
    3. Load wf5_report_config.json from the filesystem (same directory as this module).
    4. Reshape WF-5 plant_cols (profit_centres list of {profit_centre} -> list of strings).
    5. Reshape TB rows with tbcm.reshape_sql_rows().
    6. Attach VLOOKUP cached-value balances to PL/BS rows via plbs.attach_expected_balance().
    7. Build mapping_facts by aliasing op_main/op_mapping -> main_grouping/grouping.
    8. Delegate to mis_wf6a_final_workbook.build() -- stateless, offline, no SQL/HTTP.

No business logic here. Every financial figure was computed by SQL Server (R__15/R__17/R__20/
R__21). This module is pure data-shape plumbing.
"""
from __future__ import annotations

import json
from pathlib import Path

import mis_wf6a_final_workbook as finalwb
import mis_wf6a_pl_bs as plbs
import mis_wf6a_tb_current_month as tbcm

PHASE = "mis_wf6_finalize"

_WF5_CONFIG_PATH = Path(__file__).parent / "wf5_report_config.json"


def describe() -> dict:
    return {
        "phase": PHASE,
        "contract_version": "1",
        "routes": [
            "POST /v1/phases/mis_wf6_finalize/build  body = JSON row from "
            "mis.usp_wf6_prepare_workbook_payload -> .xlsx bytes (10-tab final merged workbook)"
        ],
        "notes": (
            "Assembles the 10-tab final customer workbook. All financial figures were computed "
            "by SQL Server (R__15/R__17/R__20/R__21). This route is pure data-shape plumbing: "
            "it transforms SQL's FOR JSON PATH output into the payload shape "
            "mis_wf6a_final_workbook.build() expects, then delegates. "
            "Plant wise Exp is the one disclosed absent tab (no Google-side live formula to trace)."
        ),
    }


class PayloadError(ValueError):
    pass


def _parse(v):
    """Parse a SQL FOR JSON PATH column -- may be a JSON string or already a list/dict."""
    if isinstance(v, str):
        try:
            return json.loads(v)
        except (json.JSONDecodeError, ValueError) as e:
            raise PayloadError(f"could not parse JSON column: {e}") from e
    return v


def _require(payload: dict, *keys: str):
    missing = [k for k in keys if k not in payload]
    if missing:
        raise PayloadError(f"payload missing required key(s): {missing}")


def _reshape_raw_rows(sql_rows: list[dict]) -> list[dict]:
    """units: [{position_no, amount}] -> {str(position_no): amount}  (same as tbcm.reshape_sql_rows)."""
    out = []
    for r in sql_rows:
        r2 = dict(r)
        r2["units"] = {str(u["position_no"]): u["amount"] for u in (r.get("units") or [])}
        out.append(r2)
    return out


def _reshape_budget_rows(sql_rows: list[dict]) -> list[dict]:
    """values_: [{amount_inr_lakh}] -> values: [amount_inr_lakh]  (mirrors n8n IIFE)."""
    out = []
    for b in sql_rows:
        b2 = {"row_no": b["row_no"], "label": b.get("label", "")}
        b2["values"] = [v["amount_inr_lakh"] for v in (b.get("values_") or [])]
        out.append(b2)
    return out


def _reshape_facts(sql_rows: list[dict]) -> list[dict]:
    """units: [{key, value}] -> {key: value}  (mirrors n8n IIFE)."""
    out = []
    for f in sql_rows:
        f2 = dict(f)
        f2["units"] = {str(u["key"]): u["value"] for u in (f.get("units") or [])}
        out.append(f2)
    return out


def _reshape_line_defs(sql_rows: list[dict]) -> list[dict]:
    """sum_keys: [{member_key}] -> [member_key]  (mirrors n8n IIFE)."""
    out = []
    for l in sql_rows:
        l2 = dict(l)
        l2["components"] = l.get("components") or []
        l2["adjustments"] = l.get("adjustments") or []
        l2["sum_keys"] = [m["member_key"] for m in (l.get("sum_keys") or [])]
        out.append(l2)
    return out


def _reshape_crosswalk(sql_rows: list[dict]) -> dict:
    """{key: {budget_rows: [budget_row], status}}  (mirrors n8n IIFE)."""
    return {
        e["key"]: {
            "budget_rows": [r["budget_row"] for r in (e.get("budget_rows") or [])],
            "status": e.get("status", ""),
        }
        for e in sql_rows
    }


def _reshape_poc_hardcodes(sql_rows: list[dict]) -> dict:
    """{key: {value, label, source, status}}  (mirrors n8n IIFE)."""
    return {
        h["key"]: {
            "value": h.get("value"),
            "label": h.get("label"),
            "source": h.get("source"),
            "status": h.get("status"),
        }
        for h in sql_rows
    }


def _reshape_wf5_os_pl_rows(sql_rows: list[dict], plant_cols: list[dict]) -> list[dict]:
    """Transform SQL os_rows / pl_rows into the shape _write_operating_statement / _write_plant_pl expect.

    SQL shape:  {line_key, kind, label, results: [{plant_column_code, amount_lakh}], total_lakh, total_is_na, ...}
    Expected:   {key, kind, label, values: {col_label: amount}, total, na, ...}

    plant_cols must already be in the post-reshape shape (list of {code, label, ...}).
    """
    code_to_label = {c["code"]: c["label"] for c in plant_cols}
    out = []
    for row in sql_rows:
        results = row.get("results") or []
        values = {
            code_to_label.get(r["plant_column_code"], r["plant_column_code"]): r.get("amount_lakh")
            for r in results
        }
        reshaped = {k: v for k, v in row.items()
                    if k not in ("line_key", "results", "total_lakh", "total_is_na")}
        reshaped["key"]   = row.get("line_key") or row.get("key", "")
        reshaped["values"] = values
        reshaped["total"]  = row.get("total_lakh")
        reshaped["na"]     = bool(row.get("total_is_na") or False)
        out.append(reshaped)
    return out


def _reshape_wf5_plant_cols(sql_rows: list[dict]) -> list[dict]:
    """profit_centres: [{profit_centre: "1000"}] -> ["1000", ...]  (flattened list of strings)."""
    out = []
    for c in sql_rows:
        c2 = dict(c)
        c2["profit_centres"] = [str(m["profit_centre"]) for m in (c.get("profit_centres") or [])]
        out.append(c2)
    return out


def _load_wf5_config() -> dict:
    try:
        with open(_WF5_CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        raise PayloadError(f"could not load wf5_report_config.json: {e}") from e


def _fiscal_year_periods_through(current_period: str) -> list[str]:
    """'2026-10' -> ['2026-04', ..., '2026-10'] -- April of the fiscal year (CLAUDE.md's own
    settled Q1 Apr-Jun..Q4 Jan-Mar rule) through the given period, inclusive. A current_period in
    Jan-Mar belongs to the FY that started the PREVIOUS calendar year."""
    y, m = int(current_period[:4]), int(current_period[5:7])
    fy_start_year = y if m >= 4 else y - 1
    periods = []
    yy, mm = fy_start_year, 4
    while True:
        periods.append(f"{yy:04d}-{mm:02d}")
        if yy == y and mm == m:
            break
        mm += 1
        if mm > 12:
            mm, yy = 1, yy + 1
    return periods


def _reshape_pl_inr_monthly_history(flat_rows: list[dict]) -> dict:
    """mis.usp_wf6_get_pl_inr_history's own flat result shape
    ({reporting_period, run_id, status, content_audit_passed, line_key, actual_lakh, budget_lakh})
    -> {period: {line_key: {actual_lakh, budget_lakh, available: True}}}. A period/line_key this
    function never sees (because SQL found no validated run for it) is simply ABSENT from the
    result -- `_write_pl_inr_monthly_grid` already treats an absent entry as unavailable ("N/A"),
    so no explicit "not available" marker needs to be emitted here."""
    out: dict[str, dict] = {}
    for r in flat_rows:
        out.setdefault(r["reporting_period"], {})[r["line_key"]] = {
            "actual_lakh": r.get("actual_lakh"), "budget_lakh": r.get("budget_lakh"),
            "available": True,
        }
    return out


def _reshape_usd_rate_history(flat_rows: list[dict]) -> dict:
    """mis.usp_wf6_get_usd_rate_history's own flat result shape
    ({reporting_period, usd_rate, recorded_run_id, recorded_utc}) -> {period: rate}."""
    return {r["reporting_period"]: float(r["usd_rate"]) for r in flat_rows}


def _reshape_bs_history(flat_rows: list[dict]) -> dict:
    """mis.usp_wf6_get_bs_history's own flat result shape
    ({reporting_period, run_id, mis_format, balance}) -> {period: {mis_format: balance}}."""
    out: dict[str, dict] = {}
    for r in flat_rows:
        out.setdefault(r["reporting_period"], {})[r["mis_format"]] = float(r["balance"])
    return out


def build(payload: dict) -> bytes:
    """Assemble the 10-tab final merged workbook.

    payload: the row from mis.usp_wf6_prepare_workbook_payload, with all FOR JSON PATH
    columns either as JSON strings or as already-parsed Python lists/dicts.
    Returns .xlsx bytes.
    """
    if not isinstance(payload, dict):
        raise PayloadError("payload must be a JSON object")

    _require(payload,
             "wf4_raw_rows", "wf4_budget_rows", "wf4_facts", "wf4_unit_order",
             "wf4_pl_inr_line_defs", "wf4_pl_inr_results", "wf4_crosswalk", "wf4_poc_hardcodes",
             "tb_rows", "pl_rows", "bs_rows",
             "wf5_plant_cols", "wf5_unit_order", "wf5_os_rows", "wf5_pl_rows")

    # --- WF-4 sub-payload ---
    raw_rows_raw   = _parse(payload["wf4_raw_rows"])
    budget_rows_raw = _parse(payload["wf4_budget_rows"])
    facts_raw      = _parse(payload["wf4_facts"])
    unit_order_raw = _parse(payload["wf4_unit_order"])
    line_defs_raw  = _parse(payload["wf4_pl_inr_line_defs"])
    results_raw    = _parse(payload["wf4_pl_inr_results"])
    crosswalk_raw  = _parse(payload["wf4_crosswalk"])
    hc_raw         = _parse(payload["wf4_poc_hardcodes"])

    raw_rows   = _reshape_raw_rows(raw_rows_raw)
    budget_rows = _reshape_budget_rows(budget_rows_raw)
    facts      = _reshape_facts(facts_raw)
    unit_order = [u["code"] for u in unit_order_raw]  # [{code}] -> [str]
    line_defs  = _reshape_line_defs(line_defs_raw)
    crosswalk_by_key  = _reshape_crosswalk(crosswalk_raw)
    poc_hardcodes     = _reshape_poc_hardcodes(hc_raw)

    # --- TB / PL  / BS  ---
    tb_sql = _parse(payload["tb_rows"])
    pl_sql = _parse(payload["pl_rows"])
    bs_sql = _parse(payload["bs_rows"])

    tb_rows_shaped   = tbcm.reshape_sql_rows(tb_sql)
    pl_rows_new      = plbs.attach_expected_balance(pl_sql, tb_rows_shaped)
    bs_rows_new      = plbs.attach_expected_balance(bs_sql, tb_rows_shaped)

    # --- WF-5 sub-payload ---
    wf5_plant_cols_raw = _parse(payload["wf5_plant_cols"])
    wf5_unit_order_raw = _parse(payload["wf5_unit_order"])
    wf5_os_rows        = _parse(payload["wf5_os_rows"])
    wf5_pl_rows        = _parse(payload["wf5_pl_rows"])

    wf5_plant_cols = _reshape_wf5_plant_cols(wf5_plant_cols_raw)
    wf5_unit_order = [u["code"] for u in wf5_unit_order_raw]
    wf5_os_rows    = _reshape_wf5_os_pl_rows(wf5_os_rows, wf5_plant_cols)
    wf5_pl_rows    = _reshape_wf5_os_pl_rows(wf5_pl_rows, wf5_plant_cols)

    cfg = _load_wf5_config()

    # --- PL INR monthly history / PL USD (added 2026-11-05, board-workbook enhancement) --
    # ALL optional: absent from every pre-2026-11-05 caller's payload, so this entire block is a
    # no-op (monthly_history/fiscal_year_periods/current_period/usd_rate_history/current_usd_rate
    # all stay None, and mis_wf6a_final_workbook.build() already treats that as "don't build the
    # historical grid / don't build PL USD at all" -- see its own docstring).
    current_period = payload.get("wf4_pl_inr_current_period")
    monthly_history = None
    fiscal_year_periods = None
    if current_period:
        fiscal_year_periods = _fiscal_year_periods_through(current_period)
        monthly_history = _reshape_pl_inr_monthly_history(_parse(payload.get("wf4_pl_inr_history") or "[]"))

    current_usd_rate = payload.get("wf4_pl_usd_current_rate")
    usd_rate_history = None
    if current_usd_rate:
        usd_rate_history = _reshape_usd_rate_history(_parse(payload.get("wf4_pl_usd_rate_history") or "[]"))
    # PL USD Budget-side rate (V0030, 2026-11-21): SEPARATE from current_usd_rate above -- client feedback
    # PL USD item 1, "don't link with the same actual exchange rate". Fixed for the fiscal year, not monthly.
    budget_usd_rate = payload.get("wf4_pl_usd_budget_rate")

    bs_monthly_history = _reshape_bs_history(_parse(payload.get("wf4_bs_history") or "[]"))

    # Per-GL cumulative balance for every earlier month of the fiscal year (customer feedback 2026-11-18 #8) and the
    # uploaded Budget sheet cell for cell (#7). Both optional: absent -> PL/BS show only the current month / the Budget
    # tab falls back to the normalised budget_rows exactly as before.
    gl_history: dict = {}
    for r in _parse(payload.get("wf4_gl_history") or "[]"):
        gl_history.setdefault(r["reporting_period"], {})[int(r["gl"])] = float(r["balance"])
    budget_cells = _parse(payload.get("wf4_budget_cells") or "[]")
    budget_format = _parse(payload.get("wf4_budget_format") or "{}")      # the upload's own formatting (hidden rows, outline, widths)

    # Manual-entry monthly history (2026-11-24, client feedback item 1 / PL USD items 12+15): each earlier month's OWN
    # accepted Manual Entries set, keyed by input_key -- lets the "manual_only" PL INR lines (hardcode-driven, no GL
    # facts) get a real monthly split for EVERY run, not just an April one. Optional: absent -> those lines fall back
    # to showing only the current period's own YTD figure (the pre-existing April-only behaviour), never invented.
    manual_entries_history: dict = {}
    for r in _parse(payload.get("wf4_manual_entries_history") or "[]"):
        amount = r.get("amount")
        if amount is None:
            continue    # a stored-but-never-typed key (e.g. an optional qty:*/plant_exp:* row) -- absent, not zero
        manual_entries_history.setdefault(r["reporting_period"], {})[r["input_key"]] = float(amount)

    # --- Mapping facts: add main_grouping/grouping aliases (mapping module uses these keys) ---
    st_by_gl = {int(r["gl"]): (r.get("short_text") or "") for r in raw_rows}      # facts carry no Short Text; the RAW TB does
    mapping_facts = [
        {
            "gl": f["gl"], "cocd": f.get("cocd", ""), "short_text": f.get("short_text") or st_by_gl.get(int(f["gl"]), ""),
            "main_grouping": f.get("op_main", ""), "grouping": f.get("op_mapping", ""),
            "sgna": f.get("sgna", 0.0), "manufacturing": f.get("manufacturing", 0.0),
            "rd": f.get("rd", 0.0), "tbl": f.get("tbl", 0.0),
            "diff": f.get("diff", 0.0), "total": f.get("total", 0.0),
            "units": f.get("units", {}),
        }
        for f in facts
    ]

    # --- Assemble and build ---
    final_payload = {
        "wf4": {
            "raw_rows": raw_rows,
            "budget_rows": budget_rows,
            "facts": facts,
            "unit_order": unit_order,
            "pl_inr_line_defs": line_defs,
            "pl_inr_results": results_raw,
            "crosswalk_by_key": crosswalk_by_key,
            "poc_hardcodes": poc_hardcodes,
            "pl_inr_monthly_history": monthly_history,
            "pl_inr_fiscal_year_periods": fiscal_year_periods,
            "pl_inr_current_period": current_period,
            "pl_usd_rate_history": usd_rate_history,
            "pl_usd_current_rate": float(current_usd_rate) if current_usd_rate else None,
            "pl_usd_budget_rate": float(budget_usd_rate) if budget_usd_rate else None,
            "bs_monthly_history": bs_monthly_history,
            "gl_history": gl_history,
            "plant_exp_history": _parse(payload.get("wf4_plant_exp_history") or "[]"),
            "manual_entries": _parse(payload.get("wf4_manual_entries") or "[]"),     # saved Finance entries (ctl.manual_entry); optional
            "manual_entries_history": manual_entries_history,                        # {period: {input_key: amount}}; optional
            "budget_cells": budget_cells,
            "budget_format": budget_format,
        },
        "wf5": {
            "cfg": cfg,
            "plant_cols": wf5_plant_cols,
            "unit_order": wf5_unit_order,
            "os_rows": wf5_os_rows,
            "pl_rows": wf5_pl_rows,
        },
        "tb_rows": tb_rows_shaped,
        "pl_rows_new": pl_rows_new,
        "bs_rows_new": bs_rows_new,
        "mapping_facts": mapping_facts,
        "mapping_bs_rows": bs_rows_new,
        # Single authoritative source (phase-9 closing addendum Sec.18): the SAME
        # ref.parameter.wf4_manpower_reclass_lakh row WF-4's own poc_hardcodes already carries,
        # never a second hand-typed literal here.
        "b29_value": float((poc_hardcodes.get("manpower_reclass_lakh") or {}).get("value") or 1010.0),
    }

    return finalwb.build(final_payload)
