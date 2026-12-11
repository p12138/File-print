"""core.impose 的核心行为测试。"""

from __future__ import annotations

import pymupdf

from core import impose as impose_core


def _make_pdf(path, pages=10, width=595, height=842, label="Page"):
    doc = pymupdf.open()
    try:
        for index in range(pages):
            page = doc.new_page(width=width, height=height)
            page.insert_text((72, 72), f"{label} {index + 1}", fontsize=12)
        doc.save(str(path))
    finally:
        doc.close()
    return path


def test_parse_page_ranges_basic():
    assert impose_core.parse_page_ranges("1-3,5", 10) == [0, 1, 2, 4]


def test_parse_page_ranges_open_ended_and_invalid():
    assert impose_core.parse_page_ranges("8-", 10) == [7, 8, 9]
    assert impose_core.parse_page_ranges("-3", 10) == [0, 1, 2]
    assert impose_core.parse_page_ranges("a,,x", 10) == list(range(10))


def test_nup_grid():
    assert impose_core.nup_grid(6) == (2, 3)


def test_grid_options_follow_paper_orientation():
    assert impose_core.grid_options(2, 1190.55, 841.89)[0] == (2, 1)
    assert impose_core.grid_options(2, 595.28, 841.89)[0] == (1, 2)


def test_paper_sizes_include_common_formats():
    """A5 / A6 / B5 等常用规格要能取到正确尺寸。"""

    a5 = impose_core.paper_size("A5", "portrait")
    a6 = impose_core.paper_size("A6", "portrait")
    b5 = impose_core.paper_size("B5", "portrait")
    assert abs(a5[0] - 419.53) <= 0.5 and abs(a5[1] - 595.28) <= 0.5
    assert abs(a6[0] - 297.64) <= 0.5 and abs(a6[1] - 419.53) <= 0.5
    assert abs(b5[0] - 498.90) <= 0.5 and abs(b5[1] - 708.66) <= 0.5
    landscape = impose_core.paper_size("A5", "landscape")
    assert abs(landscape[0] - 595.28) <= 0.5 and abs(landscape[1] - 419.53) <= 0.5


def test_a5_one_up_outputs_a5_pages(tmp_path):
    """A5 单页拼版输出页尺寸应为 A5。"""

    source = _make_pdf(tmp_path / "four.pdf", pages=4)
    output = tmp_path / "a5_one_up.pdf"
    result = impose_core.impose(
        [{"path": str(source), "pages": "", "rotate": 0}],
        {"nup": 1, "paper": "A5", "orientation": "portrait"},
        str(output),
    )
    assert result["sheets"] == 4
    doc = pymupdf.open(str(output))
    try:
        page = doc[0]
        assert abs(page.rect.width - 419.53) <= 0.5
        assert abs(page.rect.height - 595.28) <= 0.5
    finally:
        doc.close()


def test_a3_two_up_puts_pages_side_by_side(tmp_path):
    """A3 双页必须左右各占一半，而不是上下叠成两小条。"""

    source = _make_pdf(tmp_path / "ten.pdf", pages=4)
    output = tmp_path / "a3_two_up.pdf"
    result = impose_core.impose(
        [{"path": str(source), "pages": "", "rotate": 0}],
        {"nup": 2, "paper": "A3", "orientation": "auto"},
        str(output),
    )
    assert result["grid"] == [2, 1]
    assert result["orientation"] == "landscape"
    assert result["sheets"] == 2
    doc = pymupdf.open(str(output))
    try:
        page = doc[0]
        assert abs(page.rect.width - 1190.55) <= 0.5
        assert abs(page.rect.height - 841.89) <= 0.5
        # 两页的文字应分别落在左右两侧且同一行，而不是上下叠放
        half = page.rect.width / 2.0
        words = page.get_text("words")
        assert words
        xs = [word[0] for word in words]
        ys = [word[1] for word in words]
        assert min(xs) < half < max(xs)
        assert max(ys) - min(ys) < 40.0
    finally:
        doc.close()


def test_a4_portrait_two_up_stacks(tmp_path):
    source = _make_pdf(tmp_path / "ten.pdf", pages=4)
    output = tmp_path / "a4_portrait_two_up.pdf"
    result = impose_core.impose(
        [{"path": str(source), "pages": "", "rotate": 0}],
        {"nup": 2, "paper": "A4", "orientation": "portrait"},
        str(output),
    )
    assert result["grid"] == [1, 2]
    assert result["orientation"] == "portrait"


def test_impose_four_up_a4(tmp_path):
    source = _make_pdf(tmp_path / "ten.pdf", pages=10)
    output = tmp_path / "four_up.pdf"
    result = impose_core.impose(
        [{"path": str(source), "pages": "", "rotate": 0}],
        {"nup": 4, "paper": "A4", "orientation": "portrait"},
        str(output),
    )
    assert result["sheets"] == 3
    doc = pymupdf.open(str(output))
    try:
        assert doc.page_count == 3
        for page in doc:
            assert abs(page.rect.width - 595.28) <= 0.5
            assert abs(page.rect.height - 841.89) <= 0.5
    finally:
        doc.close()


