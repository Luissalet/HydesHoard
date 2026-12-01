import assert from "node:assert/strict";
import { test } from "node:test";
import { createAvatarPanel, FrameTimeline, outputTime } from "../hyde_hoard/static/avatar.js";
import { playSpeech } from "../hyde_hoard/static/voice.js";

const png = "iVBORw0KGgo=";
function frame(sequence, sample, playback_id = "reply") {
  return { type: "frame", playback_id, sequence, sample, data_base64: png };
}

test("presentation uses sample offsets, output time, gaps and late frames", () => {
  const video = new FrameTimeline("reply");
  assert.equal(video.event(frame(0, 0)), false);
  assert.equal(video.event({
    type: "start", playback_id: "reply", format: "png", sample_rate: 8000, fps: 25,
  }), true);
  for (const [sequence, sample] of [[0, 0], [1, 320], [2, 640], [3, 960]]) {
    assert.equal(video.event(frame(sequence, sample)), true);
  }
  assert.equal(video.event(frame(4, 1280, "another-job")), false);
  assert.equal(video.event(frame(3, 960)), false);
  video.schedule({ start: 1, end: 1.08, frames: 640, offsetFrames: 0, sampleRate: 8000 });
  video.schedule({ start: 1.2, end: 1.4, frames: 1600, offsetFrames: 640, sampleRate: 8000 });
  const context = { currentTime: 1.23, getOutputTimestamp: () => ({ contextTime: 1.05, performanceTime: 20 }) };
  assert.equal(video.frameAt(.99), null);
  assert.equal(video.frameAt(outputTime(context)).sequence, 1);
  assert.equal(video.frameAt(1.1), null);
  assert.equal(video.frameAt(1.205).sequence, 2);
  assert.equal(video.frameAt(1.25).sequence, 3);
  assert.equal(video.frameAt(1.39).sequence, 3); // 150 ms after the last frame: still within the 200 ms hold
  assert.equal(outputTime({ currentTime: 9, getOutputTimestamp: () => ({ performanceTime: 0 }) }), 9);
});

test("audio schedules unchanged PCM even when the visual observer fails", async () => {
  const realFetch = globalThis.fetch;
  const samples = "\0\0\x00\x60";
  const records = [
    { type: "start", encoding: "pcm_s16le", channels: 1, sample_rate: 8000, buffer_target_ms: 1 },
    { type: "audio", frames: 2, offset_frames: 0, data_base64: btoa(samples) },
    { type: "audio", frames: 2, offset_frames: 2, data_base64: btoa(samples) },
    { type: "end", state: "succeeded" },
  ];
  globalThis.fetch = async () => new Response(records.map((event) => JSON.stringify(event)).join("\n") + "\n");
  const played = [], scheduled = [];
  const context = {
    currentTime: 3, destination: {},
    createBuffer(_count, length, sampleRate) {
      const channel = new Float32Array(length);
      return { length, sampleRate, duration: length / sampleRate, getChannelData: () => channel };
    },
    createBufferSource() {
      const source = new EventTarget();
      source.connect = () => {};
      source.disconnect = () => {};
      source.stop = () => {};
      source.start = (time) => {
        played.push([time, [...source.buffer.getChannelData(0)]]);
        setImmediate(() => source.dispatchEvent(new Event("ended")));
      };
      return source;
    },
  };
  try {
    await playSpeech("/synthetic", context, new AbortController().signal, null, null, (block) => {
      scheduled.push(block);
      if (block.offsetFrames === 0) throw new Error("synthetic observer failure");
    });
    assert.deepEqual(played.map(([, pcm]) => pcm), [[0, .75], [0, .75]]);
    assert.deepEqual(scheduled.map((block) => block.offsetFrames), [0, 2]);
    assert.equal(played[0][0], 3.02);
    assert.equal(scheduled[0].end, scheduled[1].start);
  } finally {
    globalThis.fetch = realFetch;
  }
});

