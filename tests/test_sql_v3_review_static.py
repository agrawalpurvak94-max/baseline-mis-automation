"""Static (TEXT-ONLY) regression checks for the V3 review drafts and characterisation of the V2 bundle defects.
NOTHING here executes SQL, parses T-SQL, starts a service or connects to a server. A pass proves that the script TEXT satisfies the written review
rules; it does NOT prove that the T-SQL is syntactically valid or behaves as intended on SQL Server (that is NOT_RUN until an owner-approved,
owner-run validation on a disposable instance). Each rule is also run against deliberately broken copies (negative controls)."""
import hashlib
import json
import pathlib
import re

import pytest

import sql_review_checks as C
from conftest import REPO

DRAFT = REPO / "sql" / "draft"
V3 = DRAFT / "review_v3"
V2 = DRAFT / "MEDREICH_MIS_SQL_DRAFT_REVIEW_V2_bundle"
NAMES = {"01": "DRAFT_01_bootstrap_medreichmis_dev", "02": "DRAFT_02_spike_principal_medreichmis_dev",
         "98": "DRAFT_98_teardown_spike_principal_medreichmis_dev", "99": "DRAFT_99_teardown_medreichmis_dev"}
V3F = {k: V3 / f"{n}_REVIEW_V3.sql" for k, n in NAMES.items()}
V2F = {k: V2 / f"{n}_REVIEW_V2.sql" for k, n in NAMES.items()}
ORIG = {k: DRAFT / f"{n}.sql" for k, n in NAMES.items()}
RANGES = {"01": (51000, 51099), "02": (51100, 51199), "98": (51200, 51299), "99": (51300, 51399)}
EXTERNAL = {"01": ["MIS_LOGIN_PASSWORD", "MIS_EXPECTED_LOGIN_SID"], "02": ["MIS_SPIKE_PASSWORD", "MIS_EXPECTED_SPIKE_LOGIN_SID"],
            "98": ["MIS_CONFIRM_DROP", "MIS_EXPECTED_SPIKE_LOGIN_SID"],
            "99": ["MIS_CONFIRM_DROP", "MIS_EXPECTED_LOGIN_SID", "MIS_BACKUP_DECISION", "MIS_EVIDENCE_RETAINED"]}
NOTE = REPO / "docs" / "sql" / "SQL_DRAFT_V2_REVIEW_AND_RECONCILIATION.md"
ALL = sorted(V3F)


def read(p):
    return pathlib.Path(p).read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def v3():
    return {k: read(p) for k, p in V3F.items()}


@pytest.fixture(scope="module")
def v2():
    return {k: read(p) for k, p in V2F.items()}


# ---- 0. preservation ---------------------------------------------------------------------------------------------------
@pytest.mark.static
def test_originals_v2_bundle_inspect_files_and_plan_docs_are_byte_identical_to_the_pins():
    pins = json.loads((REPO / "tests" / "fixtures" / "sql_review_pins.json").read_text(encoding="utf-8"))["files"]
    bad = [k for k, v in pins.items() if hashlib.sha256((REPO / k).read_bytes()).hexdigest() != v["sha256"]]
    assert bad == [] and len(pins) == 16


@pytest.mark.static
def test_v3_files_are_new_review_versions_and_do_not_replace_any_original():
    assert all(p.exists() for p in V3F.values()) and all(p.exists() for p in ORIG.values()) and all(p.exists() for p in V2F.values())
    assert all(p.name.endswith("_REVIEW_V3.sql") and p.parent == V3 for p in V3F.values())


# ---- 1. generic rules, all four V3 scripts --------------------------------------------------------------------------------
@pytest.mark.static
@pytest.mark.parametrize("k", ALL)
def test_v3_header_states_review_only_never_executed_and_unvalidated(k, v3):
    head = v3[k][:3400].upper()
    assert "REVIEW ONLY" in head and "NOT EXECUTED" in head and "NEVER BEEN EXECUTED" in head and "UNVALIDATED" in head


@pytest.mark.static
@pytest.mark.parametrize("k", ALL)
def test_v3_block_comments_balanced_no_early_termination(k, v3):
    assert C.check_block_comments(v3[k]) == []


@pytest.mark.static
@pytest.mark.parametrize("k", ALL)
def test_v3_no_sqlcmd_variable_syntax_inside_any_comment(k, v3):
    assert C.check_no_variables_in_comments(v3[k]) == []


@pytest.mark.static
@pytest.mark.parametrize("k", ALL)
def test_v3_sqlcmd_variables_defined_or_documented_external_and_never_setvar_overridden(k, v3):
    assert C.check_setvar_vs_external(v3[k], EXTERNAL[k]) == []


@pytest.mark.static
@pytest.mark.parametrize("k", ALL)
def test_v3_throw_codes_unique_and_in_assigned_range(k, v3):
    assert C.check_throw_codes(v3[k], *RANGES[k]) == []


@pytest.mark.static
def test_v3_throw_codes_do_not_overlap_between_scripts(v3):
    seen = {}
    for k, t in v3.items():
        for c in C.THROW.findall(C.strip_comments(t)):
            assert c not in seen, f"{c} in {k} and {seen.get(c)}"
            seen[c] = k


