"""第二版新增输入格式测试：Word/WPS、TXT、Excel/WPS、PPT/WPS、PSD、EPS、AI 等。"""

from __future__ import annotations

import io
import struct
import zipfile
from pathlib import Path

import pymupdf
import pytest
from PIL import Image
from werkzeug.datastructures import FileStorage

from app import app as flask_app
from core import converters, storage


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    uploads = tmp_path / "uploads"
    thumbs = tmp_path / "thumbs"
    outs = tmp_path / "out"
    for directory in (uploads, thumbs, outs):
        directory.mkdir()
    monkeypatch.setattr(storage, "UPLOAD_DIR", uploads)
    monkeypatch.setattr(storage, "THUMB_DIR", thumbs)
    monkeypatch.setattr(storage, "OUT_DIR", outs)
    with storage._LOCK:
        storage.ITEMS.clear()
    yield
    with storage._LOCK:
        storage.ITEMS.clear()


def _write_zip(path: Path, files: dict[str, str | bytes]) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)


def _png(color=(30, 90, 200)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (40, 40), color).save(buffer, format="PNG")
    return buffer.getvalue()


def _docx(path: Path) -> None:
    document = """<?xml version="1.0" encoding="UTF-8"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<w:body>
<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>合同标题 中文</w:t></w:r></w:p>
<w:p><w:r><w:t>第一段内容：中文与 English 混排，数字 123。</w:t></w:r></w:p>
<w:tbl><w:tr><w:tc><w:tcPr><w:tcW w:w="4000" w:type="dxa"/></w:tcPr><w:p><w:r><w:t>项目</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>金额</w:t></w:r></w:p></w:tc></w:tr><w:tr><w:tc><w:p><w:r><w:t>纸张</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>100</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
<w:p><w:r><w:drawing><wp:extent xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" cx="1143000" cy="1143000"/><a:blip xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" r:embed="rId1"/></w:drawing></w:r></w:p>
<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:left="1134" w:right="1134" w:top="1440" w:bottom="1440"/></w:sectPr>
</w:body></w:document>"""
    rels = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="media/img.png" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"/></Relationships>"""
    _write_zip(
        path,
        {
            "word/document.xml": document,
            "word/_rels/document.xml.rels": rels,
            "word/media/img.png": _png(),
        },
    )


def _xlsx(path: Path) -> None:
    workbook = """<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="报价" sheetId="1" r:id="rId1"/></sheets></workbook>"""
    rels = """<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>"""
    shared = """<?xml version="1.0"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>品名</t></si><si><t>数量</t></si><si><t>复印纸</t></si></sst>"""
    sheet = """<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>
<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>
<row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2"><v>25</v></c></row>
<row r="3"><c r="A3" t="inlineStr"><is><t>装订</t></is></c><c r="B3"><v>8</v></c></row>
</sheetData></worksheet>"""
    _write_zip(
        path,
        {
            "xl/workbook.xml": workbook,
            "xl/_rels/workbook.xml.rels": rels,
            "xl/sharedStrings.xml": shared,
            "xl/worksheets/sheet1.xml": sheet,
        },
    )


def _pptx(path: Path) -> None:
    presentation = """<?xml version="1.0"?><p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst><p:sldSz cx="9144000" cy="5143500"/></p:presentation>"""
    rels = """<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="slides/slide1.xml"/></Relationships>"""
    slide = """<?xml version="1.0"?><p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><p:cSld><p:spTree>
<p:sp><p:spPr><a:xfrm><a:off x="914400" y="914400"/><a:ext cx="7315200" cy="914400"/></a:xfrm></p:spPr><p:txBody><a:p><a:pPr algn="ctr"/><a:r><a:rPr sz="3600"/><a:t>演示标题 中文</a:t></a:r></a:p></p:txBody></p:sp>
<p:pic><p:spPr><a:xfrm><a:off x="914400" y="2286000"/><a:ext cx="2000000" cy="2000000"/></a:xfrm></p:spPr><a:blipFill><a:blip r:embed="rId1"/></a:blipFill></p:pic>
</p:spTree></p:cSld></p:sld>"""
    slide_rels = """<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="../media/img.png"/></Relationships>"""
    _write_zip(
        path,
        {
            "ppt/presentation.xml": presentation,
            "ppt/_rels/presentation.xml.rels": rels,
            "ppt/slides/slide1.xml": slide,
            "ppt/slides/_rels/slide1.xml.rels": slide_rels,
            "ppt/media/img.png": _png(),
        },
    )


def _psd(path: Path) -> None:
    width = height = 16
    header = b"8BPS" + struct.pack(">H", 1) + b"\0" * 6 + struct.pack(">HIIHH", 3, width, height, 8, 3)
    body = struct.pack(">III", 0, 0, 0) + struct.pack(">H", 0) + (b"\x40" * (width * height)) * 3
    path.write_bytes(header + body)


def _ai(path: Path) -> None:
    doc = pymupdf.open()
    try:
        page = doc.new_page()
        page.insert_text((60, 80), "AI vector text", fontsize=20)
        doc.save(str(path))
    finally:
        doc.close()


def _eps_with_preview(path: Path) -> None:
    data = (
        b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 200 200\n"
        b"%%BeginPreview: 40 40 1 1\n" + _png((200, 30, 30)) + b"\n%%EndPreview\nshowpage\n%%EOF\n"
    )
    path.write_bytes(data)


