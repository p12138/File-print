"""打印通道辅助函数测试。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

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



@pytest.mark.parametrize(
    ("fit", "color", "expected"),
    [
        (True, True, ["fit", "color"]),
        (False, False, ["noscale", "monochrome"]),
        (True, False, ["fit", "monochrome"]),
        (False, True, ["noscale", "color"]),
    ],
)
def test_sumatra_args_fit_and_color_combinations(fit, color, expected):
    args = printing._sumatra_args(
        "sumatra.exe", Path("test.pdf"), "Printer", 1, "simplex", fit, color
    )

    settings = args[args.index("-print-settings") + 1].split(",")
    assert settings == expected


def test_ghostscript_args_fit_and_color_combinations():
    fit_color = printing._ghostscript_args(
        "gswin64c.exe", Path("test.pdf"), "Printer", 1, "simplex", True, True
    )
    no_fit_mono = printing._ghostscript_args(
        "gswin64c.exe", Path("test.pdf"), "Printer", 1, "simplex", False, False
    )

    assert "-dPDFFitPage" in fit_color
    assert "-sColorConversionStrategy=Color" in fit_color
    assert "-dPDFFitPage" not in no_fit_mono
    assert "-sColorConversionStrategy=Gray" in no_fit_mono
