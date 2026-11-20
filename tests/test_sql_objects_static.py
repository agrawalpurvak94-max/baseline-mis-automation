"""Static lint of the numbered migrations and repeatable SQL objects (text only; nothing is executed here).
The live behaviour is proven by the recorded evidence in test_wf0_sql_evidence.py."""
import re

import pytest

from conftest import REPO

MIG = sorted((REPO / "sql" / "migrations").glob("V*.sql"))
REP = sorted((REPO / "sql" / "repeatable").glob("R__*.sql"))
ALL = MIG + REP
# finding codes defined by the WF-0 oracle (phase1/wf0_logic.py ERROR_CODES) plus the target-only OPMIS_* codes of docs/design/03 section 5
ORACLE_CODES = {"WF0_INPUT_FILE_MISSING", "WF0_SHEET_MISSING", "WF0_REQUIRED_COLUMN_MISSING", "WF0_INVALID_GL", "WF0_INVALID_PROFIT_CENTRE", "WF0_INVALID_AMOUNT", "WF0_INVALID_DATE",
                "WF0_INVALID_PERIOD", "WF0_COMPANY_CODE_MISMATCH", "WF0_NATURE_MISMATCH", "WF0_UNEXPECTED_KE5Z_GL", "WF0_DUPLICATE_RAW_TB_GL", "WF0_BLANK_ROW_EXCLUDED",
                "WF0_NON_DATA_ROW_EXCLUDED", "WF0_NONAUTHORITATIVE_SOURCE_PRESENT", "WF0_SOURCE_LOCATION_EXCEPTION", "WF0_SOURCE_LOCATION_EXCEPTION_REJECTED",
                "WF0_INVALID_AGGREGATED_RECORD", "WF0_DUPLICATE_AGGREGATE_KEY", "WF0_AGGREGATE_GL_NOT_IN_RAW_TB", "WF0_RECON_FAIL", "WF0_UPSTREAM_WF01_NOT_PASSED"}
TARGET_CODES = {"OPMIS_STG_COUNT_MISMATCH", "OPMIS_INPUT_CONTRACT_LIMITATION", "OPMIS_CONTROL_DATA_MISSING", "OPMIS_CONTROL_DATA_INCOMPLETE", "OPMIS_CONTROL_DATA_MALFORMED",
                "OPMIS_REGISTRY_WRITE_FAILED", "OPMIS_BUILD_VALIDATION_FAILED", "OPMIS_INPUT_CHANGED_DURING_RUN"}


def text(p):
    return p.read_text(encoding="utf-8")


@pytest.mark.static
def test_migrations_are_numbered_contiguously_and_named():
    nums = [int(re.match(r"V(\d{4})__[a-z0-9_]+\.sql$", p.name).group(1)) for p in MIG]
    assert nums == list(range(1, len(nums) + 1)) and len(nums) >= 6


@pytest.mark.static
def test_sql_files_are_ascii_and_carry_no_secrets_or_forbidden_statements():
    forbidden = [r"\bsa\b\s*(=|login|password)", r"(?i)password\s*=", r"(?i)\bpwd\s*=", r"(?i)MedreichInventoryDev", r"(?i)\bDROP\s+(DATABASE|SCHEMA|LOGIN|USER|TABLE)\b", r"(?i)\bTRUNCATE\b",
                 r"(?i)\bCREATE\s+(LOGIN|USER)\b", r"(?i)\bALTER\s+(SERVER|LOGIN|DATABASE)\b", r"(?i)\bGRANT\b", r"(?i)\bxp_cmdshell\b", r"(?i)\bsp_configure\b", r"(?i)\bOPENROWSET\b", r"(?i)\bBULK\s+INSERT\b"]
    for p in ALL:
        raw = p.read_bytes()
        assert all(b < 128 for b in raw), p.name
        t = text(p)
        code = re.sub(r"--[^\n]*", "", t)
        # Strip string literals before scanning for forbidden STATEMENTS: a quoted literal can never
        # be an executable statement, and reference data legitimately contains these words (e.g. the
        # GL short text N'Defered Govt Grant'). T-SQL escapes a quote by doubling it, so '(?:[^']|'')*'
        # consumes a whole literal. The ASCII check above still runs on the raw bytes.
        code = re.sub(r"N?'(?:[^']|'')*'", "''", code)
        for pat in forbidden:
            assert not re.search(pat, code), (p.name, pat)


