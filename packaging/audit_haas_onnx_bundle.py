"""Inspect a one-dir candidate, including the embedded PyInstaller module table."""
from __future__ import annotations

import argparse
from pathlib import Path
import re

MODULES = frozenset({"torch", "torchaudio", "torchvision", "transformers", "silero_vad", "sherpa_onnx", "inworld"})
NATIVE = re.compile(r"(?:lib)?(?:torch|c10|fbgemm|caffe2)[a-z0-9_-]*\.(?:dll|pyd|so)(?:\.[0-9]+)*$", re.I)


def forbidden(name: str, *, module=False) -> bool:
    if module:
        return name.split(".", 1)[0].casefold() in MODULES
    parts = name.replace("\\", "/").casefold().split("/")
    return any(part in MODULES or part.startswith(("torch-", "torchaudio-", "transformers-"))
               for part in parts) or bool(NATIVE.fullmatch(parts[-1]))


def audit(bundle: Path) -> tuple[int, int]:
    from PyInstaller.archive.readers import CArchiveReader

    app = bundle / "RumbleJapanese-HaasOnnx.exe"
    if not app.is_file():
        raise ValueError("Candidate executable not found")
    files = [path for path in bundle.rglob("*") if path.is_file()]
    names = {path.name.casefold() for path in files}
    if not {"ffmpeg.exe", "ffmpeg_license.txt"} <= names:
        raise ValueError("Candidate must include FFmpeg and its license")
    if not any(name.startswith("onnxruntime_pybind11_state") and name.endswith(".pyd") for name in names):
        raise ValueError("Candidate is missing the Windows ONNX Runtime extension")
    bad = [path.relative_to(bundle).as_posix() for path in files if forbidden(path.relative_to(bundle).as_posix())]
    archive = CArchiveReader(str(app))
    bad += [name for name in archive.toc if forbidden(name)]
    archives = [name for name, item in archive.toc.items() if item[-1] == "z"]
    if not archives:
        raise ValueError("Expected a PyInstaller PYZ archive")
    modules = {name for item in archives for name in archive.open_embedded_archive(item).toc}
    bad += sorted(name for name in modules if forbidden(name, module=True))
    if bad:
        raise ValueError("Unexpected heavy runtime entries: " + ", ".join(bad[:20]))
    for module in ("app", "haas_onnx_probe", "onnxruntime", "ondevice.onnx.run"):
        if module not in modules:
            raise ValueError("Candidate is missing bundled module: " + module)
    return len(files), len(modules)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    files, modules = audit(parser.parse_args().bundle)
    print(f"Inspected {files} files and {modules} embedded modules; no excluded heavy runtime entries")
