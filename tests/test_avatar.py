"""Synthetic owner conversation and optional avatar transport."""
import asyncio
import base64
import json
import os
import sys
from threading import Event

import httpx
import pytest
from fastapi.testclient import TestClient

from hyde_hoard.api import create_app
from hyde_hoard.avatar import AvatarLink
from hyde_hoard.avatar_engine import AvatarEngine
from hyde_hoard.voice import Voice, VoiceSettings
from .doubles import DorianDouble, ModelDouble

OWNER = {"X-Hoard-Request": "1"}
VOICE_ID = "a" * 32
PCM = base64.b64encode(b"\0\x30" * 640).decode()
SPEECH = [
    {"type": "start", "sample_rate": 8000, "channels": 1, "encoding": "pcm_s16le"},
    {"type": "audio", "offset_frames": 0, "frames": 640, "data_base64": PCM},
    {"type": "end", "state": "succeeded"},
]


def record_list(response):
    response.raise_for_status()
    return [json.loads(line) for line in response.iter_lines()]


def create_synthetic_app(data_dir, avatar=None, avatar_engine=None, speech=None):
    speech = SPEECH if speech is None else speech

    def upstream(req):
        if req.url.path == "/api/voice/status":
            return httpx.Response(200, json={"state": "ready"})
        if req.method == "DELETE":
            return httpx.Response(200, json={"state": "cancel_requested"})
        if req.url.path == "/api/voice/speak":
            return httpx.Response(202, json={"job_id": VOICE_ID, "state": "queued"})
        assert req.url.path == f"/api/voice/jobs/{VOICE_ID}/stream"
        return httpx.Response(200, text="\n".join(map(json.dumps, speech)) + "\n")

    voice = Voice(data_dir / "voice-settings.json", "http://127.0.0.1:9", transport=httpx.MockTransport(upstream))
    voice.save(VoiceSettings(enabled=True, acknowledge=False))
    return create_app(data_dir, port=17964, dorian=DorianDouble(), model=ModelDouble(),
                      token="synthetic-hyde", voice=voice, avatar=avatar, avatar_engine=avatar_engine)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.delenv("HYDE_AVATAR_ENABLED", raising=False)
    monkeypatch.delenv("HYDE_AVATAR_URL", raising=False)
    monkeypatch.delenv("HYDE_AVATAR_TOKEN_FILE", raising=False)
    monkeypatch.delenv("HYDE_AVATAR_PYTHON", raising=False)
    monkeypatch.delenv("HYDE_AVATAR_ENGINE", raising=False)


@pytest.fixture
def numbered_worker(tmp_path):
    engine = AvatarEngine(tmp_path / "worker", sys.executable, startup_timeout=30)
    assert engine.start()["state"] == "running", engine.log_file.read_text(errors="replace")
    try:
        yield engine
    finally:
        engine.stop()


def exchange(client, audience="owner"):
    session = client.get("/api/session").json()
    client.put("/api/enable", headers=OWNER, json={"enabled": True}).raise_for_status()
    messages = record_list(client.post("/api/reply/live", headers=OWNER, json={
        "message": "Dame una idea para organizar el material.", "speak": True, "audience": audience,
    }))
    assert any(item["type"] == "reply" for item in messages)
    return session, next(item["voice"] for item in messages if item["type"] == "voice")


def test_avatar_disabled_by_default(tmp_path):
    with TestClient(create_synthetic_app(tmp_path), base_url="http://127.0.0.1:17964",
                    client=("127.0.0.1", 51000)) as client:
        status, voice = exchange(client)
        assert "avatar" not in status and "avatar_url" not in voice
        assert record_list(client.get(voice["stream_url"]))[1]["data_base64"] == PCM


