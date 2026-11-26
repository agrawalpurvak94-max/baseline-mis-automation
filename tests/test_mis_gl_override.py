"""Offline tests for the Finance-facing GL Classification tab (2026-11-26): tools/mis_tester_ui/gl_override_store.py.
NO database: `FakeSql` replaces pipeline.sql_rows / sql_call. The stored procedures themselves
(mis.usp_gl_override_add / _retire / _lookup / _history / _list_active, R__29) and the R__12/R__13/R__15 join
behaviour are proven against the real database separately (SQL smoke / live services), never here.
"""
from __future__ import annotations

import sys

import pytest

from conftest import REPO

sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "tools" / "mis_tester_ui"))
sys.path.insert(0, str(REPO / "services" / "mis_workbook_builder"))

import pipeline  # noqa: E402
import gl_override_store as store  # noqa: E402


class FakeSql:
    def __init__(self):
        self.active = {}
        self.history = []
        self.next_id = 1

    def sql_rows(self, sql, params=()):
        if "usp_gl_override_list_active" in sql:
            return list(self.active.values())
        if "usp_gl_override_history" in sql:
            gl = params[0]
            return [h for h in reversed(self.history) if gl is None or h["gl"] == gl]
        if "usp_gl_override_lookup" in sql:
            gl, cocd = params
            row = self.active.get((gl, cocd))
            return [{"source": "OVERRIDE (active)", "side": row["gl_class"], "main_grouping": row["main_grouping"],
                    "grouping_name": row.get("grouping_name") or row.get("mapping_name"), "extra": None}] if row else []
        raise AssertionError("unexpected SQL in an offline test: " + sql)

    def sql_call(self, sql, params=()):
        if "usp_gl_override_add" in sql:
            gl, cocd, gl_class, main, grouping, sched, mapping, resp, status, actor, reason = params
            if (gl, cocd) in self.active:
                raise RuntimeError("mis.usp_gl_override_add: an active classification already exists for this GL and company code - retire it first, then add the correction. [50973]")
            oid = self.next_id
            self.next_id += 1
            row = {"override_id": oid, "gl": gl, "company_code": cocd, "gl_class": gl_class, "main_grouping": main,
                   "grouping_name": grouping, "schedule_name": sched, "mapping_name": mapping, "responsible": resp,
                   "status": status, "added_by": actor, "reason": reason, "added_utc": "2026-11-26 09:00:00"}
            self.active[(gl, cocd)] = row
            self.history.append({**row, "action": "ADDED"})
            return [{"override_id": oid, "gl": gl, "company_code": cocd}]
        if "usp_gl_override_retire" in sql:
            oid, actor, reason = params
            row = next((r for r in self.active.values() if r["override_id"] == oid), None)
            if not row:
                raise RuntimeError("mis.usp_gl_override_retire: no active override with this id was found. [50974]")
            del self.active[(row["gl"], row["company_code"])]
            self.history.append({**row, "action": "RETIRED", "actor": actor, "reason": reason})
            return [{"override_id": oid, "gl": row["gl"], "company_code": row["company_code"]}]
        if "usp_gl_override_edit" in sql:
            oid, gl_class, main, grouping, sched, mapping, resp, status, actor, reason = params
            old = next((r for r in self.active.values() if r["override_id"] == oid), None)
            if not old:
                raise RuntimeError("mis.usp_gl_override_edit: no active override with this id was found. [50975]")
            del self.active[(old["gl"], old["company_code"])]
            self.history.append({**old, "action": "RETIRED", "actor": actor, "reason": "Edited: " + reason})
            new_oid = self.next_id
            self.next_id += 1
            new_row = {"override_id": new_oid, "gl": old["gl"], "company_code": old["company_code"], "gl_class": gl_class,
                       "main_grouping": main, "grouping_name": grouping, "schedule_name": sched, "mapping_name": mapping,
                       "responsible": resp, "status": status, "added_by": actor, "reason": reason, "added_utc": "2026-11-26 10:00:00"}
            self.active[(old["gl"], old["company_code"])] = new_row
            self.history.append({**new_row, "action": "ADDED"})
            return [{"override_id": new_oid, "gl": old["gl"], "company_code": old["company_code"], "replaced_override_id": oid}]
        raise AssertionError("unexpected SQL in an offline test: " + sql)


