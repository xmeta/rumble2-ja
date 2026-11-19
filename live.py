"""Bounded microphone streaming for local, sequential Japanese ASR.

The recognizer operates on short windows; this is near-real-time chunked
recognition, not token-level streaming. No network or cloud audio transport.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import queue
import threading
import time
from dataclasses import dataclass
from typing import Callable

import numpy as np
from fastapi import WebSocket
from scipy.signal import resample_poly
from starlette.websockets import WebSocketDisconnect

logger = logging.getLogger("rumble.live")
FRAME_MS = 20
SILENCE_MS = 420
MIN_SEG_SEC = 1.4
TARGET_SEC = 3.0
MAX_SEG_SEC = 5.0
MAX_PENDING_SEGMENTS = 8
MAX_PACKET_SEC = 1.0
MAX_BUFFER_SEC = 7.0
MAX_SESSION_SEC = 3 * 3600
SILENCE_RMS = 0.007
SILENT_WINDOW_RMS = 0.003
MIN_FINAL_SEC = 0.45


class LiveError(Exception):
    """Protocol, resource, or queue error visible to the client."""


def resample_pcm(audio: np.ndarray, sample_rate: int) -> np.ndarray:
    if sample_rate == 16000:
        return np.asarray(audio, dtype=np.float32)
    divisor = math.gcd(sample_rate, 16000)
    return resample_poly(audio, 16000 // divisor, sample_rate // divisor).astype(np.float32)


def silent(audio: np.ndarray) -> bool:
    if not len(audio):
        return True
    return float(np.sqrt(np.mean(np.square(audio, dtype=np.float64)))) < SILENT_WINDOW_RMS


def choose_cut(audio: np.ndarray, sample_rate: int, final: bool = False) -> int:
    """Choose a near-silence cutoff. 0 means: wait for more microphone audio."""
    n = len(audio)
    minimum = int(MIN_SEG_SEC * sample_rate)
    target = int(TARGET_SEC * sample_rate)
    maximum = int(MAX_SEG_SEC * sample_rate)
    if final:
        return n if n >= int(MIN_FINAL_SEC * sample_rate) else 0
    if n < minimum:
        return 0
    # Silence after speech: emit a shorter completed utterance.
    quiet_len = int(SILENCE_MS * sample_rate / 1000)
    if n >= minimum + quiet_len:
        recent = audio[-quiet_len:]
        early = audio[:-quiet_len]
        if silent(recent) and not silent(early):
            return n
    if n < target:
        return 0
    if n < maximum:
        # If last ~0.4s is quiet, stop naturally rather than chopping a word.
        quiet_len = int(SILENCE_MS * sample_rate / 1000)
        if silent(audio[-quiet_len:]):
            return n
        return 0
    # Hard cap for continuous speech. Prefer the quietest 20ms frame near the end.
    end = min(n, maximum)
    frm = max(int(3.8 * sample_rate), end - int(0.9 * sample_rate))
    step = max(1, int(FRAME_MS * sample_rate / 1000))
    best = end
    best_rms = float("inf")
    for pos in range(frm, end - step + 1, step):
        rms = float(np.mean(np.square(audio[pos:pos + step], dtype=np.float64)))
        if rms < best_rms:
            best_rms, best = rms, pos + step
    return best


@dataclass
class Segment:
    audio: np.ndarray
    number: int
    end_seconds: float


class LiveStream:
    """One mic session with bounded backlog and a single inference thread."""

    def __init__(self, sample_rate: int, language: str, engine: object,
                 emit: Callable[[dict], None]):
        if sample_rate < 8000 or sample_rate > 96000:
            raise LiveError("サンプルレートが対応範囲外です（8～96 kHz）")
        self.sample_rate = sample_rate
        self.language = language
        self.engine = engine
        self.emit = emit
        self.buffer = np.empty(0, dtype=np.float32)
        self.pending: queue.Queue[Segment] = queue.Queue(maxsize=MAX_PENDING_SEGMENTS)
        self.total_samples = 0
        self.consumed_samples = 0
        self.segments_enqueued = 0
        self.segments_done = 0
        self.stopping = False
        self.cancelled = threading.Event()
        self.finished = threading.Event()
        self.worker: threading.Thread | None = None

    def start(self) -> None:
        if self.worker is not None:
            raise LiveError("すでに録音中です")
        self.worker = threading.Thread(target=self._run, name="rumble-live", daemon=True)
        self.worker.start()

    def _enqueue(self, raw: np.ndarray) -> None:
        if silent(raw):
            self.emit({"type": "silence", "seconds": round(len(raw) / self.sample_rate, 2)})
            return
        segment = Segment(audio=resample_pcm(raw, self.sample_rate),
                          number=self.segments_enqueued + 1,
                          end_seconds=round(self.consumed_samples / self.sample_rate, 2))
        try:
            self.pending.put_nowait(segment)
        except queue.Full:
            raise LiveError("認識処理が録音に追いついていません。録音を終了して結果を保存してください。")
        self.segments_enqueued += 1
        if self.pending.qsize() >= 2:
            self.emit({"type": "lag", "queued": self.pending.qsize(),
                       "message": "推論待ちが発生しています。音声を保持して順次認識します。"})

    def append_bytes(self, payload: bytes) -> None:
        if self.stopping or self.cancelled.is_set():
            raise LiveError("録音は終了しています")
        if not payload or len(payload) % 4 != 0:
            raise LiveError("PCM形式が不正です")
        if len(payload) > self.sample_rate * 4 * MAX_PACKET_SEC:
            raise LiveError("1回の音声データが大きすぎます")
        audio = np.frombuffer(payload, dtype="<f4")
        if not np.isfinite(audio).all():
            raise LiveError("無効なサンプル値が含まれています")
        if np.max(np.abs(audio)) > 1.1:
            raise LiveError("PCM音声値が範囲外です")
        self.total_samples += len(audio)
        if self.total_samples > MAX_SESSION_SEC * self.sample_rate:
            raise LiveError("録音は3時間以内にしてください")
        self.buffer = np.concatenate((self.buffer, audio))
        if len(self.buffer) > int(MAX_BUFFER_SEC * self.sample_rate):
            raise LiveError("録音バッファの上限を超えました")
        while self.buffer.size:
            cut = choose_cut(self.buffer, self.sample_rate)
            if not cut:
                break
            raw = self.buffer[:cut].copy()
            self.buffer = self.buffer[cut:]
            self.consumed_samples += len(raw)
            self._enqueue(raw)

    def stop(self) -> None:
        if self.stopping:
            return
        self.stopping = True
        if self.buffer.size:
            cut = choose_cut(self.buffer, self.sample_rate, final=True)
            if cut:
                raw = self.buffer[:cut].copy()
                self.consumed_samples += len(raw)
                self._enqueue(raw)
            self.buffer = np.empty(0, dtype=np.float32)
        self.emit({"type": "finalizing", "queued": self.pending.qsize()})

    def abort(self) -> None:
        self.cancelled.set()
        self.stopping = True

    def _run(self) -> None:
        try:
            self.emit({"type": "loading", "message": "モデルを準備しています"})
            self.engine.load()
            self.emit({"type": "ready", "message": "録音・認識中"})
            while not self.cancelled.is_set():
                try:
                    segment = self.pending.get(timeout=0.08)
                except queue.Empty:
                    if self.stopping:
                        break
                    continue
                if self.cancelled.is_set():
                    break
                started = time.monotonic()
                phrase = self.engine.transcribe(segment.audio, self.language)
                self.segments_done += 1
                self.emit({"type": "segment", "number": segment.number,
                           "text": phrase, "audio_end_seconds": segment.end_seconds,
                           "processing_ms": round((time.monotonic() - started) * 1000),
                           "remaining": self.pending.qsize()})
            if not self.cancelled.is_set():
                self.emit({"type": "finished", "segments": self.segments_done})
        except Exception as exc:
            logger.exception("Real-time microphone transcription failed")
            message = str(exc)
            if "out of memory" in message.lower():
                message += "。GPUメモリが不足しています。他のGPUアプリを終了してください。"
            self.emit({"type": "error", "message": message[:600]})
        finally:
            self.finished.set()


def install_live_routes(app, engine, jobs: dict, jobs_lock: threading.Lock, live_gate: dict) -> None:
    """Attach the live socket with atomic mutual exclusion from file jobs."""

    @app.websocket("/api/live")
    async def stream_socket(ws: WebSocket):
        origin = ws.headers.get("origin", "")
        if origin:
            from urllib.parse import urlparse
            parsed = urlparse(origin)
            if parsed.scheme not in {"http", "https"} or parsed.hostname not in {"127.0.0.1", "localhost"}:
                await ws.close(code=1008, reason="接続元を確認できません")
                return

        await ws.accept()
        active = False
        sender_task = None
        session = None
        loop = asyncio.get_running_loop()
        outbound: asyncio.Queue[dict] = asyncio.Queue()

        def emit(msg: dict) -> None:
            loop.call_soon_threadsafe(outbound.put_nowait, msg)

        async def sender():
            while True:
                event = await outbound.get()
                await ws.send_json(event)
                if event["type"] in {"error", "finished"}:
                    break

        try:
            start = await asyncio.wait_for(ws.receive_json(), timeout=10)
            if start.get("type") != "start" or start.get("language") not in {"auto", "ja", "en", "zh", "ko"}:
                raise LiveError("開始リクエストが不正です")
            sample_rate = start.get("sample_rate")
            if type(sample_rate) is not int:
                raise LiveError("サンプルレートが不正です")
            session = LiveStream(sample_rate, start["language"], engine, emit)
            with jobs_lock:
                if live_gate["active"] or any(j.state in {"queued", "running"} for j in jobs.values()):
                    raise LiveError("他の音声認識を処理中です。完了後に再試行してください。")
                live_gate["active"] = True
                active = True
            sender_task = asyncio.create_task(sender())
            session.start()
            while True:
                msg = await ws.receive()
                if msg["type"] == "websocket.disconnect":
                    session.abort()
                    break
                if msg.get("bytes") is not None:
                    session.append_bytes(msg["bytes"])
                elif msg.get("text") is not None:
                    try:
                        data = json.loads(msg["text"])
                    except json.JSONDecodeError as exc:
                        raise LiveError("不正なメッセージです") from exc
                    command = data.get("type") if isinstance(data, dict) else None
                    if command == "stop":
                        session.stop()
                        await asyncio.to_thread(session.finished.wait)
                        break
                    if command == "cancel":
                        session.abort()
                        break
                    raise LiveError("不正な操作です")
            if sender_task and session and not session.cancelled.is_set():
                await asyncio.wait_for(sender_task, timeout=8)
        except (WebSocketDisconnect, ConnectionError):
            if session:
                session.abort()
        except (asyncio.TimeoutError, LiveError) as exc:
            if session:
                session.abort()
            try:
                await ws.send_json({"type": "error", "message": str(exc) or "応答がタイムアウトしました"})
            except Exception:
                pass
        except Exception:
            logger.exception("WebSocket stream error")
            if session:
                session.abort()
            try:
                await ws.send_json({"type": "error", "message": "マイク認識を継続できませんでした"})
            except Exception:
                pass
        finally:
            if session and not session.stopping:
                session.abort()
            if sender_task:
                sender_task.cancel()
                await asyncio.gather(sender_task, return_exceptions=True)
            if active:
                with jobs_lock:
                    live_gate["active"] = False
            try:
                await ws.close()
            except Exception:
                pass
