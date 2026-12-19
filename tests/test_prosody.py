"""Exercise private prosody practice with local tones and synthetic takes."""

from array import array
from io import BytesIO
import json
import math
import threading
import time
import wave

import httpx
import pytest
import uvicorn

from hyde_hoard import prosody
from hyde_hoard.models import Turn
from hyde_hoard.studio import private
from hyde_hoard.voice import VoiceSettings
from .test_studio import AGENT, BASE, PORT, GRANT, OWNER, clip, connect, make_app, transport


API = "/api/studio"
LINE = "Ahora la luz brilla con luz verde."
BASE_GRANT = dict(GRANT, profile_id="a"*32, key="y"*43)


def tone(seconds=4):
    wav = BytesIO()
    with wave.open(wav, "wb") as file:
        file.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        file.writeframes(array("h", (int(3000*math.sin(2*math.pi*i/160)) for i in range(24000*seconds))).tobytes())
    return wav.getvalue()


def setup(tmp_path):
    app = make_app(tmp_path)
    studio = app.state.studio
    voice = studio.voice
    private(voice.imported_grant_file, BASE_GRANT)
    voice.save(VoiceSettings(enabled=True, voice_profile="own_voice"))
    audio, log = tone(), []

    def synthetic(request):
        if request.url.path.endswith("/audio"):
            return httpx.Response(200, content=audio)
        if request.url.path.endswith("/speak"):
            log.append(json.loads(request.content))
        return transport(request)

    voice.transport = httpx.MockTransport(synthetic)
    return app, studio, log


def test_private_examples_and_binding(tmp_path, clip, monkeypatch):
    app, studio, log = setup(tmp_path)
    client = connect(app)
    url = API+"/prosody"
    body = dict(text=LINE, lang="es")
    assert client.post(url, headers=AGENT, json=body).status_code == 401
    assert client.post(url, headers=OWNER, json=dict(text="Silence")).status_code == 422
    assert not log
    example = client.post(url, headers=OWNER, json=body).raise_for_status().json()
    assert log[-1]["profile"] == BASE_GRANT and log[-1]["text"] == LINE
    assert example["duration"] == 4000
    key = example["id"]
    assert client.get(url+"/"+key, headers=AGENT).status_code == 401
    assert client.get(url+"/"+key).content == tone()
    create = API+"/takes?mode=read&mood=neutral&lang=es&example="+key
    for invalid in ("", "&word=8", "&word=-1"):
        assert client.post(create+invalid, headers=OWNER, content=clip).status_code == 422
    # A preference edit cannot interleave with publication of the capture's older snapshot.
    original = studio.update_cues
    locks = []

    def check_lock(rows):
        def editor():
            acquired = studio.lock.acquire(blocking=False)
            locks.append(acquired)
            if acquired:
                studio.lock.release()

        concurrent = threading.Thread(target=editor)
        concurrent.start()
        concurrent.join(timeout=3)
        original(rows)

    monkeypatch.setattr(studio, "update_cues", check_lock)
    row = client.post(create+"&word=5", headers={**OWNER, "X-Interview-Prompt":"ignored"},
                      content=clip).raise_for_status().json()
    assert locks == [False]
    monkeypatch.setattr(studio, "update_cues", original)
    assert row["script"] == LINE and row["prosody"] == dict(word=5, example=key, label="luz")
    assert client.delete(url+"/"+key, headers=OWNER).status_code == 409
    recording = API+"/takes/"+row["id"]+"/recording"
    assert client.get(recording, headers=AGENT).status_code == 401
    assert client.get(recording).content[:4] == b"RIFF"
    mark = dict(id=row["id"], original=[1200, 1700], recording=[800, 1320])
    assert client.put(url+"/bounds", headers=AGENT, json=mark).status_code == 401
    for bad in ([820, 810], [-1, 500], [0, 3000]):
        assert client.put(url+"/bounds", headers=OWNER, json=dict(mark, recording=bad)).status_code == 422
    result = client.put(url+"/bounds", headers=OWNER, json=mark).raise_for_status().json()
    assert result["takes"][0]["prosody"]["recording"] == [800,1320]
    assert example in result["examples"]
    status = client.post("/api/agent/call", headers=AGENT, json={"name":"hyde_studio_status"}).raise_for_status()
    assert status.json()["prosody"] == dict(pairs=1, reviewed=0, marked=1, preferences=0)
    assert all(value not in status.text for value in (LINE,"luz",key, row["id"], "examples"))
    assert client.delete(API+"/takes/"+row["id"], headers=OWNER).is_success
    assert client.delete(url+"/"+key, headers=OWNER).is_success
    assert not studio.examples.list() and not list(studio.examples.root.iterdir())


