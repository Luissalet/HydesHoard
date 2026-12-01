import { readEvents } from "./voice.js";

const MAX_FRAMES = 25 * 120;  // the worker's longest job
// A frame stays on screen this long after its sample: covers engines that draw one frame in two or three
// (the engine never leaves more than 120 ms without a frame), with room for a frame that lands a little late.
const HOLD_SECONDS = .16;
// The voice waits for the first video frame at most this long, then plays without the picture.
export const VIDEO_WAIT_MS = 12000;
// After the first frame the voice waits this much more, so frames drawn a little slower than the voice
// still arrive before their audio (measured drift on one card: under 0.3 s over 10 s of speech).
export const VIDEO_LEAD_MS = 800;
// Synthetic engines send PNG; photographic engines send JPEG.
const SIGNATURES = {
  png: { prefix: "iVBORw0KGgo", mime: "image/png" },
  jpeg: { prefix: "/9j/", mime: "image/jpeg" },
};

// A source sample is on screen only while its corresponding block is playing.
export function presentedSample(blocks, time) {
  for (const block of blocks) {
    if (time >= block.start && time < block.end) {
      const index = Math.min(block.frames - 1, Math.floor((time - block.start) * block.sampleRate));
      return block.offsetFrames + index;
    }
  }
  return null;
}

export function outputTime(context) {
  const stamp = context.getOutputTimestamp?.();
  return stamp?.performanceTime > 0 ? stamp.contextTime : context.currentTime;
}

export class FrameTimeline {
  constructor(id) {
    this.id = id;
    this.blocks = [];
    this.frames = [];
    this.lastSequence = -1;
    this.lastSample = -1;
    this.fps = 0;
    this.sampleRate = 0;
  }

  event(event) {
    if (event.playback_id !== this.id) return false;
    if (event.type === "start" && this.fps === 0 && Object.hasOwn(SIGNATURES, event.format) &&
        Number.isInteger(event.sample_rate) && event.sample_rate >= 8000 && event.sample_rate <= 96000 &&
        Number.isInteger(event.fps) && event.fps > 0 && event.fps <= 25) {
      this.fps = event.fps;
      this.sampleRate = event.sample_rate;
      this.format = event.format;
      return true;
    }
    if (event.type === "frame" && this.fps && this.frames.length < MAX_FRAMES &&
        Number.isInteger(event.sequence) && event.sequence > this.lastSequence &&
        Number.isInteger(event.sample) && event.sample > this.lastSample &&
        typeof event.data_base64 === "string" && event.data_base64.length <= 32768 &&
        event.data_base64.startsWith(SIGNATURES[this.format].prefix) && /^[A-Za-z0-9+/]+=*$/.test(event.data_base64)) {
      this.lastSequence = event.sequence;
      this.lastSample = event.sample;
      this.frames.push({ ...event, mime: SIGNATURES[this.format].mime });
      return true;
    }
    return event.type === "end";
  }

  schedule(block) {
    this.blocks.push(block);
  }

  frameAt(time) {
    while (this.blocks.length && this.blocks[0].end <= time) this.blocks.shift();
    const sample = presentedSample(this.blocks, time);
    if (sample === null || !this.fps) return null;
    while (this.frames.length > 1 && this.frames[1].sample <= sample) this.frames.shift();
    const frame = this.frames[0];
    return frame && frame.sample <= sample && sample - frame.sample <= this.sampleRate * HOLD_SECONDS ? frame : null;
  }
}

export function createAvatarPanel({ image, waiting }) {
  let active;
  let idle = null;
  let idleTimer = 0;

  // The resting loop plays forwards and backwards so it never jumps; it fills every moment without speech.
  function idleFrame(now) {
    const count = idle.frames.length;
    const period = Math.max(1, 2 * count - 2);
    const step = Math.floor(now / idle.frameMs) % period;
    const index = step < count ? step : period - step;
    return { sequence: `idle-${index}`, mime: idle.mime, data_base64: idle.frames[index] };
  }

  function display(frame) {
    if (!frame && idle) frame = idleFrame(performance.now());
    if (frame) {
      if (image.dataset.sequence !== String(frame.sequence)) {
        image.src = `data:${frame.mime};base64,${frame.data_base64}`;
        image.dataset.sequence = frame.sequence;
      }
      image.hidden = false;
      waiting.hidden = true;
    } else {
      image.hidden = true;
      image.removeAttribute("src");
      delete image.dataset.sequence;
      waiting.hidden = false;
    }
  }

  function stop() {
    if (active) {
      cancelAnimationFrame(active.raf);
      active.controller.abort();
      active = null;
    }
    display(null);
  }

  function start(voice, context, signal) {
    stop();
    if (!voice?.avatar_url || signal.aborted) return undefined;
    const session = {
      timeline: new FrameTimeline(voice.job_id),
      controller: new AbortController(), raf: 0,
    };
    // Resolves when the first frame is in hand (true) or the video ended or failed without one (false).
    let settle;
    const ready = new Promise((resolve) => { settle = resolve; });
    active = session;
    const cancel = () => { settle(false); if (active === session) stop(); };
    signal.addEventListener("abort", cancel, { once: true });
    session.controller.signal.addEventListener("abort", () => signal.removeEventListener("abort", cancel), { once: true });

    function paint() {
      display(session.timeline.frameAt(outputTime(context)));
      session.raf = requestAnimationFrame(paint);
    }

    session.raf = requestAnimationFrame(paint);
    void (async () => {
      try {
        const response = await fetch(voice.avatar_url, { signal: session.controller.signal });
        if (!response.ok) return cancel();
        for await (const event of readEvents(response)) {
          if (active !== session || !session.timeline.event(event)) return cancel();
          if (event.type === "frame") settle(true);
          if (event.type === "end") {
            settle(false);
            if (event.state !== "complete") cancel();
            return;
          }
        }
        cancel();
      } catch {
        cancel();
      }
    })();

    const scheduleBlock = (block) => {
      if (active === session) session.timeline.schedule(block);
    };
    scheduleBlock.ready = ready;
    return scheduleBlock;
  }

  function setIdle(loop) {
    clearInterval(idleTimer);
    idle = null;
    const signature = loop && SIGNATURES[loop.format];
    if (signature && Number.isInteger(loop.frame_ms) && loop.frame_ms >= 40 && loop.frame_ms <= 200 &&
        Array.isArray(loop.frames) && loop.frames.length > 0 && loop.frames.length <= 150 &&
        loop.frames.every((item) => typeof item === "string" && item.startsWith(signature.prefix))) {
      idle = { frames: loop.frames, frameMs: loop.frame_ms, mime: signature.mime };
      idleTimer = setInterval(() => { if (!active) display(null); }, loop.frame_ms);
    }
    if (!active) display(null);
  }

  return { start, stop, setIdle };
}
