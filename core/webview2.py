"""WebView2 运行时自检与自动安装。

pywebview 在 WebView2 缺失时会静默回退到 IE 内核（MSHTML），界面能显示
但不认识现代 JS/CSS，表现为「页面打开了却什么点不动」。这里在启动前
主动检测并自动装运行时，把问题消灭在窗口创建之前。
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger("app.webview2")

# WebView2 Evergreen 运行时的注册表 GUID（运行时/Beta/Dev/Canary）
_CLIENT_GUIDS = (
    "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
    "{2CD8A007-E189-409D-A2C8-9AF4EF3C72AA}",
    "{0D50BFEC-CD6A-4F9A-964C-C7416E3ACB10}",
    "{65C35B14-6C1D-4122-AC46-7148CC9D6497}",
)
_MIN_BUILD = (86, 0, 622, 0)


def _parse_build(value: str) -> tuple[int, ...] | None:
    try:
        parts = tuple(int(p) for p in str(value).strip().split("."))
    except ValueError:
        return None
    return parts if len(parts) == 4 else None


def _registry_runtime() -> str | None:
    """照搬 pywebview winforms._is_chromium 的注册表探测。"""
    try:
        import winreg
    except ImportError:  # 非 Windows
        return None

    def read(root_name: str, guid: str) -> str:
        try:
            root = getattr(winreg, root_name)
            if root_name == "HKEY_CURRENT_USER" or os.environ.get("PROCESSOR_ARCHITEW6432"):
                sub = rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{guid}"
            else:
                sub = rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{guid}"
            with winreg.OpenKey(root, sub) as key:
                value, _ = winreg.QueryValueEx(key, "pv")
                return str(value)
        except OSError:
            return "0"

    for guid in _CLIENT_GUIDS:
        for root_name in ("HKEY_CURRENT_USER", "HKEY_LOCAL_MACHINE"):
            build = read(root_name, guid)
            parsed = _parse_build(build)
            if parsed and parsed >= _MIN_BUILD:
                return build
    return None


def _net_framework_ok() -> bool:
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full"
        ) as key:
            release, _ = winreg.QueryValueEx(key, "Release")
        return int(release) >= 394802  # .NET 4.6.2，pywebview WinForms 的底线
    except Exception:  # noqa: BLE001
        return True  # 查不到时不拦路，让 pywebview 自己决定


def runtime_version() -> str | None:
    """返回可用的 WebView2 运行时版本号；不可用返回 None。"""
    return _registry_runtime()


def is_runtime_available() -> bool:
    return runtime_version() is not None and _net_framework_ok()


_BOOTSTRAP = "MicrosoftEdgeWebview2Setup.exe"
# 离线完整安装包（约 280MB，微软 fwlink 2124701 下载），给不能联网的机器：
# 放到 File-print.exe 旁边即可被自动发现并静默安装。
_OFFLINE = (
    "MicrosoftEdgeWebView2RuntimeInstallerX64.exe",
    "MicrosoftEdgeWebView2RuntimeInstaller.exe",
)


def _search_roots() -> list[Path]:
    roots: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:  # PyInstaller 资源目录（单文件=解包临时目录；onedir=_internal）
        roots.append(Path(meipass) / "vendor")
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        roots.append(exe_dir)  # 离线安装包可直接放 exe 旁边
        roots.append(exe_dir / "vendor")
        roots.append(exe_dir / "_internal" / "vendor")
    roots.append(Path(__file__).resolve().parent.parent / "vendor")
    return roots


def _installer_candidates() -> list[Path]:
    """按优先级返回候选安装器：离线包在前（不依赖网络），引导安装器兜底。"""
    found: list[Path] = []
    for root in _search_roots():
        for name in _OFFLINE:
            exe = root / name
            if exe.is_file() and exe not in found:
                found.append(exe)
    for root in _search_roots():
        exe = root / _BOOTSTRAP
        if exe.is_file() and exe not in found:
            found.append(exe)
    return found


def _run_silent_install(installer: Path, timeout: int = 600) -> bool:
    """静默安装 WebView2 运行时（引导安装器需联网下载完整包，可能要几分钟）。"""
    logger.info("开始静默安装 WebView2 运行时：%s", installer)
    try:
        proc = subprocess.run(
            [str(installer), "/silent", "/install"],
            timeout=timeout,
            capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        logger.error("WebView2 安装超时（%s 秒）", timeout)
        return False
    except OSError as exc:
        logger.error("WebView2 安装器启动失败：%s", exc)
        return False
    ok = proc.returncode == 0
    if ok:
        logger.info("WebView2 运行时安装完成")
    else:
        logger.error("WebView2 安装器退出码 %s", proc.returncode)
    return ok


def ensure_runtime() -> tuple[bool, str]:
    """确保 WebView2 可用；必要时静默安装。返回 (是否可用, 说明)。"""
    if is_runtime_available():
        return True, f"WebView2 {runtime_version()}"
    if not _net_framework_ok():
        return False, "缺少 .NET Framework 4.6.2 或更高版本"

    candidates = _installer_candidates()
    if not candidates:
        return False, "未找到 WebView2 安装器，需手动安装"
    for installer in candidates:
        if _run_silent_install(installer):
            version = runtime_version()
            if version is not None:
                return True, f"WebView2 {version}"
    if is_runtime_available():  # 安装器报非零但实际装好了（偶见）
        return True, f"WebView2 {runtime_version()}"
    return False, "WebView2 自动安装失败，请手动安装"
