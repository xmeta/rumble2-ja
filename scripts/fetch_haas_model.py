"""Download only the pinned Haas dialogue ONNX model files."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from haas_engine import download_haas_model

if __name__ == "__main__":
    download_haas_model(ROOT / "haas_model")
