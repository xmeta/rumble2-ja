"""Windows-native GUI entrypoint. Bundled by PyInstaller, no WSL required."""
from __future__ import annotations

import logging
import multiprocessing
import os
import socket
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path

def app_directory() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent

HOME = app_directory()
os.environ.setdefault("RUMBLE_APP_HOME", str(HOME))
os.environ.setdefault("RUMBLE_FFMPEG", str(HOME / "ffmpeg.exe") if (HOME / "ffmpeg.exe").exists() else "ffmpeg")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("HF_HOME", str(Path(os.getenv("LOCALAPPDATA", str(HOME))) / "RumbleJapanese" / "hf_cache"))

def show_error(message: str) -> None:
    import ctypes
    ctypes.windll.user32.MessageBoxW(None, message, "Rumble 日本語文字起こし", 0x10)

def reserve_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]

def main() -> None:
    multiprocessing.freeze_support()
    try:
        import uvicorn
        from app import app
        import webview

        port = reserve_port()
        url = f"http://127.0.0.1:{port}"
        config = uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False, log_level="warning")
        server = uvicorn.Server(config)
        server.install_signal_handlers = lambda: None
        task = threading.Thread(target=server.run, name="rumble-api", daemon=True)
        task.start()
        for _ in range(200):
            if server.started:
                break
            if not task.is_alive():
                raise RuntimeError("ローカルサーバーの起動に失敗しました")
            time.sleep(0.1)
        else:
            raise RuntimeError("ローカルサーバーの起動がタイムアウトしました")

        try:
            window = webview.create_window(
                "Rumble 日本語文字起こし",
                url=url,
                width=1190,
                height=830,
                min_size=(840, 600),
                text_select=True,
            )
            webview.start(gui="edgechromium", debug=False, private_mode=True)
        finally:
            server.should_exit = True
            task.join(timeout=5)
    except Exception:
        details = traceback.format_exc()
        log_dir = Path(os.getenv("LOCALAPPDATA", str(HOME))) / "RumbleJapanese"
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / "last-error.log").write_text(details, encoding="utf-8")
        show_error("アプリの起動に失敗しました。\n\nログ: " + str(log_dir / "last-error.log")
                   + "\n\n" + details[-750:])
        raise

if __name__ == "__main__":
    main()
