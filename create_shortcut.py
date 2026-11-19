"""Create a Windows desktop shortcut for the native EXE."""
from pathlib import Path
import os
import win32com.client

home = Path(r"D:\Codex\rumble2-ja-windows\dist\RumbleJapanese")
exe = home / "RumbleJapanese.exe"
assert exe.exists(), f"EXE missing: {exe}"
desktop = Path(os.environ["USERPROFILE"]) / "Desktop"
desktop.mkdir(exist_ok=True)
shortcut_path = desktop / "Rumble 日本語文字起こし (Windows).lnk"
shortcut = win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(shortcut_path))
shortcut.TargetPath = str(exe)
shortcut.WorkingDirectory = str(home)
shortcut.Description = "Rumble-2-Flash Windows native Japanese offline speech-to-text"
shortcut.IconLocation = str(exe) + ",0"
shortcut.Save()
print(shortcut_path)
