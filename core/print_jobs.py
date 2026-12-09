"""打印任务注册表、分段计划与后台执行。"""

from __future__ import annotations

import math
import os
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pymupdf

from . import applog
from . import impose as impose_core
from . import printing

MAX_PRINT_CHUNKS = 20
_TERMINAL_STATES = {"done", "failed", "cancelled"}


class PrintCancelled(Exception):
    """打印任务被用户取消。"""


def plan_chunks(
    pages: int,
    duplex: str = "simplex",
    max_chunks: int = MAX_PRINT_CHUNKS,
) -> list[tuple[int, int]]:
    """把成品页切成连续区间，双面时保证除末段外每段页数为偶数。"""

    if pages <= 0:
        return []
    limit = max(1, int(max_chunks))
    size = math.ceil(pages / limit)
    if str(duplex or "").strip().lower() in {"long", "short"} and size % 2:
        size += 1

    chunks: list[tuple[int, int]] = []
    first = 1
    while first <= pages:
        last = min(pages, first + size - 1)
        chunks.append((first, last))
        first = last + 1
    return chunks


def kill_process_tree(proc: Any) -> None:
    """结束打印进程及其子进程；失败时回退到 proc.kill()。"""

    if proc is None:
        return
    try:
        if os.name == "nt":
            completed = subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                **printing.hidden_kwargs(),
            )
            if completed.returncode == 0:
                return
        else:
            proc.kill()
            return
    except Exception:
        pass

    try:
        proc.kill()
    except Exception:
        pass


@dataclass
class PrintJob:
    job_id: str
    state: str = "imposing"
    phase: str = "正在拼版…"
    pages_total: int = 0
    pages_done: int = 0
    percent: float | None = 0
    sheets: int = 0
    paper_sheets: int = 0
    method: str | None = None
    cmd: str | None = None
    message: str = ""
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)
    paused: threading.Event = field(default_factory=threading.Event, repr=False)
    state_before_pause: str = field(default="", repr=False)
    process: Any = field(default=None, repr=False)
    _lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)

    def set(self, **fields: Any) -> None:
        with self._lock:
            for key, value in fields.items():
                if not hasattr(self, key):
                    raise AttributeError(key)
                setattr(self, key, value)

    def impose_progress(self, done: int, total: int) -> None:
        percent = (float(done) / float(total) * 100.0) if total else 0.0
        self.set(
            percent=percent,
            phase=f"正在拼版 {done}/{total} 张纸",
        )

    def print_progress(self, done: int, total: int) -> None:
        percent = (float(done) / float(total) * 100.0) if total else 0.0
        self.set(
            pages_done=done,
            pages_total=total,
            percent=percent,
            phase=f"正在打印 {done}/{total} 页",
        )

    def raise_if_cancelled(self) -> None:
        if self.cancel_event.is_set():
            raise PrintCancelled()

    def is_paused(self) -> bool:
        return self.paused.is_set()

    def wait_if_paused(self) -> None:
        while True:
            if self.cancel_event.is_set():
                raise PrintCancelled()
            if not self.paused.is_set():
                return
            time.sleep(0.12)

    def pause(self) -> bool:
        with self._lock:
            if self.paused.is_set():
                return True
            if self.state not in {"imposing", "printing"}:
                return False
            self.state_before_pause = self.state
            self.paused.set()
            self.state = "paused"
            self.phase = "已暂停（当前这一段会送完）"
            return True

    def resume(self) -> bool:
        with self._lock:
            if not self.paused.is_set():
                return False
            self.paused.clear()
            self.state = self.state_before_pause or "printing"
            if self.state == "imposing":
                self.phase = "正在拼版…"
            elif self.pages_total:
                self.phase = f"正在打印 {self.pages_done}/{self.pages_total} 页"
            else:
                self.phase = "正在发送打印任务…"
            self.state_before_pause = ""
            return True

    def cancel(self) -> None:
        self.cancel_event.set()
        with self._lock:
            proc = self.process
        if proc is not None and proc.poll() is None:
            kill_process_tree(proc)

    def to_dict(self) -> dict[str, Any]:
        with self._lock:
            return {
                "job_id": self.job_id,
                "state": self.state,
                "phase": self.phase,
                "pages_total": self.pages_total,
                "pages_done": self.pages_done,
                "percent": self.percent,
                "sheets": self.sheets,
                "paper_sheets": self.paper_sheets,
                "method": self.method,
                "cmd": self.cmd,
                "message": self.message,
                "started_at": self.started_at,
                "finished_at": self.finished_at,
                "ok": self.state == "done",
                "paused": self.state == "paused",
                "can_pause": self.state in {"imposing", "printing", "paused"},
            }


_JOBS: dict[str, PrintJob] = {}
_JOBS_LOCK = threading.RLock()


def create_job(job_id: str) -> PrintJob:
    job = PrintJob(str(job_id))
    with _JOBS_LOCK:
        _JOBS[job.job_id] = job
    return job


def get_job(job_id: str) -> PrintJob | None:
    with _JOBS_LOCK:
        return _JOBS.get(str(job_id))


def snapshot(job_id: str) -> dict[str, Any] | None:
    job = get_job(job_id)
    return job.to_dict() if job else None


def purge_old() -> None:
    """清理超过 10 分钟或数量超过 20 个的旧任务。"""

    now = time.time()
    with _JOBS_LOCK:
        expired = [
            job_id
            for job_id, job in _JOBS.items()
            if now - float(job.finished_at or job.started_at) > 600.0
        ]
        for job_id in expired:
            _JOBS.pop(job_id, None)

        overflow = len(_JOBS) - 20
        if overflow > 0:
            ordered = sorted(_JOBS.values(), key=lambda job: job.started_at)
            for job in ordered[:overflow]:
                _JOBS.pop(job.job_id, None)


