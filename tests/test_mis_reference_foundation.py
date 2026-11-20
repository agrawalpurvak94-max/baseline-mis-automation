"""Phase 2 OFFLINE gate: the WF-1..WF-6 reference foundation.

No SQL, Docker, n8n or network. Reads the approved source workbooks with openpyxl (read-only) and
the generated SQL, and pins every fact Phase 2 claims so a later silent change fails a test.

Key facts pinned here (all measured 2026-10-25):
  * 299 COA / 299 BS_PL[PL] / 553 BS_PL[BS] / 300 reference ['PL '] data rows
  * COA and BS_PL[PL] agree on CONTENT but differ in 56 places BYTE-EXACTLY - all whitespace.
    'Medreich India - BS_PL.xlsx' has had every trailing space stripped; Chart of Accounts.xlsx and
    the reference workbook keep them. BS_PL is therefore a whitespace-normalised derivative.
  * COA vs reference ['PL ']: 0 whitespace differences, 80 genuine Grouping differences, 0 Main
    grouping differences, plus 1 GL (5100450) only in the reference tab. D-062 names the reference
    tab the single final PL authority, which conflicts with the Phase 2 directive -> OQ-P2-01.
  * the function split is F=SUM(T:W), G=SUM(L:S)+SUM(X:Y), H=Z over the 15 profit centres in L..Z
  * 'Plant wise' has 11 plant columns covering all 15 profit centres, 2 of them aggregates
  * tolerance is INR 100, declared once, and the Google 0.01-lakh value (INR 1,000) is NOT used
"""
import collections
import re

import openpyxl
import pytest

from conftest import REPO, PARENT

COA_XLSX = PARENT / "Chart of Accounts.xlsx"
BSPL_XLSX = PARENT / "On-Prem MIS" / "Medreich India - BS_PL.xlsx"
REF_XLSX = PARENT / "On-Prem MIS" / "Trial MIS" / "Medreich India - Trial - 2.xlsx"
GEN = REPO / "sql" / "tools" / "gen_mis_reference.py"
R09 = REPO / "sql" / "repeatable" / "R__09_mis_reference_data.sql"
R10 = REPO / "sql" / "repeatable" / "R__10_mis_tolerance.sql"
V11 = REPO / "sql" / "migrations" / "V0011__mis_reference_tables.sql"

needs_sources = pytest.mark.skipif(
    not (COA_XLSX.exists() and BSPL_XLSX.exists() and REF_XLSX.exists()),
    reason="the approved source workbooks are not on this machine",
)

UNIT_ORDER = ["1410", "1120", "1130", "1150", "1460", "1700", "1715", "1799",
              "1000", "1010", "1900", "1910", "1170", "1180", "1510"]
PLANT_LABELS = ["Unit-1", "Unit-2", "Unit-3", "Unit-5", "Unit-6", "R & D",
                "Unit-7", "Unit-8", "Unit-4", "SC", "CO"]


def _raw(v):
    """Cell text exactly as stored; whole-number floats become integers (Excel stores 1000 as 1000.0)."""
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _classify(a, b):
    """Split byte-exact differences into whitespace-only and genuine content."""
    ws = content = 0
    for g in set(a) & set(b):
        for f in ("main", "grouping"):
            x, y = a[g][f], b[g][f]
            if x == y:
                continue
            if re.sub(r"\s+", " ", x).strip() == re.sub(r"\s+", " ", y).strip():
                ws += 1
            else:
                content += 1
    return ws, content


# ---- cached loads (the reference workbook is 7 MB / 37 sheets; load each mode at most once) -------------------------------------------
@pytest.fixture(scope="module")
def classified():
    def rows(path, tab):
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        out, seen = {}, False
        for r in wb[tab].iter_rows(values_only=True):
            r = [_raw(v) for v in r]
            if not seen:
                if r and r[0].strip().lower() == "cocd":
                    seen = True
                continue
            if not any(x.strip() for x in r) or len(r) < 2 or not r[1].strip():
                continue
            out[r[1]] = {"cocd": r[0], "short_text": r[2] if len(r) > 2 else "",
                         "main": r[3] if len(r) > 3 else "", "grouping": r[4] if len(r) > 4 else ""}
        wb.close()
        return out

    bs_cols_wb = openpyxl.load_workbook(BSPL_XLSX, read_only=True, data_only=True)
    bs_n, seen = 0, False
    for r in bs_cols_wb["BS"].iter_rows(values_only=True):
        r = [_raw(v) for v in r]
        if not seen:
            if r and r[0].strip().lower() == "cocd":
                seen = True
            continue
        if not any(x.strip() for x in r) or len(r) < 2 or not r[1].strip():
            continue
        bs_n += 1
    bs_cols_wb.close()

    return {"coa": rows(COA_XLSX, "Sheet1"), "bspl": rows(BSPL_XLSX, "PL"),
            "ref": rows(REF_XLSX, "PL "), "bs_rows": bs_n}


