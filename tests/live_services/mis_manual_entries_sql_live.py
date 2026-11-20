"""LIVE test (not part of the offline suite -- it needs SQL Server and WRITES test rows). Run on demand:
    python -m pytest tests/live_services/mis_manual_entries_sql_live.py -q

Manual Entries persistence against the REAL pilot SQL database (MedreichMIS_Dev), through the same code the Finance UI uses
(tools/mis_tester_ui/manual_store.py -> mis.usp_manual_entry_* / ctl.manual_entry, V0024/R__24).

Controlled test data only: every test works in its OWN fresh reporting period with a year >= 2100 (never a real period, never the same as a
previous run). ctl.manual_entry is append-only, so these rows stay behind as clearly-marked test history; nothing real is read or changed.
Skipped (visibly) when SQL Server or the ODBC driver is not reachable -- it is then NOT validated, see the report.

Each manual_store call opens a NEW database connection, so 'close the UI, restart, reopen' is exercised at the data layer here; the
full stop/start of the real services is the executed scenario recorded in docs/migration/pilot-environment-and-manual-entries.md."""
from __future__ import annotations

import os
import random
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
UI = os.path.join(ROOT, "tools", "mis_tester_ui")
for p in (os.path.join(ROOT, "services", "mis_workbook_builder"), ROOT, UI, os.path.join(ROOT, "tests")):
    sys.path.insert(0, p)

try:
    import manual_store as M  # noqa: E402
    M._call("SELECT 1 AS ok")
    _SQL = True
except Exception as _e:  # noqa: BLE001
    _SQL, _WHY = False, f"{type(_e).__name__}: {str(_e)[:90]}"

pytestmark = pytest.mark.skipif(not _SQL, reason="pilot SQL Server / ODBC not reachable on this machine")

KEY_IC, KEY_MEIJI = "sales_promotion_ic_lakh", "meiji_sales_lakh"


def _fresh_period():
    return f"{random.randint(2100, 9990)}-{random.randint(1, 12):02d}"


@pytest.fixture()
def pa():
    return _fresh_period()


@pytest.fixture()
def pb():
    return _fresh_period()


def _form(view_rows, **by_key):
    """A submitted form: every input echoed as shown, with the given skey=value overrides."""
    f = {f"v_{r['idx']}": ("" if r["value"] is None else str(r["value"])) for r in view_rows}
    for skey, val in by_key.items():
        idx = next(r["idx"] for r in view_rows if r["skey"] == skey)
        f[f"v_{idx}"] = str(val)
    return f


def _get(period, skey):
    return next(r for r in M.view(period) if r["skey"] == skey)


class TestSaveAndReopen:
    def test_saved_value_is_there_when_the_period_is_reopened(self, pa):
        assert _get(pa, KEY_IC)["status"] == "Default - not saved"
        res = M.save(pa, _form(M.view(pa), **{KEY_IC: 410.5}))
        assert res["saved"] == 1 and not res["errors"]
        r = _get(pa, KEY_IC)                                   # a brand-new connection = a reopened/restarted application
        assert r["value"] == pytest.approx(410.5) and r["status"] == "Draft (v1)"
        assert r["saved"]["entered_by"] and "no authentication" in r["saved"]["identity_basis"]

    def test_untouched_defaults_are_not_persisted(self, pa):
        res = M.save(pa, _form(M.view(pa)))
        assert res["saved"] == 0 and all(r["saved"] is None for r in M.view(pa))

    def test_same_value_saved_twice_creates_no_new_version(self, pa):
        M.save(pa, _form(M.view(pa), **{KEY_IC: 410.5}))
        M.save(pa, _form(M.view(pa), **{KEY_IC: 410.5}))
        assert [h["version_no"] for h in M.history(pa, KEY_IC)] == [1]


class TestPeriodIsolation:
    def test_two_periods_hold_independent_values(self, pa, pb):
        M.save(pa, _form(M.view(pa), **{KEY_IC: 111}))
        assert _get(pb, KEY_IC)["status"] == "Default - not saved"          # opening B does not inherit A
        M.save(pb, _form(M.view(pb), **{KEY_IC: 222}))
        assert _get(pa, KEY_IC)["value"] == pytest.approx(111) and _get(pb, KEY_IC)["value"] == pytest.approx(222)
        M.save(pb, _form(M.view(pb), **{KEY_IC: 333}))                      # changing B ...
        assert _get(pa, KEY_IC)["value"] == pytest.approx(111)              # ... never touches A

    def test_payload_range_returns_each_period_separately(self, pa):
        M.save(pa, _form(M.view(pa), **{KEY_IC: 5}))
        rows = M._call("EXEC mis.usp_manual_entry_get @fy_start_period=?, @through_period=?", (pa, pa))
        assert {r["reporting_period"] for r in rows} == {pa}


class TestAuditHistory:
    def test_changing_a_draft_keeps_every_version(self, pa):
        for v in (100, 150, 175):
            M.save(pa, _form(M.view(pa), **{KEY_IC: v}))
        h = M.history(pa, KEY_IC)
        assert [(x["version_no"], float(x["amount"])) for x in h] == [(1, 100.0), (2, 150.0), (3, 175.0)]
        assert all(x["entered_by"] and x["created_utc"] for x in h)

    def test_clearing_a_value_is_recorded_as_a_blank_not_a_deletion(self, pa):
        M.save(pa, _form(M.view(pa), **{KEY_MEIJI: 50}))
        M.save(pa, _form(M.view(pa), **{KEY_MEIJI: ""}))
        h = M.history(pa, KEY_MEIJI)
        assert h[-1]["amount"] is None and h[-1]["action"] == "CLEARED" and float(h[0]["amount"]) == 50.0
        assert _get(pa, KEY_MEIJI)["value"] is None                         # shown blank, NOT the 117 default


