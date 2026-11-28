"""Offline pins for Manual Entries section E -- PL INR adjustments (2026-11-26, owner request).

One OPTIONAL yellow input per PL INR DETAIL line that had no manual input today: key `adj_pl_<line_key>_lakh`, cumulative YTD INR lakh, signed,
ADDED to the line's engine value; blank = 0. Subtotal / KPI / zero lines and lines that already carry an input get none.
Wired three ways, all checked here without SQL, Docker or n8n: reference data (wf4_report_config.json -> generated R__14 + V0036 defaults),
the builder (Manual Entries section E + the PL INR AT formula), and the upload path (manual_input_file / the downloadable template).
"""
from __future__ import annotations

import copy
import importlib.util
import io
import json
import re
import sys

import openpyxl

from conftest import REPO

SB = REPO / "services" / "mis_workbook_builder"
for _p in (REPO / "tests", REPO / "tools", REPO / "tools" / "mis_tester_ui", SB):
    sys.path.insert(0, str(_p))

import manual_input_file as mif  # noqa: E402
import manual_template as mt  # noqa: E402
import mis_format_profile as fp  # noqa: E402
import mis_sheet_style as sty  # noqa: E402
import mis_wf4_reporting as wf4r  # noqa: E402
import mis_wf6a_manual_entries as me  # noqa: E402
import mis_wf6a_plant_sheets as plant  # noqa: E402
import mis_wf6a_pl_statements as st  # noqa: E402
from test_mis_customer_feedback_round5 import _facts  # noqa: E402
from test_mis_wf6a_pl_statements import CFG, _payload  # noqa: E402

PERIOD = "2026-07"
CFG_PATH = SB / "wf4_report_config.json"

# the expected rows, written out (PL INR row order); a change to the rule must change this list on purpose
EXPECTED = [
    (6, "direct_sales_inr"), (7, "direct_sales_usd"), (12, "ooi_rd"), (13, "ooi_toll"), (14, "ooi_export"), (15, "ooi_other"), (16, "ooi_rmpm"),
    (31, "mfg_manpower"), (32, "mfg_energy"), (33, "mfg_facility"), (35, "mfg_consumables"), (36, "mfg_admin"), (37, "mfg_conversion"),
    (42, "sga_manpower"), (43, "sga_communication"), (44, "sga_utilities"), (45, "sga_legal"), (46, "sga_admin"), (47, "sga_travelling"),
    (48, "sga_sales_promo"),
    (59, "amortisation"), (64, "fin_interest"), (65, "fin_bank_charges"), (66, "fin_fe"),
    (72, "other_non_op_income"), (73, "extraordinary_expenses"), (76, "tax"),
]
EXPECTED_KEYS = [f"adj_pl_{k}_lakh" for _, k in EXPECTED]
LINES = {l["key"]: l for l in CFG["pl_inr"]["lines"]}

# V0036 (2026-11-26) seeded the original 20; V0037 (2026-11-28, client feedback) added these 6 more. Both lists are
# in PL INR row order, same convention as EXPECTED itself; EXPECTED_KEYS == V0036_KEYS + V0037_KEYS re-sorted by row.
# V0038 (2026-11-28, client feedback): ooi_other (PL INR row 15) -- one more, on top of its EPCG / asset-sale reclasses.
_V0037_ROWS = {"mfg_manpower", "mfg_admin", "sga_manpower", "sga_sales_promo", "other_non_op_income", "extraordinary_expenses"}
_V0038_ROWS = {"ooi_other"}
V0036_KEYS = [f"adj_pl_{k}_lakh" for _, k in EXPECTED if k not in _V0037_ROWS | _V0038_ROWS]
V0037_KEYS = [f"adj_pl_{k}_lakh" for _, k in EXPECTED if k in _V0037_ROWS]
V0038_KEYS = [f"adj_pl_{k}_lakh" for _, k in EXPECTED if k in _V0038_ROWS]

