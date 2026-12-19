"""The avatar worker contract and the child process Hyde owns, with synthetic PCM only."""
import base64
import json
import socket
import sys
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from hyde_hoard import avatar_worker
from hyde_hoard.avatar_engine import AvatarEngine
from .test_avatar import OWNER, PCM, create_synthetic_app, exchange, record_list

JPEG_ENGINE = '''
class Engine:
    FORMAT = "jpeg"

    def __init__(self, setup, reference, emit):
        self.emit, self.rate, self.sent = emit, setup["sample_rate"], 0

    def push(self, offset, samples, pcm, marks):
        image = b"\\xff\\xd8\\xff" + b"synthetic" if REAL else b"not-a-jpeg"
        while self.sent * self.rate // 25 < offset + samples:
            self.emit(self.sent * self.rate // 25, image)
            self.sent += 1

    def finish(self):
        pass

    def cancel(self):
        pass
'''


def start(tmp_path, engine="numbered"):
    worker = AvatarEngine(tmp_path / "worker", sys.executable, engine, startup_timeout=30)
    state = worker.start()
    return worker, state


@pytest.fixture
def worker(tmp_path):
    engine, state = start(tmp_path)
    assert state == {"state": "running", "engine": "numbered"}, engine.log_file.read_text(errors="replace")
    try:
        yield engine
    finally:
        engine.stop()


def remote(engine, token=None):
    secret = token or engine.token_file.read_text(encoding="ascii")
    return httpx.Client(base_url=f"http://127.0.0.1:{engine.port}/api", trust_env=False, timeout=5,
                        headers={"Authorization": f"Bearer {secret}"})


def chunk(sequence, offset, samples=640):
    return {"sequence": sequence, "offset_samples": offset, "samples": samples,
            "data_base64": base64.b64encode(b"\0\x10" * samples).decode()}


def frames(client, job_id):
    with client.stream("GET", f"/avatar/jobs/{job_id}/frames") as response:
        response.raise_for_status()
        return [json.loads(item) for item in response.iter_lines() if item]


def test_worker_requires_its_token_and_numbers_frames_by_source_sample(worker):
    with remote(worker, "wrong") as client:
        assert client.get("/health").status_code == 401
        assert client.post("/shutdown", json={}).status_code == 401
    with remote(worker) as client:
        assert client.get("/health").json()["format"] == "png"
        assert client.get("/health").json()["busy"] is False
        job = client.post("/avatar/jobs", json={"job_id": "b" * 32, "avatar_id": "demo", "playback_id": "p1",
                                                 "sample_rate": 8000}).json()
        assert job == {"job_id": "b" * 32, "state": "open"}
        assert client.get("/health").json()["busy"] is True
        assert client.post(f"/avatar/jobs/{'b' * 32}/chunks", json=chunk(0, 0)).json()["next_offset_samples"] == 640
        assert client.post(f"/avatar/jobs/{'b' * 32}/chunks", json=chunk(0, 0)).json()["duplicate"] is True
        gap = client.post(f"/avatar/jobs/{'b' * 32}/chunks", json=chunk(2, 640))
        assert (gap.status_code, gap.json()["detail"]) == (409, "chunk_gap")
        assert client.post(f"/avatar/jobs/{'b' * 32}/chunks", json=chunk(1, 640)).status_code == 200
        assert client.post(f"/avatar/jobs/{'b' * 32}/input-end", json={}).json() == {"state": "complete"}
        events = frames(client, "b" * 32)
        assert client.get("/health").json()["busy"] is False
    assert [item["type"] for item in events] == ["start", "frame", "frame", "frame", "frame", "end"]
    assert [item["sample"] for item in events[1:-1]] == [0, 320, 640, 960]
    assert base64.b64decode(events[1]["data_base64"]).startswith(b"\x89PNG")
    assert events[-1] == {"type": "end", "playback_id": "p1", "state": "complete"}


