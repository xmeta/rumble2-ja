"""Run a real Japanese ASR inference on native Windows, not on WSL."""
import os
import time
from pathlib import Path

import sys
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / 'src'))
os.environ["RUMBLE_APP_HOME"] = str(HERE)
os.environ["RUMBLE_FFMPEG"] = str(HERE / "ffmpeg.exe")
os.environ["HF_HUB_OFFLINE"] = "1"
from app import ModelEngine, iter_audio_chunks

start = time.monotonic()
engine = ModelEngine()
audio = next(iter_audio_chunks(HERE / "testdata" / "short-ja.wav"))
print("Loading model / running Japanese transcription...", flush=True)
transcription = engine.transcribe(audio, "ja")
print("DEVICE:", engine.device, flush=True)
print("TEXT:", transcription, flush=True)
print("ELAPSED:", round(time.monotonic() - start, 2), flush=True)
assert "今日は" in transcription and "天気" in transcription, transcription
