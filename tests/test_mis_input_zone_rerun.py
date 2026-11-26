"""Offline tests for re-running a reporting period after it was superseded (2026-11-26): tools/mis_tester_ui/pipeline._write_input_zone.

Scenario this pins: Finance ran a month's MIS (Full MIS or Direct RAW TB), superseded that run, and now re-runs the SAME month with
a CORRECTED input file under the same canonical name (MIS_FBL3N_<period>.xlsx etc., or the earlier Direct RAW TB upload). This must
succeed without a technical error -- the canonical Input-zone name is reused across different runs of the same period by design, and
mis.fn_period_run_block (exercised in test_mis_run_supersede.py) is the actual authority on whether a fresh run may start at all; a
second, local-filesystem refusal on top of that was a real blocker this fix removes. The published OUTPUT workbook's own, separate,
genuinely-immutable never-overwrite rule (File Service ALREADY_EXISTS) is untouched by this - see pipeline._friendly().
"""
from __future__ import annotations

import sys
import uuid

import pytest

from conftest import REPO

sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "tools" / "mis_tester_ui"))
sys.path.insert(0, str(REPO / "services" / "mis_workbook_builder"))

import pipeline  # noqa: E402


@pytest.fixture
def input_dir(run_dir, monkeypatch):
    d = run_dir / ("inz_" + uuid.uuid4().hex[:10])
    d.mkdir(parents=True)
    monkeypatch.setitem(pipeline.CFG, "input_dir", str(d))
    return d


class TestWriteInputZone:
    def test_an_identical_re_upload_is_a_no_op(self, input_dir):
        pipeline._write_input_zone("MIS_FBL3N_2026-08.xlsx", b"same-bytes")
        pipeline._write_input_zone("MIS_FBL3N_2026-08.xlsx", b"same-bytes")  # must not raise
        assert (input_dir / "MIS_FBL3N_2026-08.xlsx").read_bytes() == b"same-bytes"

    def test_a_corrected_re_run_of_the_same_period_overwrites_instead_of_refusing(self, input_dir):
        """This is the scenario: August was run once, superseded, and is now re-run with a corrected SAP export under
        the same canonical name. Before this fix, this raised RuntimeError and the re-run failed with a technical error."""
        pipeline._write_input_zone("MIS_FBL3N_2026-08.xlsx", b"first-attempt-bytes")
        pipeline._write_input_zone("MIS_FBL3N_2026-08.xlsx", b"corrected-bytes")   # must NOT raise
        assert (input_dir / "MIS_FBL3N_2026-08.xlsx").read_bytes() == b"corrected-bytes"

    def test_a_fresh_name_is_written_normally(self, input_dir):
        pipeline._write_input_zone("MIS_FBL3N_2026-09.xlsx", b"new-month")
        assert (input_dir / "MIS_FBL3N_2026-09.xlsx").read_bytes() == b"new-month"

    def test_different_periods_never_collide(self, input_dir):
        pipeline._write_input_zone("MIS_FBL3N_2026-08.xlsx", b"august")
        pipeline._write_input_zone("MIS_FBL3N_2026-09.xlsx", b"september")
        assert (input_dir / "MIS_FBL3N_2026-08.xlsx").read_bytes() == b"august"
        assert (input_dir / "MIS_FBL3N_2026-09.xlsx").read_bytes() == b"september"
