"""GL Classification overrides for the Finance UI (2026-11-26).

Backend: ref.gl_classification_override (V0029, lifecycle columns added by V0034) + its append-only audit table
ctl.gl_classification_override_audit. This is the Finance-facing field the project's own notes described as a
"Future Product Update, recorded not built": when a genuinely new GL appears in a live RAW TB with no row in
either frozen PL/BS classification authority, WF-2/WF-3/WF-4 would otherwise block the whole month's run. A
Finance user can classify that GL here instead of waiting on a code/SQL change from this team - the next run of
WF-2/WF-3/WF-4 picks it up automatically (R__12/R__13/R__15 LEFT JOIN this table as a fallback, `ov.is_active = 1`).

Nothing here is ever UPDATEd except the one sanctioned transition (`is_active` 1 -> 0, "retire"): every add and
every retire is also captured, unalterably, in the audit table, so "when was this GL added, by whom and why, and
what was it classified as when it was later removed" never depends on the current row still existing.

Deletion ("retire") is expected to be rare - the UI frames it that way - but is fully supported: retiring a GL's
override does not erase it from SQL, it only stops WF-2/WF-3/WF-4 from consulting it (the GL reverts to blocking
the chain again until a corrected override is added, which is the safe default).
"""
from __future__ import annotations

import re

import pipeline

GL_CLASSES = ("PL", "BS")
STATUSES = ("PROVISIONAL", "CONFIRMED")
MIN_REASON = 5
MAX_REASON = 400


class GlOverrideError(ValueError):
    """A message safe to show to the Finance user. Nothing was changed when this is raised."""


def _clean_reason(reason: str | None) -> str:
    reason = re.sub(r"\s+", " ", (reason or "")).strip()
    if len(reason) < MIN_REASON:
        raise GlOverrideError(f"A reason is required (at least {MIN_REASON} characters) so the audit trail explains why. Nothing was changed.")
    if len(reason) > MAX_REASON:
        raise GlOverrideError(f"The reason is too long (limit {MAX_REASON} characters). Nothing was changed.")
    return reason


def list_active() -> list[dict]:
    return pipeline.sql_rows("EXEC mis.usp_gl_override_list_active")


def history(gl: int | None = None) -> list[dict]:
    return pipeline.sql_rows("EXEC mis.usp_gl_override_history @gl = ?", (gl,))


def lookup(gl: int, company_code: str = "1000") -> list[dict]:
    """What the system already knows about this GL today, across every classification source (override, both
    PL/BS mapping authorities, COA) - so Finance can see whether an override is even needed, and so the
    'enter a GL code, see everything about it' requirement is answered by one call."""
    return pipeline.sql_rows("EXEC mis.usp_gl_override_lookup @gl = ?, @company_code = ?", (gl, company_code))


def add(gl: int, company_code: str, gl_class: str, main_grouping: str, grouping_name: str | None,
        schedule_name: str | None, mapping_name: str | None, responsible: str | None,
        status: str, reason: str) -> dict:
    if not gl or gl <= 0:
        raise GlOverrideError("Please enter a valid GL number. Nothing was changed.")
    company_code = (company_code or "1000").strip() or "1000"
    gl_class = (gl_class or "").strip().upper()
    if gl_class not in GL_CLASSES:
        raise GlOverrideError("Choose whether this GL is BS or PL. Nothing was changed.")
    main_grouping = (main_grouping or "").strip()
    if not main_grouping:
        raise GlOverrideError("Main grouping is required. Nothing was changed.")
    grouping_name = (grouping_name or "").strip() or None
    if gl_class == "PL" and not grouping_name:
        raise GlOverrideError("Grouping is required for a PL classification. Nothing was changed.")
    mapping_name = (mapping_name or "").strip() or None
    if gl_class == "BS" and not mapping_name:
        raise GlOverrideError("Mapping name is required for a BS classification. Nothing was changed.")
    schedule_name = (schedule_name or "").strip() or None
    responsible = (responsible or "").strip() or None
    status = (status or "PROVISIONAL").strip().upper()
    if status not in STATUSES:
        raise GlOverrideError("Status must be Provisional or Confirmed. Nothing was changed.")
    reason = _clean_reason(reason)
    who, _basis = pipeline.actor()
    try:
        rows = pipeline.sql_call(
            "EXEC mis.usp_gl_override_add @gl = ?, @company_code = ?, @gl_class = ?, @main_grouping = ?, @grouping_name = ?, "
            "@schedule_name = ?, @mapping_name = ?, @responsible = ?, @status = ?, @actor = ?, @reason = ?",
            (gl, company_code, gl_class, main_grouping, grouping_name, schedule_name, mapping_name, responsible,
             status, who, reason))
    except Exception as e:  # noqa: BLE001
        raise GlOverrideError(_sql_message(e, "usp_gl_override_add") + " Nothing was changed.") from e
    return rows[0] if rows else {}


