"""DL-032 static guard: the scalar helpers in sql/repeatable/R__01_functions.sql keep the measured fast form - SCHEMABINDING, INLINE = OFF (automatic inlining
was measured ~2x slower on the real FBL3N), exactly one RETURN, no IF, no nested mis.* call - and the per-cell parameters are bounded (nvarchar(4000)).
The WF-0.1 load uses each helper once per row (#cell / #typed), and the blank-row view inlines the trim expression."""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REP = os.path.join(ROOT, "sql", "repeatable")
F = open(os.path.join(REP, "R__01_functions.sql"), encoding="utf-8").read()
FUNCS = re.findall(r"CREATE OR ALTER FUNCTION (mis\.\w+)\((.*?)\)\s*RETURNS .*?\n(WITH .*?)\nAS\nBEGIN\n(.*?)\nEND;", F, re.S)


def test_all_nine_helpers_found():
    assert sorted(f[0] for f in FUNCS) == sorted("mis.fn_%s" % n for n in ("trim", "norm_header", "parse_float", "plausible_gl", "pc_code", "parse_decimal",
                                                                           "sap_date_error", "sap_date", "num0"))


def test_fast_form():
    for name, params, opts, body in FUNCS:
        assert opts.strip() == "WITH SCHEMABINDING, INLINE = OFF", name
        assert len(re.findall(r"\bRETURN\b", body)) == 1, name
        assert not re.search(r"^\s*IF\b", body, re.M), name
        assert "mis." not in body, name                                    # no nested UDF call
        if name != "mis.fn_trim":
            assert "nvarchar(max)" not in params and "nvarchar(4000)" in params, name


def test_load_evaluates_each_helper_once_per_row_and_view_inlines_trim():
    p = open(os.path.join(REP, "R__04_wf01_procs.sql"), encoding="utf-8").read()
    load = re.search(r"CREATE OR ALTER PROCEDURE mis\.usp_wf01_load_source.*?\nEND;", p, re.S).group(0)
    assert "CREATE TABLE #cell" in load and "CREATE TABLE #typed" in load
    assert load.count("mis.fn_parse_decimal(") == 1 and load.count("mis.fn_pc_code(") == 1
    assert "v_sap_export_cell pc ON" not in load                            # no per-field unpivot join any more
    v = open(os.path.join(REP, "R__02_views.sql"), encoding="utf-8").read()
    assert "mis.fn_trim" not in v.split("CREATE OR ALTER VIEW stg.v_sap_export_row_text")[1]
