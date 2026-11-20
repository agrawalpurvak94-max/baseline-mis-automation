"""Static (TEXT-ONLY) checks for the Q-026 / Q-027 design note and characterisation of the V3 scripts' assumptions.
NOTHING here executes SQL, parses T-SQL, contacts n8n or starts a service. A pass proves that the design text and the V3 script text say what the
review note claims; it does NOT validate the T-SQL on SQL Server and does NOT show that the proposed principal is confined (that is the owner-run
disposable-instance matrix VT-01..VT-32, all NOT_RUN)."""
import hashlib
import json
import pathlib
import re

import pytest

import sql_review_checks as C
from conftest import REPO

V3 = REPO / "sql" / "draft" / "review_v3"
S01 = V3 / "DRAFT_01_bootstrap_medreichmis_dev_REVIEW_V3.sql"
S02 = V3 / "DRAFT_02_spike_principal_medreichmis_dev_REVIEW_V3.sql"
S99 = V3 / "DRAFT_99_teardown_medreichmis_dev_REVIEW_V3.sql"
DESIGN = REPO / "docs" / "sql" / "MIS_CLAUDE_SQL_DEV_ACCESS_DESIGN.md"
DOCS = REPO / "docs"


def read(p):
    return pathlib.Path(p).read_text(encoding="utf-8")


def lines(p):
    return read(p).splitlines()


# ---- 0. preservation -----------------------------------------------------------------------------------------------------------------
@pytest.mark.static
def test_q027_v3_pinned_files_unchanged():
    pins = json.loads(read(REPO / "tests" / "fixtures" / "sql_v3_pins.json"))["files"]
    assert len(pins) == 6
    assert [k for k, v in pins.items() if hashlib.sha256((REPO / k).read_bytes()).hexdigest() != v["sha256"]] == []


# ---- 1. units model: sys.database_files.max_size is counted in 8-KB pages ---------------------------------------------------------------
PAGES_PER_MB = 128                      # 1 MB = 1024 KB / 8 KB
UNLIMITED_SENTINELS = (-1, 268435456)   # -1 grow until disk full; 268435456 pages = 2 TB (default log "unlimited")


def expected_pages(mb):
    return mb * PAGES_PER_MB


def current_v3_cap_check(max_sizes):
    """What DRAFT_01 V3 L256 computes: the number of files whose max_size is one of the unlimited sentinels."""
    return sum(1 for m in max_sizes if m in UNLIMITED_SENTINELS)


def proposed_cap_check(files, data_mb, log_mb):
    """Proposed correction (NOT applied): count files whose max_size differs from the intended cap. files = [(type, max_size)]; type 0 rows, 1 log."""
    bad = 0
    for ftype, m in files:
        want = expected_pages(log_mb if ftype == 1 else data_mb)
        bad += 0 if m == want else 1
    return bad


@pytest.mark.model
def test_q027_max_size_units_are_8kb_pages_and_sentinels():
    assert expected_pages(1024) == 131072 and expected_pages(512) == 65536
    assert expected_pages(2 * 1024 * 1024) == 268435456            # 2 TB expressed in MB -> the log "unlimited" sentinel
    assert PAGES_PER_MB == 1024 // 8


@pytest.mark.model
def test_q027_proposed_cap_verification_model_catches_the_cases_the_current_query_misses():
    good = [(0, 131072), (1, 65536)]
    assert current_v3_cap_check([m for _, m in good]) == 0 and proposed_cap_check(good, 1024, 512) == 0
    cases = {
        "no_growth_allowed": [(0, 0), (1, 65536)],
        "huge_but_not_sentinel": [(0, 65536000), (1, 65536)],      # about 500 GB
        "cap_never_applied_but_set_to_other_value": [(0, 131072), (1, 4194304)],
        "swapped_caps": [(0, 65536), (1, 131072)],
        "wrong_units_mb_as_pages": [(0, 1024), (1, 512)],
    }
    for name, files in cases.items():
        assert current_v3_cap_check([m for _, m in files]) == 0, name        # the current query passes every one of these
        assert proposed_cap_check(files, 1024, 512) > 0, name                # the proposed check does not
    for files in ([(0, -1), (1, 65536)], [(0, 131072), (1, 268435456)]):
        assert current_v3_cap_check([m for _, m in files]) == 1 and proposed_cap_check(files, 1024, 512) == 1


