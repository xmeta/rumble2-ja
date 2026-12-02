"""Prepare the official Desert Ant Labs Clear web SDK for local Windows packaging.

Explicit --accept-license is required when fetching SDK and model. This does
NOT disable the SDK's mandatory monthly license check at runtime. For actual
air-gapped use acquire a signed offline license from Desert Ant Labs.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SDK = ROOT / "clear_runtime"
ASSETS = ROOT / "static" / "clear-assets"
MODEL_SHA256 = "fe2438e4e1137455298321ca952c5d3a4d7dde27eca6b8a495789723212fc79f"
WASM_SHA256 = "8c709e7c0a6655eaff330e39fff7242338f6a0c796a157c1300f154bed66e678"


def check_sha(path: Path, expected: str):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(2 * 1024 * 1024), b""):
            h.update(chunk)
    if h.hexdigest() != expected:
        raise RuntimeError(f"モデルのSHA-256が一致しません: {path.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--accept-license", action="store_true",
        help="Desert Ant Labs Source-Available Licenseに同意し、SDKとモデルを取得する")
    args = parser.parse_args()
    if not args.accept_license:
        parser.error("https://license.desertant.com/ を確認した後、--accept-license を指定してください")
    print("Clear: ライセンス確認通信を無効化しません。完全オフラインには別途署名済みライセンスが必要です。")
    npm = shutil.which("npm.cmd") if os.name == "nt" else shutil.which("npm")
    if not npm:
        raise RuntimeError("npmが見つかりません（Node.jsが必要です）")
    subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=SDK, check=True)
    ASSETS.mkdir(parents=True, exist_ok=True)
    # The bundle uses hashed code chunks. Remove older generated chunks
    # without touching model files, their licenses or LiteRT binaries.
    for obsolete in ASSETS.glob("clear-chunk-*.js"):
        obsolete.unlink()
    esbuild = SDK / "node_modules" / ".bin" / ("esbuild.cmd" if os.name == "nt" else "esbuild")
    subprocess.run([str(esbuild), "clear-web-entry.mjs",
        "--bundle", "--splitting", "--format=esm", "--platform=browser",
        "--target=es2022", "--outdir=" + str(ASSETS), "--entry-names=clear-web",
        "--chunk-names=clear-chunk-[hash]"], cwd=SDK, check=True)
    package = SDK / "node_modules" / "@desert-ant-labs" / "clear"
    core = SDK / "node_modules" / "@desert-ant-labs" / "core"
    litert = SDK / "node_modules" / "@litertjs" / "core" / "wasm"
    shutil.copyfile(package / "dist" / "ClearWeb.wasm", ASSETS / "ClearWeb.wasm")
    check_sha(ASSETS / "ClearWeb.wasm", WASM_SHA256)
    shutil.copyfile(package / "LICENSE.md", ASSETS / "CLEAR_SDK_LICENSE.md")
    shutil.copyfile(core / "LICENSE.md", ASSETS / "CLEAR_CORE_LICENSE.md")
    (ASSETS / "litert").mkdir(exist_ok=True)
    for resource in litert.glob("litert_wasm*"):
        shutil.copyfile(resource, ASSETS / "litert" / resource.name)
    from huggingface_hub import hf_hub_download
    for name in ("clear-studio.tflite", "THIRD_PARTY_NOTICES.md"):
        hf_hub_download("desert-ant-labs/clear", name, revision="v0.3.0", local_dir=str(ASSETS))
    check_sha(ASSETS / "clear-studio.tflite", MODEL_SHA256)
    print("CLEAR_ASSETS_READY", ASSETS)


if __name__ == "__main__":
    main()
