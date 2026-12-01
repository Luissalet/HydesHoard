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
  assert.equal(video.frameAt(1.39).sequence, 3); // 150 ms after the last frame: still within the 160 ms hold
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

test("a frame is held for 160 ms so one drawn frame in three still covers the gap", () => {
  const video = new FrameTimeline("reply");
  video.event({ type: "start", playback_id: "reply", format: "png", sample_rate: 8000, fps: 25 });
  video.event(frame(0, 0));
  video.event(frame(1, 640));
  video.schedule({ start: 1, end: 2, frames: 8000, offsetFrames: 0, sampleRate: 8000 });
  assert.equal(video.frameAt(1.079).sequence, 0);
  assert.equal(video.frameAt(1.081).sequence, 1);
  assert.equal(video.frameAt(1.239).sequence, 1);
  assert.equal(video.frameAt(1.25), null);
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

test("at rest the panel loops the resting frames forwards and backwards, and live frames take over", () => {
  const nodes = {};
  const element = () => ({ hidden: false, dataset: {}, removeAttribute() {}, src: "" });
  const image = element(), waiting = element();
  const panel = createAvatarPanel({ image, waiting });
  const realNow = performance.now;
  try {
    let now = 0;
    performance.now = () => now;
    panel.setIdle({ format: "jpeg", frame_ms: 80, frames: ["/9j/A", "/9j/B", "/9j/C"] });
    const shown = [];
    for (let step = 0; step < 6; step++) {
      now = step * 80;
      panel.stop();
      shown.push(image.src.slice(-1));
      assert.equal(image.hidden, false);
      assert.equal(waiting.hidden, true);
    }
    assert.deepEqual(shown, ["A", "B", "C", "B", "A", "B"]);
    panel.setIdle(null);
    panel.stop();
    assert.equal(image.hidden, true);
    assert.equal(waiting.hidden, false);
    panel.setIdle({ format: "jpeg", frame_ms: 80, frames: ["not-a-jpeg"] });
    panel.stop();
    assert.equal(image.hidden, true);  // an invalid loop is ignored: the waiting picture stays
  } finally {
    performance.now = realNow;
    panel.setIdle(null);
  }
});
