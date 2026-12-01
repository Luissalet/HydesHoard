import assert from "node:assert/strict";
import { test } from "node:test";
import { createAvatarPanel } from "../hyde_hoard/static/avatar.js";

const png = "iVBORw0KGgo=";

test("live frames take over the resting loop and stopping returns to rest", async (t) => {
  const element = () => ({ hidden: false, dataset: {}, removeAttribute() {}, src: "" });
  const image = element(), waiting = element();
  const panel = createAvatarPanel({ image, waiting });
  const originalRAF = Object.getOwnPropertyDescriptor(globalThis, "requestAnimationFrame");
  const originalCancel = Object.getOwnPropertyDescriptor(globalThis, "cancelAnimationFrame");
  let paint;
  globalThis.requestAnimationFrame = (callback) => { paint = callback; return 1; };
  globalThis.cancelAnimationFrame = () => { paint = undefined; };
  const events = [
    { type: "start", playback_id: "reply", format: "png", sample_rate: 8000, fps: 25 },
    { type: "frame", playback_id: "reply", sequence: 0, sample: 0, data_base64: png },
    { type: "end", playback_id: "reply", state: "complete" },
  ];
  t.mock.method(globalThis, "fetch", async () =>
    new Response(events.map((event) => JSON.stringify(event)).join("\n") + "\n"));
  try {
    panel.setIdle({ format: "jpeg", frame_ms: 80, frames: ["/9j/A"] });
    assert.equal(image.dataset.sequence, "idle-0");
    const context = { currentTime: 1.01 };
    const playback = panel.start({ job_id: "reply", avatar_url: "/synthetic" }, context, new AbortController().signal);
    assert.equal(await playback.ready, true);
    playback({ start: 1, end: 1.1, frames: 800, offsetFrames: 0, sampleRate: 8000 });
    paint(100);
    assert.equal(image.dataset.sequence, 0);
    assert.equal(image.src, `data:image/png;base64,${png}`);
    panel.stop();
    assert.equal(image.dataset.sequence, "idle-0");
    assert.equal(image.src, "data:image/jpeg;base64,/9j/A");
  } finally {
    panel.stop();
    panel.setIdle(null);
    if (originalRAF) Object.defineProperty(globalThis, "requestAnimationFrame", originalRAF);
    else delete globalThis.requestAnimationFrame;
    if (originalCancel) Object.defineProperty(globalThis, "cancelAnimationFrame", originalCancel);
    else delete globalThis.cancelAnimationFrame;
  }
});
