"""文件顺序测试：服务端必须尊重前端顺序，不得按文件名重排。"""

from __future__ import annotations

import pymupdf

import app as app_module
from app import app as flask_app
from core import storage


def _make_pdf(path, label):
    doc = pymupdf.open()
    try:
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 200), label, fontsize=48)
        doc.save(str(path))
    finally:
        doc.close()


def _seed(tmp_path, item_id, name, label, created):
    pdf_path = tmp_path / f"{item_id}.pdf"
    _make_pdf(pdf_path, label)
    with storage._LOCK:
        storage.ITEMS[item_id] = {
            "id": item_id,
            "name": name,
            "path": str(pdf_path),
            "pages": 1,
            "kind": "pdf",
            "size": pdf_path.stat().st_size,
            "thumb": f"/api/thumb/{item_id}",
            "created": created,
        }
    return {"id": item_id, "pages": "", "rotate": 0}


def _output_text(job_id):
    path = storage.output_path(job_id)
    doc = pymupdf.open(str(path))
    try:
        return " ".join(page.get_text() for page in doc)
    finally:
        doc.close()


def test_build_respects_frontend_order_not_filename(tmp_path, monkeypatch):
    """传入 Z、A 顺序时，输出必须仍是 Z 在前，哪怕文件名排序会反过来。"""
    uploads = tmp_path / "uploads"
    outs = tmp_path / "out"
    uploads.mkdir()
    outs.mkdir()
    monkeypatch.setattr(storage, "UPLOAD_DIR", uploads)
    monkeypatch.setattr(storage, "OUT_DIR", outs)
    with storage._LOCK:
        storage.ITEMS.clear()

    z_item = _seed(tmp_path, "id_z", "z.pdf", "MARK_Z", 2.0)
    a_item = _seed(tmp_path, "id_a", "a.pdf", "MARK_A", 1.0)

    response = flask_app.test_client().post(
        "/api/build",
        json={"items": [z_item, a_item], "opts": {"nup": 2, "paper": "A4"}},
    )
    assert response.status_code == 200, response.get_json()
    text = _output_text(response.get_json()["job_id"])
    assert text.index("MARK_Z") < text.index("MARK_A"), text

    with storage._LOCK:
        storage.ITEMS.clear()


def test_reversed_payload_produces_reversed_output(tmp_path, monkeypatch):
    """前端逆序只需反转 items，服务端输出跟着反转。"""
    uploads = tmp_path / "uploads"
    outs = tmp_path / "out"
    uploads.mkdir()
    outs.mkdir()
    monkeypatch.setattr(storage, "UPLOAD_DIR", uploads)
    monkeypatch.setattr(storage, "OUT_DIR", outs)
    with storage._LOCK:
        storage.ITEMS.clear()

    first = _seed(tmp_path, "id_first", "a.pdf", "MARK_FIRST", 1.0)
    last = _seed(tmp_path, "id_last", "z.pdf", "MARK_LAST", 2.0)

    response = flask_app.test_client().post(
        "/api/build",
        json={"items": [last, first], "opts": {"nup": 2, "paper": "A4"}},
    )
    assert response.status_code == 200, response.get_json()
    text = _output_text(response.get_json()["job_id"])
    assert text.index("MARK_LAST") < text.index("MARK_FIRST"), text

    with storage._LOCK:
        storage.ITEMS.clear()


def test_upload_payload_includes_created(tmp_path):
    payload = app_module._upload_items_payload(
        [{"id": "x", "name": "x.pdf", "pages": 3, "size": 10, "thumb": "/api/thumb/x", "created": 123.5}]
    )
    assert payload[0]["created"] == 123.5
