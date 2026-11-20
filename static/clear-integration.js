/* Official Desert Ant Labs Clear browser SDK adapter for Rumble.
 * Audio inference is local. Clear SDK performs its mandatory monthly license
 * check separately; never disable or intercept that check.
 * Model and LiteRT weights are served by the local application.
 */
const SR = 48000;
const ASR_RATE = 16000;
const MAX_FILE_SECONDS = 600;
const FILE_SLICE = 8 * SR;
const OVERLAP = Math.round(0.25 * SR);
const LIVE_SLICE = 2 * SR;
const MIN_LIVE_INPUT = SR;

let sdkPromise = null;
async function sdk() {
  sdkPromise ??= import('/static/clear-assets/clear-web.js')
    .catch(error => { sdkPromise = null; throw error; });
  return sdkPromise;
}

export async function initializeClear() {
  const module = await sdk();
  await module.loadClear();
  return module;
}

function writeWav(samples) {
  const count = samples.reduce((sum, arr) => sum + arr.length, 0);
  const bytes = new ArrayBuffer(44 + count * 2);
  const view = new DataView(bytes);
  function ascii(at, value) {
    for (let i = 0; i < value.length; i++) view.setUint8(at + i, value.charCodeAt(i));
  }
  ascii(0, 'RIFF'); view.setUint32(4, 36 + count * 2, true);
  ascii(8, 'WAVE'); ascii(12, 'fmt ');
  view.setUint32(16, 16, true); view.setUint16(20, 1, true);
  view.setUint16(22, 1, true); view.setUint32(24, ASR_RATE, true);
  view.setUint32(28, ASR_RATE * 2, true); view.setUint16(32, 2, true);
  view.setUint16(34, 16, true); ascii(36, 'data');
  view.setUint32(40, count * 2, true);
  let at = 44;
  for (const part of samples) for (let i = 0; i < part.length; i++) {
    const x = Math.min(1, Math.max(-1, part[i]));
    view.setInt16(at, Math.round(x * (x < 0 ? 32768 : 32767)), true);
    at += 2;
  }
  return new Blob([bytes], {type: 'audio/wav'});
}

/**
 * File/recording preprocessing before sending to Rumble. Audio data stays in
 * the browser until enhanced; we upload only the clean 16-kHz WAV.
 * A size/duration guard prevents an unbounded WebView memory allocation.
 */
export async function enhanceFileWithClear(file, progress = () => {}, cancelled = () => false) {
  if (!(file instanceof Blob) || !file.size) throw new Error('音声ファイルがありません');
  if (file.size > 150 * 1024 * 1024) {
    throw new Error('Clearは150MB以下のファイルで使用してください。長時間の録音はInworldを選択してください');
  }
  progress('Clearを読み込んでいます', 0);
  const module = await initializeClear();
  if (cancelled()) throw new Error('処理を中止しました');
  const context = new AudioContext({sampleRate: SR});
  let audio;
  try { audio = await context.decodeAudioData(await file.arrayBuffer()); }
  catch (e) {
    throw new Error('Clearで音声を復号できません。別の形式かInworldを使用してください: ' + e.message);
  } finally {
    await context.close().catch(() => {});
  }
  if (audio.duration > MAX_FILE_SECONDS)
    throw new Error('Clearは最大10分の音声まで対応します。長い録音はInworldを使用してください');
  if (!audio.length || !audio.numberOfChannels) throw new Error('音声データが空です');
  const mono = new Float32Array(audio.length);
  for (let channel = 0; channel < audio.numberOfChannels; channel++) {
    const input = audio.getChannelData(channel);
    for (let i = 0; i < mono.length; i++)
      mono[i] += input[i] / audio.numberOfChannels;
  }
  // Process bounded blocks with acoustic context on either side of a boundary.
  const chunks = [];
  const total = Math.ceil(mono.length / FILE_SLICE);
  for (let start = 0, part = 0; start < mono.length; start += FILE_SLICE, part++) {
    if (cancelled()) throw new Error('処理を中止しました');
    const end = Math.min(mono.length, start + FILE_SLICE);
    const a = Math.max(0, start - OVERLAP);
    const b = Math.min(mono.length, end + OVERLAP);
    const clean = await module.enhanceClear(mono.subarray(a, b), SR);
    const offset = Math.round((start - a) / 3);
    const needed = Math.round((end - start) / 3);
    if (clean.length < offset + needed)
      throw new Error('Clearの音声長が足りません');
    chunks.push(clean.slice(offset, offset + needed));
    progress('Clearでノイズ除去中', Math.round((part + 1) / total * 100));
  }
  if (cancelled()) throw new Error('処理を中止しました');
  const name = (file.name || 'recording').replace(/\.[^.]+$/, '') + '-clear.wav';
  return new File([writeWav(chunks)], name, {type: 'audio/wav'});
}

/**
 * Near-live denoising: in-order 2-second chunks, no dropped samples.
 * Clear SDK currently exposes a whole-buffer API, not native streaming state:
 * boundaries can cause artifacts. Never claim 63ms streaming latency.
 */
export function createClearLiveStream(module, send, fail) {
  let pending = new Float32Array(0);
  let queued = 0;
  let closed = false;
  let failed = null;
  let chain = Promise.resolve();

  function schedule(samples, count = samples.length) {
    if (++queued > 6) {
      failed = new Error('Clearの処理が録音に追いつきません。ノイズ除去をOFFにするかInworldを選んでください');
      fail(failed);
      return;
    }
    chain = chain.then(async () => {
      if (failed) return;
      let padded = samples;
      if (samples.length < MIN_LIVE_INPUT) {
        padded = new Float32Array(MIN_LIVE_INPUT);
        padded.set(samples);
      }
      const clean = await module.enhanceClear(padded, SR);
      const length = Math.round(count / 3);
      if (clean.length < length) throw new Error('Clearのライブ出力が不足しています');
      // The Rumble live socket permits at most one second of PCM per packet.
      // Segment the cleaned output WITHOUT discarding or reordering samples.
      const output = clean.slice(0, length);
      for (let at = 0; at < output.length; at += ASR_RATE)
        send(output.slice(at, at + ASR_RATE).buffer);
    }).catch(err => {
      failed = err;
      fail(err);
    }).finally(() => {queued--;});
  }

  return {
    push(audio) {
      if (closed || failed) return;
      const combined = new Float32Array(pending.length + audio.length);
      combined.set(pending);
      combined.set(audio, pending.length);
      pending = combined;
      while (pending.length >= LIVE_SLICE && !failed) {
        schedule(pending.slice(0, LIVE_SLICE));
        pending = pending.slice(LIVE_SLICE);
      }
    },
    async finish() {
      if (!closed) {
        closed = true;
        if (pending.length && !failed) schedule(pending);
        pending = new Float32Array(0);
      }
      await chain;
      if (failed) throw failed;
    },
    get queued() { return queued; }
  };
}
