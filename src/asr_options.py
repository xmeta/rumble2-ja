"""Validated, session-local options for the bundled Rumble ASR chat template.

A vocabulary hint is only a word list, never an arbitrary chat template.
Preserve the model's existing default flags unless explicitly configured.
"""
from __future__ import annotations

from dataclasses import dataclass

MAX_VOCABULARY_CHARS = 300
LANGUAGES = {
    "auto": None,
    "ja": "Japanese",
    "en": "English",
    "zh": "Chinese",
    "ko": "Korean",
}


@dataclass(frozen=True)
class TranscriptionOptions:
    filler: bool = False
    verbatim: bool = True
    digits: bool = True
    vocabulary: str = ""
    final_pass: bool = True
    noise_reduction: bool = False
    model: str = "rumble"

    @classmethod
    def parse(cls, *, filler: bool = False, verbatim: bool = True,
              digits: bool = True, vocabulary: str = "",
              final_pass: bool = True,
              noise_reduction: bool = False, model: str = "rumble") -> "TranscriptionOptions":
        if any(type(option) is not bool for option in
               (filler, verbatim, digits, final_pass, noise_reduction)):
            raise ValueError("認識オプションが不正です")
        if model not in ("rumble", "haas", "haas_v15"):
            raise ValueError("認識モデルが不正です")
        if not isinstance(vocabulary, str):
            raise ValueError("専門用語リストが文字列ではありません")
        vocabulary = vocabulary.strip()
        if len(vocabulary) > MAX_VOCABULARY_CHARS:
            raise ValueError("専門用語は300文字以内にしてください")
        if any(ord(char) < 32 or char in "<>" for char in vocabulary):
            raise ValueError("専門用語に制御文字やタグは使用できません")
        return cls(filler=filler, verbatim=verbatim, digits=digits,
                   vocabulary=vocabulary, final_pass=final_pass,
                   noise_reduction=noise_reduction, model=model)

    @classmethod
    def from_ws(cls, request: dict) -> "TranscriptionOptions":
        return cls.parse(**{field: request.get(field, getattr(cls, field))
                            for field in ("filler", "verbatim", "digits",
                                          "vocabulary", "final_pass",
                                          "noise_reduction", "model")})

    def request_kwargs(self) -> dict:
        options = {
            "filler": self.filler,
            "verbatim": self.verbatim,
            "digits": self.digits,
        }
        if self.vocabulary:
            options["prompt"] = "Vocabulary: " + self.vocabulary
        return options
