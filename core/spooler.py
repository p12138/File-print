"""Windows spooler helpers implemented with ctypes only."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Any

from . import applog

PRINTER_ALL_ACCESS = 0x000F000C
PRINTER_ACCESS_USE = 0

JOB_CONTROL_PAUSE = 0x00000001
JOB_CONTROL_RESUME = 0x00000002
JOB_CONTROL_CANCEL = 0x00000003
JOB_CONTROL_RESTART = 0x00000004
JOB_CONTROL_DELETE = 0x00000005

# JOB_INFO_1W.Status flags exposed by the Windows spooler.
JOB_STATUS_PAUSED = 0x00000001
JOB_STATUS_ERROR = 0x00000002
JOB_STATUS_DELETING = 0x00000004
JOB_STATUS_SPOOLING = 0x00000008
JOB_STATUS_PRINTING = 0x00000010
JOB_STATUS_OFFLINE = 0x00000020
JOB_STATUS_PAPEROUT = 0x00000040
JOB_STATUS_PRINTED = 0x00000080
JOB_STATUS_DELETED = 0x00000100
JOB_STATUS_BLOCKED_DEVQ = 0x00000200

ERROR_INSUFFICIENT_BUFFER = 122
_JOB_NOT_FOUND_ERRORS = {6, 87}


class SYSTEMTIME(ctypes.Structure):
    _fields_ = [
        ("wYear", wintypes.WORD),
        ("wMonth", wintypes.WORD),
        ("wDayOfWeek", wintypes.WORD),
        ("wDay", wintypes.WORD),
        ("wHour", wintypes.WORD),
        ("wMinute", wintypes.WORD),
        ("wSecond", wintypes.WORD),
        ("wMilliseconds", wintypes.WORD),
    ]


class PRINTER_DEFAULTSW(ctypes.Structure):
    _fields_ = [
        ("pDatatype", wintypes.LPWSTR),
        ("pDevMode", ctypes.c_void_p),
        ("DesiredAccess", wintypes.DWORD),
    ]


class JOB_INFO_1W(ctypes.Structure):
    _fields_ = [
        ("JobId", wintypes.DWORD),
        ("pPrinterName", wintypes.LPWSTR),
        ("pMachineName", wintypes.LPWSTR),
        ("pUserName", wintypes.LPWSTR),
        ("pDocument", wintypes.LPWSTR),
        ("pDatatype", wintypes.LPWSTR),
        ("pStatus", wintypes.LPWSTR),
        ("Status", wintypes.DWORD),
        ("Priority", wintypes.DWORD),
        ("Position", wintypes.DWORD),
        ("TotalPages", wintypes.DWORD),
        ("PagesPrinted", wintypes.DWORD),
        ("Submitted", SYSTEMTIME),
    ]


class JOB_INFO_2W(ctypes.Structure):
    _fields_ = [
        ("JobId", wintypes.DWORD),
        ("pPrinterName", wintypes.LPWSTR),
        ("pMachineName", wintypes.LPWSTR),
        ("pUserName", wintypes.LPWSTR),
        ("pDocument", wintypes.LPWSTR),
        ("pNotifyName", wintypes.LPWSTR),
        ("pDatatype", wintypes.LPWSTR),
        ("pPrintProcessor", wintypes.LPWSTR),
        ("pParameters", wintypes.LPWSTR),
        ("pDriverName", wintypes.LPWSTR),
        ("pDevMode", ctypes.c_void_p),
        ("pStatus", wintypes.LPWSTR),
        ("pSecurityDescriptor", ctypes.c_void_p),
        ("Status", wintypes.DWORD),
        ("Priority", wintypes.DWORD),
        ("DefaultPriority", wintypes.DWORD),
        ("StartTime", wintypes.DWORD),
        ("UntilTime", wintypes.DWORD),
        ("TotalPages", wintypes.DWORD),
        ("Size", wintypes.DWORD),
        ("Submitted", SYSTEMTIME),
        ("Time", wintypes.DWORD),
        ("PagesPrinted", wintypes.DWORD),
        ("Position", wintypes.DWORD),
    ]


_winspool: Any | None = None
_last_access: int | None = None
_last_list_ok: bool | None = None


def _load_winspool() -> Any:
    global _winspool
    if _winspool is not None:
        return _winspool

    api = ctypes.WinDLL("winspool.drv", use_last_error=True)
    api.OpenPrinterW.argtypes = [
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.HANDLE),
        ctypes.POINTER(PRINTER_DEFAULTSW),
    ]
    api.OpenPrinterW.restype = wintypes.BOOL
    api.ClosePrinter.argtypes = [wintypes.HANDLE]
    api.ClosePrinter.restype = wintypes.BOOL
    api.EnumJobsW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPBYTE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    api.EnumJobsW.restype = wintypes.BOOL
    api.GetJobW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPBYTE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    api.GetJobW.restype = wintypes.BOOL
    api.SetJobW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPBYTE,
        wintypes.DWORD,
    ]
    api.SetJobW.restype = wintypes.BOOL
    _winspool = api
    return api


def _last_error() -> int:
    try:
        return int(ctypes.get_last_error())
    except Exception:
        return 0


def _open_printer(printer_name: str) -> tuple[Any, wintypes.HANDLE]:
    global _last_access

    api = _load_winspool()
    name = str(printer_name or "").strip()
    if not name:
        raise ValueError("printer name is empty")

    all_access_error = 0
    for access in (PRINTER_ALL_ACCESS, PRINTER_ACCESS_USE):
        handle = wintypes.HANDLE()
        defaults = PRINTER_DEFAULTSW()
        defaults.pDatatype = None
        defaults.pDevMode = None
        defaults.DesiredAccess = access
        if api.OpenPrinterW(name, ctypes.byref(handle), ctypes.byref(defaults)):
            _last_access = access
            return api, handle
        error = _last_error()
        if access == PRINTER_ALL_ACCESS:
            all_access_error = error
            continue
        raise OSError(error, f"OpenPrinterW failed (all_access={all_access_error})")

    raise OSError(all_access_error, "OpenPrinterW failed")


def _close_printer(api: Any, handle: wintypes.HANDLE) -> None:
    try:
        if not api.ClosePrinter(handle):
            applog.get().warning(
                "spooler.ClosePrinter failed: error=%s", _last_error()
            )
    except Exception as exc:
        applog.get().warning("spooler.ClosePrinter exception: %s", exc)


def _job_from_info(info: JOB_INFO_1W) -> dict[str, Any]:
    return {
        "job_id": int(info.JobId),
        "document": str(info.pDocument or ""),
        "status": int(info.Status),
        "total_pages": int(info.TotalPages),
        "pages_printed": int(info.PagesPrinted),
    }


def _enum_jobs(api: Any, handle: wintypes.HANDLE) -> list[dict[str, Any]]:
    needed = wintypes.DWORD(0)
    returned = wintypes.DWORD(0)
    ok = api.EnumJobsW(
        handle,
        0,
        0xFFFFFFFF,
        1,
        None,
        0,
        ctypes.byref(needed),
        ctypes.byref(returned),
    )
    if not ok:
        error = _last_error()
        if error != ERROR_INSUFFICIENT_BUFFER:
            raise OSError(error, "EnumJobsW failed while sizing buffer")
    if int(needed.value) <= 0:
        return []

    buffer = (ctypes.c_ubyte * int(needed.value))()
    returned.value = 0
    ok = api.EnumJobsW(
        handle,
        0,
        0xFFFFFFFF,
        1,
        ctypes.cast(buffer, wintypes.LPBYTE),
        int(needed.value),
        ctypes.byref(needed),
        ctypes.byref(returned),
    )
    if not ok:
        raise OSError(_last_error(), "EnumJobsW failed while reading jobs")

    count = int(returned.value)
    if count <= 0:
        return []
    structure_size = ctypes.sizeof(JOB_INFO_1W)
    count = min(count, int(needed.value) // max(1, structure_size))
    array = ctypes.cast(buffer, ctypes.POINTER(JOB_INFO_1W))
    return [_job_from_info(array[index]) for index in range(count)]


def _get_job_info(
    api: Any, handle: wintypes.HANDLE, job_id: int
) -> dict[str, Any] | None:
    needed = wintypes.DWORD(0)
    ok = api.GetJobW(
        handle,
        job_id,
        1,
        None,
        0,
        ctypes.byref(needed),
    )
    if not ok:
        error = _last_error()
        if error in _JOB_NOT_FOUND_ERRORS:
            return None
        if error != ERROR_INSUFFICIENT_BUFFER:
            raise OSError(error, "GetJobW failed while sizing buffer")

    buffer_size = max(int(needed.value), ctypes.sizeof(JOB_INFO_1W))
    buffer = (ctypes.c_ubyte * buffer_size)()
    needed.value = buffer_size
    ok = api.GetJobW(
        handle,
        job_id,
        1,
        ctypes.cast(buffer, wintypes.LPBYTE),
        buffer_size,
        ctypes.byref(needed),
    )
    if not ok:
        error = _last_error()
        if error in _JOB_NOT_FOUND_ERRORS:
            return None
        raise OSError(error, "GetJobW failed while reading job")

    info = ctypes.cast(buffer, ctypes.POINTER(JOB_INFO_1W)).contents
    return _job_from_info(info)


def _get_job_info2(
    api: Any, handle: wintypes.HANDLE, job_id: int
) -> dict[str, Any] | None:
    """Read JOB_INFO_2W so callers also get the spool size and queue position."""

    needed = wintypes.DWORD(0)
    ok = api.GetJobW(
        handle,
        job_id,
        2,
        None,
        0,
        ctypes.byref(needed),
    )
    if not ok:
        error = _last_error()
        if error in _JOB_NOT_FOUND_ERRORS:
            return None
        if error != ERROR_INSUFFICIENT_BUFFER:
            raise OSError(error, "GetJobW level 2 failed while sizing buffer")

    buffer_size = max(int(needed.value), ctypes.sizeof(JOB_INFO_2W))
    buffer = (ctypes.c_ubyte * buffer_size)()
    needed.value = buffer_size
    ok = api.GetJobW(
        handle,
        job_id,
        2,
        ctypes.cast(buffer, wintypes.LPBYTE),
        buffer_size,
        ctypes.byref(needed),
    )
    if not ok:
        error = _last_error()
        if error in _JOB_NOT_FOUND_ERRORS:
            return None
        raise OSError(error, "GetJobW level 2 failed while reading job")

    info = ctypes.cast(buffer, ctypes.POINTER(JOB_INFO_2W)).contents
    return {
        "job_id": int(info.JobId),
        "document": str(info.pDocument or ""),
        "status": int(info.Status),
        "total_pages": int(info.TotalPages),
        "pages_printed": int(info.PagesPrinted),
        "size_bytes": int(info.Size),
        "position": int(info.Position),
    }


def list_jobs(printer_name: str) -> list[dict[str, Any]]:
    """Return spooler jobs for a printer, never raising to callers."""

    global _last_list_ok
    _last_list_ok = False

    try:
        api, handle = _open_printer(printer_name)
        try:
            result = _enum_jobs(api, handle)
        finally:
            _close_printer(api, handle)
        _last_list_ok = True
        return result
    except Exception as exc:
        applog.get().warning(
            "spooler.list_jobs failed for %r: %s", printer_name, exc
        )
        return []


def get_job(printer_name: str, job_id: int) -> dict[str, Any] | None:
    """Return one spooler job, or None when it is absent or unreadable."""

    try:
        api, handle = _open_printer(printer_name)
        try:
            try:
                info = _get_job_info2(api, handle, int(job_id))
            except Exception as exc:  # noqa: BLE001
                applog.get().warning(
                    "spooler.get_job level 2 failed for %r job %s: %s",
                    printer_name,
                    job_id,
                    exc,
                )
                info = None
            if info is None:
                info = _get_job_info(api, handle, int(job_id))
            return info
        finally:
            _close_printer(api, handle)
        _last_list_ok = True
        return result
    except Exception as exc:
        applog.get().warning(
            "spooler.get_job failed for %r job %s: %s",
            printer_name,
            job_id,
            exc,
        )
        return None


def queue_position(printer_name: str, job_id: int) -> int:
    """1-based position of the job in the spooler queue; 0 when unknown."""

    try:
        jobs = list_jobs(printer_name)
    except Exception:  # noqa: BLE001
        return 0
    for index, item in enumerate(jobs):
        if int(item.get("job_id", 0) or 0) == int(job_id):
            return index + 1
    return 0


def _set_job(printer_name: str, job_id: int, command: int) -> bool:
    handle = None
    api = None
    try:
        api, handle = _open_printer(printer_name)
        ok = bool(api.SetJobW(handle, int(job_id), 0, None, command))
        if not ok:
            applog.get().warning(
                "spooler.SetJobW failed for %r job %s command %s: error=%s",
                printer_name,
                job_id,
                command,
                _last_error(),
            )
        return ok
    except Exception as exc:
        applog.get().warning(
            "spooler.SetJobW exception for %r job %s command %s: %s",
            printer_name,
            job_id,
            command,
            exc,
        )
        return False
    finally:
        if api is not None and handle is not None:
            _close_printer(api, handle)


def cancel_job(printer_name: str, job_id: int) -> bool:
    return _set_job(printer_name, job_id, JOB_CONTROL_CANCEL)


def pause_job(printer_name: str, job_id: int) -> bool:
    return _set_job(printer_name, job_id, JOB_CONTROL_PAUSE)


def resume_job(printer_name: str, job_id: int) -> bool:
    return _set_job(printer_name, job_id, JOB_CONTROL_RESUME)