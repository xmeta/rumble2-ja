"""End-to-end black-box test of packaged Windows EXE (includes GPU and GUI)."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import psutil
import requests

ROOT = Path(__file__).resolve().parent
EXE = ROOT / "dist" / "RumbleJapanese" / "RumbleJapanese.exe"
WAV = ROOT / "testdata" / "short-ja.wav"


def main():
    if not EXE.exists():
        raise SystemExit("EXE is not built: " + str(EXE))
    if not WAV.exists():
        raise SystemExit("Test wave missing")
    start = time.monotonic()
    p = subprocess.Popen([str(EXE)], cwd=str(EXE.parent))
    print("EXE pid:", p.pid, flush=True)
    try:
        port = None
        for _ in range(150):
            if p.poll() is not None:
                raise RuntimeError(f"EXE stopped unexpectedly: {p.returncode}")
            for connection in psutil.Process(p.pid).net_connections(kind="tcp"):
                if connection.status != psutil.CONN_LISTEN:
                    continue
                if connection.laddr.ip not in ("127.0.0.1", "::1"):
                    continue
                candidate = connection.laddr.port
                try:
                    status = requests.get(f"http://127.0.0.1:{candidate}/api/health", timeout=0.5)
                    if status.ok and status.json().get("model") == "Reson8/Rumble-2-Flash":
                        port = candidate
                        break
                except requests.RequestException:
                    continue
            if port is not None:
                break
            time.sleep(0.5)
        if port is None:
            raise RuntimeError("Failed to find running HTTP API from EXE")
        base = f"http://127.0.0.1:{port}"
        print("EXE_API_OK", base, flush=True)
        with WAV.open("rb") as file:
            response = requests.post(
                base + "/api/transcribe",
                data={"language": "ja"},
                files={"audio": ("short-ja.wav", file, "audio/wav")},
                timeout=25,
            )
        response.raise_for_status()
        job_id = response.json()["job_id"]
        for _ in range(180):
            result = requests.get(base + "/api/jobs/" + job_id, timeout=7).json()
            if result["state"] in ("done", "error", "cancelled"):
                break
            time.sleep(1)
        else:
            raise RuntimeError("Transcription timeout")
        if result["state"] != "done":
            raise RuntimeError("Transcription failed: " + str(result))
        text = result["text"]
        if "今日は" not in text or "天気" not in text:
            raise RuntimeError(f"Unexpected transcription: {text}")
        print("EXE_JAPANESE_ASR_OK", repr(text), flush=True)
        print("EXE_ELAPSED", round(time.monotonic()-start, 2), flush=True)
        return {"passed": True, "text": text, "port": port, "elapsed_seconds": round(time.monotonic() - start,2)}
    finally:
        p.terminate()
        try:
            p.wait(timeout=12)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait(timeout=5)

if __name__ == "__main__":
    result = main()
    (ROOT / "exe_test_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