@pytest.mark.static
@pytest.mark.parametrize("k", ALL)
def test_v3_fail_closed_on_error_and_sysadmin_preflight_is_null_safe(k, v3):
    code = C.norm(C.strip_comments(v3[k]))
    assert ":on error exit" in code and "SET XACT_ABORT ON;" in code
    assert "ISNULL(IS_SRVROLEMEMBER(N'sysadmin'), 0) <> 1 THROW" in code           # a NULL result must not fall through


@pytest.mark.static
@pytest.mark.parametrize("k", ALL)
def test_v3_name_guards_exclude_system_and_inventory_databases_and_sa(k, v3):
    code = C.norm(C.strip_comments(v3[k]))
    assert "NOT LIKE N'MedreichMIS[_]%'" in code
    assert "N'master', N'model', N'msdb', N'tempdb', N'MedreichInventoryDev'" in code
    assert "NOT LIKE N'mis[_]%'" in code and "= N'sa'" in code


@pytest.mark.static
@pytest.mark.parametrize("k", ALL)
def test_v3_inventory_resources_are_only_named_in_the_protective_guard(k, v3):
    code = C.strip_comments(v3[k])
    lines = [l for l in code.splitlines() if "Inventory" in l]
    assert all(("N'master'" in l) or l.strip().startswith("THROW") for l in lines), lines
    assert not re.search(r"(?i)USE\s+\[?MedreichInventoryDev|wf1_app|medreich-sqlserver", code)


@pytest.mark.static
@pytest.mark.parametrize("k", ALL)
def test_v3_never_changes_instance_configuration_or_authentication_mode(k, v3):
    assert C.check_forbidden_regex(v3[k], [r"sp_configure", r"RECONFIGURE", r"\bxp_\w+", r"LoginMode", r"DBCC\b", r"SHUTDOWN", r"\bKILL\b",
                                           r"ALTER\s+SERVER", r"ALTER\s+AUTHORIZATION", r"ALTER\s+LOGIN", r"max server memory", r"TRACE\s*FLAG"]) == []


@pytest.mark.static
@pytest.mark.parametrize("k", ALL)
def test_v3_no_forced_disconnect_or_single_user(k, v3):
    assert C.check_forbidden_regex(v3[k], [r"SINGLE_USER", r"ROLLBACK\s+IMMEDIATE", r"RESTRICTED_USER", r"SET\s+OFFLINE"]) == []


@pytest.mark.static
@pytest.mark.parametrize("k", ALL)
def test_v3_no_broad_privileges_and_no_credential_material(k, v3):
    code = C.strip_literals(C.strip_comments(v3[k]))
    assert not re.search(r"(?i)\bdb_owner\b|\bdb_ddladmin\b|\bdb_datawriter\b|\bdb_securityadmin\b|CONTROL SERVER|ALTER ANY LOGIN|ADD_SRVROLEMEMBER|ADD MEMBER \[(?:sysadmin|db_)", code)
    assert not re.search(r"(?i)\bGRANT\s+CONTROL\b|GRANT\s+IMPERSONATE|WITH GRANT OPTION", code)
    raw = v3[k]
    literal_assignment = re.compile("(?i)(?:pass" + "word|p" + "wd)" + r"\s*=\s*['\"][^$'\"]+['\"]")   # built from parts so this file carries no credential-like text
    assert "-P " not in raw and not literal_assignment.search(raw) and ("Pass" + "word=") not in raw


# ---- 2. password handling ----------------------------------------------------------------------------------------------------
@pytest.mark.static
@pytest.mark.parametrize("k,var", [("01", "MIS_LOGIN_PASSWORD"), ("02", "MIS_SPIKE_PASSWORD")])
def test_v3_login_batch_is_minimal_and_secret_variable_appears_exactly_once(k, var, v3):
    assert C.check_secret_variable_single_use(v3[k], var) == []


@pytest.mark.static
@pytest.mark.parametrize("k", ["98", "99"])
def test_v3_teardowns_never_reference_a_password_or_create_logins(k, v3):
    assert C.check_forbidden_regex(v3[k], [r"PASSWORD", r"CREATE\s+LOGIN"]) == []


@pytest.mark.static
@pytest.mark.parametrize("k", ["01", "02"])
def test_v3_creating_scripts_state_password_policy_and_charset_constraints(k, v3):
    head = v3[k][:3200]
    assert "24-64 characters" in head and "[A-Za-z0-9]" in head
    assert "CHECK_POLICY = ON" in v3[k] and "CHECK_EXPIRATION = ON" in v3[k]


