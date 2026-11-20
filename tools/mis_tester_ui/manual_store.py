"""Read-only view of the Manual Entries input sets (2026-11-20). Values are entered in the workbook and uploaded with the run
(manual_input_file.py -> pipeline.load_manual_set -> SQL mis.usp_manual_input_load). Nothing here writes to the database.

Labels come from the builder's own table (mis_wf6a_manual_entries.LABELS), so this page can never show a different wording from the tab.
"""
from __future__ import annotations

import sys

import pipeline

sys.path.insert(0, pipeline.REPO if hasattr(pipeline, "REPO") else "")


class ManualError(ValueError):
    """A message safe to show to the Finance user."""


def check_period(period: str) -> str:
    import re
    if not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", period or ""):
        raise ManualError("Reporting period must look like 2026-07.")
    return period


def _labels() -> dict:
    try:
        import mis_wf6a_manual_entries as me
        return {k: v[0] for k, v in me.LABELS.items()}
    except Exception:  # noqa: BLE001  - the page still works, showing the keys
        return {}


def sets(period: str) -> list[dict]:
    """Every accepted upload of the period, newest first. The newest one is the one a run uses."""
    check_period(period)
    rows = pipeline.sql_rows(
        "SELECT set_id, reporting_period, source_file, source_sha256, value_count, loaded_by, loaded_utc "
        "FROM ctl.manual_input_set WHERE reporting_period = ? ORDER BY set_id DESC", (period,))
    return rows


def view(period: str) -> list[dict]:
    """The values of the period's latest accepted set, one row per input, with the wording from the builder."""
    check_period(period)
    rows = pipeline.sql_rows("EXEC mis.usp_manual_input_values @reporting_period = ?", (period,))
    labels = _labels()
    out = []
    for r in rows:
        amt = r["amount"]
        out.append({"key": r["input_key"], "label": labels.get(r["input_key"], r["input_key"]),
                    "amount": None if amt is None else float(amt), "set_id": r["set_id"],
                    "source_file": r["source_file"], "loaded_by": r["loaded_by"], "loaded_utc": r["loaded_utc"]})
    return out
