"""打印任务分段、状态与注册表测试。"""

from __future__ import annotations

import json
import threading

import pytest

from core import print_jobs
from core.print_jobs import PrintCancelled, PrintJob, plan_chunks


@pytest.fixture(autouse=True)
def clean_jobs():
    with print_jobs._JOBS_LOCK:
        print_jobs._JOBS.clear()
    yield
    with print_jobs._JOBS_LOCK:
        print_jobs._JOBS.clear()


def test_plan_chunks_empty_and_single():
    assert plan_chunks(0) == []
    assert plan_chunks(1) == [(1, 1)]


def test_plan_chunks_200_contiguous_with_at_most_20_chunks():
    chunks = plan_chunks(200)

    assert len(chunks) <= print_jobs.MAX_PRINT_CHUNKS
    assert chunks[0][0] == 1
    assert chunks[-1][1] == 200
    covered = [page for first, last in chunks for page in range(first, last + 1)]
    assert covered == list(range(1, 201))


def test_plan_chunks_duplex_except_last_are_even():
    chunks = plan_chunks(101, "long")

    assert chunks[-1][1] == 101
    for first, last in chunks[:-1]:
        assert (last - first + 1) % 2 == 0


def test_print_job_snapshot_is_json_safe_and_progress_updates():
    job = PrintJob("job-json")
    json.dumps(job.to_dict())

    job.print_progress(1, 4)

    snapshot = job.to_dict()
    assert snapshot["percent"] == 25
    assert snapshot["pages_done"] == 1
    assert snapshot["pages_total"] == 4
    assert snapshot["phase"] == "正在打印 1/4 页"
    assert "process" not in snapshot
    assert "cancel_event" not in snapshot


def test_print_job_cancel_raises_print_cancelled():
    job = PrintJob("job-cancel")

    job.cancel()

    with pytest.raises(PrintCancelled):
        job.raise_if_cancelled()


def test_job_registry_round_trip_and_unknown_snapshot():
    job_id = "a" * 32
    job = print_jobs.create_job(job_id)

    assert print_jobs.get_job(job_id) is job
    assert print_jobs.snapshot(job_id) == job.to_dict()
    assert print_jobs.snapshot("b" * 32) is None


def test_print_job_pause_and_resume_snapshot():
    job = print_jobs.create_job("pause-resume-job")
    job.set(state="printing")

    assert job.pause() is True
    snapshot = job.to_dict()
    assert snapshot["state"] == "paused"
    assert snapshot["paused"] is True
    assert snapshot["can_pause"] is True

    assert job.resume() is True
    snapshot = job.to_dict()
    assert snapshot["state"] == "printing"
    assert snapshot["paused"] is False


def test_print_job_pause_rejects_terminal_state():
    job = print_jobs.create_job("pause-done-job")
    job.set(state="done")

    assert job.pause() is False
    assert job.to_dict()["state"] == "done"


def test_wait_if_paused_blocks_until_resume():
    job = print_jobs.create_job("pause-wait-job")
    job.set(state="printing")
    assert job.pause() is True

    finished = threading.Event()
    errors = []

    def worker():
        try:
            job.wait_if_paused()
        except BaseException as exc:
            errors.append(exc)
        finally:
            finished.set()

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    assert not finished.wait(0.3)
    assert job.resume() is True
    thread.join(timeout=2)
    assert not thread.is_alive()
    assert finished.is_set()
    assert errors == []


def test_wait_if_paused_cancel_has_priority():
    job = print_jobs.create_job("pause-cancel-job")
    job.set(state="printing")
    assert job.pause() is True
    job.cancel()

    with pytest.raises(PrintCancelled):
        job.wait_if_paused()
