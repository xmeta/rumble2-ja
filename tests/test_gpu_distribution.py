"""Offline integration of the packager, optional installer and desktop controller."""
import hashlib
import importlib.util
import io
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import gpu_desktop
import gpu_distribution as gpu

COMMIT = "a" * 40
CERT = "F" * 40
EXE = b"synthetic Windows executable, never executed"
DLL = b"synthetic DLL, never loaded"


class Response(io.BytesIO):
    def __init__(self, data, status=200, headers=None):
        super().__init__(data)
        self.status = status
        self.headers = {} if headers is None else headers


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    src = tmp_path / "frozen-gpu"
    src.mkdir()
    (src / gpu.EXE).write_bytes(EXE)
    dll = src / gpu.DLL
    dll.parent.mkdir(parents=True)
    dll.write_bytes(DLL)
    spec = importlib.util.spec_from_file_location("test_cuda_packager", ROOT / "packaging" / "pack_gpu_distribution.py")
    packer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(packer)
    output = tmp_path / "release"
    packer.pack(src, output, COMMIT, "v0.1.7", part_size=64)
    manifest_file = output / "gpu-runtime.json"
    manifest = gpu.load_bundled_manifest(manifest_file, COMMIT)
    calls = []

    def download(url, offset=0):
        assert url.startswith(f"{gpu.REPO}/v0.1.7/")
        calls.append(url)
        assert offset == 0
        return Response((output / url.rsplit("/", 1)[1]).read_bytes())

    monkeypatch.setattr(gpu, "_download", download)
    monkeypatch.setattr(gpu.shutil, "disk_usage", lambda _: type("Disk", (), {"free": 10**12})())
    return manifest, tmp_path / "cache", calls, manifest_file


def test_installs_new_tree_each_time_but_reuses_verified_parts(bundle):
    manifest, cache, calls, _ = bundle
    checked = []

    def probe(path):
        assert path.read_bytes() == EXE
        assert (path.parent / gpu.DLL).read_bytes() == DLL
        checked.append(path)
        return True

    one = gpu.install_gpu_runtime(manifest, cache, probe)
    first_calls = list(calls)
    two = gpu.install_gpu_runtime(manifest, cache, probe)
    assert one != two
    assert len(first_calls) == len(manifest.parts) and calls == first_calls
    assert len(checked) == 2 and all(p not in (one, two) for p in checked)


def test_failed_probe_never_publishes(bundle):
    manifest, cache, calls, _ = bundle
    with pytest.raises(RuntimeError, match="GPU probe failed"):
        gpu.install_gpu_runtime(manifest, cache, lambda _: False)
    assert not list(cache.rglob("run-*"))
    assert not list(cache.rglob("stage-*"))
    assert len(calls) == len(manifest.parts)
    assert gpu.install_gpu_runtime(manifest, cache, lambda _: True).is_file()
    assert len(calls) == len(manifest.parts)


def test_manifest_from_another_commit_does_not_fetch(bundle):
    _, _, calls, resource = bundle
    with pytest.raises(ValueError, match="CPU build"):
        gpu.load_bundled_manifest(resource, "b" * 40)
    assert not calls


def test_expanded_budget_mismatch_does_not_probe(bundle):
    _, cache, _, resource = bundle
    spec = json.loads(resource.read_text(encoding="utf-8"))
    spec["unpacked_bytes"] -= 1
    resource.write_text(json.dumps(spec), encoding="utf-8")
    bad = gpu.load_bundled_manifest(resource, COMMIT)
    with pytest.raises(ValueError, match="declared limits"):
        gpu.install_gpu_runtime(bad, cache, lambda _: pytest.fail("unexpected probe"))
    assert not list(cache.rglob("run-*"))


def test_low_disk_and_cancellation_do_not_fetch(bundle, monkeypatch):
    manifest, cache, calls, _ = bundle
    monkeypatch.setattr(gpu.shutil, "disk_usage", lambda _: type("Disk", (), {"free": 0})())
    with pytest.raises(OSError, match="free disk"):
        gpu.install_gpu_runtime(manifest, cache, lambda _: pytest.fail("unexpected probe"))
    with pytest.raises(InterruptedError):
        gpu.install_gpu_runtime(manifest, cache, lambda _: pytest.fail("unexpected probe"), cancelled=lambda: True)
    assert not calls


