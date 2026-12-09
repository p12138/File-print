"""上传条目清理与删除接口测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app import app as flask_app
from core import storage


@pytest.fixture(autouse=True)
def isolated_items():
    with storage._LOCK:
        storage.ITEMS.clear()
    yield
    with storage._LOCK:
        storage.ITEMS.clear()


def _seed(tmp_path, item_id):
    pdf_path = tmp_path / f"{item_id}.pdf"
    thumb_path = tmp_path / f"{item_id}.png"
    pdf_path.write_bytes(b"%PDF-1.7\n")
    thumb_path.write_bytes(b"thumb")
    with storage._LOCK:
        storage.ITEMS[item_id] = {
            "id": item_id,
            "path": str(pdf_path),
            "thumb_path": str(thumb_path),
        }
    return pdf_path, thumb_path


def test_clear_items_removes_all_and_keeps_going(tmp_path, monkeypatch):
    first_pdf, first_thumb = _seed(tmp_path, "first")
    second_pdf, second_thumb = _seed(tmp_path, "second")
    original_unlink = Path.unlink

    def flaky_unlink(self, missing_ok=False):
        if self == first_pdf:
            raise OSError("locked")
        return original_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", flaky_unlink)

    assert storage.clear_items() == 2
    assert storage.ITEMS == {}
    assert first_pdf.exists()
    assert not first_thumb.exists()
    assert not second_pdf.exists()
    assert not second_thumb.exists()


def test_api_clear_items(tmp_path):
    first_pdf, first_thumb = _seed(tmp_path, "first")
    second_pdf, second_thumb = _seed(tmp_path, "second")
    client = flask_app.test_client()

    response = client.delete("/api/items")

    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "removed": 2}
    assert storage.ITEMS == {}
    for path in (first_pdf, first_thumb, second_pdf, second_thumb):
        assert not path.exists()


def test_api_delete_selected_items(tmp_path):
    first_pdf, first_thumb = _seed(tmp_path, "first")
    second_pdf, second_thumb = _seed(tmp_path, "second")
    third_pdf, third_thumb = _seed(tmp_path, "third")
    client = flask_app.test_client()

    response = client.post(
        "/api/items/delete",
        json={"ids": ["first", "third"]},
    )

    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "removed": 2}
    assert set(storage.ITEMS) == {"second"}
    for path in (first_pdf, first_thumb, third_pdf, third_thumb):
        assert not path.exists()
    assert second_pdf.exists()
    assert second_thumb.exists()


def test_api_delete_selected_requires_non_empty_ids():
    client = flask_app.test_client()
    for payload in ({}, {"ids": []}, {"ids": ""}, {"ids": None}):
        response = client.post("/api/items/delete", json=payload)
        assert response.status_code == 400