def _upload(path: Path):
    with path.open("rb") as handle:
        return storage.save_upload(FileStorage(stream=handle, filename=path.name))


def _pdf_text(path: str | Path) -> str:
    with pymupdf.open(str(path)) as doc:
        return " ".join(page.get_text() for page in doc)


def _pdf_images(path: str | Path) -> int:
    with pymupdf.open(str(path)) as doc:
        return sum(len(page.get_images(full=True)) for page in doc)


@pytest.mark.parametrize(
    "name,kind",
    [
        ("a.docx", "document"), ("a.doc", "document"), ("a.wps", "document"),
        ("a.txt", "document"), ("a.xlsx", "document"), ("a.xls", "document"),
        ("a.et", "document"), ("a.pptx", "document"), ("a.ppt", "document"),
        ("a.dps", "document"), ("a.psd", "image"), ("a.tiff", "image"),
        ("a.eps", "vector"), ("a.ai", "vector"), ("a.cdr", "vector"),
    ],
)
def test_supported_formats_and_kinds(name, kind):
    assert converters.is_supported(name)
    assert converters.kind_of(name) == kind
    assert not converters.is_supported("a.xyz")


def test_txt_upload_keeps_chinese_and_builds(tmp_path, monkeypatch):
    source = tmp_path / "中文说明.txt"
    source.write_text("第一行：中文测试\n第二行 English 123", encoding="utf-8")
    meta = _upload(source)
    try:
        assert meta["kind"] == "document"
        assert meta["engine"] == "内置文本排版"
        assert "中文测试" in _pdf_text(meta["path"])
        response = flask_app.test_client().post(
            "/api/build",
            json={"items": [{"id": meta["id"], "pages": "", "rotate": 0}], "opts": {"nup": 2}},
        )
        assert response.status_code == 200, response.get_json()
        assert "中文测试" in _pdf_text(storage.output_path(response.get_json()["job_id"]))
    finally:
        storage.remove_item(meta["id"])


def test_docx_upload_with_table_and_image(tmp_path):
    source = tmp_path / "合同.docx"
    _docx(source)
    meta = _upload(source)
    try:
        text = _pdf_text(meta["path"])
        assert "合同标题 中文" in text
        assert "复印" not in text
        assert "金额" in text and "100" in text
        assert _pdf_images(meta["path"]) >= 1
        assert meta["kind"] == "document"
    finally:
        storage.remove_item(meta["id"])


def test_xlsx_upload_renders_cells_and_sheet_name(tmp_path):
    source = tmp_path / "报价.xlsx"
    _xlsx(source)
    meta = _upload(source)
    try:
        text = _pdf_text(meta["path"])
        assert "报价" in text and "复印纸" in text and "25" in text and "装订" in text
    finally:
        storage.remove_item(meta["id"])


def test_pptx_upload_renders_slide_and_image(tmp_path):
    source = tmp_path / "演示.pptx"
    _pptx(source)
    meta = _upload(source)
    try:
        assert "演示标题 中文" in _pdf_text(meta["path"])
        assert _pdf_images(meta["path"]) >= 1
        with pymupdf.open(meta["path"]) as doc:
            assert abs(doc[0].rect.width - 720) < 1
    finally:
        storage.remove_item(meta["id"])


def test_psd_upload_uses_pillow(tmp_path):
    source = tmp_path / "设计稿.psd"
    _psd(source)
    meta = _upload(source)
    try:
        assert meta["kind"] == "image"
        assert meta["engine"] == "PSD 合成"
        assert meta["pages"] == 1
    finally:
        storage.remove_item(meta["id"])


def test_ai_pdf_compatible_passes_through(tmp_path):
    source = tmp_path / "矢量.ai"
    _ai(source)
    meta = _upload(source)
    try:
        assert meta["engine"] == "AI 内置 PDF"
        assert "AI vector text" in _pdf_text(meta["path"])
    finally:
        storage.remove_item(meta["id"])


def test_eps_falls_back_to_embedded_preview(tmp_path):
    source = tmp_path / "插画.eps"
    _eps_with_preview(source)
    meta = _upload(source)
    try:
        assert meta["engine"] == "内嵌预览图"
        assert _pdf_images(meta["path"]) >= 1
    finally:
        storage.remove_item(meta["id"])


def test_broken_office_file_gives_actionable_error(tmp_path):
    source = tmp_path / "损坏.docx"
    _write_zip(source, {"readme.txt": "not a document"})
    with source.open("rb") as handle:
        with pytest.raises(ValueError) as excinfo:
            storage.save_upload(FileStorage(stream=handle, filename=source.name))
    assert "Word / WPS" in str(excinfo.value)


def test_remove_item_deletes_original_upload(tmp_path):
    """修复：删除条目时以前只删 PDF，原始上传件会一直堆在 uploads 里。"""

    source = tmp_path / "原始.docx"
    _docx(source)
    meta = _upload(source)
    raw_path = Path(meta["raw_path"])
    assert raw_path.is_file()
    assert storage.remove_item(meta["id"])
    assert not raw_path.exists()
    assert not Path(meta["path"]).exists()
    assert not Path(meta["thumb_path"]).exists()