def test_native_opt_in_and_cpu_fallback(bundle, monkeypatch):
    manifest, cache, _, _ = bundle
    seen = []
    def notify(message, *, confirm=False):
        seen.append(message)
        return 7
    monkeypatch.setattr(gpu_desktop, "install_gpu_runtime", lambda *a, **kw: pytest.fail("no consent"))
    desktop = gpu_desktop.GpuDesktop((manifest, CERT), cache, lambda: False, notify=notify)
    desktop.start()
    assert not cache.exists() and not desktop.launched

    def failed(*args, **kwargs):
        raise ValueError("integrity failure")
    monkeypatch.setattr(gpu_desktop, "install_gpu_runtime", failed)
    monkeypatch.setattr(gpu_desktop, "_powershell", lambda *a, **kw: pytest.fail("must not launch"))
    desktop.notify = lambda text, confirm=False: (seen.append(text), 6)[-1]
    desktop.start()
    assert "CPU版で続けられます" in seen[-1] and not desktop.launched


def test_no_runtime_manifest_by_default(tmp_path):
    assert gpu_desktop.bundled_gpu_config(tmp_path) is None


def test_bundled_pin_rejects_modified_manifest(bundle, tmp_path, monkeypatch):
    from types import SimpleNamespace

    _, _, _, source = bundle
    resource = tmp_path / "resources" / "gpu_distribution"
    resource.mkdir(parents=True)
    manifest = resource / "gpu-runtime.json"
    data = source.read_bytes()
    manifest.write_bytes(data)
    monkeypatch.setitem(sys.modules, "_rumble_gpu_release_pin", SimpleNamespace(
        COMMIT=COMMIT, MANIFEST_SHA256=hashlib.sha256(data).hexdigest(),
        SIGNER_THUMBPRINT=CERT,
    ))
    assert gpu_desktop.bundled_gpu_config(resource.parent)[1] == CERT
    manifest.write_bytes(data + b"\n")
    with pytest.raises(ValueError, match="release build pin"):
        gpu_desktop.bundled_gpu_config(resource.parent)


def test_native_launch_keeps_cpu_and_avoids_duplicate_gpu_window(bundle, tmp_path, monkeypatch):
    manifest, cache, _, _ = bundle
    staged = tmp_path / ("run-" + "a" * 16)
    staged.mkdir()
    exe = staged / gpu.EXE
    exe.write_bytes(EXE)
    operations = []

    def local_install(*args, **kwargs):
        operations.append("install")
        return exe

    def windows_shell(script, binary, cert, **kwargs):
        assert binary == exe and cert == CERT
        if script == gpu_desktop._LAUNCH:
            operations.append("launch")
            nonce = kwargs["ready_nonce"]
            gpu_desktop._ready_path(exe.parent, nonce).write_text(
                json.dumps({"nonce": nonce, "pid": 1234, "ready": True}), encoding="utf-8"
            )
            return "RUMBLE_GPU_PROCESS=1234:4567\n"
        assert script == gpu_desktop._ACTIVE and kwargs["process_token"] == "1234:4567"
        return "RUMBLE_GPU_ACTIVE"

    monkeypatch.setattr(gpu_desktop, "install_gpu_runtime", local_install)
    monkeypatch.setattr(gpu_desktop, "_powershell", windows_shell)
    desktop = gpu_desktop.GpuDesktop((manifest, CERT), cache, lambda: False,
                                     notify=lambda _message, confirm=False: 6 if confirm else 0)
    desktop.start()
    desktop.start()
    assert operations == ["install", "launch"]
    assert desktop.launched and exe.read_bytes() == EXE and not cache.exists()


def test_second_installer_is_rejected_on_same_cache(bundle):
    _, cache, calls, _ = bundle
    cache.mkdir()
    with gpu._exclusive(cache):
        with pytest.raises(RuntimeError, match="Another GPU installation"):
            with gpu._exclusive(cache):
                pytest.fail("second installer must not enter")
    with gpu._exclusive(cache):
        pass
    assert not calls