# Client feedback (2026-11-28): these 6 lines already carried a different, shared manual adjustment (manpower
# reclass, asset-sale reclass, Sales Promotion IC netting, other-income GL adjustment) before this change -- the
# client explicitly asked for a SECOND, dedicated section-E override on top of that existing one, not a replacement.
ALSO_HAS_OTHER_INPUT = {"mfg_manpower", "mfg_admin", "sga_manpower", "sga_sales_promo", "other_non_op_income", "extraordinary_expenses", "ooi_other"}


def _is_adj(a):
    return str(a.get("hardcode") or "").startswith("adj_pl_")


def _strip_new(p):
    """the payload as it was BEFORE this change: no adj_pl_* inputs and no adj_pl_* adjustments"""
    p = copy.deepcopy(p)
    p["poc_hardcodes"] = {k: v for k, v in p["poc_hardcodes"].items() if not k.startswith("adj_pl_")}
    for d in p["pl_inr_line_defs"]:
        d["adjustments"] = [a for a in d["adjustments"] if not str(a.get("hardcode_key") or "").startswith("adj_pl_")]
    return p


def _render(p, rows=()):
    p = copy.deepcopy(p)
    p["facts"] = _facts()
    p["manual_entries"] = list(rows)
    buf = io.BytesIO()
    wb = sty.StyledWorkbook(buf, {"in_memory": True})
    fp.base_formats(wb)
    plan = me.plan(p, plant.LABELS)
    out = st.write_statements(wb, p, plan["refs"])
    me.write(wb, plan)
    wb.close()
    data = buf.getvalue()
    return plan, out, openpyxl.load_workbook(io.BytesIO(data)), openpyxl.load_workbook(io.BytesIO(data), data_only=True)


def _set_row(key, amount, period=PERIOD):
    return {"set_id": 9, "reporting_period": period, "input_key": key, "amount": amount, "source_file": "t.xlsx",
            "source_sha256": "a" * 64, "loaded_by": "finance.user", "loaded_utc": "2026-11-26T09:00:00"}


def _at(ws, line_key):
    return ws[f"AT{st.ROW_MAP[line_key]}"].value


def _closure(line_key):
    """every line whose value depends on `line_key` (sum_keys / formula tokens), computed from the config alone"""
    deps = {}
    for l in CFG["pl_inr"]["lines"]:
        toks = set(l.get("sum_keys") or []) | set(re.findall(r"[a-z_]+", l.get("formula") or ""))
        deps[l["key"]] = {t for t in toks if t in LINES}
    out, grew = {line_key}, True
    while grew:
        grew = False
        for k, d in deps.items():
            if k not in out and d & out:
                out.add(k)
                grew = True
    return out


