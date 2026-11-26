"""Static guards for sql/repeatable/R__30_mis_sap_staging_fast.sql -- the faster SAP staging path.

Offline only: these read the .sql text, never a database. What they pin is everything about R__30 that a later
edit could break silently, and each one exists because of something that actually went wrong or was actually
measured while it was written (see docs/migration/full-mis-performance-2026-11-26.md):

  * the SINGLE-PARSE FORM. `CROSS APPLY OPENJSON(cells) WITH (c01 '$[0]', ...)` looks like the same thing and
    returns one row PER ARRAY ELEMENT -- the first version of R__30 had exactly that and multiplied 220,491
    staged rows into 3,421,979. The cell paths must sit in the SAME WITH clause that reads the row.
  * the OVER-LONG CELL GUARD (50075), and that it measures with LEN and not DATALENGTH. `OPENJSON ... WITH
    (c01 nvarchar(500) ...)` TRUNCATES SILENTLY where the shipped JSON_VALUE path raises 8152, so without this
    guard R__30 would quietly stage a shortened cell. LEN (not DATALENGTH) because an INSERT into nvarchar(500)
    itself drops excess TRAILING SPACES silently, so a 505-character cell ending in 5 spaces must still pass.
  * the SAME REFUSALS and the SAME RESULT COLUMNS as the shipped procedures, so no n8n node has to be edited.
  * ADDITIVE ONLY: two new procedure names, no DROP, no ALTER TABLE, no write to anything but stg.sap_export_row
    and run.run_event -- which is what makes applying R__30 inert until a caller is deliberately repointed.
  * CRLF, because the migration journal hashes the file's RAW BYTES.
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REP = os.path.join(ROOT, "sql", "repeatable")
R30_PATH = os.path.join(REP, "R__30_mis_sap_staging_fast.sql")
ROLLBACK_PATH = os.path.join(ROOT, "sql", "rollback", "R__30_rollback.sql")


def code(text):
    """The statements only. R__30 carries a long explanatory header that names the very constructs these guards
    forbid (CROSS APPLY OPENJSON, JSON_VALUE, CURSOR, DATALENGTH), so a guard must read the SQL, not the prose."""
    return "\n".join(re.sub(r"--.*$", "", line) for line in text.splitlines())


R30 = open(R30_PATH, encoding="utf-8").read()
R30C = code(R30)
R06 = open(os.path.join(REP, "R__06_mis_input_contract.sql"), encoding="utf-8").read()
R08 = open(os.path.join(REP, "R__08_mis_compact_workflow.sql"), encoding="utf-8").read()


def proc(text, name):
    m = re.search(r"CREATE OR ALTER PROCEDURE mis\.%s\b.*?(?=\nGO)" % re.escape(name), text, re.S)
    assert m, name
    return m.group(0)


FAST_BATCH = code(proc(R30, "usp_stage_rows_batch_fast"))
FAST_FILE = code(proc(R30, "usp_stage_input_file_fast"))
OLD_BATCH = code(proc(R06, "usp_stage_rows_batch"))
OLD_FILE = code(proc(R08, "usp_stage_input_file"))
OLD_FILE_RAW = proc(R08, "usp_stage_input_file")


# ---- bytes and shape -------------------------------------------------------------------------------------------
def test_file_is_crlf_only():
    b = open(R30_PATH, "rb").read()
    assert b.count(b"\n") == b.count(b"\r\n") and b.count(b"\n") > 0


def test_exactly_two_new_procedures_and_nothing_else_created():
    assert re.findall(r"CREATE OR ALTER PROCEDURE (\S+)", R30) == \
        ["mis.usp_stage_rows_batch_fast", "mis.usp_stage_input_file_fast"]
    assert "CREATE OR ALTER FUNCTION" not in R30 and "CREATE OR ALTER VIEW" not in R30
    # the only CREATE TABLE is the session-local shredding table
    assert re.findall(r"CREATE TABLE (\S+)", R30) == ["#n", "#n"]


def test_additive_only_no_drop_no_alter_no_other_writes():
    for verb in ("DROP ", "ALTER TABLE", "TRUNCATE", "GRANT ", "CREATE SCHEMA", "sp_rename"):
        assert verb not in R30C, verb
    # nothing is UPDATEd or DELETEd anywhere, and the only tables written are the two the shipped procedures write
    assert "UPDATE " not in R30C and "DELETE " not in R30C
    assert sorted(set(re.findall(r"INSERT (?:INTO )?(\w+\.\w+)", R30C))) == ["run.run_event", "stg.sap_export_row"]


# ---- the single-parse form, which is the whole point -----------------------------------------------------------
def test_cell_paths_are_in_the_same_with_clause_not_a_cross_apply_over_cells():
    # the trap: OPENJSON over an ARRAY with a WITH clause returns one row PER ELEMENT
    assert not re.search(r"CROSS APPLY OPENJSON\(\s*j\.cells\s*\)\s*WITH", R30C)
    assert "'$[0]'" not in R30C and "'$[49]'" not in R30C        # the per-element path form, never used here
    for i in range(50):
        assert "'$.cells[%d]'" % i in R30C, i
    assert R30C.count("'$.cells[0]'") == 2 and R30C.count("'$.cells[49]'") == 2


def test_no_json_value_per_cell_anywhere():
    """52 parses per row is the thing being removed; JSON_VALUE survives only for the intake's own scalar fields."""
    assert "JSON_VALUE(j.cells" not in R30C
    assert set(re.findall(r"JSON_VALUE\((@?\w+)", R30C)) <= {"@intake_json"}


