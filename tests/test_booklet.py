"""A3 双面成册（骑马钉）页序与张数测试。"""

from __future__ import annotations

import pymupdf

from core import impose as impose_core


OPTIONS = {
    "nup": 4,
    "paper": "A4",
    "orientation": "auto",
    "break_between_files": False,
    "booklet": True,
}


def _make_pdf(path, pages: int, label: str = "P"):
    doc = pymupdf.open()
    try:
        for index in range(pages):
            page = doc.new_page(width=595, height=842)
            page.insert_text((60, 80), f"{label}{index + 1}", fontsize=16)
        doc.save(str(path))
    finally:
        doc.close()
    return path


def _impose(source, output, options=None):
    return impose_core.impose(
        [{"path": str(source), "pages": "", "rotate": 0}],
        OPTIONS if options is None else options,
        str(output),
    )


def _page_labels(path: Path) -> list[list[str]]:
    doc = pymupdf.open(str(path))
    try:
        rows: list[list[str]] = []
        for page in doc:
            words = [
                word[4]
                for word in page.get_text("words")
                if word[4].startswith(("P", "A", "B"))
            ]
            rows.append(words)
        return rows
    finally:
        doc.close()


def test_booklet_eight_pages_sheet_order(tmp_path):
    source = _make_pdf(tmp_path / "eight.pdf", 8)
    output = tmp_path / "eight_out.pdf"
    result = _impose(source, output)

    assert result["sheets"] == 4
    assert result["paper_sheets"] == 2
    assert result["booklet"] is True
    assert result["nup"] == 2
    assert result["grid"] == [2, 1]
    assert _page_labels(output) == [
        ["P8", "P1"],
        ["P2", "P7"],
        ["P6", "P3"],
        ["P4", "P5"],
    ]


def test_booklet_five_pages_pads_blanks(tmp_path):
    source = _make_pdf(tmp_path / "five.pdf", 5)
    output = tmp_path / "five_out.pdf"
    result = _impose(source, output)

    assert result["sheets"] == 4
    assert result["paper_sheets"] == 2
    assert _page_labels(output) == [["P1"], ["P2"], ["P3"], ["P4", "P5"]]


def test_booklet_four_pages_sheet_order(tmp_path):
    source = _make_pdf(tmp_path / "four.pdf", 4)
    output = tmp_path / "four_out.pdf"
    result = _impose(source, output)

    assert result["sheets"] == 2
    assert result["paper_sheets"] == 1
    assert _page_labels(output) == [["P4", "P1"], ["P2", "P3"]]


def test_booklet_each_pdf_starts_its_own_book(tmp_path):
    first = _make_pdf(tmp_path / "first.pdf", 8, "A")
    second = _make_pdf(tmp_path / "second.pdf", 8, "B")
    output = tmp_path / "two_books.pdf"
    result = impose_core.impose(
        [
            {"path": str(first), "pages": "", "rotate": 0},
            {"path": str(second), "pages": "", "rotate": 0},
        ],
        OPTIONS,
        str(output),
    )

    assert result["sheets"] == 8
    assert result["paper_sheets"] == 4
    assert _page_labels(output) == [
        ["A8", "A1"],
        ["A2", "A7"],
        ["A6", "A3"],
        ["A4", "A5"],
        ["B8", "B1"],
        ["B2", "B7"],
        ["B6", "B3"],
        ["B4", "B5"],
    ]


def test_booklet_count_sheets_matches_impose(tmp_path):
    first = _make_pdf(tmp_path / "first.pdf", 5)
    second = _make_pdf(tmp_path / "second.pdf", 8)
    image = _make_pdf(tmp_path / "image.pdf", 3)
    items = [
        {"path": str(first), "pages": "", "rotate": 0, "kind": "pdf"},
        {"path": str(second), "pages": "", "rotate": 0, "kind": "pdf"},
        {"path": str(image), "pages": "", "rotate": 0, "kind": "image"},
    ]
    output = tmp_path / "mixed.pdf"

    result = impose_core.impose(items, OPTIONS, str(output))

    assert impose_core.count_sheets(items, OPTIONS) == result["paper_sheets"] == 6


def test_booklet_false_keeps_legacy_output(tmp_path):
    source = _make_pdf(tmp_path / "legacy.pdf", 4)
    output = tmp_path / "legacy_out.pdf"
    options = {
        "nup": 2,
        "paper": "A4",
        "orientation": "auto",
        "break_between_files": True,
        "booklet": False,
    }
    result = impose_core.impose(
        [{"path": str(source), "pages": "", "rotate": 0}],
        options,
        str(output),
    )

    assert result["sheets"] == 2
    assert result["paper_sheets"] == 2
    assert result["booklet"] is False
    assert _page_labels(output) == [["P1", "P2"], ["P3", "P4"]]