class TestApprovedValuesAreNotSilentlyOverwritten:
    def _approved(self, pa):
        M.save(pa, _form(M.view(pa), **{KEY_IC: 100}))
        assert M.approve(pa) == 1
        assert _get(pa, KEY_IC)["status"] == "Approved (v2)"

    def test_overwrite_is_refused_and_the_value_is_unchanged(self, pa):
        self._approved(pa)
        res = M.save(pa, _form(M.view(pa), **{KEY_IC: 999}))
        assert res["saved"] == 0 and any("APPROVED" in e for e in res["errors"])
        assert _get(pa, KEY_IC)["value"] == pytest.approx(100) and len(M.history(pa, KEY_IC)) == 2

    def test_supersede_needs_a_reason_and_returns_to_draft(self, pa):
        self._approved(pa)
        res = M.save(pa, _form(M.view(pa), **{KEY_IC: 999}), supersede=True, reason="")
        assert res["saved"] == 0 and any("reason" in e for e in res["errors"])
        res = M.save(pa, _form(M.view(pa), **{KEY_IC: 999}), supersede=True, reason="Finance corrected the booking")
        assert res["saved"] == 1
        h = M.history(pa, KEY_IC)
        assert h[-1]["action"] == "SUPERSEDE" and h[-1]["entry_status"] == "DRAFT" and h[-1]["change_reason"] == "Finance corrected the booking"
        assert float(h[0]["amount"]) == 100.0                                # the approved original is still in the history

    def test_the_database_itself_refuses_a_direct_overwrite(self, pa):
        self._approved(pa)
        with pytest.raises(M.ManualError, match="APPROVED"):
            M._call("EXEC mis.usp_manual_entry_save @reporting_period=?, @input_key=?, @amount=?, @entered_by=?, @identity_basis=?",
                    (pa, KEY_IC, 1, "x", "test"))


class TestCarryForward:
    def test_nothing_is_carried_until_the_user_confirms_specific_values(self, pa, pb):
        M.save(pa, _form(M.view(pa), **{KEY_IC: 70, KEY_MEIJI: 80}))
        prop = {p["skey"]: p for p in M.carry_proposal(pa, pb)}
        assert {KEY_IC, KEY_MEIJI} <= set(prop) and _get(pb, KEY_IC)["status"] == "Default - not saved"      # proposing writes nothing
        res = M.carry_confirm(pa, pb, [KEY_IC])                              # confirm ONE of the two
        assert [(r["input_key"], r["outcome"]) for r in res] == [(KEY_IC, "CARRIED")]
        assert _get(pb, KEY_IC)["value"] == pytest.approx(70) and _get(pb, KEY_MEIJI)["status"] == "Default - not saved"

    def test_carry_is_recorded_with_its_source_and_arrives_as_draft(self, pa, pb):
        M.save(pa, _form(M.view(pa), **{KEY_IC: 70}))
        M.carry_confirm(pa, pb, [KEY_IC])
        h = M.history(pb, KEY_IC)[-1]
        assert h["action"] == "CARRIED_FORWARD" and h["entry_status"] == "DRAFT" and h["carried_from_period"] == pa and h["carried_from_version"] == 1

    def test_an_approved_target_is_never_touched(self, pa, pb):
        M.save(pa, _form(M.view(pa), **{KEY_IC: 70}))
        M.save(pb, _form(M.view(pb), **{KEY_IC: 5}))
        M.approve(pb)
        assert next(p for p in M.carry_proposal(pa, pb) if p["skey"] == KEY_IC)["blocked"] is True
        res = M.carry_confirm(pa, pb, [KEY_IC])
        assert res[0]["outcome"] == "SKIPPED_TARGET_APPROVED" and _get(pb, KEY_IC)["value"] == pytest.approx(5)

    def test_same_period_and_empty_selection_are_refused(self, pa):
        with pytest.raises(M.ManualError):
            M.carry_proposal(pa, pa)
        with pytest.raises(M.ManualError):
            M.carry_confirm(pa, _fresh_period(), [])


class TestBuilderGetsTheSavedValuesFromSql:
    def test_sql_payload_shape_drives_the_sheet(self, pa):
        """The exact JSON columns SQL returns (mis.usp_manual_entry_get) feed the builder's plan() -- saved value wins, default otherwise."""
        import mis_wf6a_manual_entries as me
        import mis_wf6a_plant_sheets as plant
        from test_mis_wf6a_pl_statements import _payload
        M.save(pa, _form(M.view(pa), **{KEY_IC: 421.25}))
        rows = M._call("EXEC mis.usp_manual_entry_get @fy_start_period=?, @through_period=?", (pa, pa))
        p = _payload("2026-07")
        p["pl_inr_current_period"] = pa
        p["manual_entries"] = [{**r, "amount": float(r["amount"]) if r["amount"] is not None else None,
                                "first_entered_utc": str(r["first_entered_utc"]), "last_updated_utc": str(r["last_updated_utc"])} for r in rows]
        plan = me.plan(p, plant.LABELS)
        r = next(x for x in plan["rows"] if x.get("skey") == KEY_IC)
        assert r["amount"] == pytest.approx(421.25) and r["status"].startswith("Saved (draft) v1")
        assert plan["refs"]["hardcode:" + KEY_IC][1] == pytest.approx(421.25)