def test_worker_failure_preserves_speech(tmp_path):
    key = tmp_path / "synthetic-token"
    key.write_text("synthetic", encoding="utf8")
    requests = []
    cancelled = Event()

    def unavailable(request):
        requests.append((request.method, request.url.path, request.headers["Authorization"]))
        if request.method == "DELETE":
            cancelled.set()
            return httpx.Response(200)
        requests.append(json.loads(request.content)["job_id"])
        return httpx.Response(503)

    link = AvatarLink("http://127.0.0.1:9/api/apps/avatar/stream/avatar", key,
                      transport=httpx.MockTransport(unavailable))
    with TestClient(create_synthetic_app(tmp_path, link), base_url="http://127.0.0.1:17964",
                    client=("127.0.0.1", 51000)) as client:
        status, voice = exchange(client)
        assert status["avatar"]["enabled"] is True
        assert record_list(client.get(voice["stream_url"]))[1]["data_base64"] == PCM
        assert record_list(client.get(voice["avatar_url"]))[-1]["state"] == "unavailable"
        assert cancelled.wait(2)
        route = "/api/apps/avatar/stream/avatar/jobs"
        post, job_id, delete = requests
        assert post == ("POST", route, "Bearer synthetic")
        assert delete == ("DELETE", f"{route}/{job_id}", "Bearer synthetic")


def test_render_stream_against_local_double(tmp_path, numbered_worker):
    port = numbered_worker.port
    key = numbered_worker.token_file
    secret = key.read_text(encoding="ascii")
    link = AvatarLink(f"http://127.0.0.1:{port}/api/avatar", key)
    with TestClient(create_synthetic_app(tmp_path, link), base_url="http://127.0.0.1:17964",
                    client=("127.0.0.1", 51000)) as client:
        status, voice = exchange(client)
        assert status["avatar"]["enabled"] is True
        unauthenticated = client.get(voice["avatar_url"], headers={"Authorization": "Bearer synthetic-hyde"})
        assert unauthenticated.status_code == 401
        speech = record_list(client.get(voice["stream_url"]))
        picture = record_list(client.get(voice["avatar_url"]))
        assert speech[1]["data_base64"] == PCM
        assert [item["type"] for item in picture] == ["start", "frame", "frame", "end"]
        assert [item["sample"] for item in picture[1:-1]] == [0, 320]
        assert {item["playback_id"] for item in picture} == {voice["job_id"]}
        assert picture[-1]["state"] == "complete"

@pytest.mark.parametrize(("enabled", "url", "expected"), [
    ("0", "http://127.0.0.1:9/api/avatar", False),
    ("1", "http://127.0.0.1:9/api/avatar", True),
    ("1", "http://127.0.0.1:9/api/apps/avatar/stream/avatar", True),
    ("1", "http://127.0.0.1:9/another-route", False),
])
def test_environment_activation_is_opt_in_and_accepts_only_avatar_paths(tmp_path, monkeypatch, enabled, url, expected):
    monkeypatch.setenv("HYDE_AVATAR_ENABLED", enabled)
    monkeypatch.setenv("HYDE_AVATAR_URL", url)
    with TestClient(create_synthetic_app(tmp_path), base_url="http://127.0.0.1:17964",
                    client=("127.0.0.1", 51000)) as client:
        assert ("avatar" in client.get("/api/session").json()) is expected

