"""Unit tests for candidate verification; no real ONNX libraries or model needed."""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


def from_file(name, path):
    spec = spec_from_file_location(name, ROOT / path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


audit = from_file("audit_candidate", "packaging/audit_haas_onnx_bundle.py")
entry = from_file("haas_entry", "src/windows_haas_onnx_main.py")
with patch.dict(sys.modules, {"windows_haas_onnx_main": entry}):
    installer = from_file("haas_installer", "src/windows_haas_velopack_main.py")


class CandidateContractTest(unittest.TestCase):
    def test_missing_haas_transcriber_fails_even_with_identity_probe_available(self):
        imports = {
            "app": SimpleNamespace(HAAS_ONNX_PROFILE=True, app=SimpleNamespace(routes=[])),
            "windows_main": SimpleNamespace(verify_gui_runtime=lambda: None),
            "haas_onnx_probe": SimpleNamespace(probe_identity=lambda: "synthetic"),
            "ondevice.onnx.run": ModuleType("ondevice.onnx.run"),
        }
        with TemporaryDirectory() as tmp, patch.dict(sys.modules, imports):
            report = Path(tmp) / "missing.json"
            self.assertEqual(entry.startup_report(report), 1)
            failure = json.loads(report.read_text())
            self.assertFalse(failure["ok"])
            self.assertNotIn("haas_transcriber_import", failure)
            self.assertNotIn("cpu_identity", failure)
            imports["ondevice.onnx.run"].OnnxTranscriber = lambda: None
            report = Path(tmp) / "present.json"
            self.assertEqual(entry.startup_report(report), 0)
            success = json.loads(report.read_text())
            self.assertTrue(success["haas_transcriber_import"])
            self.assertTrue(success["cpu_identity"])

    def test_missing_haas_module_is_rejected_even_with_ort_in_pyz(self):
        embedded = {"app": (), "haas_onnx_probe": (), "onnxruntime": ()}

        class Archive:
            toc = {"PYZ.pyz": (None, "z")}

            def __init__(self, _):
                pass

            def open_embedded_archive(self, name):
                assert name == "PYZ.pyz"
                return SimpleNamespace(toc=embedded)

        with TemporaryDirectory() as tmp, patch.dict(
            sys.modules, {"PyInstaller.archive.readers": SimpleNamespace(CArchiveReader=Archive)}
        ), patch.object(audit, "check_runtime_notices"), patch.object(audit, "check_ffmpeg_provenance"):
            bundle = Path(tmp)
            license_path = bundle / "_internal/licenses/proxy_tools-0.1.0-LICENSE.txt"
            license_path.parent.mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, "ProxyTools BSD notice"):
                audit.audit(bundle)
            license_path.write_bytes((ROOT / "licenses/proxy_tools-0.1.0-LICENSE.txt").read_bytes())
            for name in ("RumbleJapanese-HaasOnnx.exe", "ffmpeg.exe", "FFMPEG_LICENSE.txt",
                         "onnxruntime_pybind11_state.pyd"):
                (bundle / name).touch()
            with self.assertRaisesRegex(ValueError, r"ondevice\.onnx\.run"):
                audit.audit(bundle)
            embedded["ondevice.onnx.run"] = ()
            self.assertEqual(audit.audit(bundle), (5, 4))
            with self.assertRaisesRegex(ValueError, "Velopack runtime"):
                audit.audit(bundle, with_velopack=True)
            embedded["velopack"] = ()
            self.assertEqual(audit.audit(bundle, with_velopack=True), (5, 5))
            with self.assertRaisesRegex(ValueError, "Velopack runtime"):
                audit.audit(bundle)
            license_path.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "ProxyTools BSD notice"):
                audit.audit(bundle, with_velopack=True)

    def test_fixed_ffmpeg_inputs_and_bundled_provenance(self):
        import hashlib

        ffmpeg = from_file("haas_ffmpeg", "packaging/haas_lite_ffmpeg.py")
        with TemporaryDirectory() as tmp:
            bundle = Path(tmp)
            dest = bundle / "_internal/candidate_ffmpeg"
            dest.mkdir(parents=True)
            binary = dest / "ffmpeg.exe"
            license_file = dest / "FFMPEG_LICENSE.txt"
            source = bundle / "source.zip"
            fixture = [(binary, b"fake executable"), (license_file, b"license"), (source, b"source")]
            rows = []
            for path, body in fixture:
                path.write_bytes(body)
                rows.append(dict(bytes=len(body), sha256=hashlib.sha256(body).hexdigest()))
            manifest = bundle / "haas_lite_ffmpeg_manifest.json"
            manifest.write_text(json.dumps(dict(schema=1, target="windows-x64-haas-lite",
                                                binary=rows[0], license=rows[1],
                                                corresponding_source=rows[2])), encoding="utf-8")
            with patch.object(ffmpeg, "MANIFEST", manifest):
                self.assertEqual(ffmpeg.build_ffmpeg_files(dest, source), [binary, license_file, manifest])
                (dest / manifest.name).write_bytes(manifest.read_bytes())
                ffmpeg.audit_bundled_ffmpeg(bundle)
                source.write_bytes(b"tamper")
                with self.assertRaisesRegex(ValueError, "source ZIP SHA-256"):
                    ffmpeg.build_ffmpeg_files(dest, source)
                (dest / manifest.name).write_bytes(b" " * manifest.stat().st_size)
                with self.assertRaisesRegex(ValueError, "provenance manifest SHA-256"):
                    ffmpeg.audit_bundled_ffmpeg(bundle)
                (dest / manifest.name).write_bytes(manifest.read_bytes())
                license_file.write_bytes(b"invalid")
                with self.assertRaisesRegex(ValueError, "license SHA-256"):
                    ffmpeg.audit_bundled_ffmpeg(bundle)
                license_file.write_bytes(b"license")
                binary.write_bytes(b"fake executablE")
                with self.assertRaisesRegex(ValueError, "binary SHA-256"):
                    ffmpeg.audit_bundled_ffmpeg(bundle)

    def test_ffmpeg_manifest_bounds_and_reparse_ancestors(self):
        from stat import S_IFDIR, S_IFREG

        ffmpeg = from_file("haas_ffmpeg_bounds", "packaging/haas_lite_ffmpeg.py")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = root / "manifest.json"
            manifest.write_bytes(b"x" * (ffmpeg.MAX_MANIFEST_BYTES + 1))
            with patch.object(ffmpeg, "MANIFEST", manifest), patch.object(Path, "open") as opening:
                with self.assertRaisesRegex(ValueError, "manifest exceeds"):
                    ffmpeg._manifest()
                opening.assert_not_called()

            fake_read = unittest.mock.MagicMock()
            fake_read.__enter__.return_value.read.return_value = b"x" * (ffmpeg.MAX_MANIFEST_BYTES + 1)
            with patch.object(ffmpeg, "_regular_file", return_value=(manifest, 16)), patch.object(
                ffmpeg, "MANIFEST", manifest
            ), patch.object(Path, "open", return_value=fake_read):
                with self.assertRaisesRegex(ValueError, "size changed"):
                    ffmpeg._manifest()
                fake_read.__enter__.return_value.read.assert_called_once_with(ffmpeg.MAX_MANIFEST_BYTES + 1)

            real_lstat = Path.lstat
            with patch.object(ffmpeg, "REPARSE_POINT", 1024), patch.object(
                Path, "lstat", lambda self: SimpleNamespace(st_mode=S_IFDIR, st_file_attributes=1024)
                if self == root else real_lstat(self)
            ):
                with self.assertRaisesRegex(ValueError, "linked.*ancestor"):
                    ffmpeg._regular_file(manifest, "source manifest")
            with patch.object(ffmpeg, "REPARSE_POINT", 1024), patch.object(
                Path, "lstat", lambda self: SimpleNamespace(st_mode=S_IFREG, st_file_attributes=1024)
                if self == manifest else real_lstat(self)
            ):
                with self.assertRaisesRegex(ValueError, "linked"):
                    ffmpeg._regular_file(manifest, "source manifest")

    def test_only_system_ucrt_names_are_excluded(self):
        for name in ("UCRTBASE.DLL", r"nested\API-MS-Win-CRT-runtime-L1-1-0.DLL",
                     "_internal/extra/api-ms-win-crt-math-l1-1-0.dll"):
            with self.subTest(name=name):
                self.assertTrue(audit.is_windows_system_ucrt(name))
                self.assertTrue(audit.forbidden(name))
        for name in ("vcruntime140.dll", "msvcp140.dll", "api-ms-win-core-file-l1-2-0.dll",
                     "ucrtbased.dll", "extra-ucrtbase.dll", "api-ms-win-crt-runtime.dll.txt",
                     "_internal/ucrtbase.dll/archive.txt"):
            with self.subTest(name=name):
                self.assertFalse(audit.is_windows_system_ucrt(name))
                self.assertFalse(audit.forbidden(name))

    def test_system_ucrt_is_rejected_as_disk_data_or_embedded_entry(self):
        class Archive:
            toc = {"PYZ.pyz": (None, "z")}

            def __init__(self, _):
                pass

            def open_embedded_archive(self, _):
                return SimpleNamespace(toc={
                    name: () for name in ("app", "haas_onnx_probe", "onnxruntime", "ondevice.onnx.run")
                })

        with TemporaryDirectory() as tmp, patch.dict(
            sys.modules, {"PyInstaller.archive.readers": SimpleNamespace(CArchiveReader=Archive)}
        ), patch.object(audit, "check_proxy_notice"), patch.object(audit, "check_runtime_notices"), patch.object(
            audit, "check_ffmpeg_provenance"
        ):
            bundle = Path(tmp)
            for name in ("RumbleJapanese-HaasOnnx.exe", "ffmpeg.exe", "FFMPEG_LICENSE.txt",
                         "onnxruntime_pybind11_state.pyd", "vcruntime140.dll", "msvcp140.dll"):
                (bundle / name).touch()
            self.assertEqual(audit.audit(bundle), (6, 4))
            data = bundle / "_internal/nested/UCRTBASE.DLL"
            data.parent.mkdir(parents=True)
            data.touch()
            with self.assertRaisesRegex(ValueError, r"Unexpected bundled runtime entries: .*UCRTBASE"):
                audit.audit(bundle)
            data.unlink()
            Archive.toc[r"extra\API-MS-WIN-CRT-runtime-l1-1-0.dll"] = (None, "b")
            with self.assertRaisesRegex(ValueError, r"Unexpected bundled runtime entries: .*API-MS-WIN-CRT"):
                audit.audit(bundle)

    def test_notice_audit_refuses_oversize_and_reparse_paths(self):
        from stat import S_IFDIR
        with TemporaryDirectory() as tmp:
            bundle = Path(tmp)
            path = bundle / "_internal/licenses/proxy_tools-0.1.0-LICENSE.txt"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"x" * 4097)
            with self.assertRaisesRegex(ValueError, "ProxyTools BSD notice missing or changed"):
                audit.check_proxy_notice(bundle)
            fake_link = SimpleNamespace(st_mode=S_IFDIR, st_file_attributes=1024)
            real_lstat = Path.lstat
            with patch.object(audit.stat, "FILE_ATTRIBUTE_REPARSE_POINT", 1024, create=True), patch.object(
                Path, "lstat", lambda self: fake_link if self == path.parent else real_lstat(self)
            ):
                with self.assertRaisesRegex(ValueError, "Linked ProxyTools"):
                    audit.check_proxy_notice(bundle)

    def test_installer_dispatch_preserves_privacy_and_never_opens_gui_for_hook(self):
        events = []
        fake = SimpleNamespace(main=lambda: events.append(("gui", [])))
        with patch.object(installer, "configure_haas_runtime"), patch.dict(
            sys.modules, {"windows_main": fake}
        ), patch.object(installer, "run_sdk", side_effect=lambda a: events.append(("sdk", a))), patch.object(
            installer, "startup_report", side_effect=lambda p: events.append(("probe", p)) or 0
        ):
            for hook in sorted(installer.HOOKS):
                self.assertEqual(installer.main([hook, "0.1.0"]), 0)
            self.assertEqual(events, [("sdk", [hook, "0.1.0"]) for hook in sorted(installer.HOOKS)])
            events.clear()
            for invalid in (["--veloapp-install"], ["--veloapp-install", "0.1.0", "extra"],
                            ["--veloapp-install", "01.1.0"], ["--other", "0.1.0"]):
                self.assertEqual(installer.main(invalid), 2)
            self.assertEqual(events, [])
            self.assertEqual(installer.main(["--verify-onnx-candidate", "result.json"]), 0)
            self.assertEqual(events, [("probe", Path("result.json"))])
            events.clear()
            self.assertEqual(installer.main([]), 0)
            self.assertEqual(events, [("sdk", []), ("gui", [])])

    def test_sdk_failure_is_logged_for_normal_start_but_hook_is_noninteractive(self):
        with TemporaryDirectory() as tmp:
            messages = []
            directory = Path(tmp) / "HaasLite"
            fake = SimpleNamespace(
                main=lambda: self.fail("GUI must not start after SDK failure"),
                show_error=messages.append,
                windows_user_data_dir=lambda: directory,
            )
            with patch.object(installer, "configure_haas_runtime"), patch.dict(
                sys.modules, {"windows_main": fake}
            ), patch.object(installer, "run_sdk", side_effect=RuntimeError("synthetic SDK failure")):
                for hook in installer.HOOKS:
                    self.assertEqual(installer.main([hook, "0.1.0"]), 1)
                self.assertEqual(messages, [])
                self.assertFalse(directory.exists())
                self.assertEqual(installer.main([]), 1)
            self.assertEqual(len(messages), 1)
            self.assertIn("last-error.log", messages[0])
            self.assertIn("synthetic SDK failure", (directory / "last-error.log").read_text(encoding="utf-8"))

    def test_sdk_configuration_rejects_wrong_version_and_disables_auto_apply(self):
        calls = []
        sdk = SimpleNamespace(
            set_auto_apply_on_startup=lambda enabled: calls.append(("auto_apply", enabled)) or sdk,
            set_args=lambda args: calls.append(("args", args)) or sdk,
            run=lambda: calls.append(("run",)),
        )
        with patch.object(sys, "frozen", True, create=True), patch.dict(
            sys.modules, {"velopack": SimpleNamespace(App=lambda: sdk)}
        ):
            with patch.object(installer, "version", return_value="wrong"):
                with self.assertRaisesRegex(RuntimeError, "requires the frozen"):
                    installer.run_sdk([])
                self.assertEqual(calls, [])
            with patch.object(installer, "version", return_value="1.2.161"):
                installer.run_sdk(["--veloapp-install", "0.1.0"])
            self.assertEqual(calls, [("auto_apply", False), ("args", ["--veloapp-install", "0.1.0"]), ("run",)])


if __name__ == "__main__":
    unittest.main()