def test_corrupt_download_does_not_publish_or_call_gpu(bundle, monkeypatch):
    manifest, cache, _, _ = bundle
    monkeypatch.setattr(gpu, "_download", lambda _url, _offset: Response(b"x" * manifest.parts[0].size))
    with pytest.raises(ValueError, match="integrity"):
        gpu.install_gpu_runtime(manifest, cache, lambda _: pytest.fail("unexpected probe"))
    assert not list(cache.rglob("run-*"))
    assert not list(cache.rglob("download-*"))
    assert not list(cache.rglob("*.zip.*"))


def _transfer_fixture(tmp_path):
    final = tmp_path / "part.zip.001"
    payload = b"test transport bytes only"
    part = gpu.Part(final.name, len(payload), hashlib.sha256(payload).hexdigest())
    return final, final.with_name(final.name + ".partial"), payload, part


def test_interrupted_part_resumes_at_exact_offset(tmp_path, monkeypatch):
    final, partial, payload, part = _transfer_fixture(tmp_path)
    calls = []
    def download(url, offset):
        calls.append(offset)
        if not offset:
            return Response(payload[:8])
        end = len(payload) - 1
        return Response(payload[offset:], 206, {
            "Content-Range": f"bytes {offset}-{end}/{len(payload)}",
            "Content-Length": str(len(payload) - offset),
        })

    monkeypatch.setattr(gpu, "_download", download)
    with pytest.raises(OSError, match="Incomplete"):
        gpu._save_part(final, part, gpu.REPO, lambda: None)
    assert partial.read_bytes() == payload[:8] and not final.exists()
    gpu._save_part(final, part, gpu.REPO, lambda: None)
    assert calls == [0, 8] and final.read_bytes() == payload and not partial.exists()


def test_range_ignored_uses_one_full_response_without_appending(tmp_path, monkeypatch):
    final, partial, payload, part = _transfer_fixture(tmp_path)
    partial.write_bytes(b"old bytes")
    def download(url, offset):
        assert offset == len(b"old bytes")
        return Response(payload, headers={"Content-Length": str(len(payload))})
    monkeypatch.setattr(gpu, "_download", download)
    gpu._save_part(final, part, gpu.REPO, lambda: None)
    assert final.read_bytes() == payload and not partial.exists()


def test_inconsistent_range_never_publishes(tmp_path, monkeypatch):
    final, partial, payload, part = _transfer_fixture(tmp_path)
    partial.write_bytes(payload[:8])
    monkeypatch.setattr(gpu, "_download", lambda _u, _o: Response(payload[8:], 206, {
        "Content-Range": f"bytes 9-{len(payload) - 1}/{len(payload)}",
    }))
    with pytest.raises(ValueError, match="response range"):
        gpu._save_part(final, part, gpu.REPO, lambda: None)
    assert not final.exists() and not partial.exists()


def test_complete_partial_requires_full_digest(tmp_path, monkeypatch):
    final, partial, payload, part = _transfer_fixture(tmp_path)
    partial.write_bytes(payload)
    monkeypatch.setattr(gpu, "_download", lambda *_: pytest.fail("must verify local bytes"))
    gpu._save_part(final, part, gpu.REPO, lambda: None)
    assert final.read_bytes() == payload and not partial.exists()


def test_cancel_preserves_prefix_and_trusted_final(tmp_path, monkeypatch):
    final, partial, payload, part = _transfer_fixture(tmp_path)
    partial.write_bytes(payload[:8])
    final.write_bytes(b"existing output is not replaced by cancelled transfer")
    monkeypatch.setattr(gpu, "_download", lambda _u, _o: Response(payload))
    def cancel():
        raise InterruptedError("user cancelled")
    with pytest.raises(InterruptedError):
        gpu._save_part(final, part, gpu.REPO, cancel)
    assert partial.read_bytes() == payload[:8]
    assert final.read_bytes() == b"existing output is not replaced by cancelled transfer"


def test_transfer_distinguishes_received_bytes_from_verified_parts(bundle):
    manifest, cache, _, _ = bundle
    reports = []
    gpu.install_gpu_runtime(manifest, cache, lambda _: True,
                            transfer_progress=lambda *counts: reports.append(counts))
    assert reports[0] == (0, 0, manifest.download_bytes)
    assert (0, manifest.parts[0].size, manifest.download_bytes) in reports
    assert (manifest.parts[0].size, 0, manifest.download_bytes) in reports
    assert reports[-1] == (manifest.download_bytes, 0, manifest.download_bytes)
    assert all(verified + unverified <= total for verified, unverified, total in reports)


