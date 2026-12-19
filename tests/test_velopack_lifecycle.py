"""Entry-point regression for installed and portable frozen builds."""
import sys
from types import SimpleNamespace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import windows_main


def test_portable_source_skips_sdk(monkeypatch):
    monkeypatch.delattr(windows_main.sys, 'frozen', raising=False)
    monkeypatch.setitem(sys.modules, 'velopack', SimpleNamespace(App=lambda: pytest.fail('unexpected SDK')))
    windows_main.initialize_velopack()


def test_frozen_lifecycle_runs_without_auto_apply(monkeypatch):
    calls = []
    class App:
        def set_auto_apply_on_startup(self, value):
            calls.append(('auto', value))
            return self
        def run(self):
            calls.append(('run',))
    monkeypatch.setattr(windows_main.sys, 'frozen', True, raising=False)
    monkeypatch.setitem(sys.modules, 'velopack', SimpleNamespace(App=App))
    windows_main.initialize_velopack()
    assert calls == [('auto', False), ('run',)]


def test_normal_launch_runs_sdk_before_main(monkeypatch):
    calls = []
    monkeypatch.setattr(windows_main.multiprocessing, 'freeze_support', lambda: calls.append('freeze'))
    monkeypatch.setattr(windows_main, 'initialize_velopack', lambda: calls.append('sdk'))
    monkeypatch.setattr(windows_main, 'main', lambda: calls.append('main'))
    windows_main.run_application()
    assert calls == ['freeze', 'sdk', 'main']


def test_sdk_error_logged_and_not_swallowed(tmp_path, monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    monkeypatch.setattr(windows_main, 'initialize_velopack', lambda: (_ for _ in ()).throw(RuntimeError('sdk failed')))
    shown = []
    monkeypatch.setattr(windows_main, 'show_error', shown.append)
    monkeypatch.setattr(windows_main, 'main', lambda: pytest.fail('must not launch'))
    with pytest.raises(RuntimeError, match='sdk failed'):
        windows_main.run_application()
    assert 'sdk failed' in (tmp_path / 'RumbleJapanese' / 'last-error.log').read_text()
    assert shown and 'sdk failed' in shown[0]


def test_smoke_uses_normal_lifecycle(tmp_path, monkeypatch):
    import json
    calls = []
    monkeypatch.setattr(windows_main.multiprocessing, 'freeze_support', lambda: calls.append('freeze'))
    monkeypatch.setattr(windows_main, 'initialize_velopack', lambda: calls.append('sdk'))
    monkeypatch.setattr(windows_main, 'verify_gui_runtime', lambda: calls.append('gui'))
    monkeypatch.setattr(windows_main, 'main', lambda: pytest.fail('smoke must not open window'))
    report = tmp_path / 'report.json'
    windows_main.run_application(smoke_report=report)
    assert calls == ['freeze', 'sdk', 'gui']
    assert json.loads(report.read_text())['ok']
