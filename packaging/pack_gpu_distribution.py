"""Pack a trusted, quiescent frozen Windows CUDA app for a single release."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import unicodedata
import zipfile

RUNTIME_ID = "win-x64-py313-torch2.11.0-cu128"
MAX_PART = 1800 * 1024**2
MAX_BYTES = 24 * 1024**3
MAX_FILES = 100000
MAX_PARTS = 24
BLOCK = 1024**2
EXE = "RumbleJapanese.exe"
DLL = "_internal/torch/lib/torch_cuda.dll"


def checked(path):
    s = path.lstat()
    if stat.S_ISLNK(s.st_mode) or getattr(s, "st_file_attributes", 0) & 1024:
        raise ValueError(f"linked input: {path}")
    return s


def pack(source, output, commit, tag, part_size=MAX_PART):
    if len(tag) > 40 or not re.fullmatch(r"[0-9a-f]{40}", commit) or not re.fullmatch(r"v(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", tag):
        raise ValueError("invalid release identity")
    if not 0 < part_size <= MAX_PART:
        raise ValueError("invalid part size")
    source, output = Path(source).absolute(), Path(output).absolute()
    if ".." in source.parts or ".." in output.parts:
        raise ValueError("ambiguous path")
    for p in (*source.parents, source, *output.parents):
        checked(p)
    if not source.is_dir() or output.is_relative_to(source):
        raise ValueError("choose a separate output directory")
    entries, seen, total = {}, set(), 0
    todo = [source]
    while todo:
        for p in todo.pop().iterdir():
            name = p.relative_to(source).as_posix()
            key = unicodedata.normalize("NFC", name).casefold()
            if (len(seen) >= MAX_FILES or len(name) > 240 or name.count("/") >= 32 or len(p.name.encode("utf-16-le")) > 510 or
                    re.search(r'[<>:"\\|?*\x00-\x1f]', p.name) or p.name.endswith((".", " ")) or
                    re.fullmatch(r"(?i)(con|prn|aux|nul|conin\$|conout\$|clock\$|com[0-9¹²³]|lpt[0-9¹²³])", p.name.split(".")[0].rstrip(" ")) or key in seen):
                raise ValueError(f"invalid or duplicate entry: {name}")
            seen.add(key)
            s = checked(p)
            if stat.S_ISDIR(s.st_mode):
                todo.append(p)
            elif stat.S_ISREG(s.st_mode) and s.st_nlink == 1:
                entries[name] = s.st_size
                total += s.st_size
                if total > MAX_BYTES:
                    raise ValueError("distribution too large")
            else:
                raise ValueError(f"not a standalone regular file: {name}")
    if not entries.get(EXE) or not entries.get(DLL):
        raise ValueError("expected frozen CUDA application and torch_cuda.dll")
    output.mkdir()  # exclusive; never overwrite an earlier run
    try:
        archive = output / "staging.zip"
        exe_hash = hashlib.sha256()
        with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as z:
            for name, size in sorted(entries.items()):
                with (source / name).open("rb") as f, z.open(name, "w", force_zip64=True) as dest:
                    count = 0
                    while chunk := f.read(BLOCK):
                        count += len(chunk)
                        if count > size:
                            raise ValueError("source changed during packing")
                        if name == EXE:
                            exe_hash.update(chunk)
                        dest.write(chunk)
                    if count != size:
                        raise ValueError("source changed during packing")
        parts = []
        with archive.open("rb") as f:
            remaining = archive.stat().st_size
            if remaining > MAX_BYTES or remaining > part_size * MAX_PARTS:
                raise ValueError("compressed archive or part count exceeds limit")
            while remaining:
                name = f"{RUNTIME_ID}.zip.{len(parts)+1:03d}"
                size = min(remaining, part_size)
                digest = hashlib.sha256()
                with (output / name).open("xb") as dest:
                    left = size
                    while left:
                        chunk = f.read(min(left, BLOCK))
                        if not chunk:
                            raise OSError("short archive read")
                        dest.write(chunk)
                        digest.update(chunk)
                        left -= len(chunk)
                parts.append(dict(name=name, size=size, sha256=digest.hexdigest()))
                remaining -= size
        archive.unlink()
        manifest = dict(format="zip64-split-v1", runtime_id=RUNTIME_ID, tag=tag, commit=commit,
                        unpacked_bytes=total, exe_sha256=exe_hash.hexdigest(), parts=parts)
        (output / "gpu-runtime.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        return manifest
    except BaseException:
        shutil.rmtree(output)
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("source", "output", "commit", "tag"):
        parser.add_argument("--" + field, required=True)
    pack(**vars(parser.parse_args()))