@pytest.mark.static
def test_no_table_lives_in_the_runtime_schema_and_runtime_objects_are_procedures_or_functions():
    for p in MIG:
        code = re.sub(r"--[^\n]*", "", text(p))
        schemas = re.findall(r"(?i)CREATE\s+TABLE\s+(?!#)(\w+)\.", code)
        assert "mis" not in [s.lower() for s in schemas], p.name
        assert set(s.lower() for s in schemas) <= {"ref", "run", "stg", "calc", "ctl", "out"}, (p.name, schemas)
        assert not re.search(r"(?i)CREATE\s+TABLE\s+(?!#)(?!\w+\.)", code), p.name        # every table is schema-qualified
    for p in REP:
        code = re.sub(r"--[^\n]*", "", text(p))
        assert not re.search(r"(?i)\bCREATE\s+TABLE\s+(?!#)", code), p.name
        for m in re.finditer(r"(?i)CREATE\s+(?:OR\s+ALTER\s+)?(PROCEDURE|FUNCTION|VIEW)\s+([\w\.]+)", code):
            kind, name = m.group(1).upper(), m.group(2).lower()
            if kind == "PROCEDURE":
                assert name.startswith("mis.usp_"), name
            elif kind == "FUNCTION":
                assert name.startswith("mis.fn_"), name
            else:
                assert name.startswith("stg.v_"), name


@pytest.mark.static
def test_every_procedure_raises_for_an_unknown_run_and_none_swallows_errors():
    for p in REP:
        t = text(p)
        for m in re.finditer(r"(?is)CREATE OR ALTER PROCEDURE (mis\.usp_[a-z0-9_]+)(.*?)(?=\nGO\b|\Z)", t):
            name, body = m.group(1), m.group(2)
            if name in ("mis.usp_run_create",) or "usp_wf01_load_fbl3n" in name or "usp_wf01_load_ke5z" in name:
                continue
            if "@run_id" in body.split("AS", 1)[0] and name != "mis.usp_run_ensure_step":     # ensure_step delegates to begin_step, which raises 50001
                assert "THROW" in body, name                                                    # contract violations are RAISED, never returned silently
            assert not re.search(r"(?i)BEGIN\s+CATCH\s*END\s+CATCH", body), name


@pytest.mark.static
def test_finding_codes_in_sql_are_only_the_oracle_codes_and_documented_opmis_codes():
    used = set()
    for p in REP:
        used |= set(re.findall(r"'((?:WF0|OPMIS)_[A-Z0-9_]+)'", text(p)))
    assert used, "no finding codes found"
    assert used <= ORACLE_CODES | TARGET_CODES, sorted(used - ORACLE_CODES - TARGET_CODES)
    # WF0_INVALID_AGGREGATED_RECORD is structurally impossible in SQL (the hand-off columns are NOT NULL); every other oracle code is implemented
    assert ORACLE_CODES - {"WF0_INVALID_AGGREGATED_RECORD"} <= used, sorted(ORACLE_CODES - used)
    assert {"WF0_RECON_FAIL", "WF0_SOURCE_LOCATION_EXCEPTION_REJECTED", "WF0_UPSTREAM_WF01_NOT_PASSED", "WF0_DUPLICATE_RAW_TB_GL"} <= used


@pytest.mark.static
def test_no_hardcoded_business_constants_in_procedures():
    """Tolerance, GL bounds, BS/PL threshold, company code and rounding come from ref.* rows - never literals in the procedures."""
    for p in REP:
        if not p.name.startswith(("R__04", "R__05")):
            continue
        code = re.sub(r"--[^\n]*", "", text(p))
        code = re.sub(r"'[^']*'", "''", code)
        for pat in (r"\b2999999\b", r"\b9999999\b", r"\b1000000\b", r"[<>]?=\s*100\b(?!\d)", r"'1000'"):
            assert not re.search(pat, code), (p.name, pat)


@pytest.mark.static
def test_secrets_file_is_git_ignored_and_tools_never_print_the_password():
    ignore = (REPO / ".gitignore").read_text(encoding="utf-8")
    assert re.search(r"(?m)^secrets/\s*$", ignore)
    for p in list((REPO / "sql" / "tools").glob("*")) + list((REPO / "sql" / "migrate").glob("*")) + list((REPO / "tests" / "sqlharness").glob("*.ps1")):
        t = p.read_text(encoding="utf-8")
        for line in t.splitlines():
            if re.search(r"(?i)write-host|write-output|out-file|set-content|add-content", line):
                assert not re.search(r"(?i)\$kv\[['\"]Password|\$password|-AsPlainText|ConvertFrom-SecureString", line), (p.name, line)
        assert "-AsPlainText" not in t and "ConvertFrom-SecureString" not in t, p.name
