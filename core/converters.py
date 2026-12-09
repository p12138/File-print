"""把 Word / WPS / TXT / Excel / PPT / PSD / TIFF / EPS / AI / CDR 统一转成 PDF。

设计原则
--------
1. 常见现代格式（docx / xlsx / pptx / txt / psd / tiff）由内置纯 Python 渲染器
   直接转 PDF，不依赖用户电脑装了什么软件，exe 也不会因此变大。
2. 老二进制格式（doc / xls / ppt）和矢量格式（eps / ai / cdr）优先调用电脑里
   已有的 Office / WPS / LibreOffice / Ghostscript 转换；找不到时尽量从文件内
   嵌的预览图兜底，仍不行就给出明确、可操作的错误提示。
3. 所有路径最终都产出一份标准 PDF，后面的拼版 / 预览 / 打印链路完全不用改。
"""

from __future__ import annotations

import io
import os
import posixpath
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Iterable
import xml.etree.ElementTree as ET

import pymupdf
from PIL import Image

from . import images

# ---------------------------------------------------------------- 支持类型

TEXT_SUFFIXES = frozenset({".txt"})
WORD_SUFFIXES = frozenset({".docx", ".doc", ".wps", ".wpt", ".docm"})
EXCEL_SUFFIXES = frozenset({".xlsx", ".xlsm", ".xls", ".et", ".ett"})
PPT_SUFFIXES = frozenset({".pptx", ".ppsx", ".ppt", ".dps", ".dpt"})
# PSD 虽然常被当作设计稿，但 Pillow 能直接解码合成图，走栅格路径最稳。
RASTER_EXTRA_SUFFIXES = frozenset({".psd"})
VECTOR_SUFFIXES = frozenset({".eps", ".ai", ".cdr"})
DOCUMENT_SUFFIXES = TEXT_SUFFIXES | WORD_SUFFIXES | EXCEL_SUFFIXES | PPT_SUFFIXES
CONVERTIBLE_SUFFIXES = DOCUMENT_SUFFIXES | VECTOR_SUFFIXES | RASTER_EXTRA_SUFFIXES
SUPPORTED_SUFFIXES = frozenset({".pdf"}) | images.IMAGE_SUFFIXES | CONVERTIBLE_SUFFIXES

SUPPORTED_LABEL = (
    "PDF、JPG/PNG/BMP/TIFF/WebP/GIF、Word/WPS(doc/docx/wps)、TXT、"
    "Excel/WPS(xls/xlsx/et)、PPT/WPS(ppt/pptx/dps)、PSD、EPS、AI、CDR"
)

_KIND_BY_SUFFIX: dict[str, str] = {}
for _suffix in images.IMAGE_SUFFIXES | RASTER_EXTRA_SUFFIXES:
    _KIND_BY_SUFFIX[_suffix] = "image"
for _suffix in DOCUMENT_SUFFIXES:
    _KIND_BY_SUFFIX[_suffix] = "document"
for _suffix in VECTOR_SUFFIXES:
    _KIND_BY_SUFFIX[_suffix] = "vector"
_KIND_BY_SUFFIX[".pdf"] = "pdf"


def is_supported(name: str | Path) -> bool:
    return Path(str(name)).suffix.lower() in SUPPORTED_SUFFIXES


def kind_of(name: str | Path) -> str:
    """返回 pdf / image / document / vector，未知类型返回 unknown。"""

    return _KIND_BY_SUFFIX.get(Path(str(name)).suffix.lower(), "unknown")


class ConversionError(ValueError):
    """转换失败且已经给用户准备好可操作提示。"""


# ---------------------------------------------------------------- 通用画布

FONT = "china-s"  # PyMuPDF 内置简体中文字体，无需打包字体文件
A4_W, A4_H = 595.28, 841.89
MAX_ZIP_BYTES = 300 * 1024 * 1024
MAX_TEXT_CHARS = 4_000_000

_TOKEN_RE = re.compile(r"[A-Za-z0-9@#$%^&*()_+\-=\[\]{};:\"'<>,.?/\\|~`]+|\s+|.", re.UNICODE)


def _text_width(text: str, size: float) -> float:
    try:
        return float(pymupdf.get_text_length(text, fontname=FONT, fontsize=size))
    except Exception:  # pragma: no cover - 字体异常时按等宽估算
        return len(text) * size * 0.6


def wrap_text(text: str, width: float, size: float) -> list[str]:
    """按实际字宽折行：英文单词尽量不拆，中文逐字断行。"""

    width = max(20.0, float(width))
    result: list[str] = []
    for raw in str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        raw = raw.replace("\t", "    ")
        if not raw.strip():
            result.append("")
            continue
        current = ""
        for token in _TOKEN_RE.findall(raw):
            trial = current + token
            if not current or _text_width(trial, size) <= width:
                current = trial
                continue
            result.append(current.rstrip())
            current = "" if not token.strip() else token
        if current.strip():
            result.append(current.rstrip())
    return result or [""]


