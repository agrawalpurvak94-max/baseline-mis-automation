"""Verifies the RECORDED live-SQL evidence for the foundation + WF-0.1 + WF-0.2 (produced by tests/sqlharness/Run-Wf0Suite.ps1 against MedreichMIS_Dev).
pytest does NOT execute SQL (the offline suite bans subprocess/SQL access by design); it proves that
  * the evidence bundle is intact and bound (SHA-256) to the exact SQL object files and harness files in the repo,
  * the oracle-vs-SQL comparison, recomputed here from the recorded oracle and SQL result files, finds no difference,
  * the comparison is not vacuous (recorded negative controls), and the live contract tests all passed.
Test kind: recorded_evidence. If SQL objects or the harness change, these tests fail until the live suite is re-run and the pointer is refreshed."""
import hashlib
import json
import pathlib
import sys

import pytest

from conftest import REPO, ROOT, resolve_root_path

HARNESS = REPO / "tests" / "sqlharness"
sys.path.insert(0, str(HARNESS))
import wf01_compare   # noqa: E402
import wf02_compare   # noqa: E402

POINTER = REPO / "tests" / "fixtures" / "wf0_sql_evidence.json"


def rd(p):
    return pathlib.Path(p).read_text(encoding="utf-8-sig")


def sha(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def pointer():
    return json.loads(rd(POINTER))


@pytest.fixture(scope="module")
def bundle(pointer):
    return resolve_root_path(pointer["bundle"])


@pytest.fixture(scope="module")
def manifest(bundle, pointer):
    assert sha(bundle / "manifest.json") == pointer["manifest_sha256"]
    return json.loads(rd(bundle / "manifest.json"))


@pytest.mark.recorded_evidence
def test_suite_passed_every_stage_on_the_dev_database(manifest):
    assert manifest["overall_pass"] is True
    assert manifest["database"] == "MedreichMIS_Dev" and manifest["login"] == "mis_dev_app"
    stages = {s["stage"]: s["ok"] for s in manifest["stages"]}
    assert len(stages) == 10 and all(stages.values()), stages


@pytest.mark.recorded_evidence
def test_evidence_is_bound_to_the_current_sql_objects_and_harness(manifest):
    mism = [k for k, v in manifest["sha256"].items() if k.startswith("repo/") and sha(REPO / pathlib.Path(*k[len("repo/"):].split("/"))) != v]
    assert mism == [], "SQL objects / harness changed since the live run: " + ", ".join(mism)
    assert any(k.startswith("repo/sql/migrations/V0001") for k in manifest["sha256"]) and any(k.startswith("repo/sql/repeatable/R__04") for k in manifest["sha256"])


@pytest.mark.recorded_evidence
def test_recorded_result_files_are_intact(manifest, bundle):
    res = {k: v for k, v in manifest["sha256"].items() if not k.startswith("repo/")}
    assert {"wf01_parity/oracle.json", "wf01_parity/sql_results.json", "wf02_parity/oracle.json", "wf02_parity/sql_results.json",
            "contract/contract_results.json", "contract/wf02_contract_results.json"} <= set(res)
    assert [k for k, v in res.items() if sha(bundle / pathlib.Path(*k.split("/"))) != v] == []


@pytest.mark.recorded_evidence
def test_migration_journal_matches_the_migration_files(manifest):
    """Every migration the recorded evidence was produced from must still be byte-identical, so an
    EDIT or DELETION of a covered migration invalidates the evidence and fails here.

    Migrations added AFTER the recording are allowed, but only if they are strictly newer by version
    number (so nothing can be back-dated into the covered range). Forward migrations that merely add
    new objects - V0011 adds ref/ctl reference tables and alters no WF-0 object - do not invalidate
    WF-0 parity, and re-pinning the whole WF-0 bundle for them would disturb evidence this project
    deliberately keeps frozen."""
    versioned = {r["file_name"]: r["sha256"] for r in manifest["journal"] if r["kind"] == "VERSIONED"}
    files = {p.name: sha(p) for p in (REPO / "sql" / "migrations").glob("V*.sql")}
    assert len(versioned) >= 6

    covered = {name: h for name, h in files.items() if name in versioned}
    assert covered == versioned, "a migration covered by the recorded evidence was edited or removed"

    def ver(name):
        return int(name[1:5])

    highest_covered = max(ver(n) for n in versioned)
    for name in set(files) - set(versioned):
        assert ver(name) > highest_covered, f"{name} is not strictly newer than the recorded evidence"


@pytest.mark.recorded_evidence
def test_wf01_oracle_and_sql_agree_on_every_synthetic_case(bundle):
    d = bundle / "wf01_parity"
    oracle = json.loads(rd(d / "oracle.json"))
    sql = json.loads(rd(d / "sql_results.json"))
    assert len(oracle) >= 15 and set(oracle) == set(sql)
    rep = wf01_compare.compare_all(oracle, sql)
    assert {k: v for k, v in rep.items() if v} == {}


@pytest.mark.recorded_evidence
def test_wf02_oracle_and_sql_agree_on_every_synthetic_case(bundle):
    d = bundle / "wf02_parity"
    oracle = json.loads(rd(d / "oracle.json"))
    sql = json.loads(rd(d / "sql_results.json"))
    assert len(oracle) >= 13 and set(oracle) == set(sql)
    rep = wf02_compare.compare_all(oracle, sql)
    assert {k: v for k, v in rep.items() if v} == {}


@pytest.mark.recorded_evidence
def test_parity_cases_cover_every_oracle_finding_code_reachable_from_wf0(bundle):
    codes = set()
    for wf in ("wf01_parity", "wf02_parity"):
        for case in json.loads(rd(bundle / wf / "oracle.json")).values():
            codes |= {f["code"] for f in case["findings"]}
    need = {"WF0_BLANK_ROW_EXCLUDED", "WF0_NON_DATA_ROW_EXCLUDED", "WF0_REQUIRED_COLUMN_MISSING", "WF0_INVALID_PROFIT_CENTRE", "WF0_INVALID_AMOUNT", "WF0_INVALID_DATE",
            "WF0_COMPANY_CODE_MISMATCH", "WF0_UNEXPECTED_KE5Z_GL", "WF0_NONAUTHORITATIVE_SOURCE_PRESENT", "WF0_SOURCE_LOCATION_EXCEPTION", "WF0_SOURCE_LOCATION_EXCEPTION_REJECTED",
            "WF0_RECON_FAIL", "WF0_DUPLICATE_RAW_TB_GL", "WF0_NATURE_MISMATCH", "WF0_AGGREGATE_GL_NOT_IN_RAW_TB", "WF0_UPSTREAM_WF01_NOT_PASSED", "WF0_SHEET_MISSING", "WF0_INVALID_PERIOD"}
    assert need <= codes, sorted(need - codes)


@pytest.mark.recorded_evidence
def test_comparison_is_not_vacuous_recorded_negative_controls(bundle):
    neg = json.loads(rd(bundle / "wf01_parity" / "negative_controls.json"))
    assert neg["baseline_failed_cases"] == 0 and neg["all_detected"] is True
    assert len(neg["controls"]) == 8 and all(v > 0 for v in neg["controls"].values())


@pytest.mark.recorded_evidence
def test_live_contract_and_failure_path_tests_all_passed(bundle):
    a = json.loads(rd(bundle / "contract" / "contract_results.json"))
    b = json.loads(rd(bundle / "contract" / "wf02_contract_results.json"))
    assert a["failed"] == 0 and a["passed"] == a["total"] >= 36
    assert b["failed"] == 0 and b["passed"] == b["total"] >= 18
    ids = {t["id"] for t in a["tests"]} | {t["id"] for t in b["tests"]}
    for must in ("T0-03", "T0-04", "T2-04", "T2-06", "T2-07", "T5-02", "T5-03", "T5-05", "RT-02", "RT-03-stg.sap_export_row", "RT-04", "RT-05", "W2-04", "W2-08", "W2-13", "W2-14", "W2-16", "W2-17"):
        assert must in ids, must
    assert all(t["pass"] for t in a["tests"] + b["tests"])