# ---- 3. DRAFT_01 (bootstrap) -------------------------------------------------------------------------------------------------
FRAG_01 = [
    "IF ISNULL(CONVERT(int, SERVERPROPERTY(N'IsIntegratedSecurityOnly')), 1) = 1 THROW 51003",
    "IF @lsid IS NOT NULL AND N'$(MIS_EXPECTED_LOGIN_SID)' = N'NONE' THROW 51006",
    "UPPER(CONVERT(nvarchar(200), @lsid, 1)) <> UPPER(N'$(MIS_EXPECTED_LOGIN_SID)')",
    "state_desc <> N'ONLINE' OR user_access_desc <> N'MULTI_USER' OR is_read_only = 1 OR is_trustworthy_on = 1 OR is_db_chaining_on = 1",
    "type = N'S' AND is_disabled = 0 AND ISNULL(default_database_name, N'') = N'$(MIS_DB)' AND ISNULL(credential_id, 0) = 0",
    "is_policy_checked = 1 AND is_expiration_checked = 1",
    "FROM sys.server_role_members WHERE member_principal_id = @lid",
    "NOT (class_desc = N'SERVER' AND permission_name = N'CONNECT SQL' AND state_desc = N'GRANT')",
    "class_desc = N'SERVER_PRINCIPAL' AND major_id = @lid",
    "FROM sys.databases WHERE owner_sid = @lsid2",
    "IF EXISTS (SELECT 1 FROM sys.triggers WHERE parent_class = 0) THROW 51031",
    "principal_id <> ISNULL(DATABASE_PRINCIPAL_ID(N'dbo'), -1)",
    "type = N'R' AND is_fixed_role = 0 AND owning_principal_id",
    "NOT (class = 3 AND major_id = SCHEMA_ID(N'mis') AND permission_name = N'EXECUTE' AND state_desc = N'GRANT')",
    "role_principal_id = @rid AND member_principal_id <> ISNULL(DATABASE_PRINCIPAL_ID(N'$(MIS_LOGIN)'), -1)",
    "WHERE member_principal_id = @rid) THROW 51037",
    "dpr.type = N'S' AND dpr.authentication_type_desc = N'INSTANCE'",
    "JOIN sys.server_principals AS sp ON sp.sid = dpr.sid",
    "ISNULL(dpr.default_schema_name, N'') = N'mis'",
    "role_principal_id <> ISNULL(DATABASE_PRINCIPAL_ID(N'$(MIS_ROLE)'), -1)",
    "WHERE grantee_principal_id = @uid AND NOT (class = 0 AND permission_name = N'CONNECT' AND state_desc = N'GRANT')",
    "EXECUTE AS LOGIN = N'$(MIS_LOGIN)'", "REVERT;", "THROW 51060",
    "MANUAL RECOVERY REQUIRED (R1)", "RECORD_FOR_TEARDOWN",
]


@pytest.mark.static
@pytest.mark.parametrize("frag", FRAG_01, ids=lambda s: s[:48])
def test_v3_01_required_fail_closed_and_adoption_checks_present(frag, v3):
    assert C.check_required_fragments(v3["01"], [frag]) == []


@pytest.mark.static
def test_v3_01_destructive_statements_absent_and_only_own_database_altered(v3):
    assert C.check_forbidden_regex(v3["01"], [r"\bDROP\b", r"\bDELETE\b", r"\bTRUNCATE\b", r"REVOKE"], include_literals=True) == []
    outside = C.strip_literals(C.strip_comments(v3["01"]))
    assert "ALTER DATABASE" not in outside                                  # only inside the dynamic strings of the creation branch
    assert re.findall(r"ALTER DATABASE ' \+ QUOTENAME\(@db\) \+ N' (MODIFY FILE|SET RECOVERY SIMPLE)", C.norm(C.strip_comments(v3["01"]))) == ["MODIFY FILE", "SET RECOVERY SIMPLE"]


@pytest.mark.static
def test_v3_01_marker_is_checked_before_any_database_level_change_and_creation_is_wrapped_in_try_catch(v3):
    assert C.check_order(v3["01"], [r"CREATE DATABASE", r"MIS_PROJECT", r"USE \[\$\(MIS_DB\)\]", r"THROW 51030", r"CREATE SCHEMA|CREATE ROLE|CREATE USER", r"GRANT EXECUTE"]) == []
    code = C.strip_comments(v3["01"])
    assert "BEGIN TRY" in code and "BEGIN CATCH" in code and "THROW;" in code


@pytest.mark.static
def test_v3_01_server_preflight_precedes_every_creation_statement(v3):
    assert C.check_preflight_before_destructive(v3["01"], [r"CREATE DATABASE", r"CREATE LOGIN", r"CREATE ROLE", r"CREATE USER", r"CREATE SCHEMA"], (51000, 51007)) == []


@pytest.mark.static
def test_v3_01_only_one_grant_execute_on_schema_mis(v3):
    grants = re.findall(r"(?im)^\s*GRANT\s+([^;]+);", C.strip_comments(v3["01"]))
    assert [C.norm(g) for g in grants] == ["EXECUTE ON SCHEMA::[mis] TO [$(MIS_ROLE)]"]


@pytest.mark.static
def test_v3_01_effective_permission_assertion_is_fail_closed(v3):
    code = C.norm(C.strip_comments(v3["01"]))
    assert "EXISTS (SELECT 1 FROM @res WHERE (k = N'exec_on_mis' AND v <> 1) OR (k <> N'exec_on_mis' AND v <> 0)) THROW 51060" in code
    assert "IF SUSER_SNAME() <> ORIGINAL_LOGIN() REVERT;" in code
    for key in ("is_sysadmin", "is_db_owner", "view_server_state", "control_server", "alter_any_login", "create_table", "non_mis_db_access", "select_on_ref", "select_on_ctl"):
        assert f"N'{key}'" in code