class Canvas:
    """一个极简的 PDF 排版器，只实现文档转印需要的文字 / 图片 / 表格。"""

    def __init__(self, width: float = A4_W, height: float = A4_H, margin: float = 54.0):
        self.width = max(120.0, float(width))
        self.height = max(120.0, float(height))
        self.margin = min(float(margin), self.width / 4, self.height / 4)
        self.doc = pymupdf.open()
        self.page: Any = None
        self.y = 0.0
        self._new_page()

    def _new_page(self) -> Any:
        self.page = self.doc.new_page(width=self.width, height=self.height)
        self.y = self.margin
        return self.page

    @property
    def content_width(self) -> float:
        return self.width - 2 * self.margin

    def space(self, needed: float) -> bool:
        """确保还放得下 needed 高度，不够就翻页；返回是否翻页。"""

        if self.y + needed <= self.height - self.margin:
            return False
        self._new_page()
        return True

    def text(
        self,
        x: float,
        y: float,
        value: str,
        size: float = 11.0,
        bold: bool = False,
        color: tuple[float, float, float] = (0, 0, 0),
    ) -> None:
        if not value:
            return
        try:
            # 内置字体没有粗体变体，用 fill+stroke 单次绘制模拟加粗，
            # 不会像叠印两次那样把文字重复写进 PDF（影响复制与检索）。
            self.page.insert_text(
                (float(x), float(y)), value, fontname=FONT, fontsize=size, color=color,
                render_mode=2 if bold else 0, border_width=0.35 if bold else 1,
            )
        except Exception:  # 单行绘制失败不应毁掉整份文档
            pass

    def paragraph(
        self,
        text: str,
        size: float = 11.0,
        bold: bool = False,
        align: str = "left",
        indent: float = 0.0,
        leading: float = 1.45,
        gap: float = 2.0,
    ) -> None:
        lines = wrap_text(text, self.content_width - indent, size)
        for line in lines:
            self.space(size * leading)
            if line:
                line_w = _text_width(line, size)
                if align == "center":
                    x = self.margin + indent + (self.content_width - indent - line_w) / 2
                elif align == "right":
                    x = self.width - self.margin - line_w
                else:
                    x = self.margin + indent
                self.text(x, self.y + size, line, size, bold)
            self.y += (size * leading if line else size * 0.6) + gap

    def image(self, data: bytes, x: float, y: float, w: float, h: float) -> None:
        if not data or w <= 0 or h <= 0:
            return
        try:
            self.page.insert_image(
                pymupdf.Rect(x, y, x + w, y + h), stream=data, keep_proportion=True
            )
        except Exception:
            pass

    def rule(self, y: float, color: tuple[float, float, float] = (0.82, 0.85, 0.9)) -> None:
        try:
            self.page.draw_line(
                (self.margin, y), (self.width - self.margin, y), color=color, width=0.5
            )
        except Exception:
            pass

    def save(self, target: str | Path) -> None:
        out = Path(target)
        out.parent.mkdir(parents=True, exist_ok=True)
        self.doc.save(str(out), garbage=4, deflate=True)

    def close(self) -> None:
        self.doc.close()


# ---------------------------------------------------------------- 纯文本

def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "big5", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _convert_txt(source: Path, target: Path) -> dict[str, Any]:
    data = source.read_bytes()
    if len(data) > MAX_TEXT_CHARS * 2:
        raise ConversionError("文本文件过大，请先拆分后再上传")
    text = _decode_text(data)
    canvas = Canvas()
    try:
        for line in text.splitlines():
            canvas.paragraph(line, size=11)
        canvas.save(target)
    finally:
        canvas.close()
    return {"pages": None, "engine": "内置文本排版"}


# ---------------------------------------------------------------- OOXML 公共

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P_NS = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
WP_NS = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
PKG_REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def _safe_zip_read(zf: zipfile.ZipFile, name: str) -> bytes:
    info = zf.getinfo(name)
    if info.file_size > MAX_ZIP_BYTES:
        raise ConversionError(f"文件内部数据过大（{name}）")
    return zf.read(name)


