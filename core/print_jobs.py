"""打印任务注册表、分段计划与后台执行。"""

from __future__ import annotations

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
from . import spooler

_TERMINAL_STATES = {"done", "failed", "cancelled"}


class PrintCancelled(Exception):
    """打印任务被用户取消。"""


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
    _spooler_job_id: int | None = field(default=None, repr=False)
    _printer_name: str = field(default="", repr=False)
    _spooler_cancel_attempted: bool = field(default=False, repr=False)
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

    def _cancel_spooler_job(self) -> None:
        with self._lock:
            job_id = self._spooler_job_id
            printer_name = self._printer_name
            if (
                job_id is None
                or not printer_name
                or self._spooler_cancel_attempted
            ):
                return
            self._spooler_cancel_attempted = True
        try:
            ok = spooler.cancel_job(printer_name, job_id)
        except Exception as exc:
            ok = False
            applog.get().warning("spooler cancel exception for job %s: %s", job_id, exc)
        if not ok:
            applog.get().warning(
                "spooler cancel failed for job %s on %r; continuing taskkill",
                job_id,
                printer_name,
            )

    def pause(self) -> bool:
        action: tuple[str, int] | None = None
        with self._lock:
            if self.paused.is_set():
                return True
            if self.state not in {"imposing", "printing"}:
                return False
            self.state_before_pause = self.state
            self.paused.set()
            self.state = "paused"
            self.phase = "已暂停"
            if self._spooler_job_id is not None and self._printer_name:
                action = (self._printer_name, self._spooler_job_id)
        if action is not None:
            try:
                ok = spooler.pause_job(*action)
            except Exception as exc:
                ok = False
                applog.get().warning("spooler pause exception: %s", exc)
            if not ok:
                applog.get().warning(
                    "spooler pause failed for job %s on %r", action[1], action[0]
                )
        return True

    def resume(self) -> bool:
        action: tuple[str, int] | None = None
        with self._lock:
            if not self.paused.is_set():
                return False
            self.paused.clear()
            self.state = self.state_before_pause or "printing"
            if self.state == "imposing":
                self.phase = "正在拼版…"
            elif self.pages_total > 0:
                self.phase = f"正在打印 {self.pages_done}/{self.pages_total} 页"
            else:
                self.phase = "正在打印…"
            self.state_before_pause = ""
            if self._spooler_job_id is not None and self._printer_name:
                action = (self._printer_name, self._spooler_job_id)
        if action is not None:
            try:
                ok = spooler.resume_job(*action)
            except Exception as exc:
                ok = False
                applog.get().warning("spooler resume exception: %s", exc)
            if not ok:
                applog.get().warning(
                    "spooler resume failed for job %s on %r", action[1], action[0]
                )
        return True

    def cancel(self) -> None:
        self.cancel_event.set()
        self._cancel_spooler_job()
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

        job.set(_printer_name=printer_name)
        sumatra = printing.find_sumatra()
        if sumatra and printer_name:
            try:
                existing_jobs = spooler.list_jobs(printer_name)
                baseline_ok = (
                    getattr(spooler, "_last_list_ok", None) is not False
                )
            except Exception as exc:
                existing_jobs = []
                baseline_ok = False
                applog.get().warning("spooler baseline failed: %s", exc)
            existing_ids = {
                int(item.get("job_id"))
                for item in existing_jobs
                if item.get("job_id") is not None
            }

            settings: list[str] = []
            if copy_count > 1:
                settings.append(f"{copy_count}x")
            settings.append("fit")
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
            job.set(cmd=subprocess.list2cmdline(args))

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
                def sumatra_failure() -> RuntimeError:
                    detail = ""
                    if proc.stderr is not None and proc.poll() is not None:
                        try:
                            detail = (proc.stderr.read() or "").strip()
                        except Exception:
                            detail = ""
                    return RuntimeError(
                        "SumatraPDF 打印失败："
                        + (detail or f"退出码 {proc.returncode}")
                    )

                spooler_job_id: int | None = None
                degraded_reason: str | None = None
                discovery_deadline = time.monotonic() + 30.0
                while spooler_job_id is None and degraded_reason is None:
                    if job.cancel_event.is_set():
                        job._cancel_spooler_job()
                        kill_process_tree(proc)
                        raise PrintCancelled()

                    if baseline_ok:
                        try:
                            current_jobs = spooler.list_jobs(printer_name)
                            if getattr(spooler, "_last_list_ok", None) is False:
                                degraded_reason = "无法读取打印队列"
                                break
                        except Exception as exc:
                            applog.get().warning("spooler discovery failed: %s", exc)
                            degraded_reason = "无法读取打印队列"
                            break
                        new_ids = [
                            int(item.get("job_id"))
                            for item in current_jobs
                            if item.get("job_id") is not None
                            and int(item.get("job_id")) not in existing_ids
                        ]
                        if new_ids:
                            spooler_job_id = min(new_ids)
                            job.set(_spooler_job_id=spooler_job_id)
                            applog.get().info(
                                "spooler job id=%s printer=%r document=%r",
                                spooler_job_id,
                                printer_name,
                                next(
                                    (
                                        item.get("document", "")
                                        for item in current_jobs
                                        if int(item.get("job_id", -1)) == spooler_job_id
                                    ),
                                    "",
                                ),
                            )
                            if job.is_paused():
                                try:
                                    paused_ok = spooler.pause_job(
                                        printer_name, spooler_job_id
                                    )
                                except Exception as exc:
                                    paused_ok = False
                                    applog.get().warning(
                                        "spooler pause exception: %s", exc
                                    )
                                if not paused_ok:
                                    applog.get().warning(
                                        "spooler pause failed for job %s on %r",
                                        spooler_job_id,
                                        printer_name,
                                    )
                            break

                    return_code = proc.poll()
                    if return_code is not None:
                        if return_code != 0:
                            raise sumatra_failure()
                        degraded_reason = "未找到打印队列作业"
                        break
                    if time.monotonic() >= discovery_deadline:
                        degraded_reason = "30 秒内未找到新作业"
                        break
                    time.sleep(0.3)

                if spooler_job_id is None:
                    reason = degraded_reason or "无法读取打印队列进度"
                    job.set(
                        state="done",
                        method="sumatrapdf",
                        percent=None,
                        phase="已发送到打印机（无法读取进度）",
                        message=(
                            f"已发送打印任务到 {printer_name}；"
                            f"{reason}，无法读取真实进度"
                        ),
                    )
                    applog.get().info(
                        "打印 → %s · duplex=%s · 通道=sumatrapdf · 降级为已发送",
                        printer_name,
                        duplex_mode,
                    )
                    if job.cmd:
                        applog.get().info("cmd: %s", str(job.cmd)[:800])
                    return

                last_pages = 0
                last_total = 0
                tracking_deadline = time.monotonic() + 20.0 * 60.0
                while True:
                    if job.cancel_event.is_set():
                        job._cancel_spooler_job()
                        kill_process_tree(proc)
                        raise PrintCancelled()

                    try:
                        info = spooler.get_job(printer_name, spooler_job_id)
                    except Exception as exc:
                        applog.get().warning("spooler tracking failed: %s", exc)
                        info = None

                    if info is None:
                        return_code = proc.poll()
                        if last_total > 0 and last_pages >= last_total:
                            job.set(
                                state="done",
                                method="sumatrapdf",
                                pages_done=last_total,
                                pages_total=last_total,
                                percent=100,
                                phase="打印完成",
                                message=f"已打印 {last_total} 页到 {printer_name}",
                            )
                            applog.get().info(
                                "打印 → %s · duplex=%s · 通道=sumatrapdf · %s 页",
                                printer_name,
                                duplex_mode,
                                last_total,
                            )
                            if job.cmd:
                                applog.get().info("cmd: %s", str(job.cmd)[:800])
                            return
                        elif return_code in (0, None):
                            job.set(
                                state="done",
                                method="sumatrapdf",
                                percent=None,
                                phase="打印完成",
                                message=f"已发送到 {printer_name}；作业已离开队列（{last_pages} 页，未获取到总页数）",
                            )
                            applog.get().info(
                                "打印 → %s · duplex=%s · 通道=sumatrapdf · 已发送",
                                printer_name,
                                duplex_mode,
                            )
                            if job.cmd:
                                applog.get().info("cmd: %s", str(job.cmd)[:800])
                            return
                        else:
                            percent = None
                            if last_total > 0:
                                percent = min(
                                    100.0,
                                    last_pages * 100.0 / max(last_total, 1),
                                )
                            job.set(
                                state="failed",
                                phase="打印失败",
                                pages_done=last_pages,
                                pages_total=last_total,
                                percent=percent,
                                message=f"已打印 {last_pages}/{last_total} 页后作业消失",
                            )
                            return

                    last_pages = int(info.get("pages_printed", 0) or 0)
                    last_total = int(info.get("total_pages", 0) or 0)
                    if last_total > 0:
                        percent = min(
                            100.0,
                            last_pages * 100.0 / max(last_total, 1),
                        )
                        progress_phase = (
                            f"正在打印 {last_pages}/{last_total} 页"
                        )
                    else:
                        percent = None
                        progress_phase = "正在打印…"
                    if job.is_paused():
                        progress_phase = "已暂停"
                    job.set(
                        pages_done=last_pages,
                        pages_total=last_total,
                        percent=percent,
                        phase=progress_phase,
                    )

                    if time.monotonic() >= tracking_deadline:
                        kill_process_tree(proc)
                        job.set(
                            state="failed",
                            phase="打印超时",
                            message="打印超时，已停止等待",
                            percent=percent,
                        )
                        return
                    time.sleep(0.3)
            finally:
                job.set(process=None)
                if proc.stderr is not None:
                    try:
                        proc.stderr.close()
                    except Exception:
                        pass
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
            message = "已在打印队列中撤单；已被打印机物理吐出的页无法收回"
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
