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
        self.verifications = []
        self.latest = ""

    def transcribe(self, audio, language, options=None, *, verify=False):
        assert language == "ja"
        assert len(audio) <= rolling_asr.MAX_ROLLING_SAMPLES
        assert audio.dtype == np.float32
        self.inputs.append(audio.copy())
        self.verifications.append(verify)
        self.latest = self.answers.pop(0) if self.answers else self.latest
        return self.latest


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
    assert [e["type"] for e in events] == ["partial", "partial", "partial", "commit"]
    assert [e["text"] for e in events if e["type"] == "commit"] == [
        "今日はさ、えっとどうしようかな。"
    ]
    assert r.audio.size == 0
    assert engine.verifications == [False, False, True]


def test_rollover_commits_previous_window_without_rewriting_old_text():
    events = []
    answers = ["仮1", "修正1と2", "修正1と2と3", "修正1から4",
               "修正1から5", "修正1から5", "第6"]
    engine = Engine(answers)
    r = RollingRecognizer(engine, "ja", events.append)
    end = 0
    for i in range(6):
        audio = clip(1, .1 + .05 * i)
        end += len(audio) + (3200 if i else 0)
        r.process(audio, end, i+1, 0)
        assert r.audio.size <= rolling_asr.MAX_ROLLING_SAMPLES
    r.finish()
    assert [e["text"] for e in events if e["type"] == "commit"] == [
        "修正1から5", "第6",
    ]
    assert len([e for e in events if e["type"]=="partial"]) == 7
    assert engine.verifications == [False]*5 + [True,False]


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
    r=RollingRecognizer(Engine(["5秒", "10秒を再認識", "10秒を再認識", "次の5秒"]), "ja", events.append)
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

def test_agreement_only_marks_completed_sentences_not_fragments():
    assert rolling_asr.agreement_sentence_prefix("今日は朝。","今日はさ、") == ""
    assert rolling_asr.agreement_sentence_prefix("昨日は晴れ。今日が朝。","昨日は晴れ。今日はさ、") == "昨日は晴れ。"
    assert rolling_asr.agreement_sentence_prefix("本当かな。", "本当かな。続き") == "本当かな。"


def test_strong_pause_commits_only_after_two_agreeing_sentence_hypotheses():
    events=[]
    engine=Engine(["昨日は晴れ。","昨日は晴れ。","昨日は晴れ。","今日です。"])
    r=RollingRecognizer(engine,"ja",events.append)
    a=clip(.6,.1)
    r.process(a,len(a),1,0)
    r.process(a,len(a)*2+int(.7*SAMPLE_RATE),2,0)
    assert r.agreement_prefix=="昨日は晴れ。"
    r.process(a,len(a)*3+int(3.2*SAMPLE_RATE),3,0)
    assert [e.get("reason") for e in events if e["type"]=="commit"] == ["local_agreement_pause"]
    assert events[-1]["type"]=="partial"


def test_no_agreement_does_not_commit_on_short_pause():
    events=[]
    engine=Engine(["今日は朝。","今日はさ、","今日はさ、どうするかな。"])
    r=RollingRecognizer(engine,"ja",events.append)
    a=clip(.6,.1)
    r.process(a,len(a),1,0)
    r.process(a,len(a)*2+int(.7*SAMPLE_RATE),2,0)
    r.process(a,len(a)*3+int(3.2*SAMPLE_RATE),3,0)
    assert not any(e["type"]=="commit" for e in events)
    assert r.clip_count==3
