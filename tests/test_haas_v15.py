"""Haas v1.5 selected-model integration and model manifest integrity."""
from __future__ import annotations

import json
import time
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

import app as server
from asr_options import TranscriptionOptions
from haas_v15_engine import (
    HAAS_V15_FILES, HAAS_V15_REVISION, HAAS_V15_SIZES,
    HAAS_V15_SUBDIR, HaasV15Engine, _vocabulary, complete,
    download_haas_v15, verify_download_hashes,
)


def test_haas_v15_ui_health_and_language():
    client = TestClient(server.app)
    assert 'value="haas_v15"' in client.get("/").text
    assert 'id="downloadHaasV15Btn"' in client.get("/").text
    assert client.get("/api/health?model=haas_v15").json()["model"] == "third-intelligence/Haas-ja-v1.5"
    assert server.select_engine(TranscriptionOptions(model="haas_v15"), "ja") is server.haas_v15_engine
    with pytest.raises(ValueError):
        server.select_engine(TranscriptionOptions(model="haas_v15"), "en")
    result = client.post("/api/transcribe", data={"model": "haas_v15", "language": "en"},
                         files={"audio": ("file.wav", b"fake", "audio/wav")})
    assert result.status_code == 400


def test_manifest_complete_checks_size_and_config(tmp_path):
    root = tmp_path / HAAS_V15_SUBDIR
    root.mkdir()
    assert not complete(root)
    for name in HAAS_V15_FILES:
        with (root / name).open("wb") as stream:
            stream.truncate(HAAS_V15_SIZES[name])
    assert not complete(root)
    (root / "config.json").write_text(json.dumps({"format": 1, "modes": ["verbatim", "intended"]}))
    # Model manifest pins exact bytes, including config; tampering is rejected.
    assert not complete(root)
    assert HAAS_V15_REVISION == "c456bae7792f550169e40c6141ce311f112795c7"


def test_engine_options_and_offline_fallback(monkeypatch, tmp_path):
    engine = HaasV15Engine(tmp_path, fallback_dir=tmp_path / "other")
    assert not engine.available()
    with pytest.raises(RuntimeError):
        engine.load()
    calls = []
    engine.model = SimpleNamespace(transcribe=lambda audio, **kwargs: calls.append((audio, kwargs)) or " 認識結果 ")
    with pytest.raises(ValueError):
        engine.transcribe(np.ones(2), "en")
    assert engine.transcribe(np.empty(0), "ja") == ""
    assert engine.transcribe(np.ones(16000, dtype=np.float64), "ja",
                             TranscriptionOptions(model="haas_v15", verbatim=False,
                                                  vocabulary="Haas=ハース")) == "認識結果"
    assert len(calls) == 1
    assert calls[0][0].dtype == np.float32
    assert calls[0][1]["mode"] == "intended"
    assert calls[0][1]["vocabulary"].words["Haas"] == ("ハース",)
    with pytest.raises(ValueError):
        engine.transcribe(np.array([np.nan], dtype=np.float32), "ja")


def test_model_download_pinned_and_fails_closed(monkeypatch, tmp_path):
    import sys
    captured = {}
    def fake_download(repo, *, revision, local_dir, allow_patterns):
        captured.update(repo=repo, revision=revision, local_dir=local_dir, allow_patterns=allow_patterns)
        # An empty download must never report success.
    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(snapshot_download=fake_download))
    with pytest.raises(RuntimeError, match="不完全"):
        download_haas_v15(tmp_path)
    assert captured["repo"] == "third-intelligence/Haas-ja-v1.5-ONNX"
    assert captured["revision"] == HAAS_V15_REVISION
    assert captured["allow_patterns"] == [f"{HAAS_V15_SUBDIR}/{f}" for f in HAAS_V15_FILES]


def test_model_checksum_failure(tmp_path):
    (tmp_path / "config.json").write_bytes(b"tampered")
    with pytest.raises(RuntimeError, match="decoder.bin|config.json"):
        verify_download_hashes(tmp_path)


def test_vocabulary_has_written_form_and_reading():
    assert _vocabulary("") is None
    vocab = _vocabulary("Haas=ハース")
    assert vocab.words["Haas"] == ("ハース",)


def test_focus_tokens_are_scoped_single_use_and_expire():
    token = "c" * 32
    vp = np.ones(192, dtype=np.float32)
    try:
        server.focus_tokens[token] = (time.monotonic(), vp)
        with pytest.raises(ValueError):
            server.consume_focus_token(token, "rumble")
        with pytest.raises(ValueError):
            server.consume_focus_token([], "haas_v15")
        assert server.consume_focus_token(token, "haas_v15") is vp
        with pytest.raises(ValueError):
            server.consume_focus_token(token, "haas_v15")
        server.focus_tokens[token] = (time.monotonic() - server.FOCUS_TTL_SECONDS - 1, vp)
        with pytest.raises(ValueError):
            server.consume_focus_token(token, "haas_v15")
    finally:
        server.focus_tokens.pop(token, None)


