"""Real Windows smoke: file API and live WebSocket using bundled Japanese speech."""
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parents[2] / 'src'))
import os
os.environ["RUMBLE_FFMPEG"] = os.path.abspath("ffmpeg.exe")
import time
import wave
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient
from app import app

sample = Path("testdata/short-ja.wav")
with TestClient(app) as client:
    with sample.open("rb") as f:
        r = client.post("/api/transcribe", data={"language": "ja", "model": "haas"},
                        files={"audio": (sample.name, f, "audio/wav")})
    assert r.status_code == 202, r.text
    job = r.json()["job_id"]
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        result = client.get("/api/jobs/" + job).json()
        if result["state"] not in ("queued", "running"):
            break
        time.sleep(.2)
    print("FILE", result, flush=True)
    assert result["state"] == "done" and result["text"], result
    with wave.open(str(sample), "rb") as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1
        audio = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768
    with client.websocket_connect("/api/live") as ws:
        ws.send_json({"type": "start", "sample_rate": 16000, "language": "ja", "model": "haas"})
        while True:
            msg = ws.receive_json()
            print("LIVE", msg, flush=True)
            assert msg["type"] != "error", msg
            if msg["type"] == "ready":
                break
        audio = np.concatenate([np.zeros(4000, dtype=np.float32), audio, np.zeros(16000, dtype=np.float32)])
        for i in range(0, len(audio), 4000):
            ws.send_bytes(audio[i:i+4000].astype("<f4").tobytes())
        ws.send_json({"type": "stop"})
        events = []
        while True:
            msg = ws.receive_json()
            print("LIVE", msg, flush=True)
            events.append(msg)
            assert msg["type"] != "error", msg
            if msg["type"] == "finished":
                break
        assert any(e.get("text") or e.get("draft_text") or e.get("committed_text") for e in events), events
    print("HAAS_WINDOWS_OK", flush=True)
