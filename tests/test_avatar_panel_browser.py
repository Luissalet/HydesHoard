from pathlib import Path
import time
from urllib.parse import urlsplit

import pytest


playwright = pytest.importorskip("playwright.sync_api", reason="Optional headless browser regression")
STATIC = Path(__file__).resolve().parents[1] / "hyde_hoard" / "static"
ORIGIN = "http://127.0.0.1:17932"
ENGINE = {"engine": "avatar_ditto", "choices": ["avatar_ditto", "numbered"]}


def test_panel_shows_warming_until_ready_and_offers_the_numbered_fallback():
    with playwright.sync_playwright() as agent:
        browser = agent.chromium.launch(channel="chrome", headless=True, args=["--mute-audio", "--disable-gpu"])
        page = browser.new_page()
        polls, actions = [], []
        replies = {"poll": {"state": "warming", **ENGINE}}

        def handle(route):
            url = urlsplit(route.request.url)
            if url.netloc != "127.0.0.1:17932":
                return route.abort()
            if url.path == "/api/session":
                return route.fulfill(json={
                    "name": "Synthetic demo", "enabled": True, "demo_setup": {"state": "ready"},
                    "voice": {"enabled": False, "profiles": [], "voice_profile": "default", "acknowledge": True},
                    "avatar": {"enabled": True, "engine": {"state": "warming", **ENGINE}},
                })
            if url.path == "/api/avatar/engine" and route.request.method == "GET":
                polls.append(1)
                return route.fulfill(json=replies["poll"])
            if url.path == "/api/avatar/engine":
                body = route.request.post_data_json
                actions.append(body)
                engine = "numbered" if body.get("engine") == "numbered" else "avatar_ditto"
                state = "stopped" if body["action"] == "stop" else "running"
                return route.fulfill(json={"state": state, "engine": engine, "choices": ENGINE["choices"]})
            assets = {"/": "index.html", "/static/app.js": "app.js", "/static/voice.js": "voice.js",
                      "/static/avatar.js": "avatar.js", "/static/app.css": "app.css"}
            if url.path in assets:
                return route.fulfill(path=STATIC / assets[url.path])
            return route.fulfill(status=404)

        page.route("**/*", handle)
        page.goto(ORIGIN)
        state = page.locator("#avatar-engine-state")
        choice = page.locator("#avatar-engine-choice")
        button = page.locator("#avatar-engine")
        playwright.expect(state).to_contain_text("Calentando el motor")
        playwright.expect(choice).to_be_visible()
        playwright.expect(choice).to_be_disabled()
        playwright.expect(button).to_have_text("Apagar avatar")
        assert [option.text_content() for option in choice.locator("option").all()] == [
            "avatar_ditto", "Motor de prueba (fotogramas numerados)"]
        replies["poll"] = {"state": "running", "warm_seconds": 80.5, **ENGINE}
        playwright.expect(state).to_have_text("Motor listo", timeout=10_000)
        assert polls
        button.click()
        playwright.expect(button).to_have_text("Encender avatar")
        playwright.expect(choice).to_be_enabled()
        choice.select_option("numbered")
        button.click()
        playwright.expect(button).to_have_text("Apagar avatar")
        assert actions == [{"action": "stop"}, {"action": "start", "engine": "numbered"}]
        playwright.expect(choice).to_have_value("numbered")
        browser.close()


def test_panel_says_why_the_engine_is_off():
    detail = "The avatar engine folder does not exist."
    with playwright.sync_playwright() as agent:
        browser = agent.chromium.launch(channel="chrome", headless=True, args=["--mute-audio", "--disable-gpu"])
        page = browser.new_page()

        def handle(route):
            url = urlsplit(route.request.url)
            if url.netloc != "127.0.0.1:17932":
                return route.abort()
            if url.path == "/api/session":
                return route.fulfill(json={
                    "name": "Synthetic demo", "enabled": True, "demo_setup": {"state": "ready"},
                    "voice": {"enabled": False, "profiles": [], "voice_profile": "default", "acknowledge": True},
                    "avatar": {"enabled": True, "engine": {"state": "failed", "engine": "avatar_ditto",
                                                           "reason": "engine_misconfigured", "detail": detail}},
                })
            assets = {"/": "index.html", "/static/app.js": "app.js", "/static/voice.js": "voice.js",
                      "/static/avatar.js": "avatar.js", "/static/app.css": "app.css"}
            if url.path in assets:
                return route.fulfill(path=STATIC / assets[url.path])
            return route.fulfill(status=404)

        page.route("**/*", handle)
        page.goto(ORIGIN)
        state = page.locator("#avatar-engine-state")
        playwright.expect(state).to_have_text("El motor no arrancó (la configuración apunta a algo que no existe)")
        playwright.expect(state).to_have_attribute("title", detail)
        browser.close()


