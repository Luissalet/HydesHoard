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
from hyde_hoard.personal_interview import PersonalInterview
from hyde_hoard import studio as studio_module
from hyde_hoard.dictation import compare

PORT = 18291
BASE = f"http://127.0.0.1:{PORT}"
OWNER = {"X-Hoard-Request": "1", "Origin": BASE}
AGENT = {"Authorization": "Bearer studio-test"}
GRANT = {"app_id": "hyde", "profile_id": "e" * 32, "key": "x" * 43}


class Interview:
    def draft(self, messages, schema, **options):
        if messages[-1]["content"].startswith("{"):
            exchange = json.loads(messages[-1]["content"])
            assert exchange["answer"] == "The telescope."
            if exchange["question"] == "Who spotted the telescope?":
                return {"question": "What did they say when they saw it?"}
            return {"question": "Who spotted the telescope?"}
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
    app = create_app(tmp_path, port=PORT, token="studio-test", voice=voice, avatar_engine=engine, model=Interview())
    app.state.studio.interview = PersonalInterview(httpx.MockTransport(archive))
    return app


def archive(request):
    assert request.headers["X-Hoard-Space"] == "personal" and "Authorization" not in request.headers
    if request.url.path == "/api/session":
        return httpx.Response(200, json={"service": "dorian", "mode": "local"},
                              headers={"Set-Cookie": "hoard_session=synthetic; Path=/"})
    assert "hoard_session=synthetic" in request.headers["Cookie"]
    if request.url.path == "/api/reflection/interview":
        if request.method == "POST":
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(200, json={"kind": "criterion", "question": "What changed your mind?", "coverage": {}})
    assert request.url.path == "/api/reflection/cards"
    return httpx.Response(200, json={"state": "proposed", "id": "test-card"})


def connect(app):
    client = TestClient(app, base_url=BASE, client=("127.0.0.1", 5001))
    client.get("/api/session").raise_for_status()
    return client


def test_word_error_rate_and_alignment():
    assert compare("Árbol, azul", "¡ÁRBOL AZUL!")["errors"] == 0
    edits = compare("café con leche", "cafe leche")
    assert edits["errors"] == 2 and edits["wer"] == 66.7 and edits["words"] == 3
    assert {"heard": "cafe", "expected": "café"} in edits["changes"]
    assert {"heard": "", "expected": "con"} in edits["changes"]
    assert compare("rojo", "rojo uno dos")["wer"] == 200.0
    assert compare("rojo", "")["wer"] == 100


def test_review_retest_and_vocabulary(tmp_path, clip, monkeypatch):
    settings = {"vocabulary": ["Existing"], "language": "en", "pause_ms": 650, "auto_copy": False}
    uploads = []
    upstream = transport

    def recognize(request):
        if request.url.path == "/api/dictation/preferences":
            if request.method == "PUT":
                settings.update(json.loads(request.content))
            return httpx.Response(200, json=settings)
        if request.url.path == "/v1/audio/transcriptions":
            uploads.append(request.content)
            if b'name="prompt"' in request.content and b"Asteria" in request.content:
                return httpx.Response(200, json={"text": "The Asteria."})
        return upstream(request)

    monkeypatch.setattr(sys.modules[__name__], "transport", recognize)
    client = connect(make_app(tmp_path))
    key_path = "/api/studio/dictation"
    row = client.post("/api/studio/takes?mode=read&mood=neutral&lang=en", content=clip,
                      headers={**OWNER, "X-Interview-Prompt": "The%20Asteria."}).raise_for_status().json()
    assert row["heard"] == "The telescope." and row["preview"]["errors"] == 1
    assert b"Asteria" not in uploads[0]
    assert client.get("/api/studio").json()["dictation"]["en"]["reviewed"] == 0
    args = {"id": row["id"], "reference": "The Asteria."}
    assert client.put(key_path, headers=AGENT, json=args).status_code == 401
    assert client.put(key_path, headers=OWNER, json={**args, "reference": "..."}).status_code == 422
    review = client.put(key_path, headers=OWNER, json=args).raise_for_status().json()
    assert review["dictation"]["en"]["wer"] == 50 and not review["vocabulary"]
    assert settings["vocabulary"] == ["Existing"]
    pick = {"id": row["id"], "terms": ["Asteria"]}
    assert client.post(key_path+"/terms", headers=OWNER, json={**pick, "terms": ["other"]}).status_code == 422
    for _ in range(2):
        assert client.post(key_path+"/terms", headers=OWNER, json=pick).raise_for_status().json()["vocabulary"]
    assert settings == {"language":"en", "vocabulary":["Existing","Asteria"], "pause_ms":650, "auto_copy":False}
    client = connect(make_app(tmp_path))
    again = client.post(key_path+"/retest", headers=OWNER, json={"id": row["id"]}).raise_for_status().json()
    assert again["dictation"]["en"]["before"] == 50 and again["dictation"]["en"]["after"] == 0
    assert again["takes"][0]["heard"] == row["heard"]
    assert again["takes"][0]["dictation"]["repeat"]["text"] == "The Asteria."
    assert b"Asteria, Existing" in uploads[-1]
    assert save(client, clip, "call")["heard"] == "The Asteria."
    agent = client.post("/api/agent/call", headers=AGENT, json={"name":"hyde_studio_status"}).raise_for_status()
    assert agent.json()["dictation"]["en"]["paired"] == 1
    assert "telescope" not in agent.text and "Asteria" not in agent.text
    client.put(key_path+"/vocabulary", headers=OWNER, json={"enabled": False}).raise_for_status()
    assert save(client, clip, "read")["heard"] == "The telescope."
    assert b'name="prompt"' not in uploads[-1]
    assert client.delete("/api/studio/takes/"+row["id"], headers=OWNER).json()["dictation"]["en"]["reviewed"] == 0


