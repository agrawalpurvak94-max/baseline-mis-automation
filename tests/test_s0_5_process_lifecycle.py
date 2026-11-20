"""R-S0-5  Excel can linger after Quit. Terminate ONLY a verified process created by the current job; never by name."""
import datetime as dt

import pytest

from mis_checks.process_policy import verify_kill_target, scan_powershell
from conftest import recorded_json, ROOT

T0 = dt.datetime(2026, 10, 22, 13, 0, 0)
OK = dict(pid=4242, process_name="EXCEL", start_time=T0 + dt.timedelta(seconds=1), job_start=T0, preexisting_pids=[])


def verdict(**kw):
    a = dict(OK); a.update(kw)
    return verify_kill_target(**a)


@pytest.mark.model
def test_verified_new_excel_process_may_be_terminated():
    assert verdict() == (True, "OK")
    assert verdict(process_name="excel.exe") == (True, "OK")


@pytest.mark.model
@pytest.mark.parametrize("kw,reason", [
    (dict(pid=None), "PID_INVALID"), (dict(pid=0), "PID_INVALID"), (dict(pid=-5), "PID_INVALID"),
    (dict(pid="4242"), "PID_INVALID"), (dict(pid=True), "PID_INVALID"),
    (dict(preexisting_pids=[4242, 7]), "PREEXISTING_PROCESS"),                       # the user's own Excel
    (dict(process_name=None), "UNKNOWN_PROCESS"), (dict(start_time=None), "UNKNOWN_PROCESS"), (dict(job_start=None), "UNKNOWN_PROCESS"),
    (dict(process_name="WINWORD"), "NOT_EXCEL"), (dict(process_name="excelcnv"), "NOT_EXCEL"),
    (dict(start_time=T0 - dt.timedelta(seconds=30)), "STARTED_BEFORE_JOB"),          # PID reused / older process
])
def test_unverifiable_or_foreign_processes_are_never_terminated(kw, reason):
    assert verdict(**kw) == (False, reason)


@pytest.mark.model
def test_start_time_slack_boundary():
    assert verdict(start_time=T0 - dt.timedelta(seconds=3))[0] is True
    assert verdict(start_time=T0 - dt.timedelta(seconds=3.1))[0] is False


@pytest.mark.model
def test_preexisting_check_takes_precedence_over_other_valid_facts():
    assert verdict(preexisting_pids=[4242]) == (False, "PREEXISTING_PROCESS")


@pytest.mark.static
@pytest.mark.parametrize("snippet,code", [
    ("Stop-Process -Name excel -Force", "STOP_PROCESS_BY_NAME"),
    ("Stop-Process -ProcessName excel", "STOP_PROCESS_BY_NAME"),
    ("Get-Process excel | Stop-Process -Force", "PIPE_GETPROCESS_TO_STOP"),
    ("taskkill /IM excel.exe /F", "TASKKILL_BY_IMAGE_NAME"),
    ("taskkill /F excel", "TASKKILL_WITHOUT_PID"),
    ("Stop-Process $p -Force", "STOP_PROCESS_WITHOUT_ID"),
    ("killall excel", "KILL_BY_NAME_TOOL"),
])
def test_scanner_flags_by_name_termination(snippet, code):
    assert code in scan_powershell(snippet)


@pytest.mark.static
def test_scanner_accepts_pid_scoped_termination_and_ignores_comments():
    assert scan_powershell("Stop-Process -Id $newPid -Force") == []
    assert scan_powershell("taskkill /PID $xp /T /F") == []
    assert scan_powershell("# Stop-Process -Name excel   (never do this)\nStop-Process -Id 5") == []


@pytest.mark.static
def test_scanner_reports_missing_verification_tokens():
    f = scan_powershell("Stop-Process -Id $newPid -Force", required_tokens=["ProcessName -eq 'EXCEL'"])
    assert f == ["MISSING_VERIFICATION_TOKEN:ProcessName -eq 'EXCEL'"]


def _read(name):
    p = ROOT / "bin" / name
    assert p.exists(), p
    return p.read_text(encoding="utf-8")


@pytest.mark.static
@pytest.mark.parametrize("script,tokens", [
    ("Invoke-ExcelJob.ps1", ["ProcessName -eq 'EXCEL'", "StartTime -ge $jobStart", "$isPre", "job name already used"]),
    ("excel_job.ps1", ["ProcessName -eq 'EXCEL'", "StartTime -ge $jobStart"]),
])
def test_production_job_scripts_are_pid_scoped_and_verify_before_kill(script, tokens):
    assert scan_powershell(_read(script), required_tokens=tokens) == []


@pytest.mark.static
@pytest.mark.parametrize("script", ["Invoke-ExcelJob.ps1", "excel_job.ps1", "diag_open.ps1", "Get-IsolationBaseline.ps1", "Compare-IsolationBaseline.ps1"])
def test_no_script_terminates_by_name(script):
    by_name = ("STOP_PROCESS_BY_NAME", "TASKKILL_BY_IMAGE_NAME", "PIPE_GETPROCESS_TO_STOP", "STOP_PROCESS_POSITIONAL_NAME",
               "KILL_BY_NAME_TOOL", "TASKKILL_WITHOUT_PID")
    assert [x for x in scan_powershell(_read(script)) if x in by_name] == []


@pytest.mark.static
@pytest.mark.xfail(strict=True, reason="KNOWN GAP (disclosed): bin/diag_open.ps1 (Spike 0 diagnostic) kills by PID but lacks the verification tokens; "
                                       "it is a diagnostic, not part of the production path, and is deliberately not modified here.")
def test_diag_open_has_full_verification():
    assert scan_powershell(_read("diag_open.ps1"), required_tokens=["ProcessName -eq 'EXCEL'", "StartTime -ge $jobStart"]) == []


@pytest.mark.recorded_evidence
@pytest.mark.parametrize("job", ["j10_V0r_full", "j21_mut_V2_row_appended", "j02_V0_refresh"])
def test_recorded_forced_kill_hit_only_the_new_pid(job):
    j = recorded_json(f"jobs/out/{job}.result.json")
    assert j["new_pid_force_killed"] is True and j["new_excel_pid"] not in j["preexisting_excel_pids"]
    assert sorted(j["preexisting_pids_still_alive"]) == sorted(j["preexisting_excel_pids"])      # every pre-existing Excel survived


@pytest.mark.recorded_evidence
def test_recorded_clean_job_with_a_preexisting_excel_left_it_untouched():
    j = recorded_json("jobs/out/j30_alerts_ON.result.json")
    assert j["preexisting_excel_pids"] == [17588] and j["preexisting_pids_still_alive"] == [17588]
    assert j["new_pid_exited"] is True and "new_pid_force_killed" not in j