def test_impose_one_up_keeps_page_count(tmp_path):
    source = _make_pdf(tmp_path / "ten.pdf", pages=10)
    output = tmp_path / "one_up.pdf"
    result = impose_core.impose(
        [{"path": str(source), "pages": "", "rotate": 0}],
        {"nup": 1, "paper": "A4"},
        str(output),
    )
    assert result["sheets"] == 10
    doc = pymupdf.open(str(output))
    try:
        assert doc.page_count == 10
    finally:
        doc.close()


def test_impose_watermark_and_page_numbers(tmp_path):
    source = _make_pdf(tmp_path / "ten.pdf", pages=10)
    output = tmp_path / "decorated.pdf"
    result = impose_core.impose(
        [{"path": str(source), "pages": "", "rotate": 0}],
        {
            "nup": 4,
            "paper": "A4",
            "page_numbers": {
                "enabled": True,
                "start": 1,
                "format": "{n}/{total}",
                "size": 8,
            },
            "watermark": {
                "enabled": True,
                "text": "仅供内部使用",
                "opacity": 0.12,
                "size": 48,
                "angle": 45,
            },
        },
        str(output),
    )
    assert result["sheets"] == 3
    doc = pymupdf.open(str(output))
    try:
        assert doc.page_count == 3
    finally:
        doc.close()


def test_break_between_files_counts_and_layout(tmp_path):
    first = _make_pdf(tmp_path / "a.pdf", pages=3, label="A")
    second = _make_pdf(tmp_path / "b.pdf", pages=3, label="B")
    items = [
        {"path": str(first), "pages": "", "rotate": 0},
        {"path": str(second), "pages": "", "rotate": 0},
    ]
    base_opts = {"nup": 2, "paper": "A3", "orientation": "auto"}

    assert impose_core.count_sheets(items, base_opts) == 4
    assert impose_core.count_sheets(
        items, {**base_opts, "break_between_files": False}
    ) == 3

    broken_output = tmp_path / "broken.pdf"
    broken_result = impose_core.impose(items, base_opts, str(broken_output))
    assert broken_result["sheets"] == 4
    assert broken_result["grid"] == [2, 1]
    assert broken_result["orientation"] == "landscape"
    doc = pymupdf.open(str(broken_output))
    try:
        assert doc.page_count == 4
        texts = [page.get_text() for page in doc]
        assert "A 1" in texts[0] and "A 2" in texts[0]
        assert "A 3" in texts[1] and "B 1" not in texts[1]
        assert "B 1" in texts[2] and "B 2" in texts[2]
        assert "B 3" in texts[3]
    finally:
        doc.close()

    joined_output = tmp_path / "joined.pdf"
    joined_result = impose_core.impose(
        items,
        {**base_opts, "break_between_files": False},
        str(joined_output),
    )
    assert joined_result["sheets"] == 3
    doc = pymupdf.open(str(joined_output))
    try:
        assert doc.page_count == 3
        interleaved = doc[1].get_text()
        assert "A 3" in interleaved and "B 1" in interleaved
    finally:
        doc.close()


def test_break_between_files_keeps_images_flowing(tmp_path):
    items = [
        {
            "path": str(_make_pdf(tmp_path / f"img{index}.pdf", pages=1, label=f"I {index}")),
            "pages": "",
            "rotate": 0,
            "kind": "image",
        }
        for index in range(1, 6)
    ]
    opts = {"nup": 4, "paper": "A4", "orientation": "portrait"}

    assert impose_core.count_sheets(items, opts) == 2

    output = tmp_path / "images_flow.pdf"
    result = impose_core.impose(items, opts, str(output))
    assert result["sheets"] == 2
    doc = pymupdf.open(str(output))
    try:
        assert doc.page_count == 2
        first = doc[0].get_text()
        second = doc[1].get_text()
        for index in range(1, 5):
            assert f"I {index}" in first
        assert "I 5" in second
    finally:
        doc.close()


def test_break_between_files_separates_pdf_but_images_flow(tmp_path):
    pdf = _make_pdf(tmp_path / "doc.pdf", pages=3, label="P")
    images = [
        {
            "path": str(_make_pdf(tmp_path / f"photo{index}.pdf", pages=1, label=f"I {index}")),
            "pages": "",
            "rotate": 0,
            "kind": "image",
        }
        for index in range(1, 4)
    ]
    items = [{"path": str(pdf), "pages": "", "rotate": 0, "kind": "pdf"}, *images]
    opts = {"nup": 4, "paper": "A4", "orientation": "portrait"}

    assert impose_core.count_sheets(items, opts) == 2

    output = tmp_path / "pdf_then_images.pdf"
    result = impose_core.impose(items, opts, str(output))
    assert result["sheets"] == 2
    doc = pymupdf.open(str(output))
    try:
        assert doc.page_count == 2
        first = doc[0].get_text()
        second = doc[1].get_text()
        assert "P 1" in first and "P 2" in first and "P 3" in first
        assert "I 1" not in first
        assert "I 1" in second and "I 2" in second and "I 3" in second
        assert "P 1" not in second
    finally:
        doc.close()

    joined_output = tmp_path / "pdf_and_images_continuous.pdf"
    joined_result = impose_core.impose(
        items,
        {**opts, "break_between_files": False},
        str(joined_output),
    )
    assert joined_result["sheets"] == 2
    doc = pymupdf.open(str(joined_output))
    try:
        first = doc[0].get_text()
        assert "P 1" in first and "P 3" in first and "I 1" in first
    finally:
        doc.close()
