"""打印断点记录：把未完成打印的成品 PDF 与进度落到磁盘，供故障续打或重启续打。"""

from __future__ import annotations

import json
import os
import time
from typing import Any

from . import storage

RECORD_PATH = storage.DATA_DIR / "print_resume.json"
_LAST_KEY: tuple[str, int] | None = None


def record(job: Any, out_path: str, pages_done: int, pages_total: int) -> None:
    """写断点记录；同一作业同一进度只落盘一次。"""
    global _LAST_KEY
    done = max(0, int(pages_done or 0))
    total = max(0, int(pages_total or 0))
    path = str(out_path or "")
    if not path or total <= 0 or done >= total:
        return
    key = (str(getattr(job, "job_id", "") or ""), done)
    if key == _LAST_KEY:
        return
    payload = {
        "job_id": key[0],
        "out_path": path,
        "pages_done": done,
        "pages_total": total,
        "printer": str(getattr(job, "printer_name", "") or ""),
        "duplex": str(getattr(job, "duplex_mode", "") or "simplex"),
        "quality": str(getattr(job, "quality", "") or "high"),
        "fit": bool(getattr(job, "fit", True)),
        "color": bool(getattr(job, "color", True)),
        "updated_at": time.time(),
    }
    try:
        RECORD_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = RECORD_PATH.with_name(RECORD_PATH.name + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, RECORD_PATH)
        _LAST_KEY = key
    except OSError:
        pass


def load() -> dict[str, Any] | None:
    """读回断点；文件缺失、源 PDF 丢失或已完成时返回 None。"""
    global _LAST_KEY
    try:
        data = json.loads(RECORD_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    path = str(data.get("out_path") or "")
    if not path or not os.path.isfile(path):
        return None
    try:
        done = int(data.get("pages_done") or 0)
        total = int(data.get("pages_total") or 0)
    except (TypeError, ValueError):
        return None
    if total <= 0 or done < 0 or done >= total:
        return None
    _LAST_KEY = (str(data.get("job_id") or ""), done)
    return data


def clear() -> None:
    """写入清除标记（不删除文件，避免触发宿主环境的删除护栏）。"""
    global _LAST_KEY
    _LAST_KEY = None
    try:
        RECORD_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = RECORD_PATH.with_name(RECORD_PATH.name + ".tmp")
        tmp.write_text('{"cleared": true}', encoding="utf-8")
        os.replace(tmp, RECORD_PATH)
    except OSError:
        pass
