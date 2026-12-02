"""Explicit, local-only Rumble model acquisition for Windows clients."""
from pathlib import Path

from paths import app_home, user_data_dir

MODEL_ID = "Reson8/Rumble-2-Flash"
MODEL_REVISION = "95bd5f9133a2398e5e48a98c089fe48e122bde97"
# The optional CTC head is not used by the existing Rumble inference path.
MODEL_FILES = {
    "added_tokens.json": 1639, "chat_template.jinja": 2963,
    "chat_template.json": 3053, "config.json": 2710,
    "generation_config.json": 162, "merges.txt": 1075910,
    "model.safetensors": 1017318776, "preprocessor_config.json": 356,
    "processor_config.json": 487, "special_tokens_map.json": 4264,
    "tokenizer.json": 7422837, "tokenizer_config.json": 13640,
    "vocab.json": 1961918,
}
MISSING_MODEL = "Rumble-2-Flashモデルが未取得です。画面のダウンロードボタンから取得してください。"


def cache_root() -> Path:
    return user_data_dir() / "hf_cache"


def download_dir() -> Path:
    return cache_root() / "rumble-2-flash"


def complete(directory: Path) -> bool:
    try:
        return all((directory / name).is_file() and (directory / name).stat().st_size == size
                   for name, size in MODEL_FILES.items())
    except OSError:
        return False


def resolved_dir() -> Path | None:
    # Retain existing bundled models and already downloaded HF snapshots.
    snapshot = cache_root() / "hub" / "models--Reson8--Rumble-2-Flash" / "snapshots" / MODEL_REVISION
    for candidate in (app_home() / "model", download_dir(), snapshot):
        if complete(candidate):
            return candidate
    return None


def download_rumble_model() -> Path:
    from huggingface_hub import snapshot_download

    existing = resolved_dir()
    if existing is not None:
        return existing
    destination = download_dir()
    destination.mkdir(parents=True, exist_ok=True)
    snapshot_download(MODEL_ID, revision=MODEL_REVISION, local_dir=str(destination),
                      allow_patterns=[*MODEL_FILES, "LICENSE", "README.md"])
    if not complete(destination):
        raise RuntimeError("Rumble-2-Flashのファイルが不足しているか、サイズが一致しません。再試行してください。")
    return destination
