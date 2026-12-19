"""Build tiny one-dir viewers with the real GPU pin/load wiring, no Torch/GPU.

Run from the repository with PyInstaller installed:
    python tests/integration/gpu_pin_frozen_smoke.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "packaging"), str(ROOT / "src")]
from gpu_build_inputs import PIN_MODULE, RESOURCE_DIR, stage_gpu_build_inputs
from gpu_runtime import RUNTIME_ID

COMMIT = "a" * 40
SIGNER = "B" * 40
ENTRY = """
import sys
from pathlib import Path
from gpu_desktop import bundled_gpu_config
try:
    config = bundled_gpu_config(Path(sys._MEIPASS))
except ValueError:
    print('rejected')
    raise SystemExit(2)
if config is None:
    print('CPU only')
else:
    manifest, signer = config
    print(f'pin-ok:{manifest.commit}:{signer}')
"""


def checked(args, cwd, *, expected=0):
    proc = subprocess.run(args, cwd=cwd, text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, timeout=180, check=False)
    if proc.returncode != expected:
        raise RuntimeError(f"Expected exit {expected}; got {proc.returncode}:\n{proc.stdout}")
    return proc.stdout


def freeze(root, inputs):
    root.mkdir()
    entry = root / "smoke.py"
    entry.write_text(ENTRY, encoding="utf-8")
    spec = root / "gpu_pin_smoke.spec"
    spec.write_text(f"""
a = Analysis([{str(entry)!r}], pathex={(inputs['pathex'] + [str(ROOT / 'src')])!r},
             binaries=[], datas={inputs['datas']!r}, hiddenimports={inputs['hiddenimports']!r},
             hookspath=[], runtime_hooks=[], excludes=[], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='gpu_pin_smoke', console=True, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name='gpu_pin_smoke', upx=False)
""", encoding="utf-8")
    checked([sys.executable, "-m", "PyInstaller", "--noconfirm", "--log-level", "WARN", str(spec)], root)
    directory = root / "dist" / "gpu_pin_smoke"
    executable = directory / ("gpu_pin_smoke.exe" if os.name == "nt" else "gpu_pin_smoke")
    listing = checked([sys.executable, "-m", "PyInstaller.utils.cliutils.archive_viewer",
                       "-l", "-r", str(executable)], root)
    if any(directory.rglob(PIN_MODULE + ".py")) or any(directory.rglob(PIN_MODULE + ".pyc")):
        raise RuntimeError("Generated pin unexpectedly left as a loose file")
    return executable, directory / "_internal" / RESOURCE_DIR / "gpu-runtime.json", listing


def must_contain(output, expected):
    if expected not in output.splitlines():
        raise RuntimeError(f"Expected {expected!r}, got {output!r}")


def main():
    with tempfile.TemporaryDirectory(prefix="rumble-frozen-pin-") as scratch:
        root = Path(scratch)
        manifest = root / "fixture-manifest.json"
        manifest.write_text(json.dumps({
            "format": "zip64-split-v1", "runtime_id": RUNTIME_ID, "commit": COMMIT,
            "tag": "v0.1.7", "unpacked_bytes": 17, "exe_sha256": "a" * 64,
            "parts": [{"name": RUNTIME_ID + ".zip.001", "size": 10, "sha256": "b" * 64}],
        }), encoding="utf-8")
        staging = root / "pin-input"
        staging.mkdir()
        inputs = stage_gpu_build_inputs(manifest, staging, COMMIT, SIGNER)
        pinned, data, listing = freeze(root / "pinned", inputs)
        if PIN_MODULE not in listing:
            raise RuntimeError("Generated pin missing from embedded archive")
        # Eliminate both loose build inputs before invoking the frozen reader.
        for item in staging.iterdir():
            item.unlink()
        staging.rmdir()
        cwd = root / "outside"
        cwd.mkdir()
        must_contain(checked([str(pinned)], cwd), f"pin-ok:{COMMIT}:{SIGNER}")
        original = data.read_bytes()
        data.write_bytes(original + b" ")
        must_contain(checked([str(pinned)], cwd, expected=2), "rejected")

        opt_out, opt_out_data, listing = freeze(root / "opt-out", {
            "pathex": [], "hiddenimports": [], "datas": [],
        })
        if PIN_MODULE in listing:
            raise RuntimeError("An opt-out build unexpectedly embeds a GPU pin")
        must_contain(checked([str(opt_out)], cwd), "CPU only")
        opt_out_data.parent.mkdir(parents=True)
        opt_out_data.write_bytes(original)
        must_contain(checked([str(opt_out)], cwd), "CPU only")
    print("PyInstaller one-dir pin smoke: embedded pin, exact bytes, and opt-out verified")


if __name__ == "__main__":
    main()