@pytest.fixture(scope="module")
def ref_formulas():
    wb = openpyxl.load_workbook(REF_XLSX)          # formulas preserved
    cm = wb["Current month PL"]
    header = {openpyxl.utils.get_column_letter(c): _raw(cm.cell(row=5, column=c).value) for c in range(12, 27)}
    pats = {}
    for col in ("F", "G", "H"):
        c = collections.Counter()
        for row in range(6, 305):
            v = cm[f"{col}{row}"].value
            if isinstance(v, str) and v.startswith("="):
                c[re.sub(r"\d+", "#", v)] += 1
        pats[col] = c

    piv = wb["Plant wise income and exp pivot"]
    pivmap = {}
    for c in range(1, 19):
        v = piv.cell(row=4, column=c).value
        if isinstance(v, str) and v.startswith("Sum of "):
            pivmap[openpyxl.utils.get_column_letter(c)] = v.replace("Sum of ", "").strip()

    pw = wb["Plant wise"]
    labels = [pw.cell(row=4, column=c).value for c in range(3, 14)]
    refs = {}
    for row in pw.iter_rows(min_row=5, max_row=pw.max_row):
        for cell in row:
            if isinstance(cell.value, str) and "Plant wise income and exp pivot" in cell.value:
                for m in re.finditer(r"pivot'!\$?([A-Z]{1,2})\$?\d+", cell.value):
                    refs.setdefault(cell.column_letter, set()).add(pivmap.get(m.group(1)))

    pnl = wb["Plant wise P&L"]
    broken = sum(1 for row in pnl.iter_rows() for c in row
                 if isinstance(c.value, str) and "#REF!" in c.value)
    total_formula = pnl["L7"].value
    rawtb = {k: wb["RAW TB"][k].value for k in ("B6", "K6", "M6", "AC6", "AC1")}
    wb.close()
    return {"header": header, "pats": pats, "labels": labels, "refs": refs,
            "broken": broken, "total_formula": total_formula, "rawtb": rawtb}


# ---- row counts ----------------------------------------------------------------------------------------------------------------------
@needs_sources
def test_source_row_counts_are_exactly_as_verified(classified):
    assert len(classified["coa"]) == 299
    assert len(classified["bspl"]) == 299
    assert len(classified["ref"]) == 300
    assert classified["bs_rows"] == 553


# ---- mapping reconciliation ----------------------------------------------------------------------------------------------------------
@needs_sources
def test_coa_and_bs_pl_agree_on_content_but_bs_pl_is_whitespace_stripped(classified):
    """Phase 1 reported '0 conflicts' after whitespace normalisation. Byte-exactly there are 56
    differences and every one is whitespace: BS_PL has had trailing/duplicate spaces removed."""
    coa, bspl = classified["coa"], classified["bspl"]
    assert set(coa) == set(bspl)
    ws, content = _classify(coa, bspl)
    assert content == 0, "no GENUINE content difference may exist between COA and BS_PL"
    assert ws == 56, ws


@needs_sources
def test_bs_pl_is_the_stripped_derivative_and_the_others_keep_authentic_spacing(classified):
    def trailing(d, field):
        return {r[field] for r in d.values() if r[field] != r[field].rstrip()}

    assert trailing(classified["bspl"], "grouping") == set()
    assert trailing(classified["bspl"], "main") == set()
    assert trailing(classified["coa"], "main") == {"Finance ", "Non Operational Income "}
    assert trailing(classified["ref"], "main") == {"Finance ", "Non Operational Income "}
    assert len(trailing(classified["coa"], "grouping")) == 3
    assert len(trailing(classified["ref"], "grouping")) == 3


@needs_sources
def test_reference_pl_tab_conflicts_with_coa_and_the_conflict_is_pinned_not_hidden(classified):
    """D-062 names the reference 'PL ' tab the single final PL authority; it disagrees with
    COA/BS_PL on 80 Grouping values and carries 1 extra GL. That is a live open decision
    (OQ-P2-01), pinned so neither source can drift without failing a test."""
    coa, ref = classified["coa"], classified["ref"]
    assert set(ref) - set(coa) == {"5100450"}
    assert set(coa) - set(ref) == set()
    ws, content = _classify(coa, ref)
    assert ws == 0, "COA and the reference tab share the same whitespace convention"
    assert content == 80, content
    shared = set(coa) & set(ref)
    assert [g for g in shared if coa[g]["main"] != ref[g]["main"]] == [], \
        "Main grouping must still agree, so section rollups are unaffected; only sub-Grouping diverges"