def test_png_engine_keeps_the_full_size_range(worker):
    # Only JPEG engines narrow the accepted sizes; the numbered PNG engine keeps 96..640 x 64..640.
    with remote(worker) as client:
        for number, (width, height) in enumerate(((96, 640), (640, 64))):
            job = client.post("/avatar/jobs", json={"job_id": f"{number + 1:x}" * 32, "avatar_id": "demo",
                                                     "playback_id": "p9", "sample_rate": 8000,
                                                     "width": width, "height": height})
            assert job.status_code == 201, (width, height, job.text)


def test_cancel_before_create_never_starts_the_job(worker):
    with remote(worker) as client:
        assert client.delete(f"/avatar/jobs/{'c' * 32}").json() == {"state": "cancelled"}
        late = client.post("/avatar/jobs", json={"job_id": "c" * 32, "avatar_id": "demo", "playback_id": "p2",
                                                  "sample_rate": 16000})
        assert late.json() == {"job_id": "c" * 32, "state": "cancelled"}
        assert client.post(f"/avatar/jobs/{'c' * 32}/chunks", json=chunk(0, 0)).status_code == 404
        unknown = client.post("/avatar/jobs", json={"avatar_id": "someone", "playback_id": "p3", "sample_rate": 16000})
        assert unknown.status_code == 404


@pytest.mark.parametrize("real", [True, False])
def test_engine_file_frames_are_checked_before_leaving_the_worker(tmp_path, real):
    script = tmp_path / "synthetic_engine.py"
    script.write_text(f"REAL = {real}\n" + JPEG_ENGINE, encoding="utf-8")
    engine, state = start(tmp_path, str(script))
    try:
        assert state == {"state": "running", "engine": "synthetic_engine", "choices": ["synthetic_engine", "numbered"]}
        with remote(engine) as client:
            client.post("/avatar/jobs", json={"job_id": "d" * 32, "avatar_id": "demo", "playback_id": "p4",
                                              "sample_rate": 16000}).raise_for_status()
            pushed = client.post(f"/avatar/jobs/{'d' * 32}/chunks", json=chunk(0, 0))
            if not real:
                assert (pushed.status_code, pushed.json()["detail"]) == (502, "engine_failed")
                assert frames(client, "d" * 32)[-1]["state"] == "error"
                return
            client.post(f"/avatar/jobs/{'d' * 32}/input-end", json={}).raise_for_status()
            events = frames(client, "d" * 32)
        assert events[0]["format"] == "jpeg"
        assert [item["sample"] for item in events[1:-1]] == [0]
        assert base64.b64decode(events[1]["data_base64"]).startswith(b"\xff\xd8\xff")
    finally:
        engine.stop()


def test_engine_cancel_failure_is_logged_and_the_job_still_cancels(tmp_path):
    failing = JPEG_ENGINE.replace("    def cancel(self):\n        pass",
                                  "    def cancel(self):\n        raise RuntimeError('synthetic cancel failure')")
    assert failing != JPEG_ENGINE
    script = tmp_path / "cancel_engine.py"
    script.write_text("REAL = True\n" + failing, encoding="utf-8")
    engine, state = start(tmp_path, str(script))
    try:
        assert state["state"] == "running", engine.log_file.read_text(errors="replace")
        with remote(engine) as client:
            client.post("/avatar/jobs", json={"job_id": "e" * 32, "avatar_id": "demo", "playback_id": "p5",
                                              "sample_rate": 16000}).raise_for_status()
            client.post(f"/avatar/jobs/{'e' * 32}/chunks", json=chunk(0, 0)).raise_for_status()
            assert client.delete(f"/avatar/jobs/{'e' * 32}").json() == {"state": "cancelled"}
        deadline = time.monotonic() + 5
        while "synthetic cancel failure" not in engine.log_file.read_text(errors="replace"):
            assert time.monotonic() < deadline, engine.log_file.read_text(errors="replace")
            time.sleep(0.05)
    finally:
        engine.stop()


