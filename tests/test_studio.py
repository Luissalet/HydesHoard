"""Synthetic-only rehearsals. No real camera, speaker, Hub or voice profile."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time

from fastapi.testclient import TestClient
import httpx
import pytest
import uvicorn

from hyde_hoard.api import create_app
from hyde_hoard.avatar_engine import AvatarEngine
from hyde_hoard.voice import Voice
from hyde_hoard.studio import Studio

PORT = 18291
BASE = f"http://127.0.0.1:{PORT}"
OWNER = {"X-Hoard-Request": "1", "Origin": BASE}
AGENT = {"Authorization": "Bearer studio-test"}
GRANT = {"app_id": "hyde", "profile_id": "e" * 32, "key": "x" * 43}


class Interview:
    def draft(self, messages, schema, **options):
        assert messages[-1]["content"] == "The telescope."
        return {"question": "Which planet did you see?"}


def transport(request):
    path = request.url.path
    if path == "/api/voice/status":
        return httpx.Response(200, json={"state": "ready"})
    if path == "/v1/audio/transcriptions":
        return httpx.Response(200, json={"text": "The telescope."})
    if path.endswith("/takes/check"):
        return httpx.Response(200, json={"quality": {"level_above_floor_db": 35.1}})
    if path.endswith("/profiles/create"):
        body = json.loads(request.content)
        assert body["guided"] and body["allowed_apps"] == ["hyde"]
        return httpx.Response(201, json={"grants": [GRANT], "undo_token": "private-token"})
    if path.endswith("/profiles/delete"):
        assert json.loads(request.content)["undo_token"] == "private-token"
        return httpx.Response(200, json={"deleted": True})
    if path.endswith("/voice/speak"):
        return httpx.Response(200, json={"state": "succeeded", "job_id": "d" * 32})
    if path.endswith("/audio"):
        return httpx.Response(200, content=b"RIFF-test")
    raise AssertionError(path)


def make_app(tmp_path):
    voice = Voice(tmp_path / "voice-settings.json", "http://127.0.0.1:1", transport=httpx.MockTransport(transport))
    engine = AvatarEngine(tmp_path, sys.executable, __file__, reference="original.jpg")
    return create_app(tmp_path, port=PORT, token="studio-test", voice=voice, avatar_engine=engine, model=Interview())


def connect(app):
    client = TestClient(app, base_url=BASE, client=("127.0.0.1", 5001))
    client.get("/api/session").raise_for_status()
    return client


def test_studio_scope_and_guide(tmp_path):
    client = connect(make_app(tmp_path))
    assert client.get("/api/studio", headers=AGENT).status_code == 401
    assert client.post("/api/studio/guide", json={}).status_code == 403
    assert client.post("/api/studio/takes?mode=face&mood=joy&lang=es", headers=OWNER, content=b"fake").status_code == 422
    assert client.post("/api/agent/call", headers=AGENT, json={
        "name": "hyde_studio_guide", "arguments": {"previous": "f" * 32}}).status_code == 422
    scripts = {client.post("/api/agent/call", headers=AGENT, json={
        "name": "hyde_studio_guide", "arguments": {"mode": "read", "mood": "calm", "skip": n},
    }).json()["text"] for n in range(10)}
    assert len(scripts) == 10
    assert client.get("/api/studio/takes/not-a-take").status_code == 404


@pytest.fixture
def clip():
    if not shutil.which("ffmpeg"):
        pytest.skip("Needs FFmpeg")
    return subprocess.check_output([
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x240:r=12",
        "-f", "lavfi", "-i", "sine=frequency=330", "-t", "2.5", "-c:v", "libvpx", "-threads", "2",
        "-c:a", "libopus", "-f", "webm", "pipe:1",
    ], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def save(client, clip, mode):
    return client.post(f"/api/studio/takes?mode={mode}&mood=joy&lang=en",
                       headers=OWNER, content=clip).raise_for_status().json()


def choose(client, channel, key=None):
    return client.put("/api/studio/reference", headers=OWNER, json={"channel": channel, "id": key})


def test_rehearsal_private_voice_rollback_and_persistence(tmp_path, clip):
    client = connect(make_app(tmp_path))
    row = save(client, clip, "call")
    key = row["id"]
    assert row["voice_score"] == 35.1 and row["transcript"] == "The telescope."
    assert client.get("/api/studio/takes/"+key).content == clip
    assert client.get("/api/studio/takes/"+key, headers=AGENT).status_code == 401
    result = client.post("/api/studio/guide", headers=OWNER, json={"mode": "call", "lang": "en", "previous": key}).json()
    assert result["follow_up"] and result["mood"] != "joy"
    assert choose(client, "voice", key).status_code == 409
    args = {"id": key, "transcript": row["transcript"]}
    assert client.post("/api/studio/audition", headers=OWNER, json=args).status_code == 422
    assert client.post("/api/studio/audition", headers=OWNER, json={**args, "own_voice": True}).content == b"RIFF-test"
    response = choose(client, "voice", key).raise_for_status()
    assert GRANT["key"] not in response.text and "private-token" not in response.text
    client = connect(make_app(tmp_path))
    assert client.get("/api/session").json()["voice"]["voice_profile"] == "own_voice"
    assert client.delete("/api/studio/takes/"+key, headers=OWNER).status_code == 409
    report = client.post("/api/agent/call", headers=AGENT, json={"name": "hyde_studio_status"}).raise_for_status()
    assert report.json()["counts"]["joy"] == 1
    assert "telescope" not in report.text and key not in report.text
    choose(client, "voice").raise_for_status()
    assert client.get("/api/session").json()["voice"]["profiles"] == ["default"]
    assert client.delete("/api/studio/takes/"+key, headers=OWNER).json()["total"] == 0
    assert not list((tmp_path / "studio").glob(key+"*"))


def test_motion_reference_restore(tmp_path, clip):
    app = make_app(tmp_path)
    client = connect(app)
    key = save(client, clip, "face")["id"]
    assert client.put("/api/studio/idle", headers=OWNER, json={"id": key, "enabled": True}).json()["idle"] == 1
    loop = Studio(tmp_path, Voice(tmp_path / "voice.json"), None, None).idle()
    assert 8 <= len(loop["frames"]) <= 150 and loop["frames"][0].startswith("/9j/")
    assert client.put("/api/studio/idle", headers=OWNER, json={"id": key, "enabled": False}).json()["idle"] == 0
    choose(client, "motion", key).raise_for_status()
    video = Path(app.state.avatar_engine.reference)
    assert video.suffix == ".mp4" and video.is_file()
    new = make_app(tmp_path)
    assert new.state.avatar_engine.reference == str(video)
    client = connect(new)
    choose(client, "portrait", key).raise_for_status()
    assert Path(new.state.avatar_engine.reference).read_bytes().startswith(b"\xff\xd8")
    choose(client, "portrait").raise_for_status()
    assert new.state.avatar_engine.reference == "original.jpg"


def test_pace_recomputed_on_add_delete_and_reload(tmp_path, clip):
    voice = Voice(tmp_path / "voice.json", "http://127.0.0.1:1", transport=httpx.MockTransport(transport))
    voice.transcribe = lambda *_: "A short synthetic sentence with six words"
    studio = Studio(tmp_path, voice, None, None)
    studio.adapt(True)
    first = studio.capture(clip, "read", "joy", "en")
    assert voice.studio_speed == {}
    studio.capture(clip, "call", "calm", "en")
    assert .75 <= voice.studio_speed["en"] <= 1.35
    assert Studio(tmp_path, voice, None, None).status()["rates"]["en"] == first["wpm"]
    studio.remove(first["id"])
    assert voice.studio_speed == {}


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="Needs FFmpeg")
def test_camera_call_in_browser(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    server = uvicorn.Server(uvicorn.Config(make_app(tmp_path), host="127.0.0.1", port=PORT, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(200):
            if server.started:
                break
            time.sleep(.05)
        assert server.started
        with pw.sync_playwright() as agent:
            browser = agent.chromium.launch(channel="chrome", headless=True, args=[
                "--mute-audio", "--disable-gpu", "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
            page = browser.new_page(locale="es-ES")
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(BASE)
            page.click("#nav-studio")
            page.uncheck("#st-say")
            page.click("#st-start")
            page.wait_for_selector("#st-video:visible")
            assert "Sin grabar" in page.inner_text("#st-badge")
            assert not page.locator("#st-list button").count()
            page.click("#st-start")
            page.wait_for_selector("#st-badge.st-live")
            page.wait_for_timeout(2100)
            page.click("#st-start")
            page.wait_for_selector("#st-list button")
            page.wait_for_function("document.querySelector('#st-text').textContent === 'Which planet did you see?'")
            page.wait_for_selector("#st-badge.st-live")
            page.evaluate("window.tracks = document.querySelector('#st-video').srcObject.getTracks()")
            page.click("#nav-chat")
            assert page.evaluate("window.tracks.every(t => t.readyState === 'ended')")
            page.click("#nav-studio")
            page.wait_for_selector("#st-list button")
            assert page.locator("#st-list button").count() == 1
            page.set_viewport_size({"width":390, "height":820})
            assert page.evaluate("document.body.scrollWidth <= innerWidth")
            assert not errors
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=8)
