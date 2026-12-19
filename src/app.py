"""Rumble-2-Flash Japanese local transcription server (WSL2 / Windows)."""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
import wave
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from asr_options import LANGUAGES, TranscriptionOptions
from paths import app_home, bundle_root
from security import (
    SECURITY_HEADERS,
    STATE_CHANGING_METHODS,
    is_allowed_fetch_site,
    is_allowed_host,
    is_allowed_origin,
)
from haas_engine import HaasEngine, HAAS_MODEL_ID, download_haas_model
from haas_v15_engine import HaasV15Engine, HAAS_V15_MODEL_ID, download_haas_v15
from noise_preprocess import INFERENCE_LOCK, download_voice_models, model_ready, reduce_file_chunk
from rumble_model import MODEL_ID, MISSING_MODEL, download_rumble_model, resolved_dir as rumble_model_dir

HAAS_ONNX_PROFILE = os.getenv("RUMBLE_PROFILE") == "haas-onnx"
JOB_TEMP_PREFIX = "rumble-haas-lite_" if HAAS_ONNX_PROFILE else "rumble_"

ROOT = bundle_root()
APP_HOME = app_home()
CHUNK_SECONDS = 24
MAX_AUDIO_SECONDS = 3 * 60 * 60
MAX_UPLOAD_BYTES = 512 * 1024 * 1024
MAX_QUEUE = 3
EXTENSIONS = {".wav", ".mp3", ".m4a", ".mp4", ".aac", ".ogg", ".opus", ".flac", ".webm", ".wma", ".mov", ".mkv"}
logger = logging.getLogger("rumble")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


class Cancelled(Exception):
    pass


@dataclass
class Job:
    id: str
    name: str
    language: str
    source: Path
    directory: Path
    options: TranscriptionOptions = field(default_factory=TranscriptionOptions)
    speaker: np.ndarray | None = field(default=None, repr=False)
    state: str = "queued"
    message: str = "処理待ち"
    progress: int = 0
    text: str = ""
    duration: float | None = None
    chunks_done: int = 0
    chunks_total: int = 0
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    cancelled: threading.Event = field(default_factory=threading.Event)

    def public(self) -> dict:
        return {
            "id": self.id, "name": self.name, "state": self.state,
            "message": self.message, "progress": self.progress,
            "text": self.text, "duration": self.duration,
            "chunks_done": self.chunks_done, "chunks_total": self.chunks_total,
            "error": self.error,
        }


jobs: dict[str, Job] = {}
jobs_lock = threading.Lock()
focus_lock = threading.Lock()
focus_tokens: dict[str, tuple[float, np.ndarray]] = {}
FOCUS_TTL_SECONDS = 300
in_flight_uploads = 0
live_gate = {"active": False}
worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="rumble")
model_lock = threading.Lock()
download_lock = threading.Lock()
model_download_state: dict = {
    "active": False,
    "target": None,
    "state": "idle",
    "message": "",
    "error": None,
}


class ModelEngine:
    def __init__(self) -> None:
        self.model = None
        self.processor = None
        self.device = "未起動"
        self.load_error = None

    def load(self) -> None:
        with model_lock:
            if self.model is not None:
                return
            source = rumble_model_dir()
            if source is None:
                raise RuntimeError(MISSING_MODEL)
            import torch
            from transformers import AutoModelForMultimodalLM, AutoProcessor

            preference = os.environ.get("RUMBLE_DEVICE", "auto").lower()
            if preference not in {"auto", "cuda", "cpu"}:
                raise ValueError("RUMBLE_DEVICE は auto / cuda / cpu のいずれかです")
            if preference == "cuda" and not torch.cuda.is_available():
                raise RuntimeError("CUDA が利用できません。RUMBLE_DEVICE=cpu に変更してください")
            use_cuda = preference != "cpu" and torch.cuda.is_available()
            device = "cuda" if use_cuda else "cpu"
            dtype = torch.float16 if use_cuda else torch.float32
            logger.info("Loading model %s on %s (%s)", MODEL_ID, device, dtype)
            self.processor = AutoProcessor.from_pretrained(str(source), local_files_only=True)
            try:
                model = AutoModelForMultimodalLM.from_pretrained(
                    str(source), dtype=dtype, attn_implementation="sdpa", local_files_only=True
                )
                self.model = model.to(device).eval()
                self.device = "NVIDIA GPU (FP16)" if use_cuda else "CPU (FP32)"
                logger.info("Model ready: %s", self.device)
            except Exception:
                self.model = None
                self.processor = None
                if use_cuda:
                    try:
                        torch.cuda.empty_cache()
                    except Exception:
                        pass
                raise

    def transcribe(self, audio: np.ndarray, language: str,
                   options: TranscriptionOptions | None = None,
                   *, verify: bool = False) -> str:
        self.load()
        import torch

        # The model's API accepts mono 16 kHz float32 NumPy audio.
        opts = options if options is not None else TranscriptionOptions()
        request = {"audio": audio, **opts.request_kwargs()}
        if LANGUAGES[language]:
            request["language"] = LANGUAGES[language]
        inputs = self.processor.apply_transcription_request(**request)
        inputs = inputs.to(self.model.device, dtype=self.model.dtype)
        with torch.inference_mode():
            # The optional final pass uses a distinct decoder search,
            # not an identical deterministic re-run of the same waveform.
            with INFERENCE_LOCK:
                output = self.model.generate(
                    **inputs, max_new_tokens=512, do_sample=False,
                    num_beams=2 if verify else 1,
                )
        generated = output[:, inputs["input_ids"].shape[-1]:]
        result = self.processor.decode(generated, return_format="transcription_only")
        return str(result[0]).strip() if result else ""


