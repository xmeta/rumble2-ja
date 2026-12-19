"""Centralized path resolution for bundled and user-downloaded assets."""
from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def bundle_root() -> Path:
    """Directory containing static assets (PyInstaller _MEIPASS when frozen)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return PROJECT_ROOT


def app_home() -> Path:
    """Directory containing executable-adjacent models and ffmpeg.exe."""
    override = os.environ.get("RUMBLE_APP_HOME")
    if override:
        return Path(override)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return PROJECT_ROOT


def app_data_namespace() -> str:
    return "RumbleJapaneseHaasLite" if os.getenv("RUMBLE_PROFILE") == "haas-onnx" else "RumbleJapanese"


def user_data_dir() -> Path:
    base = os.getenv("LOCALAPPDATA")
    if base:
        return Path(base) / app_data_namespace()
    cache_name = "rumble-japanese-haas-lite" if app_data_namespace() == "RumbleJapaneseHaasLite" else "rumble-japanese"
    return Path.home() / ".cache" / cache_name


def user_models_dir() -> Path:
    override = os.environ.get("RUMBLE_MODEL_HOME")
    if override:
        return Path(override)
    return user_data_dir() / "models"


def user_model_subdir(name: str) -> Path:
    return user_models_dir() / name
