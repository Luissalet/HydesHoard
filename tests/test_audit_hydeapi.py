import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    sync_playwright = None


STATIC = Path(__file__).resolve().parents[1] / "hyde_hoard" / "static"
ORIGIN = "http://127.0.0.1:17963"
ASSETS = {
    "/": "index.html",
    "/static/app.js": "app.js",
    "/static/voice.js": "voice.js",
    "/static/avatar.js": "avatar.js",
    "/static/app.css": "app.css",
}
REPLY = {"text": "Respuesta sintética.", "evidence": [], "persona_sources": [], "timings_ms": {}}


@pytest.fixture
def page(tmp_path):
    if sync_playwright is None:
        pytest.skip("Optional headless browser regression")
    with sync_playwright() as agent:
        browser = agent.chromium.launch(
            channel="chrome", headless=True, downloads_path=tmp_path,
            args=["--disable-gpu", "--mute-audio", "--disable-background-networking"],
        )
        try:
            yield browser.new_page(locale="es-ES")
        finally:
            browser.close()


def open_chat(page, *, voice=False, reply_route, refresh_route=None):
    session_reads = []

    def handle(route):
        url = urlsplit(route.request.url)
        if f"{url.scheme}://{url.netloc}" != ORIGIN:
            return route.abort()
        if url.path == "/api/session":
            session_reads.append(route)
            if refresh_route and len(session_reads) > 1:
                return refresh_route(route)
            return route.fulfill(json={
                "name": "Prueba sintética", "enabled": True,
                "demo_setup": {"state": "ready"},
                "voice": {"enabled": voice, "voice_profile": "default", "acknowledge": False},
            })
        if url.path in ("/api/reply", "/api/reply/live"):
            assert url.path == ("/api/reply/live" if voice else "/api/reply")
            return reply_route(route)
        if url.path in ASSETS:
            return route.fulfill(path=STATIC / ASSETS[url.path])
        return route.fulfill(status=404)

    page.route("**/*", handle)
    page.goto(ORIGIN)
    expect(page.locator("#send")).to_be_enabled()


def test_dictation_waits_for_activity_and_a_complete_pause(page):
    sent = []

    def reply(route):
        sent.append(route.request.post_data_json["message"])
        route.fulfill(json=REPLY)

    open_chat(page, reply_route=reply)
    page.route("**/api/voice/settings", lambda route: route.fulfill(json=route.request.post_data_json))
    page.route("**/api/voice/transcribe?*", lambda route: route.fulfill(json={"text": "Frase completa"}))
    # Real MediaRecorder and Web Audio. Only the microphone input is synthetic.
    page.evaluate("""() => {
      navigator.mediaDevices.getUserMedia = async () => {
        const ctx = new AudioContext();
        await ctx.resume();
        const destination = ctx.createMediaStreamDestination();
        window.track = destination.stream.getAudioTracks()[0];
        window.tone = delay => {
          const osc = ctx.createOscillator();
          osc.connect(destination);
          osc.start(ctx.currentTime + delay);
          osc.stop(ctx.currentTime + delay + 0.45);
        };
        return destination.stream;
      };
    }""")
    pause = page.locator("#dictation-pause")
    mic = page.locator("#microphone")
    expect(pause).to_have_value("0")
    pause.select_option("1200")
    mic.click()
    expect(mic).to_have_attribute("aria-pressed", "true")
    page.wait_for_timeout(1450)
    expect(mic).to_be_enabled()
    assert page.evaluate("track.readyState") == "live"
    page.evaluate("tone(0); tone(1.1)")
    page.wait_for_timeout(1950)
    assert page.evaluate("track.readyState") == "live"
    expect(page.locator("#turns")).to_contain_text(REPLY["text"])
    assert sent == ["Frase completa"]
    assert page.evaluate("track.readyState") == "ended"
    # The manual stop is still usable even without activity. Preserve an existing draft.
    page.locator("#message").fill("Borrador")
    mic.click()
    expect(mic).to_have_attribute("aria-pressed", "true")
    page.wait_for_timeout(200)
    mic.click()
    expect(page.locator("#message")).to_have_value("Borrador Frase completa")
    assert sent == ["Frase completa"]