test("with a hold, no voice plays until the video is ready, then all of it plays in order", async () => {
  const realFetch = globalThis.fetch;
  const samples = "\0\0\x00\x60";
  const records = [
    { type: "start", encoding: "pcm_s16le", channels: 1, sample_rate: 8000, buffer_target_ms: 1 },
    { type: "audio", frames: 2, offset_frames: 0, data_base64: btoa(samples) },
    { type: "audio", frames: 2, offset_frames: 2, data_base64: btoa(samples) },
    { type: "end", state: "succeeded" },
  ];
  globalThis.fetch = async () => new Response(records.map((event) => JSON.stringify(event)).join("\n") + "\n");
  const played = [];
  const context = {
    currentTime: 3, destination: {},
    createBuffer(_count, length, sampleRate) {
      const channel = new Float32Array(length);
      return { length, sampleRate, duration: length / sampleRate, getChannelData: () => channel };
    },
    createBufferSource() {
      const source = new EventTarget();
      source.connect = () => {};
      source.disconnect = () => {};
      source.stop = () => {};
      source.start = (time) => {
        played.push(time);
        setImmediate(() => source.dispatchEvent(new Event("ended")));
      };
      return source;
    },
  };
  let open;
  const hold = new Promise((resolve) => { open = resolve; });
  try {
    const done = playSpeech("/synthetic", context, new AbortController().signal, null, null, null, hold);
    await new Promise((resolve) => setTimeout(resolve, 30));
    assert.deepEqual(played, []);
    context.currentTime = 5;
    open(true);
    await done;
    assert.deepEqual(played, [5.02, 5.02 + 2 / 8000]);
  } finally {
    globalThis.fetch = realFetch;
  }
});

test("a frame is held for 200 ms so one drawn frame in four still covers the gap", () => {
  const video = new FrameTimeline("reply");
  video.event({ type: "start", playback_id: "reply", format: "png", sample_rate: 8000, fps: 25 });
  video.event(frame(0, 0));
  video.event(frame(1, 640));
  video.schedule({ start: 1, end: 2, frames: 8000, offsetFrames: 0, sampleRate: 8000 });
  assert.equal(video.frameAt(1.079).sequence, 0);
  assert.equal(video.frameAt(1.081).sequence, 1);
  assert.equal(video.frameAt(1.279).sequence, 1);
  assert.equal(video.frameAt(1.29), null);
});

for (const ending of ["error", "abort"]) {
  test(`a hold that settles after the voice ended (${ending}) never schedules audio`, async () => {
    const realFetch = globalThis.fetch;
    const samples = "\0\0\x00\x60";
    const records = [
      { type: "start", encoding: "pcm_s16le", channels: 1, sample_rate: 8000, buffer_target_ms: 1 },
      ...Array.from({ length: 8 }, (_, k) => ({ type: "audio", frames: 2, offset_frames: 2 * k, data_base64: btoa(samples) })),
      ...(ending === "error" ? [{ type: "end", state: "error", reason: "voice_unavailable" }] : []),
    ];
    const controller = new AbortController();
    globalThis.fetch = async () => {
      if (ending === "error") return new Response(records.map((event) => JSON.stringify(event)).join("\n") + "\n");
      // abort case: the stream stays open after its blocks until the owner stops the voice
      const body = new ReadableStream({ start(stream) {
        stream.enqueue(new TextEncoder().encode(records.map((event) => JSON.stringify(event)).join("\n") + "\n"));
        controller.signal.addEventListener("abort", () => stream.error(new DOMException("aborted", "AbortError")));
      } });
      return new Response(body);
    };
    let started = 0;
    const context = {
      currentTime: 3, destination: {},
      createBuffer(_count, length, sampleRate) {
        const channel = new Float32Array(length);
        return { length, sampleRate, duration: length / sampleRate, getChannelData: () => channel };
      },
      createBufferSource() {
        const source = new EventTarget();
        source.connect = () => {};
        source.disconnect = () => {};
        source.stop = () => {};
        source.start = () => { started += 1; };
        return source;
      },
    };
    let open;
    const hold = new Promise((resolve) => { open = resolve; });
    try {
      const done = playSpeech("/synthetic", context, controller.signal, null, null, null, hold)
        .then(() => null, (error) => error);
      await new Promise((resolve) => setTimeout(resolve, 30));
      if (ending === "abort") controller.abort();
      assert.ok(await done instanceof Error);
      open(true);
      await new Promise((resolve) => setTimeout(resolve, 30));
      assert.equal(started, 0);
    } finally {
      globalThis.fetch = realFetch;
    }
  });
}

