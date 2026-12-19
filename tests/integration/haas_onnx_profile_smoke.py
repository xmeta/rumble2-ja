"""Offline app/HTTP/FFmpeg/Haas wrapper smoke, with a synthetic ONNX backend.

Run from repository with normal web dependencies and ffmpeg:
    python tests/integration/haas_onnx_profile_smoke.py
Torch-family imports fail immediately; no real model or ONNX inference is used.
"""
import importlib.abc
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import ModuleType
import wave


class RejectHeavyImports(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in {"torch", "torchaudio", "transformers", "silero_vad", "inworld"}:
            raise AssertionError(f"Unexpected heavy import: {fullname}")


def run():
    sys.meta_path.insert(0, RejectHeavyImports())
    from fastapi.testclient import TestClient
    import app as server

    assert server.HAAS_ONNX_PROFILE
    assert server.JOB_TEMP_PREFIX == "rumble-haas-lite_"
    engine = server.haas_v15_engine
    engine.resolved_dir = lambda: Path.cwd()
    backend = ModuleType("ondevice.onnx.run")

    class SyntheticTranscriber:
        def __init__(self, directory, *, provider, threads):
            assert directory == Path.cwd() and provider == "cpu" and threads > 0

        def transcribe(self, samples, *, mode, vocabulary, speaker):
            assert len(samples) == 16000
            return "合成認識"

    backend.OnnxTranscriber = SyntheticTranscriber
    sys.modules[backend.__name__] = backend
    data = io.BytesIO()
    with wave.open(data, "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        audio.writeframes(bytes(32000))
    with TestClient(server.app, base_url="http://localhost", headers={"Origin": "http://localhost"}) as client:
        info = client.get("/api/health").json()
        assert info["profile"] == "haas-onnx"
        assert not info["rumble_available"] and not info["haas_available"] and not info["noise_reduction_available"]
        assert "/api/live" not in {route.path for route in server.app.routes}
        assert client.post("/api/models/rumble/download").status_code == 400
        payload = {"audio": ("synthetic.wav", data.getvalue(), "audio/wav")}
        assert client.post("/api/transcribe", files=payload, data={"model": "rumble"}).status_code == 400
        assert client.post("/api/transcribe", files=payload, data={"model": "haas_v15", "noise_reduction": "true"}).status_code == 400
        job = client.post("/api/transcribe", files=payload, data={"model": "haas_v15"})
        assert job.status_code == 202, job.text
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            result = client.get("/api/jobs/" + job.json()["job_id"]).json()
            if result["state"] not in {"queued", "running"}:
                break
            time.sleep(0.02)
        assert result["state"] == "done", result
        assert result["text"] == "合成認識"
    assert "torch" not in sys.modules
    print("ONNX profile: real app and file job succeeded without Torch; synthetic backend")


def main():
    root = Path(__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory(prefix="rumble-onnx-profile-") as directory:
        env = {**os.environ, "RUMBLE_PROFILE": "haas-onnx", "RUMBLE_APP_HOME": directory,
               "PYTHONPATH": str(root / "src"), "TMPDIR": directory, "TEMP": directory,
               "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
        subprocess.run([sys.executable, __file__, "--child"], env=env, cwd=directory, check=True, timeout=30)
        env.pop("RUMBLE_PROFILE")
        subprocess.run([sys.executable, "-c", "import app; assert not app.HAAS_ONNX_PROFILE;"
                        "assert 'profile' not in app.health();"
                        "assert '/api/live' in {r.path for r in app.app.routes}"],
                       env=env, cwd=directory, check=True, timeout=30)
        print("Standard profile: original capabilities remain enabled")


if __name__ == "__main__":
    run() if "--child" in sys.argv else main()
