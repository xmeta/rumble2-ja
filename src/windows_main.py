"""Windows-native GUI entrypoint. Bundled by PyInstaller, no WSL required."""
from __future__ import annotations

import multiprocessing
import importlib.util
import json
import os
import socket
import sys
import threading
import time
import traceback
from pathlib import Path

from paths import app_data_namespace

def app_directory() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent

HOME = app_directory()


def windows_user_data_dir() -> Path:
    return Path(os.getenv("LOCALAPPDATA", str(HOME))) / app_data_namespace()


os.environ.setdefault("RUMBLE_APP_HOME", str(HOME))
os.environ.setdefault("RUMBLE_FFMPEG", str(HOME / "ffmpeg.exe") if (HOME / "ffmpeg.exe").exists() else "ffmpeg")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("HF_HOME", str(windows_user_data_dir() / "hf_cache"))

def show_error(message: str) -> None:
    import ctypes
    ctypes.windll.user32.MessageBoxW(None, message, "Rumble 日本語文字起こし", 0x10)

def blocked_gui_assembly(home: Path) -> Path | None:
    """Detect Internet-zone metadata without changing Windows security settings."""
    dll = home / "_internal" / "pythonnet" / "runtime" / "Python.Runtime.dll"
    try:
        zone = Path(str(dll) + ":Zone.Identifier").read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return None
    for line in zone.splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip().lower() == "zoneid" and value.strip() in {"3", "4"}:
            return dll
    return None


def require_private_webview_start(start) -> None:
    """Reject old or opaque WebView APIs before opening any application window."""
    from inspect import Parameter, signature

    try:
        parameters = signature(start).parameters
    except (TypeError, ValueError) as exc:
        raise RuntimeError("PyWebView start APIを確認できません。対応版が必要です。") from exc
    keyword_kinds = (Parameter.POSITIONAL_OR_KEYWORD, Parameter.KEYWORD_ONLY)
    if any(name not in parameters or parameters[name].kind not in keyword_kinds
           for name in ("private_mode", "menu")):
        raise RuntimeError("PyWebViewが未対応です。private_modeとmenuに対応する版が必要です。")


def verify_gui_runtime() -> None:
    blocked = blocked_gui_assembly(HOME)
    if blocked is not None:
        raise RuntimeError(
            "WindowsがダウンロードしたDLLをブロックしています (Mark of the Web)。\n"
            "公式ReleaseのSHA-256を確認し、7zのプロパティでブロックを解除してから新しいフォルダーへ展開してください。\n"
            "既存フォルダーの場合は、信頼できる配布物と確認した上でPowerShellのUnblock-Fileを使用してください。\n"
            f"対象: {blocked}"
        )
    import webview

    require_private_webview_start(getattr(webview, "start", None))
    import clr
    import webview.platforms.winforms


def bind_local_socket() -> tuple[socket.socket, int]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 0))
        sock.listen(128)
        return sock, sock.getsockname()[1]
    except Exception:
        sock.close()
        raise

def verify_runtime(report_path: Path) -> int:
    """Headless smoke check of the frozen ASR imports; no weights or GUI needed."""
    report = {"ok": False, "frozen": bool(getattr(sys, "frozen", False))}
    try:
        import velopack
        assert velopack.App is not None
        import torch
        import transformers
        from transformers import AutoProcessor, AutoModelForMultimodalLM
        from transformers.models.qwen3_asr import modeling_qwen3_asr
        import onnxruntime
        from ondevice.onnx.run import OnnxTranscriber
        from ondevice.onnx.boosting import Vocabulary

        # Import the exact module that reads kernels' packaged dependency JSON.
        # Older Transformers releases do not require kernels.
        if importlib.util.find_spec("kernels") is not None:
            from kernels._internals import python_deps
            report["kernels_dependency_data"] = True
        else:
            report["kernels_dependency_data"] = None
        assert AutoProcessor is not None and AutoModelForMultimodalLM is not None
        assert modeling_qwen3_asr is not None and torch.zeros(1).item() == 0
        assert OnnxTranscriber is not None and Vocabulary is not None
        assert "CPUExecutionProvider" in onnxruntime.get_available_providers()
        verify_gui_runtime()
        report["windows_gui_runtime"] = True
        report.update(ok=True, transformers=transformers.__version__, torch=torch.__version__,
                      onnxruntime=onnxruntime.__version__, haas_v15_runtime=True,
                      torch_cuda_version=torch.version.cuda)
    except Exception:
        report["error"] = traceback.format_exc()
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if report["ok"] else 1

def local_server_config(uvicorn, app, port: int):
    # PyInstaller windowed executables have no stdout/stderr. Uvicorn's
    # default formatter calls isatty(), so leave existing app logging intact
    # rather than configuring a new console handler in that mode.
    options = {"log_config": None} if sys.stdout is None or sys.stderr is None else {}
    return uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False,
                          log_level="warning", **options)


