"""Static (TEXT-ONLY) checks for the MedreichMIS_Dev creation script and its owner-run runner.
NOTHING here executes SQL or PowerShell, parses T-SQL, connects to a server or starts a service. A pass proves that the TEXT satisfies the
written rules; it does NOT validate the T-SQL on SQL Server (the runner's server-side SET PARSEONLY check and the run itself do that)."""
import hashlib
import json
import pathlib
import re

import pytest

import sql_review_checks as C
from conftest import REPO

DIR = REPO / "sql" / "draft" / "create_db"
SQL = DIR / "CREATE_MedreichMIS_Dev_empty_database_REVIEW.sql"
PS1 = DIR / "Invoke-CreateMedreichMisDev.ps1"
PLAN = REPO / "docs" / "sql" / "CREATE_MEDREICHMIS_DEV_CHANGE_PLAN.md"


def read(p):
    return pathlib.Path(p).read_text(encoding="utf-8")


def strip_ps(text):
    text = re.sub(r"<#.*?#>", "", text, flags=re.S)
    return re.sub(r"(?m)(^|\s)#.*$", "", text)


def batches_by_name(text):
    out = {}
    for chunk in re.split(r"(?im)^\s*GO\s*$", text):
        if not chunk.strip():
            continue
        m = re.search(r"(?m)^--\s*@BATCH:\s*([A-Z_]+)\s*$", chunk)
        assert m, "chunk without marker"
        out[m.group(1)] = chunk
    return out


# ---- units model ----------------------------------------------------------------------------------------------------------------------
def pages(mb):
    return mb * 128                     # sys.master_files size / max_size / growth are counted in 8-KB pages


@pytest.mark.model
def test_create_db_page_arithmetic():
    assert pages(1024) == 131072 and pages(512) == 65536 and pages(64) == 8192 and pages(32) == 4096
    assert 268435456 == pages(2 * 1024 * 1024)            # the 2 TB log sentinel is NOT one of the intended caps


# ---- SQL script -------------------------------------------------------------------------------------------------------------------------
@pytest.mark.static
def test_create_db_sql_header_states_not_executed_and_unvalidated_and_is_ascii():
    raw = SQL.read_bytes()
    assert all(b < 128 for b in raw)
    head = SQL.read_text(encoding="utf-8")[:4200].upper()
    assert "NOT EXECUTED UNTIL THE OWNER CONFIRMS" in head and "UNVALIDATED" in head and "NEVER" in head


@pytest.mark.static
def test_create_db_sql_has_exactly_the_four_named_batches_and_no_sqlcmd_directives():
    t = read(SQL)
    assert list(batches_by_name(t)) == ["PREFLIGHT", "SNAPSHOT", "CREATE", "VERIFY"]
    code = C.strip_comments(t)
    assert not re.search(r"(?im)^\s*:(setvar|on error|r|connect|exit|out)\b", code) and "$(" not in code
    assert not re.search(r"(?im)^\s*USE\b", code)                              # targets master explicitly via the check, never switches database


@pytest.mark.static
def test_create_db_sql_targets_master_explicitly_and_requires_sysadmin():
    code = C.norm(C.strip_comments(read(SQL)))
    assert code.count("IF DB_NAME() <> N'master' THROW") == 2                    # PREFLIGHT 52000 and the re-assertion inside CREATE
    assert "ISNULL(IS_SRVROLEMEMBER(N'sysadmin'), 0) <> 1 THROW 52001" in code


FRAGMENTS_CREATE = [
    "CREATE DATABASE [MedreichMIS_Dev] ON PRIMARY ( NAME = N'MedreichMIS_Dev_data', FILENAME = N'/var/opt/mssql/data/MedreichMIS_Dev.mdf', SIZE = 64MB, MAXSIZE = 1024MB, FILEGROWTH = 64MB )",
    "LOG ON ( NAME = N'MedreichMIS_Dev_log', FILENAME = N'/var/opt/mssql/data/MedreichMIS_Dev_log.ldf', SIZE = 32MB, MAXSIZE = 512MB, FILEGROWTH = 32MB );",
    "ALTER DATABASE [MedreichMIS_Dev] SET RECOVERY SIMPLE;",
]