def _zip_document(source: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(source)
    except zipfile.BadZipFile as exc:
        raise ConversionError("文件不是有效的 Office / WPS 文档（不是 ZIP 容器）") from exc


def _relationships(zf: zipfile.ZipFile, rels_path: str) -> dict[str, str]:
    try:
        root = ET.fromstring(_safe_zip_read(zf, rels_path))
    except (KeyError, ET.ParseError):
        return {}
    result: dict[str, str] = {}
    for node in root.findall(PKG_REL_NS + "Relationship"):
        rel_id = node.get("Id")
        target = node.get("Target")
        if rel_id and target:
            result[rel_id] = target.lstrip("/")
    return result


def _resolve_zip_member(base: str, target: str) -> str:
    if target.startswith(("http://", "https://")):
        return ""
    if target.startswith("/"):
        return posixpath.normpath(target.lstrip("/"))
    base_dir = posixpath.dirname(base.replace("\\", "/"))
    return posixpath.normpath(posixpath.join(base_dir, target.replace("\\", "/")))


def _local_name(tag: str) -> str:
    return tag.split("}")[-1] if "}" in tag else tag


# ---------------------------------------------------------------- DOCX

def _docx_rel_target(rels: dict[str, str], rel_id: str) -> str | None:
    target = rels.get(rel_id)
    if not target:
        return None
    if target.startswith("word/"):
        return target
    return "word/" + target


def _docx_paragraph_text(node: ET.Element) -> str:
    parts: list[str] = []
    for child in node.iter():
        if child.tag == W_NS + "t":
            parts.append(child.text or "")
        elif child.tag == W_NS + "tab":
            parts.append("\t")
        elif child.tag in (W_NS + "br", W_NS + "cr"):
            parts.append("\n")
    return "".join(parts)


def _docx_style(node: ET.Element) -> tuple[float, bool, str]:
    style = ""
    ppr = node.find(W_NS + "pPr")
    if ppr is not None:
        stylenode = ppr.find(W_NS + "pStyle")
        if stylenode is not None:
            style = str(stylenode.get(W_NS + "val", ""))
        jc = ppr.find(W_NS + "jc")
        align_val = str(jc.get(W_NS + "val", "")) if jc is not None else ""
    else:
        align_val = ""
    size = 11.0
    bold = False
    heading = re.search(r"(?:Heading|heading|标题|\b)([1-6])", style)
    if style.lower().startswith("heading") or style.startswith("标题"):
        level = int(heading.group(1)) if heading else 1
        size = {1: 20.0, 2: 17.0, 3: 15.0, 4: 13.0, 5: 12.0, 6: 11.0}.get(level, 15.0)
        bold = True
    align = {"center": "center", "right": "right", "both": "left"}.get(align_val, "left")
    return size, bold, align


def _docx_images(node: ET.Element, zf: zipfile.ZipFile, rels: dict[str, str]) -> list[tuple[bytes, float]]:
    found: list[tuple[bytes, float]] = []
    seen: set[str] = set()
    for child in node.iter():
        rel_id = child.get(R_NS + "embed") or child.get(R_NS + "id")
        if not rel_id or rel_id in seen:
            continue
        seen.add(rel_id)
        member = _docx_rel_target(rels, rel_id)
        if not member or member not in zf.namelist():
            continue
        width_pt = 0.0
        extent = node.find(".//" + WP_NS + "extent")
        if extent is not None:
            try:
                width_pt = float(extent.get("cx", 0)) / 12700.0
            except (TypeError, ValueError):
                width_pt = 0.0
        try:
            found.append((_safe_zip_read(zf, member), width_pt))
        except (KeyError, ConversionError):
            continue
    return found


def _render_docx(zf: zipfile.ZipFile, target: Path) -> dict[str, Any]:
    try:
        root = ET.fromstring(_safe_zip_read(zf, "word/document.xml"))
    except (KeyError, ET.ParseError) as exc:
        raise ConversionError("Word / WPS 文档内容损坏，无法读取正文") from exc

    rels = _relationships(zf, "word/_rels/document.xml.rels")
    page_w, page_h = A4_W, A4_H
    margins = [54.0, 54.0, 54.0, 54.0]
    sect = root.find(".//" + W_NS + "sectPr")
    if sect is not None:
        pg = sect.find(W_NS + "pgSz")
        if pg is not None:
            try:
                w = float(pg.get(W_NS + "w", 0)) / 20.0
                h = float(pg.get(W_NS + "h", 0)) / 20.0
                if 200 <= w <= 3000 and 200 <= h <= 3000:
                    page_w, page_h = w, h
            except (TypeError, ValueError):
                pass
        mar = sect.find(W_NS + "pgMar")
        if mar is not None:
            values = []
            for key in ("left", "right", "top", "bottom"):
                try:
                    values.append(float(mar.get(W_NS + key, 0)) / 20.0)
                except (TypeError, ValueError):
                    values.append(54.0)
            if all(0 <= v <= 400 for v in values):
                margins = values

    canvas = Canvas(page_w, page_h, margin=min(72.0, max(18.0, min(margins[:2]))))
    total_chars = 0
    try:
        body = root.find(W_NS + "body")
        if body is None:
            raise ConversionError("Word / WPS 文档没有正文内容")
        for node in body:
            if node.tag == W_NS + "p":
                text = _docx_paragraph_text(node)
                total_chars += len(text)
                size, bold, align = _docx_style(node)
                canvas.paragraph(text, size=size, bold=bold, align=align)
                for blob, width_pt in _docx_images(node, zf, rels):
                    canvas.space(160)
                    max_w = canvas.content_width
                    w = min(max_w, width_pt or max_w)
                    canvas.image(blob, canvas.margin, canvas.y + 4, w, 150)
                    canvas.y += 156
            elif node.tag == W_NS + "tbl":
                _render_docx_table(node, zf, rels, canvas)
            if total_chars > MAX_TEXT_CHARS:
                raise ConversionError("文档文字过多，请拆分后再上传")
        if canvas.doc.page_count == 0:
            raise ConversionError("Word / WPS 文档没有可打印的内容")
        canvas.save(target)
    finally:
        canvas.close()
    return {"pages": None, "engine": "内置 Word/WPS 解析"}


def _cell_text(cell: ET.Element) -> str:
    lines = [_docx_paragraph_text(p) for p in cell.findall(W_NS + "p")]
    return " / ".join(line for line in lines if line.strip())


def _render_docx_table(node: ET.Element, zf: zipfile.ZipFile, rels: dict[str, str], canvas: Canvas) -> None:
    rows = node.findall(W_NS + "tr")
    if not rows:
        return
    first_cells = rows[0].findall(W_NS + "tc")
    count = max(1, len(first_cells))
    widths: list[float] = []
    for cell in first_cells:
        tcw = cell.find(W_NS + "tcPr/" + W_NS + "tcW")
        try:
            widths.append(float(tcw.get(W_NS + "w", 0)) / 20.0)
        except (AttributeError, TypeError, ValueError):
            widths.append(0.0)
    avail = canvas.content_width
    if sum(widths) <= 0:
        widths = [avail / count] * count
    elif sum(widths) != avail:
        factor = avail / sum(widths)
        widths = [w * factor for w in widths]

    for row_index, row in enumerate(rows):
        cells = row.findall(W_NS + "tc")
        text_lines = [wrap_text(_cell_text(cell), max(20.0, widths[i] - 8), 9.5) for i, cell in enumerate(cells)]
        height = max(16.0, max(len(lines) for lines in text_lines) * 14.0 + 8)
        canvas.space(height + 4)
        top = canvas.y
        x = canvas.margin
        for i, cell in enumerate(cells):
            w = widths[i] if i < len(widths) else avail / max(1, len(cells))
            try:
                canvas.page.draw_rect(
                    pymupdf.Rect(x, top, x + w, top + height), color=(0.78, 0.81, 0.86), width=0.5
                )
            except Exception:
                pass
            for line_index, line in enumerate(text_lines[i]):
                canvas.text(x + 4, top + 12 + line_index * 14, line, 9.5, bold=row_index == 0)
            x += w
        canvas.y = top + height + 2


# ---------------------------------------------------------------- XLSX

def _col_index(ref: str) -> int:
    match = re.match(r"([A-Z]+)", str(ref or "").upper())
    if not match:
        return 0
    value = 0
    for char in match.group(1):
        value = value * 26 + (ord(char) - 64)
    return value - 1


def _shared_strings(zf: zipfile.ZipFile) -> list[str]:
    try:
        root = ET.fromstring(_safe_zip_read(zf, "xl/sharedStrings.xml"))
    except (KeyError, ET.ParseError):
        return []
    result = []
    for si in root:
        result.append("".join(node.text or "" for node in si.iter() if _local_name(node.tag) == "t"))
    return result


def _xlsx_sheets(zf: zipfile.ZipFile) -> list[tuple[str, str]]:
    names = zf.namelist()
    try:
        root = ET.fromstring(_safe_zip_read(zf, "xl/workbook.xml"))
        rels = _relationships(zf, "xl/_rels/workbook.xml.rels")
        sheets: list[tuple[str, str]] = []
        for node in root.iter():
            if _local_name(node.tag) != "sheet":
                continue
            name = node.get("name", "工作表")
            rel_id = node.get(R_NS + "id", "")
            target = rels.get(rel_id, "")
            member = _resolve_zip_member("xl/workbook.xml", target) if target else ""
            if member in names:
                sheets.append((name, member))
        if sheets:
            return sheets
    except (KeyError, ET.ParseError):
        pass
    return [
        (f"工作表{index + 1}", name)
        for index, name in enumerate(sorted(n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)))
    ]


