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
from dataclasses import dataclass
from typing import Callable

import numpy as np
from fastapi import WebSocket
from scipy.signal import resample_poly
from speech_vad import SileroSpeechSegmenter, SAMPLE_RATE
from rolling_asr import RollingRecognizer
from asr_options import TranscriptionOptions
from noise_preprocess import LiveNoiseReducer, NoiseReductionError, model_ready
from starlette.websockets import WebSocketDisconnect

logger = logging.getLogger("rumble.live")
MAX_PENDING_SEGMENTS = 8
MAX_PACKET_SEC = 1.0
MAX_SESSION_SEC = 3 * 3600


class LiveError(Exception):
    """Protocol, resource, or queue error visible to the client."""


def resample_pcm(audio: np.ndarray, sample_rate: int) -> np.ndarray:
    if sample_rate == 16000:
        return np.asarray(audio, dtype=np.float32)
    divisor = math.gcd(sample_rate, 16000)
    return resample_poly(audio, 16000 // divisor, sample_rate // divisor).astype(np.float32)



@dataclass
class Segment:
    audio: np.ndarray
    number: int
    end_seconds: float
    end_samples: int


class LiveStream:
    """One mic session with bounded VAD queue and sequential rolling ASR."""

    def __init__(self, sample_rate: int, language: str, engine: object,
                 emit: Callable[[dict], None],
                 options: TranscriptionOptions | None = None):
        if sample_rate < 8000 or sample_rate > 96000:
            raise LiveError("サンプルレートが対応範囲外です（8～96 kHz）")
        self.sample_rate = sample_rate
        self.language = language
        self.engine = engine
        self.emit = emit
        self.options = options if options is not None else TranscriptionOptions()
        if self.options.noise_reduction and sample_rate != 48000:
            raise LiveError("Inworld Voice Isolator使用時は48 kHzのマイク入力が必要です")
        if self.options.noise_reduction and not model_ready("streaming"):
            raise LiveError("Inworld Voice Isolatorのライブ向けモデルが見つかりません")
        self.noise_ready = threading.Event()
        self.noise_error: str | None = None
        self.noise_filter: LiveNoiseReducer | None = None
        self.segmenter = SileroSpeechSegmenter()
        # Inworld can attenuate quiet or short voices below the Silero
        # threshold. Check the original mic waveform as a bounded rescue
        # path, but never duplicate a clip already detected after isolation.
        self.raw_segmenter = SileroSpeechSegmenter() if self.options.noise_reduction else None
        self.raw_candidates: list[tuple[np.ndarray, int]] = []
        self.raw_fallback_overflow = False
        self.pending: queue.Queue[Segment] = queue.Queue(maxsize=MAX_PENDING_SEGMENTS)
        self.total_samples = 0
        self.segments_enqueued = 0
        self.segments_done = 0
        self.stopping = False
        # Stop only closes input. The worker must drain until the VAD and
        # optional denoiser have finished flushing their last speech clips.
        self.drain_complete = threading.Event()
        self.cancelled = threading.Event()
        self.finished = threading.Event()
        self.worker: threading.Thread | None = None

    def start(self) -> None:
        if self.worker is not None:
            raise LiveError("すでに録音中です")
        self.worker = threading.Thread(target=self._run, name="rumble-live", daemon=True)
        self.worker.start()

    def _enqueue(self, raw: np.ndarray, end_samples: int) -> None:
        # The speech detector, not RMS volume, decides whether ASR is needed.
        segment = Segment(audio=raw, number=self.segments_enqueued + 1,
                          end_seconds=round(end_samples / SAMPLE_RATE, 2),
                          end_samples=end_samples)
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
        if self.options.noise_reduction:
            if not self.noise_ready.wait(timeout=90):
                raise LiveError("ノイズ除去モデルの読み込みがタイムアウトしました")
            if self.noise_error:
                raise LiveError("ノイズ除去の準備に失敗しました: " + self.noise_error)
            if not self.noise_filter:
                raise LiveError("ノイズ除去の初期化が完了していません")
            # Both VADs operate at 16 kHz. Keep raw candidates ONLY until
            # denoised VAD has emitted at least one segment.
            if self.segments_enqueued == 0:
                for raw_clip in self.raw_segmenter.feed(resample_pcm(audio, self.sample_rate)):
                    if len(self.raw_candidates) < 12:
                        self.raw_candidates.append((raw_clip.audio, raw_clip.end_samples))
                    else:
                        self.raw_fallback_overflow = True
            processed = self.noise_filter.push(audio)
        else:
            processed = resample_pcm(audio, self.sample_rate)
        if processed.size:
            for clip in self.segmenter.feed(processed):
                self._enqueue(clip.audio, clip.end_samples)

    def stop(self) -> None:
        if self.stopping:
            return
        self.stopping = True
        if self.options.noise_reduction:
            if not self.noise_ready.wait(timeout=90):
                raise LiveError("ノイズ除去モデルの読み込みがタイムアウトしました")
            if self.noise_error:
                raise LiveError("ノイズ除去の準備に失敗しました: " + self.noise_error)
            if self.noise_filter is None:
                raise LiveError("ノイズ除去が初期化されていません")
            tail = self.noise_filter.flush()
            if tail.size:
                for clip in self.segmenter.feed(tail):
                    self._enqueue(clip.audio, clip.end_samples)
        for clip in self.segmenter.flush():
            self._enqueue(clip.audio, clip.end_samples)
        if self.options.noise_reduction and self.segments_enqueued == 0:
            raw_tail = self.raw_segmenter.flush()
            for clip in raw_tail:
                if len(self.raw_candidates) < 12:
                    self.raw_candidates.append((clip.audio, clip.end_samples))
                else:
                    self.raw_fallback_overflow = True
            if self.raw_fallback_overflow:
                raise LiveError("ノイズ除去で発話が検出されず元音声の退避上限を超えました。OFFで再試行してください")
            if self.raw_candidates:
                self.emit({"type": "notice", "message":
                           "ノイズ除去後に発話が検出されなかったため元音声から認識しました"})
                for raw_audio, end_samples in self.raw_candidates:
                    self._enqueue(raw_audio, end_samples)
        self.raw_candidates.clear()
        self.emit({"type": "finalizing", "queued": self.pending.qsize()})
        self.drain_complete.set()

    def abort(self) -> None:
        self.cancelled.set()
        self.stopping = True
        self.drain_complete.set()

    def _run(self) -> None:
        try:
            self.emit({"type": "loading", "message": "モデルを準備しています"})
            self.engine.load()
            if self.options.noise_reduction:
                self.emit({"type": "loading", "message": "Inworld Voice Isolatorを準備しています"})
                self.noise_filter = LiveNoiseReducer()
                self.noise_ready.set()
                self.emit({"type": "notice", "message": "ノイズ除去ON：48kHz入力を処理しています"})
            self.emit({"type": "ready", "message": "録音・認識中"})
            rolling = RollingRecognizer(self.engine, self.language, self.emit, self.options)
            while not self.cancelled.is_set():
                try:
                    segment = self.pending.get(timeout=0.08)
                except queue.Empty:
                    # A slow Inworld.flush() or Silero.flush() may enqueue
                    # additional speech *after* stop() was called.
                    if self.drain_complete.is_set():
                        break
                    continue
                if self.cancelled.is_set():
                    break
                rolling.process(segment.audio, segment.end_samples,
                                segment.number, self.pending.qsize())
                self.segments_done += 1
            if not self.cancelled.is_set():
                rolling.finish()
                self.emit({"type": "finished", "segments": self.segments_done,
                           "revisions": rolling.revisions,
                           "committed_windows": rolling.committed})
        except Exception as exc:
            logger.exception("Real-time microphone transcription failed")
            if self.options.noise_reduction and not self.noise_ready.is_set():
                self.noise_error = str(exc)[:240]
            message = str(exc)
            if "out of memory" in message.lower():
                message += "。GPUメモリが不足しています。他のGPUアプリを終了してください。"
            self.emit({"type": "error", "message": message[:600]})
        finally:
            self.noise_ready.set()
            self.finished.set()


def install_live_routes(app, engine, jobs: dict, jobs_lock: threading.Lock, live_gate: dict, *, select_engine=None) -> None:
    """Attach the live socket with atomic mutual exclusion from file jobs."""

    @app.websocket("/api/live")
    async def stream_socket(ws: WebSocket):
        from urllib.parse import urlparse
        allowed_port = getattr(ws.app.state, "allowed_port", None)
        host = ws.headers.get("host", "")
        if host:
            parsed_host = urlparse("http://" + host.strip())
            if parsed_host.hostname not in {"127.0.0.1", "localhost", "testserver"} or (
                allowed_port is not None and parsed_host.port != allowed_port
            ):
                await ws.close(code=1008, reason="許可されていないHostヘッダーです")
                return
        fetch_site = ws.headers.get("sec-fetch-site", "").lower()
        if fetch_site and fetch_site not in {"same-origin", "none"}:
            await ws.close(code=1008, reason="クロスサイト接続は許可されていません")
            return
        origin = ws.headers.get("origin", "")
        if origin:
            parsed = urlparse(origin)
            if parsed.scheme not in {"http", "https"} or parsed.hostname not in {"127.0.0.1", "localhost"}:
                await ws.close(code=1008, reason="接続元を確認できません")
                return
            if allowed_port is not None and parsed.port != allowed_port:
                await ws.close(code=1008, reason="接続元ポートが一致しません")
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
            try:
                options = TranscriptionOptions.from_ws(start)
                recognizer = select_engine(options, start["language"]) if select_engine else engine
            except ValueError as exc:
                raise LiveError(str(exc)) from exc
            session = LiveStream(sample_rate, start["language"], recognizer, emit, options)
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
                    await asyncio.to_thread(session.append_bytes, msg["bytes"])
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
                # An in-flight GPU inference cannot be interrupted mid-generate.
                # Retain the exclusivity gate until the worker really exits.
                def release_gate():
                    session.finished.wait()
                    with jobs_lock:
                        live_gate["active"] = False

                if session.finished.is_set():
                    with jobs_lock:
                        live_gate["active"] = False
                else:
                    threading.Thread(target=release_gate, daemon=True,
                                     name="rumble-live-release").start()
            try:
                await ws.close()
            except Exception:
                pass
