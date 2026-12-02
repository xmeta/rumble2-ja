"""Set the Windows desktop shortcut to either verified native EXE variant.

Defaults to the optional Voice Isolator bundle. Restore the full bundle with --variant full.
No deletions or directory replacement; suitable for locked Windows folders.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

import win32com.client

ROOT = Path(__file__).resolve().parent.parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--variant", choices=("haas", "isolator", "quality", "rolling", "optimized", "full"), default="isolator")
args = parser.parse_args()

folder = {"haas":"dist_haas", "isolator":"dist_isolator", "quality":"dist_quality", "rolling":"dist_rolling", "optimized":"dist_lean", "full":"dist"}[args.variant]
home = ROOT / folder / "RumbleJapanese"
exe = home / "RumbleJapanese.exe"
if not exe.is_file():
    parser.error(f"EXE missing: {exe}")

desktop = Path(os.environ["USERPROFILE"]) / "Desktop"
desktop.mkdir(exist_ok=True)
shortcut_path = desktop / "Rumble 日本語文字起こし (Windows).lnk"
shortcut = win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(shortcut_path))
shortcut.TargetPath = str(exe)
shortcut.WorkingDirectory = str(home)
shortcut.Description = (
    f"Rumble Japanese offline speech-to-text ({args.variant})"
)
shortcut.IconLocation = str(exe) + ",0"
shortcut.Save()
check = win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(shortcut_path))
assert Path(check.TargetPath).resolve() == exe.resolve(), (check.TargetPath, exe)
print(f"SHORTCUT_OK {args.variant}: {shortcut_path} -> {exe}")
