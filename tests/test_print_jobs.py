"""打印任务分段、状态与注册表测试。"""

from __future__ import annotations

import io
import json
import threading

import pytest

from core import print_jobs
from core.print_jobs import PrintCancelled, PrintJob


@pytest.fixture(autouse=True)
def clean_jobs():
    with print_jobs._JOBS_LOCK:
        print_jobs._JOBS.clear()
    yield
    with print_jobs._JOBS_LOCK:
        print_jobs._JOBS.clear()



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

class _FakeProcess:
    def __init__(self, returncode):
        self.returncode = returncode
        self.stderr = io.StringIO("")
        self.pid = 4321

    def poll(self):
        return self.returncode


class _FakeDocument:
    page_count = 10

    def close(self):
        pass


def _install_run_job_mocks(monkeypatch, list_jobs, get_job, returncode):
    proc = _FakeProcess(returncode)

    def fail_print(*args, **kwargs):
        raise AssertionError("printing.print_pdf must not be called")

    monkeypatch.setattr(print_jobs.subprocess, "Popen", lambda *args, **kwargs: proc)
    monkeypatch.setattr(print_jobs.spooler, "_last_list_ok", True)
    monkeypatch.setattr(print_jobs.spooler, "list_jobs", list_jobs)
    monkeypatch.setattr(print_jobs.spooler, "get_job", get_job)
    monkeypatch.setattr(print_jobs.spooler, "cancel_job", lambda *args: True)
    monkeypatch.setattr(print_jobs.spooler, "pause_job", lambda *args: True)
    monkeypatch.setattr(print_jobs.spooler, "resume_job", lambda *args: True)
    monkeypatch.setattr(
        print_jobs.impose_core,
        "impose",
        lambda *args, **kwargs: {
            "source_pages": 10,
            "paper_sheets": 5,
            "sheets": 5,
        },
    )
    monkeypatch.setattr(print_jobs.pymupdf, "open", lambda _: _FakeDocument())
    monkeypatch.setattr(print_jobs.printing, "find_sumatra", lambda: "sumatra.exe")
    monkeypatch.setattr(print_jobs.printing, "hidden_kwargs", lambda: {})
    monkeypatch.setattr(print_jobs.printing, "print_pdf", fail_print)
    monkeypatch.setattr(print_jobs.time, "sleep", lambda _: None)
    return proc


def _run_fake_job(job_id):
    job = print_jobs.create_job(job_id)
    print_jobs.run_job(job, [], {}, "fake.pdf", "Fake Printer", 1, "simplex")
    return job


def test_run_job_done_when_pages_reach_total_then_disappear(monkeypatch):
    list_jobs = iter([[], [{"job_id": 7, "document": "fake"}]])
    get_job = iter(
        [
            {"pages_printed": 0, "total_pages": 10},
            {"pages_printed": 10, "total_pages": 10},
            None,
        ]
    )
    _install_run_job_mocks(
        monkeypatch,
        list_jobs=lambda _: next(list_jobs),
        get_job=lambda *args: next(get_job),
        returncode=0,
    )

    job = _run_fake_job("spooler-done-job")

    assert job.state == "done"
    assert job.pages_done == 10


def test_run_job_failed_when_partial_pages_disappear_with_error(monkeypatch):
    list_jobs = iter([[], [{"job_id": 8, "document": "fake"}]])
    get_job = iter(
        [
            {"pages_printed": 3, "total_pages": 10},
            None,
        ]
    )
    _install_run_job_mocks(
        monkeypatch,
        list_jobs=lambda _: next(list_jobs),
        get_job=lambda *args: next(get_job),
        returncode=1,
    )

    job = _run_fake_job("spooler-failed-job")

    assert job.state == "failed"
    assert "3/10" in job.message


def test_run_job_degrades_to_done_when_spooler_list_raises(monkeypatch):
    def fail_list_jobs(_):
        raise RuntimeError("spooler unavailable")

    def unexpected_get_job(*args):
        raise AssertionError("spooler.get_job must not be called")

    _install_run_job_mocks(
        monkeypatch,
        list_jobs=fail_list_jobs,
        get_job=unexpected_get_job,
        returncode=0,
    )

    job = _run_fake_job("spooler-degraded-job")

    assert job.state == "done"
    assert job.percent is None