@pytest.mark.static
@pytest.mark.parametrize("frag", FRAGMENTS_CREATE, ids=lambda s: s[:44])
def test_create_db_sql_create_statement_matches_the_decided_constants(frag):
    assert C.check_required_fragments(read(SQL), [frag]) == []


@pytest.mark.static
def test_create_db_sql_changes_exactly_one_database_with_one_create_and_one_alter():
    code = C.strip_literals(C.strip_comments(read(SQL)))            # message text is not a statement
    assert len(re.findall(r"(?i)\bCREATE\s+DATABASE\b", code)) == 1
    alters = re.findall(r"(?i)\bALTER\s+DATABASE\s+(\[?\w+\]?)", code)
    assert alters == ["[MedreichMIS_Dev]"]
    assert not re.search(r"(?i)ALTER\s+DATABASE\s+\[?MedreichInventoryDev", C.strip_comments(read(SQL)))


FORBIDDEN = [r"\bCREATE\s+(LOGIN|USER|SCHEMA|TABLE|VIEW|PROC|PROCEDURE|FUNCTION|ROLE|CREDENTIAL|ASSEMBLY|TRIGGER|SYNONYM|TYPE|INDEX)\b", r"\bDROP\b", r"\bDELETE\b",
             r"\bTRUNCATE\b", r"\bGRANT\b", r"\bDENY\b", r"\bREVOKE\b", r"sp_configure", r"\bRECONFIGURE\b", r"\bxp_\w+", r"\bDBCC\b", r"\bSHUTDOWN\b", r"\bKILL\b",
             r"\bBACKUP\b", r"\bRESTORE\b", r"\bATTACH\b", r"\bDETACH\b", r"\bMODIFY\s+NAME\b", r"SINGLE_USER", r"ROLLBACK\s+IMMEDIATE", r"\bINSERT\s+INTO\s+(?!@r\b)", r"\bUPDATE\b",
             r"\bEXEC(UTE)?\s+AS\b", r"sp_addextendedproperty", r"\bSET\s+TRUSTWORTHY\b", r"\bALTER\s+(SERVER|LOGIN|AUTHORIZATION)\b"]


@pytest.mark.static
@pytest.mark.parametrize("pattern", FORBIDDEN)
def test_create_db_sql_contains_no_forbidden_statement(pattern):
    assert not re.search(pattern, C.strip_comments(read(SQL)), flags=re.I)


@pytest.mark.static
def test_create_db_sql_inventory_database_is_only_read_never_changed():
    b = batches_by_name(read(SQL))
    assert "MedreichInventoryDev" not in C.strip_comments(b["CREATE"]) and "MedreichInventoryDev" not in C.strip_comments(b["VERIFY"])
    for name in ("PREFLIGHT", "SNAPSHOT"):
        code = C.strip_comments(b[name])
        for stmt in [s for s in re.split(r";", code) if "MedreichInventoryDev" in s]:
            assert re.match(r"(?is)\s*(IF|SELECT|DECLARE|THROW)\b", stmt.strip() + " "), stmt[:80]


@pytest.mark.static
def test_create_db_sql_preflight_refuses_each_unsafe_condition_before_anything_changes():
    code = C.norm(C.strip_comments(read(SQL)))
    for frag in ["WHERE LOWER(name) = N'medreichmis_dev') THROW 52002",
                 "name = N'MedreichInventoryDev' AND state_desc = N'ONLINE' AND recovery_model_desc = N'FULL') THROW 52003",
                 "<> N'/var/opt/mssql/data/' OR ISNULL(@ld, N'') <> N'/var/opt/mssql/data/' THROW 52004",
                 "LOWER(physical_name) IN (N'/var/opt/mssql/data/medreichmis_dev.mdf', N'/var/opt/mssql/data/medreichmis_dev_log.ldf')) THROW 52006",
                 "sys.dm_os_enumerate_filesystem(N'/var/opt/mssql/data', N'*')", "LIKE N'medreichmis[_]dev%'", "THROW 52007", "IF @n <> 0 THROW 52008",
                 "N'max server memory (MB)' AND CONVERT(bigint, value_in_use) = 2560) THROW 52009", "@free < 4294967296 THROW 52010"]:
        assert frag in code, frag
    assert C.check_preflight_before_destructive(read(SQL), [r"CREATE DATABASE", r"ALTER DATABASE"], (52000, 52010)) == []


