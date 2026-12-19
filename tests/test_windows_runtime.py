from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from windows_main import blocked_gui_assembly
import pytest


@pytest.mark.parametrize("zone,blocked", [(None, False), ("2", False), ("3", True), ("4", True)])
def test_blocked_gui_assembly(tmp_path, zone, blocked):
    dll = tmp_path / "_internal/pythonnet/runtime/Python.Runtime.dll"
    dll.parent.mkdir(parents=True)
    dll.write_bytes(b"test")
    if zone is not None:
        Path(str(dll) + ":Zone.Identifier").write_text("[ZoneTransfer]\nZoneId=" + zone)
    assert blocked_gui_assembly(tmp_path) == (dll if blocked else None)


@pytest.mark.parametrize("stdout_missing,stderr_missing", [(True, True), (True, False), (False, True), (False, False)])
def test_uvicorn_config_with_or_without_console(monkeypatch, stdout_missing, stderr_missing):
    import io
    import uvicorn
    from windows_main import local_server_config

    with monkeypatch.context() as context:
        context.setattr(sys, "stdout", None if stdout_missing else io.StringIO())
        context.setattr(sys, "stderr", None if stderr_missing else io.StringIO())
        config = local_server_config(uvicorn, lambda *args: None, 12345)
    assert config.host == "127.0.0.1" and config.port == 12345
    assert not config.access_log
    if stdout_missing or stderr_missing:
        assert config.log_config is None
    else:
        assert config.log_config == uvicorn.config.LOGGING_CONFIG


def test_consoleless_startup_error_is_still_logged_and_shown(monkeypatch, tmp_path):
    import windows_main

    messages = []

    def broken_gui():
        raise RuntimeError("synthetic startup failure")

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(windows_main, "verify_gui_runtime", broken_gui)
    monkeypatch.setattr(windows_main, "show_error", messages.append)
    with monkeypatch.context() as context:
        context.setattr(sys, "stdout", None)
        context.setattr(sys, "stderr", None)
        with pytest.raises(RuntimeError, match="synthetic startup failure"):
            windows_main.main()
    log = tmp_path / "RumbleJapanese" / "last-error.log"
    assert "synthetic startup failure" in log.read_text(encoding="utf-8")
    assert len(messages) == 1 and str(log) in messages[0]


def test_private_webview_start_requires_explicit_keyword_support():
    from windows_main import require_private_webview_start

    def supported(gui=None, private_mode=True, *, menu=None):
        raise AssertionError("Do not open a window while checking compatibility")

    def legacy(gui=None, debug=False, **kwargs):
        pass

    def positional_only(private_mode, /, menu=None):
        pass

    require_private_webview_start(supported)
    for unsupported in (legacy, positional_only):
        with pytest.raises(RuntimeError, match="private_mode.*menu"):
            require_private_webview_start(unsupported)
    with pytest.raises(RuntimeError, match="API"):
        require_private_webview_start(None)


def test_verify_gui_runtime_rejects_legacy_webview_before_binding(monkeypatch):
    from types import SimpleNamespace
    import windows_main

    def legacy(gui=None, debug=False):
        raise AssertionError("Do not open an incompatible GUI")

    monkeypatch.setattr(windows_main, "blocked_gui_assembly", lambda _: None)
    monkeypatch.setitem(sys.modules, "webview", SimpleNamespace(start=legacy))
    with pytest.raises(RuntimeError, match="private_mode.*menu"):
        windows_main.verify_gui_runtime()


@pytest.mark.parametrize("profile,data_name", [(None, "RumbleJapanese"), ("haas-onnx", "RumbleJapaneseHaasLite")])
def test_profile_separates_windows_data_and_models(monkeypatch, tmp_path, profile, data_name):
    from paths import user_model_subdir
    from windows_main import windows_user_data_dir

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("RUMBLE_MODEL_HOME", raising=False)
    if profile is None:
        monkeypatch.delenv("RUMBLE_PROFILE", raising=False)
    else:
        monkeypatch.setenv("RUMBLE_PROFILE", profile)
    assert windows_user_data_dir() == tmp_path / data_name
    assert user_model_subdir("haas_v15") == tmp_path / data_name / "models" / "haas_v15"
