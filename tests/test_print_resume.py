"""打印断点记录与任务清理的回归测试。"""

from __future__ import annotations

import time

import pymupdf

from core import print_jobs
from core import print_resume as resume_core


class _FakeJob:
    def __init__(self, job_id="resumejob"):
        self.job_id = job_id
        self.printer_name = "FX DocuCentre S2011"
        self.duplex_mode = "short"
        self.quality = "high"
        self.fit = True
        self.color = False


def _make_pdf(path, pages=4):
    doc = pymupdf.open()
    try:
        for _ in range(pages):
            doc.new_page(width=595, height=842)
        doc.save(str(path))
    finally:
        doc.close()
    return path


def test_resume_record_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(resume_core, "RECORD_PATH", tmp_path / "print_resume.json")
    resume_core.clear()
    source = _make_pdf(tmp_path / "out.pdf", 4)
    job = _FakeJob()

    resume_core.record(job, str(source), 2, 4)
    data = resume_core.load()
    assert data is not None
    assert data["pages_done"] == 2
    assert data["pages_total"] == 4
    assert data["duplex"] == "short"
    assert data["printer"] == "FX DocuCentre S2011"

    resume_core.clear()
    assert resume_core.load() is None


def test_resume_load_ignores_missing_source(tmp_path, monkeypatch):
    monkeypatch.setattr(resume_core, "RECORD_PATH", tmp_path / "print_resume.json")
    resume_core.clear()
    source = _make_pdf(tmp_path / "gone.pdf", 4)
    resume_core.record(_FakeJob(), str(source), 1, 4)
    source.replace(tmp_path / "moved.pdf")
    assert resume_core.load() is None


def test_purge_old_keeps_unfinished_jobs():
    """卡纸等待中的任务即使开始很久也不能被清掉。"""

    job = print_jobs.create_job("a" * 32)
    job.set(started_at=time.time() - 7200, finished_at=None)
    print_jobs.purge_old()
    assert print_jobs.get_job("a" * 32) is not None
    print_jobs._JOBS.pop("a" * 32, None)


def test_purge_old_drops_expired_finished_jobs():
    job = print_jobs.create_job("b" * 32)
    now = time.time()
    job.set(started_at=now - 7200, finished_at=now - 3600)
    print_jobs.purge_old()
    assert print_jobs.get_job("b" * 32) is None
