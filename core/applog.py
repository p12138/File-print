"""业务运行日志：独立文件、滚动、可被界面读取。"""

from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import storage

LOGGER_NAME = "pdf_print.app"
_LOG_FORMATTER = logging.Formatter(
    "%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%m-%d %H:%M:%S",
)
_logger = logging.getLogger(LOGGER_NAME)
_handler_path: Path | None = None


def _log_dir() -> Path:
    # 旧变量名（PDF_PRINT_LOG_DIR）继续兼容，避免老的验证脚本失效
    override = (
        os.environ.get("FILE_PRINT_LOG_DIR")
        or os.environ.get("PDF_PRINT_LOG_DIR")
        or ""
    ).strip()
    return Path(override) if override else storage.DATA_DIR / "logs"


def path() -> Path:
    """返回当前日志文件路径。"""

    return _log_dir() / "app.log"


def _owned_handlers() -> list[logging.Handler]:
    return [handler for handler in _logger.handlers if getattr(handler, "_pdf_print_handler", False)]


def reset() -> None:
    """移除本模块安装的 handler（测试切换目录时用）。"""

    global _handler_path
    for handler in _owned_handlers():
        _logger.removeHandler(handler)
        handler.close()
    _handler_path = None


def setup() -> logging.Logger:
    """配置滚动文件日志；重复调用不会重复添加 handler。"""

    global _handler_path
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    log_path = path()
    if _handler_path == log_path and _owned_handlers():
        return _logger

    reset()
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            str(log_path),
            maxBytes=2 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
    except OSError:
        return _logger
    handler.setFormatter(_LOG_FORMATTER)
    handler._pdf_print_handler = True  # type: ignore[attr-defined]
    _logger.addHandler(handler)
    _logger.setLevel(logging.INFO)
    _logger.propagate = False
    _handler_path = log_path
    return _logger


def get() -> logging.Logger:
    """返回 logger，若尚未 setup 或目录已变化则自动 setup。"""

    if _handler_path != path() or not _owned_handlers():
        return setup()
    return _logger


def tail(lines: int = 400) -> list[str]:
    """返回最后 N 行；文件不存在时返回空列表。"""

    try:
        count = max(0, int(lines))
    except (TypeError, ValueError):
        count = 400
    if count == 0:
        return []
    log_path = path()
    if not log_path.is_file():
        return []
    try:
        with log_path.open("r", encoding="utf-8", errors="replace") as stream:
            return stream.read().splitlines()[-count:]
    except OSError:
        return []


def clear() -> None:
    """清空日志并写入一行分隔标记。"""

    log_path = path()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    reset()
    log_path.write_text("===== 日志已清空 =====\n", encoding="utf-8")
    setup()
