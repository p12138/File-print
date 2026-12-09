"""文件夹导入接口测试（桌面模式的「选择文件夹」走这里）。"""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest
from PIL import Image

from app import app as flask_app
from core import storage


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    uploads = tmp_path / "uploads"
    thumbs = tmp_path / "thumbs"
    uploads.mkdir()
    thumbs.mkdir()
    monkeypatch.setattr(storage, "UPLOAD_DIR", uploads)
    monkeypatch.setattr(storage, "THUMB_DIR", thumbs)
    with storage._LOCK:
        storage.ITEMS.clear()
    yield
    with storage._LOCK:
        storage.ITEMS.clear()


def _make_pdf(path: Path, pages: int = 2) -> None:
    doc = pymupdf.open()
    for i in range(pages):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 300), f"P{i + 1}", fontsize=60)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    doc.close()


def _client():
    return flask_app.test_client()


def test_import_folder_scans_subfolders_and_sorts(tmp_path):
    root = tmp_path / "资料"
    _make_pdf(root / "a10.pdf")
    _make_pdf(root / "a2.pdf")
    _make_pdf(root / "子目录" / "a1.pdf", pages=3)
    (root / "子目录").mkdir(exist_ok=True)
    Image.new("RGB", (600, 800), (220, 30, 30)).save(root / "b.png")
    (root / "笔记.txt").write_text("支持的文本", encoding="utf-8")
    (root / "跳过.xyz").write_text("不支持的类型", encoding="utf-8")

    response = _client().post("/api/import-folder", json={"path": str(root)})
    assert response.status_code == 200, response.get_json()
    data = response.get_json()

    names = [item["name"] for item in data["items"]]
    assert names == ["a1.pdf", "a2.pdf", "a10.pdf", "b.png", "笔记.txt"], names
    assert data["folder"] == "资料"
    assert data["skipped"] == 1
    assert data["failed_count"] == 0
    assert data["truncated"] == 0

    kinds = {item["name"]: item["kind"] for item in data["items"]}
    assert kinds["a1.pdf"] == "pdf"
    assert kinds["b.png"] == "image"
    assert kinds["笔记.txt"] == "document"

    # 全局顺序要和返回的 order 一致，且列表里确实有 5 条
    assert len(data["order"]) == 5
    assert [item["id"] for item in data["items"]][0] in data["order"]

    # 文件都真的落盘了
    for item in data["items"]:
        assert (storage.UPLOAD_DIR / f"{item['id']}.pdf").is_file()


def test_import_folder_rejects_missing_path(tmp_path):
    response = _client().post("/api/import-folder", json={"path": str(tmp_path / "不存在")})
    assert response.status_code == 400
    assert "不是有效的文件夹" in response.get_json()["error"]


def test_import_folder_rejects_empty_path():
    response = _client().post("/api/import-folder", json={"path": "  "})
    assert response.status_code == 400
    assert "没有收到文件夹路径" in response.get_json()["error"]


def test_import_folder_reports_nothing_supported(tmp_path):
    root = tmp_path / "空目录"
    root.mkdir()
    (root / "a.xyz").write_text("x", encoding="utf-8")
    response = _client().post("/api/import-folder", json={"path": str(root)})
    assert response.status_code == 400
    assert "没有可导入" in response.get_json()["error"]


def test_import_folder_truncates_when_too_many(tmp_path, monkeypatch):
    import app as app_module

    root = tmp_path / "海量"
    root.mkdir()
    for i in range(5):
        _make_pdf(root / f"f{i}.pdf", pages=1)
    monkeypatch.setattr(app_module, "FOLDER_IMPORT_MAX", 3)

    response = _client().post("/api/import-folder", json={"path": str(root)})
    assert response.status_code == 200
    data = response.get_json()
    assert len(data["items"]) == 3
    assert data["truncated"] == 2