def test_quiet_recording_suggestion_is_transient_and_preserves_legacy_miss(tmp_path, clip, monkeypatch):
    upstream = transport
    heard = iter(["", "Quiet phrase.", ""])

    def quiet(request):
        if request.url.path == "/v1/audio/transcriptions":
            return httpx.Response(200, json={"text": next(heard)})
        return upstream(request)

    monkeypatch.setattr(sys.modules[__name__], "transport", quiet)
    app = make_app(tmp_path)
    client = connect(app)
    row = save(client, clip, "call")
    assert row["issue"] == "no_speech" and row.pop("heard") == ""
    key = row["id"]
    studio = app.state.studio
    studio_module.private(studio.path(key, ".take.json"), row)
    original = studio.path(key, ".wav").read_bytes()
    url = "/api/studio/dictation"
    assert client.post(url+"/quiet", headers=AGENT, json={"id": key}).status_code == 401
    result = client.post(url+"/quiet", headers=OWNER, json={"id": key}).raise_for_status().json()
    assert result == {"text": "Quiet phrase."} and studio.get(key) == row
    assert studio.path(key, ".wav").read_bytes() == original
    client.post("/api/studio/audition", headers=OWNER, json={
        "id": key, "transcript": result["text"], "own_voice": True}).raise_for_status()
    assert studio.get(key)["heard"] == ""
    check = client.put(url, headers=OWNER, json={"id": key, "reference": result["text"]}).raise_for_status()
    assert check.json()["dictation"]["en"]["wer"] == 100
    after = client.post(url+"/retest", headers=OWNER, json={"id": key}).raise_for_status().json()
    assert after["dictation"]["en"]["after"] == 100


def test_cpu_limit_for_gpu_worker(tmp_path, monkeypatch):
    monkeypatch.setenv("HYDE_AVATAR_PYTHON", sys.executable)
    monkeypatch.setenv("HYDE_AVATAR_ENGINE", __file__)
    monkeypatch.setenv("HYDE_AVATAR_GPU", "GPU-test")
    monkeypatch.setenv("HYDE_AVATAR_CPU_LIMIT", "2")
    engine = AvatarEngine.from_env(tmp_path)
    assert engine._environment()["AVATAR_CPU_LIMIT"] == "2"
    assert engine._environment()["CUDA_VISIBLE_DEVICES"] == "GPU-test"
    assert engine._environment()["AVATAR_REQUIRE_GPU"] == "1"
    assert engine.startup_timeout == 360
    engine.engine = "numbered"
    assert "AVATAR_CPU_LIMIT" not in engine._environment()


