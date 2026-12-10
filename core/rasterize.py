"""Optional DPI rasterization for print quality selection."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pymupdf

from . import applog

QUALITY_DPI = {"high": 0, "medium": 200, "low": 150, "draft": 96}


def rasterize_pdf(
    src: str,
    dst: str,
    dpi: int,
    on_progress: Callable[[int, int], None] | None = None,
    check_cancel: Callable[[], None] | None = None,
) -> str:
    """Rasterize a PDF into JPEG-backed pages and return the printable path."""

    if int(dpi or 0) <= 0:
        return src

    source_path = Path(src)
    output_path = Path(dst)
    source = None
    output = None

    def fallback(exc: Exception) -> str:
        applog.get().warning(
            "print quality rasterization failed for %s: %s", source_path, exc
        )
        try:
            output_path.unlink(missing_ok=True)
        except OSError:
            pass
        return src

    try:
        source = pymupdf.open(str(source_path))
        total = int(source.page_count)
        output = pymupdf.open()
    except Exception as exc:
        return fallback(exc)

    try:
        for index in range(total):
            if check_cancel is not None:
                check_cancel()
            try:
                page = source.load_page(index)
                rect = page.rect
                pixmap = page.get_pixmap(
                    dpi=int(dpi), colorspace=pymupdf.csRGB, alpha=False
                )
                jpeg = pixmap.tobytes("jpeg", jpg_quality=88)
                new_page = output.new_page(width=rect.width, height=rect.height)
                new_page.insert_image(new_page.rect, stream=jpeg)
                del jpeg
                del pixmap
            except Exception as exc:
                return fallback(exc)
            if on_progress is not None:
                on_progress(index + 1, total)
        try:
            output.save(str(output_path), garbage=3, deflate=True)
        except Exception as exc:
            return fallback(exc)
        return str(output_path)

    finally:
        if output is not None:
            output.close()
        if source is not None:
            source.close()
