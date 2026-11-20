// Browser-only official Desert Ant Labs SDK adapter.
// No model weights are fetched from the Internet: they are served from the
// installed application. The SDK's separate license check is not disabled.
import { Clear } from "@desert-ant-labs/clear";

let pending = null;
export async function loadClear(onProgress = null) {
  if (!pending) {
    pending = Clear.load({
      modelBaseUrl: "/static/clear-assets/",
      litertWasmDir: "/static/clear-assets/litert/",
      accelerator: "wasm",
      onProgress: fraction => { if (onProgress) onProgress(fraction); }
    }).catch(error => {pending = null; throw error;});
  }
  return pending;
}

export async function enhanceClear(input, sampleRate = 48000) {
  if (!(input instanceof Float32Array) || !input.length)
    throw new Error("Clearに渡す音声が不正です");
  if (![48000,16000,44100].includes(sampleRate))
    throw new Error("Clearのサンプルレートが不正です");
  const model = await loadClear();
  const output = await model.enhance(input, sampleRate, {
    targetLUFS: null, outputSampleRate: 16000, strength: 1,
  });
  const samples = output.samples;
  if (!(samples instanceof Float32Array) || !samples.length ||
      samples.some(v => !Number.isFinite(v)))
    throw new Error("Clearが有効な音声を返しませんでした");
  const expected = Math.round(input.length * 16000 / sampleRate);
  if (Math.abs(samples.length - expected) > 640)
    throw new Error("Clearの出力が想定の長さから外れています");
  return samples;
}