def test_cleanup_only_removes_current_release_downloads(bundle, tmp_path):
    manifest, cache, _, _ = bundle
    installed = gpu.install_gpu_runtime(manifest, cache, lambda _: True)
    parts = installed.parent.parent / "parts"
    partial = parts / (manifest.parts[0].name + ".partial")
    partial.write_bytes(b"retained partial fixture")
    old = cache / "other-build" / "parts"
    old.mkdir(parents=True)
    old_part = old / manifest.parts[0].name
    old_part.write_bytes(b"older release")
    unexpected = parts / "unrecognized"
    unexpected.write_bytes(b"keep")
    cpu_data = tmp_path / "cpu-settings.json"
    cpu_data.write_bytes(b"also keep")

    assert gpu.clear_gpu_downloads(manifest, cache) == len(manifest.parts) + 1
    assert not partial.exists()
    assert all(not (parts / part.name).exists() for part in manifest.parts)
    assert installed.read_bytes() == EXE and old_part.read_bytes() == b"older release"
    assert unexpected.read_bytes() == b"keep" and cpu_data.read_bytes() == b"also keep"


def test_cleanup_missing_cache_does_not_create_it(bundle):
    manifest, cache, _, _ = bundle
    assert gpu.clear_gpu_downloads(manifest, cache) == 0
    assert not cache.exists()


def test_cleanup_requires_consent_and_install_lock(bundle, monkeypatch):
    manifest, cache, _, _ = bundle
    installed = gpu.install_gpu_runtime(manifest, cache, lambda _: True)
    part = installed.parent.parent / "parts" / manifest.parts[0].name
    desktop = gpu_desktop.GpuDesktop((manifest, CERT), cache, lambda: False,
                                     notify=lambda _text, confirm=False: 7)
    desktop.clear_downloads()
    assert part.exists()
    with gpu._exclusive(cache):
        with pytest.raises(RuntimeError, match="Another GPU installation"):
            gpu.clear_gpu_downloads(manifest, cache)
    assert part.exists()
    notes = []
    desktop.notify = lambda msg, confirm=False: (notes.append(msg), 6)[-1]
    desktop.clear_downloads()
    assert not part.exists() and installed.is_file() and "件削除" in notes[-1]


def test_cleanup_does_not_follow_or_remove_unexpected_directory(bundle):
    manifest, cache, _, _ = bundle
    installed = gpu.install_gpu_runtime(manifest, cache, lambda _: True)
    parts = installed.parent.parent / "parts"
    unaffected = parts / manifest.parts[0].name
    unexpected = parts / (manifest.parts[-1].name + ".partial")
    unexpected.mkdir()
    with pytest.raises(ValueError, match="Unexpected file type"):
        gpu.clear_gpu_downloads(manifest, cache)
    assert unaffected.is_file() and unexpected.is_dir() and installed.is_file()


def test_gpu_ready_signal_requires_first_working_local_window(tmp_path):
    from types import SimpleNamespace
    class Event:
        def __iadd__(self, callback):
            self.callback = callback
            return self

    home = tmp_path / ("run-" + "a" * 16)
    home.mkdir()
    exe = home / gpu.EXE
    nonce = "1" * 64
    target = "http://127.0.0.1:12345"
    state = {"server": False, "page": target + "/", "ready": True}
    event = Event()
    window = SimpleNamespace(events=SimpleNamespace(loaded=event),
                             get_current_url=lambda: state["page"],
                             evaluate_js=lambda _script: state["ready"])
    gpu_desktop.attach_gpu_ready_signal(window, target, home, lambda: state["server"], nonce)
    receipt = gpu_desktop._ready_path(home, nonce)
    event.callback()
    assert not receipt.exists()
    state.update(server=True, page=target + "/error")
    event.callback()
    assert not receipt.exists()
    state.update(page=target + "/", ready=False)
    event.callback()
    assert not receipt.exists()
    state.update(ready=True)
    event.callback()
    original = receipt.read_bytes()
    event.callback()
    assert receipt.read_bytes() == original
    assert gpu_desktop.wait_for_gpu_window(exe, nonce, os.getpid(), lambda: False)
    assert not receipt.exists()