def test_a_late_resting_loop_from_an_earlier_run_never_replaces_the_current_one():
    """Stop and start the same engine (same warm-up time): the first run's loop answers last and is dropped."""
    running = {"state": "running", "warm_seconds": 2.1, **ENGINE}
    loops = {1: {"format": "jpeg", "frame_ms": 80, "frames": ["/9j/OLD1"]},
             2: {"format": "jpeg", "frame_ms": 80, "frames": ["/9j/NEW2"]}}
    with playwright.sync_playwright() as agent:
        browser = agent.chromium.launch(channel="chrome", headless=True, args=["--mute-audio", "--disable-gpu"])
        page = browser.new_page()
        held = []

        def handle(route):
            url = urlsplit(route.request.url)
            if url.netloc != "127.0.0.1:17932":
                return route.abort()
            if url.path == "/api/session":
                return route.fulfill(json={
                    "name": "Synthetic demo", "enabled": True, "demo_setup": {"state": "ready"},
                    "voice": {"enabled": False, "profiles": [], "voice_profile": "default", "acknowledge": True},
                    "avatar": {"enabled": True, "engine": running},
                })
            if url.path == "/api/avatar/idle":
                held.append(route)  # answered later, in reverse order
                return None
            if url.path == "/api/avatar/engine" and route.request.method == "POST":
                body = route.request.post_data_json
                return route.fulfill(json={"state": "stopped", **ENGINE} if body["action"] == "stop" else running)
            assets = {"/": "index.html", "/static/app.js": "app.js", "/static/voice.js": "voice.js",
                      "/static/avatar.js": "avatar.js", "/static/app.css": "app.css"}
            if url.path in assets:
                return route.fulfill(path=STATIC / assets[url.path])
            return route.fulfill(status=404)

        page.route("**/*", handle)
        page.goto(ORIGIN)
        button = page.locator("#avatar-engine")
        playwright.expect(button).to_have_text("Apagar avatar")
        page.wait_for_function("1", timeout=2000)
        assert len(held) == 1
        button.click()
        playwright.expect(button).to_have_text("Encender avatar")
        button.click()
        playwright.expect(button).to_have_text("Apagar avatar")
        page.wait_for_timeout(300)
        assert len(held) == 2
        held[1].fulfill(json=loops[2])
        frame = page.locator("#avatar-frame")
        playwright.expect(frame).to_have_attribute("src", "data:image/jpeg;base64,/9j/NEW2")
        held[0].fulfill(json=loops[1])
        page.wait_for_timeout(400)
        playwright.expect(frame).to_have_attribute("src", "data:image/jpeg;base64,/9j/NEW2")
        browser.close()


def test_a_status_read_already_on_its_way_never_undoes_a_confirmed_stop():
    warming = {"state": "warming", **ENGINE}
    with playwright.sync_playwright() as agent:
        browser = agent.chromium.launch(channel="chrome", headless=True, args=["--mute-audio", "--disable-gpu"])
        page = browser.new_page()
        held = []

        def handle(route):
            url = urlsplit(route.request.url)
            if url.netloc != "127.0.0.1:17932":
                return route.abort()
            if url.path == "/api/session":
                return route.fulfill(json={
                    "name": "Synthetic demo", "enabled": True, "demo_setup": {"state": "ready"},
                    "voice": {"enabled": False, "profiles": [], "voice_profile": "default", "acknowledge": True},
                    "avatar": {"enabled": True, "engine": warming},
                })
            if url.path == "/api/avatar/engine" and route.request.method == "GET":
                held.append(route)  # the status read is still on its way when the owner stops the engine
                return None
            if url.path == "/api/avatar/engine":
                return route.fulfill(json={"state": "stopped", **ENGINE})
            if url.path == "/api/avatar/idle":
                return route.fulfill(status=404, json={"code": "avatar_idle_missing"})
            assets = {"/": "index.html", "/static/app.js": "app.js", "/static/voice.js": "voice.js",
                      "/static/avatar.js": "avatar.js", "/static/app.css": "app.css"}
            if url.path in assets:
                return route.fulfill(path=STATIC / assets[url.path])
            return route.fulfill(status=404)

        page.route("**/*", handle)
        page.goto(ORIGIN)
        button = page.locator("#avatar-engine")
        playwright.expect(button).to_have_text("Apagar avatar")
        deadline = time.monotonic() + 8
        while not held and time.monotonic() < deadline:
            page.wait_for_timeout(100)
        assert held, "the warming poll never asked"
        button.click()
        playwright.expect(button).to_have_text("Encender avatar")
        held[0].fulfill(json={"state": "running", "warm_seconds": 3.0, **ENGINE})
        page.wait_for_timeout(600)
        playwright.expect(button).to_have_text("Encender avatar")
        playwright.expect(page.locator("#avatar-engine-state")).to_have_text("Motor apagado")
        browser.close()

