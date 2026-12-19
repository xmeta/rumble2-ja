# -*- mode: python ; coding: utf-8 -*-
"""Portable opt-in CPU Haas v1.5 candidate, built separately from Rumble."""
from hashlib import sha256
from importlib.metadata import version
import os
from pathlib import Path
from runpy import run_path
import sys

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_dynamic_libs, collect_submodules, copy_metadata

if sys.platform != "win32":
    raise RuntimeError("This candidate spec is for Windows")
root = Path(SPECPATH).resolve().parent
if sys.version_info[:3] != (3, 13, 12):
    raise RuntimeError("Haas Lite candidate requires the Windows CPython 3.13.12 notice set")
for package, expected in {"pyinstaller": "6.22.3", "pythonnet": "3.2.1", "onnxruntime": "1.24.3"}.items():
    if version(package) != expected:
        raise RuntimeError(f"Haas Lite candidate requires {package}=={expected} for its runtime notice set")
installer_build = os.getenv("RUMBLE_HAAS_VELOPACK", "0")
if installer_build not in {"0", "1"}:
    raise RuntimeError("RUMBLE_HAAS_VELOPACK must be 0 or 1")
with_velopack = installer_build == "1"
notice_args = run_path(str(root / "packaging" / "haas_lite_notices.py"))["build_notice_files"]
runtime_notices = notice_args(installer=with_velopack)
entry = "windows_haas_velopack_main.py" if with_velopack else "windows_haas_onnx_main.py"
notice = root / "licenses" / "proxy_tools-0.1.0-LICENSE.txt"
if sha256(notice.read_bytes()).hexdigest() != "a428fb8a2e762af3eb0a6edbbb88e9b42ccfee80fd9b423958bcacf9b9abbfe4":
    raise RuntimeError("ProxyTools BSD notice missing or changed")
velo_data, velo_binaries, velo_imports = [], [], []
if with_velopack:
    if version("velopack") != "1.2.161":
        raise RuntimeError("Haas Lite installer payload requires velopack==1.2.161")
    velo_data, velo_binaries, velo_imports = collect_all("velopack")
    velo_data += copy_metadata("velopack")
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
            "sherpa_onnx", "inworld", "kernels", "live",
            "onnx", "onnxruntime.transformers", "onnxruntime.tools", "onnxruntime.quantization",
            "onnxruntime.training", "pytest", "numba", "pandas", "sklearn", "matplotlib"]
if not with_velopack:
    excluded.append("velopack")
a = Analysis(
    [str(root / "src" / entry)],
    pathex=[str(root / "src")],
    binaries=web_binaries + ort_binaries + velo_binaries,
    datas=[(str(root / "static"), "static"),
           (str(root / "licenses" / "Haas-ASR-APACHE-2.0.txt"), "licenses"),
           (str(notice), "licenses")]
          + [(str(p), "candidate_ffmpeg") for p in ffmpeg] + web_data + ort_data + velo_data + runtime_notices,
    hiddenimports=["pythonnet", "uvicorn.protocols.http.h11_impl",
                   "uvicorn.lifespan.on", "uvicorn.loops.asyncio"] + web_imports + ort_imports + velo_imports,
    excludes=excluded, noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="RumbleJapanese-HaasOnnx",
          console=False, upx=False)
output_name = "RumbleJapanese-HaasOnnx-InstallerPayload" if with_velopack else "RumbleJapanese-HaasOnnx"
is_windows_system_ucrt = run_path(str(root / "packaging" / "audit_haas_onnx_bundle.py"))["is_windows_system_ucrt"]
# HaasLite requires Windows 11, so its UCRT is supplied by the OS.
binaries = [item for item in a.binaries if not is_windows_system_ucrt(item[0])]
coll = COLLECT(exe, binaries, a.datas, name=output_name, upx=False)