def test_gpu_ready_rejects_other_pid_nonce_and_timeout(tmp_path):
    home = tmp_path / ("run-" + "b" * 16)
    home.mkdir()
    exe = home / gpu.EXE
    nonce = "2" * 64
    receipt = gpu_desktop._ready_path(home, nonce)
    receipt.write_text(json.dumps({"nonce": nonce, "pid": 11, "ready": True}), encoding="utf-8")
    assert not gpu_desktop.wait_for_gpu_window(exe, nonce, 12, lambda: False)
    assert not gpu_desktop.wait_for_gpu_window(exe, "3" * 64, 11, lambda: False, timeout=0)
    assert not gpu_desktop.wait_for_gpu_window(exe, nonce, 11, lambda: True)
    assert receipt.exists()


@pytest.mark.parametrize("state", ["RUMBLE_GPU_ACTIVE", "RUMBLE_GPU_UNKNOWN", "", "RUMBLE_GPU_EXITED"])
def test_started_process_without_ready_blocks_duplicate_and_keeps_cpu(bundle, tmp_path, monkeypatch, state):
    manifest, cache, _, _ = bundle
    folder = tmp_path / ("run-" + "c" * 16)
    folder.mkdir()
    exe = folder / gpu.EXE
    exe.write_bytes(EXE)
    calls = []
    notices = []

    def native_launch(script, *args, **kwargs):
        if script == gpu_desktop._ACTIVE:
            assert kwargs["process_token"] == "1234:4567"
            calls.append("check")
            return state
        assert script == gpu_desktop._LAUNCH
        calls.append("launch")
        return "RUMBLE_GPU_PROCESS=1234:4567\n"

    monkeypatch.setattr(gpu_desktop, "_powershell", native_launch)
    monkeypatch.setattr(gpu_desktop, "install_gpu_runtime", lambda *a, **k: exe)
    monkeypatch.setattr(gpu_desktop, "wait_for_gpu_window", lambda *a, **k: calls.count("launch") > 1)
    desktop = gpu_desktop.GpuDesktop((manifest, CERT), cache, lambda: False,
                                     notify=lambda text, confirm=False: (notices.append(text), 6)[-1])
    desktop.start()
    assert "画面表示を確認できません" in notices[-1] and not desktop.launched
    desktop.start()
    if state == "RUMBLE_GPU_EXITED":
        assert calls == ["launch", "check", "launch"]
        assert desktop.launched and not desktop.launch_unknown
    else:
        assert calls == ["launch", "check"] and desktop.launch_unknown
    assert exe.read_bytes() == EXE


def test_build_pin_rejects_bad_identity_before_generating_module(bundle, tmp_path, monkeypatch):
    _, _, _, manifest = bundle
    monkeypatch.syspath_prepend(str(ROOT / "packaging"))
    from gpu_build_inputs import PIN_MODULE, stage_gpu_build_inputs
    wrong_signer = tmp_path / "wrong-signer"
    wrong_signer.mkdir()
    with pytest.raises(ValueError, match="thumbprint"):
        stage_gpu_build_inputs(manifest, wrong_signer, COMMIT, "unsigned")
    assert not list(wrong_signer.iterdir())

    wrong_commit = tmp_path / "wrong-commit"
    wrong_commit.mkdir()
    with pytest.raises(ValueError, match="CPU build"):
        stage_gpu_build_inputs(manifest, wrong_commit, "b" * 40, CERT)
    assert not (wrong_commit / (PIN_MODULE + ".py")).exists()


def test_unknown_launch_without_process_receipt_stays_blocked(bundle, tmp_path, monkeypatch):
    manifest, cache, _, _ = bundle
    exe = tmp_path / gpu.EXE
    calls = []

    def native_launch(script, *args, **kwargs):
        calls.append(script)
        return ""

    monkeypatch.setattr(gpu_desktop, "_powershell", native_launch)
    monkeypatch.setattr(gpu_desktop, "install_gpu_runtime", lambda *a, **k: exe)
    desktop = gpu_desktop.GpuDesktop((manifest, CERT), cache, lambda: False, notify=lambda *a, **k: 6)
    desktop.start()
    desktop.start()
    assert calls == [gpu_desktop._LAUNCH]
    assert desktop.child is None and desktop.launch_unknown and not desktop.launched
