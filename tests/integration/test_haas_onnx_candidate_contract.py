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
        ):
            bundle = Path(tmp)
            for name in ("RumbleJapanese-HaasOnnx.exe", "ffmpeg.exe", "FFMPEG_LICENSE.txt",
                         "onnxruntime_pybind11_state.pyd"):
                (bundle / name).touch()
            with self.assertRaisesRegex(ValueError, r"ondevice\.onnx\.run"):
                audit.audit(bundle)
            embedded["ondevice.onnx.run"] = ()
            self.assertEqual(audit.audit(bundle), (4, 4))


if __name__ == "__main__":
    unittest.main()