# ---------------------------------------------------------------------------------------------------------------------------------
class TestWhichRowsGetAnInput:
    def test_the_rule_selects_exactly_the_expected_rows_in_pl_inr_order(self):
        rule = [(st.ROW_MAP[l["key"]], l["key"]) for l in CFG["pl_inr"]["lines"]
                if l["row_type"] == "DETAIL" and not l.get("zero") and not l.get("hardcode")
                and (l["key"] in ALSO_HAS_OTHER_INPUT
                     or not any(a.get("hardcode") for a in l.get("adjustments", []) if not _is_adj(a)))]
        assert sorted(rule) == EXPECTED
        assert [k for k in CFG["poc_hardcodes"] if k.startswith("adj_pl_")] == EXPECTED_KEYS

    def test_only_those_lines_carry_an_adj_pl_adjustment_and_never_a_subtotal_kpi_zero_or_already_input_line(self):
        carrying = [(st.ROW_MAP[k], k) for k, l in LINES.items() if any(_is_adj(a) for a in l.get("adjustments", []))]
        assert sorted(carrying) == EXPECTED
        for _, k in carrying:
            l = LINES[k]
            assert l["row_type"] == "DETAIL" and not l.get("zero") and not l.get("hardcode")
            assert l.get("components") or k in ALSO_HAS_OTHER_INPUT   # extraordinary_expenses has no components of its own
            assert [a for a in l["adjustments"] if _is_adj(a)] == [{"hardcode": f"adj_pl_{k}_lakh", "op": "add"}]
            other_hardcodes = [a for a in l["adjustments"] if a.get("hardcode") and not _is_adj(a)]
            if k not in ALSO_HAS_OTHER_INPUT:
                # the pre-existing inputs are untouched: no non-adj_pl hardcode adjustment on these lines
                assert not other_hardcodes
            else:
                # client feedback (2026-11-28): these DO keep their pre-existing hardcode adjustment, on purpose
                assert other_hardcodes
        # the lines that already had an input and were NOT also given a section-E override keep exactly their old adjustment list
        for k in ("cogs_direct", "mfg_lab", "sga_forwarding", "sga_rd_expenses", "depreciation"):
            assert not any(_is_adj(a) for a in LINES[k]["adjustments"])

    def test_the_section_is_last_each_row_appears_once_in_order_with_address_and_feeds(self):
        plan, _, wf, _ = _render(_payload(PERIOD))
        rows = plan["rows"]
        sections = [r for r in rows if r["kind"] == "section"]
        e_section = next(r for r in sections if r["text"].startswith("E. PL INR adjustments (INR lakh"))
        # Client feedback (2026-11-28): the four typed reclasses moved from "A2" (right after A) to a new section
        # "F", now the LAST section in the sheet -- so E is no longer last, but its own rows are still the ones
        # immediately following its own header, up to the next section header.
        assert sections[-1]["text"].startswith("F. Typed reclasses")
        e_idx = rows.index(e_section)
        next_section_idx = next((i for i in range(e_idx + 1, len(rows)) if rows[i]["kind"] == "section"), len(rows))
        after = rows[e_idx + 1:next_section_idx]
        assert [r["skey"] for r in after] == EXPECTED_KEYS and all(r["kind"] == "input" for r in after)
        assert [r["r"] for r in after] == sorted(r["r"] for r in after)
        ws = wf["Manual Entries"]
        for (prow, lk), r in zip(EXPECTED, after):
            key = f"adj_pl_{lk}_lakh"
            assert plan["refs"][f"hardcode:{key}"][0] == f"'Manual Entries'!$C${r['r']}"
            assert f"row {prow}" in r["feeds"] and f"row {prow}" in r["purpose"] and r["mand"] == "No" and r["unit"] == "INR lakh"
            assert ws.cell(r["r"], 9).value == key and ws.cell(r["r"], 3).value is None
            assert ws.cell(r["r"], 3).fill.fgColor.rgb.endswith("FFFF00")
        col_i = [ws.cell(i, 9).value for i in range(1, ws.max_row + 1)]
        assert all(col_i.count(k) == 1 for k in EXPECTED_KEYS)

    def test_duplicated_client_header_text_is_disambiguated_by_row(self):
        plan, _, _, _ = _render(_payload(PERIOD))
        item = {r["skey"]: r["item"] for r in plan["rows"] if r.get("skey", "").startswith("adj_pl_")}
        assert item["adj_pl_sga_admin_lakh"] == "Admin Overheads (PL INR row 46)"
        assert item["adj_pl_sga_legal_lakh"] == "Legal & Professional"
        assert item["adj_pl_fin_interest_lakh"] == "lnterest"                     # the client's own header text, typo included