def test_broken_engine_reports_failure_and_stop_ends_the_process(tmp_path):
    script = tmp_path / "broken_engine.py"
    script.write_text("raise RuntimeError('synthetic failure')\n", encoding="utf-8")
    engine, state = start(tmp_path, str(script))
    assert "synthetic failure" in state.pop("detail")
    assert state == {"state": "failed", "engine": "broken_engine", "reason": "worker_exited",
                     "choices": ["broken_engine", "numbered"]}
    assert engine.link() is None
    healthy, _ = start(tmp_path)
    process = healthy.process
    assert healthy.link() is not None
    assert healthy.stop() == {"state": "stopped", "engine": "numbered"}
    assert process.poll() is not None and healthy.link() is None


def test_hyde_starts_animates_and_stops_its_engine(tmp_path):
    engine = AvatarEngine(tmp_path / "worker", sys.executable, startup_timeout=30)
    app = create_synthetic_app(tmp_path, avatar_engine=engine)
    try:
        with TestClient(app, base_url="http://127.0.0.1:17964", client=("127.0.0.1", 51000)) as client:
            status, voice = exchange(client)
            assert status["avatar"] == {"enabled": True, "engine": {"state": "stopped", "engine": "numbered"}}
            assert "avatar_url" not in voice
            assert client.post("/api/avatar/engine", json={"action": "start"}).status_code in (401, 403)
            assert client.post("/api/avatar/engine", headers=OWNER, json={"action": "boot"}).status_code == 422
            started = client.post("/api/avatar/engine", headers=OWNER, json={"action": "start"}).json()
            assert started == {"state": "running", "engine": "numbered"}
            _, voice = exchange(client)
            assert record_list(client.get(voice["stream_url"]))[1]["data_base64"] == PCM
            picture = record_list(client.get(voice["avatar_url"]))
            assert [item["type"] for item in picture] == ["start", "frame", "frame", "end"]
            assert picture[-1]["state"] == "complete"
            process = engine.process
            stopped = client.post("/api/avatar/engine", headers=OWNER, json={"action": "stop"}).json()
            assert stopped == {"state": "stopped", "engine": "numbered"}
            deadline = time.monotonic() + 5
            while process.poll() is None and time.monotonic() < deadline:
                time.sleep(.05)
            assert process.poll() is not None
            _, voice = exchange(client)
            assert "avatar_url" not in voice
    finally:
        engine.stop()


WARMING_ENGINE = '''
import os, time

class Engine:
    FORMAT = "png"
    STATE = {"state": "stopped"}

    @classmethod
    def warmup(cls, reference):
        cls.STATE = {"state": "warming"}
        while not os.path.exists(GATE):
            time.sleep(0.05)
        cls.STATE = {"state": "failed", "detail": "synthetic"} if open(GATE).read() == "fail" else \\
            {"state": "ready", "warm_seconds": 1.5}

    @classmethod
    def status(cls):
        return dict(cls.STATE)

    def __init__(self, setup, reference, emit):
        self.emit, self.rate, self.sent = emit, setup["sample_rate"], 0

    def push(self, offset, samples, pcm, marks):
        while self.sent * self.rate // 25 < offset + samples:
            self.emit(self.sent * self.rate // 25, b"\\x89PNG\\r\\n\\x1a\\n" + b"synthetic")
            self.sent += 1

    def finish(self):
        pass

    def cancel(self):
        pass
'''


def warming_engine(tmp_path):
    gate = tmp_path / "gate.txt"
    script = tmp_path / "slow_engine.py"
    script.write_text(f"GATE = {str(gate)!r}\n" + WARMING_ENGINE, encoding="utf-8")
    return AvatarEngine(tmp_path / "worker", sys.executable, str(script), startup_timeout=30), gate


def wait_state(engine, wanted, seconds=10):
    deadline = time.monotonic() + seconds
    while (state := engine.status())["state"] != wanted and time.monotonic() < deadline:
        time.sleep(0.1)
    return state


