"""The downloadable Manual Entries template for ONE reporting month (2026-11-20).

It is NOT a new format. The sample Manual Entries sheet is the `Manual Entries` tab the engine writes into every final workbook
(services/mis_workbook_builder/mis_wf6a_manual_entries.py), and this module renders it with that module's own `plan()` and `write()`:
same columns, row labels, wording, yellow input cells, comments, column widths and `Input key` column, so what Finance downloads is
exactly what they see in a generated workbook - and the upload reader (manual_input_file.py) reads it back by header and key.

What differs, by design: CURRENT MONTH ONLY. The fiscal-year month list (USD rates, Sales Register re-allocation) is cut to the one
reporting month, and the period line says so. Earlier months are kept in SQL and are never asked for again.

Pure: values arrive as arguments (manual_store.template_inputs reads SQL); this module opens no connection.
"""
from __future__ import annotations

import io
import json
import os
import re
import sys

import xlsxwriter

import pipeline

sys.path.insert(0, os.path.join(pipeline.REPO, "services", "mis_workbook_builder"))
import mis_wf6a_manual_entries as me  # noqa: E402
import mis_wf6a_plant_sheets as plant  # noqa: E402

_CONFIG = os.path.join(pipeline.REPO, "services", "mis_workbook_builder", "wf4_report_config.json")
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


def month_name(period: str) -> str:
    y, m = period.split("-")
    return f"{MONTHS[int(m) - 1]} {y}"


def _line_defs(cfg: dict) -> list[dict]:
    """the PL INR line definitions the tab's 'Feeds' column reads (same mapping the builder's own tests use)"""
    ss = {k: v for k, v in cfg["section_sign"].items() if k != "$comment"}
    out = []
    for l in cfg["pl_inr"]["lines"]:
        adj = [({"ref_line_key": a["line"], "op": a["op"]} if "line" in a else {"hardcode_key": a["hardcode"], "op": a["op"]})
               for a in (l.get("adjustments") or [])]
        out.append({"line_key": l["key"], "label": l["label"], "row_type": l["row_type"], "section": l.get("section", ""),
                    "subsection": l.get("subsection"), "zero_line": bool(l.get("zero")),
                    "hardcode_key": (l.get("hardcode") if not l.get("components") else None), "formula": l.get("formula"),
                    "components": l.get("components") or [], "adjustments": adj, "sum_keys": l.get("sum_keys") or [],
                    "section_sign": ss.get(l.get("section", ""), 1)})
    return out


def template_name(period: str) -> str:
    return f"Manual_Entries_Template_{period}.xlsx"


def build(period: str, rows: list[dict], usd_rate=None, budget_usd_rate=None) -> bytes:
    """The template workbook for `period` (YYYY-MM). `rows` are the values to show, as SQL's mis.usp_manual_input_values returns them
    ({input_key, amount, set_id, origin, carried_from, source_file, loaded_by, loaded_utc}), already re-dated to `period`; [] = blank.
    `budget_usd_rate` (V0030, 2026-11-21): the FIXED Budget-side rate, separate from `usd_rate` (that month's Actual rate) --
    client feedback PL USD item 1. Defaults to reading ref.parameter directly (pipeline.budget_usd_rate()) since it is a single,
    server-side fixed assumption, not something each caller needs to supply."""
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period or ""):
        raise ValueError("period must be YYYY-MM")
    if budget_usd_rate in (None, ""):
        try:
            budget_usd_rate = pipeline.budget_usd_rate()
        except Exception:  # noqa: BLE001 - SQL unreachable: leave it blank (shown as N/A), never a guess
            budget_usd_rate = None
    with open(_CONFIG, encoding="utf-8") as f:
        cfg = json.load(f)
    wf4p = {
        "poc_hardcodes": {k: v for k, v in cfg["poc_hardcodes"].items() if isinstance(v, dict)},
        "pl_inr_line_defs": _line_defs(cfg),
        "pl_inr_current_period": period,
        "pl_inr_fiscal_year_periods": [period],                      # CURRENT MONTH ONLY: no earlier or later month rows
        "pl_usd_rate_history": {period: usd_rate} if usd_rate not in (None, "") else {},
        "pl_usd_current_rate": usd_rate if usd_rate not in (None, "") else None,
        "pl_usd_budget_rate": float(budget_usd_rate) if budget_usd_rate not in (None, "") else None,
        "manual_entries": [{**r, "reporting_period": period} for r in rows],
    }
    plan = me.plan(wf4p, plant.LABELS)
    plan["period_suffix"] = (f"   |   CURRENT MONTH ONLY: enter {month_name(period)} values. "
                             "Earlier months are already saved and are not uploaded again.")
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    me.write(wb, plan)
    wb.close()
    return buf.getvalue()