def test_native_stream_rejects_bad_audio_and_drains(monkeypatch):
    from live import HaasV15NativeLiveStream, LiveError
    from ondevice.common.live import LiveSession

    # Use the actual upstream phrase segmentation, but a tiny deterministic
    # stream implementation to avoid shipping 733MB weights into CI.
    class FakeStream:
        text = ""
        def push(self, samples):
            self.text = "仮結果" if np.max(np.abs(samples)) > 0 else ""
        def ready(self):
            return False
        def flush(self):
            return "確定結果"

    class FakeModel:
        def make_stream_session(self, **kwargs):
            return FakeStream()
        def transcribe(self, audio, **kwargs):
            return "確定結果"

    engine = SimpleNamespace(load=lambda: None, model=FakeModel())
    events = []
    with pytest.raises(LiveError):
        HaasV15NativeLiveStream(44100, "ja", engine, events.append,
                                TranscriptionOptions(model="haas_v15"))
    session = HaasV15NativeLiveStream(16000, "ja", engine, events.append,
                                      TranscriptionOptions(model="haas_v15"))
    for payload in (b"abc", np.array([np.nan], dtype="<f4").tobytes(),
                    np.array([1.5], dtype="<f4").tobytes()):
        with pytest.raises(LiveError):
            session.append_bytes(payload)
    session.start()
    session.append_bytes(np.ones(16000, dtype="<f4").tobytes())
    session.stop()
    assert session.finished.wait(8)
    assert events[-1]["type"] == "finished"
    assert any(e["type"] == "commit" and e["text"] == "確定結果" for e in events)
    with pytest.raises(LiveError):
        session.append_bytes(np.ones(2, dtype="<f4").tobytes())


def test_focus_upload_rejects_bad_types_and_malformed_tokens(monkeypatch):
    monkeypatch.setattr(server.haas_v15_engine, "available", lambda: False)
    client = TestClient(server.app)
    assert client.post("/api/models/haas_v15/focus", files={
        "audio": ("fake.exe", b"MZ", "application/octet-stream")}).status_code == 400
    assert client.post("/api/models/haas_v15/focus", files={
        "audio": ("clip.wav", b"invalid", "audio/wav")}).status_code == 409
    assert client.post("/api/transcribe", data={
        "model": "haas_v15", "focus_token": "not-a-token"}, files={
        "audio": ("clip.wav", b"invalid", "audio/wav")}).status_code == 400


def test_verified_admission_and_staged_failure(monkeypatch, tmp_path):
    import hashlib
    import sys
    import haas_v15_engine as h
    payload = {n: b"valid" for n in h.HAAS_V15_FILES}
    payload["config.json"] = b'{"format":1,"modes":["verbatim","intended"]}'
    monkeypatch.setattr(h, "HAAS_V15_SIZES", {n: len(b) for n,b in payload.items()})
    monkeypatch.setattr(h, "HAAS_V15_SHA256", {n: hashlib.sha256(b).hexdigest() for n,b in payload.items()})
    corrupt = True
    def download(repo, **kw):
        root = __import__("pathlib").Path(kw["local_dir"]) / h.HAAS_V15_SUBDIR
        root.mkdir()
        for n,b in payload.items():
            (root/n).write_bytes(b"wrong" if corrupt and n == "decoder.bin" else b)
    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(snapshot_download=download))
    root = tmp_path / h.HAAS_V15_SUBDIR
    engine = h.HaasV15Engine(root, root)
    with pytest.raises(RuntimeError):
        h.download_haas_v15(tmp_path)
    assert not root.exists() and not engine.available()
    corrupt = False
    assert h.download_haas_v15(tmp_path) == root
    assert engine.available()
    original = h.verify_download_hashes
    calls = []
    def counted(path):
        calls.append(path)
        return original(path)
    monkeypatch.setattr(h, "verify_download_hashes", counted)
    for _ in range(10):
        assert engine.available()
    assert calls == []
    (root/"decoder.bin").write_bytes(b"wrong")
    assert not engine.available()
    with pytest.raises(RuntimeError):
        engine.load()


def test_focus_idle_expiration(monkeypatch):
    monkeypatch.setattr(server, "FOCUS_TTL_SECONDS", 0.03)
    token = "d" * 32
    server.store_focus_token(token, np.ones(192, dtype=np.float32))
    deadline = time.monotonic() + 2
    while token in server.focus_tokens and time.monotonic() < deadline:
        time.sleep(0.01)
    assert token not in server.focus_tokens