def _remove_partial(path: str) -> None:
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        pass


def run_job(
    job: PrintJob,
    items: list[dict[str, Any]],
    options: dict[str, Any],
    out_path: str,
    printer: str,
    copies: Any,
    duplex: str,
) -> None:
    """在后台线程执行拼版与打印。"""

    stage = "imposing"
    printer_name = str(printer or "").strip()
    try:
        job.set(state="imposing", phase="正在拼版…")
        result = impose_core.impose(
            items,
            options,
            out_path,
            on_progress=job.impose_progress,
            check_cancel=job.raise_if_cancelled,
            check_pause=job.wait_if_paused,
        )
        applog.get().info(
            "拼版 %s 份 → %s 页 / %s 张纸 · 用时 %sms",
            len(items), result.get("source_pages", 0), result.get("paper_sheets", 0),
            round((time.time() - job.started_at) * 1000),
        )
        job.set(
            sheets=int(result.get("sheets", 0) or 0),
            paper_sheets=int(result.get("paper_sheets", 0) or 0),
        )

        doc = pymupdf.open(out_path)
        try:
            pages = int(doc.page_count)
        finally:
            doc.close()
        if pages <= 0:
            raise ValueError("拼版结果没有页面")

        try:
            copy_count = max(1, min(99, int(copies)))
        except (TypeError, ValueError):
            copy_count = 1
        duplex_mode = str(duplex or "simplex").strip().lower()
        if duplex_mode not in {"simplex", "long", "short"}:
            duplex_mode = "simplex"

        pages_total = pages * copy_count
        stage = "printing"
        job.set(
            pages_total=pages_total,
            pages_done=0,
            state="printing",
            phase=f"正在打印 0/{pages_total} 页",
            percent=0,
        )

        sumatra = printing.find_sumatra()
        if sumatra and printer_name:
            chunks = plan_chunks(pages, duplex_mode)
            commands: list[str] = []
            for copy_index in range(copy_count):
                job.wait_if_paused()
                for first, last in chunks:
                    job.wait_if_paused()
                    job.raise_if_cancelled()
                    settings = [f"{first}-{last}", "fit"]
                    if duplex_mode == "long":
                        settings.append("duplexlong")
                    elif duplex_mode == "short":
                        settings.append("duplexshort")
                    args = [
                        sumatra,
                        "-print-to",
                        printer_name,
                        "-print-settings",
                        ",".join(settings),
                        "-silent",
                        out_path,
                    ]
                    commands.append(subprocess.list2cmdline(args))
                    job.set(cmd="\n".join(commands))
                    proc = subprocess.Popen(
                        args,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.PIPE,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        **printing.hidden_kwargs(),
                    )
                    job.set(process=proc)
                    try:
                        while proc.poll() is None:
                            if job.cancel_event.is_set():
                                kill_process_tree(proc)
                                raise PrintCancelled()
                            time.sleep(0.15)
                        job.raise_if_cancelled()
                        detail = ""
                        if proc.stderr is not None:
                            detail = (proc.stderr.read() or "").strip()
                        if proc.returncode != 0:
                            raise RuntimeError(
                                "SumatraPDF 打印失败："
                                + (detail or f"退出码 {proc.returncode}")
                            )
                    finally:
                        job.set(process=None)
                        if proc.stderr is not None:
                            try:
                                proc.stderr.close()
                            except Exception:
                                pass

                    pages_done = copy_index * pages + last
                    job.print_progress(pages_done, pages_total)

            job.set(
                state="done",
                method="sumatrapdf",
                percent=100,
                pages_done=pages_total,
                phase="打印完成",
                message=f"已发送 {pages_total} 页到 {printer_name}",
            )
            applog.get().info(
                "打印 → %s · duplex=%s · 通道=%s · %s 页",
                printer_name or "未选择", duplex_mode, job.method, job.pages_total,
            )
            if job.cmd:
                applog.get().info("cmd: %s", str(job.cmd)[:800])
            return

        job.wait_if_paused()
        job.raise_if_cancelled()
        result = printing.print_pdf(
            out_path,
            printer_name,
            copies=copy_count,
            duplex=duplex_mode,
        )
        job.raise_if_cancelled()
        if result.get("ok"):
            job.set(
                state="done",
                method=result.get("method"),
                cmd=result.get("cmd"),
                message=result.get("message") or "打印任务已发送",
                percent=None,
                phase="打印完成",
            )
            applog.get().info(
                "打印 → %s · duplex=%s · 通道=%s · %s 页",
                printer_name or "未选择", duplex_mode, result.get("method"), job.pages_total,
            )
            cmd = result.get("cmd")
            if cmd:
                applog.get().info("cmd: %s", str(cmd)[:800])
        else:
            job.set(
                state="failed",
                method=result.get("method"),
                cmd=result.get("cmd"),
                message=result.get("message") or "打印失败",
                percent=None,
                phase="打印失败",
            )
    except PrintCancelled:
        if stage == "imposing":
            message = "已取消拼版"
            _remove_partial(out_path)
        else:
            message = "已取消；已送进打印队列的页可能仍会打印"
        applog.get().info("打印任务已取消：%s", message)
        job.set(
            state="cancelled",
            phase="已取消",
            message=message,
        )
    except Exception as exc:
        applog.get().error("[ERROR] 打印失败：%s", str(exc)[:800])
        job.set(
            state="failed",
            phase="打印失败",
            message=str(exc),
        )
    finally:
        job.set(finished_at=time.time(), process=None)
        purge_old()
