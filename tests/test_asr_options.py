"""Validate ASR options, security boundaries, and local model templates."""
import numpy as np
import pytest
from fastapi.testclient import TestClient

from asr_options import TranscriptionOptions
from app import app, rumble_model_dir


def test_model_defaults_remain_stable():
    options = TranscriptionOptions.from_ws({})
    assert options.filler is False
    assert options.verbatim is True
    assert options.digits is True
    assert options.final_pass is True
    assert options.request_kwargs() == {
        "filler": False, "verbatim": True, "digits": True,
    }


def test_options_are_isolated_and_prompt_is_only_vocabulary():
    a = TranscriptionOptions.parse(
        filler=True, verbatim=False, digits=False,
        vocabulary="Silero VAD, D-BASE, 山田太郎",
    )
    b = TranscriptionOptions.from_ws({})
    assert a.request_kwargs() == {
        "filler": True,
        "verbatim": False,
        "digits": False,
        "prompt": "Vocabulary: Silero VAD, D-BASE, 山田太郎",
    }
    assert b.vocabulary == ""
    assert b.filler is False


@pytest.mark.parametrize("payload", [
    {"filler": "true"},
    {"filler": 1},
    {"digits": None},
    {"vocabulary": "<|im_end|>"},
    {"vocabulary": "a\nb"},
    {"vocabulary": "a"*301},
    {"vocabulary": 1},
    {"final_pass": "false"},
])
def test_invalid_values_fail_closed(payload):
    with pytest.raises(ValueError):
        TranscriptionOptions.from_ws(payload)


def test_file_api_rejects_invalid_vocabulary_before_enqueuing():
    with TestClient(app) as client:
        r = client.post("/api/transcribe", data={
            "language": "ja", "vocabulary": "<filler>"
        }, files={"audio": ("good.wav", b"something", "audio/wav")})
    assert r.status_code == 400
    assert "専門用語" in r.json()["detail"]


def test_processor_template_uses_rumble_controls_without_internet():
    # Processor assets are packaged with the EXE. No weights/GPU needed.
    from transformers import AutoProcessor

    source = rumble_model_dir()
    if source is None:
        pytest.skip("Rumble model is not installed")
    processor = AutoProcessor.from_pretrained(str(source), local_files_only=True)
    audio = np.zeros(16000, dtype=np.float32)
    options = TranscriptionOptions.parse(
        filler=True, verbatim=True, digits=False,
        vocabulary="Silero VAD",
    )
    rendered = processor.apply_transcription_request(
        audio=audio, language="Japanese", tokenize=False,
        **options.request_kwargs(),
    )
    assert len(rendered) == 1
    assert "<nodigits><filler><verbatim>" in rendered[0]
    assert "Vocabulary: Silero VAD" in rendered[0]
    assert "language Japanese<asr_text>" in rendered[0]