def main() -> None:
    multiprocessing.freeze_support()
    try:
        verify_gui_runtime()
        import uvicorn
        from app import app, cleanup_stale_temp_dirs
        import webview

        cleanup_stale_temp_dirs()
        sock, port = bind_local_socket()
        app.state.allowed_port = port
        url = f"http://127.0.0.1:{port}"
        config = local_server_config(uvicorn, app, port)
        server = uvicorn.Server(config)
        server.install_signal_handlers = lambda: None
        task = threading.Thread(target=lambda: server.run(sockets=[sock]), name="rumble-api", daemon=True)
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
            ready_nonce = os.environ.pop("RUMBLE_GPU_READY_NONCE", None)
            if ready_nonce and getattr(sys, "frozen", False) and os.environ.get("RUMBLE_DEVICE") == "cuda":
                try:
                    from gpu_desktop import attach_gpu_ready_signal
                    attach_gpu_ready_signal(window, url, HOME, lambda: server.started and task.is_alive(), ready_nonce)
                except (AttributeError, OSError, ValueError):
                    pass  # CPU launcher reports readiness as unconfirmed.
            menu_options = {}
            try:
                from gpu_desktop import GpuDesktop, bundled_gpu_config
                gpu_config = (bundled_gpu_config(Path(sys._MEIPASS))
                              if getattr(sys, "frozen", False) and app_data_namespace() == "RumbleJapanese" else None)
                if gpu_config is not None and os.getenv("LOCALAPPDATA"):
                    from app import jobs, jobs_lock, live_gate
                    from webview.menu import Menu, MenuAction

                    def gpu_busy():
                        with jobs_lock:
                            return live_gate["active"] or any(
                                job.state in {"queued", "running"} for job in jobs.values()
                            )

                    root = Path(os.environ["LOCALAPPDATA"]) / "RumbleJapanese" / "gpu"
                    controller = GpuDesktop(gpu_config, root, gpu_busy)
                    menu = [Menu("GPU", [
                        MenuAction("CUDA版を取得して起動…", controller.request_start),
                        MenuAction("準備状況", controller.show_status),
                        MenuAction("準備を中止", controller.cancel),
                        MenuAction("この版のダウンロードを削除…", controller.request_clear_downloads),
                    ])]
                    window.events.closing += controller.cancel
                    menu_options["menu"] = menu
            except Exception as exc:
                # Optional CUDA metadata/menu must never prevent CPU startup.
                print(f"Optional CUDA menu unavailable: {type(exc).__name__}", file=sys.stderr)
            webview.start(gui="edgechromium", debug=False, private_mode=True, **menu_options)
        finally:
            server.should_exit = True
            task.join(timeout=5)
            try:
                sock.close()
            except OSError:
                pass
    except Exception:
        details = traceback.format_exc()
        log_dir = windows_user_data_dir()
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / "last-error.log").write_text(details, encoding="utf-8")
        show_error("アプリの起動に失敗しました。\n\nログ: " + str(log_dir / "last-error.log")
                   + "\n\n" + str(sys.exc_info()[1]) + "\n\n" + details[-750:])
        raise

def initialize_velopack() -> None:
    """Initialize installed Velopack lifecycle before starting the app server.

    Portable builds also pass through the SDK's non-installed path. Errors must
    use the same diagnostic handler as the normal GUI startup.
    """
    if getattr(sys, "frozen", False):
        import velopack
        velopack.App().set_auto_apply_on_startup(False).run()


def run_application(*, smoke_report: Path | None = None) -> None:
    multiprocessing.freeze_support()
    try:
        initialize_velopack()
    except Exception:
        details = traceback.format_exc()
        log_dir = windows_user_data_dir()
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / "last-error.log").write_text(details, encoding="utf-8")
        show_error("アプリの起動処理に失敗しました。\n\nログ: " + str(log_dir / "last-error.log")
                   + "\n\n" + details[-750:])
        raise
    if smoke_report is not None:
        verify_gui_runtime()
        smoke_report.write_text(json.dumps({"ok": True, "frozen": bool(getattr(sys, "frozen", False))}), encoding="utf-8")
        return
    main()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--verify-gpu-runtime":
        multiprocessing.freeze_support()
        from gpu_desktop import verify_gpu_runtime
        raise SystemExit(verify_gpu_runtime(Path(sys.argv[2]), gui_check=verify_gui_runtime))
    if len(sys.argv) == 3 and sys.argv[1] == "--verify-runtime":
        multiprocessing.freeze_support()
        raise SystemExit(verify_runtime(Path(sys.argv[2])))
    if len(sys.argv) == 3 and sys.argv[1] == "--verify-lifecycle":
        run_application(smoke_report=Path(sys.argv[2]))
    else:
        run_application()
