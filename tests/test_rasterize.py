"""Rasterized print quality tests."""

from __future__ import annotations

import pymupdf
import pytest

from core import rasterize


def test_quality_dpi_mapping():
    assert rasterize.QUALITY_DPI == {
        "high": 0,
        "medium": 200,
        "low": 150,
        "draft": 96,
    }


def test_rasterize_pdf_preserves_pages_and_uses_jpeg(tmp_path):
    source_path = tmp_path / "source.pdf"
    output_path = tmp_path / "output.pdf"
    source = pymupdf.open()
    try:
        first = source.new_page(width=144, height=72)
        first.insert_text((12, 24), "raster test")
        source.new_page(width=100, height=200)
        source.save(str(source_path))
    finally:
        source.close()

    progress = []
    checks = []
    result = rasterize.rasterize_pdf(
        str(source_path),
        str(output_path),
        96,
        on_progress=lambda done, total: progress.append((done, total)),
        check_cancel=lambda: checks.append("checked"),
    )

    assert result == str(output_path)
    assert checks == ["checked", "checked"]
    assert progress == [(1, 2), (2, 2)]
    with pymupdf.open(str(output_path)) as output:
        assert output.page_count == 2
        assert output[0].rect == pymupdf.Rect(0, 0, 144, 72)
        assert output[1].rect == pymupdf.Rect(0, 0, 100, 200)
        images = output[0].get_images(full=True)
        assert len(images) == 1
        assert output.extract_image(images[0][0])["ext"] == "jpeg"


def test_rasterize_pdf_falls_back_and_removes_partial_output(tmp_path, monkeypatch):
    output_path = tmp_path / "partial.pdf"
    output_path.write_bytes(b"partial")
    warnings = []

    class FakeLogger:
        def warning(self, message, *args):
            warnings.append((message, args))

    monkeypatch.setattr(rasterize.applog, "get", lambda: FakeLogger())
    result = rasterize.rasterize_pdf(
        str(tmp_path / "missing.pdf"), str(output_path), 150
    )

    assert result == str(tmp_path / "missing.pdf")
    assert not output_path.exists()
    assert warnings
    assert "rasterization failed" in warnings[0][0]


def test_rasterize_pdf_high_dpi_path_is_noop(tmp_path):
    source_path = tmp_path / "source.pdf"
    output_path = tmp_path / "output.pdf"

    result = rasterize.rasterize_pdf(str(source_path), str(output_path), 0)

    assert result == str(source_path)
    assert not output_path.exists()
