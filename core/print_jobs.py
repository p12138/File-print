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
from . import print_resume
from . import printing
from . import rasterize
from . import spooler

_TERMINAL_STATES = {"done", "failed", "cancelled"}
_ATTENTION_DEBOUNCE = 3
_STALL_TIMEOUT = 0.0
_ABSOLUTE_TIMEOUT = 0.0
_WAITING_NOTICE_AFTER = 3.0 * 60.0
# Windows spooler 的 Position 在部分驱动上会返回异常大值（真机实测 8216），
# 超过上限就不当作真实排队位次，避免出现"前面还有 8215 个作业"。
_QUEUE_POSITION_LIMIT = 20
_ATTENTION_BITS = (
    (spooler.JOB_STATUS_ERROR, "\u5361\u7eb8"),
    (spooler.JOB_STATUS_PAPEROUT, "\u7f3a\u7eb8"),
    (spooler.JOB_STATUS_OFFLINE, "\u6253\u5370\u673a\u79bb\u7ebf"),
    (spooler.JOB_STATUS_BLOCKED_DEVQ, "\u8bbe\u5907\u963b\u585e"),
)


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
    source_pages: int = 0
    method: str | None = None
    cmd: str | None = None
    message: str = ""
    out_path: str = ""
    printer_name: str = ""
    duplex_mode: str = "simplex"
    copy_count: int = 1
    quality: str = "high"
    fit: bool = True
    color: bool = True
    attention_reason: str = ""
    attention_page: int = 0
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)
    paused: threading.Event = field(default_factory=threading.Event, repr=False)
    state_before_pause: str = field(default="", repr=False)
    process: Any = field(default=None, repr=False)
    _spooler_job_id: int | None = field(default=None, repr=False)
    _printer_name: str = field(default="", repr=False)
    _spooler_cancel_attempted: bool = field(default=False, repr=False)
    _reprint_handoff: bool = field(default=False, repr=False)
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

    def _print_phase(self, done: int, total: int, suffix: str = "") -> str:
        """打印进度文案：按拼版张数显示，并标注原稿页数、拼版页数与双面用纸张数。"""
        label = f"正在打印 第 {done}/{total} 张"
        if self.source_pages > 0:
            label += f"（原稿 {self.source_pages} 页"
            if self.sheets > 0:
                label += f" · 拼版 {self.sheets} 页"
                if self.duplex_mode in {"long", "short"}:
                    copies = max(1, int(self.copy_count or 1))
                    duplex_sheets = ((int(self.sheets) + 1) // 2) * copies
                    label += f" · 双面用纸 {duplex_sheets} 张"
            label += "）"
        elif self.sheets > 0:
            label += f"（拼版 {self.sheets} 页"
            if self.duplex_mode in {"long", "short"}:
                copies = max(1, int(self.copy_count or 1))
                duplex_sheets = ((int(self.sheets) + 1) // 2) * copies
                label += f" · 双面用纸 {duplex_sheets} 张"
            label += "）"
        return label + suffix

    def _page_breakdown(self, pages: int) -> str:
        """把页数（面数）转成「拼版 P 页 · 双面用纸 S 张」；单面只给「拼版 P 页」。"""
        count = int(pages or 0)
        if count <= 0:
            return ""
        if self.duplex_mode in {"long", "short"}:
            return f"拼版 {count} 页 · 双面用纸 {(count + 1) // 2} 张"
        return f"拼版 {count} 页"

    def print_progress(self, done: int, total: int) -> None:
        percent = (float(done) / float(total) * 100.0) if total else 0.0
        self.set(
            pages_done=done,
            pages_total=total,
            percent=percent,
            phase=self._print_phase(done, total),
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

    def _cancel_spooler_job(self, force: bool = False) -> None:
        with self._lock:
            job_id = self._spooler_job_id
            printer_name = self._printer_name
            if (
                job_id is None
                or not printer_name
                or (self._spooler_cancel_attempted and not force)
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

    def is_reprint_handoff(self) -> bool:
        with self._lock:
            return self._reprint_handoff

    def cancel_for_reprint(self) -> None:
        with self._lock:
            self._reprint_handoff = True
            self.cancel_event.set()
            self.state = "cancelled"
            self.phase = "\u5df2\u64a4\u5355\uff08\u8f6c\u4e3a\u8865\u6253\uff09"
            self.message = "\u65e7\u4f5c\u4e1a\u5df2\u64a4\u5355\uff0c\u6b63\u5728\u51c6\u5907\u8865\u6253"
            proc = self.process
        self._cancel_spooler_job(force=True)
        if proc is not None and proc.poll() is None:
            kill_process_tree(proc)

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
                self.phase = self._print_phase(self.pages_done, self.pages_total)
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
                "source_pages": self.source_pages,
                "method": self.method,
                "cmd": self.cmd,
                "message": self.message,
                "attention_reason": self.attention_reason,
                "attention_page": self.attention_page,
                "printer_name": self.printer_name,
                "duplex_mode": self.duplex_mode,
                "copy_count": self.copy_count,
                "quality": self.quality,
                "fit": self.fit,
                "color": self.color,
                "started_at": self.started_at,
                "finished_at": self.finished_at,
                "ok": self.state == "done",
                "paused": self.state == "paused",
                "can_pause": self.state in {"imposing", "printing", "paused"},
                "can_reprint": (
                    self.state in {"attention", "failed", "cancelled"}
                    and int(self.pages_total or 0) > 0
                ),
                "resume_page": min(
                    max(
                        1,
                        int(self.attention_page)
                        if self.attention_page
                        else int(self.pages_done) + 1,
                    ),
                    max(1, int(self.pages_total or 1)),
                ),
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
    """只清理已结束超过 10 分钟的任务；进行中（含卡纸等待）的一律保留。

    数量上限同样只统计已结束的任务，避免"卡纸等太久、记录被清掉、补打入口消失"。
    """

    now = time.time()
    with _JOBS_LOCK:
        expired = [
            job_id
            for job_id, job in _JOBS.items()
            if job.finished_at is not None and now - float(job.finished_at) > 600.0
        ]
        for job_id in expired:
            _JOBS.pop(job_id, None)

        finished = [job for job in _JOBS.values() if job.finished_at is not None]
        overflow = len(finished) - 20
        if overflow > 0:
            ordered = sorted(finished, key=lambda job: float(job.finished_at))
            for job in ordered[:overflow]:
                _JOBS.pop(job.job_id, None)


def _remove_partial(path: str) -> None:
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        pass


def _item_names(items: list[dict[str, Any]], limit: int = 20) -> str:
    """把导入文件清单压成一行日志文本，过长时截断并标注总数。"""
    names = [str(item.get("name", "") or "未命名") for item in items]
    total = len(names)
    if not total:
        return "0 份"
    shown = names[:limit]
    line = "、".join(f"{index}.{name}" for index, name in enumerate(shown, 1))
    if total > limit:
        line += f" …等共 {total} 份"
    return line


def _log_task_start(
    job: PrintJob,
    items: list[dict[str, Any]],
    printer_name: str,
    duplex_mode: str,
    copy_count: int,
    direct: bool,
) -> None:
    """打印任务开始：记录本次导入的文件清单与打印参数。"""

    applog.get().info(
        "任务 %s 开始 · 导入 %s 份文件 [%s] · 打印机=%s · 双面=%s · 份数=%s%s",
        job.job_id[:8],
        len(items),
        _item_names(items),
        printer_name or "未选择",
        duplex_mode,
        copy_count,
        "（续打补单）" if direct else "",
    )


def _log_task_result(job: PrintJob, items: list[dict[str, Any]]) -> None:
    """打印任务结束：按最终状态记录已打印 / 未打印的文件清单。"""

    elapsed = round(time.time() - float(job.started_at or time.time()), 1)
    progress = f"{job.pages_done}/{job.pages_total} 张"
    if job.state == "done":
        applog.get().info(
            "任务 %s 打印完成 · 已打印 %s 份文件 [%s] · %s · 进度 %s · 用时 %ss",
            job.job_id[:8],
            len(items),
            _item_names(items),
            job._page_breakdown(job.pages_total) or f"共 {job.pages_total} 张",
            progress,
            elapsed,
        )
    else:
        reason = str(job.message or job.attention_reason or "无").replace("\n", " ")[:200]
        applog.get().warning(
            "任务 %s 未打印（状态=%s）· 未打印 %s 份文件 [%s] · 已打进度 %s · 原因=%s · 用时 %ss",
            job.job_id[:8],
            job.state,
            len(items),
            _item_names(items),
            progress,
            reason,
            elapsed,
        )


def run_job(
    job: PrintJob,
    items: list[dict[str, Any]],
    options: dict[str, Any],
    out_path: str,
    printer: str,
    copies: Any,
    duplex: str,
    direct: bool = False,
    phase_prefix: str = "",
    quality: str = "high",
    fit: bool = True,
    color: bool = True,
    page_by_page: bool = False,
) -> None:
    """在后台线程执行拼版与打印。"""

    stage = "imposing"
    quality_temp_path: str | None = None
    printer_name = str(printer or "").strip()
    try:
        try:
            copy_count = max(1, min(99, int(copies)))
        except (TypeError, ValueError):
            copy_count = 1
        duplex_mode = str(duplex or "simplex").strip().lower()
        if duplex_mode not in {"simplex", "long", "short"}:
            duplex_mode = "simplex"
        if impose_core.is_booklet(options):
            duplex_mode = printing.effective_duplex(duplex_mode, True)
        quality_mode = str(quality or "high").strip().lower()
        if quality_mode not in rasterize.QUALITY_DPI:
            quality_mode = "high"
        fit_mode = bool(fit)
        color_mode = bool(color)

        def phase(text: str) -> str:
            return f"{phase_prefix}{text}" if phase_prefix else text

        def quality_progress(done: int, total: int) -> None:
            job.wait_if_paused()
            job.raise_if_cancelled()
            percent = (float(done) / float(total) * 100.0) if total else 0.0
            job.set(
                pages_done=done,
                pages_total=total,
                percent=percent,
                phase=phase(
                    f"\u6b63\u5728\u8c03\u6574\u6253\u5370\u8d28\u91cf {done}/{total} \u9875"
                ),
            )

        job.set(
            out_path=str(out_path),
            printer_name=printer_name,
            duplex_mode=duplex_mode,
            copy_count=copy_count,
            quality=quality_mode,
            fit=fit_mode,
            color=color_mode,
        )
        _log_task_start(job, items, printer_name, duplex_mode, copy_count, direct)
        if direct:
            stage = "printing"
            job.set(
                state="printing",
                phase=phase("\u6b63\u5728\u51c6\u5907\u8865\u6253\u2026"),
                percent=0,
            )
        else:
            job.set(
                state="imposing",
                phase=phase(f"\u6b63\u5728\u62fc\u7248 {len(items)} \u4efd\u6587\u4ef6\u2026"),
            )
            result = impose_core.impose(
                items,
                options,
                out_path,
                on_progress=job.impose_progress,
                check_cancel=job.raise_if_cancelled,
                check_pause=job.wait_if_paused,
            )
            applog.get().info(
                "\u62fc\u7248 %s \u4efd \u2192 %s \u9875 / %s \u5f20\u7eb8 \u00b7 \u7528\u65f6 %sms",
                len(items), result.get("source_pages", 0), result.get("paper_sheets", 0),
                round((time.time() - job.started_at) * 1000),
            )
            job.set(
                sheets=int(result.get("sheets", 0) or 0),
                paper_sheets=int(result.get("paper_sheets", 0) or 0),
                source_pages=int(result.get("source_pages", 0) or 0),
            )

        print_path = str(out_path)
        if quality_mode != "high":
            stage = "quality"
            dpi = rasterize.QUALITY_DPI[quality_mode]
            quality_temp_path = str(
                Path(out_path).with_name(
                    f"{job.job_id}_quality_{quality_mode}_{dpi}.pdf"
                )
            )
            job.set(
                state="printing",
                pages_done=0,
                percent=0,
                phase=phase("\u6b63\u5728\u8c03\u6574\u6253\u5370\u8d28\u91cf\u2026"),
            )
            print_path = rasterize.rasterize_pdf(
                str(out_path),
                quality_temp_path,
                dpi,
                on_progress=quality_progress,
                check_cancel=job.raise_if_cancelled,
            )
            job.wait_if_paused()
            job.raise_if_cancelled()

        doc = pymupdf.open(print_path)
        try:
            pages = int(doc.page_count)
        finally:
            doc.close()
        if pages <= 0:
            raise ValueError("\u62fc\u7248\u7ed3\u679c\u6ca1\u6709\u9875\u9762")

        pages_total = pages * copy_count
        stage = "printing"
        job.set(
            pages_total=pages_total,
            pages_done=0,
            state="printing",
            phase=phase(job._print_phase(0, pages_total)),
            percent=0,
        )

        job.set(_printer_name=printer_name)
        sumatra = printing.find_sumatra()
        if page_by_page and sumatra and printer_name:
            _run_page_by_page(job, print_path, pages, copy_count, printer_name, duplex_mode, fit_mode, color_mode, sumatra, phase)
            return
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

            args = printing._sumatra_args(
                sumatra,
                Path(print_path),
                printer_name,
                copy_count,
                duplex_mode,
                fit_mode,
                color_mode,
            )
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
                        "SumatraPDF \u6253\u5370\u5931\u8d25\uff1a"
                        + (detail or f"\u9000\u51fa\u7801 {proc.returncode}")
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
                                degraded_reason = "\u65e0\u6cd5\u8bfb\u53d6\u6253\u5370\u961f\u5217"
                                break
                        except Exception as exc:
                            applog.get().warning("spooler discovery failed: %s", exc)
                            degraded_reason = "\u65e0\u6cd5\u8bfb\u53d6\u6253\u5370\u961f\u5217"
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
                        degraded_reason = "\u672a\u627e\u5230\u6253\u5370\u961f\u5217\u4f5c\u4e1a"
                        break
                    if time.monotonic() >= discovery_deadline:
                        degraded_reason = "30 \u79d2\u5185\u672a\u627e\u5230\u65b0\u4f5c\u4e1a"
                        break
                    time.sleep(0.3)

                if spooler_job_id is None:
                    reason = degraded_reason or "\u65e0\u6cd5\u8bfb\u53d6\u6253\u5370\u961f\u5217\u8fdb\u5ea6"
                    job.set(
                        state="done",
                        method="sumatrapdf",
                        percent=None,
                        phase=phase("\u5df2\u53d1\u9001\u5230\u6253\u5370\u673a\uff08\u65e0\u6cd5\u8bfb\u53d6\u8fdb\u5ea6\uff09"),
                        message=(
                            f"\u5df2\u53d1\u9001\u6253\u5370\u4efb\u52a1\u5230 {printer_name}\uff1b"
                            f"{reason}\uff0c\u65e0\u6cd5\u8bfb\u53d6\u771f\u5b9e\u8fdb\u5ea6"
                        ),
                    )
                    applog.get().info(
                        "\u6253\u5370 \u2192 %s \u00b7 duplex=%s \u00b7 \u901a\u9053=sumatrapdf \u00b7 \u964d\u7ea7\u4e3a\u5df2\u53d1\u9001",
                        printer_name,
                        duplex_mode,
                    )
                    if job.cmd:
                        applog.get().info("cmd: %s", str(job.cmd)[:800])
                    return

                last_pages = 0
                queue_position = 0
                queue_checked_at = 0.0
                stable_size = 0
                last_total = pages_total
                stable_total = pages_total
                attention_candidate = ""
                attention_count = 0
                absolute_deadline = time.monotonic() + _ABSOLUTE_TIMEOUT
                last_progress_time = time.monotonic()
                last_progress_key: tuple[int, int, int] | None = None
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
                                phase=phase("\u6253\u5370\u5b8c\u6210"),
                                message=f"\u5df2\u6253\u5370 {last_total} \u9875\u5230 {printer_name}",
                            )
                            applog.get().info(
                                "\u6253\u5370 \u2192 %s \u00b7 duplex=%s \u00b7 \u901a\u9053=sumatrapdf \u00b7 %s \u9875",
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
                                phase=phase("\u6253\u5370\u5b8c\u6210"),
                                message=f"\u5df2\u53d1\u9001\u5230 {printer_name}\uff1b\u4f5c\u4e1a\u5df2\u79bb\u5f00\u961f\u5217\uff08{last_pages} \u9875\uff0c\u672a\u83b7\u53d6\u5230\u603b\u9875\u6570\uff09",
                            )
                            applog.get().info(
                                "\u6253\u5370 \u2192 %s \u00b7 duplex=%s \u00b7 \u901a\u9053=sumatrapdf \u00b7 \u5df2\u53d1\u9001",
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
                                phase=phase("\u6253\u5370\u5931\u8d25"),
                                pages_done=last_pages,
                                pages_total=last_total,
                                percent=percent,
                                message=f"已打印 {last_pages}/{last_total} 张后作业消失",
                            )
                            return

                    observed_pages = int(info.get("pages_printed", 0) or 0)
                    observed_total = int(info.get("total_pages", 0) or 0)
                    observed_size = int(info.get("size_bytes", 0) or 0)
                    observed_position = int(info.get("position", 0) or 0)
                    last_pages = max(last_pages, observed_pages)
                    if observed_total > 0:
                        stable_total = max(stable_total, observed_total)
                    last_total = stable_total
                    stable_size = max(stable_size, observed_size)
                    status = int(info.get("status", 0) or 0)
                    progress_key = (last_pages, stable_total, status, stable_size)
                    if progress_key != last_progress_key:
                        last_progress_key = progress_key
                        last_progress_time = time.monotonic()
                    if job.is_paused():
                        last_progress_time = time.monotonic()

                    # Position 字段在部分驱动上不可靠，改用队列里的真实排序算位次。
                    if last_pages <= 0 and time.monotonic() - queue_checked_at >= 3.0:
                        queue_position = spooler.queue_position(
                            printer_name, spooler_job_id
                        )
                        queue_checked_at = time.monotonic()
                    if last_pages > 0 and last_total > 0:
                        percent = min(
                            100.0,
                            last_pages * 100.0 / max(last_total, 1),
                        )
                        progress_phase = job._print_phase(last_pages, last_total)
                    elif 1 < queue_position <= _QUEUE_POSITION_LIMIT:
                        percent = None
                        progress_phase = f"排队中（前面还有 {queue_position - 1} 个作业）"
                    elif status & spooler.JOB_STATUS_PRINTING:
                        percent = None
                        breakdown = job._page_breakdown(last_total) or f"共 {last_total} 张"
                        progress_phase = (
                            f"正在打印（{breakdown}"
                            + (f"，原稿 {job.source_pages} 页" if job.source_pages else "")
                            + "）"
                        )
                    elif last_total > 0:
                        percent = None
                        size_text = f" · 已发送 {stable_size / 1048576:.1f} MB" if stable_size > 0 else ""
                        breakdown = job._page_breakdown(last_total) or f"共 {last_total} 张"
                        progress_phase = (
                            f"后台处理中（{breakdown}{size_text}"
                            + (f"，原稿 {job.source_pages} 页" if job.source_pages else "")
                            + "）"
                        )
                    else:
                        percent = None
                        progress_phase = "正在打印…"
                    if job.is_paused():
                        progress_phase = "\u5df2\u6682\u505c"
                    else:
                        waiting_for = time.monotonic() - last_progress_time
                        if last_pages > 0 and waiting_for >= _WAITING_NOTICE_AFTER:
                            waiting_minutes = max(3, int(waiting_for // 60.0))
                            progress_phase = (
                                f"{progress_phase} \u00b7 \u5df2 {waiting_minutes} "
                                "\u5206\u949f\u65e0\u53d8\u5316"
                            )
                    job.set(
                        pages_done=last_pages,
                        pages_total=last_total,
                        percent=percent,
                    )
                    print_resume.record(job, print_path, last_pages, last_total)

                    active_reason = next(
                        (
                            reason
                            for bit, reason in _ATTENTION_BITS
                            if status & bit
                        ),
                        "",
                    )
                    if active_reason:
                        if active_reason == attention_candidate:
                            attention_count += 1
                        else:
                            attention_candidate = active_reason
                            attention_count = 1
                        if attention_count >= _ATTENTION_DEBOUNCE:
                            page = min(
                                max(1, last_pages + 1),
                                max(1, stable_total),
                            )
                            already_matching = (
                                job.state == "attention"
                                and job.attention_reason == active_reason
                            )
                            if not already_matching:
                                job.set(
                                    state="attention",
                                    attention_reason=active_reason,
                                    attention_page=page,
                                    phase=phase(
                                        f"\u6253\u5370\u5f02\u5e38\uff1a{active_reason}"
                                        f"\uff08\u5361\u5728\u7b2c {page} \u9875\uff09"
                                    ),
                                )
                    else:
                        attention_candidate = ""
                        attention_count = 0
                        if job.state == "attention":
                            job.set(
                                state="printing",
                                attention_reason="",
                                attention_page=0,
                                phase=phase(progress_phase),
                            )
                        else:
                            job.set(phase=phase(progress_phase))

                    now = time.monotonic()
                    if _ABSOLUTE_TIMEOUT > 0 and now >= absolute_deadline:
                        kill_process_tree(proc)
                        job.set(
                            state="failed",
                            phase=phase("\u6253\u5370\u8d85\u65f6"),
                            message=(
                                "\u6253\u5370\u8d85\u8fc7 2 \u5c0f\u65f6\u7edd\u5bf9\u4e0a\u9650"
                            ),
                            percent=percent,
                        )
                        return
                    if (
                        _STALL_TIMEOUT > 0
                        and not job.is_paused()
                        and now - last_progress_time >= _STALL_TIMEOUT
                    ):
                        kill_process_tree(proc)
                        job.set(
                            state="failed",
                            phase=phase("\u6253\u5370\u505c\u6ede"),
                            message=(
                                "\u6253\u5370\u8fde\u7eed 5 \u5206\u949f\u6ca1\u6709\u4efb\u4f55\u8fdb\u5c55\uff0c"
                                "\u6162\u901f\u9ad8\u8d28\u91cf\u6253\u5370\u4e0d\u4f1a\u88ab\u8bef\u5224"
                            ),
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
            print_path,
            printer_name,
            copies=copy_count,
            duplex=duplex_mode,
            fit=fit_mode,
            color=color_mode,
        )
        job.raise_if_cancelled()
        if result.get("ok"):
            job.set(
                state="done",
                method=result.get("method"),
                cmd=result.get("cmd"),
                message=result.get("message") or "\u6253\u5370\u4efb\u52a1\u5df2\u53d1\u9001",
                percent=None,
                phase=phase("\u6253\u5370\u5b8c\u6210"),
            )
            applog.get().info(
                "\u6253\u5370 \u2192 %s \u00b7 duplex=%s \u00b7 \u901a\u9053=%s \u00b7 %s \u9875",
                printer_name or "\u672a\u9009\u62e9", duplex_mode, result.get("method"), job.pages_total,
            )
            cmd = result.get("cmd")
            if cmd:
                applog.get().info("cmd: %s", str(cmd)[:800])
        else:
            job.set(
                state="failed",
                method=result.get("method"),
                cmd=result.get("cmd"),
                message=result.get("message") or "\u6253\u5370\u5931\u8d25",
                percent=None,
                phase=phase("\u6253\u5370\u5931\u8d25"),
            )
    except PrintCancelled:
        print_resume.clear()
        if job.is_reprint_handoff():
            return
        if stage == "imposing":
            message = "\u5df2\u53d6\u6d88\u62fc\u7248"
            _remove_partial(out_path)
        elif stage == "quality":
            message = "\u5df2\u53d6\u6d88\u6253\u5370\u8d28\u91cf\u8c03\u6574"
        else:
            message = "\u5df2\u5728\u6253\u5370\u961f\u5217\u4e2d\u64a4\u5355\uff1b\u5df2\u88ab\u6253\u5370\u673a\u7269\u7406\u5410\u51fa\u7684\u9875\u65e0\u6cd5\u6536\u56de"
        applog.get().info("\u6253\u5370\u4efb\u52a1\u5df2\u53d6\u6d88\uff1a%s", message)
        job.set(
            state="cancelled",
            phase="\u5df2\u53d6\u6d88",
            message=message,
        )
    except Exception as exc:
        if job.is_reprint_handoff():
            return
        applog.get().error("[ERROR] \u6253\u5370\u5931\u8d25\uff1a%s", str(exc)[:800])
        job.set(
            state="failed",
            phase="\u6253\u5370\u5931\u8d25",
            message=str(exc),
        )
    finally:
        if quality_temp_path is not None:
            try:
                Path(quality_temp_path).unlink(missing_ok=True)
            except OSError:
                pass
        if job.state == "done":
            print_resume.clear()
        _log_task_result(job, items)
        job.set(finished_at=time.time(), process=None)
        purge_old()


def _run_page_by_page(
    job: PrintJob,
    print_path: str,
    pages: int,
    copy_count: int,
    printer_name: str,
    duplex_mode: str,
    fit_mode: bool,
    color_mode: bool,
    sumatra: str,
    phase,
) -> None:
    """逐页提交：拆成品 PDF 成单页，逐页送印并等每页真正完成，软件计数进度。

    仅在 page_by_page 开关打开、且有 SumatraPDF 与打印机名时由 run_job 调用。
    默认模式完全不走这里。异常沿用 run_job 的 except/finally，不在此吞掉。
    """
    temp_files: list[str] = []
    try:
        # 拆成品 PDF 成临时文件。双面时把正反两面合成一个任务（一张纸两面）送印，
        # 否则逐页单独送印会被打印机当成单面，每页占一张纸、纸张翻倍。
        base = Path(print_path)
        per_job = 2 if duplex_mode in {"long", "short"} else 1
        with pymupdf.open(print_path) as src:
            for start in range(0, src.page_count, per_job):
                one = pymupdf.open()
                try:
                    end = min(start + per_job - 1, src.page_count - 1)
                    one.insert_pdf(src, from_page=start, to_page=end)
                    part = str(
                        base.with_name(
                            f"{job.job_id}_pp_{start // per_job + 1:04d}.pdf"
                        )
                    )
                    one.save(part)
                    temp_files.append(part)
                finally:
                    one.close()

        sheets_total = (pages + per_job - 1) // per_job
        pages_total = sheets_total * copy_count
        done = 0
        job.set(
            pages_total=pages_total,
            pages_done=0,
            percent=0,
            state="printing",
            phase=phase(job._print_phase(0, pages_total, "（逐张提交）")),
        )
        print_resume.record(job, print_path, 0, pages)

        for _round in range(copy_count):
            for part in temp_files:
                job.wait_if_paused()
                job.raise_if_cancelled()

                # 记录送印前的队列作业，用于发现这一页新增的作业。
                try:
                    before = spooler.list_jobs(printer_name)
                except Exception:
                    before = []
                baseline = {
                    int(item.get("job_id"))
                    for item in before
                    if item.get("job_id") is not None
                }

                args = printing._sumatra_args(
                    sumatra,
                    Path(part),
                    printer_name,
                    1,
                    duplex_mode,
                    fit_mode,
                    color_mode,
                )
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
                    if proc.stderr is not None and proc.poll() is not None and proc.returncode != 0:
                        detail = ""
                        try:
                            detail = (proc.stderr.read() or "").strip()
                        except Exception:
                            detail = ""
                        raise RuntimeError(
                            "SumatraPDF 打印失败："
                            + (detail or f"退出码 {proc.returncode}")
                        )

                    spooler_job_id: int | None = None
                    degraded = False
                    discover_deadline = time.monotonic() + 30.0
                    while spooler_job_id is None and not degraded:
                        if job.cancel_event.is_set():
                            job._cancel_spooler_job()
                            kill_process_tree(proc)
                            raise PrintCancelled()
                        try:
                            current = spooler.list_jobs(printer_name)
                        except Exception:
                            current = []
                        if getattr(spooler, "_last_list_ok", None) is False:
                            degraded = True
                            break
                        new_ids = [
                            int(item.get("job_id"))
                            for item in current
                            if item.get("job_id") is not None
                            and int(item.get("job_id")) not in baseline
                        ]
                        if new_ids:
                            spooler_job_id = min(new_ids)
                            job.set(_spooler_job_id=spooler_job_id)
                            if job.is_paused():
                                try:
                                    spooler.pause_job(printer_name, spooler_job_id)
                                except Exception as exc:
                                    applog.get().warning(
                                        "spooler pause exception: %s", exc
                                    )
                            break
                        if proc.poll() is not None or time.monotonic() >= discover_deadline:
                            degraded = True
                            break
                        time.sleep(0.2)

                    if spooler_job_id is not None:
                        # 等这一页真正离开打印队列才计数，避免进度虚高。
                        while True:
                            if job.cancel_event.is_set():
                                job._cancel_spooler_job()
                                kill_process_tree(proc)
                                raise PrintCancelled()
                            try:
                                info = spooler.get_job(printer_name, spooler_job_id)
                            except Exception:
                                info = None
                            if info is None:
                                break
                            status = int(info.get("status", 0) or 0)
                            active_reason = next(
                                (reason for bit, reason in _ATTENTION_BITS if status & bit),
                                "",
                            )
                            if active_reason and job.state != "attention":
                                job.set(
                                    state="attention",
                                    attention_reason=active_reason,
                                    attention_page=done + 1,
                                    phase=phase(
                                        f"打印异常：{active_reason}（卡在第 {done + 1} 张）"
                                    ),
                                )
                            elif not active_reason and job.state == "attention":
                                job.set(
                                    state="printing",
                                    attention_reason="",
                                    attention_page=0,
                                )
                            if job.is_paused():
                                job.set(phase="\u5df2\u6682\u505c")
                            time.sleep(0.2)
                    else:
                        # 追踪不到队列：等进程退出即计完成，如实标注。
                        while proc.poll() is None:
                            if job.cancel_event.is_set():
                                kill_process_tree(proc)
                                raise PrintCancelled()
                            if job.is_paused():
                                job.wait_if_paused()
                            time.sleep(0.2)
                finally:
                    job.set(process=None)
                    if proc.stderr is not None:
                        try:
                            proc.stderr.close()
                        except Exception:
                            pass

                job.raise_if_cancelled()
                done += 1
                job.print_progress(done, pages_total)
                print_resume.record(job, print_path, min(done * per_job, pages), pages)
                if not job.is_paused():
                    job.set(
                        phase=phase(job._print_phase(done, pages_total, "（逐张提交）"))
                    )
                applog.get().info(
                    "逐张提交 %s → %s · 第 %s/%s 页",
                    printer_name,
                    duplex_mode,
                    done,
                    pages_total,
                )

        job.set(
            state="done",
            method="sumatrapdf-page-by-page",
            pages_done=pages_total,
            pages_total=pages_total,
            percent=100,
            phase=phase("打印完成"),
            message=f"已逐张提交并打印 {pages_total} 张（原稿 {job.source_pages} 页）到 {printer_name}",
        )
        applog.get().info(
            "打印 → %s · duplex=%s · 通道=sumatrapdf-page-by-page · %s 张",
            printer_name,
            duplex_mode,
            pages_total,
        )
    finally:
        for part in temp_files:
            try:
                Path(part).unlink(missing_ok=True)
            except OSError:
                pass
