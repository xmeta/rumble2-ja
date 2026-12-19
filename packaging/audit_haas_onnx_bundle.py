"""Inspect a one-dir candidate, including the embedded PyInstaller module table."""
from __future__ import annotations

import argparse
from hashlib import sha256
from pathlib import Path
import re
from runpy import run_path
import stat

MODULES = frozenset({"torch", "torchaudio", "torchvision", "transformers", "silero_vad", "sherpa_onnx", "inworld"})
NATIVE = re.compile(r"(?:lib)?(?:torch|c10|fbgemm|caffe2)[a-z0-9_-]*\.(?:dll|pyd|so)(?:\.[0-9]+)*$", re.I)


def is_windows_system_ucrt(name: str) -> bool:
    leaf = name.replace("\\", "/").rsplit("/", 1)[-1].casefold()
    return leaf == "ucrtbase.dll" or (
        leaf.startswith("api-ms-win-crt-") and leaf.endswith(".dll")
    )


def forbidden(name: str, *, module=False) -> bool:
    if module:
        return name.split(".", 1)[0].casefold() in MODULES
    parts = name.replace("\\", "/").casefold().split("/")
    return (is_windows_system_ucrt(name)
            or any(part in MODULES or part.startswith(("torch-", "torchaudio-", "transformers-"))
                   for part in parts)
            or bool(NATIVE.fullmatch(parts[-1])))


def check_proxy_notice(bundle: Path) -> None:
    relative = ("_internal", "licenses", "proxy_tools-0.1.0-LICENSE.txt")
    path = bundle
    for part in (None, *relative):
        if part is not None:
            path = path / part
        try:
            info = path.lstat()
        except OSError as exc:
            raise ValueError("ProxyTools BSD notice missing or changed") from exc
        reparse = getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        if reparse or stat.S_ISLNK(info.st_mode):
            raise ValueError("Linked ProxyTools BSD notice")
        expected = stat.S_ISREG if part == relative[-1] else stat.S_ISDIR
        if not expected(info.st_mode):
            raise ValueError("ProxyTools BSD notice missing or changed")
    with path.open("rb") as handle:
        data = handle.read(4097)
    if (len(data) > 4096 or sha256(data).hexdigest()
            != "a428fb8a2e762af3eb0a6edbbb88e9b42ccfee80fd9b423958bcacf9b9abbfe4"):
        raise ValueError("ProxyTools BSD notice missing or changed")


def check_runtime_notices(bundle: Path, *, installer: bool) -> None:
    helper = run_path(str(Path(__file__).with_name("haas_lite_notices.py")))
    helper["verify_installed_notices"](bundle, installer=installer)


def check_ffmpeg_provenance(bundle: Path) -> None:
    helper = run_path(str(Path(__file__).with_name("haas_lite_ffmpeg.py")))
    helper["audit_bundled_ffmpeg"](bundle)


def audit(bundle: Path, *, with_velopack: bool = False) -> tuple[int, int]:
    from PyInstaller.archive.readers import CArchiveReader

    check_proxy_notice(bundle)
    check_runtime_notices(bundle, installer=with_velopack)
    app = bundle / "RumbleJapanese-HaasOnnx.exe"
    if not app.is_file():
        raise ValueError("Candidate executable not found")
    files = [path for path in bundle.rglob("*") if path.is_file()]
    names = {path.name.casefold() for path in files}
    check_ffmpeg_provenance(bundle)
    if not any(name.startswith("onnxruntime_pybind11_state") and name.endswith(".pyd") for name in names):
        raise ValueError("Candidate is missing the Windows ONNX Runtime extension")
    bad = [path.relative_to(bundle).as_posix() for path in files if forbidden(path.relative_to(bundle).as_posix())]
    archive = CArchiveReader(str(app))
    bad += [name for name in archive.toc if forbidden(name)]
    archives = [name for name, item in archive.toc.items() if item[-1] == "z"]
    if not archives:
        raise ValueError("Expected a PyInstaller PYZ archive")
    modules = {name for item in archives for name in archive.open_embedded_archive(item).toc}
    bad += sorted(name for name in modules if forbidden(name, module=True))
    if with_velopack != ("velopack" in modules):
        raise ValueError("Candidate Velopack runtime does not match the selected package type")
    if bad:
        raise ValueError("Unexpected bundled runtime entries: " + ", ".join(bad[:20]))
    for module in ("app", "haas_onnx_probe", "onnxruntime", "ondevice.onnx.run"):
        if module not in modules:
            raise ValueError("Candidate is missing bundled module: " + module)
    return len(files), len(modules)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--velopack", action="store_true", help="Expect the dedicated installer SDK")
    args = parser.parse_args()
    files, modules = audit(args.bundle, with_velopack=args.velopack)
    print(f"Inspected {files} files and {modules} embedded modules; no excluded heavy runtime entries")
