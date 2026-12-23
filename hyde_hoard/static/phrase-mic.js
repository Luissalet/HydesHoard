// The microphone cut into phrases at its pauses, each one as a WAV with when it was said. Nothing is kept.
const RATE = 16000;
const BLOCK_MS = 50;
const PRE_ROLL = 6;

export class PhraseMic {
  constructor({ pauseMs = 550, limitMs = 9000 } = {}) {
    Object.assign(this, { pauseMs, limitMs, onphrase: () => {}, onlevel: () => {}, blocks: [], base: 0, phrase: null, voiced: 0, noise: 0.004, open: false });
  }

  async start() {
    this.stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    this.context = new AudioContext();
    await this.context.audioWorklet.addModule("/static/mic-capture.js");
    const source = this.context.createMediaStreamSource(this.stream);
    this.node = new AudioWorkletNode(this.context, "mic-capture", { numberOfOutputs: 1 });
    this.node.port.onmessage = ({ data }) => this.block(new Int16Array(data.pcm), data.level);
    source.connect(this.node).connect(this.context.destination);
    this.open = true;
  }

  block(pcm, level) {
    if (!this.open) return;
    this.blocks.push(pcm);
    const count = this.base + this.blocks.length, at = count * BLOCK_MS;
    const speaking = level > Math.max(0.0085, this.noise * 3.2);
    if (!speaking) this.noise = this.noise * 0.96 + Math.min(level, 0.03) * 0.04;
    this.onlevel(Math.min(1, level * 9));
    if (!this.phrase) {
      this.voiced = speaking ? this.voiced + 1 : 0;
      if (this.voiced >= 2) this.phrase = { first: Math.max(this.base, count - PRE_ROLL), heard: at };
      else if (this.blocks.length > 40) { this.blocks.splice(0, 20); this.base += 20; }
      return;
    }
    if (speaking) this.phrase.heard = at;
    const quiet = at - this.phrase.heard, length = at - this.phrase.first * BLOCK_MS;
    // A long phrase ends at its next short breath, so the text keeps moving and no word is cut.
    if (quiet >= this.pauseMs || length > this.limitMs && quiet >= 150 || length > this.limitMs * 2) this.cut();
  }

  cut() {
    const { first, heard } = this.phrase;
    const last = Math.min(this.base + this.blocks.length, Math.ceil(heard / BLOCK_MS) + 4);
    const some = this.blocks.slice(first - this.base, last - this.base);
    this.blocks.splice(0, last - this.base);
    this.base = last;
    this.phrase = null;
    this.voiced = 0;
    if (some.length > 3) this.onphrase({ wav: wav(some), start_ms: (first + PRE_ROLL - 1) * BLOCK_MS, end_ms: heard });
  }

  async stop() {
    if (!this.open) return;
    if (this.phrase) this.cut();
    this.open = false;
    this.stream.getTracks().forEach(track => track.stop());
    await this.context.close().catch(() => {});
  }
}

function wav(blocks) {
  const size = blocks.reduce((sum, block) => sum + block.byteLength, 0);
  const head = new DataView(new ArrayBuffer(44));
  const ascii = (at, text) => [...text].forEach((char, index) => head.setUint8(at + index, char.charCodeAt(0)));
  ascii(0, "RIFF"); head.setUint32(4, 36 + size, true); ascii(8, "WAVEfmt "); head.setUint32(16, 16, true); head.setUint16(20, 1, true); head.setUint16(22, 1, true);
  head.setUint32(24, RATE, true); head.setUint32(28, RATE * 2, true); head.setUint16(32, 2, true); head.setUint16(34, 16, true); ascii(36, "data"); head.setUint32(40, size, true);
  return new Blob([head, ...blocks], { type: "audio/wav" });
}
