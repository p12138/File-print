"""打印通道辅助函数测试。"""

from __future__ import annotations

import sys
from pathlib import Path

from core import printing


def test_find_sumatra_prefers_executable_directory(monkeypatch, tmp_path):
    fake = tmp_path / "SumatraPDF.exe"
    fake.write_bytes(b"fake")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "File-print.exe"))
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.delenv("ProgramFiles", raising=False)
    monkeypatch.delenv("ProgramFiles(x86)", raising=False)
    monkeypatch.setattr(printing.shutil, "which", lambda _: None)

    assert printing._find_sumatra() == str(fake)


def test_find_sumatra_ignores_relative_vendor_without_meipass(monkeypatch, tmp_path):
    executable_dir = tmp_path / "executable"
    executable_dir.mkdir()
    working_dir = tmp_path / "working"
    working_dir.mkdir()
    monkeypatch.setattr(sys, "executable", str(executable_dir / "File-print.exe"))
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.delenv("ProgramFiles", raising=False)
    monkeypatch.delenv("ProgramFiles(x86)", raising=False)
    monkeypatch.setattr(printing.shutil, "which", lambda _: None)
    monkeypatch.chdir(working_dir)
    fake = working_dir / "vendor" / "SumatraPDF.exe"
    fake.parent.mkdir()
    fake.write_bytes(b"fake")
    monkeypatch.setattr(
        printing, "__file__", str(working_dir / "core" / "src" / "printing.py")
    )

    assert printing._find_sumatra() is None