@pytest.mark.static
def test_v3_01_storage_defaults_are_bounded_and_disclosed_as_an_owner_review_option(v3):
    code = C.norm(C.strip_comments(v3["01"]))
    assert ":setvar MIS_DATA_MAX_MB 1024" in code and ":setvar MIS_LOG_MAX_MB 512" in code and "SET RECOVERY SIMPLE" in code
    assert "OWNER-REVIEW OPTION" in v3["01"][:5600]


# ---- 4. DRAFT_02 (spike principal) ------------------------------------------------------------------------------------------
FRAG_02 = [
    "CREATE USER [$(MIS_SPIKE_OWNER)] WITHOUT LOGIN",
    "CREATE SCHEMA [spk] AUTHORIZATION [$(MIS_SPIKE_OWNER)]",
    "GRANT CREATE TABLE, CREATE VIEW, CREATE PROCEDURE, CREATE FUNCTION TO [$(MIS_SPIKE_ROLE)]",
    "GRANT ALTER, SELECT, INSERT, UPDATE, DELETE, EXECUTE, REFERENCES ON SCHEMA::[spk] TO [$(MIS_SPIKE_ROLE)]",
    "type = N'S' AND authentication_type_desc = N'NONE'",
    "principal_id = ISNULL(DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_OWNER)'), -1)",
    "class = 3 AND major_id = SCHEMA_ID(N'spk') AND grantee_principal_id <> ISNULL(DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_ROLE)'), -1)",
    "permission_name IN (N'ALTER', N'SELECT', N'INSERT', N'UPDATE', N'DELETE', N'EXECUTE', N'REFERENCES')",
    "CONTROL on spk is NOT accepted",
    "JOIN sys.schemas AS b ON b.principal_id = a.principal_id AND b.schema_id <> a.schema_id WHERE a.name = N'spk') THROW 51160",
    "EXECUTE AS LOGIN = N'$(MIS_SPIKE_LOGIN)'", "THROW 51161",
    "authentication_type_desc = N'INSTANCE'", "sp.name = N'$(MIS_SPIKE_LOGIN)'", "ISNULL(dpr.default_schema_name, N'') = N'spk'",
    "FROM sys.databases WHERE owner_sid = @lsid2", "is_policy_checked = 1 AND is_expiration_checked = 1",
]


@pytest.mark.static
@pytest.mark.parametrize("frag", FRAG_02, ids=lambda s: s[:48])
def test_v3_02_required_confinement_and_adoption_checks_present(frag, v3):
    assert C.check_required_fragments(v3["02"], [frag]) == []


@pytest.mark.static
def test_v3_02_schema_is_not_dbo_owned_and_no_control_grant(v3):
    code = C.strip_comments(v3["02"])
    assert not re.search(r"CREATE SCHEMA \[spk\] AUTHORIZATION \[dbo\]", code)
    assert not re.search(r"(?i)GRANT\s+CONTROL", code)
    assert [C.norm(g) for g in re.findall(r"(?im)^\s*GRANT\s+([^;]+);", code)] == [
        "CREATE TABLE, CREATE VIEW, CREATE PROCEDURE, CREATE FUNCTION TO [$(MIS_SPIKE_ROLE)]",
        "ALTER, SELECT, INSERT, UPDATE, DELETE, EXECUTE, REFERENCES ON SCHEMA::[spk] TO [$(MIS_SPIKE_ROLE)]"]


@pytest.mark.static
def test_v3_02_assertions_cover_every_other_schema_and_server_rights(v3):
    code = C.norm(C.strip_comments(v3["02"]))
    for sch in ("dbo", "ref", "run", "stg", "calc", "ctl", "out", "mis"):
        assert f"N'{sch}', N'SCHEMA', N'ALTER'" in code
    for sch in ("dbo", "ref", "run", "stg", "calc", "ctl", "out"):
        assert f"N'{sch}', N'SCHEMA', N'SELECT'" in code
    for key in ("view_server_state", "control_server", "alter_any_login", "alter_any_schema", "create_schema", "alter_any_user", "alter_any_role", "control_database", "control_on_spk", "non_mis_db_access"):
        assert f"N'{key}'" in code


@pytest.mark.static
def test_v3_02_server_preflight_precedes_every_creation_and_no_destructive_statements(v3):
    assert C.check_preflight_before_destructive(v3["02"], [r"CREATE LOGIN", r"CREATE USER", r"CREATE ROLE", r"CREATE SCHEMA"], (51100, 51109)) == []
    assert C.check_forbidden_regex(v3["02"], [r"\bDROP\b", r"\bDELETE\s+FROM\b", r"REVOKE", r"ALTER DATABASE"]) == []   # DELETE is a legitimate permission name


@pytest.mark.static
def test_v3_02_creation_order_owner_user_then_role_then_schema_then_user_then_grants(v3):
    assert C.check_order(v3["02"], [r"WITHOUT LOGIN", r"CREATE ROLE", r"CREATE SCHEMA \[spk\]", r"CREATE USER \[\$\(MIS_SPIKE_LOGIN\)\] FOR LOGIN", r"ADD MEMBER", r"GRANT CREATE TABLE", r"GRANT ALTER, SELECT"]) == []


