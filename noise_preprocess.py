"""Optional, locally bundled Inworld Voice Isolator preprocessing.

Audio stays local. The feature is OFF by default and importing this module
does NOT load torch, Inworld, or checkpoint weights. Both released 48-kHz
checkpoints are loaded only when the user enables isolation.

The same inference lock serializes optional denoising and Rumble ASR to
avoid overlapping CUDA launches on the RTX 2070 SUPER (8 GB).
"""
from __future__ import annotations

import hashlib
import logging
import os
import threading
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

SAMPLE_RATE = 48000
ASR_RATE = 16000
INFERENCE_LOCK = threading.RLock()
MODEL_NAMES = {
    "offline": "denoiser.safetensors",
    "streaming": "denoiser_realtime.safetensors",
}
# Exact release checksums, from Inworld voice-isolation 1.0.0 registry.
MODEL_SHA256 = {
    "offline": "647335a6aeb4dc706b895532c209d51e0e84a4849d17b339f00d4392a050ae53",
    "streaming": "76598f05523c0669e76562a8b2f31c9d395fca316e80c907ee11775e7497ae0f",
}
logger = logging.getLogger("rumble.noise")
LOAD_LOCK = threading.RLock()
_MODELS: dict[tuple[str, str], object] = {}


def verify_model_checksum(path: Path, mode: str) -> None:
    expected = MODEL_SHA256.get(mode)
    if not expected:
        raise ValueError("ノイズ除去モデルの種類が不正です")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(2 * 1024 * 1024), b""):
            digest.update(chunk)
    actual = digest.hexdigest()
    if actual != expected:
        logger.error("Inworld model SHA-256 mismatch for %s (%s): %s != %s", mode, path, actual, expected)
        raise NoiseReductionError(
            f"Inworld Voice Isolatorの{mode}モデルの整合性検証（SHA-256）に失敗しました。"
            "モデルファイルを再取得してください。"
        )


class NoiseReductionError(RuntimeError):
    """User-visible, never silently bypasses requested isolation."""


def user_voice_model_dir() -> Path:
    override = os.environ.get("RUMBLE_MODEL_HOME")
    if override:
        return Path(override) / "voice_models"
    base = os.getenv("LOCALAPPDATA")
    if base:
        return Path(base) / "RumbleJapanese" / "models" / "voice_models"
    return Path.home() / ".cache" / "rumble-japanese" / "models" / "voice_models"


def model_directory() -> Path:
    bundled = Path(os.environ.get("RUMBLE_APP_HOME", Path(__file__).resolve().parent)) / "voice_models"
    if bundled.is_dir() and any((bundled / name).is_file() for name in MODEL_NAMES.values()):
        return bundled
    user_dir = user_voice_model_dir()
    if user_dir.is_dir() and any((user_dir / name).is_file() for name in MODEL_NAMES.values()):
        return user_dir
    return bundled


def model_ready(mode: str) -> bool:
    return mode in MODEL_NAMES and (model_directory() / MODEL_NAMES[mode]).is_file()


def download_voice_models(target_dir: Path | None = None) -> Path:
    from huggingface_hub import hf_hub_download
    from inworld.voice_isolation.registry import MODELS

    destination = target_dir if target_dir is not None else user_voice_model_dir()
    destination.mkdir(parents=True, exist_ok=True)
    for mode, reg_name in (("offline", "voice-isolator-v1"), ("streaming", "voice-isolator-v1-realtime")):
        metadata = MODELS[reg_name]
        location = Path(hf_hub_download(
            repo_id=metadata["repo_id"],
            filename=metadata["filename"],
            revision=metadata["revision"],
            local_dir=str(destination),
        ))
        verify_model_checksum(location, mode)
    return destination


def _check_input(audio: np.ndarray) -> np.ndarray:
    result = np.asarray(audio, dtype=np.float32)
    if result.ndim != 1 or not np.isfinite(result).all():
        raise NoiseReductionError("ノイズ除去へ渡された音声が不正です")
    return result


def _array(audio) -> np.ndarray:
    if hasattr(audio, "detach"):
        audio = audio.detach().to("cpu").numpy()
    array = np.asarray(audio, dtype=np.float32).reshape(-1)
    if not np.isfinite(array).all():
        raise NoiseReductionError("ノイズ除去の出力が不正です")
    return array


def select_device(preference: str, cuda_available: bool, vram_bytes: int) -> str:
    """Avoid WDDM CUDA memory oversubscription alongside the GPU Rumble ASR.

    8-GB GPUs can page heavily when both models reside on CUDA. On a small
    GPU use the CPU for optional denoising and keep the ASR on CUDA.
    An explicit setting always overrides this conservative default.
    """
    if preference not in ("auto", "cpu", "cuda"):
        raise NoiseReductionError("RUMBLE_ISOLATOR_DEVICE は auto / cpu / cuda にしてください")
    if preference != "auto":
        return preference
    if not cuda_available or vram_bytes <= 10 * (1024 ** 3):
        return "cpu"
    return "cuda"