class TestTheWorkbookWiring:
    def test_each_at_formula_adds_exactly_its_own_cell_and_no_other_line_references_section_e(self):
        plan, _, wf, _ = _render(_payload(PERIOD))
        ws = wf["PL INR "]
        e_addr = {lk: plan["refs"][f"hardcode:adj_pl_{lk}_lakh"][0] for _, lk in EXPECTED}
        for lk, addr in e_addr.items():
            f = _at(ws, lk)
            assert f.startswith("=") and f.endswith("+" + addr), f
            assert f.count("'Manual Entries'!") == 1 + sum(1 for a in LINES[lk]["adjustments"] if a.get("hardcode") and not _is_adj(a))
        for key, row in st.ROW_MAP.items():
            f = ws[f"AT{row}"].value
            if key not in e_addr and isinstance(f, str):
                assert not any(a in f for a in e_addr.values()), (key, f)

    def test_with_every_adjustment_blank_the_output_equals_the_pre_change_output_except_the_added_cell(self):
        p = _payload(PERIOD)
        _, _, new_f, new_v = _render(p)
        plan_old, _, old_f, old_v = _render(_strip_new(p))
        # Client feedback (2026-11-28): the four typed reclasses (section F) sit AFTER section E, so their own
        # 'Manual Entries' address legitimately shifts between the two renders (E has rows in the new render,
        # none in the stripped old one) -- normalize that one embedded address away before comparing these lines'
        # own formulas, same as section E's own added term is already excluded above.
        reclass_line_keys = {ld["key"] for ld in CFG["pl_inr"]["lines"]
                              if any(str(a.get("hardcode") or "").startswith("reclass_") for a in (ld.get("adjustments") or []))}
        addr_re = re.compile(r"'Manual Entries'!\$C\$\d+")
        for sh in ("PL INR ", "PL USD"):
            for row in old_f[sh].iter_rows():
                for c in row:
                    nf, nv = new_f[sh][c.coordinate].value, new_v[sh][c.coordinate].value
                    assert nv == old_v[sh][c.coordinate].value, (sh, c.coordinate)            # cached values: identical everywhere
                    lk = next((k for k, r in st.ROW_MAP.items() if r == c.row), None)
                    if sh == "PL INR " and c.coordinate == f"AT{c.row}" and lk in {k for _, k in EXPECTED}:
                        assert nf.startswith(c.value) and nf[len(c.value):].startswith("+'Manual Entries'!$C$"), (c.coordinate, nf)
                    elif lk in reclass_line_keys and isinstance(nf, str) and isinstance(c.value, str):
                        assert addr_re.sub("ADDR", nf) == addr_re.sub("ADDR", c.value), (sh, c.coordinate, nf, c.value)
                    else:
                        assert nf == c.value, (sh, c.coordinate, nf, c.value)               # formulas: identical everywhere else
        # every Manual Entries address for a section BEFORE E (A/B/C/D) is unchanged by E being populated or not.
        # Section F (the typed reclasses, client feedback 2026-11-28) sits AFTER E and so its own rows legitimately
        # shift when E's row count changes between the two renders -- excluded from this check on purpose.
        plan_new = me.plan(p, plant.LABELS)
        reclass_keys = {f"hardcode:{k}" for k in me.RECLASS_LABELS}
        for k, (addr, _) in plan_old["refs"].items():
            if isinstance(k, str) and k.startswith("hardcode:") and k not in reclass_keys:
                assert plan_new["refs"][k][0] == addr

    def _assert_move(self, lk, signs, x=12.5):
        key = f"adj_pl_{lk}_lakh"
        p = _payload(PERIOD)
        _, base_out, base_f, base_v = _render(p)
        p2 = copy.deepcopy(p)
        for res in p2["pl_inr_results"]:
            if res["line_key"] == lk:
                res["actual_lakh"] = float(res["actual_lakh"]) + x                      # as SQL does: engine value + the typed amount
        plan, _, new_f, new_v = _render(p2, [_set_row(key, x)])
        r = next(r for r in plan["rows"] if r.get("skey") == key)
        assert r["amount"] == x and plan["refs"][f"hardcode:{key}"][1] == x
        closure = _closure(lk)
        changed = {k for k in st.ROW_MAP if _at(new_v["PL INR "], k) != _at(base_v["PL INR "], k)}
        assert changed <= closure, changed - closure
        d = lambda k: _at(new_v["PL INR "], k) - _at(base_v["PL INR "], k)
        assert abs(d(lk) - x) < 1e-9
        for k in closure:
            if LINES[k]["row_type"] == "SUBTOTAL" and lk in (LINES[k].get("sum_keys") or []):
                assert abs(d(k) - x) < 1e-9, k
        for k, sign in signs.items():
            assert abs(d(k) - sign * x) < 1e-9, (k, d(k))
        # the formula is the one the Manual Entries cell feeds
        assert _at(new_f["PL INR "], lk).endswith("+" + plan["refs"][f"hardcode:{key}"][0])

    def test_plus_x_on_an_income_row_moves_that_row_its_subtotals_and_profit_by_exactly_x(self):
        self._assert_move("direct_sales_inr", {"ebitda": 1, "pbt": 1, "pat": 1, "net_pat": 1})
        self._assert_move("ooi_export", {"ebitda": 1, "pbt": 1, "pat": 1, "net_pat": 1})

    def test_plus_x_on_an_expense_row_moves_expense_subtotals_and_profit_by_exactly_x(self):
        self._assert_move("sga_legal", {"ebitda": -1, "pbt": -1, "pat": -1, "net_pat": -1})
        self._assert_move("mfg_energy", {"ebitda": -1, "pbt": -1, "pat": -1, "net_pat": -1})
        self._assert_move("fin_bank_charges", {"ebitda": 0, "pbt": -1, "pat": -1, "net_pat": -1})   # below EBITDA
        self._assert_move("tax", {"ebitda": 0, "pbt": 0, "pat": -1, "net_pat": -1})      # tax sits below PBT

    def test_tax_moves_pat_but_not_pbt(self):
        p = _payload(PERIOD)
        _, _, _, base_v = _render(p)
        p2 = copy.deepcopy(p)
        for res in p2["pl_inr_results"]:
            if res["line_key"] == "tax":
                res["actual_lakh"] = float(res["actual_lakh"]) + 5.0
        _, _, _, v = _render(p2, [_set_row("adj_pl_tax_lakh", 5.0)])
        ws0, ws1 = base_v["PL INR "], v["PL INR "]
        assert _at(ws1, "pbt") == _at(ws0, "pbt") and abs((_at(ws1, "pat") - _at(ws0, "pat")) + 5.0) < 1e-9