@pytest.mark.parametrize("failure_status", [503, 404])
def test_resting_loop_retries_without_restarting_the_engine(failure_status):
    check_resting_loop({"enabled": True, "engine": {"state": "running", **ENGINE}}, failure_status)


@pytest.mark.parametrize("engine", [None, {"state": "running", **ENGINE}], ids=["relay", "local"])
def test_resting_loop_loads_for_the_owner_and_pauses_for_third_parties(engine):
    avatar = {"enabled": True}
    if engine is not None:
        avatar["engine"] = engine
    check_resting_loop(avatar)


def check_resting_loop(avatar, failure_status=None):
    with playwright.sync_playwright() as agent:
        browser = agent.chromium.launch(channel="chrome", headless=True, args=["--mute-audio", "--disable-gpu"])
        try:
            page = browser.new_page()
            frames = page.evaluate("""() => {
                const canvas = document.createElement("canvas");
                canvas.width = canvas.height = 8;
                const context = canvas.getContext("2d");
                return ["red", "green"].map((color) => {
                    context.fillStyle = color;
                    context.fillRect(0, 0, 8, 8);
                    return canvas.toDataURL("image/jpeg").split(",")[1];
                });
            }""")
            idle_requests, engine_requests = [], []
            assets = {"/": "index.html", "/static/app.js": "app.js", "/static/voice.js": "voice.js",
                      "/static/avatar.js": "avatar.js", "/static/app.css": "app.css"}

            def handle(route):
                url = urlsplit(route.request.url)
                if url.netloc != "127.0.0.1:17932":
                    return route.abort()
                if url.path == "/api/session":
                    return route.fulfill(json={
                        "name": "Synthetic demo", "enabled": True, "demo_setup": {"state": "ready"},
                        "voice": {"enabled": False, "profiles": [], "voice_profile": "default", "acknowledge": True},
                        "avatar": avatar,
                    })
                if url.path == "/api/avatar/idle":
                    idle_requests.append(route.request.method)
                    if len(idle_requests) == 1 and failure_status:
                        return route.fulfill(status=failure_status, json={"code": "avatar_idle_missing"})
                    return route.fulfill(json={"format": "jpeg", "frame_ms": 80, "frames": frames})
                if url.path == "/api/avatar/engine":
                    engine_requests.append(route.request.method)
                    if route.request.method == "GET" and avatar.get("engine"):
                        return route.fulfill(json=avatar["engine"])
                if url.path in assets:
                    return route.fulfill(path=STATIC / assets[url.path])
                return route.fulfill(status=404)

            page.route("**/*", handle)
            page.goto(ORIGIN)
            panel = page.locator("#avatar-panel")
            audience = page.locator("#audience")
            decoded = """() => {
                const frame = document.querySelector("#avatar-frame");
                return frame.complete && frame.naturalWidth === 8;
            }"""
            playwright.expect(panel).to_be_visible()
            page.wait_for_function(decoded, timeout=8000)
            assert idle_requests == ["GET"] * (2 if failure_status else 1)
            assert all(method == "GET" for method in engine_requests)
            if "engine" not in avatar:
                assert not engine_requests
            audience.select_option("third_party")
            playwright.expect(panel).to_be_hidden()
            # Steady for several frame periods, even if the hidden image keeps its last src.
            page.evaluate("""() => {
                window.hiddenFrameWrites = 0;
                new MutationObserver((records) => { window.hiddenFrameWrites += records.length; })
                  .observe(document.querySelector("#avatar-frame"), {attributes: true});
            }""")
            page.wait_for_timeout(450)
            assert page.evaluate("window.hiddenFrameWrites") == 0
            audience.select_option("owner")
            playwright.expect(panel).to_be_visible()
            page.wait_for_function(decoded, timeout=8000)
            assert all(method == "GET" for method in engine_requests)
            if "engine" not in avatar:
                assert not engine_requests
        finally:
            browser.close()


