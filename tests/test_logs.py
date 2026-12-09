"""运行日志模块与日志接口测试。"""

from __future__ import annotations

import subprocess

import pytest

from app import app as flask_app
from core import applog


@pytest.fixture(autouse=True)
def isolated_log(tmp_path, monkeypatch):
    monkeypatch.setenv("FILE_PRINT_LOG_DIR", str(tmp_path))
    applog.reset()
    yield
    applog.reset()


def test_setup_writes_and_tail_reads(tmp_path):
    logger = applog.setup()
    logger.info("测试业务事件 %s", "ok")

    lines = applog.tail()

    assert applog.path() == tmp_path / "app.log"
    assert applog.path().is_file()
    assert any("[INFO] 测试业务事件 ok" in line for line in lines)


def test_api_logs_and_clear(tmp_path):
    client = flask_app.test_client()
    applog.get().info("接口日志测试")

    response = client.get("/api/logs?tail=400")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["exists"] is True
    assert str(payload["path"]) == str(tmp_path / "app.log")
    assert payload["size"] > 0
    assert any("接口日志测试" in line for line in payload["lines"])

    cleared = client.post("/api/logs/clear")
    assert cleared.status_code == 200
    assert cleared.get_json() == {"ok": True}
    assert applog.tail() == ["===== 日志已清空 ====="]


def test_api_logs_open_monkeypatched(monkeypatch):
    calls = []

    def fake_popen(args):
        calls.append(args)
        return object()

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    response = flask_app.test_client().post("/api/logs/open")

    assert response.status_code == 200
    assert response.get_json() == {"ok": True}
    assert len(calls) == 1
    assert calls[0][:2] == ["explorer", "/select,"]