class TestSqlSideReferenceData:
    def test_the_oracle_adds_the_typed_amount_to_exactly_that_line_and_its_dependants(self):
        cfg0 = wf4r.load_config()
        base, _ = wf4r.aggregate_pl_inr([], [], cfg0)
        base = {x["key"]: x["actual"] for x in base}
        for lk in ("direct_sales_inr", "sga_legal", "tax", "fin_fe"):
            cfg = copy.deepcopy(cfg0)
            cfg["poc_hardcodes"][f"adj_pl_{lk}_lakh"]["value"] = 7.25
            out, _ = wf4r.aggregate_pl_inr([], [], cfg)
            now = {x["key"]: x["actual"] for x in out}
            assert abs(now[lk] - base[lk] - 7.25) < 1e-9
            assert {k for k in now if now[k] != base[k]} <= _closure(lk)

    def test_every_new_key_is_a_ref_wf4_pl_inr_adjustment_row_in_the_committed_r14_and_it_is_the_generators_output(self, tmp_path):
        r14 = (REPO / "sql" / "repeatable" / "R__14_mis_wf4_reference_data.sql").read_bytes()
        assert b"\r\n" in r14 and b"\n" not in r14.replace(b"\r\n", b"")
        text = r14.decode("utf-8")
        for _, lk in EXPECTED:
            assert f"(N'{lk}', " in text
            assert re.search(rf"\(N'{lk}', \d+, N'adj_pl_{lk}_lakh', NULL, N'add'\)", text), lk
        assert len(re.findall(r"N'adj_pl_[a-z_0-9]+_lakh', NULL, N'add'", text)) == len(EXPECTED)
        spec = importlib.util.spec_from_file_location("gen_r14", REPO / "sql" / "tools" / "gen_mis_wf4_reference.py")
        gen = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gen)
        gen.OUT = tmp_path / "R14.sql"
        gen.main()
        assert gen.OUT.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n") == r14, "R__14 is not what the generator produces"

    def test_a_pre_existing_adjustment_row_was_not_reordered_or_changed(self):
        text = (REPO / "sql" / "repeatable" / "R__14_mis_wf4_reference_data.sql").read_text(encoding="utf-8")
        for needle in ("(N'cogs_direct', 0, N'reclass_cogs_direct_lakh', NULL, N'add')", "(N'direct_sales_usd', 0, NULL, N'intercompany_sales_usd', N'subtract')",
                       "(N'sga_rd_expenses', 0, N'reclass_rd_expenses_lakh', NULL, N'add')", "(N'extraordinary_expenses', 1, N'adj_ay33_lakh', NULL, N'add')"):
            assert needle in text


