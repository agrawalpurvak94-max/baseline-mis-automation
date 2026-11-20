"""Suite hygiene: offline, isolated, deterministic, no credentials, parent repo untouched."""
import pathlib
import re

import pytest

from conftest import REPO, ROOT, PROVENANCE, sha256_file, _pycache_mark, PARENT_PYCACHE_AT_START, resolve_root_path

LIB = sorted((REPO / "mis_checks").glob("*.py"))
TESTS = sorted((REPO / "tests").glob("test_*.py"))
THIS = pathlib.Path(__file__).name
FORBIDDEN_IMPORTS = r"^\s*(?:import|from)\s+(subprocess|socket|requests|urllib|http\.client|pyodbc|pymssql|sqlalchemy|win32com|comtypes|docker|psutil)\b"
SECRET_PATTERNS = [r"(?i)password\s*=\s*['\"][^'\"]+['\"]", r"(?i)pwd\s*=\s*[^\s;]+", r"(?i)\bsecret\s*=\s*['\"]", r"(?i)api[_-]?key\s*=\s*['\"]"]


@pytest.mark.static
@pytest.mark.parametrize("path", LIB, ids=lambda p: p.name)
def test_check_library_has_no_io_or_process_or_network_imports(path):
    assert not re.search(FORBIDDEN_IMPORTS, path.read_text(encoding="utf-8"), flags=re.M)


@pytest.mark.static
@pytest.mark.parametrize("path", [p for p in TESTS if p.name != THIS], ids=lambda p: p.name)
def test_tests_do_not_import_excel_sql_docker_or_network_clients(path):
    assert not re.search(FORBIDDEN_IMPORTS, path.read_text(encoding="utf-8"), flags=re.M)


@pytest.mark.static
@pytest.mark.parametrize("path", [p for p in LIB + TESTS if p.name != THIS] + [REPO / "config" / "validated_excel_environment.json"], ids=lambda p: p.name)
def test_no_credentials_in_suite_files(path):
    t = path.read_text(encoding="utf-8")
    assert not any(re.search(p, t) for p in SECRET_PATTERNS)


#: Both locations are a folder literally named 'Medreich-MIS-Dev'. C:\Medreich-Replica\Medreich-MIS-Dev
#: is authoritative since the 2026-10-25 migration onto the File Service's mounted replica volume
#: (docs/migration/medreich-mis-dev-migration.md); C:\Medreich-MIS-Dev is the pre-migration location,
#: kept intact and still runnable rather than retired.
_ALLOWED_ROOTS = (
    pathlib.Path(r"C:\Medreich-Replica\Medreich-MIS-Dev"),
    pathlib.Path(r"C:\Medreich-MIS-Dev"),
)


@pytest.mark.static
def test_suite_runs_inside_the_isolated_workspace():
    assert ROOT in _ALLOWED_ROOTS and REPO == ROOT / "repo", \
        f"suite must run inside one of {_ALLOWED_ROOTS}, not {ROOT}"


@pytest.mark.static
def test_recorded_evidence_hashes_match_the_provenance_pins():
    bad = [k for k, v in PROVENANCE.items() if sha256_file(resolve_root_path(k)) != v["sha256"]]
    assert bad == []


@pytest.mark.static
def test_parent_repository_was_not_touched_by_the_suite_so_far():
    assert _pycache_mark() == PARENT_PYCACHE_AT_START


@pytest.mark.fixture_generated
def test_fixture_generation_is_deterministic_across_builds(fixtures, run_dir):
    import gen_workbook as gw
    import inject_pivots as ip
    from spike0_common import make_dataset
    from mis_checks import ooxml
    outs = []
    for i in range(2):
        b, f = run_dir / f"det{i}_base.xlsx", run_dir / f"det{i}.xlsx"
        gw.build("V0r_healthy", str(b))
        ip.inject(str(b), str(f), make_dataset(), refresh_on_load=False, age_days=0.0)
        outs.append(f)
    c = [ooxml.read_pivot_cache(str(p)) for p in outs]
    assert c[0]["fields"] == c[1]["fields"] and c[0]["items_by_field"] == c[1]["items_by_field"] and c[0]["source_ref"] == c[1]["source_ref"]
    assert c[0]["record_count"] == c[1]["record_count"] == 299
