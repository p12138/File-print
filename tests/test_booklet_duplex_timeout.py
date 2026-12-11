"""Booklet duplex flip, back-side rotation and no-progress timeout tests."""

from __future__ import annotations

import io
from pathlib import Path

import pymupdf
import pytest

from core import impose as impose_core
from core import print_jobs
from core import printing


BOOKLET_OPTIONS = {
    "booklet": True,
    "nup": 2,
    "paper": "A3",
    "orientation": "landscape",
    "break_between_files": True,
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


def _sheet_texts_and_dirs(path: Path) -> list[tuple[list[str], list[tuple[float, float]]]]:
    rows: list[tuple[list[str], list[tuple[float, float]]]] = []
    with pymupdf.open(str(path)) as doc:
        for page in doc:
            texts: list[str] = []
            dirs: list[tuple[float, float]] = []
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    for span in line.get("spans", []):
                        if span["text"].strip().startswith("P"):
                            texts.append(span["text"].strip())
                            direction = line["dir"]
                            dirs.append((float(direction[0]), float(direction[1])))
            rows.append((texts, dirs))
    return rows


def test_booklet_default_keeps_back_pages_upright(tmp_path: Path) -> None:
    source = _make_pdf(tmp_path / "source.pdf")
    output = tmp_path / "default.pdf"

    result = impose_core.impose([{"path": str(source)}], BOOKLET_OPTIONS, str(output))

    assert result["booklet"] is True
    rows = _sheet_texts_and_dirs(output)
    assert [texts for texts, _ in rows] == [
        ["P8", "P1"],
        ["P2", "P7"],
        ["P6", "P3"],
        ["P4", "P5"],
    ]
    assert all(direction == (1.0, 0.0) for _, dirs in rows for direction in dirs)


def test_booklet_back_rotation_180_is_opt_in(tmp_path: Path) -> None:
    source = _make_pdf(tmp_path / "source.pdf")
    output = tmp_path / "rotated.pdf"
    options = dict(BOOKLET_OPTIONS, booklet_back_rotation=180)

    impose_core.impose([{"path": str(source)}], options, str(output))

    rows = _sheet_texts_and_dirs(output)
    assert [texts for texts, _ in rows] == [
        ["P8", "P1"],
        ["P2", "P7"],
        ["P6", "P3"],
        ["P4", "P5"],
    ]
    for index, (_, dirs) in enumerate(rows):
        expected = (-1.0, 0.0) if index % 2 == 1 else (1.0, 0.0)
        assert dirs and all(direction == expected for direction in dirs)


def test_effective_duplex_forces_short_edge_for_booklets() -> None:
    assert printing.effective_duplex("long", True) == "short"
    assert printing.effective_duplex("simplex", True) == "short"
    assert printing.effective_duplex("long", False) == "long"
    assert printing.effective_duplex("invalid", False) == "simplex"


def test_booklet_duplex_short_maps_to_printer_flags() -> None:
    args = printing._sumatra_args(
        "sumatra.exe", Path("booklet.pdf"), "Printer", 1, "short", True, True
    )
    settings = args[args.index("-print-settings") + 1].split(",")
    assert "duplexshort" in settings
    assert "duplexlong" not in settings

    gs_args = printing._ghostscript_args(
        "gswin64c.exe", Path("booklet.pdf"), "Printer", 1, "short", True, True
    )
    assert "-dDuplex" in gs_args
    assert "-dTumble" in gs_args


class _FakeProcess:
    def __init__(self) -> None:
        self.returncode = 0
        self.stderr = io.StringIO("")
        self.pid = 4321

    def poll(self) -> int:
        return self.returncode


class _FakeDocument:
    page_count = 10

    def close(self) -> None:
        return None


def _install_mocks(monkeypatch, get_job, popen_calls=None) -> None:
    proc = _FakeProcess()
    list_jobs = iter([[], [{"job_id": 7, "document": "fake"}]])

    monkeypatch.setattr(print_jobs.subprocess, "Popen", lambda args, **kwargs: (
        popen_calls.append(list(args)) if popen_calls is not None else None,
        proc,
    )[1])
    monkeypatch.setattr(print_jobs.spooler, "_last_list_ok", True)
    monkeypatch.setattr(print_jobs.spooler, "list_jobs", lambda _: next(list_jobs))
    monkeypatch.setattr(print_jobs.spooler, "get_job", get_job)
    monkeypatch.setattr(print_jobs.spooler, "queue_position", lambda *args: 0)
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


def test_run_job_booklet_forces_duplexshort(monkeypatch) -> None:
    calls: list[list[str]] = []
    observed = iter([
        {"pages_printed": 10, "total_pages": 10},
        None,
    ])
    _install_mocks(monkeypatch, lambda *args: next(observed), calls)
    job = print_jobs.create_job("booklet-duplex-job")

    print_jobs.run_job(job, [], {"booklet": True}, "fake.pdf", "Fake Printer", 1, "long")

    assert job.state == "done"
    assert job.duplex_mode == "short"
    assert calls
    settings = calls[0][calls[0].index("-print-settings") + 1]
    assert "duplexshort" in settings.split(",")


def test_run_job_no_progress_times_out_but_reports_stall(monkeypatch) -> None:
    clock = {"t": 0.0}
    monkeypatch.setattr(print_jobs.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(print_jobs, "_STALL_TIMEOUT", 5.0 * 60.0)
    monkeypatch.setattr(print_jobs, "_ABSOLUTE_TIMEOUT", 7200.0)

    def stalled_job(*args):
        clock["t"] += 60.0
        return {"pages_printed": 2, "total_pages": 10, "status": 0}

    _install_mocks(monkeypatch, stalled_job)
    job = print_jobs.create_job("stall-timeout-job")

    print_jobs.run_job(job, [], {}, "fake.pdf", "Fake Printer", 1, "simplex")

    assert job.state == "failed"
    assert "\u505c\u6ede" in job.phase
    assert "5 \u5206\u949f" in job.message


def test_run_job_slow_progress_is_not_mistaken_for_timeout(monkeypatch) -> None:
    clock = {"t": 0.0}
    monkeypatch.setattr(print_jobs.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(print_jobs, "_STALL_TIMEOUT", 5.0 * 60.0)
    monkeypatch.setattr(print_jobs, "_ABSOLUTE_TIMEOUT", 7200.0)
    counter = {"value": 0}

    def slow_job(*args):
        clock["t"] += 60.0
        counter["value"] += 1
        if counter["value"] > 10:
            return None
        return {
            "pages_printed": counter["value"],
            "total_pages": 10,
            "status": 0,
        }

    _install_mocks(monkeypatch, slow_job)
    job = print_jobs.create_job("slow-progress-job")

    print_jobs.run_job(job, [], {}, "fake.pdf", "Fake Printer", 1, "simplex")

    assert job.state == "done"
    assert job.pages_done == 10


def test_run_job_absolute_deadline_still_applies(monkeypatch) -> None:
    clock = {"t": 0.0}
    monkeypatch.setattr(print_jobs.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(print_jobs, "_STALL_TIMEOUT", 3600.0)
    monkeypatch.setattr(print_jobs, "_ABSOLUTE_TIMEOUT", 120.0)

    def stalled_job(*args):
        clock["t"] += 60.0
        return {"pages_printed": 2, "total_pages": 10, "status": 0}

    _install_mocks(monkeypatch, stalled_job)
    job = print_jobs.create_job("absolute-timeout-job")

    print_jobs.run_job(job, [], {}, "fake.pdf", "Fake Printer", 1, "simplex")

    assert job.state == "failed"
    assert "\u7edd\u5bf9\u4e0a\u9650" in job.message


def test_run_job_default_config_never_stops(monkeypatch) -> None:
    clock = {"t": 0.0}
    monkeypatch.setattr(print_jobs.time, "monotonic", lambda: clock["t"])
    killed = []
    monkeypatch.setattr(
        print_jobs, "kill_process_tree", lambda proc: killed.append(proc)
    )
    counter = {"value": 0}

    def stalled_job(*args):
        clock["t"] += 60.0
        counter["value"] += 1
        if counter["value"] > 40:
            return None
        return {"pages_printed": 2, "total_pages": 10, "status": 0}

    _install_mocks(monkeypatch, stalled_job)
    job = print_jobs.create_job("default-never-stops-job")

    print_jobs.run_job(job, [], {}, "fake.pdf", "Fake Printer", 1, "simplex")

    assert counter["value"] >= 41
    assert clock["t"] >= 40.0 * 60.0
    assert job.state != "failed"
    assert "\u5df2\u505c\u6b62\u7b49\u5f85" not in job.message
    assert "\u505c\u6ede" not in job.phase
    assert killed == []


def test_run_job_phase_reports_backend_spooling(monkeypatch) -> None:
    clock = {"t": 0.0}
    monkeypatch.setattr(print_jobs.time, "monotonic", lambda: clock["t"])
    phases: list[str] = []
    job = print_jobs.create_job("backend-phase-job")

    def get_job(*args):
        clock["t"] += 30.0
        phases.append(job.phase)
        if len(phases) > 3:
            return None
        return {
            "pages_printed": 0,
            "total_pages": 54,
            "size_bytes": 7644119,
            "position": 1,
            "status": 0,
        }

    _install_mocks(monkeypatch, get_job)
    print_jobs.run_job(job, [], {}, "fake.pdf", "FX DocuCentre S2011", 1, "short")

    assert any("后台处理中" in p and "拼版 54 页" in p for p in phases), phases


def test_run_job_phase_reports_queue_position(monkeypatch) -> None:
    clock = {"t": 0.0}
    monkeypatch.setattr(print_jobs.time, "monotonic", lambda: clock["t"])
    phases: list[str] = []
    job = print_jobs.create_job("queue-position-job")

    def get_job(*args):
        clock["t"] += 30.0
        phases.append(job.phase)
        if len(phases) > 3:
            return None
        return {
            "pages_printed": 0,
            "total_pages": 54,
            "size_bytes": 0,
            "position": 2,
            "status": 0,
        }

    _install_mocks(monkeypatch, get_job)
    monkeypatch.setattr(print_jobs.spooler, "queue_position", lambda *args: 2)
    print_jobs.run_job(job, [], {}, "fake.pdf", "Fake Printer", 1, "simplex")

    assert any("排队中" in p and "1 个作业" in p for p in phases), phases


def test_run_job_ignores_absurd_queue_position(monkeypatch) -> None:
    """真机（FX DocuCentre S2011）上 Position 返回 8216，不能当成排队位次。"""
    clock = {"t": 0.0}
    monkeypatch.setattr(print_jobs.time, "monotonic", lambda: clock["t"])
    phases: list[str] = []
    job = print_jobs.create_job("absurd-position-job")

    def get_job(*args):
        clock["t"] += 30.0
        phases.append(job.phase)
        if len(phases) > 2:
            return None
        return {
            "pages_printed": 0,
            "total_pages": 18,
            "size_bytes": 2359296,
            "position": 8216,
            "status": 0,
        }

    _install_mocks(monkeypatch, get_job)
    monkeypatch.setattr(print_jobs.spooler, "queue_position", lambda *args: 8216)
    print_jobs.run_job(job, [], {}, "fake.pdf", "FX DocuCentre S2011", 1, "short")

    assert not any("排队中" in p for p in phases), phases
    assert any("后台处理中" in p and "拼版 18 页" in p for p in phases), phases


def test_run_job_pages_beat_queue_position(monkeypatch) -> None:
    """已经开始出纸就必须显示页进度，不能被 position 抢走。"""
    clock = {"t": 0.0}
    monkeypatch.setattr(print_jobs.time, "monotonic", lambda: clock["t"])
    phases: list[str] = []
    job = print_jobs.create_job("pages-beat-position-job")

    def get_job(*args):
        clock["t"] += 30.0
        phases.append(job.phase)
        if len(phases) > 2:
            return None
        return {
            "pages_printed": 5,
            "total_pages": 18,
            "size_bytes": 2359296,
            "position": 3,
            "status": 0,
        }

    _install_mocks(monkeypatch, get_job)
    print_jobs.run_job(job, [], {}, "fake.pdf", "Fake Printer", 1, "simplex")

    assert any("正在打印 第 5/18 张" in p for p in phases), phases
    assert not any("排队中" in p for p in phases), phases


def test_run_job_backend_phase_does_not_complain_no_change(monkeypatch) -> None:
    """驱动光栅化阶段页数本就不会动，不要提示“无变化”制造焦虑。"""
    clock = {"t": 0.0}
    monkeypatch.setattr(print_jobs.time, "monotonic", lambda: clock["t"])
    phases: list[str] = []
    job = print_jobs.create_job("backend-no-change-job")

    def get_job(*args):
        clock["t"] += 30.0
        phases.append(job.phase)
        if len(phases) > 12:
            return None
        return {
            "pages_printed": 0,
            "total_pages": 312,
            "size_bytes": 209715,
            "position": 1,
            "status": 0,
        }

    _install_mocks(monkeypatch, get_job)
    print_jobs.run_job(job, [], {}, "fake.pdf", "FX DocuCentre S2011", 1, "short")

    assert any("后台处理中" in p and "拼版 312 页" in p for p in phases), phases
    assert not any("无变化" in p for p in phases), phases


def test_run_job_backend_phase_does_not_complain_no_change(monkeypatch) -> None:
    """驱动光栅化阶段页数本就不会动，不要提示“无变化”制造焦虑。"""
    clock = {"t": 0.0}
    monkeypatch.setattr(print_jobs.time, "monotonic", lambda: clock["t"])
    phases: list[str] = []
    job = print_jobs.create_job("backend-no-change-job")

    def get_job(*args):
        clock["t"] += 30.0
        phases.append(job.phase)
        if len(phases) > 12:
            return None
        return {
            "pages_printed": 0,
            "total_pages": 312,
            "size_bytes": 209715,
            "position": 1,
            "status": 0,
        }

    _install_mocks(monkeypatch, get_job)
    print_jobs.run_job(job, [], {}, "fake.pdf", "FX DocuCentre S2011", 1, "short")

    assert any("后台处理中" in p and "拼版 312 页" in p for p in phases), phases
    assert not any("无变化" in p for p in phases), phases
