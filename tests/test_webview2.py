"""WebView2 自检模块的单元测试。"""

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
    monkeypatch.setattr(webview2, "_installer_path", lambda: None)
    ok, reason = webview2.ensure_runtime()
    assert not ok
    assert "WebView2" in reason or "NET Framework" in reason


def test_missing_runtime_triggers_install(monkeypatch, tmp_path):
    """模拟缺运行时但有安装器：应调用静默安装并在装好后返回 True。"""
    calls = []

    def fake_install(installer, timeout=600):
        calls.append(installer)
        return True

    fake_exe = tmp_path / "MicrosoftEdgeWebview2Setup.exe"
    fake_exe.write_bytes(b"MZ")
    monkeypatch.setattr(webview2, "runtime_version", lambda: "120.0.2210.61")
    monkeypatch.setattr(webview2, "_installer_path", lambda: fake_exe)
    monkeypatch.setattr(webview2, "_run_silent_install", fake_install)
    # runtime_version 被 mock 成有值，is_runtime_available 首次就会通过；
    # 再包一层让首检失败、安装后成功
    state = {"checked": False}

    def version_side_effect():
        if state["checked"]:
            return "120.0.2210.61"
        state["checked"] = True
        return None

    monkeypatch.setattr(webview2, "runtime_version", version_side_effect)
    ok, reason = webview2.ensure_runtime()
    assert ok
    assert len(calls) == 1
    assert calls[0] == fake_exe


def test_install_failure_reports_reason(monkeypatch, tmp_path):
    fake_exe = tmp_path / "MicrosoftEdgeWebview2Setup.exe"
    fake_exe.write_bytes(b"MZ")
    monkeypatch.setattr(webview2, "runtime_version", lambda: None)
    monkeypatch.setattr(webview2, "_net_framework_ok", lambda: True)
    monkeypatch.setattr(webview2, "_installer_path", lambda: fake_exe)
    monkeypatch.setattr(webview2, "_run_silent_install", lambda *a, **k: False)
    ok, reason = webview2.ensure_runtime()
    assert not ok
    assert "自动安装失败" in reason
