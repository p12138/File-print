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


def test_mode0_crash_falls_back_to_mode1_and_imports(tmp_path, monkeypatch):
    """mode=0 崩（缩略图渲染），降级 mode=1 跳过缩略图后应成功导入。"""
    files = [tmp_path / f"f{i}.pdf" for i in range(3)]
    for path in files:
        _make_pdf(path)
    entries = [{"path": str(p), "display_name": p.name} for p in files]

    # f1.pdf 只在 mode=0 崩；降级到 mode=1 必须成功，不再算失败
    monkeypatch.setenv("FILE_PRINT_TEST_CRASH_ON", "f1.pdf:0")
    result = import_guard.import_entries(entries)

    assert result["crashes"] == 0, result["failures"]
    assert result["failures"] == [], result["failures"]
    assert sorted(meta["name"] for meta in result["metas"]) == [
        "f0.pdf", "f1.pdf", "f2.pdf"
    ]
    # 降级文件用占位图，缩略图文件仍存在（前端不会破图）
    f1 = next(m for m in result["metas"] if m["name"] == "f1.pdf")
    assert Path(f1["thumb_path"]).is_file()


def test_mode0_and_mode1_crash_falls_back_to_mode2(tmp_path, monkeypatch):
    """mode=0/1 都崩（按路径打开也崩），降级 mode=2 内存流打开应成功。"""
    files = [tmp_path / f"f{i}.pdf" for i in range(2)]
    for path in files:
        _make_pdf(path)
    entries = [{"path": str(p), "display_name": p.name} for p in files]

    monkeypatch.setenv("FILE_PRINT_TEST_CRASH_ON", "f0.pdf:0,1")
    result = import_guard.import_entries(entries)

    assert result["crashes"] == 0, result["failures"]
    assert result["failures"] == [], result["failures"]
    assert sorted(meta["name"] for meta in result["metas"]) == ["f0.pdf", "f1.pdf"]


def test_all_modes_crash_still_skipped(tmp_path, monkeypatch):
    """三级全崩才真正标记跳过，且不影响其他文件。"""
    files = [tmp_path / f"f{i}.pdf" for i in range(2)]
    for path in files:
        _make_pdf(path)
    entries = [{"path": str(p), "display_name": p.name} for p in files]

    monkeypatch.setenv("FILE_PRINT_TEST_CRASH_ON", "f0.pdf")  # 任意 mode 都崩
    result = import_guard.import_entries(entries)

    assert result["crashes"] == 1
    assert [meta["name"] for meta in result["metas"]] == ["f1.pdf"]
    crashed = [f for f in result["failures"] if f["display_name"] == "f0.pdf"]
    assert crashed and "崩溃" in crashed[0]["error"]
