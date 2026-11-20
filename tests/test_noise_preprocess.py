"""Optional Inworld preprocessing regression tests, without model downloads."""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np
import pytest
from scipy.signal import resample_poly

import noise_preprocess as noise
from asr_options import TranscriptionOptions


def test_default_off_does_not_affect_rumble_parameters():
    opts = TranscriptionOptions.from_ws({})
    assert opts.noise_reduction is False
    assert "noise_reduction" not in opts.request_kwargs()
    assert TranscriptionOptions.from_ws({"noise_reduction": True}).noise_reduction


@pytest.mark.parametrize("bad", ["true", "false", 1, None, []])
def test_websocket_invalid_toggle_is_rejected(bad):
    with pytest.raises(ValueError):
        TranscriptionOptions.from_ws({"noise_reduction": bad})


def test_missing_model_cannot_silently_fall_back(tmp_path, monkeypatch):
    monkeypatch.setenv("RUMBLE_APP_HOME", str(tmp_path))
    assert not noise.model_ready("offline")
    with pytest.raises(noise.NoiseReductionError, match="見つかりません"):
        noise.reduce_file_chunk(np.zeros(48000, dtype=np.float32))


def test_denoiser_file_output_has_correct_duration(monkeypatch):
    class FakeModel:
        def isolate(self, audio, sample_rate):
            assert sample_rate == 48000
            return audio * .5
    monkeypatch.setattr(noise, "_load", lambda mode: FakeModel())
    orig = np.linspace(-.5,.5,96000,dtype=np.float32)
    out = noise.reduce_file_chunk(orig)
    assert out.shape == (32000,)
    assert out.dtype == np.float32
    assert out.max() < .30


def test_invalid_denoiser_output_refused(monkeypatch):
    class FakeModel:
        def isolate(self, audio, sample_rate):
            return np.full(1000,np.nan,dtype=np.float32)
    monkeypatch.setattr(noise, "_load", lambda mode: FakeModel())
    with pytest.raises(noise.NoiseReductionError, match="失敗"):
        noise.reduce_file_chunk(np.zeros(48000,dtype=np.float32))


def test_live_stream_preserves_time_and_flushes(monkeypatch):
    class FakeSession:
        def __init__(self):
            self.all = np.empty(0,dtype=np.float32)
            self.output = 0
        def push(self, samples):
            self.all = np.concatenate((self.all, samples))
            # Hold back 2880 samples (60 ms) until later/flush.
            end=max(0,len(self.all)-2880)
            out=self.all[self.output:end]
            self.output=end
            return out
        def flush(self):
            result=self.all[self.output:]
            self.output=len(self.all)
            return result

    class FakeModel:
        def stream(self):
            return FakeSession()
    monkeypatch.setattr(noise, "_load", lambda mode: FakeModel())
    reducer = noise.LiveNoiseReducer()
    audio=np.sin(2*np.pi*240*np.arange(67200,dtype=np.float32)/48000)*.2
    got=[]
    for idx in range(0,len(audio),4096):
        got.append(reducer.push(audio[idx:idx+4096]))
    got.append(reducer.flush())
    output=np.concatenate(got)
    assert len(output)==len(audio)//3
    assert reducer.input_samples==reducer.output_samples==len(audio)
    assert output.dtype==np.float32
    assert np.isfinite(output).all()


def test_denoiser_must_not_modify_inputs_or_accept_nan():
    array=np.zeros(1600,dtype=np.float32)
    assert noise._check_input(array) is array
    with pytest.raises(noise.NoiseReductionError):
        noise._check_input(np.array([np.nan],dtype=np.float32))


def test_model_checksum_reference_exists():
    from inworld.voice_isolation.registry import MODELS
    for mode, name in (
        ("offline", "voice-isolator-v1"),
        ("streaming", "voice-isolator-v1-realtime"),
    ):
        assert noise.MODEL_SHA256[mode] == MODELS[name]["sha256"]

def test_realtime_handles_readonly_websocket_numpy(monkeypatch):
    """Torch-backed streaming receives writable PCM from a bytes buffer."""
    class Session:
        def push(self, audio):
            assert audio.flags.writeable
            return audio
        def flush(self):
            return np.empty(0, dtype=np.float32)
    class Model:
        def stream(self):
            return Session()
    monkeypatch.setattr(noise, "_load", lambda mode: Model())
    r = noise.LiveNoiseReducer()
    audio = np.frombuffer(bytes(4800 * 4), dtype="<f4")
    assert not audio.flags.writeable
    result = r.push(audio)
    tail = r.flush()
    assert len(result) + len(tail) == len(audio)//3


@pytest.mark.parametrize(("preference", "available", "vram", "expected"), [
    ("auto", True, 8 * 1024**3, "cpu"),
    ("auto", True, 10 * 1024**3, "cpu"),
    ("auto", True, 12 * 1024**3, "cuda"),
    ("auto", False, 0, "cpu"),
    ("cuda", True, 8 * 1024**3, "cuda"),
    ("cpu", True, 12 * 1024**3, "cpu"),
])
def test_vram_aware_denoiser_device(preference, available, vram, expected):
    assert noise.select_device(preference, available, vram) == expected


def test_invalid_override_is_rejected():
    with pytest.raises(noise.NoiseReductionError):
        noise.select_device("gpu", True, 8 * 1024**3)