@pytest.mark.parametrize("lang", ["es", "en"])
def test_reading_collection_rotates_within_each_mood_and_supports_evaluation(lang):
    from hyde_hoard.learning import digest, words
    from hyde_hoard.rehearsal import Guide, MOODS, READINGS, suggest

    rows = []
    for _ in range(60):
        response = suggest(Guide(lang=lang, mode="read"), rows)
        index = MOODS.index(response["mood"])
        assert response["text"] in READINGS[lang][index::len(MOODS)]
        rows.append(dict(response, script=response["text"]))
    phrases = {digest(" ".join(words(row["script"].casefold()))) for row in rows}
    assert len(phrases) == 60
    held = sum(int(key[:8], 16) % 5 == 0 for key in phrases)
    assert held >= 5 and len(phrases) - held >= 10
    assert sum(len(words(row["script"])) for row in rows) > 1000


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


def test_story_openings_and_private_context(tmp_path):
    app = make_app(tmp_path)
    client = connect(app)
    url = "/api/studio/guide"
    args = {"mode": "profile", "lang": "es"}
    prompts = [client.post(url, headers=OWNER, json={**args, "skip": n}).raise_for_status().json()["text"]
               for n in range(28)]
    assert len(set(prompts)) == 28 and all("¿" in q for q in prompts)
    assert "What changed your mind?" not in prompts
    result = client.post("/api/agent/call", headers=AGENT, json={
        "name": "hyde_studio_guide", "arguments": args}).raise_for_status().json()
    assert result["text"] in prompts and "connected" not in result

    class Story:
        def draft(self, messages, schema, **options):
            assert json.loads(messages[-1]["content"]) == {"question": prompts[0], "answer": "Se cayó el cartel."}
            return {"question": "¿Cómo te sentiste cuando cayó el cartel?"}

    studio = app.state.studio
    studio.model = Story()
    key = "a"*32
    studio_module.private(studio.path(key, ".take.json"), dict(id=key, mode="profile", topic="criterion",
        lang="es", question=prompts[0], mood="neutral", transcript="Se cayó el papel.",
        dictation={"reference": "Se cayó el cartel."}, created="1", follow_up=True))
    result = client.post(url, headers=OWNER, json={**args, "previous": key}).raise_for_status().json()
    assert not result["follow_up"] and result["text"] in prompts[1:]
    assert client.post(url, headers=AGENT, json={**args, "previous": key}).status_code == 401


@pytest.mark.parametrize("reply", ["Cuéntame la vez que más te reíste.", "¿Qué fue lo peor del viaje?",
                                   "¿Y si os devolvieran el dinero, os iríais igualmente?"])
def test_conditional_situation_is_kept_for_replies(tmp_path, reply):
    app = make_app(tmp_path)
    client = connect(app)
    studio = app.state.studio
    scene = "Se cancela el viaje de grupo. ¿Te vas por tu cuenta?"
    last = "¿Y si se apunta alguien a última hora?"

    class Situation:
        def draft(self, messages, schema, **options):
            assert json.loads(messages[-1]["content"]) == dict(situation=scene, question=last, answer="Nos iríamos juntos.")
            return {"question": reply}

    studio.model = Situation()
    key = "a"*32
    studio_module.private(studio.path(key, ".take.json"), dict(id=key, mode="profile", topic="person",
        lang="es", question=last, mood="neutral", transcript="Nos iríamos juntos.", created="1", follow_up=True))
    args = {"mode": "profile", "lang": "es", "previous": key, "scene": scene}
    result = client.post("/api/studio/guide", headers=OWNER, json=args).raise_for_status().json()
    assert result["follow_up"] == reply.startswith("¿Y si")
    assert (result["text"] == reply) == result["follow_up"]
    assert client.post("/api/agent/call", headers=AGENT, json={"name": "hyde_studio_guide",
                       "arguments": {"mode": "profile", "scene": scene}}).status_code == 422


