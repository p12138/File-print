"""WebView2 自检模块的单元测试。"""

import sys

import app as app_module
from core import webview2


def test_runtime_available_on_development_machine():
    """开发机装有 WebView2，检测应为可用。"""
    ok, reason = webview2.ensure_runtime()
    assert ok, reason
    assert "WebView2" in reason


def test_runtime_version_returns_build_string():
    version = webview2.runtime_version()
    assert version is None or len(version.split(".")) == 4


def test_missing_runtime_reports_reason(monkeypatch, tmp_path):
    """模拟缺运行时且无安装器：ensure_runtime 必须返回 False 并说明原因。"""
    monkeypatch.setattr(webview2, "runtime_version", lambda: None)
    monkeypatch.setattr(webview2, "_installer_candidates", lambda: [])
    ok, reason = webview2.ensure_runtime()
    assert not ok
    assert "WebView2" in reason or "NET Framework" in reason


def test_missing_runtime_triggers_install(monkeypatch, tmp_path):
    """模拟缺运行时但有安装器：应调用静默安装并在装好后返回 True。"""
    calls = []

    def fake_install(installer, timeout=600):
        calls.append(installer)
        return True

    fake_exe = tmp_path / "MicrosoftEdgeWebView2RuntimeInstallerX64.exe"
    fake_exe.write_bytes(b"MZ")
    state = {"checked": False}

    def version_side_effect():
        if state["checked"]:
            return "120.0.2210.61"
        state["checked"] = True
        return None

    monkeypatch.setattr(webview2, "runtime_version", version_side_effect)
    monkeypatch.setattr(webview2, "_installer_candidates", lambda: [fake_exe])
    monkeypatch.setattr(webview2, "_run_silent_install", fake_install)
    ok, reason = webview2.ensure_runtime()
    assert ok
    assert calls == [fake_exe]


def test_install_failure_reports_reason(monkeypatch, tmp_path):
    fake_exe = tmp_path / "MicrosoftEdgeWebView2RuntimeInstallerX64.exe"
    fake_exe.write_bytes(b"MZ")
    monkeypatch.setattr(webview2, "runtime_version", lambda: None)
    monkeypatch.setattr(webview2, "_net_framework_ok", lambda: True)
    monkeypatch.setattr(webview2, "_installer_candidates", lambda: [fake_exe])
    monkeypatch.setattr(webview2, "_run_silent_install", lambda *a, **k: False)
    ok, reason = webview2.ensure_runtime()
    assert not ok
    assert "自动安装失败" in reason


def test_offline_installer_preferred_over_bootstrap(tmp_path):
    """离线完整安装包的优先级必须高于引导安装器（后者依赖网络）。"""
    bootstrap = tmp_path / webview2._BOOTSTRAP
    bootstrap.write_bytes(b"MZ")
    monkeypatched_roots = [tmp_path]
    original = webview2._search_roots
    webview2._search_roots = lambda: monkeypatched_roots
    try:
        assert webview2._installer_candidates() == [bootstrap]  # 只有引导器

        offline = tmp_path / "MicrosoftEdgeWebView2RuntimeInstallerX64.exe"
        offline.write_bytes(b"MZ")
        assert webview2._installer_candidates() == [offline, bootstrap]  # 离线包优先
    finally:
        webview2._search_roots = original


def test_installer_found_next_to_exe(monkeypatch, tmp_path):
    """冻结模式下，离线安装包放在 exe 同目录也能被发现。"""
    exe_dir = tmp_path / "app"
    exe_dir.mkdir()
    offline = exe_dir / "MicrosoftEdgeWebView2RuntimeInstallerX64.exe"
    offline.write_bytes(b"MZ")
    monkeypatch.setattr(webview2, "_search_roots", lambda: [exe_dir, exe_dir / "vendor"])
    assert webview2._installer_candidates() == [offline]

def test_native_failure_exits_without_browser_fallback(monkeypatch):
    class StubLogger:
        def info(self, *args, **kwargs):
            pass

        def exception(self, *args, **kwargs):
            pass

    reports = []
    monkeypatch.setattr(sys, "argv", ["app.py"])
    monkeypatch.setattr(app_module.applog, "setup", lambda: StubLogger())
    monkeypatch.setattr(app_module.storage, "cleanup", lambda *args, **kwargs: None)
    monkeypatch.setattr(app_module, "_pick_port", lambda requested: requested)
    monkeypatch.setattr(app_module.printing, "_find_sumatra", lambda: None)
    monkeypatch.setattr(app_module, "_native_status", lambda: "test")
    monkeypatch.setattr(app_module, "_serve", lambda *args, **kwargs: None)
    monkeypatch.setattr(app_module, "_wait_server", lambda *args, **kwargs: True)

    def fail_native(url):
        raise RuntimeError("native boom")

    monkeypatch.setattr(app_module, "_run_native", fail_native)
    monkeypatch.setattr(app_module, "_report_native_failure", reports.append)
    assert app_module.main() != 0
    assert len(reports) == 1
    assert not hasattr(app_module, "webbrowser")
    assert not hasattr(app_module, "_run_browser")
