"""pytest 全局夹具：断点记录写临时目录，避免污染 data/ 并绕过删除护栏。"""

from __future__ import annotations

import pytest

from core import print_resume


@pytest.fixture(autouse=True)
def _isolate_print_resume(tmp_path, monkeypatch):
    monkeypatch.setattr(print_resume, "RECORD_PATH", tmp_path / "print_resume.json")
