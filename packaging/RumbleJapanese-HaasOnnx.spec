# -*- mode: python ; coding: utf-8 -*-
"""Portable opt-in CPU Haas v1.5 candidate, built separately from Rumble."""
from importlib.metadata import version
import os
from pathlib import Path
import sys

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_dynamic_libs, collect_submodules, copy_metadata

if sys.platform != "win32":
    raise RuntimeError("This candidate spec is for Windows")
root = Path(SPECPATH).resolve().parent
for package, expected in {"pywebview": "6.2.1", "bottle": "0.13.4", "proxy-tools": "0.1.0"}.items():
    if version(package) != expected:
        raise RuntimeError(f"Haas candidate requires the isolated {package}=={expected} overlay")

ffmpeg_dir = Path(os.environ["RUMBLE_HAAS_FFMPEG_DIR"]).resolve(strict=True)
ffmpeg = [ffmpeg_dir / name for name in ("ffmpeg.exe", "FFMPEG_LICENSE.txt")]
if not all(p.is_file() and p.stat().st_size > 0 for p in ffmpeg):
    raise RuntimeError("Provide the existing Windows LGPL FFmpeg binary and license")
web_data, web_binaries, web_imports = collect_all("webview")
for package in ("pywebview", "bottle", "proxy-tools"):
    web_data += copy_metadata(package)
# ORT is used for execution, not model conversion, training or benchmarking.
# Do not collect the package's transformers/tools/quantization subtrees.
ort_data = collect_data_files("onnxruntime", includes=["LICENSE*", "ThirdPartyNotices*", "VERSION_NUMBER"])
ort_data += copy_metadata("onnxruntime")
ort_binaries = collect_dynamic_libs("onnxruntime")
ort_imports = collect_submodules("onnxruntime.capi")
if not web_imports or not ort_binaries:
    raise RuntimeError("Existing Windows WebView and ONNX Runtime packages are required")
# The ordinary app module is reused, but non-profile engine paths are disabled.
excluded = ["torch", "torchaudio", "torchvision", "transformers", "silero_vad",
            "sherpa_onnx", "inworld", "kernels", "velopack", "live",
            "onnx", "onnxruntime.transformers", "onnxruntime.tools", "onnxruntime.quantization",
            "onnxruntime.training", "pytest", "numba", "pandas", "sklearn", "matplotlib"]
a = Analysis(
    [str(root / "src" / "windows_haas_onnx_main.py")],
    pathex=[str(root / "src")],
    binaries=web_binaries + ort_binaries,
    datas=[(str(root / "static"), "static"),
           (str(root / "licenses" / "Haas-ASR-APACHE-2.0.txt"), "licenses")]
          + [(str(p), "candidate_ffmpeg") for p in ffmpeg] + web_data + ort_data,
    hiddenimports=["pythonnet", "uvicorn.protocols.http.h11_impl",
                   "uvicorn.lifespan.on", "uvicorn.loops.asyncio"] + web_imports + ort_imports,
    excludes=excluded, noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="RumbleJapanese-HaasOnnx",
          console=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="RumbleJapanese-HaasOnnx", upx=False)
