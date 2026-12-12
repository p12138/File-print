"""上传文件、缩略图与成品文件管理。"""

from __future__ import annotations

import re
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image, ImageDraw
from werkzeug.datastructures import FileStorage

from . import converters, images

if getattr(sys, "frozen", False):
    # PyInstaller 单文件模式：__file__ 指向临时解包目录，数据目录必须放到 exe 旁边。
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
OUT_DIR = DATA_DIR / "out"
THUMB_DIR = DATA_DIR / "thumbs"

for _directory in (DATA_DIR, UPLOAD_DIR, OUT_DIR, THUMB_DIR):
    _directory.mkdir(parents=True, exist_ok=True)

# 单文件与单次上传总大小上限，改这里即可全局生效
MAX_UPLOAD_GB = 10
MAX_UPLOAD_BYTES = MAX_UPLOAD_GB * 1024 ** 3
MAX_UPLOAD_LABEL = f"{MAX_UPLOAD_GB}GB"
# Extra room for multipart boundaries and part headers; content limits unchanged.
MULTIPART_OVERHEAD_BYTES = 1024 * 1024
MAX_REQUEST_BYTES = MAX_UPLOAD_BYTES + MULTIPART_OVERHEAD_BYTES
ITEMS: dict[str, dict[str, Any]] = {}
_LOCK = threading.RLock()
_JOB_RE = re.compile(r"^[0-9a-f]{32}$")


def _safe_display_name(filename: str | None) -> str:
    name = str(filename or "未命名.pdf").replace("\\", "/")
    name = Path(name).name.strip() or "未命名.pdf"
    if len(name) > 180:
        stem = Path(name).stem[:150]
        suffix = Path(name).suffix[:20] or ".pdf"
        name = stem + suffix
    return name


def _make_thumbnail(doc: pymupdf.Document, target: Path) -> None:
    page = doc[0]
    long_side = max(float(page.rect.width), float(page.rect.height), 1.0)
    zoom = max(0.12, min(2.0, 420.0 / long_side))
    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    pixmap.save(str(target))


def _make_placeholder_thumbnail(target: Path, label: str) -> None:
    """降级解析时跳过 PDF 渲染，用纯 Pillow 画占位图，避免前端出现破图。

    只走 Pillow、不碰 PyMuPDF 的 get_pixmap，因为后者正是老机器上的 native
    崩溃点。失败也不影响导入本身，前端最多没有缩略图。
    """
    try:
        canvas = Image.new("RGB", (420, 594), (244, 244, 244))
        draw = ImageDraw.Draw(canvas)
        draw.rectangle((0, 0, 419, 593), outline=(205, 205, 205), width=2)
        draw.text((24, 24), "预览暂不可用", fill=(110, 110, 110))
        draw.text((24, 48), label[:28], fill=(120, 120, 120))
        canvas.save(str(target), format="PNG")
    except Exception:  # noqa: BLE001 - 占位图失败不该影响导入
        pass


