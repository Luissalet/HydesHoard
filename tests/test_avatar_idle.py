"""Exercise the silent rehearsal with generated frame numbers and zero-valued audio."""

from types import SimpleNamespace

import pytest

from hyde_hoard import avatar_ditto


class SilentPipeline:
    audio2motion = SimpleNamespace(valid_clip_len=10, overlap_v2=2)
    worker_exception = None

    def setup(self, *_args, **_kwargs):
        self.writer = avatar_ditto.FrameSink()
        self.frame_number = 0

    def setup_Nd(self, **_kwargs):
        pass

    def run_chunk(self, chunk, _):
        assert len(chunk) == avatar_ditto.WINDOW and not any(chunk)
        for _ in range(5):  # five new motion frames per hop
            self.writer(self.frame_number, fmt="rgb")
            self.frame_number += 1

    def close(self):
        pass


SILENCE = SimpleNamespace(
    zeros=lambda length, dtype: bytes(length),
    pad=lambda chunk, padding: chunk + bytes(padding[1]),
    float32=None,
)


@pytest.mark.parametrize("every", [1, 2, 3])
def test_idle_capture_skips_startup_and_retains_six_seconds_in_order(monkeypatch, every):
    runtime = avatar_ditto.Runtime()
    runtime.tuning["every"] = every

    def encode(number, width, height):
        assert (width, height) == (512, 512)
        return bytes([number])

    monkeypatch.setattr(avatar_ditto, "encode_jpeg", encode)
    monkeypatch.setattr(avatar_ditto, "RUNTIME", runtime)
    runtime._rehearse(SilentPipeline(), "synthetic-portrait", SILENCE)
    runtime.state = "ready"

    assert avatar_ditto.Engine.idle() == {
        "format": "jpeg",
        "frame_ms": 40 * every,
        "frames": [bytes([number]) for number in range(10, 160, every)],
    }
    assert avatar_ditto.FrameSink.target is None


def test_rehearsal_disconnects_its_frame_sink_on_pipeline_failure(monkeypatch):
    runtime = avatar_ditto.Runtime()
    sdk = SilentPipeline()
    monkeypatch.setattr(avatar_ditto, "encode_jpeg", lambda number, _w, _h: bytes([number]))

    def fail():
        raise RuntimeError("synthetic pipeline failure")

    monkeypatch.setattr(sdk, "close", fail)
    with pytest.raises(RuntimeError, match="synthetic pipeline failure"):
        runtime._rehearse(sdk, "synthetic-portrait", SILENCE)
    assert avatar_ditto.FrameSink.target is None
    assert runtime.idle == []