def test_each_cells_array_is_parsed_once_for_count_and_length_together():
    """One unkeyed OPENJSON per row yields BOTH the element count and the longest element -- not one each."""
    assert R30C.count("FROM OPENJSON(j.cells)") == 2
    assert R30C.count("SELECT n_cells = COUNT(*), max_len = MAX(LEN([value])) FROM OPENJSON(j.cells)") == 2


def test_immutability_guard_is_except_and_not_a_hand_written_or_chain():
    for p in (FAST_BATCH, FAST_FILE):
        assert "\n        EXCEPT\n" in p
        assert "IS NULL AND" not in p            # R__06's 150-term NULL-safe OR chain


# ---- the refusals ----------------------------------------------------------------------------------------------
def throws(p):
    return sorted(set(re.findall(r"THROW (\d+)", p)))


def test_batch_procedure_keeps_exactly_the_shipped_refusals_plus_the_new_length_guard():
    assert throws(FAST_BATCH) == sorted(set(throws(OLD_BATCH) + ["50075"]))


def test_file_procedure_keeps_exactly_the_shipped_refusals_plus_the_new_length_guard():
    """The shipped file procedure EXEC'd the batch procedure once per batch through a cursor, so the row-level
    refusals were reachable THROUGH it. _fast shreds every batch in one statement, so it has to make those same
    refusals itself: its set is the shipped file procedure's, plus the row-level ones it absorbed, plus 50075.

    50002 is the one shipped number deliberately absent: an invalid @logical_name cannot reach it, because the
    run.run_submission_file lookup above refuses first with 50102 (and that column's own CHECK constraint allows
    only the three codes), so it was already unreachable on this path."""
    absorbed = ["50070", "50071", "50072", "50073", "50074"]
    assert throws(FAST_FILE) == sorted(set(throws(OLD_FILE) + absorbed + ["50075"]))
    assert "50002" not in throws(FAST_FILE)
    assert "50002" not in throws(OLD_FILE)


def test_every_shipped_refusal_keeps_its_own_message_word_for_word():
    for old, new, skip in ((OLD_BATCH, FAST_BATCH, ()), (OLD_FILE, FAST_FILE, ()),
                           # the row-level refusals the file procedure absorbed from the batch procedure it used
                           # to EXEC; 50002 is the documented exception (unreachable on this path -- 50102 first)
                           (OLD_BATCH, FAST_FILE, ("50002",))):
        for num, msg in re.findall(r"THROW (\d+), (N'[^']*')", old):
            if num in skip:
                continue
            assert "THROW %s, %s" % (num, msg) in new, num


def test_the_over_long_cell_guard_uses_LEN_and_is_present_in_both_procedures():
    g = "IF EXISTS (SELECT 1 FROM #n WHERE max_len > 500) THROW 50075"
    assert FAST_BATCH.count(g) == 1 and FAST_FILE.count(g) == 1
    assert "DATALENGTH" not in R30C                    # LEN: trailing spaces must not trip the guard
    assert "max_len int" in R30C


def test_50075_is_not_used_by_any_other_sql_object():
    for d in ("repeatable", "migrations", "rollback", "draft", "readonly"):
        p = os.path.join(ROOT, "sql", d)
        if not os.path.isdir(p):
            continue
        for fn in os.listdir(p):
            if not fn.endswith(".sql") or fn.startswith("R__30"):
                continue
            assert "50075" not in open(os.path.join(p, fn), encoding="utf-8", errors="ignore").read(), fn


def test_the_fifty_cell_limit_is_still_defined_on_the_arrays_own_length():
    """Not inferred from the 50 extracted values -- a 51st cell has to still be SEEN to be refused."""
    for p in (FAST_BATCH, FAST_FILE):
        assert "n_cells > 50" in p and "n_cells = COUNT(*)" in p


# ---- the contract the callers see ------------------------------------------------------------------------------
def test_parameters_are_unchanged():
    for old, new in ((OLD_BATCH, FAST_BATCH), (OLD_FILE, FAST_FILE)):
        def params(t):
            head = t.split("\nAS\n")[0]
            return re.findall(r"(@\w+)\s+(\w+(?:\(\w+\))?)", head)
        assert params(old) == params(new)


def test_result_set_columns_are_unchanged_so_no_n8n_node_needs_editing():
    def aliases(t):
        tail = t[t.rfind("\n    SELECT @run_id AS run_id"):]
        return re.findall(r"AS (\w+)", tail)
    assert aliases(OLD_BATCH) == aliases(FAST_BATCH) == \
        ["run_id", "source_code", "batch_no", "rows_in_batch", "rows_inserted", "rows_already_present", "staged_total"]
    assert aliases(OLD_FILE) == aliases(FAST_FILE)