# ---- 2. characterisation of the V3 scripts (the findings in the design note) -------------------------------------------------------------
@pytest.mark.static
def test_q027_v3_01_cap_verification_only_counts_unbounded_sentinels():
    ls = lines(S01)
    assert "max_size IN (-1, 268435456)" in ls[255] and "files_with_unbounded_growth_expect_0" in ls[255]
    code = C.norm(C.strip_comments(read(S01)))
    assert code.count("max_size") == 1                                        # the only use: the sentinel count
    assert "* 128" not in code and "131072" not in code and "65536" not in code
    assert "MAXSIZE = " in ls[95] and "$(MIS_LOG_MAX_MB)" in ls[96] and "$(MIS_DATA_MAX_MB)" in ls[96]


@pytest.mark.static
def test_q027_v3_01_cap_verification_is_report_only_and_not_asserted():
    ls = lines(S01)
    assert "recovery_model_desc" in ls[254]
    code = C.strip_comments(read(S01))
    label = code.index("files_with_unbounded_growth_expect_0")
    tail = code[code.rfind("GO", 0, label):]                                  # the batch that carries the verification result sets
    assert "THROW" not in tail                                                # nothing after the verification result sets can stop the script
    assert "0 unbounded files" in ls[264] and "SIMPLE recovery" in ls[264]


@pytest.mark.static
def test_q027_v3_01_caps_and_recovery_apply_only_when_the_database_is_created():
    raw = read(S01)
    code = C.strip_comments(raw)
    assert code.count("SET RECOVERY SIMPLE") == 1 and code.count("MODIFY FILE") == 1
    creation, existing = code.split("ELSE\nBEGIN", 1)
    assert "SET RECOVERY SIMPLE" in creation and "MODIFY FILE" in creation
    existing_branch = existing.split("IF EXISTS (SELECT 1 FROM sys.databases WHERE name = @db", 1)[0]
    assert "recovery_model" not in existing_branch and "max_size" not in existing_branch and "MAXSIZE" not in existing_branch


@pytest.mark.static
def test_q027_v3_header_still_labels_simple_recovery_an_owner_review_option():
    assert "OWNER-REVIEW OPTION" in read(S01)[:5600] and "owner-review option A4" in read(S01)


@pytest.mark.static
def test_q027_v3_01_runtime_role_gets_schema_wide_execute():
    code = C.norm(C.strip_comments(read(S01)))
    assert "GRANT EXECUTE ON SCHEMA::[mis] TO [$(MIS_ROLE)]" in code
    assert "GRANT EXECUTE ON OBJECT::" not in code
    assert "class = 3 AND major_id = SCHEMA_ID(N'mis') AND permission_name = N'EXECUTE'" in code     # the role preflight accepts only the schema-level grant


@pytest.mark.static
def test_q027_v3_all_production_schemas_are_dbo_owned_so_they_chain_together():
    code = C.strip_comments(read(S01))
    owners = re.findall(r"CREATE SCHEMA \[(\w+)\]\s+AUTHORIZATION \[(\w+)\]", code)
    assert sorted(n for n, _ in owners) == ["calc", "ctl", "mis", "out", "ref", "run", "stg"] and {o for _, o in owners} == {"dbo"}


@pytest.mark.static
def test_q027_v3_01_foreign_grant_allowlists_are_hardcoded():
    c1, c2 = C.norm(C.strip_comments(read(S01))), C.norm(C.strip_comments(read(S02)))
    assert "DATABASE_PRINCIPAL_ID(N'mis_spike_role')" in c1                    # hard-coded name in 01
    assert "DATABASE_PRINCIPAL_ID(N'mis_exec_role')" in c2                     # hard-coded name in 02
    assert "mis_dev_role" not in c1 + c2 and "mis_claude" not in c1 + c2


@pytest.mark.static
def test_q027_v3_01_02_do_not_assert_server_cross_db_ownership_chaining():
    for p in (S01, S02):
        code = C.strip_comments(read(p))
        assert "cross db ownership chaining" not in code.lower() and "sys.configurations" not in code
        assert "is_db_chaining_on = 1" in code                                 # only the database option is tested


@pytest.mark.static
def test_q027_v3_99_refuses_only_the_spike_login_and_row_guard_excludes_only_spk():
    code = C.norm(C.strip_comments(read(S99)))
    assert code.count("name = N'mis_spike_dev'") == 1 and "mis_claude" not in code
    assert "SCHEMA_NAME(o.schema_id) <> N''spk''" in code and "N''dev''" not in code


@pytest.mark.static
def test_q027_v3_record_row_lacks_server_identity_executor_and_purpose():
    for p in (S01, S02):
        code = C.strip_comments(read(p))
        row = code[code.index("RECORD_FOR_TEARDOWN"):]
        row = row.split("GO", 1)[0]
        assert "@@SERVERNAME" not in row and "SUSER_SNAME" not in row and "SYSUTCDATETIME" not in row and "purpose" not in row.lower()


