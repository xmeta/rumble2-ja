"""Native, opt-in launcher for a packaged, separate Windows GPU build."""
from __future__ import annotations

import ctypes
import json
import os
import re
import secrets
import stat
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from gpu_distribution import clear_gpu_downloads, install_gpu_runtime, load_bundled_manifest

TITLE = "Rumble Japanese — GPU版"
_VERIFY = """
$ErrorActionPreference='Stop'
$s=Get-AuthenticodeSignature -LiteralPath $env:RUMBLE_GPU_EXE
if($s.Status -ne 'Valid' -or $s.SignerCertificate.Thumbprint -ne $env:RUMBLE_GPU_CERT) { throw 'Untrusted GPU executable signature' }
Set-Content -LiteralPath $env:RUMBLE_GPU_EXE -Stream Zone.Identifier -Value "[ZoneTransfer]`r`nZoneId=3"
"""
_PROBE = """
$ErrorActionPreference='Stop'
$p=Start-Process -FilePath $env:RUMBLE_GPU_EXE -WorkingDirectory (Split-Path -Parent $env:RUMBLE_GPU_EXE) -ArgumentList @('--verify-gpu-runtime',('"' + $env:RUMBLE_GPU_REPORT + '"')) -PassThru
if(-not $p -or -not $p.WaitForExit(45000)) {
    if($p){try{$p.Kill(); if(-not $p.WaitForExit(3000)){throw 'GPU probe did not exit'}}catch{Write-Warning 'GPU probe cleanup unconfirmed'}}
    throw 'GPU probe timed out'
}
if($p.ExitCode -ne 0){ throw 'GPU probe failed' }
"""
_LAUNCH = """
$ErrorActionPreference='Stop'
$p=Start-Process -FilePath $env:RUMBLE_GPU_EXE -WorkingDirectory (Split-Path -Parent $env:RUMBLE_GPU_EXE) -PassThru
if(-not $p -or $p.HasExited) { throw 'GPU application did not start' }
Write-Output "RUMBLE_GPU_PROCESS=$($p.Id):$($p.StartTime.ToFileTimeUtc())"
"""

_ACTIVE = """
$ErrorActionPreference='Stop'
$parts=$env:RUMBLE_GPU_PROCESS.Split(':')
try { $p=[System.Diagnostics.Process]::GetProcessById([int]$parts[0]) }
catch [System.ArgumentException] { Write-Output 'RUMBLE_GPU_EXITED'; exit 0 }
if($p.HasExited){ Write-Output 'RUMBLE_GPU_EXITED'; exit 0 }
if($p.StartTime.ToFileTimeUtc() -eq [long]$parts[1]) { Write-Output 'RUMBLE_GPU_ACTIVE' }
else { Write-Output 'RUMBLE_GPU_UNKNOWN' }
"""

def _windows_message(message, *, confirm=False):
    return ctypes.windll.user32.MessageBoxW(None, message, TITLE, 0x124 if confirm else 0x40)