def test_stop_voice_cancels_remote_job_while_create_response_is_held(tmp_path, numbered_worker):
    port = numbered_worker.port
    key = numbered_worker.token_file
    secret = key.read_text(encoding="ascii")
    created = Event()
    cancelled = Event()
    observed = {}
    url = f"http://127.0.0.1:{port}/api/avatar"

    async def hold_create(request):
        async with httpx.AsyncClient(trust_env=False, timeout=2) as upstream:
            response = await upstream.send(request)
        if request.method == "POST" and request.url.path.endswith("/jobs"):
            response.raise_for_status()
            observed["setup"] = json.loads(request.content)
            observed["created"] = response.json()["job_id"]
            created.set()
            await asyncio.Event().wait()
        if request.method == "DELETE":
            observed["deleted"] = (request.url.path, response.status_code)
            cancelled.set()
        return response

    link = AvatarLink(url, key, transport=httpx.MockTransport(hold_create))
    with TestClient(create_synthetic_app(tmp_path, link), base_url="http://127.0.0.1:17964",
                    client=("127.0.0.1", 51000)) as client:
        _, voice = exchange(client)
        assert record_list(client.get(voice["stream_url"]))[1]["data_base64"] == PCM
        assert created.wait(3), "The Hoard did not create the job"
        job_url = f"{url}/jobs/{observed['created']}"
        with httpx.Client(trust_env=False, timeout=2, headers={"Authorization": f"Bearer {secret}"}) as remote:
            try:
                response = client.delete(f"/api/voice/jobs/{voice['job_id']}", headers=OWNER)
                assert response.is_success, response.text
                assert cancelled.wait(3), "Stopping playback never cancelled the remote job"
                assert observed["setup"]["job_id"] == observed["created"]
                assert observed["deleted"] == (f"/api/avatar/jobs/{observed['created']}", 200)
                result = remote.post(job_url + "/chunks", json={
                    "sequence": 0, "offset_samples": 0, "samples": 640, "data_base64": PCM,
                })
                assert (result.status_code, result.json()["detail"]) == (409, "job_closed")
                assert record_list(client.get(voice["avatar_url"]))[-1]["state"] == "unavailable"
            finally:
                remote.delete(job_url)


def test_voice_faster_than_real_time_keeps_its_whole_picture(tmp_path, numbered_worker):
    """The voice service delivers a reply well ahead of playback: every block must still reach the engine."""
    blocks = 60  # 4.8 s at 8 kHz, all arriving at once
    speech = [SPEECH[0]] + [{"type": "audio", "offset_frames": 640 * k, "frames": 640, "data_base64": PCM}
                            for k in range(blocks)] + [SPEECH[-1]]
    link = AvatarLink(f"http://127.0.0.1:{numbered_worker.port}/api/avatar", numbered_worker.token_file)
    with TestClient(create_synthetic_app(tmp_path, link, speech=speech), base_url="http://127.0.0.1:17964",
                    client=("127.0.0.1", 51000)) as client:
        _, voice = exchange(client)
        assert len(record_list(client.get(voice["stream_url"]))) == blocks + 2
        picture = record_list(client.get(voice["avatar_url"]))
        assert picture[-1]["state"] == "complete"
        assert [item["sample"] for item in picture[1:-1]] == [320 * k for k in range(2 * blocks)]


@pytest.mark.parametrize("where", ["first", "middle", "both"])
def test_voice_warnings_never_stop_the_picture(numbered_worker, where):
    """Hyde's voice stream carries notices (for example before a fallback voice) as warning lines: they are not
    audio and not an end, so the picture must carry on through them."""
    blocks = 12
    audio = [{"type": "audio", "offset_frames": 640 * k, "frames": 640, "data_base64": PCM} for k in range(blocks)]
    warning = {"type": "warning", "warning": {"code": "voice_fallback"}}
    speech = [SPEECH[0]] + audio + [SPEECH[-1]]
    if where in ("first", "both"):
        speech = [warning] + speech
    if where in ("middle", "both"):
        speech.insert(len(speech) // 2, warning)
    link = AvatarLink(f"http://127.0.0.1:{numbered_worker.port}/api/avatar", numbered_worker.token_file)

    async def run():
        session = link.session("pwarnings")

        async def records():
            for event in speech:
                yield (json.dumps(event) + "\n").encode()
        passed = [line async for line in session.tap(records())]
        picture = [json.loads(line) async for line in session.frames()]
        return passed, picture

    passed, picture = asyncio.run(run())
    assert len(passed) == len(speech)  # the voice itself is untouched
    assert picture[-1]["state"] == "complete", picture[-1]
    assert [item["sample"] for item in picture[1:-1]] == [320 * k for k in range(2 * blocks)]
