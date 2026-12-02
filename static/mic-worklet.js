/* Low-latency microphone PCM capture: worklet processing thread. */
class RumbleMicProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.pending = new Float32Array(4096);
    this.filled = 0;
    this.port.onmessage = (event) => {
      if (event.data && event.data.type === 'flush' && this.filled > 0) {
        const tail = this.pending.slice(0, this.filled);
        this.port.postMessage(tail, [tail.buffer]);
        this.filled = 0;
      }
    };
  }
  process(inputs) {
    const mono = inputs[0] && inputs[0][0];
    if (!mono) return true;
    let cursor = 0;
    while (cursor < mono.length) {
      const count = Math.min(mono.length - cursor, this.pending.length - this.filled);
      this.pending.set(mono.subarray(cursor, cursor + count), this.filled);
      this.filled += count;
      cursor += count;
      if (this.filled === this.pending.length) {
        const chunk = this.pending;
        this.port.postMessage(chunk, [chunk.buffer]);
        this.pending = new Float32Array(4096);
        this.filled = 0;
      }
    }
    return true;
  }
}
registerProcessor('rumble-mic-pcm', RumbleMicProcessor);