def test_no_cursor_in_the_file_level_procedure():
    assert "CURSOR" in OLD_FILE                                  # the thing being removed really is there
    assert "EXEC mis.usp_stage_rows_batch" in OLD_FILE           # ... and it drove one EXEC per batch
    assert "CURSOR" not in R30C and "FETCH NEXT" not in R30C


# ---- the repoint is exactly the v2 generator and its regenerated JSON, and nothing else ------------------------
def test_only_the_approved_v2_generator_and_its_regenerated_workflows_are_repointed():
    """2026-11-26: WF-0.1 v2 / WF-0.2 v2 are now repointed at usp_stage_input_file_fast (n8n/build_mis_wf0_v2.py,
    then a deterministic regenerate -- never a hand-edited JSON). Before that day this test asserted the
    OPPOSITE ("nothing is repointed yet"), which was correct while R__30 sat applied-but-unused; that premise is
    now obsolete by design, not weakened -- the invariant that still matters, and that this asserts now, is that
    NO OTHER caller was touched: not the legacy (non-v2) generator or workflows, not the shipped procedures
    themselves, not any SQL file, not any test harness that calls the shipped procedures directly."""
    allowed = {"R__30_mis_sap_staging_fast.sql", "R__30_rollback.sql", "r30_acceptance.py",
               "test_sql_r30_staging_fast_static.py", "build_mis_wf0_v2.py",
               "MIS-WF-0.1 v2 - SAP Input Processing.json",
               "MIS-WF-0.2 v2 - RAW TB Build, Reconciliation & Release.json"}
    for base, _dirs, files in os.walk(ROOT):
        if any(x in base for x in (".git", "test-output", "node_modules", "__pycache__", "results")):
            continue
        for fn in files:
            if fn in allowed or not fn.endswith((".sql", ".py", ".json", ".ps1")):
                continue
            try:
                t = open(os.path.join(base, fn), encoding="utf-8", errors="ignore").read()
            except OSError:
                continue
            assert "usp_stage_rows_batch_fast" not in t and "usp_stage_input_file_fast" not in t, \
                os.path.join(base, fn)


def test_legacy_v1_generator_and_workflows_still_call_the_shipped_procedures():
    """The legacy (non-v2) generation is explicitly out of scope for this repoint and must still call the
    shipped names, unchanged."""
    v1 = open(os.path.join(ROOT, "n8n", "build_mis_wf0.py"), encoding="utf-8").read()
    assert "usp_stage_rows_batch" in v1 and "usp_stage_rows_batch_fast" not in v1
    for fn in ("MIS-WF-0.1 - SAP Input Processing.json", "MIS-WF-0.2 - RAW TB Build, Reconciliation & Release.json"):
        t = open(os.path.join(ROOT, "n8n", "workflows", fn), encoding="utf-8").read()
        assert "usp_stage_rows_batch" in t and "_fast" not in t


def test_v2_generator_repoints_both_staging_nodes_to_the_fast_file_level_procedure():
    v2 = open(os.path.join(ROOT, "n8n", "build_mis_wf0_v2.py"), encoding="utf-8").read()
    assert v2.count("EXEC mis.usp_stage_input_file_fast") == 2
    assert "EXEC mis.usp_stage_input_file @" not in v2          # the shipped name must not remain anywhere in it
    assert "usp_stage_rows_batch" not in v2                      # the batch-level name was never used here either


def test_regenerated_v2_workflows_match_the_generator_byte_for_byte():
    """The committed JSON must be what the generator produces NOW, not a hand edit -- regenerate and diff."""
    import importlib
    import sys as _sys
    n8n_dir = os.path.join(ROOT, "n8n")
    added = n8n_dir not in _sys.path
    if added:
        _sys.path.insert(0, n8n_dir)
    try:
        gen = importlib.import_module("build_mis_wf0_v2")
        built = gen.build_all()
    finally:
        if added:
            _sys.path.remove(n8n_dir)
    for fn, text in built.items():
        on_disk = open(os.path.join(n8n_dir, "workflows", fn), encoding="utf-8").read()
        assert text == on_disk, fn
        assert "usp_stage_input_file_fast" in text


# ---- the rollback ----------------------------------------------------------------------------------------------
def test_rollback_script_drops_both_procedures_clears_the_journal_and_drops_no_table():
    t = open(ROLLBACK_PATH, encoding="utf-8").read()
    assert "DROP PROCEDURE mis.usp_stage_rows_batch_fast" in t
    assert "DROP PROCEDURE mis.usp_stage_input_file_fast" in t
    assert "DROP TABLE" not in t and "DROP SCHEMA" not in t
    assert "ctl.schema_migration" in t and "R__30_mis_sap_staging_fast.sql" in t
    # it must never touch a shipped procedure or any business table
    assert "DROP PROCEDURE mis.usp_stage_rows_batch;" not in t
    assert "DELETE stg." not in t and "DELETE run." not in t and "DELETE calc." not in t