@pytest.fixture
def fake(monkeypatch):
    f = FakeSql()
    monkeypatch.setattr(pipeline, "sql_rows", f.sql_rows)
    monkeypatch.setattr(pipeline, "sql_call", f.sql_call)
    monkeypatch.setattr(pipeline, "actor", lambda: ("TESTDOMAIN\\finance_user", "Windows identity"))
    return f


class TestAdd:
    def test_a_pl_classification_requires_a_grouping(self, fake):
        with pytest.raises(store.GlOverrideError, match="Grouping is required"):
            store.add(5501990, "1000", "PL", "Tax", None, None, None, None, "PROVISIONAL", "New GL first seen 2026-11 RAW TB")

    def test_a_bs_classification_requires_a_mapping_name(self, fake):
        with pytest.raises(store.GlOverrideError, match="Mapping name is required"):
            store.add(2000500, "1000", "BS", "Current Assets", None, None, None, None, "PROVISIONAL", "New BS GL this month")

    def test_a_short_reason_is_refused(self, fake):
        with pytest.raises(store.GlOverrideError, match="reason is required"):
            store.add(5501990, "1000", "PL", "Tax", "Tax", None, None, None, "PROVISIONAL", "x")

    def test_a_valid_pl_add_is_recorded_active_and_in_history(self, fake):
        store.add(5501990, "1000", "PL", "Tax", "Tax", None, None, None, "PROVISIONAL",
                  "New GL first seen in the 2026-11 RAW TB; Finance treats it as Tax like the adjacent GL 5502000.")
        active = store.list_active()
        assert len(active) == 1 and active[0]["gl"] == 5501990 and active[0]["grouping_name"] == "Tax"
        hist = store.history()
        assert len(hist) == 1 and hist[0]["action"] == "ADDED"

    def test_a_bs_add_clears_the_pl_only_fields(self, fake):
        store.add(2000500, "1000", "BS", "Current Assets", None, None, "Current Assets - Other", "Finance Team",
                  "PROVISIONAL", "New BS GL this month, classified as Current Assets per Finance.")
        row = fake.active[(2000500, "1000")]
        assert row["mapping_name"] == "Current Assets - Other" and row["responsible"] == "Finance Team"

    def test_adding_a_duplicate_active_gl_is_refused(self, fake):
        store.add(5501990, "1000", "PL", "Tax", "Tax", None, None, None, "PROVISIONAL", "First classification of this GL.")
        with pytest.raises(store.GlOverrideError, match="retire it first"):
            store.add(5501990, "1000", "PL", "Tax", "Interim Dividend", None, None, None, "PROVISIONAL", "Trying to reclassify directly.")

    def test_an_invalid_gl_class_is_refused_before_any_sql_call(self, fake):
        with pytest.raises(store.GlOverrideError, match="BS or PL"):
            store.add(5501990, "1000", "XX", "Tax", "Tax", None, None, None, "PROVISIONAL", "Bad side value.")
        assert not fake.active


class TestRetire:
    def test_retiring_an_active_override_removes_it_from_the_active_list_but_keeps_it_in_history(self, fake):
        store.add(5501990, "1000", "PL", "Tax", "Tax", None, None, None, "PROVISIONAL", "First classification of this GL.")
        oid = fake.active[(5501990, "1000")]["override_id"]
        store.retire(oid, "Finance corrected the classification after review.")
        assert store.list_active() == []
        hist = store.history()
        assert len(hist) == 2 and hist[0]["action"] == "RETIRED" and hist[1]["action"] == "ADDED"

    def test_retiring_requires_a_reason(self, fake):
        store.add(5501990, "1000", "PL", "Tax", "Tax", None, None, None, "PROVISIONAL", "First classification of this GL.")
        oid = fake.active[(5501990, "1000")]["override_id"]
        with pytest.raises(store.GlOverrideError, match="reason is required"):
            store.retire(oid, "")

    def test_retiring_an_unknown_id_is_refused(self, fake):
        with pytest.raises(store.GlOverrideError, match="no active override"):
            store.retire(999, "Trying to delete something that does not exist.")

    def test_after_retiring_a_gl_can_be_re_added(self, fake):
        store.add(5501990, "1000", "PL", "Tax", "Tax", None, None, None, "PROVISIONAL", "First classification of this GL.")
        oid = fake.active[(5501990, "1000")]["override_id"]
        store.retire(oid, "Reclassifying after Finance review.")
        store.add(5501990, "1000", "PL", "Tax", "Interim Dividend", None, None, None, "CONFIRMED",
                  "Corrected classification per Finance confirmation.")
        assert store.list_active()[0]["grouping_name"] == "Interim Dividend"