class TestMigrationOnlyAdds:
    MIG = REPO / "sql" / "migrations" / "V0036__mis_pl_inr_line_adjustments.sql"

    def test_v0036_is_crlf_and_purely_additive(self):
        names = sorted(p.name for p in (REPO / "sql" / "migrations").glob("V*.sql"))
        assert [n for n in names if n.startswith("V0036")] == [self.MIG.name]
        raw = self.MIG.read_bytes()
        assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")
        code = "\n".join(l for l in raw.decode("utf-8").splitlines() if not l.lstrip().startswith("--"))
        for bad in ("DROP ", "ALTER ", "UPDATE ", "DELETE ", "TRUNCATE ", "CREATE OR ALTER", "EXEC "):
            assert bad not in code.upper(), bad
        stmts = re.findall(r"^(INSERT|IF NOT EXISTS|GO)\b", code, flags=re.M)
        assert set(stmts) <= {"INSERT", "IF NOT EXISTS", "GO"}
        assert set(re.findall(r"INSERT (\S+)", code)) == {"ref.parameter", "ref.manual_entry_key_prefix"}

    def test_it_seeds_exactly_its_own_20_keys_as_zero_defaults_and_the_prefix_matches_every_adj_pl_key_but_no_required_key(self):
        code = self.MIG.read_text(encoding="utf-8")
        assert re.findall(r"\('wf4_(adj_pl_[a-z_0-9]+_lakh)', N'0'", code) == V0036_KEYS
        pref = re.search(r"\(N'(adj\\_pl\\_)', N'", code).group(1)
        rx = re.compile("^" + re.escape(pref.replace("\\_", "\x00")).replace("\x00", "_") + ".*$")   # LIKE 'adj\_pl\_%' ESCAPE '\'
        # the ONE prefix row V0036 inserts covers every adj_pl_ key ever added, including V0037's later ones
        assert all(rx.match(k) for k in EXPECTED_KEYS)
        assert not any(rx.match(k) for k in me.REQUIRED | set(me.RECLASS_LABELS) | {"adj_plx_lakh"})
        r24 = (REPO / "sql" / "repeatable" / "R__24_mis_manual_input_procs.sql").read_text(encoding="utf-8")
        assert "LIKE p.prefix + N'%' ESCAPE N'\\'" in r24     # the consumer of the prefix table applies the escape

    def test_a_rollback_script_exists_and_only_removes_what_v0036_added(self):
        rb = (REPO / "sql" / "rollback" / "V0036_rollback.sql").read_text(encoding="utf-8")
        deletes = [l for l in rb.splitlines() if l.startswith("DELETE")]
        assert len(deletes) == 2 and "ref.manual_entry_key_prefix" in deletes[0] and "ref.parameter" in deletes[1]
        assert "DROP" not in rb.upper().replace("-- ", "").split("GO")[0] or "DROP TABLE" not in rb.upper()
        assert "ESCAPE N'\\'" in rb