def _cell_value(node: ET.Element, shared: list[str]) -> str:
    cell_type = node.get("t", "")
    if cell_type == "inlineStr":
        return "".join(t.text or "" for t in node.iter() if _local_name(t.tag) == "t")
    value_node = None
    for child in node:
        if _local_name(child.tag) == "v":
            value_node = child
            break
    value = str(value_node.text or "") if value_node is not None else ""
    if cell_type == "s":
        try:
            return shared[int(value)]
        except (ValueError, IndexError):
            return ""
    if cell_type == "b":
        return "TRUE" if value == "1" else "FALSE"
    return value


def _render_xlsx(zf: zipfile.ZipFile, target: Path) -> dict[str, Any]:
    shared = _shared_strings(zf)
    sheets = _xlsx_sheets(zf)
    if not sheets:
        raise ConversionError("Excel / WPS 表格里没有找到工作表")

    canvas = Canvas(842.0, 595.28, margin=36.0)
    chars = 0
    try:
        for sheet_index, (sheet_name, member) in enumerate(sheets):
            if sheet_index:
                canvas._new_page()
            try:
                root = ET.fromstring(_safe_zip_read(zf, member))
            except (KeyError, ET.ParseError):
                continue
            canvas.paragraph(sheet_name, size=15, bold=True, gap=8)
            grid: dict[tuple[int, int], str] = {}
            max_col = 0
            for row_node in root.iter():
                if _local_name(row_node.tag) != "row":
                    continue
                for cell in row_node:
                    if _local_name(cell.tag) != "c":
                        continue
                    row_no = int(re.search(r"(\d+)", cell.get("r", "0")).group(1)) if re.search(r"(\d+)", cell.get("r", "0")) else 0
                    col = _col_index(cell.get("r", ""))
                    value = _cell_value(cell, shared)
                    chars += len(value)
                    if value:
                        grid[(row_no, col)] = value
                        max_col = max(max_col, col)
            if chars > MAX_TEXT_CHARS:
                raise ConversionError("表格内容过多，请拆分后再上传")

            max_row = max((row for row, _ in grid), default=0)
            if max_row == 0:
                canvas.paragraph("（空工作表）", size=10)
                continue
            widths: list[float] = []
            for col in range(max_col + 1):
                longest = max((len(grid.get((row, col), "")) for row in range(1, min(max_row, 500) + 1)), default=4)
                widths.append(min(180.0, max(52.0, longest * 7.2 + 12)))
            avail = canvas.content_width
            if sum(widths) > avail:
                factor = avail / sum(widths)
                widths = [w * factor for w in widths]

            header_rows = 0
            for row in range(1, max_row + 1):
                row_height = 20.0
                canvas.space(row_height + 2)
                top = canvas.y
                x = canvas.margin
                for col in range(max_col + 1):
                    value = grid.get((row, col), "")
                    w = widths[col]
                    if value:
                        lines = wrap_text(value, w - 8, 9)
                        canvas.text(x + 4, top + 13, lines[0], 9, bold=row == 1)
                    try:
                        canvas.page.draw_rect(
                            pymupdf.Rect(x, top, x + w, top + row_height),
                            color=(0.84, 0.86, 0.9), width=0.4,
                        )
                    except Exception:
                        pass
                    x += w
                canvas.y = top + row_height
                header_rows += 1
                if canvas.y > canvas.height - canvas.margin - row_height:
                    canvas._new_page()
        if canvas.doc.page_count == 0:
            raise ConversionError("Excel / WPS 表格没有可打印的内容")
        canvas.save(target)
    finally:
        canvas.close()
    return {"pages": None, "engine": "内置 Excel/WPS 解析"}