class TestEdit:
    def test_correcting_a_mistyped_main_grouping_keeps_the_same_gl(self, fake):
        store.add(5501990, "1000", "PL", "Sales", "Sales", None, None, None, "PROVISIONAL", "Entered by mistake as Sales.")
        oid = fake.active[(5501990, "1000")]["override_id"]
        store.edit(oid, "PL", "Tax", "Tax", None, None, None, "CONFIRMED", "Should have been Tax, not Sales.")
        active = store.list_active()
        assert len(active) == 1 and active[0]["gl"] == 5501990 and active[0]["main_grouping"] == "Tax"
        assert active[0]["status"] == "CONFIRMED"

    def test_editing_switches_the_bs_pl_side_and_clears_the_other_sides_fields(self, fake):
        store.add(5501990, "1000", "PL", "Tax", "Tax", None, None, None, "PROVISIONAL", "First classification.")
        oid = fake.active[(5501990, "1000")]["override_id"]
        store.edit(oid, "BS", "Current Assets", None, None, "Current Assets - Other", "Finance", "PROVISIONAL",
                  "Was wrongly classified as PL; it is a BS GL.")
        row = fake.active[(5501990, "1000")]
        assert row["gl_class"] == "BS" and row["mapping_name"] == "Current Assets - Other" and row["grouping_name"] is None

    def test_editing_records_both_the_old_and_new_values_in_history_with_the_edit_marked(self, fake):
        store.add(5501990, "1000", "PL", "Sales", "Sales", None, None, None, "PROVISIONAL", "Entered by mistake as Sales.")
        oid = fake.active[(5501990, "1000")]["override_id"]
        store.edit(oid, "PL", "Tax", "Tax", None, None, None, "CONFIRMED", "Should have been Tax, not Sales.")
        hist = store.history(5501990)
        assert len(hist) == 3
        assert hist[0]["action"] == "ADDED" and hist[0]["main_grouping"] == "Tax"
        assert hist[1]["action"] == "RETIRED" and hist[1]["main_grouping"] == "Sales" and "Edited:" in hist[1]["reason"]
        assert hist[2]["action"] == "ADDED" and hist[2]["main_grouping"] == "Sales"

    def test_editing_an_unknown_id_is_refused(self, fake):
        with pytest.raises(store.GlOverrideError, match="no active override"):
            store.edit(999, "PL", "Tax", "Tax", None, None, None, "PROVISIONAL", "Trying to edit something gone.")

    def test_editing_to_pl_without_a_grouping_is_refused(self, fake):
        store.add(5501990, "1000", "PL", "Tax", "Tax", None, None, None, "PROVISIONAL", "First classification.")
        oid = fake.active[(5501990, "1000")]["override_id"]
        with pytest.raises(store.GlOverrideError, match="Grouping is required"):
            store.edit(oid, "PL", "Tax", None, None, None, None, "PROVISIONAL", "Trying to drop the Grouping.")

    def test_a_short_reason_on_edit_is_refused(self, fake):
        store.add(5501990, "1000", "PL", "Tax", "Tax", None, None, None, "PROVISIONAL", "First classification.")
        oid = fake.active[(5501990, "1000")]["override_id"]
        with pytest.raises(store.GlOverrideError, match="reason is required"):
            store.edit(oid, "PL", "Tax", "Interim Dividend", None, None, None, "PROVISIONAL", "x")


class TestLookup:
    def test_lookup_of_an_unknown_gl_returns_nothing(self, fake):
        assert store.lookup(9999999) == []

    def test_lookup_of_an_active_override_shows_it(self, fake):
        store.add(5501990, "1000", "PL", "Tax", "Tax", None, None, None, "PROVISIONAL", "First classification of this GL.")
        rows = store.lookup(5501990, "1000")
        assert rows[0]["source"] == "OVERRIDE (active)" and rows[0]["main_grouping"] == "Tax"
