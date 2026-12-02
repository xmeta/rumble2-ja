from pathlib import Path
from tempfile import TemporaryDirectory
import wave

import numpy as np
from fastapi.testclient import TestClient

from app import app, iter_audio_chunks, split_ranges, LANGUAGES, EXTENSIONS


def test_language_codes():
    assert LANGUAGES["ja"] == "Japanese"
    assert LANGUAGES["auto"] is None


def test_audio_splitting():
    assert split_ranges(0, 16000) == []
    assert split_ranges(16000, 16000) == [(0, 16000)]
    assert split_ranges(16000 * 49, 16000) == [
        (0, 16000 * 24),
        (16000 * 24, 16000 * 48),
        (16000 * 48, 16000 * 49),
    ]


def test_streaming_wav():
    with TemporaryDirectory() as folder:
        file = Path(folder) / "sample.wav"
        with wave.open(str(file), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes((np.zeros(16000 * 25, dtype="<i2")).tobytes())
        chunks = list(iter_audio_chunks(file))
        assert len(chunks) == 2
        assert chunks[0].shape == (16000 * 24,)
        assert chunks[1].shape == (16000,)
        assert chunks[0].dtype == np.float32


def test_http_local_ui_and_validation():
    client = TestClient(app)
    assert client.get("/").status_code == 200
    assert "Rumble 日本語文字起こし" in client.get("/").text
    assert client.get("/api/health").json()["model"] == "Reson8/Rumble-2-Flash"
    assert client.get("/api/jobs/doesnotexist").status_code == 404
    assert client.post("/api/transcribe",data={"language":"invalid"},files={"audio":("file.wav",b"hey","audio/wav")}).status_code == 400
    assert client.post("/api/transcribe",data={"language":"ja"},files={"audio":("file.exe",b"hey","application/octet-stream")}).status_code == 400
    assert client.post("/api/transcribe",data={"language":"ja"},files={"audio":("file.wav",b"","audio/wav")}).status_code == 400


def test_file_noise_toggle_uses_48k_then_16k(monkeypatch, tmp_path):
    import app as server
    from asr_options import TranscriptionOptions

    source=tmp_path/"sample.wav"
    source.write_bytes(b"fake")
    directory=tmp_path/"job"
    directory.mkdir()
    calls=[]
    def convert(source, dest, sample_rate=16000):
        assert sample_rate==48000
        calls.append("convert_48k")
        with wave.open(str(dest),"wb") as writer:
            writer.setnchannels(1)
            writer.setsampwidth(2)
            writer.setframerate(48000)
            writer.writeframes(np.zeros(48000,dtype="<i2").tobytes())
        return 48000,1.0
    monkeypatch.setattr(server,"convert_to_wav",convert)
    monkeypatch.setattr(server,"model_ready",lambda mode: True)
    def filter_chunk(audio):
        assert len(audio)==48000
        calls.append("isolator")
        return np.zeros(16000,dtype=np.float32)
    monkeypatch.setattr(server,"reduce_file_chunk",filter_chunk)
    monkeypatch.setattr(server.engine,"load",lambda: None)
    def transcribe(audio,language,options=None,*,verify=False):
        assert len(audio)==16000
        assert options.noise_reduction
        calls.append("asr")
        return "こんにちは。"
    monkeypatch.setattr(server.engine,"transcribe",transcribe)
    job=server.Job(
        id="noise-test",name="sample.wav",source=source,directory=directory,
        language="ja",options=TranscriptionOptions(noise_reduction=True),
    )
    server.run_job(job)
    assert job.state=="done",job.error
    assert job.text=="こんにちは。"
    assert calls==["convert_48k","isolator","asr"]


def test_security_headers_and_host_origin_checks():
    import app as server

    client = TestClient(server.app)
    res = client.get("/")
    assert res.status_code == 200
    assert res.headers.get("x-content-type-options") == "nosniff"
    assert res.headers.get("x-frame-options") == "DENY"
    assert res.headers.get("referrer-policy") == "no-referrer"
    csp = res.headers.get("content-security-policy", "")
    assert "default-src 'self'" in csp
    assert "script-src 'self' 'wasm-unsafe-eval'" in csp
    assert client.get("/static/app.js").status_code == 200

    assert client.get("/api/health", headers={"host": "example.com:18765"}).status_code == 403
    assert client.post(
        "/api/transcribe",
        headers={"origin": "https://example.com"},
        data={"language": "ja"},
        files={"audio": ("a.wav", b"1234", "audio/wav")},
    ).status_code == 403
    assert client.post(
        "/api/transcribe",
        headers={"sec-fetch-site": "cross-site"},
        data={"language": "ja"},
        files={"audio": ("a.wav", b"1234", "audio/wav")},
    ).status_code == 403

    prev = server.app.state.allowed_port
    server.app.state.allowed_port = 18765
    try:
        assert client.get("/api/health", headers={"host": "127.0.0.1:18765"}).status_code == 200
        assert client.get("/api/health", headers={"host": "127.0.0.1:9999"}).status_code == 403
        assert client.post(
            "/api/transcribe",
            headers={"host": "127.0.0.1:18765", "origin": "http://127.0.0.1:3000"},
            data={"language": "ja"},
            files={"audio": ("a.wav", b"1234", "audio/wav")},
        ).status_code == 403
    finally:
        server.app.state.allowed_port = prev


def test_ffmpeg_protocol_whitelist_and_queue_guard(monkeypatch, tmp_path):
    import subprocess
    import app as server

    captured = {}

    def fake_run(cmd, capture_output=True, text=True, timeout=360):
        captured["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 1, "", "internal/path/source.wav: error")

    monkeypatch.setattr(subprocess, "run", fake_run)
    try:
        server.convert_to_wav(tmp_path / "source.wav", tmp_path / "out.wav")
        raise AssertionError("Expected ValueError")
    except ValueError as exc:
        assert "internal/path" not in str(exc)

    cmd = captured["cmd"]
    idx = cmd.index("-protocol_whitelist")
    assert cmd[idx + 1] == "file"
    assert idx < cmd.index("-i")

    client = TestClient(server.app)
    with server.jobs_lock:
        prev = server.in_flight_uploads
        server.in_flight_uploads = server.MAX_QUEUE
    try:
        assert client.post(
            "/api/transcribe",
            data={"language": "ja"},
            files={"audio": ("a.wav", b"1234", "audio/wav")},
        ).status_code == 429
    finally:
        with server.jobs_lock:
            server.in_flight_uploads = prev


def test_model_download_api_validation():
    import app as server

    client = TestClient(server.app)
    health = client.get("/api/health").json()
    assert "model_download" in health
    assert health["model_download"]["state"] in {"idle", "done", "error", "downloading"}
    assert client.post("/api/models/unknown/download").status_code == 400
