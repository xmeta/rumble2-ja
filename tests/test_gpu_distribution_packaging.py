import hashlib
import importlib.util
import io
import json
from pathlib import Path
import zipfile

import tempfile
import unittest

spec = importlib.util.spec_from_file_location("pack_gpu_distribution", Path(__file__).resolve().parents[1] / "packaging/pack_gpu_distribution.py")
pack = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pack)


class PackagingTests(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.roundtrip(Path(tmp))

    def roundtrip(self, tmp_path):
        src, out = tmp_path / "app", tmp_path / "release"
        (src / pack.DLL).parent.mkdir(parents=True)
        files = {pack.EXE: b"synthetic launcher", pack.DLL: b"synthetic CUDA library"}
        for name, data in files.items():
            (src / name).write_bytes(data)
        m = pack.pack(src, out, "a" * 40, "v1.2.3", 64)
        assert json.loads((out / "gpu-runtime.json").read_text()) == m
        assert m["unpacked_bytes"] == sum(map(len, files.values()))
        assert m["exe_sha256"] == hashlib.sha256(files[pack.EXE]).hexdigest()
        chunks = []
        for i, p in enumerate(m["parts"], 1):
            assert p["name"] == f"{pack.RUNTIME_ID}.zip.{i:03d}"
            b = (out / p["name"]).read_bytes()
            assert 0 < len(b) == p["size"] <= 64
            assert hashlib.sha256(b).hexdigest() == p["sha256"]
            chunks.append(b)
        assert len(chunks) > 1
        with zipfile.ZipFile(io.BytesIO(b"".join(chunks))) as z:
            assert {n: z.read(n) for n in z.namelist()} == files
        with self.assertRaises(FileExistsError):
            pack.pack(src, out, "a" * 40, "v1.2.3")


    def test_reject_cpu_and_invalid_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.reject(Path(tmp))

    def reject(self, tmp_path):
        (tmp_path / pack.EXE).write_bytes(b"fixture")
        dst = tmp_path.parent / (tmp_path.name + "-out")
        for size, tag in [(64, "v1.2.3"), (0, "v1.2.3"), (pack.MAX_PART+1, "v1.2.3"), (64, "v1.2.3-beta")]:
            with self.assertRaises(ValueError):
                pack.pack(tmp_path, dst, "b" * 40, tag, size)
            assert not dst.exists()

    def test_limits_and_cleanup(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp) / "src", Path(tmp) / "out"
            (src / pack.DLL).parent.mkdir(parents=True)
            (src / pack.EXE).write_bytes(b"fixture")
            (src / pack.DLL).write_bytes(b"x" * 7)
            for key, value in [("MAX_BYTES", 13), ("MAX_FILES", 4), ("MAX_BYTES", 15)]:
                with patch.object(pack, key, value), self.assertRaises(ValueError):
                    pack.pack(src, dst, "a" * 40, "v1.2.3")
                self.assertFalse(dst.exists())
            with self.assertRaises(ValueError):
                pack.pack(src, dst, "a" * 40, "v1.2.3", 1)
            self.assertFalse(dst.exists())
            with patch.object(pack.zipfile.ZipFile, "open", side_effect=OSError("fixture")), self.assertRaises(OSError):
                pack.pack(src, dst, "a" * 40, "v1.2.3")
            self.assertFalse(dst.exists())