@pytest.mark.static
def test_q027_v3_assertion_schema_lists_do_not_include_a_dev_schema():
    for p in (S01, S02):
        code = C.norm(C.strip_comments(read(p)))
        assert "N'dev'" not in code and "mis_dev" not in code and "mis_claude" not in code


# ---- 3. the design note ----------------------------------------------------------------------------------------------------------------
@pytest.mark.static
def test_q027_design_note_exists_and_keeps_gate1_no_go_and_memory_gate():
    t = read(DESIGN)
    assert "Gate 1 = NO-GO" in t and "3,000 MB" in t
    assert not re.search(r"(?i)Gate 1\s*[:=]\s*GO\b|threshold (?:was|is|has been) (?:lowered|relaxed|changed)", t)
    assert "Nothing in this task was executed" in t and "no Docker command" in t and "nothing was committed or pushed" in t


@pytest.mark.static
def test_q027_design_records_q026_and_q027_decisions():
    t = read(DESIGN)
    assert "keep the proposed MIS development database on `SIMPLE` recovery" in t
    assert "no `ALTER DATABASE` is executed" in t and "owner-reviewed design item" in t
    assert "provisionally `mis_claude_dev`" in t and "owner retains control" in t and "Inventory remains protected" in t


@pytest.mark.static
def test_q027_design_states_simple_recovery_is_not_a_backup_strategy():
    t = read(DESIGN)
    assert "does not replace" in t and "backup, retention and recovery strategy" in t and "no point-in-time recovery" in t


@pytest.mark.static
def test_q027_design_principal_is_provisional_and_not_created():
    t = read(DESIGN)
    assert "provisional" in t and "is **not** created" in t and "No principal, login, user, role, schema, database or file named in this note has been created" in t


@pytest.mark.static
def test_q027_design_lists_all_forbidden_privileges():
    t = read(DESIGN)
    for token in ("`sysadmin`", "`db_owner`", "`CONTROL SERVER`", "`ALTER ANY LOGIN`", "`ALTER ANY DATABASE`", "`VIEW SERVER STATE`", "`IMPERSONATE ANY LOGIN`",
                  "`CONTROL` (it would let the role grant rights on `dev` to others)", "HAS_DBACCESS('MedreichInventoryDev') = 0"):
        assert token in t, token
    sec = t.split("### 4.3")[1].split("### 4.4")[0]
    assert "Not granted" in sec and "`CONTROL SERVER`" in sec.split("Not granted", 1)[1]


@pytest.mark.static
def test_q027_design_covers_isolation_topics():
    t = read(DESIGN)
    for topic in ("Ownership chaining", "Cross-database ownership chaining", "TRUSTWORTHY", "Database owner", "Inherited role membership", "Effective vs direct permissions",
                  "Module execution context", "Other external reach", "Shared-engine impact", "cross db ownership chaining", "linked servers"):
        assert topic in t, topic
    assert "schema grants alone" in t and "separate MIS sandbox database or a separate MIS SQL instance" in t


@pytest.mark.static
def test_q027_design_trust_record_is_outside_repository_and_has_required_fields():
    t = read(DESIGN)
    assert "C:\\ProgramData\\MedreichMIS\\TrustRegistry\\" in t and "outside the repository" in t
    sec = t.split("## 8. Trusted SID evidence record")[1].split("## 9.")[0]
    for field in ("principal_name", "login_sid_hex", "login_create_date_server_time", "database_name", "purpose", "approval_reference", "evidence_reference",
                  "prev_entry_sha256", "entry_sha256", "secret_reference", "script_hashes"):
        assert f"`{field}`" in sec, field
    assert "append-only" in sec and "elevated" in sec and "out of band" in sec


@pytest.mark.static
def test_q027_design_documents_the_trust_boundary_limits():
    t = read(DESIGN)
    assert "identity check, not a secret and not cryptographic proof of ownership" in t
    assert "`CREATE LOGIN … WITH SID`" in t and "same non-elevated account" in t
    assert "UAC elevation" in t


@pytest.mark.static
def test_q027_design_dpapi_limits_are_stated():
    t = read(DESIGN)
    assert "not from other processes of the same account" in t and "runtime secret must not be stored in this profile" in t
    assert "never appears in a connection string, command line, environment variable, log, transcript or repository file" in t


