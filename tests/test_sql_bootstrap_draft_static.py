"""Static safety lint of the REVIEW-ONLY SQL bootstrap draft. The draft is never executed; these tests only read its text.
A pass here means 'the text satisfies the written safety rules' -- NOT that the script works on a real SQL Server (NOT_RUN)."""
import pathlib
import re

import pytest

from conftest import REPO

BOOT = REPO / "sql" / "draft" / "DRAFT_01_bootstrap_medreichmis_dev.sql"
TEAR = REPO / "sql" / "draft" / "DRAFT_99_teardown_medreichmis_dev.sql"


def code(p):
    t = p.read_text(encoding="utf-8")
    t = re.sub(r"/\*.*?\*/", "", t, flags=re.S)
    return re.sub(r"--[^\n]*", "", t)


@pytest.fixture(scope="module", params=[BOOT, TEAR], ids=lambda p: p.name)
def script(request):
    p = request.param
    assert p.exists()
    return p


@pytest.mark.static
def test_header_declares_review_only_not_executed(script):
    head = script.read_text(encoding="utf-8")[:600].upper()
    assert "REVIEW ONLY" in head and "NOT EXECUTED" in head


@pytest.mark.static
def test_fails_closed_on_errors_and_requires_admin(script):
    c = code(script)
    assert ":on error exit" in c and "IS_SRVROLEMEMBER(N'sysadmin') <> 1" in c and "THROW" in c


@pytest.mark.static
def test_no_credential_material(script):
    t = script.read_text(encoding="utf-8")
    assert not re.search(r"(?i)password\s*=\s*N?'(?!\$\()[^']+'", t)                   # only the sqlcmd variable form is allowed
    assert not re.search(r"(?i)\bsa\b\s*(?:/|:|=)", code(script))
    assert "-P " not in t and "-v MIS_LOGIN_PASSWORD" not in t


@pytest.mark.static
def test_bootstrap_password_comes_only_from_environment_variable():
    c = code(BOOT)
    assert len(re.findall(r"\$\(MIS_LOGIN_PASSWORD\)", c)) == 1
    assert re.search(r"CREATE LOGIN \[\$\(MIS_LOGIN\)\] WITH PASSWORD = N'\$\(MIS_LOGIN_PASSWORD\)'", c)
    assert "CHECK_POLICY = ON" in c and "CHECK_EXPIRATION = ON" in c
    assert "EXEC (N'CREATE LOGIN" not in c and "sp_executesql" not in c.split("CREATE LOGIN")[1].split("GO")[0]    # login batch is not dynamic SQL


@pytest.mark.static
def test_bootstrap_checks_existence_before_creating():
    c = code(BOOT)
    assert "IF DB_ID(@db) IS NULL" in c and "IF SUSER_ID(N'$(MIS_LOGIN)') IS NULL" in c
    assert "IF SCHEMA_ID(" in c and "DATABASE_PRINCIPAL_ID(" in c
    assert "MIS_PROJECT" in c and "THROW 50001" in c and "THROW 50002" in c and "THROW 50003" in c


@pytest.mark.static
def test_bootstrap_never_modifies_or_drops_existing_objects():
    c = code(BOOT).upper()
    for banned in ("DROP ", "ALTER LOGIN", "ALTER DATABASE", "ALTER SERVER", "SP_CONFIGURE", "RECONFIGURE", "DBCC", "TRUNCATE", "DELETE ", "XP_CMDSHELL"):
        assert banned not in c, banned
    assert "ALTER ROLE [$(MIS_ROLE)] ADD MEMBER" in code(BOOT)          # the only ALTER: adding our own login to our own role


@pytest.mark.static
def test_bootstrap_grants_are_least_privilege():
    c = code(BOOT)
    grants = re.findall(r"(?im)^\s*GRANT\s+([^;]+);", c)
    assert grants == ["EXECUTE ON SCHEMA::[mis] TO [$(MIS_ROLE)]"], grants
    assert c.upper().count("IS_SRVROLEMEMBER(N'SYSADMIN')") == 1             # sysadmin appears only as the preflight check
    up = re.sub(r"N?'[^']*'", "''", c).upper()                               # string literals (messages, names) removed: keywords only
    for banned in ("SYSADMIN", "DB_OWNER", "CONTROL SERVER", "CONTROL ON", "ALTER ANY", "VIEW SERVER STATE", "SERVER ROLE", "SP_ADDSRVROLEMEMBER",
                   "DB_DATAWRITER", "DB_DATAREADER", "DB_DDLADMIN"):
        assert banned not in up, banned


@pytest.mark.static
def test_bootstrap_touches_only_the_mis_database_after_creation():
    c = code(BOOT)
    uses = re.findall(r"(?im)^\s*USE\s+(\S+?);", c)
    assert uses == ["[$(MIS_DB)]"]
    assert not re.search(r"(?i)\b(medreich_inventory|inventory|master|msdb|tempdb)\b\s*\.", c)


@pytest.mark.static
def test_bootstrap_creates_no_tables_or_procedures_yet():
    c = code(BOOT).upper()
    for banned in ("CREATE TABLE", "CREATE VIEW", "CREATE PROCEDURE", "CREATE PROC ", "CREATE FUNCTION", "INSERT ", "UPDATE "):
        assert banned not in c, banned


@pytest.mark.static
def test_teardown_is_guarded_by_confirmation_token_and_marker():
    c = code(TEAR)
    assert "$(MIS_CONFIRM_DROP)" in c and "THROW 50011" in c and "THROW 50012" in c and "THROW 50013" in c
    assert c.count("DROP DATABASE") == 1 and c.count("DROP LOGIN") == 1


@pytest.mark.static
def test_names_match_the_design_decision_dl008():
    c = code(BOOT)
    assert ":setvar MIS_DB     MedreichMIS_Dev" in c and ":setvar MIS_LOGIN  mis_n8n_dev" in c
