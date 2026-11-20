"""LIVE check (not in the offline suite -- it runs `docker inspect`): the MIS containers have no automatic restart policy and the shared SQL
container keeps the one it always had.  Run on demand:  python -m pytest tests/live_services/mis_pilot_live.py -q"""
import shutil
import subprocess

import pytest


@pytest.mark.skipif(shutil.which("docker") is None, reason="docker CLI not available")
class TestLiveContainerPolicies:
    def _policy(self, name):
        r = subprocess.run(["docker", "inspect", "-f", "{{.HostConfig.RestartPolicy.Name}}", name], capture_output=True, text=True)
        if r.returncode:
            pytest.skip(f"{name} not present / docker not running")
        return r.stdout.strip()

    @pytest.mark.parametrize("name", ["medreich-mis-workbook-builder", "medreich-mis-file-service", "n8n"])
    def test_mis_containers_have_no_automatic_restart(self, name):
        assert self._policy(name) == "no"

    def test_shared_sql_policy_is_the_one_it_always_had(self):
        assert self._policy("medreich-sqlserver") == "unless-stopped"
