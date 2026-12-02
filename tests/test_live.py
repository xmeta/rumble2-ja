"""Silero VAD and local microphone socket tests without external downloads."""
import numpy as np
import pytest
from fastapi.testclient import TestClient

import live
from app import app, engine, jobs_lock, live_gate
from speech_vad import MAX_SEGMENT_SAMPLES, SAMPLE_RATE, WINDOW_SIZE, SileroSpeechSegmenter


class FakeVAD:
    def reset_states(self):
        self.calls = 0

    def __call__(self, frame, sample_rate):
        assert sample_rate == 16000 and frame.numel() == 512
        self.calls += 1
        # Deterministic confidence; not energy-based segmentation under test.
        return np.float32(0.95 if np.max(np.abs(frame.numpy())) > 0.02 else 0.06)


class FakeEngine:
    def __init__(self):
        self.calls = 0

    def load(self):
        return None

    def transcribe(self, audio, language, options=None, *, verify=False):
        assert language == "ja"
        assert audio.dtype == np.float32
        assert len(audio) > 1600
        self.calls += 1
        return "今日はいい天気です。"


@pytest.fixture(autouse=True)
def fake_rumble_availability(monkeypatch):
    # Live unit tests mock inference and do not require the actual model weights.
    import app as server
    monkeypatch.setattr(server, "rumble_model_dir", lambda: server.APP_HOME / "model")


def speech(seconds, rate=SAMPLE_RATE, amplitude=.12):
    t = np.arange(int(rate * seconds), dtype=np.float32) / rate
    return np.sin(2*np.pi*350*t)*amplitude


def add_audio(segmenter, audio):
    clips = []
    for start in range(0, len(audio), 4096):
        clips.extend(segmenter.feed(audio[start:start+4096]))
    clips.extend(segmenter.flush())
    return clips


def test_silero_suppresses_long_silence_without_unbounded_buffer():
    vad = SileroSpeechSegmenter(FakeVAD())
    clips = add_audio(vad, np.zeros(16000*30, dtype=np.float32))
    assert clips == []
    assert vad.total_samples == 16000*30
    assert vad.samples.size < 16000
    assert vad.model.calls > 0


def test_speech_segment_ends_after_quiet_and_preserves_preroll():
    vad = SileroSpeechSegmenter(FakeVAD())
    source = np.concatenate([np.zeros(4800,dtype=np.float32),speech(.6),
                             np.zeros(16000,dtype=np.float32)])
    clips = add_audio(vad, source)
    assert len(clips) == 1
    assert clips[0].end_samples >= 4800 + 9600
    assert len(clips[0].audio) > 9600
    assert np.max(np.abs(clips[0].audio)) > .10


def test_two_utterances_split_on_vad_silence():
    vad = SileroSpeechSegmenter(FakeVAD())
    audio = np.concatenate([speech(.8),np.zeros(16000,dtype=np.float32),
                            speech(.9),np.zeros(16000,dtype=np.float32)])
    clips=add_audio(vad,audio)
    assert len(clips)==2
    assert clips[0].end_samples < clips[1].end_samples
    assert np.max(np.abs(clips[1].audio)) > .1


def test_short_noise_does_not_trigger_asr():
    vad = SileroSpeechSegmenter(FakeVAD())
    audio=np.concatenate([speech(.032),np.zeros(16000,dtype=np.float32)])
    assert add_audio(vad,audio)==[]


def test_continuous_speech_is_bounded_and_no_audio_is_duplicated():
    vad=SileroSpeechSegmenter(FakeVAD())
    clips=add_audio(vad,speech(11.7))
    assert len(clips)==3
    assert all(len(c.audio)<=MAX_SEGMENT_SAMPLES + WINDOW_SIZE for c in clips)
    assert sum(map(lambda c:len(c.audio),clips)) >= int(11.5*SAMPLE_RATE)
    assert [c.end_samples for c in clips] == sorted(c.end_samples for c in clips)


def test_pending_audio_tail_and_state_reset():
    vad=SileroSpeechSegmenter(FakeVAD())
    clips=add_audio(vad,speech(.8))
    assert len(clips)==1
    assert clips[0].end_samples==int(.8*SAMPLE_RATE)
    empty=SileroSpeechSegmenter(FakeVAD())
    assert empty.flush()==[]


