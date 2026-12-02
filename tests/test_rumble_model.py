import sys
import threading
from types import ModuleType, SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app as server
import rumble_model as model


@pytest.fixture
def isolated_model(monkeypatch, tmp_path):
    monkeypatch.setenv("RUMBLE_APP_HOME", str(tmp_path / "app"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(model, "MODEL_FILES", {"config.json": 3, "model.safetensors": 4})
    monkeypatch.setattr(server.engine, "model", None)
    monkeypatch.setattr(server, "model_download_state", {
        "active": False, "target": None, "state": "idle", "message": "", "error": None,
    })
    return tmp_path


def populate(directory):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "config.json").write_bytes(b"abc")
    (directory / "model.safetensors").write_bytes(b"abcd")


def test_bundled_and_cached_model_resolution(isolated_model):
    assert model.resolved_dir() is None
    (model.download_dir()).mkdir(parents=True)
    (model.download_dir() / "model.safetensors").write_bytes(b"a")
    assert model.resolved_dir() is None
    populate(model.download_dir())
    assert model.resolved_dir() == model.download_dir()
    bundled = model.app_home() / "model"
    populate(bundled)
    assert model.resolved_dir() == bundled


def test_download_uses_pinned_local_directory(isolated_model, monkeypatch):
    import huggingface_hub
    calls = []

    def snapshot(repo, **kwargs):
        calls.append((repo, kwargs))
        populate(model.download_dir())

    monkeypatch.setattr(huggingface_hub, "snapshot_download", snapshot)
    assert model.download_rumble_model() == model.download_dir()
    assert model.download_rumble_model() == model.download_dir()
    assert len(calls) == 1
    repo, kwargs = calls[0]
    assert repo == model.MODEL_ID
    assert kwargs["revision"] == model.MODEL_REVISION
    assert kwargs["local_dir"] == str(model.download_dir())
    assert model.download_dir() == isolated_model / "local" / "RumbleJapanese" / "hf_cache" / "rumble-2-flash"


def test_missing_model_does_not_load_or_download(isolated_model, monkeypatch):
    monkeypatch.setattr(server, "download_rumble_model", lambda: pytest.fail("unexpected download"))
    with pytest.raises(RuntimeError, match="未取得"):
        server.ModelEngine().load()
    with TestClient(server.app) as client:
        assert not client.get("/api/health").json()["rumble_available"]
        assert 'id="downloadRumbleBtn"' in client.get("/").text
        r = client.post("/api/transcribe", files={"audio": ("test.wav", b"test", "audio/wav")})
        assert r.status_code == 409 and "未取得" in r.json()["detail"]
        with client.websocket_connect("/api/live") as ws:
            ws.send_json({"type": "start", "language": "ja", "sample_rate": 16000})
            event = ws.receive_json()
            assert event["type"] == "error" and "未取得" in event["message"]


def test_download_endpoint_and_retry(isolated_model, monkeypatch):
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    calls = []

    def download():
        calls.append(1)
        entered.set()
        assert release.wait(5)
        if len(calls) == 1:
            raise OSError("offline")
        populate(model.download_dir())

    original = server._run_model_download

    def run(name):
        try:
            original(name)
        finally:
            finished.set()

    monkeypatch.setattr(server, "download_rumble_model", download)
    monkeypatch.setattr(server, "_run_model_download", run)
    monkeypatch.setattr(server.engine, "load", lambda: pytest.fail("download must not load the model"))
    with TestClient(server.app) as client:
        for success in (False, True):
            entered.clear(); release.clear(); finished.clear()
            try:
                assert client.post("/api/models/rumble/download").status_code == 202
                assert entered.wait(5)
                health = client.get("/api/health").json()
                assert health["model_download"]["active"] and not health["rumble_available"]
                assert client.post("/api/models/rumble/download").status_code == 409
            finally:
                release.set()
                assert finished.wait(5)
            health = client.get("/api/health").json()
            assert health["rumble_available"] is success
            assert health["model_download"]["state"] == ("done" if success else "error")
            assert not health["model_loaded"]


def test_load_resolves_new_model_after_download(isolated_model, monkeypatch):
    import torch
    calls = []
    recognizer = server.ModelEngine()
    populate(model.download_dir())
    monkeypatch.setenv("RUMBLE_DEVICE", "cpu")
    # Replace the import target itself: Transformers' lazy-module exports can
    # resolve the real class again when the application uses a from-import.
    fake_transformers = ModuleType("transformers")
    fake_transformers.AutoProcessor = SimpleNamespace(
        from_pretrained=lambda path, **kw: calls.append((path, kw)) or object())
    loaded = SimpleNamespace(to=lambda device: SimpleNamespace(eval=lambda: object()))
    fake_transformers.AutoModelForMultimodalLM = SimpleNamespace(
        from_pretrained=lambda path, **kw: calls.append((path, kw)) or loaded)
    monkeypatch.setitem(sys.modules, "transformers", fake_transformers)
    recognizer.load()
    assert len(calls) == 2
    assert all(path == str(model.download_dir()) and kw["local_files_only"] for path, kw in calls)
    assert calls[1][1]["dtype"] == torch.float32