def _powershell(script, exe, certificate, report=None, timeout=20, process_token=None, ready_nonce=None):
    # Never change execution policy or bypass the normal Windows shell.
    env = os.environ.copy()
    for key in ("RUMBLE_APP_HOME", "RUMBLE_FFMPEG", "RUMBLE_BUILD_ROOT", "RUMBLE_GPU_REPORT", "RUMBLE_GPU_PROCESS", "RUMBLE_GPU_READY_NONCE"):
        env.pop(key, None)
    env.update(RUMBLE_GPU_EXE=str(exe), RUMBLE_GPU_CERT=certificate,
               RUMBLE_DEVICE="cuda", PYINSTALLER_RESET_ENVIRONMENT="1")
    if ready_nonce is not None:
        env["RUMBLE_GPU_READY_NONCE"] = ready_nonce
    if process_token is not None:
        env["RUMBLE_GPU_PROCESS"] = process_token
    if report is not None:
        env["RUMBLE_GPU_REPORT"] = str(report)
        env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    source_home = Path(sys.executable).resolve().parent
    env["PATH"] = os.pathsep.join(
        entry for entry in env.get("PATH", "").split(os.pathsep)
        if entry and not Path(entry.strip('"')).resolve().is_relative_to(source_home)
    )
    exe_path = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run(
        [str(exe_path), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script],
        cwd=exe.parent, env=env, text=True, errors="replace", capture_output=True,
        timeout=timeout, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode:
        raise RuntimeError("署名検証またはWindowsの起動確認に失敗しました。")
    return result.stdout


def probe_gpu(exe, certificate):
    report = exe.parent / "gpu-probe.json"
    try:
        _powershell(_VERIFY, exe, certificate)
        _powershell(_PROBE, exe, certificate, report, timeout=60)
        if report.stat().st_size > 4096:
            return False
        result = json.loads(report.read_text(encoding="utf-8"))
        return result.get("ok") is True and result.get("cuda") is True and result.get("frozen") is True
    finally:
        report.unlink(missing_ok=True)


def bundled_gpu_config(resource_root):
    config_dir = resource_root / "gpu_distribution"
    path = config_dir / "gpu-runtime.json"
    try:
        # Only an optional module frozen in the CPU executable can provide
        # trust inputs. Mutable one-dir data contains the manifest, not pins.
        from _rumble_gpu_release_pin import COMMIT, MANIFEST_SHA256, SIGNER_THUMBPRINT
    except ModuleNotFoundError as exc:
        if exc.name != "_rumble_gpu_release_pin":
            raise
        return None
    if not re.fullmatch(r"[0-9a-fA-F]{40}", SIGNER_THUMBPRINT):
        raise ValueError("Invalid CUDA publisher certificate identity")
    return load_bundled_manifest(path, COMMIT, expected_sha256=MANIFEST_SHA256), SIGNER_THUMBPRINT



def _ready_path(home, nonce):
    if not isinstance(nonce, str) or not re.fullmatch(r"[0-9a-f]{64}", nonce):
        raise ValueError("Invalid GPU launch identity")
    if not re.fullmatch(r"run-[0-9a-f]{16}", home.name):
        raise ValueError("Not a private GPU run directory")
    return home / f".gpu-ready-{nonce}.json"


def _loaded_local_app(window, url):
    expected = urlsplit(url)
    actual = urlsplit(window.get_current_url() or "")
    return (
        expected.scheme == actual.scheme == "http"
        and expected.hostname == actual.hostname == "127.0.0.1"
        and expected.port is not None and expected.netloc == actual.netloc
        and actual.path in ("", "/") and not actual.query and not actual.fragment
        and window.evaluate_js(
            "document.readyState === 'complete' && !!document.getElementById('asrModel')"
        ) is True
    )


def attach_gpu_ready_signal(window, url, home, server_ready, nonce):
    """Emit one launch-local receipt only after the GPU window loads localhost."""
    if not nonce:
        return
    receipt = _ready_path(home, nonce)
    once = threading.Lock()

    def on_load():
        with once:
            if os.path.lexists(receipt):
                return
            try:
                if not server_ready() or not _loaded_local_app(window, url):
                    return
                data = json.dumps({"nonce": nonce, "pid": os.getpid(), "ready": True})
                with receipt.open("x", encoding="utf-8") as stream:
                    stream.write(data)
            except Exception:
                # Readiness is an optional signal, never a new startup gate
                # inside the GPU process. The CPU reports unconfirmed.
                return

    window.events.loaded += on_load


def wait_for_gpu_window(exe, nonce, pid, cancelled, *, timeout=30):
    receipt = _ready_path(exe.parent, nonce)
    expected = {"nonce": nonce, "pid": pid, "ready": True}
    limit = time.monotonic() + timeout
    while not cancelled() and time.monotonic() < limit:
        try:
            info = receipt.lstat()
            if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                return False
            with receipt.open("rb") as stream:
                raw = stream.read(513)
        except FileNotFoundError:
            time.sleep(0.10)
            continue
        except OSError:
            return False
        if len(raw) > 512:
            return False
        try:
            value = json.loads(raw)
        except (ValueError, UnicodeError):
            # The child may have just created the small file, but not yet
            # closed it. Never count malformed or empty output as ready.
            time.sleep(0.10)
            continue
        if (not isinstance(value, dict) or type(value.get("pid")) is not int
                or value.get("ready") is not True or value != expected):
            return False
        receipt.unlink(missing_ok=True)
        return True
    return False


class GpuDesktop:
    def __init__(self, config, cache_root, busy, *, notify=_windows_message):
        self.manifest, self.certificate = config
        self.cache_root = cache_root
        self.busy = busy
        self.notify = notify
        self.running = threading.Lock()
        self.cancelled = threading.Event()
        self.launched = False
        self.child = None
        self.launch_unknown = False
        self.status = "まだ取得していません。CPU版はそのまま使えます。"

    def request_start(self):
        threading.Thread(target=self.start, name="rumble-gpu", daemon=True).start()

    def start(self):
        if not self.running.acquire(blocking=False):
            self.notify("CUDA版を準備中です。メニューの「準備状況」で確認できます。")
            return
        try:
            self.cancelled.clear()
            if self.child is not None:
                exe, token = self.child
                try:
                    state = _powershell(_ACTIVE, exe, self.certificate, timeout=10, process_token=token).strip()
                    if state == "RUMBLE_GPU_ACTIVE":
                        self.notify("CUDA版はすでに実行中です。")
                        return
                    if state != "RUMBLE_GPU_EXITED":
                        raise RuntimeError("Unknown GPU process state")
                except (OSError, RuntimeError, subprocess.TimeoutExpired):
                    self.notify("CUDA版の終了を確認できません。CPU版はそのまま使えます。")
                    return
                self.child = None
                self.launched = False
                self.launch_unknown = False
            if self.launch_unknown:
                self.notify("前回の起動結果が不明です。CUDA版が開いていないか確認してください。")
                return
            if self.busy():
                self.notify("録音・文字起こしが終わってからCUDA版を起動してください。")
                return
            size = self.manifest.download_bytes / (1024**3)
            peak = (self.manifest.download_bytes * 2 + self.manifest.unpacked_bytes + 256 * 1024**2) / (1024**3)
            if self.notify(f"CUDA版を取得して別ウィンドウで起動します。\n最大通信量: {size:.2f} GiB\n"
                           f"必要空き容量の目安: {peak:.2f} GiB\n\nCPU版は変更しません。続けますか？", confirm=True) != 6:
                return
            if not self.cancelled.is_set():
                self._prepare()
        finally:
            self.running.release()

    def _prepare(self):
        try:
            self.cache_root.parent.mkdir(parents=True, exist_ok=True)
            parent = self.cache_root.parent
            check = parent.lstat()
            if parent.is_symlink() or getattr(check, "st_file_attributes", 0) & 0x400:
                raise ValueError("CUDAキャッシュの親フォルダが通常のフォルダではありません。")
            application = Path(sys.executable).resolve().parent
            if self.cache_root.resolve().is_relative_to(application):
                raise ValueError("CUDAキャッシュはCPU版の外に指定してください。")
            exe = install_gpu_runtime(self.manifest, self.cache_root, lambda p: probe_gpu(p, self.certificate),
                                      progress=self._progress, cancelled=self.cancelled.is_set,
                                      transfer_progress=self._transfer_progress)
            if self.cancelled.is_set() or self.busy():
                self.status = "起動せず停止しました。CPU版はそのまま使えます。"
                shutil.rmtree(exe.parent, ignore_errors=True)
            else:
                self.launch_unknown = True
                nonce = secrets.token_hex(32)
                output = _powershell(_LAUNCH, exe, self.certificate, ready_nonce=nonce)
                receipt = re.search(r"(?m)^RUMBLE_GPU_PROCESS=([0-9]+:[0-9]+)\r?$", output)
                if receipt is None:
                    raise RuntimeError("WindowsからCUDA版の起動結果を確認できませんでした。")
                self.child = (exe, receipt[1])
                self.status = "CUDA版の画面が表示できるか確認しています。"
                if wait_for_gpu_window(exe, nonce, int(receipt[1].split(":")[0]), self.cancelled.is_set):
                    self.launch_unknown = False
                    self.launched = True
                    self.status = "別ウィンドウでCUDA版の画面を確認しました。CPU版も利用できます。"
                else:
                    self.status = "CUDA版の画面表示を確認できませんでした。CPU版を使い続けられます。"
        except InterruptedError:
            self.status = "CUDA版の準備を中止しました。CPU版はそのまま使えます。"
        except Exception as exc:
            self.status = f"CUDA版を起動できませんでした。CPU版で続けられます。\n{exc}"
        self.notify(self.status)

    def _progress(self, phase):
        if phase.startswith("download "):
            self.status = "分割ファイルを取得中 " + phase.removeprefix("download ")
            return
        self.status = {
            "checking": "取得済みファイルを確認中", "assembling": "検証したファイルを結合中",
            "extracting": "CPUとは別の場所に展開中", "probe": "署名とCUDA動作を確認中",
        }[phase]

    def _transfer_progress(self, verified, unverified, total):
        mib = 1024**2
        self.status = (f"CUDAパックの取得中: {verified / mib:.1f} / {total / mib:.1f} MiB 検証済み"
                       f"\n現在のパート: {unverified / mib:.1f} MiB 受信済み・未検証")

    def request_clear_downloads(self):
        threading.Thread(target=self.clear_downloads, name="rumble-gpu-cleanup", daemon=True).start()

    def clear_downloads(self):
        if not self.running.acquire(blocking=False):
            self.notify("CUDA版の準備が終わってからキャッシュを削除してください。")
            return
        try:
            if self.notify("この版のCUDAダウンロード済み・途中の分割ファイルだけを削除します。\n"
                           "次回は取り直します。実行中のCUDA版、CPU版、モデル・設定は消しません。\n"
                           "削除しますか？", confirm=True) != 6:
                return
            try:
                count = clear_gpu_downloads(self.manifest, self.cache_root)
                self.notify(f"この版のCUDAダウンロードキャッシュ: {count}件削除しました。")
            except (OSError, ValueError, RuntimeError):
                self.notify("CUDAダウンロードキャッシュの削除を完了できませんでした。")
        finally:
            self.running.release()

    def show_status(self):
        self.notify(self.status)

    def cancel(self):
        if self.running.locked():
            self.cancelled.set()


def verify_gpu_runtime(report_path, *, gui_check=None):
    """Verify the frozen CUDA executable without loading or downloading a model."""
    result = {"ok": False, "cuda": False, "frozen": bool(getattr(sys, "frozen", False))}
    try:
        if not result["frozen"]:
            raise RuntimeError("This check requires a frozen GPU build")
        import torch

        if not torch.cuda.is_available():
            raise RuntimeError("CUDA not available")
        value = (torch.ones(8, device="cuda") * 2).sum()
        torch.cuda.synchronize()
        if value.item() != 16:
            raise RuntimeError("CUDA smoke result mismatch")
        if gui_check is not None:
            gui_check()
        result.update(ok=True, cuda=True)
    except Exception as exc:
        result["error"] = str(exc)
    report_path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return 0 if result["ok"] else 1
