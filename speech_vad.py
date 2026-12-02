"""Offline Silero VAD streaming segmenter (16 kHz mono PCM).

Runs the bundled Silero TorchScript model on CPU in 512-sample frames, maintaining
its recurrent state through a microphone session. Speech starts with pre-roll and
finishes after sustained non-speech. There is a hard 5-second ASR window limit.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

import numpy as np

SAMPLE_RATE = 16000
WINDOW_SIZE = 512
START_THRESHOLD = 0.50
END_THRESHOLD = 0.35
PRE_ROLL_SAMPLES = int(0.20 * SAMPLE_RATE)
END_SILENCE_SAMPLES = int(0.42 * SAMPLE_RATE)
MIN_VOICED_FRAMES = 3   # 96 ms of positive detection
MAX_SEGMENT_SAMPLES = int(5.0 * SAMPLE_RATE)
MAX_BUFFER_SAMPLES = MAX_SEGMENT_SAMPLES + SAMPLE_RATE
DEFAULT_MODE = "silero"


@dataclass
class SpeechClip:
    audio: np.ndarray
    end_samples: int


class SileroSpeechSegmenter:
    """Streaming, per-session Silero VAD state, without network model downloads.

    The model is packaged with the application and must not be shared across
    sessions: its recurrent internal state belongs to the current audio stream.
    """

    def __init__(self, model=None):
        if model is None:
            # The wheel embeds its TorchScript model; PyInstaller collects its
            # data directory. Never call torch.hub or download at application use.
            from silero_vad import load_silero_vad
            model = load_silero_vad(onnx=False)
        self.model = model
        self.model.reset_states()
        self.samples = np.empty(0, dtype=np.float32)
        self.sample_origin = 0
        self.total_samples = 0
        self.frame_input = np.empty(0, dtype=np.float32)
        self.frame_cursor = 0
        self.active = False
        self.start_sample = 0
        self.silence_start: int | None = None
        self.voiced_frames = 0
        self.in_continuation = False

    def _trim(self, before: int) -> None:
        before = min(before, self.total_samples)
        if before <= self.sample_origin:
            return
        count = before - self.sample_origin
        self.samples = self.samples[count:].copy()
        self.sample_origin = before

    def _emit(self, end: int) -> SpeechClip:
        if end <= self.start_sample:
            raise RuntimeError("音声区間の範囲が不正です")
        if self.start_sample < self.sample_origin or end > self.total_samples:
            raise RuntimeError("音声バッファの範囲が不正です")
        clip = self.samples[self.start_sample-self.sample_origin:
                            end-self.sample_origin].copy()
        self._trim(end)
        return SpeechClip(audio=clip, end_samples=end)

    def _process_frame(self, frame: np.ndarray, frame_start: int) -> SpeechClip | None:
        import torch
        with torch.inference_mode():
            probability = float(self.model(torch.from_numpy(frame.copy()), SAMPLE_RATE).item())
        if not np.isfinite(probability):
            raise RuntimeError("Silero VAD の検出値が不正です")

        frame_end = frame_start + WINDOW_SIZE
        if probability >= START_THRESHOLD:
            if not self.active:
                self.active = True
                self.start_sample = max(self.sample_origin, frame_start-PRE_ROLL_SAMPLES)
                self.voiced_frames = 0
                self.in_continuation = False
            self.voiced_frames += 1
            self.silence_start = None
        elif self.active and probability < END_THRESHOLD:
            if self.silence_start is None:
                self.silence_start = frame_start
            if frame_end - self.silence_start >= END_SILENCE_SAMPLES:
                complete = self.voiced_frames >= MIN_VOICED_FRAMES or self.in_continuation
                clip = self._emit(frame_end) if complete else None
                self.active = False
                self.silence_start = None
                self.voiced_frames = 0
                self.in_continuation = False
                self._trim(frame_end-PRE_ROLL_SAMPLES)
                return clip
        elif self.active:
            # A confidence value between END and START sustains the utterance.
            self.silence_start = None

        if self.active and frame_end-self.start_sample >= MAX_SEGMENT_SAMPLES:
            # Speech without a pause: guarantee bounded ASR windows. Follow-up
            # frames continue the utterance without introducing duplicate audio.
            clip = self._emit(frame_end)
            self.active = True
            self.start_sample = frame_end
            self.in_continuation = True
            self.voiced_frames = 0
            self.silence_start = None
            return clip
        if not self.active:
            self._trim(frame_end-PRE_ROLL_SAMPLES)
        return None

    def feed(self, audio: np.ndarray) -> list[SpeechClip]:
        """Append 16k float32 samples; each clip contains speech and short padding."""
        audio = np.asarray(audio, dtype=np.float32)
        if audio.ndim != 1 or not np.isfinite(audio).all():
            raise ValueError("VADへ渡された音声が不正です")
        if audio.size > SAMPLE_RATE:
            raise ValueError("VADの入力は1秒以内にしてください")
        if not audio.size:
            return []
        self.samples = np.concatenate((self.samples, audio))
        self.frame_input = np.concatenate((self.frame_input, audio))
        self.total_samples += len(audio)
        segments: list[SpeechClip] = []
        while self.frame_input.size >= WINDOW_SIZE:
            frame = self.frame_input[:WINDOW_SIZE]
            self.frame_input = self.frame_input[WINDOW_SIZE:]
            event = self._process_frame(frame, self.frame_cursor)
            self.frame_cursor += WINDOW_SIZE
            if event is not None:
                segments.append(event)
        if len(self.samples) > MAX_BUFFER_SAMPLES:
            raise RuntimeError("Silero VADの音声バッファが上限を超えました")
        return segments

    def flush(self) -> list[SpeechClip]:
        """Finish the final utterance without running ASR on silence alone."""
        if not self.active:
            return []
        if self.voiced_frames < MIN_VOICED_FRAMES and not self.in_continuation:
            return []
        if self.total_samples <= self.start_sample:
            return []
        result = self._emit(self.total_samples)
        self.active = False
        self.frame_input = np.empty(0, dtype=np.float32)
        return [result]