@pytest.mark.parametrize("source", ["stage_stuck", "worker_exited", "session"])
def test_a_ready_panel_observes_later_engine_failure_and_removes_idle(source):
    running = {"state": "running", **ENGINE}
    failed = {"state": "failed", "reason": "engine_failed", "detail": "stage_stuck", **ENGINE}
    if source == "worker_exited":
        failed = {"state": "failed", "reason": "worker_exited", **ENGINE}
    assets = {"/": "index.html", "/static/app.js": "app.js", "/static/voice.js": "voice.js",
              "/static/avatar.js": "avatar.js", "/static/app.css": "app.css"}
    with playwright.sync_playwright() as agent:
        browser = agent.chromium.launch(channel="chrome", headless=True, args=["--mute-audio", "--disable-gpu"])
        try:
            page = browser.new_page(locale="es-ES")
            jpeg = page.evaluate("""() => {
                const image = document.createElement('canvas');
                image.width = image.height = 8;
                image.getContext('2d').fillRect(0, 0, 8, 8);
                return image.toDataURL('image/jpeg').split(',')[1];
            }""")
            session_reads, polls, actions = [], [], []

            def handle(route):
                url = urlsplit(route.request.url)
                if url.netloc != "127.0.0.1:17932":
                    return route.abort()
                if url.path == "/api/session":
                    session_reads.append(1)
                    engine = failed if source == "session" and len(session_reads) > 1 else running
                    return route.fulfill(json={
                        "name": "Synthetic demo", "enabled": True, "demo_setup": {"state": "ready"},
                        "voice": {"enabled": False, "profiles": [], "voice_profile": "default", "acknowledge": True},
                        "avatar": {"enabled": True, "engine": engine},
                    })
                if url.path == "/api/reply":
                    return route.fulfill(status=503, json={"code": "persona_unavailable"})
                if url.path == "/api/avatar/idle":
                    return route.fulfill(json={"format": "jpeg", "frame_ms": 80, "frames": [jpeg]})
                if url.path == "/api/avatar/engine":
                    if route.request.method == "GET":
                        polls.append(1)
                        return route.fulfill(json=running if source == "session" else failed)
                    actions.append(route.request.post_data_json)
                    return route.fulfill(json=running)
                if url.path in assets:
                    return route.fulfill(path=STATIC / assets[url.path])
                return route.fulfill(status=404)

            page.route("**/*", handle)
            page.goto(ORIGIN)
            panel = page.locator("#avatar-engine-state")
            button = page.locator("#avatar-engine")
            frame = page.locator("#avatar-frame")
            playwright.expect(panel).to_have_text("Motor listo")
            page.wait_for_function("document.querySelector('#avatar-frame').naturalWidth === 8")
            if source == "session":
                page.locator("#message").fill("Pregunta sintética")
                with page.expect_response(ORIGIN + "/api/session"):
                    page.locator("#send").click()
                playwright.expect(page.locator("#chat-status")).to_have_attribute("data-key", "persona_unavailable")
                playwright.expect(page.locator("#message")).to_have_value("Pregunta sintética")
                assert len(session_reads) == 2

            reason = "el proceso se cerró" if source == "worker_exited" else "una etapa dejó de responder"
            playwright.expect(panel).to_have_text(f"El motor ha fallado ({reason})", timeout=12_000)
            if source != "worker_exited":
                playwright.expect(panel).to_have_attribute("title", "stage_stuck")
            playwright.expect(frame).to_be_hidden()
            playwright.expect(page.locator("#avatar-waiting")).to_be_visible()
            playwright.expect(button).to_have_text("Encender avatar")
            playwright.expect(button).to_be_enabled()
            if source != "session":
                assert polls
            button.click()
            assert actions == [{"action": "start", "engine": "primary"}]
            playwright.expect(panel).to_have_text("Motor listo")
        finally:
            browser.close()
