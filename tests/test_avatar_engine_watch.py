"""Concurrency regressions with a synthetic worker and real owner routes."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import sys

import httpx
import pytest
from fastapi.testclient import TestClient

from hyde_hoard import avatar_engine
from hyde_hoard.avatar_engine import AvatarEngine
from .test_avatar import OWNER, PCM, create_synthetic_app, record_list


def health(state, **detail):
    return {"service": "hyde-avatar-worker", "engine_state": {"state": state, **detail}}


class Process:
    def __init__(self, wait=None):
        self.terminations = 0
        self.block_wait = wait

    def poll(self):
        return 0 if self.terminations else None

    def terminate(self):
        self.terminations += 1

    def wait(self, timeout=None):
        if self.block_wait:
            self.block_wait()
        return 0


@pytest.mark.parametrize("blocked", ["health", "wait"])
def test_owner_routes_keep_serving_while_the_engine_check_is_blocked(tmp_path, monkeypatch, blocked):
    entered, release, link_entered = Event(), Event(), Event()

    def hold():
        entered.set()
        assert release.wait(10), "the test must release the worker"

    def probe(*target):
        if blocked == "health":
            hold()
            return health("ready")
        return health("failed", detail="stage_stuck")

    def transport(request):
        if request.url.path == "/api/avatar/idle":
            return httpx.Response(200, json={"format": "png", "frame_ms": 80, "frames": ["iVBORw0KGgo="]})
        return httpx.Response(503)

    engine = AvatarEngine(tmp_path, sys.executable, transport=httpx.MockTransport(transport))
    engine.process = Process(hold if blocked == "wait" else None)
    engine.state, engine.port = "running", 17962
    engine.token = "synthetic-worker"
    engine.token_file.write_text(engine.token, encoding="utf-8")
    app = create_synthetic_app(tmp_path, avatar_engine=engine)
    with TestClient(app, base_url="http://127.0.0.1:17964", client=("127.0.0.1", 51000)) as client:
        client.get("/api/session").raise_for_status()
        client.put("/api/enable", headers=OWNER, json={"enabled": True}).raise_for_status()
        monkeypatch.setattr(engine, "_health", probe)
        original_link = engine.link

        def link():
            link_entered.set()
            return original_link()

        monkeypatch.setattr(engine, "link", link)
        with ThreadPoolExecutor(max_workers=3) as pool:
            status = pool.submit(client.get, "/api/avatar/engine")
            try:
                assert entered.wait(5)
                idle = pool.submit(client.get, "/api/avatar/idle")
                assert link_entered.wait(5)
                unrelated = pool.submit(client.get, "/api/health")
                assert unrelated.result(timeout=3).status_code == 200
                assert idle.result(timeout=3).status_code == (200 if blocked == "health" else 404)

                def exchange_voice():
                    response = client.post("/api/reply/live", headers=OWNER, json={
                        "message": "Dame una idea para organizar el material.", "speak": True, "audience": "owner",
                    })
                    events = record_list(response)
                    assert any(event["type"] == "reply" for event in events)
                    voice = next(event["voice"] for event in events if event["type"] == "voice")
                    assert record_list(client.get(voice["stream_url"]))[1]["data_base64"] == PCM
                    client.delete(voice["cancel_url"], headers=OWNER).raise_for_status()

                pool.submit(exchange_voice).result(timeout=3)
            finally:
                release.set()
            result = status.result(timeout=5).json()
            assert result["state"] == ("running" if blocked == "health" else "failed")
            if blocked == "wait":
                assert result["detail"] == "stage_stuck"


def test_late_health_failure_does_not_close_a_replacement_worker(tmp_path, monkeypatch):
    probed, release = Event(), Event()
    old, replacement = Process(), Process()
    engine = AvatarEngine(tmp_path, sys.executable)
    engine.process, engine.state, engine.port, engine.token = old, "running", 17962, "old-synthetic"
    replies = iter(["old", "new"])
    targets = []

    def probe(*target):
        targets.append(target)
        if next(replies) == "old":
            probed.set()
            assert release.wait(10)
            return health("failed", detail="stage_stuck")
        return health("ready")

    monkeypatch.setattr(engine, "_health", probe)
    monkeypatch.setattr(avatar_engine, "free_port", lambda: 17963)
    monkeypatch.setattr(avatar_engine.subprocess, "Popen", lambda *args, **kwargs: replacement)

    def restart():
        assert engine.stop()["state"] == "stopped"
        return engine.start()

    with ThreadPoolExecutor(max_workers=2) as pool:
        status = pool.submit(engine.status)
        try:
            assert probed.wait(5)
            assert pool.submit(restart).result(timeout=3)["state"] == "running"
        finally:
            release.set()
        assert status.result(timeout=5)["state"] == "running"
    assert targets == [(17962, "old-synthetic"), (17963, engine.token)]
    assert old.terminations == 1
    assert replacement.terminations == 0


def test_an_older_health_answer_never_overrides_a_newer_one(tmp_path):
    """Probe A is sent while a stage is stuck, probe B after it ended. B answers first (ready) and A later
    (failed): the engine stays running and its worker is not ended."""
    engine = AvatarEngine(tmp_path, sys.executable, startup_timeout=10)
    ended = []

    class Process:
        def poll(self):
            return None if not ended else 0

        def terminate(self):
            ended.append(True)

        def wait(self, timeout=None):
            return 0

    process = Process()
    engine.process, engine.state = process, "running"
    engine._probes = 2  # A was issued as probe 1, B as probe 2
    ready = {"service": "hyde-avatar-worker", "engine_state": {"state": "ready"}}
    stuck = {"service": "hyde-avatar-worker", "engine_state": {"state": "failed", "detail": "stage_stuck"}}
    assert engine._publish_health(process, ready, 2)["state"] == "running"
    assert engine._publish_health(process, stuck, 1)["state"] == "running"
    assert not ended and engine.process is process


def test_a_probe_without_answer_does_not_hide_a_failure_and_an_ignored_one_sees_an_exit(tmp_path):
    engine = AvatarEngine(tmp_path, sys.executable, startup_timeout=10)
    exited, ended = [], []

    class Process:
        def poll(self):
            return 0 if (exited or ended) else None

        def terminate(self):
            ended.append(True)

        def wait(self, timeout=None):
            return 0

    process = Process()
    engine.process, engine.state, engine._probes = process, "running", 3
    stuck = {"service": "hyde-avatar-worker", "engine_state": {"state": "failed", "detail": "stage_stuck"}}
    ready = {"service": "hyde-avatar-worker", "engine_state": {"state": "ready"}}
    assert engine._publish_health(process, None, 2)["state"] == "running"  # probe 2 timed out
    status = engine._publish_health(process, stuck, 1)  # the older answer is the only one there is
    assert (status["state"], status.get("detail")) == ("failed", "stage_stuck")

    other = AvatarEngine(tmp_path / "other", sys.executable, startup_timeout=10)
    exited.clear(); ended.clear()
    second = Process()
    other.process, other.state, other._probes = second, "running", 2
    assert other._publish_health(second, ready, 2)["state"] == "running"
    exited.append(True)  # the worker exits while an older answer is still on its way
    assert other._publish_health(second, ready, 1)["state"] == "failed"
