"""图片上传转换与文件名排序的测试。"""

from __future__ import annotations

import sys
from pathlib import Path

import pymupdf
import pytest
from PIL import Image, ImageDraw
from werkzeug.datastructures import FileStorage

from core import images, sorting
from core import storage


def test_natural_sort_orders_numbers_by_value():
    names = ["第10页.pdf", "第2页.pdf", "第1页.pdf", "第20页.pdf"]
    ordered = [name for name in sorted(names, key=sorting.natural_key)]
    assert ordered == ["第1页.pdf", "第2页.pdf", "第10页.pdf", "第20页.pdf"]


def test_natural_sort_mixes_pdf_and_images():
    names = ["scan2.png", "scan10.png", "doc1.pdf", "doc10.pdf"]
    ordered = [name for name in sorted(names, key=sorting.natural_key)]
    assert ordered == ["doc1.pdf", "doc10.pdf", "scan2.png", "scan10.png"]


def test_native_sort_prefers_pinyin_and_numbers():
    if sys.platform != "win32":
        pytest.skip("依赖 Windows 逻辑排序")
    names = ["扫描10.png", "合同3.pdf", "扫描2.jpg", "合同1.pdf", "阿.pdf"]
    ordered = [name for name in sorting.sort_items([{"name": n} for n in names])]
    assert [item["name"] for item in ordered] == [
        "阿.pdf",
        "合同1.pdf",
        "合同3.pdf",
        "扫描2.jpg",
        "扫描10.png",
    ]


def test_sort_items_keeps_input_untouched():
    items = [{"name": "b2.pdf"}, {"name": "b10.pdf"}, {"name": "a1.pdf"}]
    ordered = sorting.sort_items(items)
    assert [item["name"] for item in ordered] == ["a1.pdf", "b2.pdf", "b10.pdf"]
    assert [item["name"] for item in items] == ["b2.pdf", "b10.pdf", "a1.pdf"]


def _png(path: Path, size=(900, 600), alpha: bool = False) -> Path:
    if alpha:
        image = Image.new("RGBA", size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.rectangle([200, 150, 700, 450], fill=(20, 90, 200, 255))
    else:
        image = Image.new("RGB", size, (20, 90, 200))
    image.save(path)
    return path


@pytest.mark.parametrize("name", ["photo.png", "photo.bmp", "photo.tiff", "photo.webp", "photo.jpg"])
def test_convert_image_formats(tmp_path, name):
    source = tmp_path / name
    Image.new("RGB", (800, 500), (30, 120, 60)).save(source)
    target = tmp_path / "out.pdf"

    info = images.convert_image(source, target)

    assert info["pages"] == 1
    assert target.is_file()
    with pymupdf.open(str(target)) as doc:
        page = doc[0]
        assert abs(max(page.rect.width, page.rect.height) - images.A4_LONG_SIDE) <= 0.5
        assert abs(page.rect.width / page.rect.height - 800 / 500) <= 0.01


def test_convert_multipage_tiff(tmp_path):
    source = tmp_path / "scan.tif"
    frames = [Image.new("RGB", (600, 400), color) for color in ((0, 0, 0), (255, 255, 255))]
    frames[0].save(source, save_all=True, append_images=frames[1:])
    target = tmp_path / "out.pdf"

    info = images.convert_image(source, target)

    assert info["pages"] == 2
    with pymupdf.open(str(target)) as doc:
        assert doc.page_count == 2


def test_convert_transparent_png_flattens_on_white(tmp_path):
    source = _png(tmp_path / "alpha.png", alpha=True)
    target = tmp_path / "out.pdf"

    images.convert_image(source, target)

    with pymupdf.open(str(target)) as doc:
        pixmap = doc[0].get_pixmap(alpha=False)
        corner = pixmap.pixel(1, 1)
    assert min(corner) >= 240  # 透明区域铺白底，而不是黑块


def test_save_upload_accepts_image(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(storage, "THUMB_DIR", tmp_path / "thumbs")
    storage.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    storage.THUMB_DIR.mkdir(parents=True, exist_ok=True)

    source = tmp_path / "照片1.jpg"
    Image.new("RGB", (1200, 900), (200, 40, 40)).save(source)
    with source.open("rb") as handle:
        meta = storage.save_upload(FileStorage(stream=handle, filename="照片1.jpg"))

    try:
        assert meta["kind"] == "image"
        assert meta["pages"] == 1
        assert meta["name"] == "照片1.jpg"
        assert Path(meta["path"]).suffix == ".pdf"
        assert Path(meta["path"]).is_file()
        assert Path(meta["thumb_path"]).is_file()
    finally:
        storage.remove_item(meta["id"])


def test_save_upload_rejects_unknown_type(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(storage, "THUMB_DIR", tmp_path / "thumbs")
    storage.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    storage.THUMB_DIR.mkdir(parents=True, exist_ok=True)

    source = tmp_path / "note.txt"
    source.write_text("hello", encoding="utf-8")
    with source.open("rb") as handle:
        with pytest.raises(ValueError):
            storage.save_upload(FileStorage(stream=handle, filename="note.txt"))
