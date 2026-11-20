"""Pins for the pilot start/stop scripts (deploy/Start-MIS-Pilot.ps1, Stop-MIS-Pilot.ps1) and the laptop operating rules (2026-11-19):
start order, application-level readiness (not just 'container running'), stop never deletes, Inventory never touched, no automatic
restart / Windows-startup configuration introduced. These are STATIC checks of the script text (the offline suite may not import subprocess/docker); the live container-policy
checks are tests/live_services/mis_pilot_live.py. The real start/stop run is recorded in docs/migration/pilot-environment-and-manual-entries.md."""
from __future__ import annotations

import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
START = open(os.path.join(ROOT, "deploy", "Start-MIS-Pilot.ps1"), encoding="utf-8").read()
STOP = open(os.path.join(ROOT, "deploy", "Stop-MIS-Pilot.ps1"), encoding="utf-8").read()
EXECUTABLE = lambda src: "\n".join(l for l in re.sub(r"<#.*?#>", "", src, flags=re.S).splitlines()   # noqa: E731
                                   if not l.lstrip().startswith("#"))             # comments / the help block are not behaviour
START_X, STOP_X = EXECUTABLE(START), EXECUTABLE(STOP)


class TestStartOrderAndReadiness:
    def test_dependency_order_sql_then_file_service_builder_n8n_then_ui(self):
        order = [START_X.index(m) for m in ("Start-Container $C.sql", "Start-Container $C.fs", "Start-Container $C.wbb", "Start-Container $C.n8n",
                                            "Win32_Process")]
        assert order == sorted(order)

    def test_sql_must_answer_a_real_query_before_anything_else_is_started(self):
        assert "SELECT 1 AS ok" in START_X and "if ($Result['SQL Server (shared with Inventory)'])" in START_X

    def test_readiness_is_application_level_not_just_docker_running(self):
        for probe in ("https://127.0.0.1:18443/healthz", "https://127.0.0.1:18444/healthz", "http://localhost:5678/healthz", "http://127.0.0.1:5151/"):
            assert probe in START_X
        assert "READY" in START and "UNAVAILABLE" in START and "exit 1" in START_X

    def test_ui_is_only_started_when_every_backend_is_ready(self):
        assert "$allBackend" in START_X and START_X.index("$allBackend") < START_X.index("Win32_Process")

    def test_only_the_four_mis_containers_are_named(self):
        names = set(re.findall(r"'(medreich-[\w-]+|n8n)'", START_X + STOP_X))
        assert names <= {"medreich-sqlserver", "medreich-mis-file-service", "medreich-mis-workbook-builder", "n8n"}
        targets = re.findall(r"(?:Start|Stop)-Container\s+(?:\$C\.(\w+)|'([^']+)')", START_X + STOP_X)
        flat = {a or b for a, b in targets}
        assert flat <= {"sql", "fs", "wbb", "n8n", "medreich-sqlserver", "medreich-mis-file-service", "medreich-mis-workbook-builder", "n8n"}
        assert not re.search(r"docker\s+(start|stop)[^\n]*(inventory|-ih\b)", START_X + STOP_X, re.I)


class TestNothingDestructiveAndNoAlwaysOn:
    @pytest.mark.parametrize("src", [START_X, STOP_X], ids=["start", "stop"])
    def test_no_delete_recreate_or_restart_policy_or_autostart(self, src):
        for bad in (r"docker\s+rm\b", r"docker\s+rmi\b", r"docker\s+run\b", r"docker\s+volume\s+rm", r"docker\s+system\s+prune", r"docker\s+image\s+prune",
                    r"--restart", r"docker\s+update", r"Register-ScheduledTask", r"schtasks", r"CurrentVersion\\Run", r"Startup\\", r"DROP\s+DATABASE",
                    r"Remove-Item\s+-Recurse", r"shutdown\.exe", r"Restart-Computer", r"wsl\s+--shutdown"):
            assert not re.search(bad, src, re.I), bad

    def test_stop_uses_docker_stop_only_and_leaves_shared_sql_running(self):
        assert re.search(r"docker stop", STOP_X) and "LEFT RUNNING - shared" in STOP_X and "MedreichMIS%" in STOP_X
        assert "Stop-Container 'medreich-sqlserver'" in STOP_X          # only reachable through the not-shared branch
        assert STOP_X.index("if ($shared)") < STOP_X.index("Stop-Container 'medreich-sqlserver'")

    def test_stop_refuses_while_a_run_is_in_progress_and_while_n8n_is_busy(self):
        assert "state -eq 'running'" in STOP_X and "exit 2" in STOP_X and "-Force" in STOP
        assert "executions?status=running" in STOP_X

    def test_stop_only_kills_the_python_process_that_is_running_app_py(self):
        assert "app\\.py" in STOP_X and "^python" in STOP_X