def test_import_and_remove_speech_cadence(page):
    open_chat(page, reply_route=lambda route: route.abort())
    sample = {"version": "hoard.cadence/v1", "words_per_minute": 180.0, "median_pause_seconds": 0.65,
              "pause_count": 1, "words": 10}
    methods = []

    def update(route):
        methods.append(route.request.method)
        if route.request.method == "PUT":
            assert route.request.post_data_json == sample
            return route.fulfill(json={"cadence": sample, "cadence_playback": {"speed": 1.2, "pause_ms": 650}})
        route.fulfill(json={"cadence": None, "cadence_playback": None})

    page.route("**/api/voice/cadence", update)
    page.get_by_text("Configurar perfil de voz", exact=True).click()
    with page.expect_file_chooser() as picker:
        page.locator("#import-cadence").click()
    picker.value.set_files({"name": "timing.json", "mimeType": "application/json", "buffer": json.dumps(sample).encode()})
    expect(page.locator("#cadence-summary")).to_contain_text("1,2× · Pausa 650 ms")
    page.locator("#cadence-file").set_input_files({"name": "bad.json", "mimeType": "application/json", "buffer": b"{}"})
    expect(page.locator("#voice-status")).to_contain_text("Elige un archivo")
    page.locator("#lang").select_option("en")
    expect(page.locator("#cadence-summary")).to_contain_text("1.2× · Pause 650 ms")
    page.get_by_role("button", name="Remove cadence").click()
    expect(page.locator("#cadence-summary")).to_have_text("Natural voice timing")
    assert methods == ["PUT", "DELETE"]


def submit(page, text="Solicitud sintética"):
    page.locator("#message").fill(text)
    page.locator("#send").click()


def finish_live(route, *events):
    return route.fulfill(
        content_type="application/x-ndjson", body="".join(json.dumps(event) + "\n" for event in events),
    )


@pytest.mark.parametrize("mode", ["model", "opaque", "archive", "live"])
def test_503_reports_error_preserves_draft_and_allows_retry(page, mode):
    def respond(route):
        attempts.append(route.request.url)
        if len(attempts) > 1:
            if mode == "live":
                return finish_live(route, {"type": "reply", "reply": REPLY}, {
                    "type": "voice", "voice": {"state": "unavailable", "reason": "voice_unavailable"},
                    "timings_ms": {},
                })
            return route.fulfill(json=REPLY)
        if mode == "archive":
            return route.fulfill(status=503, json={"code": "demo_archive_stopped"})
        if mode == "opaque":
            return route.fulfill(status=503, content_type="text/plain", body="Synthetic outage")
        if mode == "live":
            return finish_live(route, {"type": "error", "code": "model_unavailable", "status": 503})
        return route.fulfill(status=503, json={"code": "model_unavailable"})

    page.add_init_script("window.AudioContext = undefined;")
    attempts = []
    open_chat(page, voice=mode == "live", reply_route=respond)
    submit(page)
    if mode == "archive":
        expect(page.locator("#demo-status")).to_have_attribute("data-key", "demo_archive_stopped")
        expect(page.locator("#demo-status")).to_be_visible()
    else:
        key = "network" if mode == "opaque" else "model_unavailable"
        expect(page.locator("#chat-status")).to_have_attribute("data-key", key)
        expect(page.locator("#chat-status")).to_be_visible()
    expect(page.locator("#message")).to_have_value("Solicitud sintética")
    expect(page.locator("#send")).to_be_enabled()
    page.locator("#send").click()
    expect(page.locator("#turns")).to_contain_text(REPLY["text"])
    assert len(attempts) == 2