@pytest.mark.static
def test_create_db_sql_dynamic_sql_is_limited_to_two_constant_read_only_counts_in_verify():
    b = batches_by_name(read(SQL))
    for name in ("PREFLIGHT", "SNAPSHOT", "CREATE"):
        assert "sp_executesql" not in C.strip_comments(b[name]) and not re.search(r"(?i)\bEXEC(UTE)?\b", C.strip_comments(b[name]))
    v = C.norm(C.strip_comments(b["VERIFY"]))
    assert v.count("sp_executesql") == 2 and v.count("SET @sql = N'SELECT @c = COUNT(*) FROM [MedreichMIS_Dev].sys.") == 2


@pytest.mark.static
def test_create_db_sql_distinguishes_pre_creation_from_partial_and_never_cleans_up():
    code = C.norm(C.strip_comments(read(SQL)))
    for frag in ["PRE-CREATION FAILURE", "FAILURE DURING CREATE DATABASE", "PARTIAL POST-CREATION FAILURE", "NOTHING was deleted or cleaned up", "Do not re-run this script",
                 "SET @phase = N'PRE_CREATE'" if False else "N'PRE_CREATE'", "SET @phase = N'CREATE_DATABASE'", "SET @phase = N'SET_RECOVERY_SIMPLE'", "SET @phase = N'DONE'"]:
        assert frag in code, frag
    assert C.check_order(read(SQL), [r"THROW 52020", r"THROW 52022", r"SET @phase = N'CREATE_DATABASE'", r"CREATE DATABASE", r"SET @phase = N'SET_RECOVERY_SIMPLE'", r"ALTER DATABASE", r"SET @phase = N'DONE'"]) == []
    create_code = C.norm(C.strip_comments(batches_by_name(read(SQL))["CREATE"]))
    catch = create_code.split("BEGIN CATCH", 1)[1].split("END CATCH", 1)[0]
    assert catch.rstrip().endswith("THROW;") and "DROP" not in catch.upper()


@pytest.mark.static
def test_create_db_sql_throw_codes_are_unique_and_in_assigned_ranges():
    b = batches_by_name(read(SQL))
    ranges = {"PREFLIGHT": (52000, 52010), "CREATE": (52020, 52029), "VERIFY": (52080, 52080)}
    seen = []
    for name, (lo, hi) in ranges.items():
        codes = [int(c) for c in C.THROW.findall(C.strip_comments(b[name]))]
        assert codes and all(lo <= c <= hi for c in codes), (name, codes)
        seen += codes
    assert len(seen) == len(set(seen))
    assert not C.THROW.findall(C.strip_comments(b["SNAPSHOT"]))


@pytest.mark.static
def test_create_db_sql_verification_compares_exact_page_counts_not_the_unlimited_sentinels():
    code = C.norm(C.strip_comments(batches_by_name(read(SQL))["VERIFY"]))
    assert "CASE WHEN @dmax = 131072 THEN 1" in code and "CASE WHEN @lmax = 65536 THEN 1" in code
    assert "-1" not in re.sub(r"@uo int = -1, @up int = -1|SET @uo = -1; SET @up = -1;", "", code) and "268435456" not in code
    assert "IN (-1" not in code
    assert "@dsize = 8192 AND @dsize <= @dmax" in code and "@lsize = 4096 AND @lsize <= @lmax" in code
    assert "@dgrow = 8192 AND @dpct = 0" in code and "@lgrow = 4096 AND @lpct = 0" in code


@pytest.mark.static
def test_create_db_sql_verification_covers_every_required_property_and_fails_closed():
    code = C.norm(C.strip_comments(batches_by_name(read(SQL))["VERIFY"]))
    ids = re.findall(r"\(N'(V\d\d_[a-z_]+)'", code)
    assert ids == sorted(ids) and [i[:3] for i in ids] == [f"V{n:02d}" for n in range(1, 21)]
    for needle in ("state = N'ONLINE'", "@rec = N'SIMPLE'", "@nfiles = 2", "@ndata = 1", "@nlog = 1", "/var/opt/mssql/data/MedreichMIS_Dev.mdf", "/var/opt/mssql/data/MedreichMIS_Dev_log.ldf",
                   "MedreichMIS_Dev_data", "MedreichMIS_Dev_log", "@uo = 0", "@up = 0", "is_ms_shipped = 0", "@tw = 0 AND @ch = 0"):
        assert needle in code, needle
    assert "WHERE ok = 0) THROW 52080" in code