class TestMigrationV0038OnlyAdds:
    """V0038 (2026-11-28, client feedback): PL INR row 15 'Other Operational Income' gets its own section-E input (on top of its reclasses)."""
    MIG = REPO / "sql" / "migrations" / "V0038__mis_pl_inr_line_adjustments_round3.sql"

    def test_v0038_is_the_next_number_crlf_and_purely_additive(self):
        names = sorted(p.name for p in (REPO / "sql" / "migrations").glob("V*.sql"))
        assert [n for n in names if n.startswith("V0038")] == [self.MIG.name] and names[-1] == self.MIG.name
        raw = self.MIG.read_bytes()
        assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")
        code = "\n".join(l for l in raw.decode("utf-8").splitlines() if not l.lstrip().startswith("--"))
        for bad in ("DROP ", "ALTER ", "UPDATE ", "DELETE ", "TRUNCATE ", "CREATE OR ALTER", "EXEC "):
            assert bad not in code.upper(), bad
        assert set(re.findall(r"INSERT (\S+)", code)) == {"ref.parameter"}   # no new prefix row -- V0036's already covers it

    def test_it_seeds_exactly_its_own_1_key_as_zero_default(self):
        code = self.MIG.read_text(encoding="utf-8")
        assert re.findall(r"\('wf4_(adj_pl_[a-z_0-9]+_lakh)', N'0'", code) == V0038_KEYS == ["adj_pl_ooi_other_lakh"]

    def test_a_rollback_script_exists_and_only_removes_what_v0038_added(self):
        rb = (REPO / "sql" / "rollback" / "V0038_rollback.sql").read_text(encoding="utf-8")
        deletes = [l for l in rb.splitlines() if l.startswith("DELETE")]
        assert len(deletes) == 1 and "ref.parameter" in deletes[0] and "wf4_adj_pl_ooi_other_lakh" in deletes[0]
        assert "manual_entry_key_prefix" not in rb


class TestMigrationV0037OnlyAdds:
    """V0037 (2026-11-28, client feedback): 6 more section-E lines, same mechanism as V0036 -- no new key-prefix row needed."""
    MIG = REPO / "sql" / "migrations" / "V0037__mis_pl_inr_line_adjustments_round2.sql"

    def test_v0037_is_the_next_number_crlf_and_purely_additive(self):
        names = sorted(p.name for p in (REPO / "sql" / "migrations").glob("V*.sql"))
        assert [n for n in names if n.startswith("V0037")] == [self.MIG.name]
        assert names[names.index(self.MIG.name) + 1].startswith("V0038")   # V0038 (2026-11-28) directly follows it
        raw = self.MIG.read_bytes()
        assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")
        code = "\n".join(l for l in raw.decode("utf-8").splitlines() if not l.lstrip().startswith("--"))
        for bad in ("DROP ", "ALTER ", "UPDATE ", "DELETE ", "TRUNCATE ", "CREATE OR ALTER", "EXEC "):
            assert bad not in code.upper(), bad
        stmts = re.findall(r"^(INSERT|IF NOT EXISTS|GO)\b", code, flags=re.M)
        assert set(stmts) <= {"INSERT", "IF NOT EXISTS", "GO"}
        assert set(re.findall(r"INSERT (\S+)", code)) == {"ref.parameter"}   # no new prefix row -- V0036's already covers it

    def test_it_seeds_exactly_its_own_6_keys_as_zero_defaults(self):
        code = self.MIG.read_text(encoding="utf-8")
        assert re.findall(r"\('wf4_(adj_pl_[a-z_0-9]+_lakh)', N'0'", code) == V0037_KEYS

    def test_a_rollback_script_exists_and_only_removes_what_v0037_added(self):
        rb = (REPO / "sql" / "rollback" / "V0037_rollback.sql").read_text(encoding="utf-8")
        deletes = [l for l in rb.splitlines() if l.startswith("DELETE")]
        assert len(deletes) == 1 and "ref.parameter" in deletes[0]
        assert "manual_entry_key_prefix" not in rb   # V0037 never touches the prefix row V0036 owns
        assert "DROP" not in rb.upper().replace("-- ", "").split("GO")[0] or "DROP TABLE" not in rb.upper()