def test_warming_engine_refuses_jobs_until_ready(tmp_path):
    engine, gate = warming_engine(tmp_path)
    try:
        assert engine.start() == {"state": "warming", "engine": "slow_engine", "choices": ["slow_engine", "numbered"]}
        assert engine.link() is None
        with remote(engine) as client:
            assert client.get("/health").json()["engine_state"]["state"] in ("stopped", "warming")
            refused = client.post("/avatar/jobs", json={"avatar_id": "demo", "playback_id": "w1", "sample_rate": 16000})
            assert (refused.status_code, refused.json()["detail"]) == (503, "engine_warming")
        gate.write_text("ok", encoding="utf-8")
        assert wait_state(engine, "running") == {"state": "running", "engine": "slow_engine", "warm_seconds": 1.5,
                                                 "choices": ["slow_engine", "numbered"]}
        assert engine.link() is not None
        with remote(engine) as client:
            assert client.post("/avatar/jobs", json={"avatar_id": "demo", "playback_id": "w2",
                                                      "sample_rate": 16000}).status_code == 201
    finally:
        engine.stop()


def test_failed_warmup_stops_the_worker(tmp_path):
    engine, gate = warming_engine(tmp_path)
    try:
        assert engine.start()["state"] == "warming"
        process = engine.process
        gate.write_text("fail", encoding="utf-8")
        failed = wait_state(engine, "failed")
        assert (failed["reason"], failed["detail"]) == ("engine_failed", "synthetic")
        assert process.poll() is not None and engine.link() is None
    finally:
        engine.stop()


def test_numbered_engine_stays_selectable_as_fallback(tmp_path):
    engine, gate = warming_engine(tmp_path)
    try:
        assert engine.start("numbered") == {"state": "running", "engine": "numbered",
                                            "choices": ["slow_engine", "numbered"]}
        first = engine.process
        assert engine.start("primary")["state"] == "warming"
        assert first.poll() is not None and engine.process is not first
        assert engine.start("numbered")["engine"] == "numbered"
    finally:
        engine.stop()


def test_engine_environment_keeps_hyde_secrets_out_and_pins_the_card(tmp_path, monkeypatch):
    monkeypatch.setenv("HYDE_TOKEN_FILE", "secret")
    monkeypatch.setenv("AVATAR_ENGINE_ROOT", "inherited")
    script = tmp_path / "engine.py"
    script.write_text(WARMING_ENGINE, encoding="utf-8")
    engine = AvatarEngine(tmp_path / "w", sys.executable, str(script), gpu="2", engine_root=str(tmp_path))
    env = engine._environment()
    assert "HYDE_TOKEN_FILE" not in env and env["AVATAR_ENGINE_ROOT"] == str(tmp_path)
    assert (env["CUDA_VISIBLE_DEVICES"], env["CUDA_DEVICE_ORDER"], env["AVATAR_REQUIRE_GPU"]) == ("2", "PCI_BUS_ID", "1")
    assert env["HF_HUB_OFFLINE"] == "1"
    fallback = AvatarEngine(tmp_path / "w", sys.executable, str(script), engine_root=str(tmp_path))
    fallback.engine = "numbered"
    assert "AVATAR_ENGINE_ROOT" not in fallback._environment()
    pinned = AvatarEngine(tmp_path / "w", sys.executable, str(script), gpu="2", engine_root=str(tmp_path),
                          tuning={"STEPS": "5", "EVERY": "1"})
    pinned.engine = "numbered"  # the test engine runs on the CPU: no engine setting reaches it
    env = pinned._environment()
    assert not any(key.startswith("AVATAR_") for key in env) and env.get("CUDA_VISIBLE_DEVICES") != "2"
    with pytest.raises(ValueError):
        AvatarEngine(tmp_path / "w", sys.executable, str(script), engine_root=str(tmp_path / "missing"))


def test_owner_reads_engine_status_and_picks_the_fallback(tmp_path):
    engine, gate = warming_engine(tmp_path)
    app = create_synthetic_app(tmp_path, avatar_engine=engine)
    try:
        with TestClient(app, base_url="http://127.0.0.1:17964", client=("127.0.0.1", 51000)) as client:
            client.get("/api/session")
            assert client.get("/api/avatar/engine", headers={"Authorization": "Bearer x"}).status_code == 401
            assert client.get("/api/avatar/engine").json()["state"] == "stopped"
            started = client.post("/api/avatar/engine", headers=OWNER, json={"action": "start", "engine": "numbered"})
            assert started.json()["engine"] == "numbered" and started.json()["state"] == "running"
            bad = client.post("/api/avatar/engine", headers=OWNER, json={"action": "start", "engine": "other"})
            assert bad.status_code == 422
    finally:
        engine.stop()