# ---- 5. DRAFT_98 (spike rollback) --------------------------------------------------------------------------------------------
FRAG_98 = [
    "IF N'$(MIS_CONFIRM_DROP)' <> N'YES-DROP-SPIKE-$(MIS_DB)' THROW 51203",
    "IF N'$(MIS_EXPECTED_SPIKE_LOGIN_SID)' NOT LIKE N'0x[0-9A-Fa-f][0-9A-Fa-f]%'",
    "UPPER(CONVERT(nvarchar(200), @lsid, 1)) <> UPPER(N'$(MIS_EXPECTED_SPIKE_LOGIN_SID)') THROW 51210",
    "FROM sys.dm_exec_sessions WHERE login_name = N'$(MIS_SPIKE_LOGIN)') THROW 51216",
    "FROM sys.databases WHERE owner_sid = @lsid) THROW 51215",
    "dpr.sid = CONVERT(varbinary(85), '$(MIS_EXPECTED_SPIKE_LOGIN_SID)', 1)",
    "parent_object_id = 0 AND type NOT IN (N'U', N'V', N'P', N'FN', N'IF', N'TF')",
    "parent_object_id <> 0 AND type NOT IN (N'PK', N'UQ', N'D', N'C', N'F', N'TR')",
    "sys.types WHERE schema_id = @sid_spk AND is_user_defined = 1", "sys.sequences", "sys.synonyms", "sys.xml_schema_collections",
    "m.is_schema_bound = 1",
    "referenced.schema_id = @sid_spk AND referencing.schema_id <> @sid_spk",
    "ref_t.schema_id = @sid_spk AND par_t.schema_id <> @sid_spk",
    "p.class = 1 AND o.schema_id = @sid_spk",
    "class = 3 AND major_id = @sid_spk AND grantee_principal_id <> ISNULL(DATABASE_PRINCIPAL_ID(N'$(MIS_SPIKE_ROLE)'), -1)",
    "BEGIN TRY BEGIN TRANSACTION;", "COMMIT TRANSACTION;", "IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;",
    "DATABASE-LEVEL CLEANUP FAILED AND WAS ROLLED BACK", "THROW;",
    "REVOKE CREATE TABLE, CREATE VIEW, CREATE PROCEDURE, CREATE FUNCTION FROM [$(MIS_SPIKE_ROLE)]",
    "REVOKE ALTER, SELECT, INSERT, UPDATE, DELETE, EXECUTE, REFERENCES ON SCHEMA::[spk] FROM [$(MIS_SPIKE_ROLE)]",
]


@pytest.mark.static
@pytest.mark.parametrize("frag", FRAG_98, ids=lambda s: s[:48])
def test_v3_98_required_preflight_and_transaction_controls_present(frag, v3):
    assert C.check_required_fragments(v3["98"], [frag]) == []


@pytest.mark.static
def test_v3_98_no_destructive_statement_before_all_preflight_checks_pass(v3):
    assert C.check_preflight_before_destructive(
        v3["98"], [r"DROP\s+(PROCEDURE|VIEW|FUNCTION|TABLE|SCHEMA|USER|ROLE|LOGIN)", r"REVOKE\s", r"ALTER\s+TABLE", r"BEGIN\s+TRANSACTION"], (51200, 51241)) == []


@pytest.mark.static
def test_v3_98_drop_and_revoke_order(v3):
    assert C.check_order(v3["98"], [r"DROP CONSTRAINT", r"DROP PROCEDURE", r"DROP VIEW", r"DROP FUNCTION", r"DROP TABLE", r"REVOKE CREATE TABLE", r"REVOKE ALTER, SELECT",
                                    r"DROP SCHEMA \[spk\]", r"DROP USER \[\$\(MIS_SPIKE_LOGIN\)\]", r"DROP ROLE \[\$\(MIS_SPIKE_ROLE\)\]", r"DROP USER \[\$\(MIS_SPIKE_OWNER\)\]",
                                    r"COMMIT TRANSACTION", r"DROP LOGIN"]) == []


@pytest.mark.static
def test_v3_98_every_revoke_uses_from_not_to(v3):
    revokes = re.findall(r"(?im)^\s*REVOKE\b[^;]*;", C.strip_comments(v3["98"]))
    assert len(revokes) == 2 and all(re.search(r"\bFROM\b", r) and not re.search(r"\bTO\b", r) for r in revokes)


@pytest.mark.static
def test_v3_98_object_drops_are_confined_to_schema_spk(v3):
    code = C.norm(C.strip_comments(v3["98"]))
    builders = re.findall(r"N'(?:DROP (?:PROCEDURE|VIEW|FUNCTION|TABLE)|ALTER TABLE) ' \+ QUOTENAME\(N'([^']+)'\)", code)
    assert len(builders) == 5 and set(builders) == {"spk"}
    assert "QUOTENAME(@" not in code.split("BEGIN TRY BEGIN TRANSACTION;")[1].split("COMMIT TRANSACTION;")[0]


@pytest.mark.static
def test_v3_98_login_drop_is_a_separate_step_after_commit_and_is_reverified(v3):
    code = C.strip_comments(v3["98"])
    assert code.index("COMMIT TRANSACTION") < code.index("DROP LOGIN")
    assert "THROW 51250" in code and "THROW 51251" in code and "sys.dm_exec_sessions" in code.split("DROP LOGIN")[0]


