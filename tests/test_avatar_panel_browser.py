from pathlib import Path
from urllib.parse import urlsplit

import pytest


playwright = pytest.importorskip("playwright.sync_api", reason="Optional headless browser regression")
STATIC = Path(__file__).resolve().parents[1] / "hyde_hoard" / "static"
ORIGIN = "http://127.0.0.1:17932"
ENGINE = {"engine": "avatar_ditto", "choices": ["avatar_ditto", "numbered"]}


def test_panel_shows_warming_until_ready_and_offers_the_numbered_fallback():
    with playwright.sync_playwright() as agent:
        browser = agent.chromium.launch(channel="chrome", headless=True, args=["--mute-audio"])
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
        browser = agent.chromium.launch(channel="chrome", headless=True, args=["--mute-audio"])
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