class TestUploadPathAndCatalogue:
    def test_catalogue_names_exactly_the_section_e_inputs_plan_renders(self):
        plan, _, _, _ = _render(_payload(PERIOD))
        periods = ["2026-04", "2026-05", "2026-06", "2026-07"]
        cat = {c["skey"] for c in me.catalogue(PERIOD, plant.LABELS, periods) if c["skey"].startswith("adj_pl_")}
        grp = {c["group"] for c in me.catalogue(PERIOD, plant.LABELS, periods) if c["skey"].startswith("adj_pl_")}
        sheet = {r["skey"] for r in plan["rows"] if r.get("skey", "").startswith("adj_pl_")}
        assert cat == sheet == set(EXPECTED_KEYS) and grp == {me.PL_ADJ_GROUP}
        full = {(c["speriod"], c["skey"]) for c in me.catalogue(PERIOD, plant.LABELS, periods)}
        assert full == {(r["speriod"], r["skey"]) for r in plan["rows"] if r.get("kind") == "input" and r.get("skey") and r["speriod"] == PERIOD}

    def test_the_reader_knows_exactly_these_keys_and_refuses_others(self):
        assert mif.PL_ADJ_KEYS == frozenset(EXPECTED_KEYS) and "adj_pl_" in mif.OPTIONAL_PREFIXES
        assert not (mif.PL_ADJ_KEYS & mif.REQUIRED_KEYS) and not (set(EXPECTED_KEYS) & me.REQUIRED)
        assert all(mif.key_problem(k) is None for k in EXPECTED_KEYS)
        assert mif.key_problem("adj_pl_total_income_lakh") == "unknown PL INR adjustment key"
        assert mif.key_problem("adj_pl_nonsense_lakh")

    def test_the_downloadable_template_carries_the_keys_and_a_filled_one_reads_back_exactly(self):
        raw = mt.build("2026-11", [], budget_usd_rate=85)
        wb = openpyxl.load_workbook(io.BytesIO(raw))
        ws = wb["Manual Entries"]
        rows = {ws.cell(r, 9).value: r for r in range(1, ws.max_row + 1) if ws.cell(r, 9).value}
        assert all(k in rows for k in EXPECTED_KEYS)
        req = {"manpower_reclass_lakh": 225.0, "sales_promotion_ic_lakh": 98.61, "intercompany_sales_usd_lakh": 4948.92, "meiji_sales_lakh": 2208.17,
               "adj_ay13_lakh": 7.78, "adj_ay22_lakh": 0.0, "adj_ay27_residual_lakh": 17.27, "adj_ay33_lakh": 0.0, "other_income_gl_adj_lakh": 0.0}
        typed = {"adj_pl_sga_legal_lakh": -3.5, "adj_pl_direct_sales_inr_lakh": 120.25, "adj_pl_tax_lakh": 0.0}
        for k, v in {**req, **typed}.items():
            ws.cell(rows[k], 3).value = v
        out = io.BytesIO()
        wb.save(out)
        res = mif.parse(out.getvalue(), "2026-11")
        assert res["ok"], res["errors"]
        got = {v["key"]: v["amount"] for v in res["values"]}
        assert all(got[k] == v for k, v in typed.items())
        assert all(got[k] is None for k in EXPECTED_KEYS if k not in typed)          # blank stays blank (= 0)

    def test_an_unknown_adj_pl_key_in_an_upload_is_refused(self):
        wb = openpyxl.load_workbook(io.BytesIO(mt.build("2026-11", [], budget_usd_rate=85)))
        ws = wb["Manual Entries"]
        r = ws.max_row + 1
        ws.cell(r, 9).value, ws.cell(r, 3).value = "adj_pl_ebitda_lakh", 1.0
        out = io.BytesIO()
        wb.save(out)
        res = mif.parse(out.getvalue(), "2026-11")
        assert not res["ok"] and any("adj_pl_ebitda_lakh" in e for e in res["errors"])


def test_v0036_key_prefix_description_fits_the_column():
    """Found live 2026-11-26: V0036's first prefix description was longer than ref.manual_entry_key_prefix.description (nvarchar(200))."""
    import re, pathlib
    sql = pathlib.Path(__file__).resolve().parents[1].joinpath("sql", "migrations", "V0036__mis_pl_inr_line_adjustments.sql").read_text(encoding="utf-8")
    m = re.search(r"INSERT ref\.manual_entry_key_prefix \(prefix, description\) VALUES\s*\(N'[^']*',\s*N'((?:[^']|'')*)'\)", sql)
    assert m, "prefix insert not found"
    assert len(m.group(1).replace("''", "'")) <= 200
