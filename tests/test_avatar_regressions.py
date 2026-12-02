"""Regressions found in review of the avatar engine: a failed background feed, a frame gap while motion moves on,
and a second stop. The pipeline and the worker process are doubles."""
import json
from queue import Empty, Queue
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from hyde_hoard import avatar_ditto as ditto
from hyde_hoard import avatar_worker as worker
from hyde_hoard.avatar_engine import AvatarEngine


class Pipeline:
    audio2motion = SimpleNamespace(valid_clip_len=10, overlap_v2=10)
    worker_exception = None
    thread_list = ()

    def __init__(self):
        self.chunks = 0
        self.fail_at = None
        self.failed_in = None
        self.failure = threading.Event()

    def setup(self, *_args, **_kwargs):
        self.warp_f3d_queue = Queue()
        self.stop_event = threading.Event()

    def setup_Nd(self, **_kwargs):
        pass

    def run_chunk(self, *_args):
        self.chunks += 1
        if self.chunks == self.fail_at:
            self.failed_in = threading.current_thread()
            self.failure.set()
            raise RuntimeError("synthetic run_chunk failure")

    def motion(self, number):
        self.warp_f3d_queue.put(number)
        try:
            frame = self.warp_f3d_queue.get_nowait()
        except Empty:
            return
        target = ditto.FrameSink.target
        if target is not None:
            target(frame)

    def close(self):
        pass


@pytest.fixture
def pipeline_job(tmp_path, monkeypatch):
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(ditto, "time", SimpleNamespace(
        monotonic=lambda: clock.now, sleep=time.sleep,
    ))
    monkeypatch.setattr(ditto, "encode_jpeg", lambda *_args: b"\xff\xd8\xffsynthetic")
    sdk = Pipeline()
    runtime = ditto.Runtime()
    runtime.state, runtime.sdk = "ready", sdk
    runtime.tuning.update(every=2, adapt=1)
    monkeypatch.setattr(ditto, "RUNTIME", runtime)
    monkeypatch.setattr(ditto.FrameSink, "target", None)
    reference = tmp_path / "synthetic.png"
    reference.touch()
    setup = worker.parse_start({"avatar_id": "demo", "playback_id": "qa", "sample_rate": 16000})
    job = worker.Job(setup, ditto.Engine, reference)
    try:
        yield sdk, job, clock, runtime
    finally:
        if job.state in ("open", "finishing"):
            job.cancel()
        assert runtime.busy.acquire(timeout=3), "synthetic job kept the engine busy"
        runtime.busy.release()


def upload(job, seconds):
    for sequence in range(seconds):
        job.push({"offset_samples": 16000 * sequence, "samples": 16000,
                  "sequence": sequence, "marks": []}, bytes(32000))


def test_background_feed_failure_closes_the_job(pipeline_job):
    sdk, job, _clock, _runtime = pipeline_job
    sdk.fail_at = 18
    try:
        upload(job, 4)
    except worker.Failure as error:
        # The base feeds this same window synchronously.
        assert error.code == "engine_failed"
    else:
        for number in range(12):
            sdk.motion(number)
        assert sdk.failure.wait(3), "background feed did not reach the failing window"
        sdk.failed_in.join(3)
        assert not sdk.failed_in.is_alive()
        try:
            job.finish()
        except worker.Failure:
            pass
    assert job.state == "error", f"run_chunk raised but the job reports {job.state}"


@pytest.mark.parametrize("adapt", [1, 0], ids=["adapt_on", "adapt_off"])
def test_stream_survives_forward_motion_during_a_frame_gap(pipeline_job, monkeypatch, adapt):
    sdk, job, clock, _runtime = pipeline_job
    if hasattr(job.engine, "cadence"):
        job.engine.cadence.adapt = bool(adapt)
    upload(job, 20)
    sdk.motion(0)
    assert len(job.frames) == 1

    frontier = 0

    def wait_for_frame(timeout):
        nonlocal frontier
        assert timeout <= worker.STREAM_IDLE
        assert frontier < 450
        before = len(job.frames)
        job.cond.release()
        try:
            start = frontier
            if start == 0:
                # Model motion advances at 25 fps but is 1.5 s behind the wall clock.
                frontier = round(timeout * ditto.DITTO_FPS)
                for number in range(1, frontier + 1):
                    clock.now = 101.5 + number / ditto.DITTO_FPS
                    sdk.motion(number)
            else:
                # The model catches up at the end of the gap.
                frontier = 450
                for number in range(start + 1, frontier + 1):
                    sdk.motion(number)
                job.finish()
        finally:
            job.cond.acquire()
        return len(job.frames) > before or job.state == "complete"

    monkeypatch.setattr(job.cond, "wait", wait_for_frame)
    packets = []
    job.stream(lambda packet: packets.append(json.loads(packet)))
    assert packets[-1]["state"] == "complete", (
        f"stream ended {packets[-1]['state']} after motion advanced to {frontier}; "
        f"sent {sum(packet['type'] == 'frame' for packet in packets)} frame(s)"
    )


def test_repeated_stop_returns_only_after_child_exits(tmp_path):
    stopping = threading.Event()
    allow_exit = threading.Event()
    entered_stop = threading.Event()
    returned = threading.Event()

    class Process:
        code = None

        def poll(self):
            return self.code

        def terminate(self):
            stopping.set()

        def wait(self, timeout=None):
            assert allow_exit.wait(3)
            self.code = 0
            return self.code

    engine = AvatarEngine(tmp_path, sys.executable)
    process = Process()
    engine.process, engine.state = process, "running"
    outcomes = []

    def first_stop():
        outcomes.append(("first", engine.stop()["state"], process.poll()))

    def second_stop():
        entered_stop.set()
        outcomes.append(("second", engine.stop()["state"], process.poll()))
        returned.set()

    first = threading.Thread(target=first_stop, daemon=True)
    second = threading.Thread(target=second_stop, daemon=True)
    first.start()
    try:
        assert stopping.wait(3)
        second.start()
        assert entered_stop.wait(3)
        returned.wait(0.3)
    finally:
        allow_exit.set()
        first.join(3)
        if second.ident is not None:
            second.join(3)
    assert sorted(outcomes) == [("first", "stopped", 0), ("second", "stopped", 0)], outcomes
