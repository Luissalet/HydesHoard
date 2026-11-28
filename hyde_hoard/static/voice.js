// Play the voice service's mono PCM16 blocks as they arrive.
export async function playSpeech(url, context, signal) {
  const sources = new Set();
  const stop = () => {
    for (const source of sources) source.stop();
  };
  signal.throwIfAborted();
  signal.addEventListener("abort", stop, { once: true });

  let reader;
  try {
    const response = await fetch(url, { signal });
    if (!response.ok || !response.body) throw new Error("voice_unavailable");
    reader = response.body.getReader();
    const decoder = new TextDecoder();
    let pending = "";
    let sampleRate;
    let bufferFrames = 0;
    let queuedFrames = 0;
    let buffered = [];
    let cursor;
    let end;

    function schedule(buffer) {
      const source = context.createBufferSource();
      source.buffer = buffer;
      source.connect(context.destination);
      sources.add(source);
      source.addEventListener("ended", () => {
        sources.delete(source);
        source.disconnect();
      }, { once: true });
      const start = Math.max(cursor ?? 0, context.currentTime + .02);
      source.start(start);
      cursor = start + buffer.duration;
      return source;
    }

    let last;
    function flush() {
      for (const buffer of buffered) last = schedule(buffer);
      buffered = [];
    }

    function handle(event) {
      if (event.type === "start") {
        if (event.encoding !== "pcm_s16le" || event.channels !== 1 ||
            !Number.isInteger(event.sample_rate) || event.sample_rate < 8000 || event.sample_rate > 96000) {
          throw new Error("voice_unavailable");
        }
        sampleRate = event.sample_rate;
        const target = Math.min(320, Math.max(0, event.buffer_target_ms || 160));
        bufferFrames = sampleRate * target / 1000;
      } else if (event.type === "audio") {
        const pcm = atob(event.data_base64);
        if (!sampleRate || event.offset_frames !== queuedFrames || !Number.isInteger(event.frames) ||
            event.frames <= 0 || pcm.length !== event.frames * 2) {
          throw new Error("voice_unavailable");
        }
        const buffer = context.createBuffer(1, event.frames, sampleRate);
        const samples = buffer.getChannelData(0);
        for (let i = 0; i < event.frames; i++) {
          const word = pcm.charCodeAt(i * 2) | (pcm.charCodeAt(i * 2 + 1) << 8);
          samples[i] = (word < 32768 ? word : word - 65536) / 32768;
        }
        queuedFrames += event.frames;
        buffered.push(buffer);
        if (last || queuedFrames >= bufferFrames) flush();
      } else if (event.type === "end") {
        end = event;
        if (end.state === "succeeded") flush();
      }
    }

    while (!end) {
      const { value, done } = await reader.read();
      pending += decoder.decode(value, { stream: !done });
      const lines = pending.split("\n");
      pending = lines.pop();
      for (const line of lines) {
        signal.throwIfAborted();
        if (line.trim()) handle(JSON.parse(line));
        if (end) break;
      }
      if (done) break;
    }
    if (last && sources.has(last)) {
      await new Promise((resolve) => {
        last.addEventListener("ended", resolve, { once: true });
        signal.addEventListener("abort", resolve, { once: true });
      });
    }
    signal.throwIfAborted();
    if (end?.state !== "succeeded" || !last) throw new Error("voice_unavailable");
    if (end.truncated) throw new Error("voice_truncated");
  } finally {
    signal.removeEventListener("abort", stop);
    stop();
    await reader?.cancel().catch(() => {});
  }
}