@pytest.mark.parametrize("variable", ["HYDE_AVATAR_PYTHON", "HYDE_AVATAR_ENGINE_ROOT"])
def test_missing_engine_on_disk_is_reported_and_speech_continues(tmp_path, monkeypatch, variable):
    monkeypatch.setenv("HYDE_AVATAR_PYTHON", sys.executable)
    monkeypatch.setenv(variable, str(tmp_path / "missing"))
    app = create_synthetic_app(tmp_path)
    with TestClient(app, base_url="http://127.0.0.1:17964", client=("127.0.0.1", 51000)) as client:
        status, voice = exchange(client)
        engine = status["avatar"]["engine"]
        assert (engine["state"], engine["reason"]) == ("failed", "engine_misconfigured")
        assert "does not exist" in engine["detail"]
        assert "avatar_url" not in voice
        assert record_list(client.get(voice["stream_url"]))[1]["data_base64"] == PCM
        started = client.post("/api/avatar/engine", headers=OWNER, json={"action": "start"})
        assert started.status_code == 200 and started.json()["reason"] == "engine_misconfigured"


IDLE_ENGINE = JPEG_ENGINE.replace("class Engine:", "class Engine:\n    LOOP = LOOP_VALUE\n\n    @classmethod\n    def idle(cls):\n        return cls.LOOP\n")


@pytest.mark.parametrize(("loop", "served"), [
    ('{"format": "jpeg", "frame_ms": 80, "frames": [b"\\xff\\xd8\\xff" + bytes([n]) for n in range(3)]}', True),
    ('{"format": "png", "frame_ms": 80, "frames": [b"\\xff\\xd8\\xffx"]}', False),
    ('{"format": "jpeg", "frame_ms": 39, "frames": [b"\\xff\\xd8\\xffx"]}', False),
    ('{"format": "jpeg", "frame_ms": 80, "frames": [b"\\xff\\xd8\\xffx"] * 151}', False),
    ('{"format": "jpeg", "frame_ms": 80, "frames": [b"not-a-jpeg"]}', False),
    ('{"format": "jpeg", "frame_ms": 80, "frames": [b"\\xff\\xd8\\xff" + b"x" * 24 * 1024]}', False),
    ("None", False),
])
def test_worker_serves_only_a_valid_resting_loop(tmp_path, loop, served):
    script = tmp_path / "idle_engine.py"
    script.write_text("REAL = True\nLOOP_VALUE = " + loop + "\n" + IDLE_ENGINE.replace("LOOP_VALUE", "LOOP_VALUE"),
                      encoding="utf-8")
    engine, state = start(tmp_path, str(script))
    try:
        assert state["state"] == "running", engine.log_file.read_text(errors="replace")
        with remote(engine) as client:
            response = client.get("/avatar/idle")
            assert client.get("/avatar/idle", headers={"Authorization": "Bearer wrong"}).status_code == 401
        if served:
            body = response.json()
            assert body["format"] == "jpeg" and body["frame_ms"] == 80
            assert [base64.b64decode(item)[-1] for item in body["frames"]] == [0, 1, 2]
        else:
            assert (response.status_code, response.json()["detail"]) == (404, "idle_unavailable")
    finally:
        engine.stop()


def test_numbered_engine_has_no_resting_loop(worker):
    with remote(worker) as client:
        assert client.get("/avatar/idle").status_code == 404


