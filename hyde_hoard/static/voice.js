// Observe the microphone without routing it to the speakers. Manual stop remains
// available if the room is noisy or the signal is too quiet to arm detection.
export function finishOnPause(context, recorder, pauseMs) {
  if (context?.state !== "running") throw new Error("pauseUnavailable");
  const analyser = context.createAnalyser();
  const samples = new Float32Array(analyser.fftSize);
  const input = context.createMediaStreamSource(recorder.stream);
  input.connect(analyser);
  let activeMs = 0;
  let quietMs = 0;
  let previous = context.currentTime;
  const timer = setInterval(() => {
    if (recorder.state !== "recording") return;
    const now = context.currentTime;
    // A throttled tab cannot tell whether there was a pause between samples.
    const elapsed = Math.min(60, (now - previous) * 1000);
    previous = now;
    analyser.getFloatTimeDomainData(samples);
    let power = 0;
    for (const sample of samples) power += sample * sample;
    if (power / samples.length >= 0.0001) { // -40 dBFS
      activeMs += elapsed;
      quietMs = 0;
    } else if (activeMs < 150) {
      activeMs = 0; // Ignore leading silence and isolated clicks.
    } else {
      quietMs += elapsed;
      if (quietMs >= pauseMs) recorder.stop();
    }
  }, 40);
  recorder.addEventListener("stop", () => {
    clearInterval(timer);
    input.disconnect();
  }, { once: true });
}

export async function* readEvents(response) {
  if (!response.body) throw new Error("network");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let pending = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      pending += decoder.decode(value, { stream: !done });
      const lines = pending.split("\n");
      pending = lines.pop();
      for (const line of lines) {
        if (line.trim()) yield JSON.parse(line);
      }
      if (done) {
        if (pending.trim()) yield JSON.parse(pending);
        return;
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}

// Play the voice service's mono PCM16 blocks as they arrive.
// `hold` (optional) is a promise: no block plays before it settles. The avatar uses it so the voice starts
// with the first video frame instead of running ahead of a picture that is still being drawn.
export async function playSpeech(url, context, signal, onTiming, onWarning, onScheduled, hold = null) {
  const sources = new Set();
  // Closed when this playback returns for any reason: a hold that settles later can never schedule audio.
  let open = true;
  const stop = () => {
    for (const source of sources) source.stop();
  };
  signal.throwIfAborted();
  signal.addEventListener("abort", stop, { once: true });

  try {
    const response = await fetch(url, { signal });
    if (!response.ok || !response.body) throw new Error("voice_unavailable");
    let sampleRate;
    let bufferFrames = 0;
    let queuedFrames = 0;
    let warnedAboutLips = false;
    let buffered = [];
    let cursor;
    let end;

    function schedule({ buffer, offsetFrames, visemes }) {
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
      try {
        onScheduled?.({ start, end: cursor, offsetFrames, frames: buffer.length, sampleRate: buffer.sampleRate,
          ...(visemes ? { visemes } : {}) });
      } catch { /* Visual observers do not control audio. */ }
      return source;
    }

    let held = Boolean(hold);
    let wanted = false;
    const released = held ? Promise.resolve(hold).catch(() => {}).then(() => {
      held = false;
      if (wanted && open && !signal.aborted) flush();
    }) : null;
    let last;
    function flush() {
      if (!open) return;
      if (held) {
        wanted = true;
        return;
      }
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
        if (event.lip_sync_error && !warnedAboutLips) {
          warnedAboutLips = true;
          onWarning?.({ code: "lipsMissing" });
        }
        if (event.timings_ms) onTiming?.(event.timings_ms);
        buffered.push({ buffer, offsetFrames: event.offset_frames, visemes: event.visemes });
        if (last || queuedFrames >= bufferFrames) flush();
      } else if (event.type === "warning") {
        onWarning?.(event.warning);
      } else if (event.type === "end") {
        if (event.warning) onWarning?.(event.warning);
        end = event;
        if (end.state === "succeeded") flush();
      }
    }

    for await (const event of readEvents(response)) {
      signal.throwIfAborted();
      handle(event);
      if (end) break;
    }
    if (released && held && !signal.aborted && end?.state === "succeeded") {
      await Promise.race([released, new Promise((resolve) => signal.addEventListener("abort", resolve, { once: true }))]);
    }
    if (last && sources.has(last)) {
      await new Promise((resolve) => {
        last.addEventListener("ended", resolve, { once: true });
        signal.addEventListener("abort", resolve, { once: true });
      });
    }
    signal.throwIfAborted();
    if (end?.state !== "succeeded" || !last) throw new Error(end?.reason || "voice_unavailable");
    if (end.truncated) throw new Error("voice_truncated");
  } finally {
    open = false;
    signal.removeEventListener("abort", stop);
    stop();
  }
}