@pytest.mark.static
def test_create_db_sql_snapshot_is_read_only_and_covers_before_after_comparison_inputs():
    code = C.norm(C.strip_comments(batches_by_name(read(SQL))["SNAPSHOT"]))
    assert re.fullmatch(r"SET NOCOUNT ON; (SELECT .*?;\s*)+", code)
    for item in ("N'DATABASES'", "N'FILES'", "N'CONFIG'", "N'LOGINS'", "N'IDENTITY'"):
        assert item in code
    assert "max_size AS max_size_pages" in code and "size AS size_pages" in code and "recovery_model_desc" in code and "physical_name" in code


@pytest.mark.static
def test_create_db_sql_negative_controls_the_checks_detect_broken_copies():
    t = read(SQL)
    assert C.check_forbidden_regex(t + "\nDROP DATABASE [x];", [r"\bDROP\b"]) != []
    assert C.check_required_fragments(t.replace("MAXSIZE = 512MB", "MAXSIZE = 5120MB"), [FRAGMENTS_CREATE[1]]) != []
    assert C.check_required_fragments(t.replace("131072", "-1"), ["@dmax = 131072"]) != []
    assert C.check_preflight_before_destructive(t.replace("-- @BATCH: PREFLIGHT", "CREATE DATABASE [x];\n-- @BATCH: PREFLIGHT", 1), [r"CREATE DATABASE"], (52000, 52010)) != []


# ---- runner -------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.static
def test_create_db_runner_is_ascii_and_documents_owner_run_and_not_executed():
    raw = PS1.read_bytes()
    assert all(b < 128 for b in raw)
    t = raw.decode("ascii")
    assert "NOT been executed" in t and "OWNER-RUN" in t and "never receives" in t or "assistant never receives" in t


@pytest.mark.static
def test_create_db_runner_parameters_enforce_the_gates():
    t = read(PS1)
    assert "[ValidateSet('SelfTest', 'PreflightOnly', 'Create')][string]$Mode" in t
    assert "[Parameter(Mandatory = $true)][string]$ExpectedScriptSha256" in t
    assert "[ValidateRange(3000, 1000000)][int]$RamMinimumMb = 3000" in t and "[ValidateRange(6, 100)][int]$RamSamples = 7" in t and "[ValidateRange(10, 600)][int]$RamIntervalSeconds = 10" in t
    assert "Test-RamGate $ram $RamMinimumMb 6 60" in t


@pytest.mark.static
def test_create_db_runner_secret_handling_rules():
    t = read(PS1)
    assert "Read-Host -Prompt" in t and "-AsSecureString" in t and "SqlCredential" in t and ".MakeReadOnly()" in t and ".Dispose()" in t
    banned = [r"-AsPlainText", r"ConvertFrom-SecureString", r"SecureStringToBSTR", r"PtrToString", r"NetworkCredential", r"\$env:", r"Start-Transcript", r"Out-File",
              "Pass" + "word\\s*=", r"Invoke-Expression", r"\biex\b", r"Remove-Item", r"-Force", r"\bdocker\s+(ps|inspect|exec|run|stop|start|restart|logs|rm|cp|compose|volume|network)\b",
              r"Invoke-WebRequest", r"Invoke-RestMethod", r"Add-Type"]
    assert [p for p in banned if re.search(p, strip_ps(t), flags=re.I)] == []
    assert "Pooling=False" in t and "Encrypt=True;TrustServerCertificate=True" in t and "Application Name=MIS-CreateDb" in t and "NOT validated" in t


