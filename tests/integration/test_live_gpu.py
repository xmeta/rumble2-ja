"""Real GPU inference using the new microphone WebSocket protocol."""
from __future__ import annotations
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parents[2] / 'src'))
import os
import time
import wave
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

os.environ.setdefault("HF_HUB_OFFLINE","1")
from app import app
root = Path(__file__).resolve().parents[2]
with wave.open(str(root / "testdata" / "short-ja.wav"), "rb") as wf:
    assert wf.getframerate() == 16000 and wf.getnchannels() == 1 and wf.getsampwidth() == 2
    audio = np.frombuffer(wf.readframes(wf.getnframes()), dtype="<i2").astype(np.float32) / 32768
print("mic payload seconds",len(audio)/16000,flush=True)
started = time.monotonic()
with TestClient(app).websocket_connect("/api/live") as ws:
    ws.send_json({"type":"start","sample_rate":16000,"language":"ja"})
    for pos in range(0,len(audio),4096):
        ws.send_bytes(audio[pos:pos+4096].astype("<f4").tobytes())
    ws.send_json({"type":"stop"})
    seen = []
    while True:
        msg=ws.receive_json()
        print("EVENT",msg,flush=True)
        seen.append(msg)
        if msg["type"] in {"finished","error"}:
            break
assert seen[-1]["type"] == "finished",seen
assert len([m for m in seen if m["type"] == "partial"]) >= 1
recognized = " ".join(m["text"] for m in seen if m["type"]=="commit")
assert [m["text"] for m in seen if m["type"] == "commit"]
assert "今日は" in recognized and "天気" in recognized, recognized
print("LIVE_GPU_PASS",repr(recognized),"seconds",round(time.monotonic()-started,2),flush=True)
