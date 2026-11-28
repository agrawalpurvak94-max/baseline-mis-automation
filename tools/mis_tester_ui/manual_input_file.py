"""Reads the completed 'Manual Entries' tab Finance uploads for ONE reporting month (wired into the Finance UI 2026-11-20).

CURRENT MONTH ONLY. The file must be for the reporting period it is uploaded against, and may carry only that month's own entries:
  * the year-to-date amounts as at that month (the nine required inputs, the optional per-plant COGS and Japan carve-out), and
  * that month's Sales Register Exports re-allocation (`exports_realloc:<plant>:<that month>`).
An entry for a FUTURE month is refused. An entry for an EARLIER month is refused too unless it simply repeats what SQL already holds (the
full workbook tab lists every month of the year for context), in which case it is ignored - earlier months are kept in SQL and are never
re-uploaded.

The tab is read by HEADER NAME and by INPUT KEY, never by cell address, so Finance can add a comment or move a column without breaking
it. Nothing here calculates anything: it checks the file and hands the values to SQL (mis.usp_manual_input_load), which validates them
again and stores them as one immutable input set for the reporting period.

Pure file logic: no database, no network. Covered by tests/test_mis_manual_input_file.py and tests/test_mis_manual_upload.py.
"""
from __future__ import annotations

import hashlib
import io
import math
import re

from openpyxl import load_workbook

SHEET = "Manual Entries"
KEY_HEADER = "Input key"
AMOUNT_HEADER = "Amount"
PERIOD_RE = re.compile(r"Reporting period:\s*(\d{4}-(0[1-9]|1[0-2]))")
MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
# Must equal the builder's REQUIRED set (services/mis_workbook_builder/mis_wf6a_manual_entries.py LABELS). Pinned by a test.
REQUIRED_KEYS = frozenset({
    "manpower_reclass_lakh", "sales_promotion_ic_lakh", "intercompany_sales_usd_lakh", "meiji_sales_lakh",
    "adj_ay13_lakh", "adj_ay22_lakh", "adj_ay27_residual_lakh", "adj_ay33_lakh", "other_income_gl_adj_lakh",
})
RECLASS_KEYS = frozenset({"reclass_cogs_direct_lakh", "reclass_lab_lakh", "reclass_forwarding_lakh", "reclass_rd_expenses_lakh"})  # = builder RECLASS_LABELS (pinned by a test)
# Plant wise Exp typed adjustments (client feedback 2026-11-24): a fixed key list, same shape as RECLASS_KEYS, no plant/month part
# in the key itself (both are Unit-7-specific; the plant is in the label, not the key, same convention as the reclass_* family).
PLANT_EXP_KEYS = frozenset({"plant_exp:facility_maint_unit7", "plant_exp:depreciation_unit7"})
# PL INR line adjustments (Manual Entries section E, 2026-11-26): one optional key per PL INR DETAIL line that had no manual input. Fixed list
# = the `adj_pl_*` entries of wf4_report_config.json poc_hardcodes (= builder mis_wf6a_manual_entries.pl_adj_key; pinned by a test).
PL_ADJ_KEYS = frozenset({
    "adj_pl_direct_sales_inr_lakh",
    "adj_pl_direct_sales_usd_lakh",
    "adj_pl_ooi_rd_lakh",
    "adj_pl_ooi_toll_lakh",
    "adj_pl_ooi_export_lakh",
    "adj_pl_ooi_other_lakh",
    "adj_pl_ooi_rmpm_lakh",
    "adj_pl_mfg_energy_lakh",
    "adj_pl_mfg_facility_lakh",
    "adj_pl_mfg_consumables_lakh",
    "adj_pl_mfg_conversion_lakh",
    "adj_pl_sga_communication_lakh",
    "adj_pl_sga_utilities_lakh",
    "adj_pl_sga_legal_lakh",
    "adj_pl_sga_admin_lakh",
    "adj_pl_sga_travelling_lakh",
    "adj_pl_amortisation_lakh",
    "adj_pl_fin_interest_lakh",
    "adj_pl_fin_bank_charges_lakh",
    "adj_pl_fin_fe_lakh",
    "adj_pl_tax_lakh",
    # Client feedback (2026-11-28): a dedicated section-E override for 6 lines that already had a different,
    # shared manual adjustment (manpower reclass / asset-sale reclass / Sales Promotion IC netting / other-income
    # GL adjustment) -- additive, on top of the existing one, not a replacement for it.
    "adj_pl_mfg_manpower_lakh",
    "adj_pl_mfg_admin_lakh",
    "adj_pl_sga_manpower_lakh",
    "adj_pl_sga_sales_promo_lakh",
    "adj_pl_other_non_op_income_lakh",
    "adj_pl_extraordinary_expenses_lakh",
})
OPTIONAL_PREFIXES = ("cogs_rmpm:", "cogs_other:", "japan:", "exports_realloc:", "reclass_", "qty:", "plant_exp:", "adj_pl_")
MAX_ABS_LAKH = 1.0e8          # sanity bound (INR 10 trillion); decimal(19,6) in SQL holds far more, but nothing real is near it
HISTORY_TOLERANCE = 1e-6


