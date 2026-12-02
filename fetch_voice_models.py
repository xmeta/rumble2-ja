"""Download and SHA-256-verify Inworld v1 checkpoints for offline EXE builds.

Needs: pip install inworld-voice-isolation==1.0.0
The model blobs stay untracked under voice_models/ and are only included
when RUMBLE_BUNDLE_ISOLATOR=1 at build time.
"""
from __future__ import annotations

from pathlib import Path
from huggingface_hub import hf_hub_download
from inworld.voice_isolation.registry import MODELS, sha256_file

ROOT = Path(__file__).resolve().parent
for name in ("voice-isolator-v1", "voice-isolator-v1-realtime"):
    metadata = MODELS[name]
    print("DOWNLOADING", name, flush=True)
    location = hf_hub_download(
        repo_id=metadata["repo_id"],
        filename=metadata["filename"],
        revision=metadata["revision"],
        local_dir=str(ROOT / "voice_models"),
    )
    actual = sha256_file(location)
    if actual != metadata["sha256"]:
        raise RuntimeError(
            f"SHA-256 mismatch for {name}: {actual} != {metadata['sha256']}"
        )
    print("VERIFIED", name, Path(location).stat().st_size, flush=True)
print("VOICE_ISOLATOR_MODELS_READY", flush=True)
