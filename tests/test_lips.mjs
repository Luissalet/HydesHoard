import assert from "node:assert/strict";
import { test } from "node:test";
import { MouthTimeline } from "../hyde_hoard/static/avatar.js";

test("phonetic cues follow absolute PCM offsets and pause at scheduling gaps", () => {
  const lips = new MouthTimeline();
  lips.schedule({ start: 5, end: 5.5, offsetFrames: 0, frames: 12000, sampleRate: 24000,
    visemes: [{ frame: 0, shape: "MBP" }, { frame: 6000, shape: "A" }] });
  lips.schedule({ start: 6, end: 6.5, offsetFrames: 12000, frames: 12000, sampleRate: 24000,
    visemes: [{ frame: 18000, shape: "O" }, { frame: 21900, shape: "rest" }] });
  assert.deepEqual([4, 5, 5.24, 5.25, 5.5, 5.9, 6, 6.25, 6.49, 6.5].map(time => lips.at(time)),
    ["rest", "MBP", "MBP", "A", "rest", "rest", "A", "O", "rest", "rest"]);
  assert.equal(lips.blocks.length, 0);
});

test("late animation ticks skip superseded shapes, including across blocks", () => {
  const lips = new MouthTimeline();
  for (let i = 0; i < 10; i++) {
    lips.schedule({ start: i, end: i+1, offsetFrames: 8000*i, frames: 8000, sampleRate: 8000,
      visemes: i === 4 ? [{ frame: i*8000, shape: "FV" }] : [] });
  }
  assert.equal(lips.at(2.5), "rest");
  assert.equal(lips.at(9.5), "FV");
  assert.equal(lips.at(12), "rest");
});
