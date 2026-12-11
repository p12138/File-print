"""File-print Flask 入口。"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import socket
import sys
import threading
import subprocess
import time
from pathlib import Path
from typing import Any

import pymupdf
from flask import Flask, jsonify, render_template, request, send_file
from werkzeug.exceptions import HTTPException

from core import applog
from core import impose as impose_core
from core import printing, print_jobs, sorting, storage, webview2
from core import print_resume
from core import converters, images

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = storage.MAX_REQUEST_BYTES
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.json.ensure_ascii = False

_JOB_RE = re.compile(r"^[0-9a-f]{32}$")
VERSION = "v2.3.0"
_LOG_DETAIL_LIMIT = 800
# 一次文件夹导入的硬上限：再多就该分批来，否则缩略图生成会把页面拖到看起来卡死。
FOLDER_IMPORT_MAX = 2000


def _error(message: str, status: int = 400):
    return jsonify({"error": message}), status


def _json_body() -> dict[str, Any]:
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ValueError("请求内容必须是 JSON 对象")
    return body


def _resolve_items(raw_items: Any) -> list[dict[str, Any]]:
    """把前端传来的条目解析成源文件列表，并严格保留传入顺序。

    排序权归前端（文件名 / 页数 / 加入时间 / 手动拖拽 / 逆序），服务端不再
    按文件名重排——否则用户拖出来的顺序在预览、生成、打印时会被悄悄覆盖。
    三条链路都经过这里，所以只要前端顺序一致，输出就一致。
    """

    if not isinstance(raw_items, list) or not raw_items:
        raise ValueError("请先上传至少一份文件")
    resolved: list[dict[str, Any]] = []
    for raw in raw_items:
        if not isinstance(raw, dict):
            raise ValueError("文件列表格式不正确")
        item_id = str(raw.get("id", "") or "")
        meta = storage.get_item(item_id)
        if not meta:
            raise ValueError("有文件已失效，请删除后重新上传")
        pages = raw.get("pages", "")
        if pages is None:
            pages = ""
        rotate = raw.get("rotate", 0)
        try:
            rotate = int(rotate)
        except (TypeError, ValueError):
            rotate = 0
        resolved.append(
            {
                "name": str(meta.get("name", "")),
                "path": str(meta["path"]),
                "pages": str(pages),
                "rotate": rotate,
                "kind": str(meta.get("kind", "pdf")),
            }
        )
    return resolved


def _opts(body: dict[str, Any]) -> dict[str, Any]:
    value = body.get("opts", {})
    return value if isinstance(value, dict) else {}


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def _render_preview(pdf_path: Path, job_id: str) -> Path:
    thumbnail = storage.preview_thumb_path(job_id)
    doc = pymupdf.open(str(pdf_path))
    try:
        if doc.page_count <= 0:
            raise ValueError("拼版结果没有页面")
        page = doc[0]
        zoom = 120.0 / 72.0
        longest = max(float(page.rect.width), float(page.rect.height), 1.0)
        if longest * zoom > 2600.0:
            zoom = 2600.0 / longest
        pixmap = page.get_pixmap(
            matrix=pymupdf.Matrix(zoom, zoom),
            alpha=False,
        )
        pixmap.save(str(thumbnail))
        return thumbnail
    finally:
        doc.close()


def _remove_quietly(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _upload_items_payload(metas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "id": meta["id"],
            "name": meta["name"],
            "pages": meta["pages"],
            "size": meta["size"],
            "kind": meta.get("kind", "pdf"),
            "thumb": meta["thumb"],
            "created": float(meta.get("created", 0) or 0),
        }
        for meta in metas
    ]


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/health")
def api_health():
    return jsonify({"ok": True})


@app.get("/api/printers")
def api_printers():
    try:
        printers = printing.list_printers()
        return jsonify({"printers": printers, "supported": bool(printing.SUPPORTED)})
    except Exception as exc:
        return _error(f"读取打印机列表失败：{exc}", 500)


@app.post("/api/upload")
def api_upload():
    files = request.files.getlist("files[]")
    if not files:
        files = request.files.getlist("files")
    if not files:
        files = [value for value in request.files.values() if value and value.filename]
    if not files:
        return _error("没有收到文件")

    saved: list[dict[str, Any]] = []
    try:
        logger = applog.get()
        for file_storage in files:
            if not file_storage or not file_storage.filename:
                continue
            meta = storage.save_upload(file_storage)
            saved.append(meta)
            size_mb = float(meta.get("size", 0)) / 1024 / 1024
            size_text = f"{round(size_mb * 1024)} KB" if size_mb < 1 else f"{size_mb:.1f} MB"
            logger.info(
                "上传 %s (%s, %s, %s 页, %s)", meta["name"], size_text,
                meta.get("kind", "pdf"), meta.get("pages", 0), meta.get("engine", "原文件"),
            )
        if not saved:
            return _error("没有可用的文件")
        # 排序规则含系统级中文拼音排序，前端无法完整复刻，这里直接把全局顺序
        # 一起回传，列表展示与成品顺序就不会打架。
        ordered = sorting.sort_items(storage.all_items())
        return jsonify(
            {
                "items": _upload_items_payload(saved),
                "order": [meta["id"] for meta in ordered],
            }
        )
    except ValueError as exc:
        for meta in saved:
            storage.remove_item(meta["id"])
        return _error(str(exc), 400)
    except Exception as exc:
        applog.get().exception("上传处理失败")
        for meta in saved:
            storage.remove_item(meta["id"])
        return _error(f"上传处理失败：{exc}", 500)


@app.post("/api/import-folder")
def api_import_folder():
    """按目录路径直接导入（桌面窗口模式用）。

    WebView2 内建的 <input webkitdirectory> 在部分机器上点击即崩，且 Python 侧
    什么都收不到。所以桌面模式由 choose_folder() 弹原生对话框拿路径，再交给
    这里递归扫盘导入：不经过浏览器内存，几万个文件也不会拖垮页面。
    """
    payload = request.get_json(silent=True) or {}
    raw = str(payload.get("path") or "").strip().strip('"')
    if not raw:
        return _error("没有收到文件夹路径")
    root = Path(raw)
    if not root.is_dir():
        return _error(f"不是有效的文件夹：{raw}")

    from werkzeug.datastructures import FileStorage

    logger = applog.get()
    started = time.perf_counter()
    logger.info("导入文件夹 %s", root)

    supported = converters.SUPPORTED_SUFFIXES
    candidates: list[Path] = []
    skipped = 0
    # 递归子文件夹；目录与文件都排序，保证扫描顺序稳定（最终仍按文件名重排）
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if path.suffix.lower() in supported:
                candidates.append(path)
            else:
                skipped += 1

    candidates.sort(key=lambda p: sorting.natural_key(p.name))
    truncated = max(0, len(candidates) - FOLDER_IMPORT_MAX)
    if truncated:
        candidates = candidates[:FOLDER_IMPORT_MAX]
        logger.warning("文件夹内文件过多，仅导入前 %d 个，忽略 %d 个", FOLDER_IMPORT_MAX, truncated)

    saved: list[dict[str, Any]] = []
    failed: list[dict[str, str]] = []
    for path in candidates:
        try:
            with path.open("rb") as handle:
                meta = storage.save_upload(FileStorage(stream=handle, filename=path.name))
            saved.append(meta)
        except Exception as exc:  # noqa: BLE001
            failed.append({"name": path.name, "message": str(exc)})
            logger.warning("导入失败 %s：%s", path, exc)

    elapsed = int((time.perf_counter() - started) * 1000)
    logger.info(
        "导入文件夹完成：扫描 %d，成功 %d，跳过 %d，失败 %d，用时 %dms",
        len(candidates) + skipped, len(saved), skipped, len(failed), elapsed,
    )
    if not saved and failed:
        first = failed[0]
        return _error(
            f"{len(failed)} 个文件导入失败，例如「{first['name']}」：{first['message']}", 400
        )
    if not saved:
        return _error("这个文件夹里没有可导入的文件", 400)

    ordered = sorting.sort_items(storage.all_items())
    return jsonify(
        {
            "items": _upload_items_payload(saved),
            "order": [meta["id"] for meta in ordered],
            "folder": root.name or str(root),
            "scanned": len(candidates) + skipped,
            "skipped": skipped,
            "truncated": truncated,
            "failed": failed[:20],
            "failed_count": len(failed),
        }
    )


@app.get("/api/thumb/<item_id>")
def api_thumb(item_id: str):
    meta = storage.get_item(item_id)
    if not meta:
        return _error("缩略图不存在", 404)
    thumb_path = Path(str(meta.get("thumb_path", "")))
    if not thumb_path.is_file():
        return _error("缩略图文件已丢失", 404)
    return send_file(thumb_path, mimetype="image/png", max_age=3600, conditional=True)


@app.post("/api/preview")
def api_preview():
    job_id = storage.new_job_id()
    preview_pdf = storage.temp_preview_pdf(job_id)
    preview_png = storage.preview_thumb_path(job_id)
    try:
        body = _json_body()
        items = _resolve_items(body.get("items"))
        result = impose_core.impose(items, _opts(body), str(preview_pdf))
        _render_preview(preview_pdf, job_id)
        return jsonify(
            {
                "thumb": f"/api/preview_img/{job_id}",
                "sheets": result["sheets"],
                "paper_sheets": result["paper_sheets"],
                "source_pages": result["source_pages"],
                "size": result["size"],
                "grid": result.get("grid", [1, 1]),
                "orientation": result.get("orientation", "portrait"),
            }
        )
    except ValueError as exc:
        applog.get().warning("预览失败：%s", exc)
        _remove_quietly(preview_png)
        return _error(str(exc), 400)
    except Exception as exc:
        applog.get().exception("预览生成失败")
        _remove_quietly(preview_png)
        return _error(f"预览生成失败：{exc}", 500)
    finally:
        _remove_quietly(preview_pdf)


@app.post("/api/sheets")
def api_sheets():
    """为打印预览构建一次拼版结果，返回张数与可翻页的预览令牌。"""

    job_id = storage.new_job_id()
    preview_pdf = storage.temp_preview_pdf(job_id)
    try:
        body = _json_body()
        items = _resolve_items(body.get("items"))
        result = impose_core.impose(items, _opts(body), str(preview_pdf))
        directory = storage.sheet_cache_dir(job_id)
        storage.register_preview(
            job_id,
            {
                "pdf": str(preview_pdf),
                "thumb_dir": str(directory),
                "total": int(result["sheets"]),
                "paper_sheets": int(result["paper_sheets"]),
                "size": result["size"],
                "source_pages": int(result["source_pages"]),
                "nup": int(result.get("nup", 1)),
                "created": time.time(),
            },
        )
        return jsonify(
            {
                "token": job_id,
                "total": result["sheets"],
                "paper_sheets": result["paper_sheets"],
                "size": result["size"],
                "source_pages": result["source_pages"],
                "grid": result.get("grid", [1, 1]),
                "orientation": result.get("orientation", "portrait"),
            }
        )
    except ValueError as exc:
        applog.get().warning("预览失败：%s", exc)
        _remove_quietly(preview_pdf)
        return _error(str(exc), 400)
    except Exception as exc:
        applog.get().exception("预览生成失败")
        _remove_quietly(preview_pdf)
        return _error(f"打印预览生成失败：{exc}", 500)


@app.get("/api/sheet_img/<job_id>/<int:index>")
def api_sheet_img(job_id: str, index: int):
    meta = storage.get_preview(job_id)
    if not meta:
        return _error("预览已过期，请重新打开打印预览", 404)
    total = int(meta.get("total", 0))
    if index < 0 or index >= total:
        return _error("页码超出范围", 404)
    try:
        cache_path = storage.sheet_cache_path(job_id, index)
    except ValueError as exc:
        return _error(str(exc), 404)

    if not cache_path.is_file():
        pdf_path = Path(str(meta.get("pdf", "")))
        if not pdf_path.is_file():
            return _error("预览文件已丢失", 404)
        doc = pymupdf.open(str(pdf_path))
        try:
            page = doc[index]
            longest = max(float(page.rect.width), float(page.rect.height), 1.0)
            zoom = min(150.0 / 72.0, 1900.0 / longest)
            zoom = max(zoom, 0.4)
            pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
            pixmap.save(str(cache_path))
        except Exception as exc:
            return _error(f"预览渲染失败：{exc}", 500)
        finally:
            doc.close()

    return send_file(cache_path, mimetype="image/png", max_age=1800, conditional=True)


@app.get("/api/preview_img/<job_id>")
def api_preview_img(job_id: str):
    try:
        preview_path = storage.preview_thumb_path(job_id)
    except ValueError as exc:
        return _error(str(exc), 404)
    if not preview_path.is_file():
        return _error("预览图不存在或已过期", 404)
    return send_file(preview_path, mimetype="image/png", max_age=3600, conditional=True)


@app.post("/api/build")
def api_build():
    job_id = storage.new_job_id()
    output = storage.output_path(job_id)
    started = time.perf_counter()
    try:
        body = _json_body()
        items = _resolve_items(body.get("items"))
        options = _opts(body)
        result = impose_core.impose(items, options, str(output))
        size_bytes = output.stat().st_size
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        applog.get().info(
            "拼版 %s 份 → %s 页 / %s 张纸 · %s %s · 用时 %sms",
            len(items), result["source_pages"], result["paper_sheets"],
            options.get("paper", "auto"),
            "横向" if options.get("orientation") == "landscape" else "纵向",
            elapsed_ms,
        )
        return jsonify(
            {
                "job_id": job_id,
                "download": f"/files/{job_id}.pdf",
                "sheets": result["sheets"],
                "paper_sheets": result["paper_sheets"],
                "bytes": size_bytes,
            }
        )
    except ValueError as exc:
        _remove_quietly(output)
        return _error(str(exc), 400)
    except Exception as exc:
        _remove_quietly(output)
        return _error(f"PDF 生成失败：{exc}", 500)


@app.post("/api/print")
def api_print():
    job_id = storage.new_job_id()
    output = storage.output_path(job_id)
    started = time.perf_counter()
    try:
        body = _json_body()
        items = _resolve_items(body.get("items"))
        options = _opts(body)
        printer_name = str(body.get("printer", "") or "")
        copies = body.get("copies", 1)
        duplex = str(body.get("duplex", "simplex") or "simplex")
        dry_run = _as_bool(body.get("dry_run", False))
        duplex = printing.effective_duplex(duplex, impose_core.is_booklet(options))
        quality = str(body.get("quality", "high") or "high").strip().lower()
        if quality not in {"high", "medium", "low", "draft"}:
            quality = "high"
        fit = _as_bool(body.get("fit", True))
        color = _as_bool(body.get("color", True))
        page_by_page = _as_bool(body.get("page_by_page", False))
        applog.get().info(
            "\u6253\u5370\u53c2\u6570 \u2192 quality=%s \u00b7 fit=%s \u00b7 color=%s",
            quality,
            fit,
            color,
        )

        if dry_run:
            impose_result = impose_core.impose(items, options, str(output))
            applog.get().info(
                "拼版 %s 份 → %s 页 / %s 张纸 · %s %s · 用时 %sms",
                len(items), impose_result["source_pages"], impose_result["paper_sheets"],
                options.get("paper", "auto"),
                "横向" if options.get("orientation") == "landscape" else "纵向",
                round((time.perf_counter() - started) * 1000),
            )
            result = printing.print_pdf(
                str(output),
                printer_name,
                copies=copies,
                duplex=duplex,
                dry_run=True,
                fit=fit,
                color=color,
            )
            logger = applog.get()
            logger.info(
                "打印 → %s · duplex=%s · 通道=%s",
                printer_name or "未选择", duplex, result.get("method", "none"),
            )
            if result.get("cmd"):
                logger.info("cmd: %s", str(result["cmd"])[:_LOG_DETAIL_LIMIT])
            if result.get("message"):
                logger.info("打印结果: %s", str(result["message"])[:_LOG_DETAIL_LIMIT])
            if not result.get("ok"):
                logger.error("[ERROR] 打印失败：%s", str(result.get("message", ""))[:_LOG_DETAIL_LIMIT])
            payload = dict(result)
            payload["job_id"] = job_id
            payload["download"] = f"/files/{job_id}.pdf"
            return jsonify(payload)

        job = print_jobs.create_job(job_id)
        threading.Thread(
            target=print_jobs.run_job,
            args=(job, items, options, str(output), printer_name, copies, duplex),
            kwargs={"quality": quality, "fit": fit, "color": color, "page_by_page": page_by_page},
            daemon=True,
        ).start()
        return jsonify(
            {
                "ok": True,
                "async": True,
                "job_id": job_id,
                "state": "imposing",
                "percent": 0,
                "pages_total": 0,
                "pages_done": 0,
                "phase": "正在拼版…",
                "download": f"/files/{job_id}.pdf",
            }
        )
    except ValueError as exc:
        _remove_quietly(output)
        return _error(str(exc), 400)
    except Exception as exc:
        applog.get().exception("打印任务生成失败")
        _remove_quietly(output)
        return _error(f"打印任务生成失败：{exc}", 500)


@app.get("/api/print/<job_id>")
def api_print_status(job_id: str):
    if not _JOB_RE.fullmatch(str(job_id)):
        return _error("打印任务不存在或已结束", 404)
    snapshot = print_jobs.snapshot(job_id)
    if snapshot is None:
        return _error("打印任务不存在或已结束", 404)
    snapshot["download"] = f"/files/{job_id}.pdf"
    return jsonify(snapshot)


@app.post("/api/print/<job_id>/cancel")
def api_print_cancel(job_id: str):
    if not _JOB_RE.fullmatch(str(job_id)):
        return _error("打印任务不存在或已结束", 404)
    job = print_jobs.get_job(job_id)
    if job is None:
        return _error("打印任务不存在或已结束", 404)
    state = job.to_dict().get("state")
    if state in {"done", "cancelled", "failed"}:
        return jsonify({"ok": False, "state": state, "message": "任务已结束"})
    job.cancel()
    return jsonify({"ok": True, "state": "cancelling", "message": "正在取消…"})


@app.post("/api/print/<job_id>/pause")
def api_print_pause(job_id: str):
    if not _JOB_RE.fullmatch(str(job_id)):
        return _error("打印任务不存在或已结束", 404)
    job = print_jobs.get_job(job_id)
    if job is None:
        return _error("打印任务不存在或已结束", 404)
    state = job.to_dict().get("state")
    if state in {"done", "cancelled", "failed"}:
        return jsonify({"ok": False, "state": state, "message": "任务已结束"})
    if job.pause():
        return jsonify({"ok": True, "state": "paused", "message": "已暂停"})
    return jsonify(
        {
            "ok": False,
            "state": job.to_dict().get("state"),
            "message": "当前状态无法暂停",
        }
    )


@app.post("/api/print/<job_id>/resume")
def api_print_resume(job_id: str):
    if not _JOB_RE.fullmatch(str(job_id)):
        return _error("打印任务不存在或已结束", 404)
    job = print_jobs.get_job(job_id)
    if job is None:
        return _error("打印任务不存在或已结束", 404)
    state = job.to_dict().get("state")
    if state in {"done", "cancelled", "failed"}:
        return jsonify({"ok": False, "state": state, "message": "任务已结束"})
    if job.resume():
        return jsonify(
            {
                "ok": True,
                "state": job.to_dict().get("state"),
                "message": "已继续",
            }
        )
    return jsonify(
        {
            "ok": False,
            "state": job.to_dict().get("state"),
            "message": "任务未暂停",
        }
    )


@app.post("/api/print/<job_id>/reprint")
def api_print_reprint(job_id: str):
    if not _JOB_RE.fullmatch(str(job_id)):
        return jsonify({"ok": False, "error": "\u4f5c\u4e1a\u4e0d\u5b58\u5728"}), 404
    job = print_jobs.get_job(job_id)
    if job is None:
        return jsonify({"ok": False, "error": "\u4f5c\u4e1a\u4e0d\u5b58\u5728"}), 404
    if job.state not in {"attention", "failed", "cancelled"}:
        return jsonify({"ok": False, "error": "\u5f53\u524d\u4efb\u52a1\u4e0d\u53ef\u8865\u6253"}), 400

    payload = request.get_json(silent=True) or {}
    action = str(payload.get("action") or "").strip().lower()
    if action not in {"page", "from", "all"}:
        return jsonify({"ok": False, "error": "\u8865\u6253\u65b9\u5f0f\u65e0\u6548"}), 400

    pages_total = int(job.pages_total or 0)
    if pages_total <= 0:
        return jsonify({"ok": False, "error": "\u4f5c\u4e1a\u9875\u6570\u65e0\u6548"}), 400
    source_path = str(job.out_path or "")
    if not source_path or not os.path.isfile(source_path):
        return jsonify({"ok": False, "error": "\u539f PDF \u5df2\u4e22\u5931"}), 400

    try:
        with pymupdf.open(source_path) as source_doc:
            pdf_pages = int(source_doc.page_count)
    except Exception:
        return jsonify({"ok": False, "error": "\u539f PDF \u65e0\u6cd5\u6253\u5f00"}), 400

    copy_count = max(1, int(job.copy_count or 1))
    source_count = max(1, pages_total // copy_count)
    source_count = min(source_count, pdf_pages)
    if source_count <= 0:
        return jsonify({"ok": False, "error": "\u539f PDF \u9875\u6570\u65e0\u6548"}), 400

    requested_page = job.attention_page or (int(job.pages_done) + 1)
    if action != "all":
        try:
            requested_page = int(payload.get("page", requested_page))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "\u9875\u7801\u65e0\u6548"}), 400
        requested_page = max(1, min(pages_total, requested_page))
        start = (requested_page - 1) % source_count
    else:
        start = 0

    if action == "page":
        selected = [start]
    else:
        selected = list(range(start, source_count))
    if not selected:
        return jsonify({"ok": False, "error": "\u8865\u6253\u9875\u7801\u65e0\u6548"}), 400

    job.cancel_for_reprint()

    reprint_path = Path(source_path).with_name(f"{job_id}_reprint.pdf")
    temp_path = reprint_path.with_name(f"{job_id}_reprint.tmp.pdf")
    try:
        output_doc = pymupdf.open()
        try:
            with pymupdf.open(source_path) as source_doc:
                for index in selected:
                    output_doc.insert_pdf(source_doc, from_page=index, to_page=index)
            output_doc.save(str(temp_path), garbage=3, deflate=True)
        finally:
            output_doc.close()
        os.replace(temp_path, reprint_path)
    except Exception:
        try:
            os.remove(temp_path)
        except OSError:
            pass
        job.set(message="\u539f\u4f5c\u4e1a\u5df2\u64a4\u5355\uff0c\u4f46\u62bd\u9875\u5931\u8d25")
        return jsonify({"ok": False, "error": "\u62bd\u53d6\u8865\u6253\u9875\u9762\u5931\u8d25"}), 500

    new_job_id = storage.new_job_id()
    new_job = print_jobs.create_job(new_job_id)
    new_job.set(
        pages_total=len(selected),
        pages_done=0,
        percent=0,
        out_path=str(reprint_path),
        printer_name=job.printer_name,
        duplex_mode=job.duplex_mode,
        copy_count=1,
        quality=job.quality,
        fit=job.fit,
        color=job.color,
    )
    threading.Thread(
        target=print_jobs.run_job,
        args=(
            new_job,
            [],
            {},
            str(reprint_path),
            job.printer_name,
            1,
            job.duplex_mode,
        ),
        kwargs={
            "direct": True,
            "phase_prefix": "\u8865\u6253",
            "quality": job.quality,
            "fit": job.fit,
            "color": job.color,
        },
        daemon=True,
    ).start()
    return jsonify({"ok": True, "job_id": new_job_id})


@app.get("/api/print/resume")
def api_print_resume_info():
    return jsonify({"ok": True, "resume": print_resume.load()})


@app.delete("/api/print/resume")
def api_print_resume_discard():
    print_resume.clear()
    return jsonify({"ok": True})


@app.post("/api/print/resume")
def api_print_resume_start():
    record = print_resume.load()
    if not record:
        return jsonify({"ok": False, "error": "没有可继续的打印"}), 404
    source_path = str(record.get("out_path") or "")
    try:
        with pymupdf.open(source_path) as source_doc:
            pdf_pages = int(source_doc.page_count)
    except Exception:
        return jsonify({"ok": False, "error": "原 PDF 无法打开"}), 400

    total = min(int(record.get("pages_total") or pdf_pages), pdf_pages)
    done = max(0, min(int(record.get("pages_done") or 0), total))
    if total <= 0 or done >= total:
        print_resume.clear()
        return jsonify({"ok": False, "error": "记录显示已完成，无需继续"}), 400

    resume_path = Path(source_path).with_name(f"{record.get('job_id', 'resume')}_resume.pdf")
    temp_path = resume_path.with_name(resume_path.name + ".tmp")
    try:
        output_doc = pymupdf.open()
        try:
            with pymupdf.open(source_path) as source_doc:
                output_doc.insert_pdf(source_doc, from_page=done, to_page=total - 1)
            output_doc.save(str(temp_path), garbage=3, deflate=True)
        finally:
            output_doc.close()
        os.replace(temp_path, resume_path)
    except Exception:
        try:
            os.remove(temp_path)
        except OSError:
            pass
        return jsonify({"ok": False, "error": "抽取续打页面失败"}), 500

    new_job_id = storage.new_job_id()
    new_job = print_jobs.create_job(new_job_id)
    new_job.set(
        pages_total=total - done,
        pages_done=0,
        percent=0,
        out_path=str(resume_path),
        printer_name=str(record.get("printer") or ""),
        duplex_mode=str(record.get("duplex") or "simplex"),
        copy_count=1,
        quality=str(record.get("quality") or "high"),
        fit=bool(record.get("fit", True)),
        color=bool(record.get("color", True)),
    )
    print_resume.clear()
    threading.Thread(
        target=print_jobs.run_job,
        args=(
            new_job,
            [],
            {},
            str(resume_path),
            new_job.printer_name,
            1,
            new_job.duplex_mode,
        ),
        kwargs={
            "direct": True,
            "phase_prefix": "继续打印",
            "quality": new_job.quality,
            "fit": new_job.fit,
            "color": new_job.color,
        },
        daemon=True,
    ).start()
    return jsonify({"ok": True, "job_id": new_job_id, "pages_left": total - done})


@app.delete("/api/items")
def api_clear_items():
    removed = storage.clear_items()
    applog.get().info("清空条目：删除 %s 个文件", removed)
    return jsonify({"ok": True, "removed": removed})


@app.post("/api/items/delete")
def api_delete_items():
    try:
        body = _json_body()
    except ValueError as exc:
        return _error(str(exc), 400)
    ids = body.get("ids")
    if not isinstance(ids, list) or not ids:
        return _error("请选择要删除的文件", 400)
    removed = 0
    for raw_id in ids:
        if storage.remove_item(str(raw_id or "")):
            removed += 1
    applog.get().info("删除条目：删除 %s 个文件", removed)
    return jsonify({"ok": True, "removed": removed})


@app.delete("/api/item/<item_id>")
def api_delete_item(item_id: str):
    if storage.remove_item(item_id):
        applog.get().info("删除条目：删除 1 个文件")
        return jsonify({"ok": True})
    return _error("文件不存在或已被删除", 404)


@app.get("/files/<job_id>.pdf")
def download_file(job_id: str):
    if not _JOB_RE.fullmatch(str(job_id)):
        return _error("无效的下载编号", 404)
    try:
        path = storage.output_path(job_id)
    except ValueError as exc:
        return _error(str(exc), 404)
    if not path.is_file():
        return _error("文件不存在或已过期", 404)
    return send_file(
        path,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"File-print_{job_id[:8]}.pdf",
        conditional=True,
    )


@app.errorhandler(413)
def too_large(_error_value):
    return _error(f"上传文件总大小超过 {storage.MAX_UPLOAD_LABEL} 限制", 413)


@app.errorhandler(404)
def not_found(error_value):
    if request.path.startswith(("/api/", "/files/")):
        return _error("请求的资源不存在", 404)
    return error_value


@app.get("/api/logs")
def api_logs():
    log_path = applog.path()
    exists = log_path.is_file()
    try:
        size = log_path.stat().st_size if exists else 0
    except OSError:
        size = 0
    try:
        tail = max(0, min(4000, int(request.args.get("tail", 400))))
    except (TypeError, ValueError):
        tail = 400
    return jsonify({
        "path": str(log_path), "exists": exists, "size": size,
        "lines": applog.tail(tail),
    })


@app.post("/api/logs/clear")
def api_logs_clear():
    try:
        applog.clear()
        return jsonify({"ok": True})
    except OSError as exc:
        return _error(f"清空日志失败：{exc}", 500)


@app.post("/api/logs/open")
def api_logs_open():
    log_path = applog.path()
    target = str(log_path) if log_path.is_file() else str(log_path.parent)
    try:
        subprocess.Popen(['explorer', '/select,', target])  # noqa: S603, S607
        return jsonify({"ok": True})
    except OSError as exc:
        return jsonify({"ok": False, "message": str(exc)})


@app.errorhandler(Exception)
def unhandled(error_value):
    if isinstance(error_value, HTTPException):
        if request.path.startswith(("/api/", "/files/")):
            return _error(error_value.description or "请求失败", error_value.code or 500)
        return error_value
    applog.get().exception("未处理异常")
    if request.path.startswith(("/api/", "/files/")):
        return _error(f"服务器内部错误：{error_value}", 500)
    return "服务器内部错误", 500


def _pick_port(preferred: int) -> int:
    for port in range(preferred, preferred + 40):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
        return port
    return preferred


class DesktopApi:
    """内嵌窗口与页面之间的桥：让「生成 PDF」写入用户指定位置。

    WebView2 宿主不会接管浏览器的下载流程，锚点下载会被取消，所以原生模式下
    前端改为调用本接口，由 Python 弹原生「另存为」对话框并完成文件复制。
    """

    def __init__(self) -> None:
        self._window: Any = None

    def attach(self, window: Any) -> None:
        self._window = window

    def choose_folder(self) -> dict[str, Any]:
        """弹原生目录选择框，返回绝对路径。

        WebView2 内建的文件夹选择器（<input webkitdirectory>）在部分机器上会
        让进程直接崩掉，且不给 Python 任何异常。桌面模式改用 pywebview 自己的
        WinForms 对话框，完全不经过 WebView2，再把路径交给 /api/import-folder
        由 Python 直接扫盘导入。
        """
        preset = (
            os.environ.get("FILE_PRINT_PICK_FOLDER")
            or os.environ.get("PDF_PRINT_PICK_FOLDER")
            or ""
        ).strip()
        if preset:
            # 自动化验证用：不弹对话框，直接返回预设目录
            return {"ok": True, "path": preset}

        window = self._window
        if window is None:
            return {"ok": False, "message": "窗口尚未就绪"}

        # 崩溃排查用：万一原生对话框把进程带崩，日志里至少能看到最后一步是它
        applog.get().info("打开文件夹选择框")

        import webview

        dialog = getattr(webview, "FileDialog", None)
        kind = dialog.FOLDER if dialog is not None else webview.FOLDER_DIALOG
        try:
            picked = window.create_file_dialog(kind, allow_multiple=False)
        except Exception as exc:  # noqa: BLE001
            applog.get().exception("打开文件夹选择框失败")
            return {"ok": False, "message": f"无法打开文件夹选择框：{exc}"}

        if not picked:
            return {"ok": False, "canceled": True}
        path = picked[0] if isinstance(picked, (list, tuple)) else picked
        return {"ok": True, "path": str(path)}

    def save_build(self, job_id: str) -> dict[str, Any]:
        try:
            source = storage.output_path(str(job_id or ""))
        except ValueError:
            return {"ok": False, "message": "无效的任务编号"}
        if not source.exists():
            return {"ok": False, "message": "成品文件不存在，请重新生成"}

        window = self._window
        if window is None:
            return {"ok": False, "message": "窗口尚未就绪"}

        auto_dir = (
            os.environ.get("FILE_PRINT_AUTOSAVE_DIR")
            or os.environ.get("PDF_PRINT_AUTOSAVE_DIR")
            or ""
        ).strip()
        if auto_dir:
            # 自动化验证用：不弹对话框，直接落到指定目录
            target = Path(auto_dir) / f"File-print_{str(job_id)[:8]}.pdf"
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
            except OSError as exc:
                return {"ok": False, "message": f"保存失败：{exc}"}
            return {"ok": True, "path": str(target), "bytes": target.stat().st_size}

        import webview

        picked = window.create_file_dialog(
            webview.SAVE_DIALOG,
            save_filename=f"File-print_{str(job_id)[:8]}.pdf",
            file_types=("PDF 文件 (*.pdf)",),
        )
        if not picked:
            return {"ok": False, "canceled": True}

        target = Path(picked if isinstance(picked, str) else picked[0])
        if target.suffix.lower() != ".pdf":
            target = target.with_suffix(".pdf")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        except OSError as exc:
            return {"ok": False, "message": f"保存失败：{exc}"}
        return {
            "ok": True,
            "path": str(target),
            "bytes": target.stat().st_size,
        }

    def open_data_dir(self) -> dict[str, Any]:
        try:
            os.startfile(str(storage.DATA_DIR))  # noqa: S606
        except OSError as exc:
            return {"ok": False, "message": f"无法打开目录：{exc}"}
        return {"ok": True, "path": str(storage.DATA_DIR)}


def _serve(port: int) -> None:
    app.run(
        host="127.0.0.1",
        port=port,
        threaded=True,
        debug=False,
        use_reloader=False,
    )


def _wait_server(url: str, timeout: float = 30.0) -> bool:
    # 局部导入：urllib.request 会连带拉进 http.client / email 等一批模块，
    # 顶层导入白花约 50ms 冷启动时间，而这个函数只在启动时用一次。
    import urllib.request

    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/api/health", timeout=1.5) as response:
                if response.status == 200:
                    return True
        except Exception:  # noqa: BLE001
            time.sleep(0.12)
    return False


def _report_native_failure(exc: BaseException) -> None:
    detail = f"{type(exc).__name__}: {exc}"
    try:
        log_path = applog.path()
    except Exception:  # noqa: BLE001
        log_path = '日志路径不可用'
    message = "\n".join([
        '内嵌窗口启动失败，程序无法继续。',
        "",
        '原因：' + detail,
        "",
        '详细日志：' + log_path,
    ])
    print(message)
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(
            None,
            message,
            "File-print",
            0x10,  # MB_ICONERROR
        )
    except Exception:  # noqa: BLE001
        pass


def _native_status() -> str:
    """内嵌窗口依赖自检，结果写进启动日志，方便一眼看出会不会退化成网页。"""
    try:
        import webview  # noqa: F401
    except Exception as exc:  # noqa: BLE001
        return f"不可用（{type(exc).__name__}: {exc}）"
    version = webview2.runtime_version()
    if version is None:
        return "缺 WebView2（将尝试自动安装）"
    return f"ok（WebView2 {version}）"


def _run_native(url: str) -> None:
    ok, reason = webview2.ensure_runtime()
    applog.get().info("WebView2 自检：%s", reason)
    if not ok:
        raise RuntimeError(
            f"{reason}。请到 https://developer.microsoft.com/microsoft-edge/webview2/ "
            "下载「常青版安装器」安装后重试。"
        )
    import webview

    api = DesktopApi()
    window = webview.create_window(
        "File-print",
        url,
        width=1380,
        height=920,
        min_size=(1040, 700),
        js_api=api,
    )
    api.attach(window)
    webview.start(debug=False)


def _setup_frozen_env() -> None:
    """无控制台运行时把输出写进日志，并在未捕获异常时给出可见提示。"""
    try:
        log_dir = storage.DATA_DIR / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = open(log_dir / "app.log", "a", encoding="utf-8", buffering=1)
    except OSError:
        return
    sys.stdout = log_file
    sys.stderr = log_file

    def hook(exc_type, exc, tb):  # noqa: ANN001
        import traceback

        traceback.print_exception(exc_type, exc, tb)
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(
                None,
                f"程序发生错误，详情见日志：\n{log_dir / 'app.log'}",
                "File-print",
                0x10,
            )
        except Exception:  # noqa: BLE001
            pass

    sys.excepthook = hook


def main() -> int:
    parser = argparse.ArgumentParser(description="File-print")
    parser.add_argument("--port", type=int, default=8765, help="监听端口，默认 8765")
    args = parser.parse_args()

    if getattr(sys, "frozen", False):
        _setup_frozen_env()

    logger = applog.setup()
    storage.cleanup(24)
    port = _pick_port(args.port)
    sumatra = printing._find_sumatra()
    logger.info(
        "启动 File-print %s · 端口 %s · 数据目录 %s · frozen=%s · SumatraPDF=%s · 内嵌窗口=%s",
        VERSION, port, storage.DATA_DIR,
        bool(getattr(sys, "frozen", False)), sumatra or "未找到", _native_status(),
    )
    url = f"http://127.0.0.1:{port}"

    print("=" * 52)
    print("  File-print")
    print(f"  数据目录：{storage.DATA_DIR}")
    print("=" * 52)

    server = threading.Thread(target=_serve, args=(port,), daemon=True)
    server.start()

    if not _wait_server(url):
        print("服务启动失败：端口无响应。")
        return 1

    try:
        _run_native(url)
    except Exception as exc:  # noqa: BLE001
        logger.exception("内嵌窗口启动失败")
        _report_native_failure(exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
