"""Separate, portable Haas v1.5 candidate; not the main release entry point."""
from __future__ import annotations

import json
import multiprocessing
import os
from pathlib import Path
import sys


def startup_report(path: Path) -> int:
    report = {"ok": False, "profile": "haas-onnx", "frozen": bool(getattr(sys, "frozen", False))}
    try:
        from haas_onnx_probe import probe_identity
        import app as server
        from ondevice.onnx.run import OnnxTranscriber
        from windows_main import verify_gui_runtime

        if not server.HAAS_ONNX_PROFILE or "/api/live" in {route.path for route in server.app.routes}:
            raise RuntimeError("Haas candidate profile was not applied")
        if report["frozen"] and not Path(os.environ["RUMBLE_FFMPEG"]).is_file():
            raise RuntimeError("Bundled FFmpeg is missing")
        if not callable(OnnxTranscriber):
            raise RuntimeError("Haas ONNX transcriber is missing")
        report["haas_transcriber_import"] = True
        verify_gui_runtime()
        report.update(ort_version=probe_identity(), cpu_identity=True, gui_import=True)
        if {"torch", "torchaudio", "transformers", "silero_vad"} & sys.modules.keys():
            raise RuntimeError("Unsupported heavyweight dependency was loaded")
        report["ok"] = True
    except Exception as exc:
        report["error"] = str(exc)
    with path.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2)
    return 0 if report["ok"] else 1


def configure_haas_runtime() -> None:
    # The separately named executable cannot silently select the standard profile.
    os.environ["RUMBLE_PROFILE"] = "haas-onnx"
    multiprocessing.freeze_support()
    if getattr(sys, "frozen", False):
        ffmpeg = Path(sys._MEIPASS) / "candidate_ffmpeg" / "ffmpeg.exe"
        os.environ["RUMBLE_FFMPEG"] = str(ffmpeg)


def main():
    configure_haas_runtime()
    if len(sys.argv) == 3 and sys.argv[1] == "--verify-onnx-candidate":
        raise SystemExit(startup_report(Path(sys.argv[2])))
    if len(sys.argv) != 1:
        raise SystemExit("Unknown command")
    from windows_main import main as start_windows

    start_windows()


if __name__ == "__main__":
    main()
