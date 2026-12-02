"""Centralized path resolution for bundled and user-downloaded assets."""
from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent


def app_home() -> Path:
    return Path(os.environ.get("RUMBLE_APP_HOME", PROJECT_ROOT))


def user_data_dir() -> Path:
    base = os.getenv("LOCALAPPDATA")
    if base:
        return Path(base) / "RumbleJapanese"
    return Path.home() / ".cache" / "rumble-japanese"


def user_models_dir() -> Path:
    override = os.environ.get("RUMBLE_MODEL_HOME")
    if override:
        return Path(override)
    return user_data_dir() / "models"


def user_model_subdir(name: str) -> Path:
    return user_models_dir() / name
