"""Haas-ja-v1.5 official on-device ONNX INT8 engine (pinned model and runtime)."""
from __future__ import annotations

import json
import hashlib
import os
import threading
import tempfile
import shutil
from pathlib import Path

import numpy as np

from paths import user_model_subdir


HAAS_V15_MODEL_ID = "third-intelligence/Haas-ja-v1.5"
HAAS_V15_REPO = "third-intelligence/Haas-ja-v1.5-ONNX"
HAAS_V15_REVISION = "c456bae7792f550169e40c6141ce311f112795c7"
HAAS_V15_SUBDIR = "Haas-ja-v1.5-int8"
HAAS_V15_FILES = (
    "config.json", "decoder.bin", "decoder_joint.onnx", "decoder_step.onnx",
    "encoder.onnx", "encoder_stream.onnx", "encoder_stream_fast.onnx",
    "encoder_weights.bin", "mel_filterbank.f32", "mel_window.f32",
    "speaker.onnx", "tokenizer.json", "vocab.json",
)
HAAS_V15_SIZES = {
    "config.json": 829,
    "decoder.bin": 25019004,
    "decoder_joint.onnx": 7893705,
    "decoder_step.onnx": 25046229,
    "encoder.onnx": 1046376,
    "encoder_stream.onnx": 1571317,
    "encoder_stream_fast.onnx": 1051035,
    "encoder_weights.bin": 655100928,
    "mel_filterbank.f32": 131584,
    "mel_window.f32": 1600,
    "speaker.onnx": 51206672,
    "tokenizer.json": 405686,
    "vocab.json": 23661,
}
HAAS_V15_SHA256 = {
    "config.json": "e3ccbbed7eb0e69088bfe80bf33a5daa1784875af8fda99095614c22bcd5c7b9",
    "mel_window.f32": "6a66c2c694505b41b8987c4885a618e1a32612b43a4935a208a3c9c956b22d02",
    "tokenizer.json": "84b89b105a1fad5df41331da14326f3edb80ecb9970a9bda5f1892b5c278a832",
    "vocab.json": "156c91933e9297a962ace483cf6a82af744e973c68ed6087b9b283ea0ed5c0d0",
    # Pin to LFS objects published by third-intelligence; verify the complete
    # download independently of Hugging Face's local snapshot cache.
    "decoder.bin": "204b6001f3b2e7b7bd0e1092f74b2ce65eac72ba6fb7016ea93a9c59aa74a02a",
    "decoder_joint.onnx": "4b3e45d2570df3050f403e4394738910d6ee91c252701e2c87ff82712adfa871",
    "decoder_step.onnx": "37b3ee9e7b6b122ec78921d335aac36974c71e1d189db7bc16bc3fc5013581ea",
    "encoder.onnx": "b273cdd8d185dfcac1814fde5bf7065af3f0f98fd699ddc6eb796c31fbbd80a1",
    "encoder_stream.onnx": "c76fd66c482db3a0b612392afd820ec56e1ce2657628872b518f3244cb2850ac",
    "encoder_stream_fast.onnx": "139f3e70d413c17cc99a3b0c088ba4cb3c14f0c18a03145a770a27677938db97",
    "encoder_weights.bin": "5bdc29727071800d5164282b04024703d8bda5e4eeae5b8d5db9a57f3fc9072d",
    "mel_filterbank.f32": "eb5cf9eb93b8038062ebc849b14ec85098abe1c915bc22262be8ad336bcf563a",
    "speaker.onnx": "f7d34d354a5e6d00b55be8d5eba4fc1cc923a518ab068669d45264cdec10e74a",
}


def user_haas_v15_dir() -> Path:
    return user_model_subdir("haas_v15")


def _layout_complete(directory: Path) -> bool:
    if not all((directory / name).is_file() and
               (directory / name).stat().st_size == HAAS_V15_SIZES[name]
               for name in HAAS_V15_FILES):
        return False
    try:
        config = json.loads((directory / "config.json").read_text(encoding="utf-8"))
        return config.get("format") == 1 and config.get("modes") == ["verbatim", "intended"]
    except (OSError, UnicodeError, ValueError, TypeError):
        return False


def complete(directory: Path) -> bool:
    try:
        if not _layout_complete(directory):
            return False
        verify_download_hashes(directory)
        return True
    except (OSError, RuntimeError):
        return False


def verify_download_hashes(directory: Path) -> None:
    if set(HAAS_V15_SHA256) != set(HAAS_V15_FILES):
        raise RuntimeError("Incomplete SHA-256 manifest")
    for filename in HAAS_V15_FILES:
        expected = HAAS_V15_SHA256[filename]
        digest = hashlib.sha256()
        with (directory / filename).open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != expected:
            raise RuntimeError(f"Haas-ja-v1.5のファイル検証に失敗しました: {filename}")


