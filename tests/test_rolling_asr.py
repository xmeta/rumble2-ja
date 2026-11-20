"""Bounded rolling ASR tests with deterministic Japanese corrections."""
from __future__ import annotations

import numpy as np
import pytest

import rolling_asr
from rolling_asr import RollingRecognizer, SAMPLE_RATE


class Engine:
    def __init__(self, answers):
        self.answers = list(answers)
        self.inputs = []

    def transcribe(self, audio, language):
        assert language == "ja"
        assert len(audio) <= rolling_asr.MAX_ROLLING_SAMPLES
        assert audio.dtype == np.float32
        self.inputs.append(audio.copy())
        return self.answers.pop(0)


def clip(seconds, amplitude):
    return np.full(int(SAMPLE_RATE * seconds), amplitude, dtype=np.float32)


def test_following_utterance_corrects_previous_text_without_duplicates():
    events = []
    engine = Engine(["今日は朝。", "今日はさ、えっとどうしようかな。"])
    r = RollingRecognizer(engine, "ja", events.append)
    first = clip(.75, .1)
    second = clip(1.1, .2)
    r.process(first, len(first), 1, 0)
    assert events[-1]["type"] == "partial" and events[-1]["text"] == "今日は朝。"
    assert events[-1]["revised"] is False
    r.process(second, len(first) + 6400 + len(second), 2, 0)
    assert events[-1]["type"] == "partial"
    assert events[-1]["revised"] is True
    assert events[-1]["text"] == "今日はさ、えっとどうしようかな。"
    # The second inference really includes both pieces of audio, not the text.
    assert (engine.inputs[1][:len(first)] == first).all()
    assert (engine.inputs[1][-len(second):] == second).all()
    assert np.allclose(engine.inputs[1][len(first):-len(second)], 0.0)
    r.finish()
    assert [e["type"] for e in events] == ["partial", "partial", "commit"]
    assert [e["text"] for e in events if e["type"] == "commit"] == [
        "今日はさ、えっとどうしようかな。"
    ]
    assert r.audio.size == 0


def test_rollover_commits_previous_window_without_rewriting_old_text():
    events = []
    engine = Engine(["仮1", "修正1と2", "修正1と2と3", "次の区間", "修正4と5"])
    r = RollingRecognizer(engine, "ja", events.append)
    end = 0
    for i in range(5):
        audio = clip(1, .1 + .05 * i)
        end += len(audio) + (3200 if i else 0)
        r.process(audio, end, i+1, 0)
        assert r.audio.size <= rolling_asr.MAX_ROLLING_SAMPLES
    r.finish()
    assert [e["type"] for e in events] == [
        "partial", "partial", "partial", "commit",
        "partial", "partial", "commit",
    ]
    assert [e["text"] for e in events if e["type"] == "commit"] == [
        "修正1と2と3", "修正4と5",
    ]


def test_overlong_gap_makes_earlier_speech_final():
    events=[]
    r=RollingRecognizer(Engine(["最初", "次"]), "ja", events.append)
    a=clip(.8, .1)
    r.process(a, len(a), 1, 0)
    r.process(a, len(a) + SAMPLE_RATE*9 + len(a), 2, 0)
    r.finish()
    assert [e["type"] for e in events] == ["partial","commit","partial","commit"]
    assert [e["text"] for e in events if e["type"] == "commit"] == ["最初", "次"]


def test_long_voice_limits_window_to_12_seconds():
    events=[]
    r=RollingRecognizer(Engine(["5秒", "10秒を再認識", "次の5秒"]), "ja", events.append)
    a=clip(5, .1)
    for i in range(3):
        r.process(a, (i+1)*len(a), i+1, 0)
    r.finish()
    assert [e["text"] for e in events if e["type"] == "commit"] == [
        "10秒を再認識", "次の5秒",
    ]
    assert len(r.audio) == 0


def test_partial_after_no_speech_does_not_duplicate():
    events=[]
    r=RollingRecognizer(Engine(["1回目"]), "ja", events.append)
    assert r.audio.size == 0
    r.finish()
    assert events == []
    r.process(clip(.5,.1), int(.5*SAMPLE_RATE), 1, 0)
    r.finish()
    r.finish()
    assert [e["type"] for e in events] == ["partial","commit"]


def test_invalid_or_overlapping_audio_is_rejected():
    events=[]
    r=RollingRecognizer(Engine(["初回"]), "ja", events.append)
    a=clip(.5,.1)
    with pytest.raises(ValueError):
        r.process(np.full(4, np.nan, dtype=np.float32), 4, 1, 0)
    r.process(a, len(a), 1, 0)
    with pytest.raises(ValueError):
        r.process(a, len(a)+100, 2, 0)
    with pytest.raises(ValueError):
        r.process(np.ones(rolling_asr.MAX_ROLLING_SAMPLES+1,dtype=np.float32),
                  rolling_asr.MAX_ROLLING_SAMPLES+1, 3, 0)
