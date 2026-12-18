"""Bounded rolling re-decoding with conservative LocalAgreement and final pass.

No word-level timestamps are available. We calculate a stable punctuation-ending
prefix from consecutive hypotheses but never slice the source audio by character
positions or assume that text stability proves semantic correctness. Immutable
commits happen only on a pause, capacity rollover, or recording stop.
"""
from __future__ import annotations

import logging
import time
from typing import Callable

import numpy as np

from asr_options import TranscriptionOptions

logger = logging.getLogger("rumble.rolling")

SAMPLE_RATE = 16000
MAX_ROLLING_SECONDS = 12.0
MAX_ROLLING_SAMPLES = int(MAX_ROLLING_SECONDS * SAMPLE_RATE)
MAX_ROLLING_CLIPS = 5
MAX_CONTEXT_GAP_SECONDS = 4.0
MAX_CONTEXT_GAP_SAMPLES = int(MAX_CONTEXT_GAP_SECONDS * SAMPLE_RATE)
CONFIRMED_PAUSE_SECONDS = 1.8
CONFIRMED_PAUSE_SAMPLES = int(CONFIRMED_PAUSE_SECONDS * SAMPLE_RATE)
MAX_PAUSE_INSERT_SAMPLES = int(0.48 * SAMPLE_RATE)
SENTENCE_END = frozenset("。！？!?")


def agreement_sentence_prefix(previous: str, current: str) -> str:
    """Longest common prefix through the last complete sentence boundary.

    This is an agreement *signal*, not a word/audio alignment or a proof of
    correctness. It is intentionally conservative for Japanese short utterances.
    """
    common_end = 0
    for a, b in zip(previous, current):
        if a != b:
            break
        common_end += 1
    boundary = max((idx for idx, char in enumerate(previous[:common_end])
                    if char in SENTENCE_END), default=-1)
    return previous[:boundary + 1] if boundary >= 3 else ""


class RollingRecognizer:
    """Sequential ASR on consecutive VAD clips, one revisable window."""

    def __init__(self, engine: object, language: str, emit: Callable[[dict], None],
                 options: TranscriptionOptions | None = None):
        self.engine = engine
        self.language = language
        self.emit = emit
        self.options = options if options is not None else TranscriptionOptions()
        self.audio = np.empty(0, dtype=np.float32)
        self.clip_count = 0
        self.last_end_samples: int | None = None
        self.last_number = 0
        self.draft = ""
        self.agreement_prefix = ""
        self.revisions = 0
        self.committed = 0
        self.final_passes = 0

    def _recognize(self, *, reason: str, remaining: int) -> None:
        previous = self.draft
        started = time.monotonic()
        text = self.engine.transcribe(
            self.audio, self.language, self.options, verify=reason == "final_pass"
        )
        if not isinstance(text, str):
            raise TypeError("ASRが文字列以外を返しました")
        text = text.strip()
        if reason == "final_pass" and not text and previous:
            # Do not erase a previously non-empty transcript if the optional
            # decoder returns an empty hypothesis.
            self.emit({"type": "notice", "message": "最終候補が空だったため暫定結果を保持しました"})
            return
        self.draft = text
        # A further recognition can invalidate previously agreed text; never
        # emit immutable character offsets without actual audio alignment.
        self.agreement_prefix = agreement_sentence_prefix(previous, self.draft)
        self.revisions += 1
        self.emit({
            "type": "partial",
            "text": self.draft,
            "number": self.last_number,
            "revision": self.revisions,
            "revised": self.clip_count > 1 or reason == "final_pass",
            "clips_in_window": self.clip_count,
            "agreement_prefix": self.agreement_prefix,
            "pass": reason,
            "audio_end_seconds": round((self.last_end_samples or 0) / SAMPLE_RATE, 2),
            "processing_ms": round((time.monotonic() - started) * 1000),
            "remaining": remaining,
        })

    def _commit(self, reason: str) -> None:
        if not self.clip_count:
            return
        # Use a distinct two-beam search on the combined waveform, once per
        # multi-clip phrase. This may improve or worsen recognition: do not
        # claim a guaranteed quality gain. Ordinary partials use greedy ASR.
        if self.options.final_pass and self.options.model == "rumble" and self.clip_count >= 2:
            self.final_passes += 1
            try:
                self._recognize(reason="final_pass", remaining=0)
            except RuntimeError as exc:
                if "out of memory" not in str(exc).lower():
                    raise
                logger.warning("Final-pass GPU OOM; keeping prior transcript")
                try:
                    import torch
                    if torch.cuda.is_available():
                        torch.cuda.empty_cache()
                except Exception:
                    pass
                self.emit({"type": "notice",
                           "message": "GPUメモリ不足のため最終候補の探索を省略しました"})
        self.emit({
            "type": "commit",
            "text": self.draft,
            "revision": self.revisions,
            "clips": self.clip_count,
            "reason": reason,
            "agreement_prefix": self.agreement_prefix,
        })
        self.committed += 1
        self.audio = np.empty(0, dtype=np.float32)
        self.clip_count = 0
        self.last_end_samples = None
        self.last_number = 0
        self.draft = ""
        self.agreement_prefix = ""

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
        stable_sentence = (
            self.draft and self.agreement_prefix == self.draft and
            self.draft[-1] in SENTENCE_END
        )
        if self.clip_count and (
            gap > MAX_CONTEXT_GAP_SAMPLES or
            (gap >= CONFIRMED_PAUSE_SAMPLES and stable_sentence) or
            self.clip_count >= MAX_ROLLING_CLIPS or
            self.audio.size + pause_samples + clip.size > MAX_ROLLING_SAMPLES
        ):
            reason = ("silence" if gap > MAX_CONTEXT_GAP_SAMPLES else
                      "local_agreement_pause" if gap >= CONFIRMED_PAUSE_SAMPLES and stable_sentence
                      else "bounded_rollover")
            self._commit(reason)
            pause_samples = 0

        if pause_samples:
            clip = np.concatenate((np.zeros(pause_samples, dtype=np.float32), clip))
        self.audio = np.concatenate((self.audio, clip))
        self.clip_count += 1
        self.last_end_samples = end_samples
        self.last_number = number
        if self.audio.size > MAX_ROLLING_SAMPLES:
            raise RuntimeError("ローリング認識のバッファが上限を超えました")
        self._recognize(reason="rolling", remaining=remaining)

    def finish(self) -> None:
        self._commit("recording_stop")
