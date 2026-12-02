"""Opt-in Windows UI smoke test: real HF download into an isolated empty cache.

Run from the repository root with the development venv and Playwright installed:
    python tests/integration/test_rumble_download_browser.py
    python tests/integration/test_rumble_download_browser.py --exe path/to/RumbleJapanese.exe
"""
import argparse
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

import requests
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[2]
EDGE = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe"


def wait_for_api(process, base, sandbox):
    import psutil

    for _ in range(180):
        if process.poll() is not None:
            raise RuntimeError(f"Application stopped: {process.returncode}")
        log = sandbox / "local" / "RumbleJapanese" / "last-error.log"
        if log.exists():
            raise RuntimeError(log.read_text(encoding="utf-8"))
        if base is None:
            candidates = [f"http://127.0.0.1:{c.laddr.port}"
                          for c in psutil.Process(process.pid).net_connections(kind="tcp")
                          if c.status == psutil.CONN_LISTEN and c.laddr.ip == "127.0.0.1"]
        else:
            candidates = [base]
        for candidate in candidates:
            try:
                response = requests.get(candidate + "/api/health", timeout=1)
                health = response.json()
                if response.ok and health.get("model") == "Reson8/Rumble-2-Flash":
                    return candidate, health
            except (requests.RequestException, ValueError):
                pass
        time.sleep(.5)
    raise RuntimeError("Application API did not start")


def main(exe=None):
    with tempfile.TemporaryDirectory(prefix="rumble-download-smoke-") as folder:
        sandbox = Path(folder)
        app_home = exe.parent if exe else sandbox / "app"
        if exe:
            assert exe.is_file() and (app_home / "ffmpeg.exe").is_file()
            assert not (app_home / "model" / "model.safetensors").exists(), "Use a client-only EXE"
        else:
            app_home.mkdir()
        (sandbox / "local").mkdir()
        cache = sandbox / "local" / "RumbleJapanese" / "hf_cache"
        env = {**os.environ, "LOCALAPPDATA": str(sandbox / "local"),
               "RUMBLE_APP_HOME": str(app_home), "HF_HOME": str(cache),
               "RUMBLE_FFMPEG": str((app_home if exe else ROOT) / "ffmpeg.exe"), "PYTHONUTF8": "1"}
        env.pop("HF_HUB_OFFLINE", None)
        env.pop("TRANSFORMERS_OFFLINE", None)
        if exe:
            base = None
            process = subprocess.Popen([str(exe)], cwd=app_home, env=env)
        else:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            base = f"http://127.0.0.1:{port}"
            process = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--app-dir", "src",
                                        "--host", "127.0.0.1", "--port", str(port)], cwd=ROOT, env=env)
        try:
            base, health = wait_for_api(process, base, sandbox)
            print("EXE_API_OK" if exe else "SOURCE_API_OK", base, flush=True)
            assert not health["rumble_available"] and not health["model_loaded"]
            assert not (cache / "rumble-2-flash").exists()
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=str(EDGE), headless=True)
                page = browser.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(base)
                button = page.locator("#downloadRumbleBtn")
                expect(button).to_be_visible()
                page.locator("#fileInput").set_input_files(str(ROOT / "testdata/short-ja.wav"))
                expect(page.locator("#start")).to_be_disabled()
                expect(page.locator("#liveStart")).to_be_disabled()
                assert not (cache / "rumble-2-flash").exists()
                print("UI_EMPTY_CACHE_OK", flush=True)
                with page.expect_response(lambda r: r.url.endswith("/api/models/rumble/download") and r.request.method == "POST") as response:
                    button.click()
                assert response.value.status == 202
                expect(button).to_be_disabled()
                expect(page.locator("#modelDownloadStatus")).to_be_visible()
                print("UI_DOWNLOAD_REQUEST_OK", flush=True)
                deadline = time.monotonic() + 900
                while time.monotonic() < deadline:
                    health = requests.get(base + "/api/health", timeout=5).json()
                    state = health["model_download"]
                    if not state["active"]:
                        assert state["state"] == "done", state
                        break
                    page.wait_for_timeout(1000)
                else:
                    raise RuntimeError("Model download timed out")
                assert health["rumble_available"] and not health["model_loaded"]
                weights = cache / "rumble-2-flash" / "model.safetensors"
                assert weights.stat().st_size == 1017318776
                expect(button).to_be_hidden(timeout=10000)
                expect(page.locator("#start")).to_be_enabled(timeout=10000)
                expect(page.locator("#liveStart")).to_be_enabled()
                print("UI_DOWNLOAD_COMPLETE", weights.stat().st_size, flush=True)
                page.locator("#start").click()
                page.wait_for_function("() => document.querySelector('#statusText').textContent === '完了' || document.querySelector('#error').textContent.length > 0", timeout=180000)
                assert not page.locator("#error").inner_text(), page.locator("#error").inner_text()
                text = page.locator("#result").input_value()
                assert "今日は" in text and "天気" in text, text
                assert not errors, errors
                print("UI_REAL_ASR_OK", repr(text), flush=True)
                print("ASR_DEVICE", requests.get(base + "/api/health", timeout=5).json()["device"], flush=True)
                page.reload()
                expect(button).to_be_hidden(timeout=10000)
                expect(page.locator("#asrModelInfo")).to_contain_text("取得済み")
                print("UI_RELOAD_CACHE_OK", flush=True)
                browser.close()
        finally:
            process.terminate()
            process.wait(timeout=20)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, help="Run the test against a client-only packaged EXE")
    args = parser.parse_args()
    main(args.exe.resolve() if args.exe else None)
