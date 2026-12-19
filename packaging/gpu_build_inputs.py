"""Stage the immutable CPU-build pin separately from optional external GPU data."""
from __future__ import annotations

import re
from pathlib import Path

from gpu_distribution import load_bundled_manifest

PIN_MODULE = "_rumble_gpu_release_pin"
RESOURCE_DIR = "gpu_distribution"


def stage_gpu_build_inputs(source: Path, staging: Path, commit: str, thumbprint: str) -> dict:
    """Return additive Analysis inputs; the caller owns the staging directory."""
    if not re.fullmatch(r"[A-Fa-f0-9]{40}", thumbprint):
        raise ValueError("The approved GPU publisher thumbprint is required")
    # Stage bounded bytes, then validate the actual staged resource.
    with source.open("rb") as file:
        data = file.read(65537)
    if len(data) > 65536:
        raise ValueError("GPU manifest too large")
    manifest_path = staging / "gpu-runtime.json"
    with manifest_path.open("xb") as output:
        output.write(data)
    manifest = load_bundled_manifest(manifest_path, commit)
    pin_path = staging / (PIN_MODULE + ".py")
    with pin_path.open("x", encoding="utf-8") as output:
        output.write(
            f"COMMIT = {manifest.commit!r}\nMANIFEST_SHA256 = {manifest.identity!r}\n"
            f"SIGNER_THUMBPRINT = {thumbprint!r}\n"
        )
    return {
        "pathex": [str(staging)],
        "hiddenimports": [PIN_MODULE],
        "datas": [(str(manifest_path), RESOURCE_DIR)],
    }
