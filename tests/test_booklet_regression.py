"""Regression tests for booklet imposition, duplex flip and print timeouts.

These tests use fake processes, fake spooler data and a fake clock. They never
touch a real printer and never wait in real time.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any, Callable

import pymupdf
import pytest

import app as app_module
from core import impose as impose_core
from core import print_jobs
from core import printing


BOOKLET_OPTIONS: dict[str, Any] = {
    "booklet": True,
    "nup": 2,
    "paper": "A3",
    "orientation": "landscape",
    "break_between_files": True,
}

NON_BOOKLET_OPTIONS: dict[str, Any] = {
    "booklet": False,
    "nup": 2,
    "paper": "A4",
    "orientation": "auto",
    "break_between_files": True,
}

EXPECTED_SADDLE_STITCH_ORDER = [
    ["P8", "P1"],
    ["P2", "P7"],
    ["P6", "P3"],
    ["P4", "P5"],
]

# PyMuPDF reports a text line direction in page coordinates. The values below
# were verified against show_pdf_page(rotate=...) for each normalized rotation.
DIRECTION_BY_ROTATION: dict[int, tuple[float, float]] = {
    0: (1.0, 0.0),
    90: (0.0, -1.0),
    180: (-1.0, 0.0),
    270: (0.0, 1.0),
}


def _make_pdf(path: Path, pages: int = 8) -> Path:
    doc = pymupdf.open()
    try:
        for index in range(pages):
            page = doc.new_page(width=595, height=842)
            page.insert_text((60, 80), f"P{index + 1}", fontsize=18)
        doc.save(str(path))
    finally:
        doc.close()
    return path


def _sheet_labels_and_directions(
    path: Path,
) -> tuple[list[list[str]], list[list[tuple[float, float]]]]:
    labels: list[list[str]] = []
    directions: list[list[tuple[float, float]]] = []
    with pymupdf.open(str(path)) as doc:
        for page in doc:
            page_labels: list[str] = []
            page_directions: list[tuple[float, float]] = []
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    for span in line.get("spans", []):
                        text = span["text"].strip()
                        if text.startswith("P"):
                            page_labels.append(text)
                            page_directions.append(
                                (float(line["dir"][0]), float(line["dir"][1]))
                            )
            labels.append(page_labels)
            directions.append(page_directions)
    return labels, directions


class _FakeProcess:
    def __init__(self, returncode: int = 0) -> None:
        self.returncode = returncode
        self.stderr = io.StringIO("")
        self.pid = 4321

    def poll(self) -> int:
        return self.returncode


class _FakeDocument:
    page_count = 10

    def close(self) -> None:
        return None


def _install_job_mocks(
    monkeypatch: pytest.MonkeyPatch,
    get_job: Callable[..., Any],
    popen_calls: list[list[str]] | None = None,
) -> _FakeProcess:
    proc = _FakeProcess()
    list_jobs = iter([[], [{"job_id": 7, "document": "fake"}]])

    def capture_popen(args: list[str], **kwargs: Any) -> _FakeProcess:
        if popen_calls is not None:
            popen_calls.append(list(args))
        return proc

    monkeypatch.setattr(print_jobs.subprocess, "Popen", capture_popen)
    monkeypatch.setattr(print_jobs.spooler, "_last_list_ok", True)
    monkeypatch.setattr(print_jobs.spooler, "list_jobs", lambda _: next(list_jobs))
    monkeypatch.setattr(print_jobs.spooler, "get_job", get_job)
    monkeypatch.setattr(print_jobs.spooler, "cancel_job", lambda *args: True)
    monkeypatch.setattr(print_jobs.spooler, "pause_job", lambda *args: True)
    monkeypatch.setattr(print_jobs.spooler, "resume_job", lambda *args: True)
    monkeypatch.setattr(
        print_jobs.impose_core,
        "impose",
        lambda *args, **kwargs: {"source_pages": 10, "paper_sheets": 5, "sheets": 5},
    )
    monkeypatch.setattr(print_jobs.pymupdf, "open", lambda _: _FakeDocument())
    monkeypatch.setattr(print_jobs.printing, "find_sumatra", lambda: "sumatra.exe")
    monkeypatch.setattr(print_jobs.printing, "hidden_kwargs", lambda: {})
    monkeypatch.setattr(
        print_jobs.printing,
        "print_pdf",
        lambda *args, **kwargs: pytest.fail("fallback print_pdf must not be called"),
    )
    monkeypatch.setattr(print_jobs.time, "sleep", lambda _: None)
    return proc


def _install_fake_clock(monkeypatch: pytest.MonkeyPatch) -> dict[str, float]:
    clock = {"t": 0.0}
    monkeypatch.setattr(print_jobs.time, "monotonic", lambda: clock["t"])
    return clock


def _completed_job():
    return iter(
        [
            {"pages_printed": 10, "total_pages": 10, "status": 0},
            None,
        ]
    )


def test_booklet_eight_pages_use_saddle_stitch_order(tmp_path: Path) -> None:
    source = _make_pdf(tmp_path / "source.pdf")
    output = tmp_path / "booklet.pdf"

    result = impose_core.impose(
        [{"path": str(source)}], BOOKLET_OPTIONS, str(output)
    )

    labels, _ = _sheet_labels_and_directions(output)
    assert result["booklet"] is True
    assert result["sheets"] == 4
    assert result["paper_sheets"] == 2
    assert labels == EXPECTED_SADDLE_STITCH_ORDER


@pytest.mark.parametrize(
    ("source_rotate", "front_rotation", "back_rotation"),
    [
        (0, 0, 180),
        (90, 90, 270),
        (180, 180, 0),
        (270, 270, 90),
        (450, 90, 270),
    ],
)
def test_back_rotation_180_normalizes_and_leaves_front_untouched(
    tmp_path: Path, source_rotate: int, front_rotation: int, back_rotation: int
) -> None:
    source = _make_pdf(tmp_path / "source.pdf")
    output = tmp_path / "booklet.pdf"
    options = dict(BOOKLET_OPTIONS, booklet_back_rotation=180)

    impose_core.impose(
        [{"path": str(source), "rotate": source_rotate}], options, str(output)
    )

    labels, directions = _sheet_labels_and_directions(output)
    assert labels == EXPECTED_SADDLE_STITCH_ORDER
    front_expected = DIRECTION_BY_ROTATION[front_rotation]
    back_expected = DIRECTION_BY_ROTATION[back_rotation]
    for sheet_index, sheet_directions in enumerate(directions):
        expected = back_expected if sheet_index % 2 == 1 else front_expected
        assert sheet_directions, "no extracted text on imposed sheet"
        assert all(direction == expected for direction in sheet_directions)


def test_back_rotation_is_ignored_for_non_booklet(tmp_path: Path) -> None:
    source = _make_pdf(tmp_path / "source.pdf")
    output = tmp_path / "flat.pdf"
    options = dict(NON_BOOKLET_OPTIONS, booklet_back_rotation=180)

    result = impose_core.impose([{"path": str(source)}], options, str(output))

    _, directions = _sheet_labels_and_directions(output)
    assert result["booklet"] is False
    assert all(
        direction == (1.0, 0.0)
        for sheet_directions in directions
        for direction in sheet_directions
    )


def test_default_options_leave_back_pages_upright(tmp_path: Path) -> None:
    assert impose_core._normalize_opts({"booklet": True})["booklet_back_rotation"] == 0
    assert (
        impose_core._normalize_opts(
            {"booklet": False, "booklet_back_rotation": 180}
        )["booklet_back_rotation"]
        == 0
    )
    source = _make_pdf(tmp_path / "source.pdf")
    output = tmp_path / "default.pdf"

    impose_core.impose([{"path": str(source)}], {"booklet": True}, str(output))

    _, directions = _sheet_labels_and_directions(output)
    assert all(
        direction == (1.0, 0.0)
        for sheet_directions in directions
        for direction in sheet_directions
    )


def test_browser_payload_never_sets_back_rotation() -> None:
    app_js = Path(__file__).resolve().parents[1] / "static" / "app.js"
    assert "booklet_back_rotation" not in app_js.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("requested", "booklet", "expected"),
    [
        ("long", True, "short"),
        ("short", True, "short"),
        ("simplex", True, "short"),
        ("invalid", True, "short"),
        (None, True, "short"),
        ("long", False, "long"),
        ("short", False, "short"),
        ("simplex", False, "simplex"),
        ("invalid", False, "simplex"),
    ],
)
def test_effective_duplex_matrix(requested: Any, booklet: bool, expected: str) -> None:
    assert printing.effective_duplex(requested, booklet) == expected


@pytest.mark.parametrize("requested", ["long", "simplex"])
def test_run_job_forces_short_duplex_for_booklet(monkeypatch, requested: str) -> None:
    observed = _completed_job()
    popen_calls: list[list[str]] = []
    _install_job_mocks(monkeypatch, lambda *args: next(observed), popen_calls)
    job = print_jobs.create_job(f"booklet-{requested}-job")

    print_jobs.run_job(
        job, [], BOOKLET_OPTIONS, "fake.pdf", "Fake Printer", 1, requested
    )

    assert job.state == "done"
    assert job.duplex_mode == "short"
    assert popen_calls
    settings = popen_calls[0][popen_calls[0].index("-print-settings") + 1]
    assert "duplexshort" in settings.split(",")
    assert "duplexlong" not in settings.split(",")


@pytest.mark.parametrize(
    ("requested", "expected_flag"),
    [
        ("long", "duplexlong"),
        ("short", "duplexshort"),
        ("simplex", None),
    ],
)
def test_run_job_preserves_user_duplex_for_non_booklet(
    monkeypatch, requested: str, expected_flag: str | None
) -> None:
    observed = _completed_job()
    popen_calls: list[list[str]] = []
    _install_job_mocks(monkeypatch, lambda *args: next(observed), popen_calls)
    job = print_jobs.create_job(f"non-booklet-{requested}-job")

    print_jobs.run_job(
        job, [], NON_BOOKLET_OPTIONS, "fake.pdf", "Fake Printer", 1, requested
    )

    assert job.state == "done"
    assert job.duplex_mode == requested
    assert popen_calls
    settings = popen_calls[0][popen_calls[0].index("-print-settings") + 1].split(",")
    if expected_flag is None:
        assert "duplexlong" not in settings
        assert "duplexshort" not in settings
    else:
        assert expected_flag in settings


def test_slow_progress_beyond_former_hard_timeout_is_not_killed(monkeypatch) -> None:
    clock = _install_fake_clock(monkeypatch)
    monkeypatch.setattr(print_jobs, "_STALL_TIMEOUT", 300.0)
    monkeypatch.setattr(print_jobs, "_ABSOLUTE_TIMEOUT", 7200.0)
    counter = {"value": 0}

    def slow_job(*args: Any) -> Any:
        clock["t"] += 60.0
        counter["value"] += 1
        if counter["value"] > 25:
            return None
        return {"pages_printed": counter["value"], "total_pages": 25, "status": 0}

    _install_job_mocks(monkeypatch, slow_job)
    job = print_jobs.create_job("slow-beyond-20-min")

    print_jobs.run_job(job, [], {}, "fake.pdf", "Fake Printer", 1, "simplex")

    assert clock["t"] > 20.0 * 60.0
    assert job.state == "done"
    assert job.pages_done == 25
    assert "\u8d85\u65f6" not in job.message


def test_stall_timeout_requires_five_minutes_without_progress(monkeypatch) -> None:
    clock = _install_fake_clock(monkeypatch)
    monkeypatch.setattr(print_jobs, "_STALL_TIMEOUT", 300.0)
    monkeypatch.setattr(print_jobs, "_ABSOLUTE_TIMEOUT", 7200.0)
    counter = {"value": 0}

    def stalled_job(*args: Any) -> Any:
        clock["t"] += 60.0
        counter["value"] += 1
        if counter["value"] > 6:
            return None
        return {"pages_printed": 2, "total_pages": 10, "status": 0}

    _install_job_mocks(monkeypatch, stalled_job)
    job = print_jobs.create_job("stall-boundary-job")

    print_jobs.run_job(job, [], {}, "fake.pdf", "Fake Printer", 1, "simplex")

    assert counter["value"] == 6
    assert job.state == "failed"
    assert "\u505c\u6ede" in job.phase
    assert "5 \u5206\u949f" in job.message


def test_status_change_counts_as_progress_and_resets_stall_timer(monkeypatch) -> None:
    clock = _install_fake_clock(monkeypatch)
    monkeypatch.setattr(print_jobs, "_STALL_TIMEOUT", 300.0)
    monkeypatch.setattr(print_jobs, "_ABSOLUTE_TIMEOUT", 7200.0)
    counter = {"value": 0}

    def changing_status_job(*args: Any) -> Any:
        clock["t"] += 60.0
        counter["value"] += 1
        if counter["value"] > 7:
            return None
        status = (
            0
            if counter["value"] <= 3
            else print_jobs.spooler.JOB_STATUS_PRINTING
        )
        return {"pages_printed": 2, "total_pages": 10, "status": status}

    _install_job_mocks(monkeypatch, changing_status_job)
    job = print_jobs.create_job("status-progress-job")

    print_jobs.run_job(job, [], {}, "fake.pdf", "Fake Printer", 1, "simplex")

    assert job.state == "done"
    assert job.pages_done == 2
    assert "\u8d85\u65f6" not in job.message


def test_absolute_deadline_applies_even_while_pages_advance(monkeypatch) -> None:
    clock = _install_fake_clock(monkeypatch)
    monkeypatch.setattr(print_jobs, "_STALL_TIMEOUT", 3600.0)
    monkeypatch.setattr(print_jobs, "_ABSOLUTE_TIMEOUT", 180.0)
    counter = {"value": 0}

    def progressing_job(*args: Any) -> Any:
        clock["t"] += 60.0
        counter["value"] += 1
        return {"pages_printed": counter["value"], "total_pages": 100, "status": 0}

    _install_job_mocks(monkeypatch, progressing_job)
    job = print_jobs.create_job("absolute-with-progress-job")

    print_jobs.run_job(job, [], {}, "fake.pdf", "Fake Printer", 1, "simplex")

    assert counter["value"] == 3
    assert job.state == "failed"
    assert "2 \u5c0f\u65f6" in job.message


class _ImmediateThread:
    def __init__(self, target, args=(), kwargs=None, **options):
        self.target = target
        self.args = args
        self.kwargs = dict(kwargs or {})
        self.daemon = options.pop("daemon", False)

    def start(self) -> None:
        self.target(*self.args, **self.kwargs)


def _install_api_mocks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, opts: dict[str, Any]
) -> list[tuple[tuple[Any, ...], dict[str, Any]]]:
    run_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    monkeypatch.setattr(app_module.storage, "new_job_id", lambda: "f" * 32)
    monkeypatch.setattr(
        app_module.storage, "output_path", lambda _: tmp_path / "print.pdf"
    )
    monkeypatch.setattr(app_module, "_resolve_items", lambda _: [])
    monkeypatch.setattr(app_module, "_opts", lambda _: opts)
    monkeypatch.setattr(
        app_module.print_jobs,
        "run_job",
        lambda *args, **kwargs: run_calls.append((args, kwargs)),
    )
    monkeypatch.setattr(app_module.threading, "Thread", _ImmediateThread)
    return run_calls


@pytest.mark.parametrize(
    ("duplex", "opts", "expected"),
    [
        ("long", {}, "long"),
        ("short", {}, "short"),
        ("long", {"booklet": True}, "short"),
        ("simplex", {"booklet": True}, "short"),
    ],
)
def test_api_print_resolves_duplex(
    monkeypatch, tmp_path: Path, duplex: str, opts: dict[str, Any], expected: str
) -> None:
    run_calls = _install_api_mocks(monkeypatch, tmp_path, opts)

    response = app_module.app.test_client().post(
        "/api/print", json={"printer": "Fake Printer", "duplex": duplex}
    )

    assert response.status_code == 200
    assert len(run_calls) == 1
    assert run_calls[0][0][6] == expected


@pytest.mark.parametrize(
    ("opts", "expected"),
    [
        ({}, "long"),
        ({"booklet": True}, "short"),
    ],
)
def test_api_print_dry_run_passes_resolved_duplex(
    monkeypatch, tmp_path: Path, opts: dict[str, Any], expected: str
) -> None:
    print_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    monkeypatch.setattr(app_module.storage, "new_job_id", lambda: "e" * 32)
    monkeypatch.setattr(
        app_module.storage, "output_path", lambda _: tmp_path / "dry.pdf"
    )
    monkeypatch.setattr(app_module, "_resolve_items", lambda _: [])
    monkeypatch.setattr(app_module, "_opts", lambda _: opts)
    monkeypatch.setattr(
        app_module.impose_core,
        "impose",
        lambda *args, **kwargs: {"source_pages": 8, "paper_sheets": 2},
    )

    def capture_print(*args: Any, **kwargs: Any) -> dict[str, Any]:
        print_calls.append((args, kwargs))
        return {"ok": True, "method": "dry-run", "cmd": "", "message": "ok"}

    monkeypatch.setattr(app_module.printing, "print_pdf", capture_print)

    response = app_module.app.test_client().post(
        "/api/print",
        json={"printer": "Fake Printer", "duplex": "long", "dry_run": True},
    )

    assert response.status_code == 200
    assert len(print_calls) == 1
    assert print_calls[0][1]["duplex"] == expected