def _render_xls(source: Path, target: Path) -> dict[str, Any]:
    """Excel 97-2003（含 WPS 的 .et）纯 Python 兜底，不需要装 Office。"""

    try:
        import xlrd  # type: ignore
    except ImportError as exc:  # pragma: no cover - 打包时已内置
        raise ConversionError("缺少 XLS 解析组件") from exc
    try:
        book = xlrd.open_workbook(str(source), on_demand=True)
    except Exception as exc:
        raise ConversionError(f"无法读取 Excel / WPS 老版表格：{exc}") from exc

    canvas = Canvas(842.0, 595.28, margin=36.0)
    try:
        for sheet_index, sheet in enumerate(book.sheets()):
            if sheet_index:
                canvas._new_page()
            canvas.paragraph(sheet.name, size=15, bold=True, gap=8)
            grid: dict[tuple[int, int], str] = {}
            for row in range(min(sheet.nrows, 5000)):
                for col in range(min(sheet.ncols, 80)):
                    value = sheet.cell_value(row, col)
                    if isinstance(value, float) and value.is_integer():
                        value = int(value)
                    text = str(value).strip()
                    if text:
                        grid[(row + 1, col)] = text
            max_row = max((r for r, _ in grid), default=0)
            max_col = max((c for _, c in grid), default=-1)
            if not max_row:
                canvas.paragraph("（空工作表）", size=10)
                continue
            widths = [
                min(180.0, max(52.0, max((len(grid.get((r, c), "")) for r in range(1, min(max_row, 500) + 1)), default=4) * 7.2 + 12))
                for c in range(max_col + 1)
            ]
            avail = canvas.content_width
            if sum(widths) > avail:
                factor = avail / sum(widths)
                widths = [w * factor for w in widths]
            for row in range(1, max_row + 1):
                canvas.space(22)
                top = canvas.y
                x = canvas.margin
                for col in range(max_col + 1):
                    value = grid.get((row, col), "")
                    w = widths[col]
                    if value:
                        canvas.text(x + 4, top + 13, wrap_text(value, w - 8, 9)[0], 9, bold=row == 1)
                    try:
                        canvas.page.draw_rect(
                            pymupdf.Rect(x, top, x + w, top + 20), color=(0.84, 0.86, 0.9), width=0.4
                        )
                    except Exception:
                        pass
                    x += w
                canvas.y = top + 20
        canvas.save(target)
    finally:
        canvas.close()
    return {"pages": None, "engine": "内置 XLS 解析"}


# ---------------------------------------------------------------- PPTX

def _pptx_slides(zf: zipfile.ZipFile) -> list[str]:
    names = zf.namelist()
    try:
        root = ET.fromstring(_safe_zip_read(zf, "ppt/presentation.xml"))
        rels = _relationships(zf, "ppt/_rels/presentation.xml.rels")
        slides: list[str] = []
        for node in root.iter():
            if _local_name(node.tag) != "sldId":
                continue
            target = rels.get(node.get(R_NS + "id", ""), "")
            member = _resolve_zip_member("ppt/presentation.xml", target) if target else ""
            if member in names:
                slides.append(member)
        if slides:
            return slides
    except (KeyError, ET.ParseError):
        pass
    return sorted(n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n))


