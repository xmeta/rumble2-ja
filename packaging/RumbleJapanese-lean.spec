# -*- mode: python ; coding: utf-8 -*-
"""Reviewable, lean Windows build for RumbleJapanese.

Freeze from the installed application environment but intentionally exclude
unrelated scientific/vision/training packages. The normal build is preserved
as a safe rollback until this build passes the complete end-to-end checks.

PyInstaller docs: https://pyinstaller.org/en/stable/spec-files.html
"""
from pathlib import Path
from PyInstaller.utils.hooks import (
    collect_all,
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
)

# These are not part of the runtime ASR path: transformers' processor consumes
# in-memory 16-kHz numpy PCM; Silero VAD uses a TorchScript model on CPU.
# Do not exclude torch, torchaudio, scipy, numpy, soundfile, PIL, tokenizers,
# safetensors, sentencepiece, huggingface_hub, webview, or fastapi/uvicorn.
EXCLUDED_OPTIONAL = [
    # CUDA development/quantization extras not used by fp16 eager inference:
    "bitsandbytes", "triton",
    # Import graphs pulled in by optional notebook/analysis pipelines:
    "llvmlite", "numba", "cv2", "pandas", "sklearn", "matplotlib",
    "seaborn", "plotly", "pycountry", "timm",
    # ONNX Runtime is required for Haas-ja-v1.5. The onnx exporter itself
    # remains excluded; inference only needs onnxruntime.
    "onnx",
    # Optional frameworks, model/task ecosystems and developer packages:
    "tensorflow", "tensorflow_probability", "keras", "jax", "jaxlib",
    "diffusers", "gradio", "gradio_client", "datasets",
    "skimage", "spacy", "nltk", "sentence_transformers",
    "torchvision", "torchmetrics", "evaluate", "accelerate",
    "pytorch_lightning", "lightning", "deepspeed",
    "pytest", "hypothesis", "IPython", "ipykernel", "jupyter",
    "notebook", "bokeh", "statsmodels",
]

web_datas, web_binaries, web_hiddenimports = collect_all("webview")
haas_datas, haas_binaries, haas_hiddenimports = collect_all("sherpa_onnx")
ort_datas, ort_binaries, ort_hiddenimports = collect_all("onnxruntime")

REPO_ROOT = Path(SPECPATH).resolve().parent

a = Analysis(
    [str(REPO_ROOT / "src" / "windows_main.py")],
    pathex=[str(REPO_ROOT / "src")],
    binaries=collect_dynamic_libs("torch") + web_binaries + haas_binaries + ort_binaries,
    datas=[(str(REPO_ROOT / "static"), "static"),
           (str(REPO_ROOT / "licenses" / "Haas-ASR-APACHE-2.0.txt"), "licenses")]
        + collect_data_files("transformers")
        # Transformers 5.25+ imports kernels; its JSON dependency table is
        # opened by file path at runtime and is not part of PyInstaller's PYZ.
        + collect_data_files("kernels")
        + collect_data_files("silero_vad")
        + web_datas + haas_datas + ort_datas,
    hiddenimports=[
        "velopack",
        "pythonnet",
        "uvicorn.protocols.websockets.websockets_impl",
    ] + collect_submodules("inworld.voice_isolation") + collect_submodules("transformers.models.qwen3_asr") + web_hiddenimports + haas_hiddenimports + ort_hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDED_OPTIONAL,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="RumbleJapanese",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="RumbleJapanese",
)