def test_websocket_stream_transcribes_without_physical_microphone(monkeypatch):
    monkeypatch.setattr(live,"SileroSpeechSegmenter",lambda:SileroSpeechSegmenter(FakeVAD()))
    client=TestClient(app)
    fake_engine=FakeEngine()
    monkeypatch.setattr(engine,"load",fake_engine.load)
    monkeypatch.setattr(engine,"transcribe",fake_engine.transcribe)
    data=np.concatenate([np.zeros(4000,dtype=np.float32), speech(.7),
                         np.zeros(17000,dtype=np.float32)])
    with client.websocket_connect("/api/live",headers={"origin":"http://127.0.0.1:18765"}) as ws:
        ws.send_json({"type":"start","language":"ja","sample_rate":16000})
        for i in range(0,len(data),4096):
            ws.send_bytes(data[i:i+4096].astype("<f4").tobytes())
        ws.send_json({"type":"stop"})
        msgs=[]
        while True:
            event=ws.receive_json()
            msgs.append(event)
            if event["type"] in {"finished","error"}:
                break
    assert msgs[-1]["type"]=="finished",msgs
    assert [m["text"] for m in msgs if m["type"]=="partial"] == ["今日はいい天気です。"]
    assert [m["text"] for m in msgs if m["type"]=="commit"] == ["今日はいい天気です。"]
    assert fake_engine.calls==1
    assert not live_gate["active"]


def test_websocket_silent_audio_does_not_call_asr(monkeypatch):
    monkeypatch.setattr(live,"SileroSpeechSegmenter",lambda:SileroSpeechSegmenter(FakeVAD()))
    fake_engine=FakeEngine()
    monkeypatch.setattr(engine,"load",fake_engine.load)
    monkeypatch.setattr(engine,"transcribe",fake_engine.transcribe)
    with TestClient(app).websocket_connect("/api/live") as ws:
        ws.send_json({"type":"start","language":"ja","sample_rate":48000})
        packet=np.zeros(4096,dtype="<f4").tobytes()
        for i in range(60): ws.send_bytes(packet)
        ws.send_json({"type":"stop"})
        events=[]
        while True:
            event=ws.receive_json()
            events.append(event)
            if event["type"] in {"finished","error"}:break
    assert events[-1]["type"]=="finished",events
    assert fake_engine.calls==0
    assert not live_gate["active"]


def test_invalid_audio_rejected(monkeypatch):
    monkeypatch.setattr(live,"SileroSpeechSegmenter",lambda:SileroSpeechSegmenter(FakeVAD()))
    stream=live.LiveStream(16000,"ja",FakeEngine(),lambda _:None)
    with pytest.raises(live.LiveError):stream.append_bytes(np.array([np.nan],dtype="<f4").tobytes())
    with pytest.raises(live.LiveError):stream.append_bytes(b"\x00")
    with pytest.raises(live.LiveError):stream.append_bytes(np.zeros(32000,dtype="<f4").tobytes())


def test_file_upload_rejected_while_microphone_active():
    client=TestClient(app)
    with jobs_lock:live_gate["active"]=True
    try:
        response=client.post("/api/transcribe",data={"language":"ja"},
            files={"audio":("x.wav",b"junk","audio/wav")})
        assert response.status_code==409
    finally:
        with jobs_lock:live_gate["active"]=False


def test_real_silero_rejects_stationary_noise():
    # A noisy microphone used to trigger the RMS-only fallback recognizer.
    noise = np.random.default_rng(23).normal(0, 0.018, 16000 * 9).astype(np.float32)
    assert add_audio(SileroSpeechSegmenter(), noise) == []

def test_live_revises_earlier_japanese_with_next_utterance(monkeypatch):
    monkeypatch.setattr(live, "SileroSpeechSegmenter", lambda: SileroSpeechSegmenter(FakeVAD()))
    texts = iter(["今日は朝。", "今日はさ、えっとどうしようかな。"])
    received_audio = []

    def transcribe(audio, language, options=None, *, verify=False):
        received_audio.append(audio.copy())
        return next(texts, "今日はさ、えっとどうしようかな。")

    monkeypatch.setattr(engine, "load", lambda: None)
    monkeypatch.setattr(engine, "transcribe", transcribe)
    data = np.concatenate([
        speech(.75), np.zeros(16000, dtype=np.float32),
        speech(.8), np.zeros(16000, dtype=np.float32),
    ])
    with TestClient(app).websocket_connect("/api/live") as ws:
        ws.send_json({"type":"start", "language":"ja", "sample_rate":16000})
        for pos in range(0,len(data),4096):
            ws.send_bytes(data[pos:pos+4096].astype("<f4").tobytes())
        ws.send_json({"type":"stop"})
        messages = []
        while True:
            msg = ws.receive_json()
            messages.append(msg)
            if msg["type"] in {"finished", "error"}:
                break

    assert messages[-1]["type"] == "finished", messages
    revisions = [m for m in messages if m["type"] == "partial"]
    commits = [m for m in messages if m["type"] == "commit"]
    assert [m["text"] for m in revisions] == [
        "今日は朝。", "今日はさ、えっとどうしようかな。", "今日はさ、えっとどうしようかな。",
    ]
    assert revisions[1]["revised"] is True
    assert len(received_audio[1]) > len(received_audio[0])
    assert len(received_audio) == 3
    assert [m["text"] for m in commits] == ["今日はさ、えっとどうしようかな。"]
    assert not live_gate["active"]


