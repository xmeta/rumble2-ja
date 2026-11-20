"""Bounded rolling re-decoding of Silero speech clips.

The ASR model has no word alignment in this application. Consequently, one
revision window is rewritten *in full* while older windows are immutable.
We do not concatenate overlapping hypotheses or claim stable prefixes from
plain string similarity. All inference is sequential on the existing worker.
"""
from __future__ import annotations

import time
from typing import Callable

import numpy as np

SAMPLE_RATE = 16000
MAX_ROLLING_SECONDS = 12.0
MAX_ROLLING_SAMPLES = int(MAX_ROLLING_SECONDS * SAMPLE_RATE)
MAX_ROLLING_CLIPS = 3
MAX_CONTEXT_GAP_SECONDS = 4.0
MAX_CONTEXT_GAP_SAMPLES = int(MAX_CONTEXT_GAP_SECONDS * SAMPLE_RATE)
MAX_PAUSE_INSERT_SAMPLES = int(0.48 * SAMPLE_RATE)


class RollingRecognizer:
    """Hold one revision window, emit partial replacements and final commits.

    Source clips are kept in order and only joined inside the active window.
    Pauses between VAD clips are capped for bounded memory but not removed
    entirely. The original audio is supplied again to the recognizer, never
    a previously generated textual hypothesis.
    """

    def __init__(self, engine: object, language: str, emit: Callable[[dict], None]):
        self.engine = engine
        self.language = language
        self.emit = emit
        self.audio = np.empty(0, dtype=np.float32)
        self.clip_count = 0
        self.last_end_samples: int | None = None
        self.draft = ""
        self.revisions = 0
        self.committed = 0

    def _commit(self) -> None:
        if not self.clip_count:
            return
        self.emit({
            "type": "commit",
            "text": self.draft,
            "revision": self.revisions,
            "clips": self.clip_count,
        })
        self.committed += 1
        self.audio = np.empty(0, dtype=np.float32)
        self.clip_count = 0
        self.last_end_samples = None
        self.draft = ""

    def process(self, clip: np.ndarray, end_samples: int, number: int,
                remaining: int) -> None:
        clip = np.asarray(clip, dtype=np.float32)
        if clip.ndim != 1 or not clip.size or clip.size > MAX_ROLLING_SAMPLES:
            raise ValueError("ローリング認識の音声長が不正です")
        if not np.isfinite(clip).all() or end_samples < clip.size:
            raise ValueError("ローリング認識の音声位置が不正です")
        start_samples = end_samples - clip.size
        if self.last_end_samples is not None and start_samples < self.last_end_samples:
            raise ValueError("発話区間が重複または逆順です")

        gap = (start_samples - self.last_end_samples
               if self.last_end_samples is not None else 0)
        pause_samples = min(gap, MAX_PAUSE_INSERT_SAMPLES)
        if self.clip_count and (
            gap > MAX_CONTEXT_GAP_SAMPLES or
            self.clip_count >= MAX_ROLLING_CLIPS or
            self.audio.size + pause_samples + clip.size > MAX_ROLLING_SAMPLES
        ):
            # Commit the previously accepted hypothesis, then start a clean
            # window. No text-level de-duplication is required.
            self._commit()
            pause_samples = 0

        if pause_samples:
            clip = np.concatenate((np.zeros(pause_samples, dtype=np.float32), clip))
        self.audio = np.concatenate((self.audio, clip))
        self.clip_count += 1
        self.last_end_samples = end_samples
        if self.audio.size > MAX_ROLLING_SAMPLES:
            raise RuntimeError("ローリング認識のバッファが上限を超えました")

        started = time.monotonic()
        text = self.engine.transcribe(self.audio, self.language)
        if not isinstance(text, str):
            raise TypeError("ASRが文字列以外を返しました")
        self.draft = text.strip()
        self.revisions += 1
        self.emit({
            "type": "partial",
            "text": self.draft,
            "number": number,
            "revision": self.revisions,
            "revised": self.clip_count > 1,
            "clips_in_window": self.clip_count,
            "audio_end_seconds": round(end_samples / SAMPLE_RATE, 2),
            "processing_ms": round((time.monotonic() - started) * 1000),
            "remaining": remaining,
        })

    def finish(self) -> None:
        self._commit()