def _pptx_shape_rect(node: ET.Element, default: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    xfrm = None
    for child in node.iter():
        if _local_name(child.tag) == "xfrm":
            xfrm = child
            break
    if xfrm is None:
        return default
    try:
        off = next(c for c in xfrm if _local_name(c.tag) == "off")
        ext = next(c for c in xfrm if _local_name(c.tag) == "ext")
        x = float(off.get("x", 0)) / 12700.0
        y = float(off.get("y", 0)) / 12700.0
        w = float(ext.get("cx", 0)) / 12700.0
        h = float(ext.get("cy", 0)) / 12700.0
        if 0 < w < 5000 and 0 < h < 5000:
            return x, y, w, h
    except (StopIteration, TypeError, ValueError):
        pass
    return default


def _pptx_text(node: ET.Element) -> list[tuple[str, float, str, str]]:
    """返回 (文字, 字号, 颜色, 对齐) 列表。"""

    result: list[tuple[str, float, str, str]] = []
    for para in node.iter():
        if _local_name(para.tag) != "p":
            continue
        align = "left"
        ppr = next((c for c in para if _local_name(c.tag) == "pPr"), None)
        if ppr is not None:
            align = {"ctr": "center", "r": "right", "just": "left"}.get(str(ppr.get("algn", "")), "left")
        chunks: list[str] = []
        size = 18.0
        color = (0.1, 0.1, 0.1)
        for child in para.iter():
            name = _local_name(child.tag)
            if name == "t":
                chunks.append(child.text or "")
            elif name == "rPr":
                try:
                    value = float(child.get("sz", 0)) / 100.0
                    if 4 <= value <= 200:
                        size = value
                except (TypeError, ValueError):
                    pass
                for sub in child.iter():
                    if _local_name(sub.tag) == "srgbClr":
                        hex_color = str(sub.get("val", "000000"))
                        try:
                            color = tuple(int(hex_color[i:i + 2], 16) / 255 for i in (0, 2, 4))
                        except ValueError:
                            pass
        text = "".join(chunks)
        if text.strip():
            result.append((text, size, color, align))
    return result


def _render_pptx(zf: zipfile.ZipFile, target: Path) -> dict[str, Any]:
    slides = _pptx_slides(zf)
    if not slides:
        raise ConversionError("PPT / WPS 演示里没有找到幻灯片")
    width, height = A4_W * 1.333, A4_H
    try:
        pres = ET.fromstring(_safe_zip_read(zf, "ppt/presentation.xml"))
        sldsz = next(n for n in pres if _local_name(n.tag) == "sldSz")
        w = float(sldsz.get("cx", 0)) / 12700.0
        h = float(sldsz.get("cy", 0)) / 12700.0
        if 200 <= w <= 3000 and 200 <= h <= 3000:
            width, height = w, h
    except (KeyError, ET.ParseError, StopIteration, TypeError, ValueError):
        pass

    canvas = Canvas(width, height, margin=18.0)
    try:
        for slide_index, member in enumerate(slides):
            if slide_index:
                canvas._new_page()
            try:
                root = ET.fromstring(_safe_zip_read(zf, member))
            except (KeyError, ET.ParseError):
                continue
            rels_path = posixpath.join(
                posixpath.dirname(member), "_rels", posixpath.basename(member) + ".rels"
            )
            rels = _relationships(zf, rels_path)
            for node in root.iter():
                name = _local_name(node.tag)
                if name not in ("sp", "pic"):
                    continue
                rect = _pptx_shape_rect(node, (36.0, 36.0, width - 72.0, height - 72.0))
                x, y, w, h = rect
                inserted = False
                if name == "pic":
                    for child in node.iter():
                        rel_id = child.get(R_NS + "embed")
                        if not rel_id:
                            continue
                        target_name = rels.get(rel_id, "")
                        member_path = _resolve_zip_member(member, target_name) if target_name else ""
                        if member_path in zf.namelist():
                            try:
                                canvas.image(_safe_zip_read(zf, member_path), x, y, w, h)
                                inserted = True
                            except (KeyError, ConversionError):
                                pass
                        break
                if inserted:
                    continue
                for text, size, color, align in _pptx_text(node):
                    lines = wrap_text(text, w - 6, size)
                    for line_index, line in enumerate(lines):
                        if not line:
                            continue
                        if align == "center":
                            tx = x + (w - _text_width(line, size)) / 2
                        elif align == "right":
                            tx = x + w - _text_width(line, size)
                        else:
                            tx = x
                        canvas.text(tx, y + size + line_index * size * 1.3, line, size, color=color)
        if canvas.doc.page_count == 0:
            raise ConversionError("PPT / WPS 演示没有可打印的内容")
        canvas.save(target)
    finally:
        canvas.close()
    return {"pages": None, "engine": "内置 PPT/WPS 解析"}


def _render_generic_zip(zf: zipfile.ZipFile, target: Path) -> dict[str, Any]:
    """WPS 私有格式未能识别时的兜底：抽取 XML 里的全部文字。"""

    lines: list[str] = []
    for name in zf.namelist():
        if not name.lower().endswith(".xml"):
            continue
        try:
            root = ET.fromstring(_safe_zip_read(zf, name))
        except (ET.ParseError, ConversionError):
            continue
        for node in root.iter():
            if _local_name(node.tag) in ("t", "text") and node.text and node.text.strip():
                lines.append(node.text.strip())
        if sum(len(line) for line in lines) > MAX_TEXT_CHARS:
            break
    if not lines:
        raise ConversionError("无法识别这个 WPS 文档的内部结构，请在 WPS 里另存为 docx/xlsx/pptx 后重试")
    canvas = Canvas()
    try:
        for line in lines:
            canvas.paragraph(line, size=10.5)
        canvas.save(target)
    finally:
        canvas.close()
    return {"pages": None, "engine": "WPS 通用文字提取"}


def _convert_ooxml(source: Path, target: Path, suffix: str) -> dict[str, Any]:
    zf = _zip_document(source)
    try:
        names = zf.namelist()
        if suffix in WORD_SUFFIXES or "word/document.xml" in names:
            return _render_docx(zf, target)
        if suffix in EXCEL_SUFFIXES or "xl/workbook.xml" in names:
            return _render_xlsx(zf, target)
        if suffix in PPT_SUFFIXES or "ppt/presentation.xml" in names:
            return _render_pptx(zf, target)
        return _render_generic_zip(zf, target)
    finally:
        zf.close()


# ---------------------------------------------------------------- 外部转换器

_SOFFICE_HINTS = (
    r"C:\Program Files\LibreOffice\program\soffice.exe",
    r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    r"C:\Program Files\LibreOffice 7\program\soffice.exe",
)
_GS_HINTS = (
    r"C:\Program Files\gs\gswin64c.exe",
    r"C:\Program Files (x86)\gs\gswin32c.exe",
    r"C:\Program Files\Ghostscript\gswin64c.exe",
)


def _find_external(executables: Iterable[str], hints: Iterable[str]) -> str | None:
    for name in executables:
        found = shutil.which(name)
        if found:
            return found
    for hint in hints:
        if os.path.isfile(hint):
            return hint
    return None


def soffice_path() -> str | None:
    return _find_external(("soffice.exe", "soffice"), _SOFFICE_HINTS)


def ghostscript_path() -> str | None:
    return _find_external(("gswin64c.exe", "gswin32c.exe", "gs.exe", "gs"), _GS_HINTS)


def _run_external(cmd: list[str], timeout: int = 180) -> None:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        cmd, capture_output=True, timeout=timeout, env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).decode("utf-8", errors="replace").strip()[-500:]
        raise ConversionError(f"外部转换程序失败：{detail or '未知错误'}")