@pytest.mark.parametrize("outcome", ["done", "error", "cancelled"])
def test_job_releases_speaker(monkeypatch, tmp_path, outcome):
    import wave
    source = tmp_path / "source.wav"
    source.write_bytes(b"audio")
    job = server.Job(id="test", name="test.wav", language="ja", source=source,
                     directory=tmp_path, options=TranscriptionOptions(model="haas_v15"),
                     speaker=np.ones(192, dtype=np.float32))
    def convert(src, dst, **kwargs):
        if outcome == "error":
            raise RuntimeError("test error")
        with wave.open(str(dst), "wb") as f:
            f.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            f.writeframes(b"\x00\x00" * 16000)
        return 16000, 1.0
    monkeypatch.setattr(server, "convert_to_wav", convert)
    monkeypatch.setattr(server, "select_engine", lambda *a: SimpleNamespace(load=lambda: None, transcribe=lambda *a, **k: "ok"))
    if outcome == "cancelled":
        job.cancelled.set()
    server.run_job(job)
    assert job.state == outcome
    assert job.speaker is None


def test_live_load_error_closes_without_client_disconnect(monkeypatch):
    import weakref
    from starlette.websockets import WebSocketDisconnect
    token = "e" * 32
    vector = np.ones(192, dtype=np.float32)
    ref = weakref.ref(vector)
    server.store_focus_token(token, vector)
    del vector
    def fail():
        raise RuntimeError("forced load failure")
    monkeypatch.setattr(server.haas_v15_engine, "load", fail)
    with TestClient(server.app).websocket_connect("/api/live") as ws:
        ws.send_json({"type":"start", "language":"ja", "sample_rate":16000,
                      "model":"haas_v15", "focus_token":token})
        assert ws.receive_json()["type"] == "loading"
        assert ws.receive_json()["type"] == "error"
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
        deadline = time.monotonic() + 2
        while (server.live_gate["active"] or ref() is not None) and time.monotonic() < deadline:
            time.sleep(0.01)
        assert not server.live_gate["active"]
        assert ref() is None


@pytest.mark.parametrize("command", ["stop", "cancel", "disconnect"])
def test_live_focus_release_on_exit(monkeypatch, command):
    import weakref
    from starlette.websockets import WebSocketDisconnect
    token = "f" * 32
    vector = np.ones(192, dtype=np.float32)
    ref = weakref.ref(vector)
    server.store_focus_token(token, vector)
    del vector
    class FakeStream:
        text = ""
        def flush(self): return ""
    monkeypatch.setattr(server.haas_v15_engine, "load", lambda: None)
    monkeypatch.setattr(server.haas_v15_engine, "model", SimpleNamespace(make_stream_session=lambda **kw: FakeStream()))
    with TestClient(server.app).websocket_connect("/api/live") as ws:
        ws.send_json({"type":"start", "language":"ja", "sample_rate":16000,
                      "model":"haas_v15", "focus_token":token})
        assert ws.receive_json()["type"] == "loading"
        assert ws.receive_json()["type"] == "ready"
        if command == "disconnect":
            ws.close()
            deadline = time.monotonic() + 2
            while server.live_gate["active"] and time.monotonic() < deadline:
                time.sleep(0.01)
        else:
            ws.send_json({"type":command})
            if command == "stop":
                assert ws.receive_json()["type"] == "finalizing"
                assert ws.receive_json()["type"] == "finished"
            with pytest.raises(WebSocketDisconnect):
                ws.receive_json()
    deadline = time.monotonic() + 2
    while (server.live_gate["active"] or ref() is not None) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not server.live_gate["active"]
    assert ref() is None


def test_live_worker_start_failure_releases_gate_and_allows_retry(monkeypatch):
    import threading
    import weakref
    from starlette.websockets import WebSocketDisconnect
    token = "a" * 32
    vector = np.ones(192, dtype=np.float32)
    ref = weakref.ref(vector)
    server.store_focus_token(token, vector)
    del vector
    original = threading.Thread.start
    def fail_start(thread):
        if thread.name == "haas-v15-live":
            raise RuntimeError("forced thread start failure")
        return original(thread)
    request = {"type":"start", "language":"ja", "sample_rate":16000, "model":"haas_v15"}
    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", fail_start)
        with TestClient(server.app).websocket_connect("/api/live") as ws:
            ws.send_json(dict(request, focus_token=token))
            assert ws.receive_json()["type"] == "error"
            with pytest.raises(WebSocketDisconnect):
                ws.receive_json()
        assert not server.live_gate["active"]
        assert ref() is None
    monkeypatch.setattr(server.haas_v15_engine, "load", lambda: None)
    monkeypatch.setattr(server.haas_v15_engine, "model", SimpleNamespace())
    with TestClient(server.app).websocket_connect("/api/live") as ws:
        ws.send_json(request)
        assert ws.receive_json()["type"] == "loading"
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type":"cancel"})
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
    deadline = time.monotonic() + 2
    while server.live_gate["active"] and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not server.live_gate["active"]