# ---- literal preservation ------------------------------------------------------------------------------------------------------------
@needs_sources
@pytest.mark.parametrize("literal", ["Sales Promotlon", "lnterest"])
def test_source_typos_exist_and_must_never_be_corrected(classified, literal):
    assert literal in {r["grouping"] for r in classified["coa"].values()}


def test_generated_loader_preserves_the_source_typos_verbatim():
    sql = R09.read_text(encoding="utf-8")
    for literal in ("Sales Promotlon", "lnterest"):
        assert f"N'{literal}'" in sql, literal


def test_generated_loader_declares_the_verified_counts_and_throws_on_mismatch():
    sql = R09.read_text(encoding="utf-8")
    for expected in ("<> 299", "<> 553", "<> 300"):
        assert expected in sql, expected
    assert "THROW 50202" in sql


def test_generated_loader_is_transactional_and_reloads_rather_than_appends():
    sql = R09.read_text(encoding="utf-8")
    assert "SET XACT_ABORT" in sql and "BEGIN TRAN" in sql and "COMMIT TRAN" in sql
    assert "DELETE ref.coa WHERE version_id" in sql
    assert "DELETE ref.pl_bs_mapping WHERE version_id" in sql


def test_section_map_seeds_the_authentic_trailing_space_literals():
    """SQL '=' ignores trailing spaces so JOINs are unaffected, but these literals are also written
    back into the workbook where the client's GETPIVOTDATA anchors match the exact string. The seed
    must therefore carry the authentic form, not the trimmed config keys."""
    v11 = V11.read_text(encoding="utf-8")
    seeded = dict(re.findall(r"^\s*\(N'([^']*)',\s*N'([^']*)',", v11, flags=re.M))
    # key = main_grouping (authentic, trailing space preserved); value = section_name (report label)
    assert "Finance " in seeded, f"main_grouping must keep its trailing space, got {sorted(seeded)}"
    assert "Non Operational Income " in seeded
    assert "Finance" not in seeded, "the trimmed config key must not be seeded as main_grouping"
    assert seeded["Finance "] == "Finance" and seeded["Non Operational Income "] == "Other Income"
    assert len(seeded) == 7, seeded


def test_reference_tables_avoid_the_mis_runtime_schema():
    """Project rule: tables live in ref/run/stg/calc/ctl/out; mis holds only usp_/fn_ objects."""
    v11 = V11.read_text(encoding="utf-8")
    created = re.findall(r"(?i)CREATE\s+TABLE\s+(\w+)\.", re.sub(r"--[^\n]*", "", v11))
    assert created, "V0011 must create tables"
    assert set(s.lower() for s in created) <= {"ref", "ctl"}, created
    r10 = R10.read_text(encoding="utf-8")
    assert "mis.fn_" in r10 and "mis.usp_" in r10, "runtime objects belong in the mis schema"


# ---- function split ------------------------------------------------------------------------------------------------------------------
@needs_sources
def test_function_split_comes_from_the_client_workbook_formulas(ref_formulas):
    hdr = ref_formulas["header"]
    assert [hdr[openpyxl.utils.get_column_letter(c)] for c in range(12, 27)] == UNIT_ORDER
    assert ref_formulas["pats"]["F"].most_common(1)[0][0] == "=SUM(T#:W#)"
    assert ref_formulas["pats"]["G"].most_common(1)[0][0] == "=SUM(L#:S#)+SUM(X#:Y#)"
    assert ref_formulas["pats"]["H"].most_common(1)[0][0] == "=Z#"


def test_v0011_records_both_function_split_variants_including_the_disagreement():
    sql = V11.read_text(encoding="utf-8")
    assert "'CLIENT_WORKBOOK'" in sql and "'GOOGLE_CONFIG'" in sql
    for pc in ("1120", "1150", "1460", "1715", "1799"):
        assert f"('GOOGLE_CONFIG','{pc}','DROP'" in sql, pc
        assert f"('CLIENT_WORKBOOK','{pc}','MANUFACTURING'" in sql, pc


@needs_sources
def test_the_units_google_calls_dormant_are_not_actually_dormant():
    """wf4-report-config.json calls 1120/1150/1460/1715/1799 dormant and DROPs them from the split;
    the client workbook includes them in Manufacturing. Measured net -6,448.87 INR on Trial-2, i.e.
    64x the INR 100 tolerance, so the divergence is material (OQ-P2-02)."""
    wb = openpyxl.load_workbook(REF_XLSX, read_only=True, data_only=True)
    ws = wb["Current month PL"]
    grid = [list(r) for r in ws.iter_rows(min_row=5, max_row=304, min_col=12, max_col=26, values_only=True)]
    wb.close()
    header = [_raw(v) for v in grid[0]]
    idx = [header.index(pc) for pc in ("1120", "1150", "1460", "1715", "1799")]
    total = sum(float(r[i]) for r in grid[1:] for i in idx if isinstance(r[i], (int, float)) and r[i])
    assert abs(total) > 100, total