engine = ModelEngine()
haas_engine = HaasEngine(APP_HOME / "haas_model")
haas_v15_engine = HaasV15Engine(APP_HOME / "haas_v15" / "Haas-ja-v1.5-int8")


def select_engine(options: TranscriptionOptions, language: str):
    if HAAS_ONNX_PROFILE and (options.model != "haas_v15" or options.noise_reduction):
        raise ValueError("ONNX軽量候補はHaas-ja-v1.5のファイル認識のみです（ノイズ除去なし）")
    if options.model == "haas_v15":
        if language not in {"ja", "auto"}:
            raise ValueError("Haas-ja-v1.5は日本語専用です")
        return haas_v15_engine
    if options.model == "haas":
        if language not in {"ja", "auto"}:
            raise ValueError("Haasは日本語専用です")
        return haas_engine
    return engine


def select_live_engine(options: TranscriptionOptions, language: str):
    recognizer = select_engine(options, language)
    if options.model == "rumble" and recognizer.model is None and rumble_model_dir() is None:
        raise ValueError(MISSING_MODEL)
    return recognizer


def expire_focus_token(token: str, created: float) -> None:
    with focus_lock:
        entry = focus_tokens.get(token)
        if entry is not None and entry[0] == created:
            focus_tokens.pop(token, None)


def store_focus_token(token: str, speaker: np.ndarray) -> None:
    with focus_lock:
        now = time.monotonic()
        for old, (created, _) in list(focus_tokens.items()):
            if now - created >= FOCUS_TTL_SECONDS:
                focus_tokens.pop(old, None)
        if len(focus_tokens) >= 8:
            raise HTTPException(429, "話者登録の保留が多すぎます。後で再試行してください")
        focus_tokens[token] = (now, speaker)
        timer = threading.Timer(FOCUS_TTL_SECONDS, expire_focus_token, args=(token, now))
        timer.daemon = True
        timer.start()


def consume_focus_token(token: str, model: str) -> np.ndarray | None:
    """One-shot, in-memory voiceprint lookup. No audio or embedding is persisted."""
    if type(token) is not str:
        raise ValueError("Focusモードの指定が不正です")
    if not token:
        return None
    if model != "haas_v15" or len(token) != 32 or any(c not in "0123456789abcdef" for c in token):
        raise ValueError("Focusモードの指定が不正です")
    with focus_lock:
        now = time.monotonic()
        for old, (created, _) in list(focus_tokens.items()):
            if now - created > FOCUS_TTL_SECONDS:
                focus_tokens.pop(old, None)
        result = focus_tokens.pop(token, None)
    if result is None:
        raise ValueError("話者登録が見つからないか、有効期限が切れています。再登録してください")
    return result[1]


def convert_to_wav(source: Path, destination: Path,
                   sample_rate: int = 16000) -> tuple[int, float]:
    """Decode with ffmpeg into a standardized WAV; no shell invocation."""
    cmd = [
        os.environ.get("RUMBLE_FFMPEG", "ffmpeg"), "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-protocol_whitelist", "file",
        "-i", str(source), "-vn", "-ac", "1", "-ar", str(sample_rate),
        "-c:a", "pcm_s16le", str(destination),
    ]
    try:
        completed = subprocess.run(cmd, capture_output=True, text=True, timeout=360)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("音声変換がタイムアウトしました") from exc
    if completed.returncode != 0 or not destination.is_file():
        if completed.stderr:
            logger.warning("ffmpeg conversion failed: %s", completed.stderr[-500:].strip())
        raise ValueError("対応していない音声ファイル、または破損したファイルです")
    with wave.open(str(destination), "rb") as stream:
        sample_rate = stream.getframerate()
        duration = stream.getnframes() / sample_rate
        if stream.getnchannels() != 1 or stream.getsampwidth() != 2:
            raise ValueError("音声データの変換結果が不正です")
    if duration <= 0:
        raise ValueError("音声データが空です")
    if duration > MAX_AUDIO_SECONDS:
        raise ValueError("音声は3時間以内にしてください")
    return sample_rate, duration


