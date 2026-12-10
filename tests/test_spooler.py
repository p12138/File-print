import ctypes
from ctypes import wintypes
from types import SimpleNamespace

from core import spooler


def test_job_from_info_maps_spooler_fields():
    info = SimpleNamespace(
        JobId=12,
        pDocument="sample.pdf",
        Status=spooler.JOB_STATUS_PRINTING,
        TotalPages=10,
        PagesPrinted=3,
    )

    assert spooler._job_from_info(info) == {
        "job_id": 12,
        "document": "sample.pdf",
        "status": spooler.JOB_STATUS_PRINTING,
        "total_pages": 10,
        "pages_printed": 3,
    }


class _FalseOpenApi:
    def OpenPrinterW(self, *args):
        return False

    def ClosePrinter(self, *args):
        return True


def test_list_jobs_returns_empty_when_open_printer_fails(monkeypatch):
    monkeypatch.setattr(spooler, "_winspool", _FalseOpenApi())
    monkeypatch.setattr(spooler, "_last_error", lambda: 5)

    assert spooler.list_jobs("Missing Printer") == []
    assert spooler._last_list_ok is False


class _FakeJobApi:
    """Mimics GetJobW level 2: first call reports the buffer size, second fills it."""

    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.levels: list[int] = []

    def GetJobW(self, handle, job_id, level, buffer, size, needed):
        self.levels.append(int(level))
        if not buffer:
            ctypes.cast(needed, ctypes.POINTER(wintypes.DWORD))[0] = len(self.payload)
            return False
        ctypes.memmove(buffer, self.payload, len(self.payload))
        return True


def test_get_job_info2_reads_size_and_position(monkeypatch):
    info = spooler.JOB_INFO_2W()
    info.JobId = 7
    info.pDocument = ctypes.c_wchar_p("doc.pdf")
    info.Status = 0
    info.TotalPages = 54
    info.Size = 7644119
    info.PagesPrinted = 3
    info.Position = 1
    api = _FakeJobApi(bytes(info))
    monkeypatch.setattr(spooler, '_last_error', lambda: spooler.ERROR_INSUFFICIENT_BUFFER)

    parsed = spooler._get_job_info2(api, None, 7)

    assert parsed == {
        "job_id": 7,
        "document": "doc.pdf",
        "status": 0,
        "total_pages": 54,
        "pages_printed": 3,
        "size_bytes": 7644119,
        "position": 1,
    }
    assert api.levels == [2, 2]


def test_job_info2_layout_matches_windows_sdk():
    assert ctypes.sizeof(spooler.JOB_INFO_2W) == 160
    assert spooler.JOB_INFO_2W.Status.offset == 104
    assert spooler.JOB_INFO_2W.TotalPages.offset == 124
    assert spooler.JOB_INFO_2W.Size.offset == 128
    assert spooler.JOB_INFO_2W.PagesPrinted.offset == 152
    assert spooler.JOB_INFO_2W.Position.offset == 156
