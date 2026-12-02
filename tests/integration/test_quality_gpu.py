"""Offline RTX2070S smoke test for the quality controls and beam-2 decoder."""
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parents[2] / 'src'))
import os
import time
import wave
from pathlib import Path

import numpy as np

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"

from app import engine
from asr_options import TranscriptionOptions

src = Path(__file__).resolve().parents[2] / "testdata" / "short-ja.wav"
with wave.open(str(src), "rb") as f:
    assert (f.getframerate(), f.getnchannels(), f.getsampwidth()) == (16000, 1, 2)
    audio = np.frombuffer(f.readframes(f.getnframes()), dtype="<i2").astype(np.float32) / 32768
options = TranscriptionOptions.parse(
    filler=True, verbatim=True, digits=True, vocabulary="Silero VAD, Rumble"
)
started=time.monotonic()
engine.load()
print("GPU_READY", engine.device, flush=True)
ordinary = engine.transcribe(audio, "ja", options)
print("GREEDY", repr(ordinary), flush=True)
verified = engine.transcribe(audio, "ja", options, verify=True)
print("BEAM_2", repr(verified), flush=True)
assert "今日は" in ordinary and "天気" in ordinary
assert "今日は" in verified and "天気" in verified
print("QUALITY_GPU_PASS",round(time.monotonic()-started,2),flush=True)
