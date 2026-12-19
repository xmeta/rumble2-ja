"""Verify fixed local FFmpeg inputs for Haas Lite without acquisition or execution."""
import hashlib
import json
from pathlib import Path
import stat

MANIFEST = Path(__file__).with_name("haas_lite_ffmpeg_manifest.json")
PAYLOAD_DIR = "candidate_ffmpeg"
MAX_MANIFEST_BYTES = 8192
REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)


def _regular_file(path, label):
    # These checks are for the trusted private build tree, not race-free opens.
    path = path.absolute()
    if ".." in path.parts:
        raise ValueError(f"Ambiguous Haas Lite FFmpeg {label} path")
    try:
        for ancestor in reversed(path.parents):
            parent_info = ancestor.lstat()
            if (not stat.S_ISDIR(parent_info.st_mode)
                    or getattr(parent_info, "st_file_attributes", 0) & REPARSE_POINT):
                raise ValueError(f"Non-directory or linked Haas Lite FFmpeg {label} ancestor")
        meta = path.lstat()
    except OSError as exc:
        raise ValueError(f"Missing Haas Lite FFmpeg {label}") from exc
    if (not stat.S_ISREG(meta.st_mode)
            or getattr(meta, "st_file_attributes", 0) & REPARSE_POINT):
        raise ValueError(f"Non-regular or linked Haas Lite FFmpeg {label}")
    return path, meta.st_size


def _manifest():
    path, expected_size = _regular_file(MANIFEST, "source manifest")
    if not 0 < expected_size <= MAX_MANIFEST_BYTES:
        raise ValueError("Haas Lite FFmpeg manifest exceeds the size limit or is empty")
    with path.open("rb") as src:
        raw = src.read(MAX_MANIFEST_BYTES + 1)
    if len(raw) != expected_size:
        raise ValueError("Haas Lite FFmpeg manifest size changed during read")
    info = json.loads(raw)
    if info.get("schema") != 1 or info.get("target") != "windows-x64-haas-lite":
        raise ValueError("Unexpected Haas Lite FFmpeg manifest")
    return raw, info


def _digest_file(path, size, sha256, *, label):
    path, actual_size = _regular_file(path, label)
    if actual_size != size:
        raise ValueError(f"Invalid Haas Lite FFmpeg {label} size")
    with path.open("rb") as src:
        actual = hashlib.file_digest(src, "sha256").hexdigest()
    if actual != sha256:
        raise ValueError(f"Haas Lite FFmpeg {label} SHA-256 mismatch")


def _members(directory, contract):
    files = [
        (directory / "ffmpeg.exe", contract["binary"], "binary"),
        (directory / "FFMPEG_LICENSE.txt", contract["license"], "license"),
    ]
    for path, item, label in files:
        _digest_file(path, item["bytes"], item["sha256"], label=label)
    return [path for path, _, _ in files]


def build_ffmpeg_files(directory: Path, source_zip: Path):
    """Authenticate inputs locally; source ZIP is required but never bundled."""
    _, contract = _manifest()
    source = contract["corresponding_source"]
    _digest_file(source_zip, source["bytes"], source["sha256"], label="corresponding source ZIP")
    return _members(directory, contract) + [MANIFEST]


def audit_bundled_ffmpeg(bundle: Path):
    """Bind runtime exe/license to the trusted source-side manifest, not itself."""
    raw, contract = _manifest()
    directory = bundle / "_internal" / PAYLOAD_DIR
    _digest_file(directory / MANIFEST.name, len(raw), hashlib.sha256(raw).hexdigest(), label="provenance manifest")
    _members(directory, contract)
