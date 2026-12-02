from pathlib import Path
from types import SimpleNamespace
import sys

import numpy as np
import pytest
from fastapi.testclient import TestClient
import app as server
from asr_options import TranscriptionOptions
from haas_engine import HaasEngine, HAAS_FILES


def test_model_validation():
    assert TranscriptionOptions.from_ws({}).model == "rumble"
    assert TranscriptionOptions.from_ws({"model": "haas"}).model == "haas"
    with pytest.raises(ValueError):
        TranscriptionOptions.from_ws({"model": "invalid"})
    assert server.select_engine(TranscriptionOptions(model="haas"), "ja") is server.haas_engine
    assert server.select_engine(TranscriptionOptions(), "en") is server.engine
    with pytest.raises(ValueError):
        server.select_engine(TranscriptionOptions(model="haas"), "en")


def test_health_and_api_validation():
    client = TestClient(server.app)
    assert client.get("/api/health?model=haas").json()["model"] == "dena-ai/Haas-ja-v1.0-dialogue"
    assert 'id="asrModel"' in client.get("/").text
    for model, lang in [("haas", "en"), ("bad", "ja")]:
        assert client.post("/api/transcribe", data={"model": model, "language": lang},
                           files={"audio": ("file.wav", b"fake", "audio/wav")}).status_code == 400


def test_engine_lazy_reuse(monkeypatch, tmp_path):
    engine = HaasEngine(tmp_path, fallback_dir=tmp_path / "empty-cache")
    assert not engine.available()
    with pytest.raises(RuntimeError):
        engine.load()
    for name in HAAS_FILES[:5]:
        (tmp_path / name).touch()
    calls = []
    def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            create_stream=lambda: SimpleNamespace(
                accept_waveform=lambda rate, samples: calls.append((rate, samples.dtype)),
                result=SimpleNamespace(text=" うーん。 ")),
            decode_stream=lambda stream: None)
    monkeypatch.setitem(sys.modules, "sherpa_onnx",
                        SimpleNamespace(OfflineRecognizer=SimpleNamespace(from_transducer=create)))
    for _ in range(2):
        assert engine.transcribe(np.zeros(100), "ja") == "うーん。"
    assert len(calls) == 3
    assert calls[0]["feature_dim"] == 128
    assert calls[0]["model_type"] == "nemo_transducer"
    assert calls[1] == (16000, np.float32)


def test_haas_rolling_revision_without_redundant_final_pass():
    from rolling_asr import RollingRecognizer
    calls, events = [], []
    def transcribe(audio, language, options, *, verify=False):
        calls.append((len(audio), verify))
        return "今日は" if len(calls) == 1 else "今日はいい天気だ"
    engine = SimpleNamespace(transcribe=transcribe)
    rolling = RollingRecognizer(engine, "ja", events.append,
                                TranscriptionOptions(model="haas"))
    a = np.zeros(16000, dtype=np.float32)
    rolling.process(a, 16000, 1, 0)
    rolling.process(a, 36000, 2, 0)
    rolling.finish()
    assert calls == [(16000, False), (36000, False)]
    assert [e["type"] for e in events] == ["partial", "partial", "commit"]
    assert events[-1]["text"] == "今日はいい天気だ"