@pytest.mark.static
def test_v3_98_only_schema_spk_database_and_never_touches_other_schemas_or_databases(v3):
    assert C.check_forbidden_regex(v3["98"], [r"DROP\s+DATABASE", r"ALTER\s+DATABASE", r"DROP\s+SCHEMA\s+\[(?!spk\])", r"DROP\s+(USER|ROLE)\s+\[(?!\$\()", r"DROP\s+LOGIN\s+\[(?!\$\(MIS_SPIKE_LOGIN\))"]) == []


@pytest.mark.static
def test_v3_98_does_not_block_on_ordinary_intra_schema_references_and_blocks_external_ones(v3):
    code = C.norm(C.strip_comments(v3["98"]))
    assert "referencing.object_id <> referenced.object_id" not in code
    assert "referencing.schema_id <> @sid_spk" in code and "THROW 51240" in code and "THROW 51241" in code


# ---- 6. DRAFT_99 (full teardown) ---------------------------------------------------------------------------------------------
FRAG_99 = [
    "IF N'$(MIS_CONFIRM_DROP)' <> N'YES-DROP-$(MIS_DB)' THROW 51303",
    "IF N'$(MIS_BACKUP_DECISION)' NOT IN (N'BACKUP-TAKEN', N'SYNTHETIC-ONLY-NO-BACKUP-NEEDED') THROW 51305",
    "IF N'$(MIS_EVIDENCE_RETAINED)' <> N'YES' THROW 51306",
    "name = N'mis_spike_dev')", "THROW 51307",
    "UPPER(CONVERT(nvarchar(200), @lsid, 1)) <> UPPER(N'$(MIS_EXPECTED_LOGIN_SID)') THROW 51310",
    "type = N'S' AND is_disabled = 0", "FROM sys.server_role_members WHERE member_principal_id = @lid) THROW 51312",
    "class_desc = N'SERVER_PRINCIPAL' AND major_id = @lid", "FROM sys.databases WHERE owner_sid = @lsid) THROW 51315",
    "FROM sys.dm_exec_sessions WHERE login_name = N'$(MIS_LOGIN)') THROW 51316",
    "FROM sys.dm_exec_sessions WHERE database_id = DB_ID(@db) AND session_id <> @@SPID) THROW 51322",
    "THROW 51320", "name = N''spk''", "THROW 51323", "sid <> CONVERT(varbinary(85), ''$(MIS_EXPECTED_LOGIN_SID)'', 1)", "THROW 51324",
    "SYNTHETIC-ONLY-NO-BACKUP-NEEDED", "THROW 51325", "ps.row_count",
    "THROW 51340", "THROW 51341", "PREFLIGHT PASSED",
]


@pytest.mark.static
@pytest.mark.parametrize("frag", FRAG_99, ids=lambda s: s[:48])
def test_v3_99_required_preflight_controls_present(frag, v3):
    assert C.check_required_fragments(v3["99"], [frag]) == []


@pytest.mark.static
def test_v3_99_all_preflight_precedes_the_database_drop_and_the_login_drop(v3):
    assert C.check_preflight_before_destructive(v3["99"], [r"DROP DATABASE", r"DROP LOGIN"], (51300, 51325)) == []
    assert C.check_order(v3["99"], [r"THROW 51320", r"DROP DATABASE", r"THROW 51340", r"DROP LOGIN"]) == []


@pytest.mark.static
def test_v3_99_drops_exactly_one_database_and_one_login_and_never_uses_the_database_as_context(v3):
    code = C.strip_comments(v3["99"])
    assert len(re.findall(r"DROP DATABASE", code)) == 1 and len(re.findall(r"DROP LOGIN", code)) == 1
    assert not re.search(r"(?im)^\s*USE\s", code)


@pytest.mark.static
def test_v3_99_ownership_is_established_by_recorded_sid_not_by_name_or_marker_alone(v3):
    code = C.norm(C.strip_comments(v3["99"]))
    assert code.count("N'$(MIS_EXPECTED_LOGIN_SID)'") >= 3 and "NONE" not in code.split("PREFLIGHT PASSED")[0].replace("SYNTHETIC-ONLY-NO-BACKUP-NEEDED", "")


@pytest.mark.static
def test_v3_99_restart_after_partial_failure_is_supported_when_database_is_absent(v3):
    code = C.norm(C.strip_comments(v3["99"]))
    assert "IF DB_ID(@db2) IS NOT NULL" in code and "MIS database already absent; continuing with the login phase." in code
    assert "IF DB_ID(@db) IS NOT NULL BEGIN" in code                   # database-level preflight is conditional; login preflight is not


# ---- 7. cross-cutting: documents and decisions ---------------------------------------------------------------------------------
@pytest.mark.static
def test_review_note_exists_has_findings_matrix_and_keeps_gates_and_memory_threshold():
    t = read(NOTE)
    assert "Gate 1 = NO-GO" in t and "3,000 MB" in t and "not executed" in t.lower()
    assert not re.search(r"(?i)threshold (?:was|is|has been) (?:lowered|relaxed|changed)|Gate 1\s*[:=]\s*GO\b", t)
    for k in ("01", "02", "98", "99"):
        assert re.search(rf"\| F-{k}-\d\d \|", t), k


