"""Local Japanese dialogue ASR using the pinned community ONNX conversion."""
from __future__ import annotations

import os
import threading
from pathlib import Path

import numpy as np

HAAS_MODEL_ID = "dena-ai/Haas-ja-v1.0-dialogue"
HAAS_REPO = "mikasa0231/Haas-ja-v1.0-dialogue-onnx-quantized"
HAAS_REVISION = "7577609f3576dc798059df7b0c44c8439e92c776"
HAAS_FILES = ("encoder.quantized.onnx", "encoder.data", "decoder.onnx",
              "joiner.onnx", "tokens.txt", "LICENSE", "NOTICE", "README.md")


class HaasEngine:
    def __init__(self, model_dir: Path):
        self.model_dir = model_dir
        self.model = None
        self.device = "CPU (Haas ONNX)"
        self._lock = threading.Lock()

    def available(self) -> bool:
        return all((self.model_dir / name).is_file() for name in HAAS_FILES[:5])

    def load(self) -> None:
        with self._lock:
            if self.model is not None:
                return
            if not self.available():
                raise RuntimeError("Haasモデルが未配置です。fetch_haas_model.py を実行してください。")
            try:
                import sherpa_onnx
            except ImportError as exc:
                raise RuntimeError("sherpa-onnx==2.0.1 が必要です。README_WINDOWS.md を確認してください。") from exc
            root = self.model_dir
            self.model = sherpa_onnx.OfflineRecognizer.from_transducer(
                encoder=str(root / "encoder.quantized.onnx"),
                decoder=str(root / "decoder.onnx"),
                joiner=str(root / "joiner.onnx"),
                tokens=str(root / "tokens.txt"),
                num_threads=max(1, min(4, os.cpu_count() or 1)),
                model_type="nemo_transducer", feature_dim=128,
                decoding_method="greedy_search", provider="cpu",
            )

    def transcribe(self, audio: np.ndarray, language: str, options=None,
                   *, verify: bool = False) -> str:
        if language not in {"ja", "auto"}:
            raise ValueError("Haasは日本語専用です")
        audio = np.ascontiguousarray(audio, dtype=np.float32)
        if audio.size == 0:
            return ""
        self.load()
        from noise_preprocess import INFERENCE_LOCK
        with INFERENCE_LOCK:
            stream = self.model.create_stream()
            stream.accept_waveform(16000, audio)
            self.model.decode_stream(stream)
            return stream.result.text.strip()