def _known_lists():
    """(plants, japan lines, qty lines) from the builder's own tables, so a key is checked against what the tab can actually render."""
    try:
        import mis_wf6a_manual_entries as me
        import mis_wf6a_plant_sheets as plant
        return list(plant.LABELS), [k for k, _ in me.JAPAN_LINES], [k for k, _ in me.QTY_LINES]
    except Exception:  # noqa: BLE001 - structural key checks degrade to prefix checks; SQL still validates
        return None, None, None


def key_problem(k: str, plants=None, japan=None, qty=None) -> str | None:
    """None when `k` is a key the engine knows, else why not. `plants`/`japan`/`qty` None = only the prefix is checked."""
    if k in REQUIRED_KEYS:
        return None
    if not k.startswith(OPTIONAL_PREFIXES):
        return "unknown input key"
    if k.startswith("reclass_"):                                  # typed reclass: a fixed key list, no plant / month part
        return None if k in RECLASS_KEYS else "unknown typed-reclass key"
    if k.startswith("adj_pl_"):                                   # PL INR line adjustment: a fixed key list, same shape
        return None if k in PL_ADJ_KEYS else "unknown PL INR adjustment key"
    if k.startswith("plant_exp:"):                                # Plant wise Exp typed adjustment: a fixed key list, same shape
        return None if k in PLANT_EXP_KEYS else "unknown Plant wise Exp adjustment key"
    kind, _, rest = k.partition(":")
    if kind in ("cogs_rmpm", "cogs_other"):
        return None if (plants is None or rest in plants) else f"'{rest}' is not a known plant"
    if kind == "japan":
        return None if (japan is None or rest in japan) else f"'{rest}' is not a known Japan line"
    if kind == "qty":
        return None if (qty is None or rest in qty) else f"'{rest}' is not a known quantity line"
    plant_name, _, month = rest.partition(":")                    # exports_realloc:<plant>:<YYYY-MM>
    if not MONTH_RE.match(month):
        return "the month must be written YYYY-MM"
    if plants is not None and (plant_name not in plants or plant_name == "CO"):
        return f"'{plant_name}' is not a plant that receives a re-allocation (CO is derived)"
    return None


def realloc_month(k: str) -> str | None:
    """the month a Sales Register re-allocation key belongs to, or None for any other key"""
    if not k.startswith("exports_realloc:"):
        return None
    month = k.rsplit(":", 1)[-1]
    return month if MONTH_RE.match(month) else None