def _load(mode: str, device: str | None = None):
    if mode not in MODEL_NAMES:
        raise ValueError("ノイズ除去モデルの種類が不正です")
    path = model_directory() / MODEL_NAMES[mode]
    if not path.is_file():
        logger.warning("Inworld model file missing: %s", path)
        raise NoiseReductionError(
            f"Inworld Voice Isolatorの{mode}モデルが見つかりません（{path.name}）。"
            "ONにするにはモデルファイルをインストールしてください。"
        )
    try:
        from inworld import voice_isolation
        import torch
    except ImportError as exc:
        raise NoiseReductionError(
            "Inworld Voice Isolatorが未インストールです。"
            "inworld-voice-isolation==1.0.0 が必要です。"
        ) from exc

    # Older Turing cards cannot execute BF16 natively. Use FP32 instead.
    preferred = device or os.environ.get("RUMBLE_ISOLATOR_DEVICE", "auto")
    gpu_available = torch.cuda.is_available()
    vram_bytes = torch.cuda.get_device_properties(0).total_memory if gpu_available else 0
    preferred = select_device(preferred, gpu_available, vram_bytes)
    key = (mode, preferred)
    with LOAD_LOCK, INFERENCE_LOCK:
        if key in _MODELS:
            return _MODELS[key]
        verify_model_checksum(path, mode)
        try:
            model = voice_isolation.VoiceIsolator(
                str(path), device=preferred, precision="fp32", mode=mode,
                **({"lookahead_frames": 2} if mode == "streaming" else {}),
            )
        except Exception as exc:
            raise NoiseReductionError(
                "Inworld Voice Isolatorを読み込めませんでした"
                f"（{preferred}）: {str(exc)[:200]}"
            ) from exc
        _MODELS[key] = model
        return model


def reduce_file_chunk(audio_48k: np.ndarray) -> np.ndarray:
    """Offline 48 kHz mono -> isolated 16 kHz mono, one bounded file chunk."""
    audio = _check_input(audio_48k)
    if not audio.size:
        return np.empty(0, dtype=np.float32)
    model = _load("offline")
    try:
        with INFERENCE_LOCK:
            voice = model.isolate(audio, SAMPLE_RATE)
        voice = _array(voice)
    except Exception as exc:
        raise NoiseReductionError(f"録音音声のノイズ除去に失敗しました: {str(exc)[:200]}") from exc
    if abs(len(voice) - len(audio)) > 2:
        raise NoiseReductionError("ノイズ除去後の音声長が大きく変わりました")
    # Handle at most a rounding discrepancy at the chunk tail.
    if len(voice) < len(audio):
        voice = np.pad(voice, (0, len(audio) - len(voice)))
    voice = voice[:len(audio)]
    return resample_poly(voice, 1, 3).astype(np.float32)


class LiveNoiseReducer:
    """48 kHz streaming isolation with bounded resampling and exact flush.

    A single live session owns its Stream state. Inworld's streaming API emits
    delayed samples; those are passed to the VAD only once they are final.
    """

    def __init__(self) -> None:
        model = _load("streaming")
        with INFERENCE_LOCK:
            self._stream = model.stream()
        self._remaining = np.empty(0, dtype=np.float32)
        self.input_samples = 0
        self.output_samples = 0

    def _downsample(self, output, *, flush: bool) -> np.ndarray:
        voice = _array(output)
        self.output_samples += len(voice)
        if voice.size or self._remaining.size:
            full = np.concatenate((self._remaining, voice))
        else:
            full = np.empty(0, dtype=np.float32)
        ready = len(full) if flush else (len(full) // 4800) * 4800
        self._remaining = full[ready:]
        if ready == 0:
            return np.empty(0, dtype=np.float32)
        return resample_poly(full[:ready], 1, 3).astype(np.float32)

    def push(self, audio_48k: np.ndarray) -> np.ndarray:
        audio = _check_input(audio_48k)
        # WebSocket PCM comes from a read-only bytes buffer. Inworld wraps it
        # with torch.as_tensor; supply writable storage to avoid undefined
        # behavior if a native kernel ever performs an in-place operation.
        if not audio.flags.writeable:
            audio = audio.copy()
        if not audio.size:
            return np.empty(0, dtype=np.float32)
        self.input_samples += len(audio)
        try:
            with INFERENCE_LOCK:
                voice = self._stream.push(audio)
        except Exception as exc:
            raise NoiseReductionError(f"ライブノイズ除去に失敗しました: {str(exc)[:200]}") from exc
        return self._downsample(voice, flush=False)

    def flush(self) -> np.ndarray:
        try:
            with INFERENCE_LOCK:
                tail = self._stream.flush()
        except Exception as exc:
            raise NoiseReductionError(f"ライブノイズ除去の終了に失敗しました: {str(exc)[:200]}") from exc
        finished = self._downsample(tail, flush=True)
        if abs(self.output_samples - self.input_samples) > 480:
            raise NoiseReductionError(
                "ノイズ除去で音声が欠落しました"
                f"（入力{self.input_samples}、出力{self.output_samples}サンプル）"
            )
        return finished
