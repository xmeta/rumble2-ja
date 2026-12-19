"""Install a pinned optional CUDA build without changing the CPU installation."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import time
import unicodedata
import uuid
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from gpu_runtime import MAX_PART_BYTES, RUNTIME_ID

REPO = "https://github.com/xmeta/rumble2-ja/releases/download"
HOSTS = {"github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}
FORMAT = "zip64-split-v1"
EXE = "RumbleJapanese.exe"
DLL = Path("_internal/torch/lib/torch_cuda.dll")
BUFFER = 1024 * 1024
LIMIT = 24 * 1024**3
RESERVE = 256 * 1024**2
MAX_FILES = 100_000
DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|CLOCK\$|(?:COM|LPT)[0-9¹²³])", re.I)
BAD_CHAR = set('<>:"\\|?*')


@dataclass(frozen=True)
class Part:
    name: str
    size: int
    sha256: str


@dataclass(frozen=True)
class GpuManifest:
    commit: str
    tag: str
    unpacked_bytes: int
    exe_sha256: str
    parts: tuple[Part, ...]
    identity: str

    @property
    def download_bytes(self):
        return sum(part.size for part in self.parts)


def _unique_fields(pairs):
    values = {}
    for key, value in pairs:
        if key in values:
            raise ValueError("Duplicate GPU manifest field")
        values[key] = value
    return values


def _digest_string(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)


def load_bundled_manifest(manifest_path: Path, expected_commit: str, *, expected_sha256: str | None = None) -> GpuManifest:
    """Load build-time metadata covered by the trusted CPU distribution."""
    if not re.fullmatch("[0-9a-f]{40}", expected_commit):
        raise ValueError("CPU build commit is missing or malformed")
    with manifest_path.open("rb") as stream:
        data = stream.read(65537)
    if len(data) > 65536:
        raise ValueError("GPU manifest too large")
    identity = hashlib.sha256(data).hexdigest()
    if expected_sha256 is not None and (not _digest_string(expected_sha256) or identity != expected_sha256):
        raise ValueError("GPU manifest does not match the release build pin")
    spec = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique_fields)
    fields = {"format", "runtime_id", "commit", "tag", "unpacked_bytes", "exe_sha256", "parts"}
    if not isinstance(spec, dict) or set(spec) != fields:
        raise ValueError("Unexpected GPU manifest fields")
    if (spec["format"], spec["runtime_id"], spec["commit"]) != (FORMAT, RUNTIME_ID, expected_commit):
        raise ValueError("GPU manifest does not match the CPU build")
    tag, unpacked, entries = spec["tag"], spec["unpacked_bytes"], spec["parts"]
    if not isinstance(tag, str) or len(tag) > 40 or not re.fullmatch(r"v(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", tag):
        raise ValueError("Invalid GPU release tag")
    if type(unpacked) is not int or not 0 < unpacked <= LIMIT or not _digest_string(spec["exe_sha256"]):
        raise ValueError("Invalid GPU payload metadata")
    if not isinstance(entries, list) or not 1 <= len(entries) <= 24:
        raise ValueError("Invalid GPU part count")
    parts = []
    for index, item in enumerate(entries, 1):
        if not isinstance(item, dict) or set(item) != {"name", "size", "sha256"}:
            raise ValueError("Unexpected GPU part fields")
        name, size, sha = item["name"], item["size"], item["sha256"]
        if (name != f"{RUNTIME_ID}.zip.{index:03d}" or type(size) is not int
                or not 0 < size <= MAX_PART_BYTES or not _digest_string(sha)):
            raise ValueError("Invalid GPU part name, size, or checksum")
        parts.append(Part(name, size, sha))
    if sum(part.size for part in parts) > LIMIT:
        raise ValueError("GPU download exceeds maximum size")
    return GpuManifest(expected_commit, tag, unpacked, spec["exe_sha256"], tuple(parts), identity)


def _plain(path: Path, directory=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    required = stat.S_ISDIR if directory else stat.S_ISREG
    return required(info.st_mode) and not (getattr(info, "st_file_attributes", 0) & 0x400)


def _directory(path):
    path.mkdir(exist_ok=True)
    if not _plain(path, directory=True):
        raise ValueError("GPU directory is not a regular directory")


@contextmanager
def _exclusive(root):
    lock = root / "install.lock"
    if lock.is_symlink() or (lock.exists() and not _plain(lock)):
        raise ValueError("Invalid GPU lock file")
    with lock.open("a+b") as stream:
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("Another GPU installation is already active") from exc
        yield


class _ReleaseRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlsplit(newurl)
        if (parsed.scheme != "https" or parsed.hostname not in HOSTS or parsed.username
                or parsed.password or parsed.port is not None):
            fp.close()
            raise ValueError("Unexpected GPU download redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download(url, offset=0):
    headers = {"Accept-Encoding": "identity"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    return build_opener(_ReleaseRedirect()).open(Request(url, headers=headers), timeout=30)


def _copy_part(source, part, cancel, dest=None, deadline=None):
    digest = hashlib.sha256()
    size = 0
    while True:
        cancel()
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError("GPU download deadline exceeded")
        chunk = source.read(BUFFER)
        if not chunk:
            break
        size += len(chunk)
        if size > part.size:
            raise ValueError("GPU part exceeds expected size")
        digest.update(chunk)
        if dest is not None:
            dest.write(chunk)
    if size != part.size or digest.hexdigest() != part.sha256:
        raise ValueError("GPU part integrity check failed")


def _cached(path, part, cancel):
    try:
        if not _plain(path) or path.stat().st_size != part.size:
            return False
        with path.open("rb") as stream:
            _copy_part(stream, part, cancel)
        return True
    except InterruptedError:
        raise
    except (ValueError, OSError):
        return False


def _response_offset(response, offset, size):
    """Check the byte interval before opening the local partial for writing."""
    encoding = response.headers.get("Content-Encoding", "identity")
    content_range = response.headers.get("Content-Range")
    if encoding.strip().lower() != "identity":
        raise ValueError("Unexpected GPU transfer encoding")
    if response.status == 200 and content_range is None:
        # Some release hosts ignore Range. This is a full replacement,
        # never an append to the previously saved prefix.
        offset = 0
    elif response.status == 206 and offset and content_range == f"bytes {offset}-{size - 1}/{size}":
        pass
    else:
        raise ValueError("Unexpected GPU response range")
    length = response.headers.get("Content-Length")
    if length is not None and length != str(size - offset):
        raise ValueError("GPU response length differs from expected range")
    return offset


def _save_part(path, part, url, cancel, *, received=None):
    # Called only under the app-private install lock. Partial data may be
    # retained on interruption but is never used as a completed part.
    partial = path.with_name(path.name + ".partial")
    offset = 0
    if os.path.lexists(partial):
        if not _plain(partial):
            raise ValueError("Invalid GPU partial file")
        offset = partial.stat().st_size
        if offset == part.size and _cached(partial, part, cancel):
            partial.replace(path)
            return
        if offset >= part.size:
            partial.unlink()
            offset = 0

    deadline = time.monotonic() + 1800
    try:
        with _download(url, offset) as response:
            start = _response_offset(response, offset, part.size)
            # Honor cancellation before truncating an existing prefix.
            cancel()
            mode = "ab" if start else ("wb" if os.path.lexists(partial) else "xb")
            if mode != "xb" and not _plain(partial):
                raise ValueError("Invalid GPU partial file")
            with partial.open(mode) as dest:
                if dest.tell() != start:
                    raise ValueError("GPU partial changed before transfer")
                size = start
                if received is not None:
                    received(size)
                while True:
                    cancel()
                    if time.monotonic() >= deadline:
                        raise TimeoutError("GPU download deadline exceeded")
                    chunk = response.read(min(BUFFER, part.size - size + 1))
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > part.size:
                        raise ValueError("GPU response exceeds expected size")
                    dest.write(chunk)
                    if received is not None:
                        received(size)
                if size != part.size:
                    raise OSError("Incomplete GPU part; the next attempt can resume")
        cancel()
        with partial.open("rb") as stream:
            _copy_part(stream, part, cancel, deadline=deadline)
        partial.replace(path)
    except HTTPError as exc:
        exc.close()
        if exc.code == 416 and offset and _plain(partial):
            partial.unlink()
        raise
    except ValueError:
        # Never retry using a prefix associated with an invalid response or
        # a failed complete checksum. Keep a trusted existing final part.
        if _plain(partial):
            partial.unlink()
        raise


def _member_path(info):
    raw = info.orig_filename
    name = raw.removesuffix("/") if info.is_dir() else raw
    path = tuple(name.split("/"))
    if (len(name) > 240 or len(path) > 32 or any(
        not c or c in {".", ".."} or c.endswith((".", " ")) or
        len(c.encode("utf-16-le")) > 510 or DEVICE.fullmatch(c.split(".")[0].rstrip(" ")) or
        any(ch in BAD_CHAR or ord(ch) < 32 for ch in c)
        for c in path
    )):
        raise ValueError("Unsafe GPU archive member path")
    mode = stat.S_IFMT(info.external_attr >> 16)
    if (mode not in {0, stat.S_IFDIR if info.is_dir() else stat.S_IFREG} or
            info.external_attr & 0x400 or info.flag_bits & 1 or
            info.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}):
        raise ValueError("Unsupported GPU archive member type")
    return path


def _extract(archive, dest, expected_bytes, cancel):
    with zipfile.ZipFile(archive, allowZip64=True) as zf:
        members = zf.infolist()
        if not 1 <= len(members) <= MAX_FILES:
            raise ValueError("Invalid GPU archive member count")
        seen = {}
        entries = []
        declared = 0
        for info in members:
            cancel()
            path = _member_path(info)
            for i in range(1, len(path) + 1):
                prefix = path[:i]
                key = tuple(unicodedata.normalize("NFC", part).casefold() for part in prefix)
                leaf = i == len(path)
                directory = not leaf or info.is_dir()
                previous = seen.get(key)
                if previous is not None and (previous[:2] != (prefix, directory) or leaf and previous[2]):
                    raise ValueError("Conflicting GPU archive member path")
                seen[key] = (prefix, directory, leaf or bool(previous and previous[2]))
            if info.is_dir() and info.file_size:
                raise ValueError("GPU archive directory contains data")
            declared += info.file_size
            if declared > expected_bytes or len(seen) > MAX_FILES:
                raise ValueError("GPU archive exceeds declared limits")
            entries.append((info, path))
        if declared != expected_bytes:
            raise ValueError("GPU archive size differs from manifest")
        remaining = expected_bytes
        for info, path in entries:
            cancel()
            target = dest.joinpath(*path)
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            count = 0
            with zf.open(info) as source, target.open("xb") as output:
                while chunk := source.read(BUFFER):
                    cancel()
                    count += len(chunk)
                    remaining -= len(chunk)
                    if count > info.file_size or remaining < 0:
                        raise ValueError("GPU archive exceeds expanded bounds")
                    output.write(chunk)
            if count != info.file_size:
                raise ValueError("GPU archive member size mismatch")
        if remaining:
            raise ValueError("GPU expanded byte count mismatch")


def _checked_exe(destination, manifest):
    current = destination
    for part in (None, *DLL.parts[:-1]):
        if part is not None:
            current /= part
        if not _plain(current, directory=True):
            raise ValueError("GPU bundle directory mismatch")
    if not _plain(destination / DLL) or not _plain(destination / EXE):
        raise ValueError("Missing GPU executable or CUDA DLL")
    exe = destination / EXE
    with exe.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != manifest.exe_sha256:
            raise ValueError("GPU executable checksum mismatch")
    return exe


def _part_cache(cache_root, manifest):
    root = cache_root.absolute()
    if not _digest_string(manifest.identity):
        raise ValueError("Invalid manifest cache identity")
    return root, root / manifest.identity[:32] / "parts"


def clear_gpu_downloads(manifest, cache_root) -> int:
    """Remove only this release's saved downloads, with the install lock held."""
    root, parts = _part_cache(cache_root, manifest)
    dirs = (root.parent, root, parts.parent, parts)

    def available():
        for directory in dirs:
            if not os.path.lexists(directory):
                return False
            if not _plain(directory, directory=True):
                raise ValueError("GPU cache path is not a regular directory")
        return True

    if not available():
        return 0
    with _exclusive(root):
        if not available():
            return 0
        selected = []
        for index in range(1, len(manifest.parts) + 1):
            name = f"{RUNTIME_ID}.zip.{index:03d}"
            for filename in (name, name + ".partial"):
                path = parts / filename
                if not os.path.lexists(path):
                    continue
                if not _plain(path):
                    raise ValueError("Unexpected file type in the GPU download cache")
                selected.append(path)
        removed = 0
        for path in selected:
            try:
                path.unlink()
            except FileNotFoundError:
                continue
            removed += 1
        return removed