def test_owner_gets_the_resting_loop_through_hyde(tmp_path):
    from hyde_hoard.avatar import AvatarLink
    key = tmp_path / "synthetic-token"
    key.write_text("synthetic", encoding="utf8")
    replies = {"loop": {"format": "jpeg", "frame_ms": 80, "frames": ["/9j/AAAA", "/9j/BBBB"]}}

    def upstream(request):
        assert request.url.path.endswith("/api/avatar/idle") and request.headers["Authorization"] == "Bearer synthetic"
        return httpx.Response(200, json=replies["loop"])

    link = AvatarLink("http://127.0.0.1:9/api/avatar", key, transport=httpx.MockTransport(upstream))
    with TestClient(create_synthetic_app(tmp_path, link), base_url="http://127.0.0.1:17964",
                    client=("127.0.0.1", 51000)) as client:
        client.get("/api/session")
        assert client.get("/api/avatar/idle").json() == replies["loop"]
        for bad in ({"format": "gif", "frame_ms": 80, "frames": ["/9j/AAAA"]},
                    {"format": "jpeg", "frame_ms": 500, "frames": ["/9j/AAAA"]},
                    {"format": "jpeg", "frame_ms": 80, "frames": ["not base64!"]},
                    {"format": "jpeg", "frame_ms": 80, "frames": []},
                    {"format": "jpeg", "frame_ms": 80, "frames": ["AAAA"]},  # not a JPEG
                    {"format": "png", "frame_ms": 80, "frames": ["/9j/AAAA"]},  # JPEG called PNG
                    {"format": "jpeg", "frame_ms": 80, "frames": ["/9j/A"]},  # broken base64
                    {"format": "jpeg", "frame_ms": 80,  # one byte over the worker's frame limit
                     "frames": [base64.b64encode(b"\xff\xd8\xff" + b"x" * (24 * 1024 - 2)).decode()]}):
            replies["loop"] = bad
            assert client.get("/api/avatar/idle").status_code == 404, bad
    with TestClient(create_synthetic_app(tmp_path), base_url="http://127.0.0.1:17964",
                    client=("127.0.0.1", 51000)) as client:
        client.get("/api/session")
        assert client.get("/api/avatar/idle").status_code == 404  # no avatar configured


def test_a_job_that_ends_in_error_on_its_own_stops_its_engine_once(monkeypatch):
    """A rejected frame or a stream left without frames ends the job in error with nobody calling cancel or
    finish: the worker still stops the engine (which gives the card back), once, and a later cancel adds nothing."""
    class Engine:
        FORMAT = "png"
        cancels = []

        def __init__(self, setup, reference, emit):
            self.emit = emit

        def push(self, offset, samples, pcm, marks):
            pass

        def finish(self):
            pass

        def cancel(self):
            Engine.cancels.append(True)

    setup = {"playback_id": "pterminal", "sample_rate": 8000, "fps": 25, "width": 64, "height": 64}
    rejected = avatar_worker.Job(setup, Engine, None)
    rejected.next_sample = 8000
    with pytest.raises(ValueError):
        rejected.emit(0, b"not an image")
    assert rejected.state == "error" and Engine.cancels == [True]
    rejected.cancel()
    assert Engine.cancels == [True]

    Engine.cancels.clear()
    monkeypatch.setattr(avatar_worker, "STREAM_IDLE", 0.05)
    silent = avatar_worker.Job(setup, Engine, None)
    written = []
    silent.stream(written.append)
    assert silent.state == "error" and Engine.cancels == [True]
    assert json.loads(written[-1])["state"] == "error"
    silent.cancel()
    assert Engine.cancels == [True]


def test_a_load_that_hangs_while_warming_fails_at_the_start_deadline(tmp_path):
    """The worker answers "warming" and never gets further: once the start deadline passes, status reports the
    failure and the worker process is ended, instead of warming forever."""
    engine = AvatarEngine(tmp_path, sys.executable, startup_timeout=10)
    ended = []

    class Process:
        def poll(self):
            return None if not ended else 0

        def terminate(self):
            ended.append(True)

        def wait(self, timeout=None):
            return 0

    engine.process, engine.state, engine.deadline = Process(), "warming", time.monotonic() + 10
    engine._health = lambda *_: {"service": "hyde-avatar-worker", "engine_state": {"state": "warming"}}
    assert engine.status()["state"] == "warming" and not ended
    engine.deadline = time.monotonic() - 1  # the clock moved past the deadline
    status = engine.status()
    assert (status["state"], status["reason"]) == ("failed", "startup_timeout") and ended == [True]


