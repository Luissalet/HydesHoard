"""The avatar worker contract and the child process Hyde owns, with synthetic PCM only."""
import base64
import json
import sys
import time

import httpx
import pytest
from fastapi.testclient import TestClient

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
    with remote(worker) as client:
        assert client.get("/health").json()["format"] == "png"
        job = client.post("/avatar/jobs", json={"job_id": "b" * 32, "avatar_id": "demo", "playback_id": "p1",
                                                 "sample_rate": 8000}).json()
        assert job == {"job_id": "b" * 32, "state": "open"}
        assert client.post(f"/avatar/jobs/{'b' * 32}/chunks", json=chunk(0, 0)).json()["next_offset_samples"] == 640
        assert client.post(f"/avatar/jobs/{'b' * 32}/chunks", json=chunk(0, 0)).json()["duplicate"] is True
        gap = client.post(f"/avatar/jobs/{'b' * 32}/chunks", json=chunk(2, 640))
        assert (gap.status_code, gap.json()["detail"]) == (409, "chunk_gap")
        assert client.post(f"/avatar/jobs/{'b' * 32}/chunks", json=chunk(1, 640)).status_code == 200
        assert client.post(f"/avatar/jobs/{'b' * 32}/input-end", json={}).json() == {"state": "complete"}
        events = frames(client, "b" * 32)
    assert [item["type"] for item in events] == ["start", "frame", "frame", "frame", "frame", "end"]
    assert [item["sample"] for item in events[1:-1]] == [0, 320, 640, 960]
    assert base64.b64decode(events[1]["data_base64"]).startswith(b"\x89PNG")
    assert events[-1] == {"type": "end", "playback_id": "p1", "state": "complete"}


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
        assert state == {"state": "running", "engine": "synthetic_engine"}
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


def test_broken_engine_reports_failure_and_stop_ends_the_process(tmp_path):
    script = tmp_path / "broken_engine.py"
    script.write_text("raise RuntimeError('synthetic failure')\n", encoding="utf-8")
    engine, state = start(tmp_path, str(script))
    assert state == {"state": "failed", "engine": "broken_engine", "reason": "worker_exited"}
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
