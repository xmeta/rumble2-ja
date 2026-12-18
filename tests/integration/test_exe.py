"""End-to-end black-box test of packaged Windows EXE (includes GPU and GUI)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import psutil
import requests

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parents[1]
EXE = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(os.environ.get(
    "RUMBLE_EXE_TEST_PATH", str(ROOT / "dist" / "RumbleJapanese" / "RumbleJapanese.exe")
))
WAV = ROOT / "testdata" / "short-ja.wav"
MODEL = os.environ.get("RUMBLE_TEST_MODEL", "rumble")
assert MODEL in {"rumble", "haas", "haas_v15"}


def main():
    if not EXE.exists():
        raise SystemExit("EXE is not built: " + str(EXE))
    if not WAV.exists():
        raise SystemExit("Test wave missing")
    start = time.monotonic()
    # Verify that both the ASR model and Silero VAD are entirely local.
    offline = {**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    p = subprocess.Popen([str(EXE)], cwd=str(EXE.parent), env=offline)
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
        if MODEL == "haas":
            health = requests.get(base + "/api/health?model=haas", timeout=5).json()
            assert health["haas_available"] and health["model"] == "dena-ai/Haas-ja-v1.0-dialogue", health
        elif MODEL == "haas_v15":
            health = requests.get(base + "/api/health?model=haas_v15", timeout=5).json()
            assert health["haas_v15_available"] and health["model"] == "third-intelligence/Haas-ja-v1.5", health
        with WAV.open("rb") as file:
            response = requests.post(
                base + "/api/transcribe",
                data={"language": "ja", "model": MODEL},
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
        health = requests.get(base + "/api/health?model=" + MODEL, timeout=5).json()
        assert health["model_loaded"], health
        print("EXE_MODEL_DEVICE", health["model"], health["device"], flush=True)
        # Verify that the packaged EXE also serves the microphone WebSocket,
        # using the same real GPU model rather than a mocked recognizer.
        import wave
        import numpy as np
        from websockets.sync.client import connect
        with wave.open(str(WAV), "rb") as wav:
            pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(np.float32) / 32768
        with connect(f"ws://127.0.0.1:{port}/api/live",
                     origin=f"http://127.0.0.1:{port}", open_timeout=20) as ws:
            ws.send(json.dumps({"type":"start","language":"ja","sample_rate":16000,"model":MODEL,
                                "filler":True,"vocabulary":"Rumble" if MODEL=="haas_v15" else "Rumble, Silero VAD",
                                "final_pass":True}))
            for pos in range(0, len(pcm), 4096):
                ws.send(pcm[pos:pos+4096].astype("<f4").tobytes())
            ws.send(json.dumps({"type":"stop"}))
            events = []
            while True:
                event = json.loads(ws.recv(timeout=120))
                events.append(event)
                if event["type"] in {"finished", "error"}:
                    break
        if events[-1]["type"] != "finished":
            raise RuntimeError("EXE live recognition failed: " + str(events))
        partials = [item for item in events if item["type"] == "partial"]
        commits = [item for item in events if item["type"] == "commit"]
        if not partials or not commits:
            raise RuntimeError("Missing rolling partial/commit events: " + str(events))
        live_text = " ".join(item["text"] for item in commits)
        if "今日は" not in live_text or "天気" not in live_text:
            raise RuntimeError("EXE live transcription mismatch: " + live_text)
        print("EXE_LIVE_JAPANESE_ASR_OK", repr(live_text), flush=True)
        # Repeat the actual Japanese sample, separated by a speech pause.
        # The second inference must revise the entire preceding draft.
        repeated = np.concatenate((pcm, np.zeros(16000, dtype=np.float32), pcm))
        with connect(f"ws://127.0.0.1:{port}/api/live",
                     origin=f"http://127.0.0.1:{port}", open_timeout=20) as ws:
            ws.send(json.dumps({"type":"start","language":"ja","sample_rate":16000,"model":MODEL,
                                "filler":True,"vocabulary":"Rumble" if MODEL=="haas_v15" else "Rumble, Silero VAD",
                                "final_pass":True}))
            for pos in range(0,len(repeated),4096):
                ws.send(repeated[pos:pos+4096].astype("<f4").tobytes())
            ws.send(json.dumps({"type":"stop"}))
            revisions = []
            while True:
                event = json.loads(ws.recv(timeout=120))
                revisions.append(event)
                if event["type"] in {"finished","error"}:
                    break
        drafts = [e for e in revisions if e["type"]=="partial"]
        final = [e for e in revisions if e["type"]=="commit"]
        if revisions[-1]["type"] != "finished" or len(drafts) < 2 or not drafts[1]["revised"]:
            raise RuntimeError("EXE rolling correction did not occur: " + str(revisions))
        if not final or "今日は" not in final[-1]["text"]:
            raise RuntimeError("EXE rolling final text missing: " + str(revisions))
        if any(e.get("pass") == "final_pass" for e in drafts) != (MODEL == "rumble"):
            raise RuntimeError("Unexpected beam-search verification behavior: " + str(revisions))
        print("EXE_ROLLING_RECOGNITION_OK",
              len(drafts), "partials", len(final), "commits",flush=True)
        if "--check-clear" in sys.argv[2:]:
            assets = EXE.parent / "_internal" / "static" / "clear-assets"
            for required in ("clear-studio.tflite", "ClearWeb.wasm",
                             "clear-web.js", "CLEAR_SDK_LICENSE.md",
                             "THIRD_PARTY_NOTICES.md"):
                if not (assets / required).is_file():
                    raise RuntimeError("Clear asset is missing: " + required)
            test_env = dict(offline, RUMBLE_TEST_BASE=base)
            for test in ("test_clear_file_gpu_browser.py", "test_clear_live_gpu_browser.py"):
                print("EXE_CLEAR_TEST_START", test, flush=True)
                subprocess.run([sys.executable, str(SCRIPT_DIR / test)],
                               cwd=str(ROOT), env=test_env, check=True, timeout=200)
            print("EXE_CLEAR_FILE_LIVE_OK", flush=True)
        noise_tested = False
        if "--check-isolator" in sys.argv[2:]:
            # Confirm real model weights are available offline in the bundle.
            for required in ("denoiser.safetensors", "denoiser_realtime.safetensors"):
                if not (EXE.parent / "voice_models" / required).is_file():
                    raise RuntimeError("Inworld weight not bundled: " + required)
            with WAV.open("rb") as file:
                r = requests.post(base + "/api/transcribe",
                    data={"language":"ja","model":MODEL,"noise_reduction":"true","filler":"true"},
                    files={"audio":("short-ja.wav",file,"audio/wav")},timeout=20)
            r.raise_for_status()
            noise_job = r.json()["job_id"]
            for _ in range(240):
                result_n = requests.get(base + "/api/jobs/" + noise_job,timeout=6).json()
                if result_n["state"] in ("done","error","cancelled"):
                    break
                time.sleep(1)
            if result_n["state"] != "done" or not result_n["text"].strip():
                raise RuntimeError("EXE Inworld offline failure: " + str(result_n))
            print("EXE_INWORLD_FILE_OK",repr(result_n["text"]),flush=True)
            from scipy.signal import resample_poly
            pcm48 = resample_poly(pcm,3,1).astype(np.float32)
            with connect(f"ws://127.0.0.1:{port}/api/live",
                         origin=f"http://127.0.0.1:{port}",open_timeout=20) as ws:
                ws.send(json.dumps({"type":"start","language":"ja","sample_rate":48000,"model":MODEL,
                                    "noise_reduction":True,"final_pass":False}))
                for pos in range(0,len(pcm48),4096):
                    ws.send(pcm48[pos:pos+4096].astype("<f4").tobytes())
                ws.send(json.dumps({"type":"stop"}))
                noise_events=[]
                while True:
                    item=json.loads(ws.recv(timeout=150))
                    noise_events.append(item)
                    if item["type"] in {"finished","error"}:
                        break
            if noise_events[-1]["type"] != "finished":
                raise RuntimeError("EXE Inworld live failure: "+str(noise_events))
            noise_commits=[e.get("text","") for e in noise_events if e["type"]=="commit"]
            if not noise_commits or not "".join(noise_commits).strip():
                raise RuntimeError("EXE Inworld no final recognition: "+str(noise_events))
            if not any(e.get("type")=="notice" and "ノイズ除去ON" in e.get("message","")
                       for e in noise_events):
                raise RuntimeError("EXE Inworld stream did not enable isolator: "+str(noise_events))
            print("EXE_INWORLD_LIVE_OK",repr(" ".join(noise_commits)),flush=True)
            noise_tested = True
        print("EXE_ELAPSED", round(time.monotonic()-start, 2), flush=True)
        return {"passed": True, "model": MODEL, "device": health["device"], "tested_exe": str(EXE.resolve()), "text": text, "live_passed": True, "live_text": live_text,
                "clear_tested": "--check-clear" in sys.argv[2:],
                "rolling_passed": True, "noise_tested": noise_tested, "port": port, "elapsed_seconds": round(time.monotonic() - start, 2)}
    finally:
        p.terminate()
        try:
            p.wait(timeout=12)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait(timeout=5)

if __name__ == "__main__":
    result = main()
    output = "haas_exe_test_result.json" if MODEL == "haas" else "exe_test_result.json"
    (ROOT / output).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