function panelClock(t) {
  let now = 1000, nextId = 0;
  const intervals = new Map(), painters = new Map(), fades = [];
  const originalNow = Object.getOwnPropertyDescriptor(performance, "now");
  Object.defineProperty(performance, "now", { value: () => now, configurable: true });
  t.after(() => {
    if (originalNow) Object.defineProperty(performance, "now", originalNow);
    else delete performance.now;
  });

  const fakes = {
    setInterval(callback) { intervals.set(++nextId, callback); return nextId; },
    clearInterval(id) { intervals.delete(id); },
    requestAnimationFrame(callback) { painters.set(++nextId, callback); return nextId; },
    cancelAnimationFrame(id) { painters.delete(id); },
  };
  for (const [name, value] of Object.entries(fakes)) {
    const original = Object.getOwnPropertyDescriptor(globalThis, name);
    Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
    t.after(() => {
      if (original) Object.defineProperty(globalThis, name, original);
      else delete globalThis[name];
    });
  }

  const element = () => ({ hidden: true, dataset: {}, src: "", removeAttribute() { this.src = ""; } });
  const image = element(), outgoing = element(), waiting = element();
  outgoing.animate = (keyframes, options) => {
    const animation = {
      keyframes, options, cancelled: false,
      cancel() { this.cancelled = true; },
      finish() { this.onfinish(); },
    };
    fades.push(animation);
    return animation;
  };

  function advance(elapsed) {
    now = 1000 + elapsed;
    for (const tick of intervals.values()) tick();
    const pending = [...painters.values()];
    painters.clear();
    for (const paint of pending) paint(now);
  }

  return { panel: createAvatarPanel({ image, outgoing, waiting }), advance, image, outgoing, waiting, fades };
}

const resting = { format: "jpeg", frame_ms: 80, frames: ["/9j/A", "/9j/B", "/9j/C"] };

test("the resting clip keeps its recorded order and only blends at the wrap", (t) => {
  const { panel, advance, image, outgoing, waiting, fades } = panelClock(t);
  panel.setIdle(resting);
  assert.equal(image.hidden, false);
  assert.equal(waiting.hidden, true);
  assert.equal(outgoing.hidden, true);
  const shown = [image.src.slice(-1)];
  for (const elapsed of [80, 160, 240, 320, 400]) {
    advance(elapsed);
    shown.push(image.src.slice(-1));
  }
  assert.deepEqual(shown, ["A", "B", "C", "A", "B", "C"]);
  assert.equal(fades.length, 1);
  assert.equal(outgoing.src, "data:image/jpeg;base64,/9j/C");
  assert.deepEqual(fades[0].keyframes, [{ opacity: 1 }, { opacity: 0 }]);
  assert.equal(fades[0].options.duration, 120); // half this short synthetic loop
  fades[0].finish();
  assert.equal(outgoing.hidden, true);

  panel.setIdle({ ...resting, frames: ["/9j/D"] });
  advance(720);
  assert.equal(image.src, "data:image/jpeg;base64,/9j/D");
  assert.equal(fades.length, 1);

  panel.setIdle({ ...resting, frames: ["not-a-jpeg"] });
  assert.equal(image.hidden, true);
  assert.equal(waiting.hidden, false);
});