@pytest.mark.static
def test_every_test_named_in_the_findings_matrix_exists_in_this_module():
    t = read(NOTE)
    me = pathlib.Path(__file__).read_text(encoding="utf-8")
    cited = set(re.findall(r"`(test_[a-z0-9_]+)`", t))
    assert cited, "matrix cites no tests"
    missing = [c for c in cited if not re.search(rf"def {c}\(", me)]
    assert missing == []


@pytest.mark.static
def test_every_matrix_row_has_a_status_severity_and_test_reference():
    rows = [l for l in read(NOTE).splitlines() if re.match(r"\| F-\d\d-\d\d \|", l)]
    assert len(rows) >= 40
    for l in rows:
        cells = [c.strip() for c in l.strip("|").split("|")]
        assert len(cells) == 9, l
        assert cells[4] in ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"), l
        assert cells[5] in ("FIXED", "PARTIALLY FIXED", "UNRESOLVED", "NEW - FIXED IN V3", "NEW - MANUAL"), l
        assert cells[8] != "" and (cells[8] == "n/a" or "`test_" in cells[8] or "NOT_RUN" in cells[8]), l


# ---- 8. V2 characterisation: the defects the matrix claims are really in the V2 text ----------------------------------------------
@pytest.mark.static
def test_v2_defect_secret_variable_expanded_inside_header_comments(v2):
    assert len(re.findall(r"\$\(MIS_LOGIN_PASSWORD\)", v2["01"])) == 2 and len(re.findall(r"\$\(MIS_LOGIN_PASSWORD\)", C.strip_comments(v2["01"]))) == 1
    assert len(re.findall(r"\$\(MIS_SPIKE_PASSWORD\)", v2["02"])) == 2 and len(re.findall(r"\$\(MIS_SPIKE_PASSWORD\)", C.strip_comments(v2["02"]))) == 1
    assert C.check_no_variables_in_comments(v2["01"]) != [] and C.check_no_variables_in_comments(v2["02"]) != []


@pytest.mark.static
def test_v2_defect_login_batch_also_carries_other_statements(v2):
    assert C.check_secret_variable_single_use(v2["01"], "MIS_LOGIN_PASSWORD") != []
    assert C.check_secret_variable_single_use(v2["02"], "MIS_SPIKE_PASSWORD") != []


@pytest.mark.static
def test_v2_defect_98_treats_constraints_as_unexpected_object_types(v2):
    code = C.norm(C.strip_comments(v2["98"]))
    assert "o.type NOT IN (N'U',N'V',N'P',N'FN',N'IF',N'TF')" in code.replace(", ", ",") or "NOT IN (N'U',N'V',N'P',N'FN',N'IF',N'TF')" in code
    assert "parent_object_id" not in code


@pytest.mark.static
def test_v2_defect_98_blocks_every_intra_schema_reference_and_misses_foreign_keys(v2):
    code = C.norm(C.strip_comments(v2["98"]))
    assert "referencing.object_id <> referenced.object_id" in code and "sys.foreign_keys" not in code


@pytest.mark.static
def test_v2_defect_98_principal_cleanup_is_conditional_on_the_schema_existing(v2):
    code = C.strip_comments(v2["98"])
    tx = code[code.index("BEGIN TRANSACTION"):code.index("COMMIT TRANSACTION")]
    assert re.search(r"IF SCHEMA_ID\(N'spk'\) IS NOT NULL\s*BEGIN.*DROP USER.*DROP ROLE", tx, flags=re.S)


@pytest.mark.static
def test_v2_defect_98_role_permission_preflight_runs_after_objects_were_dropped_inside_the_transaction(v2):
    code = C.strip_comments(v2["98"])
    assert code.index("EXEC (@drop)") < code.index("THROW 50041") and code.index("BEGIN TRANSACTION") < code.index("EXEC (@drop)")


@pytest.mark.static
def test_v2_defect_98_and_99_login_ownership_rests_on_name_type_and_default_database_only(v2):
    for k in ("98", "99"):
        code = C.strip_comments(v2[k])
        assert "sys.server_principals WHERE name" in code and "MIS_EXPECTED" not in code and not re.search(r"sid", C.strip_literals(code).lower())


@pytest.mark.static
def test_v2_defect_99_forces_disconnects_and_has_no_session_or_backup_gate(v2):
    code = C.strip_comments(v2["99"])
    assert "SINGLE_USER WITH ROLLBACK IMMEDIATE" in code and "dm_exec_sessions" not in code and "BACKUP" not in code.upper()


@pytest.mark.static
def test_v2_defect_99_leaves_the_spike_login_and_has_no_restart_attestation(v2):
    code = C.strip_comments(v2["99"])
    assert "mis_spike_dev" not in code and "MIS_EVIDENCE" not in code


@pytest.mark.static
def test_v2_defect_02_spike_schema_is_dbo_owned_and_role_gets_control(v2):
    code = C.norm(C.strip_comments(v2["02"]))
    assert "CREATE SCHEMA [spk] AUTHORIZATION [dbo]" in code and "GRANT CONTROL ON SCHEMA::[spk]" in code


