"""隔离子进程导入测试（native 崩溃不得拖垮主程序）。"""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from core import import_guard, storage


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    uploads = tmp_path / "uploads"
    thumbs = tmp_path / "thumbs"
    uploads.mkdir()
    thumbs.mkdir()
    monkeypatch.setattr(storage, "UPLOAD_DIR", uploads)
    monkeypatch.setattr(storage, "THUMB_DIR", thumbs)
    monkeypatch.delenv("FILE_PRINT_TEST_CRASH_ON", raising=False)
    with storage._LOCK:
        storage.ITEMS.clear()
    yield


def _make_pdf(path: Path, pages: int = 1) -> None:
    doc = pymupdf.open()
    for i in range(pages):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 300), f"P{i + 1}", fontsize=48)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    doc.close()


def test_import_entries_all_ok(tmp_path):
    files = [tmp_path / f"f{i}.pdf" for i in range(3)]
    for path in files:
        _make_pdf(path)
    entries = [{"path": str(p), "display_name": p.name} for p in files]

    result = import_guard.import_entries(entries)

    assert result["crashes"] == 0
    assert result["failures"] == []
    assert len(result["metas"]) == 3
    for meta in result["metas"]:
        assert storage.get_item(meta["id"]) is not None
        assert (storage.UPLOAD_DIR / f"{meta['id']}.pdf").is_file()


def test_crash_file_is_skipped_and_rest_continue(tmp_path, monkeypatch):
    """中间一个文件触发 native 崩溃：只跳过它，前后文件都成功。"""
    files = [tmp_path / f"f{i}.pdf" for i in range(4)]
    for path in files:
        _make_pdf(path)
    entries = [{"path": str(p), "display_name": p.name} for p in files]

    # worker 解析到 f1 时硬退出，模拟 PyMuPDF 段错误
    monkeypatch.setenv("FILE_PRINT_TEST_CRASH_ON", "f1.pdf")
    result = import_guard.import_entries(entries)

    assert result["crashes"] >= 1
    names = sorted(meta["name"] for meta in result["metas"])
    assert names == ["f0.pdf", "f2.pdf", "f3.pdf"], names
    crashed = [f for f in result["failures"] if f["display_name"] == "f1.pdf"]
    assert crashed, result["failures"]
    assert "崩溃" in crashed[0]["error"]
    # 崩溃文件之外的都成功登记
    for meta in result["metas"]:
        assert storage.get_item(meta["id"]) is not None


def test_first_file_crash_does_not_stall(tmp_path, monkeypatch):
    """第一个文件就崩，也不能卡死，后面的文件仍要导入。"""
    files = [tmp_path / f"f{i}.pdf" for i in range(2)]
    for path in files:
        _make_pdf(path)
    entries = [{"path": str(p), "display_name": p.name} for p in files]

    monkeypatch.setenv("FILE_PRINT_TEST_CRASH_ON", "f0.pdf")
    result = import_guard.import_entries(entries)

    assert [meta["name"] for meta in result["metas"]] == ["f1.pdf"]
    assert any(f["display_name"] == "f0.pdf" for f in result["failures"])