def edit(override_id: int, gl_class: str, main_grouping: str, grouping_name: str | None,
         schedule_name: str | None, mapping_name: str | None, responsible: str | None,
         status: str, reason: str) -> dict:
    """Correct an active override (e.g. Finance mistyped the Main grouping, or picked the wrong BS/PL side). The GL and
    company code themselves are never editable here - under the hood this retires the old row and adds a new one in one
    SQL transaction (mis.usp_gl_override_edit), so the audit trail still shows exactly what changed and why."""
    if not override_id or override_id <= 0:
        raise GlOverrideError("Unknown override. Nothing was changed.")
    gl_class = (gl_class or "").strip().upper()
    if gl_class not in GL_CLASSES:
        raise GlOverrideError("Choose whether this GL is BS or PL. Nothing was changed.")
    main_grouping = (main_grouping or "").strip()
    if not main_grouping:
        raise GlOverrideError("Main grouping is required. Nothing was changed.")
    grouping_name = (grouping_name or "").strip() or None
    if gl_class == "PL" and not grouping_name:
        raise GlOverrideError("Grouping is required for a PL classification. Nothing was changed.")
    mapping_name = (mapping_name or "").strip() or None
    if gl_class == "BS" and not mapping_name:
        raise GlOverrideError("Mapping name is required for a BS classification. Nothing was changed.")
    schedule_name = (schedule_name or "").strip() or None
    responsible = (responsible or "").strip() or None
    status = (status or "PROVISIONAL").strip().upper()
    if status not in STATUSES:
        raise GlOverrideError("Status must be Provisional or Confirmed. Nothing was changed.")
    reason = _clean_reason(reason)
    who, _basis = pipeline.actor()
    try:
        rows = pipeline.sql_call(
            "EXEC mis.usp_gl_override_edit @override_id = ?, @gl_class = ?, @main_grouping = ?, @grouping_name = ?, "
            "@schedule_name = ?, @mapping_name = ?, @responsible = ?, @status = ?, @actor = ?, @reason = ?",
            (override_id, gl_class, main_grouping, grouping_name, schedule_name, mapping_name, responsible,
             status, who, reason))
    except Exception as e:  # noqa: BLE001
        raise GlOverrideError(_sql_message(e, "usp_gl_override_edit") + " Nothing was changed.") from e
    return rows[0] if rows else {}


def retire(override_id: int, reason: str) -> dict:
    if not override_id or override_id <= 0:
        raise GlOverrideError("Unknown override. Nothing was changed.")
    reason = _clean_reason(reason)
    who, _basis = pipeline.actor()
    try:
        rows = pipeline.sql_call(
            "EXEC mis.usp_gl_override_retire @override_id = ?, @actor = ?, @reason = ?",
            (override_id, who, reason))
    except Exception as e:  # noqa: BLE001
        raise GlOverrideError(_sql_message(e, "usp_gl_override_retire") + " Nothing was changed.") from e
    return rows[0] if rows else {}


def _sql_message(e: Exception, proc: str) -> str:
    msg = " ".join(str(a) for a in e.args)
    hit = re.search(rf"(mis\.{proc}:[^\[\(]+)", msg)
    if hit:
        return hit.group(1).strip()
    return "The decision could not be recorded in SQL Server."