@pytest.mark.parametrize("event", ["exclude", "recorrect", "remove", "disable", "punctuation"])
def test_opt_in_and_matching_word_only(tmp_path, event):
    app, studio, log = setup(tmp_path)
    client = connect(app)
    example = studio.examples.add(LINE,"es",tone(),word=5,region=(1650,2170))
    key = "c"*32
    text, cue = studio.examples.bind(prosody.Focus(example=example["id"],word=5),"es")
    private(studio.path(key,".take.json"),dict(id=key, mode="read", mood="calm", lang="es", seconds=4,
            transcript="Una luz.", heard="Una luz.", script=text, prosody=cue, created="1", voice_score=42, tested=False))
    private(studio.path(key,".wav"),tone())
    preference = API+"/prosody/preference"
    enable = dict(id=key, enabled=True)
    test = dict(id=key, own_voice=True, transcript=LINE, practice=True)
    assert client.put(preference, headers=AGENT, json=enable).status_code == 401
    assert client.put(preference, headers=OWNER, json=enable).status_code == 409
    assert client.post(API+"/audition", headers=OWNER, json=test).status_code == 409
    client.put(API+"/dictation", headers=OWNER, json=dict(id=key,reference=LINE)).raise_for_status()
    assert client.put(preference, headers=OWNER, json=enable).status_code == 409
    assert client.post(API+"/audition",headers=OWNER,json=test).raise_for_status().content == tone()
    assert log[-1]["profile"] == GRANT and log[-1]["text"] == LINE
    assert not studio.voice.word_cues
    result = client.put(preference, headers=OWNER, json=enable).raise_for_status()
    assert result.json()["prosody"]["preferences"] == 1
    assert GRANT["key"] not in result.text and BASE_GRANT["key"] not in result.text
    for sent, lang, channel, expected in [
            ("¡LUZ!", "es", "browser", GRANT), ("Contraluz", "es", "browser", BASE_GRANT),
            ("Luz.", "es", "agent", BASE_GRANT), ("Luz.", "en", "browser", BASE_GRANT)]:
        studio.voice.queue(Turn(message="Hi",lang=lang),dict(id="9"*32,text=sent),channel)
        assert log[-1]["profile"] == expected
    assert studio.voice.queue(Turn(message="Test",audience="third_party"),
                              dict(id="1"*32,text=LINE),"browser")["state"] == "blocked"
    assert setup(tmp_path)[1].voice.word_cues
    if event == "exclude":
        client.put(API+"/learning/include", headers=OWNER, json=dict(id=key,enabled=False)).raise_for_status()
    elif event == "recorrect":
        client.put(API+"/dictation", headers=OWNER, json=dict(id=key,reference="Otra frase.")).raise_for_status()
    elif event == "remove":
        client.delete(API+"/takes/"+key, headers=OWNER).raise_for_status()
    elif event == "punctuation":
        saved = studio.path(key, ".grant.json").read_bytes()
        revised = LINE[:-1].upper()+"!"
        client.put(API+"/dictation", headers=OWNER, json=dict(id=key,reference=revised)).raise_for_status()
        assert not studio.voice.word_cues
        assert client.put(preference, headers=OWNER, json=enable).status_code == 409
        client.post(API+"/audition", headers=OWNER, json=dict(test, transcript=revised)).raise_for_status()
        assert studio.path(key, ".grant.json").read_bytes() == saved and log[-1]["text"] == LINE
        assert studio.get(key)["prosody"]["tried"]
    else:
        client.put(preference, headers=OWNER, json=dict(id=key,enabled=False)).raise_for_status()
    assert not studio.voice.word_cues and not setup(tmp_path)[1].voice.word_cues


