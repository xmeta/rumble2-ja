"""Download only the pinned Haas dialogue ONNX model files."""
from pathlib import Path
from huggingface_hub import snapshot_download
from haas_engine import HAAS_REPO, HAAS_REVISION, HAAS_FILES

if __name__ == "__main__":
    snapshot_download(HAAS_REPO, revision=HAAS_REVISION,
                      local_dir=Path(__file__).resolve().parent / "haas_model",
                      allow_patterns=list(HAAS_FILES))