def parse(b: bytes, expected_period: str, history: dict | None = None) -> dict:
    """-> {"ok", "errors", "warnings", "info", "values": [{"key", "amount", "cell"}], "ignored_history", "period", "sha256", "bytes"}.

    `expected_period` is the reporting month (YYYY-MM) the file is uploaded for; a workbook for another month is refused.
    `history` = {input_key: amount} of the Sales Register re-allocation SQL already holds for EARLIER months (None = nothing on file)."""
    history = history or {}
    out = {"ok": False, "errors": [], "warnings": [], "info": [], "values": [], "ignored_history": [], "period": None,
           "sha256": hashlib.sha256(b).hexdigest(), "bytes": len(b)}
    if not MONTH_RE.match(expected_period or ""):
        out["errors"].append("The reporting month must be chosen as YYYY-MM.")
        return out
    try:
        wb = load_workbook(io.BytesIO(b), read_only=True, data_only=True)
    except Exception as e:  # noqa: BLE001
        out["errors"].append(f"Manual Entries file: it could not be opened as an Excel workbook ({type(e).__name__}).")
        return out
    if SHEET not in wb.sheetnames:
        out["errors"].append(f"Manual Entries file: there is no '{SHEET}' tab. Use the Manual Entries template (or the workbook produced by this engine) and fill its Manual Entries tab.")
        wb.close()
        return out
    ws = wb[SHEET]
    rows = list(ws.iter_rows(values_only=True))
    wb.close()

    # reporting period, from the note line the engine writes at the top of the tab
    for r in rows[:4]:
        for cell in r:
            m = PERIOD_RE.search(str(cell)) if cell is not None else None
            if m:
                out["period"] = m.group(1)
                break
        if out["period"]:
            break
    if not out["period"]:
        out["errors"].append("Manual Entries file: the 'Reporting period: YYYY-MM' line is missing from the tab. Use the Manual Entries template.")
    elif out["period"] != expected_period:
        out["errors"].append(f"Manual Entries file is for {out['period']}, but you are uploading for {expected_period}. "
                             f"Upload the file for {expected_period}, or choose {out['period']} as the reporting month.")

    # header row: the row that carries both headers, found by text
    hdr_idx = key_col = amt_col = None
    for i, r in enumerate(rows):
        texts = [str(c).strip() if c is not None else "" for c in r]
        if KEY_HEADER in texts and AMOUNT_HEADER in texts:
            hdr_idx, key_col, amt_col = i, texts.index(KEY_HEADER), texts.index(AMOUNT_HEADER)
            break
    if hdr_idx is None:
        out["errors"].append(f"Manual Entries file: the tab has no '{KEY_HEADER}' and '{AMOUNT_HEADER}' header row. "
                             "Use the Manual Entries template or a workbook produced by this engine version.")
        return out

    plants, japan, qty = _known_lists()
    seen: dict[str, str] = {}
    future, earlier_changed = [], []
    for i in range(hdr_idx + 1, len(rows)):
        r = rows[i]
        key = str(r[key_col]).strip() if key_col < len(r) and r[key_col] is not None else ""
        if not key:
            continue
        cell = f"{_col_letter(amt_col)}{i + 1}"
        raw = r[amt_col] if amt_col < len(r) else None
        if raw is None or (isinstance(raw, str) and raw.strip() == ""):
            amount = None
        elif isinstance(raw, bool):
            out["errors"].append(f"{cell} ({key}): the amount must be a number, not a true/false value.")
            continue
        elif isinstance(raw, (int, float)):
            amount = float(raw)
            if not math.isfinite(amount):
                out["errors"].append(f"{cell} ({key}): the amount is not a finite number.")
                continue
            if abs(amount) > MAX_ABS_LAKH:
                out["errors"].append(f"{cell} ({key}): {amount:g} is outside the plausible range (INR lakh, at most {MAX_ABS_LAKH:g}).")
                continue
        else:
            out["errors"].append(f"{cell} ({key}): '{raw}' is not a number. Type the amount as a number (no text, no units).")
            continue
        problem = key_problem(key, plants, japan, qty)
        if problem:
            out["errors"].append(f"{cell}: input key '{key}' - {problem}. Do not edit the 'Input key' column.")
            continue
        if key in seen:
            out["errors"].append(f"{cell}: input key '{key}' appears more than once (also at {seen[key]}).")
            continue
        seen[key] = cell

        month = realloc_month(key)
        if month and month > expected_period:                          # a future month is never accepted
            future.append(f"{cell} ({key})")
            continue
        if month and month < expected_period:                          # history: SQL keeps it; an upload can only repeat it
            held = history.get(key)
            same = (amount is None) or (held is not None and abs(float(held) - amount) <= HISTORY_TOLERANCE)
            if same:
                out["ignored_history"].append(key)
            else:
                earlier_changed.append(f"{cell} ({key}): {amount:g} (SQL holds {'nothing' if held is None else f'{float(held):g}'})")
            continue
        out["values"].append({"key": key, "amount": amount, "cell": cell})

    if future:
        out["errors"].append(f"Manual Entries are for the current month only. These entries are for a month AFTER {expected_period} and cannot be "
                             "uploaded: " + "; ".join(future) + ".")
    if earlier_changed:
        out["errors"].append(f"Earlier months are already saved in SQL and cannot be changed by a {expected_period} upload. Remove or restore these entries "
                             "(to correct an earlier month, supersede that month's report and upload that month): " + "; ".join(earlier_changed) + ".")
    if out["ignored_history"]:
        out["info"].append(f"{len(out['ignored_history'])} earlier-month Sales Register re-allocation row(s) in the file only repeat what SQL already "
                           "holds; they were not re-loaded.")

    missing = sorted(k for k in REQUIRED_KEYS if k not in seen)
    if missing:
        out["errors"].append("Manual Entries file: these required inputs are missing from the tab: " + ", ".join(missing) + ".")
    blank_required = sorted(v["key"] for v in out["values"] if v["key"] in REQUIRED_KEYS and v["amount"] is None)
    if blank_required:
        out["errors"].append("These required inputs are blank - type 0 if there is none: " + ", ".join(blank_required) + ".")
    optional_blank = [v["key"] for v in out["values"] if v["key"].startswith(OPTIONAL_PREFIXES) and v["amount"] is None]
    if optional_blank:
        out["info"].append(f"{len(optional_blank)} optional input(s) are blank (shown as N/A on the plant sheets).")   # routine, not a warning: no acknowledgement needed

    out["ok"] = not out["errors"]
    return out


def _col_letter(i0: int) -> str:
    n, s = i0 + 1, ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s
