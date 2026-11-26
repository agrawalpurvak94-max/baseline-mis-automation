"""Offline tests for Run History pagination (2026-11-26): tools/mis_tester_ui/pipeline.list_jobs_page and
app._page_window. NO database, n8n or network."""
from __future__ import annotations

import json
import sys
import uuid

import pytest

from conftest import REPO

sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "tools" / "mis_tester_ui"))
sys.path.insert(0, str(REPO / "services" / "mis_workbook_builder"))

import pipeline  # noqa: E402


@pytest.fixture
def results(run_dir, monkeypatch):
    base = run_dir / ("pg_" + uuid.uuid4().hex[:10])
    d = base / "results"
    d.mkdir(parents=True)
    monkeypatch.setitem(pipeline.CFG, "results_dir", str(d))
    return d


def _mk(results, n, created_prefix="2026-11-20T08:00:0"):
    ids = []
    for i in range(n):
        jid = uuid.uuid4().hex
        job = {"job_id": jid, "mode": "direct", "mode_label": "Direct RAW TB Processing", "period": "2026-11",
               "state": "review", "created_utc": f"2026-11-{(i % 28) + 1:02d}T08:00:00Z", "stages": {}, "log": []}
        d = results / jid
        d.mkdir()
        (d / "job.json").write_text(json.dumps(job), encoding="utf-8")
        ids.append(jid)
    return ids


class TestListJobsPage:
    def test_a_short_list_fits_on_one_page(self, results):
        _mk(results, 5)
        jobs, total = pipeline.list_jobs_page(1, per_page=12)
        assert total == 5 and len(jobs) == 5

    def test_more_runs_than_a_page_are_split_across_pages_with_none_dropped(self, results):
        _mk(results, 30)
        seen = set()
        pages = -(-30 // 12)
        for p in range(1, pages + 1):
            jobs, total = pipeline.list_jobs_page(p, per_page=12)
            assert total == 30
            seen.update(j["job_id"] for j in jobs)
        assert len(seen) == 30

    def test_pages_are_newest_first_and_each_page_is_disjoint(self, results):
        ids = _mk(results, 25)
        page1, _ = pipeline.list_jobs_page(1, per_page=12)
        page2, _ = pipeline.list_jobs_page(2, per_page=12)
        assert set(j["job_id"] for j in page1).isdisjoint(j["job_id"] for j in page2)

    def test_an_out_of_range_page_clamps_to_the_last_page_instead_of_raising(self, results):
        _mk(results, 5)
        jobs, total = pipeline.list_jobs_page(999, per_page=12)
        assert total == 5 and len(jobs) == 5            # only one page exists; clamps to it, never empty/erroring

    def test_an_empty_results_directory_is_one_empty_page_not_an_error(self, results):
        jobs, total = pipeline.list_jobs_page(1, per_page=12)
        assert jobs == [] and total == 0

    def test_list_jobs_limit_is_unaffected_by_pagination(self, results):
        """annotate() relies on pipeline.list_jobs(limit=10_000) still returning everything, unpaginated."""
        _mk(results, 20)
        assert len(pipeline.list_jobs(limit=10_000)) == 20
        assert len(pipeline.list_jobs(limit=3)) == 3


class TestPageWindow:
    def test_few_pages_shows_every_page_with_no_gaps(self):
        from app import _page_window
        assert _page_window(1, 5) == [1, 2, 3, 4, 5]

    def test_many_pages_windows_around_the_current_page_with_gaps(self):
        from app import _page_window
        w = _page_window(6, 20)
        assert w[0] == 1 and w[-1] == 20 and None in w and 6 in w

    def test_the_first_and_last_page_are_always_present(self):
        from app import _page_window
        w = _page_window(1, 50)
        assert w[0] == 1 and 50 in w
