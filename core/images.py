"""图片转 PDF：把 JPG / PNG / BMP / TIFF / WebP 等栅格图变成可拼版的 PDF 页。

PyMuPDF 自己只认 JPEG、PNG、GIF 等少数格式，扫描件常见的 TIFF、BMP 以及
网页素材常见的 WebP 都打不开，所以统一交给 Pillow 解码，再嵌进 PDF 页面。
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image, ImageOps

IMAGE_SUFFIXES = frozenset(
    {
        ".jpg",
        ".jpeg",
        ".jfif",
        ".jpe",
        ".png",
        ".bmp",
        ".dib",
        ".tif",
        ".tiff",
        ".webp",
        ".gif",
    }
)

# 图片页面统一把长边缩到 A4 长边：既保留像素比例，又不会让手机照片的
# 4000px 变成长边 55 英寸的巨幅纸张（选「跟随首份」时尤其明显）。
A4_LONG_SIDE = 841.89
# 单张图超过这个像素量直接拒绝，避免一次把内存吃满。
MAX_PIXELS = 120_000_000
# 照片级大图用 JPEG 控体积，小图、线条图用 PNG 保无损。
JPEG_PIXEL_LIMIT = 4_000_000
JPEG_QUALITY = 95

SUPPORTED_LABEL = "JPG、PNG、BMP、TIFF、WebP、GIF"


def is_image(name: str | Path) -> bool:
    """按扩展名判断是否可以当作图片处理。"""

    return Path(str(name)).suffix.lower() in IMAGE_SUFFIXES


def _page_size(width: int, height: int) -> tuple[float, float]:
    longest = float(max(int(width), int(height), 1))
    factor = A4_LONG_SIDE / longest
    return float(width) * factor, float(height) * factor


def _frame_count(image: Image.Image) -> int:
    """多页 TIFF 每一帧都当作一页；动图只取第一帧，打印没有中间帧的意义。"""

    total = int(getattr(image, "n_frames", 1) or 1)
    if total <= 1:
        return 1
    if str(image.format or "").upper() == "GIF":
        return 1
    return min(total, 200)


def _flatten(frame: Image.Image) -> Image.Image:
    """转 RGB，透明区域铺白底（打印纸上没有「透明」）。"""

    mode = frame.mode
    if mode in {"RGBA", "LA"} or (mode == "P" and "transparency" in frame.info):
        rgba = frame.convert("RGBA")
        canvas = Image.new("RGB", rgba.size, (255, 255, 255))
        canvas.paste(rgba, mask=rgba.getchannel("A"))
        return canvas
    return frame.convert("RGB")


def _encode(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    if image.width * image.height >= JPEG_PIXEL_LIMIT:
        image.save(
            buffer,
            format="JPEG",
            quality=JPEG_QUALITY,
            optimize=True,
            progressive=True,
        )
    else:
        image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def convert_image(source: str | Path, target: str | Path) -> dict[str, Any]:
    """把一张图片写成 PDF，返回页数与首屏尺寸（pt）。"""

    src = Path(source)
    out = pymupdf.open()
    pages = 0
    first_width = 0.0
    first_height = 0.0

    try:
        with Image.open(src) as opened:
            if opened.width * opened.height > MAX_PIXELS:
                raise ValueError("图片像素过大（超过 1.2 亿像素），请先压缩后再上传")
            opened.load()
            frames = _frame_count(opened)
            for index in range(frames):
                if index:
                    opened.seek(index)
                frame = ImageOps.exif_transpose(opened)
                if frame.width * frame.height > MAX_PIXELS:
                    raise ValueError("图片像素过大（超过 1.2 亿像素），请先压缩后再上传")
                rgb = _flatten(frame)
                width, height = _page_size(rgb.width, rgb.height)
                page = out.new_page(width=width, height=height)

                # 没有 EXIF 旋转的单张 JPEG 直接嵌原图，零重编码、体积最小。
                direct = (
                    frames == 1
                    and str(opened.format or "").upper() == "JPEG"
                    and frame.size == opened.size
                )
                if direct:
                    page.insert_image(page.rect, filename=str(src))
                else:
                    page.insert_image(page.rect, stream=_encode(rgb))

                pages += 1
                if pages == 1:
                    first_width, first_height = width, height

        if pages <= 0:
            raise ValueError("图片没有可用画面")

        out_path = Path(target)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out.save(str(out_path), garbage=4, deflate=True)
    finally:
        out.close()

    return {
        "pages": pages,
        "width": round(first_width, 2),
        "height": round(first_height, 2),
    }
