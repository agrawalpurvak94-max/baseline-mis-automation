"""Shared test infrastructure for the offline regression suite.
Rules enforced here: everything runs from / writes to the isolated workspace only (timestamped run
directory, never deleted/overwritten) - a folder named 'Medreich-MIS-Dev', either at C:\\ (original)
or under C:\\Medreich-Replica\\ (authoritative since the 2026-10-25 migration onto the File Service's
mounted replica volume; see docs/migration/medreich-mis-dev-migration.md);
no Excel, SQL, Docker, network or credentials are used; recorded Spike 0 artefacts are hash-verified before use."""
import datetime
import hashlib
import json
import os
import pathlib
import sys

import pytest

sys.dont_write_bytecode = True
REPO = pathlib.Path(__file__).resolve().parents[1]
ROOT = REPO.parent
assert ROOT.name == "Medreich-MIS-Dev", f"suite must run inside the isolated workspace, not {ROOT}"
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "spike0"))

sys.path.insert(0, str(REPO / "tests"))
import parent_layout  # noqa: E402

PARENT = pathlib.Path(parent_layout.PARENT_ROOT)       # parent repo root (the real working workbook 'RAW TB Creation/' stays here)
GOOGLE = pathlib.Path(parent_layout.GOOGLE_ROOT)       # where the parent keeps the Google-Sheets MIS project (phase1/, config/, docs/n8n): 'MIS Google/' since 2026-10-25, else the root
RAW_TB = pathlib.Path(parent_layout.RAW_TB_ROOT)       # which parent folder holds 'RAW TB Creation/': the root, else a project subfolder (the 2026-10-25 reorganisation moved it into them)
PROVENANCE = json.loads((REPO / "tests" / "fixtures" / "provenance.json").read_text(encoding="utf-8"))["files"]
RUN_TS = datetime.datetime.now().strftime("%Y%m%dT%H%M%S") + f"_{os.getpid()}"
RUN_DIR = ROOT / "test-output" / "regression" / "runs" / RUN_TS
_RESULTS = []
NOT_RUN_REASON = ("NOT_RUN: needs a supervised interactive desktop Excel run (Spike 0 environment only). The offline suite never starts Excel; "
                  "the matching model/recorded-evidence tests are NOT a substitute.")


def _pycache_mark():
    d = GOOGLE / "phase1" / "__pycache__"
    return max((p.stat().st_mtime for p in d.glob("*")), default=0.0) if d.exists() else None


PARENT_PYCACHE_AT_START = _pycache_mark()


def pytest_configure(config):
    RUN_DIR.mkdir(parents=True, exist_ok=False)


def pytest_collection_modifyitems(config, items):
    for item in items:
        if item.get_closest_marker("excel_integration"):
            item.add_marker(pytest.mark.skip(reason=NOT_RUN_REASON))
        if item.get_closest_marker("legacy_characterization") and not (GOOGLE / "phase1" / "wf6_logic.py").exists():
            item.add_marker(pytest.mark.skip(reason="NOT_RUN: parent oracle not available"))


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    out = yield
    rep = out.get_result()
    if rep.when == "call" or (rep.when == "setup" and rep.skipped) or (rep.when == "setup" and rep.failed):
        reason = ""
        if rep.skipped and hasattr(rep, "longrepr") and rep.longrepr:
            reason = str(rep.longrepr[2]) if isinstance(rep.longrepr, tuple) else str(rep.longrepr)
        _RESULTS.append({"nodeid": rep.nodeid, "outcome": rep.outcome + ("(xfail)" if hasattr(rep, "wasxfail") else ""),
                         "markers": sorted(m.name for m in item.iter_markers() if m.name in ("model", "recorded_evidence", "static", "fixture_generated", "legacy_characterization", "excel_integration")),
                         "reason": reason[:200]})


def pytest_sessionfinish(session, exitstatus):
    summary = {"run_dir": str(RUN_DIR), "exit_status": int(exitstatus), "results": _RESULTS,
               "parent_phase1_pycache_unchanged": _pycache_mark() == PARENT_PYCACHE_AT_START}
    (RUN_DIR / "results.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")


@pytest.fixture(scope="session")
def run_dir():
    d = RUN_DIR / "fixtures"
    d.mkdir(parents=True, exist_ok=True)
    return d


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def resolve_root_path(rel):
    """Resolves a ROOT-relative evidence path (e.g. 'test-output/evidence/...'), falling back to
    its archived location under test-output-archive/ (same relative layout, 'test-output' swapped
    for 'test-output-archive') when a prior session's memory-optimization archival moved it there.
    Evidence is relocated, never deleted, by that archival -- found 2026-11-04 when the first full
    suite run since the archival broke every test that built this path directly instead of through
    recorded_path(). Returns the primary (test-output) path unchanged if neither location has the
    file, preserving the existing missing-artefact behaviour (skip/fail) for genuinely absent ones."""
    parts = rel.split("/") if isinstance(rel, str) else rel
    primary = ROOT / pathlib.Path(*parts)
    if primary.exists():
        return primary
    if parts[0] == "test-output":
        archived = ROOT / "test-output-archive" / pathlib.Path(*parts[1:])
        if archived.exists():
            return archived
    return primary


def recorded_path(rel):
    """Hash-verified path of a recorded Spike 0 artefact. Missing => skip (NOT_RUN); CHANGED => fail (evidence tampering)."""
    p = resolve_root_path(rel)
    if not p.exists():
        pytest.skip(f"NOT_RUN: recorded artefact missing: {rel}")
    want = PROVENANCE[rel]["sha256"]
    assert sha256_file(p) == want, f"recorded evidence changed: {rel}"
    return p


def recorded_json(rel):
    return json.loads(recorded_path(rel).read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def fixtures(run_dir):
    """Fresh, deterministic synthetic OOXML fixtures (no Excel). Built once per run into the timestamped run directory."""
    import gen_workbook as gw
    import inject_pivots as ip
    from spike0_common import make_dataset
    out = {}
    specs = {"healthy": ("V0r_healthy", 0.0, False), "appended": ("V2_row_appended", 0.0, False), "removed": ("V3_row_removed", 0.0, False),
             "header_renamed": ("V4_header_renamed", 0.0, False), "value_changed": ("V1_value_changed", 0.0, False),
             "new_item": ("V5_new_item", 0.0, False), "time_only": ("V6_time_only", 1.0, False), "value_changed_refresh_on_load": ("V1_value_changed", 0.0, True)}
    for key, (variant, age, rol) in specs.items():
        base, final = run_dir / f"{key}_base.xlsx", run_dir / f"{key}.xlsx"
        gw.build(variant, str(base))
        written = datetime.datetime.now()
        meta = ip.inject(str(base), str(final), make_dataset(), refresh_on_load=rol, age_days=age)
        out[key] = {"path": str(final), "data_written": written, "meta": meta}
    return out
