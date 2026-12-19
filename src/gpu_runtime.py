"""Integrity primitives for a separately distributed, versioned GPU runtime.

No network access or execution occurs here. A trusted release manifest must
be supplied by the caller; a manifest downloaded with an untrusted payload
is not an authenticity proof.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

RUNTIME_ID = "win-x64-py313-torch2.11.0-cu128"
MAX_PART_BYTES = 1800 * 1024 * 1024


def validate_parts(parts: list[dict]) -> None:
    if not isinstance(parts, list) or not parts:
        raise ValueError("Missing runtime parts")
    for index, part in enumerate(parts, 1):
        if not isinstance(part, dict) or set(part) != {"name", "size", "sha256"}:
            raise ValueError("Invalid runtime part")
        if part["name"] != f"{RUNTIME_ID}.7z.{index:03d}":
            raise ValueError("Unexpected runtime part name or order")
        if type(part["size"]) is not int or not 0 < part["size"] <= MAX_PART_BYTES:
            raise ValueError("Invalid runtime part size")
        if not isinstance(part["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", part["sha256"]):
            raise ValueError("Invalid runtime digest")


def verify_parts(directory: Path, parts: list[dict]) -> None:
    validate_parts(parts)
    for part in parts:
        path = directory / part["name"]
        if path.is_symlink() or not path.is_file() or path.stat().st_size != part["size"]:
            raise ValueError(f"Missing or invalid runtime part: {path.name}")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != part["sha256"]:
            raise ValueError(f"Runtime digest mismatch: {path.name}")