def split_ranges(total_frames: int, sample_rate: int) -> list[tuple[int, int]]:
    """24-sec slices; search for low energy within +/- 1.5s by caller."""
    max_frames = int(CHUNK_SECONDS * sample_rate)
    return [(start, min(start + max_frames, total_frames))
            for start in range(0, total_frames, max_frames)]


def iter_audio_chunks(filename: Path) -> Iterator[np.ndarray]:
    """Stream WAV chunks rather than load an hours-long file into RAM."""
    with wave.open(str(filename), "rb") as stream:
        sr, frames = stream.getframerate(), stream.getnframes()
        for start, end in split_ranges(frames, sr):
            stream.setpos(start)
            data = stream.readframes(end - start)
            yield np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0


def run_job(job: Job) -> None:
    try:
        if job.cancelled.is_set():
            raise Cancelled()
        job.state, job.message, job.progress = "running", "音声形式を変換しています", 2
        wav = job.directory / "audio-16k.wav"
        rate = 48000 if job.options.noise_reduction else 16000
        if job.options.noise_reduction and not model_ready("offline"):
            raise ValueError("Inworld Voice Isolatorの録音向けモデルが見つかりません")
        _, job.duration = convert_to_wav(job.source, wav, sample_rate=rate)
        job.source.unlink(missing_ok=True)
        with wave.open(str(wav), "rb") as stream:
            job.chunks_total = len(split_ranges(stream.getnframes(), stream.getframerate()))
        job.message, job.progress = "モデルを読み込んでいます", 5
        recognizer = select_engine(job.options, job.language)
        recognizer.load()
        for i, audio in enumerate(iter_audio_chunks(wav)):
            if job.cancelled.is_set():
                raise Cancelled()
            job.message = f"文字起こし中：{i+1}/{job.chunks_total} 区間"
            if job.options.noise_reduction:
                job.message = f"ノイズ除去中：{i+1}/{job.chunks_total} 区間"
                audio = reduce_file_chunk(audio)
                if job.cancelled.is_set():
                    raise Cancelled()
                job.message = f"文字起こし中：{i+1}/{job.chunks_total} 区間"
            if job.options.model == "haas_v15":
                phrase = recognizer.transcribe(audio, job.language, job.options,
                                              speaker=job.speaker)
            else:
                phrase = recognizer.transcribe(audio, job.language, job.options)
            if phrase:
                job.text += ("\n" if job.text else "") + phrase
            job.chunks_done = i + 1
            job.progress = 5 + int(95 * (i + 1) / job.chunks_total)
        job.state, job.message, job.progress = "done", "完了", 100
    except Cancelled:
        job.state, job.message = "cancelled", "キャンセルしました"
    except Exception as exc:
        logger.exception("Transcription failed")
        error = str(exc)
        if "out of memory" in error.lower() or "cuda error" in error.lower():
            error += "\nGPUメモリが不足しています。他のGPUアプリを閉じるか、RUMBLE_DEVICE=cpu で起動してください。"
        job.state, job.message, job.error = "error", "失敗しました", error[:900]
    finally:
        job.speaker = None
        shutil.rmtree(job.directory, ignore_errors=True)


def cleanup_jobs() -> None:
    now = time.time()
    with jobs_lock:
        stale = [key for key, job in jobs.items() if job.state in {"done", "error", "cancelled"} and now - job.created_at > 3600]
        for key in stale:
            jobs.pop(key, None)


def cleanup_stale_temp_dirs(max_age_seconds: float = 86400.0) -> None:
    now = time.time()
    temp_root = Path(tempfile.gettempdir())
    try:
        for entry in temp_root.glob(JOB_TEMP_PREFIX + "*"):
            if not entry.is_dir():
                continue
            try:
                if now - entry.stat().st_mtime > max_age_seconds:
                    shutil.rmtree(entry, ignore_errors=True)
            except OSError:
                continue
    except OSError:
        pass


