"""R-S0-8  Interactive desktop Excel (validated) vs unattended/unsupported/unvalidated execution."""
import pytest

from mis_checks import environment as env
from conftest import recorded_json

GOOD = dict(os_family="windows", os_major="11", session="interactive_desktop", container=False,
            excel_version="16.0", excel_build="20430", excel_edition="retail_c2r")


def f(**kw):
    d = dict(GOOD); d.update(kw)
    return d


@pytest.mark.model
def test_the_exact_tested_environment_is_validated():
    assert env.classify_excel_environment(GOOD) == env.VALIDATED
    assert env.classify_excel_environment(f(excel_build=20430)) == env.VALIDATED          # int build tolerated


@pytest.mark.model
@pytest.mark.parametrize("session", ["service_session0", "scheduled_no_logon", "remote_session", "unattended", "headless", "something_new"])
def test_any_non_interactive_session_is_unvalidated_unattended(session):
    assert env.classify_excel_environment(f(session=session)) == env.UNVALIDATED_UNATTENDED


@pytest.mark.model
@pytest.mark.parametrize("kw", [dict(os_family="linux"), dict(os_family="macos"), dict(container=True), dict(os_family="linux", container=True)])
def test_no_desktop_excel_is_unsupported(kw):
    assert env.classify_excel_environment(f(**kw)) == env.UNSUPPORTED


@pytest.mark.model
@pytest.mark.parametrize("kw", [dict(excel_build="20431"), dict(excel_version="16.1"), dict(excel_edition="volume_msi"), dict(os_major="10")])
def test_other_builds_editions_or_os_are_unvalidated_not_assumed_equal(kw):
    assert env.classify_excel_environment(f(**kw)) == env.UNVALIDATED_BUILD


@pytest.mark.model
@pytest.mark.parametrize("missing", ["os_family", "session", "container", "excel_version", "excel_build", "excel_edition"])
def test_missing_facts_are_unknown(missing):
    assert env.classify_excel_environment(f(**{missing: None})) == env.UNKNOWN
    assert env.classify_excel_environment(None) == env.UNKNOWN and env.classify_excel_environment({}) == env.UNKNOWN


@pytest.mark.model
def test_unknown_os_major_is_not_validated():
    assert env.classify_excel_environment(f(os_major=None)) == env.UNVALIDATED_BUILD


@pytest.mark.model
def test_run_permission_follows_classification():
    assert env.may_run_excel(env.VALIDATED) == (True, "validated")
    for c in (env.UNSUPPORTED, env.UNKNOWN):
        assert env.may_run_excel(c, allow_unvalidated=True) == (False, c)                  # an override can never create Excel
    for c in (env.UNVALIDATED_BUILD, env.UNVALIDATED_UNATTENDED):
        assert env.may_run_excel(c) == (False, c)
        assert env.may_run_excel(c, allow_unvalidated=True) == (True, "UNVALIDATED_OVERRIDE")


@pytest.mark.static
def test_envelope_file_claims_nothing_beyond_what_was_tested():
    e = env.load_envelope()
    assert len(e["validated"]) == 1 and e["validated"][0]["session"] == "interactive_desktop"
    c = e["claims"]
    for k in ("unattended", "windows_service_or_session0", "scheduled_task_without_logon", "remote_or_virtual_desktop", "server_or_volume_licensed_excel"):
        assert c[k] == "NOT_VALIDATED"
    assert c["linux_or_container"].startswith("UNSUPPORTED") and c["interactive_desktop_same_build"].startswith("VALIDATED")


@pytest.mark.recorded_evidence
def test_recorded_runs_match_the_envelope_build():
    v = env.load_envelope()["validated"][0]
    j = recorded_json("jobs/out/j11_V0r_full.result.json")
    assert (j["excel_version"], str(j["excel_build"])) == (v["excel_version"], v["excel_build"])
