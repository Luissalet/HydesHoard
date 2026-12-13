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

// Web Audio blocks may be delivered well ahead of playback, or have a gap between them.
// Keep the shape from the preceding block only while real samples are on screen.
export class MouthTimeline {
  constructor() {
    this.blocks = [];
    this.shape = "rest";
  }

  schedule(block) {
    this.blocks.push(block);
  }

  at(time) {
    while (this.blocks.length && this.blocks[0].end <= time) {
      const block = this.blocks.shift();
      this.shape = block.visemes?.at(-1)?.shape ?? this.shape;
    }
    const sample = presentedSample(this.blocks, time);
    if (sample == null) return "rest";
    let shape = this.shape;
    for (const mark of this.blocks[0].visemes ?? []) {
      if (sample < mark.frame) break;
      shape = mark.shape;
    }
    return shape;
  }
}

// Half width, opening, upper teeth, tongue, smile, lower lip tuck. Units on a 512 px portrait.
const MOUTH = {
  rest: [39, 0, 0, 0, 6, 0], MBP: [35, 0, 0, 0, 1, 0], FV: [34, 9, 8, 0, 2, 4],
  A: [39, 37, 6, 11, 3, 0], E: [44, 21, 7, 5, 6, 0], I: [46, 11, 7, 1, 7, 0],
  O: [25, 32, 1, 4, 0, 0], U: [18, 19, 0, 1, 0, 0], L: [36, 20, 6, 16, 3, 0],
  S: [40, 9, 6, 0, 5, 0], T: [36, 14, 6, 6, 3, 0], K: [35, 24, 4, 3, 2, 0],
};

function drawPortrait(canvas, pose, blink) {
  const c = canvas.getContext("2d");
  const [w, gap, teeth, tongue, smile, tuck] = pose;
  const ink = "#282138", face = "#f4b282", shade = "#d78063";
  function path(d, color, stroke = null, width = 1) {
    const p = new Path2D(d);
    if (color) { c.fillStyle = color; c.fill(p); }
    if (stroke) { c.strokeStyle = stroke; c.lineWidth = width; c.stroke(p); }
    return p;
  }
  function oval(x, y, rx, ry, color) {
    c.fillStyle = color;
    c.beginPath();
    c.ellipse(x, y, rx, ry, 0, 0, Math.PI * 2);
    c.fill();
  }
  c.save();
  c.scale(canvas.width / 512, canvas.height / 512);
  c.lineCap = c.lineJoin = "round";
  const bg = c.createLinearGradient(0, 0, 440, 512);
  bg.addColorStop(0, "#184b53"); bg.addColorStop(1, "#54a690");
  c.fillStyle = bg;
  c.fillRect(0, 0, 512, 512);
  oval(256, 265, 211, 211, "#e5f5ce29");
  path("M73 198Q56 90 177 66Q216 9 311 44Q402 51 422 157Q462 203 416 283L384 344H126L83 280Q52 245 73 198Z", ink);
  path("M201 326L197 417Q99 438 70 512H442Q413 438 315 417L311 326Z", face);
  path("M201 340L198 406Q252 442 313 392L311 340Z", shade);
  path("M48 512Q51 445 184 417L191 390Q256 420 321 390L328 417Q461 445 464 512Z", "#173249");
  path("M184 417Q256 455 328 417M156 454L138 512M356 454L374 512", null, "#41627a", 4);
  for (const x of [126,386]) {
    oval(x,248,32,45,face); oval(x,250,18,26,shade);
    oval(x,289,9,10,"#ffd177");
  }
  const chin = 389 + gap * .29;
  path(`M125 196Q132 70 257 79Q388 81 387 209L380 279Q371 347 290 ${chin-6}Q256 ${chin+8} 222 ${chin-6}Q141 347 132 279Z`, face);
  path("M116 230Q78 141 153 89Q194 30 302 50Q415 58 394 230Q367 211 336 119Q314 172 215 174Q245 162 251 139Q214 178 143 185L136 232Z", ink);
  path("M122 146Q147 83 216 82M184 124Q218 77 284 76M346 83Q384 107 386 147", null, "#51405b", 9);
  for (const side of [-1,1]) {
    c.save();
    c.translate(256,0); c.scale(side,1);
    oval(85,278,27,12,"#ed936e");
    path("M30 204Q58 187 90 200", null, ink, 8);
    oval(61,239,29,17*(1-blink),"#ffebcf");
    if (blink < .93) {
      oval(58,239,12,16*(1-blink),ink);
      oval(54,235,4,4*(1-blink),"#fff5dc");
    }
    path(`M32 239 Q60 ${205+44*blink} 90 239 L96 236`, null, ink, 5);
    oval(62,240,49,43,"#fff8cd16");
    path("M13 232C12 207 112 202 111 231Q110 280 65 280Q17 281 13 232Z M111 229L134 222", null, ink, 5);
    for (const [x,y] of [[43,270],[62,278],[55,265]]) oval(x,y,2,2,"#b96852");
    c.restore();
  }
  path("M243 232Q256 224 269 232", null, ink, 5);
  path("M254 252L245 277Q243 285 261 284", null, "#bb644f", 4);
  c.translate(256,313);
  const lip = `M${-w} ${-smile} Q0 ${smile-gap*.45} ${w} ${-smile} Q0 ${smile+gap*1.55} ${-w} ${-smile}Z`;
  path(`M${-w*.56} ${gap*.55+6-tuck} Q0 ${gap+13-tuck} ${w*.56} ${gap*.55+6-tuck}`, null, "#db826d", 6);
  const opening = path(lip, "#57243a", "#792d38", 4);
  c.clip(opening);
  if (teeth > 0) path(`M-31 -18H31V${teeth-gap*.23-2}Q0 ${teeth-gap*.23+3} -31 ${teeth-gap*.23-2}Z`, "#fff2de");
  if (tongue > 0) oval(0, gap*.78+10-tongue, 22, 10, "#e4777d");
  c.restore();
}

export function createLipPortrait(canvas) {
  let raf, active;
  function paint(shape, pose, blink = 0) {
    canvas.dataset.shape = shape;
    drawPortrait(canvas, pose, blink);
  }
  function stop() {
    if (active) {
      cancelAnimationFrame(raf);
      active.signal.removeEventListener("abort", stop);
      active = null;
    }
    if (!canvas.hidden) paint("rest", MOUTH.rest);
  }
  function start(context, signal) {
    stop();
    if (signal.aborted) return;
    const timeline = new MouthTimeline();
    active = { signal, timeline };
    signal.addEventListener("abort", stop, { once: true });
    let pose = MOUTH.rest;
    let last = context.currentTime;
    function tick() {
      if (active?.timeline !== timeline) return;
      const time = outputTime(context);
      const shape = timeline.at(time);
      const goal = MOUTH[shape] ?? MOUTH.rest;
      const mix = shape === "MBP" || shape === "rest" ? 1 : Math.min(1, Math.max(0, time-last)*38);
      pose = pose.map((value, i) => value + (goal[i]-value)*mix);
      const blink = Math.max(0, 1 - Math.abs(time%3.8 - 2.5)*12);
      paint(shape, pose, blink);
      last = time;
      raf = requestAnimationFrame(tick);
    }
    raf = requestAnimationFrame(tick);
    return block => timeline.schedule(block);
  }
  return { start, stop };
}