def test_reviewed_reading_survives_the_same_recognition_error(tmp_path):
    app, studio, log = setup(tmp_path)
    client = connect(app)
    example = studio.examples.add(LINE, "es", tone(), word=5, region=(1650, 2170))
    text, cue = studio.examples.bind(prosody.Focus(example=example["id"], word=5), "es")
    key, heard = "d"*32, LINE.replace("verde", "fuerte")
    private(studio.path(key, ".take.json"), dict(id=key, mode="read", mood="calm", lang="es", seconds=4,
            transcript=heard, heard=heard, script=text, prosody=cue, created="1", voice_score=42, tested=False))
    private(studio.path(key, ".wav"), tone())
    detail = {"code": "profile_transcript_mismatch",
              "details": {"transcript": heard, "quality": {"level_above_floor_db": 34.0}}}
    original = studio.voice.transport
    created = []

    def upstream(request):
        if request.url.path.endswith("/takes/check"):
            return httpx.Response(422, json={"detail": detail})
        if request.url.path.endswith("/profiles/create"):
            created.append(json.loads(request.content))
            return httpx.Response(201, json={"grants": [GRANT], "undo_token": "private-token"})
        return original.handle_request(request)

    studio.voice.transport = httpx.MockTransport(upstream)
    args = dict(id=key, own_voice=True, transcript=LINE)

    def audition(**changes):
        return client.post(API+"/audition", headers=OWNER, json={**args, **changes})

    assert audition().status_code == 422
    client.put(API+"/dictation", headers=OWNER, json=dict(id=key, reference=LINE)).raise_for_status()
    assert audition(own_voice=False).status_code == 422
    assert audition(transcript="Otra lectura").status_code == 422
    detail["code"] = "profile_noise"
    assert audition(practice=True).status_code == 422
    detail["code"] = "profile_transcript_mismatch"
    detail["details"]["transcript"] = "Otra lectura"
    assert audition(practice=True).status_code == 422
    detail["details"]["transcript"] = heard
    assert not created and not log
    assert audition(practice=True).raise_for_status().content == tone()
    assert len(created) == 1 and created[0]["guided"] is False
    assert created[0]["allowed_apps"] == ["hyde"] and created[0]["clips"][0]["transcript"] == LINE
    assert studio.get(key)["heard"] == heard and studio.get(key)["prosody"]["tried"]
    assert not studio.voice.word_cues