def test_dorian_owner_interview(tmp_path, clip):
    pending = []

    def track(request):
        if request.url.path.endswith("/cards"):
            pending.append(json.loads(request.content))
        return archive(request)

    app = make_app(tmp_path)
    app.state.studio.interview = PersonalInterview(httpx.MockTransport(track))
    client = connect(app)
    start = {"mode": "profile", "lang": "en"}
    guide = client.post("/api/studio/guide", headers=OWNER, json=start).raise_for_status().json()
    assert guide["connected"] and guide["topic"] == "criterion"
    agent = client.post("/api/agent/call", headers=AGENT, json={"name": "hyde_studio_guide", "arguments": start})
    assert agent.status_code == 200 and "connected" not in agent.json()
    path = "/api/studio/takes?mode=profile&mood=neutral&lang=en&topic=criterion"
    row = client.post(path, headers={**OWNER, "X-Interview-Prompt": guide["text"]}, content=clip).raise_for_status().json()
    follow = client.post("/api/studio/guide", headers=OWNER, json={**start, "previous": row["id"]}).json()
    assert follow["follow_up"] and follow["topic"] == "criterion"
    second = client.post(path+"&follow_up=true", headers={**OWNER, "X-Interview-Prompt": follow["text"]},
                         content=clip).raise_for_status().json()
    next_q = client.post("/api/studio/guide", headers=OWNER, json={**start, "previous": second["id"]}).json()
    assert next_q["topic"] == "criterion" and next_q["follow_up"]
    assert next_q["text"] != follow["text"]
    different = client.post("/api/studio/guide", headers=OWNER, json={**start, "previous": second["id"], "skip": 1})
    assert different.json()["topic"] != "criterion" and not different.json()["follow_up"]
    body = {"id": row["id"], "topic": "memory", "text": "My words only."}
    endpoint = "/api/studio/dorian"
    assert client.post(endpoint, headers=OWNER, json=body).status_code == 422
    body["verbatim"] = True
    assert client.post(endpoint, headers=AGENT, json=body).status_code == 401
    other = save(client, clip, "read")
    assert client.post(endpoint, headers=OWNER, json={**body, "id": other["id"]}).status_code == 422
    assert not pending
    for _ in range(2):
        client.post(endpoint, headers=OWNER, json=body).raise_for_status()
    assert len(pending) == 1 and pending[0]["text"] == body["text"] and pending[0]["audiences"] == []
    assert pending[0]["kind"] == "memory" and guide["text"] not in str(pending)
    assert "transcript" not in pending[0] and "audio" not in pending[0]
    assert app.state.studio.get(row["id"])["transcript"] == "The telescope."
    assert app.state.studio.get(row["id"])["dictation"]["reference"] == body["text"]
    assert app.state.studio.get(row["id"])["proposal"]["id"] == "test-card"


def test_reference_failure_rollback(tmp_path, clip, monkeypatch):
    client = connect(make_app(tmp_path))
    keys = [save(client, clip, "call")["id"] for _ in range(2)]
    for key in keys:
        client.post("/api/studio/audition", headers=OWNER, json={
            "id": key, "transcript": "The telescope.", "own_voice": True}).raise_for_status()
    original = studio_module.private

    def full(path, value):
        if path.name == "selection.json":
            raise OSError("disk full")
        original(path, value)

    monkeypatch.setattr(studio_module, "private", full)
    assert choose(client, "voice", keys[0]).status_code == 503
    assert choose(client, "portrait", keys[0]).status_code == 503
    assert not (tmp_path / "studio" / (keys[0]+".jpg")).exists()
    client = connect(make_app(tmp_path))
    assert client.get("/api/session").json()["voice"]["profiles"] == ["default"]
    monkeypatch.setattr(studio_module, "private", original)
    choose(client, "voice", keys[0]).raise_for_status()
    choose(client, "portrait", keys[0]).raise_for_status()
    monkeypatch.setattr(studio_module, "private", full)
    for channel in ("voice", "portrait"):
        for key in (keys[1], None):
            assert choose(client, channel, key).status_code == 503
            client = connect(make_app(tmp_path))
            active = client.get("/api/studio").json()["active"]
            assert active["voice"] == active["image"]["id"] == keys[0]
            assert client.get("/api/session").json()["voice"]["voice_profile"] == "own_voice"
            assert client.delete("/api/studio/takes/"+keys[0], headers=OWNER).status_code == 409


def test_lost_grant_is_revoked(tmp_path, clip, monkeypatch):
    calls = []
    original = studio_module.private
    upstream = transport

    def track(request):
        calls.append(request.url.path)
        return upstream(request)

    def full(path, value):
        if path.name.endswith(".grant.json"):
            raise OSError("disk full")
        original(path, value)

    monkeypatch.setattr(sys.modules[__name__], "transport", track)
    client = connect(make_app(tmp_path))
    row = save(client, clip, "call")
    monkeypatch.setattr(studio_module, "private", full)
    assert client.post("/api/studio/audition", headers=OWNER, json={
        "id": row["id"], "transcript": row["transcript"], "own_voice": True}).status_code == 503
    assert calls[-1].endswith("/profiles/delete")