@pytest.mark.static
def test_q027_design_shared_n8n_blocker_and_alternative():
    t = read(DESIGN)
    assert "BLOCKER B-N8N-1" in t and "A0" in t and "A1" in t and "R-033" in t
    for e in ("`C:\\Users\\suruc\\.n8n`", "n8nio/n8n:latest", "HostIp" if "HostIp" in t else "empty host IP", "X-N8N-API-KEY", "bind mount"):
        assert e in t, e
    for cap in ("Inspect workflows and executions", "Edit, create, delete, activate, deactivate workflows", "Execute a workflow", "Read credential secrets from the data directory",
                "Reuse a credential without seeing it"):
        assert cap in t, cap
    assert "Any executable workflow, and any credential stored in the shared n8n, must be assumed usable by any Claude session" in t
    assert "Workflow names, folders or tags are labels, not boundaries" in t
    assert "[U]" in t and "Unknown" in t


@pytest.mark.static
def test_q027_design_verification_matrix_complete_and_not_run():
    t = read(DESIGN)
    rows = [l for l in t.splitlines() if re.match(r"\| VT-\d\d \|", l)]
    assert [re.match(r"\| (VT-\d\d) \|", l).group(1) for l in rows] == [f"VT-{i:02d}" for i in range(1, 33)]
    assert all(l.rstrip().endswith("| NOT_RUN |") for l in rows)
    area = " ".join(rows)
    for needle in ("Permitted DDL", "Permitted DML", "Other databases denied", "Ownership" if "Ownership" in area else "chain", "Execution context", "Cross-database chaining", "Inherited roles",
                   "SID checks", "Trust record", "Interrupted setup", "Credential handling", "EXECUTE AS", "HAS_DBACCESS", "Files and recovery", "Runtime scope", "Real-data guard"):
        assert needle in area, needle
    assert "No live test is authorised" in t.replace("no live test is authorised", "No live test is authorised") or "no live test is authorised" in t


@pytest.mark.static
def test_q027_design_findings_rows_wellformed_and_cite_existing_tests():
    t = read(DESIGN)
    rows = [l for l in t.splitlines() if re.match(r"\| F-Q27-\d\d \|", l)]
    ids = [re.match(r"\| (F-Q27-\d\d) \|", l).group(1) for l in rows]
    assert ids == [f"F-Q27-{i:02d}" for i in range(1, 15)]
    me = pathlib.Path(__file__).read_text(encoding="utf-8")
    for l in rows:
        cells = [c.strip() for c in l.strip("|").split("|")]
        assert len(cells) == 6, l
        assert cells[3] in ("HIGH", "MEDIUM", "LOW", "INFO") and cells[2] != "" and cells[4] != ""
        assert "`test_q027_" in cells[5] or cells[5].startswith("NOT_RUN"), l
        for name in re.findall(r"`(test_q027_[a-z0-9_]+)`", cells[5]):
            assert re.search(rf"def {name}\(", me), name
    assert t.index("11.1 Database-file cap verification") < t.index("11.2 Findings matrix")        # the max_size finding is reported before any correction


@pytest.mark.static
def test_q027_design_no_credential_material():
    t = read(DESIGN)
    assert not re.search("(?i)(?:pass" + "word|p" + "wd)" + r"\s*=\s*['\"][^'\"]+['\"]", t)
    assert not re.search(r"0x[0-9A-Fa-f]{20,}", t) and "Pass" + "word=" not in t


@pytest.mark.static
def test_q027_decision_log_and_open_questions_updated():
    dl, oq = read(DOCS / "decision-log.md"), read(DOCS / "open-questions.md")
    for i in (20, 21, 22):
        assert f"| DL-0{i} |" in dl
    assert "keep the proposed MIS development database on `SIMPLE` recovery" in dl and "mis_claude_dev" in dl and "Gate 1" in dl.split("| DL-021 |")[1]
    assert "Drafted" in dl.split("| DL-022 |")[1].split("|")[1]                                 # the shared-n8n handling is a proposal, not a decision
    for q in range(28, 35):
        assert f"| Q-0{q} |" in oq
    q26 = [l for l in oq.splitlines() if l.startswith("| Q-026 |")][0]
    q27 = [l for l in oq.splitlines() if l.startswith("| Q-027 |")][0]
    assert "Owner decision 2026-10-22 (DL-020)" in q26 and "SIMPLE" in q26 and "Owner design decision 2026-10-22 (DL-021)" in q27
    assert "NO-GO" in oq and "3,000" in oq


@pytest.mark.static
def test_q027_requirements_register_rows():
    rr = read(DOCS / "requirements-register.md")
    assert "| R-038 |" in rr and "| R-039 |" in rr and "MIS_CLAUDE_SQL_DEV_ACCESS_DESIGN.md" in rr
    assert "B-N8N-1" in rr.split("| R-039 |")[1].split("\n")[0]


@pytest.mark.static
def test_q027_readme_index_mentions_the_design_note():
    assert "sql/MIS_CLAUDE_SQL_DEV_ACCESS_DESIGN.md" in read(DOCS / "README.md")
