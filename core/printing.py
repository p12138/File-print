"""Windows 打印通道。

按 SumatraPDF -> Ghostscript -> ShellExecute 的顺序降级。
所有异常都在本模块内转换为结果字典，不向调用方抛出。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

SUPPORTED = os.name == "nt"
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _hidden_kwargs() -> dict[str, Any]:
    if os.name == "nt" and _CREATE_NO_WINDOW:
        return {"creationflags": _CREATE_NO_WINDOW}
    return {}


def hidden_kwargs() -> dict[str, Any]:
    """供打印任务模块复用隐藏窗口参数。"""
    return _hidden_kwargs()


def _clean_printers(names: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for raw_name in names:
        name = str(raw_name or "").strip()
        if not name:
            continue
        lowered = name.lower()
        if "fax" in lowered or "onenote" in lowered:
            continue
        if name in seen:
            continue
        seen.add(name)
        result.append(name)
    return result


def list_printers() -> list[str]:
    """返回本机打印机名称，过滤 Fax 和 OneNote。"""

    if not SUPPORTED:
        return []

    names: list[str] = []

    try:
        import win32print  # type: ignore

        flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
        for entry in win32print.EnumPrinters(flags, None, 2):
            names.append(str(entry.get("pPrinterName", "")))
    except Exception:
        names = []

    if not names:
        command = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Printer | Select-Object -ExpandProperty Name"
        try:
            completed = subprocess.run(
                ["powershell", "-NoProfile", "-Command", command],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
                **_hidden_kwargs(),
            )
            if completed.returncode == 0:
                names = [
                    line.strip()
                    for line in completed.stdout.splitlines()
                    if line.strip()
                ]
        except Exception:
            names = []

    if not names:
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows NT\CurrentVersion\Devices",
            ) as key:
                index = 0
                while True:
                    try:
                        name, _value, _kind = winreg.EnumValue(key, index)
                    except OSError:
                        break
                    names.append(str(name))
                    index += 1
        except Exception:
            pass

    return _clean_printers(names)


def find_sumatra() -> str | None:
    """返回 SumatraPDF 路径的公共入口。"""
    return _find_sumatra()


def _find_sumatra() -> str | None:
    candidates: list[Path] = [Path(sys.executable).parent / "SumatraPDF.exe"]
    bundle_dir = getattr(sys, "_MEIPASS", "")
    if bundle_dir:
        candidates.append(Path(bundle_dir) / "vendor" / "SumatraPDF.exe")
    if getattr(sys, "frozen", False) is not True:
        candidates.append(Path(__file__).resolve().parent.parent / "vendor" / "SumatraPDF.exe")
    if getattr(sys, "frozen", False):
        # PyInstaller 6.x onedir：资源在 exe 旁的 _internal 目录里（单文件模式无此目录，探测失败即跳过）
        candidates.append(Path(sys.executable).parent / "_internal" / "vendor" / "SumatraPDF.exe")

    local_app_data = os.environ.get("LOCALAPPDATA", "")
    if local_app_data:
        candidates.append(Path(local_app_data) / "SumatraPDF" / "SumatraPDF.exe")

    for env_name in ("ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(env_name, "")
        if base:
            candidates.append(Path(base) / "SumatraPDF" / "SumatraPDF.exe")

    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)

    for executable in ("SumatraPDF", "SumatraPDF.exe"):
        found = shutil.which(executable)
        if found:
            return found
    return None


def _find_ghostscript() -> str | None:
    for executable in ("gswin64c", "gswin32c", "gswin64c.exe", "gswin32c.exe"):
        found = shutil.which(executable)
        if found:
            return found

    for env_name in ("ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(env_name, "")
        if not base:
            continue
        gs_root = Path(base) / "gs"
        if not gs_root.is_dir():
            continue
        try:
            versions = sorted(
                (path for path in gs_root.iterdir() if path.is_dir()),
                key=lambda path: path.name.lower(),
                reverse=True,
            )
        except OSError:
            continue
        for version_dir in versions:
            for executable in ("gswin64c.exe", "gswin32c.exe"):
                candidate = version_dir / "bin" / executable
                if candidate.is_file():
                    return str(candidate)
    return None


def effective_duplex(duplex: str, booklet: bool = False) -> str:
    """Normalize a duplex mode and force short-edge flip for booklets."""

    mode = str(duplex or "simplex").strip().lower()
    if mode not in {"simplex", "long", "short"}:
        mode = "simplex"
    if booklet:
        mode = "short"
    return mode


def _sumatra_args(
    executable: str,
    path: Path,
    printer: str,
    copies: int,
    duplex: str,
    fit: bool = True,
    color: bool = True,
) -> list[str]:
    settings: list[str] = []
    if copies > 1:
        settings.append(f"{copies}x")
    if duplex == "long":
        settings.append("duplexlong")
    elif duplex == "short":
        settings.append("duplexshort")
    settings.append("fit" if fit else "noscale")
    settings.append("color" if color else "monochrome")
    return [
        executable,
        "-print-to",
        printer,
        "-print-settings",
        ",".join(settings),
        "-silent",
        str(path),
    ]


def _ghostscript_args(
    executable: str,
    path: Path,
    printer: str,
    copies: int,
    duplex: str,
    fit: bool = True,
    color: bool = True,
) -> list[str]:
    args = [
        executable,
        "-q",
        "-dNOPAUSE",
        "-dBATCH",
        "-dNoCancel",
        "-sDEVICE=mswinpr2",
        f"-sOutputFile=%printer%{printer}",
    ]
    if copies > 1:
        args.append(f"-dNumCopies={copies}")
    if fit:
        args.append("-dPDFFitPage")
    args.append(
        "-sColorConversionStrategy=Color" if color
        else "-sColorConversionStrategy=Gray"
    )
    if duplex in {"long", "short"}:
        args.append("-dDuplex")
        if duplex == "short":
            args.append("-dTumble")
    args.append(str(path))
    return args


def _run(args: list[str]) -> tuple[bool, str]:
    try:
        completed = subprocess.run(
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            **_hidden_kwargs(),
        )
        if completed.returncode == 0:
            return True, ""
        detail = (completed.stderr or completed.stdout or "").strip()
        return False, detail or f"退出码 {completed.returncode}"
    except Exception as exc:
        return False, str(exc)


def _result(ok: bool, method: str, cmd: str | None, message: str) -> dict[str, Any]:
    return {"ok": ok, "method": method, "cmd": cmd, "message": message}


def print_pdf(
    path: str,
    printer: str,
    copies: int = 1,
    duplex: str = "simplex",
    dry_run: bool = False,
    fit: bool = True,
    color: bool = True,
) -> dict[str, Any]:
    """尝试发送 PDF 到打印机；全部失败时返回 ok=False，不抛异常。"""

    try:
        pdf_path = Path(str(path or ""))
        if not pdf_path.is_file():
            return _result(False, "none", None, "PDF 文件不存在，无法打印")

        try:
            copy_count = max(1, min(99, int(copies)))
        except (TypeError, ValueError):
            copy_count = 1
        duplex_mode = effective_duplex(duplex)
        printer_name = str(printer or "").strip()

        failures: list[str] = []

        sumatra = _find_sumatra()
        if sumatra and printer_name:
            args = _sumatra_args(
                sumatra, pdf_path, printer_name, copy_count, duplex_mode, fit, color
            )
            command = subprocess.list2cmdline(args)
            if dry_run:
                return _result(
                    True,
                    "sumatrapdf",
                    command,
                    "仅测试通道：将使用 SumatraPDF，不会真的发送打印任务",
                )
            ok, detail = _run(args)
            if ok:
                return _result(
                    True,
                    "sumatrapdf",
                    command,
                    "已通过 SumatraPDF 发送打印任务",
                )
            failures.append(f"SumatraPDF：{detail}")
        elif sumatra:
            failures.append("SumatraPDF：未选择打印机")

        ghostscript = _find_ghostscript()
        if ghostscript and printer_name:
            args = _ghostscript_args(
                ghostscript, pdf_path, printer_name, copy_count, duplex_mode, fit, color
            )
            command = subprocess.list2cmdline(args)
            if dry_run:
                return _result(
                    True,
                    "ghostscript",
                    command,
                    "仅测试通道：将使用 Ghostscript，不会真的发送打印任务",
                )
            ok, detail = _run(args)
            if ok:
                return _result(
                    True,
                    "ghostscript",
                    command,
                    "已通过 Ghostscript 发送打印任务",
                )
            failures.append(f"Ghostscript：{detail}")
        elif ghostscript:
            failures.append("Ghostscript：未选择打印机")

        shell_eligible = copy_count == 1 and duplex_mode == "simplex"
        if shell_eligible and os.name == "nt":
            command = f'os.startfile({str(pdf_path)!r}, "print")'
            if dry_run:
                return _result(
                    True,
                    "shellexecute",
                    command,
                    "仅测试通道：将使用 Windows 默认程序打印，不会真的发送打印任务",
                )
            try:
                os.startfile(str(pdf_path), "print")  # type: ignore[attr-defined]
                return _result(
                    True,
                    "shellexecute",
                    command,
                    "已交给 Windows 默认 PDF 程序，请在程序中选择目标打印机",
                )
            except Exception as exc:
                failures.append(f"ShellExecute：{exc}")
        else:
            if not shell_eligible:
                failures.append("ShellExecute：仅支持单份、单面打印")

        if failures:
            detail = "；".join(failures)
            if "WinError 1155" in detail:
                message = (
                    "这台电脑没有可用的 PDF 打印程序。"
                    "请把 SumatraPDF.exe 放到本程序同目录，或安装任意 PDF 阅读器后重试。"
                )
            else:
                message = "打印通道均不可用：" + detail
        else:
            message = "未找到可用的打印通道，请安装 SumatraPDF 或 Ghostscript"
        return _result(False, "none", None, message)
    except Exception as exc:
        return _result(False, "none", None, f"打印失败：{exc}")