def test_motion_reference_restore(tmp_path, clip):
    app = make_app(tmp_path)
    client = connect(app)
    key = save(client, clip, "face")["id"]
    # The input has a tone. The saved original itself must also be silent.
    replay = client.get("/api/studio/takes/"+key).raise_for_status().content
    probe = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "webm", "-i", "pipe:0", "-map", "0:a", "-f", "null", "-"],
        input=replay, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert probe.returncode != 0 and b"matches no streams" in probe.stderr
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
    (tmp_path / "learning.json").write_text(json.dumps({
        "root":str(tmp_path / "adjustments"), "devices":[], "hub_token_file":"none",
        "ditto":"fake", "motion_python":"fake"}))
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
            page.goto(BASE+"/#interview")
            page.wait_for_function("document.querySelector('#st-mode')?.value==='profile' && !document.querySelector('#st-start').disabled")
            assert page.is_checked("#st-auto") and page.is_checked("#st-say")
            assert page.inner_text("#st-skip") == "Otra situación"
            assert page.evaluate("!document.querySelector('#st-video').srcObject")
            first_question = page.inner_text("#st-text")
            page.uncheck("#st-say")
            page.click("#st-start")
            page.wait_for_function("document.querySelector('#st-startLabel').textContent==='Empezar a grabar'")
            page.click("#st-start")
            page.wait_for_selector("#studio[data-phase=count]")
            page.click("#st-skip")
            page.wait_for_function("q => document.querySelector('#st-text').textContent !== q", arg=first_question)
            page.wait_for_selector("#st-badge.st-live")
            page.click("#st-stop")
            assert page.inner_text("#st-count") in ("", "0")
            page.click("#st-tune")
            assert page.locator("#st-phrase").is_visible()
            assert page.locator("#st-start").is_disabled()
            assert page.locator("#st-practice").is_hidden()
            page.click("#st-trainingNav")
            page.wait_for_selector("#st-training")
            page.click("#st-pauseTraining")
            page.wait_for_function("document.querySelector('#st-trainState').textContent === 'En pausa'")
            page.click("#st-pauseTraining")
            page.wait_for_function("document.querySelector('#st-trainState').textContent === 'Reuniendo tomas'")
            page.click("#st-session-call")
            page.uncheck("#st-say")
            page.click("#st-start")
            page.wait_for_selector("#st-video:visible")
            assert "Sin grabar" in page.inner_text("#st-badge")
            assert page.locator("#st-takesNav").is_disabled()
            assert not page.locator("#st-list button").count()
            page.click("#st-start")
            page.wait_for_selector("#st-badge.st-live")
            page.wait_for_timeout(2100)
            page.click("#st-start")
            page.wait_for_selector("#st-list button", state="attached")
            page.wait_for_function("document.querySelector('#st-text').textContent === 'Which planet did you see?'")
            page.wait_for_selector("#st-badge.st-live")
            page.evaluate("window.tracks = document.querySelector('#st-video').srcObject.getTracks()")
            page.click("#nav-chat")
            assert page.evaluate("window.tracks.every(t => t.readyState === 'ended')")
            page.click("#nav-studio")
            page.click("#st-takesNav")
            page.wait_for_selector("#st-list button")
            assert page.locator("#st-list button").count() == 1
            page.wait_for_selector("#st-includeVideo:checked")
            page.click(".take-play")
            page.wait_for_function("document.querySelector('#st-replay').currentTime > 0")
            page.click(".take-play")
            assert page.locator("#st-replay").evaluate("el => el.paused")
            page.click(".take-controls")
            assert page.locator("#st-replay").evaluate("el => el.controls")
            page.click(".take-controls")
            assert not page.locator("#st-replay").evaluate("el => el.controls")
            assert page.locator("#st-meter-motion").evaluate("el => el.max === 300 && el.value > 0")
            assert page.locator("#st-meter-asr").evaluate("el => el.value === 0")
            page.uncheck("#st-includeVideo")
            page.wait_for_function("document.querySelector('#st-meter-motion').value === 0")
            page.check("#st-includeVideo")
            page.wait_for_function("document.querySelector('#st-meter-motion').value > 0")
            left, right = page.locator("#st-heard"), page.locator("#st-transcript")
            assert not left.is_editable() and right.is_editable()
            assert left.input_value() == right.input_value() == "The telescope."
            a, b = left.bounding_box(), right.bounding_box()
            assert a["x"] + a["width"] < b["x"] and abs(a["y"] - b["y"]) <= 1
            page.set_viewport_size({"width":765, "height":820})
            assert abs(left.bounding_box()["y"] - right.bounding_box()["y"]) <= 1
            page.set_viewport_size({"width":1280, "height":820})
            right.fill("Temporary edit")
            assert left.input_value() == "The telescope."
            page.click("#st-resetText")
            assert right.input_value() == left.input_value()
            page.fill("#st-transcript", "The telescope moves.")
            page.click("#st-check")
            page.wait_for_selector("#st-terms input")
            page.wait_for_selector("#st-include:checked")
            assert page.locator("#st-meter-asr").evaluate("el => el.value > 0")
            page.uncheck("#st-include")
            page.wait_for_function("document.querySelector('#st-meter-asr').value === 0")
            page.check("#st-include")
            page.wait_for_function("document.querySelector('#st-meter-asr').value > 0")
            assert "33,3%" in page.inner_text("#st-score")
            assert "1 error en 3 palabras" in page.inner_text("#st-score")
            assert right.input_value() == "The telescope moves." and left.input_value() == "The telescope."
            assert not page.locator("#st-terms input").is_checked()
            page.click("#st-retest")
            page.wait_for_selector("#st-repeat:not(:empty)")
            assert "The telescope." in page.inner_text("#st-repeat")
            page.click("#st-session-profile")
            page.wait_for_function("q => document.querySelector('#st-text').textContent === q", arg=first_question)
            page.uncheck("#st-auto")
            page.click("#st-start")
            page.wait_for_function("document.querySelector('#st-start').textContent === 'Empezar a grabar'")
            page.click("#st-start")
            page.wait_for_selector("#st-badge.st-live")
            page.wait_for_timeout(1600)
            page.click("#st-finish")
            page.wait_for_selector("#st-dorian:visible")
            assert page.locator("#st-propose").is_disabled()
            page.check("#st-verified")
            page.fill("#st-answer", "A different example.")
            assert page.locator("#st-propose").is_disabled()
            page.check("#st-verified")
            page.click("#st-propose")
            page.wait_for_selector("#st-propose", state="hidden")
            assert "Propuesta enviada" in page.inner_text("#st-note")
            assert "2 tomas revisadas" in page.inner_text("#st-accuracy")
            # A Dorian approval alone is not consent to train on that answer.
            assert page.locator("#st-include").is_hidden()
            assert page.inner_text("#st-check") == "Confirmar texto literal"
            assert page.locator("#st-check").is_enabled()
            page.click("#st-check")
            page.wait_for_selector("#st-include:checked")
            assert page.locator("#st-check").is_disabled()
            right.fill("A draft")
            page.locator("#st-list button").nth(1).click()
            assert right.input_value() == "The telescope moves." and left.input_value() == "The telescope."
            page.locator("#st-list button").first.click()
            assert right.input_value() == "A draft" and left.input_value() == "The telescope."
            page.locator("#st-list button").nth(1).click()
            right.fill("The telescope moves again.")
            assert "2" in page.inner_text("#st-nextReview")
            assert page.locator("#st-advance").is_visible()
            right.press("Control+Enter")
            page.wait_for_function("document.activeElement.id === 'st-transcript' && document.activeElement.value === 'A draft'")
            assert "1" in page.inner_text("#st-nextReview")
            assert page.locator("#st-advance").is_hidden()
            page.locator("#st-list button").nth(1).click()
            assert right.input_value() == "The telescope moves again."
            page.click("#st-nextReview")
            assert right.input_value() == "A draft"
            page.set_viewport_size({"width":390, "height":820})
            assert left.bounding_box()["y"] < right.bounding_box()["y"]
            assert page.evaluate("document.body.scrollWidth <= innerWidth")
            assert not errors
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=8)