@pytest.mark.static
def test_v2_defect_01_role_member_and_user_direct_permission_checks_are_missing(v2):
    code = C.norm(C.strip_comments(v2["01"]))
    assert "member_principal_id = DATABASE_PRINCIPAL_ID(N'$(MIS_LOGIN)')" in code
    assert "role_principal_id = DATABASE_PRINCIPAL_ID(N'$(MIS_ROLE)') AND rm.member_principal_id <>" not in code      # other members of the role are never checked
    assert "grantee_principal_id = @uid" not in code and "authentication_type_desc" not in code and "is_fixed_role" not in code


@pytest.mark.static
def test_v2_defect_01_has_no_effective_permission_assertion_and_no_authentication_mode_check(v2):
    code = C.strip_comments(v2["01"])
    assert "EXECUTE AS" not in code and "IsIntegratedSecurityOnly" not in code and "HAS_PERMS_BY_NAME" not in code


@pytest.mark.static
def test_v2_defect_01_02_login_exists_checks_use_the_deprecated_suser_id_and_null_unsafe_comparisons(v2):
    for k in ("01", "02"):
        code = C.strip_comments(v2[k])
        assert "SUSER_ID(" in code and "p.default_database_name <> N" in code and "IS_SRVROLEMEMBER(N'sysadmin') <> 1" in code and "ISNULL(IS_SRVROLEMEMBER" not in code


@pytest.mark.static
def test_v2_defect_all_four_lack_a_recorded_login_sid_gate(v2):
    for k in ("01", "02", "98", "99"):
        assert "MIS_EXPECTED" not in v2[k]


# ---- 9. negative controls: the checks must catch deliberately broken copies ----------------------------------------------------------
@pytest.mark.static
def test_negative_control_variable_in_comment_is_detected(v3):
    bad = v3["01"].replace("Purpose :", "Purpose $(MIS_LOGIN_PASSWORD) :", 1)
    assert C.check_no_variables_in_comments(bad) != [] and C.check_secret_variable_single_use(bad, "MIS_LOGIN_PASSWORD") != []


@pytest.mark.static
def test_negative_control_extra_statement_in_login_batch_is_detected(v3):
    bad = v3["01"].replace("CHECK_EXPIRATION = ON;\nGO", "CHECK_EXPIRATION = ON;\nPRINT N'created';\nGO", 1)
    assert bad != v3["01"] and C.check_secret_variable_single_use(bad, "MIS_LOGIN_PASSWORD") != []


@pytest.mark.static
def test_negative_control_stray_comment_terminator_is_detected(v3):
    bad = v3["01"].replace("Purpose :", "xp_*/ Purpose :", 1)
    assert bad != v3["01"] and C.check_block_comments(bad) != []


@pytest.mark.static
def test_negative_control_destructive_before_preflight_is_detected(v3):
    bad = v3["99"].replace("SET NOCOUNT ON;", "SET NOCOUNT ON;\nDROP DATABASE [x];", 1)
    assert C.check_preflight_before_destructive(bad, [r"DROP DATABASE"], (51300, 51325)) != []


@pytest.mark.static
def test_negative_control_missing_marker_throw_is_detected(v3):
    bad = v3["99"].replace("THROW 51320", "PRINT 51320", 1)
    assert C.check_required_fragments(bad, ["THROW 51320"]) != []


@pytest.mark.static
def test_negative_control_revoke_after_role_drop_is_detected(v3):
    code = v3["98"]
    bad = code.replace("REVOKE CREATE TABLE, CREATE VIEW", "DROP ROLE [$(MIS_SPIKE_ROLE)]; REVOKE CREATE TABLE, CREATE VIEW", 1)
    assert bad != code and C.check_order(bad, [r"REVOKE CREATE TABLE", r"DROP ROLE"]) != []
    assert C.check_order(code.replace("REVOKE CREATE TABLE, CREATE VIEW", "REVOKE_REMOVED", 1), [r"REVOKE CREATE TABLE", r"DROP ROLE"]) != []


@pytest.mark.static
def test_negative_control_duplicate_and_out_of_range_throw_codes_are_detected(v3):
    assert C.check_throw_codes(v3["98"] + "\nTHROW 51200, N'x', 1;", *RANGES["98"]) != []
    assert C.check_throw_codes(v3["98"] + "\nTHROW 90000, N'x', 1;", *RANGES["98"]) != []


@pytest.mark.static
def test_negative_control_forbidden_single_user_and_external_setvar_are_detected(v3):
    assert C.check_forbidden_regex(v3["99"] + "\nALTER DATABASE x SET SINGLE_USER WITH ROLLBACK IMMEDIATE;", [r"SINGLE_USER", r"ROLLBACK\s+IMMEDIATE"]) != []
    assert C.check_setvar_vs_external(v3["99"].replace(":setvar MIS_DB", ":setvar MIS_CONFIRM_DROP x\n:setvar MIS_DB", 1), EXTERNAL["99"]) != []


@pytest.mark.static
def test_negative_control_undefined_variable_is_detected(v3):
    assert C.check_setvar_vs_external(v3["02"] + "\nPRINT N'$(MIS_UNDEFINED_THING)';", EXTERNAL["02"]) != []