@pytest.mark.parametrize("live", [False, True], ids=["json", "ndjson"])
def test_503_does_not_wait_for_session_refresh_before_showing_error(page, live):
    refreshes, attempts = [], []

    def respond(route):
        attempts.append(route.request.url)
        if live:
            if len(attempts) == 1:
                return finish_live(route, {"type": "error", "code": "persona_unavailable", "status": 503})
            return finish_live(route, {"type": "reply", "reply": REPLY}, {
                "type": "voice", "voice": {"state": "unavailable", "reason": "voice_unavailable"}, "timings_ms": {},
            })
        if len(attempts) == 1:
            return route.fulfill(status=503, json={"code": "persona_unavailable"})
        return route.fulfill(json=REPLY)

    page.add_init_script("window.AudioContext = undefined;")
    open_chat(page, voice=live, reply_route=respond, refresh_route=refreshes.append)
    try:
        with page.expect_request(ORIGIN + "/api/session"):
            submit(page)
        expect(page.locator("#message")).to_have_value("Solicitud sintética")
        expect(page.locator("#chat-status")).to_have_attribute("data-key", "persona_unavailable", timeout=1000)
        expect(page.locator("#send")).to_be_enabled(timeout=1000)
        page.locator("#send").click()
        expect(page.locator("#turns")).to_contain_text(REPLY["text"])
        assert len(attempts) == 2

        # A diagnosis from the first attempt must not replace the state of the successful retry.
        with page.expect_response(ORIGIN + "/api/session"):
            refreshes.pop().fulfill(json={"demo_setup": {"state": "archive_stopped"}})
        page.wait_for_timeout(150)
        expect(page.locator("#demo-help")).to_be_hidden()
    finally:
        for route in refreshes:
            route.abort()


def test_live_eof_after_reply_reports_unavailable_voice(page):
    page.add_init_script("window.AudioContext = undefined;")
    open_chat(page, voice=True, reply_route=lambda route: finish_live(route, {"type": "reply", "reply": REPLY}))
    submit(page)
    expect(page.locator("#turns")).to_contain_text(REPLY["text"])
    expect(page.locator("#send")).to_be_enabled()
    status = page.locator("#voice-status")
    assert status.get_attribute("data-key") == "voice_unavailable", (
        status.text_content(), page.locator("#voice-stop").is_visible()
    )
    expect(page.locator("#voice-stop")).to_be_hidden()


@pytest.fixture
def spoken_voice(tmp_path, monkeypatch):
    from hyde_hoard.voice import Voice

    voice = Voice(tmp_path / "synthetic-settings.json", base_url="http://127.0.0.1:17964")
    monkeypatch.setattr(voice, "_queue", lambda turn, channel, text, turn_id, timing: {"spoken": text})
    return voice


@pytest.mark.parametrize("reference", [
    "01234567-89ab-cdef-0123-456789abcdef",
    "[0123456789ABCDEF0123456789ABCDEF]",
])
def test_spoken_answer_keeps_literal_identifier(spoken_voice, reference):
    from hyde_hoard.models import Turn

    text = f"El identificador de ejecución es {reference}."
    receipt = spoken_voice.queue(Turn(message="Indica el identificador de ejecución"), {
        "id": "synthetic-turn", "text": text, "display_text": text, "evidence": [],
    }, "browser")
    assert receipt["spoken"] == text


@pytest.mark.parametrize("with_display", [False, True], ids=["fallback", "display"])
def test_spoken_memory_omits_only_the_structured_citation_label(spoken_voice, with_display):
    from hyde_hoard.models import Turn

    source_id = "01234567-89ab-cdef-0123-456789abcdef"
    card_id = "a" * 32
    text = f"Recuerdo documentado\n\n“El valor literal era [{source_id}].”"
    reply = {
        "id": "synthetic-turn", "text": f"{text} [{card_id} · {source_id}]",
        "evidence": [{"card_id": card_id, "source_id": source_id}],
    }
    if with_display:
        reply["display_text"] = text
    assert spoken_voice.queue(Turn(message="Recuerda el valor"), reply, "browser")["spoken"] == text
