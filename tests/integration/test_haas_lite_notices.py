"""Tests for trusted source notice data and frozen audit boundaries."""
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = spec_from_file_location("haas_lite_notices", ROOT / "packaging/haas_lite_notices.py")
notices = module_from_spec(spec)
spec.loader.exec_module(notices)


class HaasLiteNoticeTests(unittest.TestCase):
    def test_pinned_notice_sources_and_mode_specific_packaging(self):
        portable = notices.build_notice_files(installer=False)
        installed = notices.build_notice_files(installer=True)
        self.assertEqual(len(portable), 5)
        self.assertEqual(len(installed), 6)
        self.assertTrue(all(dest == "licenses/haas-lite-runtime" for _, dest in installed))
        self.assertEqual(set(installed) - set(portable), {
            (str(notices.SOURCE / "Velopack-1.2.161-LICENSE.txt"), "licenses/haas-lite-runtime")
        })

    def test_manifest_from_source_controls_both_bundle_modes(self):
        data = b"fixture runtime DLL, never loaded"
        entry = {"path": "webview/lib/sdk.dll", "size": len(data), "sha256": sha256(data).hexdigest()}
        manifest = notices.load_manifest()
        manifest["runtime_files"] = [entry]
        with TemporaryDirectory() as tmp, patch.object(notices, "load_manifest", return_value=manifest):
            bundle = Path(tmp)
            runtime = bundle / "_internal" / entry["path"]
            runtime.parent.mkdir(parents=True)
            runtime.write_bytes(data)
            dest = bundle / "_internal/licenses/haas-lite-runtime"
            dest.mkdir(parents=True)
            for n in manifest["notices"]:
                if not n["installer_only"]:
                    name = n["name"]
                    (dest / name).write_bytes((notices.SOURCE / name).read_bytes())
            (dest / "manifest.json").write_text('{"notices":[],"runtime_files":[]}', encoding="utf-8")
            notices.verify_installed_notices(bundle, installer=False)
            with self.assertRaisesRegex(ValueError, "Missing Haas Lite runtime entry"):
                notices.verify_installed_notices(bundle, installer=True)
            name = "Velopack-1.2.161-LICENSE.txt"
            (dest / name).write_bytes((notices.SOURCE / name).read_bytes())
            notices.verify_installed_notices(bundle, installer=True)
            with self.assertRaisesRegex(ValueError, "installer-only notice"):
                notices.verify_installed_notices(bundle, installer=False)
            runtime.write_bytes(b"x" * len(data))
            with self.assertRaisesRegex(ValueError, "Wrong SHA-256"):
                notices.verify_installed_notices(bundle, installer=True)

    def test_invalid_manifest_paths_are_rejected(self):
        for name in ("../LICENSE", "/foreign/LICENSE", "C:/Windows/LICENSE", "a//b", "a\\b"):
            with self.subTest(path=name), self.assertRaisesRegex(ValueError, "Invalid"):
                notices.verify_file(ROOT, name, 1, "0" * 64)


if __name__ == "__main__":
    unittest.main()