app = FastAPI(title="Rumble 日本語文字起こし", docs_url=None, redoc_url=None)
app.state.allowed_port = None


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    allowed_port = getattr(request.app.state, "allowed_port", None)
    if not is_allowed_host(request.headers.get("host"), allowed_port):
        return JSONResponse({"detail": "許可されていないHostヘッダーです"}, status_code=403)
    if request.method in STATE_CHANGING_METHODS:
        if not is_allowed_origin(request.headers.get("origin"), allowed_port):
            return JSONResponse({"detail": "接続元を確認できません"}, status_code=403)
        if not is_allowed_fetch_site(request.headers.get("sec-fetch-site")):
            return JSONResponse({"detail": "クロスサイトリクエストは許可されていません"}, status_code=403)
    response = await call_next(request)
    for header, value in SECURITY_HEADERS.items():
        response.headers.setdefault(header, value)
    return response


app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.get("/")
def home():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/favicon.ico")
def favicon():
    return FileResponse(ROOT / "static" / "icon.svg", media_type="image/svg+xml")


@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(ROOT / "static" / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/api/health")
def health(model: str = "rumble"):
    if HAAS_ONNX_PROFILE:
        model = "haas_v15"
    selected = {"haas": haas_engine, "haas_v15": haas_v15_engine}.get(model, engine)
    with download_lock:
        dl = dict(model_download_state)
    return {"ok": True, **({"profile": "haas-onnx"} if HAAS_ONNX_PROFILE else {}),
            "model": {"haas": HAAS_MODEL_ID, "haas_v15": HAAS_V15_MODEL_ID}.get(model, MODEL_ID),
            "device": selected.device,
            "model_loaded": selected.model is not None,
            "rumble_available": not HAAS_ONNX_PROFILE and rumble_model_dir() is not None,
            "haas_available": not HAAS_ONNX_PROFILE and haas_engine.available(),
            "haas_v15_available": haas_v15_engine.available(),
            "noise_reduction_available": not HAAS_ONNX_PROFILE and model_ready("offline") and model_ready("streaming"),
            "clear_available": not HAAS_ONNX_PROFILE and all((ROOT / "static" / "clear-assets" / f).is_file()
                                   for f in ("clear-studio.tflite", "ClearWeb.wasm", "clear-web.js")),
            "model_download": dl,
            "jobs": sum(j.state in {"queued", "running"} for j in jobs.values())}


@app.post("/api/models/haas_v15/focus")
async def enroll_haas_v15_focus(audio: UploadFile = File(...)):
    """Create a short-lived in-memory voiceprint; never save speaker audio."""
    suffix = Path((audio.filename or "").replace("\\", "/")).suffix.lower()
    if suffix not in EXTENSIONS:
        raise HTTPException(400, "対応していない話者登録用音声形式です")
    if not haas_v15_engine.available():
        raise HTTPException(409, "Haas-ja-v1.5モデルの取得が必要です")
    with jobs_lock:
        if live_gate["active"] or any(j.state in {"queued", "running"} for j in jobs.values()):
            raise HTTPException(409, "別の認識処理の終了後に話者登録してください")
    try:
        with tempfile.TemporaryDirectory(prefix=JOB_TEMP_PREFIX + "focus_") as temp:
            source = Path(temp) / ("speaker" + suffix)
            size = 0
            with source.open("wb") as stream:
                while chunk := await audio.read(1024 * 1024):
                    size += len(chunk)
                    if size > 16 * 1024 * 1024:
                        raise HTTPException(413, "話者登録音声は16MB以下にしてください")
                    stream.write(chunk)
            if not size:
                raise HTTPException(400, "話者登録音声が空です")
            wav = Path(temp) / "speaker-16k.wav"
            _, duration = convert_to_wav(source, wav)
            if not 0.5 <= duration <= 60.0:
                raise HTTPException(400, "話者登録には0.5～60秒の音声が必要です")
            with wave.open(str(wav), "rb") as stream:
                samples = np.frombuffer(stream.readframes(stream.getnframes()),
                                        dtype="<i2").astype(np.float32) / 32768.0
            speaker = haas_v15_engine.enroll(samples)
        token = uuid.uuid4().hex
        store_focus_token(token, speaker)
        return {"focus_token": token, "expires_in": FOCUS_TTL_SECONDS}
    finally:
        await audio.close()


def _run_model_download(name: str) -> None:
    try:
        if name == "haas":
            download_haas_model()
        elif name == "haas_v15":
            download_haas_v15()
        elif name == "inworld":
            download_voice_models()
        elif name == "rumble":
            download_rumble_model()
        with download_lock:
            model_download_state.update({
                "active": False,
                "state": "done",
                "message": f"{name} モデルの準備が完了しました",
                "error": None,
            })
    except Exception as exc:
        logger.exception("Model download failed: %s", name)
        with download_lock:
            model_download_state.update({
                "active": False,
                "state": "error",
                "message": "モデルのダウンロードに失敗しました",
                "error": str(exc)[:300],
            })


@app.post("/api/models/{name}/download", status_code=202)
def start_model_download(name: str):
    if HAAS_ONNX_PROFILE and name != "haas_v15":
        raise HTTPException(400, "ONNX軽量候補ではHaas-ja-v1.5のみ利用できます")
    if name not in {"rumble", "haas", "haas_v15", "inworld"}:
        raise HTTPException(400, "指定されたモデルはダウンロード対象外です")
    with download_lock:
        if model_download_state["active"]:
            raise HTTPException(409, "別のモデルをダウンロード中です。完了後に再試行してください")
        model_download_state.update({
            "active": True,
            "target": name,
            "state": "downloading",
            "message": f"{name} モデルをダウンロードしています…",
            "error": None,
        })
        snapshot = dict(model_download_state)
    threading.Thread(target=_run_model_download, args=(name,), name=f"dl-{name}", daemon=True).start()
    return snapshot


@app.post("/api/transcribe", status_code=202)
async def submit(audio: UploadFile = File(...), language: str = Form("ja"),
                 filler: bool = Form(False), verbatim: bool = Form(True),
                 digits: bool = Form(True), vocabulary: str = Form(""),
                 final_pass: bool = Form(True),
                 noise_reduction: bool = Form(False), model: str = Form("rumble"),
                 focus_token: str = Form("")):
    if language not in LANGUAGES:
        raise HTTPException(400, "言語設定が不正です")
    try:
        options = TranscriptionOptions.parse(
            filler=filler, verbatim=verbatim, digits=digits,
            vocabulary=vocabulary, final_pass=final_pass,
            noise_reduction=noise_reduction, model=model,
        )
        select_engine(options, language)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    filename = Path((audio.filename or "recording.webm").replace("\\", "/")).name[:120]
    if Path(filename).suffix.lower() not in EXTENSIONS:
        raise HTTPException(400, "対応する音声形式ではありません")
    global in_flight_uploads
    cleanup_jobs()
    with jobs_lock:
        if live_gate["active"]:
            raise HTTPException(409, "マイクのリアルタイム認識中です。停止後に音声ファイルを処理してください")
        active = sum(j.state in {"queued", "running"} for j in jobs.values())
        if active + in_flight_uploads >= MAX_QUEUE:
            raise HTTPException(429, "処理待ちが多いため、完了後に再試行してください")
        in_flight_uploads += 1
    directory = Path(tempfile.mkdtemp(prefix=JOB_TEMP_PREFIX))
    source = directory / ("source" + Path(filename).suffix.lower())
    try:
        size = 0
        with source.open("wb") as out:
            while chunk := await audio.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, "ファイルは512MB以下にしてください")
                out.write(chunk)
        if not size:
            raise HTTPException(400, "空のファイルです")
        if options.model == "rumble" and engine.model is None and rumble_model_dir() is None:
            raise HTTPException(409, MISSING_MODEL)
        try:
            speaker = consume_focus_token(focus_token, options.model)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        job = Job(id=uuid.uuid4().hex, name=filename, language=language,
                  source=source, directory=directory, options=options, speaker=speaker)
        with jobs_lock:
            if live_gate["active"]:
                raise HTTPException(409, "リアルタイム認識中はファイルを処理できません")
            active = sum(j.state in {"queued", "running"} for j in jobs.values())
            if active >= MAX_QUEUE:
                raise HTTPException(429, "処理待ちが多いため、完了後に再試行してください")
            jobs[job.id] = job
        try:
            worker.submit(run_job, job)
        except Exception:
            job.speaker = None
            with jobs_lock:
                jobs.pop(job.id, None)
            raise
        return {"job_id": job.id}
    except Exception:
        shutil.rmtree(directory, ignore_errors=True)
        raise
    finally:
        with jobs_lock:
            in_flight_uploads = max(0, in_flight_uploads - 1)
        await audio.close()


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "ジョブが見つかりません")
    return job.public()


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "ジョブが見つかりません")
    if job.state in {"running", "queued"}:
        job.cancelled.set()
        job.message = "キャンセルを要求しました（現在の区間終了後に停止）"
    return job.public()


# A single live capture session is mutually exclusive with queued file jobs.
if not HAAS_ONNX_PROFILE:
    from live import install_live_routes
    install_live_routes(app, engine, jobs, jobs_lock, live_gate,
                        select_engine=select_live_engine, consume_focus=consume_focus_token)
