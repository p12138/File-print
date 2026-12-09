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