"""打印任务分段、状态与注册表测试。"""

from __future__ import annotations

import io
import json
import threading
from pathlib import Path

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


def test_print_job_quality_fields_have_backward_compatible_defaults():
    job = PrintJob("job-quality-defaults")

    snapshot = job.to_dict()

    assert snapshot["quality"] == "high"
    assert snapshot["fit"] is True
    assert snapshot["color"] is True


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


import app as app_module
import pymupdf


class _StopRun(BaseException):
    pass


class _ImmediateThread:
    def __init__(self, target, args=(), kwargs=None, **options):
        self.target = target
        self.args = args
        self.kwargs = dict(kwargs or {})
        self.daemon = options.pop("daemon", False)

    def start(self):
        self.target(*self.args, **self.kwargs)


def _install_attention_job_mocks(monkeypatch, get_job):
    list_jobs = iter(
        [[], [{"job_id": 17, "document": "fake"}]]
    )
    _install_run_job_mocks(
        monkeypatch,
        list_jobs=lambda _: next(list_jobs),
        get_job=get_job,
        returncode=0,
    )


def test_attention_requires_three_consecutive_error_observations(monkeypatch):
    calls = 0

    def get_job(*args):
        nonlocal calls
        calls += 1
        if calls <= 3:
            return {
                "pages_printed": 1,
                "total_pages": 10,
                "status": print_jobs.spooler.JOB_STATUS_ERROR,
            }
        raise _StopRun()

    _install_attention_job_mocks(monkeypatch, get_job)
    job = print_jobs.create_job("attention-debounce-job")

    with pytest.raises(_StopRun):
        print_jobs.run_job(
            job,
            [],
            {},
            "fake.pdf",
            "Fake Printer",
            1,
            "simplex",
            direct=True,
        )

    assert calls == 4
    assert job.state == "attention"
    assert job.attention_reason == print_jobs._ATTENTION_BITS[0][1]
    assert job.attention_page == 2


def test_attention_clears_when_spooler_status_recovers(monkeypatch):
    calls = 0

    def get_job(*args):
        nonlocal calls
        calls += 1
        if calls <= 3:
            return {
                "pages_printed": 1,
                "total_pages": 10,
                "status": print_jobs.spooler.JOB_STATUS_ERROR,
            }
        if calls == 4:
            return {
                "pages_printed": 1,
                "total_pages": 10,
                "status": 0,
            }
        raise _StopRun()

    _install_attention_job_mocks(monkeypatch, get_job)
    job = print_jobs.create_job("attention-recovery-job")

    with pytest.raises(_StopRun):
        print_jobs.run_job(
            job,
            [],
            {},
            "fake.pdf",
            "Fake Printer",
            1,
            "simplex",
            direct=True,
        )

    assert calls == 5
    assert job.state == "printing"
    assert job.attention_reason == ""
    assert job.attention_page == 0


def _make_page_marker_pdf(path, page_count=5):
    doc = pymupdf.open()
    try:
        for index in range(page_count):
            page = doc.new_page()
            page.insert_text((72, 72), f"page-{index + 1}")
        doc.save(str(path))
    finally:
        doc.close()
    return path


def _seed_attention_job(
    job_id,
    pdf_path,
    *,
    pages_total,
    copy_count=1,
    attention_page=1,
):
    job = print_jobs.create_job(job_id)
    job.set(
        state="attention",
        phase="attention",
        pages_total=pages_total,
        pages_done=0,
        percent=0,
        out_path=str(pdf_path),
        printer_name="Test Printer",
        duplex_mode="long",
        copy_count=copy_count,
        attention_reason="stuck",
        attention_page=attention_page,
    )
    return job


def _install_reprint_mocks(monkeypatch, new_job_id):
    run_calls = []

    def capture_run_job(*args, **kwargs):
        run_calls.append((args, kwargs))

    monkeypatch.setattr(app_module.storage, "new_job_id", lambda: new_job_id)
    monkeypatch.setattr(app_module.print_jobs, "run_job", capture_run_job)
    monkeypatch.setattr(app_module.threading, "Thread", _ImmediateThread)
    return run_calls


def _post_reprint(client, job_id, action, page=None):
    payload = {"action": action}
    if page is not None:
        payload["page"] = page
    return client.post(f"/api/print/{job_id}/reprint", json=payload)


def _pdf_texts(path):
    with pymupdf.open(str(path)) as doc:
        return [page.get_text().strip() for page in doc]


def _assert_reprint_job(
    job_id,
    expected_texts,
    run_calls,
    expected_quality="high",
    expected_fit=True,
    expected_color=True,
):
    new_job = print_jobs.get_job(job_id)
    assert new_job is not None
    assert new_job.printer_name == "Test Printer"
    assert new_job.duplex_mode == "long"
    assert new_job.copy_count == 1
    assert new_job.pages_total == len(expected_texts)
    assert _pdf_texts(new_job.out_path) == expected_texts
    assert len(run_calls) == 1
    args, kwargs = run_calls[0]
    assert args[4] == "Test Printer"
    assert args[5] == 1
    assert args[6] == "long"
    assert new_job.quality == expected_quality
    assert new_job.fit is expected_fit
    assert new_job.color is expected_color
    assert kwargs == {
        "direct": True,
        "phase_prefix": "\u8865\u6253",
        "quality": expected_quality,
        "fit": expected_fit,
        "color": expected_color,
    }