def save_upload(
    file_storage: FileStorage,
    skip_thumb: bool = False,
    use_stream: bool = False,
) -> dict[str, Any]:
    """保存一份上传件，统一转成 PDF 后生成首页缩略图。

    PDF / 图片 / Word/WPS / TXT / Excel/WPS / PPT/WPS / PSD / TIFF / EPS / AI / CDR
    在上传时都会被转成 PDF 页面，后续拼版、预览、打印全部走同一套流程；
    原始文件名保持不变，用来决定排序。

    skip_thumb / use_stream 供隔离子进程的降级重试使用（见 core/import_guard.py）：
    某些老机器上的 PyMuPDF 渲染扫描件缩略图（get_pixmap）或按路径打开 PDF
    会 native 崩溃，跳过缩略图、改用内存流打开可绕过。默认均为 False，
    正常路径行为完全不变。
    """

    if file_storage is None:
        raise ValueError("没有收到上传文件")

    display_name = _safe_display_name(file_storage.filename)
    suffix = Path(display_name).suffix.lower()
    kind = converters.kind_of(display_name)
    is_pdf = kind == "pdf"
    if kind == "unknown":
        raise ValueError(
            f"“{display_name}”不是支持的类型，支持：{converters.SUPPORTED_LABEL}"
        )

    content_length = getattr(file_storage, "content_length", None)
    if content_length and int(content_length) > MAX_UPLOAD_BYTES:
        raise ValueError(f"单个文件超过 {MAX_UPLOAD_LABEL} 限制")

    item_id = uuid.uuid4().hex
    pdf_path = UPLOAD_DIR / f"{item_id}.pdf"
    raw_path = pdf_path if is_pdf else UPLOAD_DIR / f"{item_id}.src{suffix}"
    thumb_path = THUMB_DIR / f"{item_id}.png"
    doc: pymupdf.Document | None = None
    opened_bytes: bytes | None = None  # 内存流打开时保活，PyMuPDF 需要

    try:
        file_storage.save(str(raw_path))
        size = raw_path.stat().st_size
        if size <= 0:
            raise ValueError(f"“{display_name}”是空文件")
        if size > MAX_UPLOAD_BYTES:
            raise ValueError(f"“{display_name}”超过 {MAX_UPLOAD_LABEL} 限制")

        engine = "原文件"
        if is_pdf:
            with raw_path.open("rb") as handle:
                header = handle.read(1024)
            if b"%PDF-" not in header:
                raise ValueError(f"“{display_name}”不是有效的 PDF 文件")
        else:
            try:
                conversion = converters.convert_document(raw_path, pdf_path, display_name)
                engine = str(conversion.get("engine", "内置转换"))
            except (ValueError, converters.ConversionError):
                raise
            except Exception as exc:  # noqa: BLE001
                raise ValueError(f"“{display_name}”转换失败：{exc}") from exc

        try:
            if use_stream:
                # 内存流打开：绕开某些机器上按路径打开 PDF 的 native 崩溃
                with pdf_path.open("rb") as handle:
                    opened_bytes = handle.read()
                doc = pymupdf.open(stream=opened_bytes, filetype="pdf")
            else:
                doc = pymupdf.open(str(pdf_path))
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"“{display_name}”内容损坏，无法打开：{exc}") from exc

        if doc.needs_pass:
            raise ValueError(f"“{display_name}”已加密，暂不支持需要密码的文件")
        if doc.page_count <= 0:
            raise ValueError(f"“{display_name}”没有页面")
        first_page = doc[0]
        width = round(float(first_page.rect.width), 2)
        height = round(float(first_page.rect.height), 2)
        if not skip_thumb:
            _make_thumbnail(doc, thumb_path)
        else:
            # 降级模式：PDF 渲染会 native 崩溃，用纯图片占位图代替
            _make_placeholder_thumbnail(thumb_path, display_name)

        meta: dict[str, Any] = {
            "id": item_id,
            "name": display_name,
            "path": str(pdf_path),
            "pages": int(doc.page_count),
            "width": width,
            "height": height,
            "size": int(size),
            "kind": kind,
            "engine": engine,
            "raw_path": str(raw_path),
            "thumb": f"/api/thumb/{item_id}",
            "thumb_path": str(thumb_path),
            "created": time.time(),
        }
        with _LOCK:
            ITEMS[item_id] = meta
        return dict(meta)
    except Exception:
        for path in {pdf_path, raw_path, thumb_path}:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    finally:
        if doc is not None:
            doc.close()


def adopt_meta(meta: dict[str, Any]) -> dict[str, Any]:
    """登记隔离子进程解析好的条目（见 core/import_guard.py）。

    子进程负责落盘 PDF / 缩略图，主进程只把返回的 meta 收进自己的 ITEMS，
    后续拼版、预览、打印链路完全沿用原逻辑。
    """
    item_id = str(meta.get("id", "") or "")
    if not item_id:
        raise ValueError("导入结果缺少编号")
    with _LOCK:
        ITEMS[item_id] = dict(meta)
    return dict(meta)


def get_item(item_id: str) -> dict[str, Any] | None:
    with _LOCK:
        item = ITEMS.get(str(item_id))
        return dict(item) if item else None


def all_items() -> list[dict[str, Any]]:
    """返回当前所有已上传条目（副本），用于统一计算文件名排序。"""

    with _LOCK:
        return [dict(item) for item in ITEMS.values()]


def remove_item(item_id: str) -> bool:
    with _LOCK:
        meta = ITEMS.pop(str(item_id), None)
    if not meta:
        return False
    for key in ("path", "raw_path", "thumb_path"):
        try:
            raw = str(meta.get(key, "") or "")
            if raw:
                Path(raw).unlink(missing_ok=True)
        except OSError:
            pass
    return True