test("speech fades in on its first presented frame, holds through a gap and fades back to rest", async (t) => {
  const { panel, advance, image, outgoing, fades } = panelClock(t);
  const records = [
    { type: "start", playback_id: "reply", format: "png", sample_rate: 8000, fps: 25 },
    { ...frame(0, 0), data_base64: "iVBORw0KGgoA" },
    { ...frame(1, 640), data_base64: "iVBORw0KGgoB" },
    { ...frame(2, 1280), data_base64: "iVBORw0KGgoC" },
    { type: "end", playback_id: "reply", state: "complete" },
  ];
  t.mock.method(globalThis, "fetch", async () =>
    new Response(records.map((event) => JSON.stringify(event)).join("\n") + "\n"));

  panel.setIdle(resting);
  const context = { currentTime: 0 };
  const schedule = panel.start({ avatar_url: "/synthetic", job_id: "reply" }, context, new AbortController().signal);
  assert.equal(await schedule.ready, true);
  await new Promise(setImmediate);
  schedule({ start: 1, end: 1.08, frames: 640, offsetFrames: 0, sampleRate: 8000 });
  schedule({ start: 1.2, end: 1.28, frames: 640, offsetFrames: 640, sampleRate: 8000 });
  schedule({ start: 2, end: 2.08, frames: 640, offsetFrames: 1280, sampleRate: 8000 });

  advance(40);
  assert.equal(image.dataset.sequence, "idle-0");
  assert.equal(fades.length, 0);

  context.currentTime = 1.05;
  advance(80);
  assert.equal(image.dataset.sequence, 0);
  assert.equal(outgoing.src, "data:image/jpeg;base64,/9j/A");
  assert.equal(fades[0].options.duration, 160);

  context.currentTime = 1.12;
  advance(120);
  assert.equal(image.dataset.sequence, 0);
  assert.equal(fades.length, 1);

  context.currentTime = 1.22;
  advance(200);
  assert.equal(image.dataset.sequence, 1);
  assert.equal(fades.length, 1);

  context.currentTime = 1.29;
  advance(280);
  assert.equal(image.dataset.sequence, 1);
  fades[0].finish();
  assert.equal(outgoing.hidden, true);

  advance(360);
  assert.equal(image.dataset.sequence, "idle-1");
  assert.equal(outgoing.src, "data:image/png;base64,iVBORw0KGgoB");
  assert.equal(fades.length, 2);

  context.currentTime = 2.02;
  advance(400);
  assert.equal(image.dataset.sequence, 2);
  assert.equal(fades[1].cancelled, true);

  panel.stop();
  assert.equal(fades.length, 4);
  assert.equal(image.dataset.sequence, "idle-2");
  assert.equal(outgoing.src, "data:image/png;base64,iVBORw0KGgoC");
  fades[2].finish();
  assert.equal(outgoing.hidden, false);  // completion of a superseded fade leaves the current one alone
  panel.setIdle(null);
  assert.equal(fades[3].cancelled, true);
  assert.equal(outgoing.hidden, true);
  assert.equal(image.hidden, true);
});


async function sparseVideoReply(t, panel, context) {
  const events = [
    { type: "start", playback_id: "reply", format: "png", sample_rate: 8000, fps: 25 },
    frame(0, 0),
    { type: "end", playback_id: "reply", state: "complete" },
  ];
  t.mock.method(globalThis, "fetch", async () =>
    new Response(events.map((event) => JSON.stringify(event)).join("\n") + "\n"));
  panel.setIdle(resting);
  const schedule = panel.start({ avatar_url: "/synthetic", job_id: "reply" }, context, new AbortController().signal);
  assert.equal(await schedule.ready, true);
  await new Promise(setImmediate);
  return schedule;
}

test("continuous audio does not display an expired speech frame", async (t) => {
  const { panel, advance, image, outgoing } = panelClock(t);
  const context = { currentTime: 0 };
  const schedule = await sparseVideoReply(t, panel, context);
  schedule({ start: 1, end: 2, frames: 8000, offsetFrames: 0, sampleRate: 8000 });

  context.currentTime = 1.199;
  advance(199);
  assert.equal(image.dataset.sequence, 0);

  context.currentTime = 1.201;
  advance(201);
  assert.match(image.dataset.sequence, /^idle-/);
  assert.equal(outgoing.hidden, true);
  assert.equal(outgoing.src, "");
});

for (const gapMs of [40, 200]) {
  test("resumed audio discards an expired speech frame after a " + gapMs + " ms gap", async (t) => {
    const { panel, advance, image, outgoing } = panelClock(t);
    const context = { currentTime: 0 };
    const schedule = await sparseVideoReply(t, panel, context);
    const resumeAt = 1.2 + gapMs / 1000;
    schedule({ start: 1, end: 1.2, frames: 1600, offsetFrames: 0, sampleRate: 8000 });
    schedule({ start: resumeAt, end: resumeAt + .02, frames: 160, offsetFrames: 1600, sampleRate: 8000 });

    context.currentTime = 1.199;
    advance(199);
    assert.equal(image.dataset.sequence, 0);

    context.currentTime = 1.22;
    advance(220);
    assert.equal(image.dataset.sequence, 0);

    if (gapMs === 200) {
      context.currentTime = 1.37;
      advance(370);
      assert.match(image.dataset.sequence, /^idle-/);
      assert.match(outgoing.src, /^data:image\/png;/);
    }

    context.currentTime = resumeAt + .001;
    advance(201 + gapMs);
    assert.match(image.dataset.sequence, /^idle-/);
    assert.equal(outgoing.hidden, true);
    assert.equal(outgoing.src, "");

    context.currentTime = resumeAt + .021;
    advance(221 + gapMs);
    assert.match(image.dataset.sequence, /^idle-/);
  });
}
