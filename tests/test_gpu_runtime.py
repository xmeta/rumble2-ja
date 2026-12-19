import hashlib

import pytest

from gpu_runtime import RUNTIME_ID, validate_parts, verify_parts


def part(data=b"runtime", index=1):
    return dict(name=f"{RUNTIME_ID}.7z.{index:03d}", size=len(data),
                sha256=hashlib.sha256(data).hexdigest())


def test_valid_parts(tmp_path):
    entry = part()
    (tmp_path / entry["name"]).write_bytes(b"runtime")
    verify_parts(tmp_path, [entry])


@pytest.mark.parametrize("change", [
    {"name": "../payload"}, {"size": 0}, {"size": True},
    {"size": 2**31}, {"sha256": "0"*63}, {"sha256": None},
])
def test_invalid_manifest(change):
    with pytest.raises(ValueError):
        validate_parts([part() | change])


def test_wrong_order():
    with pytest.raises(ValueError):
        validate_parts([part(index=2), part()])


def test_same_size_corruption(tmp_path):
    entry = part()
    (tmp_path / entry["name"]).write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="digest mismatch"):
        verify_parts(tmp_path, [entry])


def test_missing(tmp_path):
    with pytest.raises(ValueError):
        verify_parts(tmp_path, [part()])


def test_download_verified_and_reuse(tmp_path, monkeypatch):
    import io
    import urllib.request
    from gpu_runtime import download_parts

    class Response(io.BytesIO):
        def geturl(self):
            return "https://example.org/part"

    calls = []
    def fetch(url, timeout):
        calls.append(url)
        return Response(b"runtime")

    monkeypatch.setattr(urllib.request, "urlopen", fetch)
    download_parts(tmp_path, [part()], "https://example.org/release")
    download_parts(tmp_path, [part()], "https://example.org/release")
    assert len(calls) == 1


def test_download_corruption_not_admitted(tmp_path, monkeypatch):
    import io
    import urllib.request
    from gpu_runtime import download_parts

    class Response(io.BytesIO):
        def geturl(self):
            return "https://example.org/part"

    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: Response(b"corrupt"))
    with pytest.raises(ValueError, match="integrity mismatch"):
        download_parts(tmp_path, [part()], "https://example.org/release")
    assert not list(tmp_path.iterdir())


def test_download_rejects_http(tmp_path):
    from gpu_runtime import download_parts
    with pytest.raises(ValueError, match="HTTPS"):
        download_parts(tmp_path, [part()], "http://example.org")
