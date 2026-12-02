"""Download only the pinned Haas dialogue ONNX model files."""
from pathlib import Path
from haas_engine import download_haas_model

if __name__ == "__main__":
    download_haas_model(Path(__file__).resolve().parent / "haas_model")
