import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import app, engine, jobs_lock, live_gate
from live import LiveError, LiveStream, choose_cut, resample_pcm, silent


class FakeEngine:
    def __init__(self):
        self.calls = 0

    def load(self):
        return None

    def transcribe(self, audio, language):
        assert language == "ja"
        assert audio.dtype == np.float32
        assert len(audio) >= 16000
        self.calls += 1
        return "今日はいい天気です。"


def sample_audio(seconds, sample_rate=16000, amplitude=0.15):
    t = np.arange(int(sample_rate * seconds), dtype=np.float32) / sample_rate
    return np.sin(2 * np.pi * 420 * t) * amplitude


def test_vad_cut_after_silence():
    phrase = sample_audio(2.1)
    audio = np.concatenate([phrase, np.zeros(16000, dtype=np.float32)])
    assert choose_cut(phrase, 16000) == 0
    assert choose_cut(audio, 16000) == len(audio)
    assert choose_cut(audio, 16000, final=True) == len(audio)
    assert silent(np.zeros(16000, dtype=np.float32))


def test_continuous_speech_bounded():
    audio = sample_audio(5.2)
    point = choose_cut(audio, 16000)
    assert int(4.0 * 16000) <= point <= int(5.0 * 16000)


def test_sample_rate_conversion():
    audio = sample_audio(1.0, 48000)
    result = resample_pcm(audio, 48000)
    assert len(result) == 16000
    assert result.dtype == np.float32


def test_invalid_audio_rejected():
    stream = LiveStream(16000, "ja", FakeEngine(), lambda _: None)
    with pytest.raises(LiveError):
        stream.append_bytes(np.array([np.nan], dtype="<f4").tobytes())
    with pytest.raises(LiveError):
        stream.append_bytes(b"\x00")
    with pytest.raises(LiveError):
        stream.append_bytes(np.zeros(32000, dtype="<f4").tobytes())


def test_websocket_stream_transcribes_japanese_without_real_microphone():
    client = TestClient(app)
    test_engine = FakeEngine()
    original_load = engine.load
    original_transcribe = engine.transcribe
    engine.load = test_engine.load
    engine.transcribe = test_engine.transcribe
    audio = np.concatenate([sample_audio(2.1), np.zeros(16000, dtype=np.float32)])
    try:
        with client.websocket_connect("/api/live", headers={"origin": "http://127.0.0.1:18765"}) as ws:
            ws.send_json({"type": "start", "language": "ja", "sample_rate": 16000})
            for i in range(0, len(audio), 4096):
                ws.send_bytes(audio[i:i+4096].astype("<f4").tobytes())
            ws.send_json({"type": "stop"})
            messages = []
            while True:
                event = ws.receive_json()
                messages.append(event)
                if event["type"] in {"finished", "error"}:
                    break
        assert messages[-1]["type"] == "finished", messages
        utterances = [m for m in messages if m["type"] == "segment" and m["text"]]
        assert len(utterances) == 1, messages
        assert utterances[0]["text"] == "今日はいい天気です。"
        assert utterances[0]["audio_end_seconds"] > 2
        assert test_engine.calls == 1
        assert not live_gate["active"]
    finally:
        engine.load = original_load
        engine.transcribe = original_transcribe


def test_file_upload_rejected_while_microphone_active():
    client = TestClient(app)
    with jobs_lock:
        live_gate["active"] = True
    try:
        response = client.post(
            "/api/transcribe",
            data={"language": "ja"},
            files={"audio": ("x.wav", b"not a real wav", "audio/wav")}
        )
        assert response.status_code == 409
    finally:
        with jobs_lock:
            live_gate["active"] = False
