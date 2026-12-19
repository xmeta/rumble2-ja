"""Source-side notice/provenance checks for the Haas Lite candidate only.

This checks the entries recorded in the source manifest; it is not a whole
payload license audit or release authorization.
"""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
import stat

SOURCE = Path(__file__).resolve().parent.parent / "licenses" / "haas_lite_runtime"
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_MANIFEST_BYTES = 32 * 1024


def load_manifest() -> dict:
    with (SOURCE / "manifest.json").open("rb") as handle:
        body = handle.read(MAX_MANIFEST_BYTES + 1)
    if len(body) > MAX_MANIFEST_BYTES:
        raise ValueError("Haas Lite runtime notice manifest exceeds its size limit")
    manifest = json.loads(body)
    if (manifest.get("schema") != 1 or not manifest.get("notices")
            or not manifest.get("runtime_files")):
        raise ValueError("Haas Lite runtime notice manifest is invalid")
    return manifest


def verify_file(root: Path, relative: str, size: int, digest: str) -> Path:
    if (not isinstance(relative, str) or "\\" in relative or ":" in relative
            or any(part in ("", ".", "..") for part in relative.split("/"))
            or type(size) is not int or not 0 < size <= MAX_FILE_BYTES
            or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
        raise ValueError("Invalid Haas Lite runtime manifest entry")
    parts = PurePosixPath(relative).parts
    path = root
    for index, part in enumerate((None, *parts)):
        if part is not None:
            path /= part
        try:
            info = path.lstat()
        except OSError as error:
            raise ValueError(f"Missing Haas Lite runtime entry: {relative}") from error
        reparse = getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        kind = stat.S_ISREG if index == len(parts) else stat.S_ISDIR
        if reparse or stat.S_ISLNK(info.st_mode) or not kind(info.st_mode):
            raise ValueError(f"Linked or invalid Haas Lite runtime entry: {relative}")
    if info.st_size != size:
        raise ValueError(f"Wrong size for Haas Lite runtime entry: {relative}")
    with path.open("rb") as handle:
        body = handle.read(size + 1)
    if len(body) != size or sha256(body).hexdigest() != digest:
        raise ValueError(f"Wrong SHA-256 for Haas Lite runtime entry: {relative}")
    return path


def build_notice_files(*, installer: bool) -> list[tuple[str, str]]:
    files = []
    for notice in load_manifest()["notices"]:
        if notice["installer_only"] and not installer:
            continue
        path = verify_file(SOURCE, notice["name"], notice["size"], notice["sha256"])
        files.append((str(path), "licenses/haas-lite-runtime"))
    return files


def verify_installed_notices(bundle: Path, *, installer: bool) -> None:
    data = load_manifest()  # Explicitly read from the trusted source checkout, not the bundle.
    for notice in data["notices"]:
        name = "_internal/licenses/haas-lite-runtime/" + notice["name"]
        if notice["installer_only"] and not installer:
            if (bundle / name).exists() or (bundle / name).is_symlink():
                raise ValueError("Portable candidate unexpectedly contains an installer-only notice")
            continue
        verify_file(bundle, name, notice["size"], notice["sha256"])
    for entry in data["runtime_files"]:
        verify_file(bundle, "_internal/" + entry["path"], entry["size"], entry["sha256"])
