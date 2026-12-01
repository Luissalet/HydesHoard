import { readEvents } from "./voice.js";

const MAX_FRAMES = 25 * 120;  // the worker's longest job
// A frame stays on screen this long after its sample: covers engines that draw one frame in two to four
// (the engine never leaves more than 160 ms without a frame), with room for a frame that lands a little late.
const HOLD_SECONDS = .2;
const GAP_HOLD_MS = 160;
const FADE_MS = 160;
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

  presentationAt(time) {
    while (this.blocks.length && this.blocks[0].end <= time) this.blocks.shift();
    const sample = presentedSample(this.blocks, time);
    if (sample === null || !this.fps) return { sample, frame: null };
    while (this.frames.length > 1 && this.frames[1].sample <= sample) this.frames.shift();
    const frame = this.frames[0];
    const valid = frame && frame.sample <= sample && sample - frame.sample <= this.sampleRate * HOLD_SECONDS;
    return { sample, frame: valid ? frame : null };
  }

  frameAt(time) {
    return this.presentationAt(time).frame;
  }
}

export function createAvatarPanel({ image, outgoing, waiting }) {
  let active;
  let idle = null;
  let idleTimer = 0;
  let shown = null;
  let fade = null;

  function idleFrame(now) {
    const count = idle.frames.length;
    const step = Math.floor(Math.max(0, now - idle.startedAt) / idle.frameMs);
    const index = step % count;
    return {
      sequence: `idle-${index}`, cycle: Math.floor(step / count),
      mime: idle.mime, data_base64: idle.frames[index],
    };
  }

  function clearFade() {
    if (!fade) return;
    fade.animation.cancel();
    fade = null;
    outgoing.hidden = true;
    outgoing.removeAttribute("src");
  }

  function fadeFromCurrent(duration) {
    if (!outgoing?.animate) return;
    clearFade();
    outgoing.src = image.src;
    outgoing.hidden = false;
    const animation = outgoing.animate([{ opacity: 1 }, { opacity: 0 }], { duration, fill: "forwards" });
    fade = { animation, fromSpeech: shown.playback_id !== undefined };
    animation.onfinish = () => { if (fade?.animation === animation) clearFade(); };
  }

  function display(frame, now = performance.now()) {
    if (!frame && idle) frame = idleFrame(now);
    if (frame) {
      if (shown && shown.playback_id !== frame.playback_id) {
        fadeFromCurrent(FADE_MS);
      } else if (frame.cycle !== undefined && shown?.cycle !== undefined &&
                 frame.cycle !== shown.cycle && idle.frames.length > 1) {
        // Keep eyelid motion in its recorded direction. Blend the seam into the following frames.
        fadeFromCurrent(Math.min(FADE_MS, idle.frameMs * idle.frames.length / 2));
      }
      if (!shown || shown.sequence !== frame.sequence || shown.data_base64 !== frame.data_base64 ||
          shown.mime !== frame.mime) {
        image.src = `data:${frame.mime};base64,${frame.data_base64}`;
        image.dataset.sequence = frame.sequence;
      }
      image.hidden = false;
      waiting.hidden = true;
    } else {
      clearFade();
      image.hidden = true;
      image.removeAttribute("src");
      delete image.dataset.sequence;
      waiting.hidden = false;
    }
    shown = frame;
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
      lastFrame: null, lastFrameAt: -Infinity,
    };
    // Resolves when the first frame is in hand (true) or the video ended or failed without one (false).
    let settle;
    const ready = new Promise((resolve) => { settle = resolve; });
    active = session;
    const cancel = () => { settle(false); if (active === session) stop(); };
    signal.addEventListener("abort", cancel, { once: true });
    session.controller.signal.addEventListener("abort", () => signal.removeEventListener("abort", cancel), { once: true });

    function paint(now) {
      const { sample, frame } = session.timeline.presentationAt(outputTime(context));
      if (sample !== null) {
        session.lastFrame = frame;
        session.lastFrameAt = frame ? now : -Infinity;
        if (!frame) {
          // A missing frame during audio cannot be retained in either image layer.
          const showingSpeech = shown?.playback_id !== undefined;
          if (showingSpeech || fade?.fromSpeech) clearFade();
          if (showingSpeech) shown = null;
        }
      }
      const held = sample === null && now - session.lastFrameAt < GAP_HOLD_MS ? session.lastFrame : null;
      display(frame ?? held, now);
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
    clearFade();
    if (shown?.cycle !== undefined) shown = null;
    const signature = loop && Object.hasOwn(SIGNATURES, loop.format) && SIGNATURES[loop.format];
    if (signature && Number.isInteger(loop.frame_ms) && loop.frame_ms >= 40 && loop.frame_ms <= 200 &&
        Array.isArray(loop.frames) && loop.frames.length > 0 && loop.frames.length <= 150 &&
        loop.frames.every((item) => typeof item === "string" && item.startsWith(signature.prefix))) {
      idle = { frames: loop.frames, frameMs: loop.frame_ms, mime: signature.mime, startedAt: performance.now() };
      idleTimer = setInterval(() => { if (!active) display(null); }, loop.frame_ms);
    }
    if (!active) display(null);
  }

  return { start, stop, setIdle };
}