@pytest.mark.parametrize(
    ("requested_page", "expected_texts"),
    [
        (2, ["page-2"]),
        (0, ["page-1"]),
        (99, ["page-5"]),
    ],
)
def test_reprint_page_clamps_to_source_range(
    monkeypatch, tmp_path, requested_page, expected_texts
):
    job_id = "b" * 32
    new_job_id = "c" * 32
    pdf_path = _make_page_marker_pdf(tmp_path / "source.pdf")
    old_job = _seed_attention_job(job_id, pdf_path, pages_total=5)
    run_calls = _install_reprint_mocks(monkeypatch, new_job_id)

    response = _post_reprint(
        app_module.app.test_client(), job_id, "page", requested_page
    )

    assert response.status_code == 200
    body = response.get_json()
    assert body == {"ok": True, "job_id": new_job_id}
    assert old_job.state == "cancelled"
    assert old_job.phase == "\u5df2\u64a4\u5355\uff08\u8f6c\u4e3a\u8865\u6253\uff09"
    _assert_reprint_job(new_job_id, expected_texts, run_calls)


def test_reprint_from_page_includes_remainder(monkeypatch, tmp_path):
    job_id = "b" * 32
    new_job_id = "c" * 32
    pdf_path = _make_page_marker_pdf(tmp_path / "source.pdf")
    _seed_attention_job(job_id, pdf_path, pages_total=5)
    run_calls = _install_reprint_mocks(monkeypatch, new_job_id)

    response = _post_reprint(
        app_module.app.test_client(), job_id, "from", 4
    )

    assert response.status_code == 200
    _assert_reprint_job(new_job_id, ["page-4", "page-5"], run_calls)


@pytest.mark.parametrize(
    ("action", "requested_page", "expected_texts"),
    [
        ("page", 7, ["page-2"]),
        ("all", None, ["page-1", "page-2", "page-3", "page-4", "page-5"]),
    ],
)
def test_reprint_accounts_for_copy_count(
    monkeypatch, tmp_path, action, requested_page, expected_texts
):
    job_id = "b" * 32
    new_job_id = "c" * 32
    pdf_path = _make_page_marker_pdf(tmp_path / "source.pdf")
    _seed_attention_job(
        job_id,
        pdf_path,
        pages_total=10,
        copy_count=2,
        attention_page=7,
    )
    run_calls = _install_reprint_mocks(monkeypatch, new_job_id)

    response = _post_reprint(
        app_module.app.test_client(), job_id, action, requested_page
    )

    assert response.status_code == 200
    _assert_reprint_job(new_job_id, expected_texts, run_calls)


def test_reprint_rejects_non_attention_job(monkeypatch, tmp_path):
    job_id = "b" * 32
    pdf_path = _make_page_marker_pdf(tmp_path / "source.pdf")
    job = print_jobs.create_job(job_id)
    job.set(
        state="printing",
        out_path=str(pdf_path),
        printer_name="Test Printer",
        pages_total=5,
    )
    run_calls = _install_reprint_mocks(monkeypatch, "c" * 32)

    response = _post_reprint(
        app_module.app.test_client(), job_id, "page", 1
    )

    assert response.status_code == 400
    assert response.get_json()["ok"] is False
    assert run_calls == []
    assert job.state == "printing"
    assert job.cancel_event.is_set() is False
    assert not (tmp_path / f"{job_id}_reprint.pdf").exists()



def test_run_job_rasterizes_non_high_quality_and_keeps_imposed_path(
    monkeypatch, tmp_path
):
    original_path = tmp_path / "imposed.pdf"
    original_path.write_bytes(b"original")
    proc = _install_run_job_mocks(
        monkeypatch,
        list_jobs=lambda _: next(list_jobs),
        get_job=lambda *args: next(get_job),
        returncode=0,
    )
    list_jobs = iter([[], [{"job_id": 19, "document": "fake"}]])
    get_job = iter(
        [
            {"pages_printed": 10, "total_pages": 10},
            None,
        ]
    )
    captured = {}
    popen_calls = []

    def fake_rasterize(src, dst, dpi, on_progress=None, check_cancel=None):
        captured.update(src=src, dst=dst, dpi=dpi)
        if check_cancel is not None:
            check_cancel()
        with open(dst, "wb") as handle:
            handle.write(b"rasterized")
        if on_progress is not None:
            on_progress(1, 1)
        return dst

    def capture_popen(args, **kwargs):
        popen_calls.append(list(args))
        return proc

    monkeypatch.setattr(print_jobs.rasterize, "rasterize_pdf", fake_rasterize)
    monkeypatch.setattr(print_jobs.subprocess, "Popen", capture_popen)
    job = print_jobs.create_job("quality-job")

    print_jobs.run_job(
        job,
        [],
        {},
        str(original_path),
        "Fake Printer",
        1,
        "simplex",
        quality="low",
        fit=False,
        color=False,
    )

    assert job.state == "done"
    assert job.quality == "low"
    assert job.fit is False
    assert job.color is False
    assert job.out_path == str(original_path)
    assert original_path.exists()
    assert captured["src"] == str(original_path)
    assert captured["dpi"] == 150
    assert not Path(captured["dst"]).exists()
    assert popen_calls
    settings = popen_calls[0][popen_calls[0].index("-print-settings") + 1]
    assert settings.split(",") == ["noscale", "monochrome"]
    assert "noscale,monochrome" in job.cmd