def test_comparison_in_chrome(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    app, studio, log = setup(tmp_path)
    studio.examples.add(LINE,"es",tone(),word=2,region=(1150,1590))
    server = uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=PORT,log_level="error"))
    thread = threading.Thread(target=server.run,daemon=True)
    thread.start()
    try:
        for _ in range(200):
            if server.started:
                break
            time.sleep(.05)
        assert server.started
        with pw.sync_playwright() as agent:
            browser = agent.chromium.launch(channel="chrome",headless=True,args=[
                "--mute-audio","--disable-gpu","--use-fake-device-for-media-stream","--use-fake-ui-for-media-stream"])
            p = browser.new_page(locale="es-ES")
            errors = []
            p.on("pageerror",lambda exc:errors.append(str(exc)))
            p.set_default_timeout(12000)
            p.goto(BASE+"/#studio")
            p.route("**/api/studio/prosody/*", lambda route: route.fulfill(status=503), times=1)
            p.click("#st-tune")
            p.wait_for_selector("#st-words button")
            assert p.evaluate("!document.querySelector('#st-video').srcObject")
            buttons = p.locator("#st-words button")
            assert buttons.nth(2).get_attribute("aria-pressed") == "true"
            assert not p.locator(".st-camera").is_visible()
            p.wait_for_selector("#st-waveStatus button")
            assert p.locator("#st-play").is_disabled()
            p.click("#st-waveStatus button")
            p.wait_for_function("document.querySelector('#st-wave').width > 0")
            handle = p.locator("#st-previewBound0")
            handle.press("ArrowRight")
            assert handle.input_value() == "1151"
            p.click("#st-restoreSpan")
            assert handle.input_value() == "1150"
            for i, original in enumerate([1150, 1590]):
                field = p.locator(f"#st-previewBound{i}")
                pin = field.locator("..").locator(".trim-pin").bounding_box()
                x, y = pin["x"], pin["y"] + pin["height"] * (.25 if i == 0 else .75)
                p.mouse.move(x, y)
                p.mouse.down()
                p.mouse.move(x + 24, y, steps=4)
                p.mouse.up()
                assert int(field.input_value()) > original
                p.click("#st-restoreSpan")
                assert int(field.input_value()) == original
            p.select_option("#st-speed", "0.75")
            p.click("#st-play")
            p.wait_for_function("document.querySelector('#st-reference').currentTime > 0.1")
            p.click("#st-play")
            player = p.locator("#st-reference")
            assert player.evaluate("a => a.paused && a.playbackRate === 0.75")
            p.locator("#st-seek").press("End")
            p.wait_for_function("document.querySelector('#st-reference').currentTime > 3.9")
            p.click("#st-hearWord")
            p.wait_for_function("!document.querySelector('#st-reference').paused")
            p.wait_for_function("document.querySelector('#st-reference').paused")
            assert player.evaluate("a => 0 < a.currentTime && a.currentTime < a.duration")
            p.click("#st-contexts")
            p.wait_for_selector("#st-drills button")
            assert p.locator("#st-drills button").count() == 3
            p.click("#st-compose summary")
            buttons.nth(5).click()
            assert buttons.nth(5).get_attribute("aria-pressed") == "true"
            p.uncheck("#st-say")
            p.click("#st-start")
            p.wait_for_selector("#st-video:visible")
            p.wait_for_function("document.querySelector('#st-start').textContent==='Empezar a grabar'")
            p.click("#st-start")
            p.wait_for_selector("#st-badge.st-live")
            p.wait_for_timeout(3800)
            p.click("#st-finish")
            p.wait_for_selector("#st-plots:visible")
            assert studio.rows()[0]["prosody"]["word"] == 5
            assert "150 Hz" in p.inner_text("#st-originalMeter")
            p.click("#st-alternate")
            p.click("#st-cueStop")
            p.locator("#st-recordingBound0").press("ArrowLeft")
            p.click("#st-keepBounds")
            p.wait_for_function("document.querySelector('#st-cueStatus').textContent.includes('guardados')")
            p.fill("#st-transcript", LINE)
            p.click("#st-check")
            p.wait_for_selector("#st-ruleConsent:visible")
            p.check("#st-ruleOwn")
            p.click("#st-condition")
            p.wait_for_selector("#st-candidateAudio:visible")
            with p.expect_response("**/prosody/preference") as response:
                p.check("#st-prefer")
            assert response.value.ok
            p.wait_for_selector("#st-prefer:checked")
            assert studio.voice.word_cues and log[-1]["text"] == LINE
            p.set_viewport_size(dict(width=390,height=880))
            assert p.evaluate("document.body.scrollWidth <= innerWidth")
            p.click("#st-rehearse")
            assert buttons.nth(5).get_attribute("aria-pressed") == "true"
            assert p.evaluate("!document.querySelector('#st-video').srcObject")
            assert p.evaluate("document.body.scrollWidth <= innerWidth")
            p.click("#st-takesNav")
            p.select_option("#st-mode", "read")
            assert p.locator("#st-exercise").is_hidden()
            p.select_option("#st-mode", "prosody")
            assert p.locator("#st-words").is_visible()
            assert not errors
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=8)
