"""PDF 拼版核心。

本模块只依赖 PyMuPDF，不依赖 Flask，也不保存任何全局状态。
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any, Iterable

import pymupdf

MM_TO_PT = 72.0 / 25.4
_PAPER_SIZES = {
    "a3": (841.89, 1190.55),
    "a4": (595.28, 841.89),
    "a5": (419.53, 595.28),
    "a6": (297.64, 419.53),
    "b5": (498.90, 708.66),
    "letter": (612.0, 792.0),
}
_GRIDS = {1: (1, 1), 2: (1, 2), 4: (2, 2), 6: (2, 3), 9: (3, 3)}
# 同一种「每张几页」允许的候选网格：A3 双页要左右并排，A4 双页要上下叠放，
# 不能写死成一种。默认顺序按纵向纸张习惯排列，实际使用时再按纸张方向重排。
_GRID_CANDIDATES: dict[int, tuple[tuple[int, int], ...]] = {
    1: ((1, 1),),
    2: ((1, 2), (2, 1)),
    4: ((2, 2),),
    6: ((2, 3), (3, 2)),
    9: ((3, 3),),
}
# 换方向/换网格只有放大超过这个比例才采纳，避免几乎持平时来回跳。
_LAYOUT_GAIN = 0.02


def _as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() not in {"", "0", "false", "off", "no", "none"}
    return bool(value)


def _as_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def parse_page_ranges(spec: str, page_count: int) -> list[int]:
    """解析页码范围，返回去重、保序的 0-based 页号列表。

    空字符串代表全部页面；非法片段会被忽略。若整段文本没有任何可识别
    的页码片段，则按空字符串处理并返回全部页面。
    """

    count = max(0, _as_int(page_count, 0))
    if count == 0:
        return []
    if spec is None:
        return list(range(count))
    if not isinstance(spec, str):
        spec = str(spec)
    text = spec.strip()
    if not text:
        return list(range(count))

    result: list[int] = []
    seen: set[int] = set()
    recognized = False

    for raw_part in text.split(","):
        part = raw_part.strip()
        if not part:
            continue

        start: int | None = None
        end: int | None = None

        single_match = re.fullmatch(r"(\d+)", part)
        range_match = re.fullmatch(r"(\d*)\s*-\s*(\d*)", part)

        if single_match:
            recognized = True
            number = int(single_match.group(1))
            if 1 <= number <= count:
                start = end = number
        elif range_match and (range_match.group(1) or range_match.group(2)):
            recognized = True
            left, right = range_match.groups()
            start = int(left) if left else 1
            end = int(right) if right else count
            start = max(1, min(count, start))
            end = max(1, min(count, end))
            if start > end:
                start = end = None
        else:
            continue

        if start is None or end is None:
            continue

        for page_number in range(start, end + 1):
            zero_based = page_number - 1
            if zero_based not in seen:
                seen.add(zero_based)
                result.append(zero_based)

    if not recognized:
        return list(range(count))
    return result


def nup_grid(nup: int) -> tuple[int, int]:
    """返回 (列数, 行数)。"""

    try:
        key = int(nup)
    except (TypeError, ValueError) as exc:
        raise ValueError("每张页数必须是 1、2、4、6 或 9") from exc
    if key not in _GRIDS:
        raise ValueError("每张页数必须是 1、2、4、6 或 9")
    return _GRIDS[key]


def paper_size(paper: str, orientation: str) -> tuple[float, float]:
    """返回纸张尺寸（点）。auto 使用 A4 纵向作为无源文件时的默认值。"""

    key = str(paper or "A4").strip().lower()
    if key == "auto":
        key = "a4"
    if key not in _PAPER_SIZES:
        raise ValueError("不支持的纸张类型")
    width, height = _PAPER_SIZES[key]
    if str(orientation or "").strip().lower() == "landscape":
        width, height = height, width
    return float(width), float(height)


def grid_options(nup: int, sheet_width: float, sheet_height: float) -> tuple[tuple[int, int], ...]:
    """按纸张方向返回可用的网格候选，第一个是优先方案。

    横向纸张优先「列多」（左右并排），纵向纸张优先「行多」（上下叠放）。
    """

    try:
        key = int(nup)
    except (TypeError, ValueError) as exc:
        raise ValueError("每张页数必须是 1、2、4、6 或 9") from exc
    if key not in _GRID_CANDIDATES:
        raise ValueError("每张页数必须是 1、2、4、6 或 9")
    options = list(_GRID_CANDIDATES[key])
    if len(options) > 1:
        landscape = float(sheet_width) > float(sheet_height)
        options.sort(key=lambda grid: grid[0] - grid[1], reverse=landscape)
    return tuple(options)


def _cell_scale(
    sheet_width: float,
    sheet_height: float,
    cols: int,
    rows: int,
    margin: float,
    gutter: float,
    page_width: float,
    page_height: float,
) -> float:
    """估算该纸向 + 网格下页面能被放大的倍数，0 表示放不下。"""

    if page_width <= 0 or page_height <= 0:
        return 0.0
    available_width = float(sheet_width) - margin * 2.0 - gutter * (cols - 1)
    available_height = float(sheet_height) - margin * 2.0 - gutter * (rows - 1)
    if available_width <= 1.0 or available_height <= 1.0:
        return 0.0
    return min(available_width / cols / page_width, available_height / rows / page_height)


def resolve_layout(
    nup: int,
    paper: str,
    orientation: str,
    margin: float,
    gutter: float,
    page_width: float,
    page_height: float,
) -> tuple[float, float, int, int]:
    """决定成品纸张尺寸与网格，返回 (宽, 高, 列数, 行数)。

    方向为 auto 时同时尝试纵/横，选择页面放大倍数最大的组合；参数量级接近
    时保持纵向（文档常见形态），避免预览无故翻转。
    """

    key = str(paper or "A4").strip().lower()
    if key == "auto":
        key = "a4"
        sizes = [(float(page_width), float(page_height))]
    elif key in _PAPER_SIZES:
        sizes = [_PAPER_SIZES[key]]
    else:
        raise ValueError("不支持的纸张类型")

    wanted = str(orientation or "auto").strip().lower()
    sheets: list[tuple[float, float]] = []
    for width, height in sizes:
        portrait = (float(width), float(height))
        landscape = (float(height), float(width))
        if wanted == "portrait":
            sheets.append(portrait)
        elif wanted == "landscape":
            sheets.append(landscape)
        else:
            sheets.extend([portrait, landscape])

    best: tuple[float, float, int, int] | None = None
    best_scale = 0.0
    for sheet_width, sheet_height in sheets:
        for cols, rows in grid_options(nup, sheet_width, sheet_height):
            scale = _cell_scale(
                sheet_width,
                sheet_height,
                cols,
                rows,
                margin,
                gutter,
                page_width,
                page_height,
            )
            if scale <= 0.0:
                continue
            if best is None or scale > best_scale * (1.0 + _LAYOUT_GAIN):
                best = (float(sheet_width), float(sheet_height), cols, rows)
                best_scale = scale

    if best is None:
        raise ValueError("纸张边距或装订线过大，没有可拼版区域")
    return best


def _normalize_opts(opts: dict[str, Any] | None) -> dict[str, Any]:
    source = opts if isinstance(opts, dict) else {}
    page_numbers = source.get("page_numbers")
    if not isinstance(page_numbers, dict):
        page_numbers = {}
    watermark = source.get("watermark")
    if not isinstance(watermark, dict):
        watermark = {}
    sheet_numbers = source.get("sheet_numbers")
    if not isinstance(sheet_numbers, dict):
        sheet_numbers = {}

    nup = _as_int(source.get("nup", 1), 1)
    if nup not in _GRIDS:
        nup = 1
    booklet = _as_bool(source.get("booklet", False), False)
    if booklet:
        nup = 2
    paper = str(source.get("paper", "A4") or "A4").strip()
    if paper.lower() not in set(_PAPER_SIZES) | {"auto"}:
        paper = "A4"
    if booklet:
        paper = "A3"
    orientation = str(source.get("orientation", "auto") or "auto").strip().lower()
    if orientation not in {"auto", "portrait", "landscape"}:
        orientation = "auto"
    if booklet:
        orientation = "landscape"
    order = str(source.get("order", "z") or "z").strip().lower()
    if order not in {"z", "n"}:
        order = "z"
    scale = str(source.get("scale", "fit") or "fit").strip().lower()
    if scale not in {"fit", "fill"}:
        scale = "fit"
    break_between_files = _as_bool(source.get("break_between_files", True), True)
    if booklet:
        break_between_files = True
    back_rotation = _as_int(source.get("booklet_back_rotation", 0), 0)
    if not booklet or back_rotation not in {0, 180}:
        back_rotation = 0
    booklet_binding = str(
        source.get("booklet_binding", "left") or "left"
    ).strip().lower()
    if not booklet or booklet_binding not in {"left", "right"}:
        booklet_binding = "left"

    margin = max(0.0, min(200.0, _as_float(source.get("margin_mm", 8.0), 8.0)))
    gutter = max(0.0, min(100.0, _as_float(source.get("gutter_mm", 4.0), 4.0)))

    page_start = _as_int(page_numbers.get("start", 1), 1)
    page_format = str(page_numbers.get("format", "{n}/{total}") or "{n}/{total}")
    watermark_text = str(watermark.get("text", "仅供内部使用") or "")
    sheet_format = str(
        sheet_numbers.get("format", "第 {n} 张 / 共 {total} 张")
        or "第 {n} 张 / 共 {total} 张"
    )

    return {
        "booklet": booklet,
        "nup": nup,
        "paper": paper,
        "orientation": orientation,
        "margin_mm": margin,
        "gutter_mm": gutter,
        "order": order,
        "scale": scale,
        "break_between_files": break_between_files,
        "booklet_back_rotation": back_rotation,
        "booklet_binding": booklet_binding,
        "center": _as_bool(source.get("center", True), True),
        "border": _as_bool(source.get("border", False), False),
        "page_numbers": {
            "enabled": _as_bool(page_numbers.get("enabled", False), False),
            "start": page_start,
            "format": page_format,
            "size": max(4.0, min(72.0, _as_float(page_numbers.get("size", 8), 8))),
        },
        "watermark": {
            "enabled": _as_bool(watermark.get("enabled", False), False),
            "text": watermark_text,
            "opacity": max(0.0, min(1.0, _as_float(watermark.get("opacity", 0.12), 0.12))),
            "size": max(4.0, min(300.0, _as_float(watermark.get("size", 48), 48))),
            "angle": _as_int(watermark.get("angle", 45), 45),
        },
        "sheet_numbers": {
            "enabled": _as_bool(sheet_numbers.get("enabled", False), False),
            "format": sheet_format,
            "size": max(4.0, min(36.0, _as_float(sheet_numbers.get("size", 8), 8))),
        },
    }


def is_booklet(opts: dict[str, Any] | None) -> bool:
    """Return True when the normalized options request saddle-stitch booklet."""

    return bool(_normalize_opts(opts).get("booklet", False))


def _item_pages(doc: pymupdf.Document, spec: Any) -> list[int]:
    return parse_page_ranges("" if spec is None else str(spec), doc.page_count)


def _is_image_item(item: dict[str, Any]) -> bool:
    return str(item.get("kind", "pdf") or "pdf").strip().lower() == "image"


def _group_pages(
    page_groups: list[list[Any]],
    image_flags: list[bool],
    break_between_files: bool,
) -> list[list[Any]]:
    """PDF 条目独占组；连续图片条目共享一组，可跨多张纸连续拼排。"""

    if not break_between_files:
        combined = [page for group in page_groups for page in group]
        return [combined] if combined else []

    groups: list[list[Any]] = []
    current_is_image = False
    for group, is_image in zip(page_groups, image_flags):
        if not group:
            continue
        if is_image and groups and current_is_image:
            groups[-1].extend(group)
            continue
        groups.append(list(group))
        current_is_image = is_image
    return groups


def _booklet_sheet_sources(
    group: list[tuple[pymupdf.Document, int, int]],
    binding: str = "left",
) -> list[list[tuple[pymupdf.Document, int, int] | None]]:
    """生成一个文件的骑马钉页序；None 表示补白格。"""

    padded = group + [None] * ((-len(group)) % 4)
    total = len(padded)
    sheets: list[list[tuple[pymupdf.Document, int, int] | None]] = []
    for sheet_index in range(total // 4):
        left_front = total - 2 * sheet_index
        right_front = 2 * sheet_index + 1
        left_back = 2 * sheet_index + 2
        right_back = total - 2 * sheet_index - 1
        sheets.append([padded[left_front - 1], padded[right_front - 1]])
        sheets.append([padded[left_back - 1], padded[right_back - 1]])
    if binding == "right":
        sheets = [list(reversed(sheet)) for sheet in sheets]
    return sheets


def _sheet_count(
    page_groups: list[list[Any]],
    image_flags: list[bool],
    nup: int,
    break_between_files: bool,
    booklet: bool = False,
) -> int:
    if booklet:
        sheets = 0
        for group, is_image in zip(
            _group_pages(page_groups, image_flags, True),
            _group_image_flags(image_flags, True),
        ):
            sheets += math.ceil(len(group) / (2 if is_image else 4))
        return sheets
    groups = _group_pages(page_groups, image_flags, break_between_files)
    return sum(math.ceil(len(group) / nup) for group in groups)


def _group_image_flags(image_flags: list[bool], break_between_files: bool) -> list[bool]:
    """返回与 _group_pages 合并口径一致的图片组标记。"""

    flags: list[bool] = []
    if not break_between_files:
        if image_flags:
            flags.append(any(image_flags))
        return flags
    previous_image = False
    for flag in image_flags:
        if flag and previous_image:
            continue
        flags.append(flag)
        previous_image = flag
    return flags


def count_sheets(items: list[dict[str, Any]], opts: dict[str, Any] | None) -> int:
    """按当前选择估算成品纸张数。"""

    normalized = _normalize_opts(opts)
    page_groups: list[list[int]] = []
    image_flags: list[bool] = []
    for item in items or []:
        path = str(item.get("path", "") or "")
        if not path:
            raise ValueError("源文件路径为空")
        try:
            with open(path, "rb") as handle:
                data = handle.read()
            doc = pymupdf.open(stream=data, filetype="pdf")
        except Exception as exc:
            raise ValueError(f"无法打开源文件“{path}”：{exc}") from exc
        try:
            page_count = len(_item_pages(doc, item.get("pages", "")))
            page_groups.append([0] * page_count)
            image_flags.append(_is_image_item(item))
        finally:
            doc.close()
    return _sheet_count(
        page_groups,
        image_flags,
        normalized["nup"],
        normalized["break_between_files"],
        normalized["booklet"],
    )


def _cell_order(cols: int, rows: int, order: str) -> Iterable[tuple[int, int]]:
    if order == "n":
        for col in range(cols):
            for row in range(rows):
                yield row, col
    else:
        for row in range(rows):
            for col in range(cols):
                yield row, col


def _normalize_rotate(value: Any) -> int:
    number = _as_int(value, 0) % 360
    if number not in {0, 90, 180, 270}:
        number = round(number / 90.0) * 90 % 360
    return number


def _effective_source_size(src_page: pymupdf.Page, rotate: int) -> tuple[float, float]:
    rect = src_page.rect
    width, height = float(rect.width), float(rect.height)
    if rotate % 180:
        width, height = height, width
    return width, height


def _fill_clip(src_page: pymupdf.Page, rotate: int, target: pymupdf.Rect) -> pymupdf.Rect:
    """计算保持比例填满单元格所需裁切的源页区域。"""

    source_rect = src_page.rect
    effective_width, effective_height = _effective_source_size(src_page, rotate)
    target_aspect = target.width / target.height
    source_aspect = effective_width / effective_height

    if source_aspect > target_aspect:
        crop_effective_width = effective_height * target_aspect
        crop_effective_height = effective_height
    else:
        crop_effective_width = effective_width
        crop_effective_height = effective_width / target_aspect

    if rotate % 180:
        crop_width = crop_effective_height
        crop_height = crop_effective_width
    else:
        crop_width = crop_effective_width
        crop_height = crop_effective_height

    center_x = (source_rect.x0 + source_rect.x1) / 2.0
    center_y = (source_rect.y0 + source_rect.y1) / 2.0
    return pymupdf.Rect(
        center_x - crop_width / 2.0,
        center_y - crop_height / 2.0,
        center_x + crop_width / 2.0,
        center_y + crop_height / 2.0,
    )


def _fit_rect_top_left(
    src_page: pymupdf.Page, rotate: int, target: pymupdf.Rect
) -> pymupdf.Rect:
    width, height = _effective_source_size(src_page, rotate)
    scale = min(target.width / width, target.height / height)
    draw_width, draw_height = width * scale, height * scale
    return pymupdf.Rect(
        target.x0,
        target.y0,
        target.x0 + draw_width,
        target.y0 + draw_height,
    )


def _format_text(template: str, n: int, total: int, fallback: str) -> str:
    try:
        return template.format(n=n, total=total)
    except (KeyError, IndexError, ValueError):
        return fallback


def _draw_watermark(page: pymupdf.Page, opts: dict[str, Any]) -> None:
    config = opts["watermark"]
    if not config["enabled"] or not config["text"].strip():
        return

    text = str(config["text"]).strip()
    font = pymupdf.Font("china-s")
    fontsize = float(config["size"])
    angle = float(config["angle"])
    opacity = float(config["opacity"])
    color = (0.35, 0.35, 0.35)

    center = pymupdf.Point(page.rect.width / 2.0, page.rect.height / 2.0)

    max_width = page.rect.width * 0.8
    while fontsize > 4 and font.text_length(text, fontsize=fontsize) > max_width:
        fontsize *= 0.85

    text_width = font.text_length(text, fontsize=fontsize)
    start = pymupdf.Point(center.x - text_width / 2.0, center.y + fontsize * 0.36)
    writer = pymupdf.TextWriter(page.rect)
    writer.append(start, text, font=font, fontsize=fontsize)
    writer.write_text(
        page,
        color=color,
        opacity=opacity,
        morph=(center, pymupdf.Matrix(angle)),
    )


def impose(
    items: list[dict[str, Any]],
    opts: dict[str, Any] | None,
    out_path: str,
    on_progress=None,
    check_cancel=None,
    check_pause=None,
) -> dict[str, Any]:
    """把多个 PDF 按 N-up 拼到新 PDF，保留源页矢量内容。"""

    normalized = _normalize_opts(opts)
    nup = normalized["nup"]
    page_groups: list[list[tuple[pymupdf.Document, int, int]]] = []
    image_flags: list[bool] = []
    opened_docs: list[pymupdf.Document] = []
    opened_buffers: list[bytes] = []  # 保活：doc 依赖打开时的 bytes，不能提前释放
    out_doc = pymupdf.open()
    output = Path(out_path)
    saved = False

    try:
        for item in items or []:
            path = str(item.get("path", "") or "")
            if not path:
                raise ValueError("源文件路径为空")
            try:
                with open(path, "rb") as handle:
                    file_bytes = handle.read()
                doc = pymupdf.open(stream=file_bytes, filetype="pdf")
            except Exception as exc:
                raise ValueError(f"无法打开源文件“{path}”：{exc}") from exc
            opened_buffers.append(file_bytes)
            opened_docs.append(doc)
            rotate = _normalize_rotate(item.get("rotate", 0))
            group: list[tuple[pymupdf.Document, int, int]] = []
            for page_number in _item_pages(doc, item.get("pages", "")):
                group.append((doc, page_number, rotate))
            page_groups.append(group)
            image_flags.append(_is_image_item(item))

        groups = _group_pages(
            page_groups,
            image_flags,
            normalized["break_between_files"],
        )
        if not groups:
            raise ValueError("没有可拼版的源页面")

        paper_key = normalized["paper"].strip().lower()
        orientation = normalized["orientation"]
        first_doc, first_page_number, first_rotate = groups[0][0]
        probe_width, probe_height = _effective_source_size(
            first_doc[first_page_number], first_rotate
        )

        margin = normalized["margin_mm"] * MM_TO_PT
        gutter = normalized["gutter_mm"] * MM_TO_PT
        sheet_width, sheet_height, cols, rows = resolve_layout(
            nup,
            paper_key,
            orientation,
            margin,
            gutter,
            probe_width,
            probe_height,
        )
        content_width = sheet_width - margin * 2.0
        content_height = sheet_height - margin * 2.0
        if content_width <= 1.0 or content_height <= 1.0:
            raise ValueError("纸张边距过大，没有可拼版区域")

        available_width = content_width - gutter * (cols - 1)
        available_height = content_height - gutter * (rows - 1)
        if available_width <= 1.0 or available_height <= 1.0:
            raise ValueError("装订线间距过大，没有可拼版区域")

        cell_width = available_width / cols
        cell_height = available_height / rows
        booklet = normalized["booklet"]
        sheet_sources_list: list[list[tuple[pymupdf.Document, int, int] | None]] = []
        sheet_back_flags: list[bool] = []
        if booklet:
            for group, is_image in zip(
                groups, _group_image_flags(image_flags, True)
            ):
                if is_image:
                    for start in range(0, len(group), nup):
                        sheet_sources_list.append(group[start : start + nup])
                        sheet_back_flags.append(False)
                else:
                    for sheet_index, sources in enumerate(
                        _booklet_sheet_sources(
                            group, normalized["booklet_binding"]
                        )
                    ):
                        sheet_sources_list.append(sources)
                        sheet_back_flags.append(sheet_index % 2 == 1)
        else:
            for group in groups:
                for start in range(0, len(group), nup):
                    sheet_sources_list.append(group[start : start + nup])
                    sheet_back_flags.append(False)
        sheet_count = len(sheet_sources_list)
        if booklet:
            paper_sheets = sum(
                math.ceil(len(group) / (2 if is_image else 4))
                for group, is_image in zip(
                    groups, _group_image_flags(image_flags, True)
                )
            )
        else:
            paper_sheets = sheet_count
        source_total = sum(len(group) for group in groups)

        output.parent.mkdir(parents=True, exist_ok=True)
        cells = list(_cell_order(cols, rows, normalized["order"]))
        global_page_index = 0

        for sheet_index, sheet_sources in enumerate(sheet_sources_list):
            if check_cancel:
                check_cancel()
            if check_pause:
                check_pause()
            page = out_doc.new_page(width=sheet_width, height=sheet_height)

            for cell_index, source in enumerate(sheet_sources):
                if source is None:
                    continue
                doc, page_number, rotate = source
                rotate = _normalize_rotate(
                    rotate
                    + (
                        normalized["booklet_back_rotation"]
                        if booklet and sheet_back_flags[sheet_index]
                        else 0
                    )
                )
                row, col = cells[cell_index]
                rect = pymupdf.Rect(
                    margin + col * (cell_width + gutter),
                    margin + row * (cell_height + gutter),
                    margin + col * (cell_width + gutter) + cell_width,
                    margin + row * (cell_height + gutter) + cell_height,
                )
                src_page = doc[page_number]

                if normalized["scale"] == "fill":
                    clip = _fill_clip(src_page, rotate, rect)
                    try:
                        page.show_pdf_page(
                            rect,
                            doc,
                            page_number,
                            keep_proportion=True,
                            rotate=rotate,
                            clip=clip,
                        )
                    except (TypeError, ValueError):
                        page.show_pdf_page(
                            rect,
                            doc,
                            page_number,
                            keep_proportion=True,
                            rotate=rotate,
                        )
                else:
                    target = rect
                    if not normalized["center"]:
                        target = _fit_rect_top_left(src_page, rotate, rect)
                    page.show_pdf_page(
                        target,
                        doc,
                        page_number,
                        keep_proportion=True,
                        rotate=rotate,
                    )

                if normalized["border"]:
                    page.draw_rect(rect, color=(0.8, 0.8, 0.8), width=0.4)

                page_config = normalized["page_numbers"]
                if page_config["enabled"]:
                    n = page_config["start"] + global_page_index
                    total = page_config["start"] + source_total - 1
                    text = _format_text(
                        page_config["format"],
                        n,
                        total,
                        f"{n}/{total}",
                    )
                    font_size = float(page_config["size"])
                    text_width = pymupdf.get_text_length(
                        text, fontname="helv", fontsize=font_size
                    )
                    x = max(rect.x0 + 1.5, rect.x1 - text_width - 2.0)
                    y = max(rect.y0 + font_size + 1.0, rect.y1 - 2.0)
                    page.insert_text(
                        (x, y),
                        text,
                        fontname="helv",
                        fontsize=font_size,
                        color=(0.35, 0.35, 0.35),
                    )

                global_page_index += 1

            _draw_watermark(page, normalized)

            sheet_config = normalized["sheet_numbers"]
            if sheet_config["enabled"]:
                text = _format_text(
                    sheet_config["format"],
                    sheet_index + 1,
                    sheet_count,
                    f"{sheet_index + 1}/{sheet_count}",
                )
                strip = pymupdf.Rect(
                    2.0,
                    max(2.0, sheet_height - max(margin, 16.0)),
                    sheet_width - 2.0,
                    sheet_height - 1.5,
                )
                try:
                    page.insert_textbox(
                        strip,
                        text,
                        fontname="china-s",
                        fontsize=float(sheet_config["size"]),
                        color=(0.35, 0.35, 0.35),
                        align=pymupdf.TEXT_ALIGN_CENTER,
                    )
                except Exception:
                    page.insert_text(
                        (max(2.0, sheet_width / 2.0 - 24.0), max(8.0, sheet_height - 3.0)),
                        text,
                        fontname="china-s",
                        fontsize=float(sheet_config["size"]),
                        color=(0.35, 0.35, 0.35),
                    )

            if on_progress:
                on_progress(sheet_index + 1, sheet_count)

        out_doc.save(str(output), garbage=4, deflate=True)
        saved = True
        return {
            "path": str(output),
            "sheets": sheet_count,
            "paper_sheets": paper_sheets,
            "booklet": booklet,
            "source_pages": source_total,
            "nup": nup,
            "grid": [cols, rows],
            "orientation": "landscape" if sheet_width > sheet_height else "portrait",
            "size": [round(float(sheet_width), 2), round(float(sheet_height), 2)],
        }
    finally:
        out_doc.close()
        for doc in opened_docs:
            try:
                doc.close()
            except Exception:
                pass
        if not saved:
            try:
                output.unlink(missing_ok=True)
            except Exception:
                pass