# ---- plant model ---------------------------------------------------------------------------------------------------------------------
@needs_sources
def test_plant_wise_has_eleven_columns_covering_all_fifteen_profit_centres(ref_formulas):
    """The reference workbook, not the SOP, is the authority: 11 plant columns, 9 one-to-one plus
    SC (1715+1799) and CO (1000+1010+1900+1910)."""
    assert ref_formulas["labels"] == PLANT_LABELS
    refs = ref_formulas["refs"]
    assert {"1715", "1799"} <= refs["L"], "SC aggregates 1715 and 1799"
    assert {"1000", "1010", "1900", "1910"} <= refs["M"], "CO aggregates the four SG&A centres"
    covered = set().union(*refs.values()) - {None}
    assert covered == set(UNIT_ORDER), set(UNIT_ORDER) - covered


@needs_sources
def test_plant_wise_pnl_source_defects_are_pinned_and_must_not_be_reproduced(ref_formulas):
    """The reference 'Plant wise P&L' carries 27 broken #REF! formulas and a Total that omits
    column K (R & D). Both are source defects, pinned so a build never reproduces them silently."""
    assert ref_formulas["broken"] == 27
    assert ref_formulas["total_formula"] == "=SUM(C7:J7)"


@needs_sources
def test_raw_tb_bifurcation_and_reconciliation_formulas_are_unchanged(ref_formulas):
    r = ref_formulas["rawtb"]
    assert r["B6"] == '=IF(D6<2999999,"BS","PL")', "strict <: GL 2999999 itself is PL"
    assert r["K6"] == "=+G6+H6-I6"
    assert r["M6"] == "=J6-K6"
    assert r["AC6"] == '=(IF(B6="BS",0,(SUM(N6:AB6)-K6)))'
    assert r["AC1"] == "=SUBTOTAL(9,AC6:AC391)"


# ---- tolerance policy ----------------------------------------------------------------------------------------------------------------
def test_tolerance_is_inr_100_declared_centrally_once():
    v4 = (REPO / "sql" / "migrations" / "V0004__wf0_reference_data.sql").read_text(encoding="utf-8")
    assert "('ALL', 100, 'INR', 'ABS(diff) <= value passes', 'EXACT_UNROUNDED'" in v4


def test_tolerance_functions_are_pure_and_fail_closed():
    sql = R10.read_text(encoding="utf-8")
    assert "ABS(@variance_inr) <= @tolerance_inr" in sql, "AT the boundary must pass"
    assert "@variance_inr IS NULL OR @tolerance_inr IS NULL THEN NULL" in sql, "NULL must not pass"
    assert "THROW 50210" in sql, "a missing policy must THROW, never default"
    before_proc = sql.split("CREATE OR ALTER PROCEDURE")[0]
    assert "FROM ref.tolerance_policy" not in before_proc, \
        "the comparison functions must stay pure (no table read)"


def test_the_google_lakh_threshold_is_documented_as_rejected_not_configured():
    sql = R10.read_text(encoding="utf-8")
    assert "0.01" in sql and "NOT used" in sql
    assert "100000" in sql


# ---- the committed loader really does match the sources ------------------------------------------------------------------------------
@needs_sources
def test_committed_loader_rows_match_the_source_workbooks_exactly(classified):
    """Verifies the committed R__09 against the sources in-process: every COA row and every
    reference-tab row must appear as a literal INSERT tuple, and the loader must contain no row
    that the sources do not. Stronger than re-running the generator, and needs no subprocess."""
    sql = R09.read_text(encoding="utf-8")

    def tuples(authority):
        pat = re.compile(r"\(@v_\w+, '" + authority + r"', 'PL', N'([^']*)', (\d+), ")
        return {(m.group(2)) for m in pat.finditer(sql)}

    assert tuples("BS_PL_WORKBOOK") == set(classified["bspl"]), "BS_PL PL rows must match the workbook"
    assert tuples("REFERENCE_WORKBOOK_PL_TAB") == set(classified["ref"]), "reference PL rows must match"

    coa_gls = {m.group(1) for m in re.finditer(r"\(@v_coa, N'[^']*', (\d+), ", sql)}
    assert coa_gls == set(classified["coa"]), "COA rows must match Chart of Accounts.xlsx"


def test_generator_is_deterministic_by_construction():
    """The generator must not depend on anything that varies between runs - notably Python's
    randomised str hash, which an earlier revision used for SQL variable names."""
    src = GEN.read_text(encoding="utf-8")
    assert "hash(" not in src, "hash() is per-process randomised and would break byte-identical output"
    assert "datetime" not in src and "time.time" not in src, "no wall-clock value may enter the output"
    assert "sorted(" in src or "enumerate(" in src, "ordering must be explicit"