def download_haas_v15(target_dir: Path | None = None) -> Path:
    from huggingface_hub import snapshot_download

    target = target_dir if target_dir is not None else user_haas_v15_dir()
    target.mkdir(parents=True, exist_ok=True)
    directory = target / HAAS_V15_SUBDIR
    if complete(directory):
        return directory
    with tempfile.TemporaryDirectory(prefix=".haas-stage-", dir=target) as staging:
        snapshot_download(
            HAAS_V15_REPO, revision=HAAS_V15_REVISION,
            local_dir=staging,
            allow_patterns=[f"{HAAS_V15_SUBDIR}/{name}" for name in HAAS_V15_FILES],
        )
        candidate = Path(staging) / HAAS_V15_SUBDIR
        if not _layout_complete(candidate):
            raise RuntimeError("Haas-ja-v1.5のダウンロードが不完全です。再試行してください。")
        verify_download_hashes(candidate)
        if directory.exists():
            shutil.rmtree(directory)
        candidate.rename(directory)
    return directory


def _vocabulary(value: str):
    if not value:
        return None
    from ondevice.onnx.boosting import Vocabulary
    # Each line denotes one term; an optional '=' separates written form and readings.
    entries = [term.strip() for term in value.replace("\r", "\n").split("\n") if term.strip()]
    return Vocabulary.parse(entries) if entries else None


class HaasV15Engine:
    def __init__(self, model_dir: Path, fallback_dir: Path | None = None):
        self.model_dir = model_dir
        self.fallback_dir = fallback_dir
        self.model = None
        self.device = "CPU (Haas-ja-v1.5 ONNX INT8)"
        self._lock = threading.Lock()
        self._health_lock = threading.Lock()
        self._health_cache = {}

    def resolved_dir(self) -> Path | None:
        if complete(self.model_dir):
            return self.model_dir
        fallback = self.fallback_dir if self.fallback_dir is not None else user_haas_v15_dir() / HAAS_V15_SUBDIR
        if fallback != self.model_dir and complete(fallback):
            return fallback
        return None

    @staticmethod
    def _fingerprint(directory: Path):
        try:
            return tuple((st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
                         for name in HAAS_V15_FILES for st in [(directory / name).stat()])
        except OSError:
            return None

    def available(self) -> bool:
        # Health is advisory; actual admission in load() always hashes all bytes.
        fallback = self.fallback_dir if self.fallback_dir is not None else user_haas_v15_dir() / HAAS_V15_SUBDIR
        with self._health_lock:
            for directory in dict.fromkeys((self.model_dir, fallback)):
                before = self._fingerprint(directory)
                if before is None:
                    self._health_cache.pop(directory, None)
                    continue
                cached = self._health_cache.get(directory)
                if cached is None or cached[0] != before:
                    valid = complete(directory)
                    after = self._fingerprint(directory)
                    cached = (before, valid and before == after)
                    self._health_cache[directory] = cached
                if cached[1]:
                    return True
        return False

    def load(self) -> None:
        with self._lock:
            if self.model is not None:
                return
            directory = self.resolved_dir()
            if directory is None:
                raise RuntimeError("Haas-ja-v1.5が未配置です。画面からダウンロードしてください。")
            try:
                from ondevice.onnx.run import OnnxTranscriber
            except ImportError as exc:
                raise RuntimeError("Haas-ja-v1.5 ONNX推論環境がありません。onnxruntimeを確認してください。") from exc
            # CPU is the verified, portable baseline. DirectML/CUDA providers may be
            # selected in a future release after end-to-end verification.
            self.model = OnnxTranscriber(directory, provider="cpu", threads=max(1, min(8, os.cpu_count() or 1)))

    def enroll(self, audio: np.ndarray) -> np.ndarray:
        """Derive a unit-length voiceprint from a 0.5-60s 16-kHz speaker clip."""
        samples = np.ascontiguousarray(audio, dtype=np.float32).ravel()
        if not np.isfinite(samples).all() or not 0.5 <= samples.size / 16000 <= 60.0:
            raise ValueError("話者登録は0.5～60秒の有効な音声を指定してください")
        self.load()
        from noise_preprocess import INFERENCE_LOCK
        with INFERENCE_LOCK:
            vector = self.model.voiceprint(samples)
        return np.ascontiguousarray(vector, dtype=np.float32)

    def transcribe(self, audio: np.ndarray, language: str, options=None,
                   *, verify: bool = False, speaker: np.ndarray | None = None) -> str:
        if language not in {"ja", "auto"}:
            raise ValueError("Haas-ja-v1.5は日本語専用です")
        samples = np.ascontiguousarray(audio, dtype=np.float32).ravel()
        if not samples.size:
            return ""
        if not np.isfinite(samples).all():
            raise ValueError("音声データに不正な値があります")
        self.load()
        from noise_preprocess import INFERENCE_LOCK
        mode = "verbatim" if options is None or options.verbatim else "intended"
        vocabulary = _vocabulary(options.vocabulary if options else "")
        with INFERENCE_LOCK:
            return self.model.transcribe(samples, mode=mode, vocabulary=vocabulary,
                                         speaker=speaker).strip()
