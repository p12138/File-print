from __future__ import annotations

from pathlib import Path

import pymupdf

from core import impose as impose_core


OPTIONS = {
    "nup": 4,
    "paper": "A4",
    "orientation": "auto",
    "break_between_files": False,
    "booklet": True,
}


def _make_pdf(path: Path, pages: int) -> Path:
    doc = pymupdf.open()
    try:
        for index in range(pages):
            page = doc.new_page(width=595, height=842)
            page.insert_text((60, 80), f"P{index + 1}", fontsize=16)
        doc.save(str(path))
    finally:
        doc.close()
    return path


def _impose(source: Path, output: Path, binding: str | None = None):
    options = dict(OPTIONS)
    if binding is not None:
        options["booklet_binding"] = binding
    return impose_core.impose(
        [{"path": str(source), "pages": "", "rotate": 0}],
        options,
        str(output),
    )


def _page_labels(path: Path) -> list[list[str]]:
    doc = pymupdf.open(str(path))
    try:
        rows: list[list[str]] = []
        for page in doc:
            rows.append(
                [
                    word[4]
                    for word in page.get_text("words")
                    if word[4].startswith("P")
                ]
            )
        return rows
    finally:
        doc.close()


def test_eight_pages_right_binding_swaps_each_sheet(tmp_path):
    source = _make_pdf(tmp_path / "eight.pdf", 8)
    output = tmp_path / "eight_right.pdf"
    result = _impose(source, output, "right")

    assert result["sheets"] == 4
    assert result["paper_sheets"] == 2
    assert _page_labels(output) == [
        ["P1", "P8"],
        ["P7", "P2"],
        ["P3", "P6"],
        ["P5", "P4"],
    ]


def test_eight_pages_default_binding_keeps_left_order(tmp_path):
    source = _make_pdf(tmp_path / "eight_default.pdf", 8)
    output = tmp_path / "eight_default_out.pdf"
    result = _impose(source, output)

    assert result["sheets"] == 4
    assert result["paper_sheets"] == 2
    assert _page_labels(output) == [
        ["P8", "P1"],
        ["P2", "P7"],
        ["P6", "P3"],
        ["P4", "P5"],
    ]


def test_six_pages_right_binding_swaps_padding_positions(tmp_path):
    source = _make_pdf(tmp_path / "six.pdf", 6)
    output = tmp_path / "six_right.pdf"
    result = _impose(source, output, "right")

    assert result["sheets"] == 4
    assert result["paper_sheets"] == 2
    assert _page_labels(output) == [
        ["P1"],
        ["P2"],
        ["P3", "P6"],
        ["P5", "P4"],
    ]


def test_normalize_opts_forces_left_binding_when_invalid_or_not_booklet():
    non_booklet = impose_core._normalize_opts(
        {"booklet": False, "booklet_binding": "right"}
    )
    invalid = impose_core._normalize_opts(
        {"booklet": True, "booklet_binding": "center"}
    )

    assert non_booklet["booklet_binding"] == "left"
    assert invalid["booklet_binding"] == "left"