def _convert_with_soffice(source: Path, target: Path) -> dict[str, Any]:
    exe = soffice_path()
    if not exe:
        raise ConversionError("没有找到 LibreOffice")
    with tempfile.TemporaryDirectory(prefix="file-print-lo-") as tmp:
        profile = Path(tmp) / "profile"
        cmd = [
            exe, f"-env:UserInstallation={profile.as_uri()}", "--headless", "--norestore",
            "--convert-to", "pdf", "--outdir", tmp, str(source),
        ]
        _run_external(cmd)
        produced = next((Path(tmp) / name for name in os.listdir(tmp) if name.lower().endswith(".pdf")), None)
        if produced is None or produced.stat().st_size <= 0:
            raise ConversionError("LibreOffice 没有生成 PDF，可能是源文件损坏或格式不受支持")
        shutil.copyfile(produced, target)
    return {"pages": None, "engine": "LibreOffice 转换"}


def _convert_with_gs(source: Path, target: Path) -> dict[str, Any]:
    exe = ghostscript_path()
    if not exe:
        raise ConversionError("没有找到 Ghostscript")
    cmd = [
        exe, "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-dQUIET",
        "-sDEVICE=pdfwrite", f"-sOutputFile={target}", str(source),
    ]
    _run_external(cmd)
    if not target.exists() or target.stat().st_size <= 0:
        raise ConversionError("Ghostscript 没有生成 PDF")
    return {"pages": None, "engine": "Ghostscript 转换"}


def _com_application(prog_ids: Iterable[str]) -> tuple[Any, Any, str] | None:
    """通过项目已有的 pythonnet 调 COM；返回 (app, Marshal, progid)。"""

    try:
        import clr  # noqa: F401  pythonnet
        from System import Activator, Type
        from System.Runtime.InteropServices import Marshal
    except Exception:
        return None
    for prog_id in prog_ids:
        try:
            com_type = Type.GetTypeFromProgID(prog_id)
            if com_type is None:
                continue
            app = Activator.CreateInstance(com_type)
            if app is not None:
                return app, Marshal, prog_id
        except Exception:
            continue
    return None


def _release_com(marshal: Any, *objects: Any) -> None:
    for obj in objects:
        try:
            if obj is not None:
                marshal.ReleaseComObject(obj)
        except Exception:
            pass


def _convert_with_com(source: Path, target: Path, suffix: str) -> dict[str, Any]:
    """调用本机已有的 Word / Excel / PowerPoint / WPS 导出 PDF。"""

    if suffix in WORD_SUFFIXES:
        prog_ids = ("KWPS.Application", "Word.Application")
    elif suffix in EXCEL_SUFFIXES:
        prog_ids = ("KET.Application", "Excel.Application")
    else:
        prog_ids = ("KWPP.Application", "PowerPoint.Application")
    holder = _com_application(prog_ids)
    if holder is None:
        raise ConversionError("这台电脑没有可用的 Word / WPS / Office 程序")
    app, marshal, prog_id = holder
    document = None
    try:
        try:
            app.Visible = False
        except Exception:
            pass
        try:
            app.DisplayAlerts = 0 if suffix in WORD_SUFFIXES else False
        except Exception:
            pass
        if suffix in WORD_SUFFIXES:
            document = app.Documents.Open(str(source), False, True)
            document.ExportAsFixedFormat(str(target), 17)
            document.Close(0)
        elif suffix in EXCEL_SUFFIXES:
            document = app.Workbooks.Open(str(source), 0, True)
            document.ExportAsFixedFormat(0, str(target))
            document.Close(False)
        else:
            document = app.Presentations.Open(str(source), 0, 0, 0)
            document.SaveAs(str(target), 32)
            document.Close()
        if not target.exists() or target.stat().st_size <= 0:
            raise ConversionError(f"{prog_id} 没有生成 PDF")
    except ConversionError:
        raise
    except Exception as exc:
        raise ConversionError(f"{prog_id} 转换失败：{exc}") from exc
    finally:
        try:
            app.Quit()
        except Exception:
            pass
        _release_com(marshal, document, app)
    return {"pages": None, "engine": f"{prog_id} 导出"}