def clear_items() -> int:
    """移出全部上传条目，并尽力删除对应文件与缩略图。"""

    with _LOCK:
        items = list(ITEMS.values())
        ITEMS.clear()
    for meta in items:
        for key in ("path", "raw_path", "thumb_path"):
            try:
                raw_path = str(meta.get(key, "") or "")
                if raw_path:
                    Path(raw_path).unlink(missing_ok=True)
            except OSError:
                continue
    return len(items)


def new_job_id() -> str:
    return uuid.uuid4().hex


def output_path(job_id: str) -> Path:
    if not _JOB_RE.fullmatch(str(job_id)):
        raise ValueError("无效的任务编号")
    return OUT_DIR / f"{job_id}.pdf"


def preview_thumb_path(job_id: str) -> Path:
    if not _JOB_RE.fullmatch(str(job_id)):
        raise ValueError("无效的任务编号")
    return THUMB_DIR / f"preview_{job_id}.png"


def temp_preview_pdf(job_id: str) -> Path:
    if not _JOB_RE.fullmatch(str(job_id)):
        raise ValueError("无效的任务编号")
    return OUT_DIR / f"preview_{job_id}.pdf"


# 打印预览：同一份拼版结果只生成一次，后续翻页直接复用它渲染。
PREVIEWS: dict[str, dict[str, Any]] = {}
PREVIEW_LIMIT = 24


def register_preview(job_id: str, meta: dict[str, Any]) -> None:
    with _LOCK:
        PREVIEWS[job_id] = dict(meta)
        if len(PREVIEWS) > PREVIEW_LIMIT:
            for stale in sorted(PREVIEWS, key=lambda key: PREVIEWS[key].get("created", 0))[
                : len(PREVIEWS) - PREVIEW_LIMIT
            ]:
                _drop_preview(stale)


def get_preview(job_id: str) -> dict[str, Any] | None:
    with _LOCK:
        meta = PREVIEWS.get(str(job_id))
        return dict(meta) if meta else None


def _drop_preview(job_id: str) -> None:
    meta = PREVIEWS.pop(job_id, None)
    if not meta:
        return
    for path in (meta.get("pdf"), meta.get("thumb_dir")):
        try:
            target = Path(str(path))
            if target.is_dir():
                for child in target.glob("*.png"):
                    child.unlink(missing_ok=True)
            else:
                target.unlink(missing_ok=True)
        except OSError:
            pass


def drop_preview(job_id: str) -> None:
    with _LOCK:
        _drop_preview(str(job_id))


def sheet_cache_dir(job_id: str) -> Path:
    if not _JOB_RE.fullmatch(str(job_id)):
        raise ValueError("无效的预览编号")
    directory = THUMB_DIR / f"sheets_{job_id}"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def sheet_cache_path(job_id: str, index: int) -> Path:
    return sheet_cache_dir(job_id) / f"sheet_{int(index):03d}.png"


def cleanup(max_age_hours: float = 24.0) -> int:
    """删除 data/out 中的旧成品，以及过期的预览缩略图。"""

    cutoff = time.time() - max(0.0, float(max_age_hours)) * 3600.0
    removed = 0

    try:
        entries = list(OUT_DIR.iterdir())
    except OSError:
        entries = []
    for entry in entries:
        try:
            if entry.is_file() and entry.stat().st_mtime < cutoff:
                entry.unlink(missing_ok=True)
                removed += 1
        except OSError:
            continue

    try:
        thumbs = list(THUMB_DIR.glob("preview_*.png"))
    except OSError:
        thumbs = []
    for entry in thumbs:
        try:
            if entry.is_file() and entry.stat().st_mtime < cutoff:
                entry.unlink(missing_ok=True)
                removed += 1
        except OSError:
            continue

    try:
        sheet_dirs = [item for item in THUMB_DIR.glob("sheets_*") if item.is_dir()]
    except OSError:
        sheet_dirs = []
    for directory in sheet_dirs:
        try:
            if directory.stat().st_mtime < cutoff:
                for child in directory.glob("*.png"):
                    child.unlink(missing_ok=True)
                directory.rmdir()
                removed += 1
        except OSError:
            continue

    return removed