def test_reprint_inherits_non_default_quality_fields(monkeypatch, tmp_path):
    job_id = "b" * 32
    new_job_id = "c" * 32
    pdf_path = _make_page_marker_pdf(tmp_path / "source.pdf", page_count=2)
    old_job = _seed_attention_job(job_id, pdf_path, pages_total=2)
    old_job.set(quality="low", fit=False, color=False)
    run_calls = _install_reprint_mocks(monkeypatch, new_job_id)

    response = _post_reprint(app_module.app.test_client(), job_id, "all")

    assert response.status_code == 200
    _assert_reprint_job(
        new_job_id,
        ["page-1", "page-2"],
        run_calls,
        expected_quality="low",
        expected_fit=False,
        expected_color=False,
    )


def _install_api_print_mocks(monkeypatch, tmp_path):
    run_calls = []
    job_id = "d" * 32

    def capture_run_job(*args, **kwargs):
        run_calls.append((args, kwargs))

    monkeypatch.setattr(app_module.storage, "new_job_id", lambda: job_id)
    monkeypatch.setattr(
        app_module.storage, "output_path", lambda _: tmp_path / "print.pdf"
    )
    monkeypatch.setattr(app_module, "_resolve_items", lambda _: [])
    monkeypatch.setattr(app_module, "_opts", lambda _: {})
    monkeypatch.setattr(app_module.print_jobs, "run_job", capture_run_job)
    monkeypatch.setattr(app_module.threading, "Thread", _ImmediateThread)
    return run_calls


@pytest.mark.parametrize(
    ("requested", "expected"),
    [
        ("low", "low"),
        ("draft", "draft"),
        ("medium", "medium"),
        ("invalid-value", "high"),
        ("", "high"),
    ],
)
def test_api_print_quality_whitelist_and_bool_fields(
    monkeypatch, tmp_path, requested, expected
):
    run_calls = _install_api_print_mocks(monkeypatch, tmp_path)
    payload = {
        "items": [],
        "printer": "Test Printer",
        "copies": 1,
        "duplex": "simplex",
        "quality": requested,
        "fit": "0",
        "color": "false",
    }

    response = app_module.app.test_client().post("/api/print", json=payload)

    assert response.status_code == 200
    assert len(run_calls) == 1
    assert run_calls[0][1] == {
        "quality": expected,
        "fit": False,
        "color": False,
    }


def test_api_print_coerces_affirmative_bool_strings(monkeypatch, tmp_path):
    run_calls = _install_api_print_mocks(monkeypatch, tmp_path)
    payload = {
        "items": [],
        "printer": "Test Printer",
        "quality": "high",
        "fit": "yes",
        "color": "1",
    }

    response = app_module.app.test_client().post("/api/print", json=payload)

    assert response.status_code == 200
    assert run_calls[0][1] == {
        "quality": "high",
        "fit": True,
        "color": True,
    }


def test_api_print_dry_run_passes_fit_and_color_to_printing(monkeypatch, tmp_path):
    output_path = tmp_path / "dry-run.pdf"
    calls = []
    monkeypatch.setattr(app_module.storage, "new_job_id", lambda: "e" * 32)
    monkeypatch.setattr(app_module.storage, "output_path", lambda _: output_path)
    monkeypatch.setattr(app_module, "_resolve_items", lambda _: [])
    monkeypatch.setattr(app_module, "_opts", lambda _: {})
    monkeypatch.setattr(
        app_module.impose_core,
        "impose",
        lambda *args, **kwargs: {"source_pages": 2, "paper_sheets": 1},
    )

    def capture_print_pdf(*args, **kwargs):
        calls.append((args, kwargs))
        return {"ok": True, "method": "dry-run", "cmd": "cmd", "message": "ok"}

    monkeypatch.setattr(app_module.printing, "print_pdf", capture_print_pdf)
    payload = {
        "items": [],
        "printer": "Test Printer",
        "dry_run": True,
        "quality": "draft",
        "fit": False,
        "color": "false",
    }

    response = app_module.app.test_client().post("/api/print", json=payload)

    assert response.status_code == 200
    assert len(calls) == 1
    assert calls[0][1]["dry_run"] is True
    assert calls[0][1]["fit"] is False
    assert calls[0][1]["color"] is False