def test_forced_vad_split_short_final_tail_is_preserved():
    detector = SileroSpeechSegmenter(FakeVAD())
    # Shortly after a five-second forced split, the user stops talking.
    clips = add_audio(detector, speech(5.08))
    assert len(clips) == 2
    assert clips[1].end_samples == round(5.08 * 16000)
    assert sum(len(c.audio) for c in clips) == round(5.08 * 16000)


def test_live_noise_toggle_preprocesses_48k_before_vad(monkeypatch):
    from scipy.signal import resample_poly
    monkeypatch.setattr(live, "SileroSpeechSegmenter",
                        lambda: SileroSpeechSegmenter(FakeVAD()))
    monkeypatch.setattr(live, "model_ready", lambda mode: True)
    events=[]
    class FakeReducer:
        def __init__(self):
            self.packets=[]
            self.flushed=False
            events.append("init")
        def push(self, audio):
            self.packets.append(len(audio))
            events.append("push")
            return resample_poly(audio, 1, 3).astype(np.float32)
        def flush(self):
            self.flushed=True
            events.append("flush")
            return np.empty(0,dtype=np.float32)
    monkeypatch.setattr(live,"LiveNoiseReducer",FakeReducer)
    monkeypatch.setattr(engine,"load",lambda: None)
    received=[]
    def transcribe(audio, language, options=None, *, verify=False):
        received.append((len(audio), options.noise_reduction, verify))
        return "こんにちは。"
    monkeypatch.setattr(engine,"transcribe",transcribe)

    audio=np.concatenate([
        speech(.8,rate=48000),np.zeros(48000,dtype=np.float32),
    ])
    with TestClient(app).websocket_connect("/api/live") as ws:
        ws.send_json({
            "type":"start","language":"ja","sample_rate":48000,
            "noise_reduction":True, "final_pass":False,
        })
        for i in range(0,len(audio),4096):
            ws.send_bytes(audio[i:i+4096].astype("<f4").tobytes())
        ws.send_json({"type":"stop"})
        messages=[]
        while True:
            event=ws.receive_json()
            messages.append(event)
            if event["type"] in {"finished","error"}:
                break
    assert messages[-1]["type"]=="finished",messages
    assert events[0]=="init"
    assert "push" in events and "flush" in events
    assert received and all(x[1] is True for x in received)
    assert [m["text"] for m in messages if m["type"]=="commit"]==["こんにちは。"]


def test_noise_switch_rejects_wrong_capture_rate_without_gpu(monkeypatch):
    monkeypatch.setattr(live, "model_ready", lambda mode: True)
    with TestClient(app).websocket_connect("/api/live") as ws:
        ws.send_json({"type":"start","language":"ja","sample_rate":16000,
                      "noise_reduction":True})
        message=ws.receive_json()
    assert message["type"]=="error"
    assert "48 kHz" in message["message"]

def test_live_noise_falls_back_to_raw_when_cleaned_vad_misses_voice(monkeypatch):
    """Never produce an empty transcript when raw VAD sees real voice."""
    monkeypatch.setattr(live, "SileroSpeechSegmenter",
                        lambda: SileroSpeechSegmenter(FakeVAD()))
    monkeypatch.setattr(live, "model_ready", lambda _: True)

    from scipy.signal import resample_poly

    class SuppressingReducer:
        def push(self, audio):
            return np.zeros_like(resample_poly(audio, 1, 3), dtype=np.float32)
        def flush(self):
            # Regression: the worker must not finish while flush is running.
            import time
            time.sleep(.25)
            return np.empty(0, dtype=np.float32)

    monkeypatch.setattr(live, "LiveNoiseReducer", SuppressingReducer)
    monkeypatch.setattr(engine, "load", lambda: None)
    seen = []
    def transcribe(audio, language, options=None, *, verify=False):
        seen.append(audio.copy())
        return "今日はいい天気です。"
    monkeypatch.setattr(engine, "transcribe", transcribe)

    audio = np.concatenate((speech(.8, rate=48000),
                            np.zeros(48000, dtype=np.float32)))
    with TestClient(app).websocket_connect("/api/live") as ws:
        ws.send_json({"type": "start", "language": "ja",
                      "sample_rate": 48000, "noise_reduction": True,
                      "final_pass": False})
        for i in range(0, len(audio), 4096):
            ws.send_bytes(audio[i:i+4096].astype("<f4").tobytes())
        ws.send_json({"type": "stop"})
        events = []
        while True:
            message = ws.receive_json()
            events.append(message)
            if message["type"] in ("finished", "error"):
                break
    assert events[-1]["type"] == "finished", events
    assert any("元音声" in e.get("message", "") for e in events)
    assert [e["text"] for e in events if e["type"] == "commit"] == ["今日はいい天気です。"]
    assert seen and np.max(np.abs(seen[0])) > .05