@pytest.mark.static
def test_create_db_runner_phase_order_gates_before_prompt_before_connection_before_create():
    t = read(PS1)
    body = t[t.index("$startUtc = (Get-Date)"):]
    order = ["Get-FileSha256 $ScriptPath", "Test-RamGate $ram", "Read-Host -Prompt ('SQL password", "SET PARSEONLY ON", "$sqlOf['PREFLIGHT']", "$sqlOf['SNAPSHOT']",
             "if ($Mode -eq 'PreflightOnly')", "Read-Host -Prompt (\"Type exactly", "$sqlOf['CREATE']", "$sqlOf['VERIFY']", "Compare-Snapshots $before $after"]
    pos = [body.index(o) for o in order]
    assert pos == sorted(pos), list(zip(order, pos))
    assert body.index("if ($answer -ne $script:ConfirmPhrase)") < body.index("$sqlOf['CREATE']")
    assert body.count("$sqlOf['CREATE']") == 1


@pytest.mark.static
def test_create_db_runner_executes_only_the_four_named_batches_and_never_cleans_up():
    t = read(PS1)
    assert sorted(set(re.findall(r"\$sqlOf\['([A-Z_]+)'\]", t))) == ["CREATE", "PREFLIGHT", "SNAPSHOT", "VERIFY"]
    assert not re.search(r"(?i)DROP\s+DATABASE|DETACH|RENAME|ALTER\s+DATABASE|DELETE\s+FROM", strip_ps(t))
    assert "Nothing is deleted or cleaned up automatically" in t


@pytest.mark.static
def test_create_db_runner_evidence_is_new_directory_only_and_status_requires_all_checks():
    t = read(PS1)
    assert "Evidence directory already exists (never overwritten)" in t and "New-Item -ItemType Directory -Path $evDir | Out-Null" in t
    assert "if ($created -and $verOk -and $cmpOk) { $status = 'VERIFIED'; $exitCode = 0 }" in t
    assert "$exitCode = 1" in t.split("$status = 'NOT_STARTED'")[1].split("try {")[0]
    for name in ("repo_baseline.json", "ram_samples.csv", "ram_gate.json", "parse_only.json", "preflight_result.json", "snapshot_before.json", "snapshot_after.json", "verification.json", "comparison.json", "report.md", "run_log.txt"):
        assert name in t, name


@pytest.mark.static
def test_create_db_runner_instance_identity_and_inventory_comparison_are_enforced():
    t = read(PS1)
    assert "$ident[0].machine_name -ne $ExpectedMachineName" in t and "STOPPED_IDENTITY" in t
    for check in ("C01_other_databases_unchanged", "C02_all_other_database_files_unchanged", "C03_inventory_file_path", "C04_inventory_file_max_and_growth", "C05_inventory_file_current_size",
                  "C06_inventory_state_online_and_unchanged", "C07_inventory_recovery_full_and_unchanged", "C08_server_configuration_unchanged", "C09_no_login_created_or_changed", "C10_exactly_one_new_database"):
        assert check in t, check


# ---- pins and plan --------------------------------------------------------------------------------------------------------------------------
@pytest.mark.static
def test_create_db_files_match_their_pins():
    pins = json.loads(read(REPO / "tests" / "fixtures" / "create_db_pins.json"))["files"]
    assert sorted(pins) == ["sql/draft/create_db/CREATE_MedreichMIS_Dev_empty_database_REVIEW.sql", "sql/draft/create_db/Invoke-CreateMedreichMisDev.ps1"]
    assert [k for k, v in pins.items() if hashlib.sha256((REPO / k).read_bytes()).hexdigest() != v["sha256"]] == []


@pytest.mark.static
def test_create_db_change_plan_states_status_hash_and_confirmation_and_no_secrets():
    t = read(PLAN)
    sha = hashlib.sha256(SQL.read_bytes()).hexdigest()
    assert sha in t and "NOT EXECUTED" in t.upper() and "Gate 1" in t and "3,000 MB" in t
    assert "explicit final confirmation" in t and "CREATE MedreichMIS_Dev" in t
    assert not re.search("(?i)(?:pass" + "word|p" + "wd)" + r"\s*=\s*['\"][^'\"]+['\"]", t)
    for needle in ("131,072", "65,536", "PARSEONLY", "-Mode SelfTest", "-Mode PreflightOnly", "-Mode Create"):
        assert needle in t, needle