# ---------------------------------------------------------------- 预览图兜底

_PREVIEW_MARKERS = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"II*\x00", b"MM\x00*", b"BM")


def _extract_preview(data: bytes, target: Path) -> bool:
    """从 EPS / AI / CDR 中找内嵌位图预览（很多导出默认带）。"""

    offsets: list[int] = []
    for marker in _PREVIEW_MARKERS:
        start = 0
        while len(offsets) < 24:
            index = data.find(marker, start)
            if index < 0:
                break
            offsets.append(index)
            start = index + 1

    best: tuple[int, bytes] | None = None
    for offset in offsets:
        try:
            image = Image.open(io.BytesIO(data[offset:]))
            image.load()
            if image.width < 32 or image.height < 32:
                continue
            pixels = image.width * image.height
            if best is None or pixels > best[0]:
                buffer = io.BytesIO()
                image.convert("RGB").save(buffer, format="PNG")
                best = (pixels, buffer.getvalue())
        except Exception:
            continue
    if best is None:
        return False
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as handle:
        handle.write(best[1])
        preview = Path(handle.name)
    try:
        images.convert_image(preview, target)
    finally:
        preview.unlink(missing_ok=True)
    return True


def _convert_vector(source: Path, target: Path, suffix: str) -> dict[str, Any]:
    if source.stat().st_size > 200 * 1024 * 1024:
        raise ConversionError("矢量文件超过 200MB，请先压缩或另存为 PDF 后重试")
    data = source.read_bytes()
    if suffix == ".ai":
        header = data[:65536]
        if b"%PDF-" in header:  # Illustrator 默认保存的 AI 本身就是 PDF
            target.write_bytes(data)
            return {"pages": None, "engine": "AI 内置 PDF"}
    if suffix in (".ai", ".eps"):
        try:
            return _convert_with_gs(source, target)
        except ConversionError:
            if _extract_preview(data, target):
                return {"pages": None, "engine": "内嵌预览图"}
            raise ConversionError(
                "这份 EPS / AI 需要 Ghostscript 才能精确转换；"
                "请安装 Ghostscript，或在导出时勾选「包含预览图像」后重试"
            )
    if suffix == ".cdr":
        try:
            return _convert_with_soffice(source, target)
        except ConversionError:
            if _extract_preview(data, target):
                return {"pages": None, "engine": "内嵌预览图"}
            raise ConversionError(
                "CDR 需要 LibreOffice（免费）或 CorelDRAW 才能转换；"
                "请安装后重试，或在 CorelDRAW 里另存为 PDF"
            )
    if _extract_preview(data, target):
        return {"pages": None, "engine": "内嵌预览图"}
    raise ConversionError("无法识别这个矢量文件的内容")


# ---------------------------------------------------------------- 总入口

def convert_document(source: str | Path, target: str | Path, display_name: str) -> dict[str, Any]:
    """把任意支持的非 PDF / 非普通图片文件转成 PDF。"""

    source = Path(source)
    target = Path(target)
    suffix = Path(display_name).suffix.lower()
    if suffix in images.IMAGE_SUFFIXES or suffix in RASTER_EXTRA_SUFFIXES:
        result = images.convert_image(source, target)
        result["engine"] = "PSD 合成" if suffix == ".psd" else "内置图片解码"
        return result
    if suffix == ".pdf":
        shutil.copyfile(source, target)
        return {"pages": None, "engine": "原样 PDF"}
    if suffix in VECTOR_SUFFIXES:
        return _convert_vector(source, target, suffix)
    if suffix in TEXT_SUFFIXES:
        return _convert_txt(source, target)

    # Office / WPS：老二进制格式优先用本机 Office / WPS / LibreOffice，
    # ZIP 容器（docx/xlsx/pptx 多数情况）优先内置解析，速度快且不弹窗。
    if _looks_like_zip(source):
        try:
            return _convert_ooxml(source, target, suffix)
        except ConversionError as exc:
            if suffix not in (".doc", ".xls", ".ppt", ".wps", ".et", ".dps"):
                raise
            first_error = exc
        if suffix in (".xls", ".ett"):
            try:
                return _render_xls(source, target)
            except ConversionError:
                pass
        try:
            return _convert_with_com(source, target, suffix)
        except ConversionError:
            try:
                return _convert_with_soffice(source, target)
            except ConversionError:
                raise first_error

    if suffix in (".xls", ".ett"):
        try:
            return _render_xls(source, target)
        except ConversionError:
            pass

    try:
        return _convert_with_com(source, target, suffix)
    except ConversionError:
        try:
            return _convert_with_soffice(source, target)
        except ConversionError as exc:
            label = {
                **{s: "Word / WPS 文档" for s in WORD_SUFFIXES},
                **{s: "Excel / WPS 表格" for s in EXCEL_SUFFIXES},
                **{s: "PPT / WPS 演示" for s in PPT_SUFFIXES},
            }.get(suffix, "文档")
            raise ConversionError(
                f"无法读取这份{label}：请在本机安装 Word/WPS 或 LibreOffice，"
                f"或者先另存为 docx/xlsx/pptx 再上传（{exc}）"
            ) from exc


def _looks_like_zip(source: Path) -> bool:
    try:
        with source.open("rb") as handle:
            return handle.read(4) == b"PK\x03\x04"
    except OSError:
        return False
