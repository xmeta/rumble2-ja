"""Real GPU/offline pipeline smoke test: original vs optional Inworld preprocessing."""
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parents[2] / 'src'))
import os
import time
import wave
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"

from app import engine
from noise_preprocess import reduce_file_chunk, LiveNoiseReducer
from asr_options import TranscriptionOptions

filename=Path(__file__).resolve().parents[2]/"testdata"/"short-ja.wav"
with wave.open(str(filename),"rb") as f:
    assert f.getframerate()==16000
    audio=np.frombuffer(f.readframes(f.getnframes()),dtype="<i2").astype(np.float32)/32768
audio48=resample_poly(audio,3,1).astype(np.float32)
options=TranscriptionOptions.parse(noise_reduction=True,filler=True)
t=time.monotonic()
engine.load()
print("GPU_READY",engine.device,flush=True)
reference=engine.transcribe(audio,"ja")
print("BASELINE",repr(reference),flush=True)
filtered=reduce_file_chunk(audio48)
print("ISOLATED_FILE_AUDIO",len(filtered),"s",round(time.monotonic()-t,2),flush=True)
processed=engine.transcribe(filtered,"ja",options)
print("ISOLATED_FILE_TEXT",repr(processed),flush=True)
assert processed.strip(),"Empty noise-reduced recognition"
stream=LiveNoiseReducer()
chunks=[]
for i in range(0,len(audio48),4096):
    chunks.append(stream.push(audio48[i:i+4096]))
chunks.append(stream.flush())
assert sum(map(len,chunks))==len(audio)
live_audio=np.concatenate(chunks)
live_text=engine.transcribe(live_audio,"ja",options)
print("ISOLATED_LIVE_TEXT",repr(live_text),flush=True)
assert live_text.strip(),"Empty realtime noise-reduced recognition"
print("ISOLATED_ASR_OK",round(time.monotonic()-t,2),flush=True)