def install_gpu_runtime(manifest, cache_root, probe, *, progress=None, cancelled=None,
                        transfer_progress=None) -> Path:
    """Download/verify, stage a fresh GPU build, and publish only after a GPU probe.

    A previous extracted build is never reused. Only SHA-verified archive
    parts may be reused, and their digest is checked again during assembly.
    The caller must provide a private app-owned directory with an existing
    parent, outside the CPU installation, and a bounded hardware probe.
    """
    def cancel():
        if cancelled is not None and cancelled():
            raise InterruptedError("GPU installation cancelled")

    def note(phase):
        cancel()
        if progress is not None:
            progress(phase)

    cache_root, parts_dir = _part_cache(cache_root, manifest)
    _directory(cache_root)
    with _exclusive(cache_root):
        key = parts_dir.parent
        _directory(key)
        _directory(parts_dir)
        note("checking")
        missing = [part for part in manifest.parts if not _cached(parts_dir / part.name, part, cancel)]
        missing_bytes = sum(part.size for part in missing)
        compressed = manifest.download_bytes
        required = missing_bytes + compressed + manifest.unpacked_bytes + RESERVE
        if shutil.disk_usage(key).free < required:
            raise OSError("Not enough free disk space for the GPU runtime")
        verified_bytes = compressed - missing_bytes

        def report_received(unverified):
            if transfer_progress is not None:
                transfer_progress(verified_bytes, unverified, compressed)

        for index, part in enumerate(missing, 1):
            note(f"download {index}/{len(missing)}")
            _save_part(parts_dir / part.name, part, f"{REPO}/{manifest.tag}/{part.name}", cancel,
                       received=report_received)
            verified_bytes += part.size
            report_received(0)
        note("assembling")
        with tempfile.TemporaryDirectory(dir=key, prefix="stage-") as stage_name:
            stage = Path(stage_name)
            archive = stage / "bundle.zip"
            payload = stage / "payload"
            payload.mkdir()
            with archive.open("xb") as dest:
                for part in manifest.parts:
                    local = parts_dir / part.name
                    if not _plain(local):
                        raise ValueError("Invalid cached GPU file")
                    with local.open("rb") as src:
                        _copy_part(src, part, cancel, dest)
            note("extracting")
            _extract(archive, payload, manifest.unpacked_bytes, cancel)
            exe = _checked_exe(payload, manifest)
            note("probe")
            if probe(exe) is not True:
                raise RuntimeError("GPU probe failed; CPU remains active")
            cancel()
            _checked_exe(payload, manifest)
            installed = key / f"run-{uuid.uuid4().hex[:16]}"
            payload.rename(installed)
            return installed / EXE
