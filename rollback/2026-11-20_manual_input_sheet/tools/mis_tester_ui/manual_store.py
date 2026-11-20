"""Manual Entries persistence for the Finance UI (pilot, 2026-11-19).  No business logic: it reads/writes the SQL procedures in
sql/repeatable/R__24_mis_manual_entry_procs.sql (table ctl.manual_entry, append-only) and merges them with the input catalogue the
builder itself uses (mis_wf6a_manual_entries.catalogue), so the form can never offer an input the workbook does not read.

Identity: the app has no login, so every write records the Windows user running it and says so (identity_basis) -- nothing invented.
The database connection is pipeline._sql_conn (the one place the app opens its connection); nothing here reads a secrets file.
"""
from __future__ import annotations

import getpass
import json
import re
from decimal import Decimal, InvalidOperation

import pipeline

IDENTITY_BASIS = "WINDOWS_USER (local app, no authentication)"
_PERIOD = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class ManualError(ValueError):
    """A message safe to show to the Finance user."""


def identity() -> tuple[str, str]:
    try:
        return getpass.getuser(), IDENTITY_BASIS
    except Exception:  # noqa: BLE001
        return "unknown", IDENTITY_BASIS + " - user name unavailable"


def check_period(period: str) -> str:
    if not _PERIOD.match(period or ""):
        raise ManualError("Reporting period must look like 2026-07.")
    return period


def _call(sql: str, params=(), fetch=True):
    conn = pipeline._sql_conn()
    try:
        cur = conn.cursor()
        try:
            cur.execute(sql, params)
            rows = []
            if fetch and cur.description:
                cols = [d[0] for d in cur.description]
                rows = [dict(zip(cols, r)) for r in cur.fetchall()]
            while cur.nextset():                       # drain, so a THROW after the first result set still surfaces
                pass
            conn.commit()
            return rows
        except Exception as e:  # noqa: BLE001
            conn.rollback()
            msg = " ".join(str(a) for a in e.args)
            m = re.search(r"\]\s*(mis\.usp_manual_entry_\w+:[^\(\[]+)", msg)
            raise ManualError(m.group(1).strip() if m else "The database refused the change: " + msg[-300:]) from e
    finally:
        conn.close()


def _catalogue(period: str) -> list[dict]:
    import mis_wf6a_manual_entries as me
    import mis_wf6a_plant_sheets as plant
    return me.catalogue(period, plant.LABELS, [period])


def view(period: str) -> list[dict]:
    """Every input of the period with its saved state: [{... catalogue fields, idx, saved: row|None, value, status}]."""
    check_period(period)
    saved = {r["input_key"]: r for r in _call("EXEC mis.usp_manual_entry_get @fy_start_period=?, @through_period=?", (period, period))}
    out = []
    for i, c in enumerate(_catalogue(period)):
        s = saved.get(c["skey"])
        if s is None:
            value, status = c["default"], ("Default - not saved" if c["default"] is not None else "Not entered")
        else:
            value = None if s["amount"] is None else float(s["amount"])
            status = ("Approved" if s["entry_status"] == "APPROVED" else "Draft") + f" (v{s['version_no']})"
        out.append({**c, "idx": i, "saved": s, "value": value, "status": status})
    return out


def _num(text: str):
    t = (text or "").replace(",", "").strip()
    if t == "":
        return None
    try:
        return Decimal(t)
    except InvalidOperation:
        raise ManualError(f"'{text}' is not a number.")


def save(period: str, form, reason: str = "", supersede: bool = False, include_defaults: bool = False) -> dict:
    """Save every input whose submitted value differs from what is currently shown (or all non-empty ones with include_defaults).
    An APPROVED value is only superseded when `supersede` is set AND a reason is given -- otherwise the database refuses and
    the message is shown. Returns {"saved": n, "unchanged": n, "errors": [..]}."""
    check_period(period)
    who, basis = identity()
    n_saved = n_same = 0
    errors = []
    for row in view(period):
        raw = form.get(f"v_{row['idx']}")
        if raw is None:
            continue
        try:
            amount = _num(raw)
        except ManualError as e:
            errors.append(f"{row['label']}: {e}")
            continue
        shown = None if row["value"] is None else Decimal(str(row["value"]))
        if row["saved"] is None and not include_defaults and amount == shown:
            n_same += 1                              # still the untouched default: nothing to persist
            continue
        try:
            res = _call("EXEC mis.usp_manual_entry_save @reporting_period=?, @input_key=?, @amount=?, @unit=?, @source_note=?, "
                        "@entered_by=?, @identity_basis=?, @change_reason=?, @supersede_approved=?",
                        (period, row["skey"], amount, row["unit"], (form.get("note") or "")[:400] or None, who, basis,
                         (reason or "")[:400] or None, 1 if supersede else 0))
            if res and res[0]["status"] == "UNCHANGED":
                n_same += 1
            else:
                n_saved += 1
        except ManualError as e:
            errors.append(f"{row['label']}: {e}")
    return {"saved": n_saved, "unchanged": n_same, "errors": errors}


def approve(period: str) -> int:
    check_period(period)
    who, basis = identity()
    r = _call("EXEC mis.usp_manual_entry_approve @reporting_period=?, @approved_by=?, @identity_basis=?", (period, who, basis))
    return int(r[0]["approved_count"]) if r else 0


def history(period: str, skey: str) -> list[dict]:
    check_period(period)
    return _call("EXEC mis.usp_manual_entry_history @reporting_period=?, @input_key=?", (period, skey))


def carry_proposal(from_period: str, to_period: str) -> list[dict]:
    """What COULD be carried: the source period's saved values, each with the target's current state. Nothing is written."""
    check_period(from_period)
    check_period(to_period)
    if from_period == to_period:
        raise ManualError("Choose a different source period.")
    src = {r["skey"]: r for r in view(from_period) if r["saved"] is not None and r["saved"]["amount"] is not None}
    tgt = {r["skey"]: r for r in view(to_period)}
    out = []
    for skey, s in src.items():
        t = tgt.get(skey)
        if t is None:
            continue                                  # an input that only exists for the source month (e.g. a monthly re-allocation)
        out.append({"skey": skey, "label": s["label"], "unit": s["unit"], "source_value": s["value"], "source_status": s["status"],
                    "target_value": t["value"], "target_status": t["status"], "blocked": (t["status"] or "").startswith("Approved")})
    return out


def carry_confirm(from_period: str, to_period: str, skeys: list[str]) -> list[dict]:
    check_period(from_period)
    check_period(to_period)
    if not skeys:
        raise ManualError("Tick at least one value to carry forward.")
    who, basis = identity()
    return _call("EXEC mis.usp_manual_entry_carry_forward @from_period=?, @to_period=?, @input_keys=?, @entered_by=?, @identity_basis=?",
                 (from_period, to_period, json.dumps(skeys), who, basis))
