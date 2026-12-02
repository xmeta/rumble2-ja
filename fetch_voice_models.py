"""Download and SHA-256-verify Inworld v1 checkpoints for offline EXE builds.

Needs: pip install inworld-voice-isolation==1.0.0
The model blobs stay untracked under voice_models/ and are only included
when RUMBLE_BUNDLE_ISOLATOR=1 at build time.
"""
from __future__ import annotations

from pathlib import Path
from noise_preprocess import download_voice_models

if __name__ == "__main__":
    destination = download_voice_models(Path(__file__).resolve().parent / "voice_models")
    print("VOICE_ISOLATOR_MODELS_READY", destination, flush=True)