def frame_handler(connection):
    handler_class = avatar_worker.make_handler(None, "numbered")
    handler = object.__new__(handler_class)
    handler.request = connection
    handler.setup()
    handler.request_version = "HTTP/1.0"
    handler.requestline = "GET /frames HTTP/1.0"
    handler.command = "GET"
    return handler


@pytest.mark.parametrize("finished", [False, True])
def test_frame_stream_releases_its_job_when_headers_fail(monkeypatch, finished):
    registry = avatar_worker.Worker("synthetic", avatar_worker.NumberedFrames)
    receipt = registry.create({"avatar_id": "demo", "playback_id": "pheaders", "sample_rate": 8000})
    job = registry.get(receipt["job_id"])
    if finished:
        job.finish()

    def failed_headers():
        raise BrokenPipeError("reader disconnected while sending headers")

    sender, peer = socket.socketpair()
    with sender, peer:
        handler = frame_handler(sender)
        monkeypatch.setattr(handler, "end_headers", failed_headers)
        try:
            handler.frames(job)
        finally:
            handler.finish()

    expected_state = "complete" if finished else "cancelled"
    assert not job.streaming
    assert job.state == expected_state
    assert job.engine_stopped == (not finished)

    written = []
    job.stream(written.append)
    assert json.loads(written[-1])["state"] == expected_state
    with registry.lock:
        registry.prune(job.touched + avatar_worker.JOB_TTL + 1)
    assert receipt["job_id"] not in registry.jobs


def test_frame_stream_times_out_when_the_peer_stops_reading(monkeypatch):
    monkeypatch.setattr(avatar_worker, "STREAM_WRITE_TIMEOUT", 0.1, raising=False)
    setup = {"playback_id": "pblocked", "sample_rate": 8000, "fps": 25, "width": 96, "height": 64}
    job = avatar_worker.Job(setup, avatar_worker.NumberedFrames, None)
    # Reuse a wire-sized packet to fill the socket buffers without holding 16 MiB in Python.
    packet = avatar_worker.line({"type": "frame", "data_base64": "A" * 32768})
    job.frames.extend([packet] * 512)

    sender, peer = socket.socketpair()
    with sender, peer:
        sender.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        peer.settimeout(5)
        handler = frame_handler(sender)
        thread = threading.Thread(target=handler.frames, args=(job,), daemon=True)
        thread.start()
        try:
            assert peer.recv(1) == b"H"  # HTTP response has started, and the peer reads nothing further.
            thread.join(5)
            assert not thread.is_alive()
            assert sender.gettimeout() == pytest.approx(0.1)
            assert not job.streaming
            assert job.state == "cancelled"
            assert job.engine_stopped
        finally:
            peer.close()
            thread.join(5)
            handler.finish()


def test_an_engine_that_fails_while_running_is_reported_and_ended(tmp_path):
    """A running engine whose worker reports failed (a stage that never ended) is shown as failed with its detail
    and the worker is ended, instead of the owner seeing a ready engine that refuses every reply."""
    engine = AvatarEngine(tmp_path, sys.executable, startup_timeout=10)
    ended = []

    class Process:
        def poll(self):
            return None if not ended else 0

        def terminate(self):
            ended.append(True)

        def wait(self, timeout=None):
            return 0

    engine.process, engine.state = Process(), "running"
    states = iter([{"state": "ready"}, {"state": "failed", "detail": "stage_stuck"}])
    engine._health = lambda *_: {"service": "hyde-avatar-worker", "engine_state": next(states)}
    assert engine.status()["state"] == "running" and not ended
    status = engine.status()
    assert (status["state"], status["reason"], status["detail"]) == ("failed", "engine_failed", "stage_stuck")
    assert ended == [True]
